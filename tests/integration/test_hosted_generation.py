"""Isolated forced interleavings; providers and book execution are stubs."""
import json
import threading
from pathlib import Path

import pytest
import analysis_service as service


def payload(trace):
    return {"trace_id": trace, "approved": [{"original": {
        "proposal_id": trace + "-buy", "ticker": "SYN", "action_type": "BUY",
        "shares": 1, "price": 50,
    }}], "modified": [], "ai_mode": "claude"}


def test_wrong_generation_does_not_claim_or_execute(seed_portfolio, monkeypatch):
    p = seed_portfolio().portfolio_id
    service._write_slot(p, "full", payload("new"))
    calls = []
    monkeypatch.setattr("unified_analysis.execute_approved_actions", lambda *a, **k: calls.append(a))
    with pytest.raises(service.ExecuteConflict, match="different analysis"):
        service.execute_slot(p, expected_trace_id="old")
    assert not calls
    assert not service.executing_path(p).exists()
    assert service.pending_proposals(p)["trace_id"] == "new"


@pytest.mark.parametrize("outcome", ["blocked", "exception", "retryable", "terminal"])
def test_new_publication_survives_claim_resolution(seed_portfolio, monkeypatch, outcome):
    p = seed_portfolio().portfolio_id
    service._write_slot(p, "full", payload("old"))

    def execute(*args, **kwargs):
        assert args[0]["trace_id"] == "old"
        service._write_slot(p, "full", payload("new"))
        service.decisions_path(p).write_text(json.dumps({"trace_id": "new", "decisions": {"new-buy": {"decision": "accept"}}}))
        with pytest.raises(service.ExecuteConflict, match="already in progress"):
            service.execute_slot(p, expected_trace_id="new")
        if outcome == "exception":
            raise RuntimeError("synthetic interrupted execute")
        if outcome == "retryable":
            return {"retryable": True, "retryable_proposal_ids": ["old-buy"],
                    "_execution_progress": {"attempts": 1}}
        return {"blocked": outcome == "blocked", "executed": 0}

    monkeypatch.setattr("unified_analysis.execute_approved_actions", execute)
    if outcome == "exception":
        with pytest.raises(RuntimeError):
            service.execute_slot(p, expected_trace_id="old")
    else:
        service.execute_slot(p, expected_trace_id="old")
    assert service.pending_proposals(p)["trace_id"] == "new"
    assert service.read_decisions(p)["decisions"]["new-buy"]["decision"] == "accept"
    assert not service.executing_path(p).exists()
    recovery = list((service.slot_path(p).parent / "execution_recovery").glob("*.json"))
    assert len(recovery) == (0 if outcome == "terminal" else 1)
    if recovery:
        assert json.loads(recovery[0].read_text())["trace_id"] == "old"


def test_two_claimants_have_one_winner(seed_portfolio, monkeypatch):
    p = seed_portfolio().portfolio_id
    service._write_slot(p, "full", payload("one"))
    started, release = threading.Event(), threading.Event()
    calls = []

    def execute(*args, **kwargs):
        calls.append(args[0]["trace_id"])
        started.set()
        assert release.wait(5)
        return {"executed": 0}

    monkeypatch.setattr("unified_analysis.execute_approved_actions", execute)
    errors = []
    def first():
        try:
            service.execute_slot(p, expected_trace_id="one")
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert started.wait(5)
        with pytest.raises(service.ExecuteConflict):
            service.execute_slot(p, expected_trace_id="one")
    finally:
        release.set()
        thread.join(5)
    assert calls == ["one"] and not errors


def test_publication_waits_for_compare_and_claim(seed_portfolio, monkeypatch):
    p = seed_portfolio().portfolio_id
    service._write_slot(p, "full", payload("old"))
    attempted, published = threading.Event(), threading.Event()
    original = Path.rename

    def publish():
        attempted.set()
        service._write_slot(p, "full", payload("new"))
        published.set()

    threads = []
    def rename(path, target):
        if path == service.slot_path(p) and target == service.executing_path(p):
            t = threading.Thread(target=publish)
            threads.append(t)
            t.start()
            assert attempted.wait(5)
            assert not published.wait(.05)
        return original(path, target)
    monkeypatch.setattr(Path, "rename", rename)
    def execute(*args, **kwargs):
        assert published.wait(5)
        assert args[0]["trace_id"] == "old"
        return {"blocked": True}
    monkeypatch.setattr("unified_analysis.execute_approved_actions", execute)
    service.execute_slot(p, expected_trace_id="old")
    for thread in threads:
        thread.join(5)
    assert service.pending_proposals(p)["trace_id"] == "new"


@pytest.mark.parametrize("outcome", ["blocked", "retryable", "terminal"])
def test_post_release_serialization_failure_cannot_restore_next_claim(seed_portfolio, monkeypatch, outcome):
    p = seed_portfolio().portfolio_id
    service._write_slot(p, "full", payload("old"))
    def execute(*args, **kwargs):
        service._write_slot(p, "full", payload("new"))
        if outcome == "retryable":
            return {"retryable": True, "retryable_proposal_ids": ["old-buy"],
                    "_execution_progress": {"attempts": 1}}
        return {"blocked": outcome == "blocked"}
    monkeypatch.setattr("unified_analysis.execute_approved_actions", execute)
    def serialize(result):
        # B claims after A releases. A's serialization exception must leave B owned.
        with service.slot_guard(p):
            service.slot_path(p).rename(service.executing_path(p))
        raise ValueError("synthetic serializer failure")
    with pytest.raises(ValueError, match="serializer"):
        service.execute_slot(p, expected_trace_id="old", serializer=serialize)
    assert json.loads(service.executing_path(p).read_text())["trace_id"] == "new"
    assert not service.slot_path(p).exists()
