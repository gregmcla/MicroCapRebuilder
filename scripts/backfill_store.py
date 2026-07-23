#!/usr/bin/env python3
"""One-time (but re-runnable) history backfill for the local bar store
(Phase 3.9).

Nightly `ingest_daily.py` keeps a WARM store fresh; this script SEEDS a store
from scratch (or tops up a partially-seeded one) with ~2 years of history for
the fleet's universe. It reuses `ingest_daily`'s conversion/writer path
(`_yf_to_store_rows`, `market_store.write_bars`) rather than duplicating it —
the store schema must match exactly — and reuses the Phase 2 transport
protections (`stock_discovery._backoff_seconds`, `CIRCUIT_BREAK_AFTER`,
`yf_throttle.get_throttle_stats`) so a backfill of thousands of tickers backs
off and stops instead of hammering Yahoo.

Resumability. `market_store.coverage()` is a pure local read (no network) of
what's already on disk. A ticker is considered "already covered" for a given
`--period` when its stored bar count is at or above `_COVERAGE_THRESHOLD_FRAC`
(80%) of that period's expected session count — comfortably above what a
single missed day would cost, but tolerant of the store's own realities
(holidays, late listings, occasional thin days) without demanding an exact
count. This is what makes an interrupted backfill restartable: killing the
process and rerunning the same command only re-fetches tickers that never
finished, never the ones already landed.

Throttle handling mirrors `stock_discovery._prewarm_cache`'s per-chunk
discipline, applied per-ticker here, but deliberately does NOT copy that
function's conflation of "empty response" with "throttled" (see
`yf_throttle.py`'s "throttle" vs "missing" buckets): only a REAL
throttle-classified log record during the call (`yf_throttle.get_throttle_
stats()`'s "throttle" counter rising -- 429 / "too many requests") grows the
`consecutive_throttled` counter. A response that's merely empty with no such
signal (delisted / thin ticker -- the "missing" bucket) is a normal
per-ticker miss: it counts toward `failed`, never toward the breaker. A
clean, non-throttled response with real data resets the counter to 0.
Whatever data a fetch DID return is always kept, even when it coincided with
a throttle signal -- mirrors `_prewarm_cache`'s "cache first, decide
backoff/breaker second" policy. Backoff (`_backoff_seconds`) is applied
BEFORE each attempt, scaled by the current consecutive count, and once the
count reaches `CIRCUIT_BREAK_AFTER` the run stops issuing new fetches
entirely and reports `throttled_stop: True` rather than continuing to grind
against a provider that is refusing us.

Per-ticker isolation: one ticker's fetch/convert failure is caught, logged,
and counted — it never aborts the run.

Progress is checkpointed: `market_store.write_bars()` is called every
`_WRITE_BATCH_SIZE` successful tickers (plus once more for any remainder),
not only at the very end — a backfill can run thousands of tickers over many
minutes, and a single final write would mean a kill/crash partway through
loses the ENTIRE run's progress instead of just the batch in flight.

`fetch` is injectable (default `yf_session.cached_download`) on `backfill()`,
the main entry point — tests always inject a mock, never touching the
network. `--dry-run` never calls `fetch` and only reads `market_store.
coverage()` (pure local storage, no network) for its own accounting.

Caveat, CORRECTED after review (an earlier draft of this docstring wrongly
claimed `--portfolio` avoided this): universe RESOLUTION is not network-free
whenever an explicit `tickers=` list isn't given -- true for BOTH the
whole-fleet path AND `--portfolio`. `ingest_daily.fleet_universe()` and
`_resolve_universe()`'s `--portfolio` branch both call `universe_provider.
get_todays_scan_universe()`, which builds a fresh `UniverseProvider` and
unconditionally calls `_load_etf_holdings()` -> `etf_holdings_provider.
fetch_holdings()`. That call only skips the network when ITS OWN TTL cache
happens to be fresh -- never merely because `--portfolio` was passed instead
of resolving the whole fleet. This is the exact same cost the nightly ingest
cron already pays every run today (it also defaults `tickers=None`); it is
NOT new exposure introduced by this script. Changing that shared
universe-resolution behavior is out of scope here (see this repo's ban on
modifying `ingest_daily.py`/`stock_discovery.py`/`universe_provider.py`/
`etf_holdings_provider.py`).

What IS true unconditionally, regardless of how the universe was resolved:
this script's OWN work -- the expensive, thousands-of-tickers bar-fetch loop
-- makes ZERO network calls under `--dry-run`. The ONLY call that is
genuinely zero-network end to end, including universe resolution, is passing
an explicit `tickers=` list (as every test in this suite does) or
`plan_backfill`/`backfill` with `tickers=` set directly -- `--portfolio` does
NOT make that guarantee.
"""
import argparse
import logging
import time

