#!/usr/bin/env python3
"""Governed learning artifacts for MCR.

Learning is deliberately split into two planes:

* the live plane is ``config.json`` and contains the currently active weights,
  frozen as the cutover baseline;
* the learning plane is runtime state under ``portfolio/learning/`` and may
  contain baselines, shadow candidates, validation evidence, and history.

Model output can create SHADOW hypotheses.  It cannot advance a hypothesis or
write live config.  State transitions are explicit, append their audit history,
and retain retired records so every decision is reversible and inspectable.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import tempfile
import uuid
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from promotion_evidence import (
    EvidenceStatus,
    LedgerBoundPromotionEvidence,
    build_ledger_bound_promotion_evidence,
    validate_ledger_bound_promotion,
)
from evaluation_ledger import EventDraft, EventType, append_event, read_events


class LearningState(str, Enum):
    QUARANTINED = "QUARANTINED"
    SHADOW = "SHADOW"
    VALIDATING = "VALIDATING"
    PROMOTED = "PROMOTED"
    RETIRED = "RETIRED"


ALLOWED_TRANSITIONS: dict[LearningState, frozenset[LearningState]] = {
    LearningState.QUARANTINED: frozenset({LearningState.SHADOW, LearningState.RETIRED}),
    LearningState.SHADOW: frozenset({LearningState.VALIDATING, LearningState.RETIRED}),
    LearningState.VALIDATING: frozenset({LearningState.SHADOW, LearningState.PROMOTED,
                                         LearningState.RETIRED}),
    LearningState.PROMOTED: frozenset({LearningState.RETIRED}),
    # Retirement is reversible, but it returns to shadow review rather than
    # silently restoring live influence.
    LearningState.RETIRED: frozenset({LearningState.SHADOW}),
}

LEARNING_SCHEMA_VERSION = 1
BASELINE_FILE = "baseline_weights.json"
WEIGHT_CANDIDATES_FILE = "weight_candidates.json"
PROMOTION_AUTHORIZATION_SCHEMA_VERSION = 1
PROMOTION_LEDGER_RELATIVE_PATH = "evaluation/ledger.jsonl"
_VERIFIED_PROMOTION_TOKEN = object()


@dataclass(frozen=True)
class _VerifiedPromotionContext:
    authorization: dict[str, Any]
    token: object


class LearningStateError(ValueError):
    """A learning artifact or requested transition violates the contract."""


def _is_model_authority(value: str) -> bool:
    normalized = str(value or "").strip().lower()
    return normalized in {"reflection", "model", "claude", "llm", "ai"} or normalized.startswith(
        ("reflection:", "model:", "claude:", "llm:", "ai:")
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def portfolio_dir(portfolio_id: str, *, root: Path | None = None) -> Path:
    return (Path(root) if root is not None else data_dir()) / "portfolios" / portfolio_id


def learning_dir(portfolio_id: str, *, root: Path | None = None) -> Path:
    return portfolio_dir(portfolio_id, root=root) / "learning"


def observation_state(observation: Mapping[str, Any]) -> LearningState:
    """Missing/unknown legacy state is fail-closed as QUARANTINED."""
    try:
        return LearningState(str(observation.get("state") or ""))
    except ValueError:
        return LearningState.QUARANTINED


def dna_fingerprint(config: Mapping[str, Any]) -> str:
    """Stable identity for the stated strategy DNA, not its learned behavior."""
    dna = str(config.get("strategy_dna") or "").strip()
    strategy = config.get("strategy") if isinstance(config.get("strategy"), Mapping) else {}
    fallback = {
        "strategy_name": strategy.get("name"),
        "universe": config.get("universe"),
        "ai_driven": config.get("ai_driven"),
    }
    material = dna if dna else json.dumps(fallback, sort_keys=True, separators=(",", ":"))
    return "dna-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _canonical_weights(weights: Mapping[str, Any]) -> dict[str, float]:
    if not isinstance(weights, Mapping) or not weights:
        raise LearningStateError("scoring.default_weights must be a non-empty object")
    out: dict[str, float] = {}
    for name, value in weights.items():
        if isinstance(value, bool):
            raise LearningStateError(f"weight {name} must be numeric")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise LearningStateError(f"weight {name} must be numeric") from exc
        if not math.isfinite(number) or number < 0:
            raise LearningStateError(f"weight {name} must be finite and non-negative")
        out[str(name)] = number
    if not math.isclose(sum(out.values()), 1.0, abs_tol=1e-3):
        raise LearningStateError("weights must sum to 1.0")
    return out


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(payload, handle, indent=2, sort_keys=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@contextmanager
def _learning_lock(portfolio_id: str, *, root: Path | None = None) -> Iterator[None]:
    directory = learning_dir(portfolio_id, root=root)
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / ".lock"
    with lock_path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def ensure_weight_baseline(
    portfolio_id: str,
    weights: Mapping[str, Any],
    *,
    config_sha256: str | None = None,
    root: Path | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Capture the live weights once.  Existing baseline bytes are never replaced."""
    canonical = _canonical_weights(weights)
    path = learning_dir(portfolio_id, root=root) / BASELINE_FILE
    with _learning_lock(portfolio_id, root=root):
        if path.exists():
            try:
                existing = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                raise LearningStateError(f"invalid learning baseline: {path}") from exc
            _canonical_weights(existing.get("weights") or {})
            return existing
        payload = {
            "schema_version": LEARNING_SCHEMA_VERSION,
            "portfolio_id": portfolio_id,
            "captured_at": now or utc_now(),
            "immutable": True,
            "config_sha256": config_sha256,
            "weights": canonical,
        }
        _atomic_write_json(path, payload)
        return payload


