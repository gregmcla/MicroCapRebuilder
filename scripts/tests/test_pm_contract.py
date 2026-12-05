"""Fault injection at the provider boundary; no network or portfolio state."""
import json
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from jsonschema import ValidationError

import pm_contract as pm


def plan():
    return {"allocation_plan": [], "sells": [], "portfolio_thesis": "Hold cash.", "decision_notes": []}


def client_for(*reasons, text=None):
    responses = [NS(content=[NS(type="text", text=text or json.dumps(plan()))],
                    stop_reason=r, usage=NS(input_tokens=80, output_tokens=500),
                    _request_id=f"request-{i}") for i, r in enumerate(reasons)]
    client = Mock()
    client.with_options.return_value = client
    client.messages.count_tokens.return_value = NS(input_tokens=100)
    streams = []
    for response in responses:
        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        stream.__iter__ = Mock(return_value=iter(()))
        stream.get_final_message.return_value = response
        streams.append(stream)
    client.messages.stream.side_effect = streams
    return client


def call(client, **kw):
    receipts = []
    result = pm.call_plan(client, prompt="evidence", model="claude-opus-4-6", effort="high",
                          on_thinking=lambda _: None, on_output=lambda _: None,
                          on_attempt=receipts.append, **kw)
    return result, receipts


def test_complete_json_with_max_tokens_never_accepted():
    client = client_for("max_tokens", "max_tokens")
    with pytest.raises(ValueError, match="truncated"):
        call(client)
    assert client.messages.stream.call_count == 2


def test_single_recovery_frozen_request_and_no_hidden_retries():
    client = client_for("max_tokens", "end_turn")
    _, receipts = call(client)
    a, b = [c.kwargs for c in client.messages.stream.call_args_list]
    assert a["max_tokens"] == 48000 and b["max_tokens"] == 64000
    assert a["messages"] == b["messages"]
    assert a["output_config"] == b["output_config"]
    client.with_options.assert_called_once_with(max_retries=0)
    assert [r["attempt"] for r in receipts] == [1, 2]
    assert receipts[0]["usage"]["output_tokens"] == 500
    assert receipts[1]["request_id"] == "request-1"


@pytest.mark.parametrize("reason", ["refusal", "pause_turn", "tool_use", ""])
def test_non_completion_never_retried(reason):
    client = client_for(reason)
    with pytest.raises(ValueError, match="did not complete"):
        call(client)
    assert client.messages.stream.call_count == 1


def test_stale_recovery_is_not_dispatched():
    client = client_for("max_tokens")
    with pytest.raises(ValueError):
        call(client, recovery_allowed=lambda: False)
    assert client.messages.stream.call_count == 1


def test_oversized_input_never_generates():
    client = client_for("end_turn")
    client.messages.count_tokens.return_value = NS(input_tokens=128001)
    with pytest.raises(ValueError, match="admission"):
        call(client)
    client.messages.stream.assert_not_called()


def test_default_input_budget_admits_large_bounded_prompt():
    client = client_for("end_turn")
    client.messages.count_tokens.return_value = NS(input_tokens=43827)
    _, receipts = call(client)
    assert client.messages.stream.call_count == 1
    assert receipts[0]["counted_input_tokens"] == 43827
    assert receipts[0]["input_token_ceiling"] == 128000


def test_default_input_budget_admits_a_brief_above_the_old_64k_gate():
    """The ceiling is an admission gate: a brief with the candidate tail
    must not fail the run into mechanical fallback (2026-12-01)."""
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=72000), NS(input_tokens=52000)]
    _, receipts = call(client, sections={"candidates": "top 50 plus the tail"})
    assert client.messages.stream.call_count == 1
    assert receipts[0]["input_token_ceiling"] == 128000
    assert receipts[0]["section_budgets"]["candidates"]["ceiling"] == 64000


def test_default_input_budget_admits_a_full_book_with_both_opt_ins():
    """~80 holdings with price facts plus the 250-line tail is about 114K
    tokens: above the old 96K gate, inside the 128K one (2026-12-04)."""
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [
        NS(input_tokens=114000), NS(input_tokens=28000), NS(input_tokens=59000)]
    _, receipts = call(client, sections={"book_risk": "80 holdings", "candidates": "top 50 plus tail"})
    assert client.messages.stream.call_count == 1
    assert receipts[0]["counted_input_tokens"] == 114000


def test_default_book_risk_admits_max_with_price_facts_on():
    """MAX, 38 holdings, price facts on: 13,242 tokens failed the old 10,000
    ceiling and sent the 2026-12-04 19:28 ET Analyze to mechanical fallback."""
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=60000), NS(input_tokens=13242)]
    _, receipts = call(client, sections={"book_risk": "38 holdings with typed_facts"})
    assert client.messages.stream.call_count == 1
    assert receipts[0]["section_budgets"]["book_risk"] == {
        "input_tokens": 13242,
        "target": 12800,
        "ceiling": 32000,
        "omitted": False,
        "truncated": False,
    }


def test_default_book_risk_admits_a_book_twice_max_size():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=90000), NS(input_tokens=26500)]
    call(client, sections={"book_risk": "76 holdings with typed_facts"})
    assert client.messages.stream.call_count == 1


def test_book_risk_still_fails_closed_above_new_ceiling():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=90000), NS(input_tokens=32001)]
    with pytest.raises(ValueError, match="book_risk 32001 > 32000; no evidence omitted"):
        call(client, sections={"book_risk": "oversized book"})
    client.messages.stream.assert_not_called()


