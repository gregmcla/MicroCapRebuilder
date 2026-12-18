#!/usr/bin/env python3
"""
Stock Discovery Module for GScott.

Automatically discovers new trading candidates through multiple scan types:
- Momentum Breakouts: Stocks near 52-week highs with volume surge
- Oversold Bounces: Quality stocks at oversold RSI levels recovering
- Sector Leaders: Top performers in leading sectors
- Volume Anomalies: Unusual accumulation signals

Usage:
    from stock_discovery import StockDiscovery

    discovery = StockDiscovery()
    candidates = discovery.run_all_scans()
"""

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Set
import warnings

import numpy as np
import pandas as pd
from price_layer import company_info, daily_bars, live_quotes, live_quotes_available
import metadata_cache

warnings.filterwarnings("ignore", category=FutureWarning)

# yfinance logs 401/429/404 at ERROR via its internal logger — the ONLY channel
# that carries Yahoo's rate-limit and delisting signals (yf.download never raises
# them). Silencing it to CRITICAL (the old behavior) left cached_download unable
# to tell "throttled, back off" from "delisted" from "empty", so a throttled scan
# could only respond by fetching MORE. Install a handler that classifies those
# records into counters and swallows them — the signal is captured, the stdout
# stays quiet. Consuming the counters (gating the 1y fallback, a breaker) is Phase 2.
from yf_throttle import install_throttle_monitor
install_throttle_monitor()

# ─── Transport correctness (Phase 2) ───────────────────────────────────────────
# Bound the throttle-amplification loop. Smaller chunks fail fast under the 60s
# download timeout (a 200-chunk was a coin flip); a circuit breaker stops the
# prewarm after N consecutive throttled chunks instead of hammering a provider
# that is refusing us; backoff is exponential, not a flat 5s. All env-overridable.
PREWARM_CHUNK_SIZE = int(os.environ.get("YF_CHUNK_SIZE", "50"))
CIRCUIT_BREAK_AFTER = int(os.environ.get("YF_CIRCUIT_BREAK_AFTER", "3"))
BACKOFF_BASE_S = int(os.environ.get("YF_BACKOFF_BASE_S", "5"))
BACKOFF_CAP_S = int(os.environ.get("YF_BACKOFF_CAP_S", "60"))

# Phase 3.10: a store that's warm GLOBALLY (fresh newest session) can still be
# useless for THIS desk if the desk's universe is mostly names the store never
# ingested (e.g. a desk whose universe rotated onto names outside fleet_universe(),
# or a store that's only been running a few nights). Without a floor, that thin
# coverage silently skips the network prewarm entirely, leaving _price_cache thin
# for the rest of the scan (see _load_universe_from_store below). Per-desk
# override: config["discovery"]["store_coverage_floor"].
_STORE_UNIVERSE_COVERAGE_FLOOR = 0.5


def _backoff_seconds(consecutive_throttled: int) -> float:
    """Exponential backoff (capped) for consecutive throttled chunks. Backing
    OFF — not fetching more — is the correct response to being rate-limited."""
    if consecutive_throttled <= 0:
        return 0.0
    return float(min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** (consecutive_throttled - 1))))

# ─── Paths ────────────────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
CONFIG_FILE = DATA_DIR / "config.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.jsonl"
CORE_WATCHLIST_FILE = DATA_DIR / "core_watchlist.jsonl"


class DiscoverySource(Enum):
    """Source of stock discovery."""
    CORE = "CORE"
    MOMENTUM_BREAKOUT = "MOMENTUM_BREAKOUT"
    OVERSOLD_BOUNCE = "OVERSOLD_BOUNCE"
    SECTOR_LEADER = "SECTOR_LEADER"
    VOLUME_ANOMALY = "VOLUME_ANOMALY"
    RELATIVE_VOLUME_SURGE = "RELATIVE_VOLUME_SURGE"
    SCREENER = "SCREENER"


@dataclass
class DiscoveredStock:
    """A discovered stock candidate."""
    ticker: str
    source: str
    discovery_score: float
    sector: str
    market_cap_m: float
    avg_volume: int
    current_price: float
    momentum_20d: float
    rsi_14: float
    volume_ratio: float
    near_52wk_high_pct: float
    discovered_date: str
    notes: str


def load_config(portfolio_id: str = None) -> dict:
    """Load configuration, optionally portfolio-scoped."""
    if portfolio_id:
        from data_files import load_config as load_config_from_files
        return load_config_from_files(portfolio_id)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {}


def calculate_rsi(prices: pd.Series, period: int = 14) -> float:
    """Calculate RSI for a price series."""
    if len(prices) < period + 1:
        return 50.0

    delta = prices.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    avg_gain = gain.ewm(span=period, adjust=False).mean()
    avg_loss = loss.ewm(span=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.inf)
    rsi = 100 - (100 / (1 + rs))

    return float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0


def _compute_rsi_series(prices: pd.Series, period: int = 14) -> pd.Series:
    """Compute the full RSI series vectorially (single pass, O(n)).

    This is ~100× faster than the naive approach of calling calculate_rsi()
    repeatedly for each bar, which recomputes the entire ewm from scratch each call.
    """
    if len(prices) < period + 1:
        return pd.Series([50.0] * len(prices), index=prices.index)

    delta = prices.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    avg_gain = gain.ewm(span=period, adjust=False).mean()
    avg_loss = loss.ewm(span=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.inf)
    return 100 - (100 / (1 + rs))


def _sector_matches(yf_sector: str, filter_sectors: list) -> bool:
    """
    Fuzzy sector match: handles mismatches like "Communication" vs "Communication Services".
    Returns True if the yfinance sector string contains any filter string, or vice versa.
    """
    if not yf_sector:
        return False
    yf_lower = yf_sector.lower()
    return any(
        f.lower() in yf_lower or yf_lower in f.lower()
        for f in filter_sectors
    )


def prewarm_info_for_tickers(
    tickers: List[str],
    max_workers: int = 8,
    timeout: float = 5.0,
    config: Optional[dict] = None,
) -> Dict[str, dict]:
    """
    Fetch yfinance .info for a list of tickers in parallel.
    Returns a dict mapping ticker -> info dict.
    Caps at 500 tickers; shuffles first to avoid alphabetical bias.
    Used by unified_analysis.py to pre-warm info before scoring.

    Per-ticker timeout is enforced via future.result(timeout=...). When the
    caller-side timeout fires, the worker thread continues until yfinance's
    own HTTP timeout returns (~10s), then the executor reclaims it. No leaked
    daemon threads, no zombie accumulation across long-running API processes.

    Stage 1 flag ON: zero `.info` network calls and zero writes. Analyze runs
    against the shared caches that ingest_daily keeps refreshed; refreshing
    them is that job's responsibility, not Analyze's. Resolution goes through
    the canonical bulk resolver (`metadata_cache.resolve` + `info_view`), which
    reads both the `.info` pickle and the sector map once for the whole list.
    """
    import concurrent.futures
    import random as _random

    if metadata_cache.hydrate_all_enabled(config):
        resolution = metadata_cache.resolve(tickers)
        info_cache: Dict[str, dict] = {
            raw: metadata_cache.info_view(resolution, raw) for raw in tickers
        }
        resolved_n = sum(1 for v in info_cache.values() if v)
        print(f"  prewarm_info_for_tickers: {resolved_n}/{len(info_cache)} "
              f"resolved locally, 0 .info fetches")
        return info_cache

    shuffled = list(tickers)
    _random.shuffle(shuffled)
    to_fetch = shuffled[:500]

    info_cache: Dict[str, dict] = {}

    def _fetch_one(ticker: str) -> tuple:
        try:
            return ticker, company_info(ticker)
        except Exception as e:
            print(f"Warning: info fetch failed for {ticker}: {e}")
            return ticker, {}

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_fetch_one, t): t for t in to_fetch}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                _t, info = future.result(timeout=timeout)
                info_cache[ticker] = info
            except concurrent.futures.TimeoutError:
                info_cache[ticker] = {}
                # Worker thread will free up when yfinance's HTTP timeout returns;
                # ThreadPoolExecutor reuses it for the next ticker.
            except Exception as e:
                info_cache[ticker] = {}
                print(f"Warning: prewarm future failed for {ticker}: {e}")

    elapsed = time.time() - t0
    print(f"  prewarm_info_for_tickers: {len(info_cache)} tickers in {elapsed:.1f}s")
    return info_cache