def read_weight_candidates(portfolio_id: str, *, root: Path | None = None) -> list[dict]:
    path = learning_dir(portfolio_id, root=root) / WEIGHT_CANDIDATES_FILE
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise LearningStateError(f"invalid weight candidate store: {path}") from exc
    return list(payload.get("candidates") or [])


def record_weight_candidate(
    portfolio_id: str,
    *,
    current_weights: Mapping[str, Any],
    proposed_weights: Mapping[str, Any],
    algorithm: str,
    input_ids: Sequence[str],
    n_closed_trades: int,
    regime_weights: Mapping[str, Any] | None = None,
    dna_id: str | None = None,
    root: Path | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Append/dedupe a SHADOW candidate without touching live config."""
    current = _canonical_weights(current_weights)
    proposed = _canonical_weights(proposed_weights)
    captured = now or utc_now()
    material = {
        "portfolio_id": portfolio_id,
        "algorithm": algorithm,
        "input_ids": sorted(str(x) for x in input_ids),
        "current_weights": current,
        "proposed_weights": proposed,
    }
    fingerprint = hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    path = learning_dir(portfolio_id, root=root) / WEIGHT_CANDIDATES_FILE
    with _learning_lock(portfolio_id, root=root):
        if path.exists():
            try:
                payload = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError) as exc:
                raise LearningStateError(f"invalid weight candidate store: {path}") from exc
        else:
            payload = {"schema_version": LEARNING_SCHEMA_VERSION,
                       "portfolio_id": portfolio_id, "candidates": []}
        candidates = list(payload.get("candidates") or [])
        existing = next((c for c in candidates if c.get("fingerprint") == fingerprint), None)
        if existing is not None:
            return existing
        candidate = {
            "id": "wgt-" + uuid.uuid4().hex,
            "artifact_type": "weight_candidate",
            "fingerprint": fingerprint,
            "state": LearningState.SHADOW.value,
            "created_at": captured,
            "updated_at": captured,
            "portfolio_id": portfolio_id,
            "source_dna_id": dna_id,
            "algorithm": algorithm,
            "n_closed_trades": int(n_closed_trades),
            "input_ids": sorted(str(x) for x in input_ids),
            "current_weights": current,
            "proposed_weights": proposed,
            "regime_weights": deepcopy(dict(regime_weights or {})),
            "state_history": [{
                "from": None,
                "to": LearningState.SHADOW.value,
                "at": captured,
                "actor": algorithm,
                "reason": "candidate generated; no live mutation",
            }],
        }
        candidates.append(candidate)
        payload["candidates"] = candidates
        payload["updated_at"] = captured
        _atomic_write_json(path, payload)
        return candidate


def promotion_requirements(config: Mapping[str, Any]) -> dict[str, Any]:
    learning = config.get("learning") if isinstance(config.get("learning"), Mapping) else {}
    promotion = learning.get("promotion") if isinstance(learning.get("promotion"), Mapping) else {}
    return {
        "min_independent_trades": int(promotion.get("min_independent_trades", 30)),
        "min_validation_cycles": int(promotion.get("min_validation_cycles", 3)),
        "min_ledger_coverage_pct": float(promotion.get("min_ledger_coverage_pct", 95.0)),
        "require_same_dna": bool(promotion.get("require_same_dna", True)),
        "require_operator_approval": bool(promotion.get("require_operator_approval", True)),
    }


def _promotion_threshold_failures(
    evidence: Any,
    *,
    config: Mapping[str, Any],
) -> list[str]:
    req = promotion_requirements(config)
    failures: list[str] = []
    if evidence.status != EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value:
        failures.append("status")
    if not evidence.independent_future_sample:
        failures.append("independent_future_sample")
    if evidence.auto_promote:
        failures.append("auto_promote")
    if not evidence.evidence_sufficient:
        failures.append("evidence_sufficient")
    if evidence.graded_observations < req["min_independent_trades"]:
        failures.append("graded_observations")
    if evidence.independent_blocks < req["min_validation_cycles"]:
        failures.append("independent_blocks")
    if evidence.coverage * 100.0 + 1e-12 < req["min_ledger_coverage_pct"]:
        failures.append("coverage")
    return failures


def _observation_fingerprint(record: Mapping[str, Any]) -> str:
    """Bind approval to the hypothesis content, not only its mutable ID/state."""
    excluded = {
        "state",
        "state_history",
        "updated_at",
        "promotion_authorization",
        "retirement_proposed_at",
        "retirement_proposed_by",
    }
    material = {key: value for key, value in record.items() if key not in excluded}
    encoded = json.dumps(
        material,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _promotion_event_payload(
    record: Mapping[str, Any],
    artifact: LedgerBoundPromotionEvidence,
    *,
    approved_by: str,
) -> dict[str, Any]:
    return {
        "hypothesis_id": artifact.evidence.hypothesis_id,
        "decision": "APPROVE",
        "status": artifact.evidence.status,
        "independent_future_sample": artifact.evidence.independent_future_sample,
        "auto_promote": artifact.evidence.auto_promote,
        "artifact_id": artifact.artifact_id,
        "approved_by": approved_by,
        "source_dna_id": str(record.get("source_dna_id") or ""),
        "observation_fingerprint": _observation_fingerprint(record),
        "bound_ledger_sequence": artifact.ledger_sequence,
        "bound_ledger_hash": artifact.ledger_hash,
        "hypothesis_event_id": artifact.hypothesis_event_id,
        "hypothesis_event_hash": artifact.hypothesis_event_hash,
        "discovery_event_ids": list(artifact.discovery_event_ids),
        "validation_event_ids": list(artifact.validation_event_ids),
        "settings": [[key, value] for key, value in artifact.settings],
    }


def validate_promotion_evidence(
    record: Mapping[str, Any],
    *,
    portfolio_id: str,
    config: Mapping[str, Any],
    evidence: LedgerBoundPromotionEvidence,
    approved_by: str,
    ledger: Path,
) -> tuple[dict[str, Any], Any]:
    """Verify a Stage-4 artifact against this desk's real ledger and bind approval."""
    if not isinstance(evidence, LedgerBoundPromotionEvidence):
        raise LearningStateError(
            "promotion requires LedgerBoundPromotionEvidence rebuilt from the desk ledger"
        )
    approver = str(approved_by or "").strip()
    failures: list[str] = []
    if not approver:
        failures.append("approved_by")
    elif _is_model_authority(approver):
        failures.append("approved_by_must_be_human")

    authorization = validate_ledger_bound_promotion(evidence, ledger)
    if not authorization.valid:
        failures.extend(f"ledger:{reason}" for reason in authorization.reasons)
    elif not authorization.eligible_for_human_review:
        failures.append("not_eligible_for_human_review")

    try:
        events = read_events(ledger, verify=True)
    except Exception as exc:
        raise LearningStateError(f"promotion ledger is invalid: {exc}") from exc
    if not events or {event.portfolio_id for event in events} != {portfolio_id}:
        failures.append("wrong_desk_ledger")
    if evidence.evidence.hypothesis_id != str(record.get("id") or ""):
        failures.append("hypothesis_id")
    if not evidence.discovery_event_ids:
        failures.append("discovery_event_ids")
    if not evidence.validation_event_ids:
        failures.append("validation_event_ids")
    event_by_id = {event.event_id: event for event in events}
    frozen = event_by_id.get(evidence.hypothesis_event_id)
    if (
        frozen is None
        or frozen.event_hash != evidence.hypothesis_event_hash
        or frozen.portfolio_id != portfolio_id
        or str(frozen.payload.get("hypothesis_id") or "") != str(record.get("id") or "")
    ):
        failures.append("hypothesis_event")
    if any(
        event_id not in event_by_id
        for event_id in (*evidence.discovery_event_ids, *evidence.validation_event_ids)
    ):
        failures.append("evidence_event_ids")
    failures.extend(_promotion_threshold_failures(evidence.evidence, config=config))
    if (
        record.get("artifact_type") != "weight_candidate"
        and record.get("stats_source") != "ledger"
    ):
        failures.append("ledger_grounded_provenance")
    if (
        record.get("artifact_type") != "weight_candidate"
        and record.get("source_portfolio_id") != portfolio_id
    ):
        failures.append("source_portfolio_id")
    source_dna = str(record.get("source_dna_id") or "")
    if not source_dna or source_dna != dna_fingerprint(config):
        failures.append("same_dna")
    if failures:
        raise LearningStateError("promotion criteria not met: " + ", ".join(failures))

    payload = _promotion_event_payload(record, evidence, approved_by=approver)
    stable_material = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    promotion_event_id = "promotion-" + hashlib.sha256(
        stable_material.encode("utf-8")
    ).hexdigest()
    promotion_event = append_event(
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=frozen.trace_id,
            event_type=EventType.PROMOTION_EVIDENCE,
            payload=payload,
            source="learning_state",
            event_id=promotion_event_id,
        ),
        ledger,
    )
    persisted = {
        "schema_version": PROMOTION_AUTHORIZATION_SCHEMA_VERSION,
        "portfolio_id": portfolio_id,
        "ledger_path": PROMOTION_LEDGER_RELATIVE_PATH,
        **payload,
        "promotion_event_id": promotion_event.event_id,
        "promotion_event_hash": promotion_event.event_hash,
        "approved_at": promotion_event.occurred_at,
    }
    return persisted, promotion_event


