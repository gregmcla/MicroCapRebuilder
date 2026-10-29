#!/usr/bin/env python3
"""Idempotent maintenance catch-up for a laptop-hosted MCR instance.

Cron does not replay jobs missed while macOS is asleep or powered off.  This
module derives work from the durable artifacts the jobs produce, so it can run
whenever the machine is awake without inventing a second schedule database.

It NEVER analyzes a portfolio and NEVER executes a trade.  The only commands
it may launch are the existing guarded maintenance wrappers:

* ``cron/ingest.sh`` when the latest required weekday ingest is absent;
* ``cron/ingest.sh --fundamentals-only`` while stale metadata debt remains;
* ``cron/scan.sh`` when an active desk's watchlist is stale;
* ``cron/update.sh`` when today's first book snapshot is absent;
* ``mcr backup`` when the normal daily-backup helper says a backup is due.

The API watchdog invokes this in the background every 15 minutes and
``restart.sh`` invokes it once at startup.  An advisory file lock makes those
entry points safe to overlap.
"""
from __future__ import annotations

import argparse
import csv
import fcntl
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional
from zoneinfo import ZoneInfo

from market_data_health import (
    fundamentals_due_remaining,
    last_full_ingest_day,
    required_ingest_day,
)


REPO = Path(__file__).resolve().parent.parent
ET = ZoneInfo("America/New_York")
LOCK_PATH = Path(os.environ.get("MCR_CATCHUP_LOCK") or "/tmp/mcr_catchup.lock")
FAILED_SCAN_RETRY_SECONDS = 2 * 3600


def data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or REPO / "data")


def status_path(root: Optional[Path] = None) -> Path:
    return (root or data_dir()) / "pipeline_status" / "maintenance_catchup.json"


@dataclass(frozen=True)
class Task:
    name: str
    reason: str
    command: tuple[str, ...]


