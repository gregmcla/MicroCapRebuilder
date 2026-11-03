"""Review phase 6: the per-desk sector and top-three limit switches.

Each test drives the real path: desk config -> constraint_policy_from_config ->
apply_constraints. Off (the default) must match today's behaviour exactly; on
enforces the layer-3 limit value on buys.
"""

from dataclasses import dataclass

import pandas as pd

from ai_review import ReviewDecision, ReviewedAction
from enhanced_structures import ProposedAction
from portfolio_config import constraint_policy_from_config, migrate_config_document
from portfolio_constraint_bridge import apply_constraints


@dataclass
class _State:
    cash: float
    total_equity: float
    positions: pd.DataFrame


def _config(*, sector="disabled", top3="disabled") -> dict:
    config = migrate_config_document({
        "starting_capital": 1_000.0,
        "ai_driven": True,
        "default_stop_loss_pct": 10.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 100.0,
        "max_loss_at_stop_pct": 5.0,
        "enhanced_trading": {"layer3": {"sector_limit_pct": 40.0, "top3_limit_pct": 60.0}},
    })
    config["constraint_enforcement"]["sector_limit_pct"] = sector
    config["constraint_enforcement"]["top3_limit_pct"] = top3
    return config


def _state(positions, cash):
    frame = pd.DataFrame(
        positions, columns=["ticker", "shares", "current_price", "stop_loss", "sector"],
    )
    invested = float((frame["shares"] * frame["current_price"]).sum()) if len(frame) else 0.0
    return _State(cash=cash, total_equity=invested + cash, positions=frame)


def _buy(ticker, shares, price=10.0, proposal_id=None):
    return ReviewedAction(
        original=ProposedAction(
            action_type="BUY", ticker=ticker, shares=shares, price=price,
            stop_loss=price * 0.98, take_profit=price * 1.2, quant_score=0.0,
            factor_scores={}, regime="SIDEWAYS", reason="test",
            proposal_id=proposal_id or f"p-{ticker}",
        ),
        decision=ReviewDecision.APPROVE, ai_reasoning="test", confidence=None,
    )


# Book: $300 Technology (A), $100 Energy (B), $600 cash, $1,000 equity.
BOOK = [("A", 30, 10.0, 9.0, "Technology"), ("B", 10, 10.0, 9.0, "Energy")]
SECTORS = {"A": "Technology", "B": "Energy", "T": "Technology", "E": "Energy"}


def _run(config, actions, sector_map=SECTORS, book=BOOK, cash=600.0):
    return apply_constraints(
        policy=constraint_policy_from_config(config),
        state=_state(book, cash),
        actions=actions,
        sector_map=sector_map,
    )


def _reasons(result, index=0):
    return {reason.value for reason in result.report.decisions[index].reason_codes}


def test_off_a_buy_that_concentrates_a_sector_passes_unchanged():
    # $300 more Technology would take the sector to 60% of equity.
    result = _run(_config(), [_buy("T", 30)])
    assert [a.original.shares for a in result.actions] == [30]
    assert _reasons(result) == set()


def test_on_the_same_buy_is_cut_to_the_sector_limit():
    result = _run(_config(sector="hard"), [_buy("T", 30)])
    # 40% of $1,000 = $400 Technology; $300 is already held, so $100 fits.
    assert [a.original.shares for a in result.actions] == [10]
    assert "MAX_SECTOR_PCT" in _reasons(result)


def test_on_a_buy_in_an_uncrowded_sector_is_untouched():
    result = _run(_config(sector="hard"), [_buy("E", 20)])
    assert [a.original.shares for a in result.actions] == [20]
    assert _reasons(result) == set()


def test_on_a_buy_with_unknown_sector_is_not_blocked_but_is_flagged():
    result = _run(_config(sector="hard"), [_buy("MYST", 30)])
    assert [a.original.shares for a in result.actions] == [30]
    assert "SECTOR_EVIDENCE_UNKNOWN" in _reasons(result)


def test_on_a_holding_with_unknown_sector_counts_toward_no_sector():
    book = BOOK + [("U", 10, 10.0, 9.0, "Unknown")]
    result = _run(_config(sector="hard"), [_buy("E", 20)], book=book, cash=500.0)
    assert [a.original.shares for a in result.actions] == [20]
    assert "SECTOR_EVIDENCE_MISSING" in _reasons(result)


def test_on_an_existing_overweight_sector_is_held_not_force_sold():
    # Technology is already 60%: a further Technology buy is refused, but the
    # limit never proposes selling what is held.
    book = [("A", 60, 10.0, 9.0, "Technology")]
    result = _run(_config(sector="hard"), [_buy("T", 5)], book=book, cash=400.0)
    assert result.actions == ()
    assert result.drops[0].reason_codes == ("MAX_SECTOR_PCT",)


def test_off_a_buy_that_concentrates_the_top_three_passes_unchanged():
    result = _run(_config(), [_buy("E", 40)])
    assert [a.original.shares for a in result.actions] == [40]


def test_on_the_top_three_limit_cuts_the_buy():
    # Top three after buying 40 E: A $300 + E $400 + B $100 = 80% > 60%.
    result = _run(_config(top3="hard"), [_buy("E", 40)])
    # Largest buy that keeps the top three at or under $600: 20 shares.
    assert [a.original.shares for a in result.actions] == [20]
    assert "MAX_TOP3_PCT" in _reasons(result)


def test_off_and_on_agree_when_nothing_breaches():
    actions = [_buy("E", 5)]
    off = _run(_config(), actions)
    on = _run(_config(sector="hard", top3="hard"), actions)
    assert [a.original.shares for a in off.actions] == [a.original.shares for a in on.actions] == [5]


def _prompt(config: dict) -> str:
    from types import SimpleNamespace
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime

    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker", "shares", "avg_cost_basis",
                                        "current_price", "market_value",
                                        "unrealized_pnl_pct", "stop_loss",
                                        "take_profit", "entry_date"]),
        transactions=pd.DataFrame(), cash=1_000.0, total_equity=1_000.0,
        num_positions=0, regime=MarketRegime.SIDEWAYS, config=config,
        portfolio_id="_test_prompt", regime_analysis=None,
    )
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _ = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=1_000.0, info_cache={}, full_watchlist=False,
            regime_analysis=None, prompt_extras=None,
            portfolio_id="_test_prompt", mode="full",
        )
    return prompt


def test_prompt_states_the_limits_only_when_switched_on():
    off = _prompt(_config())
    on = _prompt(_config(sector="hard", top3="hard"))
    assert "Maximum in any one sector" not in off
    assert "three largest positions" not in off
    assert "Maximum in any one sector: 40.0% of equity" in on
    assert "three largest positions combined: 60.0% of equity" in on
