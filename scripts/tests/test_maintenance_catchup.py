from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import maintenance_catchup as mc


ET = ZoneInfo("America/New_York")


def _now(hour: int, minute: int = 0, day: int = 29) -> datetime:
    return datetime(2026, 7, day, hour, minute, tzinfo=ET)


def _desk(root: Path, name: str, *, watchlist_age_s: int = 0,
          snapshot: bool = False, degraded: bool = False,
          observed_at: datetime | None = None,
          health_finished_at: datetime | None = None) -> None:
    desk = root / "portfolios" / name
    desk.mkdir(parents=True)
    watchlist = desk / "watchlist.jsonl"
    watchlist.write_text("".join('{"ticker":"T%02d"}\n' % i for i in range(40)))
    stamp = (observed_at or _now(10)).timestamp() - watchlist_age_s
    os.utime(watchlist, (stamp, stamp))
    (desk / ".scan_health.json").write_text(json.dumps({
        "status": "degraded" if degraded else "healthy",
        "degraded": degraded,
        "finished_at": health_finished_at.isoformat() if health_finished_at else None,
    }))
    if snapshot:
        (desk / "daily_snapshots.csv").write_text("date,cash\n2026-07-29,100\n")


def _ingest(root: Path, stamp: str, *, mode: str | None = None,
            remaining_stale: int | None = None,
            remaining_due: int | None = None) -> None:
    path = root / "market_store" / "meta" / "ingest_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": stamp, "covered": 10}
    if mode:
        row["mode"] = mode
    if remaining_stale is not None:
        row["fundamentals_debt"] = {
            "stale_in_universe": remaining_stale,
            "remaining_stale": remaining_stale,
            "persisted": True,
        }
        if remaining_due is not None:
            row["fundamentals_debt"]["remaining_due"] = remaining_due
    with path.open("a") as handle:
        handle.write(json.dumps(row) + "\n")


def test_before_open_only_backup_and_missed_ingest(tmp_path):
    _desk(tmp_path, "desk", snapshot=False)
    _ingest(tmp_path, "2026-07-27T17:30:00")
    names = [t.name for t in mc.plan(_now(6), tmp_path, ["desk"])]
    assert names == ["backup", "ingest"]


def test_current_artifacts_make_catchup_a_noop_beyond_backup(tmp_path):
    _desk(tmp_path, "desk", snapshot=True, observed_at=_now(18))
    _ingest(tmp_path, "2026-07-29T17:30:00")
    names = [t.name for t in mc.plan(_now(18), tmp_path, ["desk"])]
    assert names == ["backup"]


def test_current_bars_keep_draining_fundamentals_backlog(tmp_path):
    _desk(tmp_path, "desk", snapshot=True, observed_at=_now(18))
    _ingest(tmp_path, "2026-07-29T17:30:00", remaining_stale=197)

    tasks = mc.plan(_now(18), tmp_path, ["desk"])

    assert [task.name for task in tasks] == ["backup", "fundamentals"]
    assert tasks[-1].command[-1] == "--fundamentals-only"
    assert "197 fundamentals still due" in tasks[-1].reason


def test_missed_full_ingest_is_not_piled_up_with_fundamentals_job(tmp_path):
    _desk(tmp_path, "desk", snapshot=True)
    _ingest(tmp_path, "2026-07-27T17:30:00", remaining_stale=197)

    names = [task.name for task in mc.plan(_now(18), tmp_path, ["desk"])]
    assert names == ["backup", "ingest", "scan"]
    assert "fundamentals" not in names


def test_stale_scan_and_missing_snapshot_are_replayed(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=False)
    _ingest(tmp_path, "2026-07-28T17:30:00")
    tasks = mc.plan(_now(10), tmp_path, ["desk"])
    assert [t.name for t in tasks] == ["backup", "scan", "books"]
    assert "desk" in tasks[1].reason and "desk" in tasks[2].reason
    assert tasks[1].command[-1] == "desk"


