#!/usr/bin/env python3
"""Characterization tests for Layer 1, `RiskLayer.process` (stop-loss step).

Pins what the stop step does today, on hand-built states with every outside
input stubbed: scoring (ATR and composite scores), capital preservation, and
bar downloads. Nothing touches `data/` or the network.

Two findings from the 2026-11 review (docs/review/2026-11-stage2-decisions.md):
  §7h  a blank (NaN) stop or price read as "ok"; fixed in phase 3, now pinned.
  §7b  off-session pricing: the owner's rule (2026-11-03) is that a stop is
       judged on the after-hours price when one exists, otherwise on the last
       regular close. That is the existing behaviour; it is pinned below.
"""
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import pytest

import portfolio_state
import risk_layer
from enhanced_structures import UrgencyLevel
from market_regime import MarketRegime, RegimeAnalysis
from portfolio_state import PortfolioState
from risk_layer import RiskLayer, evaluate_stop

# Every optional exit is off unless a test turns it on, so each test sees only
# the rule it is about. Non-empty: an empty config makes RiskLayer read the
# repository's data/config.json.
QUIET = {"enable_stagnation_exit": False, "enable_liquidity_exit": False,
         "enable_momentum_fade_exit": False}


def _config(*, stop_mode="by_label", **layer1):
    # The tests below were written against the stop that moves with the label
    # (8/7/6), which is now a per-desk option; the default flat stop has its
    # own tests at the end of the hard-stop section.
    return {"enhanced_trading": {"layer1": {**QUIET, **layer1}},
            "regime": {"stop_mode": stop_mode}}


def _position(ticker="AAA", *, shares=100, cost=100.0, current=100.0, stop=90.0,
              target=150.0, high=None, entry_date=None):
    return {
        "ticker": ticker, "shares": shares, "avg_cost_basis": cost,
        "current_price": current, "stop_loss": stop, "take_profit": target,
        "entry_date": entry_date or date.today().isoformat(),
        "price_high": high if high is not None else cost,
        "market_value": shares * current,
    }


def _state(positions, *, prices, failures=(), regime=MarketRegime.BULL,
           transactions=None):
    analysis = RegimeAnalysis(
        regime=regime, benchmark_symbol="TEST", current_price=0, sma_50=0,
        sma_200=0, above_50=False, above_200=False, regime_strength="test",
    )
    frame = pd.DataFrame(positions)
    return PortfolioState(
        cash=0.0, positions=frame,
        transactions=transactions if transactions is not None else pd.DataFrame(),
        snapshots=pd.DataFrame(), regime=regime, regime_analysis=analysis,
        positions_value=float(frame["market_value"].sum()) if not frame.empty else 0.0,
        total_equity=0.0, num_positions=len(frame), config={},
        timestamp=datetime(2026, 11, 2, 12, 0), price_cache=dict(prices),
        price_failures=list(failures), portfolio_id="risk-test",
    )


@pytest.fixture
def scores(monkeypatch):
    """Stub the scorer: ticker -> (composite_score, atr_pct)."""
    table: dict[str, tuple[float, float]] = {}

    class FakeScorer:
        def __init__(self, regime=None, config=None):
            pass

        def score_watchlist(self, tickers):
            return [SimpleNamespace(ticker=t, composite_score=table[t][0], atr_pct=table[t][1])
                    for t in tickers if t in table]

    monkeypatch.setattr(risk_layer, "StockScorer", FakeScorer)
    return table


@pytest.fixture
def preservation(monkeypatch):
    status = SimpleNamespace(active=False)
    monkeypatch.setattr(risk_layer, "get_preservation_status", lambda _pid=None: status)
    return status


