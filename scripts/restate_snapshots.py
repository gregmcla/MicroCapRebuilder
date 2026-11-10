#!/usr/bin/env python3
"""Restate saved daily rows at each session's official close (session_rows).

Dry run by default: prints, per desk and date, the saved and recomputed equity, day P&L
and regular-session P&L, and every row it refuses or removes, with the reason. Nothing
is written.

    python3 scripts/restate_snapshots.py                 # every registered desk
    python3 scripts/restate_snapshots.py --portfolio max
    python3 scripts/restate_snapshots.py --portfolio max --apply

--apply writes, under the desk lock, only daily_snapshots.csv, after copying it to
daily_snapshots.<stamp>.prerestate.csv beside it. Refused rows are left as saved.
"""

import argparse
import shutil
import sys
from datetime import datetime

import session_rows


def _money(value) -> str:
    return "—" if value is None else f"{value:,.2f}"


def _diff(old, new) -> str:
    if old is None or new is None:
        return "" if old is None and new is None else "(new)" if old is None else "(blank)"
    return f"{new - old:+,.2f}"


def report(portfolio_id: str, results: list, verbose: bool) -> dict:
    counts = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    print(f"\n{portfolio_id}: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    for r in results:
        if r.status == "unchanged" and not verbose:
            continue
        if r.status == "changed":
            s, n = r.saved, r.new
            print(f"  {r.date}  equity {_money(s['total_equity'])} → {_money(n['total_equity'])} "
                  f"({_diff(s['total_equity'], n['total_equity'])})  "
                  f"day P&L {_money(s['day_pnl'])} → {_money(n['day_pnl'])}  "
                  f"session P&L {_money(s['regular_session_pnl'])} → {_money(n['regular_session_pnl'])}"
                  + (f"  [{r.reason}]" if r.reason else ""))
        else:
            rebased = (f" (day P&L re-based on the previous row: {_money(r.saved['day_pnl'])} → "
                       f"{_money(r.new['day_pnl'])})") if r.new else ""
            print(f"  {r.date}  {r.status.upper()}: {r.reason}{rebased}")
    return counts


def restate_desk(portfolio_id: str, apply: bool, verbose: bool) -> int:
    """A dry run only reads, so it takes no lock and can run against read-only books."""
    if not apply:
        _restate(portfolio_id, False, verbose)
        return 0
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        _restate(portfolio_id, True, verbose)
    return 0


def _restate(portfolio_id: str, apply: bool, verbose: bool) -> None:
    path, snapshots, transactions, starting = session_rows._read_book(portfolio_id)
    if snapshots.empty:
        print(f"\n{portfolio_id}: no saved rows")
        return
    new, results = session_rows.restate(snapshots, transactions, starting)
    counts = report(portfolio_id, results, verbose)
    if not apply:
        return
    if not counts.get("changed") and not counts.get("removed") and not any(r.new for r in results if r.status in {"refused", "pending"}):
        print("  nothing to write")
        return
    backup = path.with_name(f"{path.stem}.{datetime.now():%Y%m%d_%H%M%S}.prerestate.csv")
    shutil.copy2(path, backup)
    session_rows._write_atomic(new[snapshots.columns.union(new.columns, sort=False)], path)
    print(f"  wrote {path.name}; original kept as {backup.name}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--portfolio", action="append", help="desk id (repeatable; default every registered desk)")
    parser.add_argument("--apply", action="store_true", help="write the restated rows (default: dry run)")
    parser.add_argument("--verbose", action="store_true", help="also list rows that would not change")
    args = parser.parse_args(argv)
    if args.portfolio:
        desks = args.portfolio
    else:
        from portfolio_registry import list_portfolios
        desks = [p.id for p in list_portfolios(active_only=False)]
    print("APPLYING" if args.apply else "DRY RUN (nothing is written; --apply writes)")
    for desk in desks:
        restate_desk(desk, args.apply, args.verbose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
