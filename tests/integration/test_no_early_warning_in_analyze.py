"""Early warnings never shape an Analyze run.

2026-10-23: MAX sat 13.2% below its June 30 equity peak, past the 12%
"critical drawdown" line, so every Analyze told its PM "DANGER ... size new
positions conservatively (≈50% of normal) and prefer risk reduction" and listed
"Critical Drawdown ... Capital preservation mode recommended" - on an all-cash
book whose only way out of the drawdown is to buy. Greg: remove it for all
desks. Early warnings stay operator telemetry (dashboard); they no longer
reach the PM prompt or cut mechanical proposal sizes.
"""

import early_warning
from early_warning import Warning, WarningSeverity

from test_analyze_pipeline import _bars, _wl_entry
from fixtures.mock_responses import ai_allocator_buy_basket, ai_review_approve_all


def _critical_drawdown(self):
    return [Warning(
        id="drawdown_critical", title="Critical Drawdown",
        description="Portfolio is 13.2% below peak. Capital preservation mode recommended.",
        severity=WarningSeverity.CRITICAL, category="risk",
    )]


def _seed_bars(mock_bars, tickers, start=90.0):
    for t in tickers:
        bars = _bars([start + i * 0.3 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars


def test_ai_prompt_carries_no_early_warning_at_danger(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, monkeypatch,
):
    monkeypatch.setattr(early_warning.EarlyWarningSystem, "check_all", _critical_drawdown)
    _seed_bars(mock_bars, ("AAPL", "MSFT"))
    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL", "MSFT"], shares_each=10, price_each=100.0,
    )
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False,
                          "enhanced_trading": {"enable_layers": False}},
        positions=[], transactions=[],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )
    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    prompts = [
        str(m.get("content"))
        for call in mock_anthropic.calls for m in (call.get("messages") or [])
    ]
    assert prompts, "the PM was never called"
    for prompt in prompts:
        assert "EARLY-WARNING" not in prompt
        assert "ACTIVE ALERTS" not in prompt
        assert "Critical Drawdown" not in prompt
    assert "system_warning_level" not in (result.get("portfolio_context") or {})
    buys = [a.original for a in (result.get("reviewed_actions") or [])
            if a.original.action_type == "BUY"]
    assert {b.ticker for b in buys} >= {"AAPL", "MSFT"}


def _mechanical_buy_shares(seed_portfolio, mock_anthropic, mock_yfinance,
                          mock_public_com, mock_bars):
    _seed_bars(mock_bars, ("AAPL",), start=100.0)
    mock_yfinance.prices = {"AAPL": 120.0}
    mock_public_com.prices = {"AAPL": 120.0}
    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": False, "enhanced_trading": {"enable_layers": False}},
        watchlist=[_wl_entry("AAPL", 60.0)],
    )
    mock_anthropic.next_response = ai_review_approve_all([])
    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    buys = [a for a in (result.get("proposed_actions") or []) if a.action_type == "BUY"]
    assert buys, "fallback path proposed no buy; the comparison would be vacuous"
    return {a.ticker: a.shares for a in buys}


def test_mechanical_proposals_are_not_cut_at_danger(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_bars, mock_news_off, monkeypatch,
):
    """Same bars and prices: a DANGER reading must not change a single share
    (it used to cut AAPL from 41 shares to 20)."""
    args = (seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_bars)
    # Capital preservation reads the global data/config.json and fails closed
    # (halting buys) without it; pin it off so this test never depends on the
    # repository's live config file.
    import unified_analysis
    from types import SimpleNamespace
    monkeypatch.setattr(unified_analysis, "get_preservation_status",
                        lambda portfolio_id=None: SimpleNamespace(active=False))
    monkeypatch.setattr(early_warning.EarlyWarningSystem, "check_all", lambda self: [])
    normal = _mechanical_buy_shares(*args)
    monkeypatch.setattr(early_warning.EarlyWarningSystem, "check_all", _critical_drawdown)
    danger = _mechanical_buy_shares(*args)
    assert danger == normal
