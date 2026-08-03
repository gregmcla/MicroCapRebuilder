"""Mutation-resistant tests for the pure portfolio constraint engine."""

from dataclasses import FrozenInstanceError, fields

import pytest

from portfolio_constraints import (
    Action,
    BookSnapshot,
    ConstraintOutcome,
    ConstraintPolicy,
    CorrelationInput,
    EnforcementMode,
    EvidenceItem,
    EvidenceStatus,
    Position,
    Proposal,
    ReasonCode,
    evaluate,
)


def _position(
    ticker: str,
    shares: int,
    price: float = 10.0,
    *,
    stop: float | None = 8.0,
    sector: str | None = "Technology",
) -> Position:
    return Position(ticker, shares, price, stop, sector)


def _book(
    *,
    equity: float = 1_000.0,
    cash: float = 1_000.0,
    positions: tuple[Position, ...] = (),
) -> BookSnapshot:
    return BookSnapshot(equity, cash, positions)


def _buy(
    proposal_id: str,
    ticker: str,
    shares: int,
    *,
    price: float = 10.0,
    stop: float | None = 8.0,
    sector: str | None = "Technology",
    evidence_status: EvidenceStatus = EvidenceStatus.CURRENT,
    selected: bool = True,
    prior: int | None = None,
) -> Proposal:
    evidence = (
        None
        if sector is None and evidence_status is EvidenceStatus.CURRENT
        else EvidenceItem(ticker, sector, evidence_status)
    )
    return Proposal(
        proposal_id,
        ticker,
        Action.BUY,
        shares,
        price,
        stop,
        evidence,
        selected,
        prior,
    )


def _sell(
    proposal_id: str,
    ticker: str,
    shares: int,
    *,
    price: float = 10.0,
    selected: bool = True,
    prior: int | None = None,
) -> Proposal:
    return Proposal(
        proposal_id,
        ticker,
        Action.SELL,
        shares,
        price,
        selected=selected,
        prior_authorized_shares=prior,
    )


def _decision(report, proposal_id: str):
    return report.decision_for(proposal_id)


def _final_position(report, ticker: str) -> Position:
    return next(p for p in report.final_book.positions if p.ticker == ticker)


def test_fixed_equity_denominator_does_not_shrink_as_cash_becomes_stock():
    policy = ConstraintPolicy(max_position_pct=100, max_invested_pct=100)
    report = evaluate(policy, _book(), [_buy("a", "AAA", 100)])

    decision = _decision(report, "a")
    assert decision.outcome is ConstraintOutcome.ACCEPT
    assert decision.authorized_shares == 100
    assert report.final_book.total_equity == 1_000
    assert report.final_book.cash == 0
    assert _final_position(report, "AAA").market_value == 1_000


def test_fixed_equity_cap_resizes_against_original_equity_not_remaining_cash():
    policy = ConstraintPolicy(max_position_pct=25)
    report = evaluate(policy, _book(), [_buy("a", "AAA", 100)])
    decision = _decision(report, "a")
    assert decision.outcome is ConstraintOutcome.RESIZE
    assert decision.authorized_shares == 25
    assert decision.reason_codes == (ReasonCode.MAX_POSITION_PCT,)


def test_duplicate_buy_presses_merge_and_use_cumulative_name_exposure():
    policy = ConstraintPolicy(max_position_pct=30)
    report = evaluate(
        policy,
        _book(),
        [_buy("a", "AAA", 20), _buy("b", "aaa", 20)],
    )

    assert _decision(report, "a").authorized_shares == 20
    assert _decision(report, "b").authorized_shares == 10
    assert _decision(report, "b").outcome is ConstraintOutcome.RESIZE
    assert len(report.final_book.positions) == 1
    assert _final_position(report, "AAA").shares == 30


def test_duplicate_press_uses_weighted_price_and_fixed_total_equity():
    report = evaluate(
        ConstraintPolicy(),
        _book(),
        [_buy("a", "AAA", 10, price=10), _buy("b", "AAA", 10, price=20, stop=15)],
    )
    position = _final_position(report, "AAA")
    assert position.shares == 20
    assert position.price == 15
    assert position.market_value == 300
    assert report.final_book.total_equity == 1_000


