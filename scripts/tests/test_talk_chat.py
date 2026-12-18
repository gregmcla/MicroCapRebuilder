"""Talk First chats (Task 3.3) with a fake client. No real model calls."""
import copy
import json
import threading
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

import portfolio_journal
import talk_chat as tc
import talk_plan
import talk_transport as tt

PID = "chatdesk"


def _state():
    positions = pd.DataFrame([{"ticker": "IBEX", "shares": 300, "avg_cost_basis": 10.0, "current_price": 12.5,
                               "market_value": 3750.0, "unrealized_pnl_pct": 25.0, "stop_loss": 11.0,
                               "take_profit": 16.0, "entry_date": "", "sector": "Technology"}])
    return SimpleNamespace(positions=positions, transactions=pd.DataFrame(), snapshots=pd.DataFrame(),
                           cash=96_250.0, total_equity=100_000.0, num_positions=1,
                           config={"strategy_dna": "Buy small growers.", "memory_enabled": True},
                           portfolio_id=PID, timestamp=datetime(2026, 12, 17, 16, 5), stale_alerts={})


class _Msg:
    def __init__(self, d):
        self._d = d

    def to_dict(self):
        return copy.deepcopy(self._d)


class _Stream:
    def __init__(self, response, gate=None):
        self.response = response
        self.gate = gate

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        if self.gate is not None:
            self.gate.wait(5)
        for b in self.response["content"]:
            if b.get("type") == "thinking":
                yield SimpleNamespace(type="content_block_delta",
                                      delta=SimpleNamespace(type="thinking_delta", thinking=b["thinking"]))

    def close(self):
        pass

    def get_final_message(self):
        return _Msg(self.response)


