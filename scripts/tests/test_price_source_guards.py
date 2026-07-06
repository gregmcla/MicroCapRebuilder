"""Price-source guards from the 2026-07-05 stale-Public.com incident.

Public.com served weeks-old quotes on a closed market; a lone (uncrossed)
pub quote and closed-market pub quotes both wrote fiction into 27 positions
across 6 books. These pin the two fixes in _fetch_current_prices.
"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

import portfolio_state


def _fresh(monkeypatch):
    """Bypass the 60s module price cache."""
    monkeypatch.setattr(portfolio_state, "_price_cache", {})


def test_public_skipped_when_market_closed(monkeypatch):
    _fresh(monkeypatch)
    pub_called = []

    with patch("public_quotes.is_configured", return_value=True), \
         patch("public_quotes.fetch_live_quotes",
               side_effect=lambda t: (pub_called.append(1), ({x: 1.0 for x in t}, []))[1]), \
         patch("data_freshness.market_status", return_value="WEEKEND"), \
         patch.object(portfolio_state, "fetch_prices_batch",
                      return_value=({"AAPL": 100.0}, [], {"AAPL": 99.0}, {})):
        prices, failures, prev, today = portfolio_state._fetch_current_prices(
            ["AAPL"], "_test_psrc", bypass_cache=True)

    assert pub_called == [], "Public.com was queried on a closed market"
    assert prices == {"AAPL": 100.0}


def test_uncrossed_public_quote_is_dropped_not_trusted(monkeypatch):
    """pub has a price, yfinance has nothing → failure, never blind-accept."""
    _fresh(monkeypatch)

    with patch("public_quotes.is_configured", return_value=True), \
         patch("public_quotes.fetch_live_quotes", return_value=({"ATLC": 56.12}, [])), \
         patch("data_freshness.market_status", return_value="OPEN"), \
         patch.object(portfolio_state, "fetch_prices_batch",
                      return_value=({}, ["ATLC"], {}, {})):
        prices, failures, prev, today = portfolio_state._fetch_current_prices(
            ["ATLC"], "_test_psrc", bypass_cache=True)

    assert "ATLC" not in prices, "uncrossed Public.com quote was trusted (the 07-05 poison path)"
    assert "ATLC" in failures


def test_crosschecked_public_quote_still_accepted_when_open(monkeypatch):
    _fresh(monkeypatch)

    with patch("public_quotes.is_configured", return_value=True), \
         patch("public_quotes.fetch_live_quotes", return_value=({"AAPL": 100.5}, [])), \
         patch("data_freshness.market_status", return_value="OPEN"), \
         patch.object(portfolio_state, "fetch_prices_batch",
                      return_value=({"AAPL": 100.0}, [], {"AAPL": 99.0}, {})):
        prices, failures, prev, today = portfolio_state._fetch_current_prices(
            ["AAPL"], "_test_psrc", bypass_cache=True)

    assert prices == {"AAPL": 100.5}, "agreeing pub quote should win during session"
