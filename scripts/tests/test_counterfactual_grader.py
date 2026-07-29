from dataclasses import replace

import pytest

from counterfactual_grader import (
    AdjustedBar,
    CounterfactualCase,
    OutcomeStatus,
    adjusted_bar_from_raw,
    aggregate_outcomes,
    cases_from_cohort_payload,
    grade_case,
    grade_cases,
    outcome_revision_id,
    outcome_supersession_payload,
)


def _case(
    case_id="case-1", symbol="ABC", *, horizon=2, cohort="full_board", asset_kind="equity"
):
    return CounterfactualCase(
        case_id=case_id,
        portfolio_id="desk",
        trace_id="trace-1",
        cohort=cohort,
        member_id=case_id,
        symbol=symbol,
        decision_session_date="2026-07-24",  # Friday
        horizon_sessions=horizon,
        asset_kind=asset_kind,
    )


def _bars(symbol="ABC"):
    del symbol
    return [
        AdjustedBar("2026-07-24", 99, 100, "fixture"),
        AdjustedBar("2026-07-27", 100, 105, "fixture"),  # Monday, next session
        AdjustedBar("2026-07-28", 106, 110, "fixture"),
        AdjustedBar("2026-07-29", 111, 115, "fixture"),
    ]


def _spy():
    return [
        AdjustedBar("2026-07-24", 500, 500, "fixture"),
        AdjustedBar("2026-07-27", 500, 505, "fixture"),
        AdjustedBar("2026-07-28", 506, 510, "fixture"),
        AdjustedBar("2026-07-29", 511, 515, "fixture"),
    ]


def test_enters_at_next_observed_regular_session_open_not_decision_close():
    outcome = grade_case(_case(horizon=1), _bars(), _spy())
    assert outcome.status == OutcomeStatus.GRADED.value
    assert outcome.entry_session_date == "2026-07-27"
    assert outcome.exit_session_date == "2026-07-27"
    assert outcome.return_pct == pytest.approx(5.0)
    assert outcome.benchmark_return_pct == pytest.approx(1.0)
    assert outcome.alpha_pct == pytest.approx(4.0)


def test_horizon_counts_observed_sessions_and_skips_weekends_or_holidays():
    outcome = grade_case(_case(horizon=2), _bars(), _spy())
    assert outcome.entry_session_date == "2026-07-27"
    assert outcome.exit_session_date == "2026-07-28"
    assert outcome.return_pct == pytest.approx(10.0)


def test_raw_ohlc_is_converted_to_adjusted_basis_before_grading():
    # A 2:1 adjustment: raw open 100 becomes adjusted open 50, consistent with
    # adjusted close 55 rather than mixing a raw open with adjusted close.
    bar = adjusted_bar_from_raw(
        session_date="2026-07-27",
        raw_open=100,
        raw_close=110,
        adjusted_close=55,
    )
    assert bar.adjusted_open == 50
    assert bar.adjusted_close == 55


@pytest.mark.parametrize(
    "asset_bars,benchmark_bars,status",
    [
        ([], _spy(), OutcomeStatus.MISSING_ASSET_BARS),
        (_bars(), _spy()[:1], OutcomeStatus.NO_NEXT_REGULAR_SESSION),
        (_bars(), _spy()[:2], OutcomeStatus.HORIZON_NOT_MATURE),
        (
            [
                AdjustedBar("2026-07-27", 10, 11),
                # Jul 28 is absent even though the benchmark says the market opened.
            ],
            _spy(),
            OutcomeStatus.MISSING_ASSET_SESSION,
        ),
        (
            [
                AdjustedBar("2026-07-27", float("nan"), 10),
                AdjustedBar("2026-07-28", 10, 11),
            ],
            _spy(),
            OutcomeStatus.INVALID_ADJUSTED_OPEN,
        ),
        (_bars(), [], OutcomeStatus.MISSING_BENCHMARK_BARS),
        (
            _bars(),
            [
                AdjustedBar("2026-07-27", 500, 505),
                AdjustedBar("2026-07-28", 506, float("nan")),
            ],
            OutcomeStatus.MISSING_BENCHMARK_SESSION,
        ),
    ],
)
def test_missing_or_immature_outcomes_are_retained(asset_bars, benchmark_bars, status):
    outcome = grade_case(_case(), asset_bars, benchmark_bars)
    assert outcome.status == status.value
    assert outcome.return_pct is None
    assert outcome.missing_reason


def test_cash_is_an_explicit_zero_return_cohort_and_still_has_benchmark_alpha():
    outcome = grade_case(_case(symbol="CASH", horizon=2, cohort="cash", asset_kind="cash"), [], _spy())
    assert outcome.status == OutcomeStatus.GRADED.value
    assert outcome.return_pct == 0
    assert outcome.benchmark_return_pct == pytest.approx(2.0)
    assert outcome.alpha_pct == pytest.approx(-2.0)


def test_benchmark_cohort_grades_to_zero_alpha():
    outcome = grade_case(
        _case(symbol="SPY", horizon=2, cohort="benchmark", asset_kind="benchmark"),
        _spy(),
        _spy(),
    )
    assert outcome.status == OutcomeStatus.GRADED.value
    assert outcome.alpha_pct == pytest.approx(0)


