#!/usr/bin/env python3
"""Net P&L replays the ledger in file order (2026-11-09: MAX $73.86 too high).

Close Every Position wrote date-only rows ("2026-11-06") after that day's timestamped
buys. Sorting by the date text put the sells first, so they met no holding and their
P&L was skipped. Net P&L must equal equity minus contributed capital.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledger_pnl import realized_pnl  # noqa: E402
from portfolio_state import calculate_cash  # noqa: E402

COLUMNS = ["transaction_id", "date", "ticker", "action", "shares", "price", "total_value"]
LEDGER = pd.DataFrame([
    ("b1", "2026-11-06T13:22:39", "TTC", "BUY", 10, 100.0, 1000.0),
    ("s1", "2026-11-06", "TTC", "SELL", 10, 105.0, 1050.0),      # Close Every Position: no time
    ("b2", "2026-11-07T00:02:17", "ADP", "BUY", 5, 50.0, 250.0),
    ("d1", "2026-11-08", "CASH", "DEPOSIT", 0, 0.0, 1000.0),
], columns=COLUMNS)


def test_a_date_only_sale_after_its_timestamped_buy_is_realized():
    realized, per_sale = realized_pnl(LEDGER)
    assert realized == 50.0
    assert per_sale["s1"] == (50.0, 5.0, 100.0)


def test_net_pnl_is_equity_minus_contributed_capital():
    starting, held_value, held_cost = 50_000.0, 5 * 52.0, 250.0
    equity = calculate_cash(LEDGER, starting) + held_value
    realized, _ = realized_pnl(LEDGER)
    assert realized + (held_value - held_cost) == round(equity - (starting + 1000.0), 2)


def test_a_sale_with_no_recorded_purchase_is_skipped():
    ledger = pd.DataFrame([("s", "2026-01-02", "OLD", "SELL", 5, 10.0, 50.0)], columns=COLUMNS)
    assert realized_pnl(ledger) == (0.0, {})


def test_trim_and_add_count_like_sell_and_buy():
    ledger = pd.DataFrame([
        ("b", "2026-01-02T10:00:00", "X", "BUY", 10, 10.0, 100.0),
        ("a", "2026-01-03T10:00:00", "X", "ADD", 10, 20.0, 200.0),
        ("t", "2026-01-04T10:00:00", "X", "TRIM", 10, 25.0, 250.0),
    ], columns=COLUMNS)
    assert realized_pnl(ledger)[0] == 100.0
