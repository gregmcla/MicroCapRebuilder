"""Governed learning must never silently become live portfolio policy."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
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
    validate_promotion_evidence,
)
from migrate_learning_state import migrate_learning_state
from factor_learning import FactorLearner, WeightSuggestion
from promotion_evidence import (
    EvidenceStatus,
    build_ledger_bound_promotion_evidence,
    freeze_hypothesis_from_ledger,
)
from evaluation_ledger import (
    Cohort,
    EventDraft,
    EventType,
    append_event,
    append_events,
    cohort_snapshot,
    read_events,
)


WEIGHTS = {
    "price_momentum": 0.25,
    "earnings_growth": 0.15,
    "quality": 0.15,
    "volume": 0.10,
    "volatility": 0.15,
    "value_timing": 0.20,
}


def _config(
    dna: str = "patient compounders",
    *,
    min_independent_trades: int = 30,
    min_validation_cycles: int = 3,
) -> dict:
    return {
        "strategy_dna": dna,
        "scoring": {"default_weights": dict(WEIGHTS)},
        "learning": {
            "mode": "shadow",
            "cross_dna_transfer": False,
            "promotion": {
                "min_independent_trades": min_independent_trades,
                "min_validation_cycles": min_validation_cycles,
                "min_ledger_coverage_pct": 95.0,
                "require_same_dna": True,
                "require_operator_approval": True,
            },
        },
    }


def _cohort(portfolio_id, trace_id, decision_date, cohort, members):
    return cohort_snapshot(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=cohort,
        decision_session_date=decision_date,
        members=members,
        occurred_at=f"{decision_date}T14:00:00+00:00",
        source="test",
        event_id=f"{trace_id}:cohort:{cohort.value}",
    )


def _append_closed_observation(path, portfolio_id, index, decision_date, *, value=2.0):
    trace_id = f"trace-{portfolio_id}-{index}"
    occurred_at = f"{decision_date}T14:00:00+00:00"
    candidate_id = f"{trace_id}:candidate:ABC"
    member = {"member_id": candidate_id, "symbol": "ABC", "weight": 1.0}
    append_events(
        [
            EventDraft(portfolio_id, trace_id, EventType.CYCLE_OPENED,
                       {"decision_session_date": decision_date, "analyze_mode": "test"},
                       occurred_at=occurred_at, source="test", event_id=f"{trace_id}:open"),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.HOLDINGS, []),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.CASH, [
                {"member_id": f"{trace_id}:cash", "symbol": "CASH", "weight": 1.0}
            ]),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.BENCHMARK, [
                {"member_id": f"{trace_id}:spy", "symbol": "SPY", "weight": 1.0}
            ]),
            EventDraft(portfolio_id, trace_id, EventType.BOARD_CAPTURED,
                       {"expected_count": 1, "complete": True,
                        "candidates": [{"candidate_id": candidate_id, "ticker": "ABC"}]},
                       occurred_at=occurred_at, source="test", event_id=f"{trace_id}:board"),
            EventDraft(portfolio_id, trace_id, EventType.GATES_EVALUATED,
                       {"input_count": 1, "survivor_count": 1,
                        "outcomes": [{"candidate_id": candidate_id, "passed": True,
                                      "reason_codes": []}]},
                       occurred_at=occurred_at, source="test", event_id=f"{trace_id}:gates"),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.FULL_BOARD, [member]),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.GATE_SURVIVORS, [member]),
            EventDraft(portfolio_id, trace_id, EventType.MENU_PRESENTED,
                       {"members": [member]}, occurred_at=occurred_at, source="test",
                       event_id=f"{trace_id}:menu"),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.PRESENTED_MENU, [member]),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.MODEL_PROPOSED, []),
            _cohort(portfolio_id, trace_id, decision_date, Cohort.VALIDATOR_ACCEPTED, []),
            EventDraft(portfolio_id, trace_id, EventType.CYCLE_CLOSED,
                       {"disposition": "INTENTIONAL_HOLD", "decision_origin": "ai_model"},
                       occurred_at=occurred_at, source="test", event_id=f"{trace_id}:closed"),
        ],
        path,
    )
    logical_id = f"logical-{portfolio_id}-{index}"
    return append_event(
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.COUNTERFACTUAL_OUTCOME,
            occurred_at=(datetime.fromisoformat(decision_date) + timedelta(days=3))
            .replace(tzinfo=timezone.utc).isoformat(),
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


def _bound_fixture(root, portfolio_id="p1", hypothesis_id="o1", count=10):
    ledger = root / "portfolios" / portfolio_id / "evaluation" / "ledger.jsonl"
    discovery = _append_closed_observation(
        ledger, portfolio_id, 0, "2026-06-01", value=1.0
    )
    append_event(
        freeze_hypothesis_from_ledger(
            ledger,
            hypothesis_id=hypothesis_id,
            discovery_event_ids=[discovery.event_id],
            metric="alpha_pct",
            occurred_at="2026-07-01T00:00:00+00:00",
        ),
        ledger,
    )
    start = date(2026, 7, 6)
    for index in range(1, count + 1):
        _append_closed_observation(
            ledger,
            portfolio_id,
            index,
            (start + timedelta(days=7 * (index - 1))).isoformat(),
        )
    artifact = build_ledger_bound_promotion_evidence(
        ledger,
        hypothesis_id=hypothesis_id,
        minimum_observations=count,
        minimum_independent_blocks=count,
        resamples=300,
    )
    assert artifact.evidence.status == EvidenceStatus.ELIGIBLE_FOR_HUMAN_REVIEW.value
    return ledger, artifact


def _promotion_case(root, *, portfolio_id="p1", dna="patient compounders"):
    pdir = root / "portfolios" / portfolio_id
    pdir.mkdir(parents=True, exist_ok=True)
    config = _config(dna, min_independent_trades=10, min_validation_cycles=3)
    config_bytes = (json.dumps(config, indent=2) + "\n").encode()
    (pdir / "config.json").write_bytes(config_bytes)
    record = {
        "id": "o1",
        "state": "VALIDATING",
        "claim": "quality signal persists out of sample",
        "stats_source": "ledger",
        "source_portfolio_id": portfolio_id,
        "source_dna_id": dna_fingerprint(config),
    }
    (pdir / "observations.json").write_text(json.dumps({"observations": [record]}))
    ledger, artifact = _bound_fixture(root, portfolio_id=portfolio_id)
    return config, config_bytes, record, ledger, artifact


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


def test_state_machine_is_explicit_retained_and_reversible():
    cfg = _config()
    item = {
        "id": "o1", "state": "QUARANTINED", "stats_source": "ledger",
        "source_dna_id": dna_fingerprint(cfg),
    }
    shadow = transition_record(item, "SHADOW", actor="operator", reason="reviewed")
    validating = transition_record(shadow, "VALIDATING", actor="operator", reason="begin OOS")
    with pytest.raises(LearningStateError, match="actual desk ledger"):
        transition_record(
            validating, "PROMOTED", actor="operator", reason="criteria passed",
            config=cfg, evidence={"caller": "authored"},
        )
    retired = transition_record(validating, "RETIRED", actor="operator", reason="edge decayed")
    revived = transition_record(retired, "SHADOW", actor="operator", reason="re-test")

    assert [h["to"] for h in revived["state_history"]] == [
        "SHADOW", "VALIDATING", "RETIRED", "SHADOW",
    ]
    assert revived["id"] == "o1"


def test_verified_ledger_bound_promotion_becomes_live_without_mutating_config(tmp_path):
    config, config_bytes, _, ledger, artifact = _promotion_case(tmp_path)
    promoted = transition_observation(
        "p1",
        "o1",
        "PROMOTED",
        actor="operator:greg",
        reason="approved independent future evidence",
        evidence=artifact,
        approved_by="operator:greg",
        root=tmp_path,
        now="2026-10-01T12:00:00Z",
    )

    assert promoted["state"] == "PROMOTED"
    assert (tmp_path / "portfolios" / "p1" / "config.json").read_bytes() == config_bytes
    authorization = promoted["promotion_authorization"]
    assert authorization["artifact_id"] == artifact.artifact_id
    assert authorization["decision"] == "APPROVE"
    assert authorization["approved_by"] == "operator:greg"
    assert authorization["source_dna_id"] == dna_fingerprint(config)
    approval = read_events(ledger)[-1]
    assert approval.event_type == EventType.PROMOTION_EVIDENCE.value
    assert approval.event_id == authorization["promotion_event_id"]
    assert approval.event_hash == authorization["promotion_event_hash"]
    assert approval.payload["bound_ledger_sequence"] == artifact.ledger_sequence
    assert approval.payload["bound_ledger_hash"] == artifact.ledger_hash
    assert observation_is_live(
        promoted,
        target_dna_id=dna_fingerprint(config),
        root=tmp_path,
    )


@pytest.mark.parametrize("approved_by", ["", "model:opus", "claude", "reflection:pm"])
def test_promotion_requires_explicit_non_model_operator_approval(tmp_path, approved_by):
    _, _, _, ledger, artifact = _promotion_case(tmp_path)
    before_count = len(read_events(ledger))
    with pytest.raises(LearningStateError, match="approved_by"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by=approved_by, root=tmp_path,
        )
    assert len(read_events(ledger)) == before_count


def test_configured_sample_floor_is_rechecked_after_ledger_verification(tmp_path):
    config, _, _, ledger, artifact = _promotion_case(tmp_path)
    config["learning"]["promotion"]["min_independent_trades"] = 30
    (tmp_path / "portfolios" / "p1" / "config.json").write_text(json.dumps(config))
    before_count = len(read_events(ledger))
    with pytest.raises(LearningStateError, match="graded_observations"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by="operator:greg", root=tmp_path,
        )
    assert len(read_events(ledger)) == before_count


def test_forged_artifact_wrong_desk_wrong_dna_and_wrong_hypothesis_fail_closed(tmp_path):
    _, _, _, ledger, artifact = _promotion_case(tmp_path)
    before_count = len(read_events(ledger))
    forged = replace(
        artifact,
        evidence=replace(artifact.evidence, minimum_effect=-999.0),
    )
    with pytest.raises(LearningStateError, match="does not reproduce"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=forged, approved_by="operator:greg", root=tmp_path,
        )

    _, _, _, _, other_desk_artifact = _promotion_case(
        tmp_path, portfolio_id="p2", dna="other desk dna"
    )
    with pytest.raises(LearningStateError, match="ledger"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=other_desk_artifact, approved_by="operator:greg", root=tmp_path,
        )

    p1_config = json.loads(
        (tmp_path / "portfolios" / "p1" / "config.json").read_text()
    )
    payload = json.loads(
        (tmp_path / "portfolios" / "p1" / "observations.json").read_text()
    )
    payload["observations"][0]["source_dna_id"] = "dna-forged"
    (tmp_path / "portfolios" / "p1" / "observations.json").write_text(json.dumps(payload))
    with pytest.raises(LearningStateError, match="same_dna"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by="operator:greg", root=tmp_path,
        )

    payload["observations"][0]["source_dna_id"] = dna_fingerprint(p1_config)
    payload["observations"][0]["id"] = "different-hypothesis"
    (tmp_path / "portfolios" / "p1" / "observations.json").write_text(json.dumps(payload))
    with pytest.raises(LearningStateError, match="hypothesis"):
        transition_observation(
            "p1", "different-hypothesis", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by="operator:greg", root=tmp_path,
        )
    assert len(read_events(ledger)) == before_count


def test_illegal_promotion_jump_cannot_leave_an_approval_event(tmp_path):
    _, _, _, ledger, artifact = _promotion_case(tmp_path)
    payload = json.loads(
        (tmp_path / "portfolios" / "p1" / "observations.json").read_text()
    )
    payload["observations"][0]["state"] = "SHADOW"
    (tmp_path / "portfolios" / "p1" / "observations.json").write_text(json.dumps(payload))
    before_count = len(read_events(ledger))
    with pytest.raises(LearningStateError, match="illegal learning transition"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by="operator:greg", root=tmp_path,
        )
    assert len(read_events(ledger)) == before_count


def test_live_authorization_rechecks_mutable_record_and_immutable_approval(tmp_path):
    config, _, _, ledger, artifact = _promotion_case(tmp_path)
    promoted = transition_observation(
        "p1", "o1", "PROMOTED", actor="operator", reason="approved",
        evidence=artifact, approved_by="operator:greg", root=tmp_path,
    )
    dna_id = dna_fingerprint(config)
    assert observation_is_live(promoted, target_dna_id=dna_id, root=tmp_path)

    changed_claim = dict(promoted, claim="hand-edited after approval")
    assert not observation_is_live(changed_claim, target_dna_id=dna_id, root=tmp_path)
    changed_auth = json.loads(json.dumps(promoted))
    changed_auth["promotion_authorization"]["approved_by"] = "operator:mallory"
    assert not observation_is_live(changed_auth, target_dna_id=dna_id, root=tmp_path)

    # Removing the immutable approval event leaves the bound evidence prefix
    # valid, but authority still vanishes because both facts are required.
    lines = ledger.read_text().splitlines()
    ledger.write_text("\n".join(lines[:-1]) + "\n")
    assert not observation_is_live(promoted, target_dna_id=dna_id, root=tmp_path)


def test_weight_candidate_provenance_does_not_require_stats_source(tmp_path):
    config, _, _, ledger, artifact = _promotion_case(tmp_path)
    candidate = {
        "id": "o1",
        "artifact_type": "weight_candidate",
        "state": "VALIDATING",
        "portfolio_id": "p1",
        "source_dna_id": dna_fingerprint(config),
    }
    authorization, event = validate_promotion_evidence(
        candidate,
        portfolio_id="p1",
        config=config,
        evidence=artifact,
        approved_by="operator:greg",
        ledger=ledger,
    )
    assert authorization["promotion_event_id"] == event.event_id


def test_cross_dna_transfer_is_off_by_default():
    item = {
        "id": "s1", "state": "PROMOTED", "source_portfolio_id": "source",
        "source_dna_id": "dna-a", "stats_source": "ledger",
    }
    assert not observation_is_live(item, target_dna_id="dna-a")
    assert not observation_is_live(item, target_dna_id="dna-b")
    assert not observation_is_live(item, target_dna_id=None)
    assert not observation_is_live(item, target_dna_id="dna-b", allow_cross_dna=True)


def test_non_weight_observation_still_requires_ledger_stats_source(tmp_path):
    _, _, _, ledger, artifact = _promotion_case(tmp_path)
    payload = json.loads(
        (tmp_path / "portfolios" / "p1" / "observations.json").read_text()
    )
    payload["observations"][0]["stats_source"] = "model"
    (tmp_path / "portfolios" / "p1" / "observations.json").write_text(json.dumps(payload))
    before_count = len(read_events(ledger))
    with pytest.raises(LearningStateError, match="ledger_grounded_provenance"):
        transition_observation(
            "p1", "o1", "PROMOTED", actor="operator", reason="try",
            evidence=artifact, approved_by="operator:greg", root=tmp_path,
        )
    assert len(read_events(ledger)) == before_count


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


def test_cleared_promoted_lesson_stays_dead_until_a_person_moves_it_back(tmp_path, monkeypatch):
    """Clear Memory moves approved lessons too. The ledger keeps the approval
    event, so this proves that event alone can never bring the lesson back."""
    import analysis_service
    import memory_clear
    import portfolio_journal
    from reflection import format_observations_block, read_observations

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(analysis_service, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    config, _, _, ledger, artifact = _promotion_case(tmp_path)
    transition_observation(
        "p1", "o1", "PROMOTED", actor="operator:greg", reason="approved",
        evidence=artifact, approved_by="operator:greg", root=tmp_path,
        now="2026-10-01T12:00:00Z",
    )
    dna_id = dna_fingerprint(config)
    claim = "quality signal persists out of sample"

    def prompt_block():
        return format_observations_block(read_observations("p1"), regime=None, target_dna_id=dna_id)

    assert claim in prompt_block(), "control: this record really is live"
    pdir = tmp_path / "portfolios" / "p1"
    before_ledger = ledger.read_bytes()
    before_lessons = (pdir / "observations.json").read_bytes()

    record = memory_clear.clear_memory("p1", lessons=True)

    assert record["counts"] == {"lessons": 1, "lessons_approved": 1}
    archived = pdir / record["archive"] / "observations.json"
    assert archived.read_bytes() == before_lessons, "moved verbatim, still marked PROMOTED"
    assert ledger.read_bytes() == before_ledger, "the approval event stays in the ledger"
    assert read_events(ledger, verify=True)[-1].event_type == EventType.PROMOTION_EVIDENCE.value
    assert read_observations("p1") == [] and prompt_block() == ""
    with pytest.raises(LearningStateError):
        transition_observation(
            "p1", "o1", "RETIRED", actor="operator:greg", reason="gone", root=tmp_path)

    # Migration, the one job that walks every desk's lessons, cannot see the archive.
    migrate_learning_state(tmp_path, write=True)
    assert not (pdir / "observations.json").exists()
    assert archived.read_bytes() == before_lessons

    # The same id again, or a bare PROMOTED label, has no authority.
    for state in ("SHADOW", "PROMOTED"):
        (pdir / "observations.json").write_text(json.dumps({"observations": [{
            "id": "o1", "state": state, "claim": claim, "stats_source": "ledger",
            "source_portfolio_id": "p1", "source_dna_id": dna_id,
        }]}))
        assert prompt_block() == ""

    # Undo: a person moves the file back, and it passes the ledger checks as before.
    archived.replace(pdir / "observations.json")
    assert claim in prompt_block()
