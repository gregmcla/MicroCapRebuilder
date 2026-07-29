"""
Integration tests for run_unified_analysis().

Test 1 is the harness smoke test — must pass before any other test
is meaningful. Tests 2-5 cover the three analysis branches plus
analyze-side regressions (no candidates, stop-loss triggered).
"""
import pandas as pd

from fixtures.mock_responses import (
    ai_allocator_buy_basket,
    ai_review_approve_all,
)


def _bars(closes: list[float], start: str = "2026-01-01") -> pd.DataFrame:
    """Helper: build OHLCV DataFrame from a list of closes."""
    n = len(closes)
    dates = pd.date_range(start=start, periods=n, freq="B")
    return pd.DataFrame(
        {
            "Open": [c * 0.99 for c in closes],
            "High": [c * 1.02 for c in closes],
            "Low": [c * 0.97 for c in closes],
            "Close": closes,
            "Volume": [1_000_000] * n,
        },
        index=dates,
    )


def _wl_entry(ticker: str, score: float, sector: str = "Technology") -> dict:
    """Helper: build a watchlist.jsonl entry."""
    return {
        "ticker": ticker,
        "added_date": "2026-05-01",
        "source": "SCORE_ALL",
        "discovery_score": score,
        "score_delta": 0.0,
        "sector": sector,
        "market_cap_m": 5_000.0,
        "avg_volume": 1_000_000,
        "last_checked": "2026-05-06",
        "status": "ACTIVE",
        "notes": "",
        "social_heat": "",
        "social_rank": None,
        "social_bullish_pct": None,
    }


def test_analyze_ai_driven_path(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    mock_bars,
):
    """
    Smoke test: AI-driven analysis returns a result with ai_mode='claude'
    and the BUY actions Claude proposed.

    Setup:
      - Empty positions, empty watchlist (no scoring needed)
      - Mock Anthropic returns a 2-ticker BUY basket
      - All external services neutralized

    This test proves the harness works end-to-end. Once green, the rest
    of the suite (tests 2-17) can be built on top with confidence.
    """
    # Mock yfinance regardless — needed for benchmark/regime fetch in
    # load_portfolio_state.
    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 100.0}

    # H3 universe guard (2026-07-05): Claude may only buy tickers it was
    # actually shown. Seed bars so AAPL/MSFT become scored candidates —
    # the old empty-watchlist shortcut meant Claude was "buying" tickers
    # the pipeline never surfaced, which is now (correctly) rejected.
    for tkr in ("AAPL", "MSFT"):
        bars = _bars([90.0 + i * 0.3 for i in range(70)])
        mock_bars.bars[tkr] = bars
        mock_bars.bars_by_period[(tkr, "3mo")] = bars
        mock_bars.bars_by_period[(tkr, "1y")] = bars

    # Queue Claude's response for the AI allocator call.
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL", "MSFT"],
        shares_each=10,
        price_each=100.0,
    )

    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            # Disable enhanced layers so AI-driven branch is unambiguous
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[],
        transactions=[],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )

    # Import here so the fixture-injected sys.path is in effect
    from unified_analysis import run_unified_analysis

    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    # ── Assertions on the result dict ─────────────────────────────────
    assert isinstance(result, dict), "result should be a dict"
    assert result.get("ai_mode") == "claude", (
        f"AI-driven path should set ai_mode='claude', got {result.get('ai_mode')!r}"
    )

    # The mock client should have been called at least once (allocator call)
    assert len(mock_anthropic.calls) >= 1, (
        "AI-driven path should have invoked the Anthropic client at least once"
    )

    # Reviewed actions should contain the 2 BUYs Claude proposed
    reviewed = result.get("reviewed_actions") or result.get("approved") or []
    assert reviewed and all(a.confidence is None for a in reviewed), (
        "AI allocator confidence must be unscored, not a hard-coded percentage"
    )
    buy_tickers = []
    for a in reviewed:
        ticker = getattr(a, "ticker", None) or (a.get("ticker") if isinstance(a, dict) else None)
        if ticker is None:
            original = getattr(a, "original", None)
            ticker = getattr(original, "ticker", None) if original is not None else None
        action_type = (
            getattr(a, "action_type", None)
            or (a.get("action_type") if isinstance(a, dict) else None)
            or getattr(getattr(a, "original", None), "action_type", None)
        )
        if action_type == "BUY" and ticker:
            buy_tickers.append(ticker)
    assert set(buy_tickers) >= {"AAPL", "MSFT"}, (
        f"Expected AAPL and MSFT BUYs from Claude, got {buy_tickers}"
    )


