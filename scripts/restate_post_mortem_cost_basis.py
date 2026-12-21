#!/usr/bin/env python3
"""Restate post_mortems.csv with the corrected cost basis and days held.

Before the fix, a post-mortem's entry price was the average of EVERY buy the
ticker ever had, so a re-entry sell was costed against earlier round trips that
had already closed, and days held counted from the last buy. The correct basis
is the running average cost of the shares held at the sale, and days held run
from the first buy of that open episode (unified_analysis.sell_cost_bases).

Dry-run by default: prints, per desk, how many post-mortems match the ledger,
how many are re-entry sells and how many would change. ``--apply`` rewrites each
changed desk's post_mortems.csv atomically and keeps the original beside it as
``post_mortems.csv.pre-costbasis-<timestamp>``.

Only four columns change, and only on rows whose values change: entry_price,
pnl, pnl_pct, holding_days. The text columns (summary, what_worked, what_failed,
pattern_tags, recommendation) were written from the old numbers and are NOT
regenerated. No row is added or removed.

    python3 scripts/restate_post_mortem_cost_basis.py --data-dir data
    python3 scripts/restate_post_mortem_cost_basis.py --data-dir data --portfolio max --apply

Run --apply while no execute is in progress for the desk: post-mortems are
appended without a lock, so a write that lands between the read and the replace
would be lost.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

ENTRY_TOLERANCE = 0.005     # dollars: below half a cent is float noise, not a restatement
MATERIAL_PTS = 0.5          # reported buckets, in percentage points
LARGE_PTS = 2.0
CHANGED_COLUMNS = ("entry_price", "pnl", "pnl_pct", "holding_days")


def _days_between(start, end) -> int:
    return int((pd.to_datetime(end) - pd.to_datetime(start)).days)


def _fmt_float(value: float) -> str:
    return repr(float(value))


def _restated_values(pm_row: dict, sell_row: dict, basis: dict) -> dict:
    """The four restated columns for one post-mortem, as the analyzer computes them."""
    entry = float(basis["avg_cost"])
    exit_price = float(pm_row["exit_price"])
    shares = float(sell_row["shares"])
    pnl = (exit_price - entry) * shares
    pnl_pct = ((exit_price - entry) / entry) * 100
    return {
        "entry_price": entry,
        "pnl": round(pnl, 2),
        "pnl_pct": round(pnl_pct, 2),
        "holding_days": _days_between(basis["episode_start"], sell_row["date"]),
    }


def _changed(pm_row: dict, new: dict) -> bool:
    try:
        return (
            abs(float(pm_row["entry_price"]) - new["entry_price"]) > ENTRY_TOLERANCE
            or abs(float(pm_row["pnl"]) - new["pnl"]) >= 0.01
            or abs(float(pm_row["pnl_pct"]) - new["pnl_pct"]) >= 0.01
            or int(float(pm_row["holding_days"])) != new["holding_days"]
        )
    except (TypeError, ValueError):
        return False


def _classify(pm_row: dict, basis: dict, ticker_ledger: list[dict], sell_row: dict) -> str:
    """Best explanation for why a row changes, from the ledger alone."""
    if basis["prior_closed"] > 0:
        return "re-entry (earlier round trip leaked into the old average)"
    stored = float(pm_row["entry_price"])
    last_buy_price = float(basis["last_buy"]["price"])
    if abs(stored - last_buy_price) <= ENTRY_TOLERANCE:
        return "old last-buy price (written before the average-cost fix)"
    sell_id = str(sell_row.get("transaction_id"))
    seen_sell = False
    later_buys = False
    for r in ticker_ledger:
        if str(r.get("transaction_id")) == sell_id:
            seen_sell = True
            continue
        if seen_sell and str(r.get("action")).upper() in ("BUY", "ADD"):
            later_buys = True
    if later_buys:
        return "buys written after this sale were averaged in"
    if basis["oversold"]:
        return "ledger sold more than it held (basis approximate)"
    return "unexplained from the ledger"


def restate_desk(portfolio_dir: Path) -> dict:
    """Compute one desk's restatement. Returns counts, examples and the new rows."""
    tx_file = portfolio_dir / "transactions.csv"
    pm_file = portfolio_dir / "post_mortems.csv"
    if not tx_file.exists() or not pm_file.exists():
        return {"skipped": "missing transactions.csv or post_mortems.csv"}
    from unified_analysis import sell_cost_bases

    ledger = pd.read_csv(tx_file)
    bases = sell_cost_bases(ledger)
    sells = {str(r["transaction_id"]): r for r in ledger.to_dict("records")
             if str(r.get("action")).upper() in ("SELL", "TRIM")}
    by_ticker: dict[str, list[dict]] = {}
    for r in ledger.to_dict("records"):
        by_ticker.setdefault(r.get("ticker"), []).append(r)

    with open(pm_file, newline="") as fh:
        rows = list(csv.DictReader(fh))
        fieldnames = list(rows[0].keys()) if rows else []

    out = {"total": len(rows), "matched": 0, "reentry": 0, "exit_mismatch": 0,
           "changed": 0, "over_half": 0, "over_two": 0, "flips": 0,
           "reasons": {}, "examples": [], "updates": {}, "fieldnames": fieldnames}
    for idx, row in enumerate(rows):
        tx_id = str(row.get("transaction_id"))
        sell_row, basis = sells.get(tx_id), bases.get(tx_id)
        if sell_row is None or basis is None:
            continue
        out["matched"] += 1
        if basis["prior_closed"] > 0:
            out["reentry"] += 1
        if abs(float(row["exit_price"]) - float(sell_row["price"])) > ENTRY_TOLERANCE:
            out["exit_mismatch"] += 1   # the ledger row was edited since: leave it alone
            continue
        new = _restated_values(row, sell_row, basis)
        if not _changed(row, new):
            continue
        old_pct, old_pnl = float(row["pnl_pct"]), float(row["pnl"])
        delta = abs(new["pnl_pct"] - old_pct)
        out["changed"] += 1
        out["over_half"] += delta > MATERIAL_PTS
        out["over_two"] += delta > LARGE_PTS
        flip = (old_pnl > 0) != (new["pnl"] > 0)
        out["flips"] += flip
        reason = _classify(row, basis, by_ticker.get(row["ticker"], []), sell_row)
        out["reasons"][reason] = out["reasons"].get(reason, 0) + 1
        out["updates"][idx] = new
        out["examples"].append({
            "ticker": row["ticker"], "close_date": str(row["close_date"])[:10],
            "old": (old_pct, old_pnl, row["holding_days"]),
            "new": (new["pnl_pct"], new["pnl"], new["holding_days"]),
            "flip": flip, "delta": delta, "reason": reason,
        })
    out["examples"].sort(key=lambda e: (not e["flip"], -e["delta"]))
    out["rows"] = rows
    return out


