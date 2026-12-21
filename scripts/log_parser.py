"""Parse cron log files into structured dicts for the system logs API."""
import csv
import logging
import re
from datetime import date as _date
from pathlib import Path
from typing import Optional


# A job's counts and verdict come from the completion line its shell script writes.
# Two formats exist: the original per-desk summary ("SCAN COMPLETE -- 2 ok, 1 failed")
# and the current one ("=== SCAN COMPLETE (rc=0) ===", scan.sh since the single
# `mcr fetch` call). A log with neither is "unknown", never "failed": a run that
# is still going, was cut off, or deferred to another job cannot be told from a
# failure by its missing last line.
_SUMMARY_RE = r'\[(\d{2}:\d{2}):\d{2}\] (?:SCAN|EXECUTE) COMPLETE -- (\d+) ok, (\d+) failed'
_RC_RE = r'\[(\d{2}:\d{2}):\d{2}\] =+ (?:SCAN|EXECUTE) COMPLETE \(rc=(\d+)\) =+'
_UPDATE_RE = r'\[(\d{2}:\d{2}):\d{2}\] (?:=+ )?UPDATE COMPLETE(?: =+)?'

UNKNOWN_NO_COMPLETION = (
    "The log has no completion line, so the run may still be going, may have been "
    "cut off, or may have deferred to another job."
)


def unknown_job(reason: str) -> dict:
    """A job whose result cannot be read. Never reported as a failure."""
    return {"status": "unknown", "ok": None, "failed": None, "ran_at": None, "reason": reason}


def _skipped(text: str) -> Optional[dict]:
    if "Weekend detected -- skipping" in text:
        return {"status": "skipped", "ok": None, "failed": None, "ran_at": None,
                "reason": "The job skips weekends."}
    return None


def parse_scan_execute_log(log_path: Path) -> dict:
    """
    Parse a scan or execute log file.
    Returns: { ran_at, status, ok, failed } with ok/failed None when the log
    carries no per-desk counts (the current scan log reports only an exit code).
    """
    text = log_path.read_text()
    m = re.search(_SUMMARY_RE, text)
    if m:
        ok = int(m.group(2))
        failed = int(m.group(3))
        return {
            "ran_at": m.group(1),
            "status": "ok" if failed == 0 else "failed",
            "ok": ok,
            "failed": failed,
        }
    m = re.search(_RC_RE, text)
    if m:
        rc = int(m.group(2))
        degraded = "SCAN DEGRADED" in text
        out = {
            "ran_at": m.group(1),
            "status": "ok" if rc == 0 else "failed",
            "ok": None,
            "failed": None,
        }
        if rc != 0:
            out["reason"] = f"The job exited with code {rc}."
        elif degraded:
            out["reason"] = "Finished, with one or more desks flagged degraded (see scan health)."
        return out
    return _skipped(text) or unknown_job(UNKNOWN_NO_COMPLETION)


def parse_update_log(log_path: Path) -> dict:
    """
    Parse an update log file.
    Returns: { ran_at, status, ok, failed }. The current update.sh logs no
    per-desk lines, only "mcr fetch reported errors" when the fetch fails.
    """
    text = log_path.read_text()
    lines = text.splitlines()
    failed_lines = sum(1 for line in lines if "  FAILED: " in line)
    updating = sum(1 for line in lines if "Updating: " in line)
    fetch_errors = "mcr fetch reported errors" in text

    m = re.search(_UPDATE_RE, text)
    if not m:
        return _skipped(text) or unknown_job(UNKNOWN_NO_COMPLETION)
    failed = failed_lines or (1 if fetch_errors else 0)
    counted = updating > 0
    out = {
        "ran_at": m.group(1),
        "status": "ok" if failed == 0 else "failed",
        "ok": max(0, updating - failed_lines) if counted else None,
        "failed": failed_lines if counted else None,
    }
    if fetch_errors:
        out["reason"] = "The books fetch reported errors (see the log)."
    return out


def parse_watchdog_log(log_path: Path) -> list[dict]:
    """
    Parse cron/logs/api_watchdog.log.
    Returns list of { date, time, result } for restart outcome lines only.
    """
    if not log_path.exists():
        return []
    results = []
    for line in log_path.read_text().splitlines():
        m = re.match(
            r'\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}):\d{2}\] API restart(ed OK| FAILED)',
            line,
        )
        if m:
            results.append({
                "date": m.group(1),
                "time": m.group(2),
                "result": "ok" if m.group(3) == "ed OK" else "failed",
            })
    return results


def count_trades_for_date(portfolios_dir: Path, date_str: str) -> int:
    """Count BUY+SELL transactions across all portfolios for a given date (YYYY-MM-DD)."""
    total = 0
    for portfolio_dir in sorted(portfolios_dir.iterdir()):
        if not portfolio_dir.is_dir():
            continue
        csv_path = portfolio_dir / "transactions.csv"
        if not csv_path.exists():
            continue
        try:
            with csv_path.open() as f:
                for row in csv.DictReader(f):
                    if row.get("date", "").startswith(date_str):
                        total += 1
        except Exception as e:
            logging.warning("Failed to read transactions for %s: %s", portfolio_dir.name, e)
            continue
    return total