def test_catchup_targets_only_the_stale_desks(tmp_path):
    _desk(tmp_path, "stale-a", watchlist_age_s=3 * 3600, snapshot=True)
    _desk(tmp_path, "fresh", observed_at=_now(10), snapshot=True)
    _desk(tmp_path, "stale-b", watchlist_age_s=3 * 3600, snapshot=True)
    _ingest(tmp_path, "2026-07-29T17:30:00")

    scan = next(t for t in mc.plan(
        _now(10), tmp_path, ["stale-a", "fresh", "stale-b"]
    ) if t.name == "scan")

    assert scan.command == (
        "bash", str(mc.REPO / "cron" / "scan.sh"), "stale-a", "stale-b")


def test_recent_degraded_scan_is_cooled_down_instead_of_retried_every_tick(tmp_path):
    now = _now(10)
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True,
          degraded=True, health_finished_at=now - timedelta(minutes=15))
    _ingest(tmp_path, "2026-07-29T17:30:00")

    assert [t.name for t in mc.plan(now, tmp_path, ["desk"])] == ["backup"]


def test_degraded_scan_becomes_retryable_after_cooldown(tmp_path):
    now = _now(10)
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True,
          degraded=True,
          health_finished_at=now - timedelta(
              seconds=mc.FAILED_SCAN_RETRY_SECONDS + 1))
    _ingest(tmp_path, "2026-07-29T17:30:00")

    tasks = mc.plan(now, tmp_path, ["desk"])
    scan = next(t for t in tasks if t.name == "scan")
    assert scan.command[-1] == "desk"


def _small_board(root: Path, name: str, entries: int, *, board_after,
                 age_s: int, observed_at: datetime) -> None:
    desk = root / "portfolios" / name
    desk.mkdir(parents=True)
    watchlist = desk / "watchlist.jsonl"
    watchlist.write_text("".join('{"ticker":"T%02d"}\n' % i for i in range(entries)))
    stamp = observed_at.timestamp() - age_s
    os.utime(watchlist, (stamp, stamp))
    health = {"status": "healthy", "degraded": False}
    if board_after is not None:
        health["board_after"] = board_after
    (desk / ".scan_health.json").write_text(json.dumps(health))


def test_small_board_from_a_healthy_scan_is_not_rescanned(tmp_path):
    """MAX2's trigger scans produce ~15 names. That is its real size, not a
    failed rebuild, so it must not be rescanned every 45 minutes."""
    now = _now(10)
    _small_board(tmp_path, "max2", 15, board_after=15, age_s=45 * 60, observed_at=now)
    _ingest(tmp_path, "2026-07-29T17:30:00")
    assert not mc.watchlist_stale(tmp_path, "max2", now)


def test_small_board_still_refreshes_after_two_hours(tmp_path):
    now = _now(10)
    _small_board(tmp_path, "max2", 15, board_after=15, age_s=3 * 3600, observed_at=now)
    assert mc.watchlist_stale(tmp_path, "max2", now)


def test_small_board_the_scan_did_not_produce_is_still_suspect(tmp_path):
    now = _now(10)
    _small_board(tmp_path, "desk", 5, board_after=150, age_s=45 * 60, observed_at=now)
    assert mc.watchlist_stale(tmp_path, "desk", now)


def test_small_board_without_a_recorded_size_is_still_suspect(tmp_path):
    now = _now(10)
    _small_board(tmp_path, "desk", 5, board_after=None, age_s=45 * 60, observed_at=now)
    assert mc.watchlist_stale(tmp_path, "desk", now)


def test_fundamentals_drain_follows_remaining_due_not_dead_symbols(tmp_path):
    """Dead symbols stay stale forever. Once the latest batch has tried them,
    the catch-up must stop instead of refetching them every tick."""
    _desk(tmp_path, "desk", snapshot=True, observed_at=_now(18))
    _ingest(tmp_path, "2026-07-29T17:30:00", remaining_stale=15, remaining_due=0)
    assert [t.name for t in mc.plan(_now(18), tmp_path, ["desk"])] == ["backup"]


