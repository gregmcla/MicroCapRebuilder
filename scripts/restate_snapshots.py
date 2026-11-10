#!/usr/bin/env python3
"""Restate saved daily rows at each session's official close (session_rows).

Dry run by default: prints, per desk and date, the saved and recomputed equity, day P&L
and regular-session P&L, and every row it refuses, holds back or removes, with the
reason. Then two checks per desk: whether the first and last rows' equity move, and
whether day P&L adds up to the change in equity less deposits, saved and restated; and
the ten largest days in the restated history with the tickers that drove them. Nothing
is written.

    python3 scripts/restate_snapshots.py                 # every registered desk
    python3 scripts/restate_snapshots.py --portfolio max
    python3 scripts/restate_snapshots.py --portfolio max --apply

--apply writes, under the desk lock, only daily_snapshots.csv, after copying it to
daily_snapshots.<stamp>.prerestate.csv beside it. Refused and held-back rows keep their
saved figures.
"""

import argparse
import shutil
import sys
from datetime import datetime, timedelta

import pandas as pd

import session_rows

_SWINGS = 10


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
    carried = sum(1 for r in results if any("carried" in n for n in r.notes))
    split = sum(1 for r in results if any("split" in n for n in r.notes))
    print(f"\n{portfolio_id}: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
          + f"; {carried} with a carried close, {split} with a split-corrected close")
    for r in results:
        if r.status == "unchanged" and not verbose and not r.notes:
            continue
        if r.status in {"changed", "unchanged"}:
            s, n = r.saved, r.new
            notes = "; ".join(x for x in [*r.notes, r.reason] if x)
            print(f"  {r.date}  {'' if r.status == 'changed' else 'UNCHANGED '}equity {_money(s['total_equity'])} → "
                  f"{_money(n['total_equity'])} ({_diff(s['total_equity'], n['total_equity'])})  "
                  f"day P&L {_money(s['day_pnl'])} → {_money(n['day_pnl'])}  "
                  f"session P&L {_money(s['regular_session_pnl'])} → {_money(n['regular_session_pnl'])}"
                  + (f"  [{notes}]" if notes else ""))
        else:
            rebased = (f" (day P&L re-based on the previous row: {_money(r.saved['day_pnl'])} → "
                       f"{_money(r.new['day_pnl'])})") if r.new else ""
            print(f"  {r.date}  {r.status.upper()}: {r.reason}{rebased}")
    return counts


def chain(frame: pd.DataFrame, transactions: pd.DataFrame) -> dict:
    """First and last equity, and day P&L summed after the first row against the change in
    equity less deposits over the same span."""
    ledger = session_rows._ledger(transactions)
    days = [pd.Timestamp(str(d)[:10]).date() for d in frame["date"]]
    equity = pd.to_numeric(frame["total_equity"], errors="coerce")
    first, last = float(equity.iloc[0]), float(equity.iloc[-1])
    moved = session_rows._net_deposits(ledger, session_rows._cutoff(days[0]), session_rows._cutoff(days[-1]))
    summed = float(pd.to_numeric(frame["day_pnl"], errors="coerce").fillna(0).iloc[1:].sum())
    return {"first": first, "last": last, "sum": summed, "expected": last - first - moved}


def _moved(old: float, new: float) -> str:
    return "unchanged" if abs(old - new) < 0.005 else f"{new - old:+,.2f}"


def print_checks(saved: pd.DataFrame, new: pd.DataFrame, transactions: pd.DataFrame) -> None:
    a, b = chain(saved, transactions), chain(new, transactions)
    print(f"  CHECK first row equity {a['first']:,.2f} → {b['first']:,.2f} ({_moved(a['first'], b['first'])}); "
          f"last row equity {a['last']:,.2f} → {b['last']:,.2f} ({_moved(a['last'], b['last'])})")
    for label, c in (("saved", a), ("restated", b)):
        gap = c["sum"] - c["expected"]
        verdict = "adds up" if abs(gap) < 0.05 else f"off by {gap:+,.2f}"
        print(f"  CHECK {label}: day P&L sums to {c['sum']:,.2f}; equity change less deposits "
              f"{c['expected']:,.2f}; {verdict}")


def print_swings(new: pd.DataFrame, results: list, transactions: pd.DataFrame, starting: float) -> None:
    status = {r.date: r.status for r in results}
    days = [pd.Timestamp(str(d)[:10]).date() for d in new["date"]]
    pnl = pd.to_numeric(new["day_pnl"], errors="coerce").fillna(0)
    order = sorted(range(1, len(new)), key=lambda i: -abs(pnl.iloc[i]))[:_SWINGS]
    if not order:
        return
    ledger = session_rows._ledger(transactions)
    first, last = min(days[i - 1] for i in order), max(days[i] for i in order)
    calendar = session_rows.session_calendar(first - timedelta(days=10), last)
    prices = session_rows.Prices.load(ledger, first, last, calendar)
    print(f"  LARGEST {len(order)} days in the restated history:")
    for i in order:
        parts, why = session_rows.drivers(transactions, starting, days[i - 1], days[i], prices)
        kept = status.get(str(days[i]), "unchanged")
        tag = "" if kept in {"changed", "unchanged"} else f" (row {kept}, saved figures)"
        drove = (", ".join(f"{t} {v:+,.0f}" for t, v in parts[:4]) if parts is not None
                 else f"drivers unavailable: {why}")
        print(f"    {days[i]}  day P&L {pnl.iloc[i]:+,.2f} since {days[i - 1]}{tag}: {drove}")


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
    report(portfolio_id, results, verbose)
    print_checks(snapshots, new, transactions)
    print_swings(new, results, transactions, starting)
    if not apply:
        return
    if not session_rows.writes(results):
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
