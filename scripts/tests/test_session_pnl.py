#!/usr/bin/env python3
"""Today's P&L on shares sold today, and that the headline routes count it."""

import datetime as datetime_module
import logging
import sys
import types
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import data_freshness
import session_pnl
from api.routes import portfolios as portfolios_route
from api.routes import state as state_route
from api.routes.state import _serialize_state

SESSION = date(2026, 11, 5)  # a Thursday


def _ledger(*rows):
    return pd.DataFrame(rows, columns=["transaction_id", "date", "ticker", "action", "shares", "price", "total_value"])


def _row(day, ticker, action, shares, price):
    return (f"{ticker}-{action}-{day}", day, ticker, action, shares, price, shares * price)


def _closes(**closes):
    return lambda tickers, _session: {t: closes[t] for t in tickers if t in closes}


def test_a_full_sale_counts_from_the_prior_close():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:46:39", "APG", "SELL", 100, 40.0))
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(APG=44.0)) == -400.0


def test_a_partial_sale_counts_only_the_sold_shares():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:46:39", "APG", "TRIM", 40, 40.0))
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(APG=44.0)) == -160.0


def test_a_sale_from_an_earlier_day_does_not_count():
    ledger = _ledger(_row("2026-11-02", "APG", "BUY", 100, 43.0), _row("2026-11-04T12:00:00", "APG", "SELL", 100, 40.0))
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(APG=44.0)) == 0.0


def test_shares_bought_and_sold_today_count_from_the_fill():
    ledger = _ledger(_row("2026-11-05T10:00:00", "APG", "BUY", 100, 41.0), _row("2026-11-05T12:00:00", "APG", "SELL", 100, 40.0))
    # No prior close is needed, or looked up, for shares not owned at the close.
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes()) == -100.0


def test_a_sale_of_old_and_new_shares_uses_each_reference():
    ledger = _ledger(
        _row("2026-11-03", "APG", "BUY", 100, 43.0),
        _row("2026-11-05T10:00:00", "APG", "ADD", 50, 41.0),
        _row("2026-11-05T12:00:00", "APG", "SELL", 150, 40.0),
    )
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(APG=44.0)) == -450.0


def test_close_every_position_counts_a_same_day_buy_from_its_fill():
    # Close Every Position saves a date with no time, which sorts ahead of the morning's
    # timestamped buy. The ledger's own order says the buy came first.
    ledger = _ledger(_row("2026-11-05T10:00:00", "PODD", "BUY", 499, 144.06), _row("2026-11-05", "PODD", "SELL", 499, 146.51))
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(PODD=156.12)) == 1222.55


def test_a_missing_close_leaves_that_name_out_and_says_so(caplog):
    ledger = _ledger(
        _row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-03", "MO", "BUY", 10, 50.0),
        _row("2026-11-05T12:00:00", "APG", "SELL", 100, 40.0), _row("2026-11-05T12:00:00", "MO", "SELL", 10, 51.0),
    )
    with caplog.at_level(logging.WARNING):
        assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(MO=50.0)) == 10.0
    assert "APG" in caplog.text


def test_a_failed_close_lookup_cannot_break_the_page(caplog):
    def boom(_tickers, _session):
        raise OSError("store unavailable")

    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:00:00", "APG", "SELL", 100, 40.0))
    with caplog.at_level(logging.WARNING):
        assert session_pnl.sold_today_pnl(ledger, SESSION, boom) == 0.0
    assert "store unavailable" in caplog.text


def test_an_empty_ledger_is_zero():
    assert session_pnl.sold_today_pnl(pd.DataFrame(), SESSION, _closes()) == 0.0


def test_prior_closes_are_read_from_before_the_session_and_only_hits_are_cached(monkeypatch):
    calls = []

    def read_bars(tickers=None, start=None, end=None, columns=None):
        calls.append((tuple(tickers), start, end))
        return pd.DataFrame({"ticker": ["APG", "APG"], "date": ["2026-11-03", "2026-11-04"], "adj_close": [43.0, 44.0]})

    session_pnl._close_cache.clear()
    monkeypatch.setattr(session_pnl.market_store, "read_bars", read_bars)
    assert session_pnl.prior_closes(["APG", "GONE"], SESSION) == {"APG": 44.0}
    assert calls[0][1] == date(2026, 10, 31) and calls[0][2] == date(2026, 11, 4)
    # A cached hit isn't read again; a miss is retried on the next call.
    assert session_pnl.prior_closes(["APG", "GONE"], SESSION) == {"APG": 44.0}
    assert calls[1][0] == ("GONE",)
    session_pnl._close_cache.clear()