class StockDiscovery:
    """
    Discovers new stock candidates through multiple scanning strategies.

    Uses yfinance for data (no external API keys required).
    Now uses dynamic universe from UniverseProvider instead of hardcoded list.
    """

    # Sector ETFs for rotation analysis
    SECTOR_ETFS = {
        "Technology": "XLK",
        "Financials": "XLF",
        "Healthcare": "XLV",
        "Consumer Discretionary": "XLY",
        "Industrials": "XLI",
        "Energy": "XLE",
        "Materials": "XLB",
        "Utilities": "XLU",
        "Real Estate": "XLRE",
        "Communication": "XLC",
        "Consumer Staples": "XLP",
    }

    def __init__(self, universe: List[str] = None, portfolio_id: str = None,
                 full_universe: bool = False):
        """
        Initialize the discovery engine.

        Args:
            universe: Optional list of tickers to scan. If None, uses UniverseProvider.
            portfolio_id: Optional portfolio ID for portfolio-scoped config/universe.
            full_universe: bypass the 3-day extended-tier rotation for this scan
                (day-zero and degraded-recovery scans must see everything).
        """
        self.portfolio_id = portfolio_id
        self.full_universe = full_universe
        self.config = load_config(portfolio_id)
        self.discovery_config = self.config.get("discovery", {})
        self._price_cache: Dict[str, pd.DataFrame] = {}
        self._info_cache: Dict[str, dict] = {}
        self._unresolved_info_set: Set[str] = set()
        self._live_prices: Dict[str, float] = {}  # Public.com real-time prices
        # Stage 3 (default OFF) — populated only by `_deterministic_prewarm`.
        # Empty dict on every other path, so `_score_one`'s lookup is a no-op
        # and the legacy behaviour is untouched.
        self._degraded_info: Dict[str, str] = {}
        self._resolution_plan = None
        self._reconciliation = None

        # Get scan universe from provider or use provided list
        if universe is not None:
            self.scan_universe = universe
        else:
            self.scan_universe = self._get_dynamic_universe()

    def _get_dynamic_universe(self) -> List[str]:
        """Get the scan universe from UniverseProvider."""
        try:
            from universe_provider import UniverseProvider
            provider = UniverseProvider(portfolio_id=self.portfolio_id)
            if self.full_universe:
                # No rotation slice: dedupe core + full extended tier.
                core = provider.get_core_tickers()
                core_set = set(core)
                extended = [t for t in provider.get_extended_tickers() if t not in core_set]
                universe = core + extended
                print(f"Universe: {len(core)} core + {len(extended)} extended = "
                      f"{len(universe)} tickers (FULL — rotation bypassed)")
                return universe
            universe = provider.get_todays_scan_universe()
            stats = provider.get_stats()
            print(f"Universe: {stats['core_count']} core + {len(provider.get_todays_extended_batch())} extended = {len(universe)} tickers today")
            return universe
        except ImportError:
            print("Warning: UniverseProvider not available, using legacy universe")
            return self._get_legacy_universe()
        except Exception as e:
            print(f"Warning: Error loading universe: {e}, using legacy")
            return self._get_legacy_universe()

    def _get_legacy_universe(self) -> List[str]:
        """Legacy hardcoded universe as fallback."""
        return [
            "CRDO", "MOD", "OKLO", "AVAV", "IDCC", "UPST", "AI", "SYNA", "MGNI",
            "CALX", "ACLS", "EXTR", "AGYS", "AX", "SFBS", "WSBC", "BOH", "CBU",
            "BANF", "PFSI", "BANR", "ANF", "URBN", "AEO", "CAKE", "EAT", "FUN",
            "GOLF", "CRC", "BTU", "MGY", "SM", "KTB", "GH", "FOLD", "ADMA",
            "AXSM", "ARWR", "ADUS", "CRSP", "JBT", "TEX", "TDW", "ABM", "HURN",
            "GFF", "VC", "SBRA", "KRG", "OUT", "HASI", "AWR", "ALE", "MGEE",
            "WDFC", "SMPL", "BELFB", "LMND", "RIOT", "SMR", "ITRI",
        ]

    def _fetch_price_data(self, ticker: str, period: str = "3mo") -> Optional[pd.DataFrame]:
        """Fetch and cache price data."""
        cache_key = f"{ticker}_{period}"
        if cache_key in self._price_cache:
            return self._price_cache[cache_key]

        try:
            df = daily_bars(ticker, period=period, progress=False, auto_adjust=True)
            if df.empty:
                return None
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            # Deduplicate columns and squeeze 2D columns to 1D
            df = df.loc[:, ~df.columns.duplicated()]
            for col in ["Close", "High", "Low", "Volume", "Open"]:
                if col in df.columns and hasattr(df[col], "ndim") and df[col].ndim > 1:
                    df[col] = df[col].iloc[:, 0]
            self._price_cache[cache_key] = df
            return df
        except Exception as e:
            print(f"Warning: price data fetch failed for {cache_key}: {e}")
            return None

    # Disk cache for .info data — persists across scan instances. Fundamentals
    # (margins, ROE, earnings growth, P/E) change on a quarterly cadence, so a 4h
    # TTL re-scraped them ~180x too often and made .info the dominant scan cost.
    # Live price comes from bars/Public.com, so marketCap staleness here is fine.
    #
    # Storage now belongs to scripts/metadata_cache.py — the single owner of
    # this file. The former `_INFO_DISK_CACHE_DIR` / `_INFO_DISK_CACHE_FILE`
    # class attributes are GONE on purpose: they were fixed at import time off
    # a hardcoded DATA_DIR (not MCR_DATA_DIR-aware), which is what let an
    # incompletely-isolated test run overwrite the real 33 MB cache. MCR_DATA_DIR
    # is now the canonical isolation mechanism (metadata_cache resolves per
    # call); `_PATH_OVERRIDE` is reserved for focused unit tests. The backstop
    # is metadata_cache's refusal to touch the production file anywhere inside
    # a pytest process, collection included.
    # `_disk_info_cache` / `_disk_cache_loaded` / `_disk_cache_source` remain:
    # they are this process's working copy, not a path.
    _INFO_DISK_CACHE_TTL = metadata_cache.FUNDAMENTALS_TTL_SECONDS  # 30 days
    _disk_info_cache: Dict[str, tuple] = {}  # ticker -> (info_dict, timestamp)
    _disk_cache_loaded = False
    # The path `_disk_info_cache` was loaded FROM, plus that file's signature.
    # Class-level state outlives both a data root and a file version, so
    # "loaded" alone is not a valid cache key:
    #   * if MCR_DATA_DIR changes, the in-memory copy belongs to the old root
    #     and must neither be reused for reads nor written into the new one;
    #   * if ANOTHER process (the nightly ingest) atomically replaces the file
    #     at the SAME path, a long-running API would otherwise keep serving the
    #     pre-refresh copy until restart.
    _disk_cache_source: Optional[Path] = None
    _disk_cache_signature = None
    _disk_cache_lock = threading.Lock()

    @classmethod
    def _load_disk_info_cache(cls, refresh_on_change: bool = False) -> None:
        """Load the disk info cache into the class-level dict.

        Always reloads when the resolved PATH changes (a data root must never
        serve another root's fundamentals).

        `refresh_on_change` additionally reloads when the file AT that path has
        been replaced — the nightly ingest does exactly that, via atomic
        rename, and a long-running API would otherwise serve the pre-refresh
        copy until restart. The probe is a stat(), not a read, so the 33 MB
        unpickle happens only when the signature actually moved.

        It defaults to FALSE because it is a behaviour change: the legacy
        (flag-off) contract is load-once-per-path for the life of the process,
        and flag-off must stay byte-identical. Callers pass
        `metadata_cache.hydrate_all_enabled(config)`. The flag-on bulk path
        doesn't rely on this at all — it goes through `metadata_cache.resolve()`,
        which reads from disk on every call and therefore always sees a
        replacement.
        """
        path = metadata_cache.info_cache_file()
        signature = (metadata_cache.cache_signature(path)
                     if refresh_on_change else cls._disk_cache_signature)
        if (cls._disk_cache_loaded and cls._disk_cache_source == path
                and cls._disk_cache_signature == signature):
            return
        with cls._disk_cache_lock:
            if (cls._disk_cache_loaded and cls._disk_cache_source == path
                    and cls._disk_cache_signature == signature):
                return
            cls._disk_info_cache = metadata_cache.load_info_cache()
            cls._disk_cache_source = path
            cls._disk_cache_signature = metadata_cache.cache_signature(path)
            cls._disk_cache_loaded = True

    @classmethod
    def _save_disk_info_cache(cls) -> None:
        """Persist the disk info cache atomically.

        Delegates to metadata_cache, which writes to a temp file then
        os-replaces it over the target — so a crash or kill -9 mid-write (e.g.
        a watchdog pkill during a scan) leaves the previous 33 MB file
        byte-identical instead of truncating it to nothing. It additionally
        takes an interprocess lock and re-merges the current on-disk contents
        first, so a concurrent ingest_daily slice is not clobbered by this
        process's older view of the cache.

        Refuses to write a view loaded from a DIFFERENT data root — otherwise
        a process whose MCR_DATA_DIR moved would copy the old root's
        fundamentals into the new one. The stale view is dropped so the next
        read reloads from the correct root.
        """
        path = metadata_cache.info_cache_file()
        if cls._disk_cache_source is not None and cls._disk_cache_source != path:
            print(f"Warning: refusing to save info cache loaded from "
                  f"{cls._disk_cache_source} into {path} — data root changed; "
                  f"dropping the stale in-memory view")
            cls._disk_cache_loaded = False
            cls._disk_cache_source = None
            cls._disk_cache_signature = None
            cls._disk_info_cache = {}
            return
        metadata_cache.save_info_cache(cls._disk_info_cache)
        # We just changed the file; re-key so the next read doesn't think the
        # on-disk copy drifted out from under us.
        cls._disk_cache_signature = metadata_cache.cache_signature(path)

    def _get_stock_info(self, ticker: str, timeout: float = 5.0) -> dict:
        """Fetch and cache stock info with a hard per-ticker timeout.

        Uses ThreadPoolExecutor instead of a leaked daemon thread. When the
        timeout fires, we shutdown the executor without waiting — yfinance's
        own HTTP timeout (~10s) eventually frees the worker, and the executor
        is GC'd cleanly. No zombie thread accumulation across long-running
        API processes.
        """
        import concurrent.futures
        # 1. In-memory cache (per scan instance)
        if ticker in self._info_cache:
            return self._info_cache[ticker]

        # 2. Disk cache (persists across scan instances, 30d fundamentals TTL).
        # Freshness policy lives in metadata_cache so every reader applies the
        # same rule to the same file.
        # Flag ON also picks up an external same-path replacement (the nightly
        # ingest); flag OFF keeps the legacy load-once-per-path contract.
        self._load_disk_info_cache(
            refresh_on_change=metadata_cache.hydrate_all_enabled(self.config))
        cached = self._disk_info_cache.get(ticker)
        if cached:
            info_dict = metadata_cache.record_info(cached)
            if metadata_cache.is_fresh(metadata_cache.record_ts(cached),
                                       ttl=self._INFO_DISK_CACHE_TTL):
                self._info_cache[ticker] = info_dict
                return info_dict

        if metadata_cache.hydrate_all_enabled(self.config):
            # Stage 1 (flag ON): no interactive `.info` FETCH. A local miss is
            # REPORTED as unresolved — nightly ingest_daily.fundamentals_slice()
            # exclusively owns `.info` network refresh. (Price/bar, Public.com
            # and social fetches elsewhere in the scan are untouched by this
            # flag.) {} is what a failed fetch already returns, so every caller
            # (_passes_filters, score_stock) handles it and the fundamental
            # pre-screen stays permissive on missing data.
            #
            # Bulk hydration runs first and has already placed provisional
            # sector-only views in _info_cache, so tickers reaching here are
            # genuinely unresolved rather than merely stale.
            self._unresolved_info.add(ticker)
            self._info_cache[ticker] = {}
            return {}

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(company_info, ticker)
        try:
            info = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            info = {}
        except Exception as e:
            info = {}
            print(f"Warning: info fetch failed for {ticker}: {e}")
        finally:
            # wait=False so the function returns even if the worker is still
            # blocked on yfinance HTTP — the worker self-cleans when done.
            executor.shutdown(wait=False, cancel_futures=True)

        self._info_cache[ticker] = info
        # Only persist to disk if we got real data (non-empty)
        if info:
            self._disk_info_cache[ticker] = (info, time.time())
        return info

    def _passes_price_volume_filter(self, ticker: str, df: pd.DataFrame) -> bool:
        """Fast pre-filter using only price data — no API call needed."""
        filters = self.discovery_config.get("filters", {})

        if df is None or len(df) == 0:
            return False

        # Price filter
        try:
            current_price = float(df["Close"].iloc[-1])
        except Exception as e:
            print(f"Warning: failed to read price for filter: {e}")
            return False
        min_price = filters.get("min_price") or 5.0
        _max_price = filters.get("max_price")
        max_price = _max_price if _max_price is not None else float("inf")
        if current_price < min_price or current_price > max_price:
            return False

        # Volume filter
        if "Volume" in df.columns:
            _vol_mean = df["Volume"].iloc[-20:].mean()
            avg_vol = int(_vol_mean) if pd.notna(_vol_mean) else 0
            min_vol = filters.get("min_avg_volume", 200000)
            if avg_vol < min_vol:
                if filters.get("strict_min_avg_volume", False):
                    return False
                # Escape hatch: let through stocks whose recent 5-day average
                # volume is at least 2× the minimum — catches emerging momentum
                # stocks that spiked recently but have a low 3-month average.
                _recent_mean = df["Volume"].iloc[-5:].mean()
                recent_vol = int(_recent_mean) if pd.notna(_recent_mean) else 0
                if recent_vol < min_vol * 2:
                    return False

            min_dollar_vol = filters.get("min_avg_dollar_volume")
            if min_dollar_vol is not None:
                avg_price = df["Close"].iloc[-20:].mean()
                if pd.isna(avg_price) or avg_price * avg_vol < float(min_dollar_vol):
                    return False

        return True

    def _passes_filters(self, ticker: str, df: pd.DataFrame, info: dict) -> bool:
        """Check if stock passes all filters (price/volume then market cap/sector)."""
        filters = self.discovery_config.get("filters", {})

        # Price and volume first — cheap, uses cached price data
        if not self._passes_price_volume_filter(ticker, df):
            return False

        # Market cap filter — requires info. When marketCap is unknown (info fetch
        # failed, or the ticker was beyond the .info prewarm cap), SKIP the check
        # rather than treat it as 0 — otherwise good tickers silently vanish from
        # scoring. Same permissive philosophy as the fundamental pre-screen below.
        market_cap = info.get("marketCap")
        if filters.get("require_metadata") and not market_cap:
            return False
        if market_cap:
            _min_cap_m = filters.get("min_market_cap_m") or 0
            min_cap = _min_cap_m * 1e6
            _max_cap_m = filters.get("max_market_cap_m")
            max_cap = (_max_cap_m * 1e6) if _max_cap_m is not None else float("inf")
            if market_cap < min_cap or market_cap > max_cap:
                return False

        # Sector filter (for strategy-focused portfolios)
        sector_filter = self.discovery_config.get("sector_filter")
        if sector_filter:
            stock_sector = info.get("sector", "")
            if not _sector_matches(stock_sector, sector_filter):
                return False

        # Fundamental pre-screen: reject stocks with clearly broken fundamentals
        # None values skip the check (permissive — data gaps are not a red flag)
        gross_margins = info.get("grossMargins")
        if gross_margins is not None and gross_margins < 0:
            return False  # Negative gross margins = structurally broken business

        rev_growth = info.get("revenueGrowth")
        if rev_growth is not None and rev_growth < -0.15:
            return False  # >15% revenue decline — avoid unless mean reversion strategy

        # Reject SPACs and blank check companies.
        # Stage 1: the match itself now lives in `name_screen`. With the
        # per-desk flag OFF (every desk today) `is_blank_check_name` runs the
        # original substring rule byte-for-byte — including its "spac" inside
        # "aerospace" false positive. The flag switches to word-boundary
        # matching, which changes CANDIDACY (13 real companies become
        # eligible fleet-wide), so it is canaried per desk, not defaulted on.
        import name_screen
        long_name = (info.get("longName") or "").lower()
        short_name = (info.get("shortName") or "").lower()
        company_name = long_name or short_name
        if name_screen.is_blank_check_name(
                company_name,
                word_boundary=name_screen.word_boundary_enabled(
                    getattr(self, "config", None))):
            return False

        # Reject fund vehicles (closed-end funds, ETFs, trusts) — they pass
        # every fundamental check above (no revenue, ~100% "margins") and then
        # out-score operating companies on value_timing/volatility. The .info
        # stage catches fund-named-as-Trust cases the exchange-file name
        # filter deliberately lets through. Per-desk escape hatch:
        # config universe.allow_funds.
        from security_type import is_disallowed_instrument, is_fund_like, record_fund
        _allow = set((self.config.get("universe", {}) or {}).get("allow_funds") or []) \
            if isinstance(getattr(self, "config", None), dict) else set()
        allowed_types = set(filters.get("allowed_security_types") or [])
        if is_disallowed_instrument(
            ticker,
            name=info.get("longName") or info.get("shortName"),
            info=info,
            allowed_security_types=allowed_types,
        ) and ticker not in _allow:
            if is_fund_like(
                ticker,
                name=info.get("longName") or info.get("shortName"),
                info=info,
                allowlist=_allow,
            ):
                record_fund(ticker)  # sticky: survives prewarm-window luck next scan
            return False

        return True

    def _calculate_discovery_score(
        self,
        momentum: float,
        rsi: float,
        volume_ratio: float,
        near_high_pct: float,
        source: DiscoverySource,
    ) -> float:
        """Calculate a discovery score for ranking candidates."""
        score = 50.0

        # Momentum contribution (0-30 points)
        if momentum > 0:
            score += min(30, momentum * 1.5)
        else:
            score += max(-20, momentum * 0.5)

        # RSI contribution (0-20 points)
        # Sweet spot: 45-65
        if 45 <= rsi <= 65:
            score += 20
        elif 35 <= rsi < 45 or 65 < rsi <= 72:
            score += 10
        elif rsi > 80:
            score -= 15
        elif rsi < 30:
            score += 5  # Potential bounce

        # Volume contribution (0-15 points)
        if volume_ratio > 1.5:
            score += min(15, (volume_ratio - 1) * 10)

        # Near 52-week high bonus (0-15 points)
        if near_high_pct <= 5:
            score += 15
        elif near_high_pct <= 10:
            score += 10
        elif near_high_pct <= 15:
            score += 5

        # Source bonus
        source_bonuses = {
            DiscoverySource.MOMENTUM_BREAKOUT: 10,
            DiscoverySource.RELATIVE_VOLUME_SURGE: 10,  # high-signal same-day event
            DiscoverySource.SECTOR_LEADER: 8,
            DiscoverySource.OVERSOLD_BOUNCE: 5,
            DiscoverySource.VOLUME_ANOMALY: 5,
        }
        score += source_bonuses.get(source, 0)

        return max(0, min(100, score))

    def _analyze_stock(self, ticker: str, source: DiscoverySource) -> Optional[DiscoveredStock]:
        """Analyze a single stock and create discovery record."""
        df = self._fetch_price_data(ticker, "3mo")
        if df is None or len(df) < 20:
            return None

        info = self._get_stock_info(ticker)
        if not self._passes_filters(ticker, df, info):
            return None

        # Calculate metrics
        close = df["Close"]
        current_price = self._live_prices.get(ticker) or float(close.iloc[-1])

        # Momentum
        mom_20d = 0.0
        if len(close) >= 20:
            mom_20d = ((current_price - close.iloc[-20]) / close.iloc[-20]) * 100

        # RSI
        rsi = calculate_rsi(close, 14)

        # Volume ratio
        volume_ratio = 1.0
        if "Volume" in df.columns and len(df) >= 20:
            recent_vol = df["Volume"].iloc[-5:].mean()
            avg_vol = df["Volume"].iloc[-20:].mean()
            if avg_vol > 0:
                volume_ratio = recent_vol / avg_vol

        # 52-week high proximity — use 1y data if available for true 52wk calculation.
        # The `df` here is 3mo; using it would compute a 3-month high, not a 52-week high.
        df_1y = self._price_cache.get(f"{ticker}_1y")
        if df_1y is not None and not df_1y.empty and "Close" in df_1y.columns:
            high_52wk = float(df_1y["Close"].dropna().max())
        else:
            high_52wk = float(close.max())  # Fallback to 3mo range
        near_high_pct = ((high_52wk - current_price) / high_52wk) * 100 if high_52wk > 0 else 100

        # Calculate discovery score
        discovery_score = self._calculate_discovery_score(
            mom_20d, rsi, volume_ratio, near_high_pct, source
        )

        # Get sector
        sector = info.get("sector", "Unknown")

        # Market cap in millions
        market_cap_m = info.get("marketCap", 0) / 1e6

        # Average volume
        _vol_mean = df["Volume"].iloc[-20:].mean() if "Volume" in df.columns else float("nan")
        avg_volume = int(_vol_mean) if pd.notna(_vol_mean) else 0

        # Generate notes
        notes_parts = []
        if mom_20d > 15:
            notes_parts.append("Strong momentum")
        if near_high_pct <= 5:
            notes_parts.append("Near 52wk high")
        if volume_ratio > 2:
            notes_parts.append("Volume surge")
        if rsi < 35:
            notes_parts.append("Oversold")
        elif rsi > 70:
            notes_parts.append("Overbought")

        return DiscoveredStock(
            ticker=ticker,
            source=source.value,
            discovery_score=round(discovery_score, 1),
            sector=sector,
            market_cap_m=round(market_cap_m, 1),
            avg_volume=avg_volume,
            current_price=round(current_price, 2),
            momentum_20d=round(mom_20d, 2),
            rsi_14=round(rsi, 1),
            volume_ratio=round(volume_ratio, 2),
            near_52wk_high_pct=round(near_high_pct, 2),
            discovered_date=date.today().isoformat(),
            notes=", ".join(notes_parts) if notes_parts else "Standard candidate",
        )

    # ─── Bucketed Selection ───────────────────────────────────────────────────────

    def _select_by_buckets(
        self,
        candidates: List[DiscoveredStock],
        sector_weights: Dict[str, int],
        total_slots: int,
    ) -> List[DiscoveredStock]:
        """Select top-scoring candidates per sector bucket based on weight ratios.

        Candidates compete within their sector bucket, not globally.
        Uses fuzzy sector matching (via _sector_matches) to handle yfinance naming
        mismatches (e.g., 'Communication Services' matches 'Communication').

        Args:
            candidates: All passing candidates (already deduplicated, sorted by score).
            sector_weights: Maps sector name → relative integer weight.
            total_slots: Total watchlist slots to fill.

        Returns:
            Selected candidates, at most total_slots total. Empty buckets stay empty.
        """
        # Compute per-bucket slot counts (proportional to weights)
        total_weight = sum(sector_weights.values()) or 1
        sorted_sectors = sorted(sector_weights.items(), key=lambda x: x[1], reverse=True)
        bucket_sizes: Dict[str, int] = {}
        allocated = 0
        for sector, weight in sorted_sectors:
            size = round(total_slots * weight / total_weight)
            bucket_sizes[sector] = size
            allocated += size
        # Fix rounding: remainder goes to highest-weight sector
        diff = total_slots - allocated
        if diff != 0 and sorted_sectors:
            bucket_sizes[sorted_sectors[0][0]] += diff

        # Group candidates into buckets using fuzzy sector matching
        by_bucket: Dict[str, List[DiscoveredStock]] = {s: [] for s in sector_weights}
        for candidate in candidates:
            for bucket_key in sector_weights:
                if _sector_matches(candidate.sector, [bucket_key]):
                    by_bucket[bucket_key].append(candidate)
                    break  # assign to first matching bucket only

        # Fill each bucket: top N by discovery_score
        selected: List[DiscoveredStock] = []
        for bucket_key, limit in bucket_sizes.items():
            bucket = by_bucket[bucket_key]
            bucket.sort(key=lambda x: x.discovery_score, reverse=True)
            selected.extend(bucket[:limit])

        return selected

    # ─── Scan Types ──────────────────────────────────────────────────────────────

    def scan_momentum_breakouts(self, universe: List[str] = None) -> List[DiscoveredStock]:
        """
        Find stocks breaking out with momentum.

        Criteria (configurable via discovery.scan_thresholds):
        - Within X% of 52-week high (default 10%)
        - 20-day momentum > X% (default 10%)
        - Volume ratio > Xx average (default 1.3x)
        """
        print("  Scanning for momentum breakouts...")
        universe = universe or self.scan_universe
        candidates = []

        thresholds = self.discovery_config.get("scan_thresholds", {}).get("momentum_breakouts", {})
        max_pct_from_high = thresholds.get("max_pct_from_high", 10)
        min_momentum_20d = thresholds.get("min_momentum_20d", 10)
        min_volume_ratio = thresholds.get("min_volume_ratio", 1.3)

        for ticker in universe:
            df = self._fetch_price_data(ticker, "1y")
            if df is None or len(df) < 50 or "Close" not in df.columns:
                continue

            close = df["Close"]
            current = float(close.iloc[-1])
            high_52wk = close.max()

            # Check if near 52-week high
            pct_from_high = ((high_52wk - current) / high_52wk) * 100
            if pct_from_high > max_pct_from_high:
                continue

            # Check momentum
            if len(close) >= 20:
                mom_20d = ((current - close.iloc[-20]) / close.iloc[-20]) * 100
                if mom_20d < min_momentum_20d:
                    continue
            else:
                continue

            # Check volume
            if "Volume" in df.columns:
                recent_vol = df["Volume"].iloc[-5:].mean()
                avg_vol = df["Volume"].iloc[-20:].mean()
                if avg_vol > 0 and recent_vol / avg_vol < min_volume_ratio:
                    continue

            discovered = self._analyze_stock(ticker, DiscoverySource.MOMENTUM_BREAKOUT)
            if discovered:
                candidates.append(discovered)

        print(f"    Found {len(candidates)} momentum breakouts")
        return candidates

    def scan_oversold_bounces(self, universe: List[str] = None) -> List[DiscoveredStock]:
        """
        Find quality stocks at oversold levels starting to recover.

        Criteria (configurable via discovery.scan_thresholds):
        - RSI recently < threshold (default 35), now crossing above
        - Still above 200-day SMA (uptrend intact)
        - Volume pickup on recovery
        """
        print("  Scanning for oversold bounces...")
        universe = universe or self.scan_universe
        candidates = []

        thresholds = self.discovery_config.get("scan_thresholds", {}).get("oversold_bounces", {})
        rsi_oversold = thresholds.get("rsi_oversold", 35)

        for ticker in universe:
            df = self._fetch_price_data(ticker, "1y")
            if df is None or len(df) < 200 or "Close" not in df.columns:
                continue

            close = df["Close"]
            current = float(close.iloc[-1])

            # Check if above 200 SMA
            sma_200 = close.rolling(200).mean().iloc[-1]
            if current < sma_200:
                continue

            # Compute full RSI series vectorially (single pass) — checking 14 bars
            # for a cleaner cross-above signal. The previous approach recomputed RSI
            # from scratch 5× per ticker (O(n×m)), which was ~100× slower.
            rsi_full = _compute_rsi_series(close, 14)
            rsi_window = rsi_full.iloc[-14:]  # last 14 bars
            if len(rsi_window) < 5:
                continue

            # Was oversold in window (not just current bar) and is now recovering
            was_oversold = rsi_window.iloc[:-1].min() < rsi_oversold
            now_recovering = float(rsi_window.iloc[-1]) > rsi_oversold

            if not (was_oversold and now_recovering):
                continue

            # Volume confirmation: recovery should have above-average participation.
            # Thin-air bounces (low volume recovery) are unreliable.
            min_vol_confirmation = thresholds.get("min_volume_confirmation_ratio", 1.3)
            if "Volume" in df.columns and len(df) >= 20:
                recent_vol = df["Volume"].iloc[-3:].mean()
                avg_vol = df["Volume"].iloc[-20:].mean()
                if avg_vol > 0 and recent_vol < avg_vol * min_vol_confirmation:
                    continue

            discovered = self._analyze_stock(ticker, DiscoverySource.OVERSOLD_BOUNCE)
            if discovered:
                candidates.append(discovered)

        print(f"    Found {len(candidates)} oversold bounces")
        return candidates

    def scan_sector_leaders(self, universe: List[str] = None) -> List[DiscoveredStock]:
        """
        Find top performers in leading sectors.

        Criteria (configurable via discovery.scan_thresholds):
        - Sector ETF showing positive 1-month momentum > threshold (default 5%)
        - Stock outperforming its sector ETF
        - Strong relative strength
        """
        print("  Scanning for sector leaders...")
        universe = universe or self.scan_universe
        candidates = []

        thresholds = self.discovery_config.get("scan_thresholds", {}).get("sector_leaders", {})
        min_sector_momentum = thresholds.get("min_sector_momentum", 5)

        # First, identify leading sectors
        leading_sectors = []
        for sector, etf in self.SECTOR_ETFS.items():
            df = self._fetch_price_data(etf, "3mo")
            if df is None or len(df) < 20:
                continue
            close = df["Close"]
            mom = ((close.iloc[-1] - close.iloc[-20]) / close.iloc[-20]) * 100
            if mom > min_sector_momentum:  # Sector showing positive momentum
                leading_sectors.append((sector, etf, mom))

        # Sort by momentum
        leading_sectors.sort(key=lambda x: x[2], reverse=True)
        top_sectors = [s[0] for s in leading_sectors[:3]]

        if not top_sectors:
            print("    No leading sectors found")
            return candidates

        print(f"    Leading sectors: {', '.join(top_sectors)}")

        # Find stocks in leading sectors
        # Use ONLY pre-cached info — avoids 500+ sequential .info calls that cause 3min hangs
        for ticker in universe:
            df = self._fetch_price_data(ticker, "3mo")
            if not self._passes_price_volume_filter(ticker, df):
                continue

            # Only use pre-warmed info cache — no lazy fetches here
            info = self._info_cache.get(ticker)
            if not info:
                continue
            sector = info.get("sector", "")
            if sector not in top_sectors:
                continue

            # Check if outperforming sector
            if len(df) < 20:
                continue

            stock_mom = ((df["Close"].iloc[-1] - df["Close"].iloc[-20]) / df["Close"].iloc[-20]) * 100

            # Find sector momentum
            sector_etf = self.SECTOR_ETFS.get(sector)
            if sector_etf:
                sector_df = self._fetch_price_data(sector_etf, "3mo")
                if sector_df is not None and len(sector_df) >= 20:
                    sector_mom = ((sector_df["Close"].iloc[-1] - sector_df["Close"].iloc[-20]) / sector_df["Close"].iloc[-20]) * 100
                    if stock_mom <= sector_mom:
                        continue  # Not outperforming

            discovered = self._analyze_stock(ticker, DiscoverySource.SECTOR_LEADER)
            if discovered:
                candidates.append(discovered)

        print(f"    Found {len(candidates)} sector leaders")
        return candidates

    def scan_volume_anomalies(self, universe: List[str] = None) -> List[DiscoveredStock]:
        """
        Find stocks with unusual volume activity (potential accumulation).

        Criteria (configurable via discovery.scan_thresholds):
        - Recent volume > Xx 20-day average (default 2.5x)
        - Price up (not distribution)
        - Consistent over multiple days
        """
        print("  Scanning for volume anomalies...")
        universe = universe or self.scan_universe
        candidates = []

        thresholds = self.discovery_config.get("scan_thresholds", {}).get("volume_anomalies", {})
        min_volume_ratio = thresholds.get("min_volume_ratio", 2.0)

        for ticker in universe:
            df = self._fetch_price_data(ticker, "3mo")
            if df is None or len(df) < 25:
                continue

            if "Volume" not in df.columns:
                continue

            close = df["Close"]
            volume = df["Volume"]

            # Check volume ratio
            recent_vol = volume.iloc[-3:].mean()
            avg_vol = volume.iloc[-25:-5].mean()

            if avg_vol <= 0:
                continue

            vol_ratio = recent_vol / avg_vol
            if vol_ratio < min_volume_ratio:
                continue

            # Check price action over 3-day window, not just last 1 day.
            # A stock that had up-volume but gave back intraday is bullish consolidation —
            # the single-day check incorrectly filtered these out.
            if len(close) < 4:
                continue
            price_change_3d = ((close.iloc[-1] - close.iloc[-4]) / close.iloc[-4]) * 100
            if price_change_3d < 0:
                continue  # Net distribution over the accumulation window, not accumulation

            discovered = self._analyze_stock(ticker, DiscoverySource.VOLUME_ANOMALY)
            if discovered:
                candidates.append(discovered)

        print(f"    Found {len(candidates)} volume anomalies")
        return candidates

    def scan_relative_volume_surge(self, universe: List[str] = None) -> List[DiscoveredStock]:
        """
        Find stocks with same-day relative volume surges — the highest-signal
        small-cap discovery trigger.

        Criteria (configurable via discovery.scan_thresholds):
        - Current-day volume ≥ 4x the 30-day average (default threshold: 4.0x)
        - Price up ≥ 2% on the day (default: 2.0%)
        - 30-day baseline excludes last 5 days to avoid spike contamination

        Unlike scan_volume_anomalies (which looks at 3-day average vs 20-day),
        this scan focuses on the current single day vs a clean 30-day baseline.
        A stock trading 4x+ normal volume today with a 2%+ price gain has
        institutional sponsorship happening NOW.
        """
        print("  Scanning for relative volume surges...")
        universe = universe or self.scan_universe
        candidates = []

        thresholds = self.discovery_config.get("scan_thresholds", {}).get("relative_volume_surge", {})
        min_rvol = thresholds.get("min_rvol", 4.0)
        min_price_change_pct = thresholds.get("min_price_change_pct", 2.0)

        for ticker in universe:
            df = self._fetch_price_data(ticker, "3mo")
            if df is None or len(df) < 31:
                continue

            if "Volume" not in df.columns or "Close" not in df.columns:
                continue

            close = df["Close"]
            volume = df["Volume"]

            # Baseline: 30-day average excluding last 5 days (no contamination)
            baseline_vol = volume.iloc[-35:-5].mean() if len(volume) >= 35 else volume.iloc[:-5].mean()
            if baseline_vol <= 0 or pd.isna(baseline_vol):
                continue

            current_vol = float(volume.iloc[-1])
            if pd.isna(current_vol) or current_vol <= 0:
                continue

            rvol = current_vol / baseline_vol
            if rvol < min_rvol:
                continue

            # Price must be up on the day (accumulation, not distribution)
            if len(close) < 2:
                continue
            prev_close = float(close.iloc[-2])
            current_close = self._live_prices.get(ticker) or float(close.iloc[-1])
            if prev_close <= 0:
                continue

            price_change_pct = (current_close - prev_close) / prev_close * 100
            if price_change_pct < min_price_change_pct:
                continue

            discovered = self._analyze_stock(ticker, DiscoverySource.RELATIVE_VOLUME_SURGE)
            if discovered:
                # Annotate with rvol data in notes
                discovered.notes = (
                    f"RVOL {rvol:.1f}x ({price_change_pct:+.1f}% today)"
                    + (f", {discovered.notes}" if discovered.notes and discovered.notes != "Standard candidate" else "")
                )
                candidates.append(discovered)

        print(f"    Found {len(candidates)} relative volume surges")
        return candidates

    def _prewarm_cache(
        self,
        tickers: List[str],
        chunk_size: int = None,
        periods: tuple = ("1y", "3mo"),
    ) -> None:
        """Batch-download price data in chunks, with a circuit breaker.

        periods: which yfinance periods to fetch. Score-all only needs "3mo";
        the full ("1y", "3mo") set is kept for the legacy scan path.

        Transport correctness (Phase 2): each chunk that comes back empty or
        provokes a real 429 (via the yf_throttle counter) counts as throttled;
        backoff grows exponentially, and after CIRCUIT_BREAK_AFTER consecutive
        throttled chunks the prewarm STOPS and reports reduced coverage rather
        than continuing to hammer a provider that is refusing us. Whatever data
        did come back is always cached first, even on a partially-throttled chunk.
        """
        from yf_throttle import get_throttle_stats
        chunk_size = chunk_size or PREWARM_CHUNK_SIZE

        for period in periods:
            uncached = [t for t in tickers if f"{t}_{period}" not in self._price_cache]
            if not uncached:
                continue

            chunks = [uncached[i:i + chunk_size] for i in range(0, len(uncached), chunk_size)]
            print(f"  Batch downloading {len(uncached)} tickers ({period}) in {len(chunks)} chunk(s)...")

            consecutive_throttled = 0
            for chunk_idx, chunk in enumerate(chunks):
                if consecutive_throttled >= CIRCUIT_BREAK_AFTER:
                    print(f"  Circuit breaker OPEN after {consecutive_throttled} throttled "
                          f"chunk(s) — stopping {period} prewarm at {chunk_idx}/{len(chunks)}; "
                          f"reporting reduced coverage instead of amplifying the throttle")
                    break

                backoff = _backoff_seconds(consecutive_throttled)
                if backoff:
                    time.sleep(backoff)

                _thr_before = get_throttle_stats().get("throttle", 0)
                raw = None
                try:
                    raw = daily_bars(
                        chunk, period=period, progress=False, auto_adjust=True, group_by="ticker"
                    )
                except Exception as e:
                    print(f"  Chunk {chunk_idx+1} failed ({period}): {e}")

                # Cache whatever came back, even on a partially-throttled chunk.
                if raw is not None and not raw.empty:
                    for ticker in chunk:
                        try:
                            df = raw.copy() if len(chunk) == 1 else raw[ticker].copy()
                            if df.empty:
                                continue
                            if isinstance(df.columns, pd.MultiIndex):
                                df.columns = df.columns.get_level_values(0)
                            df = df.loc[:, ~df.columns.duplicated()]
                            for col in ["Close", "High", "Low", "Volume", "Open"]:
                                if col in df.columns and hasattr(df[col], "ndim") and df[col].ndim > 1:
                                    df[col] = df[col].iloc[:, 0]
                            if not df.empty:
                                self._price_cache[f"{ticker}_{period}"] = df
                        except Exception as e:
                            print(f"Warning: failed to cache price data for {ticker}: {e}")

                # Throttle status drives backoff + the breaker: empty frame, or a
                # real 429 logged during this chunk.
                _thr_after = get_throttle_stats().get("throttle", 0)
                if raw is None or raw.empty or _thr_after > _thr_before:
                    consecutive_throttled += 1
                else:
                    consecutive_throttled = 0

    def _load_universe_from_store(
        self,
        tickers: List[str],
        periods: tuple = ("3mo",),
    ) -> Optional[int]:
        """Phase 3.7: bulk-load the scan's 3mo bars straight from the local
        Parquet store (`market_store.read_bars_dict`) when the store is warm
        — this is the scan-only seam, deliberately NOT routed through
        `daily_bars`/`_prewarm_cache`/`_fetch_price_data`. Those helpers
        are shared with `risk_layer.py`'s live sell-signal scoring (via
        `StockScorer`), so they must never gain store awareness — that would
        leak the local store into live risk decisions. A direct bulk read
        here sidesteps that risk entirely.

        "Warm" requires BOTH a non-empty store (`last_session is not None`)
        AND a newest session within 1 session of today — an empty store's
        `age_sessions` is 0 too (see `market_store.staleness`), so checking
        `age_sessions` alone would misclassify "no data at all" as warm.

        Returns the number of tickers actually populated into `_price_cache`
        (as `f"{ticker}_3mo"`, the same cache-key shape `_prewarm_cache`
        uses) when the store was warm enough to use AND cleared this desk's
        own coverage floor. Returns None — telling the caller to fall back to
        the ordinary network prewarm — when the store is cold/stale/empty/
        unreadable, OR when it's warm globally but covers less than
        `store_coverage_floor` (default `_STORE_UNIVERSE_COVERAGE_FLOOR`,
        config override `discovery.store_coverage_floor`) of THIS desk's
        `tickers` (Phase 3.10: a globally-warm store thin on this desk's own
        universe must not silently starve `_price_cache` — it must fall
        through to the network instead).

        periods: which price-cache periods the caller's scans read, mirroring
        `_prewarm_cache`. "3mo" is always loaded (the coverage floor and the
        price/volume prefilter run on it). Score-all needs nothing else; the
        specialized scans also read "1y" frames (momentum breakouts' 52-week
        high, oversold bounces' 200-day SMA), so that branch passes
        ("1y", "3mo"). One store read at the 1y window then feeds both keys:
        the 3mo frame is its 63-session tail, identical to a 63-session read.
        A 1y frame is taken from the store only when it spans the full 252
        sessions — a shorter local history may be the store's backfill depth
        rather than the ticker's, and a truncated year would understate the
        52-week high and fail the 200-day SMA — so those names get their 1y
        frame from the network prewarm instead.

        Never raises: any problem reaching or reading the store (missing
        module, corrupt parquet, whatever) degrades to "cold" — a store
        problem must never break a scan.

        `MCR_STORE_READTHROUGH=0` is the documented instant-rollback kill
        switch (CLAUDE.md/PROJECT_STATE.md). `market_store.current_frames`
        checks it through `yf_session._store_readthrough_enabled()`, the same
        check `cached_download` uses, so the scan, Analyze scoring and the
        read-through can never drift apart.
        """
        try:
            # Kill switch, warm check and per-ticker freshness are the shared
            # rule set in market_store.current_frames (Analyze scoring uses it
            # too). A globally current store can still have tickers stranded
            # on an older bar after ingest quarantine; those are left out.
            from market_store import current_frames, period_to_sessions
            want_1y = "1y" in periods
            sessions_3mo = period_to_sessions("3mo")
            sessions_1y = period_to_sessions("1y")
            _st = current_frames(
                tickers, lookback_sessions=sessions_1y if want_1y else sessions_3mo)
            if _st is None:
                return None
            fresh_frames = _st["frames"]
            floor = (self.discovery_config or {}).get(
                "store_coverage_floor", _STORE_UNIVERSE_COVERAGE_FLOOR)
            if tickers and (len(fresh_frames) / len(tickers)) < floor:
                print(f"  Store warm but has current bars for only {len(fresh_frames)}/{len(tickers)} "
                      f"({len(fresh_frames) / len(tickers):.0%}) of this desk's universe "
                      f"— below the {floor:.0%} floor, falling through to network prewarm")
                return None
            for t, frame in fresh_frames.items():
                self._price_cache[f"{t}_3mo"] = frame.tail(sessions_3mo)
                if want_1y and len(frame) >= sessions_1y:
                    self._price_cache[f"{t}_1y"] = frame
            missing = [t for t in tickers if t not in fresh_frames]
            if missing:
                # Fetch only the missing/stale names; never score them from
                # their older local history or silently omit them from a
                # nominally healthy store-backed scan.
                self._prewarm_cache(missing, periods=periods)
            print(f"  Store warm ({_st['age_sessions']} sessions behind): loaded "
                  f"{len(fresh_frames)}/{len(tickers)} current tickers from the local store "
                  f"({len(missing)} refreshed from network)")
            if want_1y:
                short_1y = [t for t in tickers
                            if t in fresh_frames and f"{t}_1y" not in self._price_cache]
                if short_1y:
                    self._prewarm_cache(short_1y, periods=("1y",))
                print(f"  Store 1y history: {len(fresh_frames) - len(short_1y)} full-year "
                      f"frames from the local store ({len(short_1y)} short, fetched from network)")
            return len(fresh_frames)
        except Exception as e:
            print(f"  Store load skipped, falling back to network ({e})")
            return None

    @property
    def _unresolved_info(self) -> Set[str]:
        """Tickers with no locally resolvable `.info`, for THIS run.

        Lazily initialised so instances built without __init__ (tests, the
        equivalence replay) still work. Reset at the start of every bulk
        hydration so a reused StockDiscovery reports this run's coverage, not
        the union of every run it has served. Reported rather than fetched —
        Stage 3 will surface it as sector-coverage telemetry.
        """
        if getattr(self, "_unresolved_info_set", None) is None:
            self._unresolved_info_set = set()
        return self._unresolved_info_set

    def _reset_unresolved_info(self) -> None:
        """Start a fresh telemetry window (one bulk hydration = one run)."""
        self._unresolved_info_set = set()

    def _hydrate_info_from_local(self, tickers: List[str]) -> int:
        """Fill `self._info_cache` from the local caches — no `.info` network,
        no writes, no cap. Returns how many tickers were resolved for free.

        Resolution goes through `metadata_cache.resolve()`, the ONE canonical
        bulk resolver: it consults both `stock_info_cache.pkl` and
        `sector_mapping.json`, loads each once for the whole list (never once
        per ticker), and applies the single field policy via `info_view()` —
        fresh fundamentals in full, a stale record's real sector as a
        provisional sector-only view, nothing otherwise. No caller invents its
        own freshness rule.
        """
        resolution = metadata_cache.resolve(tickers)
        hydrated = 0
        for ticker in tickers:
            if ticker in self._info_cache:
                continue
            view = metadata_cache.info_view(resolution, ticker)
            if view:
                self._info_cache[ticker] = view
                hydrated += 1
        return hydrated

    def _deterministic_prewarm(self, tickers: List[str], max_workers: int = 8) -> None:
        """Stage 3 prewarm: complete local resolution + bounded refresh.

        Populates `self._info_cache` for every ticker local caches can answer,
        fetches the deterministically-ordered stale/absent remainder up to the
        cap, and records the leftovers on `self._degraded_info` so `_score_one`
        can refuse to score them rather than let a 50.0 placeholder compete.

        The fetched results are written back through the same locked
        `metadata_cache.save_info_cache` path every other writer uses, so a
        scan-time refresh and a nightly ingest slice cannot drop each other's
        entries.
        """
        import scan_resolution
        from concurrent.futures import ThreadPoolExecutor, as_completed

        self._reset_unresolved_info()
        self._degraded_info = {}

        cache = metadata_cache.load_info_cache()
        plan = scan_resolution.plan(tickers, cache=cache)
        self._resolution_plan = plan

        for ticker, info in plan.resolved.items():
            if ticker not in self._info_cache:
                self._info_cache[ticker] = info

        print(f"  Deterministic resolution: {len(plan.resolved)}/{len(plan.survivors)} "
              f"from local cache, {len(plan.refresh_queue)} queued for refresh, "
              f"{len(plan.capped_out)} over cap")

        fetched = {}
        if plan.refresh_queue:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(self._raw_info_fetch, t): t
                           for t in plan.refresh_queue}
                for fut in as_completed(futures):
                    ticker = futures[fut]
                    try:
                        info = fut.result(timeout=8) or {}
                    except Exception as e:
                        print(f"  Warning: info fetch failed for {ticker}: {e}")
                        info = {}
                    if info:
                        fetched[ticker] = info
                        self._info_cache[ticker] = info

        if fetched:
            import time as _time
            now_ts = _time.time()
            # `save_info_cache` re-reads and merges under an exclusive lock, so
            # handing it ONLY the newly-fetched entries is both correct and the
            # narrowest possible write — a whole-dict write here is exactly the
            # lost-update bug the lock exists to prevent.
            metadata_cache.save_info_cache(
                {t: (i, now_ts) for t, i in fetched.items()})

        for ticker in plan.survivors:
            info = self._info_cache.get(ticker)
            reason = scan_resolution.degrade_reason(ticker, info, plan)
            if reason:
                self._degraded_info[ticker] = reason
                self._unresolved_info.add(ticker)
        if self._degraded_info:
            print(f"  Degraded (no usable fundamentals, EXCLUDED from candidacy): "
                  f"{len(self._degraded_info)} — "
                  f"{', '.join(sorted(self._degraded_info)[:12])}")

    def _raw_info_fetch(self, ticker: str, timeout: float = 5.0) -> dict:
        """A raw `.info` call that bypasses `_get_stock_info`'s TTL short-circuit.

        Deliberately not routed through `_get_stock_info`: that method returns
        the cached value when it is fresh, so a ticker selected precisely
        BECAUSE it is stale would silently no-op instead of refreshing — the
        same double-caching trap `ingest_daily._default_fetch_info` documents.
        """
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FTimeout
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(company_info, ticker)
            try:
                return future.result(timeout=timeout) or {}
            except _FTimeout:
                return {}
            except Exception:
                return {}
        finally:
            executor.shutdown(wait=False)

    def _hydrate_fresh_from_disk(self, tickers: List[str]) -> int:
        """Fill `self._info_cache` from FRESH disk records only. Returns the count.

        The legacy prewarm's 500-name cap exists to bound `.info` network calls;
        reading a record already in memory costs nothing and must not be capped.
        Stale or absent records are left alone for the capped fetch below to
        handle exactly as before (a stale record's fundamentals are never
        served), and nothing is written: this is a pure read of the cache the
        nightly ingest keeps current.
        """
        self._load_disk_info_cache()
        hydrated = 0
        for ticker in tickers:
            if ticker in self._info_cache:
                continue
            record = self._disk_info_cache.get(ticker)
            if not record:
                continue
            info = metadata_cache.record_info(record)
            if info and metadata_cache.is_fresh(metadata_cache.record_ts(record),
                                                ttl=self._INFO_DISK_CACHE_TTL):
                self._info_cache[ticker] = info
                hydrated += 1
        return hydrated

    def _prewarm_info_cache(self, tickers: List[str], max_workers: int = 8) -> None:
        """Fetch stock info for tickers in parallel, with per-ticker timeout."""
        import random as _random
        import scan_resolution

        if scan_resolution.deterministic_enabled(self.config):
            # Stage 3 (default OFF): resolve EVERY survivor from local caches —
            # no shuffle, no 500 cap — then fetch only the stale-or-absent
            # remainder, bounded by SCAN_REFRESH_CAP. Checked before the
            # hydrate_all branch because it is the strictly more complete
            # behaviour: hydrate_all's defining property is "never fetch", and
            # this path's is "fetch exactly what local caches cannot answer".
            self._deterministic_prewarm(tickers, max_workers=max_workers)
            return

        if metadata_cache.hydrate_all_enabled(self.config):
            # Stage 1: resolve everything the local caches already answer, and
            # STOP. Zero interactive `.info` fetches — the unresolved remainder
            # is reported, never fetched. The old order capped the ticker LIST
            # first, so a cached ticker past index 500 was dropped from the
            # scan's metadata entirely despite costing nothing to resolve; the
            # fix is to remove the cap from local resolution, not to move a
            # network budget around. Refreshing `.info` is the nightly
            # ingest_daily.fundamentals_slice() job's exclusive responsibility.
            # (Price/bar and social network access is unaffected by this flag.)
            self._reset_unresolved_info()   # per-run telemetry, not cumulative
            hydrated = self._hydrate_info_from_local(tickers)
            unresolved = [t for t in tickers if t not in self._info_cache]
            self._unresolved_info.update(unresolved)
            print(f"  Info hydrate (local-only): {hydrated} resolved from cache, "
                  f"{len(unresolved)} unresolved of {len(tickers)} "
                  f"— 0 .info fetches; refresh is ingest_daily's job")
            return
        else:
            # Legacy (flag off): the network refresh is still capped, but the
            # cap bounds FETCHES, not what the scorer is allowed to see.
            # Every ticker with a FRESH record on disk is hydrated first (no
            # network, no write), so the 500-name shuffle below only ever
            # decides which STALE/absent names get a live `.info` call. Before
            # this, a fresh-cached name past the cap reached `_score_one` with
            # `info=None` and scored quality == earnings == 50 (the neutral
            # placeholder), and bypassed the market-cap / sector pre-screen —
            # randomly, a different ~third of the board every day.
            self._hydrate_fresh_from_disk(tickers)
            # Cap to avoid drowning in .info calls — shuffle first so we don't bias toward
            # alphabetically early tickers (A-B) when the universe is sorted A-Z
            shuffled = list(tickers)
            _random.shuffle(shuffled)
            tickers = shuffled[:500]
            uncached = [t for t in tickers if t not in self._info_cache]
            if not uncached:
                return
        print(f"  Parallel info fetch for {len(uncached)} tickers ({max_workers} workers, 5s timeout/ticker)...")
        t0 = time.time()

        def _fetch_with_timeout(ticker: str) -> tuple:
            """Each worker uses _get_stock_info which has a hard 5s timeout."""
            return ticker, self._get_stock_info(ticker, timeout=5.0)

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(_fetch_with_timeout, t): t for t in uncached}
            for future in as_completed(futures):
                try:
                    ticker, info = future.result(timeout=8)
                    self._info_cache[ticker] = info
                except Exception as e:
                    ticker = futures[future]
                    print(f"  Warning: info fetch failed for {ticker}: {e}")
                    self._info_cache[ticker] = {}

        print(f"  Info pre-warm done in {time.time() - t0:.1f}s")
        # Persist newly fetched info to disk so next scan reuses it
        self._save_disk_info_cache()

    def _refresh_live_prices(self) -> None:
        """Public.com prices for the universe, regular session only.

        Overwrites only the "today's close" data point used in scoring; OHLCV
        history from yfinance is still used for all multi-period calculations.
        Off-session there are no live prices and every reader falls back to the
        last close: Public.com serves stale quotes then (2026-07-05).
        """
        self._live_prices = {}
        try:
            from data_freshness import market_status

            status = market_status()
            if live_quotes_available(status):
                t0 = time.time()
                live_prices, failures = live_quotes(self.scan_universe, session_status=status)
                self._live_prices = live_prices
                print(f"  Public.com live prices: {len(live_prices)} tickers "
                      f"({len(failures)} unavailable) in {time.time() - t0:.1f}s")
        except Exception as e:
            print(f"  Public.com price refresh skipped: {e}")

    def _score_all_universe(self) -> List["DiscoveredStock"]:
        """Score every ticker in the universe directly, bypassing scan gates.

        Used when universe < 500 tickers. Runs the full 6-factor scorer on each
        ticker and returns those above min_discovery_score as candidates.
        """
        from stock_scorer import StockScorer
        # No-ops unless an analyze run activated the theater's progress channel.
        from analysis_progress import emit_stage, emit_counter

        scan_start = time.time()
        # symbols list feeds the Observatory sky — every dot is one of these.
        emit_stage("scan_universe", tickers=len(self.scan_universe),
                   symbols=list(self.scan_universe)[:3000])

        # Raise the fd soft limit first (audit 0.3): under cron the inherited
        # limit is 256, which a 3000-ticker threaded scan blows past → Errno 24.
        try:
            from runtime_limits import raise_fd_limit
            soft, _ = raise_fd_limit()
            print(f"  fd soft limit: {soft}")
        except Exception as e:
            print(f"  [scan] fd-limit raise skipped: {e}")

        # Bound the disk cache: drop bars files older than the overnight TTL so the
        # per-key files don't accumulate into multi-GB write-only bloat.
        try:
            from yf_session import sweep_stale_cache
            swept = sweep_stale_cache()
            if swept:
                print(f"  Swept {swept} stale bars-cache files")
        except Exception as e:
            print(f"  Cache sweep skipped: {e}")

        # Phase 1: Batch download price data. Score-all only consumes 3mo bars
        # (score_stock uses 3mo; near_52wk_high is 0.0 here), so skip the 1y pull
        # — it was pure waste and stole the rate budget the 3mo batch needs.
        #
        # Phase 3.7: prefer the local bar store. A warm store makes the scan
        # CPU-bound and independent of Yahoo entirely; only fall back to the
        # network prewarm (and its Phase-2 throttle-gated 1y fallback) when
        # the store can't cover today (cold/stale/empty/unreadable).
        t0 = time.time()
        from yf_throttle import get_throttle_stats, reset_throttle_stats
        _store_loaded = self._load_universe_from_store(self.scan_universe)
        if _store_loaded is None:
            reset_throttle_stats()
            self._prewarm_cache(self.scan_universe, periods=("3mo",))
            cov = sum(1 for t in self.scan_universe if f"{t}_3mo" in self._price_cache)
            # THE amplification fix (Phase 2). Low coverage has two causes with
            # opposite remedies: genuine data gaps (a 1y pull may help) vs Yahoo
            # throttling us (a 1y pull re-requests the WHOLE universe at the worst
            # possible moment — this is what turned the 2026-07-23 scan into a
            # 10-minute death spiral). Only fall back to 1y when we were NOT throttled.
            _thr = get_throttle_stats().get("throttle", 0)
            if cov < len(self.scan_universe) * 0.5:
                if _thr > 0:
                    print(f"  3mo prewarm covered {cov}/{len(self.scan_universe)} but hit "
                          f"{_thr} throttle event(s) — NOT adding a 1y fallback (refetching the "
                          f"whole universe while rate-limited amplifies the throttle). "
                          f"Reporting reduced coverage.")
                else:
                    print(f"  3mo prewarm covered only {cov}/{len(self.scan_universe)}, no "
                          f"throttling detected — adding 1y fallback")
                    self._prewarm_cache(self.scan_universe, periods=("1y",))
        print(f"  Price pre-warm done in {time.time() - t0:.1f}s")
        covered = sum(
            1 for t in self.scan_universe
            if f"{t}_3mo" in self._price_cache or f"{t}_1y" in self._price_cache
        )
        emit_stage("scan_bars_ready", covered=covered,
                   universe=len(self.scan_universe), secs=round(time.time() - t0, 1))
        # Scan Contract: record the REAL bars coverage + intended universe the
        # gates need (this was computed, then discarded into emit_stage only —
        # the number whose absence let a 24%-coverage scan read `degraded:false`).
        if self.portfolio_id:
            try:
                import scan_health
                scan_health.heartbeat(self.portfolio_id, "bars_ready",
                                      universe=len(self.scan_universe),
                                      bars_covered=covered)
            except Exception as _he:
                print(f"  [scan-health] bars heartbeat skipped: {_he}")

        # Phase 1b: Public.com live prices
        self._refresh_live_prices()

        # Phase 2: Price/volume pre-filter
        def _get_cached_df(ticker: str):
            df = self._price_cache.get(f"{ticker}_3mo")
            if df is None:
                df = self._price_cache.get(f"{ticker}_1y")
            return df

        survivors = [
            t for t in self.scan_universe
            if self._passes_price_volume_filter(t, _get_cached_df(t))
        ]
        print(f"  Price/volume pre-filter: {len(self.scan_universe)} → {len(survivors)} survivors")
        emit_stage("scan_prefiltered", universe=len(self.scan_universe),
                   survivors=len(survivors), survivor_symbols=list(survivors)[:3000])

        if not survivors:
            return []

        # Phase 3: Pre-warm .info for survivors
        import random as _random
        shuffled = list(survivors)
        _random.shuffle(shuffled)
        self._prewarm_info_cache(shuffled)

        # Phase 4: Score all survivors with the full 6-factor model. Now that bars
        # are passed in (no per-ticker download), this is CPU-bound pandas work plus
        # the occasional residual fetch — parallelize across workers and merge
        # results serially to keep ordering and avoid shared-state races.
        scorer = StockScorer(config=self.config)
        scorer._get_benchmark_data()  # warm benchmark once so workers don't race the fetch
        candidates = []
        all_scores_for_store: list = []  # ALL scores, not just candidates
        threshold = self.discovery_config.get("min_discovery_score", 30)

        def _score_one(ticker: str):
            try:
                info = self._info_cache.get(ticker)
                df = _get_cached_df(ticker)
                # Stage 3 (default OFF): a ticker with no usable fundamentals
                # after its refresh attempt is INELIGIBLE for this cycle. It
                # returns no store row at all, so no fabricated 50.0 composite
                # can reach ScoreStore, `get_top_by_blended`, or the board.
                # `self._degraded_info` is empty on every legacy path.
                if ticker in self._degraded_info:
                    return ("DEGRADED", self._degraded_info[ticker])
                if not self._passes_filters(ticker, df, info if isinstance(info, dict) else {}):
                    return ("REJECTED", "prescreen")
                # Reuse the prewarmed 3mo bars (df) so the scorer doesn't re-download.
                score = scorer.score_stock(ticker, info=info, df=df)
                if not score:
                    return ("REJECTED", "no_score")

                store_row = {
                    "ticker": ticker,
                    "composite": score.composite_score,
                    "momentum": score.price_momentum_score,
                    "quality": score.quality_score,
                    "earnings": score.earnings_growth_score,
                    "volume": score.volume_score,
                    "volatility": score.volatility_score,
                    "value_timing": score.value_timing_score,
                }

                candidate = None
                if score.composite_score >= threshold:
                    sector = ""
                    market_cap_m = (info.get("marketCap", 0) or 0) / 1e6 if isinstance(info, dict) else 0.0
                    if isinstance(info, dict):
                        sector = info.get("sector", "")
                    if self._live_prices.get(ticker):
                        current_price = float(self._live_prices[ticker])
                    elif df is not None and len(df) > 0:
                        current_price = float(df["Close"].iloc[-1])
                    else:
                        current_price = 0.0
                    avg_volume = 0
                    if df is not None and "Volume" in df.columns:
                        _vol_mean = df["Volume"].iloc[-20:].mean()
                        avg_volume = int(_vol_mean) if pd.notna(_vol_mean) else 0
                    candidate = DiscoveredStock(
                        ticker=ticker,
                        source="SCORE_ALL",
                        discovery_score=score.composite_score,
                        sector=sector,
                        market_cap_m=round(market_cap_m, 1),
                        avg_volume=avg_volume,
                        current_price=current_price,
                        momentum_20d=0.0,
                        rsi_14=0.0,
                        volume_ratio=0.0,
                        near_52wk_high_pct=0.0,
                        discovered_date=date.today().isoformat(),
                        notes=f"score_all | momentum={score.price_momentum_score:.0f} "
                              f"value={score.value_timing_score:.0f} quality={score.quality_score:.0f}",
                    )
                return ("SCORED", (store_row, candidate))
            except Exception as e:
                print(f"  Score-all: skip {ticker} ({e})")
                return ("REJECTED", "error")

        # Every exit from `_score_one` is now a named outcome rather than a
        # bare `None` that meant three different things (pre-screen reject,
        # scorer returned nothing, exception). That ambiguity is why an earlier
        # audit could not account for 26 of 531 survivors. Behaviour on the
        # legacy path is unchanged: REJECTED is skipped exactly as None was.
        import scan_resolution
        recon = scan_resolution.Reconciliation(survivors=len(survivors))
        _scored_n = 0
        with ThreadPoolExecutor(max_workers=8) as _score_pool:
            for ticker, res in zip(survivors, _score_pool.map(_score_one, survivors)):
                # Counter emits from THIS (consuming) thread — the progress
                # contextvar isn't visible inside the pool workers.
                _scored_n += 1
                emit_counter("scoring", _scored_n, len(survivors))
                if not res:
                    recon.rejected[ticker] = "unknown"
                    continue
                kind, payload = res
                if kind == "DEGRADED":
                    recon.degraded[ticker] = payload
                    continue
                if kind == "REJECTED":
                    recon.rejected[ticker] = payload
                    continue
                store_row, candidate = payload
                recon.scored += 1
                recon.scored_tickers.add(ticker)
                all_scores_for_store.append(store_row)
                if candidate is not None:
                    candidates.append(candidate)

        # Held on THIS instance only. There is deliberately no module-level
        # cache: a process-global would let one desk's run be ruled on with
        # another desk's numbers, and would leave a stale verdict lying around
        # for a later run to consume as though it were fresh. The caller that
        # needs it asks explicitly — `discover_stocks(return_reconciliation=True)`.
        self._reconciliation = recon
        if not recon.balanced:
            # Loud, never fatal: a scan that cannot account for its own
            # population has a bug worth seeing, but killing the desk's
            # rebuild over an accounting slip would be a worse outcome.
            print(f"  [scan_resolution] RECONCILIATION MISMATCH: "
                  f"survivors={recon.survivors} scored={recon.scored} "
                  f"degraded={len(recon.degraded)} rejected={len(recon.rejected)}")
        if recon.degraded:
            print(f"  Excluded from candidacy (no usable fundamentals): "
                  f"{len(recon.degraded)}")

        candidates.sort(key=lambda x: x.discovery_score, reverse=True)
        total_elapsed = time.time() - scan_start
        print(f"\nScore-all complete: {len(candidates)} candidates from {len(survivors)} scored "
              f"(in {total_elapsed:.1f}s)")
        # Scan Contract (counts half): heartbeat what the scan actually saw —
        # survivors, candidates, and the real scored count — into the running
        # health record. watchlist_manager.finish() reads these back and rules
        # on the gates. (When a scan runs standalone, with no begin(), heartbeat
        # is a safe no-op.)
        if self.portfolio_id:
            try:
                import scan_health
                scan_health.heartbeat(
                    self.portfolio_id, "scored",
                    universe=len(self.scan_universe),
                    survivors=len(survivors),
                    candidates=len(candidates),
                    scored=len(all_scores_for_store),
                    full_universe=bool(self.full_universe),
                )
            except Exception as he:
                print(f"  Scan health heartbeat failed (non-fatal): {he}")

        emit_stage("scan_scored", scored=len(survivors), candidates=len(candidates),
                   secs=round(total_elapsed, 1),
                   # Real per-ticker composites (rounded) so the sky can place
                   # every scored star at its true radius, plus the ignited set.
                   scores=[[r["ticker"], round(float(r["composite"]))]
                           for r in all_scores_for_store][:3000],
                   candidate_symbols=[{"t": c.ticker,
                                       "s": round(float(c.discovery_score), 1),
                                       "sec": c.sector or ""}
                                      for c in candidates][:300])

        # Save ALL scores to ScoreStore (not just candidates above threshold)
        if self.portfolio_id and all_scores_for_store:
            try:
                from score_store import ScoreStore
                ScoreStore(self.portfolio_id).save_scores(all_scores_for_store)
                print(f"  ScoreStore: saved {len(all_scores_for_store)} scores")
            except Exception as e:
                print(f"  ScoreStore write failed (non-fatal): {e}")

        return candidates

    def _rank_max2_two_day_candidates(
        self, candidates: List[DiscoveredStock]
    ) -> List[DiscoveredStock]:
        """Rank MAX2 scan survivors for the next two sessions.

        This is deliberately a discovery ranking, not a trade decision. It
        blends only observable short-horizon inputs and appends the evidence to
        each candidate note for the allocator's later review.
        """
        ranking = self.discovery_config.get("ranking", {}) or {}
        if ranking.get("model") != "max2_two_day_expected_return":
            return candidates

        limit = int(self.discovery_config.get("max_candidates", len(candidates)) or len(candidates))
        shortlist = sorted(candidates, key=lambda item: item.discovery_score, reverse=True)[:limit]
        max_news_age_days = float(ranking.get("news_max_age_days", 2) or 2)
        headlines: Dict[str, list] = {}
        if shortlist:
            try:
                from macro_context import get_position_headlines
                headlines = get_position_headlines(
                    [item.ticker for item in shortlist],
                    max_per_ticker=2,
                    max_age_minutes=int(max_news_age_days * 24 * 60),
                )
            except Exception as exc:
                print(f"  MAX2 candidate news unavailable (non-fatal): {exc}")

        for candidate in shortlist:
            df = self._price_cache.get(f"{candidate.ticker}_3mo")
            if df is None or df.empty or "Close" not in df.columns:
                continue
            close = df["Close"].dropna()
            volume = df["Volume"].dropna() if "Volume" in df.columns else pd.Series(dtype=float)
            if len(close) < 21:
                continue

            current = float(self._live_prices.get(candidate.ticker) or close.iloc[-1])
            momentum_5d = (current / float(close.iloc[-6]) - 1.0) * 100 if len(close) >= 6 else 0.0
            momentum_20d = (current / float(close.iloc[-21]) - 1.0) * 100
            acceleration = momentum_5d - momentum_20d / 4.0
            momentum_points = min(30.0, max(0.0, momentum_20d * 0.8 + acceleration * 2.0))

            rvol = 1.0
            if len(volume) >= 21:
                baseline = float(volume.iloc[-21:-1].mean())
                if baseline > 0:
                    rvol = float(volume.iloc[-1]) / baseline
            rvol_points = min(20.0, max(0.0, (rvol - 1.0) * 10.0))

            prior_close = float(close.iloc[-2])
            open_price = float(df["Open"].iloc[-1]) if "Open" in df.columns else prior_close
            gap_pct = (open_price / prior_close - 1.0) * 100 if prior_close > 0 else 0.0
            continuation = current >= open_price and current >= prior_close
            breakout_points = min(15.0, max(0.0, 10.0 - candidate.near_52wk_high_pct) + (5.0 if gap_pct > 0 and continuation else 0.0))

            fresh_news = [
                item for item in headlines.get(candidate.ticker, [])
                if 0 <= float(item.get("age_minutes", -1)) <= max_news_age_days * 24 * 60
            ]
            news_points = min(15.0, 7.5 * len(fresh_news))

            avg_volume = float(volume.iloc[-20:].mean()) if len(volume) >= 20 else 0.0
            avg_dollar_volume = avg_volume * current
            liquidity_floor = float((self.discovery_config.get("filters", {}) or {}).get("min_avg_dollar_volume", 25_000_000))
            liquidity_points = min(10.0, 10.0 * avg_dollar_volume / max(liquidity_floor, 1.0))

            atr_points = 0.0
            if {"High", "Low"}.issubset(df.columns) and len(df) >= 15:
                highs = df["High"].iloc[-14:].astype(float)
                lows = df["Low"].iloc[-14:].astype(float)
                previous = close.shift(1).iloc[-14:].astype(float)
                true_range = pd.concat([highs - lows, (highs - previous).abs(), (lows - previous).abs()], axis=1).max(axis=1)
                atr_pct = float(true_range.mean()) / current * 100 if current > 0 else 0.0
                atr_points = max(0.0, 10.0 - abs(atr_pct - 5.0) * 2.0)

            expected_return_score = momentum_points + rvol_points + breakout_points + news_points + liquidity_points + atr_points
            candidate.discovery_score = round(min(100.0, expected_return_score), 1)
            candidate.notes = (
                f"2d expected-return rank {candidate.discovery_score:.1f}; "
                f"acceleration {acceleration:+.1f}%, RVOL {rvol:.1f}x, "
                f"gap {gap_pct:+.1f}%, fresh catalysts {len(fresh_news)}, "
                f"ADV ${avg_dollar_volume / 1_000_000:.1f}M"
            )

        return sorted(shortlist, key=lambda item: item.discovery_score, reverse=True)

    def run_all_scans(self) -> List[DiscoveredStock]:
        """
        Run all enabled discovery scans.

        Returns:
            List of discovered stocks, deduplicated and sorted by score
        """
        scan_types = self.discovery_config.get("scan_types", {
            "momentum_breakouts": True,
            "oversold_bounces": True,
            "sector_leaders": True,
            "volume_anomalies": True,
            "relative_volume_surge": True,
        })

        all_candidates = []
        scan_start = time.time()

        # Week-seeded deterministic shuffle (audit 2.21). The old code sorted
        # alphabetically then capped at MAX_UNIVERSE, so for max/max2 (universe
        # >3000) the alphabetical tail (W–Z) was dropped EVERY day — a permanent
        # blind spot that defeats the week-seeded shuffle the provider applies
        # upstream. A shuffle seeded on the ISO week is identical within a week
        # (download chunks stay stable → batch cache keys hold) but rotates which
        # names fall past the cap across weeks.
        import random as _rnd
        _week = date.today().isocalendar()[1]
        self.scan_universe = sorted(self.scan_universe)  # canonical base
        _rnd.Random(_week).shuffle(self.scan_universe)

        # Retain the legacy budget unless a desk explicitly requests a full
        # scan with null. This is independent of the final watchlist size.
        max_scan_tickers = self.discovery_config.get("max_scan_tickers", 3000)
        if max_scan_tickers is not None and len(self.scan_universe) > max_scan_tickers:
            _dropped = len(self.scan_universe) - max_scan_tickers
            print(f"  Universe capped at {max_scan_tickers} (was {len(self.scan_universe)}; "
                  f"{_dropped} rotated out this week — not a fixed alphabetical tail)")
            self.scan_universe = self.scan_universe[:max_scan_tickers]

        print(f"Running discovery scans on {len(self.scan_universe)} tickers...")

        # Score-all remains the legacy default. Desks with an explicit scan-led
        # mandate can turn it off so their configured scan types are reached.
        if self.discovery_config.get("score_all_enabled", True):
            print(f"  Score-all mode: {len(self.scan_universe)} tickers")
            return self._score_all_universe()

        # Phase 1: Batch download price data. Like score-all, prefer the warm
        # local bar store and run the network prewarm only when the store
        # can't cover today. These scans read "1y" frames as well as "3mo",
        # so the store fills both. (2026-10-22: skipping the store here cost
        # MAX2 131 Yahoo downloads and a 429 s scan against the 240 s budget.)
        t0 = time.time()
        if self._load_universe_from_store(self.scan_universe, periods=("1y", "3mo")) is None:
            self._prewarm_cache(self.scan_universe)
        print(f"  Price pre-warm done in {time.time() - t0:.1f}s")

        # Phase 1b: Refresh current prices via Public.com (real-time, single batch call).
        self._refresh_live_prices()

        # Phase 2: Price/volume pre-filter (no .info calls, just cached price data)
        def _get_cached_df(ticker: str):
            df = self._price_cache.get(f"{ticker}_3mo")
            if df is None:
                df = self._price_cache.get(f"{ticker}_1y")
            return df

        price_vol_survivors = [
            t for t in self.scan_universe
            if self._passes_price_volume_filter(t, _get_cached_df(t))
        ]
        cached_count = sum(1 for t in self.scan_universe if _get_cached_df(t) is not None)
        print(f"  Price data cached: {cached_count}/{len(self.scan_universe)} tickers")
        print(f"  Price/volume pre-filter: {len(self.scan_universe)} → {len(price_vol_survivors)} survivors")

        # The scan contract needs the same real coverage signal in both scan
        # modes.  Previously only score-all emitted it, leaving specialized
        # desks with an incomplete health record.
        if self.portfolio_id:
            try:
                import scan_health
                scan_health.heartbeat(
                    self.portfolio_id, "bars_ready",
                    universe=len(self.scan_universe),
                    bars_covered=cached_count,
                )
            except Exception as he:
                print(f"  Scan health heartbeat failed (non-fatal): {he}")

        if not price_vol_survivors:
            print("  WARNING: 0 survivors after price/volume filter — data fetch may have failed")
            import scan_resolution
            self._reconciliation = scan_resolution.Reconciliation(survivors=0)
            return []

        # Phase 3: Pre-warm .info for survivors only (not the full universe).
        # Shuffle before slicing so we don't bias toward alphabetically early tickers.
        import random as _random
        shuffled_survivors = list(price_vol_survivors)
        _random.shuffle(shuffled_survivors)
        self._prewarm_info_cache(shuffled_survivors)

        # Deterministic resolution marks names whose fundamentals could not be
        # established.  Specialized scans must not feed those names through
        # `_analyze_stock`, whose legacy fallback can otherwise neutral-fill
        # missing metadata.  All scan types now operate on the same explicitly
        # resolved population that the reconciliation accounts for.
        degraded = {
            ticker: reason
            for ticker, reason in getattr(self, "_degraded_info", {}).items()
            if ticker in price_vol_survivors
        }
        scan_survivors = [
            ticker for ticker in price_vol_survivors if ticker not in degraded
        ]

        # Phase 4: Run scans — each wrapped independently so one crash doesn't kill the rest
        if scan_survivors and scan_types.get("momentum_breakouts", True):
            t0 = time.time()
            try:
                all_candidates.extend(self.scan_momentum_breakouts(scan_survivors))
            except Exception as e:
                print(f"    Momentum scan error (skipped): {e}")
            print(f"    Momentum scan: {time.time() - t0:.1f}s")

        if scan_survivors and scan_types.get("oversold_bounces", True):
            t0 = time.time()
            try:
                all_candidates.extend(self.scan_oversold_bounces(scan_survivors))
            except Exception as e:
                print(f"    Oversold scan error (skipped): {e}")
            print(f"    Oversold scan: {time.time() - t0:.1f}s")

        if scan_survivors and scan_types.get("sector_leaders", True):
            t0 = time.time()
            try:
                all_candidates.extend(self.scan_sector_leaders(scan_survivors))
            except Exception as e:
                print(f"    Sector scan error (skipped): {e}")
            print(f"    Sector scan: {time.time() - t0:.1f}s")

        if scan_survivors and scan_types.get("volume_anomalies", True):
            t0 = time.time()
            try:
                all_candidates.extend(self.scan_volume_anomalies(scan_survivors))
            except Exception as e:
                print(f"    Volume scan error (skipped): {e}")
            print(f"    Volume scan: {time.time() - t0:.1f}s")

        if scan_survivors and scan_types.get("relative_volume_surge", True):
            t0 = time.time()
            try:
                all_candidates.extend(self.scan_relative_volume_surge(scan_survivors))
            except Exception as e:
                print(f"    Relative volume surge scan error (skipped): {e}")
            print(f"    Relative volume surge scan: {time.time() - t0:.1f}s")

        # Deduplicate by ticker (keep highest score)
        ticker_map: Dict[str, DiscoveredStock] = {}
        for candidate in all_candidates:
            existing = ticker_map.get(candidate.ticker)
            if existing is None or candidate.discovery_score > existing.discovery_score:
                ticker_map[candidate.ticker] = candidate

        # Sort by discovery score (global sort — used as-is in global mode,
        # or as pre-sort before bucket selection in bucketed mode)
        result = list(ticker_map.values())
        result.sort(key=lambda x: x.discovery_score, reverse=True)

        result = self._rank_max2_two_day_candidates(result)

        # Bucketed mode: select top-N per sector bucket when sector_weights configured
        watchlist_cfg = self.discovery_config.get("watchlist", {})
        sector_weights = watchlist_cfg.get("sector_weights", {})
        if sector_weights:
            total_slots = watchlist_cfg.get(
                "total_watchlist_slots",
                watchlist_cfg.get("max_tickers", 150),
            )
            result = self._select_by_buckets(result, sector_weights, total_slots)
            print(f"  Bucketed selection: {len(result)} candidates across {len(sector_weights)} sectors")

        max_candidates = self.discovery_config.get("max_candidates")
        if max_candidates is not None:
            result = result[:max(0, int(max_candidates))]

        # Specialized scans used to be the sole discovery path that returned
        # no population accounting.  That made the fail-closed write guard
        # preserve the board forever even when the scan itself succeeded.
        # Account for the exact deterministic population: a survivor either
        # produced a selected scan candidate, was explicitly degraded, or
        # matched none of the enabled scans.
        import scan_resolution
        survivor_set = set(price_vol_survivors)
        selected = {
            candidate.ticker for candidate in result
            if candidate.ticker in survivor_set and candidate.ticker not in degraded
        }
        recon = scan_resolution.Reconciliation(
            survivors=len(price_vol_survivors),
            scored=len(selected),
            scored_tickers=selected,
            degraded=degraded,
        )
        for ticker in scan_survivors:
            if ticker not in selected:
                recon.rejected[ticker] = "scan_no_match"
        self._reconciliation = recon

        if not recon.balanced:
            print(f"  [scan_resolution] RECONCILIATION MISMATCH: "
                  f"survivors={recon.survivors} scored={recon.scored} "
                  f"degraded={len(recon.degraded)} rejected={len(recon.rejected)}")

        if self.portfolio_id:
            try:
                import scan_health
                scan_health.heartbeat(
                    self.portfolio_id, "scored",
                    universe=len(self.scan_universe),
                    survivors=len(price_vol_survivors),
                    candidates=len(result),
                    full_universe=bool(self.full_universe),
                )
            except Exception as he:
                print(f"  Scan health heartbeat failed (non-fatal): {he}")

        total_elapsed = time.time() - scan_start
        print(f"\nTotal unique candidates: {len(result)} (scan completed in {total_elapsed:.1f}s)")
        return result


