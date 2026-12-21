"""
Journal finalization (contract 2, 2026-07-27).

The regression these pin: the allocator used to write journal.md at its PARSE
step, so a draft saying "SOLD BRO in full" became permanent memory on a cycle
where the sell was rejected and the book never changed — and that memory was
read back into the next session's prompt as fact.

Every test here is isolated to tmp_path; none touch a real desk.
"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import journal_finalizer as jf  # noqa: E402
import portfolio_journal as pj  # noqa: E402


PID = "testdesk"

# The suite-wide autouse fixture stubs schedule_pending so no detached process
# escapes; capture the real one at import to test its dispatch contract.
_REAL_SCHEDULE = jf.schedule_pending


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """Isolate BOTH modules' data roots.

    portfolio_journal resolves DATA_DIR at import time (a module constant), so
    setting MCR_DATA_DIR alone is not enough — the same class of incomplete
    isolation that once overwrote the real 30MB yf cache.
    """
    root = tmp_path / "data"
    (root / "portfolios" / PID).mkdir(parents=True)
    (root / "portfolios.json").write_text(json.dumps({
        "schema_version": 2,
        "default_portfolio": PID,
        "portfolios": {
            PID: {
                "id": PID,
                "name": "Test Desk",
                "universe": "microcap",
                "created": "2026-07-27T00:00:00",
                "starting_capital": 100_000.0,
                "status": "active",
                "exclude_from_aggregates": False,
            }
        },
    }, indent=2) + "\n")
    monkeypatch.setenv("MCR_DATA_DIR", str(root))
    monkeypatch.setattr(pj, "DATA_DIR", root)
    return root / "portfolios" / PID


def _claim(pid, ticker, action="SELL", shares=10, price=100.0, status=None):
    return {"proposal_id": pid, "ticker": ticker, "action_type": action,
            "shares": shares, "price": price, "validation_status": status}


def _txn(pid, ticker, action="SELL", shares=10, price=100.0):
    return {"source_proposal_id": pid, "ticker": ticker, "action": action,
            "shares": shares, "price": price, "transaction_id": "tx-" + pid}


# ─── Reconciliation ───────────────────────────────────────────────────────────


def test_reconciliation_matches_by_proposal_id_not_ticker():
    """Duplicate tickers across actions are real — ticker is not a key."""
    claims = [_claim("aaa", "APA", "SELL"), _claim("bbb", "APA", "BUY")]
    txns = [_txn("bbb", "APA", "BUY")]
    rec = jf.build_reconciliation(claims, txns)
    assert [e["proposal_id"] for e in rec["executed"]] == ["bbb"]
    assert [n["proposal_id"] for n in rec["not_executed"]] == ["aaa"]
    assert rec["executed"][0]["action"] == "BUY"


def test_reconciliation_keeps_validation_reason():
    claims = [_claim("aaa", "BRO", status="dropped in validation (phantom breach)")]
    rec = jf.build_reconciliation(claims, [])
    assert "phantom breach" in rec["not_executed"][0]["reason"]


def test_reconciliation_uses_actual_fill_not_proposed():
    """Execute refetches live prices; the record must show what filled."""
    claims = [_claim("aaa", "SNA", "BUY", shares=100, price=400.0)]
    txns = [_txn("aaa", "SNA", "BUY", shares=90, price=404.12)]
    rec = jf.build_reconciliation(claims, txns)
    assert rec["executed"][0]["shares"] == 90
    assert rec["executed"][0]["price"] == 404.12


# ─── Outcome classification ───────────────────────────────────────────────────


def test_hold_is_strictly_zero_proposals():
    rec = jf.build_reconciliation([], [])
    assert jf.classify_outcome([], rec) == pj.OUTCOME_INTENTIONAL_HOLD


def test_validation_rejected_is_distinct_from_hold():
    """Proposed-but-all-rejected must not read as 'chose not to act'."""
    claims = [_claim("aaa", "BRO", status="dropped in validation")]
    rec = jf.build_reconciliation(claims, [])
    assert jf.classify_outcome(claims, rec) == pj.OUTCOME_VALIDATION_REJECTED


def test_full_and_partial():
    claims = [_claim("aaa", "X"), _claim("bbb", "Y")]
    assert jf.classify_outcome(
        claims, jf.build_reconciliation(claims, [_txn("aaa", "X"), _txn("bbb", "Y")])
    ) == pj.OUTCOME_FULL
    assert jf.classify_outcome(
        claims, jf.build_reconciliation(claims, [_txn("aaa", "X")])
    ) == pj.OUTCOME_PARTIAL


def test_incubating_wins_over_every_other_class():
    claims = [_claim("aaa", "X")]
    rec = jf.build_reconciliation(claims, [_txn("aaa", "X")])
    assert jf.classify_outcome(claims, rec, incubating=True) == \
        pj.OUTCOME_INCUBATING_RESEARCH


# ─── Prose truthfulness check ─────────────────────────────────────────────────

_NOT_EXEC = [{"ticker": "BRO", "action": "SELL"}]


def test_detects_the_live_phantom_claim():
    """The exact sentence `max` committed on 2026-07-24 against 0 actions."""
    text = "SOLD BRO in full: financials are negative expectancy on this desk."
    assert jf.find_unsupported_execution_claims(text, _NOT_EXEC)


@pytest.mark.parametrize("text", [
    "I did not sell BRO this cycle.",
    "BRO was NOT sold — the proposal was rejected in validation.",
    "My prior sells of BRO never executed.",
    "I proposed selling BRO; it did not execute.",
    "I plan to sell BRO once the bench reclaims its 50d.",
    "I intended to exit BRO but was unable to.",
    "The BRO sell failed validation again.",
    "Unless BRO breaks $60 I will not sell.",
    "I wanted to trim BRO rather than exit it.",
    "Holding BRO; no action taken.",
])
def test_never_fires_on_a_denial_or_intention(text):
    """The stop-breach keyword guard matched 'NOT a stop breach' and produced
    11/11 false-positive live blocks. This detector is negation-aware."""
    assert jf.find_unsupported_execution_claims(text, _NOT_EXEC) == []


def test_ignores_machine_blocks():
    text = "> NOT EXECUTED · SELL 100 BRO · dropped in validation"
    assert jf.find_unsupported_execution_claims(text, _NOT_EXEC) == []


def test_silent_when_everything_executed():
    text = "SOLD BRO in full."
    assert jf.find_unsupported_execution_claims(text, []) == []


def test_does_not_flag_an_unrelated_ticker():
    text = "Bought SNA at a good entry."
    assert jf.find_unsupported_execution_claims(text, _NOT_EXEC) == []


# ─── Finalize: commit path ────────────────────────────────────────────────────


def _fake_response(text):
    class _B:
        type = "text"

        def __init__(self, t):
            self.text = t

    class _R:
        def __init__(self, t):
            self.content = [_B(t)]
    return _R(text)


def _mock_model(monkeypatch, *texts):
    calls = []

    def _call(prompt, model, **route):
        calls.append({"prompt": prompt, "model": model, **route})
        return texts[min(len(calls) - 1, len(texts) - 1)] if texts else None
    monkeypatch.setattr(jf, "_call_model", _call)
    return calls


def test_finalized_hold_prose_does_not_claim_a_sale(desk, monkeypatch):
    """The core assertion: what LANDS in journal.md must not say a trade
    happened. Not 'the record contradicts it' — the prose itself."""
    claims = [_claim("aaa", "BRO", status="dropped in validation")]
    rec = jf.build_reconciliation(claims, [])
    # The model tries to commit the phantom claim twice.
    _mock_model(monkeypatch, "## Thesis\nSOLD BRO in full, freeing capital.")

    assert jf.finalize(PID, trace_id="t1", draft="draft",
                       reconciliation=rec,
                       outcome=pj.OUTCOME_VALIDATION_REJECTED,
                       ledger={"cash": 5.0, "positions": 1, "trades": 3})

    committed = pj.read_journal(PID)
    assert jf.find_unsupported_execution_claims(committed, rec["not_executed"]) == []
    assert "SOLD BRO in full" not in committed
    assert "NOT EXECUTED" in committed and "BRO" in committed


def test_truthful_prose_is_kept_verbatim(desk, monkeypatch):
    claims = [_claim("aaa", "SNA", "BUY")]
    rec = jf.build_reconciliation(claims, [_txn("aaa", "SNA", "BUY")])
    _mock_model(monkeypatch, "## Thesis\nBought SNA; thesis intact.")
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_FULL, ledger={})
    assert "Bought SNA; thesis intact." in pj.read_journal(PID)


def test_corrective_retry_then_accept(desk, monkeypatch):
    claims = [_claim("aaa", "BRO", status="rejected")]
    rec = jf.build_reconciliation(claims, [])
    calls = _mock_model(
        monkeypatch,
        "## Thesis\nExited BRO cleanly.",                    # violates
        "## Thesis\nI intended to exit BRO; it did not execute.",  # truthful
    )
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_VALIDATION_REJECTED, ledger={})
    assert len(calls) == 2
    assert "CORRECTION REQUIRED" in calls[1]["prompt"]
    assert "did not execute" in pj.read_journal(PID)


def test_validation_rejected_prose_is_truthful(desk, monkeypatch):
    claims = [_claim("aaa", "WK", "BUY", status="dropped in validation")]
    rec = jf.build_reconciliation(claims, [])
    _mock_model(monkeypatch, "## Thesis\nAdded WK to the book at a modest size.")
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_VALIDATION_REJECTED, ledger={})
    assert jf.find_unsupported_execution_claims(
        pj.read_journal(PID), rec["not_executed"]) == []


def test_incubating_prose_is_truthful_and_marked(desk, monkeypatch):
    claims = [_claim("aaa", "IEX", "BUY")]
    rec = jf.build_reconciliation(claims, [])
    _mock_model(monkeypatch, "## Thesis\nBought IEX to start the sleeve.")
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_INCUBATING_RESEARCH, ledger={},
                       incubating=True)
    text = pj.read_journal(PID)
    assert "RESEARCH — EXECUTION DISABLED" in text
    assert jf.find_unsupported_execution_claims(text, rec["not_executed"]) == []


def test_no_client_defers_rather_than_committing_the_draft(desk, monkeypatch):
    (desk / "journal.md").write_text("## Thesis\nprevious truth\n")
    monkeypatch.setattr(jf, "_call_model", lambda p, m, **k: None)
    claims = [_claim("aaa", "BRO")]
    rec = jf.build_reconciliation(claims, [])
    assert jf.finalize(PID, trace_id="t1", draft="SOLD BRO", reconciliation=rec,
                       outcome=pj.OUTCOME_VALIDATION_REJECTED, ledger={}) is False
    assert pj.read_journal(PID) == "## Thesis\nprevious truth"


def test_finalizer_uses_top_tier_model_policy(desk, monkeypatch):
    calls = _mock_model(monkeypatch, "## Thesis\nfine")
    rec = jf.build_reconciliation([], [])
    jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={},
                config={"ai_model": "claude-opus-5"})
    assert calls[0]["model"] == "claude-opus-5"

    calls2 = _mock_model(monkeypatch, "## Thesis\nfine")
    jf.finalize(PID, trace_id="t2", draft="d", reconciliation=rec,
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}, config={})
    from schema import CLAUDE_MODEL
    assert calls2[0]["model"] == CLAUDE_MODEL


def test_finalizer_can_use_distinct_openai_terra_route(desk, monkeypatch):
    calls = _mock_model(monkeypatch, "## Thesis\ntruthful rewrite")
    jf.finalize(
        PID,
        trace_id="t-openai",
        draft="d",
        reconciliation=jf.build_reconciliation([], []),
        outcome=pj.OUTCOME_INTENTIONAL_HOLD,
        ledger={},
        config={
            "ai_provider": "openai",
            "ai_model": "gpt-5.6-sol",
            "ai_effort": "high",
            "journal_ai_provider": "openai",
            "journal_ai_model": "gpt-5.6-terra",
            "journal_ai_effort": "medium",
        },
    )
    assert calls[0]["provider"] == "openai"
    assert calls[0]["model"] == "gpt-5.6-terra"
    assert calls[0]["effort"] == "medium"


def test_openai_finalizer_failure_receipt_persists_in_pending_record(desk, monkeypatch):
    from openai_sse import VALID_PLAN, client_for_events, stream_events

    route = {"ai_provider": "openai", "ai_model": "gpt-test"}
    monkeypatch.setattr(jf, "get_openai_client", lambda: client_for_events(
        stream_events(terminal="incomplete", reason="content_filter", text=VALID_PLAN)
    ))
    assert jf.finalize(
        PID, trace_id="failed-openai", draft="draft",
        reconciliation=jf.build_reconciliation([], []),
        outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}, config=route,
    ) is False
    assert pj.read_journal(PID) in (None, "")
    pending = jf.write_pending(PID, {"trace_id": "failed-openai", "draft": "draft"})
    receipt = json.loads(pending.read_text())["openai_failure_receipts"][0]
    assert receipt["terminal_status"] == "incomplete"
    assert receipt["terminal_reason"] == "content_filter"
    assert receipt["request_id"] == "req_synthetic"
    assert receipt["response_id"] == "resp_synthetic"
    assert receipt["output_chars"] == len(VALID_PLAN)

    # A later successful retry commits prose and cannot leak the prior receipt.
    monkeypatch.setattr(jf, "get_openai_client", lambda: client_for_events(
        stream_events(text="## Thesis\nNo trades occurred.")
    ))
    assert jf.finalize(
        PID, trace_id="failed-openai", draft="draft",
        reconciliation=jf.build_reconciliation([], []),
        outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}, config=route,
    ) is True
    assert "No trades occurred" in pj.read_journal(PID)
    assert jf._openai_failure_receipt.get() is None
    unrelated = jf.write_pending(PID, {"trace_id": "other", "draft": "other"})
    assert "openai_failure_receipts" not in json.loads(unrelated.read_text())


def test_openai_pending_receipts_are_context_and_trace_scoped(desk, monkeypatch):
    from contextvars import copy_context
    from openai_sse import client_for_events, stream_events

    route = {"ai_provider": "openai", "ai_model": "gpt-test"}
    contexts = [copy_context(), copy_context()]
    for context, trace_id, reason in zip(
        contexts, ("trace-a", "trace-b"), ("max_output_tokens", "content_filter"),
    ):
        monkeypatch.setattr(jf, "get_openai_client", lambda reason=reason: client_for_events(
            stream_events(terminal="incomplete", reason=reason)
        ))
        assert context.run(
            jf.finalize, PID, trace_id=trace_id, draft="draft",
            reconciliation=jf.build_reconciliation([], []),
            outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}, config=route,
        ) is False
    for context, trace_id, reason in zip(
        contexts, ("trace-a", "trace-b"), ("max_output_tokens", "content_filter"),
    ):
        path = context.run(jf.write_pending, PID, {"trace_id": trace_id})
        receipts = json.loads(path.read_text())["openai_failure_receipts"]
        assert [item["terminal_reason"] for item in receipts] == [reason]
        assert context.run(jf._openai_failure_receipt.get) is None


def test_openai_pending_retry_preserves_and_appends_failure_receipts(desk, monkeypatch):
    from openai_sse import client_for_events, stream_events

    route = {"ai_provider": "openai", "ai_model": "gpt-test"}
    (desk / "config.json").write_text(json.dumps(route))
    pending = jf.write_pending(PID, {
        "trace_id": "retry-openai", "draft": "draft", "attempts": 0,
        "created_at": "2030-01-01T00:00:00",
        "reconciliation": jf.build_reconciliation([], []),
        "outcome": pj.OUTCOME_INTENTIONAL_HOLD, "ledger": {},
        "openai_failure_receipts": [{"terminal_status": "eof", "usage": None}],
    })
    monkeypatch.setattr(jf, "get_openai_client", lambda: client_for_events(
        stream_events(terminal="failed", error={"code": "server_error", "message": "synthetic"}, usage=None)
    ))
    result = jf.finalize_pending(PID)
    assert result["blocked"] == "retry-openai"
    stored = json.loads(pending.read_text())
    assert stored["attempts"] == 1
    assert [r["terminal_status"] for r in stored["openai_failure_receipts"]] == ["eof", "failed"]
    assert stored["openai_failure_receipts"][-1]["usage"] is None
    assert pj.read_journal(PID) in (None, "")
    assert jf._openai_failure_receipt.get() is None


def test_legacy_prior_journal_is_labelled_unverified(desk, monkeypatch):
    (desk / "journal.md").write_text("## Thesis\nSOLD BRO, kept $741K reserve.\n")
    calls = _mock_model(monkeypatch, "## Thesis\nok")
    jf.finalize(PID, trace_id="t1", draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    assert "UNVERIFIED INTENT" in calls[0]["prompt"]
    assert "predates execution reconciliation" in calls[0]["prompt"]


def test_reconciled_prior_journal_is_not_labelled_legacy(desk, monkeypatch):
    _mock_model(monkeypatch, "## Thesis\nfirst")
    jf.finalize(PID, trace_id="t1", draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    calls = _mock_model(monkeypatch, "## Thesis\nsecond")
    jf.finalize(PID, trace_id="t2", draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    assert "predates execution reconciliation" not in calls[0]["prompt"]


# ─── Pending records + recovery ───────────────────────────────────────────────


def _pending(trace_id, created_at, attempts=0, ticker="X"):
    claims = [_claim("p" + trace_id, ticker, "BUY")]
    return {
        "trace_id": trace_id,
        "created_at": created_at,
        "outcome": pj.OUTCOME_FULL,
        "draft": f"draft for {trace_id}",
        "reconciliation": jf.build_reconciliation(
            claims, [_txn("p" + trace_id, ticker, "BUY")]),
        "ledger": {},
        "attempts": attempts,
    }


def test_two_failures_write_two_distinct_records(desk):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    files = sorted(p.name for p in jf.pending_dir(PID).glob("*.json"))
    assert files == ["t1.json", "t2.json"]
    assert len(jf.list_pending(PID)) == 2


def test_pending_listed_strictly_oldest_first(desk):
    jf.write_pending(PID, _pending("t3", "2026-07-27T12:00:00"))
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    assert [r["trace_id"] for r in jf.list_pending(PID)] == ["t1", "t2", "t3"]


def test_retry_commits_oldest_first(desk, monkeypatch):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    summary = jf.finalize_pending(PID)
    assert summary["committed"] == 2
    assert jf.list_pending(PID) == []


def test_transient_failure_stops_the_chain_no_skip_ahead(desk, monkeypatch):
    """A newer cycle must not commit from a base that skips an older one."""
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    monkeypatch.setattr(jf, "_call_model", lambda p, m, **k: None)
    summary = jf.finalize_pending(PID)
    assert summary["blocked"] == "t1"
    assert summary["committed"] == 0
    assert not pj.already_committed(PID, "t2")
    ids = [r["trace_id"] for r in jf.list_pending(PID)]
    assert ids == ["t1", "t2"]
    assert jf.list_pending(PID)[0]["attempts"] == 1


def test_degraded_record_does_not_deadlock_newer_ones(desk, monkeypatch):
    """The oldest record has exhausted its retries. Its narrative is abandoned,
    its FACTS are folded into the next cycle's write-up, and the queue drains."""
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00",
                                   attempts=jf.MAX_ATTEMPTS, ticker="OLD"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00", ticker="NEW"))
    calls = _mock_model(monkeypatch, "## Thesis\nabsorbed both cycles")

    summary = jf.finalize_pending(PID)

    assert summary["committed"] == 1
    assert jf.list_pending(PID) == []          # no deadlock
    assert "EARLIER UNRECONCILED CYCLES" in calls[0]["prompt"]
    assert "OLD" in calls[0]["prompt"]         # older facts preserved
    archive = jf.pending_dir(PID) / "archive" / "t1.json"
    assert json.loads(archive.read_text())["consolidated_into"] == "t2"


