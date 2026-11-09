"""Trade Review "Pass" and "Discard Run".

Pass: a proposal turned down privately. Not executed, recorded for the operator
(`dropped_at="operator_passed"`), and the PM is never told: it must not reach
the OPERATOR VETOES block or the cycle's journal reconciliation. Reject keeps
its sentinel (`user_unchecked`) and keeps reaching the PM.

Discard Run: the whole waiting batch is thrown away. Nothing executes, the
batch is archived and marked (never deleted), and the PM's journal draft is not
committed, so a later prompt cannot present its intended trades as done.
"""
import json

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _action(ticker: str, proposal_id: str, shares: int, price: float, stop: float) -> dict:
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": stop, "take_profit": price * 1.5,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _seed(sp, trace_id: str = "trace-pass", extra: dict | None = None) -> None:
    import analysis_service

    slot = {
        "trace_id": trace_id,
        "approved": [
            _action("AAPL", "p-buy-aapl", 10, 100.0, 99.0),
            _action("MSFT", "p-buy-msft", 10, 200.0, 198.0),
            _action("NVDA", "p-buy-nvda", 5, 300.0, 297.0),
        ],
        "modified": [],
        "vetoed": [],
        "timestamp": "2026-07-30T09:00:00",
        "ai_mode": "claude",
        "pending_journal": {
            "contract": "pm-plan-v1",
            "draft": "Plan: buy AAPL, MSFT and NVDA today.",
            "claim_set": [],
        },
    }
    slot.update(extra or {})
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps(slot))
    ddir = sp.portfolio_dir / "decisions"
    ddir.mkdir(parents=True, exist_ok=True)
    (ddir / f"{trace_id}.json").write_text(json.dumps({
        "trace_id": trace_id, "portfolio_id": sp.portfolio_id,
        "portfolio_name": sp.portfolio_id, "analyze_mode": "full",
        "branch": "ai_driven", "started_at": "2026-07-30T09:00:00",
        "completed_at": "2026-07-30T09:01:00", "duration_ms": 1000,
        "final_summary": {}, "config_snapshot": {}, "steps": [],
        "execute_step": None,
    }))


# ── Pass: the decisions sidecar ──────────────────────────────────────────────


def test_pass_is_a_decision_that_needs_no_reason(seed_portfolio):
    import analysis_service

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    doc = analysis_service.record_decisions(
        sp.portfolio_id, {"p-buy-msft": {"decision": "pass"}})
    assert doc["decisions"] == {"p-buy-msft": {"decision": "pass"}}
    # A reject still requires one.
    with pytest.raises(ValueError, match="reason_code"):
        analysis_service.record_decisions(
            sp.portfolio_id, {"p-buy-msft": {"decision": "reject"}})


# ── Pass: execute ────────────────────────────────────────────────────────────


def test_passed_proposals_are_flagged_and_rejects_are_not(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    captured = {}

    def fake_execute(result, **kwargs):
        captured["declined"] = kwargs["user_rejected_proposals"]
        return {"executed": 1}

    monkeypatch.setattr(unified_analysis, "execute_approved_actions", fake_execute)
    analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=["p-buy-aapl"],
        rejected=[{"proposal_id": "p-buy-msft", "reason_code": "SIZE"}],
        passed=["p-buy-nvda"],
    )
    by_id = {r["proposal_id"]: r for r in captured["declined"]}
    assert set(by_id) == {"p-buy-msft", "p-buy-nvda"}
    assert by_id["p-buy-nvda"]["operator_pass"] is True
    assert "operator_pass" not in by_id["p-buy-msft"]
    assert by_id["p-buy-msft"]["reason_code"] == "SIZE"


