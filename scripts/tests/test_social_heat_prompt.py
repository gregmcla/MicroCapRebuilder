"""Social heat in the PM brief, behind the per-desk ``social_heat_prompt`` switch.

Quiet Strength's mandate says "enter only while social heat is stone cold; a
HOT heat reading means sell", but until 2026-11-20 the PM never saw heat: it was
stored on the watchlist and stamped on BUY rows, never put in the prompt. The
switch adds a typed ``social_heat`` fact to every candidate and every holding
from one bounded ApeWisdom read per Analyze.

Off (the default) must leave every other desk's prompt byte-identical. A failed,
empty, disabled or late read must show UNKNOWN, never COLD.
"""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

import social_sentiment
from ai_allocator import (
    _apply_social_heat,
    _build_allocation_prompt,
    _held_position_evidence,
    _validate_allocation,
)
from market_regime import MarketRegime
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    evidence_fact_to_dict,
)
from social_sentiment import HeatReading, read_heat

READ_AT = datetime(2026, 11, 20, 14, 5, tzinfo=timezone.utc)
# QS1 is ranked 34 (HOT); QS2 is outside the top 100 (COLD); HELD is ranked 7.
RANKS = {"QS1": {"rank": 34}, "HELD": {"rank": 7}, "OTHER": {"rank": 80}}


def _fact(field, value, semantic=EvidenceSemantic.DERIVED_RANKING,
          kind=EvidenceKind.DERIVED_SCORE, source="stock_scorer"):
    return evidence_fact_to_dict(EvidenceFact(
        field=field, value=value, kind=kind, semantics=frozenset({semantic}),
        source=source, as_of=READ_AT, age_days=0.0, status=EvidenceStatus.CURRENT,
    ))


def _candidates():
    return [
        {"ticker": "QS1", "current_price": 21.40, "data_completeness": 6,
         "composite_score": 74.2,
         "evidence_facts": [_fact("composite_score", 74.2),
                            _fact("market_cap_m", 812.5, EvidenceSemantic.MARKET_BEHAVIOR,
                                  EvidenceKind.RAW_VALUE, "yfinance.info")]},
        {"ticker": "QS2", "current_price": 9.85, "data_completeness": 5,
         "composite_score": 69.0,
         "evidence_facts": [_fact("composite_score", 69.0)]},
    ]


def _state(config=None):
    positions = pd.DataFrame([{
        "ticker": "HELD", "shares": 400, "avg_cost_basis": 11.00,
        "current_price": 12.50, "market_value": 5_000.0,
        "unrealized_pnl_pct": 13.6, "stop_loss": 10.10, "take_profit": 15.00,
        "entry_date": "2026-11-12",
    }])
    return SimpleNamespace(
        positions=positions, transactions=pd.DataFrame(),
        cash=45_000.0, total_equity=50_000.0, num_positions=1,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0, **(config or {})},
        portfolio_id="_test_social_heat", regime_analysis=None,
    )


def _prompt(state, candidates, held, full_watchlist, key=None):
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, blocks = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=candidates,
            sector_map={"QS1": "Industrials", "QS2": "Technology", "HELD": "Energy"},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=45_000.0, info_cache={}, full_watchlist=full_watchlist,
            regime_analysis=None, prompt_extras=None, portfolio_id=state.portfolio_id,
            mode="full", held_evidence_map=held, social_heat_key=key,
        )
    return prompt, blocks


def _brief(config, full_watchlist, read):
    """What run_ai_allocation does: held facts, then the switch, then the prompt."""
    state = _state(config)
    held = _held_position_evidence(state, evaluated_at=READ_AT)
    candidates, held, key = _apply_social_heat(state.config, _candidates(), held, read=read)
    return _prompt(state, candidates, held, full_watchlist, key)


def _no_read():
    raise AssertionError("ApeWisdom must not be read with the switch off")


def _reading():
    return HeatReading(ranks=dict(RANKS), as_of=READ_AT)


# ── Switch off: nothing read, byte-identical prompt ──────────────────────────


@pytest.mark.parametrize("config", [{}, {"social_heat_prompt": False}])
def test_switch_off_returns_the_same_objects_and_reads_nothing(config):
    candidates, held = _candidates(), {"HELD": []}
    out_c, out_h, key = _apply_social_heat(config, candidates, held, read=_no_read)
    assert out_c is candidates and out_h is held and key is None


@pytest.mark.parametrize("full_watchlist", [True, False])
@pytest.mark.parametrize("config", [{}, {"social_heat_prompt": False}])
def test_switch_off_prompt_is_byte_identical(full_watchlist, config):
    state = _state()
    held = _held_position_evidence(state, evaluated_at=READ_AT)
    before, before_blocks = _prompt(state, _candidates(), held, full_watchlist)
    after, after_blocks = _brief(config, full_watchlist, _no_read)
    assert after == before
    assert after_blocks == before_blocks
    assert "social_heat" not in after and "SOCIAL HEAT" not in after


# ── Switch on: heat on candidates and holdings, with provenance ──────────────