# ── Test 2: Enhanced Layers path ─────────────────────────────────────────────
def test_analyze_enhanced_layers_path(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_bars,
    mock_info_prewarm,
    mock_news_off,
):
    """
    Enhanced Layers (Layer 2/3/4) path: ai_driven=false, enable_layers=true.

    Watchlist has 2 candidates; OpportunityLayer scores and proposes buys;
    AI review approves them. Result must have ai_mode == "mechanical".
    """
    aapl_bars = _bars([100.0 + i * 0.3 for i in range(70)])
    msft_bars = _bars([200.0 + i * 0.5 for i in range(70)])
    for t, df in [("AAPL", aapl_bars), ("MSFT", msft_bars)]:
        mock_bars.bars[t] = df
        mock_bars.bars_by_period[(t, "3mo")] = df
        mock_bars.bars_by_period[(t, "1y")] = df

    mock_info_prewarm.info["AAPL"] = {"sector": "Technology", "marketCap": 3e12}
    mock_info_prewarm.info["MSFT"] = {"sector": "Technology", "marketCap": 3.5e12}

    mock_yfinance.prices = {"AAPL": 120.0, "MSFT": 235.0}
    mock_public_com.prices = {"AAPL": 120.0, "MSFT": 235.0}

    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": True},
        },
        watchlist=[_wl_entry("AAPL", 70.0), _wl_entry("MSFT", 75.0)],
    )

    # Default: approve any review request. ai_review may or may not be called
    # depending on whether OpportunityLayer produces proposals from this seed.
    mock_anthropic.next_response = ai_review_approve_all([])

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert isinstance(result, dict)
    assert result.get("ai_mode") == "mechanical", (
        f"Enhanced layers path should set ai_mode='mechanical', got {result.get('ai_mode')!r}"
    )
    # The result shape must be consistent with AI-driven runs (executor uses same keys)
    assert "reviewed_actions" in result
    assert "summary" in result
    assert "regime" in result


# ── Test 3: Fallback path (no ai_driven, no enhanced_layers) ─────────────────
def test_analyze_fallback_path(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_bars,
    mock_news_off,
):
    """
    Fallback path: neither ai_driven nor enable_layers set. Basic scoring runs.
    Asserts result shape + ai_mode == "mechanical".
    """
    aapl_bars = _bars([100.0 + i * 0.3 for i in range(70)])
    mock_bars.bars["AAPL"] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "3mo")] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "1y")] = aapl_bars

    mock_yfinance.prices = {"AAPL": 120.0}
    mock_public_com.prices = {"AAPL": 120.0}

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": False},
        },
        watchlist=[_wl_entry("AAPL", 60.0)],
    )

    mock_anthropic.next_response = ai_review_approve_all([])

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert isinstance(result, dict)
    assert result.get("ai_mode") == "mechanical", (
        f"Fallback path should set ai_mode='mechanical', got {result.get('ai_mode')!r}"
    )
    assert "reviewed_actions" in result


# ── Test 4: Empty watchlist (no candidates) ──────────────────────────────────
def test_analyze_no_candidates(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
):
    """
    Empty watchlist + empty positions. Pipeline must not crash and must return
    a valid result dict with no proposed buys.
    """
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = ai_review_approve_all([])

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": False},
        },
        watchlist=[],
    )

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert isinstance(result, dict)
    reviewed = result.get("reviewed_actions") or []
    buys = [
        a for a in reviewed
        if (
            getattr(getattr(a, "original", None), "action_type", None) == "BUY"
            or (isinstance(a, dict) and a.get("action_type") == "BUY")
        )
    ]
    assert len(buys) == 0, f"Empty watchlist should yield zero BUYs, got {len(buys)}"


# ── Test 5: Stop-loss triggered on held position ─────────────────────────────
def test_analyze_stop_loss_triggered(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_bars,
    mock_news_off,
):
    """
    Position with current_price below stop_loss must produce a SELL proposed
    action with reason indicating stop-loss (Layer 1 risk management).
    """
    # Held position: AAPL @ avg cost $150, stop $140. Mock current price $130.
    aapl_bars = _bars([150.0 + i * 0.1 for i in range(40)] + [130.0] * 30)
    mock_bars.bars["AAPL"] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "3mo")] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "1y")] = aapl_bars

    mock_yfinance.prices = {"AAPL": 130.0}
    mock_public_com.prices = {"AAPL": 130.0}

    sp = seed_portfolio(
        starting_capital=200_000.0,
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[
            {
                "ticker": "AAPL",
                "shares": 100,
                "avg_cost_basis": 150.0,
                "current_price": 130.0,
                "market_value": 13_000.0,
                "unrealized_pnl": -2_000.0,
                "unrealized_pnl_pct": -13.3,
                "stop_loss": 140.0,
                "take_profit": 180.0,
                "entry_date": "2026-04-01",
                "day_change": 0.0,
                "day_change_pct": 0.0,
                "price_high": 150.0,
            }
        ],
        transactions=[
            {
                "transaction_id": "seed-aapl-buy",
                "date": "2026-04-01T09:30:00",
                "ticker": "AAPL",
                "action": "BUY",
                "shares": 100,
                "price": 150.0,
                "total_value": 15_000.0,
                "stop_loss": 140.0,
                "take_profit": 180.0,
                "reason": "MIGRATION",
                "regime_at_entry": "BULL",
                "composite_score": 70.0,
                "factor_scores": "{}",
                "signal_rank": 1,
                "trade_rationale": "{}",
            }
        ],
        watchlist=[],
    )

    mock_anthropic.next_response = ai_review_approve_all([])

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert isinstance(result, dict)
    reviewed = result.get("reviewed_actions") or []

    sells = []
    for a in reviewed:
        original = getattr(a, "original", a if isinstance(a, dict) else None)
        if original is None:
            continue
        action_type = (
            getattr(original, "action_type", None)
            or (original.get("action_type") if isinstance(original, dict) else None)
        )
        ticker = (
            getattr(original, "ticker", None)
            or (original.get("ticker") if isinstance(original, dict) else None)
        )
        reason = (
            getattr(original, "reason", None)
            or (original.get("reason") if isinstance(original, dict) else None)
        )
        if action_type == "SELL":
            sells.append({"ticker": ticker, "reason": reason})

    assert any(s["ticker"] == "AAPL" for s in sells), (
        f"Expected a SELL proposal for AAPL when current<stop, got {sells}"
    )