def test_explicit_larger_input_budget_still_fails_closed_above_ceiling():
    client = client_for("end_turn")
    client.messages.count_tokens.return_value = NS(input_tokens=64001)
    with pytest.raises(ValueError, match="ceiling 64000"):
        call(client, input_limit=64000)
    client.messages.stream.assert_not_called()


def test_section_limit_never_drops_evidence():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=30000), NS(input_tokens=64001)]
    with pytest.raises(ValueError, match="no evidence omitted"):
        call(client, sections={"candidates": "entire menu"})
    client.messages.stream.assert_not_called()


def test_section_limit_override_is_bounded_and_recorded():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=43827), NS(input_tokens=9000)]
    _, receipts = call(
        client,
        input_limit=64000,
        sections={"memory": "desk memory"},
        section_limits={"memory": (2000, 12000)},
    )
    assert receipts[0]["section_budgets"]["memory"] == {
        "input_tokens": 9000,
        "target": 2000,
        "ceiling": 12000,
        "omitted": False,
        "truncated": False,
    }


def test_default_memory_section_admits_large_bounded_history():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=33215), NS(input_tokens=8570)]
    _, receipts = call(client, sections={"memory": "desk memory"})
    assert receipts[0]["section_budgets"]["memory"]["ceiling"] == 16000


def test_default_market_section_admits_normal_headline_variation():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=33215), NS(input_tokens=4314)]
    _, receipts = call(client, sections={"market": "regime and current headlines"})
    assert receipts[0]["section_budgets"]["market"] == {
        "input_tokens": 4314,
        "target": 2000,
        "ceiling": 16000,
        "omitted": False,
        "truncated": False,
    }


def test_market_section_admits_recorded_max_news_growth_without_dropping_evidence():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=38142), NS(input_tokens=9508)]
    _, receipts = call(client, sections={"market": "recorded MAX market section"})
    assert client.messages.stream.call_count == 1
    assert receipts[0]["counted_input_tokens"] == 38142
    assert receipts[0]["section_budgets"]["market"] == {
        "input_tokens": 9508,
        "target": 2000,
        "ceiling": 16000,
        "omitted": False,
        "truncated": False,
    }


def test_market_section_still_fails_closed_above_new_ceiling():
    client = client_for("end_turn")
    client.messages.count_tokens.side_effect = [NS(input_tokens=50000), NS(input_tokens=16001)]
    with pytest.raises(ValueError, match="market 16001 > 16000"):
        call(client, sections={"market": "oversized market section"})
    client.messages.stream.assert_not_called()


@pytest.mark.parametrize("text", ['{"allocation_plan":[]}', json.dumps(plan())+' {}',
                                  json.dumps(plan()).replace('"sells": []', '"sells": [], "sells": []'),
                                  json.dumps(plan()).replace('"Hold cash."', 'NaN')])
def test_no_partial_or_repaired_json(text):
    with pytest.raises((ValueError, ValidationError)):
        pm.parse_plan(text)


def test_duplicate_or_contradictory_actions_reject_whole_plan():
    data = plan()
    data["sells"] = [dict(ticker="X", shares=1, price=10, reasoning="Exit")]*2
    with pytest.raises(ValueError, match="duplicate"):
        pm.parse_plan(json.dumps(data))


def test_note_budget_drops_notes_without_rejecting_action_plan():
    data = plan()
    data["sells"] = [dict(ticker="X", shares=1, price=10, reasoning="Exit")]
    data["decision_notes"] = [dict(subject="X", hypothesis="x "*50,
                                   watch_condition="y "*5, invalidation="z "*5)] * 7
    cleanup = []
    parsed = pm.parse_plan(json.dumps(data), cleanup_applied=cleanup)
    assert parsed["sells"] == data["sells"]
    assert parsed["decision_notes"] == []
    assert cleanup == ["dropped_decision_notes: exceeds 400 words"]


def test_invalid_narrative_shape_is_nonfatal_but_invalid_action_is_not():
    data = plan()
    data["portfolio_thesis"] = ["wrong type"]
    data["decision_notes"] = "wrong type"
    cleanup = []
    parsed = pm.parse_plan(json.dumps(data), cleanup_applied=cleanup)
    assert parsed["portfolio_thesis"] == ""
    assert parsed["decision_notes"] == []
    assert len(cleanup) == 2

    data = plan()
    data["sells"] = [{"ticker": "X", "shares": 0, "price": 10, "reasoning": "Exit"}]
    with pytest.raises(ValidationError):
        pm.parse_plan(json.dumps(data))


def test_wall_deadline_discards_late_result():
    finished = []
    def work(cancelled):
        time.sleep(.04)
        finished.append(cancelled.is_set())
        return plan()
    with pytest.raises(TimeoutError):
        pm.bounded_call(work, .005)
    time.sleep(.05)
    assert finished == [True]


def test_transport_failure_not_retried_and_usage_unknown():
    client = client_for("end_turn")
    client.messages.stream.side_effect = TimeoutError("interrupted")
    receipts = []
    with pytest.raises(TimeoutError):
        pm.call_plan(client, prompt="x", model="m", effort="high", on_thinking=lambda _: None,
                     on_output=lambda _: None, on_attempt=receipts.append)
    assert client.messages.stream.call_count == 1
    assert receipts[0]["usage"] is None


def test_overflow_number_is_not_finite():
    data = json.dumps(plan()).replace('"Hold cash."', '1e999')
    with pytest.raises(ValueError, match="Non-finite"):
        pm.parse_plan(data)
