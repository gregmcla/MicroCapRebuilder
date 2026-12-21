#!/usr/bin/env python3
"""Nightly single-writer ingest for the local bar store (Phase 3.4 + 3.5).

Wires the store (market_store.py) and the corporate-action detector
(corporate_actions.py) into the job that populates the store every night.
Also runs `fundamentals_slice()` (Phase 3.5): an amortized `.info` refresh,
independent of the bars ingest below, guarded by its own try/except so a
fundamentals failure never aborts a bars-ingest run. See that function's
docstring for why it replaces stock_discovery's shuffled 500-per-scan cap.

Per active ticker, in order:
  1. Fetch. A ticker with zero bars in the store gets a full `2y` history
     fetch (cold). A ticker the store already has bars for gets an
     incremental fetch ANCHORED a few sessions before its own last stored
     date (not a fixed lookback window) — this guarantees the fresh fetch
     overlaps the stored tail no matter how stale the store is, so the
     freshly-fetched closes can always be compared against what's already
     on disk.
  2. Classify. If the anchored fetch still shares no date with the last
     `_OVERLAP_BARS` stored bars (a data-source gap, e.g. a delisting), the
     ticker is QUARANTINED this run rather than trusting an ambiguous
     "none" — with zero overlap, `detect_adjustment()` cannot distinguish
     "confirmed no drift" from "couldn't check", and blindly upserting the
     fresh rows would silently append a new-basis frame onto old-basis
     stored history. Otherwise `detect_adjustment()` compares the two:
       - "adjustment": a real split/dividend re-basing. HEAL — re-fetch the
         ticker's ENTIRE stored history (a superset of any fixed window;
         the store never prunes, so its span can already exceed a fixed
         `2y`) and let it overwrite (upsert-last-wins) every date it
         covers — a partial re-fetch would leave older stored rows
         permanently stranded on the old basis. The re-fetch's *coverage* is
         verified, not just its emptiness — a non-empty but SHORT response
         (starting after the stored minimum date) is quarantined instead of
         healed, for the same mixed-basis reason.
       - "error": a lone bad tick, not a real corporate action. QUARANTINE —
         skip this ticker entirely this run. Never rescale stored history on
         unconfirmed evidence (see corporate_actions.py's module docstring
         for why "adjustment" and "error" must never be confused). One
         exception: when the ONLY disagreeing overlap bar is the most recent
         stored bar and it is within `_LAST_BAR_REPLACE_BAND`, the fresh
         rows are upserted (replacing that bar) so a partial-day candle that
         was stored as final cannot strand the ticker forever (2026-09-25).
       - "none": routine day-to-day drift. Upsert the fresh rows.
  3. Assemble every ticker's frame and call `market_store.write_bars()`
     exactly once for the whole run (not per-ticker).

Per-ticker try/except isolation: one ticker's fetch/parse failure is logged
and skipped, never aborts the run. `fetch` is injectable (default
`price_layer.daily_bars`) so tests never touch the network.

A default run also stores `benchmark_symbols()` (SPY and every active desk's benchmark),
bars only: what-if grading needs them and no desk's own universe contains an index.

Callers MUST scope `tickers` to currently-active names (see market_store's
`holes()` docstring — the store has no delisting concept and will show
ever-growing holes for anything no longer active). `fleet_universe()` is the
supported way to build that scope: every ACTIVE desk's today's-scan universe,
unioned with every book's currently-held tickers, so a name is never dropped
from ingestion just because discovery rotated off it while it's still owned.
"""
import contextlib
import datetime as dt
import json
import logging
import math
import os
import time
from datetime import time as clock_time
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd

import market_store as ms
import metadata_cache
from corporate_actions import ERROR_MATERIALITY_THRESHOLD, detect_adjustment
from data_files import get_positions_file, load_config
from portfolio_registry import list_portfolios
from universe_provider import get_todays_scan_universe
from price_layer import company_info, daily_bars
from yf_throttle import get_throttle_stats

logger = logging.getLogger(__name__)

_STORE_COLUMNS = [
    "ticker", "date", "open", "high", "low", "close", "adj_close",
    "volume", "dividend", "split_factor", "source", "ingested_at",
]

_FULL_PERIOD = "2y"           # cold ticker only (nothing stored to anchor against)
_HEAL_PERIOD = "max"          # heal re-fetch: MUST cover the entire stored span.
                               # The store never prunes (market_store.write_bars
                               # only upserts, never deletes), so in steady state
                               # a ticker's span can already exceed any fixed
                               # window like "2y" -- "max" is a guaranteed
                               # superset of every date ever fetched into it, so
                               # no old-basis row can survive the heal.
_OVERLAP_BARS = 5             # trailing stored bars compared against the fresh fetch
_INCREMENTAL_OVERLAP_BUFFER_DAYS = 10   # calendar-day cushion before a warm
                               # ticker's last stored date. The incremental
                               # fetch is anchored at (last_stored_date - this
                               # buffer), not a fixed lookback like "1mo" --
                               # anchoring guarantees the fresh fetch overlaps
                               # the stored tail regardless of how stale the
                               # store is (a cron outage/deploy gap exceeding a
                               # fixed window would otherwise return zero
                               # overlap, and the "none" verdict that follows
                               # would be indistinguishable from a genuine
                               # no-op -- see the explicit overlap check below).

# Soft circuit breaker: if Yahoo has thrown this many throttle-classified
# errors (yf_throttle) since this run started, stop issuing new fetches and
# let the rest wait for the next run rather than hammering an already-limited
# Yahoo further. Not required to be exact — see yf_throttle.py's module
# docstring; Phase 2 only restored the signal, this is a light consumer of it.
_THROTTLE_STOP_THRESHOLD = 10
_ET = ZoneInfo("America/New_York")
_DAILY_BAR_FINAL_AFTER = clock_time(17, 0)


def _closed_bars_only(fresh: pd.DataFrame, now_at: dt.datetime) -> pd.DataFrame:
    """Keep the current session's changing daily candle out of the store."""
    if fresh.empty or now_at.time() >= _DAILY_BAR_FINAL_AFTER:
        return fresh
    return fresh.loc[pd.to_datetime(fresh["date"]).dt.date < now_at.date()].copy()


