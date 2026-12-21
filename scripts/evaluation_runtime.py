#!/usr/bin/env python3
"""Fail-soft live adapters for the append-only evaluation ledger.

The trading lifecycle owns trading.  This module only observes facts at the
source and writes evaluation evidence.  Every public writer catches its own
failure, logs a loud ``EVALUATION TELEMETRY FAILURE`` message, and returns
False/zero so evidence outages can never change analysis, approval, execution,
or ingest semantics.

All identities are deterministic and every event has an explicit timestamp.
On a retry, an existing event with identical facts is reused even when the
caller no longer knows the original wall-clock timestamp (notably a blocked
execute retried later).  Reusing an ID for different facts remains an error.
"""

from __future__ import annotations

import gc
import hashlib
import logging
import math
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from evaluation_ledger import (
    Cohort,
    EventDraft,
    EventType,
    append_event,
    append_events,
    cohort_snapshot,
    ledger_path,
    read_events,
    validate_draft,
)


logger = logging.getLogger(__name__)
DEFAULT_HORIZONS = (1, 5, 20)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def stable_id(*parts: Any) -> str:
    encoded = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def candidate_id(trace_id: str, ticker: str) -> str:
    return stable_id("candidate", trace_id, str(ticker).strip().upper())


def _finite(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _same_fact(existing, draft: EventDraft) -> bool:
    # Compare against the ledger's normalized representation. Validation adds
    # durable defaults (for example MODEL_PROPOSAL parse_status/origin), so a
    # retry of the caller's original raw draft must not look like conflicting
    # data merely because the stored event has those schema-owned fields.
    clean = validate_draft(draft)
    event_type = (
        clean.event_type.value
        if isinstance(clean.event_type, EventType)
        else str(clean.event_type)
    )
    return (
        existing.portfolio_id == clean.portfolio_id
        and existing.trace_id == clean.trace_id
        and existing.proposal_id == clean.proposal_id
        and existing.event_type == event_type
        and existing.source == clean.source
        and existing.payload == dict(clean.payload)
    )


def record_event(draft: EventDraft) -> bool:
    """Append one live fact without ever affecting the caller's semantics."""

    try:
        if not draft.event_id:
            raise ValueError("live evaluation events require a stable event_id")
        if not draft.occurred_at:
            raise ValueError("live evaluation events require an explicit occurred_at")
        path = ledger_path(draft.portfolio_id)
        for existing in read_events(path, verify=True):
            if existing.event_id != draft.event_id:
                continue
            if not _same_fact(existing, draft):
                raise ValueError(
                    f"stable event_id {draft.event_id} already represents different facts"
                )
            return True
        append_event(draft, path=path)
        return True
    except Exception:
        logger.exception(
            "EVALUATION TELEMETRY FAILURE portfolio=%s trace=%s type=%s event=%s; "
            "trading lifecycle continues",
            getattr(draft, "portfolio_id", None),
            getattr(draft, "trace_id", None),
            getattr(draft, "event_type", None),
            getattr(draft, "event_id", None),
        )
        return False


def record_events(drafts: Iterable[EventDraft], *, trusted_ledger: bool = False) -> int:
    """Append a batch of stable-ID events, one ledger transaction per desk.

    ``trusted_ledger`` is for a caller that has just verified the whole ledger
    and built its drafts from it (post-ingest grading): it skips the pre-read
    that finds already-recorded IDs. The append itself stays idempotent and
    fail-closed: an existing ID with identical facts is reused, and one with
    different facts raises and is logged, exactly as without the flag.
    """
    batch = list(drafts)
    if not batch:
        return 0
    succeeded = 0
    by_portfolio: dict[str, list[EventDraft]] = {}
    for draft in batch:
        by_portfolio.setdefault(str(draft.portfolio_id), []).append(draft)
    for portfolio_id, group in by_portfolio.items():
        try:
            if any(not draft.event_id or not draft.occurred_at for draft in group):
                raise ValueError(
                    "live evaluation events require stable event_id and explicit occurred_at"
                )
            path = ledger_path(portfolio_id)
            existing_by_id = (
                {} if trusted_ledger else
                {event.event_id: event for event in read_events(path, verify=True)}
            )
            pending = []
            for draft in group:
                existing = existing_by_id.get(str(draft.event_id))
                if existing is not None:
                    if not _same_fact(existing, draft):
                        raise ValueError(
                            f"stable event_id {draft.event_id} already represents different facts"
                        )
                    succeeded += 1
                    continue
                pending.append(draft)
            if pending:
                # The foundation's batch API owns the single ledger lock. The
                # hardening pass makes this one parse/fsync transaction rather
                # than O(n²) one-line appends during a large post-ingest grade.
                append_events(pending, path=path)
                succeeded += len(pending)
        except Exception:
            logger.exception(
                "EVALUATION TELEMETRY FAILURE portfolio=%s batch=%d; "
                "trading lifecycle continues",
                portfolio_id, len(group),
            )
    return succeeded


def _cohort(
    *,
    portfolio_id: str,
    trace_id: str,
    cohort: Cohort,
    decision_session_date: str,
    members: Sequence[Mapping[str, Any]],
    occurred_at: str,
    stage: str,
) -> EventDraft:
    clean_members = [dict(member) for member in members]
    draft = cohort_snapshot(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=cohort,
        decision_session_date=decision_session_date,
        members=clean_members,
        occurred_at=occurred_at,
        source="evaluation_runtime",
        event_id=stable_id(trace_id, "cohort", cohort.value, stage),
    )
    payload = dict(draft.payload)
    payload["snapshot_stage"] = stage
    return EventDraft(
        portfolio_id=draft.portfolio_id,
        trace_id=draft.trace_id,
        event_type=draft.event_type,
        payload=payload,
        occurred_at=draft.occurred_at,
        source=draft.source,
        event_id=draft.event_id,
    )


def _position_members(state) -> list[dict]:
    if state.positions is None or state.positions.empty:
        return []
    equity = float(state.total_equity or 0.0)
    members = []
    for _, row in state.positions.iterrows():
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        market_value = _finite(row.get("market_value")) or 0.0
        members.append({
            "member_id": stable_id("holding", ticker),
            "symbol": ticker,
            "weight": float(market_value) / equity if equity > 0 else 0.0,
            "shares": _finite(row.get("shares")),
            "market_value": market_value,
        })
    return members


def record_cycle_open(state, trace, mode: str) -> bool:
    occurred_at = str(trace.started_at)
    trace_id = str(trace.trace_id)
    portfolio_id = str(state.portfolio_id)
    decision_date = occurred_at[:10]
    benchmark = str(
        state.config.get("benchmark_symbol")
        or getattr(state.regime_analysis, "benchmark_symbol", None)
        or "SPY"
    ).upper()
    drafts = [
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.CYCLE_OPENED,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "cycle-opened"),
            payload={
                "decision_session_date": decision_date,
                "analyze_mode": mode,
                "branch": trace.branch,
            },
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.HOLDINGS,
            decision_session_date=decision_date,
            members=_position_members(state),
            occurred_at=occurred_at,
            stage="decision",
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.CASH,
            decision_session_date=decision_date,
            members=[{
                "member_id": stable_id(trace_id, "cash", "decision"),
                "symbol": "CASH",
                "weight": (
                    float(state.cash or 0.0) / float(state.total_equity)
                    if float(state.total_equity or 0.0) > 0 else 0.0
                ),
                "value": float(state.cash or 0.0),
            }],
            occurred_at=occurred_at,
            stage="decision",
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.BENCHMARK,
            decision_session_date=decision_date,
            members=[{
                "member_id": stable_id(trace_id, "benchmark", benchmark),
                "symbol": benchmark,
                "weight": 1.0,
                "asset_kind": "benchmark",
            }],
            occurred_at=occurred_at,
            stage="decision",
        ),
    ]
    return record_events(drafts) == len(drafts)