import pandas as pd

import market_store as ms
from ingest_daily import _held_tickers, _yf_to_store_rows, fleet_universe
from stock_discovery import CIRCUIT_BREAK_AFTER, _backoff_seconds
from universe_provider import get_todays_scan_universe
from yf_session import cached_download
from yf_throttle import get_throttle_stats, install_throttle_monitor

# Make sure the yfinance throttle-classifying handler is installed even if
# this script is invoked without stock_discovery ever being imported for any
# other reason (it already installs the handler itself at import time, so
# this call is idempotent either way — see yf_throttle.install_throttle_monitor).
install_throttle_monitor()

logger = logging.getLogger(__name__)

_DEFAULT_PERIOD = "2y"

# Flush accumulated frames to the store every this-many successful tickers,
# rather than once at the very end. `ingest_daily.ingest()`'s single-write-
# per-run pattern is safe there because its per-run universe is small (one
# night's fleet); a backfill can run thousands of tickers over many minutes
# under backoff, and holding everything in memory for one final write would
# mean a crash/kill 90% through the run loses ALL of that run's progress —
# defeating the point of resumability. Periodic checkpointing bounds the loss
# to at most one batch.
_WRITE_BATCH_SIZE = 200

# A ticker with stored bar count >= this fraction of the period's expected
# session count is considered "already covered" and skipped this run.
_COVERAGE_THRESHOLD_FRAC = 0.8

# Expected trading-session counts for common yfinance period strings, used to
# size the coverage threshold above. market_store.period_to_sessions() only
# covers the 4 SCAN_PERIODS it needs for scan-time reads (3mo/6mo/1y/2y); this
# extends that for backfill-only spans. "max" has no fixed expected count (it
# depends entirely on how far back the ticker's real listing history goes),
# so it deliberately has NO entry here — see `_expected_sessions`.
_EXTRA_SESSIONS = {
    "3mo": 63, "6mo": 126, "1y": 252, "2y": 504,
    "3y": 756, "5y": 1260, "10y": 2520, "ytd": 126,
}


def _expected_sessions(period: str):
    """Expected session count for `period`, or None when unbounded/unknown
    (e.g. "max") — None means "never treat as already-covered by bar count
    alone", so every requested ticker is (re)fetched under such a period."""
    return _EXTRA_SESSIONS.get(period)


def _needs_backfill(ticker: str, coverage_by_ticker: dict, expected_sessions) -> bool:
    """True unless `ticker` already has >= threshold bars stored for the
    requested period. `expected_sessions is None` (unbounded period) always
    needs backfill — there is no fixed count to compare against."""
    if expected_sessions is None:
        return True
    return coverage_by_ticker.get(ticker, 0) < expected_sessions * _COVERAGE_THRESHOLD_FRAC


def _resolve_universe(portfolio: str = None) -> list:
    """Tickers to consider: one desk's today's-scan-universe + held tickers
    when `portfolio` is given, else the whole fleet's union
    (`ingest_daily.fleet_universe()`).

    NOT network-free in either branch: `get_todays_scan_universe()` builds a
    fresh `UniverseProvider`, which unconditionally calls `_load_etf_
    holdings()` -> `etf_holdings_provider.fetch_holdings()` -- that only
    skips the network when its own TTL cache is fresh, never simply because
    `portfolio` was passed here instead of falling through to `fleet_
    universe()`. See the module docstring caveat. Only an explicit
    `tickers=` list (bypassing this function entirely) is genuinely
    zero-network."""
    if portfolio:
        names = set()
        try:
            names.update(
                str(t).strip().upper()
                for t in get_todays_scan_universe(portfolio)
                if str(t).strip()
            )
        except Exception as e:
            logger.warning(
                "backfill_store: scan universe fetch failed for %s (%s)", portfolio, e
            )
        names.update(_held_tickers(portfolio))
        return sorted(names)
    return fleet_universe()