def _final_bar_cutoff(now_at: dt.datetime) -> dt.datetime:
    """The most recent instant at or before `now_at` when daily bars became
    final (`_DAILY_BAR_FINAL_AFTER` ET). A download cached before this instant
    may hold a still-changing candle for the latest session, so the ingest's
    default fetch refuses cache entries older than it (2026-09-25 incident).
    """
    cutoff = now_at.replace(
        hour=_DAILY_BAR_FINAL_AFTER.hour, minute=_DAILY_BAR_FINAL_AFTER.minute,
        second=0, microsecond=0,
    )
    if now_at.time() < _DAILY_BAR_FINAL_AFTER:
        cutoff -= dt.timedelta(days=1)
    return cutoff


def _default_fetch(now_at: dt.datetime):
    """`daily_bars` bound to the current run's final-bar cutoff."""
    not_before = _final_bar_cutoff(now_at).timestamp()

    def fetch(ticker, **kwargs):
        return daily_bars(ticker, not_before=not_before, **kwargs)

    return fetch


# Band for replacing a lone disagreeing LAST overlap bar instead of
# quarantining. A single-bar "error" verdict whose only off bar is the most
# recent stored bar is, in practice, a partial-day candle that got stored as
# final (2026-09-25: ~536 tickers stranded for weeks, each ~0.5-2% off with
# ~13% of normal volume). The fresh fetch is the authority for that bar, so
# re-upserting it is the correction, not a rebase. 5% keeps a comfortable
# margin over an intraday-vs-close drift while leaving a genuinely bad tick
# (the +30% glitch the quarantine path exists for) in quarantine. Any
# disagreement on an OLDER bar, or on two or more bars, still quarantines.
_LAST_BAR_REPLACE_BAND = 0.05


def _lone_last_bar_deviation(overlap_tail: pd.DataFrame, fresh: pd.DataFrame,
                             last_stored_date) -> Optional[float]:
    """Return the deviation (|ratio-1|) of the last stored bar when it is the
    ONLY overlap bar disagreeing with `fresh` (by ERROR_MATERIALITY_THRESHOLD)
    and at least one other overlap bar agrees; otherwise None."""
    stored = overlap_tail[["date", "close"]].copy()
    stored["date"] = pd.to_datetime(stored["date"], errors="coerce").dt.normalize()
    new = fresh[["date", "close"]].copy()
    new["date"] = pd.to_datetime(new["date"], errors="coerce").dt.normalize()
    joined = stored.merge(new, on="date", suffixes=("_stored", "_fresh"))
    joined = joined[
        joined["close_stored"].gt(0) & joined["close_fresh"].gt(0)
        & joined["close_stored"].notna() & joined["close_fresh"].notna()
    ]
    if len(joined) < 2:
        return None
    dev = (joined["close_fresh"] / joined["close_stored"] - 1.0).abs()
    off = joined.loc[dev > ERROR_MATERIALITY_THRESHOLD]
    if len(off) != 1:
        return None
    if off["date"].iloc[0] != pd.Timestamp(last_stored_date).normalize():
        return None
    return float(dev.loc[off.index[0]])


def _confirmed_overlap(stored_tail: pd.DataFrame) -> pd.DataFrame:
    """Exclude older intraday candles from basis comparison during repair.

    Earlier catch-up ingests stored Yahoo's still-changing daily close before
    17:00 ET. Its later final close is a normal correction, not evidence of a
    split or a bad tick. Older, completed overlap bars still guard the basis.
    Existing ingested_at values are naive local (ET) timestamps on this host.
    """
    if "ingested_at" not in stored_tail.columns:
        return stored_tail
    stamped = pd.to_datetime(stored_tail["ingested_at"], errors="coerce")
    dates = pd.to_datetime(stored_tail["date"], errors="coerce")
    provisional = (
        (stamped.dt.date == dates.dt.date)
        & (stamped.dt.time < _DAILY_BAR_FINAL_AFTER)
    )
    return stored_tail.loc[~provisional]


def _held_tickers(portfolio_id: str) -> list:
    """Tickers currently held in one book's positions.csv.

    Read-only, direct-from-disk (mirrors the accepted pattern in
    dna_genome.py / unified_analysis.py for read-only derived stats) —
    deliberately NOT `load_portfolio_state()`, which fetches live prices and
    regime data over the network even with `fetch_prices=False` (regime
    analysis isn't gated by that flag). This helper must never touch the
    network; it only needs the ticker column. Never raises: a missing or
    corrupt positions file yields no held tickers, not a crash.
    """
    path = get_positions_file(portfolio_id)
    if not path.exists():
        return []
    try:
        df = pd.read_csv(path)
        if df.empty or "ticker" not in df.columns:
            return []
        return [str(t).strip().upper() for t in df["ticker"].dropna() if str(t).strip()]
    except Exception as e:
        logger.warning("ingest_daily: could not read positions for %s (%s)", portfolio_id, e)
        return []


def fleet_universe() -> list:
    """Sorted union of every ACTIVE desk's `get_todays_scan_universe()` plus
    every book's held tickers. Never drops a name the fleet actually owns,
    even if today's discovery rotation didn't surface it."""
    names = set()
    try:
        portfolios = list_portfolios(active_only=True)
    except Exception as e:
        logger.warning("ingest_daily: could not list portfolios (%s)", e)
        portfolios = []
    for meta in portfolios:
        try:
            names.update(str(t).strip().upper() for t in get_todays_scan_universe(meta.id) if str(t).strip())
        except Exception as e:
            logger.warning("ingest_daily: scan universe fetch failed for %s (%s)", meta.id, e)
        names.update(_held_tickers(meta.id))
    return sorted(names)


#: Benchmarks every night regardless of what any desk's own universe holds.
#: What-if grading compares each outcome with the desk's benchmark, and the
#: grader's fallback when a cohort names none is SPY. SPY and QQQ bars in the
#: server's store stopped on 2026-10-23 and ^GSPC never had any, because only
#: scan universes and held names were ingested: nothing put an index there.
_ALWAYS_INGESTED_BENCHMARKS = ("SPY",)
_BENCHMARK_CONFIG_KEYS = ("benchmark_symbol", "fallback_benchmark")