def record_board_and_gates(
    *,
    portfolio_id: str,
    trace_id: str,
    occurred_at: str,
    input_tickers: Sequence[str],
    scored_candidates: Sequence[Mapping[str, Any]],
    gate_outcomes: Sequence[Mapping[str, Any]],
    survivors: Sequence[Mapping[str, Any]],
) -> bool:
    scored_by_ticker = {
        str(candidate.get("ticker") or "").strip().upper(): candidate
        for candidate in scored_candidates
    }
    outcomes_by_ticker = {
        str(outcome.get("ticker") or "").strip().upper(): dict(outcome)
        for outcome in gate_outcomes
    }
    candidates = []
    outcomes = []
    full_members = []
    survivor_members = []
    survivor_symbols = {
        str(candidate.get("ticker") or "").strip().upper()
        for candidate in survivors
    }
    for rank, raw_ticker in enumerate(input_tickers, 1):
        ticker = str(raw_ticker).strip().upper()
        if not ticker:
            continue
        candidate = scored_by_ticker.get(ticker)
        cid = candidate_id(trace_id, ticker)
        score_status = "SCORED" if candidate is not None else "SCORING_MISSING"
        candidates.append({
            "candidate_id": cid,
            "ticker": ticker,
            "input_rank": rank,
            "score_status": score_status,
            "score": _finite((candidate or {}).get("composite_score")),
            "decision_price": _finite((candidate or {}).get("current_price")),
            "data_completeness": _finite((candidate or {}).get("data_completeness")),
        })
        member = {
            "member_id": cid,
            "symbol": ticker,
            "weight": 1.0,
            "input_rank": rank,
            "score_status": score_status,
        }
        full_members.append(member)
        if candidate is None:
            outcomes.append({
                "candidate_id": cid,
                "passed": False,
                "reason_codes": ["SCORING_MISSING"],
            })
        else:
            gate = outcomes_by_ticker.get(ticker, {})
            passed = bool(gate.get("passed", ticker in survivor_symbols))
            outcomes.append({
                "candidate_id": cid,
                "passed": passed,
                "reason_codes": list(gate.get("reason_codes") or []),
                "would_fail_reason_codes": list(
                    gate.get("would_fail_reason_codes") or []
                ),
                "suspended_gates": list(gate.get("suspended_gates") or []),
            })
            if passed:
                survivor_members.append({**member, "score": _finite(candidate.get("composite_score"))})

    decision_date = str(occurred_at)[:10]
    drafts = [
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.BOARD_CAPTURED,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "board"),
            payload={
                "expected_count": len(candidates),
                "complete": True,
                "capture_stage": "pre_gate_scoring_inputs",
                "candidates": candidates,
            },
        ),
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.GATES_EVALUATED,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "gates"),
            payload={
                "input_count": len(candidates),
                "survivor_count": sum(1 for outcome in outcomes if outcome["passed"]),
                "outcomes": outcomes,
            },
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.FULL_BOARD,
            decision_session_date=decision_date,
            members=full_members,
            occurred_at=occurred_at,
            stage="decision",
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.GATE_SURVIVORS,
            decision_session_date=decision_date,
            members=survivor_members,
            occurred_at=occurred_at,
            stage="decision",
        ),
    ]
    return record_events(drafts) == len(drafts)


