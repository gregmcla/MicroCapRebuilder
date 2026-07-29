from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone

import pytest

from promotion_evidence import (
    EvidenceStatus,
    FrozenHypothesis,
    LedgerBoundPromotionEvidence,
    PromotionObservation,
    assess_promotion,
    build_ledger_bound_promotion_evidence,
    freeze_hypothesis_from_ledger,
    moving_block_bootstrap_interval,
    validate_ledger_bound_promotion,
)
from evaluation_ledger import Cohort, EventDraft, EventType, LedgerError, append_event, append_events, cohort_snapshot


FREEZE = "2026-07-01T00:00:00+00:00"


def _hypothesis(**overrides):
    base = FrozenHypothesis(
        hypothesis_id="factor-quality-1",
        frozen_at=FREEZE,
        metric="alpha_pct",
        minimum_effect=0.0,
        discovery_observation_ids=("old-observation",),
        discovery_trace_ids=("old-trace",),
        discovery_proposal_ids=("old-proposal",),
    )
    return replace(base, **overrides)


def _observations(count=24, value=1.0, missing=0):
    rows = []
    for index in range(count):
        week = index // 2
        rows.append(
            PromotionObservation(
                observation_id=f"future-{index}",
                trace_id=f"trace-{index}",
                proposal_id=f"proposal-{index}",
                decision_at=f"2026-07-{2 + index // 2:02d}T14:00:00+00:00",
                outcome_at=f"2026-08-{2 + index // 2:02d}T20:00:00+00:00",
                block_id=f"2026-W{27 + week:02d}",
                value=(None if index >= count - missing else value),
                missing_reason=("bars missing" if index >= count - missing else None),
            )
        )
    return rows


@pytest.mark.parametrize(
    "field,replacement,reason",
    [
        ("observation_id", "old-observation", "used for discovery"),
        ("trace_id", "old-trace", "used for discovery"),
        ("proposal_id", "old-proposal", "used for discovery"),
        ("decision_at", "2026-06-30T14:00:00+00:00", "before the hypothesis freeze"),
    ],
)
def test_discovery_samples_can_never_validate_their_own_hypothesis(field, replacement, reason):
    rows = _observations()
    rows[0] = replace(rows[0], **{field: replacement})
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INVALID.value
    assert not result.independent_future_sample
    assert not result.evidence_sufficient
    assert any(reason in item for item in result.reasons)


def test_duplicate_validation_identity_fails_closed():
    rows = _observations()
    rows[1] = replace(rows[1], observation_id=rows[0].observation_id)
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INVALID.value
    assert any("duplicate observation_id" in item for item in result.reasons)


def test_missing_outcomes_are_retained_and_coverage_below_95_blocks_evidence():
    rows = _observations(count=20, missing=2)  # 90%
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INSUFFICIENT_COVERAGE.value
    assert result.coverage == 0.9
    assert result.graded_observations == 18
    assert len(result.missing_observation_ids) == 2
    assert result.interval is None


def test_small_future_sample_does_not_promote_even_when_every_return_is_positive():
    rows = _observations(count=10, value=5.0)
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INSUFFICIENT_FUTURE_SAMPLE.value
    assert not result.evidence_sufficient
    assert result.auto_promote is False


def test_many_tickers_in_few_cycles_do_not_fake_independent_sample_size():
    rows = _observations(count=24, value=5.0)
    rows = [replace(row, block_id=f"only-{index % 2}") for index, row in enumerate(rows)]
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INSUFFICIENT_FUTURE_SAMPLE.value
    assert result.independent_blocks == 2


def test_clear_positive_independent_future_evidence_is_only_eligible_for_human_review():
    result = assess_promotion(_hypothesis(), _observations(value=2.0), resamples=500)
    assert result.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value
    assert result.independent_future_sample
    assert result.evidence_sufficient
    assert result.interval.lower == pytest.approx(2.0)
    assert result.auto_promote is False


def test_confidence_interval_crossing_minimum_effect_does_not_establish_effect():
    rows = _observations(value=1.0)
    rows = [replace(row, value=(-2.0 if index % 3 == 0 else 1.0)) for index, row in enumerate(rows)]
    result = assess_promotion(_hypothesis(), rows, resamples=800)
    assert result.status == EvidenceStatus.EFFECT_NOT_ESTABLISHED.value
    assert result.interval is not None
    assert result.interval.lower <= 0
    assert not result.evidence_sufficient


