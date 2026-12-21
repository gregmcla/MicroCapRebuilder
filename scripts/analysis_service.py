#!/usr/bin/env python3
"""
Shared analyze/execute service — the ONE path all surfaces call.

P1 of the 2026-07-05 true-north roadmap. Before this module, the dashboard
(API route), cron, and the CLI each took slightly different paths
through analyze/execute — different locking, different validation; the
2026-06-29 ledger corruption lived in exactly one of those gaps. Now:

    api/routes/analysis.py  ─┐
    scripts/mcr.py (CLI)    ─┼─►  analysis_service.analyze() / execute_slot()
    cron (via mcr)          ─┘

Guarantees provided here (not in the callers):
- Real per-(portfolio, mode) analyze lock — atomic O_CREAT|O_EXCL claim file
  with stale takeover. Replaces the mtime-cooldown TOCTOU (audit M2): burst
  clicks now get exactly one Opus call; concurrent callers get
  AnalyzeInProgress instead of a duplicate run.
- 60s result cache (cooldown) checked INSIDE the lock.
- Manual-first freshness: a stale (>2h) or missing watchlist is refreshed
  before analyzing — the analyze.sh shell self-heal, promoted to the shared
  path so every surface gets it.
- Atomic slot-file writes; rename-claim execute with restore-on-failure.
"""
import json
import fcntl
import threading
import hashlib
import uuid
from contextlib import contextmanager
from functools import wraps
import math
import os
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Optional

from logging_setup import get_logger as _get_diag_logger

_diag = _get_diag_logger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PORTFOLIOS_DIR = DATA_DIR / "portfolios"

VALID_MODES = ("full", "buys_only", "sells_only")

ANALYZE_COOLDOWN_SECONDS = 60
# A crashed analyze must not brick the button: locks older than this are
# stolen. Generous vs the observed worst case (cold scan + Opus ≈ 5-6 min).
ANALYZE_LOCK_STALE_SECONDS = 45 * 60


class AnalyzeInProgress(Exception):
    """Another analyze for this (portfolio, mode) is currently running."""


class NoAnalysisToExecute(Exception):
    """No slot file exists for this (portfolio, mode)."""


class ExecuteConflict(Exception):
    """Another execute already claimed this (portfolio, mode) slot."""


class LifecycleConflict(Exception):
    """The desk lifecycle does not permit the requested operation."""


def _validate_mode(mode: str) -> str:
    if mode not in VALID_MODES:
        raise ValueError(f"invalid mode '{mode}' (allowed: {sorted(VALID_MODES)})")
    return mode


def slot_path(portfolio_id: str, mode: str = "full") -> Path:
    """The .last_analysis slot file for a mode."""
    _validate_mode(mode)
    base = PORTFOLIOS_DIR / portfolio_id
    suffix = {"full": "", "buys_only": ".buys", "sells_only": ".sells"}[mode]
    return base / f".last_analysis{suffix}.json"


def executing_path(portfolio_id: str, mode: str = "full") -> Path:
    """The per-mode execute claim file."""
    _validate_mode(mode)
    base = PORTFOLIOS_DIR / portfolio_id
    suffix = {"full": "", "buys_only": ".buys", "sells_only": ".sells"}[mode]
    return base / f".executing{suffix}.json"


_slot_locks = threading.local()