def _active_portfolio_ids() -> list[str]:
    scripts = str(REPO / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from portfolio_registry import list_portfolios

    return [p.id for p in list_portfolios(active_only=True)]


def watchlist_stale(root: Path, portfolio_id: str, now: datetime) -> bool:
    health_path = root / "portfolios" / portfolio_id / ".scan_health.json"
    try:
        health = json.loads(health_path.read_text())
    except (OSError, ValueError):
        health = {}

    # A failed scan deliberately preserves the old board, so its mtime remains
    # stale.  Without a cooldown that preservation signal becomes a retry
    # storm: the 15-minute watchdog launches the same doomed scan forever.
    # Retry terminal failures, but no more than once per two hours.
    if health.get("status") in {"degraded", "aborted"}:
        raw_finished = health.get("finished_at")
        try:
            finished = datetime.fromisoformat(str(raw_finished))
            if finished.tzinfo is None:
                finished = finished.replace(tzinfo=ET)
            retry_age = (now.astimezone(ET) - finished.astimezone(ET)).total_seconds()
        except (TypeError, ValueError):
            retry_age = FAILED_SCAN_RETRY_SECONDS
        if 0 <= retry_age < FAILED_SCAN_RETRY_SECONDS:
            return False

    path = root / "portfolios" / portfolio_id / "watchlist.jsonl"
    if not path.exists():
        return True
    age = max(0.0, now.timestamp() - path.stat().st_mtime)
    if age >= 2 * 3600:
        return True
    if age < 30 * 60:
        return False
    if health.get("degraded") or health.get("status") in {"degraded", "aborted", "running"}:
        return True
    try:
        with path.open() as handle:
            entries = sum(1 for line in handle if line.strip())
    except OSError:
        return True
    if entries >= 30:
        return False
    # A thin board is only suspect when a healthy scan did not produce it.
    # Trigger-scan desks (MAX2) legitimately hold ~15 names; without this the
    # rule rescanned MAX2 every ~45 minutes around the clock.
    healthy = health.get("status") == "healthy" and not health.get("degraded")
    return not (healthy and health.get("board_after") == entries)


def has_today_snapshot(root: Path, portfolio_id: str, today: date) -> bool:
    path = root / "portfolios" / portfolio_id / "daily_snapshots.csv"
    try:
        with path.open(newline="") as handle:
            return any(row.get("date") == today.isoformat() for row in csv.DictReader(handle))
    except OSError:
        return False


def plan(now: Optional[datetime] = None, root: Optional[Path] = None,
         portfolio_ids: Optional[Iterable[str]] = None) -> list[Task]:
    now = (now or datetime.now(tz=ET)).astimezone(ET)
    root = root or data_dir()
    ids = list(portfolio_ids) if portfolio_ids is not None else _active_portfolio_ids()
    tasks: list[Task] = []

    # Backup is intentionally always offered. `mcr backup` is not used here:
    # the scheduler runner calls ensure_daily_backup(), whose per-desk 24-hour
    # check makes this a no-op when every desk is already protected.
    tasks.append(Task("backup", "daily backup check", ("internal:backup",)))

    required = required_ingest_day(now)
    completed = last_full_ingest_day(root)
    ingest_due = required is not None and (completed is None or completed < required)
    if ingest_due:
        # A replayed ingest shares this unit's 2h budget with the scan/update
        # tasks below, so it skips evaluation grading (idempotent telemetry
        # that the next scheduled ingest runs).
        command = ("MCR_INGEST_SKIP_GRADING=1", "bash", str(REPO / "cron" / "ingest.sh"))
        if now.weekday() >= 5:
            command = ("MCR_ALLOW_WEEKEND_INGEST=1", *command)
        command = ("env", *command)
        tasks.append(Task(
            "ingest",
            f"latest full ingest is {completed or 'missing'}; {required} is required",
            command,
        ))

    # A full ingest deliberately refreshes a bounded fundamentals slice.  If
    # that slice did not clear an outage/sleep backlog, keep draining one
    # bounded metadata-only batch per watchdog tick.  Never schedule both in
    # the same plan: the full ingest goes first and its durable verdict tells
    # the next tick whether more work remains.
    remaining = fundamentals_due_remaining(root)
    if not ingest_due and remaining is not None and remaining > 0:
        command = (
            "bash", str(REPO / "cron" / "ingest.sh"), "--fundamentals-only")
        if now.weekday() >= 5:
            command = ("env", "MCR_ALLOW_WEEKEND_INGEST=1", *command)
        tasks.append(Task(
            "fundamentals",
            f"{remaining} fundamentals still due after the latest batch",
            command,
        ))

    # Weekend catch-up is deliberately limited to protection + missed ingest.
    # Never auto-run scans or book updates while the market is closed.
    if now.weekday() >= 5:
        return tasks

    if now.time() >= time(6, 30):
        stale = [pid for pid in ids if watchlist_stale(root, pid, now)]
        if stale:
            tasks.append(Task(
                "scan",
                "stale watchlist: " + ", ".join(stale),
                ("bash", str(REPO / "cron" / "scan.sh"), *stale),
            ))

    if now.time() >= time(9, 32):
        missing = [pid for pid in ids if not has_today_snapshot(root, pid, now.date())]
        if missing:
            tasks.append(Task(
                "books",
                "today's snapshot missing: " + ", ".join(missing),
                ("bash", str(REPO / "cron" / "update.sh")),
            ))
    return tasks


def _write_status(payload: dict, root: Optional[Path] = None) -> None:
    path = status_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _run_task(task: Task) -> int:
    if task.name == "backup":
        scripts = str(REPO / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        from backup_books import ensure_daily_backup

        ensure_daily_backup()
        return 0
    return subprocess.run(task.command, cwd=REPO, check=False).returncode


def run(now: Optional[datetime] = None, root: Optional[Path] = None,
        portfolio_ids: Optional[Iterable[str]] = None,
        runner: Callable[[Task], int] = _run_task) -> int:
    now = (now or datetime.now(tz=ET)).astimezone(ET)
    tasks = plan(now=now, root=root, portfolio_ids=portfolio_ids)
    payload = {
        "started_at": now.isoformat(timespec="seconds"),
        "finished_at": None,
        "tasks": [asdict(task) for task in tasks],
        "results": [],
        "status": "running",
    }
    _write_status(payload, root)
    # Two different signals. `degraded` is the durable status record: any task
    # that did not complete, deferrals included, stays visible to the
    # dashboard and system events. `failed` is the process exit code systemd
    # sees: a deferral (75: another maintenance job owns the lock) is routine
    # and must not fail mcr-catchup.service, or every 15-min tick during the
    # 17:00 ingest would trip the email observer (2026-10-22).
    degraded = False
    failed = False
    market_data_blocked = None
    for task in tasks:
        if task.name == "scan" and market_data_blocked:
            # No scan may launch after an ingest fails, times out, or defers.
            # It would be operating on the same stale store that made ingest
            # necessary, and could shrink boards while Yahoo is unhealthy.
            rc = 75
            detail = market_data_blocked
        else:
            try:
                rc = int(runner(task))
            except Exception as exc:
                rc = 1
                detail = f"{type(exc).__name__}: {exc}"
            else:
                detail = (
                    "ok" if rc == 0 else
                    "deferred: maintenance job already owns its lock" if rc == 75 else
                    f"exit {rc}"
                )
        if task.name in {"ingest", "fundamentals"} and rc != 0:
            label = task.name
            if rc == 75:
                market_data_blocked = (
                    f"deferred: {label} already owns the shared market-data lock")
            elif rc == 124:
                market_data_blocked = f"skipped: {label} timed out"
            else:
                market_data_blocked = f"skipped: {label} failed (exit {rc})"
        payload["results"].append({"name": task.name, "returncode": rc, "detail": detail})
        degraded = degraded or rc != 0
        failed = failed or rc not in (0, 75)
        _write_status(payload, root)
    payload["finished_at"] = datetime.now(tz=ET).isoformat(timespec="seconds")
    payload["status"] = "degraded" if degraded else "healthy"
    _write_status(payload, root)
    return 1 if failed else 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="print due work; do not run it")
    args = parser.parse_args(argv)

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("maintenance catch-up already running; skipping")
            return 0
        tasks = plan()
        if args.check:
            print(json.dumps([asdict(task) for task in tasks], indent=2))
            return 0
        return run()


if __name__ == "__main__":
    raise SystemExit(main())
