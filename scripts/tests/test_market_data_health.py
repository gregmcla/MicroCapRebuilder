from __future__ import annotations

import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import market_data_health as mdh


ET = ZoneInfo("America/New_York")


def _write_ingest(root, ts="2026-08-21T18:10:00", requested=100, covered=95):
    path = root / "market_store" / "meta" / "ingest_log.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "ts": ts, "requested": requested, "covered": covered,
        "quarantined": 2, "fundamentals_debt": {"failed": 1},
    }) + "\n")


def test_current_full_ingest_is_healthy_on_weekend(tmp_path):
    _write_ingest(tmp_path)
    health = mdh.assess_market_data(
        tmp_path, datetime(2026, 8, 22, 12, tzinfo=ET), tmp_path / "lock")
    assert health["status"] == "healthy"
    assert health["required_ingest_day"] == "2026-08-21"
    assert health["coverage_pct"] == 0.95
    assert health["fundamentals_failed"] == 1


def test_old_full_ingest_is_stale(tmp_path):
    _write_ingest(tmp_path, ts="2026-08-10T18:10:00")
    health = mdh.assess_market_data(
        tmp_path, datetime(2026, 8, 22, 12, tzinfo=ET), tmp_path / "lock")
    assert health["status"] == "stale"
    assert health["needs_attention"] is True
    assert "2026-08-21 is required" in health["reason"]


def test_live_lock_past_deadline_is_stalled(tmp_path, monkeypatch):
    _write_ingest(tmp_path)
    lock = tmp_path / "lock"
    lock.mkdir()
    (lock / "pid").write_text(f"{os.getpid()}\n")
    old = datetime(2026, 8, 22, 10, tzinfo=ET).timestamp()
    os.utime(lock, (old, old))

    health = mdh.assess_market_data(
        tmp_path, datetime(2026, 8, 22, 12, tzinfo=ET), lock)

    assert health["status"] == "stalled"
    assert health["lock_owner_alive"] is True
    assert health["lock_age_seconds"] == 7200


def test_dead_owner_lock_is_stalled(tmp_path):
    lock = tmp_path / "lock"
    lock.mkdir()
    (lock / "pid").write_text("99999999\n")
    health = mdh.assess_market_data(
        tmp_path, datetime(2026, 8, 22, 12, tzinfo=ET), lock)
    assert health["status"] == "stalled"
    assert "no live owner" in health["reason"]
