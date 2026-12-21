"""Tests for scripts/log_parser.py — parse cron log files into structured data."""
from datetime import date
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "cron_logs"
PORTFOLIOS_FIXTURES = Path(__file__).parent / "fixtures" / "portfolios"

# Import from scripts/
from log_parser import (
    parse_scan_execute_log,
    parse_update_log,
    parse_watchdog_log,
    count_trades_for_date,
    build_day_summary,
)


def test_parse_scan_execute_log_ok():
    """Execute log with all ok → status ok, correct counts."""
    result = parse_scan_execute_log(FIXTURES / "execute_20260326_12345.log")
    assert result["status"] == "ok"
    assert result["ok"] == 2
    assert result["failed"] == 0
    assert result["ran_at"] == "09:37"


def test_parse_scan_execute_log_with_failures():
    """Scan log with some failures → status failed, correct counts."""
    result = parse_scan_execute_log(FIXTURES / "scan_20260326_12345.log")
    assert result["status"] == "failed"
    assert result["ok"] == 2
    assert result["failed"] == 1
    assert result["ran_at"] == "06:31"


def test_parse_scan_execute_log_truncated(tmp_path):
    """Log without COMPLETE line (truncated) → unknown with a reason, never failed."""
    log = tmp_path / "scan_20260326_99999.log"
    log.write_text("[06:30:00] PRE-MARKET SCAN START\n[06:30:01] Scanning: microcap\n")
    result = parse_scan_execute_log(log)
    assert result["status"] == "unknown"
    assert result["ran_at"] is None
    assert result["ok"] is None and result["failed"] is None
    assert "no completion line" in result["reason"]


def test_parse_update_log_counts_lines():
    """Update log (no summary) → counts Updating/FAILED lines correctly."""
    result = parse_update_log(FIXTURES / "update_20260326_12345.log")
    assert result["ok"] == 1    # microcap succeeded, max failed → 2 Updating - 1 FAILED = 1
    assert result["failed"] == 1
    assert result["status"] == "failed"
    assert result["ran_at"] == "12:01"


def test_parse_update_log_missing_complete(tmp_path):
    """Update log without COMPLETE line → unknown, never failed."""
    log = tmp_path / "update_20260326_99999.log"
    log.write_text("[12:00:00] POSITION UPDATE START\n[12:00:01] Updating: microcap\n")
    result = parse_update_log(log)
    assert result["status"] == "unknown"
    assert result["ran_at"] is None


# What scan.sh and update.sh write today (a single `mcr fetch`, an exit code, no per-desk lines).
CURRENT_SCAN_OK = "[06:30:01] === PRE-MARKET SCAN START ===\nINFO:cache:cache.hit\n[06:41:12] === SCAN COMPLETE (rc=0) ===\n"
CURRENT_SCAN_DEGRADED = (
    "[06:30:01] === PRE-MARKET SCAN START ===\n"
    "[06:40:00] SCAN DEGRADED (warning, not a job failure) -- degraded: one or more desks (see scan health)\n"
    "[06:41:12] === SCAN COMPLETE (rc=0) ===\n"
)
CURRENT_SCAN_FAILED = "[06:30:01] === PRE-MARKET SCAN START ===\n[06:41:12] === SCAN COMPLETE (rc=1) ===\n"
CURRENT_UPDATE_OK = "[16:15:01] === POSITION UPDATE START ===\nINFO:cache:cache.hit\n[16:19:40] === UPDATE COMPLETE ===\n"
CURRENT_UPDATE_ERRORS = (
    "[16:15:01] === POSITION UPDATE START ===\n[16:16:00] mcr fetch reported errors (see log)\n"
    "[16:19:40] === UPDATE COMPLETE ===\n"
)


def test_current_scan_log_reads_as_ok_not_failed(tmp_path):
    """The log the scan job writes today ends '=== SCAN COMPLETE (rc=0) ===': a clean run, no counts."""
    log = tmp_path / "scan_20261218_1.log"
    log.write_text(CURRENT_SCAN_OK)
    result = parse_scan_execute_log(log)
    assert result["status"] == "ok"
    assert result["ran_at"] == "06:41"
    assert result["ok"] is None and result["failed"] is None  # no per-desk counts exist to show