def record_menu(
    *, portfolio_id: str, trace_id: str, occurred_at: str,
    candidates: Sequence[Mapping[str, Any]],
) -> bool:
    members = []
    for rank, candidate in enumerate(candidates, 1):
        ticker = str(candidate.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        members.append({
            "member_id": candidate_id(trace_id, ticker),
            "symbol": ticker,
            "weight": 1.0,
            "rank": rank,
            "decision_price": _finite(candidate.get("current_price")),
        })
    drafts = [
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.MENU_PRESENTED,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "menu"),
            payload={"members": members, "complete": True},
        ),
        _cohort(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            cohort=Cohort.PRESENTED_MENU,
            decision_session_date=occurred_at[:10],
            members=members,
            occurred_at=occurred_at,
            stage="decision",
        ),
    ]
    return record_events(drafts) == len(drafts)


def _proposal_rows(allocation_data: Mapping[str, Any]) -> list[dict]:
    rows = []
    for key, action_type in (
        ("allocation_plan", "BUY"), ("sells", "SELL"), ("trims", "TRIM")
    ):
        for item in allocation_data.get(key) or []:
            if not isinstance(item, Mapping):
                continue
            proposal_id = str(item.get("_proposal_id") or "").strip()
            ticker = str(item.get("ticker") or "").strip().upper()
            # Identity precedes judgement. Retain every stamped proposal even
            # when ticker or numeric fields are missing/malformed; the ledger
            # marks the raw evidence MALFORMED and validation rejects it.
            if proposal_id:
                rows.append({
                    "proposal_id": proposal_id,
                    "ticker": ticker,
                    "action_type": action_type,
                    "shares": item.get("shares"),
                    "price": item.get("price"),
                    "raw": dict(item),
                })
    return rows


def record_model_proposals(
    *, portfolio_id: str, trace_id: str, occurred_at: str,
    allocation_data: Mapping[str, Any],
) -> bool:
    rows = _proposal_rows(allocation_data)
    drafts: list[EventDraft] = []
    members = []
    for row in rows:
        pid = row["proposal_id"]
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=pid,
            event_type=EventType.MODEL_PROPOSAL,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "model-proposal", pid),
            payload={
                "ticker": row["ticker"],
                "action_type": row["action_type"],
                "requested_shares": row["shares"],
                "decision_price": row["price"],
                "proposal_origin": "ai_model",
            },
        ))
        if row["ticker"]:
            members.append({
                "member_id": pid,
                "proposal_id": pid,
                "symbol": row["ticker"],
                "weight": 1.0,
                "action_type": row["action_type"],
            })
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.MODEL_PROPOSED,
        decision_session_date=occurred_at[:10],
        members=members,
        occurred_at=occurred_at,
        stage="decision",
    ))
    return record_events(drafts) == len(drafts)