def test_block_bootstrap_is_deterministic_for_a_seed_and_preserves_time_blocks():
    first = moving_block_bootstrap_interval(
        [1, 2, 3, 4, 5, 6, 7, 8], resamples=500, block_length=3, seed=9
    )
    second = moving_block_bootstrap_interval(
        [1, 2, 3, 4, 5, 6, 7, 8], resamples=500, block_length=3, seed=9
    )
    assert first == second
    assert first.block_length == 3
    assert first.independent_blocks == 8
    assert first.lower < first.estimate < first.upper


def test_non_future_outcome_timestamp_is_invalid():
    rows = _observations()
    rows[0] = replace(rows[0], outcome_at=rows[0].decision_at)
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INVALID.value
    assert any("non-future outcome" in reason for reason in result.reasons)


def test_numeric_result_without_outcome_timestamp_is_not_future_evidence():
    rows = _observations()
    rows[0] = replace(rows[0], outcome_at=None)
    result = assess_promotion(_hypothesis(), rows, resamples=300)
    assert result.status == EvidenceStatus.INVALID.value
    assert any("without an outcome timestamp" in reason for reason in result.reasons)


def test_exactly_95_percent_coverage_can_advance_if_sample_and_blocks_are_sufficient():
    rows = _observations(count=20, value=2.0, missing=1)
    result = assess_promotion(
        _hypothesis(),
        rows,
        minimum_observations=19,
        minimum_independent_blocks=8,
        resamples=300,
    )
    assert result.coverage == 0.95
    assert result.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value


def _ledger_cohort(trace_id, decision_date, cohort, members, stage="decision"):
    draft = cohort_snapshot(
        portfolio_id="desk",
        trace_id=trace_id,
        cohort=cohort,
        decision_session_date=decision_date,
        members=members,
        occurred_at=f"{decision_date}T14:00:00+00:00",
        source="test",
        event_id=f"{trace_id}:cohort:{cohort.value}:{stage}",
    )
    return EventDraft(
        **{
            **draft.__dict__,
            "payload": {**draft.payload, "snapshot_stage": stage},
        }
    )


def _append_closed_observation(path, index, decision_date, *, value=2.0):
    trace_id = f"trace-ledger-{index}"
    occurred_at = f"{decision_date}T14:00:00+00:00"
    candidate_id = f"{trace_id}:candidate:ABC"
    member = {"member_id": candidate_id, "symbol": "ABC", "weight": 1.0}
    drafts = [
        EventDraft("desk", trace_id, EventType.CYCLE_OPENED, {"decision_session_date": decision_date, "analyze_mode": "test"}, occurred_at=occurred_at, source="test", event_id=f"{trace_id}:open"),
        _ledger_cohort(trace_id, decision_date, Cohort.HOLDINGS, []),
        _ledger_cohort(trace_id, decision_date, Cohort.CASH, [{"member_id": f"{trace_id}:cash", "symbol": "CASH", "weight": 1.0}]),
        _ledger_cohort(trace_id, decision_date, Cohort.BENCHMARK, [{"member_id": f"{trace_id}:spy", "symbol": "SPY", "weight": 1.0}]),
        EventDraft("desk", trace_id, EventType.BOARD_CAPTURED, {"expected_count": 1, "complete": True, "candidates": [{"candidate_id": candidate_id, "ticker": "ABC"}]}, occurred_at=occurred_at, source="test", event_id=f"{trace_id}:board"),
        EventDraft("desk", trace_id, EventType.GATES_EVALUATED, {"input_count": 1, "survivor_count": 1, "outcomes": [{"candidate_id": candidate_id, "passed": True, "reason_codes": []}]}, occurred_at=occurred_at, source="test", event_id=f"{trace_id}:gates"),
        _ledger_cohort(trace_id, decision_date, Cohort.FULL_BOARD, [member]),
        _ledger_cohort(trace_id, decision_date, Cohort.GATE_SURVIVORS, [member]),
        EventDraft("desk", trace_id, EventType.MENU_PRESENTED, {"members": [member]}, occurred_at=occurred_at, source="test", event_id=f"{trace_id}:menu"),
        _ledger_cohort(trace_id, decision_date, Cohort.PRESENTED_MENU, [member]),
        _ledger_cohort(trace_id, decision_date, Cohort.MODEL_PROPOSED, []),
        _ledger_cohort(trace_id, decision_date, Cohort.VALIDATOR_ACCEPTED, []),
        EventDraft("desk", trace_id, EventType.CYCLE_CLOSED, {"disposition": "INTENTIONAL_HOLD", "decision_origin": "ai_model"}, occurred_at=occurred_at, source="test", event_id=f"{trace_id}:closed"),
    ]
    append_events(drafts, path)
    logical_id = f"logical-{index}"
    outcome = append_event(
        EventDraft(
            portfolio_id="desk",
            trace_id=trace_id,
            event_type=EventType.COUNTERFACTUAL_OUTCOME,
            occurred_at=(datetime.fromisoformat(decision_date) + timedelta(days=3)).replace(tzinfo=timezone.utc).isoformat(),
            source="test",
            event_id=f"{trace_id}:outcome",
            payload={
                "outcome_id": logical_id,
                "case_id": logical_id,
                "member_id": candidate_id,
                "symbol": "ABC",
                "cohort": Cohort.FULL_BOARD.value,
                "decision_session_date": decision_date,
                "horizon_sessions": 1,
                "weight": 1.0,
                "action_type": "BUY",
                "direction": 1,
                "status": "GRADED",
                "return_pct": value + 0.5,
                "benchmark_return_pct": 0.5,
                "alpha_pct": value,
                "missing_reason": None,
            },
        ),
        path,
    )
    return outcome


