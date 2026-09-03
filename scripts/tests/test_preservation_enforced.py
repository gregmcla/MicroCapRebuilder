#!/usr/bin/env python3
"""Capital preservation is ENFORCED on the AI path, not just printed (audit 4.1).

The 2026-07-22 run printed "CAPITAL PRESERVATION ACTIVE - No new buys" and then
bought $690K of QLYS, because preservation was consumed only after the ai_driven
branch had already returned. _validate_allocation now enforces halt/downsize.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_allocator import _validate_allocation  # noqa: E402


def _alloc(buy_shares=1000, buy_price=100.0):
    return {
        "allocation_plan": [{
            "ticker": "NEW", "shares": buy_shares, "price": buy_price,
            "stop_loss": 90.0, "take_profit": 130.0, "reasoning": "buy",
        }],
        "sells": [],
    }


def _cands():
    return [{"ticker": "NEW", "current_price": 100.0, "factor_scores": {}, "composite_score": 70.0}]


def test_halt_new_buys_drops_all_buys():
    buys, sells = _validate_allocation(
        _alloc(), available_cash=1_000_000.0, total_equity=5_000_000.0,
        scored_candidates=_cands(), held_tickers=set(),
        halt_new_buys=True, size_multiplier=0.5,
    )
    assert buys == [], "preservation halt must drop all buys"


def test_size_multiplier_downsizes_buys():
    buys, sells = _validate_allocation(
        _alloc(buy_shares=1000), available_cash=1_000_000.0, total_equity=5_000_000.0,
        scored_candidates=_cands(), held_tickers=set(),
        halt_new_buys=False, size_multiplier=0.5,
    )
    assert len(buys) == 1
    assert buys[0]["shares"] == 500, f"expected 500 (×0.5), got {buys[0]['shares']}"


def test_no_preservation_leaves_buys_untouched():
    buys, sells = _validate_allocation(
        _alloc(buy_shares=1000), available_cash=1_000_000.0, total_equity=5_000_000.0,
        scored_candidates=_cands(), held_tickers=set(),
    )
    assert len(buys) == 1 and buys[0]["shares"] == 1000


# ─── Position cap on the RESULTING position (audit 5.1) ───────────────────────

def test_press_a_winner_caps_on_resulting_position():
    """An existing 20% holding + a new buy must not exceed 25% of equity total."""
    from ai_allocator import _validate_allocation
    equity = 1_000_000.0
    # Existing WIN position: 2000 sh @ $100 = $200,000 = 20% of equity.
    buys, sells = _validate_allocation(
        {"allocation_plan": [{
            "ticker": "WIN", "shares": 2000, "price": 100.0,   # a fresh $200k buy
            "stop_loss": 90.0, "take_profit": 130.0, "reasoning": "press winner",
        }], "sells": []},
        available_cash=1_000_000.0, total_equity=equity,
        scored_candidates=[{"ticker": "WIN", "current_price": 100.0,
                            "factor_scores": {}, "composite_score": 70.0}],
        held_tickers={"WIN"}, held_shares_map={"WIN": 2000},
        held_price_map={"WIN": 100.0},
        max_position_pct=25.0,
    )
    # Headroom = 25% (250k) - existing 200k = 50k → 500 shares max.
    assert len(buys) == 1
    assert buys[0]["shares"] <= 500, f"resulting position exceeds 25%: {buys[0]['shares']} sh"
    resulting = 200_000 + buys[0]["shares"] * 100.0
    assert resulting <= equity * 0.25 + 1, f"resulting ${resulting:,.0f} > 25% equity"
