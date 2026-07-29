from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pandas as pd

import evaluation_runtime as runtime
from evaluation_ledger import (
    Cohort,
    EventDraft,
    EventType,
    ledger_path,
    read_events,
    verify_ledger,
)


NOW = "2026-07-29T14:30:00+00:00"


def _trace(trace_id="trace-live-1"):
    return SimpleNamespace(
        trace_id=trace_id, started_at=NOW, branch="ai_driven"
    )


def _state():
    positions = pd.DataFrame([
        {"ticker": "HLD", "shares": 10, "market_value": 1_000.0},
    ])
    return SimpleNamespace(
        portfolio_id="desk",
        positions=positions,
        cash=500.0,
        total_equity=1_500.0,
        config={"benchmark_symbol": "SPY"},
        regime_analysis=None,
    )


def test_live_stage_chain_is_complete_and_retry_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    state = _state()
    trace = _trace()

    assert runtime.record_cycle_open(state, trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id="desk",
        trace_id=trace.trace_id,
        occurred_at=NOW,
        input_tickers=["AAA", "MISSING"],
        scored_candidates=[
            {"ticker": "AAA", "composite_score": 70, "current_price": 10},
        ],
        gate_outcomes=[{"ticker": "AAA", "passed": True, "reason_codes": []}],
        survivors=[{"ticker": "AAA", "composite_score": 70}],
    )
    assert runtime.record_menu(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        candidates=[{"ticker": "AAA", "current_price": 10}],
    )
    allocation = {
        "allocation_plan": [
            {"_proposal_id": "p-buy", "ticker": "AAA", "shares": 5, "price": 10},
        ],
        "sells": [
            {"_proposal_id": "p-sell", "ticker": "HLD", "shares": 2, "price": 100},
        ],
    }
    assert runtime.record_model_proposals(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        allocation_data=allocation,
    )
    accepted = [
        SimpleNamespace(
            original=SimpleNamespace(proposal_id="p-buy", shares=5),
            modified_shares=None,
        )
    ]
    assert runtime.record_validator_decisions(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        allocation_data=allocation, accepted_actions=accepted,
    )
    assert runtime.record_human_decisions(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        proposals=[
            {"proposal_id": "p-buy", "ticker": "AAA", "action_type": "BUY"},
        ],
        selected_proposal_ids=None,
        source="test",
    )
    post = _state()
    assert runtime.record_execution(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        approved_proposals=[
            {"proposal_id": "p-buy", "ticker": "AAA", "action_type": "BUY",
             "shares": 5, "price": 10},
        ],
        drops=[],
        transactions=[
            {"transaction_id": "tx-1", "source_proposal_id": "p-buy",
             "ticker": "AAA", "action": "BUY", "shares": 5, "price": 10,
             "decision_price": 10, "date": NOW},
        ],
        post_state=post,
    )
    assert runtime.record_cycle_closed(
        portfolio_id="desk", trace_id=trace.trace_id,
        occurred_at=NOW, disposition="FILLED",
    )

    path = ledger_path("desk")
    before = read_events(path)
    # A blocked/retried caller can have a different wall-clock timestamp. The
    # stable fact is reused rather than conflicting or duplicating.
    assert runtime.record_human_decisions(
        portfolio_id="desk", trace_id=trace.trace_id,
        occurred_at="2026-07-29T15:00:00+00:00",
        proposals=[
            {"proposal_id": "p-buy", "ticker": "AAA", "action_type": "BUY"},
        ],
        selected_proposal_ids=None,
        source="test",
    )
    assert read_events(path) == before

    event_types = [event.event_type for event in before]
    for required in (
        EventType.CYCLE_OPENED.value,
        EventType.BOARD_CAPTURED.value,
        EventType.GATES_EVALUATED.value,
        EventType.MENU_PRESENTED.value,
        EventType.MODEL_PROPOSAL.value,
        EventType.VALIDATOR_DECISION.value,
        EventType.HUMAN_DECISION.value,
        EventType.EXECUTION_DECISION.value,
        EventType.FILL_RECORDED.value,
        EventType.CYCLE_CLOSED.value,
    ):
        assert required in event_types

    board = next(event for event in before if event.event_type == EventType.BOARD_CAPTURED.value)
    assert board.payload["complete"] is True
    assert board.payload["expected_count"] == 2
    assert {row["score_status"] for row in board.payload["candidates"]} == {
        "SCORED", "SCORING_MISSING",
    }
    gates = next(event for event in before if event.event_type == EventType.GATES_EVALUATED.value)
    assert len(gates.payload["outcomes"]) == 2
    assert any(
        outcome["reason_codes"] == ["SCORING_MISSING"]
        for outcome in gates.payload["outcomes"]
    )