# ── Test 6: AI allocator BUYs are capped to max_positions ────────────────────
def test_ai_allocator_caps_buys_to_max_positions(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    mock_bars,
):
    """
    Regression for the live bug Greg hit 2026-05-06: cluster-ignition with
    max_positions=8 received 10 BUYs from Claude through analyze + execute,
    opening 10 positions over the configured cap.

    With the fix in place: Claude proposes 10 BUYs, _validate_allocation drops
    the marginal extras so only `max_positions - held` BUYs reach reviewed.
    """
    mock_yfinance.prices = {"AAA": 50.0, "BBB": 50.0, "CCC": 50.0, "DDD": 50.0, "EEE": 50.0, "FFF": 50.0, "GGG": 50.0, "HHH": 50.0, "III": 50.0, "JJJ": 50.0}
    mock_public_com.prices = {"AAA": 50.0, "BBB": 50.0, "CCC": 50.0, "DDD": 50.0, "EEE": 50.0, "FFF": 50.0, "GGG": 50.0, "HHH": 50.0, "III": 50.0, "JJJ": 50.0}

    # H3 universe guard: seed bars + watchlist so all 10 tickers are real
    # scored candidates (Claude may only buy what it was shown).
    for _i, tkr in enumerate(['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG', 'HHH', 'III', 'JJJ']):
        bars = _bars([90.0 + _i + i * 0.3 for i in range(70)])
        mock_bars.bars[tkr] = bars
        mock_bars.bars_by_period[(tkr, "3mo")] = bars
        mock_bars.bars_by_period[(tkr, "1y")] = bars


    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "max_positions": 4,
            "enforce_max_positions": True,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[],
        transactions=[],
        watchlist=[_wl_entry("AAA", 85), _wl_entry("BBB", 84), _wl_entry("CCC", 83), _wl_entry("DDD", 82), _wl_entry("EEE", 81), _wl_entry("FFF", 80), _wl_entry("GGG", 79), _wl_entry("HHH", 78), _wl_entry("III", 77), _wl_entry("JJJ", 76)],
    )

    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"],
        shares_each=10,
        price_each=50.0,
    )

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert result.get("ai_mode") == "claude"
    reviewed = result.get("reviewed_actions") or []
    buys = [
        a for a in reviewed
        if (
            getattr(getattr(a, "original", None), "action_type", None) == "BUY"
            or (isinstance(a, dict) and a.get("original", {}).get("action_type") == "BUY")
        )
    ]
    assert len(buys) == 4, (
        f"max_positions=4 + enforce_max_positions=true should cap BUYs to 4; got {len(buys)}"
    )


def test_ai_allocator_no_cap_when_flag_absent(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    mock_bars,
):
    """
    Backward-compatibility guard: portfolios without `enforce_max_positions`
    flag in their config (i.e. all portfolios that existed before 2026-05-06)
    must keep their old behavior — Claude's BUY count is NOT truncated.

    This codifies that the cap is opt-in. If someone refactors the validator
    and accidentally makes the cap default-on, this test fails and the
    existing 35 portfolios are protected.
    """
    mock_yfinance.prices = {"AAA": 50.0, "BBB": 50.0, "CCC": 50.0, "DDD": 50.0, "EEE": 50.0, "FFF": 50.0, "GGG": 50.0, "HHH": 50.0, "III": 50.0, "JJJ": 50.0}
    mock_public_com.prices = {"AAA": 50.0, "BBB": 50.0, "CCC": 50.0, "DDD": 50.0, "EEE": 50.0, "FFF": 50.0, "GGG": 50.0, "HHH": 50.0, "III": 50.0, "JJJ": 50.0}

    # H3 universe guard: seed bars + watchlist so all 10 tickers are real
    # scored candidates (Claude may only buy what it was shown).
    for _i, tkr in enumerate(['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG', 'HHH', 'III', 'JJJ']):
        bars = _bars([90.0 + _i + i * 0.3 for i in range(70)])
        mock_bars.bars[tkr] = bars
        mock_bars.bars_by_period[(tkr, "3mo")] = bars
        mock_bars.bars_by_period[(tkr, "1y")] = bars


    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "max_positions": 4,
            # NOTE: no `enforce_max_positions` key → opt-out (old behavior)
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[], transactions=[],
        watchlist=[_wl_entry("AAA", 85), _wl_entry("BBB", 84), _wl_entry("CCC", 83), _wl_entry("DDD", 82), _wl_entry("EEE", 81), _wl_entry("FFF", 80), _wl_entry("GGG", 79), _wl_entry("HHH", 78), _wl_entry("III", 77), _wl_entry("JJJ", 76)],
    )

    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"],
        shares_each=10, price_each=50.0,
    )

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    reviewed = result.get("reviewed_actions") or []
    buys = [
        a for a in reviewed
        if (
            getattr(getattr(a, "original", None), "action_type", None) == "BUY"
            or (isinstance(a, dict) and a.get("original", {}).get("action_type") == "BUY")
        )
    ]
    assert len(buys) == 10, (
        f"Without enforce_max_positions=true, the cap must NOT apply; "
        f"existing portfolios should see all 10 BUYs as before. Got {len(buys)}."
    )


