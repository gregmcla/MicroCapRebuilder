import json
import fcntl
import multiprocessing
import time
from pathlib import Path

import pytest

from evaluation_ledger import (
    Cohort,
    EventDraft,
    EventType,
    LedgerError,
    append_event,
    append_events,
    cohort_snapshot,
    extract_trace_events,
    ledger_path,
    read_events,
    validate_draft,
    verify_ledger,
)


NOW = "2026-07-29T14:30:00+00:00"


def _open(*, event_id: str = "cycle-open") -> EventDraft:
    return EventDraft(
        portfolio_id="desk",
        trace_id="trace-1",
        event_type=EventType.CYCLE_OPENED,
        occurred_at=NOW,
        event_id=event_id,
        source="test",
        payload={"decision_session_date": "2026-07-29", "analyze_mode": "test"},
    )


def _draft(index: int, *, event_id: str | None = None, occurred_at=NOW) -> EventDraft:
    return EventDraft(
        portfolio_id="desk",
        trace_id="trace-1",
        proposal_id=f"proposal-{index}",
        event_type=EventType.COUNTERFACTUAL_OUTCOME,
        occurred_at=occurred_at,
        event_id=event_id,
        source="test",
        payload={
            "case_id": f"case-{index}",
            "member_id": f"member-{index}",
            "cohort": "full_board",
            "horizon_sessions": 1,
            "status": "MISSING_ASSET_BARS",
        },
    )


def _append_worker(path: str, start: int, count: int) -> None:
    for index in range(start, start + count):
        append_event(_draft(index, event_id=f"event-{index}"), path)


def test_append_is_hash_chained_and_queryable_by_trace_and_proposal(tmp_path):
    path = tmp_path / "ledger.jsonl"
    first = append_event(_open(), path)
    second = append_event(_draft(7, event_id="outcome-7"), path)

    verified = verify_ledger(path)
    assert verified.ok
    assert verified.event_count == 2
    assert second.previous_hash == first.event_hash
    assert read_events(path, proposal_id="proposal-7") == [second]
    assert len(read_events(path, trace_id="trace-1")) == 2