def test_current_scan_log_nonzero_exit_is_failed_with_the_code(tmp_path):
    log = tmp_path / "scan_20261218_1.log"
    log.write_text(CURRENT_SCAN_FAILED)
    result = parse_scan_execute_log(log)
    assert result["status"] == "failed"
    assert "code 1" in result["reason"]


def test_current_scan_log_degraded_desk_is_a_warning_not_a_failure(tmp_path):
    log = tmp_path / "scan_20261218_1.log"
    log.write_text(CURRENT_SCAN_DEGRADED)
    result = parse_scan_execute_log(log)
    assert result["status"] == "ok"
    assert "degraded" in result["reason"]


def test_current_update_log_reads_as_ok_and_reports_fetch_errors(tmp_path):
    log = tmp_path / "update_20261218_1.log"
    log.write_text(CURRENT_UPDATE_OK)
    ok = parse_update_log(log)
    assert ok["status"] == "ok" and ok["ran_at"] == "16:19" and ok["ok"] is None
    log.write_text(CURRENT_UPDATE_ERRORS)
    bad = parse_update_log(log)
    assert bad["status"] == "failed" and "fetch reported errors" in bad["reason"]


def test_weekend_skip_is_skipped_not_unknown(tmp_path):
    log = tmp_path / "scan_20261219_1.log"
    log.write_text("[06:30:00] Weekend detected -- skipping\n")
    assert parse_scan_execute_log(log)["status"] == "skipped"


def test_day_summary_reads_current_logs_and_a_deferred_rerun_does_not_hide_the_result(tmp_path):
    """A later catch-up run that deferred (no completion line) must not mask the scan that finished."""
    import os
    logs = tmp_path / "logs"
    logs.mkdir()
    portfolios = tmp_path / "portfolios"
    portfolios.mkdir()
    done = logs / "scan_20261218_100.log"
    done.write_text(CURRENT_SCAN_OK)
    deferred = logs / "scan_20261218_200.log"
    deferred.write_text("[07:15:00] Another market-data job is running (pid 9) -- deferring this run\n")
    os.utime(done, (1000, 1000))
    os.utime(deferred, (2000, 2000))
    (logs / "update_20261218_300.log").write_text(CURRENT_UPDATE_OK)
    result = build_day_summary(logs, portfolios, "2026-12-18")
    assert result["pipeline"]["scan"]["status"] == "ok"
    assert result["pipeline"]["update_midday"]["status"] == "ok"
    assert [e["detail"] for e in result["events"]] == ["ok", "ok"]