def benchmark_symbols() -> list:
    """Sorted benchmark tickers the bar store must always hold: SPY, plus each
    ACTIVE desk's `benchmark_symbol` and `fallback_benchmark`.

    Kept apart from `fleet_universe()` on purpose: these are index levels, not
    stocks, so they get bars only -- no `.info` fundamentals refresh. Fail-soft:
    a desk whose config cannot be read contributes nothing, and SPY is always
    returned, so an unreadable config can never shrink the ingest.
    """
    names = set(_ALWAYS_INGESTED_BENCHMARKS)
    try:
        portfolios = list_portfolios(active_only=True)
    except Exception as e:
        logger.warning("ingest_daily: could not list portfolios for benchmarks (%s)", e)
        portfolios = []
    for meta in portfolios:
        try:
            config = load_config(meta.id)
        except Exception as e:
            logger.warning("ingest_daily: could not read config for %s benchmarks (%s)", meta.id, e)
            continue
        for key in _BENCHMARK_CONFIG_KEYS:
            symbol = str(config.get(key) or "").strip().upper()
            if symbol:
                names.add(symbol)
    return sorted(names)


def _yf_to_store_rows(ticker: str, raw: pd.DataFrame) -> pd.DataFrame:
    """Convert a `cached_download(..., auto_adjust=False, actions=True)`
    frame (columns Open/High/Low/Close/Adj Close/Volume/Dividends/Stock
    Splits, DatetimeIndex) to the store's long schema for one ticker.

    `close` = Close (split-adjusted only), `adj_close` = Adj Close
    (split+dividend adjusted), `dividend` = Dividends, `split_factor` =
    Stock Splits with 0 -> 1.0 (yfinance's "no split today" sentinel isn't a
    valid multiplicative factor). None/empty input -> empty frame with the
    right columns, never raises on shape surprises the caller can recover
    from by skipping the ticker.
    """
    if raw is None or raw.empty:
        return pd.DataFrame(columns=_STORE_COLUMNS)

    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        # Multi-ticker-shaped response (group_by='ticker') — flatten to the
        # OHLCV level, mirroring stock_discovery._fetch_price_data.
        df.columns = df.columns.get_level_values(0)
    df = df.loc[:, ~df.columns.duplicated()]

    def _col(name, default=0.0):
        if name not in df.columns:
            return pd.Series(default, index=df.index)
        s = df[name]
        if getattr(s, "ndim", 1) > 1:
            s = s.iloc[:, 0]
        return pd.to_numeric(s, errors="coerce")

    split_factor = _col("Stock Splits", 0.0).fillna(0.0)
    split_factor = split_factor.where(split_factor != 0, 1.0)

    now = pd.Timestamp.now()
    out = pd.DataFrame({
        "ticker": ticker,
        "date": pd.to_datetime(df.index).date,
        "open": _col("Open").values,
        "high": _col("High").values,
        "low": _col("Low").values,
        "close": _col("Close").values,
        "adj_close": _col("Adj Close").values,
        "volume": _col("Volume").values,
        "dividend": _col("Dividends", 0.0).fillna(0.0).values,
        "split_factor": split_factor.values,
        "source": "yf",
        "ingested_at": now,
    })
    return out[_STORE_COLUMNS]


# ─── Phase 3.5: amortized fundamentals refresh ─────────────────────────────
#
# stock_discovery.StockDiscovery caches `.info` fundamentals (sector, market
# cap, revenue growth, gross margins, longBusinessSummary) on disk with a
# 30-day TTL (cache_layer.TTL.FUNDAMENTALS_QUARTERLY), but at SCAN time it
# only ever refreshes a shuffled 500-ticker cap per run -- against a universe
# several times that size, ~83% of names get scored with stale-or-missing
# fundamentals, and which 500 refresh changes every run (no coverage
# guarantee for any one ticker). fundamentals_slice() replaces that: it
# refreshes ceil(len(universe)/30) tickers per ingest run, OLDEST stored
# as_of first (unseen tickers count as oldest of all), so every ticker is
# guaranteed a refresh within its own 30-day TTL, deterministically, and the
# scan itself never needs to hit `.info` on its hot path.
_FUNDAMENTALS_TTL_DAYS = 30  # kept in lockstep with stock_discovery's
                              # TTL.FUNDAMENTALS_QUARTERLY (30 days); the
                              # amortization schedule below is sized against
                              # this, not re-imported from cache_layer to
                              # avoid coupling this module to stock_discovery
                              # at import time.


def _info_cache_dir() -> Path:
    """The SAME `data/yf_cache/` directory the scan path reads at scan time.

    Path resolution now lives in metadata_cache (MCR_DATA_DIR-aware per call),
    which is the single owner of this file. These thin wrappers stay because
    they are this module's established seam and tests patch them by name.
    """
    return metadata_cache.cache_dir()


def _info_cache_file() -> Path:
    return metadata_cache.info_cache_file()


def _load_info_cache() -> dict:
    """Read the on-disk fundamentals cache: `ticker -> (info_dict,
    timestamp)`. Missing/corrupt file -> empty dict, never raises."""
    return metadata_cache.load_info_cache()


def _save_info_cache(cache: dict) -> bool:
    """Persist the fundamentals cache atomically, merged over the current
    on-disk contents under an interprocess lock.

    The lock matters here specifically: this module's nightly slice and an
    operator-invoked maintenance backfill both write this file, and before the
    lock existed the slower writer's whole-dict overwrite silently discarded
    the other's refreshed entries.

    Returns `save_info_cache`'s success flag rather than discarding it. That
    flag is the ONLY signal distinguishing "400 records refreshed and durably
    stored" from "400 records fetched and then dropped on the floor because
    the write failed" — `save_info_cache` logs and returns False rather than
    raising, so a caller that ignores it reports a clean run either way.
    """
    return metadata_cache.save_info_cache(cache)


