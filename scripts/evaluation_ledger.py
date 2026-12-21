#!/usr/bin/env python3
"""Append-only evaluation evidence for an MCR decision cycle.

This ledger is deliberately separate from ``decisions/*.json`` and
``shadow_bench.json``.  Those files remain the operational trace and the legacy
derived report; this module records immutable, machine-readable facts that can
be graded later without rewriting either source.

Every line is a self-contained event.  Lines are ordered, hash chained and
written under ``flock`` so concurrent analyze/approval/execution processes
cannot interleave them.  ``event_id`` makes retries idempotent.  The schema is
strict enough to keep stage names and cohort membership stable while leaving
the payload room to grow.
"""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import logging
import math
import os
import sys
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence


SCHEMA_VERSION = 1
GENESIS_HASH = "0" * 64


class LedgerError(ValueError):
    """The event or existing ledger violates the evaluation contract."""


class EventType(str, Enum):
    CYCLE_OPENED = "CYCLE_OPENED"
    BOARD_CAPTURED = "BOARD_CAPTURED"
    GATES_EVALUATED = "GATES_EVALUATED"
    MENU_PRESENTED = "MENU_PRESENTED"
    MODEL_PROPOSAL = "MODEL_PROPOSAL"
    VALIDATOR_DECISION = "VALIDATOR_DECISION"
    HUMAN_DECISION = "HUMAN_DECISION"
    EXECUTION_DECISION = "EXECUTION_DECISION"
    FILL_RECORDED = "FILL_RECORDED"
    COHORT_SNAPSHOT = "COHORT_SNAPSHOT"
    COUNTERFACTUAL_OUTCOME = "COUNTERFACTUAL_OUTCOME"
    HYPOTHESIS_FROZEN = "HYPOTHESIS_FROZEN"
    PROMOTION_EVIDENCE = "PROMOTION_EVIDENCE"
    CYCLE_CLOSED = "CYCLE_CLOSED"


class Cohort(str, Enum):
    FULL_BOARD = "full_board"
    GATE_SURVIVORS = "gate_survivors"
    PRESENTED_MENU = "presented_menu"
    MODEL_PROPOSED = "model_proposed"
    VALIDATOR_ACCEPTED = "validator_accepted"
    HUMAN_APPROVED = "human_approved"
    FILLED = "filled"
    HOLDINGS = "holdings"
    CASH = "cash"
    BENCHMARK = "benchmark"


_PROPOSAL_EVENT_TYPES = {
    EventType.MODEL_PROPOSAL,
    EventType.VALIDATOR_DECISION,
    EventType.HUMAN_DECISION,
    EventType.EXECUTION_DECISION,
    EventType.FILL_RECORDED,
}

_REQUIRED_PAYLOAD_KEYS: dict[EventType, frozenset[str]] = {
    EventType.CYCLE_OPENED: frozenset({"decision_session_date", "analyze_mode"}),
    EventType.BOARD_CAPTURED: frozenset({"expected_count", "complete", "candidates"}),
    EventType.GATES_EVALUATED: frozenset({"input_count", "survivor_count", "outcomes"}),
    EventType.MENU_PRESENTED: frozenset({"members"}),
    EventType.MODEL_PROPOSAL: frozenset(
        {
            "ticker",
            "action_type",
            "requested_shares",
            "decision_price",
            "parse_status",
            "proposal_origin",
        }
    ),
    EventType.VALIDATOR_DECISION: frozenset({"decision", "reason_codes"}),
    EventType.HUMAN_DECISION: frozenset({"decision"}),
    EventType.EXECUTION_DECISION: frozenset({"decision", "reason_codes"}),
    EventType.FILL_RECORDED: frozenset(
        {"transaction_id", "ticker", "action_type", "shares", "price"}
    ),
    EventType.COHORT_SNAPSHOT: frozenset(
        {"cohort", "decision_session_date", "members"}
    ),
    EventType.COUNTERFACTUAL_OUTCOME: frozenset(
        {"case_id", "cohort", "horizon_sessions", "status"}
    ),
    EventType.HYPOTHESIS_FROZEN: frozenset(
        {
            "hypothesis_id",
            "metric",
            "minimum_effect",
            "discovery_event_ids",
            "scope",
        }
    ),
    EventType.PROMOTION_EVIDENCE: frozenset(
        {"hypothesis_id", "status", "independent_future_sample"}
    ),
    EventType.CYCLE_CLOSED: frozenset({"disposition"}),
}


@dataclass(frozen=True)
class EventDraft:
    portfolio_id: str
    trace_id: str
    event_type: EventType | str
    payload: Mapping[str, Any]
    proposal_id: str | None = None
    occurred_at: str | None = None
    source: str = "mcr"
    event_id: str | None = None


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    schema_version: int
    sequence: int
    event_id: str
    portfolio_id: str
    trace_id: str
    proposal_id: str | None
    event_type: str
    occurred_at: str
    recorded_at: str
    source: str
    payload: dict[str, Any]
    previous_hash: str
    event_hash: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "LedgerEvent":
        return cls(**dict(raw))


@dataclass(frozen=True)
class LedgerVerification:
    ok: bool
    event_count: int
    last_hash: str
    errors: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class TraceExtraction:
    """Events recoverable from a legacy/current decision trace plus honest gaps."""

    events: tuple[EventDraft, ...]
    gaps: tuple[str, ...]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _data_dir() -> Path:
    return Path(
        os.environ.get("MCR_DATA_DIR")
        or (Path(__file__).resolve().parent.parent / "data")
    )


def ledger_path(portfolio_id: str) -> Path:
    safe_id = _require_portfolio_id(portfolio_id)
    return _data_dir() / "portfolios" / safe_id / "evaluation" / "ledger.jsonl"