def test_passed_validation_fails_closed(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    called = []
    monkeypatch.setattr(unified_analysis, "execute_approved_actions",
                        lambda *a, **k: called.append(1) or {"executed": 0})
    slot = analysis_service.slot_path(sp.portfolio_id)

    with pytest.raises(ValueError, match="disjoint"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
            passed=["p-buy-aapl"])
    with pytest.raises(ValueError, match="both rejected and passed"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
            rejected=[{"proposal_id": "p-buy-msft", "reason_code": "SIZE"}],
            passed=["p-buy-msft"])
    with pytest.raises(ValueError, match="selected_proposal_ids"):
        analysis_service.execute_slot(sp.portfolio_id, passed=["p-buy-msft"])
    with pytest.raises(analysis_service.ExecuteConflict, match="not present"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"], passed=["p-ghost"])
    assert slot.exists(), "failed validation must restore the slot"
    assert called == []


def test_pass_reaches_the_trace_but_never_the_pm(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """End to end through the real execute path: the pass sits in the operator's
    trace, the reject is a veto the PM is told about, and the PM-facing block
    and the journal reconciliation carry nothing about the pass."""
    from fastapi.testclient import TestClient
    from api.main import app
    from veto_feedback import recent_vetoes, format_veto_block
    import journal_finalizer

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0, "NVDA": 300.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0, "NVDA": 300.0}
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "guard_decision_drift": False},
    )
    _seed(sp)

    r = TestClient(app).post(f"/api/{sp.portfolio_id}/execute", json={
        "selected_proposal_ids": ["p-buy-aapl"],
        "rejected": [{"proposal_id": "p-buy-msft", "reason_code": "TIMING"}],
        "passed": ["p-buy-nvda"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["executed"] == 1

    trace = json.loads((sp.portfolio_dir / "decisions" / "trace-pass.json").read_text())
    drops = {d["proposal_id"]: d for d in trace["execute_step"]["drops"]}
    assert drops["p-buy-msft"]["dropped_at"] == "user_unchecked"
    assert drops["p-buy-nvda"]["dropped_at"] == "operator_passed"
    assert drops["p-buy-nvda"]["ticker"] == "NVDA"
    assert drops["p-buy-nvda"]["shares"] == 5

    vetoes = recent_vetoes(sp.portfolio_id)
    assert [v["ticker"] for v in vetoes] == ["MSFT"]
    block = format_veto_block(vetoes)
    assert "MSFT" in block
    assert "NVDA" not in block and "operator_passed" not in block

    claim_set = [
        {"proposal_id": "p-buy-msft", "ticker": "MSFT", "action_type": "BUY", "shares": 10},
        {"proposal_id": "p-buy-nvda", "ticker": "NVDA", "action_type": "BUY", "shares": 5},
    ]
    rec = journal_finalizer.build_reconciliation(claim_set, [], trace["execute_step"]["drops"])
    reasons = {n["ticker"]: n["reason"] for n in rec["not_executed"]}
    assert reasons["MSFT"] == "user_unchecked"
    assert reasons["NVDA"] == "no transaction written"


def test_every_proposal_passed_leaves_the_journal_unchanged(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """Passing everything behaves like rejecting everything: nothing executes
    and the journal keeps its prior content."""
    from fastapi.testclient import TestClient
    from api.main import app
    import portfolio_journal as pj

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0, "NVDA": 300.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0, "NVDA": 300.0}
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "guard_decision_drift": False},
    )
    _seed(sp)
    before = pj.read_journal(sp.portfolio_id)

    r = TestClient(app).post(f"/api/{sp.portfolio_id}/execute", json={
        "selected_proposal_ids": [],
        "passed": ["p-buy-aapl", "p-buy-msft", "p-buy-nvda"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["executed"] == 0
    assert pj.read_journal(sp.portfolio_id) == before


# ── Discard Run ──────────────────────────────────────────────────────────────


def test_discard_archives_marks_and_executes_nothing(seed_portfolio):
    import analysis_service
    import portfolio_journal as pj

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    analysis_service.record_decisions(
        sp.portfolio_id, {"p-buy-aapl": {"decision": "accept"}})
    journal_before = pj.read_journal(sp.portfolio_id)

    out = analysis_service.discard_slot(
        sp.portfolio_id, expected_trace_id="trace-pass")
    assert out["discarded"] is True and out["trace_id"] == "trace-pass"

    # The slot is gone, so nothing can execute, and the staged decisions too.
    assert not analysis_service.slot_path(sp.portfolio_id).exists()
    assert not analysis_service.decisions_path(sp.portfolio_id).exists()
    assert analysis_service.pending_proposals(sp.portfolio_id, "full") is None
    with pytest.raises(analysis_service.NoAnalysisToExecute):
        analysis_service.execute_slot(sp.portfolio_id)

    # History is marked, not deleted: the batch and its draft are archived.
    archived = list((sp.portfolio_dir / "discarded_runs").glob("*.json"))
    assert len(archived) == 1
    kept = json.loads(archived[0].read_text())
    assert kept["trace_id"] == "trace-pass"
    assert kept["discarded"]["at"]
    assert kept["pending_journal"]["draft"].startswith("Plan: buy AAPL")
    assert len(kept["approved"]) == 3

    # The trace says how the run ended.
    trace = json.loads((sp.portfolio_dir / "decisions" / "trace-pass.json").read_text())
    assert trace["disposition"]["state"] == "discarded"

    # The draft never reached the journal the PM reads.
    assert pj.read_journal(sp.portfolio_id) == journal_before
    assert not pj.already_committed(sp.portfolio_id, "trace-pass")


def test_discard_tells_the_pm_nothing(seed_portfolio):
    import analysis_service
    from veto_feedback import recent_vetoes, veto_block_for

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="trace-pass")
    assert recent_vetoes(sp.portfolio_id) == []
    assert veto_block_for(sp.portfolio_id) == ""


def test_discard_refuses_the_wrong_batch_a_running_execute_and_a_partial_batch(seed_portfolio):
    import analysis_service

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    slot = analysis_service.slot_path(sp.portfolio_id)

    with pytest.raises(ValueError, match="expected_trace_id"):
        analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="")
    with pytest.raises(analysis_service.ExecuteConflict, match="different analysis"):
        analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="some-other-trace")
    assert slot.exists()

    executing = analysis_service.executing_path(sp.portfolio_id)
    executing.write_text("{}")
    with pytest.raises(analysis_service.ExecuteConflict, match="Execute in progress"):
        analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="trace-pass")
    executing.unlink()
    assert slot.exists()

    _seed(sp, extra={"retry_state": {"status": "RETRYABLE", "completed": 1}})
    with pytest.raises(analysis_service.ExecuteConflict, match="already executed"):
        analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="trace-pass")
    assert slot.exists()


def test_discard_with_nothing_pending(seed_portfolio):
    import analysis_service

    sp = seed_portfolio(starting_capital=100_000.0)
    with pytest.raises(analysis_service.NoAnalysisToExecute):
        analysis_service.discard_slot(sp.portfolio_id, expected_trace_id="trace-pass")


def test_discard_api_maps_outcomes_to_status_codes(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed(sp)
    client = TestClient(app)
    url = f"/api/{sp.portfolio_id}/analyze/discard"

    assert client.post(url, json={}).status_code == 422  # trace id is required
    assert client.post(url, json={"expected_trace_id": "other"}).status_code == 409
    r = client.post(url, json={"expected_trace_id": "trace-pass"})
    assert r.status_code == 200 and r.json()["discarded"] is True
    assert client.post(url, json={"expected_trace_id": "trace-pass"}).status_code == 400
    assert client.get(f"/api/{sp.portfolio_id}/analyze/pending").json() == {"pending": False}