def discover_stocks(portfolio_id: str = None, full_universe: bool = False,
                    return_reconciliation: bool = False):
    """
    Convenience function to run discovery scans.

    Args:
        portfolio_id: Optional portfolio ID for portfolio-scoped config/universe.
        full_universe: bypass the 3-day rotation (day-zero / degraded recovery).
        return_reconciliation: when True, return `(candidates, reconciliation)`
            where `reconciliation` is THIS run's population accounting as a
            dict, or None if the run produced none. Default False keeps the
            legacy bare-list return for every existing caller.

    Returns:
        List of discovered stock candidates, or `(list, reconciliation|None)`
        when `return_reconciliation=True`.

    The reconciliation is handed back from the instance that produced it rather
    than cached anywhere. That is what makes it impossible for one run to be
    ruled on using another run's numbers, or for a stale verdict from an
    earlier scan to satisfy a later guard.
    """
    discovery = StockDiscovery(portfolio_id=portfolio_id, full_universe=full_universe)
    candidates = discovery.run_all_scans()
    if not return_reconciliation:
        return candidates
    recon = getattr(discovery, "_reconciliation", None)
    return candidates, (recon.to_dict() if recon is not None else None)


def format_discovery_report(candidates: List[DiscoveredStock], top_n: int = 20) -> str:
    """Format discovery results as a text report."""
    lines = []
    lines.append("=" * 70)
    lines.append("STOCK DISCOVERY REPORT")
    lines.append(f"Date: {date.today().isoformat()}")
    lines.append(f"Total Candidates: {len(candidates)}")
    lines.append("=" * 70)

    if not candidates:
        lines.append("\nNo candidates found matching criteria.")
        return "\n".join(lines)

    lines.append(f"\nTOP {min(top_n, len(candidates))} DISCOVERIES:\n")
    lines.append(f"{'Rank':<5} {'Ticker':<8} {'Score':<7} {'Source':<18} {'Mom%':<8} {'RSI':<6} {'Notes'}")
    lines.append("-" * 70)

    for i, c in enumerate(candidates[:top_n], 1):
        lines.append(
            f"{i:<5} {c.ticker:<8} {c.discovery_score:<7.1f} {c.source:<18} "
            f"{c.momentum_20d:>+6.1f}% {c.rsi_14:<6.0f} {c.notes[:25]}"
        )

    # Summary by source
    lines.append("\n" + "-" * 70)
    lines.append("BY SOURCE:")
    source_counts = {}
    for c in candidates:
        source_counts[c.source] = source_counts.get(c.source, 0) + 1
    for source, count in sorted(source_counts.items(), key=lambda x: x[1], reverse=True):
        lines.append(f"  {source}: {count}")

    return "\n".join(lines)


# ─── CLI for Testing ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("\n─── GScott Stock Discovery ───\n")

    candidates = discover_stocks()

    if candidates:
        report = format_discovery_report(candidates, top_n=25)
        print(report)

        # Show top 5 details
        print("\n" + "=" * 70)
        print("DETAILED VIEW - TOP 5:")
        print("=" * 70)
        for c in candidates[:5]:
            print(f"\n{c.ticker} ({c.sector})")
            print(f"  Score: {c.discovery_score} | Source: {c.source}")
            print(f"  Price: ${c.current_price} | Market Cap: ${c.market_cap_m:.0f}M")
            print(f"  Momentum: {c.momentum_20d:+.1f}% | RSI: {c.rsi_14:.0f}")
            print(f"  Volume Ratio: {c.volume_ratio:.1f}x | Near 52wk High: {c.near_52wk_high_pct:.1f}%")
            print(f"  Notes: {c.notes}")
    else:
        print("No candidates discovered.")