def record_validator_decisions(
    *, portfolio_id: str, trace_id: str, occurred_at: str,
    allocation_data: Mapping[str, Any], accepted_actions: Sequence[Any],
) -> bool:
    rows = _proposal_rows(allocation_data)
    accepted = {
        str(action.original.proposal_id): action
        for action in accepted_actions
        if getattr(action.original, "proposal_id", None)
    }
    drafts: list[EventDraft] = []
    members = []
    for row in rows:
        pid = row["proposal_id"]
        action = accepted.get(pid)
        if action is None:
            decision = "REJECT"
            reasons = [str(row["raw"].get("_validation_status") or "VALIDATION_REJECTED")]
            authorized = 0
        else:
            authorized = int(
                getattr(action, "modified_shares", None)
                or action.original.shares
            )
            requested = int(float(row["shares"]))
            decision = "RESIZE" if authorized != requested else "ACCEPT"
            reasons = [] if decision == "ACCEPT" else ["AUTHORIZED_SIZE_CHANGED"]
            members.append({
                "member_id": pid,
                "proposal_id": pid,
                "symbol": row["ticker"],
                "weight": 1.0,
                "action_type": row["action_type"],
                "authorized_shares": authorized,
            })
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=pid,
            event_type=EventType.VALIDATOR_DECISION,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "validator", pid),
            payload={
                "decision": decision,
                "reason_codes": reasons,
                "authorized_shares": authorized,
            },
        ))
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.VALIDATOR_ACCEPTED,
        decision_session_date=occurred_at[:10],
        members=members,
        occurred_at=occurred_at,
        stage="decision",
    ))
    return record_events(drafts) == len(drafts)


def record_mechanical_fallback(
    *,
    portfolio_id: str,
    trace_id: str,
    occurred_at: str,
    allocation_data: Mapping[str, Any] | None,
    layer1_actions: Sequence[Any],
    menu_was_presented: bool,
) -> bool:
    """Resolve an allocator outage without calling risk sells model-authored.

    A missing client fails before a menu exists; a thrown client can fail after
    the AI menu and even parsed proposal facts are already append-only.  This
    one adapter handles both shapes: the AI claim set (if any) remains the
    model cohort and is validator-rejected, while Layer-1 risk actions carry an
    explicit ``mechanical_risk_fallback`` origin and are validator-accepted.
    """

    ai_rows = _proposal_rows(allocation_data or {})
    drafts: list[EventDraft] = []
    decision_date = occurred_at[:10]
    if not menu_was_presented:
        drafts.extend([
            EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                event_type=EventType.MENU_PRESENTED,
                occurred_at=occurred_at,
                source="mechanical_risk_fallback",
                event_id=stable_id(trace_id, "menu"),
                payload={
                    "members": [],
                    "complete": True,
                    "presentation_status": "SKIPPED_AI_UNAVAILABLE",
                },
            ),
            _cohort(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                cohort=Cohort.PRESENTED_MENU,
                decision_session_date=decision_date,
                members=[],
                occurred_at=occurred_at,
                stage="decision",
            ),
        ])

    ai_members = []
    for row in ai_rows:
        pid = row["proposal_id"]
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=pid,
            event_type=EventType.MODEL_PROPOSAL,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "model-proposal", pid),
            payload={
                "ticker": row["ticker"],
                "action_type": row["action_type"],
                "requested_shares": row["shares"],
                "decision_price": row["price"],
                "proposal_origin": "ai_model",
            },
        ))
        if row["ticker"]:
            ai_members.append({
                "member_id": pid,
                "proposal_id": pid,
                "symbol": row["ticker"],
                "weight": 1.0,
                "action_type": row["action_type"],
            })
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.MODEL_PROPOSED,
        decision_session_date=decision_date,
        members=ai_members,
        occurred_at=occurred_at,
        stage="decision",
    ))

    fallback_rows = []
    for action in layer1_actions:
        pid = str(getattr(action, "proposal_id", None) or "").strip()
        ticker = str(getattr(action, "ticker", None) or "").strip().upper()
        if not pid or not ticker:
            continue
        row = {
            "proposal_id": pid,
            "ticker": ticker,
            "action_type": str(getattr(action, "action_type", "SELL")).upper(),
            "shares": getattr(action, "shares", None),
            "price": getattr(action, "price", None),
        }
        fallback_rows.append(row)
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=pid,
            event_type=EventType.MODEL_PROPOSAL,
            occurred_at=occurred_at,
            source="mechanical_risk_fallback",
            event_id=stable_id(trace_id, "fallback-proposal", pid),
            payload={
                "ticker": ticker,
                "action_type": row["action_type"],
                "requested_shares": row["shares"],
                "decision_price": row["price"],
                "proposal_origin": "mechanical_risk_fallback",
            },
        ))

    accepted_members = []
    for row in ai_rows:
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=row["proposal_id"],
            event_type=EventType.VALIDATOR_DECISION,
            occurred_at=occurred_at,
            source="mechanical_risk_fallback",
            event_id=stable_id(trace_id, "validator", row["proposal_id"]),
            payload={
                "decision": "REJECT",
                "reason_codes": ["ALLOCATOR_FAILED_BEFORE_VALIDATION_COMPLETED"],
                "authorized_shares": 0,
            },
        ))
    for row in fallback_rows:
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=row["proposal_id"],
            event_type=EventType.VALIDATOR_DECISION,
            occurred_at=occurred_at,
            source="mechanical_risk_fallback",
            event_id=stable_id(trace_id, "validator", row["proposal_id"]),
            payload={
                "decision": "ACCEPT",
                "reason_codes": ["MECHANICAL_RISK_FALLBACK"],
                "authorized_shares": row["shares"],
            },
        ))
        accepted_members.append({
            "member_id": row["proposal_id"],
            "proposal_id": row["proposal_id"],
            "symbol": row["ticker"],
            "weight": 1.0,
            "action_type": row["action_type"],
            "authorized_shares": row["shares"],
            "proposal_origin": "mechanical_risk_fallback",
        })
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.VALIDATOR_ACCEPTED,
        decision_session_date=decision_date,
        members=accepted_members,
        occurred_at=occurred_at,
        stage="decision",
    ))
    return record_events(drafts) == len(drafts)