@contextmanager
def _slot_path_guard(path: Path):
    """One short, reentrant interprocess critical section per slot generation.

    No provider/price calls or book execution occur inside this lock.
    """
    key = str(path.absolute())
    held = getattr(_slot_locks, "held", {})
    if key in held:
        yield
        return
    lock_path = path.with_name(path.name + ".slot.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        held[key] = handle
        _slot_locks.held = held
        try:
            yield
        finally:
            held.pop(key)
            fcntl.flock(handle, fcntl.LOCK_UN)


def slot_guard(portfolio_id: str, mode: str = "full"):
    return _slot_path_guard(slot_path(portfolio_id, mode))


def _serialized_slot(function):
    @wraps(function)
    def wrapped(portfolio_id, mode="full", *args, **kwargs):
        with slot_guard(portfolio_id, mode):
            return function(portfolio_id, mode, *args, **kwargs)
    return wrapped


def _return_claim(executing_file: Path, analysis_file: Path, slot=None):
    """Never restore an older claim over a newly published pending generation."""
    with _slot_path_guard(analysis_file):
        if slot is not None:
            tmp = executing_file.with_name(executing_file.name + ".retry.tmp")
            try:
                tmp.write_text(json.dumps(slot))
                tmp.replace(executing_file)
            finally:
                tmp.unlink(missing_ok=True)
        if not executing_file.exists():
            return
        if analysis_file.exists():
            recovery = analysis_file.parent / "execution_recovery"
            recovery.mkdir(exist_ok=True)
            trace = json.loads(executing_file.read_text()).get("trace_id", "unknown")
            name = hashlib.sha256(str(trace).encode()).hexdigest()[:20]
            executing_file.rename(recovery / f"{name}-{uuid.uuid4().hex}.json")
        else:
            executing_file.rename(analysis_file)


def _analyze_lock_path(portfolio_id: str, mode: str) -> Path:
    suffix = {"full": "", "buys_only": ".buys", "sells_only": ".sells"}[mode]
    return PORTFOLIOS_DIR / portfolio_id / f".analyzing{suffix}.lock"


def _claim_analyze_lock(portfolio_id: str, mode: str) -> Path:
    """Atomically claim the analyze lock or raise AnalyzeInProgress.

    O_CREAT|O_EXCL is atomic on every local filesystem; a stale lock (crashed
    run) older than ANALYZE_LOCK_STALE_SECONDS is removed and re-claimed once.
    """
    lock = _analyze_lock_path(portfolio_id, mode)
    lock.parent.mkdir(parents=True, exist_ok=True)
    for attempt in (1, 2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.time()}".encode())
            os.close(fd)
            return lock
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except FileNotFoundError:
                continue  # holder just released — retry the claim
            # Never steal a live owner's lock, even after a long recovery.
            owner_alive = False
            try:
                owner = int(lock.read_text().split()[0])
                os.kill(owner, 0)
                owner_alive = True
            except (OSError, ValueError, IndexError):
                pass
            if age > ANALYZE_LOCK_STALE_SECONDS and not owner_alive and attempt == 1:
                print(f"[analyze] stealing stale analyze lock ({age:.0f}s old): {lock}")
                lock.unlink(missing_ok=True)
                continue
            raise AnalyzeInProgress(
                f"analyze already running for {portfolio_id}/{mode} ({age:.0f}s)"
            )
    raise AnalyzeInProgress(f"analyze already running for {portfolio_id}/{mode}")


def _refresh_watchlist_if_stale(portfolio_id: str) -> bool:
    """Manual-first self-heal: refresh a stale/missing watchlist pre-analyze.

    Returns True if a refresh ran. Failure is non-fatal (same policy as the
    old shell self-heal): analyzing on a stale watchlist beats not analyzing,
    and the freshness stamp tells Claude the age either way.
    """
    from data_freshness import watchlist_staleness_reason, watchlist_age_seconds
    from analysis_progress import emit_stage

    reason = watchlist_staleness_reason(portfolio_id)
    if reason is None:
        return False
    age = watchlist_age_seconds(portfolio_id)
    age_hours = None if age is None else round(age / 3600, 1)
    print(f"[analyze] {reason} — refreshing before analyze")
    # Theater: announce the scan BEFORE the long work so the overlay flips to
    # the scan act immediately; discovery emits its own scan_* stages from here.
    emit_stage("scan_started", previous_age_hours=age_hours, reason=reason)
    try:
        from watchlist_manager import update_watchlist
        # Thin/degraded recovery scans see the FULL universe, not a rotation
        # slice — a starved scan must not recover into another starved scan.
        _full = "thin" in reason or "degraded" in reason
        stats = update_watchlist(run_discovery=True, portfolio_id=portfolio_id,
                                 full_universe=_full) or {}
        emit_stage(
            "watchlist_refreshed",
            previous_age_hours=age_hours,
            discovered=stats.get("discovered"),
            active=stats.get("total_active"),
        )
        return True
    except Exception as e:
        _diag.warning("analyze %s: watchlist refresh failed, continuing on the "
                      "existing watchlist: %s", portfolio_id, e)
        emit_stage("scan_failed", error=str(e)[:200])
        return False


@_serialized_slot
def _write_slot(portfolio_id: str, mode: str, serialized: dict) -> None:
    """Atomic tmp+replace slot write (partial JSON would 500 a later execute)."""
    f = slot_path(portfolio_id, mode)
    tmp = f.with_name(f.name + ".tmp")
    try:
        with open(tmp, "w") as fh:
            json.dump(serialized, fh)
        tmp.replace(f)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _restore_retryable_slot(
    executing_file: Path,
    analysis_file: Path,
    slot: dict,
) -> None:
    """Atomically replace the claimed payload, then return it to the slot.

    Partial execution must not restore completed proposals. Writing through the
    claim file keeps the slot absent until the reduced retry payload is fully
    durable, preserving the same one-winner execute semantics as the initial
    atomic rename.
    """
    _return_claim(executing_file, analysis_file, slot)


@_serialized_slot
def _retain_retryable_decisions(
    portfolio_id: str,
    mode: str,
    trace_id: str,
    proposal_ids: set[str],
) -> None:
    """Prune the sidecar to decisions that still belong to the retry slot."""
    existing = _read_decisions_file(portfolio_id, mode)
    if not existing or str(existing.get("trace_id") or "") != trace_id:
        return
    decisions = existing.get("decisions")
    if not isinstance(decisions, dict):
        return
    existing["decisions"] = {
        proposal_id: entry for proposal_id, entry in decisions.items()
        if proposal_id in proposal_ids
    }
    existing["updated_at"] = datetime.now().isoformat(timespec="seconds")
    path = decisions_path(portfolio_id, mode)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w") as fh:
            json.dump(existing, fh)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _is_incubating(portfolio_id: str) -> bool:
    from portfolio_registry import get_portfolio_status
    return get_portfolio_status(portfolio_id) == "incubating"


def _record_superseded_slot(portfolio_id: str, mode: str) -> None:
    """Mark the outgoing slot's cycle as superseded before it is overwritten.

    An abandoned cycle deliberately never reaches journal.md, so the decision
    trace is the only place it survives. Recording the disposition is what
    makes "abandoned" distinguishable from "still awaiting approval" after the
    fact — otherwise the draft just vanishes when the next analyze lands.
    """
    try:
        existing = pending_proposals(portfolio_id, mode)
        if not existing:
            return
        trace_id = str(existing.get("trace_id") or "")
        if not trace_id:
            return
        import portfolio_journal as pj
        if pj.already_committed(portfolio_id, trace_id):
            return  # resolved cycle (HOLD / rejected / incubating), not abandoned
        from decision_trace import attach_disposition
        if attach_disposition(
            portfolio_id, trace_id, "superseded",
            note=(f"replaced by a newer {mode} analysis before execution; "
                  f"journal draft retained here and never committed"),
        ):
            print(f"  [journal] previous {mode} cycle {trace_id} superseded "
                  f"(draft retained in the trace, journal untouched)")
        try:
            from evaluation_runtime import record_cycle_closed
            record_cycle_closed(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                occurred_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                disposition="SUPERSEDED",
            )
        except Exception as evaluation_exc:
            _diag.warning("EVALUATION TELEMETRY FAILURE for %s while marking a "
                          "superseded cycle: %s", portfolio_id, evaluation_exc)
    except Exception as e:
        _diag.warning("journal supersede bookkeeping for %s skipped: %s", portfolio_id, e)


def _retry_pending_finalizations(portfolio_id: str) -> None:
    """Drain outstanding journal finalizations, oldest-first. Never fatal."""
    try:
        from journal_finalizer import schedule_pending
        schedule_pending(portfolio_id)
        return
    except Exception as e:
        _diag.warning("journal pending-finalization retry for %s skipped: %s",
                      portfolio_id, e)


def _commit_resolved_cycle(portfolio_id: str, serialized: dict) -> None:
    """Finalize cycles that are already resolved at analyze time.

    Two classes never reach execute and so would otherwise never be written up:

      * INTENTIONAL_HOLD / VALIDATION_REJECTED — nothing executable came out of
        the cycle, so there is no approval step to wait for. (The distinction
        between them is made by the claim set, in journal_finalizer.)
      * INCUBATING_RESEARCH — execution is structurally disabled for this desk,
        so waiting for an execute that can never happen would mean it never
        journals at all.

    Idempotent on trace_id, so a later execute on the same slot is a no-op.
    """
    try:
        pending = (serialized or {}).get("pending_journal") or {}
        if not pending:
            return
        incubating = _is_incubating(portfolio_id)
        executable = len(serialized.get("approved") or []) + \
            len(serialized.get("modified") or [])
        if executable and not incubating:
            return  # a real execute is pending; finalize after it runs
        from unified_analysis import finalize_cycle_journal
        finalize_cycle_journal(serialized, portfolio_id, transactions=[],
                               drops=[], incubating=incubating)
        if incubating and serialized.get("trace_id"):
            try:
                from evaluation_runtime import record_cycle_closed
                record_cycle_closed(
                    portfolio_id=portfolio_id,
                    trace_id=str(serialized["trace_id"]),
                    occurred_at=str(serialized.get("timestamp") or
                                    datetime.now().astimezone().isoformat()),
                    disposition="INCUBATING_RESEARCH",
                )
            except Exception as evaluation_exc:
                _diag.warning("EVALUATION TELEMETRY FAILURE for %s while closing an "
                              "incubating cycle: %s", portfolio_id, evaluation_exc)
    except Exception as e:
        _diag.warning("journal resolved-cycle commit for %s skipped: %s", portfolio_id, e)


def _plan_newer_than(portfolio_id: str, slot_file: Path) -> bool:
    """A Talk First plan approved after the cached result was written must get
    its own run, not the cached one. ``approved_at`` is stored to the second,
    so an approval in the same second as the slot write counts as newer."""
    try:
        from talk_plan import active_approved_at
        approved = active_approved_at(portfolio_id)
    except Exception as exc:
        _diag.error("analyze %s: could not check for a newer plan, using the "
                    "recent result: %s", portfolio_id, exc)
        return False
    return approved is not None and approved + 1.0 > slot_file.stat().st_mtime


def analyze(
    portfolio_id: str,
    mode: str = "full",
    force: bool = False,
    refresh_watchlist: bool = True,
    serializer=None,
) -> dict:
    """Run analysis for one portfolio+mode through the shared guarded path.

    Args:
        force: bypass the 60s result cache (never bypasses the lock).
        refresh_watchlist: pre-refresh a stale watchlist (--no-refresh in CLI).
        serializer: converts the result dict to JSON-safe form; defaults to
            api.deps.serialize so CLI and API produce identical slot files.

    Raises AnalyzeInProgress when another analyze holds the lock.
    """
    _validate_mode(mode)
    from portfolio_registry import get_portfolio_meta, RegistryError
    try:
        lifecycle = get_portfolio_meta(portfolio_id)
    except RegistryError as exc:
        raise LifecycleConflict(str(exc)) from exc
    if not lifecycle.in_rotation:
        raise LifecycleConflict(
            f"'{portfolio_id}' is {lifecycle.status}; only active or incubating desks can analyze"
        )
    if serializer is None:
        from serialization import serialize as serializer

    lock = _claim_analyze_lock(portfolio_id, mode)
    # Progress channel (Analysis Theater): activated only by the lock WINNER,
    # so a burst never fights over the progress file. Losers/cached callers
    # leave it untouched.
    from analysis_progress import activate as _progress_activate, deactivate as _progress_deactivate
    emitter, token = _progress_activate(portfolio_id, mode)
    try:
        # Cooldown cache — checked INSIDE the lock, so a burst of clicks gets
        # one fresh run and N-1 cached responses, never N Opus calls.
        if not force:
            f = slot_path(portfolio_id, mode)
            if (f.exists() and (time.time() - f.stat().st_mtime) < ANALYZE_COOLDOWN_SECONDS
                    and not _plan_newer_than(portfolio_id, f)):
                try:
                    with open(f) as fh:
                        cached_result = json.load(fh)
                    emitter.done(cached=True, trace_id=cached_result.get("trace_id"))
                    return cached_result
                except Exception as cache_exc:
                    # Unreadable cache → fall through to a fresh run.
                    _diag.warning("analyze %s: recent result unreadable, running "
                                  "fresh: %s", portfolio_id, cache_exc)

        if refresh_watchlist:
            from data_freshness import watchlist_is_stale, watchlist_age_seconds
            if watchlist_is_stale(portfolio_id):
                # Emits scan_started → scan_* → watchlist_refreshed (or
                # scan_failed; failure is non-fatal by existing policy).
                _refresh_watchlist_if_stale(portfolio_id)
            else:
                _age = watchlist_age_seconds(portfolio_id)
                emitter.stage("watchlist_fresh",
                              age_hours=None if _age is None else round(_age / 3600, 1))

        # Recovery first: cycles that executed but whose write-up failed are
        # retried before a new cycle can supersede them. Never blocks the
        # analysis — a still-failing record surfaces in the prompt as
        # UNRECONCILED CYCLES (ledger-derived, no model call).
        _retry_pending_finalizations(portfolio_id)

        from unified_analysis import run_unified_analysis
        result = run_unified_analysis(dry_run=True, portfolio_id=portfolio_id, mode=mode)
        serialized = serializer(result)
        with slot_guard(portfolio_id, mode):
            _record_superseded_slot(portfolio_id, mode)
            _write_slot(portfolio_id, mode, serialized)
            _clear_stale_decisions(portfolio_id, mode, serialized.get("trace_id"))
        emitter.stage("plan_ready", trace_id=serialized.get("trace_id"),
                      ai_mode=serialized.get("ai_mode"))
        _commit_resolved_cycle(portfolio_id, serialized)
        _summary = serialized.get("summary") or {}
        # Debrief tickets: the actual executable actions (approved + modified),
        # straight from the serialized result — ticker, size, price, stops.
        _actions = []
        try:
            for _bucket in ("approved", "modified"):
                for _a in serialized.get(_bucket) or []:
                    _orig = _a.get("original") or {}
                    _actions.append({
                        "ticker": _orig.get("ticker"),
                        "type": _orig.get("action_type"),
                        "shares": _a.get("modified_shares") or _orig.get("shares"),
                        "price": _orig.get("price"),
                        "stop": _orig.get("stop_loss"),
                        "target": _orig.get("take_profit"),
                        "reason": str(_orig.get("reason") or "")[:160],
                        "bucket": _bucket,
                    })
        except Exception as actions_exc:
            _diag.warning("analyze %s: progress action summary failed: %s",
                          portfolio_id, actions_exc)
            _actions = []
        emitter.done(
            trace_id=serialized.get("trace_id"),
            ai_mode=serialized.get("ai_mode"),
            proposed=_summary.get("total_proposed"),
            # Every accepted trade: approved as asked plus trimmed (counted apart since 2026-12-20).
            approved=(None if _summary.get("approved") is None
                      else int(_summary.get("approved") or 0) + int(_summary.get("modified") or 0)),
            vetoed=_summary.get("vetoed"),
            actions=_actions[:12],
        )
        return serialized
    except Exception as e:
        emitter.failed(str(e))
        raise
    finally:
        _progress_deactivate(token)
        lock.unlink(missing_ok=True)


def execute_slot(
    portfolio_id: str,
    mode: str = "full",
    selected_proposal_ids: Optional[list[str]] = None,
    serializer=None,
    allow_closed: bool = False,
    rejected: Optional[list[dict]] = None,
    expected_trace_id: Optional[str] = None,
    passed: Optional[list[str]] = None,
) -> dict:
    """Execute the pending analysis slot through the shared guarded path.

    Claims the slot by atomic rename (only one caller wins; losers get
    ExecuteConflict), applies the user's cherry-pick, executes, restores the
    slot on failure so a retry is possible.

    ``rejected`` (Control Room task 1.6) optionally enriches the operator's
    unchecked proposals with a reason: ``[{proposal_id, reason_code, note?}]``.
    It never changes WHICH proposals execute — that is still solely
    ``selected_proposal_ids`` — it only annotates the resulting audit drops
    (which keep the load-bearing ``dropped_at="user_unchecked"`` sentinel).
    Rejected ids must be disjoint from the selection (ValueError → HTTP 400)
    and present in the slot (ExecuteConflict → HTTP 409); reason codes come
    from REJECT_REASON_CODES.

    ``passed`` is a list of proposal ids the operator PASSED on: not executed,
    like any unselected proposal, but recorded for the operator only
    (``dropped_at="operator_passed"``). The PM is never told: the id is not a
    veto, so it stays out of the OPERATOR VETOES block and out of the
    cycle's journal reconciliation. Same rules as ``rejected``: needs a
    selection, disjoint from it and from ``rejected``, present in the slot.
    """
    _validate_mode(mode)
    if serializer is None:
        from serialization import serialize as serializer

    # Lifecycle is registry-authoritative and fail-closed. Only ACTIVE desks
    # can execute; incubation remains analyze-only and paused/retired desks are
    # frozen regardless of anything left in a config file.
    from portfolio_registry import get_portfolio_meta, RegistryError
    try:
        lifecycle = get_portfolio_meta(portfolio_id)
    except RegistryError as exc:
        raise ExecuteConflict(str(exc)) from exc
    if not lifecycle.can_execute:
        raise ExecuteConflict(
            f"'{portfolio_id}' is {lifecycle.status}; only active desks can execute."
        )

    analysis_file = slot_path(portfolio_id, mode)
    executing_file = executing_path(portfolio_id, mode)
    with slot_guard(portfolio_id, mode):
        if executing_file.exists():
            raise ExecuteConflict("Execute already in progress for this analysis.")
        if not analysis_file.exists():
            raise NoAnalysisToExecute(f"No analysis to execute for mode={mode}. Run analyze first.")
        if expected_trace_id is not None:
            current = json.loads(analysis_file.read_text())
            if not expected_trace_id or str(current.get("trace_id") or "") != expected_trace_id:
                raise ExecuteConflict("Approval belongs to a different analysis generation.")
        try:
            analysis_file.rename(executing_file)
        except FileNotFoundError:
            raise ExecuteConflict("Already executing or no analysis available.")

    claim_owned = True
    try:
        with open(executing_file) as f:
            last_analysis = json.load(f)

        # Every canonical action must have one unique immutable identity. A
        # stale/legacy slot without that contract is unsafe to cherry-pick and
        # must be re-analyzed rather than guessed at by ticker.
        actionable: list[tuple[str, dict, dict]] = []
        for bucket in ("approved", "modified"):
            for action in last_analysis.get(bucket, []):
                original = action.get("original", {}) or {}
                proposal_id = str(original.get("proposal_id") or "").strip()
                actionable.append((bucket, action, original))
                if not proposal_id:
                    raise ExecuteConflict(
                        "Pending analysis contains an action without a proposal ID; "
                        "re-run analyze before executing."
                    )
        proposal_ids = [
            str(original["proposal_id"]).strip()
            for _, _, original in actionable
        ]
        if len(proposal_ids) != len(set(proposal_ids)):
            raise ExecuteConflict(
                "Pending analysis contains duplicate proposal IDs; re-run analyze "
                "before executing."
            )

        normalized_selection = None
        if selected_proposal_ids is not None:
            normalized_selection = [
                str(proposal_id).strip() for proposal_id in selected_proposal_ids
            ]
            if any(not proposal_id for proposal_id in normalized_selection):
                raise ExecuteConflict("Selected proposal IDs cannot be blank.")
            unknown = set(normalized_selection).difference(proposal_ids)
            if unknown:
                raise ExecuteConflict(
                    "Selected proposal IDs are not present in the pending analysis: "
                    + ", ".join(sorted(unknown))
                )

        # Optional reject-with-reason annotations (task 1.6). Validated before
        # anything executes; any failure here restores the slot below.
        rejection_meta: dict[str, dict] = {}
        if rejected:
            if normalized_selection is None:
                raise ValueError(
                    "'rejected' requires selected_proposal_ids: with no "
                    "selection every proposal executes, so nothing can be "
                    "rejected."
                )
            selected_set = set(normalized_selection)
            for item in rejected:
                entry = item or {}
                rejected_id = str(entry.get("proposal_id") or "").strip()
                if not rejected_id:
                    raise ValueError("Rejected entries require a proposal_id.")
                reason_code = entry.get("reason_code")
                if reason_code not in REJECT_REASON_CODES:
                    raise ValueError(
                        f"Rejected entry for {rejected_id} requires reason_code "
                        f"in {list(REJECT_REASON_CODES)}"
                    )
                if rejected_id in selected_set:
                    raise ValueError(
                        "Rejected proposal IDs must be disjoint from "
                        f"selected_proposal_ids: {rejected_id}"
                    )
                if rejected_id not in proposal_ids:
                    raise ExecuteConflict(
                        "Rejected proposal IDs are not present in the pending "
                        f"analysis: {rejected_id}"
                    )
                meta: dict = {"reason_code": reason_code}
                note = entry.get("note")
                if note is not None and str(note):
                    meta["note"] = str(note)
                rejection_meta[rejected_id] = meta

        pass_ids: set[str] = set()
        if passed:
            if normalized_selection is None:
                raise ValueError(
                    "'passed' requires selected_proposal_ids: with no "
                    "selection every proposal executes, so nothing can be "
                    "passed."
                )
            for raw_id in passed:
                pass_id = str(raw_id or "").strip()
                if not pass_id:
                    raise ValueError("Passed proposal IDs cannot be blank.")
                if pass_id in set(normalized_selection):
                    raise ValueError(
                        "Passed proposal IDs must be disjoint from "
                        f"selected_proposal_ids: {pass_id}"
                    )
                if pass_id in rejection_meta:
                    raise ValueError(
                        f"Proposal {pass_id} cannot be both rejected and passed."
                    )
                if pass_id not in proposal_ids:
                    raise ExecuteConflict(
                        "Passed proposal IDs are not present in the pending "
                        f"analysis: {pass_id}"
                    )
                pass_ids.add(pass_id)

        # Cherry-pick filter: only execute the exact proposals the user
        # selected. Rejected ones stay visible as human audit drops.
        # Rejected ones are recorded as audit drops (human override must stay
        # visible in lineage/trace — Greg, 2026-06-23).
        user_rejected_proposals: list = []
        if normalized_selection is not None:
            selected = set(normalized_selection)
            for bucket in ("approved", "modified"):
                kept = []
                for a in last_analysis.get(bucket, []):
                    original = a.get("original", {}) or {}
                    ticker = original.get("ticker")
                    proposal_id = str(original.get("proposal_id") or "").strip()
                    if proposal_id in selected:
                        kept.append(a)
                    else:
                        rejected_record = {
                            "ticker": ticker,
                            "action_type": original.get("action_type"),
                            "shares": original.get("shares"),
                            "price": original.get("price"),
                            "proposal_id": original.get("proposal_id"),
                            "decision_bucket": bucket,
                        }
                        # Task 1.6: attach the operator's stated reason when
                        # one was supplied. Additive only — unannotated vetoes
                        # keep the exact legacy record shape.
                        rejected_record.update(rejection_meta.get(proposal_id, {}))
                        if proposal_id in pass_ids:
                            # Operator-only: recorded, never fed back to the PM.
                            rejected_record["operator_pass"] = True
                        user_rejected_proposals.append(rejected_record)
                last_analysis[bucket] = kept

        from unified_analysis import execute_approved_actions
        result = execute_approved_actions(
            last_analysis,
            portfolio_id=portfolio_id,
            user_rejected_proposals=user_rejected_proposals,
            allow_closed=allow_closed,
        )
        # RETRYABLE_FAILURE: the market gate returns normally rather than
        # raising, so the old unconditional unlink CONSUMED the analysis without
        # executing anything — the operator had to re-run a full analyze to get
        # a slot back. A blocked execute changes nothing, so the slot is
        # restored and the pending journal draft rides along with it.
        if result.get("blocked"):
            try:
                _return_claim(executing_file, analysis_file)
                claim_owned = False
                print("  ↩️  Execution blocked — analysis slot restored for retry")
            except OSError as restore_exc:
                print(f"[execute] Could not restore slot after block: {restore_exc}")
            return serializer(result)
        if result.get("retryable"):
            retryable_ids = {
                str(proposal_id).strip()
                for proposal_id in (result.get("retryable_proposal_ids") or [])
                if str(proposal_id).strip()
            }
            progress = result.pop("_execution_progress", None)
            if not retryable_ids or not isinstance(progress, dict):
                raise RuntimeError(
                    "retryable execution result omitted its retained proposal "
                    "identities or progress state"
                )
            for bucket in ("approved", "modified"):
                last_analysis[bucket] = [
                    action for action in (last_analysis.get(bucket) or [])
                    if str((action.get("original") or {}).get("proposal_id") or "").strip()
                    in retryable_ids
                ]
            retained = {
                str((action.get("original") or {}).get("proposal_id") or "").strip()
                for bucket in ("approved", "modified")
                for action in (last_analysis.get(bucket) or [])
            }
            if retained != retryable_ids:
                missing = sorted(retryable_ids.difference(retained))
                raise RuntimeError(
                    "retryable result referenced proposals absent from the claimed slot: "
                    + ", ".join(missing)
                )
            last_analysis["_execution_progress"] = progress
            last_analysis["retry_state"] = {
                "status": "RETRYABLE",
                "attempts": progress.get("attempts", 1),
                "completed": len(progress.get("completed_transactions") or []),
                "remaining": len(retryable_ids),
                "last_attempt_at": datetime.now().isoformat(timespec="seconds"),
                "message": result.get("message"),
            }
            _restore_retryable_slot(executing_file, analysis_file, last_analysis)
            claim_owned = False
            try:
                _retain_retryable_decisions(
                    portfolio_id,
                    mode,
                    str(last_analysis.get("trace_id") or ""),
                    retryable_ids,
                )
            except Exception as decisions_exc:
                _diag.warning("execute %s: retry decisions sidecar not pruned: %s",
                              portfolio_id, decisions_exc)
            print(
                f"  ↩️  Execution retryable — retained {len(retryable_ids)} "
                "unfilled proposal(s); completed fills cannot replay"
            )
            return serializer(result)
        with slot_guard(portfolio_id, mode):
            executing_file.unlink(missing_ok=True)
            claim_owned = False
        # Slot consumed → the operator's staged decisions are spent. (A blocked
        # or failed execute restores the slot above/below and keeps them.)
        try:
            clear_decisions(portfolio_id, mode, expected_trace_id=str(last_analysis.get("trace_id") or ""))
        except Exception as decisions_exc:
            _diag.warning("execute %s: decisions sidecar not cleared: %s",
                          portfolio_id, decisions_exc)
        return serializer(result)
    except Exception:
        # Restore the slot so the user can retry after fixing the issue
        try:
            if claim_owned:
                _return_claim(executing_file, analysis_file)
        except Exception as restore_exc:
            # The proposals stay claimed, so the operator cannot simply retry.
            _diag.error("execute %s: the analysis slot could not be restored after "
                        "a failed execute: %s", portfolio_id, restore_exc)
        raise


def discard_slot(
    portfolio_id: str,
    mode: str = "full",
    expected_trace_id: Optional[str] = None,
) -> dict:
    """Throw away the whole waiting batch. Nothing executes.

    Trade Review's "Discard Run". The batch leaves the pending slot and is
    kept, marked discarded, in ``discarded_runs/<trace_id>.json``. History is
    marked, never deleted:

      * the decision trace gets ``disposition = discarded`` (the same field a
        superseded cycle gets), so the run reads as abandoned, not awaiting;
      * the PM's journal draft rode in the slot's ``pending_journal`` and the
        journal only ever receives a draft after an execute, so a discarded
        run never reaches journal.md and later prompts cannot present its
        intended buys or sells as things that happened;
      * the operator's staged decisions for the run are cleared;
      * the OPERATOR VETOES block reads only execute-step drops, and a
        discard has none, so the PM is not told.

    The evaluation ledger is not touched: its cycle stays open, which the
    ledger allows (a closed disposition for discards does not exist yet).

    Raises NoAnalysisToExecute (nothing pending) or ExecuteConflict (an
    execute is running, or the batch is not the one the operator was looking
    at). ``expected_trace_id`` is required so a newer batch is never discarded
    by a stale screen.
    """
    _validate_mode(mode)
    if not expected_trace_id:
        raise ValueError("discard requires expected_trace_id")
    analysis_file = slot_path(portfolio_id, mode)
    executing_file = executing_path(portfolio_id, mode)
    with slot_guard(portfolio_id, mode):
        if executing_file.exists():
            raise ExecuteConflict("Execute in progress for this analysis; cannot discard it.")
        if not analysis_file.exists():
            raise NoAnalysisToExecute(f"No pending analysis to discard for mode={mode}.")
        slot = json.loads(analysis_file.read_text())
        trace_id = str(slot.get("trace_id") or "")
        if trace_id != expected_trace_id:
            raise ExecuteConflict("Discard belongs to a different analysis generation.")
        if slot.get("retry_state") or slot.get("_execution_progress"):
            raise ExecuteConflict(
                "Part of this batch has already executed; it cannot be discarded. "
                "Finish it from Trade Review."
            )

        archive_dir = analysis_file.parent / "discarded_runs"
        archive_dir.mkdir(exist_ok=True)
        archive_name = hashlib.sha256(trace_id.encode()).hexdigest()[:20]
        archive = archive_dir / f"{archive_name}-{mode}.json"
        discarded_at = datetime.now().isoformat(timespec="seconds")
        slot["discarded"] = {
            "at": discarded_at,
            "mode": mode,
            "note": "discarded by the operator before execution; the journal "
                    "draft was never committed",
        }
        tmp = archive.with_name(archive.name + ".tmp")
        try:
            tmp.write_text(json.dumps(slot))
            tmp.replace(archive)
        finally:
            tmp.unlink(missing_ok=True)
        analysis_file.unlink()

    try:
        clear_decisions(portfolio_id, mode, expected_trace_id=trace_id)
    except Exception as decisions_exc:
        _diag.warning("discard %s: decisions sidecar not cleared: %s",
                      portfolio_id, decisions_exc)
    try:
        from decision_trace import attach_disposition
        attach_disposition(
            portfolio_id, trace_id, "discarded",
            note=(f"the whole {mode} batch was discarded by the operator before "
                  f"execution; journal draft retained in discarded_runs and "
                  f"never committed"),
        )
    except Exception as trace_exc:
        _diag.warning("discard %s: trace disposition not recorded: %s",
                      portfolio_id, trace_exc)
    return {"discarded": True, "trace_id": trace_id, "mode": mode,
            "discarded_at": discarded_at}


# Cash/exposure limits accompanying a buy's non-ACCEPT outcome. They do not
# prove that a rejected sell caused the restriction; consumers must show the
# actual decision reason and use `shortfall` for a cash deficit.
_CASH_REASON_CODES = frozenset(
    {"INSUFFICIENT_CASH", "MAX_INVESTED_PCT", "MIN_CASH_PCT"}
)

# Operator reject-reason vocabulary (Control Room tasks 1.5/1.6). A reject is
# only recordable with one of these; free text goes in the optional note.
REJECT_REASON_CODES = ("THESIS_WEAK", "SIZE", "DATA_DOUBT", "TIMING", "OTHER")


def decisions_path(portfolio_id: str, mode: str = "full") -> Path:
    """The operator-decisions sidecar riding next to the pending slot."""
    _validate_mode(mode)
    suffix = {"full": "", "buys_only": ".buys", "sells_only": ".sells"}[mode]
    return PORTFOLIOS_DIR / portfolio_id / f".decisions{suffix}.json"


def _read_decisions_file(portfolio_id: str, mode: str) -> Optional[dict]:
    path = decisions_path(portfolio_id, mode)
    if not path.exists():
        return None
    try:
        with open(path) as fh:
            doc = json.load(fh)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError) as exc:
        # Unreadable sidecar == no recorded decisions.
        _diag.warning("decisions sidecar %s unreadable, treated as none: %s", path, exc)
        return None


