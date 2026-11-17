#!/usr/bin/env python3
"""The Trend and Risk-weather classifier (market_trend.py), on recorded history.

The fixture holds daily closes of ^GSPC, ^RUT and ^VIX from 1995-01-03 to
2026-11-16, downloaded once from Yahoo on 2026-11-17 and rounded to cents.
Nothing here reads the network. The replay reproduces the numbers in
docs/review/2026-11-regime-proposal.md (sections 3.1 and Option A), whose own
scripts ran on data ending 2026-11-03.
"""
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import market_trend as mt  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "market_history.csv.gz"
DOC_END = "2026-11-03"     # the proposal's replay ended here
FIVE_YEARS = "2021-11-03"


@pytest.fixture(scope="module")
def history():
    return pd.read_csv(FIXTURE, index_col=0, parse_dates=True)


def _flips_per_year(labels: pd.Series, start: str, end: str = DOC_END) -> float:
    s = labels.loc[start:end].dropna()
    years = (s.index[-1] - s.index[0]).days / 365.25
    return (int((s != s.shift()).sum()) - 1) / years


def _old_rule(close: pd.Series) -> pd.Series:
    """The 3-day 50/200 rule of market_regime.analyze_regime, on every day."""
    s50, s200 = close.rolling(50).mean(), close.rolling(200).mean()
    every = lambda cond: pd.concat([cond(close.shift(i)) for i in range(3)], axis=1).all(axis=1)  # noqa: E731
    bull = every(lambda c: (c > s50) & (c > s200))
    bear = every(lambda c: (c < s50) & (c < s200))
    out = pd.Series("SIDEWAYS", index=close.index, dtype=object)
    out[bull] = "BULL"
    out[bear] = "BEAR"
    out[s200.isna()] = None
    return out


def _forward_swings(close: pd.Series, n: int = 20) -> pd.Series:
    r = np.log(close).diff()
    return r[::-1].rolling(n).std()[::-1].shift(-1) * np.sqrt(252)


def _evening(day) -> dt.datetime:
    return dt.datetime.combine(pd.Timestamp(day).date(), dt.time(18, 0), tzinfo=mt.ET)


# ─── Replay against the proposal's numbers ────────────────────────────────────

@pytest.mark.parametrize("col,doc_flips", [("gspc", 15.8), ("rut", 13.8)])
def test_fixture_reproduces_the_old_rules_flip_rate(history, col, doc_flips):
    # Section 3.1: the old label changed 15.8 (S&P) and 13.8 (Russell) times a year.
    labels = _old_rule(history[col].dropna())
    assert _flips_per_year(labels, FIVE_YEARS) == pytest.approx(doc_flips, abs=0.15)


@pytest.mark.parametrize("col,five_year,since_1996", [("gspc", 2.8, 1.8), ("rut", 1.8, 3.0)])
def test_buffered_trend_flips_two_to_three_times_a_year(history, col, five_year, since_1996):
    # Option A: "the buffered trend flips 1.8-2.8 times a year (S&P 5y 2.8,
    # Russell 5y 1.8 ...; 1.8-3.0 since 1996)".
    trend = mt.trend_series(history[col].dropna())
    assert _flips_per_year(trend, FIVE_YEARS) == pytest.approx(five_year, abs=0.15)
    assert _flips_per_year(trend, "1996-01-01") == pytest.approx(since_1996, abs=0.15)


@pytest.mark.parametrize("col", ["gspc", "rut"])
@pytest.mark.parametrize("start", [FIVE_YEARS, "1996-01-01"])
def test_risk_weather_orders_the_next_months_swings(history, col, start):
    # Option B's claim, measured: the next 20 days swing least after CALM days
    # and most after STORMY ones, on both indexes, over both windows.
    close = history[col].dropna()
    weather = mt.weather_series(close, history["vix"].dropna())
    frame = pd.DataFrame({"w": weather, "fwd": _forward_swings(close)}).loc[start:DOC_END].dropna()
    median = frame.groupby("w")["fwd"].median()
    assert median["CALM"] < median["NORMAL"] < median["STORMY"]
    assert median["STORMY"] / median["CALM"] > 1.5
    assert _flips_per_year(weather, start) < 6.0


