#!/usr/bin/env python3
"""Backfill benchmark bars (^GSPC, SPY, each desk's benchmark) into the bar store.

What-if grading needs the desk's benchmark in the store. ^GSPC never had a bar
there, and SPY/QQQ stopped on 2026-10-23, so every counterfactual outcome was
written as MISSING_BENCHMARK_BARS. The nightly ingest now always includes the
benchmarks (`ingest_daily.benchmark_symbols()`); this script seeds the history
once, ahead of the first grading run.

Read-only by default. Without ``--apply`` it prints, per symbol, what the store
holds and what an apply would fetch, and makes no network call and no write.
``--apply`` fetches through the price layer (the one allowed Yahoo path), then
writes through ``market_store.write_bars`` (the store's own write seam: upsert by
ticker and date, under its write lock). It never touches the store's files
directly.

Basis safety. A symbol that already has bars is re-fetched over its WHOLE stored
span (or ``--since``, whichever is earlier), the way the ingest heals a rebased
ticker: adjusted closes shift when a dividend goes ex, so writing only the new
tail would leave old rows on a different basis. The fetch is refused for a
symbol when its closes disagree with the stored tail beyond what a rebase
explains, when it does not reach back to the start asked for, or when it holds
no usable closes. A refused symbol is reported and left untouched; the others
still apply.

``--apply`` takes the shared ingest lock and exits 75 if the nightly ingest
holds it, so the two never interleave their writes.
"""
import argparse
import datetime as dt
import logging
import sys
from typing import Optional

import pandas as pd

import market_store as ms
from corporate_actions import detect_adjustment

logger = logging.getLogger(__name__)

#: Earliest bar the grader needs: the first cohort decision date on the server.
DEFAULT_SINCE = dt.date(2026, 7, 31)
#: Trailing stored bars compared with the fresh fetch (mirrors the nightly ingest).
_OVERLAP_BARS = 5
#: A fetch may start a few calendar days after the date asked for (weekends,
#: holidays); a later start than this means Yahoo did not reach back far enough.
_START_SLACK_DAYS = 7


def _parse_date(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def default_symbols() -> list:
    """SPY plus every active desk's benchmark, as the nightly ingest resolves them."""
    from ingest_daily import benchmark_symbols
    return benchmark_symbols()


def plan_symbol(symbol: str, since: dt.date) -> dict:
    """What the store holds for ``symbol`` and the window an apply would fetch.

    Pure local read: no network, no write.
    """
    cov = ms.coverage(tickers=[symbol])
    if cov.empty:
        return {"symbol": symbol, "stored_bars": 0, "stored_first": None,
                "stored_last": None, "fetch_start": since}
    row = cov.iloc[0]
    first = pd.Timestamp(row["first_date"]).date()
    return {
        "symbol": symbol,
        "stored_bars": int(row["n_bars"]),
        "stored_first": first,
        "stored_last": pd.Timestamp(row["last_date"]).date(),
        "fetch_start": min(first, since),
    }


def _default_fetch(symbol: str, **kwargs):
    from price_layer import daily_bars
    return daily_bars(symbol, **kwargs)


def _validate_fresh(symbol: str, fresh: pd.DataFrame, plan: dict) -> Optional[str]:
    """Why ``fresh`` must not be written, or None when it is safe to apply."""
    if fresh.empty:
        return "the fetch returned no bars"
    closes = pd.to_numeric(fresh["close"], errors="coerce")
    adjusted = pd.to_numeric(fresh["adj_close"], errors="coerce")
    usable = closes.gt(0) & adjusted.gt(0)
    if not usable.all():
        return f"{int((~usable).sum())} fetched bar(s) have a missing or non-positive close"
    first_fetched = pd.Timestamp(fresh["date"].min()).date()
    if first_fetched > plan["fetch_start"] + dt.timedelta(days=_START_SLACK_DAYS):
        return (f"the fetch starts {first_fetched}, after the {plan['fetch_start']} it was "
                f"asked to reach back to")
    if plan["stored_bars"]:
        stored = ms.read_bars(tickers=[symbol], columns=["date", "close"]).sort_values("date")
        verdict = detect_adjustment(stored.tail(_OVERLAP_BARS)[["date", "close"]],
                                    fresh[["date", "close"]])
        if verdict["kind"] == "error":
            return f"the fetched closes disagree with the stored tail ({verdict['detail']})"
    return None


def apply_symbol(symbol: str, since: dt.date, *, fetch=None,
                 now_at: Optional[dt.datetime] = None) -> dict:
    """Fetch and write one symbol. Returns the plan plus ``status`` and ``rows``."""
    from ingest_daily import _ET, _closed_bars_only, _yf_to_store_rows
    fetch = fetch or _default_fetch
    now_at = now_at or dt.datetime.now(tz=_ET)
    plan = plan_symbol(symbol, since)
    result = {**plan, "status": "refused", "rows": 0}
    try:
        raw = fetch(symbol, start=pd.Timestamp(plan["fetch_start"]), period=None,
                    auto_adjust=False, actions=True)
        fresh = _closed_bars_only(_yf_to_store_rows(symbol, raw), now_at)
    except Exception as e:
        logger.exception("backfill_benchmarks: %s fetch failed", symbol)
        result["reason"] = f"fetch failed ({e})"
        return result
    reason = _validate_fresh(symbol, fresh, plan)
    if reason:
        result["reason"] = reason
        return result
    written = ms.write_bars(fresh)
    result.update(status="written", rows=int(written["rows"]),
                  fetched_first=pd.Timestamp(fresh["date"].min()).date(),
                  fetched_last=pd.Timestamp(fresh["date"].max()).date())
    return result


def _describe(plan: dict) -> str:
    if not plan["stored_bars"]:
        return f"{plan['symbol']}: nothing stored; would fetch from {plan['fetch_start']}"
    return (f"{plan['symbol']}: {plan['stored_bars']} bars stored "
            f"{plan['stored_first']}..{plan['stored_last']}; would re-fetch and upsert "
            f"from {plan['fetch_start']}")


def main(argv=None, *, fetch=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--symbols", nargs="+", default=None,
                        help="symbols to backfill (default: SPY plus each active desk's benchmark)")
    parser.add_argument("--since", type=_parse_date, default=DEFAULT_SINCE,
                        help=f"earliest bar to hold (default {DEFAULT_SINCE})")
    parser.add_argument("--apply", action="store_true",
                        help="fetch and write to the store; without it nothing is fetched or written")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    symbols = sorted({str(s).strip().upper() for s in (args.symbols or default_symbols()) if str(s).strip()})
    if not symbols:
        print("no symbols to backfill")
        return 0

    if not args.apply:
        print(f"DRY RUN (no network, no writes); pass --apply to write. since={args.since}")
        for symbol in symbols:
            print("  " + _describe(plan_symbol(symbol, args.since)))
        return 0

    from ingest_daily import IngestLockBusy, ingest_lock
    try:
        with ingest_lock():
            results = [apply_symbol(s, args.since, fetch=fetch) for s in symbols]
    except IngestLockBusy as e:
        logger.error("backfill_benchmarks: %s", e)
        print("another ingest holds the lock; nothing was written")
        return 75
    refused = 0
    for r in results:
        if r["status"] == "written":
            print(f"  {r['symbol']}: wrote {r['rows']} rows {r['fetched_first']}..{r['fetched_last']}")
        else:
            refused += 1
            print(f"  {r['symbol']}: REFUSED, nothing written ({r.get('reason')})")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
