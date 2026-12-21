"""
Integration tests for run_unified_analysis().

Test 1 is the harness smoke test — must pass before any other test
is meaningful. The rest cover analyze-side regressions (no candidates,
stop-loss triggered, mode handling, allocator caps). Every desk is AI-driven.
"""
import pandas as pd

from fixtures.mock_responses import (
    ai_allocator_buy_basket,
    ai_allocator_empty,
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
    mock_anthropic.next_response = ai_allocator_empty()

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={
            "ai_driven": True,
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
    monkeypatch,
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
            "ai_driven": True,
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

    mock_anthropic.next_response = ai_allocator_empty()

    # Layer 1 flags the breached stop and hands it to the PM as a sell for it
    # to decide on; capture what reaches the allocator.
    import unified_analysis
    handed_over = {}
    real_allocation = unified_analysis.run_ai_allocation

    def _spy(*args, **kwargs):
        handed_over["layer1_sells"] = list(kwargs.get("layer1_sells") or [])
        return real_allocation(*args, **kwargs)

    monkeypatch.setattr(unified_analysis, "run_ai_allocation", _spy)

    result = unified_analysis.run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    assert isinstance(result, dict)
    sells = [(a.ticker, a.reason) for a in handed_over["layer1_sells"] if a.action_type == "SELL"]
    assert any(ticker == "AAPL" for ticker, _ in sells), (
        f"Expected a Layer 1 SELL for AAPL when current<stop, got {sells}"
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

    With the fix in place: Claude proposes 10 BUYs, and the canonical
    constraint engine rejects the extras so only `max_positions - held` BUYs
    reach reviewed.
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


def test_ai_allocator_hard_caps_any_finite_max_positions(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
    mock_bars,
):
    """V4 makes every finite max_positions declaration a hard cap."""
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
                # V4 derives enforcement from the finite value even without the
                # legacy compatibility flag.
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
    assert len(buys) == 4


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


def test_sizing_block_includes_any_finite_max_positions(
    seed_portfolio,
    mock_anthropic,
    mock_yfinance,
    mock_public_com,
    mock_news_off,
):
    """V4 normalizes a finite count to hard before the prompt is built."""
    from fixtures.mock_responses import ai_allocator_buy_basket
    mock_yfinance.prices = {}
    mock_public_com.prices = {}

    sp = seed_portfolio(
        starting_capital=1_000_000.0,
        config_overrides={
            "ai_driven": True,
            "full_watchlist_prompt": False,
            "max_positions": 6,
                # V4 derives enforcement from the finite value.
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[], transactions=[], watchlist=[],
    )

    mock_anthropic.next_response = ai_allocator_buy_basket(["AAA"], shares_each=10, price_each=50.0)

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)

    prompt = mock_anthropic.calls[0]["messages"][0]["content"]
    assert "PORTFOLIO LIMITS (hard rails, not targets)" in prompt
    assert "Maximum total positions: 6 (enforced)." in prompt
    assert "NO per-cycle deployment quota" in prompt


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
        stale_positions={},
        layer1_sell_actions=[layer1_sell],
        mode="buys_only",
    )

    assert not any(
        r.original.action_type == "SELL" for r in result["reviewed_actions"]
    ), "buys_only must drop Layer 1 sells from reviewed_actions"
    assert result.get("mode") == "buys_only"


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


def _count_scenario(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_bars, *,
                    config, tickers, shares_each, price=50.0, capital=1_000_000.0):
    mock_yfinance.prices = {t: price for t in tickers}
    mock_public_com.prices = {t: price for t in tickers}
    for _i, tkr in enumerate(tickers):
        bars = _bars([price - 10 + _i + i * 0.3 for i in range(70)])
        mock_bars.bars[tkr] = bars
        mock_bars.bars_by_period[(tkr, "3mo")] = bars
        mock_bars.bars_by_period[(tkr, "1y")] = bars
    sp = seed_portfolio(
        starting_capital=capital,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False,
                          "enhanced_trading": {"enable_layers": False}, **config},
        positions=[],
        transactions=[],
        watchlist=[_wl_entry(t, 85 - i) for i, t in enumerate(tickers)],
    )
    mock_anthropic.next_response = ai_allocator_buy_basket(tickers, shares_each=shares_each, price_each=price)
    from unified_analysis import run_unified_analysis
    return run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id), sp.portfolio_id


def test_summary_counts_proposals_the_validator_dropped(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, mock_bars,
):
    """10 proposed, 4 allowed: the summary says 4 approved and 6 vetoed, not a fixed 0."""
    tickers = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"]
    result, _pid = _count_scenario(
        seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_bars,
        config={"max_positions": 4, "enforce_max_positions": True}, tickers=tickers, shares_each=10,
    )
    summary = result["summary"]
    assert summary["vetoed"] == 6
    assert summary["counts_recorded"] is True  # a real count, not the old fixed 0
    assert summary["approved"] + summary["modified"] == len(result["approved"]) == 4
    assert summary["can_execute"] is True


def test_summary_counts_a_proposal_cut_to_a_smaller_size_as_modified(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, mock_bars,
):
    """A buy the constraint engine shrinks is 'modified', and is still executable (not double counted)."""
    result, pid = _count_scenario(
        seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_bars,
        config={"max_position_pct": 5.0}, tickers=["AAA", "BBB"], shares_each=4_000, capital=1_000_000.0,
    )
    summary = result["summary"]
    assert summary["modified"] == 2, summary  # both asked for 4,000 shares and were capped to 1,000
    assert summary["approved"] == 0 and summary["vetoed"] == 0
    # The decision index carries the same counts, and says they are recorded.
    from decision_trace import list_recent
    rows = list_recent(pid)
    assert rows and rows[0]["modified"] == 2 and rows[0]["vetoed"] == 0 and rows[0]["counts_recorded"] is True
    assert summary["approved"] + summary["modified"] == len(result["approved"])