def test_oversized_sell_is_capped_exactly_to_the_holding():
    book = _book(cash=0, positions=(_position("AAA", 7),))
    report = evaluate(ConstraintPolicy(), book, [_sell("s", "AAA", 99)])
    decision = _decision(report, "s")
    assert decision.outcome is ConstraintOutcome.RESIZE
    assert decision.authorized_shares == 7
    assert decision.reason_codes == (ReasonCode.SELL_CAPPED_TO_HOLDING,)
    assert report.final_book.positions == ()
    assert report.final_book.cash == 70


def test_partial_sell_does_not_free_a_position_slot():
    book = _book(
        cash=100,
        positions=(_position("AAA", 10), _position("BBB", 10)),
    )
    proposals = [_sell("s", "AAA", 5), _buy("b", "CCC", 1)]
    report = evaluate(ConstraintPolicy(max_positions=2), book, proposals)
    assert _decision(report, "s").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MAX_POSITIONS in _decision(report, "b").reason_codes
    assert {p.ticker for p in report.final_book.positions} == {"AAA", "BBB"}


def test_full_sell_frees_a_position_slot_before_a_buy():
    book = _book(
        cash=0,
        positions=(_position("AAA", 10), _position("BBB", 10)),
    )
    # Buy is displayed first, but the exact full sale is simulated first.
    proposals = [_buy("b", "CCC", 10), _sell("s", "AAA", 10)]
    report = evaluate(ConstraintPolicy(max_positions=2), book, proposals)
    assert [d.proposal_id for d in report.decisions] == ["b", "s"]
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "s").outcome is ConstraintOutcome.ACCEPT
    assert {p.ticker for p in report.final_book.positions} == {"BBB", "CCC"}


@pytest.mark.parametrize("bad_sell", [
    _sell("s", "AAA", 10, selected=False),
    _sell("s", "MISSING", 10),
    Proposal("s", "AAA", Action.SELL, 10, 0),
])
def test_deselected_or_invalid_sells_do_not_fund_buys(bad_sell: Proposal):
    book = _book(cash=0, positions=(_position("AAA", 10),))
    report = evaluate(ConstraintPolicy(), book, [bad_sell, _buy("b", "BBB", 1)])
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.INSUFFICIENT_CASH in _decision(report, "b").reason_codes


def test_existing_name_over_cap_is_grandfathered_but_cannot_be_pressed():
    book = _book(cash=400, positions=(_position("AAA", 60),))
    report = evaluate(
        ConstraintPolicy(max_position_pct=50),
        book,
        [_buy("b", "AAA", 1)],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.MAX_POSITION_PCT,)
    assert _final_position(report, "AAA").shares == 60


def test_book_over_position_count_is_not_forced_to_sell_and_existing_press_is_allowed():
    book = _book(
        cash=700,
        positions=tuple(_position(ticker, 10) for ticker in ("AAA", "BBB", "CCC")),
    )
    report = evaluate(
        ConstraintPolicy(max_positions=2, max_position_pct=100),
        book,
        [_buy("press", "AAA", 1), _buy("new", "DDD", 1)],
    )
    assert _decision(report, "press").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "new").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MAX_POSITIONS in _decision(report, "new").reason_codes
    assert len(report.final_book.positions) == 3


def test_over_cap_book_allows_a_new_name_only_when_the_same_plan_reduces_count():
    tickers = tuple(f"P{i}" for i in range(10))
    book = _book(cash=0, positions=tuple(_position(ticker, 10) for ticker in tickers))
    report = evaluate(
        ConstraintPolicy(
            max_positions=8,
            max_position_pct=100,
            require_count_reduction_for_new_names_when_over_max_positions=True,
        ),
        book,
        [
            _sell("sell-a", "P0", 10),
            _sell("sell-b", "P1", 10),
            _sell("sell-c", "P2", 10),
            _buy("new", "NEW", 10),
        ],
    )
    assert _decision(report, "new").outcome is ConstraintOutcome.ACCEPT
    assert len(report.final_book.positions) == 8


