"""End to end: ``price_facts_prompt`` and ``candidate_tail_prompt`` through ``run_unified_analysis``.

The unit tests (scripts/tests/test_price_facts_and_tail_prompt.py) pin the
prompt text, the citations and the byte-identical "off" prompt. This proves
the wiring: a holding's price facts come from the risk layer's re-score
(``held_score_map``, no extra fetch) and a candidate's from Analyze's scoring;
the tail adds the names past rank 50; with both off the PM sees neither.
"""
import pytest

from test_analyze_pipeline import _bars, _wl_entry
from fixtures.mock_responses import ai_allocator_empty

TICKERS = [f"W{i:02d}" for i in range(54)]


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


@pytest.mark.parametrize("switches", [
    {"price_facts_prompt": True, "candidate_tail_prompt": True, "candidate_tail_size": 2},
    {},
], ids=["on", "off"])
def test_price_facts_and_tail_reach_the_pm_only_when_switched_on(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, switches,
):
    for i, t in enumerate([*TICKERS, "HELDX"]):
        # 70 sessions with a different slope per name, so composite scores differ.
        bars = _bars([90.0 + j * (0.05 + i * 0.01) for j in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    prices = {t: 100.0 for t in [*TICKERS, "HELDX"]}
    mock_yfinance.prices = dict(prices)
    mock_public_com.prices = dict(prices)
    mock_anthropic.next_response = ai_allocator_empty()

    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False,
                          "enhanced_trading": {"enable_layers": False}, **switches},
        positions=[_position("HELDX")], transactions=[_buy_row("HELDX")],
        watchlist=[_wl_entry(t, 80.0 - i * 0.1) for i, t in enumerate(TICKERS)],
    )

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    prompt = _prompt(mock_anthropic)
    held_line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("HELDX:"))
    shown = [t for t in TICKERS if f"\n  {t}" in prompt]

    if switches:
        # The holding's facts come from the risk layer's re-score.
        assert '"return_5d":' in held_line and '"atr_pct":' in held_line
        assert prompt.count("PRICE KEY: return_5d") == 1
        assert "MORE CANDIDATES (ranks 51-52 of 54 scored" in prompt
        tail_lines = [ln for ln in prompt.splitlines()
                      if ln.startswith("  W") and " | $" in ln]
        assert len(tail_lines) == 2
        assert all('"return_20d":' in ln for ln in tail_lines)
        assert len(shown) == 52
    else:
        for word in ("return_5d", "PRICE KEY", "MORE CANDIDATES"):
            assert word not in prompt
        assert len(shown) == 50