def test_sizing_block_in_prompt_when_enforce_flag_set(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
):
    """
    Portfolio limits are hard rails, not a generic deployment quota. The
    configured position/count maximums are visible, while the legacy 90%
    initial target must not be translated into "deploy this cycle" pressure.
    """
    from fixtures.mock_responses import ai_allocator_buy_basket
    mock_yfinance.prices = {}
    mock_public_com.prices = {}

    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "max_positions": 6,
            "max_position_pct": 8.0,
            "initial_deployment_target_pct": 90.0,
            "enforce_max_positions": True,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[], transactions=[], watchlist=[],
    )

    mock_anthropic.next_response = ai_allocator_buy_basket(["AAA"], shares_each=10, price_each=50.0)

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    # Inspect the prompt that was actually sent to Claude
    assert mock_anthropic.calls, "AI allocator was not called"
    prompt = mock_anthropic.calls[0]["messages"][0]["content"]
    assert "PORTFOLIO LIMITS (hard rails, not targets)" in prompt
    assert "Maximum resulting size" in prompt and "8.0%" in prompt
    assert "Maximum total positions: 6" in prompt
    assert "NO per-cycle deployment quota" in prompt
    assert "deploy ~90%" not in prompt
    assert "Holding large idle cash without justification is misalignment" not in prompt


def test_sizing_block_absent_when_flag_not_set(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
):
    """
    Without the count-cap opt-in, the prompt still states the concentration
    maximum and no-deployment-quota rule; only the count rail stays absent.
    """
    from fixtures.mock_responses import ai_allocator_buy_basket
    mock_yfinance.prices = {}
    mock_public_com.prices = {}

    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "max_positions": 6,
            # NOTE: no `enforce_max_positions` key
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[], transactions=[], watchlist=[],
    )

    mock_anthropic.next_response = ai_allocator_buy_basket(["AAA"], shares_each=10, price_each=50.0)

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    prompt = mock_anthropic.calls[0]["messages"][0]["content"]
    assert "PORTFOLIO LIMITS (hard rails, not targets)" in prompt
    assert "Maximum total positions" not in prompt
    assert "NO per-cycle deployment quota" in prompt


def test_assemble_buys_only_drops_sells_from_all_lists():
    """Defense-in-depth: _assemble_analysis_result drops SELL actions in buys_only mode."""
    from unified_analysis import _assemble_analysis_result
    from ai_review import ReviewedAction, ReviewDecision
    from enhanced_structures import ProposedAction
    from market_regime import MarketRegime

    buy = ProposedAction(
        action_type="BUY", ticker="AAPL", shares=10, price=150.0,
        stop_loss=138.0, take_profit=180.0, quant_score=70,
        factor_scores={}, regime="SIDEWAYS", reason="test",
    )
    sell = ProposedAction(
        action_type="SELL", ticker="MSFT", shares=5, price=200.0,
        stop_loss=0, take_profit=0, quant_score=0,
        factor_scores={}, regime="SIDEWAYS", reason="leaked sell",
    )
    reviewed_buy = ReviewedAction(
        original=buy, decision=ReviewDecision.APPROVE,
        ai_reasoning="", confidence=1.0,
    )
    reviewed_sell = ReviewedAction(
        original=sell, decision=ReviewDecision.APPROVE,
        ai_reasoning="", confidence=1.0,
    )

    result = _assemble_analysis_result(
        proposed_actions=[buy, sell],
        reviewed_actions=[reviewed_buy, reviewed_sell],
        portfolio_context={},
        stale_positions={},
        regime=MarketRegime.SIDEWAYS,
        mode="buys_only",
    )
    assert all(r.original.action_type == "BUY" for r in result["approved"])
    assert len(result["approved"]) == 1
    assert all(a.action_type == "BUY" for a in result["proposed_actions"])
    assert all(r.original.action_type == "BUY" for r in result["reviewed_actions"])
    assert result["mode"] == "buys_only"