def test_retry_with_same_event_id_and_content_is_idempotent(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    draft = _draft(1, event_id="stable")
    first = append_event(draft, path)
    second = append_event(draft, path)
    assert first == second
    assert verify_ledger(path).event_count == 2


def test_retry_with_fixed_id_and_omitted_timestamp_reuses_original_time(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    draft = _draft(1, event_id="stable-no-time", occurred_at=None)
    first = append_event(draft, path)
    time.sleep(0.002)
    second = append_event(draft, path)
    assert second == first
    assert second.occurred_at == first.occurred_at
    assert verify_ledger(path).event_count == 2


def test_reusing_event_id_for_different_fact_fails_closed(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    append_event(_draft(1, event_id="stable"), path)
    with pytest.raises(LedgerError, match="different data"):
        append_event(_draft(2, event_id="stable"), path)


def test_tamper_is_detected_and_further_append_refused(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    append_event(_draft(1), path)
    lines = path.read_text().splitlines()
    raw = json.loads(lines[-1])
    raw["payload"]["disposition"] = "tampered"
    lines[-1] = json.dumps(raw)
    path.write_text("\n".join(lines) + "\n")

    assert not verify_ledger(path).ok
    with pytest.raises(LedgerError, match="invalid ledger"):
        append_event(_draft(2), path)


def test_genuine_multiprocess_contention_preserves_every_writer(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    context = multiprocessing.get_context("spawn")
    workers = [
        context.Process(target=_append_worker, args=(str(path), worker * 10, 10))
        for worker in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)
        assert worker.exitcode == 0

    result = verify_ledger(path)
    assert result.ok, result.errors
    assert result.event_count == 41
    events = read_events(path)
    assert [event.sequence for event in events] == list(range(1, 42))
    assert len({event.event_id for event in events}) == 41


def _hold_exclusive_lock(path: str, ready, release) -> None:
    with Path(path).open("r+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        ready.set()
        release.wait(10)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_worker(path: str, started, result) -> None:
    started.set()
    result.put(len(read_events(path)))


def test_reader_takes_a_real_shared_lock_against_a_writer(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    context = multiprocessing.get_context("spawn")
    writer_ready = context.Event()
    release_writer = context.Event()
    reader_started = context.Event()
    result = context.Queue()
    writer = context.Process(
        target=_hold_exclusive_lock,
        args=(str(path), writer_ready, release_writer),
    )
    reader = context.Process(
        target=_read_worker,
        args=(str(path), reader_started, result),
    )
    writer.start()
    assert writer_ready.wait(5)
    reader.start()
    assert reader_started.wait(5)
    time.sleep(0.15)
    assert reader.is_alive(), "reader bypassed the writer's exclusive flock"
    release_writer.set()
    reader.join(5)
    writer.join(5)
    assert reader.exitcode == 0
    assert writer.exitcode == 0
    assert result.get(timeout=1) == 1


def test_batch_append_uses_one_exclusive_lock_and_one_ordered_chain(tmp_path, monkeypatch):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    real_flock = fcntl.flock
    exclusive_calls = []

    def counted(fd, operation):
        if operation == fcntl.LOCK_EX:
            exclusive_calls.append(fd)
        return real_flock(fd, operation)

    monkeypatch.setattr("evaluation_ledger.fcntl.flock", counted)
    appended = append_events(
        [_draft(index, event_id=f"batch-{index}") for index in range(5)], path
    )
    assert len(exclusive_calls) == 1
    assert [event.sequence for event in appended] == [2, 3, 4, 5, 6]
    assert verify_ledger(path).ok


def test_cohort_contract_represents_every_required_attribution_stage():
    for cohort in Cohort:
        symbol = "CASH" if cohort is Cohort.CASH else ("SPY" if cohort is Cohort.BENCHMARK else "ABC")
        draft = cohort_snapshot(
            portfolio_id="desk",
            trace_id="trace-1",
            cohort=cohort,
            decision_session_date="2026-07-29",
            members=[{"member_id": f"{cohort.value}-1", "symbol": symbol, "weight": 1.0}],
            occurred_at=NOW,
        )
        assert draft.payload["cohort"] == cohort.value


def test_cash_cohort_cannot_smuggle_an_equity_member():
    with pytest.raises(LedgerError, match="symbol CASH"):
        cohort_snapshot(
            portfolio_id="desk",
            trace_id="trace-1",
            cohort=Cohort.CASH,
            decision_session_date="2026-07-29",
            members=[{"member_id": "bad", "symbol": "AAPL"}],
        )


@pytest.mark.parametrize(
    "event_type",
    [
        EventType.MODEL_PROPOSAL,
        EventType.VALIDATOR_DECISION,
        EventType.HUMAN_DECISION,
        EventType.EXECUTION_DECISION,
        EventType.FILL_RECORDED,
    ],
)
def test_proposal_level_events_require_proposal_identity(event_type):
    payloads = {
        EventType.MODEL_PROPOSAL: {
            "ticker": "ABC", "action_type": "BUY", "requested_shares": 1, "decision_price": 10,
        },
        EventType.VALIDATOR_DECISION: {"decision": "ACCEPT", "reason_codes": []},
        EventType.HUMAN_DECISION: {"decision": "APPROVE"},
        EventType.EXECUTION_DECISION: {"decision": "ACCEPT", "reason_codes": []},
        EventType.FILL_RECORDED: {
            "transaction_id": "tx", "ticker": "ABC", "action_type": "BUY", "shares": 1, "price": 10,
        },
    }
    with pytest.raises(LedgerError, match="proposal_id"):
        validate_draft(
            EventDraft(
                portfolio_id="desk",
                trace_id="trace-1",
                event_type=event_type,
                payload=payloads[event_type],
            )
        )


def test_complete_board_count_must_be_truthful():
    with pytest.raises(LedgerError, match="complete board"):
        validate_draft(
            EventDraft(
                portfolio_id="desk",
                trace_id="trace-1",
                event_type=EventType.BOARD_CAPTURED,
                payload={
                    "expected_count": 2,
                    "complete": True,
                    "candidates": [{"candidate_id": "c1", "ticker": "ABC"}],
                },
            )
        )


def test_gate_event_must_account_for_every_candidate_and_survivor():
    valid = EventDraft(
        portfolio_id="desk",
        trace_id="trace-1",
        event_type=EventType.GATES_EVALUATED,
        payload={
            "input_count": 2,
            "survivor_count": 1,
            "outcomes": [
                {"candidate_id": "c1", "passed": True, "reason_codes": []},
                {"candidate_id": "c2", "passed": False, "reason_codes": ["MIN_SCORE"]},
            ],
        },
    )
    assert validate_draft(valid).payload["survivor_count"] == 1
    with pytest.raises(LedgerError, match="equal passed"):
        validate_draft(
            EventDraft(
                portfolio_id="desk",
                trace_id="trace-1",
                event_type=EventType.GATES_EVALUATED,
                payload={**valid.payload, "survivor_count": 2},
            )
        )


def test_data_root_is_resolved_per_call(monkeypatch, tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    monkeypatch.setenv("MCR_DATA_DIR", str(first))
    assert ledger_path("desk").is_relative_to(first)
    monkeypatch.setenv("MCR_DATA_DIR", str(second))
    assert ledger_path("desk").is_relative_to(second)


@pytest.mark.parametrize("unsafe", ["../outside", "a/b", "..", "."])
def test_portfolio_id_cannot_escape_the_data_root(unsafe):
    with pytest.raises(LedgerError, match="safe path component"):
        ledger_path(unsafe)


def test_extract_trace_reuses_current_trace_without_inventing_absent_facts():
    trace = {
        "trace_id": "trace-1",
        "portfolio_id": "desk",
        "portfolio_name": "Desk",
        "analyze_mode": "full",
        "branch": "ai_driven",
        "started_at": NOW,
        "steps": [
            {
                "step_type": "watchlist_scoring",
                "started_at": NOW,
                "total_scored": 1,
                "threshold_applied": 50,
                "threshold_enforced": False,
                "candidates": [{"ticker": "ABC", "score": 72}],
            },
            {
                "step_type": "ai_allocator_prompt",
                "started_at": NOW,
                "candidate_count": 1,
                "prompt_text": "  ABC: score=72/100, $10.00",
            },
            {
                "step_type": "ai_allocator_parse",
                "started_at": NOW,
                "parsed_buys": [
                    {"_proposal_id": "p1", "ticker": "ABC", "shares": 5, "price": 10}
                ],
                "parsed_sells": [],
                "parsed_trims": [],
            },
            {
                "step_type": "ai_allocator_validate",
                "started_at": NOW,
                "validations": [
                    {"proposal_id": "p1", "accepted": True, "modifications": []}
                ],
            },
        ],
        "execute_step": {
            "started_at": NOW,
            "transactions_written": [
                {
                    "proposal_id": "p1",
                    "transaction_id": "tx1",
                    "ticker": "ABC",
                    "action": "BUY",
                    "shares": 5,
                    "price": 10.1,
                }
            ],
        },
    }
    extracted = extract_trace_events(trace)
    types = [event.event_type for event in extracted.events]
    assert EventType.BOARD_CAPTURED in types
    assert EventType.MENU_PRESENTED in types
    assert EventType.MODEL_PROPOSAL in types
    assert EventType.VALIDATOR_DECISION in types
    assert EventType.FILL_RECORDED in types
    assert EventType.HUMAN_DECISION not in types
    board = next(event for event in extracted.events if event.event_type is EventType.BOARD_CAPTURED)
    assert board.payload["complete"] is False
    assert board.payload["capture_stage"] == "post_gate_legacy_trace"
    assert any("human decisions require" in gap for gap in extracted.gaps)
    assert any("post-gate board" in gap for gap in extracted.gaps)
    assert any("candidate gate failures" in gap for gap in extracted.gaps)


def test_nonfinite_payloads_are_refused_before_disk_write(tmp_path):
    with pytest.raises(LedgerError, match="non-finite"):
        append_event(
            EventDraft(
                portfolio_id="desk",
                trace_id="trace-1",
                event_type=EventType.CYCLE_CLOSED,
                payload={"disposition": "done", "bad": float("nan")},
            ),
            tmp_path / "ledger.jsonl",
        )
    assert not (tmp_path / "ledger.jsonl").exists()


# 2026-10-31: appends re-verified MAX's whole 213 MB ledger three times per
# write. A process now remembers the bytes it verified and re-checks only what
# follows them; these pin that the shortcut never weakens the check.

def test_verified_prefix_is_reused_and_agrees_with_a_full_check(tmp_path, monkeypatch):
    import evaluation_ledger

    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    append_event(_draft(1, event_id="one"), path)
    seen: list[int] = []
    real = evaluation_ledger.verify_events

    def spy(events, **kwargs):
        seen.append(kwargs.get("verified_prefix", 0))
        return real(events, **kwargs)

    monkeypatch.setattr(evaluation_ledger, "verify_events", spy)
    append_event(_draft(2, event_id="two"), path)
    incremental = verify_ledger(path)
    assert seen and all(prefix == 2 for prefix in seen[:1]) and seen[-1] == 3

    evaluation_ledger._VERIFIED_PREFIX.clear()
    full = verify_ledger(path)
    assert seen[-1] == 0
    assert incremental == full and full.ok and full.event_count == 3


def test_same_length_tamper_inside_a_verified_prefix_is_still_caught(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    append_event(_draft(1, event_id="one"), path)
    assert verify_ledger(path).ok
    data = path.read_bytes()
    tampered = data.replace(b"MISSING_ASSET_BARS", b"MISSING_ASSET_BARZ", 1)
    assert len(tampered) == len(data) and tampered != data
    path.write_bytes(tampered)

    assert not verify_ledger(path).ok
    with pytest.raises(LedgerError, match="invalid ledger"):
        append_event(_draft(2, event_id="two"), path)


def test_appended_trace_is_still_checked_for_lifecycle_rules(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_event(_open(), path)
    assert verify_ledger(path).ok
    orphan = _draft(5, event_id="orphan")
    orphan = EventDraft(**{**orphan.__dict__, "trace_id": "trace-without-open"})
    with pytest.raises(LedgerError, match="semantically invalid"):
        append_event(orphan, path)
    assert verify_ledger(path).event_count == 1
