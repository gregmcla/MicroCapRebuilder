"""End to end: the ``audience_facts_prompt`` desk switch through ``run_unified_analysis``.

The unit tests (scripts/tests/test_audience_facts_prompt.py) pin the prompt
text, the volume arithmetic and the byte-identical "off" prompt. This proves the
wiring against the real readers: with the switch on, a watchlist candidate gets
its analyst count from this run's ``.info`` (0 when Yahoo's record lists no
coverage, UNKNOWN when the fetch failed), a holding that is not on the
watchlist gets its count from the shared ``.info`` cache, and both get a
``volume_surge`` from the bar store; with it off, the PM sees neither.
"""
import time

import pandas as pd
import pytest

from test_analyze_pipeline import _bars, _wl_entry
from fixtures.mock_responses import ai_allocator_empty


def _position(ticker: str) -> dict:
    return {
        "ticker": ticker, "shares": 50, "avg_cost_basis": 90.0,
        "current_price": 100.0, "market_value": 5_000.0, "unrealized_pnl": 500.0,
        "unrealized_pnl_pct": 11.1, "stop_loss": 80.0, "take_profit": 130.0,
        "entry_date": "2026-11-10", "day_change": 0.0, "day_change_pct": 0.0,
        "price_high": 100.0,
    }


def _buy_row(ticker: str) -> dict:
    return {
        "transaction_id": f"seed-{ticker}", "date": "2026-11-10T09:30:00",
        "ticker": ticker, "action": "BUY", "shares": 50, "price": 90.0,
        "total_value": 4_500.0, "stop_loss": 80.0, "take_profit": 130.0,
        "reason": "SIGNAL", "regime_at_entry": "BULL", "composite_score": 70.0,
        "factor_scores": "{}", "signal_rank": 1, "trade_rationale": "{}",
    }


def _prompt(mock_anthropic) -> str:
    texts = [str(m.get("content"))
             for call in mock_anthropic.calls for m in (call.get("messages") or [])]
    assert texts, "the PM was never called"
    return "\n".join(texts)


def _seed_store(volumes_by_ticker: dict) -> None:
    """Write 70 sessions ending today into the isolated bar store."""
    import market_store
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=70)
    rows = [pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "adj_close": 100.0,
        "volume": [float(v) for v in vols], "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp.today(),
    }) for ticker, vols in volumes_by_ticker.items()]
    market_store.write_bars(pd.concat(rows, ignore_index=True))


@pytest.mark.parametrize("switch", [True, None])
def test_audience_facts_reach_the_pm_only_when_the_desk_switch_is_on(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, mock_info_prewarm, switch,
):
    for t in ("AAPL", "MSFT", "NVDA", "HELDX"):
        bars = _bars([90.0 + i * 0.15 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    prices = {"AAPL": 100.0, "MSFT": 100.0, "NVDA": 100.0, "HELDX": 100.0}
    mock_yfinance.prices = dict(prices)
    mock_public_com.prices = dict(prices)
    mock_anthropic.next_response = ai_allocator_empty()

    # This run's .info: AAPL has 12 analysts; MSFT's real record carries no
    # count (Yahoo: nobody covers it -> 0); NVDA's fetch failed (-> UNKNOWN).
    mock_info_prewarm.info = {
        "AAPL": {"quoteType": "EQUITY", "sector": "Technology",
                 "marketCap": 900_000_000, "numberOfAnalystOpinions": 12},
        "MSFT": {"quoteType": "EQUITY", "sector": "Technology",
                 "marketCap": 800_000_000, "recommendationKey": "none"},
    }
    # The holding is not on the watchlist: its count comes from the cache.
    import metadata_cache
    assert metadata_cache.save_info_cache(
        {"HELDX": ({"quoteType": "EQUITY", "sector": "Energy",
                    "marketCap": 2_000_000_000, "numberOfAnalystOpinions": 4},
                   time.time() - 3600)})
    # AAPL: 53 sessions at 1M, last 10 at 2.5M -> 2.02. HELDX flat -> 1.0.
    # MSFT and NVDA are not in the store -> UNKNOWN.
    _seed_store({"AAPL": [1_000_000] * 60 + [2_500_000] * 10,
                 "HELDX": [700_000] * 70})

    overrides = {"ai_driven": True, "full_watchlist_prompt": False,
                 "enhanced_trading": {"enable_layers": False}}
    if switch is not None:
        overrides["audience_facts_prompt"] = switch
    sp = seed_portfolio(
        starting_capital=100_000.0, config_overrides=overrides,
        positions=[_position("HELDX")], transactions=[_buy_row("HELDX")],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0),
                   _wl_entry("NVDA", 75.0)],
    )

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    prompt = _prompt(mock_anthropic)

    if switch:
        held_line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("HELDX:"))
        assert '"analyst_count":4' in held_line
        assert '"volume_surge":1.0' in held_line
        assert '"analyst_count":12' in prompt and '"volume_surge":2.02' in prompt  # AAPL
        lines = prompt.splitlines()

        def facts(ticker):
            idx = next(i for i, ln in enumerate(lines) if ln.strip().startswith(ticker))
            return "\n".join(lines[idx: idx + 6])

        assert '"analyst_count":0' in facts("MSFT")          # no coverage
        assert '"volume_surge":"UNKNOWN"' in facts("MSFT")   # no bars
        assert '"analyst_count":"UNKNOWN"' in facts("NVDA")  # failed fetch
        assert prompt.count("AUDIENCE KEY: analyst_count = number of sell-side") == 1
        assert "0 = Yahoo lists no analyst coverage" in prompt
    else:
        for word in ("analyst_count", "volume_surge", "AUDIENCE KEY"):
            assert word not in prompt
