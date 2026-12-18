#!/usr/bin/env python3
"""The Scan Contract — a scan self-reports health, mechanically and out loud.

Motivating incident (2026-07-23). max scanned at 24% coverage, lost 56% of its
board, and `.scan_health.json` reported `degraded: false`. All four legacy
degradation criteria (discovery_error, a 10% fossil-guard heuristic,
`universe < min_healthy_universe`, `total_active < 30`) were structurally blind
to PARTIAL coverage loss — the failure mode MCR actually has under throttling.
And the record was written only at the END, so a killed scan left no trace and
`/scan/status` reverted to "idle" — a dead scan read as "nothing wrong."

This module is the single writer of `data/portfolios/{id}/.scan_health.json`
and the append-only `.scan_health_history.jsonl`. It writes at START (so a
hung/killed scan is a visible `status: running` with a deadline, not silence),
carries the REAL bars coverage the scan already computes and used to discard,
and rules on a set of mechanical gates:

  G1  bars coverage   below an absolute floor, OR far below this desk's own
                      trailing-median coverage
  G2  scored ratio    far below this desk's trailing-median scored ratio
  G3  board delta     the active board swung more than the allowed fraction
  G4  wall clock      the scan exceeded its time budget
  G6  thread delta    the download-thread leak returned (end-start threads,
                      not counting the API's request workers)

(G5, the heartbeat-gap liveness check, is `is_stalled()` — a runtime probe for
`mcr doctor` and the watchdog, not a finish-time gate.)

Calibration note: the absolute coverage floor is deliberately LOW (0.30). MCR
runs chronically throttled at ~50% coverage today, so a 0.70 floor would mark
every scan degraded and freeze every board until the Phase 3 store lands. The
PRIMARY signal is the RELATIVE gate — a scan far below this desk's own norm —
which catches the morning collapse (24% vs a ~50% median) while passing a normal
54% scan. The floor is only a catastrophe backstop for desks with no history.

Thresholds are per-desk overridable via `config["scan_contract"]`.
"""
import json
import os
import statistics
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

STATUS_RUNNING = "running"
STATUS_HEALTHY = "healthy"
STATUS_DEGRADED = "degraded"
_SERVER_WORKER_PREFIX = "AnyIO worker thread"
# The mandate gate's full-pass thread and its judging workers (scripts/mandate_gate.py).
# A pass started from the API can overlap an in-API scan; both end on their own.
_MANDATE_THREAD_PREFIX = "mandate-"
STATUS_ABORTED = "aborted"

DEFAULTS = {
    "budget_seconds": 240,        # G4 wall-clock budget per desk
    "coverage_abs_floor": 0.30,   # G1 catastrophe backstop (no-history desks)
    "coverage_rel_factor": 0.60,  # G1 primary: fail below 0.60 x trailing median
    "scored_rel_factor": 0.50,    # G2: fail below 0.50 x trailing median
    "board_delta_max": 0.25,      # G3: max |board_after-board_before|/board_before
    "thread_delta_max": 8,        # G6: max end-start threads (the leak returning)
    "stall_gap_seconds": 120,     # G5/is_stalled: max silence while running
    "history_window": 5,          # trailing-median window
}


def minimum_healthy_board(config: Optional[dict] = None) -> int:
    """Desk-aware minimum candidate bench for the thin-board safety gate.

    Thirty remains the fleet default. Concentrated mandates with fewer than 15
    allowed positions need a bench at least twice their investable capacity,
    with an absolute floor of 10. This keeps the gate meaningful without making
    an 86-name, five-position mandate permanently incapable of a healthy scan.
    """
    config = config or {}
    explicit = (config.get("scan_contract") or {}).get("min_healthy_board")
    if isinstance(explicit, int) and explicit > 0:
        return explicit
    max_positions = config.get("max_positions")
    if isinstance(max_positions, int) and max_positions > 0:
        return min(30, max(10, max_positions * 2))
    return 30

# Back-compat: data_freshness + the dashboard read these existing keys; keep them.
_COMPAT_KEYS = ("universe", "survivors", "candidates", "watchlist_active",
                "degraded", "reasons", "full_universe", "at")


# ── paths ──────────────────────────────────────────────────────────────────────

def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _path(portfolio_id: str) -> Path:
    return _data_dir() / "portfolios" / portfolio_id / ".scan_health.json"


