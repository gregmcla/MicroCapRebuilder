"""
Home's per-desk "PM's last call" (2026-10-26 Home redesign).

Law under test: /api/{pid}/decisions/latest-call returns the latest FULL
Analyze in brief (time, the thesis the PM wrote, validated buys and sells)
without the client loading whole ~100 KB traces, and it never creates the
decisions directory for a desk that has none.
"""
import json

from fastapi.testclient import TestClient

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _write(decisions, trace_id, mode, thesis_raw, validations):
    decisions.mkdir(parents=True, exist_ok=True)
    (decisions / f"{trace_id}.json").write_text(json.dumps({"trace_id": trace_id, "steps": [
        {"step_name": "ai_allocator_call", "raw_response": thesis_raw},
        {"step_name": "ai_allocator_validate", "validations": validations},
    ]}))
    with (decisions / ".index.jsonl").open("a") as f:
        f.write(json.dumps({"trace_id": trace_id, "timestamp": f"2026-10-2{len(trace_id) % 9}T10:00:00",
                            "mode": mode}) + "\n")


def test_latest_full_call_in_brief(seed_portfolio):
    import decision_trace
    from api.main import app

    sp = seed_portfolio(starting_capital=10_000.0)
    decisions = decision_trace._DATA_DIR / sp.portfolio_id / "decisions"
    _write(decisions, "old-full", "full", json.dumps({"portfolio_thesis": "Old thesis."}), [])
    _write(decisions, "new-full", "full",
           "```json\n" + json.dumps({"portfolio_thesis": " Rotate into tankers. "}) + "\n```",
           [{"action_type": "BUY", "accepted": True}, {"action_type": "BUY", "accepted": False},
            {"action_type": "SELL", "accepted": True}, {"action_type": "BUY", "accepted": True}])
    _write(decisions, "later-buys-only", "buys_only", json.dumps({"portfolio_thesis": "Buys only."}), [])

    body = TestClient(app).get(f"/api/{sp.portfolio_id}/decisions/latest-call").json()
    assert body["trace_id"] == "new-full"
    assert body["thesis"] == "Rotate into tankers."
    assert (body["buys"], body["sells"]) == (2, 1)


def test_no_history_is_empty_and_writes_nothing(seed_portfolio):
    import decision_trace

    sp = seed_portfolio(starting_capital=10_000.0)
    decisions = decision_trace._DATA_DIR / sp.portfolio_id / "decisions"
    if decisions.exists():
        for child in decisions.iterdir():
            child.unlink()
        decisions.rmdir()
    assert decision_trace.latest_call(sp.portfolio_id) == {"trace_id": None}
    assert not decisions.exists()