def record_decisions(portfolio_id: str, decisions: dict, mode: str = "full") -> dict:
    with slot_guard(portfolio_id, mode):
        return _record_decisions_unlocked(portfolio_id, decisions, mode=mode)


def _record_decisions_unlocked(portfolio_id: str, decisions: dict, mode: str = "full") -> dict:
    """Persist operator tri-state decisions for the CURRENT pending slot.

    ``decisions`` maps proposal_id → entry. An entry is either None /
    ``{"decision": null}`` (delete → back to undecided) or
    ``{"decision": "accept"|"reject"|"pass", "reason_code"?, "note"?}``; a
    reject REQUIRES a reason_code from REJECT_REASON_CODES. A pass needs none:
    it is the operator's private "not this one" and is never shown to the PM. IDs must exist in the
    pending slot. Merges into the existing sidecar when its trace_id matches
    the slot; a stale sidecar (older slot generation) is replaced wholesale.
    Atomic tmp+replace write; survives restarts so market-closed decisions
    persist until commit (spec §3).

    Raises NoAnalysisToExecute (no pending slot) or ValueError (bad input).
    """
    _validate_mode(mode)
    if not isinstance(decisions, dict):
        raise ValueError("decisions must be an object of proposal_id -> entry")
    slot = pending_proposals(portfolio_id, mode)
    if slot is None:
        raise NoAnalysisToExecute(
            f"No pending analysis to record decisions against for mode={mode}."
        )
    trace_id = str(slot.get("trace_id") or "")
    valid_ids = {proposal_id for proposal_id, _ in _actionable_slot_entries(slot)}

    normalized: dict[str, Optional[dict]] = {}
    for raw_id, entry in decisions.items():
        proposal_id = str(raw_id).strip()
        if proposal_id not in valid_ids:
            raise ValueError(
                f"Proposal ID is not present in the pending analysis: {proposal_id}"
            )
        if entry is None:
            normalized[proposal_id] = None
            continue
        if not isinstance(entry, dict):
            raise ValueError(f"Decision entry for {proposal_id} must be an object")
        decision = entry.get("decision")
        if decision is None:
            normalized[proposal_id] = None  # decision:null deletes the key
            continue
        decision = str(decision).strip().lower()
        if decision not in ("accept", "reject", "pass"):
            raise ValueError(
                f"Decision for {proposal_id} must be 'accept', 'reject', "
                f"'pass', or null"
            )
        reason_code = entry.get("reason_code")
        if decision == "reject":
            if reason_code not in REJECT_REASON_CODES:
                raise ValueError(
                    f"Rejecting {proposal_id} requires reason_code in "
                    f"{list(REJECT_REASON_CODES)}"
                )
        elif reason_code is not None and reason_code not in REJECT_REASON_CODES:
            raise ValueError(
                f"Unknown reason_code for {proposal_id}: {reason_code!r}"
            )
        cell: dict = {"decision": decision}
        if reason_code is not None:
            cell["reason_code"] = reason_code
        note = entry.get("note")
        if note is not None and str(note):
            cell["note"] = str(note)
        normalized[proposal_id] = cell

    existing = _read_decisions_file(portfolio_id, mode)
    current: dict = {}
    if existing and str(existing.get("trace_id") or "") == trace_id:
        stored = existing.get("decisions")
        if isinstance(stored, dict):
            current = dict(stored)

    for proposal_id, cell in normalized.items():
        if cell is None:
            current.pop(proposal_id, None)
        else:
            current[proposal_id] = cell

    doc = {
        "trace_id": trace_id,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "decisions": current,
    }
    path = decisions_path(portfolio_id, mode)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w") as fh:
            json.dump(doc, fh)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return doc


