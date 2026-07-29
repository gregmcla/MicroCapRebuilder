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
import json
import math
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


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
        {"ticker", "action_type", "requested_shares", "decision_price"}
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


@dataclass(frozen=True)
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

    if kind in {EventType.MODEL_PROPOSAL, EventType.FILL_RECORDED}:
        shares_key = "requested_shares" if kind is EventType.MODEL_PROPOSAL else "shares"
        shares = payload[shares_key]
        if not isinstance(shares, (int, float)) or not math.isfinite(float(shares)):
            raise LedgerError(f"{shares_key} must be finite")
        if float(shares) <= 0:
            raise LedgerError(f"{shares_key} must be positive")
        price_key = "decision_price" if kind is EventType.MODEL_PROPOSAL else "price"
        price = payload[price_key]
        if not isinstance(price, (int, float)) or not math.isfinite(float(price)):
            raise LedgerError(f"{price_key} must be finite")
        if float(price) <= 0:
            raise LedgerError(f"{price_key} must be positive")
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


def _parse_lines(lines: Iterable[str]) -> list[LedgerEvent]:
    events: list[LedgerEvent] = []
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            events.append(LedgerEvent.from_dict(raw))
        except (json.JSONDecodeError, TypeError) as exc:
            raise LedgerError(f"invalid ledger line {line_no}: {exc}") from exc
    return events


def verify_events(events: Sequence[LedgerEvent]) -> LedgerVerification:
    errors: list[str] = []
    previous_hash = GENESIS_HASH
    seen_ids: set[str] = set()
    expected_sequence = 1
    for event in events:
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
    return LedgerVerification(
        ok=not errors,
        event_count=len(events),
        last_hash=previous_hash,
        errors=tuple(errors),
    )


def verify_ledger(path: str | Path) -> LedgerVerification:
    target = Path(path)
    if not target.exists():
        return LedgerVerification(True, 0, GENESIS_HASH)
    try:
        events = _parse_lines(target.read_text().splitlines())
    except (OSError, LedgerError) as exc:
        return LedgerVerification(False, 0, GENESIS_HASH, (str(exc),))
    return verify_events(events)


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
    events = _parse_lines(target.read_text().splitlines())
    if verify:
        result = verify_events(events)
        if not result.ok:
            raise LedgerError("; ".join(result.errors))
    if trace_id is not None:
        events = [event for event in events if event.trace_id == trace_id]
    if proposal_id is not None:
        events = [event for event in events if event.proposal_id == proposal_id]
    return events


def append_event(draft: EventDraft, path: str | Path | None = None) -> LedgerEvent:
    """Append one event, or return the identical prior event on retry.

    A caller should supply a stable ``event_id`` when an operational step may
    retry.  Reusing an ID with different contents fails closed.
    """

    clean = validate_draft(draft)
    target = Path(path) if path is not None else ledger_path(clean.portfolio_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            events = _parse_lines(handle.readlines())
            verification = verify_events(events)
            if not verification.ok:
                raise LedgerError(
                    "refusing to append to an invalid ledger: " + "; ".join(verification.errors)
                )

            event_id = clean.event_id or uuid.uuid4().hex
            prior = next((event for event in events if event.event_id == event_id), None)
            if prior is not None:
                if _event_core(prior) != _draft_core(clean):
                    raise LedgerError(f"event_id {event_id} was already used for different data")
                return prior

            raw: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "sequence": len(events) + 1,
                "event_id": event_id,
                "portfolio_id": clean.portfolio_id,
                "trace_id": clean.trace_id,
                "proposal_id": clean.proposal_id,
                "event_type": _event_type(clean.event_type).value,
                "occurred_at": clean.occurred_at,
                "recorded_at": _utc_now(),
                "source": clean.source,
                "payload": dict(clean.payload),
                "previous_hash": verification.last_hash,
            }
            raw["event_hash"] = _hash_event(raw)
            event = LedgerEvent.from_dict(raw)
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical_json(raw) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            return event
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def append_events(
    drafts: Iterable[EventDraft], path: str | Path | None = None
) -> tuple[LedgerEvent, ...]:
    """Append drafts in order.  Each line remains its own durable event."""

    return tuple(append_event(draft, path=path) for draft in drafts)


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
        except Exception:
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
]
