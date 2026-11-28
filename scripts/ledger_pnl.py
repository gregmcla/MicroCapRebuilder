#!/usr/bin/env python3
"""Realized P&L from the ledger, replayed in the order it was written.

The ledger is append-only, so its row order is the order things happened. Sorting it
by the date text is wrong: Close Every Position and `mcr correct` write date-only rows
("2026-11-06"), which sort ahead of that day's timestamped rows ("2026-11-06T13:22:39").
A sale then meets no holding and its P&L is dropped. On MAX that left Net P&L $73.86
above equity minus starting capital (TTC, ORLY, PODD and EVRG, 2026-11-06).

Average cost per ticker; BUY and ADD add shares, SELL and TRIM remove them. A sale with
no recorded purchase has no cost to measure against and is skipped.
"""

import pandas as pd

_BUYS = {"BUY", "ADD"}
_SELLS = {"SELL", "TRIM"}


def _replay(transactions: pd.DataFrame) -> tuple[float, dict, dict]:
    """``(realized, per_sale, holdings)`` from one pass over the ledger in file order.

    ``holdings`` maps ticker to ``(shares, total cost)`` after the last row.
    """
    realized = 0.0
    per_sale: dict = {}
    holdings: dict = {}  # ticker -> (shares, total cost)
    if transactions is None or transactions.empty or "action" not in transactions.columns:
        return 0.0, per_sale, holdings
    for _, tx in transactions.iterrows():
        ticker = str(tx.get("ticker", ""))
        action = str(tx.get("action", ""))
        shares = float(tx.get("shares", 0) or 0)
        total = float(tx.get("total_value", 0) or 0)
        if action in _BUYS and shares > 0:
            held, cost = holdings.get(ticker, (0.0, 0.0))
            holdings[ticker] = (held + shares, cost + total)
        elif action in _SELLS and shares > 0:
            held, cost = holdings.get(ticker, (0.0, 0.0))
            if held <= 0:
                continue
            average = cost / held
            sold_cost = average * shares
            pnl = total - sold_cost
            realized += pnl
            holdings[ticker] = (max(0.0, held - shares), max(0.0, cost - sold_cost))
            tid = str(tx.get("transaction_id", "") or "")
            if tid:
                pct = (pnl / sold_cost) * 100 if sold_cost > 0 else 0.0
                per_sale[tid] = (round(pnl, 2), round(pct, 2), round(average, 2))
    return realized, per_sale, holdings


def realized_pnl(transactions: pd.DataFrame) -> tuple[float, dict]:
    """``(realized, {transaction_id: (pnl, pnl_pct, average_entry)})`` for every sale."""
    realized, per_sale, _holdings = _replay(transactions)
    return round(realized, 2), per_sale


def open_holdings(transactions: pd.DataFrame) -> dict:
    """``{ticker: (shares, total cost)}`` still held after the ledger, average cost.

    The same replay as ``realized_pnl``, so a position's cost here is exactly the
    cost that Net P&L's realized half has already measured its sales against.
    """
    _realized, _per_sale, holdings = _replay(transactions)
    return {t: (sh, cost) for t, (sh, cost) in holdings.items() if sh > 0}
