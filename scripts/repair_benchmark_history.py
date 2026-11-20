#!/usr/bin/env python3
"""Repair corrupt benchmark_value history in daily_snapshots.csv.

Why (2026-07-23): `fetch_benchmark_value` used raw `yf.download`, bypassing
`cached_download`'s mismatched-ticker guard, so yfinance's habit of returning a
previously-downloaded frame wrote POSITION PRICES into the benchmark column
(exact matches on max: HCI@179.28, UNF@263.94, TS@53.80, KOP@43.09, CMPR@97.62).
It also fell back to an ETF an order of magnitude below the index (^GSPC 7407 vs
SPY 738). Result: 21-50% of rows corrupt on every desk, and every "vs benchmark"
number in the dashboard and digest computed off a series that mixes index levels,
ETF levels and random stock prices.

The forward fix is in `portfolio_state.fetch_benchmark_value`. This backfills the
damage from real historical closes.

SAFETY: `data/portfolios/**` is gitignored — these files have NO version history.
This script therefore refuses to write without a timestamped backup, and never
touches any column but `benchmark_value`.

Morning prints (2026-11-19): `fetch_benchmark_value` read a bars cache that
the 09:32 update filled mid-session, so the 12:00 and 16:15 rows kept the
morning level (MAX 2026-11-19: 7406.57 against a 7175.83 close, 3.2% off).
Most of that sits inside the default 2% tolerance, which was sized for wrong
instruments, not wrong times of day. `--max-drift 0.0005` restates every row
to its date's close.

Usage:
    python3 scripts/repair_benchmark_history.py --dry-run          # report only
    python3 scripts/repair_benchmark_history.py --portfolio max
    python3 scripts/repair_benchmark_history.py                    # all desks
    python3 scripts/repair_benchmark_history.py --max-drift 0.0005 --dry-run
"""
import argparse
import json
import math
import shutil
import sys
import warnings
from datetime import datetime, time
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

warnings.filterwarnings("ignore")

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
DATA_DIR = SCRIPT_DIR.parent / "data"

from price_sanity import MIN_PLAUSIBLE_INDEX_LEVEL  # noqa: E402


# A stored cell more than this far from the symbol's real close for that date is
# not a rounding artifact — it is a different instrument.
MAX_REFERENCE_DRIFT = 0.02

_ET = ZoneInfo("America/New_York")
_SESSION_CLOSE_ET = time(16, 0)


def is_implausible(value, symbol: str) -> bool:
    """True when this cell cannot be a level of `symbol` on scale alone.

    Cheap floor check, no network: catches stock prices (32.74, 179.28, 247.64)
    that leaked in via wrong-ticker frames. It does NOT catch a different INDEX
    at a similar order of magnitude (^RUT 2931 sitting in a ^GSPC series) — that
    needs `disagrees_with_reference`, which the repair uses as its real test.
    """
    try:
        f = float(value)
    except (TypeError, ValueError):
        return True
    # A blank CSV cell arrives from pandas as float NaN, and EVERY NaN
    # comparison is False — `nan < 1000` is False, so a naive floor check
    # silently passes exactly the empty cells it exists to catch.
    if math.isnan(f):
        return True
    return f < MIN_PLAUSIBLE_INDEX_LEVEL


def disagrees_with_reference(value, reference: Optional[float],
                             max_drift: float = MAX_REFERENCE_DRIFT) -> bool:
    """True when the stored cell disagrees with the symbol's real close.

    The authoritative test. Catches every corruption class at once — stock
    prices, fallback ETFs, and other indices — because it compares against what
    the configured symbol actually closed at on that date. `max_drift` is the
    tolerated fraction; a tight one also restates intraday levels to the close.
    """
    if reference is None or reference <= 0:
        return False                      # nothing to check against; leave it alone
    try:
        f = float(value)
    except (TypeError, ValueError):
        return True
    if math.isnan(f):          # blank cell; NaN comparisons are all False
        return True
    return abs(f / reference - 1.0) > max_drift


def _closes(symbol: str, start: str, end: str, now: Optional[datetime] = None):
    """Final daily closes for an index over [start, end], from the guarded path.

    Uncached, because the bars cache can hold a frame downloaded mid-session —
    the very fault this tool repairs. Today's bar is dropped before the 16:00
    ET close: it is a moving intraday level, not that date's close.
    """
    from price_layer import live_bars

    df = live_bars(symbol, period="1y", interval="1d", progress=False)
    if df is None or getattr(df, "empty", True):
        return None
    close = df["Close"]
    if hasattr(close, "columns"):
        close = close.iloc[:, 0]
    close = close.dropna()
    close.index = [str(i)[:10] for i in close.index]
    now_et = (now or datetime.now(_ET)).astimezone(_ET)
    if now_et.time() < _SESSION_CLOSE_ET:
        close = close[close.index != now_et.date().isoformat()]
    return close if len(close) else None