def history_path(portfolio_id: str) -> Path:
    return _data_dir() / "portfolios" / portfolio_id / ".scan_health_history.jsonl"


def _contract_cfg(config: Optional[dict]) -> dict:
    cfg = dict(DEFAULTS)
    if config:
        override = config.get("scan_contract") or {}
        for k, v in override.items():
            if k in DEFAULTS and v is not None:
                cfg[k] = v
    return cfg


def _now(now: Optional[datetime]) -> datetime:
    # Callers in tests pass a fixed `now`; production passes None. datetime.now()
    # is intentional here (this is I/O-time state, never replayed).
    return now if now is not None else datetime.now()


def _write(portfolio_id: str, health: dict) -> None:
    p = _path(portfolio_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Mirror the verdict onto the legacy `at` key some readers expect.
    health.setdefault("at", health.get("finished_at") or health.get("started_at"))
    tmp = p.with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(health, default=str))
        tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)


def read(portfolio_id: str) -> Optional[dict]:
    p = _path(portfolio_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def recovery_reason(portfolio_id: str, thin_board: Optional[int] = None):
    """Reason a CLI/cron scan should bypass rotation for one recovery run."""
    health = read(portfolio_id) or {}
    status = health.get("status") or (
        STATUS_DEGRADED if health.get("degraded") else None)
    if status in {STATUS_DEGRADED, STATUS_ABORTED, STATUS_RUNNING} or health.get("degraded"):
        return f"previous scan status is {status or 'degraded'}"
    board = health.get("watchlist_active")
    if board is None:
        board = health.get("board_after")
    if thin_board is None:
        try:
            from data_files import load_config
            thin_board = minimum_healthy_board(load_config(portfolio_id))
        except Exception:
            thin_board = minimum_healthy_board()
    if isinstance(board, int) and board < thin_board:
        return f"previous board is thin ({board} < {thin_board})"
    return False


# ── lifecycle ──────────────────────────────────────────────────────────────────

def _scan_thread_count() -> int:
    """Live threads, leaving out the API's request workers.

    A scan started from the API (a settings save, the Scan button) runs inside
    the server process, whose request pool grows with ordinary dashboard traffic
    and after every restart. Those workers are not download threads, so counting
    them flagged healthy scans as a leak (MAX2, 2026-11-06: 3 to 13 on an API
    that had just restarted). Anything else that outlives a scan still counts.
    The mandate gate's threads (`mandate-pass-*`, `mandate-judge*`) are left out
    too: a full pass can overlap a scan inside the API process.
    """
    return sum(1 for t in threading.enumerate()
               if not t.name.startswith((_SERVER_WORKER_PREFIX, _MANDATE_THREAD_PREFIX)))


def begin(portfolio_id: str, universe_intended: int, board_before: Optional[int],
          config: Optional[dict] = None, pid: Optional[int] = None,
          now: Optional[datetime] = None) -> dict:
    """Write the start-of-scan record. A scan that never calls finish() leaves
    status=running with a deadline — visibly unfinished, never 'idle'."""
    cfg = _contract_cfg(config)
    t = _now(now)
    health = {
        "status": STATUS_RUNNING,
        "portfolio_id": portfolio_id,
        "pid": pid if pid is not None else os.getpid(),
        "started_at": t.isoformat(timespec="seconds"),
        "heartbeat_at": t.isoformat(timespec="seconds"),
        "deadline_at": (t + timedelta(seconds=cfg["budget_seconds"])).isoformat(timespec="seconds"),
        "finished_at": None,
        "stage": "starting",
        "budget_seconds": cfg["budget_seconds"],
        "universe": int(universe_intended),
        "board_before": board_before,
        "thread_start": _scan_thread_count(),
        "bars_covered": None,
        "scored": None,
        "survivors": None,
        "candidates": None,
        "watchlist_active": None,
        "degraded": False,
        "reasons": [],
    }
    _write(portfolio_id, health)
    return health


def heartbeat(portfolio_id: str, stage: str, now: Optional[datetime] = None, **fields) -> None:
    """Update the liveness stamp and current stage, merging any known counts."""
    health = read(portfolio_id)
    if not health:
        return
    health["heartbeat_at"] = _now(now).isoformat(timespec="seconds")
    health["stage"] = stage
    for k, v in fields.items():
        if v is not None:
            health[k] = v
    _write(portfolio_id, health)


def record_screener_names(portfolio_id: str, names: dict) -> bool:
    """Put the screen's name translations and misses on the RUNNING scan's
    record (key `screener_names`: ``{"translated", "unmatched", "sector_added"}``).

    Operator information only; finish() keeps the key. A screen run outside a
    scan (no record, or a finished one) records nothing, so a finished scan's
    record is never rewritten. Returns whether it was written.
    """
    health = read(portfolio_id)
    if not health or health.get("status") != STATUS_RUNNING:
        return False
    health["screener_names"] = {
        "translated": list(names.get("translated") or []),
        "unmatched": list(names.get("unmatched") or []),
        "sector_added": list(names.get("sector_added") or []),
    }
    _write(portfolio_id, health)
    return True


def finish(portfolio_id: str, config: Optional[dict] = None,
           now: Optional[datetime] = None, extra_reasons: Optional[list] = None,
           **final_fields) -> dict:
    """Merge final counts, evaluate the gates, write the verdict, append history.

    final_fields typically: bars_covered, scored, survivors, candidates,
    board_after, full_universe. extra_reasons folds in the legacy degradation
    signals (discovery_error, fossil-guard, thin board) so nothing regresses —
    any non-empty reason, gate or legacy, means degraded.
    """
    cfg = _contract_cfg(config)
    health = read(portfolio_id) or {"portfolio_id": portfolio_id}
    for k, v in final_fields.items():
        if v is not None:
            health[k] = v
    # board_after mirrors the legacy watchlist_active key.
    if "board_after" in final_fields and final_fields["board_after"] is not None:
        health["watchlist_active"] = final_fields["board_after"]
    elif health.get("watchlist_active") is not None:
        health.setdefault("board_after", health["watchlist_active"])

    t = _now(now)
    health["finished_at"] = t.isoformat(timespec="seconds")
    started = _parse(health.get("started_at"))
    elapsed = (t - started).total_seconds() if started else float(final_fields.get("elapsed_seconds") or 0)
    health["elapsed_seconds"] = round(elapsed, 1)
    health["thread_end"] = _scan_thread_count()
    if health.get("thread_start") is not None:
        health["thread_delta"] = health["thread_end"] - health["thread_start"]
    else:
        health.setdefault("thread_delta", 0)

    medians = trailing_medians(portfolio_id, n=cfg["history_window"])
    status, reasons = evaluate_gates(health, medians, cfg, elapsed=elapsed)
    for r in (extra_reasons or []):
        if r and r not in reasons:
            reasons.append(r)
    if reasons:
        status = STATUS_DEGRADED
    health["status"] = status
    health["degraded"] = (status == STATUS_DEGRADED)
    health["reasons"] = reasons
    if health.get("universe"):
        health["bars_coverage_pct"] = round(
            (health.get("bars_covered") or 0) / health["universe"], 4)

    _write(portfolio_id, health)
    _append_history(portfolio_id, health)
    return health


def abort(portfolio_id: str, reason: str, now: Optional[datetime] = None) -> None:
    """Mark a scan aborted (e.g. budget blown, exception) — a terminal, honest
    state distinct from a silent 'running' that never finished."""
    health = read(portfolio_id) or {"portfolio_id": portfolio_id}
    health["status"] = STATUS_ABORTED
    health["finished_at"] = _now(now).isoformat(timespec="seconds")
    health["degraded"] = True
    health["reasons"] = list(health.get("reasons") or []) + [f"aborted: {reason}"]
    _write(portfolio_id, health)
    _append_history(portfolio_id, health)


# ── gates ──────────────────────────────────────────────────────────────────────

def evaluate_gates(health: dict, medians: dict, cfg: dict, elapsed: float):
    """Return (status, reasons). Pure — no I/O, so it's trivially testable with
    real incident numbers."""
    reasons = []
    universe = health.get("universe") or 0
    cov = health.get("bars_covered")
    scored = health.get("scored")

    # G1 — bars coverage.
    if universe > 0 and cov is not None:
        cov_pct = cov / universe
        if cov_pct < cfg["coverage_abs_floor"]:
            reasons.append(
                f"coverage {cov_pct:.0%} below absolute floor {cfg['coverage_abs_floor']:.0%} "
                f"({cov}/{universe})")
        med = medians.get("coverage_pct")
        if med and cov_pct < cfg["coverage_rel_factor"] * med:
            reasons.append(
                f"coverage {cov_pct:.0%} far below this desk's median {med:.0%} "
                f"(< {cfg['coverage_rel_factor']:.0%} x median)")

    # G2 — scored ratio vs this desk's norm.
    if universe > 0 and scored is not None:
        scored_ratio = scored / universe
        med_s = medians.get("scored_ratio")
        if med_s and scored_ratio < cfg["scored_rel_factor"] * med_s:
            reasons.append(
                f"scored {scored_ratio:.0%} far below this desk's median {med_s:.0%}")

    # G3 — board delta.
    before = health.get("board_before")
    after = health.get("board_after")
    if isinstance(before, int) and before > 0 and isinstance(after, int):
        delta = abs(after - before) / before
        if delta > cfg["board_delta_max"] and not health.get("force_rebuild"):
            reasons.append(
                f"board swung {delta:.0%} ({before} -> {after}) > "
                f"{cfg['board_delta_max']:.0%} allowed")

    # G4 — wall-clock budget.
    if elapsed > cfg["budget_seconds"]:
        reasons.append(
            f"wall clock {elapsed:.0f}s over budget {cfg['budget_seconds']}s")

    # G6 — thread leak.
    td = health.get("thread_delta")
    if isinstance(td, int) and td > cfg["thread_delta_max"]:
        reasons.append(
            f"thread leak: +{td} threads (> {cfg['thread_delta_max']}) — download leak returned")

    return (STATUS_DEGRADED if reasons else STATUS_HEALTHY), reasons


def coverage_degraded(portfolio_id: str, config: Optional[dict] = None):
    """Reason string if the CURRENT scan's bars coverage fails G1, else False.

    Read after the discovery pass and BEFORE the destructive rebuild, so the
    board can be preserved on a partial-coverage scan — the failure mode the
    legacy 10% fossil-guard heuristic is blind to (2026-07-23: max 24% coverage,
    board 495->220, degraded:false). Same G1 logic as evaluate_gates: absolute
    floor OR far below this desk's trailing-median coverage.
    """
    cfg = _contract_cfg(config)
    h = read(portfolio_id) or {}
    universe = h.get("universe") or 0
    cov = h.get("bars_covered")
    if universe <= 0 or cov is None:
        return False
    cov_pct = cov / universe
    if cov_pct < cfg["coverage_abs_floor"]:
        return (f"coverage {cov_pct:.0%} below absolute floor "
                f"{cfg['coverage_abs_floor']:.0%} ({cov}/{universe})")
    med = trailing_medians(portfolio_id, cfg["history_window"]).get("coverage_pct")
    if med and cov_pct < cfg["coverage_rel_factor"] * med:
        return (f"coverage {cov_pct:.0%} far below this desk's median {med:.0%}")
    return False


def is_stalled(health: Optional[dict], now: Optional[datetime] = None,
               gap_seconds: int = 120):
    """True/reason if a running scan has been silent past the gap. G5 liveness —
    used by `mcr doctor` and (later) the watchdog to tell busy from wedged."""
    if not health or health.get("status") != STATUS_RUNNING:
        return False
    hb = _parse(health.get("heartbeat_at"))
    if not hb:
        return False
    gap = (_now(now) - hb).total_seconds()
    if gap > gap_seconds:
        return f"no heartbeat for {gap:.0f}s (stage={health.get('stage')})"
    return False


# ── history / trailing medians ─────────────────────────────────────────────────

def _append_history(portfolio_id: str, health: dict) -> None:
    row = {
        "finished_at": health.get("finished_at"),
        "status": health.get("status"),
        "universe": health.get("universe"),
        "bars_covered": health.get("bars_covered"),
        "scored": health.get("scored"),
        "survivors": health.get("survivors"),
        "candidates": health.get("candidates"),
        "board_after": health.get("board_after") or health.get("watchlist_active"),
        "elapsed_seconds": health.get("elapsed_seconds"),
        "degraded": health.get("degraded"),
        "warnings": list(health.get("warnings") or []),
        "degraded_survivors": health.get("degraded_survivors"),
        "eligible_candidates": health.get("eligible_candidates"),
        "planned_board": health.get("planned_board"),
        # Stage 3. NULL, never 0.0, when this run did not measure coverage —
        # a flag-off run, a `run_discovery=False` run, an abort. Writing 0.0
        # would drag the trailing baseline toward zero and quietly disarm the
        # relative gate for every later run; `trailing_metadata_coverage`
        # therefore skips nulls rather than counting them.
        "metadata_classified_pct": health.get("metadata_classified_pct"),
    }
    # Only a desk with the mandate gate on carries this key, so every other
    # desk's history rows stay byte-identical to what they were.
    if health.get("mandate") is not None:
        row["mandate"] = health["mandate"]
    hp = history_path(portfolio_id)
    hp.parent.mkdir(parents=True, exist_ok=True)
    try:
        with hp.open("a") as f:
            f.write(json.dumps(row, default=str) + "\n")
    except OSError:
        pass  # history is best-effort; never fail a scan on it


def trailing_medians(portfolio_id: str, n: int = 5) -> dict:
    """Median coverage_pct and scored_ratio over the last n HEALTHY scans.

    Healthy-only: a degraded scan (e.g. this morning's 24%) must not drag the
    baseline down and thereby make the NEXT degraded scan look normal."""
    hp = history_path(portfolio_id)
    if not hp.exists():
        return {}
    healthy = []
    try:
        for line in hp.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("degraded"):
                continue
            u = r.get("universe") or 0
            if u <= 0:
                continue
            healthy.append(r)
    except OSError:
        return {}
    healthy = healthy[-n:]
    if not healthy:
        return {}
    cov = [(r["bars_covered"] or 0) / r["universe"] for r in healthy if r.get("bars_covered") is not None]
    sc = [(r["scored"] or 0) / r["universe"] for r in healthy if r.get("scored") is not None]
    out = {}
    if cov:
        out["coverage_pct"] = statistics.median(cov)
    if sc:
        out["scored_ratio"] = statistics.median(sc)
    return out


def trailing_metadata_coverage(portfolio_id: str, n: Optional[int] = 5) -> list:
    """Classified-pct samples from NON-degraded scans, oldest first.

    Two filters live here, and only two:

      * `degraded` rows are skipped, so a metadata outage cannot lower the bar
        for the next run. A gate whose baseline absorbs its own failures stops
        being a gate after two bad days.
      * rows whose `metadata_classified_pct` is missing or null are skipped
        rather than read as 0.0. Flag-off runs, `run_discovery=False` runs and
        aborts all write null; counting them as zero would crater the median.

    `n=None` returns the COMPLETE eligible history, and that is what the
    coverage gate asks for. Windowing here would truncate before
    `metadata_coverage.evaluate` gets to drop sub-floor samples, which inverts
    the intended order: a desk with a full window of recent bad readings would
    have its older good ones cut away, end up with zero eligible observations,
    and leave the relative gate unarmed — silently, at exactly the moment it
    was most needed. Filtering owns the order; the window is applied after, by
    the one function that knows the floor. Reading the whole file costs nothing
    extra — `read_text()` already loads all of it regardless of `n`.

    Returns raw values; `metadata_coverage.clean_observations` does range and
    floor validation. Same healthy-only rule as `trailing_medians`, kept as a
    separate reader because the two draw on different columns and one being
    absent must not suppress the other.
    """
    hp = history_path(portfolio_id)
    if not hp.exists():
        return []
    out = []
    try:
        for line in hp.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("degraded"):
                continue
            value = r.get("metadata_classified_pct")
            if value is None:
                continue
            out.append(value)
    except OSError:
        return []
    if n is None or not out:
        return out
    return out[-max(1, int(n)):]


def _parse(s) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s))
    except ValueError:
        return None


def mandate_history(portfolio_id: str, n: Optional[int] = 5) -> list:
    """The `mandate` blocks of the last `n` NON-degraded history rows that have
    one, oldest first. `n=None` returns all. Never raises.

    Same healthy-only rule as `trailing_medians`: a run the gate itself blocked
    is degraded, so it can't lower the baseline for the collapse check.
    """
    hp = history_path(portfolio_id)
    if not hp.exists():
        return []
    out = []
    try:
        for line in hp.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(r, dict) or r.get("degraded"):
                continue
            block = r.get("mandate")
            if isinstance(block, dict):
                out.append(block)
    except OSError:
        return []
    if n is None:
        return out
    return out[-max(1, int(n)):]