@pytest.mark.parametrize("full_watchlist", [True, False])
def test_switch_on_shows_heat_for_candidates_and_holdings(full_watchlist):
    prompt, blocks = _brief({"social_heat_prompt": True}, full_watchlist, _reading)
    lines = prompt.splitlines()

    def line_for(prefix, after=0):
        idx = next(i for i, ln in enumerate(lines) if ln.strip().startswith(prefix))
        return "\n".join(lines[idx: idx + after + 1])

    # Compact puts facts on the ticker line; detailed puts them 4 lines below.
    span = 0 if full_watchlist else 5
    assert '"social_heat":"HOT"' in line_for("QS1", span)
    assert '"social_heat":"COLD"' in line_for("QS2", span)
    holding = line_for("HELD:")
    assert '"social_heat":"SPIKING"' in holding
    assert "apewisdom@2026-11-20T14:05:00+00:00|0.0d|CURRENT" in holding
    assert "social_heat[RAW_VALUE/MARKET_BEHAVIOR/apewisdom]" in prompt
    assert ("SOCIAL HEAT KEY: social_heat = retail attention by ApeWisdom top-100 "
            "Reddit mention rank, read 2026-11-20 14:05 UTC. SPIKING = rank 1-10, "
            "HOT = rank 11-50, WARM = rank 51-100, COLD = not in the top 100.") in prompt
    assert prompt.count("SOCIAL HEAT KEY") == 1
    assert "UNKNOWN" not in prompt.split("SOCIAL HEAT KEY")[1].splitlines()[0]
    assert "social_heat" in blocks


def test_switch_on_does_not_mutate_the_callers_candidates():
    candidates = _candidates()
    snapshot = [dict(c, evidence_facts=list(c["evidence_facts"])) for c in candidates]
    _apply_social_heat({"social_heat_prompt": True}, candidates, {}, read=_reading)
    assert candidates == snapshot


# ── A missing reading is UNKNOWN, never COLD ─────────────────────────────────


def _raise():
    raise ConnectionError("apewisdom down")


@pytest.mark.parametrize("fetch", [_raise, dict], ids=["fetch-raises", "empty-list"])
@pytest.mark.parametrize("full_watchlist", [True, False])
def test_failed_or_empty_read_shows_unknown_not_cold(fetch, full_watchlist, monkeypatch):
    monkeypatch.delenv("DISABLE_SOCIAL", raising=False)
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", fetch)
    prompt, _ = _brief({"social_heat_prompt": True}, full_watchlist, read_heat)
    assert '"social_heat":"UNKNOWN"' in prompt
    assert '"social_heat":"COLD"' not in prompt
    assert prompt.count('"social_heat":"UNKNOWN"') == 3  # two candidates, one holding
    assert "apewisdom@?|?d|UNKNOWN" in prompt
    key = next(ln for ln in prompt.splitlines() if ln.startswith("SOCIAL HEAT KEY"))
    assert key.endswith("UNKNOWN = no rank reading.")
    assert "read 20" not in key  # no as-of time without a reading


def test_disable_social_skips_the_call(monkeypatch):
    monkeypatch.setenv("DISABLE_SOCIAL", "true")
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", _no_read)
    reading = read_heat()
    assert not reading.ok and reading.heat("QS1") is None
    prompt, _ = _brief({"social_heat_prompt": True}, False, read_heat)
    assert '"social_heat":"UNKNOWN"' in prompt and '"social_heat":"COLD"' not in prompt


def test_slow_read_is_abandoned_at_the_deadline(monkeypatch):
    monkeypatch.delenv("DISABLE_SOCIAL", raising=False)

    def slow():
        time.sleep(2.0)
        return dict(RANKS)

    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", slow)
    started = time.monotonic()
    reading = read_heat(deadline_s=0.2)
    assert time.monotonic() - started < 1.0
    assert not reading.ok and reading.heat("QS1") is None


def test_successful_read_classifies_unranked_as_cold(monkeypatch):
    monkeypatch.delenv("DISABLE_SOCIAL", raising=False)
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", lambda: dict(RANKS))
    reading = read_heat()
    assert reading.ok and reading.as_of is not None
    assert reading.heat("qs1") == "HOT"
    assert reading.heat("QS2") == "COLD"
    assert reading.heat("HELD") == "SPIKING"


# ── The fact is citable: the buy validator sees the same catalog ─────────────


def _cold_buy(value):
    return {
        "ticker": "QS2", "shares": 100, "price": 9.85, "stop_loss": 9.0,
        "take_profit": 12.0, "reasoning": "quiet name at a fresh high",
        "mandate_fit": {
            "dna_quote": "social heat is stone cold",
            "citations": [{"field": "social_heat", "value": value,
                           "kind": "RAW_VALUE", "semantic": "MARKET_BEHAVIOR"}],
            "reasoning": "Heat is cold.",
        },
    }


@pytest.mark.parametrize("reading,value,accepted", [
    (lambda: HeatReading(ranks=dict(RANKS), as_of=datetime.now(timezone.utc)), "COLD", True),
    (HeatReading, "UNKNOWN", False),
], ids=["cold-reading-verifies", "unknown-cannot-support-a-buy"])
def test_heat_citation_flows_into_mandate_validation(reading, value, accepted):
    dna = "Enter only while social heat is stone cold; a HOT heat reading means sell."
    candidates, held, _ = _apply_social_heat(
        {"social_heat_prompt": True}, _candidates(), {}, read=reading)
    buy = _cold_buy(value)
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 45_000, 50_000, candidates,
        strategy_dna=dna, require_mandate_evidence=True, held_evidence_map=held,
    )
    assert (len(buys) == 1) is accepted
    citation = buy["mandate_fit"]["validation"]["citations"][0]
    assert (citation["status"] == "VERIFIED") is accepted


# ── Config contract ──────────────────────────────────────────────────────────


def test_config_switch_must_be_a_boolean_and_survives_prune():
    from config_keys import strip_ignored_keys
    from portfolio_config import ConfigContractError, migrate_config_document

    base = {"starting_capital": 50_000.0, "ai_driven": True}
    assert migrate_config_document({**base, "social_heat_prompt": True})["social_heat_prompt"] is True
    assert "social_heat_prompt" not in migrate_config_document(base)
    with pytest.raises(ConfigContractError, match="social_heat_prompt must be true or false"):
        migrate_config_document({**base, "social_heat_prompt": "true"})
    assert strip_ignored_keys({"social_heat_prompt": True}) == {"social_heat_prompt": True}