def test_below_95_percent_coverage_withholds_all_aggregate_claims():
    cases = [_case(case_id=f"case-{index}", symbol=f"S{index}", horizon=1) for index in range(20)]
    bars = {case.symbol: _bars() for case in cases[:18]}  # 90%
    outcomes = grade_cases(cases, bars, {"SPY": _spy()})
    claim = aggregate_outcomes(outcomes)
    assert claim.coverage == 0.9
    assert not claim.claim_eligible
    assert claim.mean_return_pct is None
    assert claim.mean_alpha_pct is None
    assert len(claim.missing_outcome_ids) == 2


def test_exactly_95_percent_coverage_allows_a_labeled_claim():
    cases = [_case(case_id=f"case-{index}", symbol=f"S{index}", horizon=1) for index in range(20)]
    bars = {case.symbol: _bars() for case in cases[:19]}
    outcomes = grade_cases(cases, bars, {"SPY": _spy()})
    claim = aggregate_outcomes(outcomes)
    assert claim.coverage == 0.95
    assert claim.claim_eligible
    assert claim.mean_return_pct == pytest.approx(5.0)
    assert claim.mean_alpha_pct == pytest.approx(4.0)
    assert claim.missing_count == 1


def test_weighted_claim_renormalizes_only_after_coverage_gate_passes():
    first = grade_case(replace(_case("a", horizon=1), weight=1), _bars(), _spy())
    hotter = [
        AdjustedBar("2026-07-27", 100, 120),
        AdjustedBar("2026-07-28", 120, 121),
    ]
    second = grade_case(replace(_case("b", horizon=1), weight=3), hotter, _spy())
    claim = aggregate_outcomes([first, second])
    assert claim.mean_return_pct == pytest.approx(16.25)


@pytest.mark.parametrize("action", ["SELL", "TRIM"])
def test_sell_and_trim_grade_avoided_long_exposure_not_a_new_long(action):
    outcome = grade_case(replace(_case(horizon=1), action_type=action), _bars(), _spy())
    assert outcome.action_type == action
    assert outcome.direction == -1
    assert outcome.return_pct == pytest.approx(-5.0)
    assert outcome.benchmark_return_pct == pytest.approx(-1.0)
    assert outcome.alpha_pct == pytest.approx(-4.0)


def test_unknown_action_cannot_silently_assume_long_direction():
    with pytest.raises(ValueError, match="unsupported counterfactual action"):
        grade_case(replace(_case(horizon=1), action_type="HOLD"), _bars(), _spy())


def test_count_coverage_cannot_hide_a_missing_high_weight_member():
    cases = [
        replace(_case(case_id=f"case-{index}", symbol=f"S{index}", horizon=1), weight=1)
        for index in range(19)
    ]
    cases.append(replace(_case(case_id="whale", symbol="WHALE", horizon=1), weight=981))
    bars = {case.symbol: _bars() for case in cases[:-1]}
    outcomes = grade_cases(cases, bars, {"SPY": _spy()})
    claim = aggregate_outcomes(outcomes)
    assert claim.coverage == 0.95
    assert claim.weighted_coverage == pytest.approx(0.019)
    assert not claim.claim_eligible
    assert "weighted coverage" in claim.withheld_reason


def test_case_identity_is_deterministic_and_duplicate_cases_fail():
    case = _case(horizon=1)
    one = grade_case(case, _bars(), _spy())
    two = grade_case(case, _bars(), _spy())
    assert one.outcome_id == two.outcome_id
    with pytest.raises(ValueError, match="duplicate case"):
        grade_cases([case, case], {"ABC": _bars()}, {"SPY": _spy()})


def test_cases_from_cohort_preserve_proposal_identity_and_expected_members():
    cases = cases_from_cohort_payload(
        portfolio_id="desk",
        trace_id="trace-1",
        cohort="human_approved",
        decision_session_date="2026-07-24",
        horizon_sessions=5,
        members=[
            {"member_id": "m1", "symbol": "abc", "proposal_id": "p1", "weight": 2},
            {"member_id": "m2", "symbol": "CASH", "weight": 1},
        ],
    )
    assert len(cases) == 2
    assert cases[0].proposal_id == "p1"
    assert cases[0].symbol == "ABC"
    assert cases[1].asset_kind == "cash"


def test_cohort_action_semantics_are_preserved_for_directional_grading():
    cases = cases_from_cohort_payload(
        portfolio_id="desk",
        trace_id="trace-1",
        cohort="model_proposed",
        decision_session_date="2026-07-24",
        horizon_sessions=1,
        members=[{"member_id": "m1", "symbol": "ABC", "action_type": "TRIM"}],
    )
    assert cases[0].action_type == "TRIM"
    assert grade_case(cases[0], _bars(), _spy()).direction == -1


def test_missing_to_mature_outcome_has_stable_logical_id_and_explicit_supersession():
    case = _case(horizon=2)
    missing = grade_case(case, _bars(), _spy()[:2])
    mature = grade_case(case, _bars(), _spy())
    assert missing.outcome_id == mature.outcome_id
    link = outcome_supersession_payload(mature, [missing])
    assert link["logical_outcome_id"] == mature.outcome_id
    assert link["revision_id"] == outcome_revision_id(mature)
    assert link["supersedes_revision_id"] == outcome_revision_id(missing)
    assert link["terminal"] is True
    assert link["idempotent"] is False


def test_graded_outcome_cannot_regress_to_missing_or_conflict():
    case = _case(horizon=2)
    mature = grade_case(case, _bars(), _spy())
    missing = grade_case(case, _bars(), _spy()[:2])
    with pytest.raises(ValueError, match="terminal"):
        outcome_supersession_payload(missing, [mature])
    assert outcome_supersession_payload(mature, [mature])["idempotent"] is True
