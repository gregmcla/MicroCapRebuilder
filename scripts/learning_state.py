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
from dataclasses import asdict
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from promotion_evidence import EvidenceStatus, PromotionEvidence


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


def validate_promotion_evidence(
    artifact: Mapping[str, Any],
    *,
    config: Mapping[str, Any],
    evidence: PromotionEvidence,
    approved_by: str,
) -> None:
    """Require the independent Stage-4 artifact plus explicit human approval.

    This deliberately does not accept a caller-authored dict of counts.  The
    typed object is necessary but not sufficient: Stage 4 does not yet expose a
    verifier that binds its discovery set, future event IDs, and metric values
    to one verified ledger/hash chain. Until that binding exists, promotion is
    intentionally unavailable rather than trusting forgeable inputs.
    """
    if not isinstance(evidence, PromotionEvidence):
        raise LearningStateError("promotion requires a typed Stage-4 PromotionEvidence artifact")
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
    if evidence.hypothesis_id != str(artifact.get("id") or ""):
        failures.append("hypothesis_id")
    if evidence.graded_observations < req["min_independent_trades"]:
        failures.append("graded_observations")
    if evidence.independent_blocks < req["min_validation_cycles"]:
        failures.append("independent_blocks")
    if evidence.coverage * 100.0 + 1e-12 < req["min_ledger_coverage_pct"]:
        failures.append("coverage")
    if req["require_operator_approval"]:
        if not str(approved_by or "").strip():
            failures.append("approved_by")
        elif _is_model_authority(approved_by):
            failures.append("approved_by_must_be_human")
    if (artifact.get("artifact_type") != "weight_candidate"
            and artifact.get("stats_source") != "ledger"):
        failures.append("ledger_grounded_provenance")
    if req["require_same_dna"]:
        source = artifact.get("source_dna_id")
        if not source or source != dna_fingerprint(config):
            failures.append("same_dna")
    # A PromotionEvidence dataclass can still be constructed by a caller. The
    # current Stage-4 contract validates its internal chronology/statistics but
    # does not prove those rows came from the append-only evaluation ledger.
    # Keep PROMOTED inert until Stage 4 supplies a ledger-bound provenance
    # artifact and verifier; do not silently grow a second verifier here.
    failures.append("ledger_bound_stage4_provenance_unavailable")
    if failures:
        raise LearningStateError("promotion criteria not met: " + ", ".join(failures))


def transition_record(
    record: Mapping[str, Any],
    target: LearningState | str,
    *,
    actor: str,
    reason: str,
    config: Mapping[str, Any] | None = None,
    evidence: Mapping[str, Any] | PromotionEvidence | None = None,
    approved_by: str | None = None,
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
        if config is None or evidence is None:
            raise LearningStateError("promotion requires config and validation evidence")
        validate_promotion_evidence(
            record,
            config=config,
            evidence=evidence,
            approved_by=str(approved_by or ""),
        )
    stamp = now or utc_now()
    updated = deepcopy(dict(record))
    updated["state"] = target_state.value
    updated["updated_at"] = stamp
    history = list(updated.get("state_history") or [])
    serialized_evidence: dict[str, Any]
    if isinstance(evidence, PromotionEvidence):
        serialized_evidence = {
            "promotion_evidence": asdict(evidence),
            "approved_by": str(approved_by or ""),
        }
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


def observation_is_live(
    observation: Mapping[str, Any],
    *,
    target_dna_id: str | None = None,
    allow_cross_dna: bool = False,
) -> bool:
    if observation_state(observation) is not LearningState.PROMOTED:
        return False
    # A state string in a mutable JSON file is not promotion proof. Until Stage
    # 4 can verify a ledger-bound promotion event, no observation is authorized
    # to influence a prompt — even if someone hand-edits it to PROMOTED.
    return False


def transition_observation(
    portfolio_id: str,
    observation_id: str,
    target: LearningState | str,
    *,
    actor: str,
    reason: str,
    evidence: Mapping[str, Any] | PromotionEvidence | None = None,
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
        transitioned = transition_record(
            observations[index], target, actor=actor, reason=reason,
            config=config, evidence=evidence, approved_by=approved_by, now=now,
        )
        observations[index] = transitioned
        updated_payload = dict(payload)
        updated_payload["observations"] = observations
        updated_payload["updated"] = now or utc_now()
        _atomic_write_json(obs_path, updated_payload)
        return transitioned