@pytest.fixture(autouse=True)
def _no_bar_downloads(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("bar download not stubbed for this test")
    monkeypatch.setattr(risk_layer, "daily_bars", refuse)


def _run(state, **layer1):
    return RiskLayer(_config(**layer1)).process(state)


# ─── Hard stops: the operative stop is the tightest of four ─────────────────

def test_operative_stop_is_the_tightest_of_fixed_volatility_and_regime(scores, preservation):
    # Fixed stop 90 is the loosest; normal ATR gives 92 and BULL regime gives
    # 92, so the stop that actually fires is 92, labelled "volatility".
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position(stop=90.0)], prices={"AAA": 91.0}))

    stops = out["updated_stops"]["AAA"]
    assert (stops.fixed_stop, stops.volatility_adjusted_stop, stops.regime_adjusted_stop) == (90.0, 92.0, 92.0)
    assert stops.trailing_stop is None
    assert stops.recommended_stop == 92.0 and stops.stop_type == "volatility"
    [sell] = out["sell_proposals"]
    assert sell.ticker == "AAA" and sell.shares == 100
    assert sell.urgency_level == UrgencyLevel.EMERGENCY and sell.urgency_score == 100
    assert sell.reason == "STOP LOSS (volatility) triggered: $91.00 <= $92.00"
    assert sell.stop_loss == 92.0


def test_price_exactly_at_the_stop_is_a_breach(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position()], prices={"AAA": 92.0}))
    assert [s.ticker for s in out["sell_proposals"]] == ["AAA"]


def test_price_above_the_stop_proposes_nothing(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position()], prices={"AAA": 95.0}))
    assert out["sell_proposals"] == [] and out["no_live_price"] == []


@pytest.mark.parametrize("atr,expected", [(6.0, 90.0), (1.5, 94.0)])
def test_volatility_stop_widens_for_high_atr_and_tightens_for_low(scores, preservation, atr, expected):
    scores["AAA"] = (70.0, atr)
    stops = _run(_state([_position(stop=50.0)], prices={"AAA": 100.0}))["updated_stops"]["AAA"]
    assert stops.volatility_adjusted_stop == pytest.approx(expected)


@pytest.mark.parametrize("regime,expected", [
    (MarketRegime.BULL, 92.0), (MarketRegime.SIDEWAYS, 93.0), (MarketRegime.BEAR, 94.0),
])
def test_regime_stop_tightens_as_the_market_weakens(scores, preservation, regime, expected):
    scores["AAA"] = (70.0, 6.0)  # wide volatility stop, so regime decides
    out = _run(_state([_position(stop=50.0)], prices={"AAA": 100.0}, regime=regime))
    stops = out["updated_stops"]["AAA"]
    assert stops.regime_adjusted_stop == pytest.approx(expected)
    assert stops.recommended_stop == pytest.approx(expected) and stops.stop_type == "regime"


@pytest.mark.parametrize("regime", [MarketRegime.BULL, MarketRegime.SIDEWAYS,
                                    MarketRegime.BEAR, MarketRegime.UNKNOWN])
def test_flat_regime_stop_is_seven_percent_whatever_the_label(scores, preservation, regime):
    # The default (regime.stop_mode absent): one distance below entry, the
    # desk's SIDEWAYS value, so a BEAR flip no longer tightens it to 6%.
    scores["AAA"] = (70.0, 6.0)  # wide volatility stop, so regime decides
    layer = RiskLayer({"enhanced_trading": {"layer1": {**QUIET}}})
    stops = layer.process(_state([_position(stop=50.0)], prices={"AAA": 100.0},
                                 regime=regime))["updated_stops"]["AAA"]
    assert stops.regime_adjusted_stop == pytest.approx(93.0)
    assert stops.recommended_stop == pytest.approx(93.0) and stops.stop_type == "regime"


@pytest.mark.parametrize("regime", [MarketRegime.BULL, MarketRegime.BEAR])
def test_flat_regime_stop_keeps_a_desks_own_flat_setting(scores, preservation, regime):
    # MAX2 sets 5/5/5: flat keeps 5%, not 7%.
    scores["AAA"] = (70.0, 6.0)
    stops = _run(_state([_position(stop=50.0)], prices={"AAA": 100.0}, regime=regime),
                 stop_mode="flat",
                 regime_stops={"BULL": 5.0, "SIDEWAYS": 5.0, "BEAR": 5.0})["updated_stops"]["AAA"]
    assert stops.regime_adjusted_stop == pytest.approx(95.0)


