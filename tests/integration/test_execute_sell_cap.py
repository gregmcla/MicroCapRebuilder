"""Review finding 7e: a sale is capped to the holding before its ledger row.

The constraint engine normally caps a sale to the shares held, so this
backstop is reached only if something upstream fails. It used to run after
the ledger row was written: the ledger then recorded (and credited cash for)
more shares than the position lost, and the books stopped reconciling.
"""
from types import SimpleNamespace

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    """Post-execute reflection asks Claude. ai_review, strategy_generator and
    telegram_notifier reload .env with override=True when first imported, which
    can undo the suite's blank ANTHROPIC_API_KEY mid-test; switch the client off."""
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


def _sell(ticker: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": 0.0, "take_profit": 0.0, "quant_score": 0, "factor_scores": {},
            "regime": "BULL", "reason": "STOP LOSS triggered", "proposal_id": f"proposal-sell-{ticker}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def test_oversized_sale_is_capped_before_the_ledger_row(seed_portfolio, mock_yfinance, mock_public_com, monkeypatch):
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True},
        positions=[{
            "ticker": "MSFT", "shares": 50, "avg_cost_basis": 280.0, "current_price": 300.0,
            "market_value": 15_000.0, "unrealized_pnl": 1_000.0, "unrealized_pnl_pct": 7.1,
            "stop_loss": 250.0, "take_profit": 350.0, "entry_date": "2026-04-01",
        }],
        transactions=[{
            "transaction_id": "seed-msft", "date": "2026-04-01T09:30:00", "ticker": "MSFT",
            "action": "BUY", "shares": 50, "price": 280.0, "total_value": 14_000.0,
            "stop_loss": 250.0, "take_profit": 350.0, "reason": "MIGRATION",
        }],
    )
    # Simulate an upstream failure: the constraint engine passes the sale
    # through uncapped.
    import portfolio_constraint_bridge
    monkeypatch.setattr(
        portfolio_constraint_bridge, "apply_constraints",
        lambda *, policy, state, actions, sector_map, execution_recheck: SimpleNamespace(
            drops=[], report=SimpleNamespace(decisions=[]), actions=list(actions)),
    )

    from unified_analysis import execute_approved_actions
    result = execute_approved_actions(
        {"approved": [_sell("MSFT", 80, 300.0)], "modified": [], "ai_mode": "claude"},
        portfolio_id=sp.portfolio_id,
    )
    assert result["executed"] == 1

    ledger = pd.read_csv(sp.transactions_path())
    sale = ledger[ledger["action"] == "SELL"].iloc[-1]
    assert int(sale["shares"]) == 50
    assert float(sale["total_value"]) == 15_000.0
    assert "MSFT" not in pd.read_csv(sp.positions_path())["ticker"].tolist()

    import verify_ledger
    monkeypatch.setattr(verify_ledger, "DATA_DIR", sp.portfolio_dir.parent.parent)
    assert verify_ledger.verify_portfolio(sp.portfolio_id) == []
