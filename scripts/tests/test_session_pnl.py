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


@pytest.fixture(autouse=True)
def _empty_store(monkeypatch):
    """Each test sees an empty bar store unless it supplies bars, and no remembered session."""
    monkeypatch.setattr(session_pnl.market_store, "read_bars", lambda **_k: pd.DataFrame())
    session_pnl._session_cache.clear()
    yield
    session_pnl._session_cache.clear()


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


# ─── Off-session fills: measured from the fill, not the prior close ──────────
# 2026-11-09: MAX bought ten names on Saturday 2026-11-07 at 00:02 ET. Today measured them
# from Friday's close (ADP short ~2,727) and counted ROKU's zero round trip as a loss.

MONDAY = date(2026, 11, 9)


def _paid(day, ticker, action, shares, price, total):
    return (f"{ticker}-{action}-{day}", day, ticker, action, shares, price, total)


def test_the_previous_close_is_the_last_weekday_at_four():
    assert session_pnl.previous_close_at(MONDAY) == datetime(2026, 11, 6, 16, 0)
    assert session_pnl.previous_close_at(date(2026, 11, 5)) == datetime(2026, 11, 4, 16, 0)


def test_a_weekend_buy_moves_from_its_fill():
    ledger = _ledger(_paid("2026-11-07T00:02:17", "ADP", "BUY", 877, 300.24, 263310.48))
    lots = session_pnl.held_lots(ledger, MONDAY)["ADP"]
    reg, _pct, ext, _ext_pct = session_pnl.held_session_change(302.06, 303.35, 302.06, 877, lots, MONDAY)
    assert round(reg, 2) == round(877 * (302.06 - 300.24), 2)  # not 877 * (302.06 - 303.35)
    assert ext == 0.0


def test_a_weekend_round_trip_at_one_price_is_zero_today():
    ledger = _ledger(
        _paid("2026-11-07T00:02:17", "ROKU", "BUY", 1976, 159.93, 316021.68),
        _paid("2026-11-09T11:59:32", "ROKU", "SELL", 1976, 159.93, 316021.68),
    )
    assert session_pnl.sold_today_pnl(ledger, MONDAY, _closes(ROKU=160.52)) == 0.0


def test_an_after_hours_buy_moves_from_its_fill_the_next_day():
    ledger = _ledger(_row("2026-11-04T18:30:00", "APG", "BUY", 100, 43.5),
                     _row("2026-11-05T12:00:00", "APG", "SELL", 100, 43.0))
    assert session_pnl.sold_today_pnl(ledger, SESSION, _closes(APG=44.0)) == -50.0


def test_a_weekend_sale_of_fridays_shares_counts_on_monday():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-07T10:00:00", "APG", "SELL", 100, 45.0))
    assert session_pnl.sold_today_pnl(ledger, MONDAY, _closes(APG=44.0)) == 100.0


def test_old_and_new_shares_each_move_from_their_own_reference():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-07T00:02:00", "APG", "ADD", 50, 41.0))
    lots = session_pnl.held_lots(ledger, MONDAY)["APG"]
    reg, pct, ext, _ = session_pnl.held_session_change(45.0, 44.0, 45.0, 150, lots, MONDAY)
    assert reg == 100 * (45.0 - 44.0) + 50 * (45.0 - 41.0)
    assert pct == pytest.approx(reg / (100 * 44.0 + 50 * 41.0) * 100)
    assert ext == 0.0


def test_after_the_close_the_split_still_runs_through_todays_close():
    ledger = _ledger(_row("2026-11-07T00:02:00", "APG", "BUY", 100, 41.0))
    lots = session_pnl.held_lots(ledger, MONDAY)["APG"]
    reg, _pct, ext, _ = session_pnl.held_session_change(46.0, 44.0, 45.0, 100, lots, MONDAY)
    assert (reg, ext) == (100 * (45.0 - 41.0), 100 * (46.0 - 45.0))


def test_a_buy_after_todays_close_has_only_an_after_hours_move():
    ledger = _ledger(_row("2026-11-09T17:10:00", "APG", "BUY", 100, 45.5))
    lots = session_pnl.held_lots(ledger, MONDAY)["APG"]
    reg, _pct, ext, _ = session_pnl.held_session_change(46.0, 44.0, 45.0, 100, lots, MONDAY)
    assert (reg, ext) == (0.0, 100 * (46.0 - 45.5))


