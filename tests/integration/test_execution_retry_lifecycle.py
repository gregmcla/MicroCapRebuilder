"""Retry lifecycle regressions for temporarily unavailable execution prices.

All books live under the integration suite's isolated MCR_DATA_DIR. Network
price sources, journal finalization, and evaluation writers are patched.
"""

from __future__ import annotations

import json

import pandas as pd


def _position(ticker: str, shares: int = 100, price: float = 100.0) -> dict:
    return {
        "ticker": ticker,
        "shares": shares,
        "avg_cost_basis": price,
        "current_price": price,
        "market_value": shares * price,
        "unrealized_pnl": 0.0,
        "unrealized_pnl_pct": 0.0,
        "stop_loss": price * 0.9,
        "take_profit": price * 1.2,
        "entry_date": "2026-07-01",
        "day_change": 0.0,
        "day_change_pct": 0.0,
        "price_high": price,
        "sector": "Healthcare",
    }


def _seed_buy(ticker: str, shares: int = 100, price: float = 100.0) -> dict:
    return {
        "transaction_id": f"seed-{ticker.lower()}",
        "date": "2026-07-01T10:00:00",
        "ticker": ticker,
        "action": "BUY",
        "shares": shares,
        "price": price,
        "decision_price": price,
        "total_value": shares * price,
        "stop_loss": price * 0.9,
        "take_profit": price * 1.2,
        "reason": "MIGRATION",
        "regime_at_entry": "BULL",
        "composite_score": 70,
        "factor_scores": "{}",
        "signal_rank": 1,
        "trade_rationale": "{}",
        "source_proposal_id": "",
        "source_trace_id": "",
    }


def _action(action: str, ticker: str, *, shares: int = 100, price: float = 100.0) -> dict:
    return {
        "original": {
            "action_type": action,
            "ticker": ticker,
            "shares": shares,
            "price": price,
            "stop_loss": price * 0.95 if action == "BUY" else 0.0,
            "take_profit": price * 1.2 if action == "BUY" else 0.0,
            "quant_score": 75,
            "factor_scores": {},
            "regime": "BULL",
            "reason": "test retry batch",
            "proposal_id": f"p-{action.lower()}-{ticker.lower()}",
        },
        "decision": "APPROVE",
        "confidence": 0.9,
        "ai_reasoning": "test",
    }


def _seed_slot(sp, trace_id: str, actions: list[dict]) -> dict:
    import analysis_service

    slot = {
        "trace_id": trace_id,
        "approved": actions,
        "modified": [],
        "vetoed": [],
        "timestamp": "2026-08-04T19:37:09-04:00",
        "ai_mode": "claude",
        "portfolio_context": {
            "sector_map": {
                action["original"]["ticker"]: (
                    "Travel" if action["original"]["ticker"] == "BKNG" else "Healthcare"
                )
                for action in actions
            },
        },
        "pending_journal": {
            "draft": "## Thesis\nRetry only after trustworthy observed prices exist.",
            "claim_set": [
                {
                    "proposal_id": action["original"]["proposal_id"],
                    "ticker": action["original"]["ticker"],
                    "action_type": action["original"]["action_type"],
                    "shares": action["original"]["shares"],
                    "price": action["original"]["price"],
                }
                for action in actions
            ],
        },
    }
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps(slot))
    decisions_dir = sp.portfolio_dir / "decisions"
    decisions_dir.mkdir(parents=True, exist_ok=True)
    (decisions_dir / f"{trace_id}.json").write_text(json.dumps({
        "trace_id": trace_id,
        "portfolio_id": sp.portfolio_id,
        "portfolio_name": sp.portfolio_id,
        "analyze_mode": "full",
        "branch": "ai_driven",
        "started_at": "2026-08-04T19:37:09-04:00",
        "completed_at": "2026-08-04T19:37:10-04:00",
        "duration_ms": 1000,
        "final_summary": {},
        "config_snapshot": {},
        "steps": [],
        "execute_step": None,
    }))
    return slot


def _patch_terminal_observers(monkeypatch):
    import evaluation_runtime
    import unified_analysis

    calls = {"journal": [], "human": [], "execution": [], "closed": []}
    monkeypatch.setattr(
        unified_analysis,
        "finalize_cycle_journal",
        lambda analysis, portfolio_id, **kwargs: calls["journal"].append(kwargs) or True,
    )
    monkeypatch.setattr(
        evaluation_runtime,
        "record_human_decisions",
        lambda **kwargs: calls["human"].append(kwargs) or True,
    )
    monkeypatch.setattr(
        evaluation_runtime,
        "record_execution",
        lambda **kwargs: calls["execution"].append(kwargs) or True,
    )
    monkeypatch.setattr(
        evaluation_runtime,
        "record_cycle_closed",
        lambda **kwargs: calls["closed"].append(kwargs) or True,
    )
    return calls


def _after_hours(monkeypatch):
    import data_freshness
    import portfolio_state

    monkeypatch.setattr(data_freshness, "market_status", lambda *args, **kwargs: "AFTER_HOURS")
    # Held-position refresh is display state, not the execution quote source.
    monkeypatch.setattr(
        portfolio_state,
        "fetch_extended_hours_prices",
        lambda tickers, **kwargs: ({}, list(tickers), {}),
    )