def _bound_fixture(path):
    discovery = _append_closed_observation(path, 0, "2026-06-01", value=1.0)
    freeze = freeze_hypothesis_from_ledger(
        path,
        hypothesis_id="ledger-hypothesis",
        discovery_event_ids=[discovery.event_id],
        metric="alpha_pct",
        minimum_effect=0.0,
        occurred_at="2026-07-01T00:00:00+00:00",
    )
    append_event(freeze, path)
    start = date(2026, 7, 6)
    for index in range(1, 9):
        _append_closed_observation(
            path,
            index,
            (start + timedelta(days=7 * (index - 1))).isoformat(),
            value=2.0,
        )
    return build_ledger_bound_promotion_evidence(
        path,
        hypothesis_id="ledger-hypothesis",
        minimum_observations=8,
        minimum_independent_blocks=8,
        resamples=300,
    )


def test_ledger_bound_builder_derives_metric_values_blocks_and_ids(tmp_path):
    path = tmp_path / "ledger.jsonl"
    artifact = _bound_fixture(path)
    assert isinstance(artifact, LedgerBoundPromotionEvidence)
    assert artifact.evidence.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value
    assert artifact.evidence.independent_blocks == 8
    assert len(artifact.discovery_event_ids) == 1
    assert len(artifact.validation_event_ids) == 8
    authorization = validate_ledger_bound_promotion(artifact, path)
    assert authorization.valid
    assert authorization.eligible_for_human_review


def test_hand_built_or_tampered_evidence_cannot_authorize_promotion(tmp_path):
    path = tmp_path / "ledger.jsonl"
    artifact = _bound_fixture(path)
    unbound = validate_ledger_bound_promotion(artifact.evidence, path)
    assert not unbound.valid
    assert not unbound.eligible_for_human_review

    forged = replace(
        artifact,
        evidence=replace(artifact.evidence, minimum_effect=-999.0),
    )
    result = validate_ledger_bound_promotion(forged, path)
    assert not result.valid
    assert "does not reproduce" in result.reasons[0]


def test_freeze_rejects_empty_unknown_or_open_cycle_discovery(tmp_path):
    path = tmp_path / "ledger.jsonl"
    with pytest.raises((LedgerError, ValueError), match="non-empty"):
        freeze_hypothesis_from_ledger(
            [], hypothesis_id="h", discovery_event_ids=[], metric="alpha_pct"
        )

    discovery = _append_closed_observation(path, 0, "2026-06-01")
    with pytest.raises(LedgerError, match="unknown"):
        freeze_hypothesis_from_ledger(
            path,
            hypothesis_id="h",
            discovery_event_ids=["invented"],
            metric="alpha_pct",
            occurred_at="2026-07-01T00:00:00+00:00",
        )
