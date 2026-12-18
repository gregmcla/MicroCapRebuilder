"""Talk First chat endpoints (Task 3.4), with talk_chat's client faked."""
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "tests"))

PID = "talk-desk"


def _state():
    positions = pd.DataFrame([{"ticker": "IBEX", "shares": 300, "avg_cost_basis": 10.0, "current_price": 12.5,
                               "market_value": 3750.0, "unrealized_pnl_pct": 25.0, "stop_loss": 11.0,
                               "take_profit": 16.0, "entry_date": "", "sector": "Technology"}])
    return SimpleNamespace(positions=positions, transactions=pd.DataFrame(), snapshots=pd.DataFrame(),
                           cash=96_250.0, total_equity=100_000.0, num_positions=1,
                           config={"strategy_dna": "Buy small growers."}, portfolio_id=PID,
                           timestamp=datetime(2026, 12, 17, 16, 5), stale_alerts={})


@pytest.fixture
def api(tmp_path, monkeypatch):
    from portfolio_registry import save_registry
    save_registry({"default_portfolio": PID, "portfolios": {PID: {
        "id": PID, "name": PID, "universe": "microcap", "created": "2026-01-01T00:00:00",
        "starting_capital": 100000.0, "status": "active", "exclude_from_aggregates": False}}})
    import decision_trace
    import portfolio_journal
    import talk_context
    import talk_plan
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    monkeypatch.setattr(decision_trace, "_DATA_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(talk_context, "_default_load_state", lambda _pid: _state())
    monkeypatch.setattr(talk_plan, "_default_load_state", lambda _pid: _state())
    from api.main import app
    return TestClient(app)


def _fake(monkeypatch, answers):
    from test_talk_chat import FakeClient
    import ai_review
    client = FakeClient(answers)
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: client)
    return client


def _answer(text):
    from test_talk_chat import _answer as a
    return a(text)


def test_start_read_turn_and_progress(api, monkeypatch):
    r = api.post(f"/api/{PID}/talk")
    assert r.status_code == 200
    cid = r.json()["chat_id"]
    assert r.json()["ceiling_usd"] == 3.0 and r.json()["spent_usd"] == 0.0
    assert api.get(f"/api/{PID}/talk/{cid}/progress").json() == {"status": "idle"}
    _fake(monkeypatch, [_answer("Hold IBEX.")])
    t = api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "IBEX?"})
    assert t.status_code == 200 and t.json()["text"] == "Hold IBEX."
    chat = api.get(f"/api/{PID}/talk/{cid}").json()
    assert [rec["type"] for rec in chat["records"]] == ["context", "user", "assistant"]
    assert "system_text" not in chat["records"][0]


def test_plan_route_not_taken_as_chat_id(api):
    assert api.get(f"/api/{PID}/talk/plan").json() == {"active": None, "reusable": None, "error": None}
    assert api.get(f"/api/{PID}/talk/{'a' * 32}").status_code == 404
    assert api.get(f"/api/{PID}/talk/not-a-chat").status_code == 422


def test_turn_status_codes(api, monkeypatch):
    import talk_chat
    cid = api.post(f"/api/{PID}/talk").json()["chat_id"]
    assert api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": ""}).status_code == 422
    assert api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "x" * 4001}).status_code == 422

    import ai_review
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    r = api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "hi"})
    assert r.status_code == 503 and r.json()["detail"] == "No Anthropic key is set on this server."

    def busy(*a, **k):
        raise talk_chat.TalkBusy("The PM is still answering the last message.")
    monkeypatch.setattr(talk_chat, "send_turn", busy)
    assert api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "hi"}).status_code == 409

    def over(*a, **k):
        raise talk_chat.CeilingReached(2.9, 3.0, "This chat has cost $2.90 of its $3.00 limit.")
    monkeypatch.setattr(talk_chat, "send_turn", over)
    r = api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "hi"})
    assert r.status_code == 409 and r.json() == {"detail": "This chat has cost $2.90 of its $3.00 limit.",
                                                 "spent_usd": 2.9, "ceiling_usd": 3.0}

    def down(*a, **k):
        raise ConnectionError("network down")
    monkeypatch.setattr(talk_chat, "send_turn", down)
    r = api.post(f"/api/{PID}/talk/{cid}/turn", json={"message": "hi"})
    assert r.status_code == 502 and "network down" in r.json()["detail"]


def test_unknown_chat_turn_is_404(api, monkeypatch):
    _fake(monkeypatch, [])
    assert api.post(f"/api/{PID}/talk/{'b' * 32}/turn", json={"message": "hi"}).status_code == 404


def test_paused_desk_cannot_start(api):
    from portfolio_registry import load_registry, save_registry
    reg = load_registry()
    reg["portfolios"][PID]["status"] = "paused"
    save_registry(reg)
    assert api.post(f"/api/{PID}/talk").status_code == 409


def test_plan_draft_and_approval_carry_the_chat_baseline(api, monkeypatch):
    cid = api.post(f"/api/{PID}/talk").json()["chat_id"]
    _fake(monkeypatch, [_answer(json.dumps({"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}],
                                            "goals": [], "notes": ""})),
                        _answer(json.dumps({"limits": [], "goals": [], "notes": ""}))])
    d = api.post(f"/api/{PID}/talk/{cid}/plan-draft")
    assert d.status_code == 200
    draft = d.json()
    bad = api.post(f"/api/{PID}/talk/{cid}/plan-draft")
    assert bad.status_code == 422 and "at least one" in bad.json()["detail"]

    r = api.post(f"/api/{PID}/talk/plan/approve",
                 json={"plan": draft["draft"], "chat_id": cid, "draft_id": draft["draft_id"]})
    assert r.status_code == 200
    plan = r.json()
    assert plan["chat_id"] == cid and plan["model"] == "claude-opus-5-5" and plan["edited_from_draft"] is False
    assert plan["baseline"]["IBEX"] == {"held_shares": 300.0, "price": 12.5, "stop": 11.0, "source": "books"}
    chat = api.get(f"/api/{PID}/talk/{cid}").json()
    assert plan["as_of"] == chat["as_of"]

    assert api.post(f"/api/{PID}/talk/plan/approve",
                    json={"plan": draft["draft"], "chat_id": cid, "draft_id": "c" * 32}).status_code == 404
    assert api.post(f"/api/{PID}/talk/plan/approve",
                    json={"plan": draft["draft"], "draft_id": draft["draft_id"]}).status_code == 400