# ─── The regular-session number saved with each day's snapshot ───────────────

def _positions(*changes):
    return pd.DataFrame({"ticker": [f"T{i}" for i in range(len(changes))], "regular_session_change": list(changes)})


def test_session_total_adds_held_moves_and_what_was_sold():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:46:39", "APG", "SELL", 100, 40.0))
    assert session_pnl.session_total(_positions(-50.0, 20.0), ledger, SESSION, _closes(APG=44.0)) == -430.0


def test_session_total_of_an_empty_book_is_what_was_sold():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:46:39", "APG", "SELL", 100, 40.0))
    assert session_pnl.session_total(pd.DataFrame(), ledger, SESSION, _closes(APG=44.0)) == -400.0


def test_session_total_is_unknown_when_positions_carry_no_session_moves():
    held = pd.DataFrame({"ticker": ["MO"], "shares": [10]})
    assert session_pnl.session_total(held, _ledger(), SESSION, _closes()) is None


# ─── The routes ──────────────────────────────────────────────────────────────

class _FrozenDate(date):
    @classmethod
    def today(cls):
        return SESSION


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 11, 5, 12, 50, tzinfo=tz)


def _state(positions=True):
    state = types.SimpleNamespace()
    rows = 1 if positions else 0
    state.cash = 1000.0
    state.positions = pd.DataFrame({
        "ticker": ["MO"] * rows, "shares": [10] * rows, "avg_cost_basis": [10.0] * rows, "current_price": [10.0] * rows,
        "market_value": [100.0] * rows, "unrealized_pnl": [0.0] * rows, "unrealized_pnl_pct": [0.0] * rows,
        "day_change": [-50.0] * rows, "day_change_pct": [0.0] * rows,
        "regular_session_change": [-50.0] * rows, "extended_hours_change": [0.0] * rows,
    })
    state.transactions = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-05T12:46:39", "APG", "SELL", 100, 40.0))
    state.snapshots = pd.DataFrame({"date": ["2026-11-04"], "total_equity": [10000.0], "day_pnl": [1.0], "day_pnl_pct": [0.01]})
    state.regime = None
    state.regime_analysis = {}
    state.positions_value = 100.0 * rows
    state.total_equity = 10000.0
    state.num_positions = rows
    state.config = {"starting_capital": 5000.0}
    state.stale_alerts = []
    state.price_failures = []
    state.timestamp = None
    return state


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(portfolios_route, "date", _FrozenDate)
    monkeypatch.setattr(state_route, "date", _FrozenDate)
    monkeypatch.setattr(datetime_module, "datetime", _FrozenDatetime)
    monkeypatch.setattr(session_pnl, "prior_closes", _closes(APG=44.0))
    monkeypatch.setattr(state_route, "_compute_benchmark_comparison", lambda *_a, **_k: {})
    monkeypatch.setattr(state_route, "_compute_position_alphas", lambda *_a, **_k: {})
    monkeypatch.setattr(data_freshness, "market_status", lambda *_a, **_k: "OPEN")


def _overview(monkeypatch, state):
    desk = types.SimpleNamespace(id="d", name="D", universe="all", status="active",
                                 exclude_from_aggregates=False, counts_toward_aggregates=True)
    monkeypatch.setattr(portfolios_route, "list_portfolios", lambda active_only=True: [desk])
    monkeypatch.setattr(portfolios_route, "load_portfolio_state", lambda fetch_prices=False, portfolio_id=None: state)
    return portfolios_route.get_overview()


@pytest.mark.parametrize("positions, expected", [(True, -450.0), (False, -400.0)])
def test_the_desk_page_today_includes_what_was_sold(frozen, positions, expected):
    out = _serialize_state(_state(positions))
    assert out["day_pnl"] == expected
    assert out["regular_session_pnl"] == expected
    assert out["day_pnl_pct"] == round(expected / (10000.0 - expected) * 100, 2)


@pytest.mark.parametrize("positions, expected", [(True, -450.0), (False, -400.0)])
def test_home_today_includes_what_was_sold(frozen, monkeypatch, positions, expected):
    out = _overview(monkeypatch, _state(positions))
    assert out["portfolios"][0]["day_pnl"] == expected
    assert out["portfolios"][0]["regular_session_pnl"] == expected
    assert out["total_day_pnl"] == expected
    assert out["total_regular_session_pnl"] == expected


def test_pre_market_does_not_add_todays_sales_to_yesterdays_moves(frozen, monkeypatch):
    monkeypatch.setattr(data_freshness, "market_status", lambda *_a, **_k: "PRE_MARKET")
    assert _overview(monkeypatch, _state())["portfolios"][0]["day_pnl"] == -50.0