def repair_desk(portfolio_id: str, dry_run: bool = False,
                max_drift: float = MAX_REFERENCE_DRIFT) -> dict:
    """Repair one desk's benchmark column.

    The reference closes are fetched first, outside the desk lock. The
    snapshot file is then re-read, repaired, backed up and replaced under the
    lock (the full read-modify-write contract every book writer follows), so a
    snapshot written while the fetch ran is never lost.
    """
    import pandas as pd
    from pandas_compat import set_cell

    pdir = DATA_DIR / "portfolios" / portfolio_id
    snap_file = pdir / "daily_snapshots.csv"
    cfg_file = pdir / "config.json"
    if not snap_file.exists() or not cfg_file.exists():
        return {"portfolio_id": portfolio_id, "skipped": "missing files"}

    symbol = json.loads(cfg_file.read_text()).get("benchmark_symbol", "^RUT")
    df = pd.read_csv(snap_file)
    if "benchmark_value" not in df.columns or df.empty:
        return {"portfolio_id": portfolio_id, "skipped": "no benchmark column"}

    closes = _closes(symbol, df["date"].min(), df["date"].max())
    if closes is None:
        return {"portfolio_id": portfolio_id, "symbol": symbol, "rows": len(df),
                "corrupt": 0, "repaired": 0, "unrepairable": 0,
                "skipped": f"no history for {symbol}"}

    dates = list(closes.index)

    def reference_for(d: str) -> Optional[float]:
        prior = [x for x in dates if x <= d]
        return float(closes.loc[prior[-1]]) if prior else None

    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        df = pd.read_csv(snap_file)
        result = {"portfolio_id": portfolio_id, "symbol": symbol,
                  "rows": len(df), "corrupt": 0, "repaired": 0, "unrepairable": 0}

        # Check EVERY row against the symbol's real close, not just the ones that
        # fail the scale floor — the first pass of this repair missed ^RUT/^MID
        # levels sitting in ^GSPC series precisely because it only used the floor.
        fixed = missed = corrupt = 0
        for i in range(len(df)):
            d = str(df.at[i, "date"])[:10]
            v = df.at[i, "benchmark_value"]
            ref = reference_for(d)
            if not (is_implausible(v, symbol) or disagrees_with_reference(v, ref, max_drift)):
                continue
            corrupt += 1
            if ref is None:
                missed += 1
                continue
            set_cell(df, i, "benchmark_value", round(ref, 2))
            fixed += 1

        result["corrupt"] = corrupt
        result["repaired"] = fixed
        result["unrepairable"] = missed

        if not dry_run and fixed:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = snap_file.with_name(f"daily_snapshots.{stamp}.prerepair.csv")
            shutil.copy2(snap_file, backup)          # no git history — back up first
            tmp = snap_file.with_suffix(".csv.tmp")
            df.to_csv(tmp, index=False)
            tmp.replace(snap_file)
            result["backup"] = backup.name
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--portfolio", help="one desk (default: all)")
    ap.add_argument("--dry-run", action="store_true", help="report without writing")
    ap.add_argument("--max-drift", type=float, default=MAX_REFERENCE_DRIFT,
                    help="tolerated fraction from the date's close before a cell is "
                         f"restated (default {MAX_REFERENCE_DRIFT}; 0.0005 restates "
                         "intraday levels)")
    args = ap.parse_args()
    if not 0 <= args.max_drift < 1:
        ap.error("--max-drift must be a fraction in [0, 1)")

    if args.portfolio:
        ids = [args.portfolio]
    else:
        ids = sorted(p.name for p in (DATA_DIR / "portfolios").iterdir() if p.is_dir())

    print(f"max drift {args.max_drift:g}{' (dry run)' if args.dry_run else ''}")
    print(f"{'desk':<30}{'symbol':<8}{'rows':>6}{'corrupt':>9}{'repaired':>10}{'left':>6}  backup")
    total_c = total_r = 0
    for pid in ids:
        r = repair_desk(pid, dry_run=args.dry_run, max_drift=args.max_drift)
        if r.get("skipped"):
            print(f"{pid:<30}{'-':<8}{'-':>6}{'-':>9}{'-':>10}{'-':>6}  SKIP: {r['skipped']}")
            continue
        total_c += r["corrupt"]
        total_r += r["repaired"]
        print(f"{pid:<30}{r['symbol']:<8}{r['rows']:>6}{r['corrupt']:>9}"
              f"{r['repaired']:>10}{r['unrepairable']:>6}  {r.get('backup', '-')}")
    mode = "WOULD REPAIR" if args.dry_run else "REPAIRED"
    print(f"\n{mode}: {total_r} of {total_c} corrupt cells across {len(ids)} desks")
    if args.dry_run:
        print("Re-run without --dry-run to write (a timestamped backup is taken first).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