def test_unscored_position_uses_the_default_atr(scores, preservation):
    # No score object: ATR defaults to 2.5 (normal band, 8% stop).
    out = _run(_state([_position(stop=50.0)], prices={"AAA": 100.0}))
    assert out["updated_stops"]["AAA"].volatility_adjusted_stop == 92.0


# ─── Trailing stops ──────────────────────────────────────────────────────────

def test_trailing_stop_arms_after_a_ten_percent_gain_from_the_high(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position(high=130.0, current=118.0)], prices={"AAA": 118.0}))
    stops = out["updated_stops"]["AAA"]
    assert stops.trailing_stop == pytest.approx(119.6)  # 130 high, 8% trail
    assert stops.stop_type == "trailing"
    [sell] = out["sell_proposals"]
    assert sell.reason == "STOP LOSS (trailing) triggered: $118.00 <= $119.60"


def test_trailing_stop_never_sits_below_entry_plus_five_percent(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    stops = _run(_state([_position(high=111.0)], prices={"AAA": 111.0}))["updated_stops"]["AAA"]
    assert stops.trailing_stop == pytest.approx(105.0)  # 111*0.92 = 102.12 < 105 floor


def test_trailing_stop_is_not_armed_below_the_trigger(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    stops = _run(_state([_position(high=109.0)], prices={"AAA": 109.0}))["updated_stops"]["AAA"]
    assert stops.trailing_stop is None


def test_trailing_anchor_falls_back_to_the_current_price_without_a_high(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    position = _position(high=0.0, current=120.0)
    stops = _run(_state([position], prices={"AAA": 120.0}))["updated_stops"]["AAA"]
    assert stops.trailing_stop == pytest.approx(110.4)  # 120 * 0.92


def test_capital_preservation_tightens_the_trailing_stop(scores, preservation):
    # A 9% gain does not arm the normal 10% trigger, but preservation lowers it
    # to 8% and the trail distance to 5.6%; the +5% floor (105) then wins.
    scores["AAA"] = (70.0, 2.5)
    preservation.active = True
    out = _run(_state([_position(high=109.0, current=104.0)], prices={"AAA": 104.0}))
    stops = out["updated_stops"]["AAA"]
    assert stops.trailing_stop == pytest.approx(105.0)
    assert stops.stop_type == "trailing[preservation-tightened]"
    [sell] = out["sell_proposals"]
    assert sell.reason.endswith("[capital preservation active]")


def test_trailing_stops_can_be_disabled(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    stops = _run(_state([_position(high=130.0)], prices={"AAA": 125.0}),
                 enable_trailing_stops=False)["updated_stops"]["AAA"]
    assert stops.trailing_stop is None and stops.recommended_stop == 92.0


def test_min_stop_loss_pct_caps_how_tight_the_stop_may_be(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    config = _config()
    config["enhanced_trading"]["min_stop_loss_pct"] = -0.05
    state = _state([_position(high=130.0)], prices={"AAA": 118.0})
    out = RiskLayer(config).process(state)
    stops = out["updated_stops"]["AAA"]
    # The 119.6 trailing stop is loosened to entry - 5% = 95, so 118 is no breach.
    assert stops.recommended_stop == pytest.approx(95.0)
    assert stops.stop_type == "min_stop_pct[-5%]"
    assert out["sell_proposals"] == []


# ─── Take-profit: no hard ceiling ────────────────────────────────────────────

def test_price_above_take_profit_does_not_sell(scores, preservation):
    """There is no hard take-profit exit; the trailing stop protects gains."""
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position(target=150.0, high=200.0, current=200.0)],
                      prices={"AAA": 200.0}))
    assert out["sell_proposals"] == []
    assert out["updated_stops"]["AAA"].trailing_stop == pytest.approx(184.0)


# ─── Missing, stale and blank inputs ─────────────────────────────────────────

def test_missing_live_price_is_reported_and_never_judged(scores, preservation):
    # The CSV price (80) is below the stop, but with no live price the stop is
    # NOT evaluated: reported in no_live_price, no proposal either way.
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position(current=80.0)], prices={}))
    assert out["no_live_price"] == ["AAA"]
    assert out["sell_proposals"] == []


