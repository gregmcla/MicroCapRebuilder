"""A sell carrying a warning is an ordinary proposal that the operator may untick.

The phantom stop-breach guard used to drop a doubted sell. It now keeps it with
a warning (`warnings` on the reviewed action), and the buys it funds are sized
as if it executes. These tests pin what happens when the operator then leaves it
UNTICKED at execute: the constraint engine that execute re-runs under the lock
sees only the sells he ticked, so the buys shrink or drop. Nothing can spend
cash the desk does not have, and nothing can open a name past max_positions.
"""
import json

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


WARNING = ("The PM’s reason mentions a stop breach, but the risk layer did not "
           "flag one. The price now is $50.00, 11.1% above the $45.00 stop.")


def _action(kind: str, ticker: str, pid: str, shares: int, price: float,
            stop: float = 0.0, **extra) -> dict:
    return {
        "original": {
            "action_type": kind, "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": stop, "take_profit": price * 1.5 if kind == "BUY" else 0.0,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": pid,
        },
        "decision": "APPROVE", "confidence": None, "ai_reasoning": "test", **extra,
    }


def _seed(seed_portfolio, mock_yfinance, mock_public_com, capital=100_000.0, **config):
    prices = {"CORT": 50.0, "OGN": 40.0}
    mock_yfinance.prices = dict(prices)
    mock_public_com.prices = dict(prices)
    sp = seed_portfolio(
        starting_capital=capital,
        config_overrides={"ai_driven": True, **config},
        positions=[{
            "ticker": "CORT", "shares": 2000, "avg_cost_basis": 49.75,
            "current_price": 50.0, "market_value": 100_000.0,
            "unrealized_pnl": 500.0, "unrealized_pnl_pct": 0.5,
            "stop_loss": 45.0, "take_profit": 60.0,
            "entry_date": "2026-07-01", "day_change": 0.0,
            "day_change_pct": 0.0, "price_high": 50.0,
        }],
        transactions=[{
            "transaction_id": "seed-cort", "date": "2026-07-01T09:30:00",
            "ticker": "CORT", "action": "BUY", "shares": 2000, "price": 49.75,
            "total_value": 99_500.0, "stop_loss": 45.0, "take_profit": 60.0,
            "reason": "SEED", "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
            "trade_rationale": "{}",
        }],
    )
    import analysis_service
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps({
        "trace_id": "trace-warned",
        "approved": [
            _action("SELL", "CORT", "p-sell-cort", 2000, 50.0, warnings=[WARNING]),
            _action("BUY", "OGN", "p-buy-ogn", 300, 40.0, 38.0),
        ],
        "modified": [], "vetoed": [],
        "summary": {"total_proposed": 2, "approved": 2, "modified": 0,
                    "vetoed": 0, "can_execute": True},
        "portfolio_context": {"sector_map": {}},
        "ai_mode": "claude", "mode": "full", "timestamp": "2026-07-30T09:00:00",
    }))
    return sp


def test_the_warning_reaches_the_pending_slot(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    import analysis_service

    sp = _seed(seed_portfolio, mock_yfinance, mock_public_com)
    slot = analysis_service.pending_proposals(sp.portfolio_id)
    sell = next(a for a in slot["approved"] if a["original"]["action_type"] == "SELL")
    assert sell["warnings"] == [WARNING]


def test_unticked_warned_sell_cannot_overspend_cash(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    import analysis_service

    sp = _seed(seed_portfolio, mock_yfinance, mock_public_com)
    # Cash on hand is $500: the $12,000 buy depended on the sale. Execute only
    # the buy, leaving the warned sell unticked.
    result = analysis_service.execute_slot(
        sp.portfolio_id, selected_proposal_ids=["p-buy-ogn"],
    )
    assert result["executed"] <= 1

    ledger = pd.read_csv(sp.transactions_path())
    assert "SELL" not in ledger["action"].tolist()
    bought = ledger[(ledger["action"] == "BUY") & (ledger["ticker"] == "OGN")]
    spent = float(bought["total_value"].sum()) if len(bought) else 0.0
    assert spent <= 500.0 + 1e-6, f"spent ${spent:,.2f} with $500 of cash"

    positions = pd.read_csv(sp.positions_path())
    assert int(positions.loc[positions["ticker"] == "CORT", "shares"].iloc[0]) == 2000


def test_unticked_warned_sell_cannot_exceed_max_positions(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    import analysis_service

    # One slot, held by CORT, and $100K of cash, so only the position count can
    # stop the buy. It needed the warned sell to free the slot.
    sp = _seed(seed_portfolio, mock_yfinance, mock_public_com,
               capital=200_000.0, max_positions=1)
    analysis_service.execute_slot(sp.portfolio_id, selected_proposal_ids=["p-buy-ogn"])

    positions = pd.read_csv(sp.positions_path())
    assert sorted(positions["ticker"]) == ["CORT"], "a second name opened past max_positions"


def test_ticked_warned_sell_frees_the_slot_for_the_buy(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """Control for the test above: with the sell ticked the same buy goes through."""
    import analysis_service

    sp = _seed(seed_portfolio, mock_yfinance, mock_public_com,
               capital=200_000.0, max_positions=1)
    analysis_service.execute_slot(
        sp.portfolio_id, selected_proposal_ids=["p-sell-cort", "p-buy-ogn"],
    )

    positions = pd.read_csv(sp.positions_path())
    assert sorted(positions["ticker"]) == ["OGN"]
