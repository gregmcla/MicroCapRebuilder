#!/usr/bin/env python3
"""
DataFrame-level disk cache for yfinance downloads.

yfinance ≥ 0.2.50 uses curl_cffi internally and rejects custom requests-cache
sessions. This module caches the *output* DataFrames to disk instead.

- Tiered TTL: 4h during US market hours (9:30-16:00 ET), 12h overnight.
  Override globally via YF_CACHE_TTL_SECONDS env var (used by tests + manual
  cache stretching when yfinance is rate-limiting).
- sweep_stale_cache() bounds the cache dir; call it at scan start.
- Backend: pickle files in data/yf_cache/
- Thread-safe: uses file-level locking via a lock dict
- Defense: content validation rejects MultiIndex DataFrames whose ticker label
  doesn't match the request (Fix 19a).
- Observability: every read/write/eviction emits a structured log event via
  cache_layer.CacheLogger.

Usage:
    from yf_session import cached_download
    df = cached_download("AAPL", period="1y", progress=False)
    df = cached_download(["AAPL", "MSFT"], period="3mo", progress=False)
    # Scan-only opt-in to the local bar store (never for live/execute paths):
    df = cached_download("AAPL", period="3mo", allow_store=True, progress=False)
"""

import hashlib
import os
import pickle
import threading
import time
from pathlib import Path
from typing import Union

import pandas as pd
import yfinance as yf

from cache_layer import TTL, bars_ttl, get_logger
from logging_setup import get_logger as _get_diag_logger
import metadata_cache

_diag = _get_diag_logger(__name__)

# Store read-through (Phase 3.6, opt-in per 3.6 review): serves single-ticker
# scan windows from the local Parquet bar store so scans never hit the
# network — but ONLY for callers that explicitly pass allow_store=True to
# cached_download(). Default is False, so every existing caller (risk_layer's
# Layer-1 liquidity/momentum-fade sell checks, market_regime, execute path,
# benchmark refresh, macro_context, and every scan/scorer call site until they
# opt in) is structurally unaffected and keeps going to network/disk-cache.
# This is what enforces the Phase-3 invariant "the store MUST NEVER serve the
# execute/live path" — the live paths simply never pass the flag.
# _STORE_MIN_BARS is a floor beneath which a thin store must not be trusted to
# stand in for a real fetch (60-day momentum window needs headroom). MCR_STORE_
# READTHROUGH is an instant-rollback kill switch — set to "0" to force network
# for everything, unchanged from pre-Phase-3 behavior.
_STORE_MIN_BARS = 40


def _store_readthrough_enabled() -> bool:
    return os.environ.get("MCR_STORE_READTHROUGH", "1") != "0"


_CACHE_DIR = Path(__file__).parent.parent / "data" / "yf_cache"
# Optional global override for tests / manual cache stretching. When set, it
# takes precedence over the tiered intraday/overnight values; leave unset for
# normal operation so bars_ttl() chooses based on market hours.
_TTL_OVERRIDE: int | None = (
    int(os.environ["YF_CACHE_TTL_SECONDS"])
    if os.environ.get("YF_CACHE_TTL_SECONDS")
    else None
)
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()

# Process-wide serialization of the actual yf.download call (2026-07-23 scan
# audit). Per-key locks (_locks) only serialize identical requests; distinct
# tickers/chunks download concurrently, so a scan + an API request + an analyze
# can stampede Yahoo at once, and yfinance's result state (shared._DFS) is a
# module global that overlapping downloads corrupt.
#
# The worker owns this lock until yf.download REALLY returns. The caller may
# time out first (Python cannot cancel a running thread), but in that case the
# timed-out worker keeps exclusivity and _DOWNLOAD_STUCK makes later callers
# fail fast. The old implementation released the lock when join() timed out,
# abandoning a live curl worker and starting another one for the next chunk.
# A stale-watchlist Analyze consequently accumulated hundreds of Yahoo sockets.
_DOWNLOAD_LOCK = threading.Lock()
_DOWNLOAD_STUCK = threading.Event()
_DOWNLOAD_STATE_LOCK = threading.Lock()
_DOWNLOAD_LOCK_POLL_SECONDS = 0.1
_CACHED_DOWNLOAD_TIMEOUT_SECONDS = 60
_log = get_logger("yf_bars")