def test_only_the_unpriced_name_is_skipped(scores, preservation):
    scores.update({"AAA": (70.0, 2.5), "BBB": (70.0, 2.5)})
    out = _run(_state([_position("AAA"), _position("BBB")], prices={"BBB": 85.0}))
    assert out["no_live_price"] == ["AAA"]
    assert [s.ticker for s in out["sell_proposals"]] == ["BBB"]


def test_blank_stop_falls_back_to_eight_percent_below_entry(scores, preservation):
    scores["AAA"] = (70.0, 6.0)  # wide volatility stop (90)
    stops = _run(_state([_position(stop=float("nan"))], prices={"AAA": 100.0}),
                 regime_stops={"BULL": 20.0})["updated_stops"]["AAA"]
    assert stops.fixed_stop == pytest.approx(92.0)
    assert stops.recommended_stop == pytest.approx(92.0) and stops.stop_type == "fixed"


def test_empty_book_returns_no_work(scores, preservation):
    state = _state([], prices={})
    out = _run(state)
    assert out == {"sell_proposals": [], "updated_stops": {},
                   "deterioration_alerts": [], "no_live_price": []}


def test_disabled_layer_returns_nothing(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position()], prices={"AAA": 50.0}), enable_reeval=False)
    assert out == {"sell_proposals": [], "updated_stops": {}, "deterioration_alerts": []}


def test_preservation_lookup_failure_is_treated_as_inactive(scores, monkeypatch):
    def broken(_pid=None):
        raise RuntimeError("no preservation state")
    monkeypatch.setattr(risk_layer, "get_preservation_status", broken)
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position(high=109.0)], prices={"AAA": 104.0}))
    assert out["updated_stops"]["AAA"].trailing_stop is None
    assert out["sell_proposals"] == []


# ─── Score deterioration ─────────────────────────────────────────────────────

def _buys(score):
    return pd.DataFrame([{"date": "2026-10-01", "ticker": "AAA", "action": "BUY",
                          "composite_score": score}])


@pytest.mark.parametrize("current,kind,shares", [
    (55.0, "QUALITY DEGRADATION (full exit)", 100),
    (63.0, "QUALITY DETERIORATION (partial exit 50%)", 50),
])
def test_score_drop_bands_propose_full_or_half_exits(scores, preservation, current, kind, shares):
    scores["AAA"] = (current, 2.5)
    out = _run(_state([_position()], prices={"AAA": 100.0}, transactions=_buys(80.0)))
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith(kind) and sell.shares == shares
    assert len(out["deterioration_alerts"]) == 1


