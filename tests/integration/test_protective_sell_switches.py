"""Review phase 6: protective-sell switches at execution (both off by default).

- ``execution.protective_sells_on_crash_days``: a stop sale is not blocked by
  the 0.5x price filter or the 30% bad-data band when Yahoo and Public.com
  agree on the crash price; an unconfirmed crash sale stays retryable.
- ``execution.protective_sells_skip_drift_guard``: a stop sale whose price is
  still at or below its stop is not dropped by the 2% decision-drift guard.

A protective sale is a SELL whose execution price is at or below the stop the
risk layer judged at analysis (``portfolio_context.operative_stops``). Every
"off" test pins today's behaviour; every "on" test the new one. Buys keep
today's protection in both.
"""

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _public_configured(monkeypatch):
    # The crash rule needs Public.com as the second source. CI has no Public
    # credentials, so configure it here rather than depend on the machine.
    import unified_analysis
    monkeypatch.setattr(unified_analysis, "public_api_configured", lambda: True)


HOLDING = {
    "ticker": "MSFT", "shares": 50, "avg_cost_basis": 280.0,
    "current_price": 300.0, "market_value": 15_000.0,
    "unrealized_pnl": 1_000.0, "unrealized_pnl_pct": 7.1,
    "stop_loss": 250.0, "take_profit": 350.0,
    "entry_date": "2026-04-01", "day_change": 0.0,
    "day_change_pct": 0.0, "price_high": 305.0,
}
SEED_BUY = {
    "transaction_id": "seed-msft", "date": "2026-04-01T09:30:00",
    "ticker": "MSFT", "action": "BUY", "shares": 50, "price": 280.0,
    "total_value": 14_000.0, "stop_loss": 250.0, "take_profit": 350.0,
    "reason": "MIGRATION", "regime_at_entry": "BULL",
    "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
    "trade_rationale": "{}",
}


def _sell(price, ticker="MSFT", shares=50):
    return {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": 0.0, "take_profit": 0.0, "quant_score": 0,
            "factor_scores": {}, "regime": "BEAR", "reason": "AI allocation",
            "proposal_id": f"proposal-sell-{ticker}",
        },
        "decision": "APPROVE", "confidence": None, "ai_reasoning": "stop breached",
    }


def _buy(ticker, shares, price):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": round(price * 0.9, 2), "take_profit": round(price * 1.3, 2),
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "AI allocation", "proposal_id": f"proposal-buy-{ticker}",
        },
        "decision": "APPROVE", "ai_reasoning": "test", "confidence": None,
    }


def _analysis(actions, stops=None):
    return {
        "approved": actions, "modified": [], "ai_mode": "claude",
        "portfolio_context": {"sector_map": {}, "operative_stops": stops or {"MSFT": 250.0}},
    }


def _desk(seed_portfolio, *, crash=None, drift=None, holding=True):
    execution = {"open_gap_guard": {"enabled": False}}  # no 09:30-09:45 flake
    if crash is not None:
        execution["protective_sells_on_crash_days"] = crash
    if drift is not None:
        execution["protective_sells_skip_drift_guard"] = drift
    return seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "execution": execution},
        positions=[HOLDING] if holding else [],
        transactions=[SEED_BUY] if holding else [],
    )


def _sells(sp):
    if not sp.transactions_path().exists():
        return pd.DataFrame()
    txns = pd.read_csv(sp.transactions_path())
    return txns[txns["action"] == "SELL"]


def _execute(sp, analysis):
    from unified_analysis import execute_approved_actions
    return execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)


# ── Switch 2: crash-day protective sells ─────────────────────────────────────

