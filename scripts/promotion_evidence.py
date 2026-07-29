#!/usr/bin/env python3
"""Independent evidence gate for promoting a learning hypothesis.

Discovery data may suggest a rule; it may not validate that same rule.  A
hypothesis is frozen with the trace/proposal/observation IDs that created it.
Only outcomes whose decisions happened strictly after that freeze are eligible
for validation, and any overlap fails closed.

The confidence interval is a moving-block bootstrap over chronological block
means (normally one block per market week).  Collapsing within a block prevents
a 400-name board from pretending to be 400 independent observations.
This module produces evidence for human review; it never mutates config or
promotes a rule itself.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable, Sequence


class EvidenceStatus(str, Enum):
    INVALID = "INVALID"
    INSUFFICIENT_COVERAGE = "INSUFFICIENT_COVERAGE"
    INSUFFICIENT_FUTURE_SAMPLE = "INSUFFICIENT_FUTURE_SAMPLE"
    EFFECT_NOT_ESTABLISHED = "EFFECT_NOT_ESTABLISHED"
    ELIGIBLE_FOR_HUMAN_REVIEW = "ELIGIBLE_FOR_HUMAN_REVIEW"


@dataclass(frozen=True)
class FrozenHypothesis:
    hypothesis_id: str
    frozen_at: str
    metric: str
    minimum_effect: float = 0.0
    discovery_observation_ids: tuple[str, ...] = ()
    discovery_trace_ids: tuple[str, ...] = ()
    discovery_proposal_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PromotionObservation:
    observation_id: str
    trace_id: str
    proposal_id: str | None
    decision_at: str
    outcome_at: str | None
    block_id: str
    value: float | None
    missing_reason: str | None = None


@dataclass(frozen=True)
class BootstrapInterval:
    confidence: float
    lower: float
    estimate: float
    upper: float
    resamples: int
    block_length: int
    independent_blocks: int


@dataclass(frozen=True)
class PromotionEvidence:
    hypothesis_id: str
    status: str
    independent_future_sample: bool
    auto_promote: bool
    expected_observations: int
    graded_observations: int
    coverage: float
    independent_blocks: int
    interval: BootstrapInterval | None
    minimum_effect: float
    evidence_sufficient: bool
    reasons: tuple[str, ...]
    validation_observation_ids: tuple[str, ...]
    missing_observation_ids: tuple[str, ...]


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _percentile(values: Sequence[float], probability: float) -> float:
    if not values:
        raise ValueError("percentile requires values")
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def moving_block_bootstrap_interval(
    chronological_values: Sequence[float],
    *,
    confidence: float = 0.95,
    resamples: int = 2_000,
    block_length: int | None = None,
    seed: int = 0,
) -> BootstrapInterval:
    """Percentile CI over circular moving blocks of chronological values."""

    values = [float(value) for value in chronological_values]
    if not values or any(not math.isfinite(value) for value in values):
        raise ValueError("bootstrap values must be non-empty and finite")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    if resamples < 200:
        raise ValueError("resamples must be >= 200")
    n = len(values)
    length = block_length if block_length is not None else max(1, math.ceil(math.sqrt(n)))
    if length < 1 or length > n:
        raise ValueError("block_length must be between 1 and the number of blocks")

    rng = random.Random(seed)
    sample_means: list[float] = []
    for _ in range(resamples):
        sampled: list[float] = []
        while len(sampled) < n:
            start = rng.randrange(n)
            sampled.extend(values[(start + offset) % n] for offset in range(length))
        sample_means.append(sum(sampled[:n]) / n)

    tail = (1.0 - confidence) / 2.0
    estimate = sum(values) / n
    return BootstrapInterval(
        confidence=confidence,
        lower=_percentile(sample_means, tail),
        estimate=estimate,
        upper=_percentile(sample_means, 1.0 - tail),
        resamples=resamples,
        block_length=length,
        independent_blocks=n,
    )


def _collapse_block_means(
    observations: Sequence[PromotionObservation],
) -> tuple[list[str], list[float]]:
    grouped: dict[str, list[float]] = {}
    ordering: dict[str, datetime] = {}
    for observation in observations:
        assert observation.value is not None
        grouped.setdefault(observation.block_id, []).append(float(observation.value))
        when = _dt(observation.decision_at)
        ordering[observation.block_id] = min(ordering.get(observation.block_id, when), when)
    block_ids = sorted(grouped, key=lambda block: (ordering[block], block))
    means = [sum(grouped[block]) / len(grouped[block]) for block in block_ids]
    return block_ids, means


def assess_promotion(
    hypothesis: FrozenHypothesis,
    validation_observations: Sequence[PromotionObservation],
    *,
    minimum_coverage: float = 0.95,
    minimum_observations: int = 20,
    minimum_independent_blocks: int = 8,
    confidence: float = 0.95,
    resamples: int = 2_000,
    block_length: int | None = None,
    seed: int = 0,
) -> PromotionEvidence:
    """Assess future evidence.  The return value can never auto-promote."""

    if not hypothesis.hypothesis_id.strip():
        raise ValueError("hypothesis_id must be non-empty")
    if not 0 < minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be in (0, 1]")
    if minimum_observations < 1 or minimum_independent_blocks < 1:
        raise ValueError("minimum sample sizes must be positive")
    frozen_at = _dt(hypothesis.frozen_at)
    reasons: list[str] = []

    ids = [observation.observation_id for observation in validation_observations]
    if len(ids) != len(set(ids)):
        reasons.append("validation contains duplicate observation_id values")

    discovery_observations = set(hypothesis.discovery_observation_ids)
    discovery_traces = set(hypothesis.discovery_trace_ids)
    discovery_proposals = set(hypothesis.discovery_proposal_ids)
    for observation in validation_observations:
        if not observation.observation_id.strip() or not observation.trace_id.strip():
            reasons.append("validation observations require stable observation_id and trace_id")
            continue
        if observation.observation_id in discovery_observations:
            reasons.append(f"observation {observation.observation_id} was used for discovery")
        if observation.trace_id in discovery_traces:
            reasons.append(f"trace {observation.trace_id} was used for discovery")
        if observation.proposal_id and observation.proposal_id in discovery_proposals:
            reasons.append(f"proposal {observation.proposal_id} was used for discovery")
        if _dt(observation.decision_at) <= frozen_at:
            reasons.append(
                f"observation {observation.observation_id} was decided before the hypothesis freeze"
            )
        if observation.outcome_at is not None and _dt(observation.outcome_at) <= _dt(
            observation.decision_at
        ):
            reasons.append(
                f"observation {observation.observation_id} has a non-future outcome timestamp"
            )
        if observation.value is not None and observation.outcome_at is None:
            reasons.append(
                f"observation {observation.observation_id} has a value without an outcome timestamp"
            )
        if observation.value is not None and not math.isfinite(float(observation.value)):
            reasons.append(f"observation {observation.observation_id} has a non-finite value")
        if not observation.block_id.strip():
            reasons.append(f"observation {observation.observation_id} has no block_id")

    unique_reasons = tuple(dict.fromkeys(reasons))
    missing = [observation for observation in validation_observations if observation.value is None]
    graded = [observation for observation in validation_observations if observation.value is not None]
    expected = len(validation_observations)
    coverage = len(graded) / expected if expected else 0.0

    if unique_reasons:
        return PromotionEvidence(
            hypothesis_id=hypothesis.hypothesis_id,
            status=EvidenceStatus.INVALID.value,
            independent_future_sample=False,
            auto_promote=False,
            expected_observations=expected,
            graded_observations=len(graded),
            coverage=coverage,
            independent_blocks=0,
            interval=None,
            minimum_effect=hypothesis.minimum_effect,
            evidence_sufficient=False,
            reasons=unique_reasons,
            validation_observation_ids=tuple(ids),
            missing_observation_ids=tuple(observation.observation_id for observation in missing),
        )

    if coverage + 1e-12 < minimum_coverage:
        return PromotionEvidence(
            hypothesis_id=hypothesis.hypothesis_id,
            status=EvidenceStatus.INSUFFICIENT_COVERAGE.value,
            independent_future_sample=True,
            auto_promote=False,
            expected_observations=expected,
            graded_observations=len(graded),
            coverage=coverage,
            independent_blocks=len({observation.block_id for observation in graded}),
            interval=None,
            minimum_effect=hypothesis.minimum_effect,
            evidence_sufficient=False,
            reasons=(
                f"coverage {coverage:.1%} is below the required {minimum_coverage:.1%}",
            ),
            validation_observation_ids=tuple(ids),
            missing_observation_ids=tuple(observation.observation_id for observation in missing),
        )

    block_ids, block_means = _collapse_block_means(graded)
    if len(graded) < minimum_observations or len(block_ids) < minimum_independent_blocks:
        return PromotionEvidence(
            hypothesis_id=hypothesis.hypothesis_id,
            status=EvidenceStatus.INSUFFICIENT_FUTURE_SAMPLE.value,
            independent_future_sample=True,
            auto_promote=False,
            expected_observations=expected,
            graded_observations=len(graded),
            coverage=coverage,
            independent_blocks=len(block_ids),
            interval=None,
            minimum_effect=hypothesis.minimum_effect,
            evidence_sufficient=False,
            reasons=(
                f"needs >= {minimum_observations} graded future observations and "
                f">= {minimum_independent_blocks} independent blocks",
            ),
            validation_observation_ids=tuple(ids),
            missing_observation_ids=tuple(observation.observation_id for observation in missing),
        )

    interval = moving_block_bootstrap_interval(
        block_means,
        confidence=confidence,
        resamples=resamples,
        block_length=block_length,
        seed=seed,
    )
    sufficient = interval.lower > hypothesis.minimum_effect
    status = (
        EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW
        if sufficient
        else EvidenceStatus.EFFECT_NOT_ESTABLISHED
    )
    return PromotionEvidence(
        hypothesis_id=hypothesis.hypothesis_id,
        status=status.value,
        independent_future_sample=True,
        auto_promote=False,
        expected_observations=expected,
        graded_observations=len(graded),
        coverage=coverage,
        independent_blocks=len(block_ids),
        interval=interval,
        minimum_effect=hypothesis.minimum_effect,
        evidence_sufficient=sufficient,
        reasons=(
            ()
            if sufficient
            else (
                f"{confidence:.0%} block-bootstrap lower bound {interval.lower:.6g} "
                f"does not exceed {hypothesis.minimum_effect:.6g}",
            )
        ),
        validation_observation_ids=tuple(ids),
        missing_observation_ids=tuple(observation.observation_id for observation in missing),
    )


__all__ = [
    "BootstrapInterval",
    "EvidenceStatus",
    "FrozenHypothesis",
    "PromotionEvidence",
    "PromotionObservation",
    "assess_promotion",
    "moving_block_bootstrap_interval",
]