def transition_record(
    record: Mapping[str, Any],
    target: LearningState | str,
    *,
    actor: str,
    reason: str,
    config: Mapping[str, Any] | None = None,
    evidence: Mapping[str, Any] | _VerifiedPromotionContext | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Pure explicit transition.  Model/reflection actors may never advance state."""
    if not actor.strip():
        raise LearningStateError("transition actor is required")
    if _is_model_authority(actor):
        raise LearningStateError("model output may propose hypotheses but cannot transition them")
    current = observation_state(record)
    target_state = target if isinstance(target, LearningState) else LearningState(target)
    if target_state not in ALLOWED_TRANSITIONS[current]:
        raise LearningStateError(f"illegal learning transition {current.value} -> {target_state.value}")
    if target_state is LearningState.PROMOTED:
        if (
            not isinstance(evidence, _VerifiedPromotionContext)
            or evidence.token is not _VERIFIED_PROMOTION_TOKEN
        ):
            raise LearningStateError(
                "promotion must be verified against the actual desk ledger via "
                "transition_observation"
            )
    stamp = now or utc_now()
    updated = deepcopy(dict(record))
    updated["state"] = target_state.value
    updated["updated_at"] = stamp
    history = list(updated.get("state_history") or [])
    serialized_evidence: dict[str, Any]
    if isinstance(evidence, _VerifiedPromotionContext):
        serialized_evidence = deepcopy(evidence.authorization)
        updated["promotion_authorization"] = deepcopy(evidence.authorization)
    else:
        serialized_evidence = deepcopy(dict(evidence or {}))
    history.append({
        "from": current.value,
        "to": target_state.value,
        "at": stamp,
        "actor": actor,
        "reason": reason,
        "evidence": serialized_evidence,
    })
    updated["state_history"] = history
    return updated


OPERATOR_APPROVAL_KEY = "operator_approval"


def lesson_claim_fingerprint(observation: Mapping[str, Any]) -> str:
    return hashlib.sha256(str(observation.get("claim") or "").encode("utf-8")).hexdigest()


def operator_approval_is_valid(
    observation: Mapping[str, Any],
    *,
    target_dna_id: str | None,
) -> bool:
    """The desk operator chose to show this exact lesson to this desk's PM.

    Greg, 2026-11-06. This is a person's judgment, not evidence, so it is kept apart
    from ledger-bound promotion and never changes a lesson's state. It lapses if
    the claim text or the desk's strategy DNA changes, and a retired lesson can't
    use it. Reflection can't grant it: every revision it makes is a new record.
    """
    approval = observation.get(OPERATOR_APPROVAL_KEY)
    if not isinstance(approval, Mapping) or not target_dna_id:
        return False
    if observation_state(observation) is LearningState.RETIRED:
        return False
    approved_by = str(approval.get("approved_by") or "").strip()
    if not approved_by or _is_model_authority(approved_by):
        return False
    return (approval.get("dna_id") == target_dna_id
            and approval.get("claim_sha256") == lesson_claim_fingerprint(observation))


def observation_is_live(
    observation: Mapping[str, Any],
    *,
    target_dna_id: str | None = None,
    allow_cross_dna: bool = False,
    root: Path | None = None,
) -> bool:
    if observation_state(observation) is not LearningState.PROMOTED:
        return False
    # Cross-DNA transfer remains prohibited even if a caller tries to opt in.
    if allow_cross_dna:
        return False
    try:
        authorization = observation.get("promotion_authorization")
        if not isinstance(authorization, Mapping):
            return False
        if authorization.get("schema_version") != PROMOTION_AUTHORIZATION_SCHEMA_VERSION:
            return False
        source_portfolio_id = str(authorization.get("portfolio_id") or "")
        if (
            not source_portfolio_id
            or source_portfolio_id in {".", ".."}
            or Path(source_portfolio_id).name != source_portfolio_id
            or "/" in source_portfolio_id
            or "\\" in source_portfolio_id
        ):
            return False
        if observation.get("source_portfolio_id") != source_portfolio_id:
            return False
        if authorization.get("ledger_path") != PROMOTION_LEDGER_RELATIVE_PATH:
            return False
        pdir = portfolio_dir(source_portfolio_id, root=root)
        ledger = pdir / PROMOTION_LEDGER_RELATIVE_PATH
        cfg_path = pdir / "config.json"
        if not ledger.exists() or not cfg_path.exists():
            return False
        source_config = json.loads(cfg_path.read_text())
        source_dna = str(observation.get("source_dna_id") or "")
        if (
            not source_dna
            or source_dna != dna_fingerprint(source_config)
            or not target_dna_id
            or source_dna != target_dna_id
        ):
            return False

        raw_settings = authorization.get("settings")
        if not isinstance(raw_settings, list) or any(
            not isinstance(item, list) or len(item) != 2 for item in raw_settings
        ):
            return False
        settings = dict(raw_settings)
        if len(settings) != len(raw_settings):
            return False
        rebuilt = build_ledger_bound_promotion_evidence(
            ledger,
            hypothesis_id=str(observation.get("id") or ""),
            through_sequence=int(authorization.get("bound_ledger_sequence") or 0),
            **settings,
        )
        result = validate_ledger_bound_promotion(rebuilt, ledger)
        if not result.valid or not result.eligible_for_human_review:
            return False
        if _promotion_threshold_failures(rebuilt.evidence, config=source_config):
            return False

        approved_by = str(authorization.get("approved_by") or "").strip()
        if not approved_by or _is_model_authority(approved_by):
            return False
        expected_payload = _promotion_event_payload(
            observation,
            rebuilt,
            approved_by=approved_by,
        )
        if any(authorization.get(key) != value for key, value in expected_payload.items()):
            return False
        events = read_events(ledger, verify=True)
        if {event.portfolio_id for event in events} != {source_portfolio_id}:
            return False
        promotion_event = next(
            (
                event
                for event in events
                if event.event_id == authorization.get("promotion_event_id")
            ),
            None,
        )
        if (
            promotion_event is None
            or promotion_event.event_type != EventType.PROMOTION_EVIDENCE.value
            or promotion_event.event_hash != authorization.get("promotion_event_hash")
            or promotion_event.portfolio_id != source_portfolio_id
            or promotion_event.sequence <= rebuilt.ledger_sequence
            or promotion_event.occurred_at != authorization.get("approved_at")
            or promotion_event.source != "learning_state"
            or promotion_event.payload != expected_payload
        ):
            return False
        return True
    except Exception:
        # Prompt assembly must fail closed, not make an unverifiable rule live.
        return False


def transition_observation(
    portfolio_id: str,
    observation_id: str,
    target: LearningState | str,
    *,
    actor: str,
    reason: str,
    evidence: Mapping[str, Any] | LedgerBoundPromotionEvidence | None = None,
    approved_by: str | None = None,
    root: Path | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Persist one explicit per-desk observation transition atomically."""
    pdir = portfolio_dir(portfolio_id, root=root)
    obs_path = pdir / "observations.json"
    cfg_path = pdir / "config.json"
    if not obs_path.exists() or not cfg_path.exists():
        raise LearningStateError("portfolio observation/config file is missing")
    with _learning_lock(portfolio_id, root=root):
        payload = json.loads(obs_path.read_text())
        config = json.loads(cfg_path.read_text())
        observations = list(payload.get("observations") or [])
        index = next(
            (i for i, item in enumerate(observations) if item.get("id") == observation_id),
            None,
        )
        if index is None:
            raise LearningStateError(f"unknown observation id {observation_id}")
        target_state = target if isinstance(target, LearningState) else LearningState(target)
        # Validate the lifecycle and authority before appending the immutable
        # approval event.  Otherwise an illegal direct jump could leave behind
        # an approval fact even though the mutable transition was rejected.
        if not actor.strip():
            raise LearningStateError("transition actor is required")
        if _is_model_authority(actor):
            raise LearningStateError(
                "model output may propose hypotheses but cannot transition them"
            )
        current_state = observation_state(observations[index])
        if target_state not in ALLOWED_TRANSITIONS[current_state]:
            raise LearningStateError(
                f"illegal learning transition {current_state.value} -> {target_state.value}"
            )
        transition_evidence: Mapping[str, Any] | _VerifiedPromotionContext | None = evidence
        if target_state is LearningState.PROMOTED:
            authorization, _ = validate_promotion_evidence(
                observations[index],
                portfolio_id=portfolio_id,
                config=config,
                evidence=evidence,
                approved_by=str(approved_by or ""),
                ledger=pdir / PROMOTION_LEDGER_RELATIVE_PATH,
            )
            transition_evidence = _VerifiedPromotionContext(
                authorization=authorization,
                token=_VERIFIED_PROMOTION_TOKEN,
            )
        transitioned = transition_record(
            observations[index], target, actor=actor, reason=reason,
            config=config, evidence=transition_evidence, now=now,
        )
        observations[index] = transitioned
        updated_payload = dict(payload)
        updated_payload["observations"] = observations
        updated_payload["updated"] = now or utc_now()
        _atomic_write_json(obs_path, updated_payload)
        return transitioned