def test_over_cap_transition_gate_blocks_new_name_without_lower_resulting_count():
    tickers = tuple(f"P{i}" for i in range(9))
    book = _book(cash=0, positions=tuple(_position(ticker, 10) for ticker in tickers))
    report = evaluate(
        ConstraintPolicy(
            max_positions=8,
            max_position_pct=100,
            require_count_reduction_for_new_names_when_over_max_positions=True,
        ),
        book,
        [_sell("sell", "P0", 10), _buy("new", "NEW", 10)],
    )
    new_name = _decision(report, "new")
    assert new_name.outcome is ConstraintOutcome.REJECT
    assert new_name.reason_codes == (ReasonCode.OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION,)
    assert len(report.final_book.positions) == 8


def test_cumulative_max_invested_cap_resizes_second_buy():
    policy = ConstraintPolicy(max_invested_pct=60)
    report = evaluate(
        policy,
        _book(),
        [_buy("a", "AAA", 40), _buy("b", "BBB", 40)],
    )
    assert _decision(report, "a").authorized_shares == 40
    assert _decision(report, "b").authorized_shares == 20
    assert ReasonCode.MAX_INVESTED_PCT in _decision(report, "b").reason_codes


def test_min_cash_floor_is_cumulative_and_uses_integer_shares():
    policy = ConstraintPolicy(min_cash_pct=25)
    report = evaluate(
        policy,
        _book(),
        [_buy("a", "AAA", 51), _buy("b", "BBB", 51)],
    )
    assert _decision(report, "a").authorized_shares == 51
    assert _decision(report, "b").authorized_shares == 24
    assert report.final_book.cash == 250
    assert ReasonCode.MIN_CASH_PCT in _decision(report, "b").reason_codes


