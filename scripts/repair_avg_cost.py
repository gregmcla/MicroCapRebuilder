#!/usr/bin/env python3
"""Restate each open position's average cost from the ledger.

Why (2026-11-28): averaging into a position stored ``round(new_cost, 2)`` as
``avg_cost_basis``. Net P&L is ledger-realized (``ledger_pnl``) plus the
positions file's ``unrealized_pnl``, so it drifted from equity minus starting
capital and deposits by shares x the rounding error. The v61 post-deploy check
found MAX at -$8.47 (ANT, 5,370 x $93.66 stored against a $93.6584 ledger
average) and Quiet Strength at +$1.20 (HAYW, 315 x $16.48). Cash matched the
ledger to the cent on every desk; only the stored average was off.

The forward fix is in ``portfolio_state.update_position``. This restates the
positions already written.

Each open position's cost is the ledger replayed in file order with average
cost, the same replay ``ledger_pnl.realized_pnl`` measures sales against. A
position is restated when shares x (stored - ledger average) is a cent or more.

SAFETY: ``data/portfolios/**`` is gitignored, so these files have no version
history. Dry run by default; ``--apply`` takes the desk lock, re-reads both
files, backs ``positions.csv`` up beside itself, and changes only
``avg_cost_basis``, ``unrealized_pnl`` and ``unrealized_pnl_pct``. Every other
cell is written back as the text it was read as. A desk whose ledger shares do
not match its positions file is refused and left untouched.

Usage:
    python3 scripts/repair_avg_cost.py                      # dry run, all desks
    python3 scripts/repair_avg_cost.py --portfolio max      # dry run, one desk
    python3 scripts/repair_avg_cost.py --apply              # write (backup first)
"""
import argparse
import csv
import math
import shutil
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import data_files  # noqa: E402

# Restate only when the dollar gap rounds to at least a cent. A first buy stores
# the fill price while the ledger stores shares x price to the cent, so sub-cent
# differences are the ledger's own rounding, not this bug.
MIN_GAP = 0.005
# Shares are whole; anything further apart than float noise is a real mismatch.
SHARE_TOLERANCE = 1e-6

_DERIVED = ("avg_cost_basis", "unrealized_pnl", "unrealized_pnl_pct")


def _float(text) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return math.nan


def _read_positions(path: Path) -> tuple[list, list]:
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def _ledger_holdings(transactions_file: Path) -> dict:
    import pandas as pd
    from ledger_pnl import open_holdings

    if not transactions_file.exists():
        return {}
    return open_holdings(pd.read_csv(transactions_file))


def plan_desk(portfolio_id: str) -> dict:
    """What a repair would change on one desk. Reads only."""
    positions_file = data_files.get_positions_file(portfolio_id)
    transactions_file = data_files.get_transactions_file(portfolio_id)
    result = {"portfolio_id": portfolio_id, "changes": [], "mismatches": []}
    if not positions_file.exists():
        result["skipped"] = "no positions.csv"
        return result

    fields, rows = _read_positions(positions_file)
    missing = [c for c in ("ticker", "shares", "avg_cost_basis") if c not in fields]
    if missing:
        result["refused"] = f"positions.csv has no {', '.join(missing)} column"
        return result
    holdings = _ledger_holdings(transactions_file)
    result["fields"], result["rows"] = fields, rows

    held = {}
    for row in rows:
        ticker = row["ticker"]
        if ticker in held:
            result["refused"] = f"{ticker} appears on more than one row of positions.csv"
            return result
        held[ticker] = _float(row["shares"])
    for ticker in sorted(set(held) | set(holdings)):
        file_shares = held.get(ticker, 0.0)
        ledger_shares = holdings.get(ticker, (0.0, 0.0))[0]
        if math.isnan(file_shares) or abs(file_shares - ledger_shares) > SHARE_TOLERANCE:
            result["mismatches"].append((ticker, file_shares, ledger_shares))
    if result["mismatches"]:
        result["refused"] = "ledger shares do not match positions.csv"
        return result

    for i, row in enumerate(rows):
        ticker = row["ticker"]
        if ticker not in holdings:      # a zero-share row the ledger also holds none of
            continue
        shares, cost = holdings[ticker]
        ledger_avg = cost / shares
        stored = _float(row["avg_cost_basis"])
        # Net P&L moves by +gap when the stored cost is replaced by the ledger's.
        gap = shares * stored - cost
        if not math.isnan(gap) and abs(gap) < MIN_GAP:
            continue
        price = _float(row.get("current_price"))
        change = {"row": i, "ticker": ticker, "shares": shares, "stored": stored,
                  "ledger_avg": ledger_avg, "gap": gap,
                  "avg_cost_basis": repr(ledger_avg)}
        if not math.isnan(price):
            unrealized = shares * price - cost
            change["unrealized_pnl"] = repr(round(unrealized, 2))
            change["unrealized_pnl_pct"] = repr(round(unrealized / cost * 100, 2) if cost > 0 else 0.0)
        result["changes"].append(change)
    return result