def record_human_decisions(
    *, portfolio_id: str, trace_id: str, occurred_at: str,
    proposals: Sequence[Mapping[str, Any]], selected_proposal_ids: Sequence[str] | None,
    source: str,
) -> bool:
    all_ids = [str(proposal.get("proposal_id") or "").strip() for proposal in proposals]
    selected = set(all_ids if selected_proposal_ids is None else selected_proposal_ids)
    drafts: list[EventDraft] = []
    members = []
    for proposal in proposals:
        pid = str(proposal.get("proposal_id") or "").strip()
        if not pid:
            continue
        approved = pid in selected
        drafts.append(EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            proposal_id=pid,
            event_type=EventType.HUMAN_DECISION,
            occurred_at=occurred_at,
            source="evaluation_runtime",
            event_id=stable_id(trace_id, "human", pid),
            payload={
                "decision": "APPROVE" if approved else "REJECT",
                "operator_surface": source,
            },
        ))
        if approved:
            members.append({
                "member_id": pid,
                "proposal_id": pid,
                "symbol": str(proposal.get("ticker") or "").upper(),
                "weight": 1.0,
                "action_type": str(proposal.get("action_type") or "").upper(),
            })
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.HUMAN_APPROVED,
        decision_session_date=occurred_at[:10],
        members=members,
        occurred_at=occurred_at,
        stage="decision",
    ))
    return record_events(drafts) == len(drafts)


def record_execution(
    *, portfolio_id: str, trace_id: str, occurred_at: str,
    approved_proposals: Sequence[Mapping[str, Any]],
    drops: Sequence[Mapping[str, Any]], transactions: Sequence[Mapping[str, Any]],
    post_state: Any | None,
) -> bool:
    drops_by_id = {
        str(drop.get("proposal_id") or ""): drop for drop in drops
        if drop.get("proposal_id")
    }
    fills_by_id = {
        str(tx.get("source_proposal_id") or ""): tx for tx in transactions
        if tx.get("source_proposal_id")
    }
    drafts: list[EventDraft] = []
    filled_members = []
    for proposal in approved_proposals:
        pid = str(proposal.get("proposal_id") or "").strip()
        if not pid:
            continue
        tx = fills_by_id.get(pid)
        drop = drops_by_id.get(pid)
        if tx is not None:
            requested = int(float(proposal.get("shares") or 0))
            filled = int(float(tx.get("shares") or 0))
            decision = "RESIZE" if filled != requested else "EXECUTE"
            reasons = [] if decision == "EXECUTE" else ["FILL_SIZE_CHANGED"]
            drafts.append(EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                proposal_id=pid,
                event_type=EventType.EXECUTION_DECISION,
                occurred_at=occurred_at,
                source="evaluation_runtime",
                event_id=stable_id(trace_id, "execution", pid),
                payload={
                    "decision": decision,
                    "reason_codes": reasons,
                    "authorized_shares": filled,
                },
            ))
            transaction_id = str(tx.get("transaction_id") or "").strip()
            drafts.append(EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                proposal_id=pid,
                event_type=EventType.FILL_RECORDED,
                occurred_at=str(tx.get("date") or occurred_at),
                source="evaluation_runtime",
                event_id=stable_id(trace_id, "fill", transaction_id or pid),
                payload={
                    "transaction_id": transaction_id or "unknown",
                    "ticker": str(tx.get("ticker") or "").upper(),
                    "action_type": str(tx.get("action") or "").upper(),
                    "shares": tx.get("shares"),
                    "price": tx.get("price"),
                    "decision_price": tx.get("decision_price"),
                },
            ))
            filled_members.append({
                "member_id": pid,
                "proposal_id": pid,
                "symbol": str(tx.get("ticker") or "").upper(),
                "weight": 1.0,
                "action_type": str(tx.get("action") or "").upper(),
                "transaction_id": transaction_id,
            })
        else:
            reason = str((drop or {}).get("reason") or "NOT_FILLED")
            drafts.append(EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                proposal_id=pid,
                event_type=EventType.EXECUTION_DECISION,
                occurred_at=occurred_at,
                source="evaluation_runtime",
                event_id=stable_id(trace_id, "execution", pid),
                payload={"decision": "DROP", "reason_codes": [reason]},
            ))
    decision_date = occurred_at[:10]
    drafts.append(_cohort(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        cohort=Cohort.FILLED,
        decision_session_date=decision_date,
        members=filled_members,
        occurred_at=occurred_at,
        stage="execution",
    ))
    if post_state is not None:
        drafts.extend([
            _cohort(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                cohort=Cohort.HOLDINGS,
                decision_session_date=decision_date,
                members=_position_members(post_state),
                occurred_at=occurred_at,
                stage="post_execution",
            ),
            _cohort(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                cohort=Cohort.CASH,
                decision_session_date=decision_date,
                members=[{
                    "member_id": stable_id(trace_id, "cash", "post_execution"),
                    "symbol": "CASH",
                    "weight": (
                        float(post_state.cash or 0.0) / float(post_state.total_equity)
                        if float(post_state.total_equity or 0.0) > 0 else 0.0
                    ),
                    "value": float(post_state.cash or 0.0),
                }],
                occurred_at=occurred_at,
                stage="post_execution",
            ),
        ])
    return record_events(drafts) == len(drafts)


