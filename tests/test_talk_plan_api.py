"""Talk First plan API (Task 2.6): approve / read / withdraw / reactivate."""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PID = "talk-desk"


@pytest.fixture
def client(monkeypatch):
    from portfolio_registry import save_registry
    save_registry({"default_portfolio": PID, "portfolios": {PID: {
        "id": PID, "name": PID, "universe": "microcap", "created": "2026-01-01T00:00:00",
        "starting_capital": 100000.0, "status": "active", "exclude_from_aggregates": False}}})
    import talk_plan
    import pandas as pd
    from types import SimpleNamespace
    monkeypatch.setattr(talk_plan, "_default_load_state", lambda _pid: SimpleNamespace(
        positions=pd.DataFrame([{"ticker": "IBEX", "shares": 300, "current_price": 12.5, "stop_loss": 11.0}])))
    from api.main import app
    return TestClient(app)


PLAN = {"limits": [{"text": "Leave IBEX alone", "tickers": ["ibex"]}],
        "goals": [{"text": "Find an energy name", "tickers": []}], "notes": ""}


def test_round_trip(client):
    assert client.get(f"/api/{PID}/talk/plan").json() == {"active": None, "reusable": None, "error": None}
    r = client.post(f"/api/{PID}/talk/plan/approve", json={"plan": PLAN})
    assert r.status_code == 200
    plan = r.json()
    assert plan["baseline"]["IBEX"]["source"] == "books" and plan["model"] == "operator"
    got = client.get(f"/api/{PID}/talk/plan").json()
    assert got["active"]["plan_id"] == plan["plan_id"] and got["reusable"] is None

    assert client.post(f"/api/{PID}/talk/plan/withdraw", json={"plan_id": "0" * 32}).status_code == 409
    r = client.post(f"/api/{PID}/talk/plan/withdraw", json={"plan_id": plan["plan_id"]})
    assert r.status_code == 200 and r.json()["withdrawn"] is True
    got = client.get(f"/api/{PID}/talk/plan").json()
    assert got["active"] is None and got["reusable"]["plan_id"] == plan["plan_id"]

    r = client.post(f"/api/{PID}/talk/plan/reactivate", json={"plan_id": plan["plan_id"]})
    assert r.status_code == 200 and r.json()["reactivated_from"] == plan["plan_id"]
    assert client.get(f"/api/{PID}/talk/plan").json()["active"]["plan_id"] == r.json()["plan_id"]


def test_empty_plan_is_400(client):
    r = client.post(f"/api/{PID}/talk/plan/approve", json={"plan": {"limits": [], "goals": [], "notes": ""}})
    assert r.status_code == 400 and "at least one" in r.json()["detail"]


def test_reactivating_a_non_reusable_plan_is_409(client):
    assert client.post(f"/api/{PID}/talk/plan/reactivate", json={"plan_id": "a" * 32}).status_code == 409


def test_bad_plan_id_is_422_and_unknown_desk_404(client):
    assert client.post(f"/api/{PID}/talk/plan/withdraw", json={"plan_id": "../x"}).status_code == 422
    assert client.get("/api/nope/talk/plan").status_code == 404


def test_unreadable_plan_reads_as_error_not_500(client):
    import talk_plan
    d = talk_plan.talk_dir(PID)
    d.mkdir(parents=True)
    (d / talk_plan.ACTIVE_FILE).write_text("{bad")
    got = client.get(f"/api/{PID}/talk/plan")
    assert got.status_code == 200 and got.json()["active"] is None and "not valid JSON" in got.json()["error"]


def test_paused_desk_is_409(client):
    from portfolio_registry import load_registry, save_registry
    reg = load_registry()
    reg["portfolios"][PID]["status"] = "paused"
    save_registry(reg)
    assert client.post(f"/api/{PID}/talk/plan/approve", json={"plan": PLAN}).status_code == 409