def test_fundamentals_drain_covers_records_about_to_expire(tmp_path):
    _desk(tmp_path, "desk", snapshot=True, observed_at=_now(18))
    _ingest(tmp_path, "2026-07-29T17:30:00", remaining_stale=0, remaining_due=1200)
    tasks = mc.plan(_now(18), tmp_path, ["desk"])
    assert [t.name for t in tasks] == ["backup", "fundamentals"]
    assert "1200 fundamentals still due" in tasks[-1].reason


def test_fundamentals_only_does_not_masquerade_as_full_ingest(tmp_path):
    _ingest(tmp_path, "2026-07-28T17:30:00")
    _ingest(tmp_path, "2026-07-29T17:30:00", mode="fundamentals_only")
    assert mc.last_full_ingest_day(tmp_path).isoformat() == "2026-07-28"


def test_weekend_replays_only_backup_and_missed_ingest(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=99 * 3600)
    tasks = mc.plan(_now(12, day=25), tmp_path, ["desk"])
    assert [t.name for t in tasks] == ["backup", "ingest"]
    assert tasks[-1].command[:2] == ("env", "MCR_ALLOW_WEEKEND_INGEST=1")


def test_weekend_with_current_ingest_runs_no_scan_or_books(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=99 * 3600)
    _ingest(tmp_path, "2026-07-24T17:30:00")
    tasks = mc.plan(_now(12, day=25), tmp_path, ["desk"])
    assert [t.name for t in tasks] == ["backup"]


def test_weekend_can_drain_fundamentals_without_scan_or_books(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=99 * 3600)
    _ingest(tmp_path, "2026-07-24T17:30:00", remaining_stale=24)

    tasks = mc.plan(_now(12, day=25), tmp_path, ["desk"])

    assert [task.name for task in tasks] == ["backup", "fundamentals"]
    assert tasks[-1].command[:2] == ("env", "MCR_ALLOW_WEEKEND_INGEST=1")


def test_run_records_each_result_and_never_scans_after_ingest_failure(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600)
    calls = []

    def runner(task):
        calls.append(task.name)
        return 9 if task.name == "ingest" else 0

    assert mc.run(_now(10), tmp_path, ["desk"], runner=runner) == 1
    assert calls == ["backup", "ingest", "books"]
    status = json.loads(mc.status_path(tmp_path).read_text())
    assert status["status"] == "degraded"
    assert [r["name"] for r in status["results"]] == [
        "backup", "ingest", "scan", "books"]
    assert next(r for r in status["results"] if r["name"] == "ingest")["returncode"] == 9
    scan = next(r for r in status["results"] if r["name"] == "scan")
    assert scan["detail"] == "skipped: ingest failed (exit 9)"


def test_overlap_deferral_is_visible_and_not_reported_healthy(tmp_path):
    """A deferral stays visible as a degraded status record, but it is not a
    process failure: the hosted unit must not fail just because another
    maintenance job owns the lock."""
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True)
    _ingest(tmp_path, "2026-07-29T17:30:00")

    def runner(task):
        return 75 if task.name == "scan" else 0

    assert mc.run(_now(18), tmp_path, ["desk"], runner=runner) == 0
    status = json.loads(mc.status_path(tmp_path).read_text())
    assert status["status"] == "degraded"
    scan = next(row for row in status["results"] if row["name"] == "scan")
    assert scan == {
        "name": "scan",
        "returncode": 75,
        "detail": "deferred: maintenance job already owns its lock",
    }


def test_running_ingest_defers_scan_without_launching_it(tmp_path):
    """A catch-up scan must not pile onto an ingest that already owns Yahoo."""
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True)
    calls = []

    def runner(task):
        calls.append(task.name)
        return 75 if task.name == "ingest" else 0

    # Deferred, not failed: exit 0 so the unit does not fail (2026-10-22).
    assert mc.run(_now(18), tmp_path, ["desk"], runner=runner) == 0
    assert calls == ["backup", "ingest"]

    status = json.loads(mc.status_path(tmp_path).read_text())
    assert [row["name"] for row in status["results"]] == [
        "backup", "ingest", "scan",
    ]
    assert status["results"][-1] == {
        "name": "scan",
        "returncode": 75,
        "detail": "deferred: ingest already owns the shared market-data lock",
    }