def record_cycle_closed(
    *, portfolio_id: str, trace_id: str, occurred_at: str, disposition: str,
    decision_origin: str | None = None,
) -> bool:
    payload = {"disposition": str(disposition)}
    if decision_origin:
        payload["decision_origin"] = str(decision_origin)
    return record_event(EventDraft(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        event_type=EventType.CYCLE_CLOSED,
        occurred_at=occurred_at,
        source="evaluation_runtime",
        event_id=stable_id(trace_id, "cycle-closed"),
        payload=payload,
    ))


def record_promotion_evidence(
    *, portfolio_id: str, trace_id: str, occurred_at: str, evidence: Any,
) -> bool:
    """Ledger a promotion assessment; this function never promotes anything."""
    payload = asdict(evidence) if hasattr(evidence, "__dataclass_fields__") else dict(evidence)
    return record_event(EventDraft(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        event_type=EventType.PROMOTION_EVIDENCE,
        occurred_at=occurred_at,
        source="evaluation_runtime",
        event_id=stable_id(trace_id, "promotion", payload.get("hypothesis_id")),
        payload=payload,
    ))


def _data_dir() -> Path:
    return Path(
        os.environ.get("MCR_DATA_DIR")
        or (Path(__file__).resolve().parent.parent / "data")
    )


#: Counterfactual outcomes appended to a desk's ledger per batch. Every append
#: re-reads the whole ledger, so a batch is as large as memory comfortably allows
#: (about 25,000 outcome records is well under 100 MB of drafts).
_GRADING_FLUSH_EVENTS = 25_000
#: Bars held in memory for one desk's grading. Past this the per-symbol cache is
#: dropped and refilled from the store as the next cases need it.
_GRADING_BAR_CACHE_MAX = 750_000
#: Cohort-member fields a grading case reads. Nothing else is kept per member,
#: as a tuple rather than a dict (a full board is over a thousand members per
#: cycle); a field the ledger never recorded stays absent so a case reads the
#: same defaults it always did.
_MEMBER_FIELDS = ("member_id", "symbol", "weight", "proposal_id", "action_type", "asset_kind")
_ABSENT = object()


def _member_dicts(rows) -> list[dict]:
    return [
        {key: value for key, value in zip(_MEMBER_FIELDS, row) if value is not _ABSENT}
        for row in rows
    ]


def _outcome_from_event_payload(event, outcome_class, outcome_fields):
    """Rebuild a prior CounterfactualOutcome from its ledger event."""
    raw_outcome = dict(event.payload)
    raw_outcome.setdefault(
        "outcome_id",
        raw_outcome.get("logical_outcome_id") or raw_outcome.get("case_id"),
    )
    raw_outcome.setdefault("action_type", "BUY")
    raw_outcome.setdefault(
        "direction",
        -1 if str(raw_outcome["action_type"]).upper() in {"SELL", "TRIM"} else 1,
    )
    try:
        return outcome_class(**{key: raw_outcome[key] for key in outcome_fields})
    except (KeyError, TypeError, ValueError):
        # A malformed historical revision makes this desk's grade fail loudly
        # rather than contaminating another desk.
        raise ValueError(f"counterfactual event {event.event_id} cannot be reconstructed")


