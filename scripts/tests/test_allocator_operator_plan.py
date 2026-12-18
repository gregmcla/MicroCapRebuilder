"""The operator plan in the allocator, on both providers (Talk First, Task 2.4).

No real model calls: the Anthropic path runs the real ``pm_contract.call_plan``
against a fake client; the OpenAI path monkeypatches ``call_openai_response``.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_allocator  # noqa: E402
import pm_contract  # noqa: E402
from test_prompt_render_extraction import GOLDEN, MACRO, golden_inputs  # noqa: E402

PLAN = {
    "plan_id": "a" * 32, "desk": "_test_golden", "chat_id": None, "model": "operator",
    "created_at": "2026-12-11T16:05:00", "approved_at": "2026-12-11T16:05:00",
    "as_of": "2026-12-11T16:05:00",
    "limits": [{"text": "Leave SPCX alone", "tickers": ["SPCX"]}],
    "goals": [{"text": "Find an energy name", "tickers": []}],
    "notes": "", "baseline": {"SPCX": {"held_shares": 40, "price": 26.0, "stop": 27.0, "source": "books"}},
    "edited_from_draft": False, "reactivated_from": None,
}

RESPONSE = {"limits": [{"item": 1, "status": "not_followed", "why": "SPCX breached its stop."}],
            "goals": [{"item": 1, "status": "done", "why": "ABCD is an energy name."}],
            "departures": [{"plan_said": "Leave SPCX alone", "proposed": "Sell SPCX",
                            "because": "Its stop was breached."}]}


def _body(plan_response="absent"):
    body = {"allocation_plan": [], "sells": [{"ticker": "SPCX", "shares": 40, "price": 26.0,
                                              "reasoning": "Stop breached."}],
            "portfolio_thesis": "Hold the rest.", "decision_notes": []}
    if plan_response != "absent":
        body["plan_response"] = plan_response
    return json.dumps(body)


class FakeAnthropic:
    """Enough of anthropic.Anthropic for pm_contract.call_plan."""

    def __init__(self, text, stop_reason="end_turn", raises=None):
        self.text, self.stop_reason, self.raises = text, stop_reason, raises
        self.requests = []
        self.messages = self

    def with_options(self, **_kw):
        return self

    def count_tokens(self, **_kw):
        return NS(input_tokens=100)

    def stream(self, **kw):
        self.requests.append(kw)
        if self.raises:
            raise self.raises
        outer = self

        class _S:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                return iter(())

            def get_final_message(self):
                return NS(content=[NS(type="text", text=outer.text)], stop_reason=outer.stop_reason,
                          usage=NS(input_tokens=100, output_tokens=50), model="claude-test",
                          _request_id="r")
        return _S()

    @property
    def prompt(self):
        return self.requests[0]["messages"][0]["content"]


class Trace:
    trace_id = "_test_golden_trace"

    def __init__(self):
        self.steps = []

    def add_step(self, step):
        self.steps.append(step)

    def step(self, name):
        return next(s for s in self.steps if s.step_name == name)


@pytest.fixture
def run(monkeypatch):
    """run(client, operator_plan=..., provider=...) with the golden desk; validation
    keeps nothing (so every parsed proposal is a rejected one) unless told otherwise."""
    monkeypatch.setattr("portfolio_config.constraint_policy_from_config", lambda _c: object())
    monkeypatch.setattr("portfolio_constraint_bridge.apply_constraints", lambda **kw: NS(
        actions=list(kw["actions"]), report=NS(decisions=[]), drops=[]))
    monkeypatch.setattr("capital_preservation.get_preservation_status", lambda _pid: None)

    def _run(client, *, operator_plan=None, provider="anthropic", validate=None, mode="full",
             trace=None):
        inputs = golden_inputs()
        # The golden brief's held facts (the real ones carry today's as_of).
        monkeypatch.setattr("ai_allocator._held_position_evidence",
                            lambda _state, *, evaluated_at: inputs["held_evidence_map"])
        state = inputs["state"]
        state.config = {**state.config, "ai_model": "claude-test"}
        if provider == "openai":
            state.config = {**state.config, "ai_provider": "openai", "ai_model": "gpt-test"}
        monkeypatch.setattr("ai_allocator.get_ai_client", lambda: client)
        monkeypatch.setattr("ai_allocator.get_openai_client", lambda: client)
        monkeypatch.setattr("ai_allocator._validate_allocation", validate or (lambda *a, **k: ([], [])))
        with patch("ai_allocator.get_macro_context", return_value=MACRO):
            return ai_allocator.run_ai_allocation(
                state=state, layer1_sells=[], scored_candidates=inputs["scored_candidates"],
                sector_map=inputs["sector_map"], regime=inputs["regime"],
                strategy_dna=inputs["strategy_dna"], info_cache={}, regime_analysis=inputs["regime_analysis"],
                prompt_extras=None, mode=mode, trace=trace,
                effective_stops={"IBEX": {"recommended_stop": 11.8, "stop_type": "trailing"}},
                operator_plan=operator_plan,
            )
    return _run


def test_block_present_only_with_active_plan(run):
    trace = Trace()
    client = FakeAnthropic(_body(RESPONSE))
    run(client, operator_plan=PLAN, trace=trace)
    step = trace.step("ai_allocator_prompt")
    assert "operator_plan" in step.blocks_included
    assert "OPERATOR PLAN (written by the operator, Greg, before this run." in client.prompt
    assert '"plan_response": {' in client.prompt and "plan_response is required this run" in client.prompt
    budgets = trace.step("ai_allocator_call").section_budgets
    assert "operator_plan" in budgets
    assert trace.step("ai_allocator_call").schema_version == pm_contract.PLAN_SCHEMA_VERSION

    trace = Trace()
    client = FakeAnthropic(_body())
    run(client, trace=trace)
    assert "operator_plan" not in trace.step("ai_allocator_prompt").blocks_included
    assert "OPERATOR PLAN" not in client.prompt and "plan_response" not in client.prompt
    assert "operator_plan" not in trace.step("ai_allocator_call").section_budgets
    assert trace.step("ai_allocator_call").schema_version == "pm-plan-v1"


def test_block_sits_after_mission_and_before_the_strategy_change(run):
    client = FakeAnthropic(_body(RESPONSE))
    run(client, operator_plan=PLAN)
    p = client.prompt
    assert p.index("YOUR MANDATE") < p.index("OPERATOR PLAN") < p.index("PORTFOLIO STATE")


def test_claude_path_returns_plan_response_and_consumes(run):
    client = FakeAnthropic(_body(RESPONSE))
    out = run(client, operator_plan=PLAN)
    assert out.ai_mode == "claude"
    assert out.operator_plan_id == PLAN["plan_id"]
    assert out.plan_consumed is True
    assert out.plan_response == RESPONSE and out.plan_response_problem is None
    fmt = client.requests[0]["output_config"]["format"]["schema"]
    assert "plan_response" in fmt["required"]


def test_openai_path_prompts_and_checks_plan_response(run, monkeypatch):
    captured = {}

    def _call(client, **kw):
        captured.update(kw)
        return NS(content=[NS(type="text", text=_body({"limits": "nope"}))], model="gpt-test",
                  usage=NS(output_tokens=12), stop_reason="completed")
    monkeypatch.setattr("ai_allocator.call_openai_response", _call)
    out = run(object(), operator_plan=PLAN, provider="openai")
    assert "plan_response is required" in captured["prompt"]
    assert out.ai_mode == "openai" and out.plan_consumed is True
    assert out.plan_response is None
    assert out.plan_response_problem.startswith("The plan response did not match its format")
    assert [c["ticker"] for c in out.claim_set] == ["SPCX"]  # the trade was kept for validation


def test_openai_path_valid_response(run, monkeypatch):
    monkeypatch.setattr("ai_allocator.call_openai_response", lambda client, **kw: NS(
        content=[NS(type="text", text=_body(RESPONSE))], model="gpt-test",
        usage=NS(output_tokens=12), stop_reason="completed"))
    out = run(object(), operator_plan=PLAN, provider="openai")
    assert out.plan_response == RESPONSE and out.plan_response_problem is None


def test_missing_plan_response_keeps_trades(run):
    out = run(FakeAnthropic(_body()), operator_plan=PLAN)
    assert out.plan_consumed is True and out.plan_response is None
    assert out.plan_response_problem == "The PM did not include a plan response."
    assert [c["ticker"] for c in out.claim_set] == ["SPCX"]


def test_invalid_plan_response_on_claude_keeps_trades(run):
    bad = {**RESPONSE, "goals": [{"item": 1, "status": "maybe", "why": "x"}]}
    out = run(FakeAnthropic(_body(bad)), operator_plan=PLAN)
    assert out.plan_consumed is True and out.plan_response is None
    assert out.plan_response_problem.startswith("The plan response did not match its format")


def test_out_of_range_item_is_a_problem(run):
    bad = {**RESPONSE, "goals": [{"item": 4, "status": "done", "why": "x"}]}
    out = run(FakeAnthropic(_body(bad)), operator_plan=PLAN)
    assert out.plan_response is None and "G4" in out.plan_response_problem


def test_mechanical_fallback_does_not_consume(run):
    out = run(None, operator_plan=PLAN)  # no client
    assert out.ai_mode == "mechanical_fallback" and out.plan_consumed is False
    assert out.operator_plan_id == PLAN["plan_id"]
    out = run(FakeAnthropic("", raises=RuntimeError("overloaded")), operator_plan=PLAN)
    assert out.ai_mode == "mechanical_fallback" and out.plan_consumed is False
    out = run(FakeAnthropic(_body(RESPONSE), stop_reason="refusal"), operator_plan=PLAN)
    assert out.ai_mode == "mechanical_fallback" and out.plan_consumed is False


def test_guard_drop_on_plan_ticker_is_system_departure(run):
    out = run(FakeAnthropic(_body(RESPONSE)), operator_plan=PLAN)
    assert out.plan_system_departures == [{
        "ticker": "SPCX", "action_type": "SELL", "proposal_id": out.claim_set[0]["proposal_id"],
        "because": "dropped in validation (not-held / phantom stop-breach / share-cap)",
        "source": "system"}]


def test_no_plan_no_change(run):
    client = FakeAnthropic(_body())
    out = run(client)
    # The prompt is the golden brief byte for byte (the golden was built with the
    # same inputs before Talk First existed).
    assert client.prompt == GOLDEN.read_text()
    assert out.operator_plan_id is None and out.plan_consumed is False
    assert out.plan_response is None and out.plan_response_problem is None
    assert out.plan_system_departures == []
    fmt = client.requests[0]["output_config"]["format"]["schema"]
    assert fmt == pm_contract.provider_schema(pm_contract.LOCAL_SCHEMA)


def test_no_plan_openai_response_untouched(run, monkeypatch):
    seen = {}

    def _parse(text):
        data = json.loads(text)
        seen["data"] = data
        return data
    monkeypatch.setattr("ai_allocator._parse_json", _parse)
    monkeypatch.setattr("ai_allocator.call_openai_response", lambda client, **kw: NS(
        content=[NS(type="text", text=_body(RESPONSE))], model="gpt-test",
        usage=NS(output_tokens=12), stop_reason="completed"))
    out = run(object(), provider="openai")
    assert "plan_response" in seen["data"]  # not popped or checked without a plan
    assert out.plan_response is None and out.plan_response_problem is None


def test_plan_in_sells_only_mode_says_so(run):
    client = FakeAnthropic(_body(RESPONSE))
    run(client, operator_plan=PLAN, mode="sells_only")
    assert "This run is sells-only." in client.prompt
