"""
System event feed (Control Room Stage 1, task 1.3).

scripts/system_events.py aggregates existing on-disk records — decision-trace
index (ANALYZE), trace execute steps (EXECUTE), scan-health history (SCAN),
pipeline status (BOOKS), maintenance record (MAINT) — into one newest-first
feed for the ribbon. Read-only; hermetic here via the isolated MCR_DATA_DIR.
"""
import json
import os
from pathlib import Path

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _isolated_data_dir() -> Path:
    return Path(os.environ["MCR_DATA_DIR"])


def _seed_trace(sp, trace_id: str, timestamp: str, *, approved: int = 0,
                vetoed: int = 0, execute_step: dict | None = None,
                disposition: str | None = None) -> None:
    ddir = sp.portfolio_dir / "decisions"
    ddir.mkdir(parents=True, exist_ok=True)
    trace = {
        "trace_id": trace_id, "portfolio_id": sp.portfolio_id,
        "portfolio_name": sp.portfolio_id, "analyze_mode": "full",
        "branch": "ai_driven", "started_at": timestamp,
        "completed_at": timestamp, "duration_ms": 1000,
        "final_summary": {"approved": approved, "vetoed": vetoed},
        "config_snapshot": {}, "steps": [], "execute_step": execute_step,
    }
    if disposition:
        trace["disposition"] = {"state": disposition, "note": "",
                                "recorded_at": timestamp}
    (ddir / f"{trace_id}.json").write_text(json.dumps(trace))
    with (ddir / ".index.jsonl").open("a") as f:
        f.write(json.dumps({
            "trace_id": trace_id, "timestamp": timestamp, "mode": "full",
            "branch": "ai_driven", "approved": approved, "modified": 0,
            "vetoed": vetoed, "tickers": [], "proposal_ids": [],
        }) + "\n")


def _seed_scan_history(sp, rows: list[dict]) -> None:
    path = sp.portfolio_dir / ".scan_health_history.jsonl"
    with path.open("a") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def _seed_pipeline_status(name: str, doc: dict) -> None:
    status_dir = _isolated_data_dir() / "pipeline_status"
    status_dir.mkdir(parents=True, exist_ok=True)
    (status_dir / name).write_text(json.dumps(doc))


def _seed_full_feed(seed_portfolio):
    sp = seed_portfolio(starting_capital=10_000.0)
    _seed_trace(sp, "t-old", "2026-07-30T09:00:00", approved=2, vetoed=1,
                execute_step={
                    "step_type": "execute", "step_name": "execute",
                    "started_at": "2026-07-30T09:05:00", "duration_ms": 900,
                    "error": None, "proposal_ids_processed": ["p1"],
                    "transactions_written": [
                        {"proposal_id": "p1", "transaction_id": "tx1",
                         "ticker": "AAPL", "action": "BUY", "shares": 10,
                         "price": 100.0},
                    ],
                    "drops": [],
                })
    _seed_trace(sp, "t-new", "2026-07-30T10:00:00", approved=0, vetoed=0)
    _seed_scan_history(sp, [
        {"finished_at": "2026-07-30T08:00:00", "status": "healthy",
         "universe": 100, "bars_covered": 90, "scored": 80, "survivors": 40,
         "candidates": 20, "board_after": 50, "elapsed_seconds": 12.0,
         "degraded": False},
        {"finished_at": "2026-07-30T11:00:00", "status": "degraded",
         "universe": 100, "bars_covered": 20, "scored": 10, "survivors": 5,
         "candidates": 2, "board_after": 20, "elapsed_seconds": 30.0,
         "degraded": True},
    ])
    _seed_pipeline_status(f"{sp.portfolio_id}.json", {
        "timestamp": "2026-07-30T09:06:00", "portfolio_id": sp.portfolio_id,
        "ai_mode": "claude", "proposed": {"buys": 1, "sells": 1},
        "executed": {"buys": 1, "sells": 1}, "dropped": [],
    })
    _seed_pipeline_status("maintenance_catchup.json", {
        "status": "ok", "started_at": "2026-07-30T07:00:00",
        "finished_at": "2026-07-30T07:10:00", "tasks": [], "results": [],
    })
    return sp