class _BarCache:
    """Adjusted, normalized bars per symbol for one desk's grading pass.

    Reads each symbol from the local store once (not once per cohort snapshot,
    which re-read and re-converted the same boards hundreds of times) and keeps
    only sessions on or after the first decision date, the only ones a grade
    can use. Local store only: no quote, analysis or yfinance path.
    """

    def __init__(self, market_store, adjusted_bar_from_raw, normalize_bars, start):
        self._market_store = market_store
        self._adjusted_bar_from_raw = adjusted_bar_from_raw
        self._normalize_bars = normalize_bars
        self._start = start
        self._bars: dict[str, tuple] = {}
        self._count = 0

    def get(self, symbols: Iterable[str]) -> dict[str, tuple]:
        wanted = {str(symbol).upper() for symbol in symbols}
        missing = sorted(wanted - self._bars.keys())
        if missing:
            if self._count > _GRADING_BAR_CACHE_MAX:
                self._bars.clear()
                self._count = 0
                missing = sorted(wanted)
            raw = self._market_store.read_bars(
                tickers=missing,
                start=self._start,
                columns=["ticker", "date", "open", "close", "adj_close", "source"],
            )
            grouped: dict[str, list] = {symbol: [] for symbol in missing}
            if not raw.empty:
                convert = self._adjusted_bar_from_raw
                for ticker, day, open_, close, adj_close, source in zip(
                    raw["ticker"].tolist(), raw["date"].tolist(),
                    raw["open"].tolist(), raw["close"].tolist(),
                    raw["adj_close"].tolist(), raw["source"].tolist(),
                ):
                    grouped.setdefault(str(ticker).upper(), []).append(convert(
                        session_date=day,
                        raw_open=open_,
                        raw_close=close,
                        adjusted_close=adj_close,
                        source=str(source or "market_store"),
                    ))
            del raw
            for symbol, bars in grouped.items():
                normalized = self._normalize_bars(bars)
                self._bars[symbol] = normalized
                self._count += len(normalized)
        return {symbol: self._bars[symbol] for symbol in wanted}


def _grade_desk(path, summary, horizons, *, market_store, grader) -> None:
    """Grade one desk's ledger and append what is new. Raises on a desk failure."""
    events = read_events(path, verify=True)
    if not events:
        return
    portfolio_id = path.parents[1].name
    outcome_fields = set(grader.CounterfactualOutcome.__dataclass_fields__)
    # Everything grading needs from the verified ledger is copied into small
    # structures here, and the parsed events are released before any write: a
    # write re-reads and re-parses the whole ledger, and holding both copies at
    # once is what pushed the November grading pass to 3.6 GB.
    prior_revisions: dict[str, list[tuple[str, str]]] = {}
    snapshots: list[tuple[str, str, str, list[tuple]]] = []
    benchmark_by_trace: dict[str, str] = {}
    for event in events:
        if event.event_type == EventType.COUNTERFACTUAL_OUTCOME.value:
            prior = _outcome_from_event_payload(
                event, grader.CounterfactualOutcome, outcome_fields
            )
            prior_revisions.setdefault(prior.outcome_id, []).append(
                (grader.outcome_revision_id(prior), prior.status)
            )
            continue
        if event.event_type != EventType.COHORT_SNAPSHOT.value:
            continue
        payload = event.payload
        stage = payload.get("snapshot_stage")
        cohort = str(payload.get("cohort") or "")
        if not (
            stage == "decision"
            or (cohort == Cohort.FILLED.value and stage == "execution")
        ):
            continue
        members = list(payload.get("members") or [])
        if cohort == Cohort.BENCHMARK.value:
            if members:
                benchmark_by_trace[event.trace_id] = str(
                    members[0].get("symbol") or "SPY"
                ).upper()
            continue
        # Benchmark is the comparison calendar, not a candidate. Cash is
        # book-state context, not an idea selected by the funnel.
        if cohort == Cohort.CASH.value or not members:
            continue
        snapshots.append((
            event.trace_id,
            cohort,
            str(payload["decision_session_date"]),
            [
                tuple(member.get(key, _ABSENT) for key in _MEMBER_FIELDS)
                for member in members
            ],
        ))
    del events
    graded_ids = {
        outcome_id
        for outcome_id, revisions in prior_revisions.items()
        if any(status == grader.OutcomeStatus.GRADED.value for _, status in revisions)
    }
    if not snapshots:
        return

    bars = _BarCache(
        market_store, grader.adjusted_bar_from_raw, grader.normalize_bars,
        start=min(decision_date for _, _, decision_date, _ in snapshots),
    )
    pending: list[EventDraft] = []

    def flush() -> None:
        if not pending:
            return
        summary["outcome_attempts"] += len(pending)
        # One batch, one foundation lock/parse/fsync transaction. The ledger
        # was verified above and append_events re-verifies under its own lock,
        # so the batch skips record_events' own full pre-read. ``outcomes``
        # deliberately counts durable/reused facts, not merely grading
        # attempts that may have failed to append.
        written = record_events(pending, trusted_ledger=True)
        summary["outcomes"] += written
        if written != len(pending):
            # record_events has already logged the cause loudly; the unwritten
            # outcomes are retried by the next grading pass.
            summary["errors"] += 1
        pending.clear()

    for trace_id, cohort, decision_date, member_rows in snapshots:
        members = _member_dicts(member_rows)
        benchmark = benchmark_by_trace.get(trace_id, "SPY")
        cases_by_horizon = []
        for horizon in horizons:
            cases = grader.cases_from_cohort_payload(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                cohort=cohort,
                decision_session_date=decision_date,
                members=members,
                horizon_sessions=int(horizon),
                benchmark_symbol=benchmark,
            )
            summary["cohorts"] += 1
            # A graded outcome is terminal: it is never re-derived, so a
            # later restatement of an adjusted close cannot contradict it.
            cases = tuple(
                case for case in cases
                if grader.outcome_identity(case) not in graded_ids
            )
            if cases:
                cases_by_horizon.append(cases)
        if not cases_by_horizon:
            continue
        symbols = sorted({
            str(member.get("symbol") or "").upper()
            for member in members
            if str(member.get("symbol") or "").upper() != "CASH"
        } | {benchmark})
        bars_by_symbol = bars.get(symbols)
        benchmark_bars = {benchmark: bars_by_symbol.get(benchmark, ())}
        attempt_session = max(
            (bar.session_date for bar in benchmark_bars[benchmark]),
            default=decision_date,
        )
        for cases in cases_by_horizon:
            for outcome in grader.grade_cases(cases, bars_by_symbol, benchmark_bars):
                revisions = prior_revisions.setdefault(outcome.outcome_id, [])
                supersession = grader.outcome_supersession_from_revisions(
                    outcome, revisions
                )
                if supersession["idempotent"]:
                    continue
                payload = {**asdict(outcome), **supersession}
                payload["attempt_session"] = attempt_session
                pending.append(EventDraft(
                    portfolio_id=portfolio_id,
                    trace_id=outcome.trace_id,
                    proposal_id=outcome.proposal_id,
                    event_type=EventType.COUNTERFACTUAL_OUTCOME,
                    # Stable for a given local-bar attempt. Retries of the
                    # same ingest therefore reuse the same fact.
                    occurred_at=f"{attempt_session}T23:59:59+00:00",
                    source="post_ingest_local_grader",
                    event_id=str(supersession["revision_id"]),
                    payload=payload,
                ))
                revisions.append((supersession["revision_id"], outcome.status))
                if len(pending) >= _GRADING_FLUSH_EVENTS:
                    flush()
    flush()


