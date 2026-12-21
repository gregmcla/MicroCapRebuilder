#!/usr/bin/env python3
"""Pure counterfactual grading on an adjusted, regular-session basis.

The grader intentionally does not fetch prices.  Callers provide daily bars
from the local store (or another identified source), and the grader chooses the
first *observed regular session after* the decision date.  That means a Friday
decision enters at Monday's adjusted open, and a holiday is naturally skipped.

Every expected member produces an outcome, including missing/immature ones.
Aggregate return or alpha claims are withheld until at least 95% of the
expected members are graded.  This prevents a sparse, convenient subset from
being reported as the board's performance.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence


MIN_CLAIM_COVERAGE = 0.95


class OutcomeStatus(str, Enum):
    GRADED = "GRADED"
    MISSING_ASSET_BARS = "MISSING_ASSET_BARS"
    MISSING_ASSET_SESSION = "MISSING_ASSET_SESSION"
    NO_NEXT_REGULAR_SESSION = "NO_NEXT_REGULAR_SESSION"
    HORIZON_NOT_MATURE = "HORIZON_NOT_MATURE"
    INVALID_ADJUSTED_OPEN = "INVALID_ADJUSTED_OPEN"
    INVALID_ADJUSTED_CLOSE = "INVALID_ADJUSTED_CLOSE"
    MISSING_BENCHMARK_BARS = "MISSING_BENCHMARK_BARS"
    MISSING_BENCHMARK_SESSION = "MISSING_BENCHMARK_SESSION"


@dataclass(frozen=True, order=True)
class AdjustedBar:
    session_date: str
    adjusted_open: float
    adjusted_close: float
    source: str = "unknown"


@dataclass(frozen=True)
class CounterfactualCase:
    case_id: str
    portfolio_id: str
    trace_id: str
    cohort: str
    member_id: str
    symbol: str
    decision_session_date: str
    horizon_sessions: int
    weight: float = 1.0
    proposal_id: str | None = None
    asset_kind: str = "equity"  # equity | cash | benchmark
    benchmark_symbol: str = "SPY"
    action_type: str = "BUY"  # BUY is long; SELL/TRIM grade avoided long exposure


@dataclass(frozen=True)
class CounterfactualOutcome:
    outcome_id: str
    case_id: str
    portfolio_id: str
    trace_id: str
    proposal_id: str | None
    cohort: str
    member_id: str
    symbol: str
    benchmark_symbol: str
    decision_session_date: str
    entry_session_date: str | None
    exit_session_date: str | None
    horizon_sessions: int
    weight: float
    action_type: str
    direction: int
    status: str
    return_pct: float | None
    benchmark_return_pct: float | None
    alpha_pct: float | None
    missing_reason: str | None
    price_basis: str = "next_regular_session_adjusted_open_to_adjusted_close"


@dataclass(frozen=True)
class AggregateClaim:
    trace_id: str
    cohort: str
    horizon_sessions: int
    expected_count: int
    graded_count: int
    missing_count: int
    coverage: float
    expected_weight: float
    graded_weight: float
    weighted_coverage: float
    minimum_coverage: float
    minimum_weighted_coverage: float
    claim_eligible: bool
    mean_return_pct: float | None
    mean_benchmark_return_pct: float | None
    mean_alpha_pct: float | None
    withheld_reason: str | None
    outcome_ids: tuple[str, ...]
    missing_outcome_ids: tuple[str, ...]


def _as_date(value: str | date | datetime) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _finite_positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value)) and float(value) > 0


def adjusted_bar_from_raw(
    *,
    session_date: str | date,
    raw_open: float,
    raw_close: float,
    adjusted_close: float,
    source: str = "market_store",
) -> AdjustedBar:
    """Convert the store's raw OHLC + adjusted close to one consistent basis."""

    if not _finite_positive(raw_close) or not _finite_positive(adjusted_close):
        return AdjustedBar(str(session_date)[:10], float("nan"), float("nan"), source)
    factor = float(adjusted_close) / float(raw_close)
    adjusted_open = float(raw_open) * factor if _finite_positive(raw_open) else float("nan")
    return AdjustedBar(
        session_date=str(session_date)[:10],
        adjusted_open=adjusted_open,
        adjusted_close=float(adjusted_close),
        source=source,
    )


