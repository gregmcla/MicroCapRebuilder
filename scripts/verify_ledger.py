#!/usr/bin/env python3
"""
Ledger↔positions reconciliation check.

Replays each portfolio's transactions.csv (BUY adds shares, SELL removes)
and diffs the derived holdings against positions.csv. Any divergence means
the books are corrupted — a position table that can't be reproduced from
the ledger has no defensible value.

Born from the 2026-06-29 double-execute incident: a lost positions.csv
update let a second execute re-sell six positions, inflating cash by
$143,378.66 for six days with nothing noticing. This check makes that
class of corruption visible the same day.

Usage:
    python3 scripts/verify_ledger.py             # all portfolios
    python3 scripts/verify_ledger.py --portfolio max
Exit code 0 = all reconcile, 1 = divergence found (cron-friendly).
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


# Same action vocabulary as portfolio_state.calculate_cash: ADD is a buy and
# TRIM a sale. Replaying only BUY/SELL would report a false divergence for any
# book the cash ledger treats as consistent.
_ADDS_SHARES = {"BUY", "ADD"}
_REMOVES_SHARES = {"SELL", "TRIM"}


def derive_holdings(tx: pd.DataFrame) -> dict:
    """Replay the ledger into {ticker: shares}, dropping zeroed positions."""
    derived: dict[str, int] = {}
    for _, row in tx.iterrows():
        action = row["action"]
        delta = 1 if action in _ADDS_SHARES else -1 if action in _REMOVES_SHARES else 0
        if delta:
            t = row["ticker"]
            derived[t] = derived.get(t, 0) + delta * int(row["shares"])
    return {t: s for t, s in derived.items() if s != 0}


def verify_portfolio(pid: str) -> list[str]:
    """Return a list of human-readable divergences (empty = reconciles)."""
    base = DATA_DIR / "portfolios" / pid
    tx_path = base / "transactions.csv"
    pos_path = base / "positions.csv"
    if not tx_path.exists():
        # A newly-created/incubating desk has no transaction ledger until its
        # first fill.  That is a truthful zero-trade state when positions.csv
        # is also absent or contains no holdings.  A non-empty book without a
        # ledger is still corruption and must fail loudly.
        if not pos_path.exists():
            return []
        try:
            positions = pd.read_csv(pos_path)
        except (OSError, pd.errors.EmptyDataError) as exc:
            return [f"{pid}: positions.csv unreadable while transactions.csv is missing ({exc})"]
        if positions.empty:
            return []
        return [f"{pid}: transactions.csv missing for non-empty positions.csv"]

    derived = derive_holdings(pd.read_csv(tx_path))
    if pos_path.exists():
        pos = pd.read_csv(pos_path)
        actual = dict(zip(pos["ticker"], pos["shares"].astype(int)))
    else:
        actual = {}

    problems = []
    for t, s in derived.items():
        if s < 0:
            problems.append(f"{pid}: {t} ledger-derived shares NEGATIVE ({s}) — phantom sell in ledger")
        elif t not in actual:
            problems.append(f"{pid}: {t} in ledger ({s} shares) but missing from positions.csv")
        elif actual[t] != s:
            problems.append(f"{pid}: {t} ledger says {s} shares, positions.csv says {actual[t]}")
    for t, s in actual.items():
        if t not in derived:
            problems.append(f"{pid}: {t} in positions.csv ({s} shares) but not derivable from ledger")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile ledgers against position tables")
    parser.add_argument("--portfolio", default=None, help="Single portfolio ID (default: all)")
    args = parser.parse_args()

    if args.portfolio:
        pids = [args.portfolio]
    else:
        registry = json.load(open(DATA_DIR / "portfolios.json"))
        pids = list(registry["portfolios"])

    all_problems = []
    for pid in pids:
        problems = verify_portfolio(pid)
        status = "✅ reconciles" if not problems else f"❌ {len(problems)} divergence(s)"
        print(f"{pid:<32} {status}")
        for p in problems:
            print(f"    {p}")
        all_problems.extend(problems)

    if all_problems:
        print(f"\n❌ {len(all_problems)} divergence(s) — the books cannot be reproduced from the ledger.")
        return 1
    print("\n✅ All portfolios reconcile: positions are pure derived state of the ledger.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