def plan_backfill(tickers: list = None, portfolio: str = None,
                   period: str = _DEFAULT_PERIOD, limit: int = None) -> dict:
    """Compute the backfill plan without fetching anything. Its OWN work is
    only `market_store.coverage()` (pure local storage, no network) — this is
    what makes `--dry-run` a zero BAR-FETCH operation regardless of universe
    size. (When `tickers` is None -- whether resolving the whole fleet OR a
    single `--portfolio` -- universe resolution via `_resolve_universe()`/
    `fleet_universe()` can still touch the network through its own unrelated
    ETF-holdings refresh; see the module docstring caveat. Passing
    `--portfolio` does NOT avoid this. Pass `tickers=` explicitly for a truly
    zero-network call.)

    Returns: {requested, already_covered, need_backfill, to_fetch,
    estimated_request_budget} — `to_fetch` is the (possibly `limit`-bounded)
    list of tickers this run would actually attempt.
    """
    if tickers is None:
        tickers = _resolve_universe(portfolio)
    tickers = sorted({str(t).strip().upper() for t in tickers if str(t).strip()})

    expected = _expected_sessions(period)
    cov = ms.coverage(tickers=tickers) if tickers else pd.DataFrame(columns=["ticker", "n_bars"])
    coverage_by_ticker = dict(zip(cov["ticker"], cov["n_bars"])) if not cov.empty else {}

    needing, already_covered = [], []
    for t in tickers:
        (needing if _needs_backfill(t, coverage_by_ticker, expected) else already_covered).append(t)
    to_fetch = needing[:limit] if limit is not None else needing

    return {
        "requested": len(tickers),
        "already_covered": len(already_covered),
        "need_backfill": len(needing),
        "to_fetch": to_fetch,
        "estimated_request_budget": len(to_fetch),
    }


def _safe_throttle_count(default: int = 0) -> int:
    try:
        return get_throttle_stats().get("throttle", 0)
    except Exception as e:
        logger.warning("backfill_store: could not read throttle stats (%s)", e)
        return default