@_serialized_slot
def read_decisions(portfolio_id: str, mode: str = "full") -> dict:
    """{trace_id, decisions} for the CURRENT pending slot; empty when there is
    no slot or the sidecar belongs to an older slot generation."""
    _validate_mode(mode)
    slot = pending_proposals(portfolio_id, mode)
    trace_id = str(slot.get("trace_id") or "") if slot else None
    existing = _read_decisions_file(portfolio_id, mode)
    if (
        slot is None
        or existing is None
        or str(existing.get("trace_id") or "") != (trace_id or "")
    ):
        return {"trace_id": trace_id, "decisions": {}}
    stored = existing.get("decisions")
    return {
        "trace_id": trace_id,
        "decisions": stored if isinstance(stored, dict) else {},
    }


@_serialized_slot
def clear_decisions(portfolio_id: str, mode: str = "full", expected_trace_id: Optional[str] = None) -> None:
    """Remove the sidecar (slot consumed or superseded)."""
    if expected_trace_id is not None:
        existing = _read_decisions_file(portfolio_id, mode)
        if not existing or str(existing.get("trace_id") or "") != expected_trace_id:
            return

    decisions_path(portfolio_id, mode).unlink(missing_ok=True)


@_serialized_slot
def _clear_stale_decisions(portfolio_id: str, mode: str, new_trace_id) -> None:
    """Drop a sidecar left over from a previous slot generation. Never raises —
    decision hygiene must not break an analyze."""
    try:
        existing = _read_decisions_file(portfolio_id, mode)
        if existing is None:
            return
        if str(existing.get("trace_id") or "") != str(new_trace_id or ""):
            clear_decisions(portfolio_id, mode)
    except Exception as e:
        _diag.warning("decisions stale-sidecar cleanup for %s skipped: %s", portfolio_id, e)