def test_degraded_record_kept_when_absorbing_commit_fails(desk, monkeypatch):
    """Nothing is discarded until the commit that absorbed it succeeds."""
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00",
                                   attempts=jf.MAX_ATTEMPTS))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    monkeypatch.setattr(jf, "_call_model", lambda p, m, **k: None)
    jf.finalize_pending(PID)
    assert {r["trace_id"] for r in jf.list_pending(PID)} == {"t1", "t2"}


def test_all_degraded_stays_pending_and_surfaces(desk, monkeypatch):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00",
                                   attempts=jf.MAX_ATTEMPTS, ticker="AAA"))
    summary = jf.finalize_pending(PID)
    assert summary["committed"] == 0
    assert jf.list_pending(PID)
    block = jf.render_unreconciled_block(PID)
    assert "AAA" in block and "EXECUTED" in block


def test_operator_consolidation_always_terminates(desk):
    """The explicit escape hatch: no model call, absorbs everything."""
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00",
                                   attempts=jf.MAX_ATTEMPTS, ticker="AAA"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00",
                                   attempts=jf.MAX_ATTEMPTS, ticker="BBB"))
    summary = jf.finalize_pending(PID, consolidate_only=True)
    assert summary["committed"] == 1
    assert jf.list_pending(PID) == []
    text = pj.read_journal(PID)
    assert "AAA" in text and "BBB" in text


