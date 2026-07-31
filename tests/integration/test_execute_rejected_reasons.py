"""
Execute body `rejected[]` → enriched operator vetoes (Stage 1, task 1.6).

The Control Room's Reject-with-reason flow rides the existing veto channel:
drop records KEEP the `dropped_at="user_unchecked"` sentinel (veto_feedback
scans for it) and only ADD `reason_code`/`note`. Legacy bodies (no rejected[])
are unchanged.
"""
import json

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _action(ticker: str, proposal_id: str, shares: int, price: float,
            stop: float) -> dict:
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": stop, "take_profit": price * 1.5,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _seed_slot_and_trace(sp, trace_id: str = "trace-rej") -> None:
    import analysis_service

    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps({
        "trace_id": trace_id,
        "approved": [
            _action("AAPL", "p-buy-aapl", 10, 100.0, 99.0),
            _action("MSFT", "p-buy-msft", 10, 200.0, 198.0),
        ],
        "modified": [],
        "vetoed": [],
        "timestamp": "2026-07-30T09:00:00",
        "ai_mode": "claude",
    }))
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


# ── service-level passthrough + validation ───────────────────────────────────


def test_reasons_attach_to_user_rejected_proposals(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed_slot_and_trace(sp)

    captured = {}

    def fake_execute(result, **kwargs):
        captured["rejected"] = kwargs["user_rejected_proposals"]
        return {"executed": 1}

    monkeypatch.setattr(unified_analysis, "execute_approved_actions", fake_execute)
    analysis_service.execute_slot(
        sp.portfolio_id,
        selected_proposal_ids=["p-buy-aapl"],
        rejected=[{"proposal_id": "p-buy-msft", "reason_code": "SIZE",
                   "note": "too big"}],
    )

    assert len(captured["rejected"]) == 1
    rej = captured["rejected"][0]
    assert rej["proposal_id"] == "p-buy-msft"
    assert rej["reason_code"] == "SIZE"
    assert rej["note"] == "too big"


def test_legacy_body_unchanged_no_reason_fields(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed_slot_and_trace(sp)

    captured = {}

    def fake_execute(result, **kwargs):
        captured["rejected"] = kwargs["user_rejected_proposals"]
        return {"executed": 1}

    monkeypatch.setattr(unified_analysis, "execute_approved_actions", fake_execute)
    analysis_service.execute_slot(
        sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
    )

    assert len(captured["rejected"]) == 1
    rej = captured["rejected"][0]
    assert rej["proposal_id"] == "p-buy-msft"
    assert "reason_code" not in rej
    assert "note" not in rej


def test_rejected_validation_fails_closed(seed_portfolio, monkeypatch):
    import analysis_service
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed_slot_and_trace(sp)
    called = []
    monkeypatch.setattr(unified_analysis, "execute_approved_actions",
                        lambda *a, **k: called.append(1) or {"executed": 0})
    slot = analysis_service.slot_path(sp.portfolio_id)

    # Overlap with the selection → 400-class ValueError.
    with pytest.raises(ValueError, match="disjoint"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
            rejected=[{"proposal_id": "p-buy-aapl", "reason_code": "SIZE"}],
        )
    assert slot.exists(), "failed validation must restore the slot"

    # rejected without a selection is contradictory (everything executes).
    with pytest.raises(ValueError, match="selected_proposal_ids"):
        analysis_service.execute_slot(
            sp.portfolio_id,
            rejected=[{"proposal_id": "p-buy-msft", "reason_code": "SIZE"}],
        )
    assert slot.exists()

    # Unknown rejected id → conflict, same family as unknown selected ids.
    with pytest.raises(analysis_service.ExecuteConflict, match="not present"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
            rejected=[{"proposal_id": "p-ghost", "reason_code": "SIZE"}],
        )
    assert slot.exists()

    # Reason codes come from the shared vocabulary.
    with pytest.raises(ValueError, match="reason_code"):
        analysis_service.execute_slot(
            sp.portfolio_id, selected_proposal_ids=["p-buy-aapl"],
            rejected=[{"proposal_id": "p-buy-msft", "reason_code": "BAD_CODE"}],
        )
    assert slot.exists()
    assert called == [], "no failed validation may reach execution"


# ── full path: reasons land in the decision trace + veto feedback ────────────


def test_reasons_land_in_trace_drops_and_veto_block(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    from fastapi.testclient import TestClient
    from api.main import app

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0}
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "guard_decision_drift": False},
    )
    _seed_slot_and_trace(sp)

    client = TestClient(app)
    r = client.post(
        f"/api/{sp.portfolio_id}/execute",
        json={
            "selected_proposal_ids": ["p-buy-aapl"],
            "rejected": [{"proposal_id": "p-buy-msft", "reason_code": "TIMING",
                          "note": "wait for earnings"}],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["executed"] == 1

    trace = json.loads(
        (sp.portfolio_dir / "decisions" / "trace-rej.json").read_text())
    drops = trace["execute_step"]["drops"]
    veto = [d for d in drops if d.get("proposal_id") == "p-buy-msft"]
    assert len(veto) == 1
    drop = veto[0]
    # The sentinel is load-bearing (veto_feedback greps for it) — unchanged.
    assert drop["dropped_at"] == "user_unchecked"
    assert drop["reason"].startswith("user_unchecked")
    # The two ADDED fields.
    assert drop["reason_code"] == "TIMING"
    assert drop["note"] == "wait for earnings"

    # veto_feedback carries the reason through to the next prompt block.
    from veto_feedback import recent_vetoes, format_veto_block
    vetoes = recent_vetoes(sp.portfolio_id)
    assert len(vetoes) == 1
    assert vetoes[0]["ticker"] == "MSFT"
    assert vetoes[0]["reason_code"] == "TIMING"
    assert vetoes[0]["note"] == "wait for earnings"

    block = format_veto_block(vetoes)
    assert "MSFT" in block
    assert "TIMING" in block
    assert "wait for earnings" in block


def test_veto_block_without_reason_is_unchanged(seed_portfolio):
    from veto_feedback import format_veto_block

    block = format_veto_block([
        {"ticker": "SPCX", "action": "SELL", "times": 8,
         "last_date": "2026-07-10", "shares": 100, "price": 10.0},
    ])
    assert "SPCX" in block
    assert "Reason given" not in block


# ── API validation mapping ───────────────────────────────────────────────────


def test_api_rejects_overlapping_and_invalid_bodies(seed_portfolio, monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    import unified_analysis

    sp = seed_portfolio(starting_capital=100_000.0)
    _seed_slot_and_trace(sp)
    monkeypatch.setattr(unified_analysis, "execute_approved_actions",
                        lambda *a, **k: {"executed": 1})

    client = TestClient(app)
    url = f"/api/{sp.portfolio_id}/execute"

    r = client.post(url, json={
        "selected_proposal_ids": ["p-buy-aapl"],
        "rejected": [{"proposal_id": "p-buy-aapl", "reason_code": "SIZE"}],
    })
    assert r.status_code == 400

    r = client.post(url, json={
        "selected_proposal_ids": ["p-buy-aapl"],
        "rejected": [{"proposal_id": "p-ghost", "reason_code": "SIZE"}],
    })
    assert r.status_code == 409

    r = client.post(url, json={
        "selected_proposal_ids": ["p-buy-aapl"],
        "rejected": [{"proposal_id": "p-buy-msft", "reason_code": "NOPE"}],
    })
    assert r.status_code == 400

    # Legacy body still works end-to-end.
    r = client.post(url, json={"selected_proposal_ids": ["p-buy-aapl"]})
    assert r.status_code == 200