def test_assemble_sells_only_drops_buys_from_all_lists():
    from unified_analysis import _assemble_analysis_result
    from ai_review import ReviewedAction, ReviewDecision
    from enhanced_structures import ProposedAction
    from market_regime import MarketRegime

    buy = ProposedAction(
        action_type="BUY", ticker="AAPL", shares=10, price=150.0,
        stop_loss=138.0, take_profit=180.0, quant_score=70,
        factor_scores={}, regime="SIDEWAYS", reason="leaked buy",
    )
    sell = ProposedAction(
        action_type="SELL", ticker="MSFT", shares=5, price=200.0,
        stop_loss=0, take_profit=0, quant_score=0,
        factor_scores={}, regime="SIDEWAYS", reason="legit sell",
    )
    reviewed_buy = ReviewedAction(
        original=buy, decision=ReviewDecision.APPROVE,
        ai_reasoning="", confidence=1.0,
    )
    reviewed_sell = ReviewedAction(
        original=sell, decision=ReviewDecision.APPROVE,
        ai_reasoning="", confidence=1.0,
    )

    result = _assemble_analysis_result(
        proposed_actions=[buy, sell],
        reviewed_actions=[reviewed_buy, reviewed_sell],
        portfolio_context={},
        stale_positions={},
        regime=MarketRegime.SIDEWAYS,
        mode="sells_only",
    )
    assert all(r.original.action_type == "SELL" for r in result["approved"])
    assert len(result["approved"]) == 1
    assert all(a.action_type == "SELL" for a in result["proposed_actions"])
    assert all(r.original.action_type == "SELL" for r in result["reviewed_actions"])
    assert result["mode"] == "sells_only"


def test_ai_driven_sells_only_skips_watchlist_scoring(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    monkeypatch,
):
    """sells_only must NOT score watchlist candidates (skips scoring + info pre-warm)."""
    from unittest.mock import MagicMock
    from unified_analysis import _run_ai_driven_analysis
    from portfolio_state import load_portfolio_state
    from stock_scorer import StockScorer

    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}

    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "strategy_dna": "test",
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[
            {
                "ticker": "AAPL",
                "shares": 10,
                "avg_cost_basis": 100.0,
                "current_price": 100.0,
                "market_value": 1_000.0,
                "unrealized_pnl": 0.0,
                "unrealized_pnl_pct": 0.0,
                "stop_loss": 92.0,
                "take_profit": 120.0,
                "entry_date": "2026-04-01",
                "day_change": 0.0,
                "day_change_pct": 0.0,
                "price_high": 100.0,
            }
        ],
        transactions=[],
        watchlist=[
            _wl_entry("MSFT", 70.0),
            _wl_entry("NVDA", 72.0),
            _wl_entry("GOOGL", 68.0),
        ],
    )

    score_calls = []

    def _track(self, tickers, *args, **kwargs):
        score_calls.append(list(tickers))
        return []  # return empty so even if called, downstream survives

    monkeypatch.setattr(StockScorer, "score_watchlist", _track)

    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    mock_anthropic.next_response = resp

    state = load_portfolio_state(fetch_prices=True, portfolio_id=sp.portfolio_id)

    result = _run_ai_driven_analysis(
        state=state,
        regime=state.regime,
        warning_severity="NORMAL",
        stale_positions={},
        layer1_sell_actions=[],
        mode="sells_only",
    )

    assert score_calls == [], f"sells_only must not score watchlist, got: {score_calls}"
    assert not any(
        r.original.action_type == "BUY" for r in result["reviewed_actions"]
    ), "sells_only must produce no BUY reviewed_actions"
    assert result.get("mode") == "sells_only"


def test_ai_driven_buys_only_drops_layer1_sells_from_output(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    monkeypatch,
):
    """buys_only must not surface Layer 1 sells in the result (passes empty layer1_sells to allocator)."""
    from unittest.mock import MagicMock
    from unified_analysis import _run_ai_driven_analysis
    from portfolio_state import load_portfolio_state
    from stock_scorer import StockScorer
    from enhanced_structures import ProposedAction

    mock_yfinance.prices = {"AAPL": 80.0}
    mock_public_com.prices = {"AAPL": 80.0}

    # Position with stop loss already breached → Layer 1 would flag it.
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "strategy_dna": "test",
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[
            {
                "ticker": "AAPL",
                "shares": 10,
                "avg_cost_basis": 100.0,
                "current_price": 80.0,
                "market_value": 800.0,
                "unrealized_pnl": -200.0,
                "unrealized_pnl_pct": -20.0,
                "stop_loss": 92.0,
                "take_profit": 120.0,
                "entry_date": "2026-04-01",
                "day_change": 0.0,
                "day_change_pct": 0.0,
                "price_high": 100.0,
            }
        ],
        transactions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )

    # Avoid real scoring (no bars mocked) — return empty so allocator gets no buys either.
    monkeypatch.setattr(StockScorer, "score_watchlist", lambda self, tickers, *a, **kw: [])

    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    mock_anthropic.next_response = resp

    state = load_portfolio_state(fetch_prices=True, portfolio_id=sp.portfolio_id)

    # Simulate Layer 1 having flagged AAPL for stop-loss sell — this is what
    # the caller would normally pass in from layer1_output.
    layer1_sell = ProposedAction(
        action_type="SELL", ticker="AAPL", shares=10, price=80.0,
        stop_loss=0, take_profit=0, quant_score=0,
        factor_scores={}, regime="SIDEWAYS", reason="stop_loss",
    )

    result = _run_ai_driven_analysis(
        state=state,
        regime=state.regime,
        warning_severity="NORMAL",
        stale_positions={},
        layer1_sell_actions=[layer1_sell],
        mode="buys_only",
    )

    assert not any(
        r.original.action_type == "SELL" for r in result["reviewed_actions"]
    ), "buys_only must drop Layer 1 sells from reviewed_actions"
    assert result.get("mode") == "buys_only"


