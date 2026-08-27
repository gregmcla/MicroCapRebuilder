#!/usr/bin/env python3
"""Regression test for `refresh_prices` 4-tuple unpacking (2026-08-26).

`_fetch_current_prices` returns
`(price_cache, failures, prev_close_cache, today_close_cache)`.
`refresh_prices` unpacked THREE and raised
`ValueError: too many values to unpack` on every call. It had no live
callers, so the break sat latent — the same 3-vs-4-tuple hazard already
documented for `fetch_prices_batch`.

The unpack is only half the fix. `today_close_cache` is what splits
day_change into its regular-session and extended-hours halves; passing three
of four arguments to `_update_positions_with_prices` would leave
`extended_hours_change` silently zeroed on every refreshed position — a
plumbing bug that reads as real data.
"""

import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio_state as ps  # noqa: E402


PREV_CLOSE = 100.0
TODAY_CLOSE = 110.0
CURRENT = 112.0  # +2.00 in extended hours on top of +10.00 regular session


def _state():
    positions = pd.DataFrame([{
        "ticker": "AAA",
        "shares": 10,
        "avg_cost_basis": 90.0,
        "current_price": PREV_CLOSE,
        "market_value": 1000.0,
        "unrealized_pnl": 100.0,
        "unrealized_pnl_pct": 11.1,
        "stop_loss": 80.0,
        "take_profit": 130.0,
        "entry_date": "2026-08-01",
        "sector": "Industrials",
    }])
    return ps.PortfolioState(
        cash=1000.0,
        positions=positions,
        transactions=pd.DataFrame(),
        snapshots=pd.DataFrame(),
        regime=None,
        regime_analysis=None,
        positions_value=1000.0,
        total_equity=2000.0,
        num_positions=1,
        config={},
        timestamp=datetime.now(),
        portfolio_id="refresh-desk",
    )


@pytest.fixture
def fetch_calls(monkeypatch):
    """Stub the fetch with a full 4-tuple and record how it was consumed."""
    calls = []

    def fake_fetch(tickers, portfolio_id, bypass_cache=False):
        calls.append({"tickers": tickers, "portfolio_id": portfolio_id,
                      "bypass_cache": bypass_cache})
        return (
            {"AAA": CURRENT},
            [],
            {"AAA": PREV_CLOSE},
            {"AAA": TODAY_CLOSE},
        )

    monkeypatch.setattr(ps, "_fetch_current_prices", fake_fetch)
    return calls


def test_refresh_prices_does_not_raise(fetch_calls):
    """Pre-fix this was ValueError on the unpack line, every single call."""
    refreshed = ps.refresh_prices(_state())
    assert refreshed.positions.iloc[0]["current_price"] == pytest.approx(CURRENT)


def test_refresh_prices_bypasses_the_price_cache(fetch_calls):
    ps.refresh_prices(_state())
    assert fetch_calls[0]["bypass_cache"] is True
    assert fetch_calls[0]["portfolio_id"] == "refresh-desk"


def test_today_close_reaches_the_position_update(fetch_calls):
    """The fourth element must be threaded, not dropped.

    With today_close_cache passed, the +10.00 regular-session move and the
    +2.00 extended-hours move are reported separately. Drop it and the
    extended-hours half collapses to 0 while day_change still looks right —
    which is exactly what makes this class of bug hard to spot.
    """
    refreshed = ps.refresh_prices(_state())
    row = refreshed.positions.iloc[0]

    shares = 10
    assert row["regular_session_change"] == pytest.approx((TODAY_CLOSE - PREV_CLOSE) * shares)
    assert row["extended_hours_change"] == pytest.approx((CURRENT - TODAY_CLOSE) * shares)
    assert row["day_change"] == pytest.approx((CURRENT - PREV_CLOSE) * shares)
    assert row["extended_hours_change"] != 0, "fourth tuple element was dropped"


def test_positions_value_and_equity_are_recomputed(fetch_calls):
    refreshed = ps.refresh_prices(_state())
    assert refreshed.positions_value == pytest.approx(CURRENT * 10)
    assert refreshed.total_equity == pytest.approx(CURRENT * 10 + 1000.0)


def test_empty_book_short_circuits(fetch_calls):
    state = _state()
    empty = ps.replace(state, positions=pd.DataFrame(columns=["ticker", "shares"]))
    assert ps.refresh_prices(empty) is empty
    assert fetch_calls == []
