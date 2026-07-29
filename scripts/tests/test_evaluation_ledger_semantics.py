import json
from dataclasses import asdict

import pytest

from evaluation_ledger import (
    Cohort,
    EventDraft,
    EventType,
    LedgerError,
    _canonical_json,
    _hash_event,
    append_event,
    append_events,
    cohort_snapshot,
    read_events,
    verify_ledger,
)


NOW = "2026-07-29T14:30:00+00:00"


def _cohort(trace_id, cohort, members, *, stage="decision"):
    draft = cohort_snapshot(
        portfolio_id="desk",
        trace_id=trace_id,
        cohort=cohort,
        decision_session_date="2026-07-29",
        members=members,
        occurred_at=NOW,
        source="test",
        event_id=f"{trace_id}:cohort:{cohort.value}:{stage}",
    )
    return EventDraft(
        **{
            **draft.__dict__,
            "payload": {**draft.payload, "snapshot_stage": stage},
        }
    )


def complete_hold_cycle(trace_id="trace-1"):
    candidate = {"candidate_id": f"{trace_id}:c1", "ticker": "ABC"}
    member = {"member_id": candidate["candidate_id"], "symbol": "ABC", "weight": 1.0}
    return [
        EventDraft(
            "desk", trace_id, EventType.CYCLE_OPENED,
            {"decision_session_date": "2026-07-29", "analyze_mode": "test"},
            occurred_at=NOW, source="test", event_id=f"{trace_id}:open",
        ),
        _cohort(trace_id, Cohort.HOLDINGS, []),
        _cohort(trace_id, Cohort.CASH, [{"member_id": f"{trace_id}:cash", "symbol": "CASH", "weight": 1.0}]),
        _cohort(trace_id, Cohort.BENCHMARK, [{"member_id": f"{trace_id}:spy", "symbol": "SPY", "weight": 1.0}]),
        EventDraft(
            "desk", trace_id, EventType.BOARD_CAPTURED,
            {"expected_count": 1, "complete": True, "candidates": [candidate]},
            occurred_at=NOW, source="test", event_id=f"{trace_id}:board",
        ),
        EventDraft(
            "desk", trace_id, EventType.GATES_EVALUATED,
            {"input_count": 1, "survivor_count": 1, "outcomes": [{"candidate_id": candidate["candidate_id"], "passed": True, "reason_codes": []}]},
            occurred_at=NOW, source="test", event_id=f"{trace_id}:gates",
        ),
        _cohort(trace_id, Cohort.FULL_BOARD, [member]),
        _cohort(trace_id, Cohort.GATE_SURVIVORS, [member]),
        EventDraft(
            "desk", trace_id, EventType.MENU_PRESENTED, {"members": [member]},
            occurred_at=NOW, source="test", event_id=f"{trace_id}:menu",
        ),
        _cohort(trace_id, Cohort.PRESENTED_MENU, [member]),
        _cohort(trace_id, Cohort.MODEL_PROPOSED, []),
        _cohort(trace_id, Cohort.VALIDATOR_ACCEPTED, []),
        EventDraft(
            "desk", trace_id, EventType.CYCLE_CLOSED,
            {"disposition": "INTENTIONAL_HOLD", "decision_origin": "ai_model"},
            occurred_at=NOW, source="test", event_id=f"{trace_id}:closed",
        ),
    ]


def test_closed_hold_cycle_is_semantically_complete(tmp_path):
    path = tmp_path / "ledger.jsonl"
    appended = append_events(complete_hold_cycle(), path)
    result = verify_ledger(path)
    assert result.ok, result.errors
    assert result.event_count == len(appended)


def test_system_fallback_with_no_actions_is_not_mislabeled_as_model_hold(tmp_path):
    path = tmp_path / "system-fallback-no-actions.jsonl"
    drafts = complete_hold_cycle()
    drafts[-1] = EventDraft(
        "desk",
        "trace-1",
        EventType.CYCLE_CLOSED,
        {
            "disposition": "SYSTEM_FALLBACK_NO_ACTIONS",
            "decision_origin": "system_fallback",
        },
        occurred_at=NOW,
        source="test",
        event_id="trace-1:closed",
    )
    append_events(drafts, path)
    assert verify_ledger(path).ok

    mislabeled = tmp_path / "mislabeled-hold.jsonl"
    bad = complete_hold_cycle()
    bad[-1] = EventDraft(
        **{
            **bad[-1].__dict__,
            "payload": {
                "disposition": "INTENTIONAL_HOLD",
                "decision_origin": "system_fallback",
            },
        }
    )
    with pytest.raises(LedgerError, match="decision_origin=ai_model"):
        append_events(bad, mislabeled)