@pytest.mark.parametrize("col,symbol", [("gspc", "^GSPC"), ("rut", "^RUT")])
def test_a_two_year_window_gives_the_full_history_answer(history, col, symbol):
    # Live reads fetch 2 years; the buffered states are path-dependent, so check
    # the short window settles on the same Trend and weather as all of history.
    close, vix = history[col].dropna(), history["vix"].dropna()
    trend, weather = mt.trend_series(close), mt.weather_series(close, vix)
    days = close.loc["2000-01-01":].index[::40]
    for day in days:
        view = mt.classify_market(close.loc[:day].iloc[-504:], vix.loc[:day].iloc[-504:],
                                  symbol, _evening(day))
        assert view.ok, (day, view.reason)
        assert view.trend == trend.loc[day], day
        assert view.weather == weather.loc[day], day


def test_the_proposals_reading_of_2026_11_03(history):
    # Section 3.6 (final closes; the doc's 11-03 bar was intraday): the S&P is
    # an uptrend pulling back, the Russell is in a downtrend.
    now = _evening("2026-11-03")
    sp = mt.classify_market(history["gspc"].dropna().loc[:DOC_END], history["vix"].loc[:DOC_END],
                            "^GSPC", now)
    rut = mt.classify_market(history["rut"].dropna().loc[:DOC_END], history["vix"].loc[:DOC_END],
                             "^RUT", now)
    assert (sp.trend, sp.phase) == ("UP", mt.PHASE_PULLBACK)
    assert sp.gap_50_pct == pytest.approx(-1.6, abs=0.1)
    assert sp.gap_200_pct == pytest.approx(3.5, abs=0.1)
    assert rut.trend == "DOWN"


# ─── Completed bars and input health ─────────────────────────────────────────

def _series(end: str, n: int = 400, value: float = 100.0) -> pd.Series:
    idx = pd.bdate_range(end=end, periods=n)
    return pd.Series(np.linspace(value * 0.8, value, n), index=idx)


def test_todays_bar_is_ignored_until_the_close_is_final():
    close = _series("2026-11-17")
    morning = dt.datetime(2026, 11, 17, 11, 0, tzinfo=mt.ET)
    evening = dt.datetime(2026, 11, 17, 17, 30, tzinfo=mt.ET)
    assert mt.completed_bars(close, morning).index[-1].date() == dt.date(2026, 11, 16)
    assert mt.completed_bars(close, evening).index[-1].date() == dt.date(2026, 11, 17)
    view = mt.classify_market(close, close / 5, "^X", morning)
    assert view.ok and view.last_bar_date == "2026-11-16"


def test_the_cache_cutoff_is_the_latest_five_pm():
    assert mt.final_bar_cutoff(dt.datetime(2026, 11, 17, 11, 0, tzinfo=mt.ET)) == \
        dt.datetime(2026, 11, 16, 17, 0, tzinfo=mt.ET)
    assert mt.final_bar_cutoff(dt.datetime(2026, 11, 17, 17, 1, tzinfo=mt.ET)) == \
        dt.datetime(2026, 11, 17, 17, 0, tzinfo=mt.ET)


@pytest.mark.parametrize("last_bar,now,ok", [
    ("2026-11-16", dt.datetime(2026, 11, 17, 11, 0), True),    # Monday's bar on Tuesday morning
    ("2026-11-13", dt.datetime(2026, 11, 16, 11, 0), True),    # Friday's bar on Monday morning
    ("2026-11-13", dt.datetime(2026, 11, 17, 11, 0), True),    # one missing session: a holiday
    ("2026-11-12", dt.datetime(2026, 11, 17, 11, 0), False),   # two missing: stale
    ("2026-11-16", dt.datetime(2026, 11, 18, 18, 0), False),   # Tue and Wed missing after the close
])
def test_a_stale_last_bar_is_unknown(last_bar, now, ok):
    close = _series(last_bar)
    view = mt.classify_market(close, close / 5, "^X", now.replace(tzinfo=mt.ET))
    assert view.ok is ok
    if not ok:
        assert view.status == "UNKNOWN" and "sessions old" in view.reason
        assert view.trend is None and mt.format_pm_block(view) == ""


