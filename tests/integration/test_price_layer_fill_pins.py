"""Behaviour pins for the fill paths moved onto price_layer (review phase 9).

Only the call sites moved; execute_approved_actions keeps its shape for the
split in review phase 10. These pin the band edges and the Public.com guard at
the fill and at the decision price, and pass unchanged on the old code.
"""
from unittest.mock import patch

import pandas as pd
import pytest


@pytest.fixture
def public_configured(monkeypatch):
    import public_quotes
    import unified_analysis

    # The old call sites read their own bound name; the layer reads the module.
    monkeypatch.setattr(public_quotes, "is_configured", lambda: True)
    monkeypatch.setattr(unified_analysis, "public_api_configured", lambda: True, raising=False)


def _buy(ticker, price):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": 10, "price": price,
            "stop_loss": round(price * 0.9, 2), "take_profit": round(price * 1.3, 2),
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "AI allocation", "proposal_id": f"proposal-buy-{ticker}",
        },
        "decision": "APPROVE", "ai_reasoning": "test", "confidence": None,
    }


def _fills(sp, ticker, proposed):
    from unified_analysis import execute_approved_actions

    execute_approved_actions(
        {"approved": [_buy(ticker, proposed)], "modified": [], "ai_mode": "claude",
         "portfolio_context": {"sector_map": {}, "operative_stops": {}}},
        portfolio_id=sp.portfolio_id,
    )
    if not sp.transactions_path().exists():
        return []
    txns = pd.read_csv(sp.transactions_path())
    return txns[txns["ticker"] == ticker]["price"].tolist()


def _desk(seed_portfolio):
    return seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "execution": {"open_gap_guard": {"enabled": False}}},
        positions=[], transactions=[],
    )


@pytest.mark.parametrize("live, filled", [
    (130.0, True), (130.01, False), (70.0, True), (69.99, False),
])
def test_fill_band_edges_against_the_prior_close(seed_portfolio, mock_yfinance, mock_public_com, live, filled):
    mock_yfinance.prices = {"AAA": live}
    mock_yfinance.prev_closes = {"AAA": 100.0}

    assert _fills(_desk(seed_portfolio), "AAA", live) == ([live] if filled else [])


@pytest.mark.parametrize("public, fill_price", [
    (102.0, 102.0),    # within 2%: Public.com prices the fill
    (98.0, 98.0),
    (102.01, 100.0),   # past 2%: Yahoo prices it
    (97.99, 100.0),
])
def test_fill_cross_source_tolerance_edges(
    seed_portfolio, mock_yfinance, mock_public_com, public_configured, public, fill_price
):
    mock_yfinance.prices = {"AAA": 100.0}
    mock_yfinance.prev_closes = {"AAA": 100.0}
    mock_public_com.prices = {"AAA": public}

    assert _fills(_desk(seed_portfolio), "AAA", fill_price) == [fill_price]


def test_lone_public_quote_never_prices_a_fill(
    seed_portfolio, mock_yfinance, mock_public_com, public_configured
):
    mock_yfinance.apply_daily_filter = True
    mock_yfinance.prices = {"AAA": 100.0}
    mock_yfinance.prev_closes = {"AAA": 10.0}  # thrown out by the bad-tick band
    mock_public_com.prices = {"AAA": 100.0}

    assert _fills(_desk(seed_portfolio), "AAA", 100.0) == []


def test_fill_skips_public_when_it_is_not_configured(
    seed_portfolio, mock_yfinance, mock_public_com, monkeypatch
):
    import public_quotes
    import unified_analysis

    monkeypatch.setattr(public_quotes, "is_configured", lambda: False)
    monkeypatch.setattr(unified_analysis, "public_api_configured", lambda: False, raising=False)
    mock_yfinance.prices = {"AAA": 100.0}
    mock_yfinance.prev_closes = {"AAA": 100.0}
    mock_public_com.prices = {"AAA": 100.5}

    assert _fills(_desk(seed_portfolio), "AAA", 100.0) == [100.0]


def _refresh(status, yahoo, public):
    from unified_analysis import _refresh_ai_candidate_prices

    candidate = {"ticker": "AAA", "current_price": 90.0}
    with patch("data_freshness.market_status", return_value=status), \
         patch("unified_analysis.fetch_prices_batch", return_value=(yahoo, [], {}, {})), \
         patch("public_quotes.fetch_live_quotes", return_value=(public, [])) as asked, \
         patch("unified_analysis.fetch_live_quotes", asked, create=True):
        out = _refresh_ai_candidate_prices([candidate])
    return out, asked


@pytest.mark.parametrize("public, price, source", [
    (102.0, 102.0, "public.com+yfinance"),
    (98.0, 98.0, "public.com+yfinance"),
    (102.01, 100.0, "yfinance_crosscheck_won"),
    (97.99, 100.0, "yfinance_crosscheck_won"),
])
def test_decision_price_cross_source_edges(public_configured, public, price, source):
    out, asked = _refresh("OPEN", {"AAA": 100.0}, {"AAA": public})

    asked.assert_called_once_with(["AAA"])
    assert out[0]["current_price"] == price and out[0]["decision_price_source"] == source


def test_decision_price_without_public(monkeypatch):
    import public_quotes
    import unified_analysis

    monkeypatch.setattr(public_quotes, "is_configured", lambda: False)
    monkeypatch.setattr(unified_analysis, "public_api_configured", lambda: False, raising=False)

    out, asked = _refresh("OPEN", {"AAA": 100.0}, {"AAA": 99.0})

    asked.assert_not_called()
    assert out[0]["current_price"] == 100.0 and out[0]["decision_price_source"] == "yfinance"


def test_decision_price_never_asks_public_before_the_open(public_configured):
    from unified_analysis import _refresh_ai_candidate_prices

    candidate = {"ticker": "AAA", "current_price": 90.0}
    with patch("data_freshness.market_status", return_value="PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices",
               return_value=({"AAA": 101.0}, [], {"AAA": "2026-11-03T08:00:00-05:00"})), \
         patch("public_quotes.fetch_live_quotes") as asked, \
         patch("unified_analysis.fetch_live_quotes", asked, create=True):
        out = _refresh_ai_candidate_prices([candidate])

    asked.assert_not_called()
    assert out[0]["current_price"] == 101.0
