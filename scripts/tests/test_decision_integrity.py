"""Regression tests for the system-wide decision-integrity contract."""

from unittest.mock import patch

from ai_allocator import _convert_to_reviewed_actions, _validate_allocation
from market_regime import MarketRegime
from unified_analysis import _refresh_ai_candidate_prices


def _candidate(ticker="AAA", price=100.0):
    return {
        "ticker": ticker,
        "current_price": price,
        "factor_scores": {"price_momentum": 80.0},
        "composite_score": 75.0,
        "evidence": {
            "business_summary": "Makes mission-critical industrial controls.",
            "revenue_growth": 0.20,
            "price_momentum": 80.0,
        },
    }


def _buy(**overrides):
    out = {
        "ticker": "AAA",
        "shares": 100,
        "price": 100.0,
        "stop_loss": 90.0,
        "take_profit": 125.0,
        "reasoning": "grounded test buy",
        "mandate_fit": {
            "dna_quote": "mission-critical businesses",
            "evidence_fields": ["business_summary", "revenue_growth"],
            "reasoning": "The supplied description and growth field support the fit.",
        },
    }
    out.update(overrides)
    return out


def test_open_session_refreshes_price_and_drops_unpriced_candidates():
    candidates = [_candidate("AAA", 90.0), _candidate("BBB", 80.0)]
    with patch("data_freshness.market_status", return_value="OPEN"), \
         patch("unified_analysis.fetch_prices_batch",
               return_value=({"AAA": 101.0}, ["BBB"], {}, {})), \
         patch("unified_analysis.public_api_configured", return_value=False):
        out = _refresh_ai_candidate_prices(candidates)
    assert [c["ticker"] for c in out] == ["AAA"]
    assert out[0]["current_price"] == 101.0
    assert out[0]["scan_price"] == 90.0
    assert out[0]["decision_price_fresh"] is True


def test_closed_session_keeps_last_bar_but_labels_it_not_fresh():
    candidates = [_candidate("AAA", 90.0)]
    with patch("data_freshness.market_status", return_value="CLOSED"):
        out = _refresh_ai_candidate_prices(candidates)
    assert out[0]["current_price"] == 90.0
    assert out[0]["decision_price_source"] == "last_regular_bar"
    assert out[0]["decision_price_fresh"] is False


def test_configured_max_position_is_the_actual_resulting_cap():
    data = {"allocation_plan": [_buy(shares=500)], "sells": []}
    buys, _ = _validate_allocation(
        data, 100_000, 100_000, [_candidate()], max_position_pct=12.0,
    )
    assert buys[0]["shares"] == 120


def test_mandate_fit_requires_real_dna_quote_and_supplied_fields():
    dna = "Own mission-critical businesses with long reinvestment runways."
    data = {"allocation_plan": [_buy()], "sells": []}
    buys, _ = _validate_allocation(
        data, 100_000, 100_000, [_candidate()], strategy_dna=dna,
        require_mandate_evidence=True,
    )
    assert len(buys) == 1

    bad = _buy(mandate_fit={
        "dna_quote": "a phrase the mandate never said",
        "evidence_fields": ["secret_fact_not_in_prompt"],
        "reasoning": "invented",
    })
    rejected, _ = _validate_allocation(
        {"allocation_plan": [bad], "sells": []}, 100_000, 100_000,
        [_candidate()], strategy_dna=dna, require_mandate_evidence=True,
    )
    assert rejected == []


def test_ai_allocator_does_not_fabricate_a_confidence_probability():
    reviewed = _convert_to_reviewed_actions(
        [{
            "ticker": "AAA", "shares": 10, "price": 100.0,
            "stop_loss": 90.0, "take_profit": 125.0,
            "reasoning": "test", "factor_scores": {},
            "composite_score": 75.0, "mandate_fit": _buy()["mandate_fit"],
        }],
        [], MarketRegime.SIDEWAYS,
    )
    assert reviewed[0].confidence is None
