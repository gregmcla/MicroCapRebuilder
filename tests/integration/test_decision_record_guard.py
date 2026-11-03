"""Execute refuses an analysis whose decision record failed to save.

Greg's call (2026-11-03, review phase 8): the decision trace carries the
trace_id that execute's replay guard keys on (proposal IDs already filled for
this trace are never filled again). An analysis whose trace could not be saved
has no trace_id, so that guard cannot run. Execute refuses with a reason Trade
Review shows, writes nothing, and keeps the batch for after a fresh analyze.
"""
import logging

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


def _sell(ticker: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": 0.0, "take_profit": 0.0, "quant_score": 0, "factor_scores": {},
            "regime": "BULL", "reason": "TAKE PROFIT",
            "proposal_id": f"proposal-sell-{ticker}-{shares}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _desk(seed_portfolio):
    return seed_portfolio(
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


def _prices(mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}


def test_execute_refuses_without_the_decision_record(
    seed_portfolio, mock_yfinance, mock_public_com, caplog,
):
    sp = _desk(seed_portfolio)
    _prices(mock_yfinance, mock_public_com)
    before = sp.transactions_path().read_bytes()
    from unified_analysis import execute_approved_actions

    with caplog.at_level(logging.ERROR):
        result = execute_approved_actions(
            {"approved": [_sell("MSFT", 20, 300.0)], "modified": [], "ai_mode": "claude",
             "decision_record_error": "OSError: disk full"},
            portfolio_id=sp.portfolio_id,
        )
    assert result["executed"] == 0 and result["blocked"] is True
    assert result["blocked_reason"] == "DECISION RECORD MISSING"
    assert "guard against filling the same proposal twice" in result["message"]
    assert "OSError: disk full" in result["message"]
    assert sp.transactions_path().read_bytes() == before  # nothing written
    assert pd.read_csv(sp.positions_path())["shares"].tolist() == [50]
    assert any(r.levelno == logging.ERROR and sp.portfolio_id in r.getMessage()
               and "decision record is missing" in r.getMessage() for r in caplog.records)


def test_the_same_batch_fills_when_the_record_exists(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """Control: the gate is the only thing standing between this batch and a fill."""
    sp = _desk(seed_portfolio)
    _prices(mock_yfinance, mock_public_com)
    from unified_analysis import execute_approved_actions

    result = execute_approved_actions(
        {"approved": [_sell("MSFT", 20, 300.0)], "modified": [], "ai_mode": "claude",
         "trace_id": f"{sp.portfolio_id}_20261103_100000_abcd"},
        portfolio_id=sp.portfolio_id,
    )
    assert result["executed"] == 1


def test_refused_batch_is_kept_for_trade_review(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """Through the slot path the dashboard uses: blocked, slot restored."""
    import analysis_service

    sp = _desk(seed_portfolio)
    _prices(mock_yfinance, mock_public_com)
    analysis_service._write_slot(sp.portfolio_id, "full", {
        "approved": [_sell("MSFT", 20, 300.0)], "modified": [], "vetoed": [],
        "ai_mode": "claude", "decision_record_error": "OSError: disk full",
    })
    result = analysis_service.execute_slot(sp.portfolio_id, mode="full")
    assert result["blocked"] is True
    assert result["blocked_reason"] == "DECISION RECORD MISSING"
    assert analysis_service.slot_path(sp.portfolio_id, "full").exists()
    assert analysis_service.pending_proposals(sp.portfolio_id)["decision_record_error"]


def test_analyze_marks_a_result_whose_trace_did_not_save(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
    mock_bars, mock_info_prewarm, monkeypatch,
):
    import decision_trace
    from fixtures.mock_responses import ai_allocator_buy_basket
    from integration.conftest import make_bars_df

    mock_yfinance.prices = {"AAPL": 150.0}
    mock_public_com.prices = {"AAPL": 150.0}
    mock_bars.bars["AAPL"] = make_bars_df([150.0 * (0.7 + i * 0.003) for i in range(100)])
    mock_info_prewarm.info["AAPL"] = {"sector": "Technology", "marketCap": 5_000_000_000,
                                      "averageVolume": 1_000_000, "quoteType": "EQUITY"}
    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[{
            "ticker": "AAPL", "added_date": "2026-05-01", "source": "SCORE_ALL",
            "discovery_score": 70.0, "score_delta": 0.0, "sector": "Technology",
            "market_cap_m": 5_000.0, "avg_volume": 1_000_000,
            "last_checked": "2026-05-06", "status": "ACTIVE", "notes": "",
            "social_heat": "", "social_rank": None, "social_bullish_pct": None,
        }],
    )
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL"], shares_each=100, price_each=150.0,
        stop_loss_pct=-0.10, take_profit_pct=0.20,
    )

    def _boom(trace):
        raise OSError("decisions dir read-only")

    monkeypatch.setattr(decision_trace, "save_trace", _boom)
    from unified_analysis import run_unified_analysis

    analysis = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    assert "trace_id" not in analysis
    assert analysis["decision_record_error"] == "OSError: decisions dir read-only"