def test_already_committed_record_is_archived_not_rerun(desk, monkeypatch):
    _mock_model(monkeypatch, "## Thesis\nx")
    jf.finalize(PID, trace_id="t1", draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    monkeypatch.setattr(jf, "_call_model",
                        lambda p, m, **k: pytest.fail("should not re-run"))
    summary = jf.finalize_pending(PID)
    assert summary["committed"] == 0
    assert jf.list_pending(PID) == []


def test_unreconciled_block_needs_no_model_call(desk):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00", ticker="ZZZ"))
    block = jf.render_unreconciled_block(PID)
    assert "ZZZ" in block
    assert "UNRECONCILED CYCLES" in block


def test_pending_health_reports_degraded(desk):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00",
                                   attempts=jf.MAX_ATTEMPTS))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    h = jf.pending_health(PID)
    assert h["pending"] == 2 and h["degraded"] == 1
    assert h["oldest_created_at"] == "2026-07-27T10:00:00"


# ─── Deterministic composition ────────────────────────────────────────────────


def test_deterministic_journal_keeps_only_nontransactional_sections():
    prior = (
        "## Thesis\nQuality at a discount.\n\n"
        "## Watching\n- CBZ trailing stop 6% away\n\n"
        "## Cycle note (machine-composed)\nold note\n"
    )
    out = jf.compose_deterministic_journal(
        prior, jf.build_reconciliation([], []), pj.OUTCOME_PARTIAL)
    assert "Quality at a discount" in out
    assert "CBZ trailing stop" in out
    assert "old note" not in out


