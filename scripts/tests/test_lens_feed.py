#!/usr/bin/env python3
"""What the live feed adds for The Lens. A failure here must never touch a plan."""

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_allocator  # noqa: E402
import analysis_progress as ap  # noqa: E402
import llm_provider  # noqa: E402
import pm_contract as pm  # noqa: E402
from openai_sse import VALID_PLAN, client_for_events, stream_events  # noqa: E402


def _emitter(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path)
    return ap.ProgressEmitter("demo")


def test_plan_text_tail_is_bounded(tmp_path, monkeypatch):
    em = _emitter(tmp_path, monkeypatch)
    em.plan_text_chunk("x" * ap.MAX_PLAN_CHARS)
    em.plan_text_chunk("END")
    assert len(em.doc["plan_text"]) == ap.MAX_PLAN_CHARS
    assert em.doc["plan_text"].endswith("END")


def test_plan_text_reset_clears_a_failed_attempt(tmp_path, monkeypatch):
    em = _emitter(tmp_path, monkeypatch)
    em.plan_text_chunk("first attempt")
    em.plan_text_reset()
    em.plan_text_chunk("second")
    assert em.doc["plan_text"] == "second"


def test_plan_text_emit_is_a_noop_without_a_run():
    ap.emit_plan_text("nothing listens")
    ap.emit_plan_reset()


def _candidate(ticker, **facts):
    return {
        "ticker": ticker,
        "composite_score": 70.0,
        "evidence_facts": [{"field": k, "value": v} for k, v in facts.items()],
    }


def test_brief_ready_reports_presented_not_scored():
    scored = [_candidate(f"T{i}", price_momentum=80) for i in range(497)]
    prompt = "x\n  INDICATORS: WTI Crude $103.27 (+1.0%), VIX $19.45 (-0.5%), US 10Y $4.99 (+0.1%)\ny"
    top = ai_allocator._brief_payload(scored, False, "SIDEWAYS", prompt)
    assert top["presented"] == 50
    assert len(top["facts"]) == 50
    assert ai_allocator._brief_payload(scored, True, "SIDEWAYS", prompt)["presented"] == 497


def test_brief_payload_reads_the_values_the_prompt_prints():
    c = _candidate("FRO", price_momentum=81.7, earnings_growth_score=70.1, quality_score=77,
                   value_timing=94.9, volume_score=51, volatility_score=46, industry="Oil & Gas Midstream")
    prompt = "x\n  INDICATORS: WTI Crude $103.27 (+1.0%), Brent $116.72 (+0.8%), VIX $19.45 (-0.5%), US 10Y $4.99 (+0.1%)\ny"
    p = ai_allocator._brief_payload([c], False, "SIDEWAYS", prompt)
    assert p["regime"] == "SIDEWAYS"
    assert p["facts"]["FRO"] == {"ind": "Oil & Gas Midstream", "pm": 81.7, "eg": 70.1, "q": 77, "vt": 94.9, "vol": 51, "calm": 46}
    assert p["macro"] == [["WTI Crude", "$103.27"], ["Brent", "$116.72"], ["VIX", "19.45"], ["US 10Y", "4.99%"]]


def test_brief_payload_does_not_change_the_candidates():
    scored = [_candidate("FRO", price_momentum=81.7)]
    before = copy.deepcopy(scored)
    ai_allocator._brief_payload(scored, False, None, "no indicators here")
    assert scored == before


def test_brief_payload_survives_missing_pieces():
    p = ai_allocator._brief_payload([{"ticker": "A"}], False, None, "")
    assert p["presented"] == 1 and p["macro"] == [] and p["facts"] == {}


PLAN = json.dumps({"allocation_plan": [], "sells": [], "portfolio_thesis": "Hold cash.", "decision_notes": []})


def _anthropic(text_events):
    resp = NS(content=[NS(type="text", text=PLAN)], stop_reason="end_turn",
              usage=NS(input_tokens=1, output_tokens=2), _request_id="r")
    client = Mock()
    client.with_options.return_value = client
    client.messages.count_tokens.return_value = NS(input_tokens=100)
    stream = Mock()
    stream.__enter__ = Mock(return_value=stream)
    stream.__exit__ = Mock(return_value=False)
    stream.__iter__ = Mock(return_value=iter(text_events))
    stream.get_final_message.return_value = resp
    client.messages.stream.side_effect = [stream]
    return client


def _deltas(*parts):
    return [NS(delta=NS(type="text_delta", text=p)) for p in parts]


def test_on_text_receives_deltas():
    got = []
    pm.call_plan(_anthropic(_deltas('{"ok"', ": true}")), prompt="evidence", model="claude-opus-4-6", effort="high",
                 on_thinking=lambda _: None, on_output=lambda _: None, on_attempt=lambda _: None, on_text=got.append)
    assert got == ['{"ok"', ": true}"]


def test_emitter_failure_never_breaks_the_call():
    def boom(_):
        raise RuntimeError("progress bug")

    result = pm.call_plan(_anthropic(_deltas('{"ok": true}')), prompt="evidence", model="claude-opus-4-6", effort="high",
                          on_thinking=lambda _: None, on_output=lambda _: None, on_attempt=lambda _: None, on_text=boom)
    assert result.content[0].text == PLAN


def test_a_retry_clears_the_failed_attempts_words():
    first = NS(content=[NS(type="text", text="cut off")], stop_reason="max_tokens", usage=NS(input_tokens=1, output_tokens=2), _request_id="a")
    second = NS(content=[NS(type="text", text=PLAN)], stop_reason="end_turn", usage=NS(input_tokens=1, output_tokens=2), _request_id="b")
    client = Mock()
    client.with_options.return_value = client
    client.messages.count_tokens.return_value = NS(input_tokens=100)
    streams = []
    for response in (first, second):
        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        stream.__iter__ = Mock(return_value=iter(_deltas(response.content[0].text)))
        stream.get_final_message.return_value = response
        streams.append(stream)
    client.messages.stream.side_effect = streams
    seen = []
    pm.call_plan(client, prompt="evidence", model="claude-opus-4-6", effort="high", on_thinking=lambda _: None,
                 on_output=lambda _: None, on_attempt=lambda _: None, on_text=seen.append, on_retry=seen.clear)
    assert seen == [PLAN]


def test_call_plan_still_works_without_on_text():
    result = pm.call_plan(_anthropic(_deltas("x")), prompt="evidence", model="claude-opus-4-6", effort="high",
                          on_thinking=lambda _: None, on_output=lambda _: None, on_attempt=lambda _: None)
    assert result.stop_reason == "end_turn"


def _openai(**options):
    return llm_provider.call_openai_response(
        client_for_events(stream_events()),
        prompt="PROMPT", model="gpt-test", effort="high",
        max_output_tokens=32000, timeout=600.0, **options,
    )


def test_openai_on_text_receives_deltas():
    got = []
    _openai(on_text=got.append)
    assert "".join(got) == VALID_PLAN


def test_openai_emitter_failure_never_breaks_the_call():
    def boom(_):
        raise RuntimeError("progress bug")

    assert _openai(on_text=boom).content[0].text == VALID_PLAN


def test_openai_plan_fixture_is_json():
    assert json.loads(VALID_PLAN)
