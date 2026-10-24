"""The desk Memory switch: off means Analyze and Execute use and write no memory.

Greg, 2026-10-23: "if i switch that switch to off and then hit analyze i want
it to actually not use the journal or memory." MAX had written itself a rule
into its journal ("a timestamped company-specific catalyst less than 48 hours
old ... required before any entry proposal") that no prompt could satisfy, and
held cash on every run that read it.

The dashboard switch sets both `memory_enabled` and `journal_enabled`. Each test
runs the same seeded desk with the switch on and off: the "on" run proves every
memory source really reaches the prompt (so the "off" assertions are not
vacuous); the "off" run proves none of them is even read, and nothing new is
written.
"""
from datetime import datetime, timedelta

import pytest

from test_analyze_pipeline import _bars, _wl_entry
from fixtures.mock_responses import ai_allocator_buy_basket

SENTINEL = "SENTINEL-JOURNAL-RULE-require-a-48h-catalyst"
READERS = [
    ("portfolio_journal", "read_journal"),
    ("reflection", "read_observations"),
    ("reflection", "read_shared_observations"),
    ("recent_trades", "get_recent_trade_details"),
    ("veto_feedback", "veto_block_for"),
    ("factor_efficacy", "load_efficacy"),
    ("dna_change", "strategy_change_block"),
]


def _iso(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")


def _round_trip(ticker: str) -> list[dict]:
    """A buy 10 days ago and a stop-out 3 days ago: recent-trade history,
    re-entry context for the candidate, and an idle-cash note all derive
    from these rows."""
    base = {"ticker": ticker, "shares": 100, "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
            "trade_rationale": "{}", "stop_loss": 81.0, "take_profit": 110.0}
    return [
        {**base, "transaction_id": "seed-buy", "date": _iso(10), "action": "BUY",
         "price": 90.0, "total_value": 9_000.0, "reason": "SIGNAL"},
        {**base, "transaction_id": "seed-sell", "date": _iso(3), "action": "SELL",
         "price": 84.0, "total_value": 8_400.0, "reason": "STOP_LOSS"},
    ]


def _seed_desk(seed_portfolio, mock_bars, mock_yfinance, mock_public_com,
               mock_anthropic, *, memory_on: bool):
    for t in ("AAPL", "MSFT"):
        bars = _bars([90.0 + i * 0.3 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL", "MSFT"], shares_each=10, price_each=100.0,
    )
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True, "full_watchlist_prompt": False,
            "enhanced_trading": {"enable_layers": False},
            "memory_enabled": memory_on, "journal_enabled": memory_on,
        },
        positions=[], transactions=_round_trip("AAPL"),
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )
    # The closed round trip's post-mortem: recent-trade history and post-trade
    # reflection both read closed trades from here.
    import pandas as pd
    pd.DataFrame([{
        "transaction_id": "seed-sell", "buy_transaction_id": "seed-buy", "ticker": "AAPL",
        "close_date": _iso(3), "entry_price": 90.0, "exit_price": 84.0, "pnl": -600.0,
        "pnl_pct": -6.67, "exit_reason": "STOP_LOSS", "holding_days": 7,
        "regime_at_entry": "BULL", "regime_at_exit": "BULL", "composite_score_at_entry": 70.0,
        "signal_rank_at_entry": 1, "summary": "stopped out", "what_worked": "[]",
        "what_failed": "[]", "pattern_tags": "[]", "recommendation": "",
    }]).to_csv(sp.portfolio_dir / "post_mortems.csv", index=False)
    from portfolio_journal import _journal_path
    journal = _journal_path(sp.portfolio_id)
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(f"# Journal\n\n- **New-entry discipline:** {SENTINEL}\n")
    return sp, journal


def _instrument_readers(monkeypatch) -> dict:
    import importlib
    calls = {f"{m}.{f}": 0 for m, f in READERS}
    for module_name, fn in READERS:
        module = importlib.import_module(module_name)
        original = getattr(module, fn)

        def recorder(*a, _key=f"{module_name}.{fn}", _orig=original, **k):
            calls[_key] += 1
            return _orig(*a, **k)

        monkeypatch.setattr(module, fn, recorder)
    return calls


def _prompt(mock_anthropic) -> str:
    texts = [
        str(m.get("content"))
        for call in mock_anthropic.calls for m in (call.get("messages") or [])
    ]
    assert texts, "the PM was never called"
    return "\n".join(texts)


@pytest.mark.parametrize("memory_on", [True, False])
def test_analyze_reads_memory_only_when_the_switch_is_on(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, monkeypatch, memory_on,
):
    sp, _ = _seed_desk(seed_portfolio, mock_bars, mock_yfinance, mock_public_com,
                       mock_anthropic, memory_on=memory_on)
    calls = _instrument_readers(monkeypatch)
    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    prompt = _prompt(mock_anthropic)

    if memory_on:
        # Non-vacuous control: each memory source is really in play.
        assert SENTINEL in prompt and "PORTFOLIO JOURNAL" in prompt
        assert "Reentry Context" in prompt
        assert calls["portfolio_journal.read_journal"] >= 1
        assert calls["reflection.read_observations"] >= 1
        assert calls["recent_trades.get_recent_trade_details"] >= 1
        assert calls["veto_feedback.veto_block_for"] >= 1
    else:
        assert SENTINEL not in prompt and "PORTFOLIO JOURNAL" not in prompt
        assert "Reentry Context" not in prompt, "past exits are memory"
        assert "(idle " not in prompt
        assert not any(calls.values()), {k: v for k, v in calls.items() if v}


@pytest.mark.parametrize("memory_on", [True, False])
def test_execute_writes_memory_only_when_the_switch_is_on(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, mock_bars, monkeypatch, memory_on,
):
    sp, journal = _seed_desk(seed_portfolio, mock_bars, mock_yfinance, mock_public_com,
                             mock_anthropic, memory_on=memory_on)
    reflections = []
    import reflection
    monkeypatch.setattr(reflection, "run_reflection",
                        lambda *a, **k: reflections.append(a))
    journal_before = journal.read_text()

    from unified_analysis import run_unified_analysis, execute_approved_actions
    analysis = run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert result["executed"] >= 1, "the comparison needs a real fill"

    if memory_on:
        assert reflections, "control: a fill triggers post-trade reflection"
    else:
        assert not reflections, "no new lessons with memory off"
        assert journal.read_text() == journal_before, "journal untouched with memory off"
        pending = journal.parent / "journal_pending"
        assert not pending.exists() or not any(pending.iterdir())
