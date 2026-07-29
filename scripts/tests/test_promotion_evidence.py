from dataclasses import replace

import pytest

from promotion_evidence import (
    EvidenceStatus,
    FrozenHypothesis,
    PromotionObservation,
    assess_promotion,
    moving_block_bootstrap_interval,
)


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