def _serialized_download(
    tickers: Union[str, list],
    *,
    hard_timeout_s: float,
    **kwargs,
) -> pd.DataFrame:
    """Run one yf.download without ever overlapping an abandoned worker.

    ``hard_timeout_s`` bounds the caller, not the unkillable Python thread. If
    the bound expires, the worker continues to own ``_DOWNLOAD_LOCK`` and all
    later callers return an empty frame until it exits. This turns a provider
    hang into reduced coverage/circuit-breaker behavior instead of a socket and
    thread amplification loop.
    """
    deadline = time.monotonic() + max(0.0, float(hard_timeout_s))
    if _DOWNLOAD_STUCK.is_set():
        _diag.warning(
            "yf.download suppressed while a timed-out transport is still running for %s",
            tickers,
        )
        return pd.DataFrame()

    # Healthy concurrent calls retain the existing serialized behavior. Poll
    # instead of blocking blindly so a caller already waiting on the lock can
    # observe that the owner timed out and fail fast too.
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _diag.warning("yf.download admission timed out for %s", tickers)
            return pd.DataFrame()
        if _DOWNLOAD_LOCK.acquire(timeout=min(_DOWNLOAD_LOCK_POLL_SECONDS, remaining)):
            break
        if _DOWNLOAD_STUCK.is_set():
            _diag.warning(
                "yf.download suppressed while a timed-out transport is still running for %s",
                tickers,
            )
            return pd.DataFrame()

    result = [pd.DataFrame()]
    completed = threading.Event()

    def _do_download() -> None:
        try:
            call_kwargs = dict(kwargs)
            # yfinance/curl gets its own transport bound as the first line of
            # defense. The outer join remains the hard caller-side safeguard.
            call_kwargs.setdefault("timeout", min(remaining, 10.0))
            downloaded = yf.download(tickers, **call_kwargs)
            if isinstance(downloaded, pd.DataFrame):
                result[0] = downloaded
        except Exception as e:
            _diag.warning("yf.download failed for %s: %s", tickers, e)
        finally:
            # Completion and caller quarantine marking share one state lock.
            # Thread teardown may still be alive after yf.download returned;
            # is_alive() cannot safely identify transport ownership here.
            with _DOWNLOAD_STATE_LOCK:
                completed.set()
                _DOWNLOAD_STUCK.clear()
                _DOWNLOAD_LOCK.release()

    worker = threading.Thread(target=_do_download, daemon=True)
    try:
        worker.start()
    except Exception:
        _DOWNLOAD_LOCK.release()
        raise
    worker.join(timeout=max(0.0, deadline - time.monotonic()))
    with _DOWNLOAD_STATE_LOCK:
        pending = not completed.is_set()
        if pending:
            _DOWNLOAD_STUCK.set()
    if pending:
        ticker_label = tickers if isinstance(tickers, str) else f"{len(tickers)} tickers"
        _diag.warning(
            "yf.download timed out after %ss for %s; suppressing new downloads until transport exits",
            hard_timeout_s, ticker_label,
        )
        return pd.DataFrame()
    return result[0]


def _current_ttl() -> int:
    """Pick the right TTL: env override beats tiered, tiered picks intraday vs overnight."""
    if _TTL_OVERRIDE is not None:
        return _TTL_OVERRIDE
    return bars_ttl()


def sweep_stale_cache(max_age_s: int | None = None) -> int:
    """Delete bars-cache pickle files older than max_age_s (default: overnight TTL).

    The per-request keys accumulate forever otherwise — production had 18k files /
    6.3 GB, 92% of them stale. Anything older than the overnight TTL can never be a
    valid hit, so it's safe to remove. Skips the shared stock_info_cache.pkl.
    Returns the number of files deleted. Call once at scan start, not per download.
    """
    if max_age_s is None:
        max_age_s = TTL.BARS_OVERNIGHT
    if not _CACHE_DIR.exists():
        return 0
    now = time.time()
    deleted = 0
    for f in _CACHE_DIR.glob("*.pkl"):
        if f.name == metadata_cache.INFO_CACHE_BASENAME:
            continue
        try:
            if now - f.stat().st_mtime > max_age_s:
                f.unlink(missing_ok=True)
                deleted += 1
        except OSError:
            continue
    if deleted:
        _diag.info("swept %d stale bars-cache files (older than %ds)", deleted, max_age_s)
    return deleted


def _get_lock(key: str) -> threading.Lock:
    with _locks_lock:
        if key not in _locks:
            _locks[key] = threading.Lock()
        return _locks[key]