def test_consensus_lag_zero_fill_remains_retryable_then_executes_once(
    seed_portfolio,
    mock_yfinance,
    mock_public_com,
    monkeypatch,
):
    """Three missing sells + MAX_POSITIONS-dependent BKNG exactly matches the incident."""
    import analysis_service
    import unified_analysis

    held = ["INCY", "NBIX", "PLD"]
    actions = [_action("SELL", ticker) for ticker in held]
    actions.append(_action("BUY", "BKNG", shares=10))
    ids = [action["original"]["proposal_id"] for action in actions]
    mock_yfinance.prices = {ticker: 100.0 for ticker in held + ["BKNG"]}
    mock_yfinance.prev_closes = dict(mock_yfinance.prices)
    mock_public_com.prices = {}
    sp = seed_portfolio(
        starting_capital=40_000.0,
        config_overrides={"max_positions": 3, "guard_decision_drift": False},
        positions=[_position(ticker) for ticker in held],
        transactions=[_seed_buy(ticker) for ticker in held],
    )
    _seed_slot(sp, "consensus-lag_20260804_193709_1e06", actions)
    analysis_service.record_decisions(
        sp.portfolio_id,
        {proposal_id: {"decision": "accept"} for proposal_id in ids},
    )
    calls = _patch_terminal_observers(monkeypatch)
    _after_hours(monkeypatch)

    fresh_first = (
        {"BKNG": 100.0},
        held,
        {"BKNG": "2026-08-04T19:36:00-04:00"},
    )
    monkeypatch.setattr(
        unified_analysis, "fetch_extended_hours_prices", lambda *args, **kwargs: fresh_first,
    )
    monkeypatch.setattr(
        unified_analysis,
        "fetch_last_observed_prices",
        lambda tickers, **kwargs: ({}, list(tickers), {}),
    )

    first = analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=ids,
        allow_closed=True,
    )

    assert first["executed"] == 0
    assert first["retryable"] is True
    assert first["terminal"] is False
    assert set(first["retryable_proposal_ids"]) == set(ids)
    assert len(pd.read_csv(sp.transactions_path())) == 3, "zero-fill attempt wrote a transaction"
    pending = analysis_service.pending_proposals(sp.portfolio_id)
    assert pending is not None
    assert pending["retry_state"]["status"] == "RETRYABLE"
    assert {pid for pid, _ in analysis_service._actionable_slot_entries(pending)} == set(ids)
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {
        proposal_id: {"decision": "accept"} for proposal_id in ids
    }
    assert calls == {"journal": [], "human": [], "execution": [], "closed": []}
    assert not (sp.portfolio_dir / "journal.md").exists()
    buy_drop = next(
        drop for drop in first["execution_summary"]["dropped"]
        if drop.get("proposal_id") == "p-buy-bkng"
    )
    assert "MAX_POSITIONS" in buy_drop["reason_codes"]
    assert buy_drop["retry_reason"] == "DEPENDENT_ON_RETRYABLE_SELLS"

    observed_at = "2026-08-04T19:20:00-04:00"
    observed = (
        {ticker: 100.0 for ticker in held + ["BKNG"]},
        [],
        {ticker: observed_at for ticker in held + ["BKNG"]},
    )
    monkeypatch.setattr(
        unified_analysis,
        "fetch_extended_hours_prices",
        lambda tickers, **kwargs: ({}, list(tickers), {}),
    )
    monkeypatch.setattr(
        unified_analysis, "fetch_last_observed_prices", lambda *args, **kwargs: observed,
    )

    second = analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=ids,
        allow_closed=True,
    )

    assert second["executed"] == 4
    assert second["retryable"] is False
    assert second["terminal"] is True
    assert analysis_service.pending_proposals(sp.portfolio_id) is None
    assert analysis_service.read_decisions(sp.portfolio_id) == {
        "trace_id": None,
        "decisions": {},
    }
    txns = pd.read_csv(sp.transactions_path())
    written = txns[txns["source_trace_id"] == "consensus-lag_20260804_193709_1e06"]
    assert len(written) == 4
    assert written["source_proposal_id"].nunique() == 4
    assert len(calls["journal"]) == 1
    assert len(calls["journal"][0]["transactions"]) == 4
    assert len(calls["human"]) == len(calls["execution"]) == len(calls["closed"]) == 1

    rationale = json.loads(written.iloc[0]["trade_rationale"])
    assert rationale["fill_price_source"] == "yfinance_last_observed_1m"
    assert rationale["fill_quote_at"] == observed_at
    assert rationale["fill_quote_session"] == "AFTER_HOURS"
    assert rationale["fill_quote_is_live"] is False
    assert isinstance(rationale["fill_quote_age_seconds"], int)
    assert second["transactions"][0]["quote_provenance"]["source"] == (
        "yfinance_last_observed_1m"
    )
    trace = json.loads(
        (sp.portfolio_dir / "decisions" / "consensus-lag_20260804_193709_1e06.json").read_text()
    )
    assert len(trace["execute_step"]["attempts"]) == 2
    assert len(trace["execute_step"]["transactions_written"]) == 4
    assert trace["execute_step"]["drops"] == []
    assert len(trace["execute_step"]["attempts"][0]["drops"]) == 4
    assert trace["execute_step"]["transactions_written"][0]["quote_provenance"][
        "quote_at"
    ] == observed_at