def test_small_score_drop_is_ignored_and_entry_score_zero_is_skipped(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    small = _run(_state([_position()], prices={"AAA": 100.0}, transactions=_buys(80.0)))
    assert small["sell_proposals"] == [] and small["deterioration_alerts"] == []
    scores["AAA"] = (10.0, 2.5)
    legacy = _run(_state([_position()], prices={"AAA": 100.0}, transactions=_buys(0.0)))
    assert legacy["sell_proposals"] == []


def test_missing_buy_history_uses_a_seventy_entry_score(scores, preservation):
    scores["AAA"] = (45.0, 2.5)  # 70 - 45 = 25-point drop
    out = _run(_state([_position()], prices={"AAA": 100.0}))
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith("QUALITY DEGRADATION (full exit)")


def test_a_stop_breach_wins_over_score_deterioration(scores, preservation):
    scores["AAA"] = (10.0, 2.5)
    out = _run(_state([_position()], prices={"AAA": 85.0}, transactions=_buys(80.0)))
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith("STOP LOSS")
    assert out["deterioration_alerts"] == []


# ─── Optional exits: stagnation, liquidity, momentum fade ───────────────────

def test_stagnation_exits_a_flat_position_held_past_45_days(scores, preservation):
    scores["AAA"] = (70.0, 2.5)
    old = (date.today() - timedelta(days=60)).isoformat()
    out = _run(_state([_position(entry_date=old)], prices={"AAA": 102.0}),
               enable_stagnation_exit=True)
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith("STAGNATION: held 60d with flat P&L (+2.0%)")
    assert sell.urgency_level == UrgencyLevel.LOW


@pytest.mark.parametrize("days,price", [(30, 102.0), (60, 110.0)])
def test_stagnation_ignores_young_or_moving_positions(scores, preservation, days, price):
    scores["AAA"] = (70.0, 2.5)
    entry = (date.today() - timedelta(days=days)).isoformat()
    out = _run(_state([_position(entry_date=entry)], prices={"AAA": price}),
               enable_stagnation_exit=True)
    assert out["sell_proposals"] == []


def _bars(volume, close):
    index = pd.date_range("2026-08-01", periods=len(close), freq="B")
    return pd.DataFrame({"Close": close, "Volume": volume}, index=index)


def test_liquidity_drop_exits_when_volume_collapses(scores, preservation, monkeypatch):
    scores["AAA"] = (70.0, 2.5)
    bars = _bars([1000] * 20 + [100] * 5, [100.0] * 25)
    monkeypatch.setattr(risk_layer, "daily_bars", lambda *a, **k: bars)
    out = _run(_state([_position()], prices={"AAA": 100.0}), enable_liquidity_exit=True)
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith("LIQUIDITY DROP: 5d avg vol is 10% of 3mo baseline")


def test_momentum_fade_exits_after_three_closes_below_the_5_day_average(scores, preservation, monkeypatch):
    scores["AAA"] = (70.0, 2.5)
    bars = _bars([1000] * 12, [100, 101, 102, 103, 104, 105, 106, 107, 108, 100, 99, 98])
    monkeypatch.setattr(risk_layer, "daily_bars", lambda *a, **k: bars)
    out = _run(_state([_position()], prices={"AAA": 100.0}), enable_momentum_fade_exit=True)
    [sell] = out["sell_proposals"]
    assert sell.reason.startswith("MOMENTUM FADE")


def test_a_failed_bar_download_proposes_no_optional_exit(scores, preservation, monkeypatch):
    def offline(*_a, **_k):
        raise OSError("offline")
    monkeypatch.setattr(risk_layer, "daily_bars", offline)
    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position()], prices={"AAA": 100.0}),
               enable_liquidity_exit=True, enable_momentum_fade_exit=True)
    assert out["sell_proposals"] == []


# ─── evaluate_stop ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("stop,price,verdict", [
    (90.0, 85.0, "breach"), (90.0, 90.0, "breach"), (90.0, 95.0, "ok"),
    (90.0, None, "no_data"), (0.0, 95.0, "no_stop"), (-1.0, 95.0, "no_stop"),
    (None, 95.0, "no_stop"),
])
def test_evaluate_stop_classifies_every_defined_input(stop, price, verdict):
    assert evaluate_stop(stop, price) == verdict


def test_blank_nan_stop_is_no_stop():
    """§7h: a blank stop is "no stop", not "ok"."""
    assert evaluate_stop(float("nan"), 95.0) == "no_stop"


def test_nan_live_price_is_no_data():
    """§7h: a NaN price is "no data", not "ok"."""
    assert evaluate_stop(90.0, float("nan")) == "no_data"


# ─── Off-session inputs (before the open, after the close) ──────────────────