def _actionable_slot_entries(slot: dict) -> list[tuple[str, dict]]:
    """(proposal_id, action) pairs from approved+modified, order-preserving.

    Enforces the same slot-integrity contract as execute_slot: every canonical
    action carries one unique immutable proposal identity, or the slot is
    unsafe to cherry-pick and must be re-analyzed.
    """
    actionable: list[tuple[str, dict]] = []
    for bucket in ("approved", "modified"):
        for action in slot.get(bucket) or []:
            original = action.get("original", {}) or {}
            proposal_id = str(original.get("proposal_id") or "").strip()
            if not proposal_id:
                raise ExecuteConflict(
                    "Pending analysis contains an action without a proposal ID; "
                    "re-run analyze before executing."
                )
            actionable.append((proposal_id, action))
    ids = [proposal_id for proposal_id, _ in actionable]
    if len(ids) != len(set(ids)):
        raise ExecuteConflict(
            "Pending analysis contains duplicate proposal IDs; re-run analyze "
            "before executing."
        )
    return actionable


def _preview_price_snapshot(state, context: dict):
    """Restore analysis marks without changing holdings, cash, or live books.

    Existing slots record unrounded position weights and total equity, which
    preserve their decision-time market values. Never combine those values
    with a subsequently traded book. Old slots without a snapshot retain the
    existing persisted-book preview behavior.
    """
    from pandas_compat import set_cell
    if not {"positions", "cash", "total_equity"}.issubset(context):
        return state, "persisted"
    try:
        equity = float(context["total_equity"])
        cash = float(context["cash"])
        if not math.isfinite(equity) or equity <= 0 or not math.isfinite(cash):
            raise ValueError("invalid snapshot equity/cash")
        rows = context["positions"]
        snapshot = {str(row["ticker"]): row for row in rows}
        held = dict(zip(state.positions["ticker"], state.positions["shares"]))
        if (
            len(snapshot) != len(rows)
            or set(snapshot) != set(held)
            or not math.isclose(cash, float(state.cash), abs_tol=0.01, rel_tol=0)
            or any(float(snapshot[t]["shares"]) != float(shares)
                   for t, shares in held.items())
        ):
            raise ExecuteConflict("Portfolio holdings or cash changed since analysis. Run Analyze again before reviewing this batch.")
        frame = state.positions.copy(deep=True)
        for index, row in frame.iterrows():
            value = equity * float(snapshot[row["ticker"]]["weight"]) / 100
            shares = float(row["shares"])
            if not math.isfinite(value) or value <= 0 or shares <= 0:
                raise ValueError("invalid snapshot position value")
            set_cell(frame, index, "current_price", value / shares)
            set_cell(frame, index, "market_value", value)
        positions_value = float(frame["market_value"].sum())
        if not math.isclose(positions_value + cash, equity, abs_tol=0.05, rel_tol=0):
            raise ValueError("snapshot values do not reconcile")
        return replace(state, positions=frame, positions_value=positions_value,
                       total_equity=equity), "analysis_snapshot"
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ExecuteConflict("Analysis price snapshot is invalid. Run Analyze again before reviewing this batch.") from exc


