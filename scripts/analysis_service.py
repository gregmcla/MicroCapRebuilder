#!/usr/bin/env python3
"""
Shared analyze/execute service — the ONE path all surfaces call.

P1 of the 2026-07-05 true-north roadmap. Before this module, the dashboard
(API route), Telegram, cron, and the CLI each took slightly different paths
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
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PORTFOLIOS_DIR = DATA_DIR / "portfolios"

VALID_MODES = ("full", "buys_only", "sells_only")

ANALYZE_COOLDOWN_SECONDS = 60
# A crashed analyze must not brick the button: locks older than this are
# stolen. Generous vs the observed worst case (cold scan + Opus ≈ 5-6 min).
ANALYZE_LOCK_STALE_SECONDS = 15 * 60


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
            if age > ANALYZE_LOCK_STALE_SECONDS and attempt == 1:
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
        print(f"[analyze] watchlist refresh failed (continuing on existing): {e}")
        emit_stage("scan_failed", error=str(e)[:200])
        return False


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
            print("  [evaluation] EVALUATION TELEMETRY FAILURE while marking "
                  f"superseded cycle (non-fatal): {evaluation_exc}")
    except Exception as e:
        print(f"  [journal] supersede bookkeeping skipped (non-fatal): {e}")


def _retry_pending_finalizations(portfolio_id: str) -> None:
    """Drain outstanding journal finalizations, oldest-first. Never fatal."""
    try:
        from journal_finalizer import finalize_pending
        summary = finalize_pending(portfolio_id)
        if summary.get("committed"):
            print(f"  [journal] recovered {summary['committed']} pending "
                  f"finalization(s)")
        if summary.get("blocked"):
            print(f"  [journal] finalization still blocked at "
                  f"{summary['blocked']} — analysis continues; the PM will see "
                  f"UNRECONCILED CYCLES instead")
    except Exception as e:
        print(f"  [journal] pending finalization retry skipped (non-fatal): {e}")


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
                print("  [evaluation] EVALUATION TELEMETRY FAILURE while closing "
                      f"incubating cycle (non-fatal): {evaluation_exc}")
    except Exception as e:
        print(f"  [journal] resolved-cycle commit skipped (non-fatal): {e}")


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
            if f.exists() and (time.time() - f.stat().st_mtime) < ANALYZE_COOLDOWN_SECONDS:
                try:
                    with open(f) as fh:
                        cached_result = json.load(fh)
                    emitter.done(cached=True)
                    return cached_result
                except Exception:
                    pass  # unreadable cache → fall through to fresh run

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
        _record_superseded_slot(portfolio_id, mode)
        _write_slot(portfolio_id, mode, serialized)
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
        except Exception:
            _actions = []
        emitter.done(
            ai_mode=serialized.get("ai_mode"),
            proposed=_summary.get("total_proposed"),
            approved=_summary.get("approved"),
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
) -> dict:
    """Execute the pending analysis slot through the shared guarded path.

    Claims the slot by atomic rename (only one caller wins; losers get
    ExecuteConflict), applies the user's cherry-pick, executes, restores the
    slot on failure so a retry is possible.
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
    if not analysis_file.exists():
        # Distinguish "someone else is executing right now" (409) from
        # "there's genuinely nothing to execute" (400) — a double-click's
        # loser must see a conflict, not a missing analysis.
        if executing_path(portfolio_id, mode).exists():
            raise ExecuteConflict("Execute already in progress for this analysis.")
        raise NoAnalysisToExecute(f"No analysis to execute for mode={mode}. Run analyze first.")

    executing_file = executing_path(portfolio_id, mode)
    try:
        analysis_file.rename(executing_file)
    except FileNotFoundError:
        raise ExecuteConflict("Already executing or no analysis available.")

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
                        user_rejected_proposals.append({
                            "ticker": ticker,
                            "action_type": original.get("action_type"),
                            "shares": original.get("shares"),
                            "price": original.get("price"),
                            "proposal_id": original.get("proposal_id"),
                            "decision_bucket": bucket,
                        })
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
                executing_file.rename(analysis_file)
                print("  ↩️  Execution blocked — analysis slot restored for retry")
            except OSError as restore_exc:
                print(f"[execute] Could not restore slot after block: {restore_exc}")
            return serializer(result)
        executing_file.unlink(missing_ok=True)
        return serializer(result)
    except Exception:
        # Restore the slot so the user can retry after fixing the issue
        try:
            executing_file.rename(analysis_file)
        except Exception as restore_exc:
            print(f"[execute] Could not restore analysis file after failure: {restore_exc}")
        raise


def pending_proposals(portfolio_id: str, mode: str = "full") -> Optional[dict]:
    """Read the pending slot (None if absent/unreadable). Used by status/approve."""
    f = slot_path(portfolio_id, mode)
    if not f.exists():
        return None
    try:
        with open(f) as fh:
            return json.load(fh)
    except Exception:
        return None
