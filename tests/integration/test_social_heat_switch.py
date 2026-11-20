"""End to end: the ``social_heat_prompt`` desk switch through ``run_unified_analysis``.

The unit tests (scripts/tests/test_social_heat_prompt.py) pin the prompt text and
the byte-identical "off" prompt. This proves the wiring: with the switch on, one
ApeWisdom read reaches the PM as a typed fact on the watchlist candidates AND on a
holding that is not on the watchlist; with it off, ApeWisdom is never read and
the PM sees no heat at all.
"""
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


@pytest.mark.parametrize("switch", [True, None])
def test_heat_reaches_the_pm_only_when_the_desk_switch_is_on(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, monkeypatch, switch,
):
    for t in ("AAPL", "MSFT", "HELDX"):
        bars = _bars([90.0 + i * 0.15 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0, "HELDX": 100.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 100.0, "HELDX": 100.0}
    mock_anthropic.next_response = ai_allocator_empty()

    overrides = {"ai_driven": True, "full_watchlist_prompt": False,
                 "enhanced_trading": {"enable_layers": False}}
    if switch is not None:
        overrides["social_heat_prompt"] = switch
    sp = seed_portfolio(
        starting_capital=100_000.0, config_overrides=overrides,
        positions=[_position("HELDX")], transactions=[_buy_row("HELDX")],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )

    # The integration conftest sets DISABLE_SOCIAL for every test; lift it so
    # the switch alone decides, and stub the network seam.
    monkeypatch.delenv("DISABLE_SOCIAL", raising=False)
    reads = []

    def fake_rank_map():
        reads.append(1)
        return {"AAPL": {"rank": 22}, "HELDX": {"rank": 4}}

    import social_sentiment
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map", fake_rank_map)

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    prompt = _prompt(mock_anthropic)

    if switch:
        # One ApeWisdom read per Analyze, shared by candidates and holdings.
        assert len(reads) == 1, reads
        held_line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("HELDX:"))
        assert '"social_heat":"SPIKING"' in held_line
        assert '"social_heat":"HOT"' in prompt      # AAPL, rank 22
        assert '"social_heat":"COLD"' in prompt     # MSFT, unranked
        assert "SOCIAL HEAT KEY: social_heat = retail attention by ApeWisdom" in prompt
    else:
        assert reads == []
        assert "social_heat" not in prompt and "SOCIAL HEAT" not in prompt
