import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import inspect

import pytest
from unittest.mock import patch, MagicMock


# ─── Task 1: TradeAnalyzer portfolio_id ────────────────────────────────────────

def test_trade_analyzer_accepts_portfolio_id():
    """TradeAnalyzer.__init__ must accept portfolio_id and store it."""
    from trade_analyzer import TradeAnalyzer
    ta = TradeAnalyzer(portfolio_id="microcap")
    assert ta.portfolio_id == "microcap"


def test_trade_analyzer_no_arg_defaults_to_none():
    from trade_analyzer import TradeAnalyzer
    ta = TradeAnalyzer()
    assert ta.portfolio_id is None


def test_trade_analyzer_load_transactions_uses_portfolio_id():
    """load_transactions() must pass portfolio_id to load_portfolio_state."""
    from trade_analyzer import TradeAnalyzer
    import pandas as pd
    mock_state = MagicMock()
    mock_state.transactions = pd.DataFrame()
    with patch("trade_analyzer.load_portfolio_state", return_value=mock_state) as mock_load:
        ta = TradeAnalyzer(portfolio_id="my-portfolio")
        ta.load_transactions()
        mock_load.assert_called_once_with(fetch_prices=False, portfolio_id="my-portfolio")


# ─── Task 2: EarlyWarningSystem Bug B ──────────────────────────────────────────

def test_early_warning_passes_portfolio_id_to_trade_analyzer():
    """EarlyWarningSystem must pass portfolio_id to TradeAnalyzer."""
    from early_warning import EarlyWarningSystem
    with patch("early_warning.load_portfolio_state") as mock_lps, \
         patch("early_warning.TradeAnalyzer") as mock_ta:
        mock_lps.return_value = MagicMock(positions=MagicMock(empty=True),
                                           snapshots=MagicMock(empty=True),
                                           transactions=MagicMock(empty=True))
        EarlyWarningSystem(portfolio_id="my-portfolio")
        mock_ta.assert_called_once_with(portfolio_id="my-portfolio")


# ─── Task 2: PortfolioAnalytics Bug C ──────────────────────────────────────────

def test_portfolio_analytics_benchmark_uses_config():
    """fetch_benchmark_data must use config benchmark_symbol, not hardcoded ^RUT."""
    from analytics import PortfolioAnalytics
    with patch("analytics.load_portfolio_state") as mock_lps:
        mock_state = MagicMock()
        mock_state.config = {
            "benchmark_symbol": "^GSPC",
            "fallback_benchmark": "SPY",
        }
        mock_state.snapshots = MagicMock(empty=True)
        mock_lps.return_value = mock_state

        pa = PortfolioAnalytics(portfolio_id="adjacent-supporters-of-ai")

        with patch("yfinance.download", return_value=MagicMock(empty=True)) as mock_dl:
            pa.fetch_benchmark_data("2026-01-01", "2026-03-25")
            # First call should use ^GSPC (from config), not ^RUT
            first_ticker = mock_dl.call_args_list[0][0][0]
            assert first_ticker == "^GSPC", f"Expected ^GSPC, got {first_ticker}"


# ─── Task 3: prompt_extras threading ───────────────────────────────────────────

def test_run_ai_allocation_accepts_prompt_extras():
    """run_ai_allocation must accept a prompt_extras optional kwarg."""
    from ai_allocator import run_ai_allocation
    sig = inspect.signature(run_ai_allocation)
    assert "prompt_extras" in sig.parameters
    assert sig.parameters["prompt_extras"].default is None


def test_build_allocation_prompt_accepts_prompt_extras():
    """_build_allocation_prompt must accept a prompt_extras optional kwarg."""
    from ai_allocator import _build_allocation_prompt
    sig = inspect.signature(_build_allocation_prompt)
    assert "prompt_extras" in sig.parameters
    assert sig.parameters["prompt_extras"].default is None


# ─── Task 4: prompt block rendering ────────────────────────────────────────────

import pandas as pd
from datetime import date, timedelta