def test_assemble_full_mode_keeps_both_sides():
    from unified_analysis import _assemble_analysis_result
    from ai_review import ReviewedAction, ReviewDecision
    from enhanced_structures import ProposedAction
    from market_regime import MarketRegime

    buy = ProposedAction(
        action_type="BUY", ticker="AAPL", shares=10, price=150.0,
        stop_loss=138.0, take_profit=180.0, quant_score=70,
        factor_scores={}, regime="SIDEWAYS", reason="test",
    )
    sell = ProposedAction(
        action_type="SELL", ticker="MSFT", shares=5, price=200.0,
        stop_loss=0, take_profit=0, quant_score=0,
        factor_scores={}, regime="SIDEWAYS", reason="test",
    )
    result = _assemble_analysis_result(
        proposed_actions=[buy, sell],
        reviewed_actions=[
            ReviewedAction(
                original=buy, decision=ReviewDecision.APPROVE,
                ai_reasoning="", confidence=1.0,
            ),
            ReviewedAction(
                original=sell, decision=ReviewDecision.APPROVE,
                ai_reasoning="", confidence=1.0,
            ),
        ],
        portfolio_context={},
        stale_positions={},
        regime=MarketRegime.SIDEWAYS,
        mode="full",
    )
    assert len(result["approved"]) == 2
    assert result["mode"] == "full"


def test_fallback_sells_only_skips_scoring(seed_portfolio, mock_anthropic, mock_yfinance, monkeypatch):
    """Non-AI-driven (fallback) path: sells_only must not score watchlist."""
    from unified_analysis import _run_fallback_scoring_step2
    from portfolio_state import load_portfolio_state
    from stock_scorer import StockScorer

    sp = seed_portfolio(
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[{"ticker": "AAPL", "shares": 10, "avg_cost_basis": 100.0,
                    "current_price": 80.0,
                    "stop_loss": 92.0, "take_profit": 120.0}],
        watchlist=[_wl_entry("MSFT", 60.0), _wl_entry("NVDA", 60.0)],
    )

    state = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    score_calls = []
    original = StockScorer.score_watchlist
    def _track(self, tickers, *args, **kwargs):
        score_calls.append(list(tickers))
        return original(self, tickers, *args, **kwargs)
    monkeypatch.setattr(StockScorer, "score_watchlist", _track)

    # Call _run_fallback_scoring_step2 directly with sells_only — no buys must be added,
    # and score_watchlist must NOT be called.
    result = _run_fallback_scoring_step2(
        state=state,
        regime=state.regime,
        preservation_active=False,
        config=state.config,
        position_multiplier=1.0,
        proposed_actions=[],
        mode="sells_only",
    )

    assert score_calls == [], f"sells_only fallback must not score, got {score_calls}"
    assert all(a.action_type != "BUY" for a in result), \
        "sells_only fallback must produce no BUY actions"


def test_enhanced_sells_only_skips_layer2_and_layer3(seed_portfolio, mock_anthropic, mock_yfinance):
    """Enhanced path sells_only short-circuits before Layer 2; proposed_actions returns unchanged."""
    from unified_analysis import _run_enhanced_layers_step2
    from portfolio_state import load_portfolio_state
    from enhanced_structures import ProposedAction

    sp = seed_portfolio(
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": True},
        },
        positions=[{"ticker": "AAPL", "shares": 10, "avg_cost_basis": 100.0,
                    "current_price": 80.0,
                    "stop_loss": 92.0, "take_profit": 120.0}],
        watchlist=[_wl_entry("MSFT", 70.0), _wl_entry("NVDA", 70.0)],
    )
    state_pid = sp.portfolio_id
    state = load_portfolio_state(fetch_prices=False, portfolio_id=state_pid)

    # Seed proposed_actions with a Layer-1-style sell that should pass through
    layer1_sell = ProposedAction(
        action_type="SELL", ticker="AAPL", shares=10, price=80.0,
        stop_loss=92.0, take_profit=120.0, quant_score=0,
        factor_scores={}, regime=state.regime.value, reason="Layer 1 stop",
    )
    proposed_actions = [layer1_sell]

    result_actions, info_cache = _run_enhanced_layers_step2(
        state=state,
        layer1_output={"sell_proposals": [], "deterioration_alerts": [], "updated_stops": {}},
        regime=state.regime,
        preservation_active=False,
        config=state.config,
        portfolio_id=state_pid,
        proposed_actions=proposed_actions,
        info_cache={},
        mode="sells_only",
    )
    # Result should be unchanged from input — Layer 1 sell pass-through, no new buys
    assert result_actions == proposed_actions
    assert all(a.action_type == "SELL" for a in result_actions)
    assert info_cache == {}