def _global_config() -> dict:
    """`data/config.json` — the FLEET-level config, not a desk's.

    Stage 2's catch-up flag lives here because the fundamentals cache is
    shared: one file, one writer, every desk reading it. Resolved per call
    through `metadata_cache.data_dir()` so `MCR_DATA_DIR` isolates it, and a
    missing/corrupt file reads as `{}` (flag off) rather than raising.
    """
    try:
        path = metadata_cache.data_dir() / "config.json"
        if not path.exists():
            return {}
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as e:
        logger.warning("ingest_daily: global config read failed (%s)", e)
        return {}


def _last_successful_ingest_ts() -> Optional[float]:
    """Epoch seconds of the last recorded ingest run, or None.

    Read from the LAST well-formed line of `ingest_log.jsonl` — the log is
    already written on every run, so catch-up needs no new state file and
    cannot disagree with the operator-visible history. None when the log is
    missing, empty or unparseable; `compute_debt` then claims zero accrued
    work rather than inventing a number from a missing timestamp.
    """
    try:
        path = _ingest_log_path()
        if not path.exists():
            return None
        stamp = None
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("ts"):
                stamp = row["ts"]
        if not stamp:
            return None
        return dt.datetime.fromisoformat(str(stamp)).timestamp()
    except (OSError, ValueError) as e:
        logger.warning("ingest_daily: could not read last ingest ts (%s)", e)
        return None


#: Debt arithmetic from the most recent `fundamentals_slice` call, or None on
#: the legacy path. `ingest()` folds it into the run's log record so the
#: schedule is auditable after the fact rather than only from stdout.
_LAST_FUNDAMENTALS_DEBT = None

#: Did the most recent `fundamentals_slice` call DURABLY store what it
#: fetched? True/False after an attempted write, None when nothing was dirty
#: (no fetch succeeded, so there was nothing to persist and no failure
#: either). Kept separate from the refreshed COUNT because the two answer
#: different questions: the count is what came back from the provider, this is
#: what survived to disk.
_LAST_FUNDAMENTALS_PERSISTED = None

#: The SAME lock directory `cron/ingest.sh` creates before running this
#: module. Reused rather than reinvented: a second, different lock would let a
#: maintenance run and the nightly cron ingest proceed concurrently and
#: interleave their writes to the one shared `stock_info_cache.pkl`. mkdir is
#: atomic on POSIX, which is why the shell picked it (no flock on macOS).
DEFAULT_INGEST_LOCKDIR = "/tmp/mcr_ingest.lock"


class IngestLockBusy(RuntimeError):
    """Another ingest already holds the lock; this run must not proceed."""


def _ingest_lock_dir() -> Path:
    """Resolved per call, never cached at import — matches how every other
    path in this codebase resolves so tests can redirect it."""
    return Path(os.environ.get("MCR_INGEST_LOCKDIR") or DEFAULT_INGEST_LOCKDIR)


@contextlib.contextmanager
def ingest_lock():
    """Hold the shared ingest lock, or refuse to run.

    Fails CLOSED on contention: raises `IngestLockBusy` rather than waiting or
    proceeding anyway. Waiting would stack maintenance runs behind a 40-minute
    nightly ingest; proceeding anyway is the lost-update bug the interprocess
    cache lock exists to prevent, one layer up.

    Release is best-effort and never masks the body's own exception.
    """
    lockdir = _ingest_lock_dir()
    try:
        lockdir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise IngestLockBusy(
            f"another ingest is already running ({lockdir} exists)")
    try:
        yield lockdir
    finally:
        try:
            lockdir.rmdir()
        except OSError as e:
            logger.warning("ingest_daily: could not release lock %s (%s)",
                           lockdir, e)