def _write(positions_file: Path, fields: list, rows: list) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = positions_file.with_name(f"positions.{stamp}.prerepair.csv")
    shutil.copy2(positions_file, backup)          # no git history: back up first
    tmp = positions_file.with_name(positions_file.name + ".tmp")
    try:
        with open(tmp, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(positions_file)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return backup


def repair_desk(portfolio_id: str, apply: bool = False) -> dict:
    """Plan one desk's repair and, with ``apply``, write it under the desk lock.

    The apply re-reads both files inside the lock (the full read-modify-write
    contract every book writer follows), so a trade written since the dry run
    is measured, not overwritten.
    """
    if not apply:
        return plan_desk(portfolio_id)

    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        result = plan_desk(portfolio_id)
        if result.get("skipped") or result.get("refused") or not result["changes"]:
            return result
        rows = result["rows"]
        for change in result["changes"]:
            row = rows[change["row"]]
            for col in _DERIVED:
                if col in change and col in row:
                    row[col] = change[col]
        positions_file = data_files.get_positions_file(portfolio_id)
        result["backup"] = _write(positions_file, result["fields"], rows).name
    return result


def _desk_ids() -> list:
    root = data_files.PORTFOLIOS_DIR
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--portfolio", help="one desk (default: all)")
    ap.add_argument("--apply", action="store_true",
                    help="write the restated costs (default is a dry run)")
    args = ap.parse_args(argv)

    ids = [args.portfolio] if args.portfolio else _desk_ids()
    print("APPLY" if args.apply else "DRY RUN (nothing is written; --apply to write)")
    refused = restated = 0
    total_gap = 0.0
    for pid in ids:
        r = repair_desk(pid, apply=args.apply)
        if r.get("skipped"):
            print(f"{pid}: SKIP, {r['skipped']}")
            continue
        if r.get("refused"):
            refused += 1
            print(f"{pid}: REFUSED, {r['refused']}")
            for ticker, file_shares, ledger_shares in r["mismatches"]:
                print(f"    {ticker:<8} positions.csv {file_shares:g} shares, ledger {ledger_shares:g}")
            continue
        if not r["changes"]:
            print(f"{pid}: ok, every average cost matches the ledger")
            continue
        print(f"{pid}: {len(r['changes'])} position(s) {'restated' if args.apply else 'to restate'}"
              + (f", backup {r['backup']}" if r.get("backup") else ""))
        for c in r["changes"]:
            restated += 1
            if not math.isnan(c["gap"]):
                total_gap += c["gap"]
            print(f"    {c['ticker']:<8} {c['shares']:>10g} sh  stored {c['stored']:.6f}"
                  f"  ledger {c['ledger_avg']:.6f}  Net P&L moves {c['gap']:+,.2f}")
    verb = "RESTATED" if args.apply else "WOULD RESTATE"
    print(f"\n{verb}: {restated} position(s) across {len(ids)} desk(s), "
          f"Net P&L moves {total_gap:+,.2f} in all; {refused} desk(s) refused")
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