# ─── Blocker regressions (independent review, 2026-07-27) ─────────────────────


def test_execution_dropped_is_not_validation_rejected():
    """A proposal that PASSED validation and was then dropped at fill time is a
    different lesson from one validation refused. Collapsing them teaches the
    desk its reasoning was rejected when the execution layer is what refused."""
    survived = [_claim("aaa", "SNA", "BUY", status=None)]
    rec = jf.build_reconciliation(survived, [])
    assert jf.classify_outcome(survived, rec) == pj.OUTCOME_EXECUTION_DROPPED

    refused = [_claim("bbb", "BRO", "SELL", status="dropped in validation")]
    rec2 = jf.build_reconciliation(refused, [])
    assert jf.classify_outcome(refused, rec2) == pj.OUTCOME_VALIDATION_REJECTED


def test_mixed_rejection_prefers_execution_dropped():
    """One survivor is enough — the desk needs to know the ledger refused it."""
    claims = [_claim("aaa", "SNA", "BUY", status=None),
              _claim("bbb", "BRO", "SELL", status="dropped in validation")]
    rec = jf.build_reconciliation(claims, [])
    assert jf.classify_outcome(claims, rec) == pj.OUTCOME_EXECUTION_DROPPED


def test_deterministic_fallback_never_carries_legacy_prose(desk):
    """BLOCKER: a pre-cutover journal asserting a phantom sale must not be
    laundered forward by the no-model path, where nothing can catch it."""
    legacy = "## Thesis\nSOLD BRO in full, freeing $780K of capital.\n"
    out = jf.compose_deterministic_journal(
        legacy, jf.build_reconciliation([], []), pj.OUTCOME_INTENTIONAL_HOLD,
        prior_is_legacy=True)
    assert "SOLD BRO in full" not in out
    assert "$780K" not in out
    assert "has NOT been carried forward" in out


def test_reconciled_prose_is_still_carried_forward(desk):
    """Only LEGACY prose is dropped — reconciled continuity must survive."""
    prior = "## Thesis\nQuality at a discount.\n\n## Watching\n- CBZ stop 6% away\n"
    out = jf.compose_deterministic_journal(
        prior, jf.build_reconciliation([], []), pj.OUTCOME_INTENTIONAL_HOLD,
        prior_is_legacy=False)
    assert "Quality at a discount" in out
    assert "CBZ stop 6% away" in out


