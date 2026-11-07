#!/usr/bin/env python3
"""Regression tests for the empty-failures cascade (audit 0.2 / E1, E1a).

`fetch_prices_batch` only appended to `failures` inside `if not df.empty:`.
On a total fetch failure — a 429, a timeout, or an empty frame — it returned
`({}, [], {}, {})`: zero prices AND zero failures. Downstream code reads an
empty `failures` list as "everything fetched fine," so:

  - the stale-price tracker clears on the cycle data goes dark (E1a), and
  - the Layer-1 stop check falls back to the stale CSV price (E1b).

The invariant these tests pin: every requested ticker that was NOT successfully
priced must appear in `failures`. `prices` and `failures` together must cover
the full request, with no overlap.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio_state as ps  # noqa: E402


TICKERS = ["AAA", "BBB", "CCC"]


def _assert_partition(prices, failures, requested):
    """prices ∪ failures == requested, and they are disjoint."""
    priced = set(prices)
    failed = set(failures)
    assert priced | failed == set(requested), (
        f"tickers unaccounted for: {set(requested) - (priced | failed)}"
    )
    assert priced & failed == set(), f"ticker both priced and failed: {priced & failed}"


def test_download_raises_marks_all_as_failures():
    """A batch download that raises must report every ticker as failed, not []."""
    def _boom(*a, **k):
        raise RuntimeError("429 Too Many Requests")
    with patch.object(ps.yf, "download", side_effect=_boom):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert prices == {}
    assert set(failures) == set(TICKERS), f"expected all failed, got {failures}"
    _assert_partition(prices, failures, TICKERS)


def test_empty_frame_marks_all_as_failures():
    """An empty DataFrame (the throttled-batch case) must fail all tickers."""
    with patch.object(ps.yf, "download", return_value=pd.DataFrame()):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert prices == {}
    assert set(failures) == set(TICKERS), f"expected all failed, got {failures}"
    _assert_partition(prices, failures, TICKERS)


def test_partial_frame_fails_only_the_missing_ticker():
    """A frame with 2 of 3 tickers must fail exactly the third."""
    idx = pd.to_datetime([pd.Timestamp.today().normalize() - pd.Timedelta(days=1),
                          pd.Timestamp.today().normalize()])
    close = pd.DataFrame({"AAA": [10.0, 10.5], "BBB": [20.0, 20.4]}, index=idx)
    df = pd.concat({"Close": close}, axis=1)
    with patch.object(ps.yf, "download", return_value=df):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert "CCC" in failures
    assert "AAA" in prices and "BBB" in prices
    _assert_partition(prices, failures, TICKERS)


def _three_days(**closes):
    today = pd.Timestamp.today().normalize()
    idx = pd.to_datetime([today - pd.Timedelta(days=2), today - pd.Timedelta(days=1), today])
    return idx, closes


def test_a_missing_newest_bar_is_a_failure_not_yesterdays_price():
    """Yahoo left Friday blank for 4 of 14 names on 2026-11-06. Dropping the blank made
    Thursday's close the price and Thursday's move the day change."""
    idx, closes = _three_days(AAA=[29.13, 27.08, float("nan")], BBB=[5.17, 5.04, 4.92])
    df = pd.concat({"Close": pd.DataFrame(closes, index=idx)}, axis=1)
    with patch.object(ps.yf, "download", return_value=df):
        prices, failures, prev, today = ps.fetch_prices_batch(["AAA", "BBB"])
    assert "AAA" in failures and "AAA" not in prices
    assert "AAA" not in prev and "AAA" not in today
    assert prices["BBB"] == 4.92 and prev["BBB"] == 5.04
    _assert_partition(prices, failures, ["AAA", "BBB"])


def test_a_blank_on_an_older_day_does_not_fail_the_ticker():
    idx, closes = _three_days(AAA=[29.13, float("nan"), 26.95], BBB=[5.17, 5.04, 4.92])
    df = pd.concat({"Close": pd.DataFrame(closes, index=idx)}, axis=1)
    with patch.object(ps.yf, "download", return_value=df):
        prices, failures, prev, _today = ps.fetch_prices_batch(["AAA", "BBB"])
    assert prices["AAA"] == 26.95 and prev["AAA"] == 29.13
    assert failures == []


def test_a_single_ticker_with_a_blank_newest_bar_fails():
    idx, closes = _three_days(AAA=[29.13, 27.08, float("nan")])
    df = pd.DataFrame({"Close": closes["AAA"]}, index=idx)
    with patch.object(ps.yf, "download", return_value=df):
        prices, failures, prev, today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"] and prev == {} and today == {}


def test_a_failed_fetch_keeps_the_holding_as_it_was_on_disk():
    """What the failure buys: the mark and the day change stay as last saved."""
    row = {"ticker": "AAA", "shares": 100, "avg_cost_basis": 20.0, "current_price": 26.95,
           "market_value": 2695.0, "unrealized_pnl": 695.0, "unrealized_pnl_pct": 34.75,
           "day_change": -13.0, "day_change_pct": -0.48, "regular_session_change": -13.0,
           "regular_session_change_pct": -0.48, "extended_hours_change": 0.0,
           "extended_hours_change_pct": 0.0, "price_high": 30.0, "entry_date": "2026-01-02"}
    out = ps._update_positions_with_prices(pd.DataFrame([row]), {}, {}, {})
    for key in ("current_price", "market_value", "day_change", "regular_session_change"):
        assert out.iloc[0][key] == row[key]


def test_update_stale_tracker_survives_a_total_outage(tmp_path, monkeypatch):
    """E1a: a total-batch failure must NOT clear an accumulated stale tracker."""
    monkeypatch.setattr(ps, "_get_stale_tracker_file",
                        lambda portfolio_id="": tmp_path / "stale.json")
    # 3 prior failed refreshes build a tracker.
    for _ in range(3):
        ps.update_stale_tracker(
            list(TICKERS), [], active_tickers=list(TICKERS), portfolio_id="x",
        )
    tracker = ps._load_stale_tracker("x")
    assert tracker == {"AAA": 3, "BBB": 3, "CCC": 3}, tracker

    # A total outage: fetch returns all-failures (post-fix), so the load path's
    # `successful` list is empty and nothing is popped.
    failures = list(TICKERS)
    successful = [t for t in TICKERS if t not in failures]  # == [] post-fix
    alerts = ps.update_stale_tracker(
        failures, successful, active_tickers=list(TICKERS), portfolio_id="x",
    )
    assert ps._load_stale_tracker("x") == {"AAA": 4, "BBB": 4, "CCC": 4}
    assert set(alerts) == set(TICKERS)


def test_stale_alerts_exclude_positions_no_longer_held():
    """A stale counter for a sold ticker must never reach state or the UI."""
    tracker = {"HELD": 3, "SOLD": 99, "ONE_FAILURE": 1}
    assert ps._stale_alerts_for_active_tickers(
        tracker, ["HELD", "ONE_FAILURE"],
    ) == {"HELD": 3}


def test_fast_state_load_filters_tracker_to_current_positions(monkeypatch):
    """The dashboard's no-fetch state route must hide sold ticker remnants."""
    positions = pd.DataFrame({"ticker": ["HELD"], "market_value": [100.0]})
    frames = iter([positions, pd.DataFrame(), pd.DataFrame()])
    monkeypatch.setattr(ps, "_load_csv", lambda *args, **kwargs: next(frames))
    monkeypatch.setattr(
        ps, "_load_config_from_file", lambda portfolio_id: {"starting_capital": 1000},
    )
    monkeypatch.setattr(ps, "calculate_cash", lambda transactions, capital: capital)
    monkeypatch.setattr(
        ps,
        "_get_cached_regime_analysis",
        lambda config: SimpleNamespace(regime="SIDEWAYS"),
    )
    monkeypatch.setattr(
        ps, "_load_stale_tracker", lambda portfolio_id: {"HELD": 2, "SOLD": 40},
    )

    state = ps.load_portfolio_state(fetch_prices=False, portfolio_id="desk")

    assert state.stale_alerts == {"HELD": 2}


def test_update_stale_tracker_prunes_sold_tickers(tmp_path, monkeypatch):
    """The next real refresh physically removes exited names from the tracker."""
    tracker_file = tmp_path / "stale.json"
    tracker_file.write_text('{"HELD": 2, "SOLD": 17}')
    monkeypatch.setattr(
        ps, "_get_stale_tracker_file", lambda portfolio_id="": tracker_file,
    )

    alerts = ps.update_stale_tracker(
        ["HELD", "SOLD"],
        [],
        active_tickers=["HELD"],
        portfolio_id="x",
    )

    assert ps._load_stale_tracker("x") == {"HELD": 3}
    assert alerts == {"HELD": 3}
