"""Analyze scores its candidates from the local bar store, not the network.

2026-10-23: MAX's Analyze spent 462 s scoring 500 candidates because
StockScorer.score_watchlist() fetched every candidate's 3mo bars from Yahoo,
one ticker at a time, while 461 of them were already current in the store
the scan reads. StockScorer stays store-unaware (risk_layer shares it for live
sell signals); the caller hands it store frames, the same seam the scan uses,
and market_store.current_frames() is the one rule set both callers apply.
"""
import pandas as pd
import pytest

import market_store as ms
from stock_scorer import StockScorer

from test_analyze_pipeline import _wl_entry
from fixtures.mock_responses import ai_allocator_buy_basket


def _seed(tickers, n_bars: int = 70, end=None, base: float = 50.0) -> None:
    end = pd.Timestamp.today().normalize() if end is None else end
    idx = pd.bdate_range(end=end, periods=n_bars)
    frames = []
    for j, t in enumerate(tickers):
        close = [base + j + i * 0.2 for i in range(n_bars)]
        frames.append(pd.DataFrame({
            "ticker": t, "date": [d.date() for d in idx],
            "open": [c * 0.995 for c in close], "high": [c * 1.01 for c in close],
            "low": [c * 0.985 for c in close], "close": close, "adj_close": close,
            "volume": 800_000.0, "dividend": 0.0, "split_factor": 1.0,
            "source": "yf", "ingested_at": pd.Timestamp.today(),
        }))
    ms.write_bars(pd.concat(frames, ignore_index=True))


# ── market_store.current_frames: the shared rule set ────────────────────────

def test_current_frames_returns_only_tickers_reaching_the_latest_session():
    _seed(["AAA", "BBB"])
    _seed(["OLD"], end=pd.Timestamp.today().normalize() - pd.offsets.BDay(5))

    got = ms.current_frames(["AAA", "BBB", "OLD", "NONE"], lookback_sessions=63)

    assert set(got["frames"]) == {"AAA", "BBB"}
    assert got["age_sessions"] <= 1
    assert all(len(f) == 63 for f in got["frames"].values())
    assert list(got["frames"]["AAA"].columns) == ["Open", "High", "Low", "Close", "Volume"]


def test_current_frames_none_when_the_store_is_empty():
    assert ms.current_frames(["AAA"], lookback_sessions=63) is None


def test_current_frames_none_when_the_store_is_behind():
    _seed(["AAA"], end=pd.Timestamp.today().normalize() - pd.offsets.BDay(5))
    assert ms.current_frames(["AAA"], lookback_sessions=63) is None


def test_current_frames_honors_the_kill_switch(monkeypatch):
    _seed(["AAA"])
    monkeypatch.setenv("MCR_STORE_READTHROUGH", "0")
    assert ms.current_frames(["AAA"], lookback_sessions=63) is None


# ── StockScorer.score_watchlist takes caller-supplied bars ──────────────────

def test_score_watchlist_uses_supplied_bars_and_fetches_only_the_rest(monkeypatch):
    _seed(["AAA", "BBB", "CCC"])
    frames = ms.current_frames(["AAA", "BBB", "CCC"], lookback_sessions=63)["frames"]
    fetched = []

    def fake_fetch(self, ticker, period="1mo"):
        fetched.append(ticker)
        return frames["CCC"]  # benchmark and the one unsupplied ticker

    monkeypatch.setattr(StockScorer, "_fetch_price_data", fake_fetch)
    scorer = StockScorer(config={})
    supplied = {"AAA": frames["AAA"], "BBB": frames["BBB"]}

    scores = scorer.score_watchlist(["AAA", "BBB", "CCC"], bars=supplied)

    assert {s.ticker for s in scores} == {"AAA", "BBB", "CCC"}
    assert "AAA" not in fetched and "BBB" not in fetched
    assert "CCC" in fetched
    direct = StockScorer(config={}).score_stock("AAA", df=frames["AAA"])
    from_bars = next(s for s in scores if s.ticker == "AAA")
    assert from_bars.composite_score == direct.composite_score


# ── Analyze wiring ──────────────────────────────────────────────────────────

def _run_ai_analyze(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL", "MSFT"], shares_each=10, price_each=100.0,
    )
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[],
        transactions=[],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )
    from unified_analysis import run_unified_analysis
    return run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)


def _buy_tickers(result) -> set:
    reviewed = result.get("reviewed_actions") or result.get("approved") or []
    return {
        a.original.ticker for a in reviewed
        if getattr(a.original, "action_type", None) == "BUY"
    }


def test_ai_analyze_scores_candidates_from_the_store(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars,
):
    """No network bars are seeded for AAPL/MSFT: they can only become scored
    candidates (and so legal buys under the H3 universe guard) through the
    store."""
    _seed(["AAPL", "MSFT"], base=90.0)

    result = _run_ai_analyze(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com)

    assert ("AAPL", "3mo") not in mock_bars.calls
    assert ("MSFT", "3mo") not in mock_bars.calls
    assert _buy_tickers(result) >= {"AAPL", "MSFT"}


def test_ai_analyze_kill_switch_scores_from_the_network(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, monkeypatch,
):
    _seed(["AAPL", "MSFT"], base=90.0)
    monkeypatch.setenv("MCR_STORE_READTHROUGH", "0")
    bars = pd.DataFrame(
        {"Open": 90.0, "High": 91.0, "Low": 89.0, "Close": 90.0, "Volume": 1_000_000},
        index=pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=70),
    )
    for t in ("AAPL", "MSFT"):
        mock_bars.bars_by_period[(t, "3mo")] = bars

    result = _run_ai_analyze(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com)

    assert ("AAPL", "3mo") in mock_bars.calls
    assert ("MSFT", "3mo") in mock_bars.calls
    assert _buy_tickers(result) >= {"AAPL", "MSFT"}