def test_human_decision_all_none_and_subset_semantics(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    proposals = [
        {"proposal_id": "p1", "ticker": "AAA", "action_type": "BUY"},
        {"proposal_id": "p2", "ticker": "BBB", "action_type": "BUY"},
    ]
    expected = {
        "trace-all": (None, {"p1": "APPROVE", "p2": "APPROVE"}),
        "trace-none": ([], {"p1": "REJECT", "p2": "REJECT"}),
        "trace-subset": (["p2"], {"p1": "REJECT", "p2": "APPROVE"}),
    }
    for trace_id, (selected, decisions) in expected.items():
        trace = _trace(trace_id)
        state = _state()
        assert runtime.record_cycle_open(state, trace, "full")
        assert runtime.record_board_and_gates(
            portfolio_id="desk", trace_id=trace_id, occurred_at=NOW,
            input_tickers=["AAA", "BBB"],
            scored_candidates=[
                {"ticker": "AAA", "composite_score": 70, "current_price": 10},
                {"ticker": "BBB", "composite_score": 69, "current_price": 20},
            ],
            gate_outcomes=[
                {"ticker": "AAA", "passed": True, "reason_codes": []},
                {"ticker": "BBB", "passed": True, "reason_codes": []},
            ],
            survivors=[{"ticker": "AAA"}, {"ticker": "BBB"}],
        )
        assert runtime.record_menu(
            portfolio_id="desk", trace_id=trace_id, occurred_at=NOW,
            candidates=[{"ticker": "AAA"}, {"ticker": "BBB"}],
        )
        allocation = {
            "allocation_plan": [
                {"_proposal_id": "p1", "ticker": "AAA", "shares": 1, "price": 10},
                {"_proposal_id": "p2", "ticker": "BBB", "shares": 1, "price": 20},
            ],
            "sells": [],
        }
        assert runtime.record_model_proposals(
            portfolio_id="desk", trace_id=trace_id, occurred_at=NOW,
            allocation_data=allocation,
        )
        accepted = [
            SimpleNamespace(
                original=SimpleNamespace(proposal_id=pid, shares=1),
                modified_shares=None,
            )
            for pid in ("p1", "p2")
        ]
        assert runtime.record_validator_decisions(
            portfolio_id="desk", trace_id=trace_id, occurred_at=NOW,
            allocation_data=allocation, accepted_actions=accepted,
        )
        assert runtime.record_human_decisions(
            portfolio_id="desk", trace_id=trace_id, occurred_at=NOW,
            proposals=proposals, selected_proposal_ids=selected, source="test",
        )
        events = [
            event for event in read_events(ledger_path("desk"), trace_id=trace_id)
            if event.event_type == EventType.HUMAN_DECISION.value
        ]
        assert {event.proposal_id: event.payload["decision"] for event in events} == decisions
        cohort = next(
            event for event in read_events(ledger_path("desk"), trace_id=trace_id)
            if event.event_type == EventType.COHORT_SNAPSHOT.value
            and event.payload["cohort"] == Cohort.HUMAN_APPROVED.value
        )
        assert {member["proposal_id"] for member in cohort.payload["members"]} == {
            pid for pid, decision in decisions.items() if decision == "APPROVE"
        }


def test_malformed_and_missing_ticker_proposals_keep_identity_through_rejection(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    trace = _trace("trace-malformed")
    assert runtime.record_cycle_open(_state(), trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        input_tickers=["AAA"],
        scored_candidates=[{"ticker": "AAA", "composite_score": 70}],
        gate_outcomes=[{"ticker": "AAA", "passed": True, "reason_codes": []}],
        survivors=[{"ticker": "AAA"}],
    )
    assert runtime.record_menu(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        candidates=[{"ticker": "AAA"}],
    )
    allocation = {
        "allocation_plan": [
            {
                "_proposal_id": "p-malformed", "ticker": "OFFMENU",
                "shares": "ten", "price": None,
            },
            {
                "_proposal_id": "p-missing-ticker", "shares": 2, "price": 10,
            },
        ],
        "sells": [],
    }
    assert runtime.record_model_proposals(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        allocation_data=allocation,
    )
    assert runtime.record_validator_decisions(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        allocation_data=allocation, accepted_actions=[],
    )
    assert runtime.record_cycle_closed(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        disposition="VALIDATION_REJECTED", decision_origin="ai_model",
    )

    events = read_events(ledger_path("desk"), trace_id=trace.trace_id)
    proposals = {
        event.proposal_id: event for event in events
        if event.event_type == EventType.MODEL_PROPOSAL.value
    }
    validations = {
        event.proposal_id: event for event in events
        if event.event_type == EventType.VALIDATOR_DECISION.value
    }
    assert set(proposals) == {"p-malformed", "p-missing-ticker"}
    assert set(validations) == set(proposals)
    assert all(event.payload["parse_status"] == "MALFORMED"
               for event in proposals.values())
    assert all(event.payload["proposal_origin"] == "ai_model"
               for event in proposals.values())
    assert proposals["p-missing-ticker"].payload["ticker"] == ""
    assert all(event.payload["decision"] == "REJECT"
               for event in validations.values())
    model_cohort = next(
        event for event in events
        if event.event_type == EventType.COHORT_SNAPSHOT.value
        and event.payload["cohort"] == Cohort.MODEL_PROPOSED.value
    )
    assert {member["proposal_id"] for member in model_cohort.payload["members"]} == {
        "p-malformed"
    }


def test_mechanical_fallback_retry_is_idempotent_and_not_model_authored(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    trace = _trace("trace-fallback")
    assert runtime.record_cycle_open(_state(), trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        input_tickers=[], scored_candidates=[], gate_outcomes=[], survivors=[],
    )
    fallback = SimpleNamespace(
        proposal_id="risk-sell", ticker="HLD", action_type="SELL",
        shares=10, price=100.0,
    )
    assert runtime.record_mechanical_fallback(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        allocation_data={}, layer1_actions=[fallback], menu_was_presented=False,
    )
    before = read_events(ledger_path("desk"), trace_id=trace.trace_id)
    # A retry can happen later. Stable identities reuse the original facts
    # rather than duplicating them or changing their authorship.
    assert runtime.record_mechanical_fallback(
        portfolio_id="desk", trace_id=trace.trace_id,
        occurred_at="2026-07-29T15:00:00+00:00",
        allocation_data={}, layer1_actions=[fallback], menu_was_presented=False,
    )
    assert read_events(ledger_path("desk"), trace_id=trace.trace_id) == before

    assert runtime.record_human_decisions(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        proposals=[{
            "proposal_id": "risk-sell", "ticker": "HLD",
            "action_type": "SELL",
        }],
        selected_proposal_ids=[], source="test",
    )
    assert runtime.record_cycle_closed(
        portfolio_id="desk", trace_id=trace.trace_id, occurred_at=NOW,
        disposition="OPERATOR_REJECTED", decision_origin="system_fallback",
    )
    verification = verify_ledger(ledger_path("desk"))
    assert verification.ok, verification.errors

    events = read_events(ledger_path("desk"), trace_id=trace.trace_id)
    proposal = next(
        event for event in events
        if event.event_type == EventType.MODEL_PROPOSAL.value
    )
    assert proposal.source == "mechanical_risk_fallback"
    assert proposal.payload["proposal_origin"] == "mechanical_risk_fallback"
    model_cohort = next(
        event for event in events
        if event.event_type == EventType.COHORT_SNAPSHOT.value
        and event.payload["cohort"] == Cohort.MODEL_PROPOSED.value
    )
    assert model_cohort.payload["members"] == []


def test_telemetry_failure_is_loud_and_fail_soft(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(runtime, "append_event", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk full")))
    caplog.set_level("ERROR")
    ok = runtime.record_event(EventDraft(
        portfolio_id="desk", trace_id="trace", event_type=EventType.CYCLE_CLOSED,
        occurred_at=NOW, event_id="stable", payload={"disposition": "done"},
    ))
    assert ok is False
    assert "EVALUATION TELEMETRY FAILURE" in caplog.text


def test_post_ingest_grader_uses_only_local_store_and_retains_attempt(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    import market_store

    trace_id = "trace-grade"
    trace = SimpleNamespace(
        trace_id=trace_id,
        started_at="2026-07-24T14:00:00+00:00",
        branch="ai_driven",
    )
    state = SimpleNamespace(
        portfolio_id="desk", positions=pd.DataFrame(), cash=0.0,
        total_equity=0.0, config={"benchmark_symbol": "SPY"},
        regime_analysis=None,
    )
    assert runtime.record_cycle_open(state, trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        input_tickers=["AAA"],
        scored_candidates=[{"ticker": "AAA", "composite_score": 70}],
        gate_outcomes=[{
            "ticker": "AAA", "passed": False,
            "reason_codes": ["COMPOSITE_BELOW_MIN"],
        }],
        survivors=[],
    )
    bars = pd.DataFrame([
        {"ticker": symbol, "date": day, "open": open_, "high": close,
         "low": open_, "close": close, "adj_close": close, "volume": 100,
         "dividend": 0, "split_factor": 1, "source": "fixture",
         "ingested_at": pd.Timestamp("2026-07-29")}
        for symbol, day, open_, close in (
            ("AAA", "2026-07-27", 10, 11),
            ("SPY", "2026-07-27", 100, 101),
        )
    ])
    market_store.write_bars(bars)
    real_append_events = runtime.append_events
    batches = []

    def append_batch(drafts, *, path):
        materialized = list(drafts)
        batches.append(materialized)
        return real_append_events(materialized, path=path)

    monkeypatch.setattr(runtime, "append_events", append_batch)
    summary = runtime.grade_after_ingest(horizons=(1,))
    assert summary["errors"] == 0
    assert summary["outcome_attempts"] == 1
    assert summary["outcomes"] == 1
    assert [len(batch) for batch in batches] == [1]
    outcomes = [
        event for event in read_events(ledger_path("desk"), trace_id=trace_id)
        if event.event_type == EventType.COUNTERFACTUAL_OUTCOME.value
    ]
    assert len(outcomes) == 1
    assert outcomes[0].payload["status"] == "GRADED"
    assert outcomes[0].payload["attempt_session"] == "2026-07-27"

    # Terminal outcomes are immutable. A later ingest pass neither appends a
    # duplicate nor re-opens the already graded case/horizon.
    retry = runtime.grade_after_ingest(horizons=(1,))
    assert retry["errors"] == 0
    assert retry["outcome_attempts"] == 0
    assert retry["outcomes"] == 0
    assert [len(batch) for batch in batches] == [1]
    retried_outcomes = [
        event for event in read_events(ledger_path("desk"), trace_id=trace_id)
        if event.event_type == EventType.COUNTERFACTUAL_OUTCOME.value
    ]
    assert len(retried_outcomes) == 1


def test_post_ingest_grader_directions_and_snapshot_boundaries(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    import market_store

    trace_id = "trace-filled-directions"
    trace = SimpleNamespace(
        trace_id=trace_id,
        started_at="2026-07-24T14:00:00+00:00",
        branch="ai_driven",
    )
    state = _state()
    assert runtime.record_cycle_open(state, trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        input_tickers=["AAA"],
        scored_candidates=[{"ticker": "AAA", "composite_score": 70}],
        gate_outcomes=[{"ticker": "AAA", "passed": True, "reason_codes": []}],
        survivors=[{"ticker": "AAA"}],
    )
    assert runtime.record_menu(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        candidates=[{"ticker": "AAA"}],
    )
    allocation = {
        "allocation_plan": [{
            "_proposal_id": "p-buy", "ticker": "AAA", "shares": 5, "price": 10,
        }],
        "sells": [{
            "_proposal_id": "p-sell", "ticker": "HLD", "shares": 10, "price": 100,
        }],
    }
    assert runtime.record_model_proposals(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00", allocation_data=allocation,
    )
    accepted = [
        SimpleNamespace(
            original=SimpleNamespace(proposal_id=proposal_id, shares=shares),
            modified_shares=None,
        )
        for proposal_id, shares in (("p-buy", 5), ("p-sell", 10))
    ]
    assert runtime.record_validator_decisions(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        allocation_data=allocation, accepted_actions=accepted,
    )
    proposals = [
        {"proposal_id": "p-buy", "ticker": "AAA", "action_type": "BUY"},
        {"proposal_id": "p-sell", "ticker": "HLD", "action_type": "SELL"},
    ]
    assert runtime.record_human_decisions(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        proposals=proposals, selected_proposal_ids=None, source="test",
    )
    post_state = SimpleNamespace(
        positions=pd.DataFrame([
            {"ticker": "AAA", "shares": 5, "market_value": 50.0},
            {"ticker": "POST", "shares": 1, "market_value": 20.0},
        ]),
        cash=1_430.0,
        total_equity=1_500.0,
    )
    assert runtime.record_execution(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00",
        approved_proposals=proposals,
        drops=[],
        transactions=[
            {"transaction_id": "tx-buy", "source_proposal_id": "p-buy",
             "ticker": "AAA", "action": "BUY", "shares": 5, "price": 10,
             "decision_price": 10, "date": "2026-07-24T14:00:00+00:00"},
            {"transaction_id": "tx-sell", "source_proposal_id": "p-sell",
             "ticker": "HLD", "action": "SELL", "shares": 10, "price": 100,
             "decision_price": 100, "date": "2026-07-24T14:00:00+00:00"},
        ],
        post_state=post_state,
    )
    assert runtime.record_cycle_closed(
        portfolio_id="desk", trace_id=trace_id,
        occurred_at="2026-07-24T14:00:00+00:00", disposition="FILLED",
    )

    bars = pd.DataFrame([
        {"ticker": symbol, "date": "2026-07-27", "open": open_, "high": close,
         "low": open_, "close": close, "adj_close": close, "volume": 100,
         "dividend": 0, "split_factor": 1, "source": "fixture",
         "ingested_at": pd.Timestamp("2026-07-29")}
        for symbol, open_, close in (
            ("AAA", 10, 11), ("HLD", 100, 90), ("POST", 20, 21),
            ("SPY", 100, 101),
        )
    ])
    market_store.write_bars(bars)
    summary = runtime.grade_after_ingest(horizons=(1,))
    assert summary["errors"] == 0

    outcomes = [
        event for event in read_events(ledger_path("desk"), trace_id=trace_id)
        if event.event_type == EventType.COUNTERFACTUAL_OUTCOME.value
    ]
    filled = {
        event.payload["symbol"]: event.payload
        for event in outcomes if event.payload["cohort"] == Cohort.FILLED.value
    }
    assert filled["AAA"]["action_type"] == "BUY"
    assert filled["AAA"]["direction"] == 1
    assert filled["HLD"]["action_type"] == "SELL"
    assert filled["HLD"]["direction"] == -1
    assert not any(
        event.payload["cohort"] in {Cohort.CASH.value, Cohort.BENCHMARK.value}
        for event in outcomes
    )
    holdings = [
        event for event in outcomes
        if event.payload["cohort"] == Cohort.HOLDINGS.value
    ]
    assert {event.payload["symbol"] for event in holdings} == {"HLD"}
    assert "POST" not in {event.payload["symbol"] for event in outcomes}