def test_shares_from_before_the_close_still_need_a_prior_close():
    ledger = _ledger(_row("2026-11-03", "APG", "BUY", 100, 43.0), _row("2026-11-07T00:02:00", "APG", "ADD", 50, 41.0))
    lots = session_pnl.held_lots(ledger, MONDAY)["APG"]
    assert session_pnl.held_session_change(45.0, None, 45.0, 150, lots, MONDAY) is None
    new_only = session_pnl.held_lots(_ledger(_row("2026-11-07T00:02:00", "APG", "BUY", 50, 41.0)), MONDAY)["APG"]
    assert session_pnl.held_session_change(45.0, None, 45.0, 50, new_only, MONDAY)[0] == 200.0


def test_the_fill_is_the_cash_paid_per_share_not_the_rounded_price():
    ledger = _ledger(_paid("2026-11-09T12:28:02", "PHR", "BUY", 9980, 12.97, 129490.5))
    lots = session_pnl.held_lots(ledger, MONDAY)["PHR"]
    reg, *_ = session_pnl.held_session_change(12.90, 12.0, 12.90, 9980, lots, MONDAY)
    assert round(reg, 2) == round(9980 * (12.90 - 12.975), 2)


def test_the_saved_positions_measure_a_weekend_buy_from_its_fill(monkeypatch):
    import portfolio_state as ps

    class _Monday(date):
        @classmethod
        def today(cls):
            return MONDAY

    monkeypatch.setattr(ps, "date", _Monday)
    positions = pd.DataFrame([{"ticker": "ADP", "shares": 877, "avg_cost_basis": 300.24, "current_price": 300.24,
                               "market_value": 263310.48, "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
                               "price_high": 300.24, "entry_date": "2026-11-07"}])
    ledger = _ledger(_paid("2026-11-07T00:02:17", "ADP", "BUY", 877, 300.24, 263310.48))
    out = ps._update_positions_with_prices(positions, {"ADP": 302.06}, {"ADP": 303.35}, {"ADP": 302.06}, ledger)
    assert out.iloc[0]["regular_session_change"] == round(877 * (302.06 - 300.24), 2)
    # Without the ledger, the old rule stands: a position not entered today moves from the prior close.
    legacy = ps._update_positions_with_prices(positions, {"ADP": 302.06}, {"ADP": 303.35}, {"ADP": 302.06})
    assert legacy.iloc[0]["regular_session_change"] == round(877 * (302.06 - 303.35), 2)


def test_home_today_counts_an_after_hours_buy_sold_today_from_its_fill(frozen, monkeypatch):
    state = _state(positions=False)
    state.transactions = _ledger(_row("2026-11-04T18:30:00", "APG", "BUY", 100, 43.5),
                                 _row("2026-11-05T12:00:00", "APG", "SELL", 100, 43.0))
    assert _overview(monkeypatch, state)["portfolios"][0]["day_pnl"] == -50.0



# ─── The previous session comes from the bar store, so holidays are skipped ──

THANKSGIVING = date(2026, 11, 26)
BLACK_FRIDAY = date(2026, 11, 27)  # also an early close, 13:00


def _store(monkeypatch, *rows):
    """rows: (ticker, session date, ingested at)."""
    frame = pd.DataFrame(rows, columns=["ticker", "date", "ingested_at"])
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    frame["ingested_at"] = pd.to_datetime(frame["ingested_at"])
    monkeypatch.setattr(session_pnl.market_store, "read_bars",
                        lambda tickers=None, start=None, end=None, columns=None: frame[
                            (frame["date"] >= start) & (frame["date"] <= end)].copy())