def test_open_cycle_prefix_is_allowed_but_an_early_close_is_refused(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_events(complete_hold_cycle()[:5], path)
    assert verify_ledger(path).ok
    with pytest.raises(LedgerError, match="closed cycle is missing"):
        append_event(complete_hold_cycle()[-1], path)


def test_hash_valid_but_semantically_impossible_trace_fails(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_events(complete_hold_cycle(), path)
    events = read_events(path)
    forged = []
    previous_hash = "0" * 64
    for event in events:
        raw = asdict(event)
        raw.pop("event_hash")
        raw["previous_hash"] = previous_hash
        if raw["event_type"] == EventType.GATES_EVALUATED.value:
            raw["payload"]["outcomes"][0]["candidate_id"] = "invented-candidate"
        raw["event_hash"] = _hash_event(raw)
        previous_hash = raw["event_hash"]
        forged.append(raw)
    path.write_text("".join(_canonical_json(raw) + "\n" for raw in forged))
    result = verify_ledger(path)
    assert not result.ok
    assert any("complete captured board" in error for error in result.errors)


def test_model_to_fill_referential_chain_is_enforced(tmp_path):
    path = tmp_path / "ledger.jsonl"
    prefix = complete_hold_cycle()[:-3]
    member = {"member_id": "p1", "proposal_id": "p1", "symbol": "ABC", "weight": 1.0, "action_type": "BUY"}
    drafts = [
        *prefix,
        EventDraft("desk", "trace-1", EventType.MODEL_PROPOSAL, {"ticker": "ABC", "action_type": "BUY", "requested_shares": 2, "decision_price": 10}, proposal_id="p1", occurred_at=NOW, source="test", event_id="p1:model"),
        _cohort("trace-1", Cohort.MODEL_PROPOSED, [member]),
        EventDraft("desk", "trace-1", EventType.VALIDATOR_DECISION, {"decision": "ACCEPT", "reason_codes": []}, proposal_id="p1", occurred_at=NOW, source="test", event_id="p1:validator"),
        _cohort("trace-1", Cohort.VALIDATOR_ACCEPTED, [member]),
        EventDraft("desk", "trace-1", EventType.HUMAN_DECISION, {"decision": "APPROVE"}, proposal_id="p1", occurred_at=NOW, source="test", event_id="p1:human"),
        _cohort("trace-1", Cohort.HUMAN_APPROVED, [member]),
        EventDraft("desk", "trace-1", EventType.EXECUTION_DECISION, {"decision": "EXECUTE", "reason_codes": []}, proposal_id="p1", occurred_at=NOW, source="test", event_id="p1:execution"),
        EventDraft("desk", "trace-1", EventType.FILL_RECORDED, {"transaction_id": "tx1", "ticker": "ABC", "action_type": "BUY", "shares": 2, "price": 10.1}, proposal_id="p1", occurred_at=NOW, source="test", event_id="p1:fill"),
        _cohort("trace-1", Cohort.FILLED, [member], stage="execution"),
        _cohort("trace-1", Cohort.HOLDINGS, [{"member_id": "holding:ABC", "symbol": "ABC", "weight": 1.0}], stage="post_execution"),
        _cohort("trace-1", Cohort.CASH, [{"member_id": "cash:post", "symbol": "CASH", "weight": 0.0}], stage="post_execution"),
        EventDraft("desk", "trace-1", EventType.CYCLE_CLOSED, {"disposition": "FILLED"}, occurred_at=NOW, source="test", event_id="trace-1:closed"),
    ]
    append_events(drafts, path)
    assert verify_ledger(path).ok

    # A fill without the human/execution chain is not merely incomplete; it is
    # a false fact and must fail even while the cycle remains open.
    bad_path = tmp_path / "bad.jsonl"
    append_events(prefix, bad_path)
    with pytest.raises(LedgerError, match="fills require"):
        append_event(drafts[-5], bad_path)


def _proposal_cycle(disposition, *, proposals=1):
    prefix = complete_hold_cycle()[:-3]
    members = [
        {
            "member_id": f"p{index}",
            "proposal_id": f"p{index}",
            "symbol": "ABC",
            "weight": 1.0,
            "action_type": "BUY",
        }
        for index in range(1, proposals + 1)
    ]
    drafts = [*prefix]
    for member in members:
        pid = member["proposal_id"]
        drafts.append(
            EventDraft(
                "desk", "trace-1", EventType.MODEL_PROPOSAL,
                {"ticker": "ABC", "action_type": "BUY", "requested_shares": 2, "decision_price": 10},
                proposal_id=pid, occurred_at=NOW, source="test", event_id=f"{pid}:model",
            )
        )
    drafts.append(_cohort("trace-1", Cohort.MODEL_PROPOSED, members))

    validation_rejected = disposition == "VALIDATION_REJECTED"
    for member in members:
        pid = member["proposal_id"]
        drafts.append(
            EventDraft(
                "desk", "trace-1", EventType.VALIDATOR_DECISION,
                {"decision": "REJECT" if validation_rejected else "ACCEPT", "reason_codes": (["POLICY"] if validation_rejected else [])},
                proposal_id=pid, occurred_at=NOW, source="test", event_id=f"{pid}:validator",
            )
        )
    accepted_members = [] if validation_rejected else members
    drafts.append(_cohort("trace-1", Cohort.VALIDATOR_ACCEPTED, accepted_members))

    if disposition in {"OPERATOR_REJECTED", "FILLED", "PARTIALLY_FILLED", "EXECUTION_DROPPED"}:
        operator_rejected = disposition == "OPERATOR_REJECTED"
        for member in accepted_members:
            pid = member["proposal_id"]
            drafts.append(
                EventDraft(
                    "desk", "trace-1", EventType.HUMAN_DECISION,
                    {"decision": "REJECT" if operator_rejected else "APPROVE"},
                    proposal_id=pid, occurred_at=NOW, source="test", event_id=f"{pid}:human",
                )
            )
        approved_members = [] if operator_rejected else accepted_members
        drafts.append(_cohort("trace-1", Cohort.HUMAN_APPROVED, approved_members))
    else:
        approved_members = []

    if disposition in {"FILLED", "PARTIALLY_FILLED", "EXECUTION_DROPPED"}:
        filled_members = []
        for index, member in enumerate(approved_members):
            pid = member["proposal_id"]
            should_fill = disposition == "FILLED" or (
                disposition == "PARTIALLY_FILLED" and index == 0
            )
            drafts.append(
                EventDraft(
                    "desk", "trace-1", EventType.EXECUTION_DECISION,
                    {"decision": "EXECUTE" if should_fill else "DROP", "reason_codes": ([] if should_fill else ["NO_FILL"])},
                    proposal_id=pid, occurred_at=NOW, source="test", event_id=f"{pid}:execution",
                )
            )
            if should_fill:
                drafts.append(
                    EventDraft(
                        "desk", "trace-1", EventType.FILL_RECORDED,
                        {"transaction_id": f"tx-{pid}", "ticker": "ABC", "action_type": "BUY", "shares": 2, "price": 10.1},
                        proposal_id=pid, occurred_at=NOW, source="test", event_id=f"{pid}:fill",
                    )
                )
                filled_members.append(member)
        drafts.append(_cohort("trace-1", Cohort.FILLED, filled_members, stage="execution"))
        if filled_members:
            drafts.extend(
                [
                    _cohort("trace-1", Cohort.HOLDINGS, [{"member_id": "holding:ABC", "symbol": "ABC", "weight": 1.0}], stage="post_execution"),
                    _cohort("trace-1", Cohort.CASH, [{"member_id": "cash:post", "symbol": "CASH", "weight": 0.0}], stage="post_execution"),
                ]
            )

    drafts.append(
        EventDraft(
            "desk", "trace-1", EventType.CYCLE_CLOSED,
            {"disposition": disposition}, occurred_at=NOW, source="test", event_id="trace-1:closed",
        )
    )
    return drafts


@pytest.mark.parametrize(
    "disposition,proposal_count",
    [
        ("VALIDATION_REJECTED", 1),
        ("SUPERSEDED", 1),
        ("INCUBATING_RESEARCH", 1),
        ("OPERATOR_REJECTED", 1),
        ("FILLED", 1),
        ("PARTIALLY_FILLED", 2),
        ("EXECUTION_DROPPED", 1),
    ],
)
def test_every_terminal_disposition_has_an_explicit_valid_shape(
    tmp_path, disposition, proposal_count
):
    path = tmp_path / f"{disposition}.jsonl"
    append_events(_proposal_cycle(disposition, proposals=proposal_count), path)
    result = verify_ledger(path)
    assert result.ok, result.errors


def test_disposition_cannot_lie_about_an_unresolved_or_mixed_terminal_shape(tmp_path):
    path = tmp_path / "lying-close.jsonl"
    drafts = _proposal_cycle("SUPERSEDED")
    drafts[-1] = EventDraft(
        "desk", "trace-1", EventType.CYCLE_CLOSED,
        {"disposition": "FILLED"}, occurred_at=NOW, source="test", event_id="trace-1:closed",
    )
    with pytest.raises(LedgerError, match="FILLED must resolve"):
        append_events(drafts, path)


def test_buy_press_may_reference_a_decision_holding_without_being_a_new_menu_name(tmp_path):
    path = tmp_path / "press.jsonl"
    drafts = complete_hold_cycle()[:-3]
    # The menu remains ABC.  Make HELD a real decision holding, then propose a
    # BUY press in HELD even though it is absent from the new-name menu.
    drafts[1] = _cohort(
        "trace-1",
        Cohort.HOLDINGS,
        [{"member_id": "holding:HELD", "symbol": "HELD", "weight": 1.0}],
    )
    press_member = {
        "member_id": "press-1",
        "proposal_id": "press-1",
        "symbol": "HELD",
        "weight": 1.0,
        "action_type": "BUY",
    }
    drafts.extend(
        [
            EventDraft(
                "desk", "trace-1", EventType.MODEL_PROPOSAL,
                {"ticker": "HELD", "action_type": "BUY", "requested_shares": 1, "decision_price": 10},
                proposal_id="press-1", occurred_at=NOW, source="test", event_id="press-1:model",
            ),
            _cohort("trace-1", Cohort.MODEL_PROPOSED, [press_member]),
        ]
    )
    append_events(drafts, path)
    assert verify_ledger(path).ok


def test_new_name_buy_still_has_to_come_from_the_presented_menu(tmp_path):
    path = tmp_path / "invented-buy.jsonl"
    drafts = _proposal_cycle("SUPERSEDED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "ticker": "INVENTED"}}
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value:
            member = {**draft.payload["members"][0], "symbol": "INVENTED"}
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": [member]}}
            )
    with pytest.raises(LedgerError, match="accepted new-name BUY"):
        append_events(drafts, path)


def test_malformed_proposal_is_preserved_then_truthfully_validation_rejected(tmp_path):
    path = tmp_path / "malformed-rejected.jsonl"
    drafts = _proposal_cycle("VALIDATION_REJECTED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        "ticker": "ABC",
                        "action_type": "BUY",
                        "requested_shares": float("nan"),
                        # decision_price was absent in the parsed response.
                        "raw": {"ticker": "ABC", "shares": float("nan")},
                    },
                }
            )
    append_events(drafts, path)
    result = verify_ledger(path)
    assert result.ok, result.errors
    proposal = next(
        event for event in read_events(path) if event.event_type == EventType.MODEL_PROPOSAL.value
    )
    assert proposal.payload["parse_status"] == "MALFORMED"
    assert proposal.payload["proposal_origin"] == "ai_model"
    assert proposal.payload["requested_shares"] == {"$nonfinite": "NaN"}
    assert proposal.payload["decision_price"] is None
    assert proposal.payload["raw"]["shares"] == {"$nonfinite": "NaN"}