def _default_fetch_info(ticker: str, timeout: float = 5.0) -> dict:
    """Real `.info` fetch: a raw, uncached network call, deliberately NOT
    routed through StockDiscovery._get_stock_info -- that method has its own
    TTL-cache short-circuit, and fundamentals_slice already owns the
    freshness decision (oldest-as_of-first); double-caching through two
    independent TTL checks would let a selected-as-stale ticker's fetch
    silently no-op instead of actually refreshing. Same hard per-ticker
    timeout pattern as StockDiscovery._get_stock_info: an executor with
    wait=False shutdown so a hung request never blocks the ingest run."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(company_info, ticker)
        try:
            return future.result(timeout=timeout) or {}
        except FutureTimeoutError:
            return {}
        except Exception as e:
            logger.warning("ingest_daily: .info fetch failed for %s (%s)", ticker, e)
            return {}
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def fundamentals_slice(universe: list, per_day: int = None, now_date=None,
                        fetch_info=None) -> int:
    """Refresh a bounded, deterministic slice of `.info` fundamentals.

    Selects `per_day` tickers from `universe` with the OLDEST stored as_of
    (a ticker with no cache entry at all counts as oldest of all -- older
    than any stale-but-present entry), fetches each via `fetch_info`, and
    writes them through the same atomic `data/yf_cache/stock_info_cache.pkl`
    cache stock_discovery.StockDiscovery reads at scan time.

    `per_day` defaults to `ceil(len(universe)/30)` -- sized so every ticker
    in the universe gets refreshed at least once within its 30-day TTL
    (`_FUNDAMENTALS_TTL_DAYS`), deterministically, one bounded slice per day.

    `fetch_info(ticker) -> dict` is injectable (default: `_default_fetch_info`,
    a raw uncached `.info` network call) -- tests always inject a mock, never
    touching the network. Per-ticker try/except: one ticker's fetch failure
    is logged and skipped, never aborts the rest of the slice.

    Returns the number of tickers actually refreshed (fetch succeeded and
    returned non-empty info) -- may be less than `per_day` if some fetches
    fail or come back empty.
    """
    global _LAST_FUNDAMENTALS_DEBT, _LAST_FUNDAMENTALS_PERSISTED
    _LAST_FUNDAMENTALS_DEBT = None
    _LAST_FUNDAMENTALS_PERSISTED = None

    universe = sorted({str(t).strip().upper() for t in universe if str(t).strip()})
    if not universe:
        return 0
    if fetch_info is None:
        fetch_info = _default_fetch_info
    if now_date is None:
        now_date = dt.date.today()
    now_ts = dt.datetime.combine(now_date, dt.time()).timestamp()

    cache = _load_info_cache()

    # ── Stage 2 (default OFF): elapsed-time debt with bounded catch-up ──────
    # Global flag, not per-desk: there is one shared `stock_info_cache.pkl`
    # and one writer, so a per-desk switch would change the cache every other
    # desk reads. An explicit `per_day` from a caller still wins — tests and
    # any operator-driven backfill keep their exact slice.
    import fundamentals_debt
    catchup = False
    if per_day is None and fundamentals_debt.catchup_enabled(_global_config()):
        catchup = True
        debt = fundamentals_debt.compute_debt(
            universe, cache=cache,
            last_success_ts=_last_successful_ingest_ts(),
            now=now_ts,
            configured_batch=(_global_config() or {}).get("fundamentals_batch"),
            ttl_days=_FUNDAMENTALS_TTL_DAYS)
        _LAST_FUNDAMENTALS_DEBT = debt.to_dict()
        logger.info("ingest_daily: fundamentals debt %s", _LAST_FUNDAMENTALS_DEBT)
        per_day = debt.batch
        targets = fundamentals_debt.select_targets(
            universe, per_day, cache=cache, now=now_ts)
    else:
        if per_day is None:
            per_day = math.ceil(len(universe) / _FUNDAMENTALS_TTL_DAYS)
        if per_day <= 0:
            return 0

        def _as_of(ticker):
            entry = cache.get(ticker)
            return entry[1] if entry is not None else -1.0  # unseen sorts oldest-first

        targets = sorted(universe, key=_as_of)[:per_day]

    if per_day <= 0:
        return 0

    refreshed = 0
    dirty = False
    # Failures are COUNTED and LOGGED, never persisted. A ticker that times
    # out, throttles, or is briefly halted must stay in the schedule: any
    # durable "stop trying this one" state would evict legitimate names during
    # exactly the provider outages when the schedule matters most. The ~20
    # genuinely dead symbols therefore keep costing one slot per cycle, which
    # is cheap, visible here, and fixable in universe hygiene rather than here.
    failures = []
    for ticker in targets:
        try:
            info = fetch_info(ticker)
        except Exception as e:
            logger.warning("ingest_daily: fundamentals fetch failed for %s (%s)", ticker, e)
            failures.append(ticker)
            continue
        if not info:
            failures.append(ticker)
            continue
        cache[ticker] = (info, now_ts)
        dirty = True
        refreshed += 1

    if dirty:
        _LAST_FUNDAMENTALS_PERSISTED = _save_info_cache(cache)
        if _LAST_FUNDAMENTALS_PERSISTED is False:
            logger.error("ingest_daily: %d refreshed record(s) could NOT be "
                         "persisted — the cache write failed", refreshed)
    if failures:
        logger.warning("ingest_daily: %d/%d fundamentals fetches returned nothing: %s",
                       len(failures), len(targets), ", ".join(sorted(failures)[:25]))
    if catchup and _LAST_FUNDAMENTALS_DEBT is not None:
        _LAST_FUNDAMENTALS_DEBT["attempted"] = len(targets)
        _LAST_FUNDAMENTALS_DEBT["refreshed"] = refreshed
        _LAST_FUNDAMENTALS_DEBT["failed"] = len(failures)
        _LAST_FUNDAMENTALS_DEBT["failed_tickers"] = sorted(failures)[:50]
        _LAST_FUNDAMENTALS_DEBT["persisted"] = _LAST_FUNDAMENTALS_PERSISTED
        # Record the actionable debt AFTER this batch.  The old record only
        # exposed the pre-run backlog, which made a successful bounded batch
        # indistinguishable from a fully drained cache to the catch-up
        # supervisor.  Oldest-first selection guarantees every stale record
        # is ahead of a fresh one, so persisted successful refreshes reduce
        # this count one-for-one until it reaches zero.  A failed cache write
        # earns no credit.
        stale_before = int(_LAST_FUNDAMENTALS_DEBT.get("stale_in_universe") or 0)
        persisted_refreshes = refreshed if _LAST_FUNDAMENTALS_PERSISTED is True else 0
        _LAST_FUNDAMENTALS_DEBT["remaining_stale"] = max(
            0, stale_before - persisted_refreshes)
        # What the catch-up supervisor should still attempt this cycle: stale
        # OR about to expire, minus everything this batch already tried. A
        # failed fetch counts as tried — retrying a dead symbol every 15
        # minutes is a loop, not a catch-up; the next nightly run retries it.
        expiring_before = int(_LAST_FUNDAMENTALS_DEBT.get("expiring_soon") or 0)
        _LAST_FUNDAMENTALS_DEBT["remaining_due"] = max(
            0, stale_before + expiring_before - persisted_refreshes - len(failures))
    return refreshed


def ingest(tickers: list = None, now_date=None, fetch=None, fetch_info=None,
           now_at: Optional[dt.datetime] = None) -> dict:
    """Run one ingest pass. See module docstring for phase order.

    Args:
        tickers: tickers to ingest this run. Defaults to `fleet_universe()`
            plus `benchmark_symbols()` (bars only) — callers passing an
            explicit list MUST scope it to currently active names (see
            module docstring).
        now_date: "today" for this run (holes/staleness bookkeeping).
            Defaults to `datetime.date.today()`.
        fetch: injectable download function, `fetch(ticker, **kwargs) ->
            DataFrame`. Defaults to `price_layer.daily_bars`. Tests
            always inject a mock — no network in any test.
        fetch_info: injectable `.info` fetch, `fetch_info(ticker) -> dict`,
            passed through to `fundamentals_slice()`. Defaults to
            `_default_fetch_info`. Tests always inject a mock — no network
            in any test.
        now_at: ET wall clock for deciding whether today's daily bar is final.
            Defaults to the current ET time; injectable for tests.

    Returns:
        The ingest_log record: {requested, covered, healed, quarantined,
        holes_filled, elapsed_s, throttled, fundamentals_refreshed}.
    """
    t0 = time.monotonic()
    now_at = now_at or dt.datetime.now(tz=_ET)
    now_at = now_at.astimezone(_ET) if now_at.tzinfo else now_at.replace(tzinfo=_ET)
    if fetch is None:
        fetch = _default_fetch(now_at)
    if now_date is None:
        now_date = dt.date.today()
    benchmarks = []
    if tickers is None:
        tickers = fleet_universe()
        benchmarks = benchmark_symbols()
    tickers = sorted({str(t).strip().upper() for t in tickers if str(t).strip()})

    # Amortized fundamentals refresh (Phase 3.5) — independent of the bars
    # ingest below; a failure here must never abort it, hence the dedicated
    # per-function try/except (see fundamentals_slice's own per-ticker
    # isolation for failures within the slice itself).
    try:
        fundamentals_refreshed = fundamentals_slice(tickers, now_date=now_date, fetch_info=fetch_info)
    except Exception as e:
        logger.warning("ingest_daily: fundamentals_slice failed this run (%s)", e)
        fundamentals_refreshed = 0

    # Benchmarks join after the fundamentals slice: they are indices, not
    # companies, and have no `.info` to refresh.
    tickers = sorted(set(tickers) | set(benchmarks))
    requested = len(tickers)
    covered = 0
    healed = 0
    quarantined = 0
    last_bar_replaced = 0

    try:
        throttle_start = get_throttle_stats().get("throttle", 0)
    except Exception as e:
        logger.warning("ingest_daily: could not read throttle stats (%s)", e)
        throttle_start = 0

    existing = ms.read_bars(tickers=tickers) if tickers else pd.DataFrame(columns=_STORE_COLUMNS)
    existing_by_ticker = (
        {t: g for t, g in existing.groupby("ticker")} if not existing.empty else {}
    )
    holes_before = len(ms.holes(tickers, as_of=now_date)) if tickers else 0

    frames = []
    for ticker in tickers:
        try:
            try:
                throttle_now = get_throttle_stats().get("throttle", 0)
            except Exception as e:
                logger.warning("ingest_daily: could not read throttle stats (%s)", e)
                throttle_now = throttle_start
            if throttle_now - throttle_start >= _THROTTLE_STOP_THRESHOLD:
                logger.warning(
                    "ingest_daily: stopping early — %d throttle events this run, "
                    "%d ticker(s) deferred to the next run",
                    throttle_now - throttle_start, requested - covered - quarantined,
                )
                break

            stored = existing_by_ticker.get(ticker)
            is_cold = stored is None or stored.empty

            if is_cold:
                raw = fetch(ticker, period=_FULL_PERIOD, auto_adjust=False, actions=True)
                fresh = _closed_bars_only(_yf_to_store_rows(ticker, raw), now_at)
                if fresh.empty:
                    logger.warning("ingest_daily: empty fetch for %s, skipping this run", ticker)
                    continue
                frames.append(fresh)
                covered += 1
                continue

            # Warm ticker: anchor the incremental fetch a few sessions before
            # the last stored date -- not a fixed lookback window -- so the
            # fresh fetch is GUARANTEED to overlap the stored tail no matter
            # how stale the store is.
            stored_sorted = stored.sort_values("date")
            last_stored_date = stored_sorted["date"].iloc[-1]
            incremental_start = pd.Timestamp(last_stored_date) - pd.Timedelta(
                days=_INCREMENTAL_OVERLAP_BUFFER_DAYS
            )
            # period=None is NOT optional here. cached_download()/yf.download()
            # default period="1y", and yfinance 0.2.65 (verified against the
            # installed source, yfinance/scrapers/history.py) computes
            # end = start + period_td whenever BOTH period and start are set
            # and end is None -- so an unset period would silently turn this
            # into a [last_stored-10d, last_stored+1y] window with a hard end
            # date. For any ticker more than ~1y stale that window ends in the
            # PAST: the fetch returns no recent bars, detect_adjustment sees
            # no drift, and the same dead window gets re-requested forever --
            # the ticker never catches up. period=None forces yfinance's
            # `period is None` branch, which honors [start, now).
            raw = fetch(ticker, start=incremental_start, period=None,
                        auto_adjust=False, actions=True)
            fresh = _closed_bars_only(_yf_to_store_rows(ticker, raw), now_at)
            if fresh.empty:
                logger.warning("ingest_daily: empty fetch for %s, skipping this run", ticker)
                continue

            overlap_tail = _confirmed_overlap(stored_sorted.tail(_OVERLAP_BARS))[["date", "close"]]
            stored_tail_dates = set(pd.to_datetime(overlap_tail["date"]).dt.normalize())
            fresh_dates = set(pd.to_datetime(fresh["date"]).dt.normalize())
            if not (stored_tail_dates & fresh_dates):
                # The anchored fetch still didn't land on a shared date (e.g.
                # a data-source gap around a delisting/relisting). Never trust
                # detect_adjustment()'s "none" here -- with zero overlap it
                # cannot tell "confirmed no drift" from "couldn't check" --
                # so skip this ticker's new rows this run instead of risking
                # a blind new-basis append onto old-basis stored history.
                quarantined += 1
                logger.warning(
                    "ingest_daily: %s stale gap -- no overlapping date with the "
                    "stored tail even after anchoring the fetch at the last "
                    "stored date (%s); skipping this run instead of a blind "
                    "new-basis append",
                    ticker, last_stored_date,
                )
                continue

            verdict = detect_adjustment(overlap_tail, fresh[["date", "close"]])
            kind = verdict["kind"]

            if kind == "error":
                lone_dev = _lone_last_bar_deviation(overlap_tail, fresh, last_stored_date)
                if lone_dev is not None and lone_dev <= _LAST_BAR_REPLACE_BAND:
                    # Only the most recent stored bar disagrees, by a little:
                    # a partial-day candle stored as final. Upsert the fresh
                    # overlap (replacing that bar) instead of stranding the
                    # ticker on the same verdict every night.
                    logger.warning(
                        "ingest_daily: %s replacing lone last stored bar %s "
                        "(dev=%.4f <= %.2f band) instead of quarantining (%s)",
                        ticker, last_stored_date, lone_dev, _LAST_BAR_REPLACE_BAND,
                        verdict["detail"],
                    )
                    frames.append(fresh)
                    covered += 1
                    last_bar_replaced += 1
                    continue
                quarantined += 1
                logger.warning("ingest_daily: quarantined %s (%s)", ticker, verdict["detail"])
                continue

            if kind == "adjustment":
                # Heal must cover the ENTIRE stored span, not a fixed
                # lookback -- the store never prunes, so it can already span
                # more than any fixed window, and a partial re-fetch would
                # leave old-basis rows outside that window permanently
                # stranded (a mixed-basis series -- the exact corruption
                # this subsystem exists to prevent).
                full_raw = fetch(ticker, period=_HEAL_PERIOD, auto_adjust=False, actions=True)
                full_fresh = _closed_bars_only(_yf_to_store_rows(ticker, full_raw), now_at)
                if full_fresh.empty:
                    quarantined += 1
                    logger.warning(
                        "ingest_daily: %s adjustment detected (ratio=%s) but the full "
                        "re-fetch came back empty; quarantined instead of healing",
                        ticker, verdict.get("ratio"),
                    )
                    continue
                # The empty-frame guard above is NOT enough: a "max"-period
                # response can come back non-empty but SHORT (e.g. a data
                # source that caps history depth) and still pass it. Upserting
                # that would rebase only the dates it covers and leave every
                # stored row older than its start permanently stranded on the
                # PRE-split basis -- a silent, permanent mixed-basis series
                # (the exact corruption this subsystem exists to prevent).
                # Verify the response actually reaches back to (or past) the
                # stored minimum date before trusting it to heal.
                if full_fresh["date"].min() > stored_sorted["date"].min():
                    quarantined += 1
                    logger.warning(
                        "ingest_daily: %s adjustment detected (ratio=%s) but the full "
                        "re-fetch only reaches back to %s, short of the stored minimum "
                        "%s -- quarantined instead of healing (a short re-fetch would "
                        "strand older rows on the old basis)",
                        ticker, verdict.get("ratio"),
                        full_fresh["date"].min(), stored_sorted["date"].min(),
                    )
                    continue
                frames.append(full_fresh)
                healed += 1
                covered += 1
                continue

            # kind == "none": routine incremental upsert.
            frames.append(fresh)
            covered += 1
        except Exception as e:
            logger.warning("ingest_daily: %s failed this run (%s)", ticker, e)
            continue

    if frames:
        ms.write_bars(pd.concat(frames, ignore_index=True))

    # Evaluation grading is NOT run here: callers grade after the ingest
    # record is durable (see `run_post_ingest_grading` and `main`).
    holes_after = len(ms.holes(tickers, as_of=now_date)) if tickers else 0
    holes_filled = max(0, holes_before - holes_after)

    try:
        throttled = get_throttle_stats().get("throttle", 0) - throttle_start
    except Exception as e:
        logger.warning("ingest_daily: could not read final throttle stats (%s)", e)
        throttled = 0

    log = {
        "requested": requested,
        "covered": covered,
        "healed": healed,
        "quarantined": quarantined,
        "holes_filled": holes_filled,
        "elapsed_s": round(time.monotonic() - t0, 3),
        "throttled": throttled,
        "fundamentals_refreshed": fundamentals_refreshed,
    }
    # Stage 2: present ONLY when catch-up ran, so a legacy log line stays
    # byte-identical and a reader can tell the two schedules apart after the
    # fact instead of inferring it from the refreshed count.
    if _LAST_FUNDAMENTALS_DEBT is not None:
        log["fundamentals_debt"] = _LAST_FUNDAMENTALS_DEBT
    # Present ONLY when a lone last bar was replaced, for the same reason.
    if last_bar_replaced:
        log["last_bar_replaced"] = last_bar_replaced
    logger.info("ingest_daily: %s", log)
    return log


#: Marks a maintenance record in `ingest_log.jsonl`. Present ONLY on this
#: path, so a legacy/full-ingest line stays byte-identical and a reader can
#: tell a bar-store run from a metadata-only one without inferring it from
#: which keys happen to be missing.
FUNDAMENTALS_ONLY_MODE = "fundamentals_only"


def fundamentals_only(tickers: list = None, now_date=None, fetch_info=None) -> dict:
    """Refresh the shared `.info` cache and NOTHING else.

    Exists because draining the metadata backlog through `ingest()` costs a
    full 4,895-ticker bar re-download (~40 min, ~4,900 provider requests) for
    work that touches a different cache entirely. This is the same fundamentals
    phase `ingest()` runs first, lifted out and callable on its own.

    Deliberately reuses, rather than reimplements, every piece that carries a
    correctness guarantee: `fleet_universe()` for scope, `fundamentals_slice()`
    for the fetch loop, and through it `fundamentals_debt.compute_debt` /
    `select_targets` for the bounded oldest-first batch and
    `metadata_cache.save_info_cache` for the locked atomic merge-write. The
    only new code here is the record it assembles.

    What it does NOT do, by construction rather than by discipline: it never
    calls `ingest()`, so `daily_bars`, `market_store`, and
    `corporate_actions.detect_adjustment` are never reached and not one bar is
    downloaded or written. It reads positions.csv through `_held_tickers` to
    learn which names the fleet owns — read-only, no network, no
    `load_portfolio_state` (see that helper's docstring) — and writes no
    portfolio file of any kind.

    It is NOT, however, write-free outside the metadata cache. Resolving the
    DEFAULT scope calls `fleet_universe()` -> `get_todays_scan_universe()`,
    and `universe_provider` refreshes its own gitignored ticker-list cache,
    `data/universe_cache.json`, as a side effect. That write is pre-existing
    and shared — the nightly `ingest()` and every scan trigger exactly the
    same refresh through the same call — and it holds only ticker lists and
    counts, no portfolio, position or decision data. Stated here because
    "metadata-only" would otherwise read as "touches one file". Passing an
    explicit `tickers` list skips scope resolution and therefore that write
    too.

    The returned record deliberately OMITS `covered`/`healed`/`quarantined`/
    `holes_filled` instead of reporting them as zero: a zero there would read
    as a bar ingest that covered nothing, which is exactly the wrong
    conclusion to hand a future reader.
    """
    t0 = time.monotonic()
    if now_date is None:
        now_date = dt.date.today()
    if tickers is None:
        tickers = fleet_universe()
    tickers = sorted({str(t).strip().upper() for t in tickers if str(t).strip()})

    refreshed = fundamentals_slice(tickers, now_date=now_date,
                                   fetch_info=fetch_info)

    log = {
        "mode": FUNDAMENTALS_ONLY_MODE,
        "requested": len(tickers),
        "fundamentals_refreshed": refreshed,
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    if _LAST_FUNDAMENTALS_DEBT is not None:
        log["fundamentals_debt"] = _LAST_FUNDAMENTALS_DEBT
    if _LAST_FUNDAMENTALS_PERSISTED is not None:
        log["cache_persisted"] = _LAST_FUNDAMENTALS_PERSISTED
    logger.info("ingest_daily: %s", log)
    return log


def _ingest_log_path() -> Path:
    """The `data/market_store/meta/ingest_log.jsonl` sidecar (one JSON line
    per run), resolved the same MCR_DATA_DIR-aware way market_store.py's
    `store_dir()` does -- NOT re-imported from there, so this stays a pure
    path computation with no import-time coupling to market_store's own
    module-level state."""
    data_dir = Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))
    return data_dir / "market_store" / "meta" / "ingest_log.jsonl"


def run_post_ingest_grading() -> dict:
    """Local-only evaluation pass over the bar store the ingest just wrote.

    It reads the store and append-only cohort ledgers and imports no
    analysis/trading/quote path. It runs only AFTER the ingest record is
    appended: on 2026-10-22 the VPS grading pass outlasted the wrapper's
    watchdog, the kill landed before the record was written, and a run that
    had already stored fresh bars looked like a missed ingest to catch-up.
    Fail-soft: a grading failure is logged and can never change ingest
    success. Grading is idempotent, so running it even when the ingest wrote
    nothing lets a later run finish evidence already present in the store.
    """
    try:
        from evaluation_runtime import grade_after_ingest
        return grade_after_ingest()
    except Exception as e:
        logger.exception(
            "EVALUATION TELEMETRY FAILURE after ingest; ingest remains successful (%s)",
            e,
        )
        return {"errors": 1}


def run_post_ingest_trueup() -> dict:
    """Restate each desk's recent daily rows at the official closes just stored.

    A row written by the 16:15 Update carries after-hours trades and Yahoo's provisional
    closes; once the session's bars are in the store the row is that session's close
    (session_rows). Fail-soft: a desk that can't be trued up keeps its rows and never
    changes ingest success.
    """
    try:
        from session_rows import true_up_fleet
        return true_up_fleet()
    except Exception as e:
        logger.exception("daily rows not trued up after ingest; ingest remains successful (%s)", e)
        return {"error": str(e)}


def _graceful_sigterm(signum, frame):
    # Raised at a bytecode boundary, so an open ledger append finishes its
    # line and its `with` block closes the file before the process exits.
    raise SystemExit(143)


def _append_ingest_log(record: dict, now=None) -> None:
    """Append one JSON line (the `ingest()` return dict plus a timestamp) to
    the ingest log sidecar. Best-effort and non-fatal: this runs after the
    ingest itself has already completed successfully, so a logging failure
    (e.g. a read-only filesystem) must never turn a completed run into a
    reported crash -- mirrors `_save_info_cache`'s own non-fatal handling."""
    try:
        if now is None:
            now = dt.datetime.now()
        path = _ingest_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": now.isoformat(), **record})
        with open(path, "a") as f:
            f.write(line + "\n")
    except Exception as e:
        logger.warning("ingest_daily: failed to append ingest_log (%s)", e)


def main(argv=None) -> int:
    import argparse
    import signal

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(
        description="Nightly bar-store ingest (default), or a metadata-only "
                    "maintenance refresh.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--fundamentals-only", action="store_true",
        help="refresh the shared .info cache ONLY — never downloads or writes "
             "bars, never touches portfolio state. Resolving the fleet scope "
             "does refresh the gitignored data/universe_cache.json ticker "
             "list, exactly as the nightly ingest and every scan already do. "
             "Takes the same lock as the nightly ingest and exits 75 if that "
             "lock is held.")
    modes.add_argument(
        "--skip-grading", action="store_true",
        help="run the bar ingest and append its record, but leave evaluation "
             "grading to a separate --grade-only step (cron/ingest.sh gives "
             "that step its own deadline).")
    modes.add_argument(
        "--grade-only", action="store_true",
        help="run only the local evaluation grading pass over the existing "
             "bar store; never ingests and never writes an ingest record. "
             "SIGTERM ends it cleanly between ledger writes.")
    args = parser.parse_args(argv)

    if args.fundamentals_only:
        # Fail CLOSED on contention. `cron/ingest.sh` exits 0 when it finds the
        # lock because a skipped nightly run is routine; a skipped SUPERVISED
        # run is not -- an operator draining a backlog in batches must be able
        # to tell "did nothing" from "did the work", so this exits non-zero.
        try:
            with ingest_lock():
                result = fundamentals_only()
                _append_ingest_log(result)
        except IngestLockBusy as e:
            logger.error("ingest_daily: %s", e)
            print({"mode": FUNDAMENTALS_ONLY_MODE, "error": "lock_busy"})
            raise SystemExit(75)          # EX_TEMPFAIL — retry later
        print(result)
        # Fetched-but-not-stored is a FAILURE, not a degraded success: the
        # records are gone and the backlog did not move, so the caller must
        # not treat this batch as progress.
        if result.get("cache_persisted") is False:
            raise SystemExit(74)          # EX_IOERR
        return 0

    if args.grade_only:
        signal.signal(signal.SIGTERM, _graceful_sigterm)
        print({"mode": "grade_only", **run_post_ingest_grading()})
        return 0

    # ingest() isolates every per-ticker failure internally (see its
    # docstring) and always returns a result dict on a normal run -- an
    # exception escaping here means the ingest itself could not run (broken
    # store, import error, etc.), which SHOULD propagate as a non-zero exit;
    # a merely degraded run (high `quarantined`, low `covered`) is reported
    # in the JSON line below, never a process failure. The record is appended
    # BEFORE grading so telemetry can never cost a completed ingest its record.
    result = ingest()
    _append_ingest_log(result)
    print(result, flush=True)
    print({"session_rows": run_post_ingest_trueup()}, flush=True)
    if not args.skip_grading:
        run_post_ingest_grading()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