def normalize_bars(bars: Iterable[AdjustedBar]) -> tuple[AdjustedBar, ...]:
    """Sort and de-duplicate bars by session; last source row wins."""

    by_date: dict[str, AdjustedBar] = {}
    for bar in bars:
        key = str(bar.session_date)[:10]
        _as_date(key)  # fail early on malformed session labels
        by_date[key] = AdjustedBar(
            session_date=key,
            adjusted_open=float(bar.adjusted_open),
            adjusted_close=float(bar.adjusted_close),
            source=str(bar.source),
        )
    return tuple(by_date[key] for key in sorted(by_date, key=_as_date))


def case_direction(case: CounterfactualCase) -> int:
    """Return the decision-value direction for a supported action."""

    action = str(case.action_type or "").strip().upper()
    if action == "BUY":
        return 1
    if action in {"SELL", "TRIM"}:
        return -1
    raise ValueError(f"unsupported counterfactual action_type: {case.action_type!r}")


def outcome_identity(case: CounterfactualCase) -> str:
    """Stable logical identity shared by missing and later-mature revisions."""

    payload = asdict(case)
    payload["action_type"] = str(case.action_type).upper()
    payload = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _outcome_id(case: CounterfactualCase) -> str:
    """Backward-compatible private alias for the stable logical identity."""

    return outcome_identity(case)


def outcome_revision_id(outcome: CounterfactualOutcome) -> str:
    """Stable event identity for one observed state of a logical outcome."""

    material = asdict(outcome)
    material.pop("outcome_id", None)
    payload = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(
        f"{outcome.outcome_id}\x1f{payload}".encode("utf-8")
    ).hexdigest()


def outcome_supersession_payload(
    outcome: CounterfactualOutcome,
    prior_outcomes: Sequence[CounterfactualOutcome] = (),
) -> dict[str, Any]:
    """Describe an append-only missing→mature revision without rewriting history.

    Repeated observations of the same state reuse a revision ID.  A GRADED
    result is terminal: a later missing state or a conflicting graded value is
    rejected instead of silently superseding established evidence.
    """

    return outcome_supersession_from_revisions(
        outcome,
        [
            (outcome_revision_id(prior), prior.status)
            for prior in prior_outcomes
            if prior.outcome_id == outcome.outcome_id
        ],
    )