def _make_state(entry_date=None, cash=50000.0, total_equity=100000.0,
                portfolio_id="test"):
    """Build a minimal mock PortfolioState for prompt tests."""
    pos_data = {}
    if entry_date:
        pos_data = {
            "ticker": ["AROC"],
            "shares": [100],
            "current_price": [36.84],
            "unrealized_pnl_pct": [2.8],
            "market_value": [3684.0],
            "stop_loss": [32.96],
            "take_profit": [42.99],
            "entry_date": [entry_date],
        }
    positions = pd.DataFrame(pos_data)
    state = MagicMock()
    state.positions = positions
    state.cash = cash
    state.total_equity = total_equity
    state.num_positions = len(positions)
    state.config = {
        "full_watchlist_prompt": False,
        # Configured factor weights drive the ACTIVE SCORING WEIGHTS block
        # (audit 4.3 replaced the anti-correlated FACTOR INTELLIGENCE block).
        "scoring": {"default_weights": {
            "value_timing": 0.238, "price_momentum": 0.156, "quality": 0.151,
            "volatility": 0.151, "volume": 0.151, "earnings_growth": 0.153,
        }},
    }
    state.portfolio_id = portfolio_id
    return state


def _run_prompt(prompt_extras=None, entry_date=None, portfolio_id="test"):
    """Helper: run _build_allocation_prompt with minimal args, return prompt string."""
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    state = _make_state(entry_date=entry_date, portfolio_id=portfolio_id)
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _blocks = _build_allocation_prompt(
            state=state,
            layer1_sells=[],
            scored_candidates=[],
            sector_map={},
            regime=MarketRegime.BULL,
            strategy_dna="Test strategy",
            available_cash=50000.0,
            prompt_extras=prompt_extras,
            portfolio_id=portfolio_id,
        )
    return prompt


def _regime_prompt(config_regime, market_view=None):
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    state = _make_state()
    state.config = dict(state.config, **config_regime)
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _blocks = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=50000.0, portfolio_id="test", market_view=market_view,
        )
    return prompt


def _view(**kw):
    from market_trend import MarketView
    base = dict(symbol="^GSPC", status="OK", trend="UP", trend_since="2026-04-09",
                gap_200_pct=1.0, sma_200_rising=True, gap_50_pct=-3.2, return_20d_pct=-3.6,
                phase="pulling_back", weather="STORMY", vix=22.9, swings_ratio=1.89)
    return MarketView(**{**base, **kw})


def test_classic_view_keeps_the_old_regime_block_and_stop_wording():
    prompt = _regime_prompt({"regime": {"pm_view": "classic", "stop_mode": "by_label"}})
    assert "MARKET REGIME: SIDEWAYS" in prompt
    assert "and a regime stop" in prompt
    assert "regime stop 7% below entry" not in prompt
    # The regime stop is one of four candidates. The prompt used to say it was
    # the one in force on every position, which was false for most holdings.
    assert "governs every position" not in prompt
    assert "currently the regime stop" not in prompt


def test_default_view_shows_trend_and_risk_weather_not_the_label():
    prompt = _regime_prompt({}, market_view=_view())
    assert "MARKET (^GSPC):" in prompt
    assert "Trend: UP — 1.0% above a rising 200-day average" in prompt
    assert "Right now: pulling back — 3.2% below the 50-day" in prompt
    assert "Risk weather: STORMY — VIX 22.9" in prompt
    assert "MARKET REGIME" not in prompt and "SIDEWAYS" not in prompt
    assert "(weak)" not in prompt
    # Flat regime stop (the default) names its distance.
    assert "and a regime stop 7% below entry" in prompt


@pytest.mark.parametrize("view", [None, "unknown"])
def test_unknown_view_leaves_the_market_block_out_with_no_caveat(view):
    if view == "unknown":
        from market_trend import MarketView
        view = MarketView(symbol="^GSPC", status="UNKNOWN",
                          reason="last bar 2026-11-10 is 4 sessions old", bars_used=480,
                          last_bar_date="2026-11-10")
    prompt = _regime_prompt({}, market_view=view)
    assert "MARKET (" not in prompt and "MARKET REGIME" not in prompt
    assert "sessions old" not in prompt and "2026-11-10" not in prompt
    assert "UNKNOWN" not in prompt
    # The regime stop itself is unaffected: it does not depend on the label.
    assert "and a regime stop 7% below entry" in prompt


def test_prompt_never_mentions_the_regime_when_switched_off():
    prompt = _regime_prompt({"regime": {"enabled": False}})
    assert "regime" not in prompt.lower(), [
        line for line in prompt.splitlines() if "regime" in line.lower()]
    assert "TIGHTEST of your fixed stop, a trailing stop, and a volatility stop" in prompt


