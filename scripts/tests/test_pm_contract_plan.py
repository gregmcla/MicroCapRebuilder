"""The plan-response contract on the Anthropic schema path (Talk First, Task 2.2)."""
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from jsonschema import ValidationError

import pm_contract as pm

valid_core = {"allocation_plan": [], "sells": [{"ticker": "IBEX", "shares": 10, "price": 12.5,
                                                "reasoning": "Trim"}],
              "portfolio_thesis": "Hold cash.", "decision_notes": []}

valid_response = {
    "limits": [{"item": 1, "status": "followed", "why": "Left IBEX alone."}],
    "goals": [{"item": 1, "status": "not_done", "why": "No energy name fit the DNA."}],
    "departures": [],
}


def test_schema_requires_plan_response_only_when_plan_given():
    assert "plan_response" not in pm.schema_for(False)["properties"]
    assert pm.schema_for(False) is pm.LOCAL_SCHEMA
    assert "plan_response" in pm.schema_for(True)["required"]
    assert pm.schema_for(True)["properties"]["plan_response"] == pm.PLAN_RESPONSE
    assert pm.SCHEMA_VERSION == "pm-plan-v1"
    assert pm.PLAN_SCHEMA_VERSION == "pm-plan-v1+operator-plan-v1"


def test_parse_plan_keeps_trades_when_plan_response_invalid():
    cleanup = []
    data = pm.parse_plan(json.dumps({**valid_core, "plan_response": {"limits": "nope"}}), cleanup, plan_given=True)
    assert data["plan_response"] is None and data["sells"] == valid_core["sells"]
    assert data["allocation_plan"] == valid_core["allocation_plan"]
    assert any(c.startswith("dropped_plan_response") for c in cleanup)


def test_parse_plan_missing_plan_response_is_recorded():
    cleanup = []
    data = pm.parse_plan(json.dumps(valid_core), cleanup, plan_given=True)
    assert data["plan_response"] is None
    assert "dropped_plan_response: missing" in cleanup


def test_parse_plan_admits_valid_plan_response():
    cleanup = []
    data = pm.parse_plan(json.dumps({**valid_core, "plan_response": valid_response}), cleanup,
                         plan_given=True)
    assert data["plan_response"] == valid_response and cleanup == []


def test_parse_plan_overlong_why_is_dropped_not_fatal():
    cleanup = []
    bad = {**valid_response, "goals": [{"item": 1, "status": "done", "why": "x" * 601}]}
    data = pm.parse_plan(json.dumps({**valid_core, "plan_response": bad}), cleanup, plan_given=True)
    assert data["plan_response"] is None and data["sells"]
    assert any("maxLength" in c for c in cleanup)


def test_parse_plan_unchanged_without_plan():
    with pytest.raises(ValidationError):
        pm.parse_plan(json.dumps({**valid_core, "plan_response": valid_response}))
    data = pm.parse_plan(json.dumps(valid_core))
    assert "plan_response" not in data


def test_parse_plan_invalid_core_still_fails_with_plan():
    with pytest.raises(ValidationError):
        pm.parse_plan(json.dumps({**valid_core, "sells": "nope", "plan_response": valid_response}),
                      plan_given=True)


def _client(text):
    response = NS(content=[NS(type="text", text=text)], stop_reason="end_turn",
                  usage=NS(input_tokens=80, output_tokens=500), _request_id="r")
    client = Mock()
    client.with_options.return_value = client
    client.messages.count_tokens.return_value = NS(input_tokens=100)
    stream = Mock()
    stream.__enter__ = Mock(return_value=stream)
    stream.__exit__ = Mock(return_value=False)
    stream.__iter__ = Mock(return_value=iter(()))
    stream.get_final_message.return_value = response
    client.messages.stream.side_effect = [stream]
    return client


def _call(client, **kw):
    receipts = []
    pm.call_plan(client, prompt="evidence", model="claude-opus-4-6", effort="high",
                 on_thinking=lambda _: None, on_output=lambda _: None,
                 on_attempt=receipts.append, **kw)
    return receipts


def test_call_plan_admits_operator_plan_section():
    client = _client(json.dumps({**valid_core, "plan_response": valid_response}))
    receipts = _call(client, sections={"operator_plan": "OPERATOR PLAN ..."}, plan_given=True)
    assert receipts[0]["section_budgets"]["operator_plan"]["ceiling"] == 8000
    assert receipts[0]["schema_version"] == pm.PLAN_SCHEMA_VERSION
    fmt = client.messages.stream.call_args.kwargs["output_config"]["format"]
    assert fmt["schema"] == pm.provider_schema(pm.schema_for(True))


def test_call_plan_without_plan_sends_todays_schema():
    client = _client(json.dumps(valid_core))
    receipts = _call(client)
    assert receipts[0]["schema_version"] == "pm-plan-v1"
    fmt = client.messages.stream.call_args.kwargs["output_config"]["format"]
    assert fmt["schema"] == pm.provider_schema(pm.LOCAL_SCHEMA)


def test_call_plan_with_plan_accepts_missing_plan_response():
    client = _client(json.dumps(valid_core))
    _call(client, plan_given=True)  # does not raise: the trades are kept
