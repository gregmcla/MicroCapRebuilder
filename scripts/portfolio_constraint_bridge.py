#!/usr/bin/env python3
"""Adapters between MCR's live action/state objects and the pure risk engine.

The risk engine intentionally knows nothing about pandas, ``PortfolioState``,
or ``ReviewedAction``.  This module is the one translation boundary used at
both analyze time and immediately before execution.
"""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, is_dataclass, replace
import math
from typing import Mapping, Optional, Sequence

from ai_review import ReviewedAction
from enhanced_structures import ProposedAction
from portfolio_constraints import (
    Action,
    BookSnapshot,
    ConstraintDecision,
    ConstraintOutcome,
    ConstraintPolicy,
    ConstraintReport,
    EvidenceItem,
    EvidenceStatus,
    Position,
    Proposal,
    evaluate,
)


_UNKNOWN_SECTORS = {"", "unknown", "none", "null", "n/a", "na", "unclassified"}


@dataclass(frozen=True)
class ConstraintDrop:
    proposal_id: str
    ticker: str
    action_type: str
    requested_shares: int
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class ConstraintApplication:
    actions: tuple[ReviewedAction, ...]
    drops: tuple[ConstraintDrop, ...]
    report: ConstraintReport


def apply_constraints(
    *,
    policy: ConstraintPolicy,
    state,
    actions: Sequence[ReviewedAction],
    sector_map: Optional[Mapping[str, object]] = None,
    operative_stops: Optional[Mapping[str, object]] = None,
    execution_recheck: bool = False,
) -> ConstraintApplication:
    """Evaluate and faithfully translate accepted/resized MCR actions.

    At execution, the number of shares already authorized at analyze/approval
    time becomes an immutable ceiling.  A refreshed book or price may shrink or
    reject an action, but can never make it larger than the operator approved.
    """

    sector_lookup = {
        _ticker(key): _sector(value) for key, value in (sector_map or {}).items()
    }
    book = book_from_state(
        state,
        sector_map=sector_lookup,
        operative_stops=operative_stops,
    )
    proposals = tuple(
        proposal_from_reviewed(
            reviewed,
            sector=sector_lookup.get(_ticker(reviewed.original.ticker)),
            execution_recheck=execution_recheck,
        )
        for reviewed in actions
    )
    report = evaluate(policy, book, proposals)

    accepted: list[ReviewedAction] = []
    drops: list[ConstraintDrop] = []
    for reviewed, decision in zip(actions, report.decisions):
        if decision.outcome is ConstraintOutcome.REJECT:
            drops.append(_drop(decision))
            continue
        accepted.append(_apply_decision(reviewed, decision))

    return ConstraintApplication(
        actions=tuple(accepted),
        drops=tuple(drops),
        report=report,
    )


def book_from_state(
    state,
    *,
    sector_map: Optional[Mapping[str, object]] = None,
    operative_stops: Optional[Mapping[str, object]] = None,
) -> BookSnapshot:
    """Freeze a point-in-time MCR state for deterministic evaluation."""

    sector_lookup = {
        _ticker(key): _sector(value) for key, value in (sector_map or {}).items()
    }
    stop_lookup = {
        _ticker(key): _finite_or_none(value) for key, value in (operative_stops or {}).items()
    }
    positions: list[Position] = []
    frame = getattr(state, "positions", None)
    if frame is not None and not frame.empty:
        for _, row in frame.iterrows():
            ticker = _ticker(row.get("ticker"))
            shares = _strict_positive_int(row.get("shares"), f"{ticker} held shares")
            price = _positive_float(row.get("current_price"), f"{ticker} current price")
            row_stop = _finite_or_none(row.get("stop_loss"))
            stop = stop_lookup.get(ticker, row_stop)
            if stop is not None and stop < 0:
                raise ValueError(f"{ticker} operative stop cannot be negative")
            sector = sector_lookup.get(ticker) or _sector(row.get("sector"))
            positions.append(
                Position(
                    ticker=ticker,
                    shares=shares,
                    price=price,
                    operative_stop=stop,
                    sector=sector,
                )
            )

    return BookSnapshot(
        total_equity=_positive_float(getattr(state, "total_equity", None), "total equity"),
        cash=_nonnegative_float(getattr(state, "cash", None), "cash"),
        positions=tuple(positions),
    )