def preview_slot(
    portfolio_id: str,
    accepted_proposal_ids: list[str],
    mode: str = "full",
) -> dict:
    """Engine-truth feasibility for an operator-selected subset. Read-only:
    loads the pending slot WITHOUT claiming it, loads state without live
    prices, runs portfolio_constraint_bridge.apply_constraints on the accepted
    subset.

    Semantics (spec §3 / plan task 1.4):
      * Sells are sequenced first by the engine; buys draw on the raised cash
        in proposal order — identical math to the execute-time recheck.
      * ``feasible`` is True only when every accepted BUY is fully ACCEPTed at
        its requested shares (the console never arms a batch the engine would
        shrink). Per the frozen contract this is a BUY-side gate only.
      * ``dependent_buys`` names accepted buys whose outcome is not ACCEPT for
        a cash/exposure reason; this does not imply a rejected funding sell.
      * ``shortfall`` = max(0, -(cash_now + proceeds - cost)), i.e. the cash
        hole BEFORE the engine caps buys down; ``cash_after`` is the engine's
        post-cap final book cash.
      * Proposal prices are decision-time prices. ``book_prices`` identifies
        whether holdings use the analysis snapshot or persisted current book.
        Both are provisional until execute revalidates live.
      * Never claims/renames the slot, never writes, never fetches prices.

    Raises NoAnalysisToExecute (no slot), ExecuteConflict (slot integrity),
    ValueError (unknown/blank accepted IDs).
    """
    _validate_mode(mode)
    slot = pending_proposals(portfolio_id, mode)
    if slot is None:
        raise NoAnalysisToExecute(
            f"No analysis to preview for mode={mode}. Run analyze first."
        )

    actionable = _actionable_slot_entries(slot)
    slot_ids = [proposal_id for proposal_id, _ in actionable]

    normalized = [str(p).strip() for p in (accepted_proposal_ids or [])]
    if any(not p for p in normalized):
        raise ValueError("Accepted proposal IDs cannot be blank.")
    unknown = set(normalized).difference(slot_ids)
    if unknown:
        raise ValueError(
            "Accepted proposal IDs are not present in the pending analysis: "
            + ", ".join(sorted(unknown))
        )
    accepted_set = set(normalized)

    from unified_analysis import _normalize_reviewed_action
    accepted_actions = [
        _normalize_reviewed_action(action)
        for proposal_id, action in actionable
        if proposal_id in accepted_set
    ]

    from portfolio_state import load_portfolio_state
    from data_files import load_config
    from portfolio_config import constraint_policy_from_config
    from portfolio_constraint_bridge import apply_constraints

    # NEVER fetch_prices=True here — preview must be zero-network.
    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    if (slot.get("retry_state") or {}).get("completed", 0):
        # Partial fills deliberately changed the book; their retained proposals
        # must be checked against the remaining positions and realized cash.
        book_prices = "persisted"
    else:
        state, book_prices = _preview_price_snapshot(state, slot.get("portfolio_context") or {})
    policy = constraint_policy_from_config(load_config(portfolio_id) or {})
    sector_map = (slot.get("portfolio_context") or {}).get("sector_map") or {}

    application = apply_constraints(
        policy=policy,
        state=state,
        actions=accepted_actions,
        sector_map=sector_map,
        execution_recheck=False,
    )
    report = application.report

    decisions: list[dict] = []
    proceeds = 0.0
    cost = 0.0
    dependent_buys: list[str] = []
    feasible = True
    for decision in report.decisions:
        action_type = str(
            getattr(decision.proposal.action, "value", decision.proposal.action)
        )
        reason_codes = [reason.value for reason in decision.reason_codes]
        decisions.append({
            "proposal_id": decision.proposal.proposal_id,
            "ticker": decision.proposal.ticker,
            "action_type": action_type,
            "requested_shares": decision.requested_shares,
            "authorized_shares": decision.authorized_shares,
            "outcome": decision.outcome.value,
            "reason_codes": reason_codes,
        })
        price = float(decision.proposal.price)
        if action_type == "SELL":
            proceeds += decision.authorized_shares * price
        elif action_type == "BUY":
            cost += decision.requested_shares * price
            if decision.outcome.value != "ACCEPT":
                feasible = False
                if any(code in _CASH_REASON_CODES for code in reason_codes):
                    dependent_buys.append(str(decision.proposal.ticker))

    cash_now = float(state.cash)
    cash_after_pre_cap = cash_now + proceeds - cost
    return {
        "feasible": feasible,
        "cash_now": round(cash_now, 2),
        "proceeds": round(proceeds, 2),
        "cost": round(cost, 2),
        "cash_after": round(float(report.final_book.cash), 2),
        "shortfall": round(max(0.0, -cash_after_pre_cap), 2),
        "decisions": decisions,
        "dependent_buys": dependent_buys,
        "constraint_source": "portfolio_constraints.evaluate",
        "trace_id": slot.get("trace_id"),
        "mode": mode,
        "prices": "decision_time",
        "book_prices": book_prices,
    }


def pending_proposals(portfolio_id: str, mode: str = "full") -> Optional[dict]:
    """Read the pending slot (None if absent/unreadable). Used by status/approve."""
    f = slot_path(portfolio_id, mode)
    if not f.exists():
        return None
    try:
        with open(f) as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        _diag.warning("pending slot %s unreadable, treated as none: %s", f, exc)
        return None