def test_after_a_holiday_the_previous_close_is_the_session_before_it(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-24", "2026-11-25 17:05"), ("APG", "2026-11-25", "2026-11-26 17:04"))
    assert session_pnl.previous_close_at(BLACK_FRIDAY, {"APG"}) == datetime(2026, 11, 25, 16, 0)


def test_a_fill_the_evening_before_a_holiday_moves_from_the_fill(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-25", "2026-11-26 17:04"))
    ledger = _ledger(_row("2026-11-25T18:30:00", "APG", "BUY", 100, 41.0))
    lots = session_pnl.held_lots(ledger, BLACK_FRIDAY)["APG"]
    assert lots[0] == 0.0  # not held at Wednesday's close
    reg, *_ = session_pnl.held_session_change(42.0, 44.0, 42.0, 100, lots, BLACK_FRIDAY)
    assert reg == 100 * (42.0 - 41.0)  # not 100 * (42.0 - 44.0)


def test_a_fill_on_the_holiday_moves_from_the_fill(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-25", "2026-11-26 17:04"))
    ledger = _ledger(_row("2026-11-26T11:00:00", "APG", "BUY", 100, 41.0),
                     _row("2026-11-27T10:00:00", "APG", "SELL", 100, 41.5))
    assert session_pnl.sold_today_pnl(ledger, BLACK_FRIDAY, _closes(APG=44.0)) == 50.0


def test_a_store_a_session_behind_does_not_skip_a_real_session(monkeypatch):
    # No ingest since Thursday's bar was due: Thursday was not a holiday, the store is late.
    _store(monkeypatch, ("APG", "2026-11-04", "2026-11-04 17:05"))
    assert session_pnl.previous_close_at(date(2026, 11, 6), {"APG"}) == datetime(2026, 11, 5, 16, 0)
    assert session_pnl._session_cache == {}  # a fallback is never remembered


def test_an_ingest_before_the_final_bar_was_due_proves_nothing(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-04", "2026-11-05 16:40"))
    assert session_pnl.previous_close_at(date(2026, 11, 6), {"APG"}) == datetime(2026, 11, 5, 16, 0)


def test_an_empty_store_falls_back_to_the_previous_weekday():
    assert session_pnl.previous_close_at(MONDAY, {"APG"}) == datetime(2026, 11, 6, 16, 0)
    assert session_pnl.previous_close_at(MONDAY) == datetime(2026, 11, 6, 16, 0)


def test_after_a_weekend_the_store_gives_friday(monkeypatch):
    _store(monkeypatch, ("ADP", "2026-11-05", "2026-11-05 17:03"), ("ADP", "2026-11-06", "2026-11-06 17:02"))
    assert session_pnl.previous_close_at(MONDAY, {"ADP"}) == datetime(2026, 11, 6, 16, 0)


def test_the_early_closes():
    assert session_pnl.close_time(BLACK_FRIDAY) == session_pnl._EARLY_CLOSE
    assert session_pnl.close_time(date(2026, 12, 24)) == session_pnl._EARLY_CLOSE   # a Thursday
    assert session_pnl.close_time(date(2027, 12, 24)) == session_pnl._CLOSE         # a Friday: the holiday itself
    assert session_pnl.close_time(date(2025, 7, 3)) == session_pnl._EARLY_CLOSE     # a Thursday
    assert session_pnl.close_time(date(2026, 7, 3)) == session_pnl._CLOSE           # a Friday: the holiday itself
    assert session_pnl.close_time(MONDAY) == session_pnl._CLOSE


def test_a_buy_after_an_early_close_moves_from_its_fill_the_next_session(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-27", "2026-11-27 17:05"))
    monday = date(2026, 11, 30)
    assert session_pnl.previous_close_at(monday, {"APG"}) == datetime(2026, 11, 27, 13, 0)
    ledger = _ledger(_row("2026-11-27T14:00:00", "APG", "BUY", 100, 41.0))
    reg, *_ = session_pnl.held_session_change(42.0, 44.0, 42.0, 100, session_pnl.held_lots(ledger, monday)["APG"], monday)
    assert reg == 100 * (42.0 - 41.0)


def test_on_the_early_close_day_a_buy_after_one_oclock_is_after_hours_only(monkeypatch):
    _store(monkeypatch, ("APG", "2026-11-25", "2026-11-26 17:04"))
    ledger = _ledger(_row("2026-11-27T14:00:00", "APG", "BUY", 100, 41.0))
    lots = session_pnl.held_lots(ledger, BLACK_FRIDAY)["APG"]
    reg, _pct, ext, _ = session_pnl.held_session_change(42.0, 44.0, 41.5, 100, lots, BLACK_FRIDAY)
    assert (reg, ext) == (0.0, 100 * (42.0 - 41.0))
