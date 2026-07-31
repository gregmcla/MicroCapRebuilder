"""
Operator decision persistence (Control Room Stage 1, task 1.5).

The `.decisions{suffix}.json` sidecar rides next to the pending slot and
remembers the operator's tri-state (accept / reject-with-reason / undecided)
across page reloads and API restarts — market-closed decisions persist until
commit (spec §3). It is scoped to one slot generation via trace_id: a new
analyze supersedes it; an execute consume clears it.
"""
import json

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _action(ticker: str, proposal_id: str, action: str = "BUY") -> dict:
    return {
        "original": {
            "action_type": action, "ticker": ticker, "shares": 10,
            "price": 100.0, "stop_loss": 90.0, "take_profit": 120.0,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _write_slot(sp, trace_id: str, actions: list[dict], mode: str = "full") -> None:
    import analysis_service
    analysis_service.slot_path(sp.portfolio_id, mode).write_text(json.dumps({
        "trace_id": trace_id,
        "approved": actions,
        "modified": [],
        "vetoed": [],
        "timestamp": "2026-07-30T09:00:00",
        "ai_mode": "claude",
    }))


def _seeded(seed_portfolio):
    sp = seed_portfolio(starting_capital=10_000.0)
    _write_slot(sp, "trace-1", [_action("AAPL", "p1"),
                                _action("MSFT", "p2", "SELL")])
    return sp


def test_record_read_roundtrip_and_merge(seed_portfolio):
    import analysis_service

    sp = _seeded(seed_portfolio)

    out = analysis_service.record_decisions(
        sp.portfolio_id, {"p1": {"decision": "accept"}})
    assert out["trace_id"] == "trace-1"
    assert out["decisions"] == {"p1": {"decision": "accept"}}
    assert out["updated_at"]

    # Second write merges rather than replacing.
    analysis_service.record_decisions(
        sp.portfolio_id,
        {"p2": {"decision": "reject", "reason_code": "SIZE", "note": "too big"}},
    )
    read = analysis_service.read_decisions(sp.portfolio_id)
    assert read["trace_id"] == "trace-1"
    assert read["decisions"] == {
        "p1": {"decision": "accept"},
        "p2": {"decision": "reject", "reason_code": "SIZE", "note": "too big"},
    }

    # Sidecar is durable, valid JSON on disk (atomic tmp+replace write).
    sidecar = analysis_service.decisions_path(sp.portfolio_id)
    doc = json.loads(sidecar.read_text())
    assert doc["trace_id"] == "trace-1"
    assert "updated_at" in doc


def test_decision_null_deletes_the_key(seed_portfolio):
    import analysis_service

    sp = _seeded(seed_portfolio)
    analysis_service.record_decisions(sp.portfolio_id, {
        "p1": {"decision": "accept"}, "p2": {"decision": "accept"}})

    analysis_service.record_decisions(sp.portfolio_id, {"p1": {"decision": None}})
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {
        "p2": {"decision": "accept"},
    }

    # A bare null entry deletes too.
    analysis_service.record_decisions(sp.portfolio_id, {"p2": None})
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {}


def test_reject_requires_a_valid_reason_code(seed_portfolio):
    import analysis_service

    sp = _seeded(seed_portfolio)
    with pytest.raises(ValueError, match="reason_code"):
        analysis_service.record_decisions(
            sp.portfolio_id, {"p1": {"decision": "reject"}})
    with pytest.raises(ValueError, match="reason_code"):
        analysis_service.record_decisions(
            sp.portfolio_id,
            {"p1": {"decision": "reject", "reason_code": "NOT_A_REASON"}})
    # Nothing was persisted by the failed writes.
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {}


def test_unknown_proposal_id_and_missing_slot_fail(seed_portfolio):
    import analysis_service

    sp = _seeded(seed_portfolio)
    with pytest.raises(ValueError, match="not present"):
        analysis_service.record_decisions(
            sp.portfolio_id, {"p-nope": {"decision": "accept"}})

    bare = seed_portfolio(starting_capital=10_000.0)
    with pytest.raises(analysis_service.NoAnalysisToExecute):
        analysis_service.record_decisions(
            bare.portfolio_id, {"p1": {"decision": "accept"}})
    # GET with no slot is an empty, well-formed answer — not an error.
    assert analysis_service.read_decisions(bare.portfolio_id) == {
        "trace_id": None, "decisions": {}}


def test_stale_trace_id_is_replaced_on_new_slot(seed_portfolio):
    import analysis_service

    sp = _seeded(seed_portfolio)
    analysis_service.record_decisions(
        sp.portfolio_id, {"p1": {"decision": "accept"}})

    # A newer analyze lands: same proposal ids, new trace generation.
    _write_slot(sp, "trace-2", [_action("AAPL", "p1")])

    read = analysis_service.read_decisions(sp.portfolio_id)
    assert read["trace_id"] == "trace-2"
    assert read["decisions"] == {}, "stale decisions must not leak across slots"

    # A write against the new slot starts fresh rather than merging stale keys.
    out = analysis_service.record_decisions(
        sp.portfolio_id, {"p1": {"decision": "reject", "reason_code": "TIMING"}})
    assert out["trace_id"] == "trace-2"
    assert out["decisions"] == {"p1": {"decision": "reject", "reason_code": "TIMING"}}


def test_cleared_when_execute_consumes_the_slot(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = _seeded(seed_portfolio)
    analysis_service.record_decisions(
        sp.portfolio_id, {"p1": {"decision": "accept"}})
    assert analysis_service.decisions_path(sp.portfolio_id).exists()

    monkeypatch.setattr(unified_analysis, "execute_approved_actions",
                        lambda *a, **k: {"executed": 1})
    analysis_service.execute_slot(sp.portfolio_id,
                                  selected_proposal_ids=["p1", "p2"])

    assert not analysis_service.decisions_path(sp.portfolio_id).exists(), (
        "sidecar must be cleared when the slot is consumed"
    )
    assert analysis_service.read_decisions(sp.portfolio_id) == {
        "trace_id": None, "decisions": {}}


def test_kept_when_execute_is_blocked_and_slot_restored(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = _seeded(seed_portfolio)
    analysis_service.record_decisions(
        sp.portfolio_id, {"p1": {"decision": "accept"}})

    monkeypatch.setattr(
        unified_analysis, "execute_approved_actions",
        lambda *a, **k: {"executed": 0, "blocked": True,
                         "market_status": "CLOSED", "message": "blocked"},
    )
    analysis_service.execute_slot(sp.portfolio_id,
                                  selected_proposal_ids=["p1", "p2"])

    assert analysis_service.slot_path(sp.portfolio_id).exists(), "slot restored"
    assert analysis_service.read_decisions(sp.portfolio_id)["decisions"] == {
        "p1": {"decision": "accept"},
    }, "a blocked execute must not discard the operator's decisions"


def test_api_roundtrip_and_validation(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app

    sp = _seeded(seed_portfolio)
    client = TestClient(app)
    base = f"/api/{sp.portfolio_id}/analyze/decisions"

    r = client.post(base, json={"decisions": {
        "p1": {"decision": "accept"},
        "p2": {"decision": "reject", "reason_code": "DATA_DOUBT",
               "note": "stale quote"},
    }})
    assert r.status_code == 200
    assert r.json()["trace_id"] == "trace-1"

    r = client.get(base)
    assert r.status_code == 200
    assert r.json()["decisions"]["p2"]["reason_code"] == "DATA_DOUBT"

    # reject without reason → 400; unknown id → 400.
    r = client.post(base, json={"decisions": {"p1": {"decision": "reject"}}})
    assert r.status_code == 400
    r = client.post(base, json={"decisions": {"nope": {"decision": "accept"}}})
    assert r.status_code == 400