def _require_identifier(value: str | None, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise LedgerError(f"{name} must be non-empty")
    if any(ch in text for ch in ("\n", "\r", "\x00")):
        raise LedgerError(f"{name} contains an unsafe control character")
    return text


def _require_portfolio_id(value: str | None) -> str:
    text = _require_identifier(value, "portfolio_id")
    if text in {".", ".."} or Path(text).name != text or "/" in text or "\\" in text:
        raise LedgerError("portfolio_id must be a single safe path component")
    return text


def _require_timestamp(value: str | None, name: str) -> str:
    text = _require_identifier(value, name)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LedgerError(f"{name} must be an ISO-8601 timestamp") from exc
    return text


def _timestamp_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _require_session_date(value: Any, name: str = "decision_session_date") -> str:
    text = _require_identifier(str(value or ""), name)
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise LedgerError(f"{name} must be an ISO-8601 calendar date") from exc
    return text


def _event_type(value: EventType | str) -> EventType:
    try:
        return value if isinstance(value, EventType) else EventType(str(value))
    except ValueError as exc:
        raise LedgerError(f"unknown event_type: {value!r}") from exc


def _validate_json_value(value: Any, path: str = "payload") -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise LedgerError(f"{path} contains a non-finite float")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise LedgerError(f"{path} contains a non-string key")
            _validate_json_value(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _validate_json_value(item, f"{path}[{idx}]")
        return
    raise LedgerError(f"{path} contains non-JSON value {type(value).__name__}")


def _json_safe_model_evidence(value: Any) -> Any:
    """Preserve malformed model output without emitting non-standard JSON.

    Python's JSON parser accepts ``NaN``/``Infinity`` even though JSON does
    not.  A raw model proposal containing one still belongs in the evidence
    chain so the validator rejection is auditable.  Encode only those values
    as explicit typed markers; do not coerce them to a usable number.
    """

    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            token = "NaN"
        else:
            token = "Infinity" if value > 0 else "-Infinity"
        return {"$nonfinite": token}
    if isinstance(value, Mapping):
        return {key: _json_safe_model_evidence(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe_model_evidence(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe_model_evidence(item) for item in value]
    return value


def _positive_finite_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and float(value) > 0
    )


def _validate_members(members: Any, *, cohort: Cohort | None = None) -> None:
    if not isinstance(members, list):
        raise LedgerError("members must be a list")
    seen: set[str] = set()
    for idx, member in enumerate(members):
        if not isinstance(member, Mapping):
            raise LedgerError(f"members[{idx}] must be an object")
        member_id = _require_identifier(member.get("member_id"), f"members[{idx}].member_id")
        if member_id in seen:
            raise LedgerError(f"duplicate cohort member_id: {member_id}")
        seen.add(member_id)
        symbol = _require_identifier(member.get("symbol"), f"members[{idx}].symbol")
        if cohort is Cohort.CASH and symbol != "CASH":
            raise LedgerError("cash cohort members must use symbol CASH")
        weight = member.get("weight")
        if weight is not None:
            if not isinstance(weight, (int, float)) or not math.isfinite(float(weight)):
                raise LedgerError(f"members[{idx}].weight must be finite")
            if float(weight) < 0:
                raise LedgerError(f"members[{idx}].weight cannot be negative")


def validate_draft(draft: EventDraft) -> EventDraft:
    portfolio_id = _require_portfolio_id(draft.portfolio_id)
    trace_id = _require_identifier(draft.trace_id, "trace_id")
    source = _require_identifier(draft.source, "source")
    kind = _event_type(draft.event_type)
    if not isinstance(draft.payload, Mapping):
        raise LedgerError("payload must be an object")
    payload = dict(draft.payload)
    if kind is EventType.MODEL_PROPOSAL:
        # Missing numeric fields are evidence too.  Persist them explicitly as
        # null so the later validator rejection is complete and replayable.
        payload.setdefault("ticker", None)
        payload.setdefault("requested_shares", None)
        payload.setdefault("decision_price", None)
        raw_ticker = payload.get("ticker")
        raw_shares = payload.get("requested_shares")
        raw_price = payload.get("decision_price")
        expected_parse_status = (
            "PARSED"
            if isinstance(raw_ticker, str)
            and bool(raw_ticker.strip())
            and _positive_finite_number(raw_shares)
            and _positive_finite_number(raw_price)
            else "MALFORMED"
        )
        supplied_parse_status = str(
            payload.get("parse_status") or expected_parse_status
        ).upper()
        if supplied_parse_status != expected_parse_status:
            raise LedgerError(
                "MODEL_PROPOSAL parse_status does not match its raw requested values"
            )
        payload = _json_safe_model_evidence(payload)
        payload["parse_status"] = expected_parse_status
        proposal_origin = str(payload.get("proposal_origin") or "ai_model").strip().lower()
        if proposal_origin not in {"ai_model", "mechanical_risk_fallback"}:
            raise LedgerError(f"invalid MODEL_PROPOSAL proposal_origin: {proposal_origin!r}")
        payload["proposal_origin"] = proposal_origin
    _validate_json_value(payload)
    missing = sorted(_REQUIRED_PAYLOAD_KEYS[kind] - payload.keys())
    if missing:
        raise LedgerError(f"{kind.value} missing payload keys: {', '.join(missing)}")

    proposal_id = draft.proposal_id
    if kind in _PROPOSAL_EVENT_TYPES:
        proposal_id = _require_identifier(proposal_id, "proposal_id")
    elif proposal_id is not None:
        proposal_id = _require_identifier(proposal_id, "proposal_id")

    if kind is EventType.BOARD_CAPTURED:
        expected = payload["expected_count"]
        candidates = payload["candidates"]
        if not isinstance(expected, int) or expected < 0 or not isinstance(candidates, list):
            raise LedgerError("board expected_count must be >= 0 and candidates must be a list")
        ids: set[str] = set()
        for idx, candidate in enumerate(candidates):
            if not isinstance(candidate, Mapping):
                raise LedgerError(f"candidates[{idx}] must be an object")
            candidate_id = _require_identifier(
                candidate.get("candidate_id"), f"candidates[{idx}].candidate_id"
            )
            _require_identifier(candidate.get("ticker"), f"candidates[{idx}].ticker")
            if candidate_id in ids:
                raise LedgerError(f"duplicate candidate_id: {candidate_id}")
            ids.add(candidate_id)
        if len(candidates) > expected:
            raise LedgerError("board candidates cannot exceed expected_count")
        if payload["complete"] is True and len(candidates) != expected:
            raise LedgerError("a complete board must contain expected_count candidates")

    if kind is EventType.CYCLE_OPENED:
        _require_session_date(payload["decision_session_date"])

    if kind is EventType.GATES_EVALUATED:
        outcomes = payload["outcomes"]
        if not isinstance(outcomes, list):
            raise LedgerError("gate outcomes must be a list")
        if not isinstance(payload["input_count"], int) or payload["input_count"] < 0:
            raise LedgerError("gate input_count must be a non-negative integer")
        if not isinstance(payload["survivor_count"], int) or payload["survivor_count"] < 0:
            raise LedgerError("gate survivor_count must be a non-negative integer")
        if payload["input_count"] < payload["survivor_count"]:
            raise LedgerError("gate survivor_count cannot exceed input_count")
        seen_candidates: set[str] = set()
        passed = 0
        for idx, outcome in enumerate(outcomes):
            if not isinstance(outcome, Mapping):
                raise LedgerError(f"outcomes[{idx}] must be an object")
            candidate_id = _require_identifier(
                outcome.get("candidate_id"), f"outcomes[{idx}].candidate_id"
            )
            if candidate_id in seen_candidates:
                raise LedgerError(f"duplicate gate candidate_id: {candidate_id}")
            seen_candidates.add(candidate_id)
            if not isinstance(outcome.get("passed"), bool):
                raise LedgerError(f"outcomes[{idx}].passed must be boolean")
            passed += int(outcome["passed"])
            if not isinstance(outcome.get("reason_codes", []), list):
                raise LedgerError(f"outcomes[{idx}].reason_codes must be a list")
        if len(outcomes) != payload["input_count"]:
            raise LedgerError("gate outcomes must cover every input candidate")
        if passed != payload["survivor_count"]:
            raise LedgerError("gate survivor_count must equal passed outcomes")

    if kind is EventType.MENU_PRESENTED:
        _validate_members(payload["members"])

    if kind is EventType.COHORT_SNAPSHOT:
        try:
            cohort = Cohort(str(payload["cohort"]))
        except ValueError as exc:
            raise LedgerError(f"unknown cohort: {payload['cohort']!r}") from exc
        _require_session_date(payload["decision_session_date"])
        _validate_members(payload["members"], cohort=cohort)

    if kind is EventType.HYPOTHESIS_FROZEN:
        _require_identifier(payload.get("hypothesis_id"), "hypothesis_id")
        metric = _require_identifier(payload.get("metric"), "metric")
        if metric not in {"return_pct", "benchmark_return_pct", "alpha_pct"}:
            raise LedgerError(f"unsupported promotion metric: {metric!r}")
        minimum_effect = payload.get("minimum_effect")
        if not isinstance(minimum_effect, (int, float)) or not math.isfinite(
            float(minimum_effect)
        ):
            raise LedgerError("minimum_effect must be finite")
        discovery_ids = payload.get("discovery_event_ids")
        if not isinstance(discovery_ids, list) or not discovery_ids:
            raise LedgerError("discovery_event_ids must be a non-empty list")
        if len(discovery_ids) != len(set(map(str, discovery_ids))):
            raise LedgerError("discovery_event_ids must be unique")
        for index, discovery_id in enumerate(discovery_ids):
            _require_identifier(discovery_id, f"discovery_event_ids[{index}]")
        if not isinstance(payload.get("scope"), Mapping):
            raise LedgerError("hypothesis scope must be an object")

    if kind in {EventType.MODEL_PROPOSAL, EventType.FILL_RECORDED}:
        if kind is EventType.FILL_RECORDED:
            shares = payload["shares"]
            if not _positive_finite_number(shares):
                raise LedgerError("shares must be finite and positive")
            price = payload["price"]
            if not _positive_finite_number(price):
                raise LedgerError("price must be finite and positive")
        price_key = "price" if kind is EventType.FILL_RECORDED else "decision_price"
        price = payload[price_key]
        if kind is EventType.FILL_RECORDED or payload.get("parse_status") == "PARSED":
            _require_identifier(payload.get("ticker"), "ticker")
        action_type = _require_identifier(payload.get("action_type"), "action_type").upper()
        allowed_actions = (
            {"BUY", "SELL", "TRIM"}
            if kind is EventType.MODEL_PROPOSAL
            else {"BUY", "SELL"}
        )
        if action_type not in allowed_actions:
            raise LedgerError(f"invalid {kind.value} action_type: {action_type!r}")

    allowed_decisions = {
        EventType.VALIDATOR_DECISION: {"ACCEPT", "RESIZE", "REJECT"},
        EventType.HUMAN_DECISION: {"APPROVE", "MODIFY", "REJECT"},
        EventType.EXECUTION_DECISION: {"EXECUTE", "RESIZE", "DROP"},
    }
    if kind in allowed_decisions:
        decision = str(payload.get("decision") or "").upper()
        if decision not in allowed_decisions[kind]:
            raise LedgerError(f"invalid {kind.value} decision: {decision!r}")
        if "reason_codes" in payload and not isinstance(payload["reason_codes"], list):
            raise LedgerError(f"{kind.value} reason_codes must be a list")

    occurred_at = _require_timestamp(draft.occurred_at or _utc_now(), "occurred_at")
    event_id = draft.event_id
    if event_id is not None:
        event_id = _require_identifier(event_id, "event_id")
    return EventDraft(
        portfolio_id=portfolio_id,
        trace_id=trace_id,
        event_type=kind,
        payload=payload,
        proposal_id=proposal_id,
        occurred_at=occurred_at,
        source=source,
        event_id=event_id,
    )


def _canonical_json(raw: Mapping[str, Any]) -> str:
    return json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hash_event(raw_without_hash: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(raw_without_hash).encode("utf-8")).hexdigest()


def _event_core(event: LedgerEvent) -> dict[str, Any]:
    return {
        "portfolio_id": event.portfolio_id,
        "trace_id": event.trace_id,
        "proposal_id": event.proposal_id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "source": event.source,
        "payload": event.payload,
    }


def _draft_core(draft: EventDraft) -> dict[str, Any]:
    return {
        "portfolio_id": draft.portfolio_id,
        "trace_id": draft.trace_id,
        "proposal_id": draft.proposal_id,
        "event_type": _event_type(draft.event_type).value,
        "occurred_at": draft.occurred_at,
        "source": draft.source,
        "payload": dict(draft.payload),
    }


# Equal short strings (payload keys, statuses, symbols, event types, ids shared by
# a trace) are held once across the whole ledger instead of once per event: the
# JSON decoder shares keys only within one line, and a ledger of hundreds of
# thousands of outcome events spent over a quarter of its parsed size on copies.
_SHARED_STRING_MAX = 64
_SHARED_ENVELOPE_FIELDS = ("portfolio_id", "trace_id", "proposal_id", "event_type", "source")


def _share_strings(raw: Any) -> Any:
    if not isinstance(raw, dict):
        return raw
    for key in _SHARED_ENVELOPE_FIELDS:
        value = raw.get(key)
        if isinstance(value, str) and len(value) <= _SHARED_STRING_MAX:
            raw[key] = sys.intern(value)
    payload = raw.get("payload")
    if isinstance(payload, dict):
        raw["payload"] = {
            sys.intern(key): (
                sys.intern(value)
                if isinstance(value, str) and len(value) <= _SHARED_STRING_MAX
                else value
            )
            for key, value in payload.items()
        }
    return raw


def _parse_lines(lines: Iterable[str]) -> list[LedgerEvent]:
    events: list[LedgerEvent] = []
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            raw = _share_strings(json.loads(line))
            events.append(LedgerEvent.from_dict(raw))
        except (json.JSONDecodeError, TypeError) as exc:
            raise LedgerError(f"invalid ledger line {line_no}: {exc}") from exc
    return events


def _one(events: Sequence[LedgerEvent], event_type: EventType) -> LedgerEvent | None:
    matches = [event for event in events if event.event_type == event_type.value]
    return matches[0] if len(matches) == 1 else None


def _cohort_key(event: LedgerEvent) -> tuple[str, str]:
    return (
        str(event.payload.get("cohort") or ""),
        str(event.payload.get("snapshot_stage") or "unspecified"),
    )


def _member_map(event: LedgerEvent | None) -> dict[str, Mapping[str, Any]]:
    if event is None:
        return {}
    return {
        str(member.get("member_id")): member
        for member in event.payload.get("members") or []
    }


def _semantic_phase(event: LedgerEvent) -> int | None:
    """Return the operational phase, or ``None`` for post-cycle evidence."""

    try:
        kind = EventType(event.event_type)
    except ValueError:
        return None
    if (
        kind is EventType.MODEL_PROPOSAL
        and str(event.payload.get("proposal_origin") or "").lower()
        == "mechanical_risk_fallback"
    ):
        # A client can fail after its AI proposal/cohort facts were already
        # appended.  The mechanical Layer-1 fallback is a later, distinct
        # proposal origin and must remain appendable before validation.
        return 8
    fixed = {
        EventType.CYCLE_OPENED: 0,
        EventType.BOARD_CAPTURED: 2,
        EventType.GATES_EVALUATED: 3,
        EventType.MENU_PRESENTED: 4,
        EventType.MODEL_PROPOSAL: 6,
        EventType.VALIDATOR_DECISION: 8,
        EventType.HUMAN_DECISION: 10,
        EventType.EXECUTION_DECISION: 12,
        EventType.FILL_RECORDED: 12,
        EventType.CYCLE_CLOSED: 15,
    }
    if kind in fixed:
        return fixed[kind]
    if kind is not EventType.COHORT_SNAPSHOT:
        return None
    cohort = str(event.payload.get("cohort") or "")
    stage = str(event.payload.get("snapshot_stage") or "unspecified")
    if cohort in {Cohort.HOLDINGS.value, Cohort.CASH.value, Cohort.BENCHMARK.value}:
        return 14 if stage == "post_execution" else 1
    return {
        Cohort.FULL_BOARD.value: 3,
        Cohort.GATE_SURVIVORS.value: 3,
        Cohort.PRESENTED_MENU.value: 5,
        Cohort.MODEL_PROPOSED.value: 7,
        Cohort.VALIDATOR_ACCEPTED.value: 9,
        Cohort.HUMAN_APPROVED.value: 11,
        Cohort.FILLED.value: 13,
    }.get(cohort)


def verify_trace_semantics(
    events: Sequence[LedgerEvent], *, only_traces: set[str] | None = None
) -> LedgerVerification:
    """Verify per-trace lifecycle truth, not merely a valid hash chain.

    Open cycles may be prefixes of the lifecycle.  Facts that are present must
    still point backward to real source facts and occur in lifecycle order.
    Once ``CYCLE_CLOSED`` is written, every required cardinality, cohort and
    proposal transition must be complete.  Counterfactual and promotion facts
    are post-cycle evidence and may be appended after the operational close.
   
    ``only_traces`` limits the per-trace lifecycle block to those traces, for
    an append onto a prefix already verified in this process. The ledger-wide
    checks (one portfolio, unique transaction ids, hypothesis provenance)
    always cover every event.
    """

    errors: list[str] = []
    if not events:
        return LedgerVerification(True, 0, GENESIS_HASH)
    portfolio_ids = {event.portfolio_id for event in events}
    if len(portfolio_ids) != 1:
        errors.append("ledger contains events for multiple portfolios")

    event_by_id = {event.event_id: event for event in events}
    transaction_owner: dict[str, str] = {}
    by_trace: dict[str, list[LedgerEvent]] = {}
    for event in events:
        by_trace.setdefault(event.trace_id, []).append(event)
        if event.event_type == EventType.FILL_RECORDED.value:
            transaction_id = str(event.payload.get("transaction_id") or "")
            owner = transaction_owner.setdefault(transaction_id, event.event_id)
            if owner != event.event_id:
                errors.append(
                    f"trace {event.trace_id}: transaction_id {transaction_id} is reused"
                )

    for trace_id, trace_events in by_trace.items():
        if only_traces is not None and trace_id not in only_traces:
            continue
        trace_events = sorted(trace_events, key=lambda event: event.sequence)
        prefix = f"trace {trace_id}: "
        typed: dict[EventType, list[LedgerEvent]] = {kind: [] for kind in EventType}
        for event in trace_events:
            try:
                typed[EventType(event.event_type)].append(event)
            except ValueError:
                continue

        for singleton in (
            EventType.CYCLE_OPENED,
            EventType.BOARD_CAPTURED,
            EventType.GATES_EVALUATED,
            EventType.MENU_PRESENTED,
            EventType.CYCLE_CLOSED,
        ):
            if len(typed[singleton]) > 1:
                errors.append(prefix + f"{singleton.value} must occur at most once")

        operational = [event for event in trace_events if _semantic_phase(event) is not None]
        opened = _one(trace_events, EventType.CYCLE_OPENED)
        closed = _one(trace_events, EventType.CYCLE_CLOSED)
        if trace_events and opened is None:
            errors.append(prefix + "trace facts require exactly one CYCLE_OPENED")
        if opened is not None and operational and operational[0].event_id != opened.event_id:
            errors.append(prefix + "CYCLE_OPENED must be the first operational fact")
        if opened is not None and any(
            event.sequence < opened.sequence for event in trace_events if event is not opened
        ):
            errors.append(prefix + "trace facts cannot precede CYCLE_OPENED")
        if closed is not None:
            later_operational = [
                event for event in operational if event.sequence > closed.sequence
            ]
            if later_operational:
                errors.append(prefix + "operational facts cannot follow CYCLE_CLOSED")

        last_phase = -1
        for event in operational:
            phase = _semantic_phase(event)
            assert phase is not None
            if phase < last_phase:
                errors.append(
                    prefix
                    + f"{event.event_type} is out of lifecycle order at sequence {event.sequence}"
                )
            last_phase = max(last_phase, phase)

        cohort_events = typed[EventType.COHORT_SNAPSHOT]
        cohort_by_key: dict[tuple[str, str], LedgerEvent] = {}
        for event in cohort_events:
            key = _cohort_key(event)
            if key in cohort_by_key:
                errors.append(prefix + f"duplicate cohort snapshot {key[0]} / {key[1]}")
            else:
                cohort_by_key[key] = event

        def cohort(name: Cohort, stage: str = "decision") -> LedgerEvent | None:
            return cohort_by_key.get((name.value, stage)) or cohort_by_key.get(
                (name.value, "unspecified")
            )

        board = _one(trace_events, EventType.BOARD_CAPTURED)
        gates = _one(trace_events, EventType.GATES_EVALUATED)
        menu = _one(trace_events, EventType.MENU_PRESENTED)
        if gates is not None and board is None:
            errors.append(prefix + "GATES_EVALUATED requires BOARD_CAPTURED")
        if menu is not None and gates is None:
            errors.append(prefix + "MENU_PRESENTED requires GATES_EVALUATED")

        board_candidates = {
            str(item.get("candidate_id")): str(item.get("ticker") or "").upper()
            for item in (board.payload.get("candidates") if board else []) or []
        }
        passed_ids: set[str] = set()
        if gates is not None and board is not None:
            gate_ids = {
                str(item.get("candidate_id")) for item in gates.payload.get("outcomes") or []
            }
            if gate_ids != set(board_candidates):
                errors.append(prefix + "gate outcomes must reference the complete captured board")
            passed_ids = {
                str(item.get("candidate_id"))
                for item in gates.payload.get("outcomes") or []
                if item.get("passed") is True
            }

        menu_members = _member_map(menu)
        if menu is not None:
            unknown_menu = set(menu_members) - passed_ids
            if unknown_menu:
                errors.append(prefix + "menu members must be gate survivors")
            for member_id, member in menu_members.items():
                expected_symbol = board_candidates.get(member_id)
                if expected_symbol and str(member.get("symbol") or "").upper() != expected_symbol:
                    errors.append(prefix + f"menu member {member_id} changes candidate symbol")

        exact_cohort_sources = (
            (Cohort.FULL_BOARD, set(board_candidates)),
            (Cohort.GATE_SURVIVORS, passed_ids),
            (Cohort.PRESENTED_MENU, set(menu_members)),
        )
        for cohort_name, expected_ids in exact_cohort_sources:
            snapshot = cohort(cohort_name)
            if snapshot is not None and set(_member_map(snapshot)) != expected_ids:
                errors.append(
                    prefix + f"{cohort_name.value} cohort does not match its source stage"
                )

        decision_holdings = _member_map(cohort(Cohort.HOLDINGS))
        holding_symbols = {
            str(member.get("symbol") or "").upper() for member in decision_holdings.values()
        }
        proposals: dict[str, LedgerEvent] = {}
        for event in typed[EventType.MODEL_PROPOSAL]:
            proposal_id = str(event.proposal_id)
            if proposal_id in proposals:
                errors.append(prefix + f"proposal {proposal_id} has multiple MODEL_PROPOSAL facts")
                continue
            proposals[proposal_id] = event
            if menu is None:
                errors.append(prefix + f"proposal {proposal_id} requires MENU_PRESENTED")

        model_cohort = cohort(Cohort.MODEL_PROPOSED)
        ai_claim_set = {
            proposal_id
            for proposal_id, event in proposals.items()
            if str(event.payload.get("proposal_origin") or "").lower() == "ai_model"
            and bool(str(event.payload.get("ticker") or "").strip())
        }
        if model_cohort is not None and set(_member_map(model_cohort)) != ai_claim_set:
            errors.append(prefix + "model_proposed cohort does not match the AI claim set")

        def decisions(kind: EventType) -> dict[str, LedgerEvent]:
            result: dict[str, LedgerEvent] = {}
            for event in typed[kind]:
                proposal_id = str(event.proposal_id)
                if proposal_id in result:
                    errors.append(prefix + f"proposal {proposal_id} has multiple {kind.value} facts")
                else:
                    result[proposal_id] = event
            return result

        validators = decisions(EventType.VALIDATOR_DECISION)
        humans = decisions(EventType.HUMAN_DECISION)
        executions = decisions(EventType.EXECUTION_DECISION)
        fills = decisions(EventType.FILL_RECORDED)
        if set(validators) - set(proposals):
            errors.append(prefix + "validator decisions reference unknown proposals")
        accepted = {
            proposal_id
            for proposal_id, event in validators.items()
            if str(event.payload.get("decision") or "").upper() in {"ACCEPT", "RESIZE"}
        }
        menu_symbols = {
            str(member.get("symbol") or "").upper()
            for member in menu_members.values()
        }
        for proposal_id in accepted:
            proposal = proposals.get(proposal_id)
            if proposal is None:
                continue
            if str(proposal.payload.get("parse_status") or "").upper() != "PARSED":
                errors.append(
                    prefix + f"validator accepted malformed proposal {proposal_id}"
                )
            action = str(proposal.payload.get("action_type") or "").upper()
            ticker = str(proposal.payload.get("ticker") or "").upper()
            if action == "BUY" and ticker not in (menu_symbols | holding_symbols):
                errors.append(
                    prefix
                    + f"accepted new-name BUY proposal {proposal_id} is absent from the menu"
                )
            elif action in {"SELL", "TRIM"} and ticker not in holding_symbols:
                errors.append(
                    prefix
                    + f"accepted {action} proposal {proposal_id} is not a decision holding"
                )
        if set(humans) - accepted:
            errors.append(prefix + "human decisions require validator-accepted proposals")
        approved = {
            proposal_id
            for proposal_id, event in humans.items()
            if str(event.payload.get("decision") or "").upper() in {"APPROVE", "MODIFY"}
        }
        if set(executions) - approved:
            errors.append(prefix + "execution decisions require human-approved proposals")
        executable = {
            proposal_id
            for proposal_id, event in executions.items()
            if str(event.payload.get("decision") or "").upper() in {"EXECUTE", "RESIZE"}
        }
        if set(fills) - executable:
            errors.append(prefix + "fills require an executable execution decision")
        for proposal_id, fill in fills.items():
            proposal = proposals.get(proposal_id)
            if proposal is None:
                continue
            if str(fill.payload.get("ticker") or "").upper() != str(
                proposal.payload.get("ticker") or ""
            ).upper():
                errors.append(prefix + f"fill {proposal_id} changes proposal ticker")
            proposal_action = str(proposal.payload.get("action_type") or "").upper()
            fill_action = str(fill.payload.get("action_type") or "").upper()
            if fill_action != ("SELL" if proposal_action == "TRIM" else proposal_action):
                errors.append(prefix + f"fill {proposal_id} changes proposal action semantics")

        resolved_cohorts = (
            (Cohort.VALIDATOR_ACCEPTED, accepted),
            (Cohort.HUMAN_APPROVED, approved),
            (Cohort.FILLED, set(fills)),
        )
        for cohort_name, expected_ids in resolved_cohorts:
            snapshot = cohort(cohort_name, "execution" if cohort_name is Cohort.FILLED else "decision")
            if snapshot is not None and set(_member_map(snapshot)) != expected_ids:
                errors.append(
                    prefix + f"{cohort_name.value} cohort does not match proposal decisions"
                )

        for outcome in typed[EventType.COUNTERFACTUAL_OUTCOME]:
            outcome_cohort = str(outcome.payload.get("cohort") or "")
            member_id = str(outcome.payload.get("member_id") or "")
            snapshots = [
                event
                for event in cohort_events
                if str(event.payload.get("cohort") or "") == outcome_cohort
            ]
            if snapshots and not any(member_id in _member_map(event) for event in snapshots):
                errors.append(prefix + f"counterfactual member {member_id} is absent from its cohort")

        if closed is not None:
            disposition = str(closed.payload.get("disposition") or "").upper()
            allowed_dispositions = {
                "INTENTIONAL_HOLD",
                "SYSTEM_FALLBACK_NO_ACTIONS",
                "VALIDATION_REJECTED",
                "SUPERSEDED",
                "INCUBATING_RESEARCH",
                "OPERATOR_REJECTED",
                "FILLED",
                "PARTIALLY_FILLED",
                "EXECUTION_DROPPED",
            }
            if disposition not in allowed_dispositions:
                errors.append(prefix + f"unknown closed-cycle disposition {disposition!r}")
            mandatory_singletons = {
                EventType.CYCLE_OPENED: opened,
                EventType.BOARD_CAPTURED: board,
                EventType.GATES_EVALUATED: gates,
                EventType.MENU_PRESENTED: menu,
            }
            for kind, event in mandatory_singletons.items():
                if event is None:
                    errors.append(prefix + f"closed cycle is missing {kind.value}")
            for required_cohort in (
                Cohort.HOLDINGS,
                Cohort.CASH,
                Cohort.BENCHMARK,
                Cohort.FULL_BOARD,
                Cohort.GATE_SURVIVORS,
                Cohort.PRESENTED_MENU,
                Cohort.MODEL_PROPOSED,
                Cohort.VALIDATOR_ACCEPTED,
            ):
                if cohort(required_cohort) is None:
                    errors.append(prefix + f"closed cycle is missing {required_cohort.value} cohort")
            if set(validators) != set(proposals):
                errors.append(prefix + "closed cycle must resolve every model proposal in validation")
            if disposition == "INTENTIONAL_HOLD":
                if str(closed.payload.get("decision_origin") or "").lower() != "ai_model":
                    errors.append(
                        prefix + "INTENTIONAL_HOLD requires decision_origin=ai_model"
                    )
                if proposals or accepted or humans or executions or fills:
                    errors.append(
                        prefix
                        + "INTENTIONAL_HOLD requires zero proposals and no downstream decisions"
                    )
            elif disposition == "SYSTEM_FALLBACK_NO_ACTIONS":
                if (
                    str(closed.payload.get("decision_origin") or "").lower()
                    != "system_fallback"
                ):
                    errors.append(
                        prefix
                        + "SYSTEM_FALLBACK_NO_ACTIONS requires decision_origin=system_fallback"
                    )
                if proposals or accepted or humans or executions or fills:
                    errors.append(
                        prefix
                        + "SYSTEM_FALLBACK_NO_ACTIONS requires zero proposals and no downstream decisions"
                    )
            elif disposition == "VALIDATION_REJECTED":
                if not proposals or accepted or humans or executions or fills:
                    errors.append(
                        prefix
                        + "VALIDATION_REJECTED requires proposals with every proposal rejected"
                    )
            elif disposition in {"SUPERSEDED", "INCUBATING_RESEARCH"}:
                if humans or executions or fills:
                    errors.append(
                        prefix
                        + f"{disposition} must stop after validation without execution facts"
                    )
            elif disposition == "OPERATOR_REJECTED":
                if not accepted or set(humans) != accepted or approved or executions or fills:
                    errors.append(
                        prefix
                        + "OPERATOR_REJECTED requires every accepted proposal to be human-rejected"
                    )
            elif disposition in {"FILLED", "PARTIALLY_FILLED", "EXECUTION_DROPPED"}:
                if not accepted or set(humans) != accepted:
                    errors.append(
                        prefix
                        + f"{disposition} must resolve every accepted proposal with a human decision"
                    )
                if not approved or set(executions) != approved:
                    errors.append(
                        prefix
                        + f"{disposition} must resolve every human-approved proposal at execution"
                    )
                if set(fills) != executable:
                    errors.append(
                        prefix + "closed cycle must record exactly every executable fill"
                    )
                dropped = set(executions) - executable
                if disposition == "FILLED" and (not fills or dropped):
                    errors.append(prefix + "FILLED requires every execution decision to fill")
                if disposition == "PARTIALLY_FILLED" and (not fills or not dropped):
                    errors.append(
                        prefix + "PARTIALLY_FILLED requires both filled and dropped proposals"
                    )
                if disposition == "EXECUTION_DROPPED" and (fills or not dropped):
                    errors.append(
                        prefix + "EXECUTION_DROPPED requires all approved proposals to be dropped"
                    )
                if cohort(Cohort.HUMAN_APPROVED) is None:
                    errors.append(prefix + "resolved execution cycle is missing human_approved cohort")
                if cohort(Cohort.FILLED, "execution") is None:
                    errors.append(prefix + "resolved execution cycle is missing filled cohort")
            if disposition == "OPERATOR_REJECTED" and cohort(Cohort.HUMAN_APPROVED) is None:
                errors.append(prefix + "operator-rejected cycle is missing human_approved cohort")
            if fills:
                if cohort_by_key.get((Cohort.HOLDINGS.value, "post_execution")) is None:
                    errors.append(prefix + "filled cycle is missing post-execution holdings")
                if cohort_by_key.get((Cohort.CASH.value, "post_execution")) is None:
                    errors.append(prefix + "filled cycle is missing post-execution cash")

    for event in events:
        if event.event_type != EventType.HYPOTHESIS_FROZEN.value:
            continue
        discovery_ids = list(event.payload.get("discovery_event_ids") or [])
        if not discovery_ids:
            errors.append(f"trace {event.trace_id}: frozen hypothesis has no discovery provenance")
            continue
        missing = [event_id for event_id in discovery_ids if event_id not in event_by_id]
        if missing:
            errors.append(f"trace {event.trace_id}: frozen hypothesis references unknown events")
        wrong = [
            event_id
            for event_id in discovery_ids
            if event_id in event_by_id
            and event_by_id[event_id].event_type != EventType.COUNTERFACTUAL_OUTCOME.value
        ]
        if wrong:
            errors.append(
                f"trace {event.trace_id}: discovery provenance must be counterfactual outcomes"
            )
        late = [
            event_id
            for event_id in discovery_ids
            if event_id in event_by_id
            and (
                event_by_id[event_id].sequence >= event.sequence
                or _timestamp_utc(event_by_id[event_id].occurred_at)
                >= _timestamp_utc(event.occurred_at)
            )
        ]
        if late:
            errors.append(
                f"trace {event.trace_id}: discovery provenance must predate the hypothesis freeze"
            )

    return LedgerVerification(
        ok=not errors,
        event_count=len(events),
        last_hash=events[-1].event_hash,
        errors=tuple(dict.fromkeys(errors)),
    )


def verify_events(
    events: Sequence[LedgerEvent], *, semantic: bool = True, verified_prefix: int = 0
) -> LedgerVerification:
    """Verify the hash chain, envelopes and (optionally) lifecycle semantics.

    ``verified_prefix`` is the number of leading events this process already
    verified byte-for-byte (see ``_verify_file``). Their envelope and hash
    checks are skipped, and only traces that later events touch are
    re-checked semantically; ledger-wide checks still run over every event.
    """
    errors: list[str] = []
    previous_hash = GENESIS_HASH
    seen_ids: set[str] = set()
    expected_sequence = 1
    for index, event in enumerate(events):
        if index < verified_prefix:
            seen_ids.add(event.event_id)
            previous_hash = event.event_hash
            expected_sequence += 1
            continue
        try:
            validate_draft(
                EventDraft(
                    portfolio_id=event.portfolio_id,
                    trace_id=event.trace_id,
                    proposal_id=event.proposal_id,
                    event_type=event.event_type,
                    occurred_at=event.occurred_at,
                    source=event.source,
                    event_id=event.event_id,
                    payload=event.payload,
                )
            )
        except LedgerError as exc:
            errors.append(f"sequence {event.sequence}: schema invalid ({exc})")
        try:
            _require_timestamp(event.recorded_at, "recorded_at")
        except LedgerError as exc:
            errors.append(f"sequence {event.sequence}: envelope invalid ({exc})")
        if len(event.previous_hash) != 64 or any(
            char not in "0123456789abcdef" for char in event.previous_hash
        ):
            errors.append(f"sequence {event.sequence}: previous_hash is not SHA-256 hex")
        if len(event.event_hash) != 64 or any(
            char not in "0123456789abcdef" for char in event.event_hash
        ):
            errors.append(f"sequence {event.sequence}: event_hash is not SHA-256 hex")
        if event.schema_version != SCHEMA_VERSION:
            errors.append(
                f"sequence {event.sequence}: schema {event.schema_version}, expected {SCHEMA_VERSION}"
            )
        if event.sequence != expected_sequence:
            errors.append(
                f"sequence gap: found {event.sequence}, expected {expected_sequence}"
            )
        if event.event_id in seen_ids:
            errors.append(f"duplicate event_id: {event.event_id}")
        seen_ids.add(event.event_id)
        if event.previous_hash != previous_hash:
            errors.append(f"sequence {event.sequence}: previous_hash mismatch")
        raw = asdict(event)
        recorded_hash = raw.pop("event_hash")
        computed = _hash_event(raw)
        if recorded_hash != computed:
            errors.append(f"sequence {event.sequence}: event_hash mismatch")
        previous_hash = event.event_hash
        expected_sequence += 1
    if semantic and not errors:
        semantic_result = verify_trace_semantics(
            events,
            only_traces=(
                {event.trace_id for event in events[verified_prefix:]}
                if verified_prefix else None
            ),
        )
        errors.extend(semantic_result.errors)
    return LedgerVerification(
        ok=not errors,
        event_count=len(events),
        last_hash=previous_hash,
        errors=tuple(errors),
    )


# Bytes this process has fully verified, per ledger file: (length, sha256,
# event count). A later read whose first `length` bytes still hash the same
# re-checks only what follows (2026-10-31: every append re-verified MAX's
# whole 213 MB ledger, three passes per write, ~6 of an 8-minute Analyze).
# In-process only: each new process (startup, jobs) starts with a full check.
_VERIFIED_PREFIX: dict[str, tuple[int, str, int]] = {}


def _ledger_lines(data: bytes) -> Iterator[str]:
    """Yield the ledger's lines (without their newline) one at a time.

    Splits on b"\\n" exactly as ``data.decode().split("\\n")`` did, but decodes a
    line at a time, so a ledger of hundreds of MB is not also held as a second
    full-size decoded string and a third full-size list of lines while it is
    being parsed.
    """
    for raw in io.BytesIO(data):
        line = raw.decode("utf-8")
        yield line[:-1] if line.endswith("\n") else line


def _hash_range(digest, parts: Sequence[bytes], start: int, stop: int) -> None:
    """Feed bytes ``start:stop`` of the concatenation of ``parts`` to ``digest``."""
    offset = 0
    for part in parts:
        lo = max(start - offset, 0)
        hi = min(stop - offset, len(part))
        if lo < hi:
            digest.update(memoryview(part)[lo:hi])
        offset += len(part)


def _verify_file(
    target: Path, data: bytes, events: Sequence[LedgerEvent], appended: bytes = b""
) -> LedgerVerification:
    """Verify ``data + appended`` without concatenating them: a ledger of
    hundreds of MB would otherwise be copied whole just to be hashed."""
    key = str(target.resolve())
    parts = (data, appended) if appended else (data,)
    total = len(data) + len(appended)
    trusted = 0
    digest = hashlib.sha256()
    memo = _VERIFIED_PREFIX.get(key)
    if memo is not None:
        length, prefix_sha, count = memo
        if length <= total and count <= len(events):
            _hash_range(digest, parts, 0, length)
            if digest.hexdigest() == prefix_sha:
                trusted = count
                _hash_range(digest, parts, length, total)
    if not trusted:
        digest = hashlib.sha256()
        _hash_range(digest, parts, 0, total)
    result = verify_events(events, verified_prefix=trusted)
    # Only whole lines can be a trusted prefix: a later append must not be
    # able to extend the last verified line.
    if result.ok and (not total or (appended or data).endswith(b"\n")):
        _VERIFIED_PREFIX[key] = (total, digest.hexdigest(), len(events))
    else:
        _VERIFIED_PREFIX.pop(key, None)
    return result


def verify_ledger(path: str | Path) -> LedgerVerification:
    target = Path(path)
    if not target.exists():
        return LedgerVerification(True, 0, GENESIS_HASH)
    try:
        with _locked_reader(target) as handle:
            data = handle.read()
        events = _parse_lines(_ledger_lines(data))
    except (OSError, LedgerError) as exc:
        return LedgerVerification(False, 0, GENESIS_HASH, (str(exc),))
    return _verify_file(target, data, events)


def read_events(
    path: str | Path,
    *,
    trace_id: str | None = None,
    proposal_id: str | None = None,
    verify: bool = True,
) -> list[LedgerEvent]:
    target = Path(path)
    if not target.exists():
        return []
    with _locked_reader(target) as handle:
        data = handle.read()
    events = _parse_lines(_ledger_lines(data))
    if verify:
        result = _verify_file(target, data, events)
        if not result.ok:
            raise LedgerError("; ".join(result.errors))
    if trace_id is not None:
        events = [event for event in events if event.trace_id == trace_id]
    if proposal_id is not None:
        events = [event for event in events if event.proposal_id == proposal_id]
    return events


@contextmanager
def _locked_reader(target: Path):
    with target.open("rb") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_SH)
        try:
            yield handle
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def append_event(draft: EventDraft, path: str | Path | None = None) -> LedgerEvent:
    """Append one event, or return the identical prior event on retry.

    A caller should supply a stable ``event_id`` when an operational step may
    retry.  Reusing an ID with different contents fails closed.
    """

    return append_events((draft,), path=path)[0]


def append_events(
    drafts: Iterable[EventDraft], path: str | Path | None = None
) -> tuple[LedgerEvent, ...]:
    """Append an ordered batch under one lock and one durable write.

    Stable IDs are idempotent across retries.  If a stable ID is retried with
    ``occurred_at=None``, the prior event's timestamp is reused before content
    comparison instead of manufacturing a new timestamp and rejecting the
    otherwise-identical fact.
    """

    pending = tuple(drafts)
    if not pending:
        return ()
    # Validate before creating the file so malformed input leaves no empty
    # production artifact.  Retry-aware timestamp normalization happens again
    # after the existing ledger is known under lock.
    preflight = tuple(validate_draft(draft) for draft in pending)
    portfolio_ids = {draft.portfolio_id for draft in preflight}
    if len(portfolio_ids) != 1:
        raise LedgerError("one ledger batch cannot contain multiple portfolios")
    target = Path(path) if path is not None else ledger_path(preflight[0].portfolio_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            data = handle.read()
            existing = _parse_lines(_ledger_lines(data))
            by_id = {event.event_id: event for event in existing}
            results: list[LedgerEvent] = []
            new_events: list[LedgerEvent] = []
            # Chained onto the stored tail; one verification of the combined
            # ledger below covers the existing events and the new ones.
            previous_hash = existing[-1].event_hash if existing else GENESIS_HASH
            next_sequence = len(existing) + 1
            for original, fallback in zip(pending, preflight):
                event_id = fallback.event_id or uuid.uuid4().hex
                prior = by_id.get(event_id)
                if prior is not None and original.occurred_at is None:
                    clean = validate_draft(
                        EventDraft(
                            portfolio_id=original.portfolio_id,
                            trace_id=original.trace_id,
                            proposal_id=original.proposal_id,
                            event_type=original.event_type,
                            payload=original.payload,
                            occurred_at=prior.occurred_at,
                            source=original.source,
                            event_id=event_id,
                        )
                    )
                else:
                    clean = fallback
                if prior is not None:
                    if _event_core(prior) != _draft_core(clean):
                        raise LedgerError(
                            f"event_id {event_id} was already used for different data"
                        )
                    results.append(prior)
                    continue
                raw: dict[str, Any] = {
                    "schema_version": SCHEMA_VERSION,
                    "sequence": next_sequence,
                    "event_id": event_id,
                    "portfolio_id": clean.portfolio_id,
                    "trace_id": clean.trace_id,
                    "proposal_id": clean.proposal_id,
                    "event_type": _event_type(clean.event_type).value,
                    "occurred_at": clean.occurred_at,
                    "recorded_at": _utc_now(),
                    "source": clean.source,
                    "payload": dict(clean.payload),
                    "previous_hash": previous_hash,
                }
                raw["event_hash"] = _hash_event(raw)
                event = LedgerEvent.from_dict(raw)
                by_id[event_id] = event
                new_events.append(event)
                results.append(event)
                previous_hash = event.event_hash
                next_sequence += 1

            combined = [*existing, *new_events]
            # A write torn exactly before its final "\n" leaves a complete,
            # parsed last event with no line break. Appending straight after it
            # would glue two events onto one line and make the whole ledger
            # unreadable. Restore the separator in the same locked write: the
            # hash covers each event's content, never the newline, and the
            # combined bytes are verified below before anything is written.
            separator = b"\n" if data and not data.endswith(b"\n") else b""
            appended = separator + "".join(
                _canonical_json(asdict(event)) + "\n" for event in new_events
            ).encode("utf-8")
            combined_verification = _verify_file(target, data, combined, appended)
            if not combined_verification.ok:
                verification = _verify_file(target, data, existing)
                if not verification.ok:
                    raise LedgerError(
                        "refusing to append to an invalid ledger: "
                        + "; ".join(verification.errors)
                    )
                raise LedgerError(
                    "refusing semantically invalid ledger append: "
                    + "; ".join(combined_verification.errors)
                )
            if new_events:
                handle.seek(0, os.SEEK_END)
                handle.write(appended)
                handle.flush()
                os.fsync(handle.fileno())
                if separator:
                    print(f"[evaluation_ledger] restored a missing final newline in {target} "
                          "before appending (no event content changed)", file=sys.stderr)
            return tuple(results)
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def cohort_snapshot(
    *,
    portfolio_id: str,
    trace_id: str,
    cohort: Cohort | str,
    decision_session_date: str,
    members: Sequence[Mapping[str, Any]],
    occurred_at: str | None = None,
    source: str = "mcr",
    event_id: str | None = None,
) -> EventDraft:
    cohort_value = cohort.value if isinstance(cohort, Cohort) else str(cohort)
    return validate_draft(
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.COHORT_SNAPSHOT,
            occurred_at=occurred_at,
            source=source,
            event_id=event_id,
            payload={
                "cohort": cohort_value,
                "decision_session_date": decision_session_date,
                "members": [dict(member) for member in members],
            },
        )
    )


def extract_trace_events(trace: Mapping[str, Any]) -> TraceExtraction:
    """Best-effort, read-only bridge from current decision traces.

    The adapter never invents missing facts.  It reports gaps for human
    decisions, complete pre-gate boards, book snapshots, or proposal identity
    that an older trace did not capture.  New live hooks should write those
    events at their source rather than relying on this compatibility bridge.
    """

    portfolio_id = _require_identifier(trace.get("portfolio_id"), "portfolio_id")
    trace_id = _require_identifier(trace.get("trace_id"), "trace_id")
    started_at = str(trace.get("started_at") or _utc_now())
    decision_date = started_at[:10]
    events: list[EventDraft] = [
        EventDraft(
            portfolio_id=portfolio_id,
            trace_id=trace_id,
            event_type=EventType.CYCLE_OPENED,
            occurred_at=started_at,
            source="decision_trace_import",
            event_id=f"{trace_id}:cycle-opened",
            payload={
                "decision_session_date": decision_date,
                "analyze_mode": str(trace.get("analyze_mode") or "unknown"),
                "branch": trace.get("branch"),
            },
        )
    ]
    gaps: list[str] = []
    steps = list(trace.get("steps") or [])

    watch = next(
        (step for step in steps if step.get("step_type") == "watchlist_scoring"), None
    )
    candidate_ids: dict[str, str] = {}
    if watch is not None:
        candidates = []
        for rank, candidate in enumerate(watch.get("candidates") or [], 1):
            ticker = str(candidate.get("ticker") or "").upper()
            if not ticker:
                continue
            candidate_id = f"{trace_id}:candidate:{rank}:{ticker}"
            candidate_ids.setdefault(ticker, candidate_id)
            candidates.append(
                {
                    "candidate_id": candidate_id,
                    "ticker": ticker,
                    "rank": rank,
                    "score": candidate.get("score"),
                    "data_completeness": candidate.get("data_completeness"),
                    "decision_price": candidate.get("current_price"),
                }
            )
        expected = int(watch.get("total_scored") or 0)
        # Today's WatchlistScoringStep is written *after* candidate gates.  Its
        # own count may be internally complete, but it is not the pre-gate full
        # board required for unbiased attribution.  Never relabel it as one.
        complete = False
        events.append(
            EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                event_type=EventType.BOARD_CAPTURED,
                occurred_at=str(watch.get("started_at") or started_at),
                source="decision_trace_import",
                event_id=f"{trace_id}:board",
                payload={
                    "expected_count": expected,
                    "complete": complete,
                    "capture_stage": "post_gate_legacy_trace",
                    "candidates": candidates,
                    "threshold_applied": watch.get("threshold_applied"),
                    "threshold_enforced": bool(watch.get("threshold_enforced", False)),
                },
            )
        )
        gaps.append("decision trace contains only the post-gate board, not the full scored board")
    else:
        gaps.append("decision trace has no structured board")

    prompt = next(
        (step for step in steps if step.get("step_type") == "ai_allocator_prompt"), None
    )
    if prompt is not None:
        shown: list[dict[str, Any]] = []
        try:
            from shadow_bench import parse_shown_candidates

            shown = parse_shown_candidates(str(prompt.get("prompt_text") or ""))
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "trace %s: shown candidates not parsed from the PM prompt: %s",
                trace_id, exc,
            )
            shown = []
        members = []
        for rank, item in enumerate(shown, 1):
            ticker = str(item.get("ticker") or "").upper()
            members.append(
                {
                    "member_id": candidate_ids.get(
                        ticker, f"{trace_id}:menu:{rank}:{ticker}"
                    ),
                    "symbol": ticker,
                    "weight": 1.0,
                    "rank": rank,
                    "decision_price": item.get("price"),
                }
            )
        events.append(
            EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                event_type=EventType.MENU_PRESENTED,
                occurred_at=str(prompt.get("started_at") or started_at),
                source="decision_trace_import",
                event_id=f"{trace_id}:menu",
                payload={
                    "members": members,
                    "expected_count": prompt.get("candidate_count"),
                    "complete": len(members) == int(prompt.get("candidate_count") or 0),
                },
            )
        )
        if len(members) != int(prompt.get("candidate_count") or 0):
            gaps.append("prompt menu could not be reconstructed completely")
    else:
        gaps.append("decision trace has no allocator prompt/menu")

    parsed = next(
        (step for step in steps if step.get("step_type") == "ai_allocator_parse"), None
    )
    if parsed is not None:
        for bucket, action_type in (
            ("parsed_buys", "BUY"),
            ("parsed_sells", "SELL"),
            ("parsed_trims", "TRIM"),
        ):
            for index, proposal in enumerate(parsed.get(bucket) or []):
                proposal_id = str(
                    proposal.get("_proposal_id") or proposal.get("proposal_id") or ""
                ).strip()
                if not proposal_id:
                    gaps.append(f"legacy {action_type} proposal at index {index} has no proposal_id")
                    continue
                events.append(
                    EventDraft(
                        portfolio_id=portfolio_id,
                        trace_id=trace_id,
                        proposal_id=proposal_id,
                        event_type=EventType.MODEL_PROPOSAL,
                        occurred_at=str(parsed.get("started_at") or started_at),
                        source="decision_trace_import",
                        event_id=f"{trace_id}:proposal:{proposal_id}",
                        payload={
                            "ticker": str(proposal.get("ticker") or "").upper(),
                            "action_type": action_type,
                            "requested_shares": proposal.get("shares"),
                            "decision_price": proposal.get("price"),
                            "raw": dict(proposal),
                        },
                    )
                )

    validation = next(
        (step for step in steps if step.get("step_type") == "ai_allocator_validate"), None
    )
    if validation is not None:
        for item in validation.get("validations") or []:
            proposal_id = str(item.get("proposal_id") or "").strip()
            if not proposal_id:
                gaps.append("validator decision has no proposal_id")
                continue
            accepted = bool(item.get("accepted"))
            reason = item.get("rejection_reason")
            modifications = list(item.get("modifications") or [])
            events.append(
                EventDraft(
                    portfolio_id=portfolio_id,
                    trace_id=trace_id,
                    proposal_id=proposal_id,
                    event_type=EventType.VALIDATOR_DECISION,
                    occurred_at=str(validation.get("started_at") or started_at),
                    source="decision_trace_import",
                    event_id=f"{trace_id}:validator:{proposal_id}",
                    payload={
                        "decision": "ACCEPT" if accepted else "REJECT",
                        "reason_codes": ([str(reason)] if reason else modifications),
                        "modifications": modifications,
                    },
                )
            )

    execute = trace.get("execute_step") or {}
    for item in execute.get("transactions_written") or []:
        proposal_id = str(item.get("proposal_id") or "").strip()
        if not proposal_id:
            gaps.append("fill has no proposal_id")
            continue
        events.append(
            EventDraft(
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                proposal_id=proposal_id,
                event_type=EventType.FILL_RECORDED,
                occurred_at=str(execute.get("started_at") or trace.get("completed_at") or started_at),
                source="decision_trace_import",
                event_id=f"{trace_id}:fill:{item.get('transaction_id') or proposal_id}",
                payload={
                    "transaction_id": str(item.get("transaction_id") or "unknown"),
                    "ticker": str(item.get("ticker") or "").upper(),
                    "action_type": str(item.get("action") or "").upper(),
                    "shares": item.get("shares"),
                    "price": item.get("price"),
                },
            )
        )

    gaps.extend(
        [
            "human decisions require a source hook; they are not in decision_trace",
            "holdings and cash cohorts require pre/post execution source hooks",
            "benchmark cohort requires an explicit benchmark snapshot hook",
            "candidate gate failures require a pre-gate source hook",
        ]
    )
    return TraceExtraction(
        events=tuple(validate_draft(event) for event in events),
        gaps=tuple(dict.fromkeys(gaps)),
    )


__all__ = [
    "Cohort",
    "EventDraft",
    "EventType",
    "LedgerError",
    "LedgerEvent",
    "LedgerVerification",
    "TraceExtraction",
    "append_event",
    "append_events",
    "cohort_snapshot",
    "extract_trace_events",
    "ledger_path",
    "read_events",
    "validate_draft",
    "verify_events",
    "verify_ledger",
    "verify_trace_semantics",
]