def test_prompt_includes_days_held_when_entry_date_set():
    """Position lines must include (Xd held) when entry_date is available."""
    entry = (date.today() - timedelta(days=20)).isoformat()
    prompt = _run_prompt(entry_date=entry)
    assert "20d held" in prompt or "20 days" in prompt.lower() or "(20d" in prompt


def test_prompt_includes_cash_idle_note():
    """Current Cash line must include idle time when days_since_last_buy is set."""
    extras = {"trade_stats": None, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": 8, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "idle 8" in prompt or "8 days" in prompt.lower()


def test_prompt_includes_fresh_portfolio_note_when_no_buys():
    """Current Cash line must say 'no buys yet' when days_since_last_buy is None."""
    extras = {"trade_stats": None, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": None, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "no buys yet" in prompt or "fresh portfolio" in prompt


def test_prompt_includes_perf_block_when_enough_trades():
    """PORTFOLIO PERFORMANCE block must appear when >= 5 trades and metrics available."""
    from trade_analyzer import TradeStats
    from analytics import RiskMetrics
    stats = TradeStats(total_trades=10, winning_trades=6, losing_trades=4,
                       win_rate_pct=60.0, avg_win_pct=8.4, avg_loss_pct=-4.1,
                       profit_factor=2.05, avg_trade_pct=2.5,
                       best_trade_ticker="X", best_trade_pct=15.0,
                       worst_trade_ticker="Y", worst_trade_pct=-6.0,
                       total_realized_pnl=3200.0, open_positions=2)
    metrics = RiskMetrics(sharpe_ratio=1.2, sortino_ratio=1.5,
                          max_drawdown_pct=-8.0, max_drawdown_start="", max_drawdown_end="",
                          calmar_ratio=1.0, volatility_annual=15.0,
                          total_return_pct=12.3, cagr_pct=10.0,
                          current_drawdown_pct=-2.1, exposure_pct=75.0, days_tracked=90,
                          benchmark_return_pct=8.1, alpha_pct=4.2)
    extras = {"trade_stats": stats, "portfolio_metrics": metrics,
              "warnings": [], "days_since_last_buy": None, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "PORTFOLIO PERFORMANCE" in prompt
    assert "Win rate" in prompt
    assert "60%" in prompt


def test_prompt_omits_perf_block_under_5_trades():
    """PORTFOLIO PERFORMANCE block must be omitted when < 5 completed trades."""
    from trade_analyzer import TradeStats
    from analytics import RiskMetrics
    stats = TradeStats(total_trades=3, winning_trades=2, losing_trades=1,
                       win_rate_pct=66.7, avg_win_pct=5.0, avg_loss_pct=-3.0,
                       profit_factor=3.3, avg_trade_pct=2.3,
                       best_trade_ticker="X", best_trade_pct=8.0,
                       worst_trade_ticker="Y", worst_trade_pct=-3.0,
                       total_realized_pnl=700.0, open_positions=1)
    metrics = RiskMetrics(sharpe_ratio=1.0, sortino_ratio=1.2,
                          max_drawdown_pct=-3.0, max_drawdown_start="", max_drawdown_end="",
                          calmar_ratio=1.0, volatility_annual=10.0,
                          total_return_pct=5.0, cagr_pct=4.0,
                          current_drawdown_pct=-1.0, exposure_pct=60.0, days_tracked=30,
                          benchmark_return_pct=3.0, alpha_pct=2.0)
    extras = {"trade_stats": stats, "portfolio_metrics": metrics,
              "warnings": [], "days_since_last_buy": None, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "PORTFOLIO PERFORMANCE" not in prompt


def test_prompt_never_carries_early_warning_alerts():
    """Early warnings are operator telemetry, not prompt content (Greg,
    2026-10-23): MAX's 13% drawdown from a June peak raised DANGER on an
    all-cash book, and the prompt told it to size at 50% and prefer risk
    reduction, which kept it in cash and the drawdown in place."""
    from early_warning import Warning, WarningSeverity
    w = Warning(id="drawdown_critical", title="Critical Drawdown",
                description="Portfolio is 13.2% below peak. Capital preservation mode recommended.",
                severity=WarningSeverity.CRITICAL, category="risk")
    extras = {"trade_stats": None, "portfolio_metrics": None,
              "warnings": [w], "days_since_last_buy": None, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "ACTIVE ALERTS" not in prompt
    assert "Critical Drawdown" not in prompt
    assert "EARLY-WARNING" not in prompt


def test_prompt_omits_alerts_block_when_no_warnings():
    """ACTIVE ALERTS block must be omitted when warnings list is empty."""
    extras = {"trade_stats": None, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": None, "factor_summary": None}
    prompt = _run_prompt(prompt_extras=extras)
    assert "ACTIVE ALERTS" not in prompt


def test_prompt_includes_factor_block_when_enough_trades():
    """The scoring-weights block appears when >= 10 trades (audit 4.3 replaced the
    old FACTOR INTELLIGENCE block). The weights are the CONFIGURED ones: learning is
    shadow-only and never writes config, so the block must not call them learned."""
    from trade_analyzer import TradeStats
    stats = TradeStats(total_trades=22, winning_trades=14, losing_trades=8,
                       win_rate_pct=63.6, avg_win_pct=8.0, avg_loss_pct=-4.0,
                       profit_factor=2.8, avg_trade_pct=3.5,
                       best_trade_ticker="A", best_trade_pct=20.0,
                       worst_trade_ticker="B", worst_trade_pct=-8.0,
                       total_realized_pnl=9500.0, open_positions=3)
    factor_summary = {
        "status": "ok",
        "total_analyzed_trades": 22,
        "factors": [
            {"factor": "value_timing", "win_rate": 71.0, "total_trades": 22,
             "total_contribution": 4200.0, "trend": "improving", "best_regime": "BULL"},
            {"factor": "price_momentum", "win_rate": 65.0, "total_trades": 22,
             "total_contribution": 3100.0, "trend": "stable", "best_regime": "BULL"},
            {"factor": "quality", "win_rate": 58.0, "total_trades": 22,
             "total_contribution": 2000.0, "trend": "stable", "best_regime": "BULL"},
            {"factor": "volume", "win_rate": 44.0, "total_trades": 22,
             "total_contribution": -400.0, "trend": "declining", "best_regime": "SIDEWAYS"},
        ],
    }
    extras = {"trade_stats": stats, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": None, "factor_summary": factor_summary}
    prompt = _run_prompt(prompt_extras=extras)
    assert "ACTIVE SCORING WEIGHTS (22 completed trades)" in prompt
    assert "These configured weights explain how the composite scores" in prompt
    # No learner claim anywhere in the block: it is not true of config weights.
    assert "LEARNED FACTOR WEIGHTS" not in prompt
    assert "Bayesian" not in prompt
    assert "raises the weight of factors" not in prompt
    assert "ledger found more predictive" not in prompt
    assert "value_timing" in prompt
    assert "24%" in prompt  # value_timing weight 0.238 → 24%
    # The bogus win-rate ranking and "trend" narrative are gone.
    assert "Strongest predictors" not in prompt
    assert "71%" not in prompt


def test_asymmetric_prompt_identifies_configured_weights_without_shadow_candidate():
    """Asymmetric sees active score construction and current efficacy as distinct evidence."""
    from trade_analyzer import TradeStats
    stats = TradeStats(total_trades=22, winning_trades=14, losing_trades=8,
                       win_rate_pct=63.6, avg_win_pct=8.0, avg_loss_pct=-4.0,
                       profit_factor=2.8, avg_trade_pct=3.5,
                       best_trade_ticker="A", best_trade_pct=20.0,
                       worst_trade_ticker="B", worst_trade_pct=-8.0,
                       total_realized_pnl=9500.0, open_positions=3)
    extras = {"trade_stats": stats, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": None, "factor_summary": None}

    prompt = _run_prompt(
        prompt_extras=extras,
        portfolio_id="asymmetric-catalyst-hunters",
    )

    assert "ACTIVE SCORING WEIGHTS" in prompt
    assert "LEARNED FACTOR WEIGHTS" not in prompt
    assert "not evidence that a factor currently predicts returns" in prompt
    assert "use the FACTOR EFFICACY block" in prompt
    assert "Unvalidated shadow weight candidates are excluded" in prompt


def test_asymmetric_prompt_requires_a_holding_without_forcing_ineligible_trade():
    prompt = _run_prompt(portfolio_id="asymmetric-catalyst-hunters")
    assert "must not have an empty portfolio" in prompt
    assert "maintain at least one holding" in prompt
    assert "subject to deterministic validation and human approval" in prompt
    assert "Never invent evidence or force an ineligible trade" in prompt
    assert "must not have an empty portfolio" not in _run_prompt()


def test_prompt_omits_factor_block_under_10_trades():
    """FACTOR INTELLIGENCE block must be omitted when < 10 completed trades."""
    from trade_analyzer import TradeStats
    stats = TradeStats(total_trades=7, winning_trades=4, losing_trades=3,
                       win_rate_pct=57.1, avg_win_pct=6.0, avg_loss_pct=-3.5,
                       profit_factor=2.3, avg_trade_pct=2.2,
                       best_trade_ticker="A", best_trade_pct=10.0,
                       worst_trade_ticker="B", worst_trade_pct=-5.0,
                       total_realized_pnl=2000.0, open_positions=2)
    factor_summary = {
        "status": "ok",
        "factors": [{"factor": "value_timing", "win_rate": 71.0, "total_trades": 7,
                     "total_contribution": 1000.0, "trend": "stable", "best_regime": "BULL"}],
    }
    extras = {"trade_stats": stats, "portfolio_metrics": None,
              "warnings": [], "days_since_last_buy": None, "factor_summary": factor_summary}
    prompt = _run_prompt(prompt_extras=extras)
    assert "FACTOR INTELLIGENCE" not in prompt


def test_prompt_extras_none_produces_no_new_sections():
    """When prompt_extras=None, none of the 5 new blocks appear."""
    prompt = _run_prompt(prompt_extras=None)
    assert "PORTFOLIO PERFORMANCE" not in prompt
    assert "ACTIVE ALERTS" not in prompt
    assert "FACTOR INTELLIGENCE" not in prompt


def test_prompt_renders_candidate_gate_note():
    """When candidate_gates filtered the board, the PM must see the note."""
    extras = {"trade_stats": None, "portfolio_metrics": None, "warnings": [],
              "days_since_last_buy": None, "factor_summary": None,
              "candidate_gate_note": "CANDIDATE GATES: price_momentum>=70 — 450 of 480 removed"}
    prompt = _run_prompt(prompt_extras=extras)
    assert "NOTE: CANDIDATE GATES: price_momentum>=70" in prompt


def test_prompt_no_gate_note_when_absent():
    prompt = _run_prompt(prompt_extras=None)
    assert "CANDIDATE GATES" not in prompt


# ─── Prompt lines that must be true of the prompt they appear in ───────────────

def _prompt_with_candidates(candidates, **config):
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    state = _make_state()
    state.config = dict(state.config, **config)
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _blocks = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=candidates, sector_map={},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=50000.0, portfolio_id="test",
        )
    return prompt


_SOLD_RECENTLY = {
    "ticker": "AAA", "current_price": 10.0, "data_completeness": 6,
    "reentry_context": {"days_since_exit": 3, "exit_reason": "STOP_LOSS",
                        "exit_scores": None, "meaningful_change": False},
}


def test_reentry_guidance_names_the_recently_sold_block_only_when_it_is_there():
    """The first reentry line points at "the RECENTLY SOLD block above". With nothing
    sold recently there is no such block, so the line must not be in the prompt."""
    without = _prompt_with_candidates([])
    assert "RECENTLY SOLD FROM THIS PORTFOLIO" not in without
    assert "RECENTLY SOLD block" not in without
    assert "guilty until proven innocent" not in without
    # The rest of the reentry guidance is unchanged.
    assert "REENTRY GUARD GUIDANCE:" in without
    assert "Do not re-buy a name sold within the last 7 days" in without
    assert "Prefer a non-recent alternative" in without

    with_block = _prompt_with_candidates([_SOLD_RECENTLY])
    assert "RECENTLY SOLD FROM THIS PORTFOLIO" in with_block
    assert "RECENTLY SOLD block above" in with_block
    assert "guilty until proven innocent" in with_block
    assert with_block.index("RECENTLY SOLD FROM THIS PORTFOLIO") < with_block.index(
        "RECENTLY SOLD block above")


def test_reentry_guidance_is_absent_with_memory_off_as_before():
    prompt = _prompt_with_candidates([_SOLD_RECENTLY], memory_enabled=False)
    assert "RECENTLY SOLD" not in prompt
    assert "REENTRY GUARD GUIDANCE" not in prompt