def test_enhanced_buys_only_drops_rotation_pairs(seed_portfolio, mock_anthropic, mock_yfinance):
    """Enhanced path buys_only: keep Layer 2 buy_proposals; drop rotation_sells AND rotation_buys."""
    # Structural assertion: in buys_only the result must contain no SELL actions.
    # Rotation buys/sells are paired in Layer 2; dropping rotation sells without dropping
    # rotation buys would create unfunded buys. Confirm both sides are dropped.
    from unified_analysis import _run_enhanced_layers_step2
    from portfolio_state import load_portfolio_state

    sp = seed_portfolio(
        config_overrides={
            "ai_driven": False,
            "enhanced_trading": {"enable_layers": True},
        },
        positions=[{"ticker": "AAPL", "shares": 10, "avg_cost_basis": 100.0,
                    "current_price": 100.0,
                    "stop_loss": 92.0, "take_profit": 120.0}],
        watchlist=[_wl_entry("MSFT", 70.0), _wl_entry("NVDA", 70.0)],
    )
    state = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)

    result_actions, _ = _run_enhanced_layers_step2(
        state=state,
        layer1_output={"sell_proposals": [], "deterioration_alerts": [], "updated_stops": {}},
        regime=state.regime,
        preservation_active=False,
        config=state.config,
        portfolio_id=sp.portfolio_id,
        proposed_actions=[],
        info_cache={},
        mode="buys_only",
    )
    # No SELL actions at all (Layer 1 sells empty AND rotation_sells filtered)
    assert all(a.action_type != "SELL" for a in result_actions), \
        "buys_only must drop all SELL actions, including rotation sells"


def test_run_unified_analysis_accepts_mode_param(seed_portfolio, mock_anthropic, mock_yfinance):
    """Smoke test: run_unified_analysis accepts mode kwarg and result includes it."""
    from unified_analysis import run_unified_analysis
    from unittest.mock import MagicMock

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )
    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    # Each call to run_unified_analysis triggers one allocator call → set responses sequentially
    mock_anthropic.next_response = resp

    result_full = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id, mode="full")
    mock_anthropic.next_response = resp
    result_buys = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id, mode="buys_only")
    mock_anthropic.next_response = resp
    result_sells = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id, mode="sells_only")

    assert result_full.get("mode") == "full"
    assert result_buys.get("mode") == "buys_only"
    assert result_sells.get("mode") == "sells_only"


def test_run_unified_analysis_default_mode_is_full(seed_portfolio, mock_anthropic, mock_yfinance):
    """Backward compat: calling without mode kwarg behaves exactly like mode='full'."""
    from unified_analysis import run_unified_analysis
    from unittest.mock import MagicMock

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )
    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    mock_anthropic.next_response = resp

    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    assert result.get("mode") == "full"


def test_analyze_endpoint_writes_to_mode_specific_slot(seed_portfolio, mock_anthropic, mock_yfinance):
    """Each mode writes to its own .last_analysis.{slot}.json."""
    from fastapi.testclient import TestClient
    from api.main import app
    from unittest.mock import MagicMock

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )
    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    mock_anthropic.next_response = resp

    client = TestClient(app)
    r_full = client.post(f"/api/{sp.portfolio_id}/analyze")
    assert r_full.status_code == 200, r_full.text
    mock_anthropic.next_response = resp
    r_buys = client.post(f"/api/{sp.portfolio_id}/analyze?mode=buys_only")
    assert r_buys.status_code == 200, r_buys.text
    mock_anthropic.next_response = resp
    r_sells = client.post(f"/api/{sp.portfolio_id}/analyze?mode=sells_only")
    assert r_sells.status_code == 200, r_sells.text

    pdir = sp.portfolio_dir
    assert (pdir / ".last_analysis.json").exists()
    assert (pdir / ".last_analysis.buys.json").exists()
    assert (pdir / ".last_analysis.sells.json").exists()


def test_analyze_endpoint_rejects_invalid_mode(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[], watchlist=[_wl_entry("MSFT", 70.0)],
    )
    client = TestClient(app)
    r = client.post(f"/api/{sp.portfolio_id}/analyze?mode=bogus")
    assert r.status_code == 400