def test_recent_events_kinds_levels_and_order(seed_portfolio):
    from system_events import recent_events

    sp = _seed_full_feed(seed_portfolio)
    events = recent_events()

    timestamps = [e["ts"] for e in events]
    assert timestamps == sorted(timestamps, reverse=True), "must be newest first"

    kinds = [e["kind"] for e in events]
    assert kinds.count("ANALYZE") == 2
    assert kinds.count("EXECUTE") == 1
    assert kinds.count("SCAN") == 2
    assert kinds.count("BOOKS") == 1
    assert kinds.count("MAINT") == 1

    for e in events:
        assert e["level"] in ("ok", "warn", "fault")
        assert e["text"]
        assert "meta" in e

    execute = [e for e in events if e["kind"] == "EXECUTE"][0]
    assert execute["ts"] == "2026-07-30T09:05:00"
    assert execute["level"] == "ok"
    assert execute["portfolio_id"] == sp.portfolio_id
    assert execute["meta"]["trace_id"] == "t-old"
    assert execute["meta"]["transactions"] == 1

    degraded_scan = [e for e in events
                     if e["kind"] == "SCAN" and e["ts"] == "2026-07-30T11:00:00"][0]
    assert degraded_scan["level"] == "warn"
    healthy_scan = [e for e in events
                    if e["kind"] == "SCAN" and e["ts"] == "2026-07-30T08:00:00"][0]
    assert healthy_scan["level"] == "ok"

    books = [e for e in events if e["kind"] == "BOOKS"][0]
    assert books["level"] == "ok"
    maint = [e for e in events if e["kind"] == "MAINT"][0]
    assert maint["level"] == "ok"
    assert maint["portfolio_id"] is None


def test_since_and_limit_filters(seed_portfolio):
    from system_events import recent_events

    _seed_full_feed(seed_portfolio)

    recent = recent_events(since_iso="2026-07-30T09:30:00")
    assert recent, "expected events after 09:30"
    assert all(e["ts"] > "2026-07-30T09:30:00" for e in recent)
    kinds = {e["kind"] for e in recent}
    assert kinds == {"ANALYZE", "SCAN"}, kinds  # 10:00 analyze + 11:00 scan

    top2 = recent_events(limit=2)
    assert len(top2) == 2
    assert [e["ts"] for e in top2] == ["2026-07-30T11:00:00", "2026-07-30T10:00:00"]


def test_books_anomalies_read_warn(seed_portfolio):
    from system_events import recent_events

    sp = seed_portfolio(starting_capital=10_000.0)
    _seed_pipeline_status(f"{sp.portfolio_id}.json", {
        "timestamp": "2026-07-30T09:40:00", "portfolio_id": sp.portfolio_id,
        "ai_mode": "mechanical_fallback", "proposed": {"buys": 2, "sells": 0},
        "executed": {"buys": 0, "sells": 0}, "dropped": [],
    })

    books = [e for e in recent_events() if e["kind"] == "BOOKS"
             and e["portfolio_id"] == sp.portfolio_id]
    assert len(books) == 1
    assert books[0]["level"] == "warn"


def test_execute_event_without_fills_reads_warn(seed_portfolio):
    from system_events import recent_events

    sp = seed_portfolio(starting_capital=10_000.0)
    _seed_trace(sp, "t-drop", "2026-07-30T09:00:00", approved=1,
                execute_step={
                    "step_type": "execute", "step_name": "execute",
                    "started_at": "2026-07-30T09:02:00", "duration_ms": 500,
                    "error": None, "proposal_ids_processed": [],
                    "transactions_written": [],
                    "drops": [{"proposal_id": "p1", "ticker": "AAPL",
                               "reason": "insufficient cash",
                               "dropped_at": "cash"}],
                })

    execute = [e for e in recent_events() if e["kind"] == "EXECUTE"
               and e["portfolio_id"] == sp.portfolio_id]
    assert len(execute) == 1
    assert execute[0]["level"] == "warn"
    assert execute[0]["meta"]["drops"] == 1


def test_api_system_events(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app

    _seed_full_feed(seed_portfolio)
    client = TestClient(app)

    r = client.get("/api/system/events", params={"limit": 3})
    assert r.status_code == 200
    body = r.json()
    assert "generated_at" in body
    assert len(body["events"]) == 3

    r = client.get("/api/system/events", params={"since": "2026-07-30T10:30:00"})
    assert r.status_code == 200
    assert all(e["ts"] > "2026-07-30T10:30:00" for e in r.json()["events"])
