#!/usr/bin/env python3
"""Post-mortem P&L uses average cost basis, not the last buy price (audit 11.5).

buy_txn["price"] is only the LAST buy; for a multi-buy position it mis-attributes
P&L ($197K across the fleet, feeding factor_learning/bayesian/reflection).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from post_mortem import PostMortemAnalyzer  # noqa: E402


def _sell(px, sh): return {"ticker": "X", "price": px, "shares": sh, "date": "2026-07-10", "reason": "SELL"}
def _buy(px, sh): return {"ticker": "X", "price": px, "shares": sh, "date": "2026-07-01",
                          "regime_at_entry": "BULL", "composite_score": 70, "signal_rank": 1,
                          "factor_scores": "{}"}


def test_avg_cost_used_when_provided():
    a = PostMortemAnalyzer()
    # Bought 100@$50 then 100@$70 → avg $60. Last buy price is $70.
    pm = a.analyze_trade(_sell(65.0, 200), _buy(70.0, 100), "BULL", avg_cost=60.0)
    # P&L on avg cost 60: (65-60)*200 = +1000. On last-buy 70 it'd be (65-70)*200 = -1000.
    assert pm.pnl > 0, f"expected profit on avg cost, got {pm.pnl}"
    assert abs(pm.pnl - 1000.0) < 1e-6


def test_falls_back_to_last_buy_when_no_avg_cost():
    a = PostMortemAnalyzer()
    pm = a.analyze_trade(_sell(65.0, 200), _buy(70.0, 100), "BULL")  # no avg_cost
    assert abs(pm.pnl - ((65.0 - 70.0) * 200)) < 1e-6  # uses last-buy 70