@pytest.fixture
def session_prices(monkeypatch):
    """Drive `_fetch_current_prices` for one session with stubbed sources."""
    import data_freshness

    def run(session, *, daily, extended=None, prev=None):
        portfolio_state._price_cache.clear()
        monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: session)
        monkeypatch.setattr(portfolio_state, "fetch_prices_batch",
                            lambda tickers: (dict(daily), [t for t in tickers if t not in daily],
                                             dict(prev or {}), dict(daily)))
        monkeypatch.setattr(portfolio_state, "fetch_extended_hours_prices",
                            lambda tickers, session_status: (
                                dict(extended or {}),
                                [t for t in tickers if t not in (extended or {})], {}))
        try:
            return portfolio_state._fetch_current_prices(["AAA", "BBB"], "risk-test",
                                                         bypass_cache=True)
        finally:
            portfolio_state._price_cache.clear()

    return run


def test_after_hours_keeps_the_close_for_names_with_no_extended_quote(session_prices):
    prices, failures, prev, today = session_prices(
        "AFTER_HOURS", daily={"AAA": 100.0, "BBB": 50.0}, extended={"BBB": 48.0},
        prev={"AAA": 99.0, "BBB": 51.0})
    assert prices == {"AAA": 100.0, "BBB": 48.0}  # AAA is the 4pm close
    assert failures == ["AAA"]                     # ...and is reported stale
    assert prev == {"AAA": 99.0, "BBB": 51.0} and today == {"AAA": 100.0, "BBB": 50.0}


def test_pre_market_compares_against_yesterdays_close(session_prices):
    prices, failures, prev, today = session_prices(
        "PRE_MARKET", daily={"AAA": 100.0, "BBB": 50.0}, extended={"AAA": 103.0})
    assert prices == {"AAA": 103.0, "BBB": 50.0}
    assert failures == ["BBB"]
    assert prev == {"AAA": 100.0, "BBB": 50.0} and today == {}


def test_closed_market_prices_from_the_daily_bars_only(session_prices):
    prices, failures, _, _ = session_prices("CLOSED", daily={"AAA": 100.0})
    assert prices == {"AAA": 100.0} and failures == ["BBB"]


# The owner's rule for off-session stops (§7b, 2026-11-03): "whatever it was
# when it last closed, or if the after-hours price is available, use that".
# The operative stop in these cases is 92 (position stop 90; volatility and
# regime stops 92).

@pytest.mark.parametrize("session,daily,extended,judged_on", [
    ("AFTER_HOURS", 95.0, 91.0, 91.0),   # an after-hours print wins
    ("AFTER_HOURS", 85.0, 95.0, 95.0),   # ...in both directions
    ("AFTER_HOURS", 91.0, None, 91.0),   # no print: today's 4pm close
    ("AFTER_HOURS", 95.0, None, 95.0),
    ("PRE_MARKET", 91.0, None, 91.0),    # no print: the previous session's close
    ("PRE_MARKET", 85.0, 95.0, 95.0),    # a pre-market print wins
], ids=["ah-quote-breach", "ah-quote-ok", "ah-close-breach", "ah-close-ok",
        "pm-prev-close-breach", "pm-quote-ok"])
def test_off_session_stop_uses_the_extended_quote_else_the_last_close(
        scores, preservation, session_prices, session, daily, extended, judged_on):
    prices, failures, _, _ = session_prices(
        session, daily={"AAA": daily, "BBB": 50.0},
        extended={"AAA": extended} if extended is not None else {})
    assert prices["AAA"] == judged_on
    assert ("AAA" in failures) is (extended is None)  # the fetch still reports it

    scores["AAA"] = (70.0, 2.5)
    out = _run(_state([_position()], prices=prices, failures=failures))
    assert out["no_live_price"] == []  # judged, never skipped
    if judged_on <= 92.0:
        [sell] = out["sell_proposals"]
        assert sell.reason == f"STOP LOSS (volatility) triggered: ${judged_on:.2f} <= $92.00"
    else:
        assert out["sell_proposals"] == []


def test_nan_guard_sanity():
    # The §7h tests above depend on NaN comparing false, not on an exception.
    assert not (math.nan <= 90.0) and not (math.nan > 0)