def test_execute_endpoint_reads_from_mode_specific_slot(seed_portfolio, mock_anthropic, mock_yfinance):
    """/execute?mode=buys_only must read from .last_analysis.buys.json and consume it."""
    from fastapi.testclient import TestClient
    from api.main import app
    from unittest.mock import MagicMock

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )
    resp = MagicMock()
    resp.content = [MagicMock(text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"test","cash_after_plan":100000}')]
    resp.model = "claude-opus-4-7"
    mock_anthropic.next_response = resp

    client = TestClient(app)
    r1 = client.post(f"/api/{sp.portfolio_id}/analyze?mode=buys_only")
    assert r1.status_code == 200
    assert (sp.portfolio_dir / ".last_analysis.buys.json").exists()

    r2 = client.post(f"/api/{sp.portfolio_id}/execute?mode=buys_only")
    assert r2.status_code == 200, r2.text
    # After execute, slot file should be consumed
    assert not (sp.portfolio_dir / ".last_analysis.buys.json").exists()


def test_execute_returns_400_when_slot_missing(seed_portfolio):
    """/execute?mode=sells_only with no prior analyze for that slot → 400."""
    from fastapi.testclient import TestClient
    from api.main import app

    sp = seed_portfolio(
        config_overrides={"ai_driven": True, "strategy_dna": "test"},
        positions=[],
        watchlist=[_wl_entry("MSFT", 70.0)],
    )
    client = TestClient(app)
    r = client.post(f"/api/{sp.portfolio_id}/execute?mode=sells_only")
    assert r.status_code == 400, r.text


# ── Regression: AI-driven path must pass info_cache to the scorer ────────────
def test_ai_driven_factor_scores_use_fundamentals(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_bars,
    mock_info_prewarm,
    mock_news_off,
):
    """
    Regression (2026-06-05): run_ai_driven_analysis pre-warmed info_cache but
    never passed it to scorer.score_watchlist(), so earnings_growth and
    quality factor scores were hardcoded 50.0 defaults on every AI-driven
    proposal — degrading the quant ranking Claude sees and freezing both
    factors out of the learning pipeline.

    Seeds a candidate with strong fundamentals and asserts the BUY proposal's
    factor_scores reflect them (not the 50.0 "data unavailable" defaults).
    """
    closes = [100.0 + i * 0.3 + (1.0 if i % 3 else -1.5) for i in range(70)]
    aapl_bars = _bars(closes)
    mock_bars.bars["AAPL"] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "3mo")] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "1y")] = aapl_bars

    # Strong fundamentals → earnings_growth avg(85, 80) = 82.5,
    # quality avg(85, 80, 80) = 81.7. Both far from the 50.0 default.
    mock_info_prewarm.info["AAPL"] = {
        "sector": "Technology",
        "marketCap": 3e12,
        "earningsQuarterlyGrowth": 0.30,
        "revenueGrowth": 0.25,
        "grossMargins": 0.55,
        "returnOnEquity": 0.22,
        "debtToEquity": 30.0,
    }

    mock_yfinance.prices = {"AAPL": 120.0}
    mock_public_com.prices = {"AAPL": 120.0}

    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL"], shares_each=10, price_each=120.0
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
        watchlist=[_wl_entry("AAPL", 70.0)],
    )

    from unified_analysis import run_unified_analysis

    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    assert result.get("ai_mode") == "claude"

    # Find the AAPL BUY and inspect its recorded factor_scores
    buy_factors = None
    for a in result.get("approved") or []:
        original = a.get("original") if isinstance(a, dict) else getattr(a, "original", None)
        if original is None:
            continue
        ticker = original.get("ticker") if isinstance(original, dict) else getattr(original, "ticker", None)
        action = original.get("action_type") if isinstance(original, dict) else getattr(original, "action_type", None)
        if ticker == "AAPL" and action == "BUY":
            buy_factors = (
                original.get("factor_scores")
                if isinstance(original, dict)
                else getattr(original, "factor_scores", None)
            )
            break

    assert buy_factors, f"No AAPL BUY with factor_scores found in approved actions: {result.get('approved')}"
    assert buy_factors.get("earnings_growth", 50.0) > 60.0, (
        f"earnings_growth score is {buy_factors.get('earnings_growth')} — expected >60 from seeded "
        f"fundamentals. info_cache is not reaching score_watchlist() in the AI-driven path."
    )
    assert buy_factors.get("quality", 50.0) > 60.0, (
        f"quality score is {buy_factors.get('quality')} — expected >60 from seeded fundamentals. "
        f"info_cache is not reaching score_watchlist() in the AI-driven path."
    )


def test_truncated_allocator_response_falls_back_no_buys(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_bars, mock_news_off,
):
    """H6 (2026-07-05): stop_reason=max_tokens means a possibly-partial plan —
    the allocator must refuse to parse it and fall back (no buys proposed)."""
    from unittest.mock import MagicMock

    resp = MagicMock()
    resp.content = [MagicMock(type="text", text='{"allocation_plan": [{"ticker": "AAPL", "shares": 10, "price": 100.0, "stop_loss": 90.0, "take_profit": 120.0, "reasoning": "x"}], "sells": []}')]
    resp.stop_reason = "max_tokens"  # truncated!
    mock_anthropic.next_response = resp
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}

    aapl_bars = _bars([100.0 + i * 0.3 for i in range(70)])
    mock_bars.bars["AAPL"] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "3mo")] = aapl_bars
    mock_bars.bars_by_period[("AAPL", "1y")] = aapl_bars

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[_wl_entry("AAPL", 80.0)],
    )

    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert result.get("ai_mode") == "mechanical_fallback", (
        f"expected mechanical_fallback after truncation, got {result.get('ai_mode')}"
    )
    buys = [a for a in result.get("approved", []) + result.get("modified", [])
            if getattr(getattr(a, "original", None), "action_type", None) == "BUY"
            or (isinstance(a, dict) and (a.get("original") or {}).get("action_type") == "BUY")]
    assert buys == [], "truncated allocation was parsed and produced buys"
