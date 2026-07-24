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
         for why "adjustment" and "error" must never be confused).
       - "none": routine day-to-day drift. Upsert the fresh rows.
  3. Assemble every ticker's frame and call `market_store.write_bars()`
     exactly once for the whole run (not per-ticker).

Per-ticker try/except isolation: one ticker's fetch/parse failure is logged
and skipped, never aborts the run. `fetch` is injectable (default
`yf_session.cached_download`) so tests never touch the network.

Callers MUST scope `tickers` to currently-active names (see market_store's
`holes()` docstring — the store has no delisting concept and will show
ever-growing holes for anything no longer active). `fleet_universe()` is the
supported way to build that scope: every ACTIVE desk's today's-scan universe,
unioned with every book's currently-held tickers, so a name is never dropped
from ingestion just because discovery rotated off it while it's still owned.
"""
import datetime as dt
import json
import logging
import math
import os
import pickle
import time
from pathlib import Path

import pandas as pd

import market_store as ms
from corporate_actions import detect_adjustment
from data_files import get_positions_file
from portfolio_registry import list_portfolios
from universe_provider import get_todays_scan_universe
from yf_session import cached_download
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
    """The SAME `data/yf_cache/` directory stock_discovery.StockDiscovery
    reads/writes at scan time -- computed the way market_store.py resolves
    its data dir (MCR_DATA_DIR-aware per call) rather than stock_discovery's
    module-level `DATA_DIR` constant, which is fixed at import time and never
    reads MCR_DATA_DIR. Using stock_discovery's constant directly would make
    every test here write into the REAL production cache file instead of the
    test's tmp_path."""
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data")) / "yf_cache"


def _info_cache_file() -> Path:
    return _info_cache_dir() / "stock_info_cache.pkl"


def _load_info_cache() -> dict:
    """Read the on-disk fundamentals cache: `ticker -> (info_dict,
    timestamp)`, the exact schema stock_discovery._disk_info_cache uses.
    Missing/corrupt file -> empty dict, never raises (mirrors
    StockDiscovery._load_disk_info_cache's own failure handling)."""
    path = _info_cache_file()
    if not path.exists():
        return {}
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception as e:
        logger.warning("ingest_daily: failed to load fundamentals cache (%s)", e)
        return {}


def _save_info_cache(cache: dict) -> None:
    """Persist the fundamentals cache atomically: write to a temp file in the
    same directory, then os-replace it over the target -- the identical
    technique StockDiscovery._save_disk_info_cache uses (Phase 0), so a crash
    mid-write leaves the previous cache byte-identical instead of truncated."""
    try:
        cache_dir = _info_cache_dir()
        cache_dir.mkdir(parents=True, exist_ok=True)
        path = _info_cache_file()
        tmp = path.with_suffix(".pkl.tmp")
        try:
            with open(tmp, "wb") as f:
                pickle.dump(cache, f)
            tmp.replace(path)  # atomic on same filesystem
        finally:
            tmp.unlink(missing_ok=True)  # no-op after a successful replace
    except Exception as e:
        logger.warning("ingest_daily: failed to save fundamentals cache (%s)", e)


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
    import yfinance as yf
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(lambda: yf.Ticker(ticker).info)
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
    universe = sorted({str(t).strip().upper() for t in universe if str(t).strip()})
    if not universe:
        return 0
    if fetch_info is None:
        fetch_info = _default_fetch_info
    if per_day is None:
        per_day = math.ceil(len(universe) / _FUNDAMENTALS_TTL_DAYS)
    if per_day <= 0:
        return 0
    if now_date is None:
        now_date = dt.date.today()
    now_ts = dt.datetime.combine(now_date, dt.time()).timestamp()

    cache = _load_info_cache()

    def _as_of(ticker):
        entry = cache.get(ticker)
        return entry[1] if entry is not None else -1.0  # unseen sorts oldest-first

    targets = sorted(universe, key=_as_of)[:per_day]

    refreshed = 0
    dirty = False
    for ticker in targets:
        try:
            info = fetch_info(ticker)
        except Exception as e:
            logger.warning("ingest_daily: fundamentals fetch failed for %s (%s)", ticker, e)
            continue
        if not info:
            continue
        cache[ticker] = (info, now_ts)
        dirty = True
        refreshed += 1

    if dirty:
        _save_info_cache(cache)
    return refreshed


def ingest(tickers: list = None, now_date=None, fetch=None, fetch_info=None) -> dict:
    """Run one ingest pass. See module docstring for phase order.

    Args:
        tickers: tickers to ingest this run. Defaults to `fleet_universe()`
            — callers passing an explicit list MUST scope it to currently
            active names (see module docstring).
        now_date: "today" for this run (holes/staleness bookkeeping).
            Defaults to `datetime.date.today()`.
        fetch: injectable download function, `fetch(ticker, **kwargs) ->
            DataFrame`. Defaults to `yf_session.cached_download`. Tests
            always inject a mock — no network in any test.
        fetch_info: injectable `.info` fetch, `fetch_info(ticker) -> dict`,
            passed through to `fundamentals_slice()`. Defaults to
            `_default_fetch_info`. Tests always inject a mock — no network
            in any test.

    Returns:
        The ingest_log record: {requested, covered, healed, quarantined,
        holes_filled, elapsed_s, throttled, fundamentals_refreshed}.
    """
    t0 = time.monotonic()
    if fetch is None:
        fetch = cached_download
    if now_date is None:
        now_date = dt.date.today()
    if tickers is None:
        tickers = fleet_universe()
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

    requested = len(tickers)
    covered = 0
    healed = 0
    quarantined = 0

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
                fresh = _yf_to_store_rows(ticker, raw)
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
            fresh = _yf_to_store_rows(ticker, raw)
            if fresh.empty:
                logger.warning("ingest_daily: empty fetch for %s, skipping this run", ticker)
                continue

            overlap_tail = stored_sorted.tail(_OVERLAP_BARS)[["date", "close"]]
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
                full_fresh = _yf_to_store_rows(ticker, full_raw)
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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # ingest() isolates every per-ticker failure internally (see its
    # docstring) and always returns a result dict on a normal run -- an
    # exception escaping here means the ingest itself could not run (broken
    # store, import error, etc.), which SHOULD propagate as a non-zero exit;
    # a merely degraded run (high `quarantined`, low `covered`) is reported
    # in the JSON line below, never a process failure.
    _result = ingest()
    _append_ingest_log(_result)
    print(_result)