def _missing_job() -> dict:
    return {"status": "missing", "ok": 0, "failed": 0, "ran_at": None}


def _no_log_job(day: _date, today: _date) -> dict:
    """No log for a job on this date. A weekend has no scheduled jobs, so it is not "missing",
    and today's job may simply not be due yet."""
    if day.weekday() >= 5:
        return {"status": "not_scheduled", "ok": 0, "failed": 0, "ran_at": None,
                "reason": "The market is closed, so no job is scheduled."}
    if day >= today:
        return {"status": "pending", "ok": 0, "failed": 0, "ran_at": None,
                "reason": "No log yet today; the job may not be due yet."}
    return _missing_job()


def _approval_execute(day: _date) -> dict:
    """No execute log: trades go through the operator's approval, not a scheduled execute job."""
    if day.weekday() >= 5:
        return {"status": "not_scheduled", "ok": 0, "failed": 0, "ran_at": None,
                "reason": "The market is closed, so no job is scheduled."}
    return {"status": "by_approval", "ok": None, "failed": None, "ran_at": None,
            "reason": "Trades go through your approval, not a scheduled job."}


def build_day_summary(
    cron_logs_dir: Path, portfolios_dir: Path, date_str: str, today: _date | None = None,
) -> dict:
    """Build full day summary for one date. Handles missing files gracefully."""
    date_compact = date_str.replace("-", "")
    day = _date.fromisoformat(date_str)
    today = today or _date.today()

    def _parse_one(parser, log_path: Path) -> dict:
        try:
            return parser(log_path)
        except Exception as e:  # an unreadable log is unknown, not a failed job
            logging.warning("Failed to parse log %s: %s", log_path, e)
            return unknown_job(f"The log could not be read ({type(e).__name__}).")

    def _parse_scan_execute(pattern: str, no_log) -> dict:
        files = sorted(cron_logs_dir.glob(pattern), key=lambda p: p.stat().st_mtime)
        if not files:
            return no_log()
        # A later catch-up run that deferred to a lock leaves a log with no completion
        # line; it must not hide the run that did finish earlier the same day.
        results = [_parse_one(parse_scan_execute_log, f) for f in files]
        finished = [r for r in results if r["status"] in {"ok", "failed"}]
        return (finished or results)[-1]

    def _parse_update(log_path: Path) -> dict:
        return _parse_one(parse_update_log, log_path)

    scan = _parse_scan_execute(f"scan_{date_compact}_*.log", lambda: _no_log_job(day, today))
    execute = _parse_scan_execute(f"execute_{date_compact}_*.log", lambda: _approval_execute(day))

    # Update: may have two files (midday + close) — sort by mtime
    update_files = sorted(
        cron_logs_dir.glob(f"update_{date_compact}_*.log"),
        key=lambda p: p.stat().st_mtime,
    )
    if len(update_files) >= 2:
        update_midday = _parse_update(update_files[0])
        update_close = _parse_update(update_files[1])
    elif len(update_files) == 1:
        update_midday = _parse_update(update_files[0])
        update_close = _no_log_job(day, today)
    else:
        update_midday = _no_log_job(day, today)
        update_close = _no_log_job(day, today)

    # Trade count from transactions CSVs
    trades = count_trades_for_date(portfolios_dir, date_str)
    execute["trades"] = trades

    # Watchdog restarts for this date
    watchdog_events = parse_watchdog_log(cron_logs_dir / "api_watchdog.log")
    day_watchdog = [e for e in watchdog_events if e["date"] == date_str]
    restarts = len(day_watchdog)

    # Build chronological events list
    events = []

    def _add_pipeline_event(job: dict, event_type: str):
        if job["status"] not in {"ok", "failed"} or not job.get("ran_at"):
            return
        if job.get("ok") is None:
            total = 0
        else:
            total = job["ok"] + (job.get("failed") or 0)
        if event_type == "execute":
            t = job.get("trades", 0)
            detail = f"{t} trade{'s' if t != 1 else ''}" if t else "no trades"
        elif job["status"] == "failed" and not total:
            detail = job.get("reason") or "failed"
        else:
            detail = f"{job['ok']}/{total} ok" if total else "ok"
        events.append({
            "time": job["ran_at"],
            "type": "failed" if job["status"] == "failed" else event_type,
            "detail": detail,
        })

    _add_pipeline_event(scan, "scan")
    _add_pipeline_event(execute, "execute")
    _add_pipeline_event(update_midday, "update")
    _add_pipeline_event(update_close, "update")

    for e in day_watchdog:
        events.append({
            "time": e["time"],
            "type": "api_restart",
            "detail": f"API restarted {'OK' if e['result'] == 'ok' else 'FAILED'}",
        })

    events.sort(key=lambda e: e["time"])

    return {
        "date": date_str,
        "pipeline": {
            "scan": scan,
            "execute": execute,
            "update_midday": update_midday,
            "update_close": update_close,
        },
        "watchdog_restarts": restarts,
        "events": events,
    }