def test_existing_cash_below_floor_is_grandfathered_but_cannot_fall_further():
    book = _book(cash=100, positions=(_position("AAA", 90),))
    report = evaluate(
        ConstraintPolicy(min_cash_pct=20),
        book,
        [_buy("b", "BBB", 1)],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MIN_CASH_PCT in _decision(report, "b").reason_codes


def test_max_loss_at_stop_caps_loss_dollars_not_order_notional():
    policy = ConstraintPolicy(max_loss_at_stop_pct=1)
    report = evaluate(
        policy,
        _book(equity=10_000, cash=10_000),
        [_buy("b", "AAA", 20, price=100, stop=90)],
    )
    decision = _decision(report, "b")
    assert decision.outcome is ConstraintOutcome.RESIZE
    assert decision.authorized_shares == 10
    assert decision.reason_codes == (ReasonCode.MAX_LOSS_AT_STOP_PCT,)


def test_press_never_loosens_existing_operative_stop():
    book = _book(cash=900, positions=(_position("AAA", 10, 10, stop=9),))
    report = evaluate(
        ConstraintPolicy(),
        book,
        [_buy("b", "AAA", 10, price=10, stop=8)],
    )
    decision = _decision(report, "b")
    assert decision.authorized_shares == 10
    assert decision.authorized_stop_price == 9
    assert ReasonCode.STOP_NOT_LOOSENED in decision.reason_codes
    assert _final_position(report, "AAA").operative_stop == 9


def test_press_below_an_already_breached_operative_stop_is_rejected():
    book = _book(cash=900, positions=(_position("AAA", 10, 10, stop=9),))
    report = evaluate(
        ConstraintPolicy(max_loss_at_stop_pct=2),
        book,
        [_buy("b", "AAA", 10, price=8, stop=7)],
    )
    decision = _decision(report, "b")
    assert decision.outcome is ConstraintOutcome.REJECT
    assert decision.authorized_shares == 0
    assert decision.reason_codes == (ReasonCode.OPERATIVE_STOP_BREACHED,)
    assert _final_position(report, "AAA").shares == 10


def test_press_without_stop_inherits_existing_stop_for_risk_cap():
    book = _book(equity=10_000, cash=9_000, positions=(_position("AAA", 10, 100, stop=90),))
    report = evaluate(
        ConstraintPolicy(max_loss_at_stop_pct=2),
        book,
        [_buy("b", "AAA", 20, price=100, stop=None)],
    )
    decision = _decision(report, "b")
    assert decision.authorized_stop_price == 90
    assert decision.authorized_shares == 10
    assert ReasonCode.STOP_NOT_LOOSENED in decision.reason_codes
    assert ReasonCode.MAX_LOSS_AT_STOP_PCT in decision.reason_codes


def test_new_buy_with_missing_stop_fails_closed_when_loss_cap_is_active():
    report = evaluate(
        ConstraintPolicy(max_loss_at_stop_pct=2),
        _book(),
        [_buy("b", "AAA", 1, stop=None)],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.INVALID_STOP,)


def test_missing_stop_also_rejects_in_observe_mode_because_only_metadata_is_relaxed():
    report = evaluate(
        ConstraintPolicy(
            enforcement_mode=EnforcementMode.OBSERVE,
            max_loss_at_stop_pct=2,
        ),
        _book(),
        [_buy("b", "AAA", 1, stop=None)],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.INVALID_STOP,)


def test_sector_cap_is_cumulative_across_different_tickers():
    policy = ConstraintPolicy(max_sector_pct=30)
    report = evaluate(
        policy,
        _book(),
        [_buy("a", "AAA", 20), _buy("b", "BBB", 20)],
    )
    assert _decision(report, "a").authorized_shares == 20
    assert _decision(report, "b").authorized_shares == 10
    assert ReasonCode.MAX_SECTOR_PCT in _decision(report, "b").reason_codes


def test_existing_sector_over_cap_cannot_be_worsened_but_needs_no_forced_sale():
    book = _book(cash=400, positions=(_position("AAA", 60, sector="Energy"),))
    report = evaluate(
        ConstraintPolicy(max_sector_pct=50),
        book,
        [_buy("b", "BBB", 1, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MAX_SECTOR_PCT in _decision(report, "b").reason_codes
    assert _final_position(report, "AAA").shares == 60


def test_existing_sector_over_cap_does_not_block_an_unrelated_sector():
    book = _book(cash=400, positions=(_position("AAA", 60, sector="Energy"),))
    report = evaluate(
        ConstraintPolicy(max_sector_pct=50),
        book,
        [_buy("b", "BBB", 10, sector="Healthcare")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT


def test_sector_cap_is_case_insensitive_and_cannot_be_bypassed_by_label_case():
    book = _book(cash=800, positions=(_position("AAA", 20, sector="Energy"),))
    report = evaluate(
        ConstraintPolicy(max_sector_pct=25),
        book,
        [_buy("b", "BBB", 20, sector="energy")],
    )
    assert _decision(report, "b").authorized_shares == 5
    assert ReasonCode.MAX_SECTOR_PCT in _decision(report, "b").reason_codes


def test_unknown_existing_sector_fails_closed_when_aggregate_sector_cap_is_enforced():
    book = _book(cash=900, positions=(_position("AAA", 10, sector=None),))
    report = evaluate(
        ConstraintPolicy(max_sector_pct=50),
        book,
        [_buy("b", "BBB", 1, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.SECTOR_EVIDENCE_MISSING,)


def test_unknown_existing_sector_is_explicit_but_nonblocking_in_observe_mode():
    book = _book(cash=900, positions=(_position("AAA", 10, sector=None),))
    report = evaluate(
        ConstraintPolicy(
            enforcement_mode=EnforcementMode.OBSERVE,
            max_sector_pct=50,
        ),
        book,
        [_buy("b", "BBB", 1, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "b").reason_codes == (ReasonCode.SECTOR_EVIDENCE_MISSING,)


def test_current_evidence_can_classify_the_existing_ticker_on_a_press():
    book = _book(cash=900, positions=(_position("AAA", 10, sector=None),))
    report = evaluate(
        ConstraintPolicy(max_sector_pct=50),
        book,
        [_buy("b", "AAA", 1, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT
    assert _final_position(report, "AAA").sector == "Energy"


def test_explicit_current_missing_sector_does_not_fall_back_to_old_book_label():
    book = _book(cash=900, positions=(_position("AAA", 10, sector="Energy"),))
    proposal = Proposal(
        "b",
        "AAA",
        Action.BUY,
        1,
        10,
        8,
        EvidenceItem("AAA", None, EvidenceStatus.CURRENT),
    )
    report = evaluate(ConstraintPolicy(max_sector_pct=50), book, [proposal])
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.SECTOR_EVIDENCE_UNKNOWN,)


def test_top3_cap_allows_a_small_fourth_name_that_does_not_raise_top3():
    positions = tuple(_position(t, 20) for t in ("AAA", "BBB", "CCC"))
    report = evaluate(
        ConstraintPolicy(max_top3_pct=60),
        _book(cash=400, positions=positions),
        [_buy("b", "DDD", 10, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT


def test_top3_cap_resizes_a_press_that_would_raise_concentration():
    positions = tuple(_position(t, 20) for t in ("AAA", "BBB", "CCC"))
    report = evaluate(
        ConstraintPolicy(max_top3_pct=70),
        _book(cash=400, positions=positions),
        [_buy("b", "AAA", 20)],
    )
    assert _decision(report, "b").authorized_shares == 10
    assert ReasonCode.MAX_TOP3_PCT in _decision(report, "b").reason_codes


def test_existing_top3_over_cap_allows_a_small_fourth_name_that_does_not_worsen_it():
    positions = tuple(_position(t, 25) for t in ("AAA", "BBB", "CCC"))
    report = evaluate(
        ConstraintPolicy(max_top3_pct=60),
        _book(cash=250, positions=positions),
        [_buy("b", "DDD", 5, sector="Energy")],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT


@pytest.mark.parametrize(
    ("sector", "status", "reason"),
    [
        (None, EvidenceStatus.CURRENT, ReasonCode.SECTOR_EVIDENCE_MISSING),
        ("Energy", EvidenceStatus.STALE, ReasonCode.SECTOR_EVIDENCE_STALE),
        ("Unknown", EvidenceStatus.CURRENT, ReasonCode.SECTOR_EVIDENCE_UNKNOWN),
    ],
)
def test_required_sector_evidence_fails_closed_in_enforce_mode(sector, status, reason):
    proposal = _buy("b", "AAA", 1, sector=sector, evidence_status=status)
    report = evaluate(ConstraintPolicy(max_sector_pct=50), _book(), [proposal])
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert reason in _decision(report, "b").reason_codes


def test_missing_sector_evidence_is_explicit_but_nonblocking_in_observe_mode():
    policy = ConstraintPolicy(
        enforcement_mode=EnforcementMode.OBSERVE,
        max_sector_pct=50,
    )
    report = evaluate(policy, _book(), [_buy("b", "AAA", 1, sector=None)])
    decision = _decision(report, "b")
    assert decision.outcome is ConstraintOutcome.ACCEPT
    assert decision.reason_codes == (ReasonCode.SECTOR_EVIDENCE_MISSING,)


def test_two_highly_correlated_names_are_allowed_under_a_three_name_cluster_cap():
    book = _book(cash=900, positions=(_position("AAA", 10),))
    correlation = CorrelationInput("AAA", "BBB", 0.9)
    for mode in (EnforcementMode.ENFORCE, EnforcementMode.OBSERVE):
        report = evaluate(
            ConstraintPolicy(
                enforcement_mode=mode,
                correlation_threshold=0.8,
                max_correlated_positions=3,
            ),
            book,
            [_buy("b", "BBB", 1)],
            correlations=[correlation],
        )
        assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT
        assert _decision(report, "b").reason_codes == ()


def test_cluster_exactly_at_capacity_and_coefficient_at_threshold_are_allowed():
    book = _book(cash=800, positions=(_position("AAA", 10), _position("BBB", 10)))
    correlations = [
        CorrelationInput("CCC", "AAA", 0.9),
        CorrelationInput("CCC", "BBB", 0.8),  # over, not equal-to, creates an edge
        CorrelationInput("AAA", "BBB", 0.9),
    ]
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3),
        book,
        [_buy("c", "CCC", 1)],
        correlations=correlations,
    )
    assert _decision(report, "c").outcome is ConstraintOutcome.ACCEPT


def test_fourth_highly_correlated_name_is_rejected_by_cluster_capacity():
    book = _book(
        cash=700,
        positions=tuple(_position(ticker, 10) for ticker in ("AAA", "BBB", "CCC")),
    )
    correlations = [
        CorrelationInput("DDD", "AAA", 0.9),
        CorrelationInput("DDD", "BBB", 0.9),
        CorrelationInput("DDD", "CCC", 0.9),
    ]
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3),
        book,
        [_buy("d", "DDD", 1)],
        correlations=correlations,
    )
    assert _decision(report, "d").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "d").reason_codes == (
        ReasonCode.MAX_CORRELATED_POSITIONS,
    )


def test_transitive_high_correlation_edges_form_one_cluster():
    book = _book(
        cash=700,
        positions=tuple(_position(ticker, 10) for ticker in ("AAA", "BBB", "CCC")),
    )
    # DDD only directly correlates with AAA. AAA->BBB->CCC makes four nodes.
    correlations = [
        CorrelationInput("DDD", "AAA", 0.9),
        CorrelationInput("DDD", "BBB", 0.1),
        CorrelationInput("DDD", "CCC", 0.1),
        CorrelationInput("AAA", "BBB", 0.9),
        CorrelationInput("AAA", "CCC", 0.1),
        CorrelationInput("BBB", "CCC", 0.9),
    ]
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3),
        book,
        [_buy("d", "DDD", 1)],
        correlations=correlations,
    )
    assert _decision(report, "d").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "d").reason_codes == (
        ReasonCode.MAX_CORRELATED_POSITIONS,
    )


@pytest.mark.parametrize(
    ("correlations", "reason"),
    [
        ([], ReasonCode.CORRELATION_EVIDENCE_MISSING),
        ([CorrelationInput("AAA", "BBB", 0.2, EvidenceStatus.STALE)], ReasonCode.CORRELATION_EVIDENCE_STALE),
        ([CorrelationInput("AAA", "BBB", None, EvidenceStatus.UNKNOWN)], ReasonCode.CORRELATION_EVIDENCE_UNKNOWN),
    ],
)
def test_unavailable_correlation_fails_closed_only_in_enforce_mode(correlations, reason):
    book = _book(cash=900, positions=(_position("AAA", 10),))
    enforce = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3),
        book,
        [_buy("b", "BBB", 1)],
        correlations=correlations,
    )
    observe = evaluate(
        ConstraintPolicy(
            enforcement_mode=EnforcementMode.OBSERVE,
            correlation_threshold=0.8,
            max_correlated_positions=3,
        ),
        book,
        [_buy("b", "BBB", 1)],
        correlations=correlations,
    )
    assert _decision(enforce, "b").outcome is ConstraintOutcome.REJECT
    assert reason in _decision(enforce, "b").reason_codes
    assert _decision(observe, "b").outcome is ConstraintOutcome.ACCEPT
    assert reason in _decision(observe, "b").reason_codes


@pytest.mark.parametrize(
    ("bridge", "reason"),
    [
        (None, ReasonCode.CORRELATION_EVIDENCE_MISSING),
        (
            CorrelationInput("AAA", "BBB", 0.1, EvidenceStatus.STALE),
            ReasonCode.CORRELATION_EVIDENCE_STALE,
        ),
    ],
)
def test_unavailable_transitive_frontier_evidence_is_not_silently_ignored(bridge, reason):
    book = _book(cash=800, positions=(_position("AAA", 10), _position("BBB", 10)))
    correlations = [
        CorrelationInput("CCC", "AAA", 0.9),
        CorrelationInput("CCC", "BBB", 0.1),
    ]
    if bridge is not None:
        correlations.append(bridge)
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3),
        book,
        [_buy("c", "CCC", 1)],
        correlations=correlations,
    )
    assert _decision(report, "c").outcome is ConstraintOutcome.REJECT
    assert reason in _decision(report, "c").reason_codes


def test_earlier_accepted_buys_join_the_graph_for_later_buys():
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=1),
        _book(),
        [_buy("a", "AAA", 1), _buy("b", "BBB", 1), _buy("c", "CCC", 1)],
        correlations=[
            CorrelationInput("AAA", "BBB", 0.1),
            CorrelationInput("AAA", "CCC", 0.1),
            CorrelationInput("BBB", "CCC", 0.9),
        ],
    )
    assert _decision(report, "a").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT
    assert _decision(report, "c").outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MAX_CORRELATED_POSITIONS in _decision(report, "c").reason_codes


def test_existing_cluster_violation_is_grandfathered_for_a_press():
    book = _book(cash=800, positions=(_position("AAA", 10), _position("BBB", 10)))
    report = evaluate(
        ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=1),
        book,
        [_buy("b", "AAA", 1)],
        correlations=[],
    )
    assert _decision(report, "b").outcome is ConstraintOutcome.ACCEPT


def test_conflicting_duplicate_correlation_inputs_are_unknown_not_order_dependent():
    book = _book(cash=900, positions=(_position("AAA", 10),))
    items = [
        CorrelationInput("AAA", "BBB", 0.1),
        CorrelationInput("BBB", "AAA", 0.9),
    ]
    policy = ConstraintPolicy(correlation_threshold=0.8, max_correlated_positions=3)
    first = evaluate(policy, book, [_buy("b", "BBB", 1)], correlations=items)
    second = evaluate(policy, book, [_buy("b", "BBB", 1)], correlations=list(reversed(items)))
    assert first == second
    assert _decision(first, "b").reason_codes == (ReasonCode.CORRELATION_EVIDENCE_UNKNOWN,)


def test_missing_and_duplicate_proposal_ids_are_rejected_without_side_effects():
    proposals = [
        _buy("", "AAA", 1),
        _buy("dup", "BBB", 1),
        _buy("dup", "CCC", 1),
    ]
    report = evaluate(ConstraintPolicy(), _book(), proposals)
    assert [d.outcome for d in report.decisions] == [
        ConstraintOutcome.REJECT,
        ConstraintOutcome.REJECT,
        ConstraintOutcome.REJECT,
    ]
    assert report.decisions[0].reason_codes == (ReasonCode.MISSING_PROPOSAL_ID,)
    assert report.decisions[1].reason_codes == (ReasonCode.DUPLICATE_PROPOSAL_ID,)
    assert report.decisions[2].reason_codes == (ReasonCode.DUPLICATE_PROPOSAL_ID,)
    assert report.final_book.positions == ()


def test_prior_authorized_shares_is_an_execution_style_ceiling():
    report = evaluate(
        ConstraintPolicy(max_position_pct=100),
        _book(),
        [_buy("b", "AAA", 50, prior=17)],
    )
    decision = _decision(report, "b")
    assert decision.outcome is ConstraintOutcome.RESIZE
    assert decision.authorized_shares == 17
    assert decision.reason_codes == (ReasonCode.PRIOR_AUTHORIZATION_CEILING,)


def test_prior_authorized_shares_also_caps_sale_proceeds():
    book = _book(cash=0, positions=(_position("AAA", 10),))
    report = evaluate(
        ConstraintPolicy(),
        book,
        [_sell("s", "AAA", 10, prior=4), _buy("b", "BBB", 10)],
    )
    assert _decision(report, "s").authorized_shares == 4
    assert _decision(report, "s").reason_codes == (ReasonCode.PRIOR_AUTHORIZATION_CEILING,)
    assert _decision(report, "b").authorized_shares == 4
    assert report.final_book.cash == 0


def test_zero_prior_authorization_rejects_even_when_the_book_has_room():
    report = evaluate(ConstraintPolicy(), _book(), [_buy("b", "AAA", 1, prior=0)])
    assert _decision(report, "b").outcome is ConstraintOutcome.REJECT
    assert _decision(report, "b").reason_codes == (ReasonCode.PRIOR_AUTHORIZATION_CEILING,)


@pytest.mark.parametrize(
    ("proposal", "reason"),
    [
        (Proposal("p", "AAA", Action.BUY, 0, 10), ReasonCode.INVALID_SHARES),
        (Proposal("p", "AAA", Action.BUY, 1, float("nan")), ReasonCode.INVALID_PRICE),
        (Proposal("p", "AAA", "HOLD", 1, 10), ReasonCode.INVALID_ACTION),
        (Proposal("p", "", Action.BUY, 1, 10), ReasonCode.INVALID_TICKER),
        (_buy("p", "AAA", 1, price=10, stop=10), ReasonCode.INVALID_STOP),
    ],
)
def test_invalid_proposal_inputs_fail_closed(proposal, reason):
    report = evaluate(ConstraintPolicy(), _book(), [proposal])
    assert report.decisions[0].outcome is ConstraintOutcome.REJECT
    assert reason in report.decisions[0].reason_codes


def test_inputs_are_frozen_not_mutated_and_output_is_deterministic():
    policy = ConstraintPolicy(max_position_pct=50, max_sector_pct=60)
    book = _book(cash=800, positions=(_position("AAA", 20),))
    proposals = (_sell("s", "AAA", 5), _buy("b", "BBB", 10))
    correlation_inputs = (CorrelationInput("AAA", "BBB", 0.2),)

    first = evaluate(policy, book, proposals, correlations=correlation_inputs)
    second = evaluate(policy, book, proposals, correlations=correlation_inputs)

    assert first == second
    assert book == _book(cash=800, positions=(_position("AAA", 20),))
    assert proposals[0].shares == 5
    assert proposals[1].shares == 10
    assert first.decisions[0].proposal is proposals[0]
    assert first.decisions[1].proposal is proposals[1]
    with pytest.raises(FrozenInstanceError):
        first.final_book.cash = 1  # type: ignore[misc]


def test_proposal_schema_has_no_model_confidence_field():
    assert "confidence" not in {field.name for field in fields(Proposal)}
    assert "model_confidence" not in {field.name for field in fields(Proposal)}


def test_reason_codes_are_stable_wire_values():
    assert ReasonCode.MAX_POSITION_PCT.value == "MAX_POSITION_PCT"
    assert ConstraintOutcome.RESIZE.value == "RESIZE"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_positions": 0},
        {"max_positions": 2.5},
        {"max_positions": True},
        {"enforcement_mode": "OBSERVE"},
        {"max_position_pct": 101},
        {"max_position_pct": True},
        {"max_loss_at_stop_pct": -1},
        {"min_cash_pct": float("nan")},
        {"correlation_threshold": 1.1, "max_correlated_positions": 3},
        {"correlation_threshold": 0.8},
        {"max_correlated_positions": 3},
        {"correlation_threshold": 0.8, "max_correlated_positions": 0},
        {"correlation_threshold": 0.8, "max_correlated_positions": 2.5},
    ],
)
def test_invalid_policy_is_rejected_at_the_typed_boundary(kwargs):
    with pytest.raises(ValueError):
        ConstraintPolicy(**kwargs)


@pytest.mark.parametrize(
    "factory",
    [
        lambda: EvidenceItem("", "Energy"),
        lambda: EvidenceItem("AAA", "Energy", "CURRENT"),
        lambda: CorrelationInput("", "BBB", 0.1),
        lambda: CorrelationInput("AAA", "AAA", 0.1),
        lambda: CorrelationInput("AAA", "BBB", True),
        lambda: CorrelationInput("AAA", "BBB", 1.1),
        lambda: CorrelationInput("AAA", "BBB", 0.1, "CURRENT"),
    ],
)
def test_invalid_evidence_is_rejected_at_the_typed_boundary(factory):
    with pytest.raises(ValueError):
        factory()