def backfill(tickers: list = None, portfolio: str = None, period: str = _DEFAULT_PERIOD,
             limit: int = None, dry_run: bool = False, fetch=None) -> dict:
    """Run (or, with `dry_run=True`, only plan) one backfill pass.

    Args:
        tickers: explicit ticker list. Defaults to `_resolve_universe(portfolio)`.
        portfolio: backfill just one desk's universe instead of the fleet union.
            Ignored when `tickers` is given explicitly.
        period: yfinance period string for the cold fetch (default "2y").
        limit: bound how many NOT-yet-covered tickers this run attempts.
        dry_run: report the plan only — zero fetches, `fetch` is never called.
        fetch: injectable `fetch(ticker, **kwargs) -> DataFrame`. Defaults to
            `yf_session.cached_download`. Tests always inject a mock.

    Returns: {requested, already_covered, backfilled, failed, throttled_stop}
    """
    if fetch is None:
        fetch = cached_download

    plan = plan_backfill(tickers=tickers, portfolio=portfolio, period=period, limit=limit)
    summary = {
        "requested": plan["requested"],
        "already_covered": plan["already_covered"],
        "backfilled": 0,
        "failed": 0,
        "throttled_stop": False,
    }

    if dry_run:
        return summary

    to_fetch = plan["to_fetch"]
    if not to_fetch:
        return summary

    consecutive_throttled = 0
    frames = []

    for ticker in to_fetch:
        if consecutive_throttled >= CIRCUIT_BREAK_AFTER:
            remaining = len(to_fetch) - summary["backfilled"] - summary["failed"]
            logger.warning(
                "backfill_store: circuit breaker OPEN after %d consecutive throttled "
                "ticker(s) — stopping early, %d ticker(s) deferred to a later run",
                consecutive_throttled, remaining,
            )
            summary["throttled_stop"] = True
            break

        backoff = _backoff_seconds(consecutive_throttled)
        if backoff:
            time.sleep(backoff)

        thr_before = _safe_throttle_count()
        raw = None
        try:
            raw = fetch(ticker, period=period, auto_adjust=False, actions=True)
        except Exception as e:
            logger.warning("backfill_store: %s fetch failed this run (%s)", ticker, e)
        try:
            fresh = _yf_to_store_rows(ticker, raw)
        except Exception as e:
            logger.warning("backfill_store: %s conversion failed this run (%s)", ticker, e)
            fresh = pd.DataFrame()
        thr_after = _safe_throttle_count(default=thr_before)

        # `_safe_throttle_count()` reads ONLY yf_throttle's "throttle" bucket
        # (429 / "too many requests"), never its "missing" bucket (delisted /
        # "no price data"). That separation is the whole point here: a
        # genuinely-empty response with NO rise in the throttle counter is a
        # thin/delisted ticker, not Yahoo rate-limiting us, and must not count
        # toward the breaker -- on a one-time 2y sweep over a microcap-heavy
        # universe, three consecutive thin names would otherwise false-trip
        # it. A real throttle signal DOES count, whether or not this
        # particular ticker still returned usable rows.
        was_throttled = thr_after > thr_before
        has_data = not fresh.empty

        if has_data:
            # Cache whatever came back FIRST, mirroring _prewarm_cache's
            # policy -- a ticker that succeeded despite a coinciding throttle
            # record still has real rows worth keeping. Discarding them here
            # would waste a successful fetch just because Yahoo also grumbled
            # during the same call.
            frames.append(fresh)
            summary["backfilled"] += 1
        else:
            summary["failed"] += 1
            logger.warning("backfill_store: empty/failed fetch for %s, skipping this run", ticker)

        if was_throttled:
            consecutive_throttled += 1
        elif has_data:
            # A clean, non-throttled success resets the streak.
            consecutive_throttled = 0
        # else: empty response with NO throttle signal (yf_throttle's
        # "missing" bucket) -- a normal per-ticker miss. It neither grows nor
        # resets the consecutive-throttle streak: it carries no information
        # about Yahoo's rate-limit state either way, and shouldn't be able to
        # mask an in-progress real throttle streak by quietly resetting it.

        if len(frames) >= _WRITE_BATCH_SIZE:
            ms.write_bars(pd.concat(frames, ignore_index=True))
            frames = []

    if frames:
        ms.write_bars(pd.concat(frames, ignore_index=True))

    return summary


def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="One-time, resumable backfill of the local bar store."
    )
    p.add_argument("--dry-run", action="store_true",
                    help="Report the plan only; never calls the bar-fetch function (zero "
                         "network for the thousands-of-tickers fetch loop this script owns). "
                         "NOT zero-network end-to-end, though: resolving the universe (whole "
                         "fleet OR --portfolio) can still hit the network via its own "
                         "ETF-holdings refresh -- see the module docstring caveat. Only an "
                         "explicit tickers= list is genuinely zero-network.")
    p.add_argument("--limit", type=int, default=None,
                    help="Bound how many not-yet-covered tickers to backfill this run.")
    p.add_argument("--period", default=_DEFAULT_PERIOD,
                    help='yfinance period for the backfill fetch (default "2y").')
    p.add_argument("--portfolio", default=None,
                    help="Backfill just one desk's universe instead of the fleet union. Does "
                         "NOT make universe resolution network-free -- it can still hit the "
                         "network via its own ETF-holdings refresh (see module docstring).")
    return p.parse_args(argv)


def main(argv=None) -> dict:
    args = _parse_args(argv)

    if args.dry_run:
        plan = plan_backfill(portfolio=args.portfolio, period=args.period, limit=args.limit)
        print(f"Backfill plan (period={args.period}"
              + (f", portfolio={args.portfolio}" if args.portfolio else "") + "):")
        print(f"  requested:                {plan['requested']}")
        print(f"  already_covered:          {plan['already_covered']}")
        print(f"  need_backfill:            {plan['need_backfill']}")
        budget_note = f" (bounded by --limit {args.limit})" if args.limit is not None else ""
        print(f"  estimated_request_budget: {plan['estimated_request_budget']} fetch(es){budget_note}")
        return {
            "requested": plan["requested"],
            "already_covered": plan["already_covered"],
            "backfilled": 0,
            "failed": 0,
            "throttled_stop": False,
        }

    result = backfill(portfolio=args.portfolio, period=args.period, limit=args.limit)
    print(result)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
