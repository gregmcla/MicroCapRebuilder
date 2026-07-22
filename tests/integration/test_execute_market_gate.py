"""Execute refuses to book fills when no US session is open (audit 0.1).

execute_approved_actions had no market-status gate: outside 9:30-16:00 ET it
booked fills at the last close / a zero-volume quote (the 2026-07-22 APPF exit
filled at a $175.00 pre-market quote vs a $167.85 session high; $16M of notional
booked off-session). The gate blocks unless the caller overrides deliberately.
"""

from unittest.mock import patch

import pandas as pd
import pytest


def _proposed_buy(ticker, shares, price, stop, target):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": stop, "take_profit": target, "quant_score": 70,
            "factor_scores": {}, "regime": "BULL", "reason": "AI allocation",
        },
        "decision": "APPROVE", "ai_reasoning": "test", "confidence": 0.9,
    }


def _analysis(approved):
    return {"approved": approved, "modified": [], "ai_mode": "claude"}


@pytest.mark.parametrize("status", ["CLOSED", "WEEKEND"])
def test_execute_blocked_when_market_not_open(seed_portfolio, mock_yfinance,
                                              mock_public_com, status):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: status):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert result.get("blocked") is True
    assert result["executed"] == 0
    assert result["market_status"] == status
    txns = (pd.read_csv(sp.transactions_path())
            if sp.transactions_path().exists() else pd.DataFrame())
    assert txns.empty or "AAPL" not in set(txns.get("ticker", []))


def test_execute_allowed_when_open(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "OPEN"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert not result.get("blocked")


def test_allow_closed_override_bypasses_the_gate(seed_portfolio, mock_yfinance,
                                                 mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id,
                                          allow_closed=True)
    assert not result.get("blocked")