def grade_after_ingest(horizons: Sequence[int] = DEFAULT_HORIZONS) -> dict:
    """Grade ledger cohorts from the local bar store only.

    This function deliberately imports no analysis, execution, quote, or
    yfinance module.  It is called after ingest has already written bars and is
    entirely best-effort; a failure is logged and cannot change ingest success.
    BUY is graded as long exposure; SELL/TRIM use the grader's explicit
    avoided-long-exposure direction. No analysis, quote, or execution path is
    imported here.

    Memory is bounded per desk: one verified read, the facts grading needs
    copied out and the parsed ledger released, bars read once per symbol, and
    outcomes appended in batches rather than held for the whole desk.
    """
    summary = {
        "cohorts": 0,
        "outcome_attempts": 0,
        "outcomes": 0,
        "errors": 0,
    }
    try:
        import market_store
        import counterfactual_grader as grader
        ledger_paths = sorted(
            (_data_dir() / "portfolios").glob("*/evaluation/ledger.jsonl")
        )
    except Exception:
        summary["errors"] += 1
        logger.exception(
            "EVALUATION TELEMETRY FAILURE preparing post-ingest local grading; "
            "ingest remains successful"
        )
        return summary

    for path in ledger_paths:
        try:
            _grade_desk(
                path, summary, horizons, market_store=market_store, grader=grader
            )
        except Exception:
            summary["errors"] += 1
            logger.exception(
                "EVALUATION TELEMETRY FAILURE during post-ingest local grading "
                "portfolio=%s; other desks and ingest continue",
                path.parents[1].name,
            )
        gc.collect()
    return summary


__all__ = [
    "candidate_id",
    "grade_after_ingest",
    "record_board_and_gates",
    "record_cycle_closed",
    "record_cycle_open",
    "record_event",
    "record_events",
    "record_execution",
    "record_human_decisions",
    "record_mechanical_fallback",
    "record_menu",
    "record_model_proposals",
    "record_promotion_evidence",
    "record_validator_decisions",
    "stable_id",
]
