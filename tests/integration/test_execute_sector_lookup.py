"""Review finding 7d: a new buy's sector lookup happens before the book write.

It used to run inside the write, between the ledger row and positions.csv,
with no timeout. A hung Yahoo call there held the desk lock with the two book
files disagreeing. Now it runs before the lock, against a deadline; a failed
or late lookup records a blank sector, as the old fallback did, and the trade
proceeds.
"""
import threading
import time

import pandas as pd
import pytest
import yfinance


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    """Post-execute reflection asks Claude. ai_review and
    strategy_generator reload .env with override=True when first imported, which
    can undo the suite's blank ANTHROPIC_API_KEY mid-test; switch the client off."""
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


def _buy(ticker: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": price * 0.9, "take_profit": price * 1.3, "quant_score": 70,
            "factor_scores": {}, "regime": "BULL", "reason": "AI allocation",
            "proposal_id": f"proposal-buy-{ticker}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _execute(sp, ticker="ZZZT", sector_map=None):
    from unified_analysis import execute_approved_actions
    analysis = {"approved": [_buy(ticker, 20, 50.0)], "modified": [], "ai_mode": "claude",
                "portfolio_context": {"sector_map": sector_map or {}}}
    return execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)


def _position_sector(sp, ticker="ZZZT") -> str:
    positions = pd.read_csv(sp.positions_path(), keep_default_na=False)
    row = positions[positions["ticker"] == ticker]
    assert len(row) == 1, "the buy must be booked whatever the lookup does"
    return str(row.iloc[0]["sector"])


@pytest.fixture
def desk(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"ZZZT": 50.0}
    mock_public_com.prices = {"ZZZT": 50.0}
    return seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})


def test_lookup_runs_before_the_trade_reaches_the_ledger(desk, monkeypatch):
    seen_in_ledger: list[bool] = []

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def info(self):
            ledger = pd.read_csv(desk.transactions_path())
            seen_in_ledger.append(self.symbol in ledger["ticker"].astype(str).tolist())
            return {"sector": "Industrials", "quoteType": "EQUITY"}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    result = _execute(desk)
    assert result["executed"] == 1
    assert seen_in_ledger == [False]
    assert _position_sector(desk) == "Industrials"


def test_known_sector_is_kept_over_the_lookup(desk, monkeypatch):
    # The buy still gets one lookup (for the market cap recorded on its row),
    # but a sector the analysis already knew is never replaced by Yahoo's.
    class Ticker:
        def __init__(self, symbol):
            self.info = {"sector": "Industrials", "marketCap": 250_000_000}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    _execute(desk, sector_map={"ZZZT": "Energy"})
    assert _position_sector(desk) == "Energy"


def test_etf_without_a_sector_is_stamped_etf(desk, monkeypatch):
    class Ticker:
        def __init__(self, symbol):
            self.info = {"quoteType": "ETF"}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    _execute(desk)
    assert _position_sector(desk) == "ETF"


def test_failed_lookup_books_the_trade_with_a_blank_sector(desk):
    # The integration suite's offline Yahoo raises on .info.
    result = _execute(desk)
    assert result["executed"] == 1
    assert _position_sector(desk) == ""


def test_hung_lookup_never_delays_the_trade_past_the_deadline(desk, monkeypatch):
    import unified_analysis
    release = threading.Event()

    class Ticker:
        def __init__(self, symbol):
            pass

        @property
        def info(self):
            release.wait(30)  # a Yahoo call that never answers in time
            return {"sector": "Too Late"}

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    monkeypatch.setattr(unified_analysis, "_BUY_LOOKUP_DEADLINE_S", 0.2)
    started = time.monotonic()
    try:
        result = _execute(desk)
    finally:
        release.set()
    assert result["executed"] == 1
    assert time.monotonic() - started < 10
    assert _position_sector(desk) == ""
