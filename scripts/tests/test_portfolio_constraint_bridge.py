from dataclasses import dataclass

import pandas as pd

from ai_review import ReviewDecision, ReviewedAction
from enhanced_structures import ProposedAction
from portfolio_constraint_bridge import apply_constraints, book_from_state
from portfolio_constraints import ConstraintPolicy


@dataclass
class _State:
    cash: float
    total_equity: float
    positions: pd.DataFrame


def _state(*, cash=600.0, positions=()):
    return _State(
        cash=cash,
        total_equity=1_000.0,
        positions=pd.DataFrame(
            positions,
            columns=["ticker", "shares", "current_price", "stop_loss", "sector"],
        ),
    )


def _reviewed(
    proposal_id="p1",
    ticker="NEW",
    action="BUY",
    shares=10,
    price=10.0,
    stop=9.0,
    modified_shares=None,
):
    return ReviewedAction(
        original=ProposedAction(
            action_type=action,
            ticker=ticker,
            shares=shares,
            price=price,
            stop_loss=stop,
            take_profit=12.0 if action == "BUY" else 0.0,
            quant_score=0.0,
            factor_scores={},
            regime="SIDEWAYS",
            reason="test",
            proposal_id=proposal_id,
        ),
        decision=ReviewDecision.APPROVE,
        ai_reasoning="test",
        confidence=None,
        modified_shares=modified_shares,
    )


def test_book_uses_current_prices_stops_and_sector_evidence():
    book = book_from_state(
        _state(positions=[("abc", 5, 20.0, 18.0, "Unknown")]),
        sector_map={"ABC": "Industrials"},
        operative_stops={"abc": 19.0},
    )
    assert book.positions[0].ticker == "ABC"
    assert book.positions[0].price == 20.0
    assert book.positions[0].operative_stop == 19.0
    assert book.positions[0].sector == "Industrials"


def test_analyze_resizes_to_the_loss_at_stop_rail():
    result = apply_constraints(
        policy=ConstraintPolicy(max_loss_at_stop_pct=0.5),
        state=_state(),
        actions=[_reviewed(shares=10, price=100.0, stop=99.0)],
        sector_map={"NEW": "Technology"},
    )
    assert len(result.actions) == 1
    assert result.actions[0].original.shares == 5
    assert result.drops == ()


def test_execution_can_never_expand_beyond_the_analyze_authorization():
    result = apply_constraints(
        policy=ConstraintPolicy(max_position_pct=100.0),
        state=_state(cash=1_000.0),
        actions=[_reviewed(shares=5, modified_shares=50)],
        sector_map={"NEW": "Technology"},
        execution_recheck=True,
    )
    assert result.actions[0].original.shares == 5
    assert "PRIOR_AUTHORIZATION_CEILING" in {
        reason.value for reason in result.report.decisions[0].reason_codes
    }


def test_oversized_sell_credits_only_the_shares_actually_held():
    state = _state(
        cash=0.0,
        positions=[("OLD", 5, 10.0, 8.0, "Industrials")],
    )
    state.total_equity = 50.0
    result = apply_constraints(
        policy=ConstraintPolicy(max_invested_pct=100.0),
        state=state,
        actions=[
            _reviewed("sell", "OLD", "SELL", 50, 10.0, 0.0),
            _reviewed("buy", "NEW", "BUY", 10, 10.0, 9.0),
        ],
        sector_map={"NEW": "Technology"},
    )
    assert result.actions[0].original.shares == 5
    assert result.actions[1].original.shares == 5


def test_rejections_are_keyed_to_the_immutable_proposal_id():
    result = apply_constraints(
        policy=ConstraintPolicy(max_positions=1),
        state=_state(
            positions=[("OLD", 10, 40.0, 35.0, "Industrials")],
        ),
        actions=[_reviewed("exact-id", "NEW", "BUY", 1, 10.0, 9.0)],
        sector_map={"NEW": "Technology"},
    )
    assert result.actions == ()
    assert result.drops[0].proposal_id == "exact-id"
    assert result.drops[0].reason_codes == ("MAX_POSITIONS",)