def _answer(text="Fine.", *, stop_reason="end_turn", model=tt.TALK_MODEL, content=None, usage=None,
            stop_details=None):
    return {"model": model, "stop_reason": stop_reason, "stop_details": stop_details,
            "content": content if content is not None else
            [{"type": "thinking", "thinking": "considering", "signature": "s"}, {"type": "text", "text": text}],
            "usage": usage or {"input_tokens": 2000, "output_tokens": 500,
                               "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}


class FakeClient:
    def __init__(self, answers, count=3000, gate=None):
        self.answers = list(answers)
        self.requests = []
        self.count = count
        self.gate = gate
        self.messages = SimpleNamespace(count_tokens=self._count)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def with_options(self, **_kw):
        return self

    def _count(self, **kw):
        assert "betas" not in kw and "extra_body" not in kw
        return SimpleNamespace(input_tokens=self.count)

    def _stream(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        return _Stream(self.answers.pop(0), self.gate)


@pytest.fixture(autouse=True)
def desk(tmp_path, monkeypatch):
    import portfolio_registry
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta",
                        lambda pid: SimpleNamespace(id=pid, status="active", in_rotation=True))
    monkeypatch.setattr(talk_plan, "_default_load_state", lambda _pid: _state())
    (tmp_path / "portfolios" / PID).mkdir(parents=True)
    return tmp_path


def _start():
    return tc.start_chat(PID, now=datetime(2026, 12, 18, 9, 30), load_state=lambda _pid: _state())["chat_id"]


def test_turn_appends_user_then_assistant():
    cid = _start()
    rec = tc.send_turn(PID, cid, "Should we trim IBEX?", client=FakeClient([_answer("Not yet.")]))
    assert rec["text"] == "Not yet." and rec["thinking_summary"] == "considering"
    kinds = [r["type"] for r in tc.read_chat(PID, cid)["records"]]
    assert kinds == ["context", "user", "assistant"]
    chat = tc.read_chat(PID, cid)
    assert "system_text" not in chat["records"][0] and chat["spent_usd"] == rec["cost_usd"] > 0
    assert chat["busy"] is False


def test_history_is_echoed_append_only():
    cid = _start()
    client = FakeClient([_answer("One."), _answer("Two.")])
    tc.send_turn(PID, cid, "first", client=client)
    tc.send_turn(PID, cid, "second", client=client)
    a, b = (r["messages"] for r in client.requests)

    def strip(ms):
        return [{**m, "content": [{k: v for k, v in c.items() if k != "cache_control"} for c in m["content"]]}
                for m in ms]
    assert strip(b[:len(a)]) == strip(a)
    assert [m["role"] for m in b] == ["user", "assistant", "user"]
    assert client.requests[0]["system"] == client.requests[1]["system"]


def test_cache_breakpoints_on_system_and_last_user():
    cid = _start()
    client = FakeClient([_answer("One."), _answer("Two.")])
    tc.send_turn(PID, cid, "first", client=client)
    tc.send_turn(PID, cid, "second", client=client)
    req = client.requests[1]
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    marks = [c for m in req["messages"] for c in m["content"] if "cache_control" in c]
    assert marks == [req["messages"][-1]["content"][-1]]
    assert req["betas"] == [tt.FALLBACK_BETA] and req["extra_body"] == {"fallbacks": "default"}


def test_turn_refused_when_plan_room_would_be_lost():
    with pytest.raises(tc.CeilingReached) as exc:
        tc.admit(1.80, 0.70, kind="message")
    assert exc.value.spent_usd == 1.80 and "$1.80 of its $3.00" in str(exc.value)
    tc.admit(1.80, 0.70, kind="make_plan")
    with pytest.raises(tc.CeilingReached):
        tc.admit(2.50, 0.70, kind="make_plan")


def test_ceiling_checked_before_the_call():
    cid = _start()
    big = {"input_tokens": 0, "output_tokens": 140_000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    client = FakeClient([_answer(usage=big)])
    tc.send_turn(PID, cid, "first", client=client)          # costs $2.80
    with pytest.raises(tc.CeilingReached):
        tc.send_turn(PID, cid, "second", client=client)
    assert len(client.requests) == 1
    assert [r["type"] for r in tc.read_chat(PID, cid)["records"]] == ["context", "user", "assistant"]


def test_cost_prices_each_attempt_by_its_model():
    usage = {"iterations": [
        {"type": "message", "input_tokens": 1_000_000, "output_tokens": 0},
        {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 0,
         "cache_read_input_tokens": 1_000_000, "output_tokens": 1_000_000}]}
    assert tc.call_cost_usd(usage, tt.TALK_MODEL) == pytest.approx(4.0 + 0.5 + 25.0)
    assert tc.call_cost_usd({"input_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000}, "x") \
        == pytest.approx(5.0 + 6.25)


def test_refusal_recorded_plainly():
    cid = _start()
    refused = _answer(stop_reason="refusal", content=[], stop_details={"type": "refusal", "category": "cyber"})
    client = FakeClient([refused, _answer("Back.")])
    rec = tc.send_turn(PID, cid, "risky", client=client)
    assert rec["stop_reason"] == "refusal" and rec["stop_details"]["category"] == "cyber" and rec["text"] == ""
    tc.send_turn(PID, cid, "again", client=client)
    # the refused pair is not echoed, so roles still alternate
    assert [m["role"] for m in client.requests[1]["messages"]] == ["user"]


def test_fallback_turn_records_serving_model():
    cid = _start()
    content = [{"type": "thinking", "thinking": "a", "signature": "s1"},
               {"type": "fallback", "from": {"model": tt.TALK_MODEL}, "to": {"model": "claude-opus-4-8"}},
               {"type": "text", "text": "From the fallback."}]
    usage = {"input_tokens": 10, "output_tokens": 10, "iterations": [
        {"type": "message", "input_tokens": 10, "output_tokens": 5},
        {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 10, "output_tokens": 10}]}
    client = FakeClient([_answer(model="claude-opus-4-8", content=content, usage=usage), _answer("Next.")])
    rec = tc.send_turn(PID, cid, "q", client=client)
    assert rec["model"] == "claude-opus-4-8" and rec["fell_back"] is True
    tc.send_turn(PID, cid, "q2", client=client)
    echoed = client.requests[1]["messages"][1]["content"]
    assert [b["type"] for b in echoed] == ["fallback", "text"]


def test_concurrent_turn_is_busy():
    cid = _start()
    gate = threading.Event()
    client = FakeClient([_answer("slow")], gate=gate)
    t = threading.Thread(target=tc.send_turn, args=(PID, cid, "first"), kwargs={"client": client})
    t.start()
    try:
        for _ in range(100):
            if client.requests:
                break
            threading.Event().wait(0.02)
        assert tc.read_chat(PID, cid)["busy"] is True
        assert tc.read_progress(PID, cid)["status"] == "running"
        with pytest.raises(tc.TalkBusy):
            tc.send_turn(PID, cid, "second", client=FakeClient([_answer()]))
    finally:
        gate.set()
        t.join(5)
    assert tc.read_progress(PID, cid)["status"] == "idle"


def test_plan_draft_validated_and_recorded():
    cid = _start()
    good = json.dumps({"limits": [{"text": "Leave IBEX alone", "tickers": ["ibex"]}], "goals": [], "notes": ""})
    client = FakeClient([_answer(good), _answer(json.dumps({"limits": [], "goals": [], "notes": ""}))])
    draft = tc.draft_plan(PID, cid, client=client)
    assert draft["type"] == "plan_draft" and draft["draft"]["limits"][0]["tickers"] == ["IBEX"]
    req = client.requests[0]
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["messages"][-1]["content"][0]["text"] == tc.MAKE_PLAN_TEXT
    with pytest.raises(tc.PlanDraftInvalid, match="at least one"):
        tc.draft_plan(PID, cid, client=client)
    kinds = [r["type"] for r in tc.read_chat(PID, cid)["records"]]
    assert kinds == ["context", "user", "assistant", "plan_draft", "user", "assistant"]

    ctx = tc.approval_context(PID, cid, draft["draft_id"], {"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}]})
    assert ctx["model"] == tt.TALK_MODEL and ctx["edited_from_draft"] is False
    assert ctx["as_of"] == "2026-12-18T09:30:00" and ctx["chat_facts"]["IBEX"]["source"] == "books"
    edited = tc.approval_context(PID, cid, draft["draft_id"], {"notes": "changed"})
    assert edited["edited_from_draft"] is True
    plan = talk_plan.approve(PID, {"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}]}, **ctx)
    assert plan["chat_id"] == cid and plan["baseline"]["IBEX"]["held_shares"] == 300.0


def _tree(root):
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


def test_chat_never_writes_config_or_books(desk):
    d = desk / "portfolios" / PID
    (d / "config.json").write_text("{}")
    (d / "positions.csv").write_text("ticker\nIBEX\n")
    (d / "journal.md").write_text("notes")
    before = {k: v for k, v in _tree(desk).items()}
    cid = _start()
    good = json.dumps({"limits": [], "goals": [], "notes": "patience"})
    client = FakeClient([_answer("ok"), _answer(good)])
    tc.send_turn(PID, cid, "hi", client=client)
    tc.draft_plan(PID, cid, client=client)
    after = _tree(desk)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed and all("/talk/" in k for k in changed)


def test_no_client_is_explicit(monkeypatch):
    import ai_review
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    cid = _start()
    with pytest.raises(tc.NoClient, match="No Anthropic key"):
        tc.send_turn(PID, cid, "hi")
    assert [r["type"] for r in tc.read_chat(PID, cid)["records"]] == ["context"]


def test_failed_call_is_recorded_and_dropped_from_history():
    cid = _start()

    class Boom(FakeClient):
        def _stream(self, **kw):
            raise ConnectionError("network down")

    with pytest.raises(ConnectionError):
        tc.send_turn(PID, cid, "first", client=Boom([]))
    assert [r["type"] for r in tc.read_chat(PID, cid)["records"]] == ["context", "user", "error"]
    client = FakeClient([_answer()])
    tc.send_turn(PID, cid, "second", client=client)
    assert [m["role"] for m in client.requests[0]["messages"]] == ["user"]
    assert tc.read_progress(PID, cid)["status"] == "idle"


def test_unknown_chat_and_paused_desk(monkeypatch):
    with pytest.raises(tc.ChatNotFound):
        tc.read_chat(PID, "a" * 32)
    with pytest.raises(tc.ChatNotFound):
        tc.send_turn(PID, "../etc", "x", client=FakeClient([]))
    import portfolio_registry
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta",
                        lambda pid: SimpleNamespace(id=pid, status="paused", in_rotation=False))
    with pytest.raises(talk_plan.PlanConflict):
        _start()