def outcome_supersession_from_revisions(
    outcome: CounterfactualOutcome,
    prior_revisions: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """`outcome_supersession_payload` over ``(revision_id, status)`` pairs.

    The pairs are the earlier observed states of this one logical outcome, in
    ledger order. A caller holding hundreds of thousands of prior outcomes keeps
    these two strings instead of the whole outcome record.
    """

    revisions = [revision_id for revision_id, _ in prior_revisions]
    current_revision = outcome_revision_id(outcome)
    if current_revision in revisions:
        previous_index = revisions.index(current_revision)
        return {
            "logical_outcome_id": outcome.outcome_id,
            "revision_id": current_revision,
            "supersedes_revision_id": (
                revisions[previous_index - 1] if previous_index > 0 else None
            ),
            "terminal": outcome.status == OutcomeStatus.GRADED.value,
            "idempotent": True,
        }
    if any(status == OutcomeStatus.GRADED.value for _, status in prior_revisions):
        raise ValueError("a graded counterfactual outcome is terminal and cannot be replaced")
    return {
        "logical_outcome_id": outcome.outcome_id,
        "revision_id": current_revision,
        "supersedes_revision_id": revisions[-1] if revisions else None,
        "terminal": outcome.status == OutcomeStatus.GRADED.value,
        "idempotent": False,
    }


def _missing(
    case: CounterfactualCase,
    status: OutcomeStatus,
    reason: str,
    *,
    entry_date: str | None = None,
    exit_date: str | None = None,
) -> CounterfactualOutcome:
    direction = case_direction(case)
    return CounterfactualOutcome(
        outcome_id=_outcome_id(case),
        case_id=case.case_id,
        portfolio_id=case.portfolio_id,
        trace_id=case.trace_id,
        proposal_id=case.proposal_id,
        cohort=case.cohort,
        member_id=case.member_id,
        symbol=case.symbol,
        benchmark_symbol=case.benchmark_symbol,
        decision_session_date=case.decision_session_date,
        entry_session_date=entry_date,
        exit_session_date=exit_date,
        horizon_sessions=case.horizon_sessions,
        weight=case.weight,
        action_type=str(case.action_type).upper(),
        direction=direction,
        status=status.value,
        return_pct=None,
        benchmark_return_pct=None,
        alpha_pct=None,
        missing_reason=reason,
    )


def _benchmark_return(
    benchmark_bars: Sequence[AdjustedBar], entry_date: str, exit_date: str
) -> tuple[float | None, OutcomeStatus | None]:
    if not benchmark_bars:
        return None, OutcomeStatus.MISSING_BENCHMARK_BARS
    by_date = {bar.session_date: bar for bar in normalize_bars(benchmark_bars)}
    entry = by_date.get(entry_date)
    exit_ = by_date.get(exit_date)
    if entry is None or exit_ is None:
        return None, OutcomeStatus.MISSING_BENCHMARK_SESSION
    if not _finite_positive(entry.adjusted_open) or not _finite_positive(exit_.adjusted_close):
        return None, OutcomeStatus.MISSING_BENCHMARK_SESSION
    return (
        (float(exit_.adjusted_close) / float(entry.adjusted_open) - 1.0) * 100.0,
        None,
    )


def grade_case(
    case: CounterfactualCase,
    asset_bars: Sequence[AdjustedBar],
    benchmark_bars: Sequence[AdjustedBar],
) -> CounterfactualOutcome:
    """Grade one expected member; missing facts become explicit outcomes."""

    if not case.case_id or not case.trace_id or not case.member_id or not case.symbol:
        raise ValueError("case identifiers and symbol must be non-empty")
    if case.horizon_sessions < 1:
        raise ValueError("horizon_sessions must be >= 1")
    if not math.isfinite(float(case.weight)) or case.weight < 0:
        raise ValueError("weight must be finite and non-negative")
    direction = case_direction(case)
    decision_date = _as_date(case.decision_session_date)

    bars = normalize_bars(asset_bars)
    benchmark = normalize_bars(benchmark_bars)
    if not benchmark:
        return _missing(
            case,
            OutcomeStatus.MISSING_BENCHMARK_BARS,
            f"no adjusted bars for benchmark {case.benchmark_symbol}",
        )
    if case.asset_kind != "cash" and not bars:
        return _missing(
            case, OutcomeStatus.MISSING_ASSET_BARS, f"no adjusted bars for {case.symbol}"
        )

    # The benchmark is the regular-session calendar.  Never count a thin
    # stock's missing bar as if the market skipped that day; that would slide
    # its horizon forward and selectively hide missing outcomes.
    entry_index = next(
        (
            index
            for index, bar in enumerate(benchmark)
            if _as_date(bar.session_date) > decision_date
        ),
        None,
    )
    if entry_index is None:
        return _missing(
            case,
            OutcomeStatus.NO_NEXT_REGULAR_SESSION,
            "no observed regular-session bar after the decision date",
        )
    exit_index = entry_index + case.horizon_sessions - 1
    calendar_entry = benchmark[entry_index]
    if exit_index >= len(benchmark):
        return _missing(
            case,
            OutcomeStatus.HORIZON_NOT_MATURE,
            f"needs {case.horizon_sessions} sessions from {calendar_entry.session_date}",
            entry_date=calendar_entry.session_date,
        )
    calendar_exit = benchmark[exit_index]

    if case.asset_kind == "cash":
        asset_return = 0.0
    else:
        asset_by_date = {bar.session_date: bar for bar in bars}
        entry = asset_by_date.get(calendar_entry.session_date)
        exit_ = asset_by_date.get(calendar_exit.session_date)
        if entry is None or exit_ is None:
            return _missing(
                case,
                OutcomeStatus.MISSING_ASSET_SESSION,
                f"asset lacks adjusted bars for regular sessions "
                f"{calendar_entry.session_date}..{calendar_exit.session_date}",
                entry_date=calendar_entry.session_date,
                exit_date=calendar_exit.session_date,
            )
        if not _finite_positive(entry.adjusted_open):
            return _missing(
                case,
                OutcomeStatus.INVALID_ADJUSTED_OPEN,
                "next regular-session adjusted open is missing or non-positive",
                entry_date=entry.session_date,
                exit_date=calendar_exit.session_date,
            )
        if not _finite_positive(exit_.adjusted_close):
            return _missing(
                case,
                OutcomeStatus.INVALID_ADJUSTED_CLOSE,
                "horizon adjusted close is missing or non-positive",
                entry_date=calendar_entry.session_date,
                exit_date=calendar_exit.session_date,
            )
        asset_return = (
            float(exit_.adjusted_close) / float(entry.adjusted_open) - 1.0
        ) * 100.0

    benchmark_return, benchmark_error = _benchmark_return(
        benchmark, calendar_entry.session_date, calendar_exit.session_date
    )
    if benchmark_error is not None:
        return _missing(
            case,
            benchmark_error,
            f"benchmark lacks adjusted entry/exit bars for "
            f"{calendar_entry.session_date}..{calendar_exit.session_date}",
            entry_date=calendar_entry.session_date,
            exit_date=calendar_exit.session_date,
        )

    assert benchmark_return is not None
    decision_return = direction * asset_return
    decision_benchmark_return = direction * benchmark_return
    return CounterfactualOutcome(
        outcome_id=_outcome_id(case),
        case_id=case.case_id,
        portfolio_id=case.portfolio_id,
        trace_id=case.trace_id,
        proposal_id=case.proposal_id,
        cohort=case.cohort,
        member_id=case.member_id,
        symbol=case.symbol,
        benchmark_symbol=case.benchmark_symbol,
        decision_session_date=case.decision_session_date,
        entry_session_date=calendar_entry.session_date,
        exit_session_date=calendar_exit.session_date,
        horizon_sessions=case.horizon_sessions,
        weight=case.weight,
        action_type=str(case.action_type).upper(),
        direction=direction,
        status=OutcomeStatus.GRADED.value,
        return_pct=round(decision_return, 10),
        benchmark_return_pct=round(decision_benchmark_return, 10),
        alpha_pct=round(decision_return - decision_benchmark_return, 10),
        missing_reason=None,
    )


def grade_cases(
    cases: Sequence[CounterfactualCase],
    bars_by_symbol: Mapping[str, Sequence[AdjustedBar]],
    benchmark_bars_by_symbol: Mapping[str, Sequence[AdjustedBar]],
) -> tuple[CounterfactualOutcome, ...]:
    seen: set[tuple[str, int]] = set()
    outcomes: list[CounterfactualOutcome] = []
    for case in cases:
        identity = (case.case_id, case.horizon_sessions)
        if identity in seen:
            raise ValueError(f"duplicate case/horizon: {identity}")
        seen.add(identity)
        outcomes.append(
            grade_case(
                case,
                bars_by_symbol.get(case.symbol, ()),
                benchmark_bars_by_symbol.get(case.benchmark_symbol, ()),
            )
        )
    return tuple(outcomes)


def aggregate_outcomes(
    outcomes: Sequence[CounterfactualOutcome],
    *,
    minimum_coverage: float = MIN_CLAIM_COVERAGE,
    minimum_weighted_coverage: float | None = None,
) -> AggregateClaim:
    """Return a cohort claim only when the expected-member coverage clears the floor."""

    if not 0 < minimum_coverage <= 1:
        raise ValueError("minimum_coverage must be in (0, 1]")
    weighted_floor = (
        minimum_coverage
        if minimum_weighted_coverage is None
        else float(minimum_weighted_coverage)
    )
    if not 0 < weighted_floor <= 1:
        raise ValueError("minimum_weighted_coverage must be in (0, 1]")
    if not outcomes:
        raise ValueError("cannot aggregate an empty outcome set")
    identity = {
        (outcome.trace_id, outcome.cohort, outcome.horizon_sessions)
        for outcome in outcomes
    }
    if len(identity) != 1:
        raise ValueError("aggregate inputs must share trace, cohort, and horizon")
    ids = [outcome.outcome_id for outcome in outcomes]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate outcomes cannot be aggregated")
    if any(
        not math.isfinite(float(outcome.weight)) or float(outcome.weight) < 0
        for outcome in outcomes
    ):
        raise ValueError("aggregate outcome weights must be finite and non-negative")

    graded = [outcome for outcome in outcomes if outcome.status == OutcomeStatus.GRADED.value]
    expected_count = len(outcomes)
    graded_count = len(graded)
    coverage = graded_count / expected_count
    expected_weight = sum(float(outcome.weight) for outcome in outcomes)
    graded_weight = sum(float(outcome.weight) for outcome in graded)
    if expected_weight > 0:
        weighted_coverage = graded_weight / expected_weight
    else:
        weighted_coverage = coverage
    trace_id, cohort, horizon = next(iter(identity))
    missing_ids = tuple(
        outcome.outcome_id
        for outcome in outcomes
        if outcome.status != OutcomeStatus.GRADED.value
    )

    below_count = coverage + 1e-12 < minimum_coverage
    below_weight = weighted_coverage + 1e-12 < weighted_floor
    if below_count or below_weight:
        shortages = []
        if below_count:
            shortages.append(
                f"count coverage {coverage:.1%} is below {minimum_coverage:.1%}"
            )
        if below_weight:
            shortages.append(
                f"weighted coverage {weighted_coverage:.1%} is below {weighted_floor:.1%}"
            )
        return AggregateClaim(
            trace_id=trace_id,
            cohort=cohort,
            horizon_sessions=horizon,
            expected_count=expected_count,
            graded_count=graded_count,
            missing_count=expected_count - graded_count,
            coverage=round(coverage, 10),
            expected_weight=round(expected_weight, 10),
            graded_weight=round(graded_weight, 10),
            weighted_coverage=round(weighted_coverage, 10),
            minimum_coverage=minimum_coverage,
            minimum_weighted_coverage=weighted_floor,
            claim_eligible=False,
            mean_return_pct=None,
            mean_benchmark_return_pct=None,
            mean_alpha_pct=None,
            withheld_reason="; ".join(shortages),
            outcome_ids=tuple(ids),
            missing_outcome_ids=missing_ids,
        )

    total_weight = graded_weight
    if total_weight <= 0:
        weights = [1.0 / len(graded)] * len(graded)
    else:
        weights = [float(outcome.weight) / total_weight for outcome in graded]

    def weighted(field: str) -> float:
        return sum(weight * float(getattr(outcome, field)) for weight, outcome in zip(weights, graded))

    return AggregateClaim(
        trace_id=trace_id,
        cohort=cohort,
        horizon_sessions=horizon,
        expected_count=expected_count,
        graded_count=graded_count,
        missing_count=expected_count - graded_count,
        coverage=round(coverage, 10),
        expected_weight=round(expected_weight, 10),
        graded_weight=round(graded_weight, 10),
        weighted_coverage=round(weighted_coverage, 10),
        minimum_coverage=minimum_coverage,
        minimum_weighted_coverage=weighted_floor,
        claim_eligible=True,
        mean_return_pct=round(weighted("return_pct"), 10),
        mean_benchmark_return_pct=round(weighted("benchmark_return_pct"), 10),
        mean_alpha_pct=round(weighted("alpha_pct"), 10),
        withheld_reason=None,
        outcome_ids=tuple(ids),
        missing_outcome_ids=missing_ids,
    )


def cases_from_cohort_payload(
    *,
    portfolio_id: str,
    trace_id: str,
    cohort: str,
    decision_session_date: str,
    members: Sequence[Mapping[str, Any]],
    horizon_sessions: int,
    benchmark_symbol: str = "SPY",
) -> tuple[CounterfactualCase, ...]:
    """Translate a ledger cohort snapshot into explicit expected cases."""

    cases: list[CounterfactualCase] = []
    for member in members:
        member_id = str(member["member_id"])
        symbol = str(member["symbol"]).upper()
        cases.append(
            CounterfactualCase(
                case_id=f"{trace_id}:{cohort}:{member_id}:{horizon_sessions}",
                portfolio_id=portfolio_id,
                trace_id=trace_id,
                proposal_id=(str(member["proposal_id"]) if member.get("proposal_id") else None),
                cohort=cohort,
                member_id=member_id,
                symbol=symbol,
                decision_session_date=decision_session_date,
                horizon_sessions=horizon_sessions,
                weight=float(member.get("weight", 1.0)),
                asset_kind=(
                    "cash" if symbol == "CASH" else
                    "benchmark" if symbol == benchmark_symbol.upper() else
                    str(member.get("asset_kind") or "equity")
                ),
                benchmark_symbol=benchmark_symbol.upper(),
                action_type=str(member.get("action_type") or "BUY").upper(),
            )
        )
    return tuple(cases)


__all__ = [
    "AdjustedBar",
    "AggregateClaim",
    "CounterfactualCase",
    "CounterfactualOutcome",
    "MIN_CLAIM_COVERAGE",
    "OutcomeStatus",
    "adjusted_bar_from_raw",
    "aggregate_outcomes",
    "cases_from_cohort_payload",
    "case_direction",
    "grade_case",
    "grade_cases",
    "normalize_bars",
    "outcome_identity",
    "outcome_revision_id",
    "outcome_supersession_from_revisions",
    "outcome_supersession_payload",
]