def test_day_summary_only_deferred_log_is_unknown(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    portfolios = tmp_path / "portfolios"
    portfolios.mkdir()
    (logs / "scan_20261218_200.log").write_text("[07:15:00] Another market-data job is running -- deferring this run\n")
    result = build_day_summary(logs, portfolios, "2026-12-18")
    assert result["pipeline"]["scan"]["status"] == "unknown"
    assert result["events"] == []


def test_day_summary_unreadable_log_is_unknown_not_failed(tmp_path, monkeypatch):
    import log_parser
    logs = tmp_path / "logs"
    logs.mkdir()
    portfolios = tmp_path / "portfolios"
    portfolios.mkdir()
    (logs / "scan_20261218_1.log").write_text("x")

    def boom(path):
        raise PermissionError("denied")

    monkeypatch.setattr(log_parser, "parse_scan_execute_log", boom)
    result = log_parser.build_day_summary(logs, portfolios, "2026-12-18")
    assert result["pipeline"]["scan"]["status"] == "unknown"
    assert "PermissionError" in result["pipeline"]["scan"]["reason"]


def test_weekend_with_no_logs_is_not_scheduled_not_missing(tmp_path):
    """A Saturday has no scheduled jobs, so it must not read as a missing run."""
    portfolios = tmp_path / "portfolios"
    portfolios.mkdir()
    sat = build_day_summary(tmp_path, portfolios, "2026-12-19")
    assert {j["status"] for j in sat["pipeline"].values()} == {"not_scheduled"}
    fri = build_day_summary(tmp_path, portfolios, "2026-12-18", today=date(2026, 12, 21))
    assert fri["pipeline"]["scan"]["status"] == "missing"
    assert fri["pipeline"]["update_close"]["status"] == "missing"
    # Execute has no scheduled job: trades go through approval, so no log is not "missing".
    assert fri["pipeline"]["execute"]["status"] == "by_approval"


def test_today_without_logs_is_pending_not_missing(tmp_path):
    """Today's jobs may not be due yet, so no log yet reads pending, not missing."""
    portfolios = tmp_path / "portfolios"
    portfolios.mkdir()
    mon = build_day_summary(tmp_path, portfolios, "2026-12-21", today=date(2026, 12, 21))
    assert mon["pipeline"]["scan"]["status"] == "pending"
    assert mon["pipeline"]["update_midday"]["status"] == "pending"
    assert mon["pipeline"]["execute"]["status"] == "by_approval"


def test_parse_watchdog_log():
    """Watchdog log → correct list of restart events with date/time/result."""
    results = parse_watchdog_log(FIXTURES / "api_watchdog.log")
    assert len(results) == 3  # 2 on 03-26, 1 on 03-25 (only restarted OK/FAILED lines)
    mar26 = [r for r in results if r["date"] == "2026-03-26"]
    assert len(mar26) == 2
    assert mar26[0] == {"date": "2026-03-26", "time": "10:14", "result": "ok"}
    assert mar26[1] == {"date": "2026-03-26", "time": "14:30", "result": "failed"}


def test_count_trades_for_date():
    """Count trades for a specific date across all fixture portfolios."""
    count = count_trades_for_date(PORTFOLIOS_FIXTURES, "2026-03-26")
    assert count == 2  # AAPL buy + MSFT sell on 2026-03-26


def test_count_trades_for_date_different_day():
    """Trades on a different date are not counted."""
    count = count_trades_for_date(PORTFOLIOS_FIXTURES, "2026-03-25")
    assert count == 1  # only GOOG buy on 2026-03-25


def test_build_day_summary_missing_logs(tmp_path):
    """Day with no log files → all statuses missing, empty events."""
    empty_portfolios = tmp_path / "portfolios"
    empty_portfolios.mkdir()
    result = build_day_summary(tmp_path, empty_portfolios, "2026-03-26", today=date(2026, 3, 27))
    assert result["date"] == "2026-03-26"
    assert result["pipeline"]["scan"]["status"] == "missing"
    assert result["pipeline"]["execute"]["status"] == "by_approval"
    assert result["pipeline"]["update_midday"]["status"] == "missing"
    assert result["pipeline"]["update_close"]["status"] == "missing"
    assert result["watchdog_restarts"] == 0
    assert result["events"] == []


def test_api_system_logs_endpoint(monkeypatch):
    """GET /api/system/logs returns a list of day objects."""
    from fastapi.testclient import TestClient
    import api.main as main_module

    # Point the route at our fixture directories
    import api.routes.system as system_module
    monkeypatch.setattr(system_module, "CRON_LOGS_DIR", FIXTURES)
    monkeypatch.setattr(system_module, "PORTFOLIOS_DIR", PORTFOLIOS_FIXTURES)

    client = TestClient(main_module.app)
    response = client.get("/api/system/logs")
    assert response.status_code == 200
    data = response.json()
    assert "days" in data
    assert isinstance(data["days"], list)
    assert len(data["days"]) == 30
    # Today or recent date should have real data from fixtures if date matches
    # But regardless, every entry must have the required shape
    for day in data["days"]:
        assert "date" in day
        assert "pipeline" in day
        assert "watchdog_restarts" in day
        assert "events" in day


def test_logs_endpoint_reports_unknown_when_the_log_folder_is_gone(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import api.main as main_module
    import api.routes.system as system_module

    monkeypatch.setattr(system_module, "CRON_LOGS_DIR", tmp_path / "nope")
    data = TestClient(main_module.app).get("/api/system/logs").json()
    job = data["days"][0]["pipeline"]["scan"]
    assert job["status"] == "unknown" and "could not be read" in job["reason"]