def test_too_few_bars_is_unknown_rather_than_a_short_average():
    # The old reader averaged whatever it had when it lacked 200 bars.
    close = _series("2026-11-16", n=250)
    view = mt.classify_market(close, close / 5, "^X", dt.datetime(2026, 11, 17, 11, 0, tzinfo=mt.ET))
    assert view.status == "UNKNOWN" and "need" in view.reason and view.bars_used == 250


def test_no_bars_is_unknown():
    view = mt.classify_market(None, None, "^X")
    assert view.status == "UNKNOWN" and mt.format_pm_block(view) == ""


def test_missing_or_stale_vix_keeps_the_trend_and_drops_only_the_weather(history):
    now = _evening("2026-11-16")
    close = history["gspc"].dropna().iloc[-504:]
    no_vix = mt.classify_market(close, None, "^GSPC", now)
    stale_vix = mt.classify_market(close, history["vix"].iloc[-504:-3], "^GSPC", now)
    for view in (no_vix, stale_vix):
        assert view.ok and view.trend == "UP" and view.weather is None and view.weather_reason
        block = mt.format_pm_block(view)
        assert "Trend: UP" in block and "Risk weather" not in block


# ─── Reading the data: one symbol, no fallback ───────────────────────────────

def test_fetch_asks_only_for_the_desks_symbol_and_vix(monkeypatch, history):
    import price_layer
    asked = []

    def fake_daily_bars(symbol, period, **kwargs):
        asked.append((symbol, period, kwargs.get("not_before")))
        col = {"^GSPC": "gspc", "^VIX": "vix"}[symbol]
        return history[[col]].rename(columns={col: "Close"}).dropna().iloc[-504:]

    monkeypatch.setattr(price_layer, "daily_bars", fake_daily_bars)
    now = _evening("2026-11-16")
    view = mt.fetch_market_view("^GSPC", now)
    assert view.ok and view.symbol == "^GSPC"
    cutoff = mt.final_bar_cutoff(now).timestamp()
    assert asked == [("^GSPC", "2y", cutoff), ("^VIX", "2y", cutoff)]


@pytest.mark.parametrize("failure", ["empty", "raise"])
def test_a_failed_download_is_unknown_and_never_falls_back(monkeypatch, failure):
    import price_layer
    asked = []

    def fake_daily_bars(symbol, period, **kwargs):
        asked.append(symbol)
        if failure == "raise":
            raise RuntimeError("Yahoo down")
        return pd.DataFrame()

    monkeypatch.setattr(price_layer, "daily_bars", fake_daily_bars)
    view = mt.fetch_market_view("^RUT")
    assert view.status == "UNKNOWN" and view.symbol == "^RUT"
    assert asked == ["^RUT"]  # no IWM, no SPY, no VIX


# ─── What the PM reads ────────────────────────────────────────────────────────

def test_pm_block_states_facts_for_an_uptrend_pullback(history):
    view = mt.classify_market(history["gspc"].dropna().iloc[-504:], history["vix"].iloc[-504:],
                              "^GSPC", _evening("2026-11-16"))
    block = mt.format_pm_block(view)
    assert block.splitlines()[0] == "MARKET (^GSPC):"
    assert "Trend: UP — 1.0% above a rising 200-day average (trend has held since 2026-04-09)" in block
    assert "Right now: pulling back — 3.2% below the 50-day, -3.6% over 20 days" in block
    assert "Risk weather: STORMY — VIX 22.9; index swings 1.9x their 1-year median" in block
    for word in ("SIDEWAYS", "weak", "BULL", "BEAR", "stale", "UNKNOWN"):
        assert word not in block


def test_pm_block_explains_a_trend_on_the_wrong_side_of_its_average():
    view = mt.MarketView(symbol="^RUT", status="OK", trend="DOWN", trend_since="2026-10-14",
                         gap_200_pct=0.8, sma_200_rising=True, gap_50_pct=1.2,
                         return_20d_pct=2.0, phase=mt.PHASE_RALLY, weather=None)
    block = mt.format_pm_block(view)
    assert "Trend: DOWN — 0.8% above a rising 200-day average; it turns UP only after a close 2% above it" in block
    assert "Right now: rallying — 1.2% above the 50-day, +2.0% over 20 days" in block
    assert "Risk weather" not in block
