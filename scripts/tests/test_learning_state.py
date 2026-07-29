"""Governed learning must never silently become live portfolio policy."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import pandas as pd

from learning_state import (
    LearningState,
    LearningStateError,
    dna_fingerprint,
    ensure_weight_baseline,
    observation_is_live,
    read_weight_candidates,
    record_weight_candidate,
    transition_observation,
    transition_record,
)
from migrate_learning_state import migrate_learning_state
from factor_learning import FactorLearner, WeightSuggestion
from promotion_evidence import (
    EvidenceStatus,
    FrozenHypothesis,
    PromotionObservation,
    assess_promotion,
)


WEIGHTS = {
    "price_momentum": 0.25,
    "earnings_growth": 0.15,
    "quality": 0.15,
    "volume": 0.10,
    "volatility": 0.15,
    "value_timing": 0.20,
}


def _config(dna: str = "patient compounders") -> dict:
    return {
        "strategy_dna": dna,
        "scoring": {"default_weights": dict(WEIGHTS)},
        "learning": {
            "mode": "shadow",
            "cross_dna_transfer": False,
            "promotion": {
                "min_independent_trades": 30,
                "min_validation_cycles": 3,
                "min_ledger_coverage_pct": 95.0,
                "require_same_dna": True,
                "require_operator_approval": True,
            },
        },
    }


def _evidence(hypothesis_id: str = "o1", **overrides):
    frozen = FrozenHypothesis(
        hypothesis_id=hypothesis_id,
        frozen_at="2026-01-01T00:00:00Z",
        metric="excess_return",
        discovery_observation_ids=("discovery-observation",),
        discovery_trace_ids=("discovery-trace",),
        discovery_proposal_ids=("discovery-proposal",),
    )
    observations = [
        PromotionObservation(
            observation_id=f"future-{index}",
            trace_id=f"trace-{index}",
            proposal_id=f"proposal-{index}",
            decision_at=f"2026-01-{2 + index // 2:02d}T14:30:00Z",
            outcome_at=f"2026-01-{2 + index // 2:02d}T21:00:00Z",
            block_id=f"block-{index // 3}",
            value=1.0,
        )
        for index in range(30)
    ]
    evidence = assess_promotion(frozen, observations, resamples=300)
    assert evidence.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value
    return replace(evidence, **overrides)


def test_baseline_is_write_once_even_if_live_weights_later_change(tmp_path):
    first = ensure_weight_baseline("p1", WEIGHTS, root=tmp_path, now="2026-01-01Z")
    changed = dict(WEIGHTS)
    changed["price_momentum"] = 0.20
    changed["value_timing"] = 0.25
    second = ensure_weight_baseline("p1", changed, root=tmp_path, now="2026-02-01Z")

    assert first == second
    assert second["weights"] == WEIGHTS


def test_weight_candidate_is_shadow_and_deduplicated(tmp_path):
    proposed = dict(WEIGHTS)
    proposed["price_momentum"] = 0.20
    proposed["value_timing"] = 0.25
    one = record_weight_candidate(
        "p1", current_weights=WEIGHTS, proposed_weights=proposed,
        algorithm="test", input_ids=["b2", "b1"], n_closed_trades=2,
        dna_id="dna-one", root=tmp_path, now="2026-01-01Z",
    )
    two = record_weight_candidate(
        "p1", current_weights=WEIGHTS, proposed_weights=proposed,
        algorithm="test", input_ids=["b1", "b2"], n_closed_trades=2,
        dna_id="dna-one", root=tmp_path, now="2026-01-02Z",
    )

    assert one["id"] == two["id"]
    assert one["state"] == LearningState.SHADOW.value
    assert len(read_weight_candidates("p1", root=tmp_path)) == 1


def test_legacy_factor_learner_cannot_mutate_live_config(tmp_path, monkeypatch):
    import factor_learning as fl

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pdir = tmp_path / "portfolios" / "p1"
    pdir.mkdir(parents=True)
    config = _config()
    before = (json.dumps(config, indent=2) + "\n").encode()
    (pdir / "config.json").write_bytes(before)
    monkeypatch.setattr(fl, "load_config_from_files", lambda portfolio_id: json.loads(before))

    learner = FactorLearner.__new__(FactorLearner)
    learner.portfolio_id = "p1"
    learner.post_mortems_df = pd.DataFrame([{"transaction_id": "sell-1"}])
    learner.suggest_weight_adjustments = lambda current_regime=None: [WeightSuggestion(
        factor="price_momentum", current_weight=.25, suggested_weight=.20,
        change_pct=-5.0, reason="test", confidence="HIGH",
    )]

    assert learner.apply_weight_adjustments("p1") is True
    assert (pdir / "config.json").read_bytes() == before
    candidate = read_weight_candidates("p1", root=tmp_path)[0]
    assert candidate["state"] == "SHADOW"
    assert candidate["algorithm"] == "factor_learning_legacy"


def test_model_cannot_transition_its_own_hypothesis():
    item = {"id": "o1", "state": "SHADOW"}
    with pytest.raises(LearningStateError, match="model output"):
        transition_record(
            item, LearningState.VALIDATING,
            actor="reflection", reason="I think it works",
        )


def test_state_machine_is_explicit_retained_and_reversible_while_promotion_is_inert():
    cfg = _config()
    item = {
        "id": "o1", "state": "QUARANTINED", "stats_source": "ledger",
        "source_dna_id": dna_fingerprint(cfg),
    }
    shadow = transition_record(item, "SHADOW", actor="operator", reason="reviewed")
    validating = transition_record(shadow, "VALIDATING", actor="operator", reason="begin OOS")
    with pytest.raises(LearningStateError, match="ledger_bound_stage4"):
        transition_record(
            validating, "PROMOTED", actor="operator", reason="criteria passed",
            config=cfg, evidence=_evidence(), approved_by="operator:greg",
        )
    retired = transition_record(validating, "RETIRED", actor="operator", reason="edge decayed")
    revived = transition_record(retired, "SHADOW", actor="operator", reason="re-test")

    assert [h["to"] for h in revived["state_history"]] == [
        "SHADOW", "VALIDATING", "RETIRED", "SHADOW",
    ]
    assert revived["id"] == "o1"


@pytest.mark.parametrize(
    "evidence,approved_by",
    [
        (_evidence(graded_observations=29), "operator:greg"),
        (_evidence(independent_blocks=2), "operator:greg"),
        (_evidence(coverage=.949), "operator:greg"),
        (_evidence(independent_future_sample=False), "operator:greg"),
        (_evidence(auto_promote=True), "operator:greg"),
        (_evidence(status=EvidenceStatus.EFFECT_NOT_ESTABLISHED.value), "operator:greg"),
        (_evidence(hypothesis_id="wrong"), "operator:greg"),
        (_evidence(), "model:opus"),
        (_evidence(), ""),
    ],
)
def test_promotion_fails_closed_until_every_criterion_passes(evidence, approved_by):
    cfg = _config()
    item = {
        "id": "o1", "state": "VALIDATING", "stats_source": "ledger",
        "source_dna_id": dna_fingerprint(cfg),
    }
    with pytest.raises(LearningStateError, match="promotion criteria"):
        transition_record(
            item, "PROMOTED", actor="operator", reason="try",
            config=cfg, evidence=evidence, approved_by=approved_by,
        )


def test_caller_authored_count_dict_cannot_impersonate_stage4_evidence():
    cfg = _config()
    item = {
        "id": "o1", "state": "VALIDATING", "stats_source": "ledger",
        "source_dna_id": dna_fingerprint(cfg),
    }
    with pytest.raises(LearningStateError, match="typed Stage-4"):
        transition_record(
            item, "PROMOTED", actor="operator", reason="try",
            config=cfg,
            evidence={
                "status": "ELIGIBLE_FOR_HUMAN_REVIEW",
                "graded_observations": 999,
                "coverage": 1.0,
                "independent_future_sample": True,
                "auto_promote": False,
            },
            approved_by="operator:greg",
        )


def test_even_typed_stage4_evidence_is_not_promotable_until_ledger_bound():
    cfg = _config()
    item = {
        "id": "o1", "state": "VALIDATING", "stats_source": "ledger",
        "source_dna_id": dna_fingerprint(cfg),
    }
    with pytest.raises(LearningStateError, match="ledger_bound_stage4"):
        transition_record(
            item, "PROMOTED", actor="operator", reason="try",
            config=cfg, evidence=_evidence(), approved_by="operator:greg",
        )


def test_cross_dna_transfer_is_off_by_default():
    item = {
        "id": "s1", "state": "PROMOTED", "source_portfolio_id": "source",
        "source_dna_id": "dna-a", "stats_source": "ledger",
    }
    assert not observation_is_live(item, target_dna_id="dna-a")
    assert not observation_is_live(item, target_dna_id="dna-b")
    assert not observation_is_live(item, target_dna_id=None)
    assert not observation_is_live(item, target_dna_id="dna-b", allow_cross_dna=True)


def test_unverified_observation_cannot_be_promoted():
    cfg = _config()
    item = {
        "id": "o1", "state": "VALIDATING", "stats_source": "model",
        "source_dna_id": dna_fingerprint(cfg),
    }
    with pytest.raises(LearningStateError, match="ledger_grounded_provenance"):
        transition_record(
            item, "PROMOTED", actor="operator", reason="try",
            config=cfg, evidence=_evidence(), approved_by="operator:greg",
        )


def test_persisted_observation_transition_preserves_config_bytes(tmp_path):
    pdir = tmp_path / "portfolios" / "p1"
    pdir.mkdir(parents=True)
    cfg = _config()
    cfg_bytes = (json.dumps(cfg, indent=2) + "\n").encode()
    (pdir / "config.json").write_bytes(cfg_bytes)
    dna_id = dna_fingerprint(cfg)
    (pdir / "observations.json").write_text(json.dumps({"observations": [{
        "id": "o1", "state": "SHADOW", "stats_source": "ledger",
        "source_portfolio_id": "p1", "source_dna_id": dna_id,
    }]}))

    transitioned = transition_observation(
        "p1", "o1", "VALIDATING", actor="operator", reason="start test",
        root=tmp_path, now="2026-01-01Z",
    )

    assert transitioned["state"] == "VALIDATING"
    assert (pdir / "config.json").read_bytes() == cfg_bytes


def test_migration_quarantines_unverified_and_dead_sources_without_deleting(tmp_path):
    root = tmp_path
    portfolios = root / "portfolios"
    active = portfolios / "active"
    retired = portfolios / "retired"
    active.mkdir(parents=True)
    retired.mkdir(parents=True)
    (root / "portfolios.json").write_text(json.dumps({"portfolios": {
        "active": {"status": "active"},
        "retired": {"status": "retired"},
    }}))
    for pdir, dna in ((active, "active dna"), (retired, "retired dna")):
        (pdir / "config.json").write_text(json.dumps(_config(dna)))
    (active / "observations.json").write_text(json.dumps({"observations": [
        {"id": "grounded", "stats_source": "ledger", "claim": "g"},
        {"id": "legacy", "claim": "u"},
    ]}))
    (retired / "observations.json").write_text(json.dumps({"observations": [
        {"id": "dead", "stats_source": "ledger", "claim": "d"},
    ]}))
    (root / "shared_observations.json").write_text(json.dumps({"observations": [
        {"id": "orphan", "stats_source": "ledger", "portfolios": ["deleted"]},
    ]}))
    config_bytes = {p: p.read_bytes() for p in (active / "config.json", retired / "config.json")}

    dry = migrate_learning_state(root, write=False, now="2026-01-01Z")
    assert dry["requires_write"] is True
    assert not (active / "learning").exists()

    report = migrate_learning_state(root, write=True, now="2026-01-01Z")
    assert report["states"]["SHADOW"] == 1
    assert report["states"]["QUARANTINED"] == 3
    active_obs = json.loads((active / "observations.json").read_text())["observations"]
    assert {o["id"]: o["state"] for o in active_obs} == {
        "grounded": "SHADOW", "legacy": "QUARANTINED",
    }
    retired_obs = json.loads((retired / "observations.json").read_text())["observations"]
    assert retired_obs[0]["state"] == "QUARANTINED"
    shared = json.loads((root / "shared_observations.json").read_text())["observations"]
    assert shared[0]["state"] == "QUARANTINED"
    assert len(active_obs) == 2 and len(retired_obs) == 1 and len(shared) == 1
    for path, before in config_bytes.items():
        assert path.read_bytes() == before
    assert (active / "learning" / "baseline_weights.json").exists()
    assert migrate_learning_state(root, write=False, now="2026-01-02Z")["requires_write"] is False