def test_blank_ticker_proposal_is_preserved_rejected_and_excluded_from_ai_claim_set(tmp_path):
    path = tmp_path / "blank-ticker-rejected.jsonl"
    drafts = _proposal_cycle("VALIDATION_REJECTED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        "action_type": "BUY",
                        "requested_shares": 2,
                        "decision_price": 10,
                        "raw": {"ticker": "", "shares": 2, "price": 10},
                    },
                }
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value:
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": []}}
            )
    append_events(drafts, path)
    result = verify_ledger(path)
    assert result.ok, result.errors
    proposal = next(
        event for event in read_events(path) if event.event_type == EventType.MODEL_PROPOSAL.value
    )
    assert proposal.payload["ticker"] is None
    assert proposal.payload["parse_status"] == "MALFORMED"


@pytest.mark.parametrize(
    "action,ticker",
    [("BUY", "OFF_MENU"), ("SELL", "ABC"), ("TRIM", "ABC")],
)
def test_policy_invalid_raw_proposals_remain_valid_evidence_when_rejected(
    tmp_path, action, ticker
):
    path = tmp_path / f"rejected-{action.lower()}.jsonl"
    drafts = _proposal_cycle("VALIDATION_REJECTED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        **draft.payload,
                        "ticker": ticker,
                        "action_type": action,
                    },
                }
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value:
            member = {
                **draft.payload["members"][0],
                "symbol": ticker,
                "action_type": action,
            }
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": [member]}}
            )
    append_events(drafts, path)
    assert verify_ledger(path).ok


