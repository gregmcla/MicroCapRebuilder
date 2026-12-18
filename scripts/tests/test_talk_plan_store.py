"""Talk First plan store and baseline (Task 2.1).

Every test runs under the suite's MCR_DATA_DIR (tmp_path); talk_plan resolves
its root per call, so nothing here can reach the real data/ tree.
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import talk_plan  # noqa: E402

PID = "desk"


def _state(rows=None, config=None):
    rows = rows if rows is not None else [
        {"ticker": "IBEX", "shares": 300, "current_price": 12.5, "stop_loss": 11.0},
        {"ticker": "SPCX", "shares": 40, "current_price": 30.0, "stop_loss": 27.0},
    ]
    return SimpleNamespace(positions=pd.DataFrame(rows), config=config or {})


def fake(_pid):
    return _state()


def fake_without_zzzz(_pid):
    return _state()


@pytest.fixture(autouse=True)
def _in_rotation(monkeypatch):
    import portfolio_registry
    status = {"value": "active"}

    def meta(pid):
        return SimpleNamespace(id=pid, status=status["value"],
                               in_rotation=status["value"] in ("active", "incubating"))
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta", meta)
    return status


def _items(limits=(), goals=(), notes=""):
    return {"limits": [dict(x) for x in limits], "goals": [dict(x) for x in goals], "notes": notes}


def _history(pid=PID):
    path = talk_plan.talk_dir(pid) / talk_plan.HISTORY_FILE
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_talk_dir_follows_mcr_data_dir(tmp_path):
    assert talk_plan.talk_dir(PID) == Path(os.environ["MCR_DATA_DIR"]) / "portfolios" / PID / "talk"


def test_talk_dir_refuses_path_like_ids():
    for bad in ("..", "a/b", "", "."):
        with pytest.raises(talk_plan.PlanInvalid):
            talk_plan.talk_dir(bad)


def test_approve_writes_active_plan_and_history():
    plan = talk_plan.approve(PID, _items(limits=[{"text": "  Leave IBEX alone ", "tickers": ["ibex"]}]),
                             load_state=fake)
    active = talk_plan.read_active(PID)
    assert active == plan
    assert plan["limits"] == [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}]
    assert plan["goals"] == [] and plan["notes"] == ""
    assert plan["model"] == "operator" and plan["chat_id"] is None and plan["desk"] == PID
    assert plan["reactivated_from"] is None and plan["edited_from_draft"] is False
    assert len(plan["plan_id"]) == 32
    assert plan["baseline"]["IBEX"] == {"held_shares": 300, "price": 12.5, "stop": 11.0, "source": "books"}
    events = _history()
    assert [e["event"] for e in events] == ["approved"]
    assert events[0]["plan"]["plan_id"] == plan["plan_id"]


def test_new_approval_replaces_active():
    a = talk_plan.approve(PID, _items(notes="first"), load_state=fake)
    b = talk_plan.approve(PID, _items(notes="second"), load_state=fake)
    assert talk_plan.read_active(PID)["plan_id"] == b["plan_id"]
    events = _history()
    assert [e["event"] for e in events] == ["approved", "replaced", "approved"]
    assert events[1]["plan_id"] == a["plan_id"]


def test_retire_is_compare_and_swap():
    a = talk_plan.approve(PID, {"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}], "goals": [], "notes": ""}, load_state=fake)
    b = talk_plan.approve(PID, {"limits": [], "goals": [{"text": "Find an energy name", "tickers": []}], "notes": ""}, load_state=fake)
    assert talk_plan.retire(PID, a["plan_id"], trace_id="t1") is False
    assert talk_plan.read_active(PID)["plan_id"] == b["plan_id"]
    assert talk_plan.retire(PID, b["plan_id"], trace_id="t2") is True
    assert talk_plan.read_active(PID) is None
    consumed = [e for e in _history() if e["event"] == "consumed"]
    assert consumed == [{"event": "consumed", "plan_id": b["plan_id"], "trace_id": "t2",
                         "at": consumed[0]["at"]}]


def test_baseline_marks_unknown_ticker():
    plan = talk_plan.approve(PID, {"limits": [{"text": "No ZZZZ", "tickers": ["zzzz"]}], "goals": [], "notes": ""}, load_state=fake_without_zzzz)
    assert plan["baseline"]["ZZZZ"] == {"held_shares": 0, "price": None, "stop": None, "source": "unknown"}


def test_baseline_chat_facts_win_over_books():
    facts = {"IBEX": {"held_shares": 300, "price": 13.0, "stop": 11.5, "source": "books"},
             "NEWC": {"held_shares": 0, "price": 4.2, "stop": None, "source": "chat"}}
    base = talk_plan.baseline_for({"IBEX", "NEWC", "SPCX"}, _state(), chat_facts=facts)
    assert base["IBEX"]["price"] == 13.0 and base["IBEX"]["source"] == "books"
    assert base["NEWC"] == {"held_shares": 0, "price": 4.2, "stop": None, "source": "chat"}
    assert base["SPCX"] == {"held_shares": 40, "price": 30.0, "stop": 27.0, "source": "books"}


def test_baseline_never_loads_books_without_tickers():
    def boom(_pid):
        raise AssertionError("books read for a plan with no tickers")
    plan = talk_plan.approve(PID, _items(notes="Stay patient"), load_state=boom)
    assert plan["baseline"] == {}


def test_unreadable_active_plan_raises():
    talk_plan.approve(PID, _items(notes="x"), load_state=fake)
    path = talk_plan.talk_dir(PID) / talk_plan.ACTIVE_FILE
    path.write_text("{not json")
    with pytest.raises(talk_plan.PlanUnreadable):
        talk_plan.read_active(PID)
    assert talk_plan.active_approved_at(PID) is None
    path.write_text(json.dumps({"plan_id": "x"}))
    with pytest.raises(talk_plan.PlanUnreadable):
        talk_plan.read_active(PID)


def test_active_approved_at_is_epoch():
    now = datetime(2026, 12, 18, 10, 30, 0)
    talk_plan.approve(PID, _items(notes="x"), load_state=fake, now=now)
    assert talk_plan.active_approved_at(PID) == now.timestamp()
    assert talk_plan.active_approved_at("other") is None


def test_reusable_and_reactivate_after_consume():
    a = talk_plan.approve(PID, _items(limits=[{"text": "Leave IBEX alone", "tickers": ["IBEX"]}],
                                      goals=[{"text": "Find an energy name", "tickers": []}],
                                      notes="Market is down"), load_state=fake)
    assert talk_plan.reusable(PID) is None  # active plan: nothing to reuse
    assert talk_plan.retire(PID, a["plan_id"], trace_id="t1")
    assert talk_plan.reusable(PID)["plan_id"] == a["plan_id"]
    later = datetime.now() + timedelta(minutes=5)
    b = talk_plan.reactivate(PID, a["plan_id"], now=later)
    assert b["plan_id"] != a["plan_id"] and b["reactivated_from"] == a["plan_id"]
    for key in ("limits", "goals", "notes", "as_of", "baseline", "chat_id", "model"):
        assert b[key] == a[key]
    assert b["approved_at"] == later.isoformat(timespec="seconds")
    assert talk_plan.read_active(PID)["plan_id"] == b["plan_id"]
    assert talk_plan.reusable(PID) is None


def test_withdraw_is_compare_and_swap_and_reusable():
    a = talk_plan.approve(PID, _items(notes="x"), load_state=fake)
    assert talk_plan.withdraw(PID, "0" * 32) is False
    assert talk_plan.read_active(PID)["plan_id"] == a["plan_id"]
    assert talk_plan.withdraw(PID, a["plan_id"]) is True
    assert talk_plan.read_active(PID) is None
    assert _history()[-1]["event"] == "withdrawn"
    assert talk_plan.reusable(PID)["plan_id"] == a["plan_id"]


def test_only_most_recent_retired_plan_can_be_reactivated():
    a = talk_plan.approve(PID, _items(notes="a"), load_state=fake)
    talk_plan.retire(PID, a["plan_id"], trace_id="t1")
    b = talk_plan.approve(PID, _items(notes="b"), load_state=fake)
    talk_plan.withdraw(PID, b["plan_id"])
    with pytest.raises(talk_plan.PlanConflict):
        talk_plan.reactivate(PID, a["plan_id"])
    assert talk_plan.reactivate(PID, b["plan_id"])["notes"] == "b"
    with pytest.raises(talk_plan.PlanConflict):  # a plan is active again
        talk_plan.reactivate(PID, b["plan_id"])


def test_validate_rejects_empty_and_oversized_plans():
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"limits": [], "goals": [], "notes": "   "})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"limits": [{"text": "x" * 401, "tickers": []}]})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"notes": "x" * 2001})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"goals": [{"text": "g", "tickers": []}] * 13})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"goals": [{"text": "g", "tickers": [f"T{i}" for i in range(11)]}]})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"goals": [{"text": "g", "tickers": ["not a ticker"]}]})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"goals": [{"text": "   ", "tickers": []}]})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"goals": [{"text": "g", "tickers": [], "extra": 1}]})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items({"notes": "x", "mood": "bold"})
    with pytest.raises(talk_plan.PlanInvalid):
        talk_plan.validate_items(["not", "a", "dict"])
    ok = talk_plan.validate_items({"goals": [{"text": " Trim ", "tickers": ["spcx", "SPCX", "brk.b"]}]})
    assert ok == {"limits": [], "goals": [{"text": "Trim", "tickers": ["SPCX", "BRK.B"]}], "notes": ""}
    assert talk_plan.validate_items({"goals": [{"text": "g"}]})["goals"][0]["tickers"] == []


def test_approve_refuses_paused_desk(_in_rotation):
    _in_rotation["value"] = "paused"
    with pytest.raises(talk_plan.PlanConflict):
        talk_plan.approve(PID, _items(notes="x"), load_state=fake)
    assert not (talk_plan.talk_dir(PID) / talk_plan.ACTIVE_FILE).exists()


def test_approve_refuses_unregistered_desk(monkeypatch):
    import portfolio_registry

    def missing(_pid):
        raise portfolio_registry.RegistryError("no such desk")
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta", missing)
    with pytest.raises(talk_plan.PlanConflict):
        talk_plan.approve(PID, _items(notes="x"), load_state=fake)


def test_approve_never_touches_config(tmp_path):
    desk = Path(os.environ["MCR_DATA_DIR"]) / "portfolios" / PID
    desk.mkdir(parents=True)
    cfg = desk / "config.json"
    cfg.write_text(json.dumps({"strategy_dna": "Keep it simple", "max_positions": 10}))
    before = (cfg.read_bytes(), cfg.stat().st_mtime_ns)
    plan = talk_plan.approve(PID, _items(limits=[{"text": "Leave IBEX alone", "tickers": ["IBEX"]}]),
                             load_state=fake)
    talk_plan.retire(PID, plan["plan_id"], trace_id="t")
    talk_plan.reactivate(PID, plan["plan_id"])
    assert (cfg.read_bytes(), cfg.stat().st_mtime_ns) == before
    assert sorted(p.name for p in desk.iterdir()) == ["config.json", "talk"]


def test_corrupt_history_line_is_skipped():
    a = talk_plan.approve(PID, _items(notes="a"), load_state=fake)
    talk_plan.retire(PID, a["plan_id"], trace_id="t")
    path = talk_plan.talk_dir(PID) / talk_plan.HISTORY_FILE
    with path.open("a") as f:
        f.write("{broken\n")
    assert talk_plan.reusable(PID)["plan_id"] == a["plan_id"]


def test_plan_tickers():
    plan = {"limits": [{"text": "a", "tickers": ["IBEX"]}],
            "goals": [{"text": "b", "tickers": ["SPCX", "IBEX"]}], "notes": ""}
    assert talk_plan.plan_tickers(plan) == {"IBEX", "SPCX"}