def _atomic_write_rows(target: Path, fieldnames: list[str], rows: list[dict]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="") as fh:
            fh.write(buf.getvalue())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def apply_desk(portfolio_dir: Path, result: dict, stamp: str) -> Path:
    """Keep the original beside the file, then replace it with the restated rows."""
    pm_file = portfolio_dir / "post_mortems.csv"
    backup = pm_file.with_name(f"{pm_file.name}.pre-costbasis-{stamp}")
    shutil.copy2(pm_file, backup)
    rows = result["rows"]
    for idx, new in result["updates"].items():
        rows[idx]["entry_price"] = _fmt_float(new["entry_price"])
        rows[idx]["pnl"] = _fmt_float(new["pnl"])
        rows[idx]["pnl_pct"] = _fmt_float(new["pnl_pct"])
        rows[idx]["holding_days"] = str(new["holding_days"])
    _atomic_write_rows(pm_file, result["fieldnames"], rows)
    return backup


def _desk_dirs(data_dir: Path, portfolio: str | None) -> list[Path]:
    root = data_dir / "portfolios"
    if portfolio:
        return [root / portfolio]
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", required=True, type=Path,
                        help="data root that holds portfolios/<id>/")
    parser.add_argument("--portfolio", help="restate only this desk")
    parser.add_argument("--apply", action="store_true",
                        help="rewrite post_mortems.csv (default is a dry run)")
    parser.add_argument("--examples", type=int, default=5, help="examples shown per desk")
    args = parser.parse_args(argv)

    desks = _desk_dirs(args.data_dir, args.portfolio)
    if args.portfolio and not desks[0].is_dir():
        print(f"no such desk: {desks[0]}", file=sys.stderr)
        return 2
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    print(("APPLY" if args.apply else "DRY RUN") + f" — {len(desks)} desk(s) under {args.data_dir}\n")
    totals = {"matched": 0, "reentry": 0, "changed": 0, "over_half": 0, "over_two": 0, "flips": 0}
    for desk in desks:
        res = restate_desk(desk)
        if "skipped" in res:
            print(f"{desk.name}: skipped ({res['skipped']})")
            continue
        print(f"{desk.name}: {res['total']} post-mortems, {res['matched']} matched to the ledger, "
              f"{res['reentry']} re-entry sells, {res['changed']} would change "
              f"({res['over_half']} >0.5pt, {res['over_two']} >2pt, {res['flips']} win/loss flips)"
              + (f", {res['exit_mismatch']} left alone (exit price differs from the ledger)"
                 if res["exit_mismatch"] else ""))
        for reason, n in sorted(res["reasons"].items(), key=lambda kv: -kv[1]):
            print(f"    {n:4d}  {reason}")
        for ex in res["examples"][:args.examples]:
            print(f"    {ex['ticker']:6} {ex['close_date']}  "
                  f"{ex['old'][0]:+.2f}% ${ex['old'][1]:+,.2f} {ex['old'][2]}d  →  "
                  f"{ex['new'][0]:+.2f}% ${ex['new'][1]:+,.2f} {ex['new'][2]}d"
                  f"{'  WIN/LOSS FLIP' if ex['flip'] else ''}  [{ex['reason']}]")
        for key in totals:
            totals[key] += res[key]
        if args.apply and res["changed"]:
            backup = apply_desk(desk, res, stamp)
            print(f"    wrote {desk / 'post_mortems.csv'} ({res['changed']} rows); original kept at {backup}")
        print()
    print(f"TOTAL: {totals['matched']} matched, {totals['reentry']} re-entry sells, "
          f"{totals['changed']} {'changed' if args.apply else 'would change'} "
          f"({totals['over_half']} >0.5pt, {totals['over_two']} >2pt, {totals['flips']} flips)")
    if not args.apply:
        print("Dry run: nothing was written. Re-run with --apply to restate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