def _deep_crash(mock_yfinance, mock_public_com, *, public):
    """300 -> 120 (0.40x): the daily fetch throws this out as bad data."""
    mock_yfinance.apply_daily_filter = True
    mock_yfinance.prices = {"MSFT": 120.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": public} if public else {}


def test_off_deep_crash_stop_sale_is_blocked(seed_portfolio, mock_yfinance, mock_public_com):
    _deep_crash(mock_yfinance, mock_public_com, public=120.5)
    sp = _desk(seed_portfolio)
    result = _execute(sp, _analysis([_sell(300.0)]))
    assert _sells(sp).empty
    assert result["retryable"] is True  # lone Public.com quote: today's retry


def test_on_deep_crash_stop_sale_fills_when_both_sources_agree(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _deep_crash(mock_yfinance, mock_public_com, public=120.5)
    sp = _desk(seed_portfolio, crash=True, drift=True)
    _execute(sp, _analysis([_sell(300.0)]))
    sells = _sells(sp)
    assert len(sells) == 1
    assert abs(float(sells.iloc[0]["price"]) - 120.5) < 0.01
    assert "MSFT" not in set(pd.read_csv(sp.positions_path())["ticker"])


def test_on_deep_crash_without_a_second_source_stays_retryable(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _deep_crash(mock_yfinance, mock_public_com, public=None)
    sp = _desk(seed_portfolio, crash=True, drift=True)
    result = _execute(sp, _analysis([_sell(300.0)]))
    assert _sells(sp).empty
    assert result["retryable"] is True


def test_on_deep_crash_with_disagreeing_sources_is_not_filled(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _deep_crash(mock_yfinance, mock_public_com, public=290.0)  # stale Public quote
    sp = _desk(seed_portfolio, crash=True, drift=True)
    _execute(sp, _analysis([_sell(300.0)]))
    assert _sells(sp).empty


def test_on_a_split_shaped_fall_is_not_treated_as_a_crash(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    # 300 -> 100 is exactly 1/3: the signature of an unadjusted 3-for-1 split.
    mock_yfinance.apply_daily_filter = True
    mock_yfinance.prices = {"MSFT": 100.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 100.0}
    sp = _desk(seed_portfolio, crash=True, drift=True)
    _execute(sp, _analysis([_sell(300.0)]))
    assert _sells(sp).empty


def _band_crash(mock_yfinance, mock_public_com):
    """300 -> 195 (0.65x): passes the fetch, fails execution's 30% band."""
    mock_yfinance.prices = {"MSFT": 195.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 195.5}


def test_off_30pct_band_drops_the_stop_sale_for_good(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _band_crash(mock_yfinance, mock_public_com)
    sp = _desk(seed_portfolio)
    result = _execute(sp, _analysis([_sell(195.0)]))
    assert _sells(sp).empty
    assert result["retryable"] is False


def test_on_30pct_band_lets_the_confirmed_stop_sale_through(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _band_crash(mock_yfinance, mock_public_com)
    sp = _desk(seed_portfolio, crash=True)
    _execute(sp, _analysis([_sell(195.0)]))
    sells = _sells(sp)
    assert len(sells) == 1
    assert abs(float(sells.iloc[0]["price"]) - 195.5) < 0.01


def test_on_a_sale_above_its_stop_keeps_the_bad_data_rule(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _band_crash(mock_yfinance, mock_public_com)
    sp = _desk(seed_portfolio, crash=True)
    # Stop at 150: a 195 print is not a stop breach, so this is not protective.
    result = _execute(sp, _analysis([_sell(195.0)], stops={"MSFT": 150.0}))
    assert _sells(sp).empty
    assert result["retryable"] is False


def test_on_a_slot_without_recorded_stops_keeps_the_bad_data_rule(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _band_crash(mock_yfinance, mock_public_com)
    sp = _desk(seed_portfolio, crash=True)
    analysis = _analysis([_sell(195.0)])
    del analysis["portfolio_context"]["operative_stops"]  # slot from before the switch
    _execute(sp, analysis)
    assert _sells(sp).empty


def test_on_buys_keep_the_30pct_band(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 65.0}
    mock_yfinance.prev_closes = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 65.0}
    sp = _desk(seed_portfolio, crash=True, drift=True, holding=False)
    _execute(sp, _analysis([_buy("AAPL", 10, 65.0)]))
    txns = pd.read_csv(sp.transactions_path()) if sp.transactions_path().exists() else pd.DataFrame()
    assert txns.empty or "AAPL" not in set(txns["ticker"])


# ── Switch 3: protective sells under the drift guard ─────────────────────────

def _drifted_stop_sale(mock_yfinance, mock_public_com, fresh):
    """Decided at 240 (below the 250 stop); the execution price is ``fresh``."""
    mock_yfinance.prices = {"MSFT": fresh}
    mock_yfinance.prev_closes = {"MSFT": 240.0}
    mock_public_com.prices = {"MSFT": fresh}


def test_off_drift_guard_drops_the_falling_stop_sale(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _drifted_stop_sale(mock_yfinance, mock_public_com, 228.0)  # -5% since decision
    sp = _desk(seed_portfolio)
    result = _execute(sp, _analysis([_sell(240.0)]))
    assert _sells(sp).empty
    assert result["retryable"] is False


def test_on_drift_guard_lets_the_still_breached_stop_sale_fill(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _drifted_stop_sale(mock_yfinance, mock_public_com, 228.0)
    sp = _desk(seed_portfolio, drift=True)
    _execute(sp, _analysis([_sell(240.0)]))
    sells = _sells(sp)
    assert len(sells) == 1
    assert abs(float(sells.iloc[0]["price"]) - 228.0) < 0.01
    assert abs(float(sells.iloc[0]["decision_price"]) - 240.0) < 0.01


def test_on_drift_guard_still_drops_a_sale_that_recovered_above_its_stop(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    _drifted_stop_sale(mock_yfinance, mock_public_com, 255.0)  # +6%, above the stop
    sp = _desk(seed_portfolio, drift=True)
    _execute(sp, _analysis([_sell(240.0)]))
    assert _sells(sp).empty


def test_on_drift_guard_still_drops_a_drifted_buy(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 160.0}
    mock_yfinance.prev_closes = {"AAPL": 160.0}
    mock_public_com.prices = {"AAPL": 160.0}
    sp = _desk(seed_portfolio, crash=True, drift=True, holding=False)
    _execute(sp, _analysis([_buy("AAPL", 10, 150.0)]))
    txns = pd.read_csv(sp.transactions_path()) if sp.transactions_path().exists() else pd.DataFrame()
    assert txns.empty or "AAPL" not in set(txns["ticker"])


def test_crash_switch_alone_leaves_a_crash_since_decision_to_the_drift_guard(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    # Decided at 300 before the crash: the price filters pass it, but the 60%
    # move since the decision is still a drift-guard drop unless switch 3 is on.
    _deep_crash(mock_yfinance, mock_public_com, public=120.5)
    sp = _desk(seed_portfolio, crash=True)
    result = _execute(sp, _analysis([_sell(300.0)]))
    assert _sells(sp).empty
    assert result["retryable"] is False