def test_finalize_drops_legacy_prose_on_the_no_model_path(desk, monkeypatch):
    """End-to-end: legacy journal + finalizer returning a lie => machine-only."""
    (desk / "journal.md").write_text("## Thesis\nSOLD BRO in full, kept $741K.\n")
    claims = [_claim("aaa", "BRO", "SELL", status="rejected")]
    rec = jf.build_reconciliation(claims, [])
    # Both passes lie, forcing the deterministic fallback.
    _mock_model(monkeypatch, "## Thesis\nSOLD BRO in full again.")
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_VALIDATION_REJECTED, ledger={})
    text = pj.read_journal(PID)
    assert "SOLD BRO in full" not in text
    assert "$741K" not in text


def test_consolidation_does_not_launder_legacy_prose(desk):
    (desk / "journal.md").write_text("## Thesis\nSOLD BRO in full.\n")
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00", ticker="AAA"))
    jf.finalize_pending(PID, consolidate_only=True)
    assert "SOLD BRO in full" not in pj.read_journal(PID)


# ─── Concurrency: compare-and-swap ────────────────────────────────────────────


def test_concurrent_modes_do_not_clobber_each_other(desk, monkeypatch):
    """Analyze locks are per (portfolio, mode), so `full` and `buys` can
    finalize at once. Without CAS the loser silently erases the winner."""
    rec = jf.build_reconciliation([], [])
    _mock_model(monkeypatch, "## Thesis\nmode A")
    assert jf.finalize(PID, trace_id="tA", draft="a", reconciliation=rec,
                       outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    stale_digest = ""  # what a concurrent mode would have snapshotted (empty file)

    with pytest.raises(pj.JournalConflict):
        pj.commit_journal(PID, "## Thesis\nmode B clobber",
                          pj.OUTCOME_INTENTIONAL_HOLD, trace_id="tB",
                          reconciliation=rec, expected_digest=stale_digest)
    assert "mode A" in pj.read_journal(PID)


def test_cas_conflict_retries_against_the_newer_journal(desk, monkeypatch):
    """The loser re-finalizes on top of the winner instead of deferring."""
    rec = jf.build_reconciliation([], [])
    _mock_model(monkeypatch, "## Thesis\nfirst cycle")
    jf.finalize(PID, trace_id="tA", draft="a", reconciliation=rec,
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})

    real_commit = pj.commit_journal
    state = {"n": 0}

    def _flaky(*args, **kwargs):
        state["n"] += 1
        if state["n"] == 1:
            raise pj.JournalConflict("simulated race")
        return real_commit(*args, **kwargs)

    monkeypatch.setattr(pj, "commit_journal", _flaky)
    _mock_model(monkeypatch, "## Thesis\nsecond cycle")
    assert jf.finalize(PID, trace_id="tB", draft="b", reconciliation=rec,
                       outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    assert state["n"] == 2
    assert "second cycle" in pj.read_journal(PID)


def test_persistent_conflict_defers_rather_than_clobbering(desk, monkeypatch):
    rec = jf.build_reconciliation([], [])
    monkeypatch.setattr(pj, "commit_journal",
                        lambda *a, **k: (_ for _ in ()).throw(
                            pj.JournalConflict("always")))
    _mock_model(monkeypatch, "## Thesis\nx")
    assert jf.finalize(PID, trace_id="t1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}) is False


def test_journal_lock_is_released_after_commit(desk, monkeypatch):
    _mock_model(monkeypatch, "## Thesis\nx")
    jf.finalize(PID, trace_id="t1", draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    assert not (desk / ".journal.lock").exists()


def test_stale_lock_is_reclaimed(desk, monkeypatch):
    """A process that died mid-commit must not wedge the desk forever. The
    commit is an atomic tmp+rename, so nothing is half-written."""
    lock = desk / ".journal.lock"
    lock.write_text("99999")
    old = time.time() - (pj._LOCK_STALE_SECONDS + 10)
    os.utime(lock, (old, old))
    assert pj.commit_journal(PID, "## Thesis\nrecovered",
                             pj.OUTCOME_INTENTIONAL_HOLD, trace_id="t1",
                             reconciliation={"executed": [], "not_executed": []})
    assert "recovered" in pj.read_journal(PID)


# ─── Marker-backed contract + idempotency ─────────────────────────────────────


def test_contract_survives_a_failed_history_append(desk, monkeypatch):
    """History append is non-fatal by design, so it cannot be the sole source
    of contract truth — otherwise a reconciled journal reads as legacy forever
    and its prose gets treated as unverified."""
    monkeypatch.setattr(pj, "_append_history",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        pj.commit_journal(PID, "## Thesis\nx", pj.OUTCOME_FULL, trace_id="t1",
                          reconciliation={"executed": [], "not_executed": []})
    # journal.md was written before the append attempt
    assert pj.journal_contract(PID) == pj.JOURNAL_CONTRACT
    assert pj.is_legacy_journal(PID) is False


def test_idempotency_survives_a_missing_history_entry(desk):
    pj.commit_journal(PID, "## Thesis\nx", pj.OUTCOME_FULL, trace_id="t-abc",
                      reconciliation={"executed": [], "not_executed": []})
    (desk / "journal_history.jsonl").unlink()
    assert pj.already_committed(PID, "t-abc") is True
    assert pj.already_committed(PID, "t-other") is False


def test_marker_carries_contract_and_trace(desk):
    pj.commit_journal(PID, "## Thesis\nx", pj.OUTCOME_FULL, trace_id="t-xyz",
                      reconciliation={"executed": [], "not_executed": []})
    text = pj.read_journal(PID)
    assert f"contract={pj.JOURNAL_CONTRACT}" in text
    assert "trace=t-xyz" in text



def test_two_threads_finalizing_concurrently_both_land(desk, monkeypatch):
    """Real contention, not a simulated conflict: two modes finalizing at once
    must serialize, and neither cycle may be erased."""
    import threading

    rec = jf.build_reconciliation([], [])

    def _slow_call(prompt, model, **_route):
        time.sleep(0.05)          # widen the read -> write window
        return f"## Thesis\n{threading.current_thread().name} wrote this"
    monkeypatch.setattr(jf, "_call_model", _slow_call)

    results = {}

    def _run(name):
        results[name] = jf.finalize(
            PID, trace_id=name, draft="d", reconciliation=rec,
            outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})

    threads = [threading.Thread(target=_run, args=(n,), name=n)
               for n in ("full", "buys")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert all(results.values()), f"a cycle was lost: {results}"
    # Both traces are recorded; the journal holds the later one and the
    # earlier one survives in history rather than being silently overwritten.
    assert pj.already_committed(PID, "full")
    assert pj.already_committed(PID, "buys")
    assert not (desk / ".journal.lock").exists()


def test_truncated_finalizer_never_returns_prose(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    client = Mock()
    client.with_options.return_value = client
    client.messages.create.return_value = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="## Thesis\npartial")], stop_reason="max_tokens")
    monkeypatch.setattr("ai_review.get_ai_client", lambda: client)
    assert jf._call_model("prompt", "claude-opus-4-6") is None


def test_enqueue_does_not_reset_attempts_or_replace_facts(desk):
    original = {"trace_id": "queued", "attempts": 2, "draft": "original"}
    assert jf.enqueue_pending(PID, original)
    assert jf.enqueue_pending(PID, {"trace_id": "queued", "attempts": 0, "draft": "replacement"})
    record = jf.list_pending(PID)[0]
    assert record["attempts"] == 2 and record["draft"] == "original"


# ─── Why a finalization failed is recorded, not discarded ─────────────────────
#
# 2026-12-18: 41 pending records, 21 degraded, every reason printed to a
# discarded stdout. The record only ever said "finalization failed".


def _fake_client(monkeypatch, *, response=None, error=None):
    """Mock Anthropic client: no real API call is ever made."""
    from types import SimpleNamespace
    from unittest.mock import Mock
    client = Mock()
    client.with_options.return_value = client
    if error is not None:
        client.messages.create.side_effect = error
    else:
        client.messages.create.return_value = response
    monkeypatch.setattr("ai_review.get_ai_client", lambda: client)
    return client, SimpleNamespace


def _reply(text="## Thesis\nok", stop_reason="end_turn", **extra):
    from types import SimpleNamespace
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason, **extra)


def _fail_once_and_read_error(desk, monkeypatch=None):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    summary = jf.finalize_pending(PID)
    assert summary["blocked"] == "t1"
    rec = jf.list_pending(PID)[0]
    assert rec["attempts"] == 1
    return rec["last_error"]


def test_model_exception_records_type_and_message(desk, monkeypatch):
    _fake_client(monkeypatch, error=RuntimeError("overloaded_error 529"))
    assert _fail_once_and_read_error(desk) == \
        "model call failed: RuntimeError: overloaded_error 529"


def test_timeout_is_recorded_as_such(desk, monkeypatch):
    _fake_client(monkeypatch, error=TimeoutError("PM wall-clock deadline exceeded"))
    err = _fail_once_and_read_error(desk)
    assert err.startswith("model call failed: TimeoutError:")


def test_max_tokens_stop_is_recorded(desk, monkeypatch):
    _fake_client(monkeypatch, response=_reply(stop_reason="max_tokens"))
    assert _fail_once_and_read_error(desk) == "model stopped: max_tokens"


def test_stop_details_are_included_when_present(desk, monkeypatch):
    _fake_client(monkeypatch, response=_reply(
        stop_reason="max_tokens", stop_details={"note": "thinking used budget"}))
    err = _fail_once_and_read_error(desk)
    assert err.startswith("model stopped: max_tokens")
    assert "thinking used budget" in err


def test_refusal_is_recorded(desk, monkeypatch):
    _fake_client(monkeypatch, response=_reply(stop_reason="refusal"))
    assert _fail_once_and_read_error(desk) == "refused"


def test_no_client_is_recorded(desk, monkeypatch):
    monkeypatch.setattr("ai_review.get_ai_client", lambda: None)
    assert _fail_once_and_read_error(desk) == "no anthropic client configured"


def test_candidate_too_long_records_word_count(desk, monkeypatch):
    _mock_model(monkeypatch, " ".join(["word"] * 950))
    assert _fail_once_and_read_error(desk) == \
        "candidate too long: 950 words (limit 900)"


def test_long_first_draft_gets_one_rewrite_with_its_length(desk, monkeypatch):
    calls = _mock_model(monkeypatch, " ".join(["word"] * 700), "## Thesis\nshort and current")
    assert jf.finalize(PID, trace_id="t-long", draft="draft",
                       reconciliation={"executed": [], "not_executed": []},
                       outcome=pj.OUTCOME_FULL, ledger={})
    assert len(calls) == 2
    assert "LENGTH CORRECTION" not in calls[0]["prompt"]
    assert "Your previous draft was 700 words" in calls[1]["prompt"]
    assert "short and current" in (pj.read_journal(PID) or "")


def test_second_draft_within_hard_limit_is_accepted(desk, monkeypatch):
    calls = _mock_model(monkeypatch, " ".join(["word"] * 700))
    assert jf.finalize(PID, trace_id="t-long2", draft="draft",
                       reconciliation={"executed": [], "not_executed": []},
                       outcome=pj.OUTCOME_FULL, ledger={})
    assert len(calls) == 2


def test_token_budget_leaves_room_for_thinking():
    # 8,000 tokens ran out mid-answer on thinking models; keep real headroom.
    assert jf.MAX_TOKENS >= 32000
    assert jf.TIMEOUT_SECONDS >= 600


def test_empty_candidate_is_recorded(desk, monkeypatch):
    _mock_model(monkeypatch, "```\n```")
    assert _fail_once_and_read_error(desk) == "empty candidate"


def test_journal_disabled_is_recorded(desk, monkeypatch):
    (desk / "config.json").write_text(json.dumps({"journal_enabled": False}))
    _mock_model(monkeypatch, "## Thesis\nx")
    assert _fail_once_and_read_error(desk) == "journal disabled"


def test_persistent_conflict_is_recorded(desk, monkeypatch):
    monkeypatch.setattr(pj, "commit_journal",
                        lambda *a, **k: (_ for _ in ()).throw(pj.JournalConflict("x")))
    _mock_model(monkeypatch, "## Thesis\nx")
    assert _fail_once_and_read_error(desk) == "journal conflict persisted"


def test_blocked_by_older_pending_is_recorded(desk, monkeypatch):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    jf.write_pending(PID, _pending("t2", "2026-07-27T11:00:00"))
    _mock_model(monkeypatch, "## Thesis\nx")
    rec = jf.build_reconciliation([], [])
    assert jf.finalize(PID, trace_id="t2", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={}) is False
    assert jf.last_failure_reason() == "blocked by older pending t1"


def test_reason_is_replaced_on_each_attempt_and_degrades_with_it(desk, monkeypatch):
    _fake_client(monkeypatch, response=_reply(stop_reason="max_tokens"))
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    for _ in range(jf.MAX_ATTEMPTS):
        jf.finalize_pending(PID)
    rec = jf.list_pending(PID)[0]
    assert rec["degraded"] is True and rec["attempts"] == jf.MAX_ATTEMPTS
    assert rec["last_error"] == "model stopped: max_tokens"
    assert jf.pending_health(PID)["degraded"] == 1


def test_success_clears_the_reason(desk, monkeypatch):
    _mock_model(monkeypatch, "## Thesis\nfine")
    rec = jf.build_reconciliation([], [])
    assert jf.finalize(PID, trace_id="ok1", draft="d", reconciliation=rec,
                       outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger={})
    assert jf.last_failure_reason() is None


def test_failure_reason_is_logged_for_the_drain_log(desk, monkeypatch, capsys):
    _fake_client(monkeypatch, response=_reply(stop_reason="max_tokens"))
    _fail_once_and_read_error(desk)
    out = capsys.readouterr().out
    assert "t1" in out and "model stopped: max_tokens" in out


# ─── The detached drain worker's output is kept ───────────────────────────────


def _capture_popen(monkeypatch):
    import subprocess
    seen = {}

    class _Fake:
        def __init__(self, argv, **kw):
            seen["argv"], seen["kw"] = argv, kw
            seen["stdout_name"] = getattr(kw.get("stdout"), "name", None)
            seen["stdout_closed_at_spawn"] = getattr(kw.get("stdout"), "closed", None)
    monkeypatch.setattr(subprocess, "Popen", _Fake)
    return seen


def test_drain_does_not_discard_worker_output(desk, monkeypatch):
    import subprocess
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    seen = _capture_popen(monkeypatch)
    _REAL_SCHEDULE(PID)
    kw = seen["kw"]
    assert kw["stdout"] is not subprocess.DEVNULL
    assert kw["stderr"] is not subprocess.DEVNULL
    assert kw["stderr"] == subprocess.STDOUT          # one interleaved log
    assert kw["start_new_session"] is True
    assert Path(seen["stdout_name"]) == jf.drain_log_path(PID)
    assert jf.drain_log_path(PID).parent == jf.pending_dir(PID)
    assert kw["env"]["PYTHONUNBUFFERED"] == "1"


def test_drain_log_does_not_count_as_a_pending_record(desk, monkeypatch):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    _capture_popen(monkeypatch)
    _REAL_SCHEDULE(PID)
    assert jf.drain_log_path(PID).exists()
    assert [r["trace_id"] for r in jf.list_pending(PID)] == ["t1"]


def test_drain_log_rotates_past_the_cap(desk, monkeypatch):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    monkeypatch.setattr(jf, "DRAIN_LOG_MAX_BYTES", 10)
    jf.drain_log_path(PID).write_text("x" * 50)
    _capture_popen(monkeypatch)
    _REAL_SCHEDULE(PID)
    rotated = jf.drain_log_path(PID).with_name("drain.log.1")
    assert rotated.read_text() == "x" * 50
    assert jf.drain_log_path(PID).stat().st_size == 0


def test_unwritable_drain_log_falls_back_without_failing_dispatch(desk, monkeypatch):
    import subprocess
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    monkeypatch.setattr(jf, "_open_drain_log", lambda pid: None)
    seen = _capture_popen(monkeypatch)
    _REAL_SCHEDULE(PID)                      # must not raise
    assert seen["kw"]["stdout"] is subprocess.DEVNULL


def test_journal_off_desk_is_not_dispatched(desk, monkeypatch):
    (desk / "config.json").write_text(json.dumps({"journal_enabled": False}))
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    seen = _capture_popen(monkeypatch)
    _REAL_SCHEDULE(PID)
    assert "argv" not in seen


def test_pending_health_reports_whether_the_journal_is_enabled(desk):
    jf.write_pending(PID, _pending("t1", "2026-07-27T10:00:00"))
    assert jf.pending_health(PID)["journal_enabled"] is True
    (desk / "config.json").write_text(json.dumps({"journal_enabled": False}))
    assert jf.pending_health(PID)["journal_enabled"] is False


# ─── Deferred entries are dated by their cycle (2026-12-20) ───────────────────
#
# A drain used to stamp the entry with ITS clock and ITS book while the prose
# described the original cycle: sprint-15's 12-05 cycle landed as a 12-18 entry.

CYCLE_A = "testdesk_20261205_130407_98fe"
CYCLE_B = "testdesk_20261206_101500_aa01"
CYCLE_C = "testdesk_20261207_140000_bb02"
BOOK = {"positions": 3, "cash": 1234.5, "trades": 9, "incubating": False}


def _cycle_record(trace_id, *, created_at=None, ledger=None, ticker="X", **extra):
    rec = _pending(trace_id, created_at or "2026-12-18T09:00:00", ticker=ticker)
    rec["ledger"] = dict(BOOK) if ledger is None else ledger
    rec.update(extra)
    return rec


def _history(desk):
    return [json.loads(line) for line in
            (desk / "journal_history.jsonl").read_text().splitlines() if line.strip()]


def test_drained_entry_is_dated_by_its_cycle_not_the_drain(desk, monkeypatch):
    jf.write_pending(PID, _cycle_record(CYCLE_A, ledger_at="2026-12-05T13:09:00"))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    assert jf.finalize_pending(PID)["committed"] == 1

    entry = _history(desk)[-1]
    assert entry["ts"] == "2026-12-05T13:04:07"
    assert entry["cycle_at"] == "2026-12-05T13:04:07"
    assert entry["written_at"][:10] == datetime.now().strftime("%Y-%m-%d")
    assert entry["ledger_basis"] == "cycle"
    text = pj.read_journal(PID)
    assert "EXECUTION RECORD 2026-12-05T13:04 " in text
    assert " · written " in text
    # the book is the cycle's, taken from the pending record, not the live ledger
    assert "LEDGER AT CYCLE TIME 2026-12-05T13:09" in text
    assert "3 open position(s) · $1,234.50 cash · 9 trade(s)" in text
    assert "LEDGER AT WRITE TIME" not in text


def test_record_without_a_captured_book_is_labelled_not_passed_off(desk, monkeypatch):
    jf.write_pending(PID, _cycle_record(CYCLE_A, ledger={}))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    jf.finalize_pending(PID)

    entry = _history(desk)[-1]
    assert entry["ts"] == "2026-12-05T13:04:07"
    assert entry["ledger_basis"] == "write_time"
    text = pj.read_journal(PID)
    assert "LEDGER AT WRITE TIME" in text and "LEDGER AT CYCLE TIME" not in text
    assert "this entry describes cycle 2026-12-05T13:04" in text
    assert "not that cycle's" in text


def test_cycle_time_falls_back_to_created_at_when_the_id_has_none(desk, monkeypatch):
    jf.write_pending(PID, _cycle_record("t1", created_at="2026-12-03T09:30:00"))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    jf.finalize_pending(PID)
    assert _history(desk)[-1]["ts"] == "2026-12-03T09:30:00"


def test_synchronous_finalize_still_stamps_now(desk, monkeypatch):
    _mock_model(monkeypatch, "## Thesis\nlive")
    jf.finalize(PID, trace_id=CYCLE_A, draft="d",
                reconciliation=jf.build_reconciliation([], []),
                outcome=pj.OUTCOME_INTENTIONAL_HOLD, ledger=dict(BOOK))
    entry = _history(desk)[-1]
    assert "cycle_at" not in entry
    assert entry["ts"][:10] == datetime.now().strftime("%Y-%m-%d")
    assert "LEDGER AT WRITE TIME" in pj.read_journal(PID)


def test_several_cycles_draining_at_once_land_in_cycle_order(desk, monkeypatch):
    # created in a scrambled order, with created_at values that would sort wrongly
    jf.write_pending(PID, _cycle_record(CYCLE_C, created_at="2026-12-18T09:00:01"))
    jf.write_pending(PID, _cycle_record(CYCLE_A, created_at="2026-12-18T09:00:03"))
    jf.write_pending(PID, _cycle_record(CYCLE_B, created_at="2026-12-18T09:00:02"))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    assert jf.finalize_pending(PID)["committed"] == 3

    entries = _history(desk)
    assert [e["trace_id"] for e in entries] == [CYCLE_A, CYCLE_B, CYCLE_C]
    stamps = [e["ts"] for e in entries]
    assert stamps == sorted(stamps)
    # the current journal is the newest cycle's
    assert f"trace={CYCLE_C}" in pj.read_journal(PID)


def test_finalizer_prompt_dates_the_cycle(desk, monkeypatch):
    jf.write_pending(PID, _cycle_record(CYCLE_A))
    calls = _mock_model(monkeypatch, "## Thesis\nrecovered")
    jf.finalize_pending(PID)
    assert "This cycle ran 2026-12-05 13:04" in calls[0]["prompt"]


def test_lookback_shows_the_cycle_date(desk, monkeypatch):
    for trace in (CYCLE_A, CYCLE_B):
        jf.write_pending(PID, _cycle_record(trace))
    _mock_model(monkeypatch, "## Thesis\nrecovered")
    jf.finalize_pending(PID)
    lb = pj.journal_lookback(PID, versions_back=1)
    assert lb["ts"].startswith("2026-12-05")
    assert lb["written_at"][:10] == datetime.now().strftime("%Y-%m-%d")


def test_unreconciled_block_shows_when_the_cycle_ran(desk):
    jf.write_pending(PID, _cycle_record(CYCLE_A, ticker="ZZZ"))
    assert "ran 2026-12-05T13:04" in jf.render_unreconciled_block(PID)


def test_capture_time_is_stamped_once_and_never_by_a_retry(desk, monkeypatch):
    jf.write_pending(PID, _cycle_record(CYCLE_A))
    assert jf.list_pending(PID)[0]["ledger_at"]
    # an old record that never had one must not acquire the drain's clock
    path = jf.pending_dir(PID) / f"{CYCLE_B}.json"
    path.write_text(json.dumps(_cycle_record(CYCLE_B)))
    (jf.pending_dir(PID) / f"{CYCLE_A}.json").unlink()
    monkeypatch.setattr(jf, "_call_model", lambda p, m, **k: None)
    assert jf.finalize_pending(PID)["blocked"] == CYCLE_B
    assert "ledger_at" not in json.loads(path.read_text())


# ─── Retry cap vs the legacy generic error ────────────────────────────────────


def _legacy(trace_id, created_at, attempts=3, error="finalization failed"):
    rec = _pending(trace_id, created_at, attempts=attempts)
    rec["last_error"] = error
    return rec


def test_records_that_only_failed_blind_are_not_degraded(desk):
    jf.write_pending(PID, _legacy("t1", "2026-12-01T10:00:00"))
    jf.write_pending(PID, _legacy("t2", "2026-12-01T11:00:00", attempts=2))
    assert jf.pending_health(PID)["degraded"] == 0
    assert all(jf.effective_attempts(r) == 0 for r in jf.list_pending(PID))


def test_a_recorded_failure_at_the_cap_stays_degraded(desk):
    jf.write_pending(PID, _legacy("t1", "2026-12-01T10:00:00",
                                  error="candidate too long: 950 words (limit 900)"))
    assert jf.pending_health(PID)["degraded"] == 1
    # a provider receipt is also a real reason, whatever last_error says
    rec = _legacy("t2", "2026-12-01T11:00:00")
    rec["openai_failure_receipts"] = [{"status": 500}]
    jf.write_pending(PID, rec)
    assert jf.pending_health(PID)["degraded"] == 2


def test_blind_record_at_the_cap_is_retried_and_can_commit(desk, monkeypatch):
    jf.write_pending(PID, _legacy("t1", "2026-12-01T10:00:00"))
    calls = _mock_model(monkeypatch, "## Thesis\nrecovered")
    summary = jf.finalize_pending(PID)
    assert len(calls) == 1 and summary["committed"] == 1
    assert jf.list_pending(PID) == []


def test_blind_record_that_fails_again_starts_a_fresh_count_with_a_reason(desk, monkeypatch):
    jf.write_pending(PID, _legacy("t1", "2026-12-01T10:00:00"))
    monkeypatch.setattr(jf, "_call_model", lambda p, m, **k: None)
    summary = jf.finalize_pending(PID)
    assert summary["blocked"] == "t1"
    rec = jf.list_pending(PID)[0]
    assert rec["attempts"] == 1                      # fresh count, not 4
    assert rec["attempts_before_reasons"] == 3       # audit trail kept
    assert rec["last_error"] != "finalization failed"
    assert not rec.get("degraded")
    # and a real reason counts toward the cap from here on
    for _ in range(jf.MAX_ATTEMPTS - 1):
        jf.finalize_pending(PID)
    assert jf._is_degraded(jf.list_pending(PID)[0])