def proposal_from_reviewed(
    reviewed: ReviewedAction,
    *,
    sector: Optional[str],
    execution_recheck: bool,
) -> Proposal:
    """Translate one reviewed action without trusting permissive coercions."""

    action = reviewed.original
    requested = (
        reviewed.modified_shares
        if reviewed.modified_shares is not None
        else action.shares
    )
    stop = (
        reviewed.modified_stop
        if reviewed.modified_stop is not None
        else action.stop_loss
    )
    action_type = str(action.action_type or "").strip().upper()
    try:
        engine_action: object = Action(action_type)
    except ValueError:
        engine_action = action_type

    clean_sector = _sector(sector)
    evidence = None
    if action_type == Action.BUY.value:
        evidence = EvidenceItem(
            ticker=_ticker(action.ticker),
            sector=clean_sector,
            status=(
                EvidenceStatus.CURRENT
                if clean_sector is not None
                else EvidenceStatus.UNKNOWN
            ),
        )

    # Do not coerce strings/bools into valid money fields here.  The engine's
    # typed boundary must reject malformed adapter input rather than bless it.
    shares = requested if isinstance(requested, int) and not isinstance(requested, bool) else requested
    price = action.price if isinstance(action.price, (int, float)) and not isinstance(action.price, bool) else action.price
    stop_price = stop if action_type == Action.BUY.value else None
    prior = action.shares if execution_recheck else None

    return Proposal(
        proposal_id=action.proposal_id,
        ticker=action.ticker,
        action=engine_action,  # type: ignore[arg-type]
        shares=shares,  # type: ignore[arg-type]
        price=price,  # type: ignore[arg-type]
        stop_price=stop_price,
        evidence=evidence,
        selected=True,
        prior_authorized_shares=prior,
    )


def _apply_decision(
    reviewed: ReviewedAction,
    decision: ConstraintDecision,
) -> ReviewedAction:
    action = reviewed.original
    if is_dataclass(action):
        new_action = replace(action, shares=decision.authorized_shares)
    else:
        # JSON-restored pending slots normalize their original action to a
        # SimpleNamespace for compatibility with historical payloads.
        new_action = copy(action)
        new_action.shares = decision.authorized_shares
    if action.action_type == Action.BUY.value and decision.authorized_stop_price is not None:
        if is_dataclass(new_action):
            new_action = replace(new_action, stop_loss=decision.authorized_stop_price)
        else:
            new_action.stop_loss = decision.authorized_stop_price
    # The canonical action now contains the exact authorized values.  Clear
    # stale overlay fields so later code cannot accidentally resurrect the
    # pre-constraint amount. JSON-restored slots use SimpleNamespace for this
    # wrapper as well as for ``original``.
    if is_dataclass(reviewed):
        return replace(
            reviewed,
            original=new_action,
            modified_shares=None,
            modified_stop=None,
        )
    new_reviewed = copy(reviewed)
    new_reviewed.original = new_action
    new_reviewed.modified_shares = None
    new_reviewed.modified_stop = None
    return new_reviewed


def _drop(decision: ConstraintDecision) -> ConstraintDrop:
    return ConstraintDrop(
        proposal_id=str(decision.proposal.proposal_id or ""),
        ticker=_ticker(decision.proposal.ticker),
        action_type=str(getattr(decision.proposal.action, "value", decision.proposal.action)),
        requested_shares=decision.requested_shares,
        reason_codes=tuple(reason.value for reason in decision.reason_codes),
    )


def _ticker(value: object) -> str:
    return str(value or "").strip().upper()


def _sector(value: object) -> Optional[str]:
    text = str(value or "").strip()
    return None if text.lower() in _UNKNOWN_SECTORS else text


def _finite_or_none(value: object) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive_float(value: object, label: str) -> float:
    number = _finite_or_none(value)
    if number is None or number <= 0:
        raise ValueError(f"{label} must be positive and finite")
    return number


def _nonnegative_float(value: object, label: str) -> float:
    number = _finite_or_none(value)
    if number is None or number < 0:
        raise ValueError(f"{label} must be non-negative and finite")
    return number


def _strict_positive_int(value: object, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a positive integer")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a positive integer") from None
    if not math.isfinite(number) or number < 1 or not number.is_integer():
        raise ValueError(f"{label} must be a positive integer")
    return int(number)
