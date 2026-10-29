#!/usr/bin/env python3
"""Read-only market-data freshness and lock health shared by CLI and API."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo


REPO = Path(__file__).resolve().parent.parent
ET = ZoneInfo("America/New_York")
DEFAULT_LOCK_PATH = Path("/tmp/mcr_market_data.lock")
INGEST_STALL_SECONDS = 90 * 60
MIN_FULL_INGEST_COVERAGE = 0.80


def data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or REPO / "data")


def _previous_weekday(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def required_ingest_day(now: datetime) -> date:
    """Latest market weekday whose 17:00 ingest should have completed."""
    local = now.astimezone(ET)
    if local.weekday() >= 5:
        return _previous_weekday(local.date() + timedelta(days=1))
    if local.time() >= time(17, 0):
        return local.date()
    return _previous_weekday(local.date())


def last_full_ingest_record(root: Path) -> Optional[dict]:
    path = root / "market_store" / "meta" / "ingest_log.jsonl"
    if not path.exists():
        return None
    latest = None
    try:
        for raw in path.read_text().splitlines():
            try:
                row = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if row.get("mode") == "fundamentals_only" or not row.get("ts"):
                continue
            try:
                datetime.fromisoformat(str(row["ts"]))
            except ValueError:
                continue
            latest = row
    except OSError:
        return None
    return latest


def last_full_ingest_day(root: Path) -> Optional[date]:
    row = last_full_ingest_record(root)
    if not row:
        return None
    try:
        return datetime.fromisoformat(str(row["ts"])).date()
    except (KeyError, ValueError):
        return None


def last_fundamentals_record(root: Path) -> Optional[dict]:
    """Latest valid ingest record that reports fundamentals debt."""
    path = root / "market_store" / "meta" / "ingest_log.jsonl"
    if not path.exists():
        return None
    latest = None
    try:
        for raw in path.read_text().splitlines():
            try:
                row = json.loads(raw)
                datetime.fromisoformat(str(row.get("ts") or ""))
            except (TypeError, ValueError):
                continue
            if isinstance(row.get("fundamentals_debt"), dict):
                latest = row
    except OSError:
        return None
    return latest


def fundamentals_remaining(root: Path) -> Optional[int]:
    """Outstanding stale records after the latest persisted refresh batch.

    New records carry ``remaining_stale`` directly.  For records written by
    the prior release, derive the same value from the pre-run stale count and
    the number durably refreshed so an upgrade does not need another full
    ingest before it can resume debt draining.
    """
    row = last_fundamentals_record(root)
    if not row:
        return None
    debt = row["fundamentals_debt"]
    explicit = debt.get("remaining_stale")
    if explicit is not None:
        try:
            return max(0, int(explicit))
        except (TypeError, ValueError):
            return None
    try:
        stale = max(0, int(debt.get("stale_in_universe") or 0))
        persisted = debt.get("persisted") is True
        refreshed = max(0, int(debt.get("refreshed") or 0)) if persisted else 0
        return max(0, stale - refreshed)
    except (TypeError, ValueError):
        return None


def fundamentals_due_remaining(root: Path) -> Optional[int]:
    """Records the catch-up should still attempt after the latest batch.

    Wider than ``fundamentals_remaining``: it also counts records about to
    expire (the look-ahead), so a burst is refreshed before it lapses. It is
    for scheduling only. Health keeps reporting genuinely stale records, so
    refreshing ahead of expiry never reads as a degraded cache. Records from
    the prior release carry no ``remaining_due`` and fall back to the stale
    count.
    """
    row = last_fundamentals_record(root)
    if not row:
        return None
    explicit = row["fundamentals_debt"].get("remaining_due")
    if explicit is None:
        return fundamentals_remaining(root)
    try:
        return max(0, int(explicit))
    except (TypeError, ValueError):
        return None


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


def _last_maintenance_ingest_failure(root: Path) -> Optional[str]:
    path = root / "pipeline_status" / "maintenance_catchup.json"
    try:
        payload = json.loads(path.read_text())
    except (OSError, TypeError, ValueError):
        return None
    failures = [
        row for row in payload.get("results", [])
        if isinstance(row, dict) and row.get("name") in {"ingest", "fundamentals"}
        and int(row.get("returncode") or 0) != 0
    ]
    if not failures:
        return None
    row = failures[-1]
    return f"{row.get('detail') or 'failed'} at {payload.get('finished_at') or payload.get('started_at')}"


def assess_market_data(
    root: Optional[Path] = None,
    now: Optional[datetime] = None,
    lock_path: Optional[Path] = None,
    stall_after_seconds: int = INGEST_STALL_SECONDS,
) -> dict:
    """Return JSON-safe freshness, last-ingest, and shared-lock health."""
    root = root or data_dir()
    now = (now or datetime.now(tz=ET)).astimezone(ET)
    lock_path = lock_path or Path(
        os.environ.get("MCR_MARKET_DATA_LOCKDIR") or DEFAULT_LOCK_PATH)
    required = required_ingest_day(now)
    row = last_full_ingest_record(root) or {}
    completed = last_full_ingest_day(root)

    lock_exists = lock_path.is_dir()
    owner_pid = None
    lock_age = None
    owner_alive = False
    if lock_exists:
        try:
            owner_pid = int((lock_path / "pid").read_text().strip())
        except (OSError, TypeError, ValueError):
            owner_pid = None
        owner_alive = _pid_alive(owner_pid)
        try:
            lock_age = max(0.0, now.timestamp() - lock_path.stat().st_mtime)
        except OSError:
            lock_age = None

    if lock_exists and (not owner_alive or lock_age is None or lock_age > stall_after_seconds):
        status = "stalled"
        if not owner_alive:
            reason = "market-data lock has no live owner"
        else:
            reason = f"ingest lock held for {lock_age / 60:.0f}m (> {stall_after_seconds / 60:.0f}m)"
    elif lock_exists:
        status = "running"
        reason = f"market-data job running (pid {owner_pid}, {lock_age / 60:.0f}m)"
    elif completed is None:
        status = "stale"
        reason = f"no full ingest found; {required.isoformat()} is required"
    elif completed < required:
        status = "stale"
        reason = f"latest full ingest is {completed.isoformat()}; {required.isoformat()} is required"
    else:
        status = "healthy"
        reason = f"full ingest current through {completed.isoformat()}"

    requested = int(row.get("requested") or 0)
    covered = int(row.get("covered") or 0)
    fundamentals_row = last_fundamentals_record(root) or {}
    fundamentals = fundamentals_row.get("fundamentals_debt") or {}
    remaining = fundamentals_remaining(root)
    fundamentals_persisted = fundamentals.get("persisted")
    fundamentals_problem = (
        (remaining is not None and remaining > 0)
        or fundamentals_persisted is False
    )
    coverage_pct = covered / requested if requested else None
    if status == "healthy" and coverage_pct is not None and coverage_pct < MIN_FULL_INGEST_COVERAGE:
        status = "degraded"
        reason = f"bars ingest covered only {covered}/{requested} tickers ({coverage_pct:.0%})"
    if status == "healthy" and fundamentals_problem:
        status = "degraded"
        if fundamentals_persisted is False:
            reason = "bars current; latest fundamentals cache write failed"
        else:
            reason = f"bars current; {remaining} stale fundamentals remain"
    return {
        "status": status,
        "reason": reason,
        "required_ingest_day": required.isoformat(),
        "last_full_ingest_at": row.get("ts"),
        "requested": requested,
        "covered": covered,
        "coverage_pct": round(coverage_pct, 4) if coverage_pct is not None else None,
        "quarantined": int(row.get("quarantined") or 0),
        "fundamentals_failed": int(fundamentals.get("failed") or 0),
        "fundamentals_remaining_stale": remaining,
        "fundamentals_last_at": fundamentals_row.get("ts"),
        "fundamentals_persisted": fundamentals_persisted,
        "lock_path": str(lock_path),
        "lock_exists": lock_exists,
        "lock_owner_pid": owner_pid,
        "lock_owner_alive": owner_alive,
        "lock_age_seconds": round(lock_age, 1) if lock_age is not None else None,
        "last_failure": _last_maintenance_ingest_failure(root),
        "needs_attention": status in {"degraded", "stale", "stalled"},
    }