def cached_download(
    tickers: Union[str, list],
    period: str = "1y",
    *,
    allow_store: bool = False,
    not_before: float | None = None,
    **kwargs,
) -> pd.DataFrame:
    """
    Download price data with disk caching.

    Args:
        tickers: Single ticker string or list of tickers
        period:  yfinance period string ("1y", "3mo", etc.)
        not_before: Optional epoch seconds. A cache entry written before this
            instant is treated as expired even if it is inside the TTL. The
            nightly ingest passes the most recent 17:00 ET final-bar cutoff
            so a frame downloaded mid-session (a still-changing daily
            candle) can never be served as the session's final bar
            (2026-09-25 incident: a morning ingest filled this cache and the
            17:00 run stored partial-day bars for ~540 tickers). Consumed
            here; never forwarded to yf.download() and not part of the key.
        allow_store: Opt-in to the local bar-store read-through (Phase 3.6).
            Default False — network/disk-cache path only. Callers on the live
            decision path (risk_layer sell-signal checks, market_regime,
            execute, benchmark, macro) must NEVER pass this. Consumed here;
            never forwarded to yf.download().
        **kwargs: Passed through to yf.download()

    Returns:
        DataFrame of OHLCV data (may be empty on error)
    """
    # Store read-through (Phase 3.6, opt-in): serve the scan's scoring windows
    # from the local bar store so scans never hit the network. Requires
    # allow_store=True AND single-ticker; 5d and the live/execute path always
    # fall through unchanged (they never pass allow_store). Import
    # SCAN_PERIODS from market_store (never mirror it locally) so the scan-set
    # definition can't drift between the two modules.
    if allow_store and isinstance(tickers, str) and _store_readthrough_enabled():
        try:
            from market_store import SCAN_PERIODS, read_bars_dict, period_to_sessions
            if period in SCAN_PERIODS:
                need = period_to_sessions(period)
                # NOTE: min(need, _STORE_MIN_BARS) is period-agnostic — a 2y
                # request (need=504) is satisfied by as few as 40 rows, far
                # short of the 504 the period implies. Fine for today's 3mo/6mo
                # scan callers; revisit before a long-window consumer opts in.
                d = read_bars_dict([tickers], lookback_sessions=need)
                got = d.get(tickers)
                if got is not None and len(got) >= min(need, _STORE_MIN_BARS):
                    return got
        except Exception as e:
            _diag.warning("store read-through miss for %s (%s): %s", tickers, period, e)

    _CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # Build a stable cache key
    ticker_str = tickers if isinstance(tickers, str) else " ".join(sorted(tickers))
    key_parts = f"{ticker_str}|{period}|{sorted(kwargs.items())}"
    cache_key = hashlib.md5(key_parts.encode()).hexdigest()
    cache_file = _CACHE_DIR / f"{cache_key}.pkl"

    expected_tickers = (
        {tickers.upper()} if isinstance(tickers, str) else {t.upper() for t in tickers}
    )

    lock = _get_lock(cache_key)
    ttl = _current_ttl()
    with lock:
        # Cache hit?
        if cache_file.exists():
            mtime = cache_file.stat().st_mtime
            age = time.time() - mtime
            if not_before is not None and mtime < not_before:
                _log.miss(cache_key, reason="before_cutoff", age_s=int(age), ttl=ttl, ticker=ticker_str)
            elif age < ttl:
                try:
                    with open(cache_file, "rb") as f:
                        cached_df = pickle.load(f)
                    if _content_matches_tickers(cached_df, expected_tickers):
                        _log.hit(cache_key, age, ticker=ticker_str, period=period, ttl=ttl)
                        return cached_df
                    _log.evict(cache_key, reason="content_mismatch", ticker=ticker_str)
                    print(
                        f"Warning: cache content mismatch for {tickers} ({cache_key[:8]}); "
                        "deleting and refetching"
                    )
                    cache_file.unlink(missing_ok=True)
                except OSError as e:
                    # Audit 0.3: a transient IO/fd condition (Errno 24 "Too many
                    # open files" under a cron scan) is NOT corruption. Deleting
                    # the file here forced a re-download → more fds → more Errno
                    # 24 → a self-amplifying data-destruction spiral. Leave the
                    # valid cache in place and fall through to a normal miss.
                    _log.miss(cache_key, reason="io_error", error=str(e), ticker=ticker_str)
                    _diag.warning("transient IO error reading cache (kept, not evicted): %s", e)
                except Exception as e:
                    _log.evict(cache_key, reason="corrupt", error=str(e))
                    _diag.warning("corrupt cache file, removing: %s", e)
                    cache_file.unlink(missing_ok=True)
            else:
                _log.miss(cache_key, reason="ttl_expired", age_s=int(age), ttl=ttl, ticker=ticker_str)
        else:
            _log.miss(cache_key, reason="absent", ticker=ticker_str, period=period)

        # Cache miss — the worker retains process-wide exclusivity even if the
        # caller times out, so a hung curl transport cannot spawn successors.
        df = _serialized_download(
            tickers,
            period=period,
            hard_timeout_s=_CACHED_DOWNLOAD_TIMEOUT_SECONDS,
            **kwargs,
        )

        # Persist non-empty results — but only if the response actually matches the request.
        # yfinance has historically returned wrong-ticker data on rare race/rate-limit paths;
        # writing that to disk poisons future scoring with hallucinated prices (HUT@$74 incident).
        if not df.empty:
            if not _content_matches_tickers(df, expected_tickers):
                _log.evict(cache_key, reason="download_mismatch", ticker=ticker_str)
                print(
                    f"Warning: yf.download returned mismatched ticker data for {tickers}; "
                    "discarding response, not caching"
                )
                return pd.DataFrame()
            try:
                with open(cache_file, "wb") as f:
                    pickle.dump(df, f)
                _log.write(cache_key, size_bytes=cache_file.stat().st_size, ticker=ticker_str, period=period)
            except Exception as e:
                _diag.warning("failed to write cache file: %s", e)

        return df


