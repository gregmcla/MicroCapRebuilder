"""
analysis_service — the shared analyze/execute path (P1, 2026-07-05 roadmap).

Pins the guarantees the service owns: the real analyze lock (M2: the old
mtime cooldown was a TOCTOU — burst clicks double-billed Opus), in-lock
cooldown caching, stale-watchlist self-heal, and freshness stamping into the
allocator prompt.
"""
import json
import os
import threading
import time

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _queue_buy_response(mock_anthropic, tickers=("AAPL",)):
    from unittest.mock import MagicMock
    plan = [
        {"ticker": t, "shares": 10, "price": 100.0, "stop_loss": 90.0,
         "take_profit": 120.0, "reasoning": "x"}
        for t in tickers
    ]
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text=json.dumps({"allocation_plan": plan, "sells": []}))]
    resp.stop_reason = "end_turn"
    return resp


# ── The analyze lock (M2 fix) ────────────────────────────────────────────────


def test_concurrent_analyze_burst_runs_exactly_once(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """The exact double-billing scenario: N concurrent analyze calls before any
    slot file exists. Old cooldown: all N miss the cache, N Opus calls.
    New lock: exactly 1 runs; the rest get AnalyzeInProgress."""
    import analysis_service

    mock_yfinance.prices = {}
    mock_public_com.prices = {}

    # Slow allocator response so the burst overlaps the running analyze
    def _slow(**kwargs):
        time.sleep(1.0)
        return _queue_buy_response(mock_anthropic, ())

    mock_anthropic.side_effect = _slow

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )

    results, blocked, errors = [], [], []
    barrier = threading.Barrier(3)

    def run():
        try:
            barrier.wait(timeout=5)
            results.append(analysis_service.analyze(sp.portfolio_id))
        except analysis_service.AnalyzeInProgress:
            blocked.append(1)
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert not errors, errors
    assert len(results) == 1, f"{len(results)} analyses ran — lock failed"
    assert len(blocked) == 2
    # Exactly ONE allocator (Opus) call — the money assertion
    assert len(mock_anthropic.calls) == 1, (
        f"{len(mock_anthropic.calls)} Opus calls from a 3-click burst"
    )


def test_cooldown_serves_cache_and_force_bypasses(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    import analysis_service

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = [_queue_buy_response(mock_anthropic, ()),
                                    _queue_buy_response(mock_anthropic, ())]

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )

    analysis_service.analyze(sp.portfolio_id)
    n_after_first = len(mock_anthropic.calls)
    analysis_service.analyze(sp.portfolio_id)  # within cooldown → cached
    assert len(mock_anthropic.calls) == n_after_first, "cooldown did not serve cache"
    analysis_service.analyze(sp.portfolio_id, force=True)  # bypass
    assert len(mock_anthropic.calls) == n_after_first + 1, "force did not bypass cache"


def test_stale_lock_is_stolen(seed_portfolio):
    """A crashed analyze must not brick the button."""
    import analysis_service

    sp = seed_portfolio(starting_capital=10_000.0)
    lock = analysis_service._analyze_lock_path(sp.portfolio_id, "full")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("dead-pid")
    old = time.time() - analysis_service.ANALYZE_LOCK_STALE_SECONDS - 60
    os.utime(lock, (old, old))

    claimed = analysis_service._claim_analyze_lock(sp.portfolio_id, "full")
    assert claimed.exists()
    claimed.unlink()


def test_fresh_lock_blocks(seed_portfolio):
    import analysis_service

    sp = seed_portfolio(starting_capital=10_000.0)
    lock = analysis_service._analyze_lock_path(sp.portfolio_id, "full")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("live-pid")
    try:
        with pytest.raises(analysis_service.AnalyzeInProgress):
            analysis_service._claim_analyze_lock(sp.portfolio_id, "full")
    finally:
        lock.unlink()


# ── Immutable human-approval identity ─────────────────────────────────────


def _pending_action(ticker: str, proposal_id: str, shares: int = 10) -> dict:
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": 100.0, "stop_loss": 90.0, "take_profit": 120.0,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def test_execute_selection_uses_proposal_id_not_ticker(seed_portfolio, monkeypatch):
    """Two same-ticker proposals remain separately approvable."""
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=50_000.0)
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps({
        "trace_id": "trace-selection",
        "approved": [
            _pending_action("AAPL", "proposal-1", shares=10),
            _pending_action("AAPL", "proposal-2", shares=20),
        ],
        "modified": [],
    }))
    captured = {}

    def fake_execute(result, **kwargs):
        captured["kept"] = result["approved"]
        captured["rejected"] = kwargs["user_rejected_proposals"]
        return {"executed": 1}

    monkeypatch.setattr(unified_analysis, "execute_approved_actions", fake_execute)
    analysis_service.execute_slot(
        sp.portfolio_id, selected_proposal_ids=["proposal-2"],
    )

    assert [a["original"]["proposal_id"] for a in captured["kept"]] == ["proposal-2"]
    assert [a["proposal_id"] for a in captured["rejected"]] == ["proposal-1"]


def test_unknown_proposal_id_fails_closed_and_restores_slot(
    seed_portfolio, monkeypatch,
):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=50_000.0)
    slot = analysis_service.slot_path(sp.portfolio_id)
    slot.write_text(json.dumps({
        "approved": [_pending_action("AAPL", "proposal-1")],
        "modified": [],
    }))
    called = []
    monkeypatch.setattr(
        unified_analysis, "execute_approved_actions",
        lambda *args, **kwargs: called.append(True) or {"executed": 0},
    )

    with pytest.raises(analysis_service.ExecuteConflict, match="not present"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["not-in-slot"],
        )
    assert slot.exists(), "failed selection consumed the pending analysis"
    assert called == []


# ── Manual-first: stale-watchlist self-heal + freshness stamp ────────────────


def test_stale_watchlist_triggers_refresh(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, monkeypatch,
):
    import analysis_service

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _queue_buy_response(mock_anthropic, ())

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )
    # Age the watchlist past the 2h threshold
    old = time.time() - 3 * 3600
    os.utime(sp.watchlist_path(), (old, old))

    refreshed = []
    import watchlist_manager
    monkeypatch.setattr(
        watchlist_manager, "update_watchlist",
        lambda run_discovery=True, portfolio_id=None, full_universe=False:
            refreshed.append(portfolio_id) or {},
    )

    analysis_service.analyze(sp.portfolio_id)
    assert refreshed == [sp.portfolio_id], "stale watchlist was not refreshed pre-analyze"


def test_fresh_watchlist_not_refreshed(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, monkeypatch,
):
    import analysis_service

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _queue_buy_response(mock_anthropic, ())

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],  # file written just now → fresh
    )

    refreshed = []
    import watchlist_manager
    monkeypatch.setattr(
        watchlist_manager, "update_watchlist",
        lambda **kw: refreshed.append(1) or {},
    )
    analysis_service.analyze(sp.portfolio_id)
    assert refreshed == [], "fresh watchlist was needlessly re-scanned"


def test_freshness_block_lands_in_allocator_prompt(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Claude must be told how old its inputs are (manual-first stamp)."""
    import analysis_service

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _queue_buy_response(mock_anthropic, ())

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )
    analysis_service.analyze(sp.portfolio_id)

    assert mock_anthropic.calls, "allocator never called"
    prompt = " ".join(
        str(m.get("content", "")) for m in mock_anthropic.calls[-1].get("messages", [])
    )
    assert "DATA FRESHNESS" in prompt, "freshness block missing from allocator prompt"
    assert "Watchlist:" in prompt
