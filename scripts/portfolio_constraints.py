#!/usr/bin/env python3
"""Pure, deterministic portfolio constraint evaluation.

This module deliberately owns no configuration loading, market-data fetching, or
persistence.  Callers must supply a typed policy, a point-in-time book, proposals,
and any sector/correlation evidence needed by the policy.  The same function can
therefore be called at proposal review and again immediately before execution.

Long-only semantics are intentional: capped sells are simulated first so they can
fund buys, then buys are evaluated in proposal order.  Decisions are returned in
the caller's original order and retain the exact immutable Proposal object that
was supplied.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Iterable, Optional, Sequence


_EPSILON = 1e-9
_UNKNOWN_TEXT = {"", "unknown", "none", "null", "n/a", "na", "unclassified"}


class Action(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class EnforcementMode(str, Enum):
    """How unavailable evidence is handled.

    Known limits are enforced in both modes.  OBSERVE only changes unavailable
    sector/correlation evidence from a rejection into an explicit observation.
    """

    ENFORCE = "ENFORCE"
    OBSERVE = "OBSERVE"


class EvidenceStatus(str, Enum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class ConstraintOutcome(str, Enum):
    ACCEPT = "ACCEPT"
    RESIZE = "RESIZE"
    REJECT = "REJECT"


class ReasonCode(str, Enum):
    MISSING_PROPOSAL_ID = "MISSING_PROPOSAL_ID"
    DUPLICATE_PROPOSAL_ID = "DUPLICATE_PROPOSAL_ID"
    DESELECTED = "DESELECTED"
    INVALID_TICKER = "INVALID_TICKER"
    INVALID_ACTION = "INVALID_ACTION"
    INVALID_SHARES = "INVALID_SHARES"
    INVALID_PRICE = "INVALID_PRICE"
    INVALID_STOP = "INVALID_STOP"
    POSITION_NOT_HELD = "POSITION_NOT_HELD"
    SELL_CAPPED_TO_HOLDING = "SELL_CAPPED_TO_HOLDING"
    PRIOR_AUTHORIZATION_CEILING = "PRIOR_AUTHORIZATION_CEILING"
    INSUFFICIENT_CASH = "INSUFFICIENT_CASH"
    MAX_POSITIONS = "MAX_POSITIONS"
    OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION = "OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION"
    MAX_POSITION_PCT = "MAX_POSITION_PCT"
    MAX_LOSS_AT_STOP_PCT = "MAX_LOSS_AT_STOP_PCT"
    MAX_INVESTED_PCT = "MAX_INVESTED_PCT"
    MAX_SECTOR_PCT = "MAX_SECTOR_PCT"
    MAX_TOP3_PCT = "MAX_TOP3_PCT"
    MIN_CASH_PCT = "MIN_CASH_PCT"
    MAX_CORRELATED_POSITIONS = "MAX_CORRELATED_POSITIONS"
    SECTOR_EVIDENCE_MISSING = "SECTOR_EVIDENCE_MISSING"
    SECTOR_EVIDENCE_STALE = "SECTOR_EVIDENCE_STALE"
    SECTOR_EVIDENCE_UNKNOWN = "SECTOR_EVIDENCE_UNKNOWN"
    CORRELATION_EVIDENCE_MISSING = "CORRELATION_EVIDENCE_MISSING"
    CORRELATION_EVIDENCE_STALE = "CORRELATION_EVIDENCE_STALE"
    CORRELATION_EVIDENCE_UNKNOWN = "CORRELATION_EVIDENCE_UNKNOWN"
    STOP_NOT_LOOSENED = "STOP_NOT_LOOSENED"
    OPERATIVE_STOP_BREACHED = "OPERATIVE_STOP_BREACHED"


@dataclass(frozen=True)
class ConstraintPolicy:
    """Typed hard limits. Percentage values use the human 0..100 scale."""

    enforcement_mode: EnforcementMode = EnforcementMode.ENFORCE
    max_positions: Optional[int] = None
    require_count_reduction_for_new_names_when_over_max_positions: bool = False
    max_position_pct: Optional[float] = None
    max_loss_at_stop_pct: Optional[float] = None
    max_invested_pct: Optional[float] = None
    max_sector_pct: Optional[float] = None
    max_top3_pct: Optional[float] = None
    min_cash_pct: Optional[float] = None
    correlation_threshold: Optional[float] = None
    max_correlated_positions: Optional[int] = None

    def __post_init__(self) -> None:
        if not isinstance(self.enforcement_mode, EnforcementMode):
            raise ValueError("enforcement_mode must be an EnforcementMode")
        if self.max_positions is not None and (
            isinstance(self.max_positions, bool)
            or not isinstance(self.max_positions, int)
            or self.max_positions < 1
        ):
            raise ValueError("max_positions must be an integer of at least 1")
        if not isinstance(self.require_count_reduction_for_new_names_when_over_max_positions, bool):
            raise ValueError("require_count_reduction_for_new_names_when_over_max_positions must be a boolean")
        for name in (
            "max_position_pct",
            "max_loss_at_stop_pct",
            "max_invested_pct",
            "max_sector_pct",
            "max_top3_pct",
            "min_cash_pct",
        ):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 100
            ):
                raise ValueError(f"{name} must be between 0 and 100")
        corr = self.correlation_threshold
        if corr is not None and (
            isinstance(corr, bool)
            or not isinstance(corr, (int, float))
            or not math.isfinite(corr)
            or not -1 <= corr <= 1
        ):
            raise ValueError("correlation_threshold must be between -1 and 1")
        cluster_cap = self.max_correlated_positions
        if cluster_cap is not None and (
            isinstance(cluster_cap, bool)
            or not isinstance(cluster_cap, int)
            or cluster_cap < 1
        ):
            raise ValueError("max_correlated_positions must be an integer of at least 1")
        if (corr is None) != (cluster_cap is None):
            raise ValueError(
                "correlation_threshold and max_correlated_positions must be configured together"
            )


@dataclass(frozen=True)
class Position:
    ticker: str
    shares: int
    price: float
    operative_stop: Optional[float] = None
    sector: Optional[str] = None

    def __post_init__(self) -> None:
        if not _clean_ticker(self.ticker):
            raise ValueError("position ticker is required")
        if (
            isinstance(self.shares, bool)
            or not isinstance(self.shares, int)
            or self.shares <= 0
        ):
            raise ValueError("position shares must be a positive integer")
        if not _positive_finite(self.price):
            raise ValueError("position price must be positive and finite")
        if self.operative_stop is not None and not _nonnegative_finite(self.operative_stop):
            raise ValueError("operative_stop must be non-negative and finite")

    @property
    def market_value(self) -> float:
        return self.shares * self.price


@dataclass(frozen=True)
class BookSnapshot:
    total_equity: float
    cash: float
    positions: tuple[Position, ...] = ()

    def __post_init__(self) -> None:
        if not _positive_finite(self.total_equity):
            raise ValueError("total_equity must be positive and finite")
        if not _nonnegative_finite(self.cash):
            raise ValueError("cash must be non-negative and finite")
        seen: set[str] = set()
        for position in self.positions:
            ticker = _clean_ticker(position.ticker)
            if ticker in seen:
                raise ValueError(f"duplicate position ticker: {ticker}")
            seen.add(ticker)


@dataclass(frozen=True)
class EvidenceItem:
    """System-supplied classification evidence for one ticker."""

    ticker: str
    sector: Optional[str]
    status: EvidenceStatus = EvidenceStatus.CURRENT

    def __post_init__(self) -> None:
        if not _clean_ticker(self.ticker):
            raise ValueError("evidence ticker is required")
        if not isinstance(self.status, EvidenceStatus):
            raise ValueError("evidence status must be an EvidenceStatus")


@dataclass(frozen=True)
class CorrelationInput:
    """System-supplied pairwise correlation evidence."""

    ticker_a: str
    ticker_b: str
    coefficient: Optional[float]
    status: EvidenceStatus = EvidenceStatus.CURRENT

    def __post_init__(self) -> None:
        if not _clean_ticker(self.ticker_a) or not _clean_ticker(self.ticker_b):
            raise ValueError("correlation tickers are required")
        if not isinstance(self.status, EvidenceStatus):
            raise ValueError("correlation status must be an EvidenceStatus")
        if _clean_ticker(self.ticker_a) == _clean_ticker(self.ticker_b):
            raise ValueError("correlation pair must contain two different tickers")
        if self.coefficient is not None and (
            isinstance(self.coefficient, bool)
            or not isinstance(self.coefficient, (int, float))
            or not math.isfinite(self.coefficient)
            or not -1 <= self.coefficient <= 1
        ):
            raise ValueError("correlation coefficient must be between -1 and 1")


@dataclass(frozen=True)
class Proposal:
    """Raw proposed action. proposal_id is required and system-owned.

    ``prior_authorized_shares`` is an optional ceiling for execution-time
    rechecks.  It prevents a changed book from expanding an action beyond what
    was approved earlier.  Model confidence is intentionally not represented.
    """

    proposal_id: str
    ticker: str
    action: Action
    shares: int
    price: float
    stop_price: Optional[float] = None
    evidence: Optional[EvidenceItem] = None
    selected: bool = True
    prior_authorized_shares: Optional[int] = None


@dataclass(frozen=True)
class ConstraintDecision:
    proposal: Proposal
    outcome: ConstraintOutcome
    requested_shares: int
    authorized_shares: int
    authorized_stop_price: Optional[float]
    reason_codes: tuple[ReasonCode, ...] = ()

    @property
    def proposal_id(self) -> str:
        return self.proposal.proposal_id


@dataclass(frozen=True)
class ConstraintReport:
    decisions: tuple[ConstraintDecision, ...]
    final_book: BookSnapshot

    def decision_for(self, proposal_id: str) -> ConstraintDecision:
        matches = [d for d in self.decisions if d.proposal_id == proposal_id]
        if len(matches) != 1:
            raise KeyError(f"proposal_id is not unique in report: {proposal_id!r}")
        return matches[0]


@dataclass
class _WorkingPosition:
    ticker: str
    shares: int
    price: float
    operative_stop: Optional[float]
    sector: Optional[str]

    @classmethod
    def from_position(cls, position: Position) -> "_WorkingPosition":
        return cls(
            ticker=_clean_ticker(position.ticker),
            shares=position.shares,
            price=position.price,
            operative_stop=position.operative_stop,
            sector=_clean_sector(position.sector),
        )

    def freeze(self) -> Position:
        return Position(
            ticker=self.ticker,
            shares=self.shares,
            price=self.price,
            operative_stop=self.operative_stop,
            sector=self.sector,
        )


def evaluate(
    policy: ConstraintPolicy,
    book: BookSnapshot,
    proposals: Sequence[Proposal],
    *,
    correlations: Sequence[CorrelationInput] = (),
) -> ConstraintReport:
    """Evaluate proposals without I/O, global state, or input mutation."""

    proposal_tuple = tuple(proposals)
    positions = {
        _clean_ticker(position.ticker): _WorkingPosition.from_position(position)
        for position in book.positions
    }
    initial_position_count = len(positions)
    cash = float(book.cash)
    decisions_by_index: dict[int, ConstraintDecision] = {}
    id_counts: dict[str, int] = {}
    for proposal in proposal_tuple:
        proposal_id = str(proposal.proposal_id or "").strip()
        if proposal_id:
            id_counts[proposal_id] = id_counts.get(proposal_id, 0) + 1

    correlation_map = _correlation_map(correlations)

    # Sales are deliberately evaluated first, irrespective of display order.
    for index, proposal in enumerate(proposal_tuple):
        if _action_value(proposal.action) != Action.SELL.value:
            continue
        decision, cash = _evaluate_sell(
            proposal, positions, cash, id_counts=id_counts,
        )
        decisions_by_index[index] = decision

    # Buys consume sale proceeds in their original relative order.
    for index, proposal in enumerate(proposal_tuple):
        if index in decisions_by_index:
            continue
        if _action_value(proposal.action) != Action.BUY.value:
            decisions_by_index[index] = _reject(
                proposal, ReasonCode.INVALID_ACTION,
            )
            continue
        decision, cash = _evaluate_buy(
            policy,
            book.total_equity,
            proposal,
            positions,
            cash,
            id_counts=id_counts,
            correlation_map=correlation_map,
            initial_position_count=initial_position_count,
        )
        decisions_by_index[index] = decision

    final_positions = tuple(
        positions[ticker].freeze() for ticker in sorted(positions)
    )
    final_book = BookSnapshot(
        total_equity=book.total_equity,
        cash=max(0.0, cash),
        positions=final_positions,
    )
    return ConstraintReport(
        decisions=tuple(decisions_by_index[i] for i in range(len(proposal_tuple))),
        final_book=final_book,
    )


def _evaluate_sell(
    proposal: Proposal,
    positions: dict[str, _WorkingPosition],
    cash: float,
    *,
    id_counts: dict[str, int],
) -> tuple[ConstraintDecision, float]:
    invalid = _proposal_precheck(proposal, id_counts)
    if invalid is not None:
        return invalid, cash

    ticker = _clean_ticker(proposal.ticker)
    held = positions.get(ticker)
    if held is None:
        return _reject(proposal, ReasonCode.POSITION_NOT_HELD), cash

    requested = int(proposal.shares)
    ceiling, ceiling_applied = _authorization_ceiling(proposal, requested)
    if ceiling <= 0:
        return _reject(proposal, ReasonCode.PRIOR_AUTHORIZATION_CEILING), cash

    authorized = min(ceiling, held.shares)
    reasons: list[ReasonCode] = []
    if ceiling_applied:
        reasons.append(ReasonCode.PRIOR_AUTHORIZATION_CEILING)
    if authorized < ceiling:
        reasons.append(ReasonCode.SELL_CAPPED_TO_HOLDING)

    held.shares -= authorized
    cash += authorized * float(proposal.price)
    if held.shares == 0:
        del positions[ticker]

    outcome = (
        ConstraintOutcome.ACCEPT
        if authorized == requested
        else ConstraintOutcome.RESIZE
    )
    return ConstraintDecision(
        proposal=proposal,
        outcome=outcome,
        requested_shares=requested,
        authorized_shares=authorized,
        authorized_stop_price=None,
        reason_codes=tuple(_dedupe(reasons)),
    ), cash


def _evaluate_buy(
    policy: ConstraintPolicy,
    total_equity: float,
    proposal: Proposal,
    positions: dict[str, _WorkingPosition],
    cash: float,
    *,
    id_counts: dict[str, int],
    correlation_map: dict[tuple[str, str], CorrelationInput],
    initial_position_count: int,
) -> tuple[ConstraintDecision, float]:
    invalid = _proposal_precheck(proposal, id_counts)
    if invalid is not None:
        return invalid, cash

    ticker = _clean_ticker(proposal.ticker)
    price = float(proposal.price)
    requested = int(proposal.shares)
    ceiling, ceiling_applied = _authorization_ceiling(proposal, requested)
    if ceiling <= 0:
        return _reject(proposal, ReasonCode.PRIOR_AUTHORIZATION_CEILING), cash

    existing = positions.get(ticker)
    if (
        policy.require_count_reduction_for_new_names_when_over_max_positions
        and policy.max_positions is not None
        and initial_position_count > policy.max_positions
        and existing is None
        and len(positions) + 1 >= initial_position_count
    ):
        return _reject(proposal, ReasonCode.OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION), cash
    proposed_stop = proposal.stop_price
    if proposed_stop is not None and (
        not _nonnegative_finite(proposed_stop) or proposed_stop >= price
    ):
        return _reject(proposal, ReasonCode.INVALID_STOP), cash

    evidence_reasons: list[ReasonCode] = []
    sector = _sector_for_buy(proposal, existing)
    if policy.max_sector_pct is not None:
        sector_reasons: list[ReasonCode] = []
        sector_problem = _sector_evidence_problem(proposal, sector)
        if sector_problem is not None:
            sector_reasons.append(sector_problem)
        if _has_unclassified_existing_position(positions, ticker, sector):
            sector_reasons.append(ReasonCode.SECTOR_EVIDENCE_MISSING)
        sector_reasons = _dedupe(sector_reasons)
        if sector_reasons and policy.enforcement_mode is EnforcementMode.ENFORCE:
            return _reject(proposal, *sector_reasons), cash
        evidence_reasons.extend(sector_reasons)

    correlation_reasons = _correlation_reasons(
        policy,
        ticker,
        positions,
        correlation_map,
    )
    blocking_correlation = [
        reason for reason in correlation_reasons
        if reason is ReasonCode.MAX_CORRELATED_POSITIONS
        or policy.enforcement_mode is EnforcementMode.ENFORCE
    ]
    if blocking_correlation:
        return _reject(proposal, *correlation_reasons), cash
    evidence_reasons.extend(correlation_reasons)

    authorized_stop = proposed_stop
    stop_reasons: list[ReasonCode] = []
    if existing is not None and existing.operative_stop is not None:
        if existing.operative_stop >= price:
            return _reject(proposal, ReasonCode.OPERATIVE_STOP_BREACHED), cash
        if authorized_stop is None or authorized_stop < existing.operative_stop:
            authorized_stop = existing.operative_stop
            stop_reasons.append(ReasonCode.STOP_NOT_LOOSENED)

    if policy.max_loss_at_stop_pct is not None and authorized_stop is None:
        return _reject(proposal, ReasonCode.INVALID_STOP), cash

    full_failures = _buy_limit_failures(
        policy,
        total_equity,
        positions,
        cash,
        ticker=ticker,
        shares=ceiling,
        price=price,
        stop=authorized_stop,
        sector=sector,
    )
    if not full_failures:
        authorized = ceiling
    else:
        authorized = _largest_authorized_buy(
            policy,
            total_equity,
            positions,
            cash,
            ticker=ticker,
            requested=ceiling,
            price=price,
            stop=authorized_stop,
            sector=sector,
        )

    reasons: list[ReasonCode] = []
    if ceiling_applied:
        reasons.append(ReasonCode.PRIOR_AUTHORIZATION_CEILING)
    reasons.extend(full_failures)
    reasons.extend(evidence_reasons)
    reasons.extend(stop_reasons)
    reasons = _dedupe(reasons)

    if authorized <= 0:
        if not reasons:
            reasons.append(ReasonCode.INSUFFICIENT_CASH)
        return _reject(proposal, *reasons), cash

    notional = authorized * price
    cash -= notional
    if existing is None:
        positions[ticker] = _WorkingPosition(
            ticker=ticker,
            shares=authorized,
            price=price,
            operative_stop=authorized_stop,
            sector=sector,
        )
    else:
        old_value = existing.shares * existing.price
        new_shares = existing.shares + authorized
        existing.price = (old_value + notional) / new_shares
        existing.shares = new_shares
        existing.operative_stop = authorized_stop
        if sector is not None:
            existing.sector = sector

    outcome = (
        ConstraintOutcome.ACCEPT
        if authorized == requested
        else ConstraintOutcome.RESIZE
    )
    return ConstraintDecision(
        proposal=proposal,
        outcome=outcome,
        requested_shares=requested,
        authorized_shares=authorized,
        authorized_stop_price=authorized_stop,
        reason_codes=tuple(reasons),
    ), cash


def _proposal_precheck(
    proposal: Proposal,
    id_counts: dict[str, int],
) -> Optional[ConstraintDecision]:
    proposal_id = str(proposal.proposal_id or "").strip()
    if not proposal_id:
        return _reject(proposal, ReasonCode.MISSING_PROPOSAL_ID)
    if id_counts.get(proposal_id, 0) != 1:
        return _reject(proposal, ReasonCode.DUPLICATE_PROPOSAL_ID)
    if not proposal.selected:
        return _reject(proposal, ReasonCode.DESELECTED)
    if not _clean_ticker(proposal.ticker):
        return _reject(proposal, ReasonCode.INVALID_TICKER)
    if isinstance(proposal.shares, bool) or not isinstance(proposal.shares, int) or proposal.shares <= 0:
        return _reject(proposal, ReasonCode.INVALID_SHARES)
    if not _positive_finite(proposal.price):
        return _reject(proposal, ReasonCode.INVALID_PRICE)
    if proposal.prior_authorized_shares is not None and (
        isinstance(proposal.prior_authorized_shares, bool)
        or not isinstance(proposal.prior_authorized_shares, int)
        or proposal.prior_authorized_shares < 0
    ):
        return _reject(proposal, ReasonCode.PRIOR_AUTHORIZATION_CEILING)
    return None


def _buy_limit_failures(
    policy: ConstraintPolicy,
    total_equity: float,
    positions: dict[str, _WorkingPosition],
    cash: float,
    *,
    ticker: str,
    shares: int,
    price: float,
    stop: Optional[float],
    sector: Optional[str],
) -> list[ReasonCode]:
    if shares <= 0:
        return []

    failures: list[ReasonCode] = []
    notional = shares * price
    if notional > cash + _EPSILON:
        failures.append(ReasonCode.INSUFFICIENT_CASH)

    simulated = _copy_positions(positions)
    existing = simulated.get(ticker)
    if existing is None:
        simulated[ticker] = _WorkingPosition(ticker, shares, price, stop, sector)
    else:
        old_value = existing.shares * existing.price
        new_shares = existing.shares + shares
        existing.price = (old_value + notional) / new_shares
        existing.shares = new_shares
        existing.operative_stop = stop
        if sector is not None:
            existing.sector = sector

    cash_pct_before = cash / total_equity * 100
    cash_pct_after = (cash - notional) / total_equity * 100
    invested_before = _invested_value(positions) / total_equity * 100
    invested_after = _invested_value(simulated) / total_equity * 100

    if policy.max_positions is not None:
        allowed_count = max(policy.max_positions, len(positions))
        if len(simulated) > allowed_count:
            failures.append(ReasonCode.MAX_POSITIONS)

    if policy.max_position_pct is not None:
        before = _position_pct(positions.get(ticker), total_equity)
        after = _position_pct(simulated.get(ticker), total_equity)
        allowed = max(policy.max_position_pct, before)
        if after > allowed + _EPSILON:
            failures.append(ReasonCode.MAX_POSITION_PCT)

    if policy.max_loss_at_stop_pct is not None and stop is not None:
        before = _loss_at_stop_pct(positions.get(ticker), total_equity)
        after = _loss_at_stop_pct(simulated.get(ticker), total_equity)
        allowed = max(policy.max_loss_at_stop_pct, before)
        if after > allowed + _EPSILON:
            failures.append(ReasonCode.MAX_LOSS_AT_STOP_PCT)

    if policy.max_invested_pct is not None:
        allowed = max(policy.max_invested_pct, invested_before)
        if invested_after > allowed + _EPSILON:
            failures.append(ReasonCode.MAX_INVESTED_PCT)

    if policy.min_cash_pct is not None:
        minimum = min(policy.min_cash_pct, cash_pct_before)
        if cash_pct_after < minimum - _EPSILON:
            failures.append(ReasonCode.MIN_CASH_PCT)

    if policy.max_sector_pct is not None and sector is not None:
        before = _sector_pct(positions, sector, total_equity)
        after = _sector_pct(simulated, sector, total_equity)
        allowed = max(policy.max_sector_pct, before)
        if after > allowed + _EPSILON:
            failures.append(ReasonCode.MAX_SECTOR_PCT)

    if policy.max_top3_pct is not None:
        before = _top3_pct(positions, total_equity)
        after = _top3_pct(simulated, total_equity)
        allowed = max(policy.max_top3_pct, before)
        if after > allowed + _EPSILON:
            failures.append(ReasonCode.MAX_TOP3_PCT)

    return _dedupe(failures)


def _largest_authorized_buy(
    policy: ConstraintPolicy,
    total_equity: float,
    positions: dict[str, _WorkingPosition],
    cash: float,
    *,
    ticker: str,
    requested: int,
    price: float,
    stop: Optional[float],
    sector: Optional[str],
) -> int:
    low, high = 0, requested
    while low < high:
        middle = (low + high + 1) // 2
        failures = _buy_limit_failures(
            policy,
            total_equity,
            positions,
            cash,
            ticker=ticker,
            shares=middle,
            price=price,
            stop=stop,
            sector=sector,
        )
        if failures:
            high = middle - 1
        else:
            low = middle
    return low


def _correlation_reasons(
    policy: ConstraintPolicy,
    ticker: str,
    positions: dict[str, _WorkingPosition],
    correlation_map: dict[tuple[str, str], CorrelationInput],
) -> list[ReasonCode]:
    threshold = policy.correlation_threshold
    cluster_cap = policy.max_correlated_positions
    if threshold is None or cluster_cap is None:
        return []

    # Pressing an already-held ticker does not add a graph node, so it cannot
    # worsen a cluster-count violation. Existing violations are grandfathered.
    if ticker in positions:
        return []

    reasons: list[ReasonCode] = []
    all_nodes = set(positions)
    all_nodes.add(ticker)
    connected = {ticker}
    frontier = [ticker]

    # Lazily discover the candidate's transitive high-correlation component.
    # Pairs wholly outside that component are irrelevant; every pair from a
    # reachable node to an unreached node is required to prove cluster size.
    while frontier:
        node = frontier.pop(0)
        for other in sorted(all_nodes.difference(connected)):
            item = correlation_map.get(_pair_key(node, other))
            if item is None:
                reasons.append(ReasonCode.CORRELATION_EVIDENCE_MISSING)
                continue
            if item.status is EvidenceStatus.STALE:
                reasons.append(ReasonCode.CORRELATION_EVIDENCE_STALE)
                continue
            if item.status is EvidenceStatus.UNKNOWN or item.coefficient is None:
                reasons.append(ReasonCode.CORRELATION_EVIDENCE_UNKNOWN)
                continue
            if item.coefficient > threshold + _EPSILON:
                connected.add(other)
                frontier.append(other)

    if len(connected) > cluster_cap:
        reasons.append(ReasonCode.MAX_CORRELATED_POSITIONS)
    return _dedupe(reasons)


def _correlation_map(
    correlations: Sequence[CorrelationInput],
) -> dict[tuple[str, str], CorrelationInput]:
    grouped: dict[tuple[str, str], list[CorrelationInput]] = {}
    for item in correlations:
        grouped.setdefault(_pair_key(item.ticker_a, item.ticker_b), []).append(item)

    result: dict[tuple[str, str], CorrelationInput] = {}
    for key, items in grouped.items():
        signatures = {(item.status, item.coefficient) for item in items}
        if len(signatures) == 1:
            result[key] = items[0]
        else:
            # Conflicting evidence is unknown rather than order-dependent.
            result[key] = CorrelationInput(
                ticker_a=key[0],
                ticker_b=key[1],
                coefficient=None,
                status=EvidenceStatus.UNKNOWN,
            )
    return result


def _sector_for_buy(
    proposal: Proposal,
    existing: Optional[_WorkingPosition],
) -> Optional[str]:
    evidence = proposal.evidence
    if evidence is not None:
        evidence_ticker = _clean_ticker(evidence.ticker)
        if (
            evidence.status is EvidenceStatus.CURRENT
            and evidence_ticker == _clean_ticker(proposal.ticker)
        ):
            # Explicit current evidence is authoritative even when its value is
            # missing; never silently replace it with an older book label.
            return _clean_sector(evidence.sector)
    return existing.sector if existing is not None else None


def _has_unclassified_existing_position(
    positions: dict[str, _WorkingPosition],
    proposed_ticker: str,
    proposed_sector: Optional[str],
) -> bool:
    for ticker, position in positions.items():
        # Current evidence on a press can classify that existing holding.
        if ticker == proposed_ticker and proposed_sector is not None:
            continue
        if _clean_sector(position.sector) is None:
            return True
    return False


def _sector_evidence_problem(
    proposal: Proposal,
    sector: Optional[str],
) -> Optional[ReasonCode]:
    evidence = proposal.evidence
    if evidence is None:
        return None if sector is not None else ReasonCode.SECTOR_EVIDENCE_MISSING
    if _clean_ticker(evidence.ticker) != _clean_ticker(proposal.ticker):
        return ReasonCode.SECTOR_EVIDENCE_UNKNOWN
    if evidence.status is EvidenceStatus.STALE:
        return ReasonCode.SECTOR_EVIDENCE_STALE
    if evidence.status is EvidenceStatus.UNKNOWN or sector is None:
        return ReasonCode.SECTOR_EVIDENCE_UNKNOWN
    return None


def _authorization_ceiling(proposal: Proposal, requested: int) -> tuple[int, bool]:
    prior = proposal.prior_authorized_shares
    if prior is None or prior >= requested:
        return requested, False
    return prior, True


def _reject(proposal: Proposal, *reasons: ReasonCode) -> ConstraintDecision:
    requested = proposal.shares if isinstance(proposal.shares, int) else 0
    return ConstraintDecision(
        proposal=proposal,
        outcome=ConstraintOutcome.REJECT,
        requested_shares=requested,
        authorized_shares=0,
        authorized_stop_price=None,
        reason_codes=tuple(_dedupe(reasons)),
    )


def _copy_positions(
    positions: dict[str, _WorkingPosition],
) -> dict[str, _WorkingPosition]:
    return {
        ticker: _WorkingPosition(
            position.ticker,
            position.shares,
            position.price,
            position.operative_stop,
            position.sector,
        )
        for ticker, position in positions.items()
    }


def _invested_value(positions: dict[str, _WorkingPosition]) -> float:
    return sum(position.shares * position.price for position in positions.values())


def _position_pct(position: Optional[_WorkingPosition], equity: float) -> float:
    if position is None:
        return 0.0
    return position.shares * position.price / equity * 100


def _loss_at_stop_pct(position: Optional[_WorkingPosition], equity: float) -> float:
    if position is None or position.operative_stop is None:
        return 0.0
    loss = max(0.0, position.price - position.operative_stop) * position.shares
    return loss / equity * 100


def _sector_pct(
    positions: dict[str, _WorkingPosition],
    sector: str,
    equity: float,
) -> float:
    total = sum(
        position.shares * position.price
        for position in positions.values()
        if _sector_key(position.sector) == _sector_key(sector)
    )
    return total / equity * 100


def _top3_pct(positions: dict[str, _WorkingPosition], equity: float) -> float:
    values = sorted(
        (position.shares * position.price for position in positions.values()),
        reverse=True,
    )
    return sum(values[:3]) / equity * 100


def _pair_key(ticker_a: str, ticker_b: str) -> tuple[str, str]:
    return tuple(sorted((_clean_ticker(ticker_a), _clean_ticker(ticker_b))))  # type: ignore[return-value]


def _action_value(action: object) -> str:
    if isinstance(action, Action):
        return action.value
    return str(action).strip().upper()


def _clean_ticker(value: object) -> str:
    return str(value or "").strip().upper()


def _clean_sector(value: object) -> Optional[str]:
    text = str(value or "").strip()
    return None if text.lower() in _UNKNOWN_TEXT else text


def _sector_key(value: object) -> Optional[str]:
    sector = _clean_sector(value)
    return sector.casefold() if sector is not None else None


def _positive_finite(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) > 0
    )


def _nonnegative_finite(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0
    )


def _dedupe(values: Iterable[ReasonCode]) -> list[ReasonCode]:
    result: list[ReasonCode] = []
    seen: set[ReasonCode] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