def test_timed_out_ingest_suppresses_scan(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True)
    calls = []

    def runner(task):
        calls.append(task.name)
        return 124 if task.name == "ingest" else 0

    assert mc.run(_now(18), tmp_path, ["desk"], runner=runner) == 1
    assert calls == ["backup", "ingest"]
    status = json.loads(mc.status_path(tmp_path).read_text())
    scan = next(row for row in status["results"] if row["name"] == "scan")
    assert scan["detail"] == "skipped: ingest timed out"


def test_failed_fundamentals_catchup_suppresses_scan(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=True)
    _ingest(tmp_path, "2026-07-29T17:30:00", remaining_stale=24)
    calls = []

    def runner(task):
        calls.append(task.name)
        return 9 if task.name == "fundamentals" else 0

    assert mc.run(_now(18), tmp_path, ["desk"], runner=runner) == 1
    assert calls == ["backup", "fundamentals"]
    status = json.loads(mc.status_path(tmp_path).read_text())
    scan = next(row for row in status["results"] if row["name"] == "scan")
    assert scan["detail"] == "skipped: fundamentals failed (exit 9)"


def test_replayed_ingest_leaves_grading_to_the_scheduled_run(tmp_path):
    """Catch-up shares one 2h unit across ingest, scan and update. The ingest
    it replays skips evaluation grading so grading cannot crowd out those
    tasks; grading is idempotent and the next scheduled ingest runs it."""
    for day in (29, 25):  # a weekday and a Saturday
        root = tmp_path / str(day)
        root.mkdir()
        _desk(root, "desk")
        ingest = next(t for t in mc.plan(_now(12, day=day), root, ["desk"])
                      if t.name == "ingest")
        assert ingest.command[0] == "env"
        assert "MCR_INGEST_SKIP_GRADING=1" in ingest.command
        assert ingest.command[-1].endswith("cron/ingest.sh")


def test_evening_ingest_overlap_defers_without_failing_the_unit(tmp_path):
    """2026-10-22: the 17:00 ingest holds the market-data lock ~90 min. Every
    15-min catch-up tick in that window finds the day's ingest due, gets 75
    from cron/ingest.sh, and must exit 0 so mcr-catchup.service does not fail
    (and trip the email observer) every weekday evening."""
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600)
    _ingest(tmp_path, "2026-07-28T17:30:00")
    calls = []

    def runner(task):
        calls.append(task.name)
        return 75 if task.name == "ingest" else 0

    assert mc.run(_now(17, 15), tmp_path, ["desk"], runner=runner) == 0
    assert "scan" not in calls, "no scan may launch while the ingest owns the lock"
    status = json.loads(mc.status_path(tmp_path).read_text())
    assert status["status"] == "degraded"
    ingest = next(r for r in status["results"] if r["name"] == "ingest")
    assert ingest == {"name": "ingest", "returncode": 75,
                      "detail": "deferred: maintenance job already owns its lock"}
    scan = next(r for r in status["results"] if r["name"] == "scan")
    assert scan["returncode"] == 75
    assert scan["detail"] == "deferred: ingest already owns the shared market-data lock"


def test_timed_out_ingest_still_fails_the_unit(tmp_path):
    _desk(tmp_path, "desk")
    _ingest(tmp_path, "2026-07-27T17:30:00")  # Jul 28 is required at noon Jul 29

    def runner(task):
        return 124 if task.name == "ingest" else 0

    assert mc.run(_now(12), tmp_path, ["desk"], runner=runner) == 1
    status = json.loads(mc.status_path(tmp_path).read_text())
    assert status["status"] == "degraded"


def test_a_real_failure_beside_a_deferral_still_fails_the_unit(tmp_path):
    _desk(tmp_path, "desk", watchlist_age_s=3 * 3600, snapshot=False)
    _ingest(tmp_path, "2026-07-29T17:30:00")

    def runner(task):
        return {"scan": 75, "books": 2}.get(task.name, 0)

    assert mc.run(_now(12), tmp_path, ["desk"], runner=runner) == 1