@pytest.mark.parametrize(
    "action,ticker,error",
    [
        ("BUY", "OFF_MENU", "accepted new-name BUY"),
        ("SELL", "ABC", "accepted SELL"),
        ("TRIM", "ABC", "accepted TRIM"),
    ],
)
def test_validator_cannot_accept_policy_invalid_proposals(
    tmp_path, action, ticker, error
):
    path = tmp_path / f"accepted-{action.lower()}.jsonl"
    drafts = _proposal_cycle("SUPERSEDED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        **draft.payload,
                        "ticker": ticker,
                        "action_type": action,
                    },
                }
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value:
            member = {
                **draft.payload["members"][0],
                "symbol": ticker,
                "action_type": action,
            }
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": [member]}}
            )
    with pytest.raises(LedgerError, match=error):
        append_events(drafts, path)


def test_mechanical_risk_fallback_held_sell_can_complete_without_menu_membership(tmp_path):
    path = tmp_path / "mechanical-fallback.jsonl"
    drafts = _proposal_cycle("FILLED")
    for index, draft in enumerate(drafts):
        if draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.HOLDINGS.value:
            members = (
                [{"member_id": "holding:HELD", "symbol": "HELD", "weight": 1.0}]
                if draft.payload.get("snapshot_stage") == "decision"
                else []
            )
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": members}}
            )
        elif draft.event_type == EventType.MENU_PRESENTED:
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {"members": []}}
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.PRESENTED_MENU.value:
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": []}}
            )
        elif draft.event_type == EventType.MODEL_PROPOSAL:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        **draft.payload,
                        "ticker": "HELD",
                        "action_type": "SELL",
                        "proposal_origin": "mechanical_risk_fallback",
                    },
                }
            )
        elif draft.event_type == EventType.COHORT_SNAPSHOT and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value:
            drafts[index] = EventDraft(
                **{**draft.__dict__, "payload": {**draft.payload, "members": []}}
            )
        elif draft.event_type == EventType.FILL_RECORDED:
            drafts[index] = EventDraft(
                **{
                    **draft.__dict__,
                    "payload": {
                        **draft.payload,
                        "ticker": "HELD",
                        "action_type": "SELL",
                    },
                }
            )
    mechanical = next(
        draft for draft in drafts if draft.event_type == EventType.MODEL_PROPOSAL
    )
    drafts.remove(mechanical)
    model_cohort_index = next(
        index
        for index, draft in enumerate(drafts)
        if draft.event_type == EventType.COHORT_SNAPSHOT
        and draft.payload.get("cohort") == Cohort.MODEL_PROPOSED.value
    )
    # Missing/thrown-client fallback is appended only after the AI claim-set
    # cohort has been frozen; it must not require rewriting prior evidence.
    drafts.insert(model_cohort_index + 1, mechanical)
    append_events(drafts, path)
    result = verify_ledger(path)
    assert result.ok, result.errors
    proposal = next(
        event for event in read_events(path) if event.event_type == EventType.MODEL_PROPOSAL.value
    )
    assert proposal.payload["proposal_origin"] == "mechanical_risk_fallback"
