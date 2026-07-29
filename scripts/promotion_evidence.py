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
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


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


@dataclass(frozen=True)
class LedgerBoundPromotionEvidence:
    """Reproducible evidence bound to one verified ledger prefix."""

    evidence: PromotionEvidence
    hypothesis_event_id: str
    hypothesis_event_hash: str
    ledger_sequence: int
    ledger_hash: str
    discovery_event_ids: tuple[str, ...]
    validation_event_ids: tuple[str, ...]
    settings: tuple[tuple[str, Any], ...]
    artifact_id: str


@dataclass(frozen=True)
class PromotionAuthorization:
    valid: bool
    eligible_for_human_review: bool
    reasons: tuple[str, ...]
    artifact_id: str | None = None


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
    if not discovery_observations:
        reasons.append("frozen hypothesis requires non-empty discovery observation provenance")
    if not discovery_traces:
        reasons.append("frozen hypothesis requires non-empty discovery trace provenance")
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


_PROMOTION_METRICS = {"return_pct", "benchmark_return_pct", "alpha_pct"}


def _canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _stable_id(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _verified_events(
    ledger: str | Path | Sequence[Any], *, through_sequence: int | None = None
) -> tuple[Any, ...]:
    from evaluation_ledger import LedgerError, read_events, verify_events

    if isinstance(ledger, (str, Path)):
        events = tuple(read_events(ledger, verify=True))
    else:
        events = tuple(ledger)
        result = verify_events(events)
        if not result.ok:
            raise LedgerError("promotion requires a semantically verified ledger: " + "; ".join(result.errors))
    if through_sequence is not None:
        events = tuple(event for event in events if event.sequence <= through_sequence)
        result = verify_events(events)
        if not result.ok:
            raise LedgerError("promotion ledger prefix is invalid: " + "; ".join(result.errors))
    if not events:
        raise ValueError("promotion evidence requires a non-empty evaluation ledger")
    return events


def freeze_hypothesis_from_ledger(
    ledger: str | Path | Sequence[Any],
    *,
    hypothesis_id: str,
    discovery_event_ids: Sequence[str],
    metric: str,
    minimum_effect: float = 0.0,
    occurred_at: str | None = None,
    trace_id: str | None = None,
    source: str = "promotion_evidence",
):
    """Build (but do not append) an immutable ledger-backed hypothesis freeze.

    Discovery IDs must name actual graded counterfactual events in a verified
    ledger.  The cohort/horizon/action scope is derived from those events; the
    caller cannot supply a broader or more convenient scope.
    """

    from evaluation_ledger import EventDraft, EventType, LedgerError, validate_draft

    events = _verified_events(ledger)
    ids = tuple(dict.fromkeys(str(event_id) for event_id in discovery_event_ids))
    if not ids:
        raise LedgerError("frozen discovery provenance must be non-empty")
    if len(ids) != len(tuple(discovery_event_ids)):
        raise LedgerError("frozen discovery provenance contains duplicate event IDs")
    by_id = {event.event_id: event for event in events}
    missing = [event_id for event_id in ids if event_id not in by_id]
    if missing:
        raise LedgerError("discovery provenance references unknown ledger event IDs")
    discovery = [by_id[event_id] for event_id in ids]
    if any(event.event_type != EventType.COUNTERFACTUAL_OUTCOME.value for event in discovery):
        raise LedgerError("discovery provenance must reference counterfactual outcomes")
    if any(str(event.payload.get("status")) != "GRADED" for event in discovery):
        raise LedgerError("discovery provenance must reference graded outcomes")
    closed_traces = {
        event.trace_id
        for event in events
        if event.event_type == EventType.CYCLE_CLOSED.value
    }
    if any(event.trace_id not in closed_traces for event in discovery):
        raise LedgerError("discovery provenance must come from closed decision cycles")
    metric = str(metric)
    if metric not in _PROMOTION_METRICS:
        raise LedgerError(f"unsupported promotion metric: {metric!r}")
    if any(
        not isinstance(event.payload.get(metric), (int, float))
        or not math.isfinite(float(event.payload[metric]))
        for event in discovery
    ):
        raise LedgerError("discovery events do not carry finite values for the frozen metric")
    scopes = {
        (
            str(event.payload.get("cohort") or ""),
            int(event.payload.get("horizon_sessions") or 0),
            str(event.payload.get("action_type") or "BUY").upper(),
        )
        for event in discovery
    }
    if len(scopes) != 1:
        raise LedgerError("discovery events must share cohort, horizon, and action scope")
    cohort, horizon, action_type = next(iter(scopes))
    if not cohort or horizon < 1:
        raise LedgerError("discovery events have an invalid grading scope")
    freeze_at = occurred_at or datetime.now(timezone.utc).isoformat(timespec="microseconds")
    freeze_time = _dt(freeze_at)
    if any(_dt(event.occurred_at) >= freeze_time for event in discovery):
        raise LedgerError("hypothesis freeze must happen after every discovery event")
    payload = {
        "hypothesis_id": str(hypothesis_id),
        "metric": metric,
        "minimum_effect": float(minimum_effect),
        "discovery_event_ids": list(ids),
        "scope": {
            "cohort": cohort,
            "horizon_sessions": horizon,
            "action_type": action_type,
        },
    }
    stable_event_id = _stable_id({"kind": "HYPOTHESIS_FROZEN", **payload})
    return validate_draft(
        EventDraft(
            portfolio_id=discovery[0].portfolio_id,
            trace_id=trace_id or discovery[-1].trace_id,
            event_type=EventType.HYPOTHESIS_FROZEN,
            occurred_at=freeze_at,
            event_id=stable_event_id,
            source=source,
            payload=payload,
        )
    )


def _effective_outcome_events(events: Sequence[Any]) -> dict[str, Any]:
    from evaluation_ledger import EventType, LedgerError

    grouped: dict[str, list[Any]] = {}
    for event in events:
        if event.event_type != EventType.COUNTERFACTUAL_OUTCOME.value:
            continue
        identity = str(
            event.payload.get("logical_outcome_id")
            or event.payload.get("outcome_id")
            or event.payload.get("case_id")
            or ""
        )
        if not identity:
            raise LedgerError("counterfactual event has no stable logical outcome identity")
        grouped.setdefault(identity, []).append(event)
    effective: dict[str, Any] = {}
    for identity, revisions in grouped.items():
        revisions.sort(key=lambda event: event.sequence)
        graded = [event for event in revisions if str(event.payload.get("status")) == "GRADED"]
        if len(graded) > 1:
            first = {
                key: graded[0].payload.get(key)
                for key in ("return_pct", "benchmark_return_pct", "alpha_pct")
            }
            if any(
                {
                    key: event.payload.get(key)
                    for key in ("return_pct", "benchmark_return_pct", "alpha_pct")
                }
                != first
                for event in graded[1:]
            ):
                raise LedgerError("logical counterfactual outcome has conflicting graded revisions")
        effective[identity] = graded[-1] if graded else revisions[-1]
    return effective


def _week_block(decision_session_date: str) -> str:
    parsed = datetime.fromisoformat(str(decision_session_date)[:10])
    year, week, _ = parsed.isocalendar()
    return f"{year}-W{week:02d}"


def _artifact_payload(artifact: LedgerBoundPromotionEvidence) -> dict[str, Any]:
    raw = asdict(artifact)
    raw.pop("artifact_id", None)
    return raw


def build_ledger_bound_promotion_evidence(
    ledger: str | Path | Sequence[Any],
    *,
    hypothesis_id: str,
    through_sequence: int | None = None,
    minimum_coverage: float = 0.95,
    minimum_observations: int = 20,
    minimum_independent_blocks: int = 8,
    confidence: float = 0.95,
    resamples: int = 2_000,
    block_length: int | None = None,
    seed: int = 0,
) -> LedgerBoundPromotionEvidence:
    """Rebuild promotion evidence solely from one verified ledger prefix."""

    from evaluation_ledger import EventType, LedgerError

    events = _verified_events(ledger, through_sequence=through_sequence)
    freezes = [
        event
        for event in events
        if event.event_type == EventType.HYPOTHESIS_FROZEN.value
        and str(event.payload.get("hypothesis_id")) == str(hypothesis_id)
    ]
    if len(freezes) != 1:
        raise LedgerError("promotion requires exactly one ledgered hypothesis freeze")
    freeze = freezes[0]
    by_id = {event.event_id: event for event in events}
    discovery_ids = tuple(str(item) for item in freeze.payload["discovery_event_ids"])
    if not discovery_ids or any(event_id not in by_id for event_id in discovery_ids):
        raise LedgerError("frozen discovery provenance is empty or unresolved")
    discovery = [by_id[event_id] for event_id in discovery_ids]
    metric = str(freeze.payload["metric"])
    scope = dict(freeze.payload["scope"])
    cycle_open = {
        event.trace_id: event
        for event in events
        if event.event_type == EventType.CYCLE_OPENED.value
    }
    closed_traces = {
        event.trace_id
        for event in events
        if event.event_type == EventType.CYCLE_CLOSED.value
    }
    discovery_logical_ids = {
        str(event.payload.get("logical_outcome_id") or event.payload.get("outcome_id") or event.payload.get("case_id"))
        for event in discovery
    }
    effective = _effective_outcome_events(events)
    observations: list[PromotionObservation] = []
    validation_event_ids: list[str] = []
    for logical_id, event in sorted(effective.items(), key=lambda item: item[1].sequence):
        if logical_id in discovery_logical_ids:
            continue
        if str(event.payload.get("cohort")) != str(scope.get("cohort")):
            continue
        if int(event.payload.get("horizon_sessions") or 0) != int(scope.get("horizon_sessions") or 0):
            continue
        action = str(event.payload.get("action_type") or "BUY").upper()
        if action != str(scope.get("action_type") or "BUY").upper():
            continue
        opened = cycle_open.get(event.trace_id)
        if (
            opened is None
            or event.trace_id not in closed_traces
            or _dt(opened.occurred_at) <= _dt(freeze.occurred_at)
        ):
            continue
        status = str(event.payload.get("status") or "")
        value = event.payload.get(metric) if status == "GRADED" else None
        if value is not None and (
            not isinstance(value, (int, float)) or not math.isfinite(float(value))
        ):
            raise LedgerError("ledgered promotion metric is not finite")
        decision_date = str(event.payload.get("decision_session_date") or opened.payload.get("decision_session_date"))
        observations.append(
            PromotionObservation(
                observation_id=logical_id,
                trace_id=event.trace_id,
                proposal_id=event.proposal_id,
                decision_at=opened.occurred_at,
                outcome_at=(event.occurred_at if value is not None else None),
                block_id=_week_block(decision_date),
                value=(float(value) if value is not None else None),
                missing_reason=(
                    None if value is not None else str(event.payload.get("missing_reason") or status)
                ),
            )
        )
        validation_event_ids.append(event.event_id)

    hypothesis = FrozenHypothesis(
        hypothesis_id=str(freeze.payload["hypothesis_id"]),
        frozen_at=freeze.occurred_at,
        metric=metric,
        minimum_effect=float(freeze.payload["minimum_effect"]),
        discovery_observation_ids=tuple(sorted(discovery_logical_ids)),
        discovery_trace_ids=tuple(dict.fromkeys(event.trace_id for event in discovery)),
        discovery_proposal_ids=tuple(
            dict.fromkeys(
                event.proposal_id for event in discovery if event.proposal_id is not None
            )
        ),
    )
    settings_dict = {
        "minimum_coverage": minimum_coverage,
        "minimum_observations": minimum_observations,
        "minimum_independent_blocks": minimum_independent_blocks,
        "confidence": confidence,
        "resamples": resamples,
        "block_length": block_length,
        "seed": seed,
    }
    evidence = assess_promotion(hypothesis, observations, **settings_dict)
    prefix_last = events[-1]
    provisional = LedgerBoundPromotionEvidence(
        evidence=evidence,
        hypothesis_event_id=freeze.event_id,
        hypothesis_event_hash=freeze.event_hash,
        ledger_sequence=prefix_last.sequence,
        ledger_hash=prefix_last.event_hash,
        discovery_event_ids=discovery_ids,
        validation_event_ids=tuple(validation_event_ids),
        settings=tuple(sorted(settings_dict.items())),
        artifact_id="",
    )
    return LedgerBoundPromotionEvidence(
        **{
            **asdict(provisional),
            "evidence": evidence,
            "settings": provisional.settings,
            "artifact_id": _stable_id(_artifact_payload(provisional)),
        }
    )


def validate_ledger_bound_promotion(
    artifact: Any, ledger: str | Path | Sequence[Any]
) -> PromotionAuthorization:
    """Recompute a bound artifact; unbound/hand-built evidence never authorizes."""

    if not isinstance(artifact, LedgerBoundPromotionEvidence):
        return PromotionAuthorization(
            False,
            False,
            ("promotion evidence is not a ledger-bound artifact",),
        )
    try:
        events = _verified_events(ledger)
        prefix_event = next(
            (event for event in events if event.sequence == artifact.ledger_sequence), None
        )
        if prefix_event is None or prefix_event.event_hash != artifact.ledger_hash:
            raise ValueError("bound ledger prefix is absent or has a different hash")
        rebuilt = build_ledger_bound_promotion_evidence(
            events,
            hypothesis_id=artifact.evidence.hypothesis_id,
            through_sequence=artifact.ledger_sequence,
            **dict(artifact.settings),
        )
        if rebuilt != artifact:
            raise ValueError("artifact does not reproduce from the bound ledger prefix")
    except Exception as exc:
        return PromotionAuthorization(
            False,
            False,
            (str(exc),),
            artifact_id=artifact.artifact_id,
        )
    eligible = (
        artifact.evidence.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value
        and artifact.evidence.independent_future_sample
        and artifact.evidence.evidence_sufficient
        and artifact.evidence.auto_promote is False
    )
    return PromotionAuthorization(
        True,
        eligible,
        (() if eligible else ("verified evidence is not eligible for human review",)),
        artifact_id=artifact.artifact_id,
    )


__all__ = [
    "BootstrapInterval",
    "EvidenceStatus",
    "FrozenHypothesis",
    "LedgerBoundPromotionEvidence",
    "PromotionEvidence",
    "PromotionAuthorization",
    "PromotionObservation",
    "assess_promotion",
    "build_ledger_bound_promotion_evidence",
    "freeze_hypothesis_from_ledger",
    "moving_block_bootstrap_interval",
    "validate_ledger_bound_promotion",
]