def test_partial_retry_retains_only_unfilled_and_cannot_duplicate_completed_fill(
    seed_portfolio,
    mock_yfinance,
    mock_public_com,
    monkeypatch,
):
    import analysis_service
    import unified_analysis

    actions = [_action("SELL", "AAA"), _action("SELL", "BBB")]
    ids = [action["original"]["proposal_id"] for action in actions]
    mock_yfinance.prices = {"AAA": 100.0, "BBB": 100.0}
    mock_yfinance.prev_closes = dict(mock_yfinance.prices)
    mock_public_com.prices = {}
    sp = seed_portfolio(
        starting_capital=30_000.0,
        positions=[_position("AAA"), _position("BBB")],
        transactions=[_seed_buy("AAA"), _seed_buy("BBB")],
    )
    original_slot = _seed_slot(sp, "trace-partial-retry", actions)
    analysis_service.record_decisions(
        sp.portfolio_id,
        {proposal_id: {"decision": "accept"} for proposal_id in ids},
    )
    calls = _patch_terminal_observers(monkeypatch)
    _after_hours(monkeypatch)

    monkeypatch.setattr(
        unified_analysis,
        "fetch_extended_hours_prices",
        lambda *args, **kwargs: (
            {"AAA": 100.0}, ["BBB"], {"AAA": "2026-08-04T19:36:00-04:00"}
        ),
    )
    monkeypatch.setattr(
        unified_analysis,
        "fetch_last_observed_prices",
        lambda tickers, **kwargs: ({}, list(tickers), {}),
    )
    first = analysis_service.execute_slot(
        sp.portfolio_id, selected_proposal_ids=ids, allow_closed=True,
    )
    assert first["executed"] == 1 and first["retryable"] is True
    pending = analysis_service.pending_proposals(sp.portfolio_id)
    assert [pid for pid, _ in analysis_service._actionable_slot_entries(pending)] == [
        "p-sell-bbb"
    ]
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {
        "p-sell-bbb": {"decision": "accept"}
    }
    assert len(calls["journal"]) == 0

    monkeypatch.setattr(
        unified_analysis,
        "fetch_extended_hours_prices",
        lambda tickers, **kwargs: ({}, list(tickers), {}),
    )
    monkeypatch.setattr(
        unified_analysis,
        "fetch_last_observed_prices",
        lambda *args, **kwargs: (
            {"BBB": 100.0}, [], {"BBB": "2026-08-04T19:20:00-04:00"}
        ),
    )
    second = analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=["p-sell-bbb"],
        allow_closed=True,
    )
    assert second["executed"] == 1 and second["completed"] == 2
    txns = pd.read_csv(sp.transactions_path())
    fills = txns[txns["source_trace_id"] == "trace-partial-retry"]
    assert fills.groupby("source_proposal_id").size().to_dict() == {
        "p-sell-aaa": 1,
        "p-sell-bbb": 1,
    }
    assert len(calls["journal"]) == 1
    assert len(calls["journal"][0]["transactions"]) == 2

    # Even a stale full payload replay cannot duplicate either completed fill.
    replay = unified_analysis.execute_approved_actions(
        original_slot, portfolio_id=sp.portfolio_id, allow_closed=True,
    )
    assert replay["executed"] == 0
    txns_after = pd.read_csv(sp.transactions_path())
    fills_after = txns_after[txns_after["source_trace_id"] == "trace-partial-retry"]
    assert len(fills_after) == 2


def test_hard_constraint_drop_is_terminal_without_missing_sell_dependency(
    seed_portfolio,
    mock_yfinance,
    mock_public_com,
    monkeypatch,
):
    import analysis_service
    import data_freshness

    action = _action("BUY", "NEW", shares=10)
    mock_yfinance.prices = {"HELD": 100.0, "NEW": 100.0}
    mock_yfinance.prev_closes = dict(mock_yfinance.prices)
    mock_public_com.prices = dict(mock_yfinance.prices)
    sp = seed_portfolio(
        starting_capital=20_000.0,
        config_overrides={"max_positions": 1, "guard_decision_drift": False},
        positions=[_position("HELD")],
        transactions=[_seed_buy("HELD")],
    )
    _seed_slot(sp, "trace-hard-constraint", [action])
    monkeypatch.setattr(data_freshness, "market_status", lambda *args, **kwargs: "OPEN")

    result = analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=["p-buy-new"],
    )

    assert result["executed"] == 0
    assert result["retryable"] is False
    assert result["terminal"] is True
    assert analysis_service.pending_proposals(sp.portfolio_id) is None
    drop = result["execution_summary"]["dropped"][0]
    assert "MAX_POSITIONS" in drop["reason_codes"]
    assert drop["retryable"] is False
