"""The 60-second Analyze cache yields to a newer plan (Talk First, Task 2.5)."""
import json
import os
import time
from types import SimpleNamespace

import pytest

import analysis_service
import talk_plan

PID = "_test_cache_plan"


@pytest.fixture
def desk(monkeypatch):
    import portfolio_registry
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta",
                        lambda pid: SimpleNamespace(id=pid, status="active", in_rotation=True))
    calls = []

    def fake_run(dry_run=True, portfolio_id=None, mode="full"):
        calls.append(portfolio_id)
        return {"trace_id": f"fresh-{len(calls)}", "summary": {}}
    import unified_analysis
    monkeypatch.setattr(unified_analysis, "run_unified_analysis", fake_run)
    monkeypatch.setattr(analysis_service, "_retry_pending_finalizations", lambda _pid: None)
    monkeypatch.setattr(analysis_service, "_commit_resolved_cycle", lambda _pid, _s: None)
    slot = analysis_service.slot_path(PID)
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text(json.dumps({"trace_id": "cached", "summary": {}}))
    return SimpleNamespace(slot=slot, calls=calls)


def _analyze():
    return analysis_service.analyze(PID, refresh_watchlist=False, serializer=lambda r: r)


def test_cache_used_without_a_plan(desk):
    assert _analyze()["trace_id"] == "cached" and desk.calls == []


def test_cache_used_when_plan_older_than_slot(desk):
    talk_plan.approve(PID, {"notes": "x"}, now=_from_epoch(time.time() - 30))
    assert _analyze()["trace_id"] == "cached" and desk.calls == []


def test_cache_skipped_when_plan_newer_than_slot(desk):
    old = time.time() - 20
    os.utime(desk.slot, (old, old))
    talk_plan.approve(PID, {"notes": "Be aggressive today"})
    assert _analyze()["trace_id"] == "fresh-1" and desk.calls == [PID]


def test_unreadable_plan_does_not_break_the_cache(desk):
    d = talk_plan.talk_dir(PID)
    d.mkdir(parents=True)
    (d / talk_plan.ACTIVE_FILE).write_text("{bad")
    assert _analyze()["trace_id"] == "cached"


def _from_epoch(ts):
    from datetime import datetime
    return datetime.fromtimestamp(ts)
