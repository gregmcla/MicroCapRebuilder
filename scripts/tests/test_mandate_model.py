"""mandate_model: one batch call, validated. The transport is mocked; no real call."""
import json

import httpx
import pytest

import mandate_model as mm
import talk_transport as tt
from .mandate_fakes import companies, fake_client

DNA = "Invest only in AI companies."


def _call(client, tickers=("NVDA", "AMD"), **kw):
    return mm.call_batch(client, DNA, companies(*tickers, **kw), timeout_s=10)


def test_request_wire_shape():
    client, cap = fake_client()
    _call(client)
    req = cap.requests[-1]
    body = json.loads(req.content)
    assert body["model"] == "claude-sonnet-5-5" == mm.MANDATE_MODEL
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    enum = body["output_config"]["format"]["schema"]["properties"]["verdicts"]["items"]["properties"]["verdict"]
    assert enum == {"enum": ["in", "out", "borderline"]}
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    assert body["fallbacks"] == "default"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["system"][0]["text"].endswith("MANDATE:\n" + DNA)
    assert json.loads(body["messages"][0]["content"])["companies"][0]["ticker"] == "NVDA"


def test_system_text_is_the_spec_copy():
    text = mm.system_text("DNA HERE")
    assert text.startswith("Here is a desk's mandate. Judge whether each company's business falls inside")
    assert "- borderline: a material but non-core part of the business" in text
    assert text.endswith("MANDATE:\nDNA HERE")
    assert mm.PROMPT_VERSION == 1 and mm.BATCH_SIZE == 40


def test_valid_batch_returns_every_ticker():
    client, _ = fake_client(lambda t: {"NVDA": "in", "AMD": "borderline"}[t])
    res = _call(client)
    assert res.ok and res.error is None
    assert set(res.verdicts) == {"NVDA", "AMD"}
    assert res.verdicts["NVDA"] == {"verdict": "in", "reason": "Judged NVDA.", "basis": "description"}
    assert res.verdicts["AMD"]["verdict"] == "borderline"
    assert res.model == "claude-sonnet-5-5" and not res.fell_back
    assert res.input_tokens == 1200 and res.output_tokens == 300
    assert res.cost_usd == pytest.approx((1200 * 2.0 + 300 * 10.0) / 1e6)


def test_basis_is_name_only_when_no_summary():
    client, _ = fake_client()
    res = _call(client, summary="")
    assert {v["basis"] for v in res.verdicts.values()} == {"name_only"}


def test_echo_matches_case_insensitively():
    def mutate(rows):
        return [{**r, "ticker": " " + r["ticker"].lower() + " "} for r in rows]
    client, _ = fake_client(mutate=mutate)
    res = mm.call_batch(client, DNA, companies("BRK.B", "AMD"), timeout_s=10)
    assert res.ok and set(res.verdicts) == {"BRK.B", "AMD"}


def test_missing_ticker_fails_whole_batch():
    client, _ = fake_client(mutate=lambda rows: rows[:-1])
    res = _call(client)
    assert not res.ok and res.verdicts == {} and "missing" in res.error
    assert res.cost_usd > 0  # the response was billed


def test_extra_ticker_fails_whole_batch():
    client, _ = fake_client(mutate=lambda rows: rows + [{"ticker": "ZZZ", "verdict": "in", "reason": "x"}])
    res = _call(client)
    assert not res.ok and res.verdicts == {} and "unexpected" in res.error


def test_duplicate_ticker_fails_whole_batch():
    client, _ = fake_client(mutate=lambda rows: rows + rows[:1])
    res = _call(client)
    assert not res.ok and res.verdicts == {} and "duplicate" in res.error


def test_bad_enum_and_empty_reason_fail():
    client, _ = fake_client(mutate=lambda rows: [{**rows[0], "verdict": "maybe"}] + rows[1:])
    assert not _call(client).ok
    client, _ = fake_client(mutate=lambda rows: [{**rows[0], "reason": "  "}] + rows[1:])
    assert not _call(client).ok


def test_malformed_json_fails():
    client, _ = fake_client(raw_text="{not json")
    res = _call(client)
    assert not res.ok and res.verdicts == {} and "JSON" in res.error
    client, _ = fake_client(raw_text=json.dumps({"nope": []}))
    assert not _call(client).ok


def test_refusal_fails():
    client, _ = fake_client(stop_reason="refusal", raw_text="")
    res = _call(client)
    assert not res.ok and "refusal" in res.error and res.verdicts == {}


def test_max_tokens_fails():
    client, _ = fake_client(stop_reason="max_tokens")
    res = _call(client)
    assert not res.ok and "max_tokens" in res.error


def test_http_500_and_timeout_fail_without_raising():
    client, cap = fake_client(status=500)
    res = _call(client)
    assert not res.ok and res.verdicts == {} and res.cost_usd == 0.0
    client, _ = fake_client(error=httpx.ReadTimeout("slow"))
    res = _call(client)
    assert not res.ok and res.verdicts == {}


def test_no_retries():
    client, cap = fake_client(status=500)
    _call(client)
    assert cap.n == 1


def test_no_client_fails_without_raising():
    res = mm.call_batch(None, DNA, companies("NVDA"), timeout_s=5)
    assert not res.ok and res.error == "no client"


def test_cost_prices_fallback_attempt_as_its_own_model():
    its = [{"type": "message", "model": "claude-sonnet-5-5", "input_tokens": 1000, "output_tokens": 0,
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
           {"type": "fallback_message", "model": "claude-sonnet-5", "input_tokens": 1000, "output_tokens": 500,
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 400}]
    client, _ = fake_client(model="claude-sonnet-5", iterations=its)
    res = _call(client)
    assert res.ok and res.fell_back and res.model == "claude-sonnet-5"
    expected = (1000 * 2.00 + 1000 * 2.00 + 400 * 0.20 + 500 * 10.00) / 1e6
    assert res.cost_usd == pytest.approx(expected)
    assert res.input_tokens == 2400 and res.output_tokens == 500


def test_unknown_model_priced_at_the_top_rates():
    resp = {"model": "claude-mystery", "usage": {"input_tokens": 1000, "output_tokens": 100}}
    assert mm.cost_usd(resp) == pytest.approx((1000 * 5.0 + 100 * 25.0) / 1e6)


def test_estimate_40_names():
    assert mm.estimate_request_usd(40) == pytest.approx((14600 * 2 + 6000 * 10) / 1e6)
    assert mm.estimate_request_usd(0) == pytest.approx(600 * 2 / 1e6)


def test_get_client_is_none_without_a_key(monkeypatch):
    import ai_review
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    assert mm.get_client() is None
