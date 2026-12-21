#!/usr/bin/env python3
"""Health scoring must not reassure when the facts say otherwise.

Reviewer findings, each pinned here:
1. Stop Proximity measured the fixed ``stop_loss`` column, not the stop that
   fires (``effective_stop``, trailing included): ADP 1.5% from its trailing
   stop scored 100 "comfortable distance".
2. Exposure compared against a regime optimum on desks with Market Regime off,
   and said "Exposure OK" beside a score of 0.
3. ``strategy_health`` printed "all components healthy" beside Risk Control 53.
4. Missing data became a grade (AI Frontier: one cash-only snapshot -> 60/C+).
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import risk_scoreboard as rs  # noqa: E402
import strategy_health as sh  # noqa: E402
from market_regime import MarketRegime  # noqa: E402


def _calc(positions=None, snapshots=None, regime=MarketRegime.BULL, config=None):
    calculator = rs.RiskScoreboardCalculator.__new__(rs.RiskScoreboardCalculator)
    calculator.state = SimpleNamespace(
        positions=positions if positions is not None else pd.DataFrame(),
        snapshots=snapshots if snapshots is not None else pd.DataFrame(),
        regime=regime,
        config=config or {},
    )
    return calculator


def _snaps(values):
    return pd.DataFrame({"total_equity": values})


def _positions(rows):
    return pd.DataFrame(rows)


def _book(*, effective=None, fixed=250.0, price=311.02, ticker="ADP", others=10):
    """One watched position plus ``others`` comfortably-stopped ones."""
    rows = [{
        "ticker": ticker, "current_price": price, "market_value": 1000.0,
        "stop_loss": fixed, "effective_stop": effective, "effective_stop_type": "trailing",
    }]
    for i in range(others):
        rows.append({
            "ticker": f"OK{i}", "current_price": 100.0, "market_value": 1000.0,
            "stop_loss": 80.0, "effective_stop": 85.0, "effective_stop_type": "fixed",
        })
    return _positions(rows)


# ─── 1. Stop proximity uses the stop in force ───

def test_stop_proximity_uses_the_effective_stop_not_the_fixed_column():
    # ADP: fixed stop 250 is 19.6% away; the trailing stop 306.45 is 1.5% away.
    component = _calc()._calc_stop_proximity(_book(effective=306.45))
    assert component.status == "DANGER"
    assert component.tickers == ["ADP"]
    assert "ADP 1.5%" in component.narrative
    assert component.score <= rs.RiskScoreboardCalculator.STOP_SCORE_CAP_VERY_NEAR


def test_stop_distance_matches_the_book_definition_and_falls_back_to_fixed():
    # (price - stop) / price, with effective_stop preferred (dashboard stopDistance).
    row = {"current_price": 311.02, "stop_loss": 250.0, "effective_stop": 306.45}
    assert rs.stop_distance_pct(row) == pytest.approx((311.02 - 306.45) / 311.02 * 100)
    # Blank effective_stop (never computed) -> fixed stop, as the Book does.
    blank = {"current_price": 100.0, "stop_loss": 90.0, "effective_stop": float("nan")}
    assert rs.stop_distance_pct(blank) == pytest.approx(10.0)
    assert rs.stop_distance_pct({"current_price": 100.0, "stop_loss": 0.0}) is None


def test_ticker_inside_threshold_is_named_and_never_called_comfortable():
    danger = _calc()._calc_stop_proximity(_book(effective=306.45))  # 1.5%
    assert "ADP" in danger.narrative and "within 2%" in danger.narrative
    assert "comfortable" not in danger.narrative.lower()
    warned = _calc()._calc_stop_proximity(_book(effective=303.0))  # 2.6% -> warning band
    assert warned.status == "WARNING"
    assert "ADP" in warned.narrative and "within 3%" in warned.narrative
    assert "comfortable" not in warned.narrative.lower()
    assert warned.score <= rs.RiskScoreboardCalculator.STOP_SCORE_CAP_NEAR


def test_clear_book_reports_nearest_distance_without_a_reassurance_word():
    component = _calc()._calc_stop_proximity(_book(effective=250.0))
    assert component.status == "OK"
    assert component.score == 100.0
    assert "within 3%" in component.narrative and "nearest" in component.narrative


def test_overall_narrative_and_recommendation_carry_the_near_stop_ticker():
    snaps = _snaps([100000 + i * 10 for i in range(10)] + [100000 + 5 * 10 + i for i in range(10)])
    board = _calc(positions=_book(effective=306.45), snapshots=snaps).calculate()
    assert "ADP" in board.narrative
    assert any("ADP" in r for r in board.recommended_actions)


def test_through_the_stop_counts_as_near():
    row = _book(effective=320.0)  # price already below the stop
    component = _calc()._calc_stop_proximity(row)
    assert component.status == "DANGER" and "ADP" in component.tickers


def test_positions_without_any_stop_are_not_scored_as_safe():
    rows = _positions([{"ticker": "X", "current_price": 10.0, "market_value": 100.0,
                        "stop_loss": 0.0, "effective_stop": None}])
    component = _calc()._calc_stop_proximity(rows)
    assert component.score is None and component.status == rs.STATUS_NO_DATA


# ─── 2. Exposure: text and score agree; regime off is not graded on a regime ───

def _exposure(invested_pct, regime, config):
    snaps = _snaps([100000.0] * 10)
    pos = _positions([{"ticker": "A", "market_value": invested_pct * 1000.0}])
    return _calc()._calc_exposure(pos, snaps, regime, config)


def test_regime_on_text_never_says_ok_beside_a_failing_score():
    for pct in (40, 60, 85, 95):
        c = _exposure(pct, MarketRegime.BEAR, {})
        if c.score < 30:
            assert c.status == "DANGER", (pct, c.score, c.narrative)
        if c.status == "OK":
            assert c.score >= rs.RiskScoreboardCalculator.SCORE_OK_MIN
            assert "Exposure OK" in c.narrative
        else:
            assert "Exposure OK" not in c.narrative
    c = _exposure(85, MarketRegime.BEAR, {})
    assert c.score == 0 and c.status == "DANGER" and "optimal for BEAR: 30%" not in c.narrative
    assert "30% optimal for BEAR" in c.narrative


def test_regime_off_is_judged_against_the_desks_own_ceiling_not_the_regime():
    off = {"regime": {"enabled": False}}
    c = _exposure(85, MarketRegime.BEAR, off)
    assert "BEAR" not in c.narrative and "optimal" not in c.narrative
    assert "Market Regime is off" in c.narrative and "100% invested ceiling" in c.narrative
    assert c.score == 70.0  # same invested %, regime on: 0
    assert _exposure(85, MarketRegime.BEAR, {}).score == 0.0
    # A desk with a 60% ceiling at 55% invested is at 92% of it: warning.
    capped = _exposure(55, MarketRegime.BULL, {**off, "max_invested_pct": 60.0})
    assert capped.status == "WARNING" and "60% invested ceiling" in capped.narrative


def test_regime_off_status_and_score_agree_at_the_extremes():
    off = {"regime": {"enabled": False}}
    low = _exposure(30, MarketRegime.BEAR, off)
    high = _exposure(99, MarketRegime.BEAR, off)
    assert low.status == "OK" and low.score == 100.0
    assert high.status == "DANGER" and high.score < low.score


# ─── 3. A summary cannot say healthy over a weak component ───

def _component(name, score, issues=None, weight=0.2):
    return sh.HealthComponent(name=name, score=score, weight=weight, grade="C",
                              issues=issues or [], details={})


def _health_calc():
    return sh.StrategyHealthCalculator.__new__(sh.StrategyHealthCalculator)


def test_weak_component_without_issues_still_gets_a_recommendation():
    calc = _health_calc()
    comps = [_component("Performance", 85), _component("Risk Control", 53),
             _component("Market Fit", 80)]
    recs = calc._generate_recommendations(comps, MarketRegime.BULL)
    assert recs and not any("healthy" in r.lower() for r in recs)
    assert any("risk control" in r.lower() and "53" in r for r in recs)


def test_healthy_fallback_only_when_every_component_clears_the_warning_score():
    calc = _health_calc()
    ok = [_component("Performance", 85), _component("Risk Control", 75)]
    assert calc._generate_recommendations(ok, MarketRegime.BULL) == [
        "Maintain current strategy - all components healthy"]
    one_missing = ok + [sh.HealthComponent(name="Trading Edge", score=None, weight=0.2,
                                           grade=None, available=False, reason="no trades")]
    recs = calc._generate_recommendations(one_missing, MarketRegime.BULL)
    assert "all components healthy" not in " ".join(recs)


def test_high_overall_diagnosis_names_a_weak_component():
    calc = _health_calc()
    comps = [_component("Performance", 95), _component("Risk Control", 53),
             _component("Market Fit", 95)]
    text = calc._generate_diagnosis(comps, MarketRegime.BULL, 85.0)
    assert "Risk Control is 53/100" in text


def test_risk_control_surfaces_scoreboard_warnings_as_issues():
    calc = _health_calc()
    board = rs.RiskScoreboard(
        overall_score=53.0, risk_level="ELEVATED", risk_color="orange",
        components=[rs.RiskComponent(name="Concentration", score=22.0, weight=0.25, value=31.0,
                                     threshold_warning=20.0, threshold_danger=35.0,
                                     status="WARNING", narrative="Elevated concentration: X is 31.0%")])
    comp = calc._calc_risk_control(board, None)
    assert any("Concentration" in i for i in comp.issues)
    assert comp.details["weak_components"][0]["name"] == "Concentration"


# ─── 4. Missing data is not a grade ───

def test_cash_only_single_snapshot_desk_has_no_risk_grade():
    snaps = pd.DataFrame({"total_equity": [100000.0], "positions_value": [0.0]})
    board = _calc(snapshots=snaps, regime=MarketRegime.BEAR).calculate()
    by_name = {c.name: c for c in board.components}
    assert by_name["Drawdown"].score is None and by_name["Drawdown"].available is False
    assert by_name["Volatility"].score is None and by_name["Volatility"].status == rs.STATUS_NO_DATA
    assert board.overall_score is None
    assert board.risk_level == "UNKNOWN"
    assert board.unavailable_reason and "Drawdown" in board.unavailable_reason
    assert "well-managed" not in board.narrative.lower()
    assert not any("well-managed" in r for r in board.recommended_actions)


def test_unavailable_components_are_excluded_from_the_composite():
    # 6 snapshots, 3 positions with stops: all five components have data.
    snaps = _snaps([100000, 100500, 99800, 100200, 100700, 100400])
    pos = _positions([{"ticker": t, "current_price": 100.0, "market_value": 1000.0,
                       "stop_loss": 80.0, "effective_stop": 85.0} for t in "ABC"])
    full = _calc(positions=pos, snapshots=snaps).calculate()
    assert full.overall_score is not None
    # Positions with no stops: Stop Proximity drops out and the weights renormalise.
    nostop = pos.assign(stop_loss=0.0, effective_stop=np.nan)
    partial = _calc(positions=nostop, snapshots=snaps).calculate()
    sp = [c for c in partial.components if c.name == "Stop Proximity"][0]
    assert sp.score is None
    scored = [c for c in partial.components if c.score is not None]
    expected = sum(c.score * c.weight for c in scored) / sum(c.weight for c in scored)
    assert partial.overall_score == pytest.approx(round(expected, 1))
    assert "Not scored" in partial.narrative


def test_risk_scoreboard_serializes_null_score_with_reason():
    from serialization import serialize
    snaps = pd.DataFrame({"total_equity": [100000.0]})
    payload = serialize(_calc(snapshots=snaps).calculate())
    assert payload["overall_score"] is None
    assert payload["risk_level"] == "UNKNOWN"
    assert isinstance(payload["unavailable_reason"], str)
    dd = [c for c in payload["components"] if c["name"] == "Drawdown"][0]
    assert dd["score"] is None and dd["available"] is False and dd["reason"]


def _stub_health(monkeypatch, *, metrics, stats, board):
    calc = _health_calc()
    calc.portfolio_id = None
    calc.config = {}
    calc.analytics = SimpleNamespace(calculate_all_metrics=lambda: metrics)
    calc.trade_analyzer = SimpleNamespace(calculate_trade_stats=lambda: stats)
    regime = SimpleNamespace(regime=MarketRegime.BEAR, regime_strength="weak")
    monkeypatch.setattr(sh, "get_regime_analysis", lambda **kw: regime)
    monkeypatch.setattr(sh, "get_risk_scoreboard", lambda portfolio_id=None: board)
    monkeypatch.setattr(calc, "_load_positions", lambda: pd.DataFrame())
    return calc


def test_missing_history_desk_gets_no_strategy_grade(monkeypatch):
    # AI Frontier: no metrics (one cash-only snapshot), no closed trades.
    board = _calc(snapshots=pd.DataFrame({"total_equity": [100000.0]}),
                  regime=MarketRegime.BEAR).calculate()
    health = _stub_health(monkeypatch, metrics=None, stats=None, board=board).calculate()
    assert health.score is None and health.grade is None
    assert health.unavailable_reason
    assert health.pivot_recommended is False and health.pivot_urgency == "unknown"
    by_name = {c.name: c for c in health.components}
    for name in ("Performance", "Risk Control", "Trading Edge"):
        assert by_name[name].score is None and by_name[name].grade is None
        assert by_name[name].available is False and by_name[name].reason
    assert "Not enough data" in health.diagnosis
    assert "all components healthy" not in " ".join(health.recommendations)


def test_too_few_tracked_days_is_not_a_performance_grade():
    calc = _health_calc()
    metrics = SimpleNamespace(days_tracked=3, total_return_pct=2.0, sharpe_ratio=3.0, alpha_pct=1.0)
    comp = calc._calc_performance(metrics)
    assert comp.score is None and comp.grade is None and "3 days of history" in comp.reason


def test_graded_desk_still_gets_a_grade_over_the_components_with_data(monkeypatch):
    metrics = SimpleNamespace(days_tracked=60, total_return_pct=12.0, sharpe_ratio=1.2,
                              alpha_pct=2.0, max_drawdown_pct=-4.0)
    board = rs.RiskScoreboard(overall_score=80.0, risk_level="LOW", risk_color="green")
    calc = _stub_health(monkeypatch, metrics=metrics, stats=None, board=board)
    health = calc.calculate()
    assert health.score is not None and health.grade is not None
    trading = [c for c in health.components if c.name == "Trading Edge"][0]
    assert trading.score is None  # no trades: left out, not graded 50/C
    scored = [c for c in health.components if c.score is not None]
    expected = sum(c.score * c.weight for c in scored) / sum(c.weight for c in scored)
    assert health.score == pytest.approx(round(expected, 1))


def test_intelligence_near_stop_list_uses_the_operative_stop():
    from api.routes.intelligence import _positions_near_stop
    book = _book(effective=306.45)  # fixed stop 250 is 19.6% away; trailing is 1.5%
    assert _positions_near_stop(book) == ["ADP"]


@pytest.mark.parametrize("score,grade", [(64.4, "C+"), (64.99, "C+"), (59.4, "C"), (79.5, "B+"), (39.9, "F"), (100, "A"), (0, "F")])
def test_fractional_health_scores_get_their_band_not_f(score, grade):
    from strategy_health import StrategyHealthCalculator
    assert StrategyHealthCalculator._get_grade(None, score)[0] == grade


@pytest.mark.parametrize("score,level", [(59.4, "ELEVATED"), (79.9, "MODERATE"), (19.5, "CRITICAL"), (80, "LOW"), (39.2, "HIGH")])
def test_fractional_risk_scores_get_their_band_not_critical(score, level):
    from risk_scoreboard import RiskScoreboardCalculator
    assert RiskScoreboardCalculator._get_risk_level(None, score)[0] == level


def test_intelligence_near_stop_list_uses_the_same_3pct_line_as_the_book():
    from api.routes.intelligence import _positions_near_stop
    # ADP at 4% from its stop is near on a 5% line but not on the Book's 3% line.
    assert _positions_near_stop(_book(effective=311.02 * 0.96)) == []
    assert _positions_near_stop(_book(effective=311.02 * 0.975)) == ["ADP"]


def _market_fit(config, n_positions, alpha=0.0):
    calc = _health_calc()
    calc.config = config
    regime = SimpleNamespace(regime=MarketRegime.BEAR, regime_strength=1.0)
    metrics = SimpleNamespace(alpha_pct=alpha)
    return calc._calc_market_fit(metrics, regime, _positions([{"ticker": f"T{i}"} for i in range(n_positions)]))


def test_regime_off_desk_is_not_marked_down_for_its_position_count_in_a_bear_market():
    off = _market_fit({"regime": {"enabled": False}}, 31)
    on = _market_fit({}, 31)
    assert off.score == 60 and not off.issues
    assert on.score == 35 and "BEAR" in on.issues[0]


def test_regime_off_market_fit_recommendation_never_says_reduce_exposure_for_the_regime():
    fit = _market_fit({"regime": {"enabled": False}}, 31, alpha=-12.0)
    assert fit.score < 50
    recs = _health_calc()._generate_recommendations([fit], MarketRegime.BEAR)
    assert recs and not any("exposure" in r.lower() or "bear" in r.lower() for r in recs)


def test_missing_data_is_never_listed_as_struggling():
    comp = _health_calc()._no_data("trading_edge", "Trading Edge", "no completed trades yet")
    assert comp.issues == [] and comp.reason == "no completed trades yet" and comp.score is None


# ─── 5. Every weight names its denominator ───

def test_concentration_narrative_says_it_is_a_share_of_invested_money_not_the_desk():
    # 31% of the money invested (the Book shows a smaller share of a desk that holds cash).
    book = pd.DataFrame(
        [{"ticker": "RLGT", "market_value": 31.0}]
        + [{"ticker": f"T{i}", "market_value": 17.25} for i in range(4)]
    )
    component = _calc()._calc_concentration(book)
    assert component.narrative == "Elevated concentration: RLGT is 31.0% of invested"
    ok = _calc()._calc_concentration(pd.DataFrame([{"ticker": f"T{i}", "market_value": 100.0} for i in range(10)]))
    assert ok.narrative == "Concentration OK: largest position is 10.0% of invested"