def uncached_download(
    tickers: Union[str, list],
    period: str = "1d",
    *,
    timeout_s: int = 20,
    **kwargs,
) -> pd.DataFrame:
    """Fetch a live yfinance frame without reading or writing the disk cache.

    Execution pricing cannot use ``cached_download``: even the intraday cache
    TTL is hours long, while a simulated fill needs a quote measured in
    minutes. This helper still shares the process-wide download lock and the
    ticker-content guard with the cached path, so a live request cannot race a
    scan or accept a wrong-ticker frame.
    """
    df = _serialized_download(
        tickers,
        period=period,
        hard_timeout_s=timeout_s,
        **kwargs,
    )
    expected = (
        {tickers.upper()}
        if isinstance(tickers, str)
        else {str(t).upper() for t in tickers}
    )
    if not df.empty and not _content_matches_tickers(df, expected):
        _diag.warning(
            "uncached yf.download returned mismatched ticker data for %s; discarded",
            tickers,
        )
        return pd.DataFrame()
    return df


def _content_matches_tickers(df: pd.DataFrame, expected: set[str]) -> bool:
    """
    Verify a cached/downloaded DataFrame actually contains data for the requested tickers.

    yfinance returns MultiIndex columns when group_by='ticker' or when multiple tickers
    are requested; the second level of that index carries the ticker symbol. If that
    label set diverges from what we asked for, the file was poisoned (e.g. HUT cache
    file ended up holding MNDY data) and must be rejected.

    For single-ticker, non-MultiIndex DataFrames there's no ticker label embedded, so
    we can't verify; return True (no signal either way).
    """
    if df is None or df.empty:
        return True
    if not isinstance(df.columns, pd.MultiIndex):
        return True
    # Try every level except the first ('Close','High',...) — ticker can sit at level 0 or 1
    expected_upper = {t.upper() for t in expected}
    for level in range(df.columns.nlevels):
        labels = {str(v).upper() for v in df.columns.get_level_values(level)}
        # skip OHLCV-style levels
        if labels & {"CLOSE", "HIGH", "LOW", "OPEN", "VOLUME", "ADJ CLOSE"}:
            continue
        if labels and labels.issubset(expected_upper):
            return True
        if labels and not (labels & expected_upper):
            return False
    return True


def clear_cache() -> int:
    """Remove all cached files. Returns number of files deleted."""
    if not _CACHE_DIR.exists():
        return 0
    deleted = 0
    for f in _CACHE_DIR.glob("*.pkl"):
        f.unlink(missing_ok=True)
        deleted += 1
    return deleted


# ---------------------------------------------------------------------------
# Legacy shim — older code that calls get_session() will get None, which is
# the same as not passing a session (yfinance uses its own curl_cffi session).
# ---------------------------------------------------------------------------
def get_session():
    """Deprecated. yfinance now manages its own session via curl_cffi."""
    return None
