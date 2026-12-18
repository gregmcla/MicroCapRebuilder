#!/usr/bin/env python3
"""
Watchlist Manager Module for GScott.

Manages the dynamic watchlist with:
- Core watchlist (manually curated, always included)
- Discovered stocks (from discovery scans)
- Automatic maintenance (mark stale, remove old)
- Enhanced schema with metadata

Usage:
    from watchlist_manager import WatchlistManager

    manager = WatchlistManager()
    manager.update_watchlist()  # Run discovery and update
    tickers = manager.get_active_tickers()  # Get trading candidates
"""

import json
import logging
import math
import os
import threading
import traceback
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set
import shutil

import metadata_cache

logger = logging.getLogger(__name__)


class WatchlistWriteFrozen(RuntimeError):
    """Raised when something tries to mutate the board inside the frozen window.

    Stage 3 promises that a metadata-degraded run leaves `watchlist.jsonl`, its
    daily backup and `watchlist_events.jsonl` byte-identical. That promise is
    only as good as the last person to add a step above the gate, so it is
    enforced structurally rather than by reading the code carefully: writes are
    frozen from the start of `update_watchlist` until the coverage decision is
    made, and anything that tries to write in that window fails loudly instead
    of silently voiding the guarantee.
    """


# ─── Stage 3 feature flag ─────────────────────────────────────────────────────
#
# Deliberately NOT `metadata.hydrate_all`. That flag has one job — make the
# interactive paths resolve `.info` locally instead of fetching — and it is the
# flag a canary would flip first to test exactly that, in isolation. Hanging a
# destructive-lifecycle change off it would mean a desk enabling local
# hydration silently also acquired a coverage gate, a reordered rebuild and a
# different sector balancer, with no way to try one without the other.
#
# Precedence matches hydrate_all's: env override > per-desk config > off.
STAGE3_ENV = "MCR_WATCHLIST_STAGE3"
STAGE3_CONFIG_KEY = "stage3_enabled"


def stage3_enabled(config: Optional[dict] = None) -> bool:
    """True when this desk opts into the Stage 3 watchlist lifecycle.

    Governs: the metadata-coverage gate, the `remove_poor_performers` reorder
    and its same-cycle re-add fix, and the classified-only/target-based sector
    balancer. Independent of `metadata.hydrate_all` in both directions — either
    can be on without the other.
    """
    raw = os.environ.get(STAGE3_ENV)
    if raw is not None:
        return metadata_cache.coerce_flag(raw, f"env {STAGE3_ENV}")
    if config:
        section = (config.get("discovery") or {}).get("watchlist")
        if isinstance(section, dict) and STAGE3_CONFIG_KEY in section:
            return metadata_cache.coerce_flag(
                section[STAGE3_CONFIG_KEY],
                f"config discovery.watchlist.{STAGE3_CONFIG_KEY}")
    return False


def _legacy_scan_reasons(stats: dict, config: Optional[dict] = None) -> list[str]:
    """Return still-valid pre-contract warnings.

    Do not use an absolute minimum discovery-universe size here. Strategy DNA
    may intentionally define a small universe (quiet-strength currently has
    89 names), so the former generic ``min_healthy_universe=150`` marked a
    complete 92% coverage scan degraded. The Scan Contract's desk-relative
    coverage/scored baselines and absolute coverage catastrophe floor detect
    actual data loss without confusing narrow mandate with failure.
    """
    reasons: list[str] = []
    if stats.get("discovery_error"):
        reasons.append(f"discovery error: {str(stats['discovery_error'])[:120]}")
    if stats.get("degraded_scan"):
        reasons.append("degraded scan (few stocks discovered) — board preserved")
    import scan_health
    min_board = scan_health.minimum_healthy_board(config)
    if int(stats.get("total_active") or 0) < min_board:
        reasons.append(f"watchlist thin ({stats.get('total_active')})")
    return reasons


# ─── Paths ────────────────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
# Use the same state root as the watchlist. Hosted data/ is the approved
# symlink into /var/lib/mcr/data; application releases remain read-only.
BACKUP_DIR = DATA_DIR / "backups" / "watchlist"
CONFIG_FILE = DATA_DIR / "config.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.jsonl"
CORE_WATCHLIST_FILE = DATA_DIR / "core_watchlist.jsonl"

from data_files import (
    get_watchlist_file, get_core_watchlist_file,
    get_transactions_file as get_transactions_file_for_portfolio,
    load_config as load_config_from_files,
)


def _sector_matches(yf_sector: str, filter_sectors: list) -> bool:
    """Fuzzy sector match: handles yfinance naming mismatches.
    Returns True if the yfinance sector contains any filter string or vice versa.
    Mirrors the same helper in stock_discovery.py to avoid circular imports.
    """
    if not yf_sector:
        return False
    yf_lower = yf_sector.lower()
    return any(
        f.lower() in yf_lower or yf_lower in f.lower()
        for f in filter_sectors
    )


@dataclass
class WatchlistEntry:
    """Enhanced watchlist entry with metadata."""
    ticker: str
    added_date: str = ""
    source: str = "CORE"  # CORE, MOMENTUM_BREAKOUT, OVERSOLD_BOUNCE, etc.
    discovery_score: float = 0.0
    score_delta: float = 0.0   # today_score - yesterday_score (0.0 on first day)
    sector: str = ""
    market_cap_m: float = 0.0
    avg_volume: int = 0
    last_checked: str = ""
    status: str = "ACTIVE"  # ACTIVE, STALE, REMOVED
    notes: str = ""
    # Social sentiment (populated by SocialSentimentProvider after scan)
    social_heat: str = ""            # COLD / WARM / HOT / SPIKING
    social_rank: Optional[int] = None  # ApeWisdom rank (1=most mentioned)
    social_bullish_pct: Optional[float] = None  # Stocktwits bullish %

    def __post_init__(self):
        if not self.added_date:
            self.added_date = date.today().isoformat()
        if not self.last_checked:
            self.last_checked = date.today().isoformat()


def load_config() -> dict:
    """Load configuration."""
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {}


class WatchlistManager:
    """
    Manages the stock watchlist with discovery integration.

    Maintains a hybrid watchlist:
    - Core tickers: Always included, manually curated
    - Discovered tickers: Added from discovery scans, can expire
    """

    #: Tickers dropped by the most recent `remove_poor_performers()` call.
    #: Cycle-scoped, never persisted — explicitly NOT a blacklist or cooldown.
    _last_poor_performer_removals: Set[str] = frozenset()

    #: Names the mandate gate judged a clear fit this cycle; None when no
    #: enforcing gate ran. Trimming drops borderline names before these.
    _mandate_fit: Optional[Set[str]] = None

    def __init__(self, portfolio_id: str = None):
        self.portfolio_id = portfolio_id
        self.config = load_config_from_files(portfolio_id) if portfolio_id else load_config()
        self.discovery_config = self.config.get("discovery", {}).get("watchlist", {})
        self.max_tickers = self.discovery_config.get("max_tickers", 250)
        self.stale_days = self.discovery_config.get("stale_days_threshold", 30)
        self.sector_weights = self.discovery_config.get("sector_weights", {})
        self.total_watchlist_slots = self.discovery_config.get(
            "total_watchlist_slots", self.max_tickers
        )
        # Resolve paths based on portfolio
        self._watchlist_file = get_watchlist_file(portfolio_id) if portfolio_id else WATCHLIST_FILE
        self._core_watchlist_file = get_core_watchlist_file(portfolio_id) if portfolio_id else CORE_WATCHLIST_FILE

    def _load_watchlist(self) -> List[WatchlistEntry]:
        """Load watchlist from JSONL file."""
        entries = []
        if self._watchlist_file.exists():
            with open(self._watchlist_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # skip corrupt/truncated lines
                    # Handle both old format (just ticker) and new format
                    if isinstance(data, dict):
                        if "ticker" in data:
                            entries.append(WatchlistEntry(**data))
                    elif isinstance(data, str):
                        entries.append(WatchlistEntry(ticker=data))
        return entries

    # ── Stage 3 write barrier ─────────────────────────────────────────────
    #
    # A plain flag, set by `_run_update_cycle` on the Stage-3 path and cleared
    # the moment the coverage decision allows destructive work. The public
    # `update_watchlist` wrapper clears it in a `finally`, so it cannot outlive
    # the call that opened it on any path — early return or exception.
    #
    # It covers `_save_watchlist` (and therefore the daily backup, which
    # `_save_watchlist` mints as a side effect of its first call) and event
    # emission via `_record_events`. Inert on the flag-off path, which never
    # sets it.

    _writes_frozen = False

    def _record_events(self, events: List[dict]) -> int:
        """Emit watchlist events — but never from inside the frozen window.

        Requirement: a blocked rebuild must not produce phantom add/remove
        events. Routing the new Stage-3 emissions through one helper makes that
        a property of the code rather than of remembering to check.
        """
        if self._writes_frozen:
            raise WatchlistWriteFrozen(
                f"watchlist_events write attempted while frozen "
                f"(portfolio={self.portfolio_id}, {len(events)} event(s))")
        if not events:
            return 0
        try:
            from watchlist_events import record_many
            return record_many(portfolio_id=self.portfolio_id, events=events)
        except Exception as e:
            print(f"  [watchlist_events] emit failed (non-fatal): {e}")
            return 0

    def _save_watchlist(self, entries: List[WatchlistEntry]):
        """Save watchlist to JSONL file using atomic write (temp + rename).

        Cross-process lock blocks concurrent writers (cron scan + API scan races)."""
        if self._writes_frozen:
            raise WatchlistWriteFrozen(
                f"watchlist write attempted before the metadata-coverage "
                f"decision (portfolio={self.portfolio_id}). Every destructive "
                f"step must sit AFTER the gate — including anything that would "
                f"mint today's backup snapshot.")
        from portfolio_lock import portfolio_lock
        with portfolio_lock(self.portfolio_id):
            # Backup existing — per-portfolio path, once a day. The old shared
            # filename (watchlist_DATE.jsonl, no portfolio_id) let every portfolio
            # clobber every other portfolio's "safety" backup, and copied on all
            # ~6 saves per scan. Scope it per portfolio and snapshot once/day.
            if self._watchlist_file.exists():
                backup_dir = BACKUP_DIR / (self.portfolio_id or "_global")
                backup_dir.mkdir(parents=True, exist_ok=True)
                backup_path = backup_dir / f"watchlist_{date.today().isoformat()}.jsonl"
                if not backup_path.exists():
                    shutil.copy(self._watchlist_file, backup_path)

            # Atomic write: write to temp file then rename to avoid partial writes
            tmp_path = self._watchlist_file.with_suffix(".jsonl.tmp")
            try:
                with open(tmp_path, "w") as f:
                    for entry in entries:
                        f.write(json.dumps(asdict(entry)) + "\n")
                tmp_path.replace(self._watchlist_file)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

    def _load_core_watchlist(self) -> Set[str]:
        """Load core watchlist tickers."""
        core_tickers = set()

        # First check for dedicated core file
        if self._core_watchlist_file.exists():
            with open(self._core_watchlist_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(data, dict) and "ticker" in data:
                        core_tickers.add(data["ticker"])
                    elif isinstance(data, str):
                        core_tickers.add(data)

        # Also include any CORE-sourced entries from main watchlist
        entries = self._load_watchlist()
        for entry in entries:
            if entry.source == "CORE":
                core_tickers.add(entry.ticker)

        return core_tickers

    def get_active_tickers(self) -> List[str]:
        """
        Get list of active tickers for trading.

        Returns only ACTIVE status tickers.
        """
        entries = self._load_watchlist()
        return [e.ticker for e in entries if e.status == "ACTIVE"]

    def get_all_entries(self) -> List[WatchlistEntry]:
        """Get all watchlist entries with full metadata."""
        return self._load_watchlist()

    def add_discovered_stocks(self, discovered_stocks: List) -> int:
        """
        Add discovered stocks to watchlist.

        Args:
            discovered_stocks: List of DiscoveredStock objects from stock_discovery

        Returns:
            Number of new stocks added
        """
        entries = self._load_watchlist()
        existing_tickers = {e.ticker for e in entries}

        added_count = 0

        for stock in discovered_stocks:
            if stock.ticker in existing_tickers:
                # Update existing entry
                for entry in entries:
                    if entry.ticker == stock.ticker:
                        entry.last_checked = date.today().isoformat()
                        entry.discovery_score = stock.discovery_score
                        entry.status = "ACTIVE"  # Reactivate if was stale
                        if entry.source == "CORE":
                            pass  # Keep CORE designation
                        elif stock.discovery_score > entry.discovery_score:
                            entry.source = stock.source
                            entry.notes = stock.notes
                        break
            else:
                # Add new entry — normalize missing sector to "Unknown" so
                # downstream code can reliably check sector == "Unknown" vs ""
                new_entry = WatchlistEntry(
                    ticker=stock.ticker,
                    added_date=stock.discovered_date,
                    source=stock.source,
                    discovery_score=stock.discovery_score,
                    sector=stock.sector if stock.sector else "Unknown",
                    market_cap_m=stock.market_cap_m,
                    avg_volume=stock.avg_volume,
                    last_checked=date.today().isoformat(),
                    status="ACTIVE",
                    notes=stock.notes,
                )
                entries.append(new_entry)
                added_count += 1
                # Emit a watchlist event for the position-lineage timeline.
                # Non-fatal — never blocks the watchlist mutation.
                try:
                    from watchlist_events import record_watchlist_event
                    record_watchlist_event(
                        portfolio_id=self.portfolio_id,
                        ticker=stock.ticker,
                        kind="added",
                        reason=f"discovery:{stock.source}" if stock.source else "discovery",
                        source="discovery",
                    )
                except Exception:
                    pass

        self._save_watchlist(entries)
        return added_count

    def mark_stale_tickers(self) -> int:
        """
        Mark tickers that haven't been refreshed as stale.

        Core tickers are never marked stale.

        Returns:
            Number of tickers marked stale
        """
        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()
        stale_threshold = date.today() - timedelta(days=self.stale_days)
        stale_count = 0

        for entry in entries:
            if entry.ticker in core_tickers:
                continue  # Never mark core as stale

            if entry.status != "ACTIVE":
                continue

            last_checked = datetime.fromisoformat(entry.last_checked).date()
            if last_checked < stale_threshold:
                entry.status = "STALE"
                stale_count += 1

        self._save_watchlist(entries)
        return stale_count

    def remove_stale_tickers(self, older_than_days: int = 60) -> int:
        """
        Remove tickers that have been stale for too long.

        Args:
            older_than_days: Remove if stale for this many days

        Returns:
            Number of tickers removed
        """
        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()
        removal_threshold = date.today() - timedelta(days=older_than_days)

        new_entries = []
        removed_count = 0

        for entry in entries:
            if entry.ticker in core_tickers:
                new_entries.append(entry)
                continue

            if entry.status == "STALE":
                last_checked = datetime.fromisoformat(entry.last_checked).date()
                if last_checked < removal_threshold:
                    removed_count += 1
                    continue  # Don't include in new list

            new_entries.append(entry)

        self._save_watchlist(new_entries)
        return removed_count

    def enforce_max_size(self) -> int:
        """
        Enforce maximum watchlist size.

        Removes lowest-scoring non-core tickers if over limit.

        Returns:
            Number of tickers removed
        """
        entries = self._load_watchlist()

        if len(entries) <= self.max_tickers:
            return 0

        core_tickers = self._load_core_watchlist()

        # Separate core and non-core
        core_entries = [e for e in entries if e.ticker in core_tickers]
        non_core_entries = [e for e in entries if e.ticker not in core_tickers]

        # Sort non-core by discovery score (lowest first)
        non_core_entries.sort(key=lambda x: x.discovery_score)

        # Calculate how many to remove
        slots_for_non_core = self.max_tickers - len(core_entries)
        to_remove = len(non_core_entries) - slots_for_non_core

        if to_remove <= 0:
            return 0

        # Keep top scoring non-core
        kept_non_core = non_core_entries[to_remove:]
        final_entries = core_entries + kept_non_core

        self._save_watchlist(final_entries)
        return to_remove

    def _fetch_sector_with_timeout(self, ticker: str, timeout: float = 5.0) -> str:
        """
        Fetch sector for a single ticker from yfinance using a daemon thread
        with a hard timeout (same pattern as StockDiscovery._get_stock_info).

        Returns the sector string, or "" on failure/timeout.
        """
        from price_layer import company_info

        result: list = [""]

        def _fetch() -> None:
            try:
                info = company_info(ticker)
                result[0] = info.get("sector", "")
            except Exception as e:
                print(f"Warning: sector fetch failed for {ticker}: {e}")

        t = threading.Thread(target=_fetch, daemon=True)
        t.start()
        t.join(timeout=timeout)
        return result[0]

    def _backfill_missing_sectors(self, entries: List[WatchlistEntry], batch_limit: int = 20) -> int:
        """
        Self-healing backfill: find ACTIVE entries with missing/Unknown sector
        and attempt to fetch from yfinance. Updates entries in-place.

        Args:
            entries: The current list of WatchlistEntry objects (mutated in-place).
            batch_limit: Maximum number of tickers to backfill per call (avoids
                         slowing down the scan cycle).

        Returns:
            Number of entries successfully backfilled with a real sector.
        """
        needs_backfill = [
            e for e in entries
            if e.status == "ACTIVE" and (not e.sector or e.sector == "Unknown")
        ]

        if not needs_backfill:
            return 0

        # Stage 1 flag ON: repair EVERY missing ACTIVE entry from the local
        # caches. `batch_limit` exists to bound wall-clock spent on network
        # fetches; a dict lookup costs nothing, so bounding local resolution by
        # it only leaves names stuck on "Unknown" for no reason (30 cached
        # sectors with batch_limit=20 repaired 20 and abandoned 10). The limit
        # applies to the legacy flag-off fetch branch only.
        #
        # NO try/except around the flag check: a broad fail-open would turn any
        # error while RESOLVING the flag into a silent network fallback — the
        # one outcome the flag exists to prevent.
        if metadata_cache.hydrate_all_enabled(self.config):
            # Canonical bulk resolver: one read of BOTH the .info pickle and the
            # sector map for the whole set, one shared field policy. The legacy
            # branch below sees only the sector map; the pickle carries far more
            # tickers.
            resolution = metadata_cache.resolve([e.ticker for e in needs_backfill])
            filled = 0
            unresolved = 0
            for entry in needs_backfill:
                sector = resolution.resolved.get(entry.ticker.strip().upper())
                if metadata_cache.is_real_sector(sector):
                    entry.sector = sector
                    filled += 1
                else:
                    entry.sector = entry.sector or "Unknown"
                    unresolved += 1
            print(f"  Sector backfill (local-only): {filled}/{len(needs_backfill)} "
                  f"resolved from cache, {unresolved} unresolved "
                  f"— 0 .info fetches; refresh is ingest_daily's job")
            return filled

        batch = needs_backfill[:batch_limit]
        print(f"  Backfilling sectors for {len(batch)} watchlist entries (of {len(needs_backfill)} missing)...")

        # Cache-first, and PERSIST any fresh fetch to the global sector map so a
        # ticker is only ever looked up once — across scans and across
        # portfolios. The old code re-fetched every scan and never cached, so
        # cold-yfinance timeouts left names stuck on "Unknown" indefinitely.
        try:
            from sector_mapper import load_sector_mapping, save_sector_mapping
            global_map = load_sector_mapping()
        except Exception:
            global_map, save_sector_mapping = {}, None

        filled = 0
        newly_cached = False

        # Resolve from the global cache first (no network).
        to_fetch = []
        for entry in batch:
            cached = global_map.get(entry.ticker)
            if cached and cached != "Unknown":
                entry.sector = cached
                filled += 1
            else:
                to_fetch.append(entry)

        # Fetch the uncached ones in parallel — bounds wall time to ~one timeout
        # (~8s) instead of len(batch) x 8s serial (up to 160s on the critical path).
        # Each worker self-bounds via the daemon-join timeout, so the pool drains
        # promptly even when yfinance is slow.
        if to_fetch:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(8, len(to_fetch))) as ex:
                fetched = list(ex.map(
                    lambda e: (e, self._fetch_sector_with_timeout(e.ticker, timeout=8.0)),
                    to_fetch,
                ))
            for entry, sector in fetched:
                if sector and sector != "Unknown":
                    entry.sector = sector
                    global_map[entry.ticker] = sector
                    newly_cached = True
                    filled += 1
                elif not entry.sector:
                    # Mark as Unknown so we don't churn on it within this run.
                    entry.sector = "Unknown"

        if newly_cached and save_sector_mapping is not None:
            try:
                save_sector_mapping(global_map)
            except Exception as e:
                print(f"  sector cache save failed (non-fatal): {e}")

        print(f"  Sector backfill: {filled}/{len(batch)} resolved")
        return filled

    def _resolve_scan_metadata(self, sector_map: Dict[str, str],
                               market_cap_map: Dict[str, float],
                               candidate_tickers, core_tickers):
        """Upgrade this run's sector/market-cap maps from the local caches.

        Mutates `sector_map`/`market_cap_map` in place and returns the shared
        `Resolution` (flag ON) or None (flag OFF), so the entry-hydration pass
        in Step 7 can reuse one read of the ~33 MB pickle for the whole rebuild.

        Flag OFF is the pre-Stage-2 seed, moved here verbatim and otherwise
        untouched: same source (the sector map only), same `not in sector_map`
        guard, same candidate-only iteration, same non-fatal handler.
        """
        if not metadata_cache.hydrate_all_enabled(self.config):
            # Seed sectors from the global sector cache for candidates the live
            # discovery scan didn't cover (e.g. when candidates come from
            # ScoreStore, discovered_stocks is empty). Without this, those
            # entries default to "Unknown" on creation and only the slower
            # backfill can fix them.
            try:
                from sector_mapper import load_sector_mapping
                _global_sectors = load_sector_mapping()
                for ticker in candidate_tickers:
                    if ticker not in sector_map and _global_sectors.get(ticker):
                        sector_map[ticker] = _global_sectors[ticker]
            except Exception as e:
                print(f"  sector cache seed failed (non-fatal): {e}")
            return None

        # Flag ON. The legacy guard above is `ticker not in sector_map`, which
        # treats a ticker the scan already filed as the literal string
        # "Unknown" as an occupied slot — so a discovered candidate carrying
        # Unknown could never be upgraded from a cache that knew its sector.
        # Rank-based merging has no such blind spot: "Unknown" is ABSENT, not
        # "present".
        #
        # The union is discovered ∪ ScoreStore candidates ∪ CORE, which is
        # exactly the ticker set Step 6 can build entries from — so one
        # resolution covers both this pass and Step 7's.
        universe = list(dict.fromkeys(
            [*sector_map, *candidate_tickers, *core_tickers]))
        if not universe:
            return metadata_cache.Resolution()

        resolution = metadata_cache.resolve(universe)
        upgraded_sectors = 0
        upgraded_caps = 0
        for ticker in universe:
            key = ticker.strip().upper()

            merged = metadata_cache.merge_field(
                sector_map.get(ticker),
                resolution.resolved.get(key),
                metadata_cache.sector_source_rank(resolution, key))
            if merged != sector_map.get(ticker) and metadata_cache.is_real_sector_field(merged):
                sector_map[ticker] = merged
                upgraded_sectors += 1

            cap = self._fresh_cap_m(resolution, key)
            if cap is not None:
                merged_cap = metadata_cache.merge_field(
                    market_cap_map.get(ticker), cap, metadata_cache.SOURCE_FRESH,
                    is_real=metadata_cache.is_real_cap)
                if merged_cap != market_cap_map.get(ticker):
                    market_cap_map[ticker] = merged_cap
                    upgraded_caps += 1

        print(f"  Metadata resolve (local-only): {len(resolution.resolved)}/"
              f"{len(universe)} sectors known "
              f"({len(resolution.provisional)} provisional), "
              f"{upgraded_sectors} sector / {upgraded_caps} market-cap upgrades "
              f"— 0 .info fetches, 0 cache writes")
        return resolution

    @staticmethod
    def _fresh_cap_m(resolution, key: str) -> Optional[float]:
        """Market cap in millions from FRESH fundamentals only, else None.

        `resolution.fundamentals` is fresh-by-construction — `resolve()` only
        populates it for a record inside its TTL — so reading the cap from here
        and nowhere else is what keeps a stale fundamental off the watchlist.
        In particular this must never read `info_view()`, which hands back a
        sector-only dict for a provisional ticker.
        """
        info = resolution.fundamentals.get(key)
        if not isinstance(info, dict):
            return None
        raw = info.get("marketCap")
        if not metadata_cache.is_real_cap(raw):
            return None
        return round(float(raw) / 1e6, 1)

    def _hydrate_entry_metadata(self, entries: List[WatchlistEntry],
                                sector_map: Dict[str, str],
                                resolution=None) -> tuple:
        """Stage 1+2 (flag ON): refresh sector AND market_cap_m on EVERY entry.

        Returns `(sectors_changed, caps_changed)`.

        Not a "backfill" — an existing entry whose sector is real still gets
        offered a fresh-record sector, because reclassifications happen. What
        it never gets offered is a downgrade: `merge_field` refuses Unknown,
        blank, None, malformed, a stale record's sector and an untimestamped
        sector-map value against anything real already stored.

        No `batch_limit`. That cap bounded wall-clock spent on NETWORK fetches;
        every lookup here is a dict hit against a map already in memory.
        """
        if resolution is None:
            resolution = metadata_cache.resolve([e.ticker for e in entries])
        sector_map = sector_map or {}

        sectors_changed = 0
        caps_changed = 0
        for entry in entries:
            key = entry.ticker.strip().upper()

            incoming = resolution.resolved.get(key)
            rank = metadata_cache.sector_source_rank(resolution, key)
            scan_sector = sector_map.get(entry.ticker, sector_map.get(key))
            if (metadata_cache.is_real_sector_field(scan_sector)
                    and rank == metadata_cache.SOURCE_ABSENT):
                # This run's scan knows a sector the resolution doesn't. It is
                # still a local fact with no timestamp behind it, so it ranks
                # PROVISIONAL: good enough to fill an Unknown, never good
                # enough to displace a real stored sector.
                incoming = scan_sector
                rank = metadata_cache.SOURCE_PROVISIONAL

            merged = metadata_cache.merge_field(entry.sector, incoming, rank)
            if merged != entry.sector and metadata_cache.is_real_sector_field(merged):
                entry.sector = merged
                sectors_changed += 1
            elif not metadata_cache.is_real_sector_field(entry.sector):
                # Normalise "" to "Unknown" so downstream code can test one
                # value, not two. Not counted — nothing was resolved.
                entry.sector = "Unknown"

            cap = self._fresh_cap_m(resolution, key)
            if cap is None:
                continue  # stale or absent fundamentals — never written
            merged_cap = metadata_cache.merge_field(
                entry.market_cap_m, cap, metadata_cache.SOURCE_FRESH,
                is_real=metadata_cache.is_real_cap)
            if merged_cap != entry.market_cap_m:
                entry.market_cap_m = merged_cap
                caps_changed += 1

        print(f"  Metadata hydrate (local-only): {sectors_changed} sector / "
              f"{caps_changed} market-cap refresh(es) across {len(entries)} "
              f"entries — 0 .info fetches; refresh is ingest_daily's job")
        return sectors_changed, caps_changed

    # ── Stage 3: metadata coverage ────────────────────────────────────────

    def _prospective_board(self, candidates, core_tickers) -> List[str]:
        """The non-CORE tickers this run WOULD persist, computed before any write.

        Mirrors Step 6's slot arithmetic exactly (`max_tickers` minus the CORE
        entries, taken in candidate rank order), because the point is to
        measure the population whose metadata determines what gets written —
        not the whole ranked pool, which on max is ~2x the board and whose tail
        is never persisted either way.

        CORE is excluded: it is written regardless of its metadata, so counting
        it would let a desk with unclassifiable CORE names sit degraded — and
        therefore frozen — permanently.
        """
        core = set(core_tickers or ())
        slots = self.max_tickers - len(core)
        if slots <= 0:
            return []
        return [t for t in candidates if t not in core][:slots]

    # ── Stage 4: coverage capture ─────────────────────────────────────────

    def _capture_coverage(self, candidates, core_tickers, resolution,
                          sector_map: Dict[str, str], discovered_stocks,
                          run_discovery: bool, full_universe: bool,
                          stats: Dict) -> Optional[dict]:
        """Append one coverage record. Read-only against every production file.

        Sits at the shared pre-rebuild seam — after the fossil-guard decision
        and the sector-map build, immediately before the Stage-3 coverage gate —
        on BOTH flag paths, because telemetry about whether Stage 3 is worth
        enabling must not require Stage 3 to collect. It touches no gate, no
        ordering, no exclusion set and no balancer; the only file it can write is
        `coverage_capture.jsonl`.

        What has ALREADY happened by this point differs between the two paths,
        and the difference matters when reading a record:

          * flag OFF (every live desk) — `remove_poor_performers` ran at Step 1,
            in its preserved historical position. It has already rewritten the
            board, emitted its removal events and minted the day's backup. So
            capture is NOT "before the first watchlist mutation" here; it is
            before the *rebuild*, which is the seam the coverage gate rules on.
          * Stage 3 ON — Step 1 is deferred below the gate, so removal has not
            run and the write barrier is still up.

        Either way the measured board is the one the gate would rule on, because
        both take it from the same `_prospective_board` call on the same
        candidate pool. The pool itself is identical too: the Stage-3
        same-cycle exclusion is applied after the gate, not before it.

        Restricted to `run_discovery=True` runs. Without a live scan there is no
        scan sector map, so `actual_shape` would describe a population the
        rebuild never actually measures and would sit in the same series as runs
        that did — a homogeneous series is worth more than a longer one. Any
        trigger qualifies: cron, the API, or `mcr`.

        Never raises. `capture()` already swallows its own failures; this second
        layer covers the board construction above it, so a bug anywhere in the
        capture path costs the desk nothing but a printed line.
        """
        try:
            import coverage_capture
            if not (run_discovery and self.portfolio_id
                    and coverage_capture.capture_enabled(self.config)):
                return None

            # The SAME call the Stage-3 gate makes, with the same arguments, at
            # the same point in the cycle. Both reports then measure one
            # membership, and that membership is the one the gate would rule on.
            board = self._prospective_board(candidates, core_tickers)

            record = coverage_capture.capture(
                self.portfolio_id, board, resolution, sector_map,
                config=self.config,
                candidate_pool_size=len(candidates or ()),
                core_count=len(core_tickers or ()),
                max_tickers=self.max_tickers,
                discovered_count=len(discovered_stocks or ()),
                degraded_scan=bool(stats.get("degraded_scan", False)),
                discovery_error=bool(stats.get("discovery_error")),
                full_universe=bool(full_universe),
                stage3_active=stage3_enabled(self.config),
            )
            if record is not None:
                stats["coverage_captured"] = True
            return record
        except Exception as e:
            print(f"  [coverage_capture] skipped (non-fatal): {e}")
            return None

    #: Keys a reconciliation dict must carry to be ruled on at all. A payload
    #: missing any of them is MALFORMED, not "close enough" — a guard that
    #: guessed at absent fields would be deciding whether to overwrite a live
    #: board from data it could not read.
    _RECON_REQUIRED_KEYS = ("survivors", "scored", "degraded", "rejected", "balanced")

    @staticmethod
    def _resolve_deterministic_gate(config) -> "tuple[bool, Optional[str]]":
        """Read the Stage-3 resolution flag ONCE, as `(enabled, flag_error)`.

        A raise means **ARMED**, with the error text preserved so the guard can
        report it as the blocking reason rather than re-deriving it.

        This exists because reading the flag in two places was a hole: the
        cycle armed the write barrier on an exception (correctly), and the
        guard then re-read the same flag, hit the same exception, and failed
        OPEN — so the barrier was up but the rebuild proceeded anyway. One read
        per cycle, one answer, threaded through explicitly.
        """
        try:
            import scan_resolution
            return bool(scan_resolution.deterministic_enabled(config)), None
        except Exception as e:
            return True, f"deterministic flag read failed: {e}"

    def _resolution_write_guard(self, stats: Dict, run_discovery: bool,
                                reconciliation: Optional[Dict] = None,
                                deterministic: Optional[bool] = None,
                                flag_error: Optional[str] = None,
                                prospective_board: Optional[List[str]] = None,
                                core_tickers: Optional[Set[str]] = None,
                                usable_fundamentals: Optional[Set[str]] = None,
                                board_before: Optional[int] = None,
                                force_rebuild: bool = False) -> Dict:
        """Stage 3 fail-closed guard: may this run replace the board at all?

        Deterministic resolution makes a promise the legacy path could not —
        that every survivor's fundamentals are either real or explicitly
        accounted for. When that promise cannot be kept, the honest outcome is
        a visibly degraded scan, NOT a rebuild from a materially incomplete
        candidate pool. Printing a warning and continuing is what let a
        partially-failed stage write a fresh-looking board in the first place.

        Two blocking conditions, both fail-closed:

          * the reconciliation does not balance — the scan cannot account for
            its own survivors, so nothing downstream of it can be trusted;
          * an unresolved ticker leaked into the prospective board — it cannot
            be ranked honestly, so persisting it would violate deterministic
            resolution;
          * after excluding unresolved names, the prospective board is too thin
            to satisfy the desk-aware floor or would contract the existing board
            by more than Scan Contract G3 allows.

        Unresolved names outside the prospective board are not a reason to
        freeze it. They are excluded from candidacy and surfaced as warnings.
        This keeps a broad discovery tail's cache debt visible without letting
        it veto a deep, fully evidenced final board.

        FAIL-CLOSED means fail-closed. Once a desk has opted into deterministic
        resolution and discovery was requested, EVERY way of not getting a
        readable verdict blocks the rebuild:

          * `reconciliation is None` — the scan produced no accounting, so
            there is nothing establishing the board is complete;
          * the payload is not a dict, or is missing a required key, or carries
            a non-integer count — it cannot be ruled on;
          * this method raises — a guard that cannot decide must not be
            interpreted as consent.

        Fail-OPEN survives in exactly one place: when the flag is genuinely,
        readably off. A desk that never opted in must not be freezable by a bug
        in code it does not use.

        `deterministic` / `flag_error` carry the gate state computed ONCE by
        `_run_update_cycle`. The guard does not re-read the flag for that
        cycle — re-reading is what allowed the barrier to be armed on a flag
        exception while the guard, hitting the same exception, consented. When
        no state is supplied (direct unit calls) it derives one via
        `_resolve_deterministic_gate`, where a raise yields ARMED, never OFF.
        """
        verdict = {"degraded": False, "reasons": []}
        if deterministic is None:
            deterministic, flag_error = self._resolve_deterministic_gate(self.config)

        if not (run_discovery and bool(self.portfolio_id) and deterministic):
            return verdict

        if flag_error:
            # Armed but unreadable. We cannot show the desk did not opt in, so
            # the only safe reading is to refuse the rebuild.
            print(f"  [scan_resolution] {flag_error} — FAIL-CLOSED")
            return {"degraded": True, "reasons": [flag_error]}

        try:
            if reconciliation is None:
                verdict["reasons"].append(
                    "deterministic resolution produced no reconciliation "
                    "(scan did not complete its population accounting)")
                verdict["degraded"] = True
                return verdict

            if not isinstance(reconciliation, dict):
                verdict["reasons"].append(
                    f"reconciliation malformed: expected dict, got "
                    f"{type(reconciliation).__name__}")
                verdict["degraded"] = True
                return verdict

            missing = [k for k in self._RECON_REQUIRED_KEYS
                       if k not in reconciliation]
            if missing:
                verdict["reasons"].append(
                    f"reconciliation malformed: missing {', '.join(sorted(missing))}")
                verdict["degraded"] = True
                return verdict

            try:
                degraded_n = int(reconciliation.get("degraded"))
                survivors_n = int(reconciliation.get("survivors"))
            except (TypeError, ValueError):
                verdict["reasons"].append(
                    "reconciliation malformed: non-integer survivor/degraded counts")
                verdict["degraded"] = True
                return verdict

            stats["resolution_reconciliation"] = reconciliation
            stats["degraded_survivors"] = degraded_n
            stats["degraded_tickers"] = list(reconciliation.get("degraded_tickers") or [])
            stats["degraded_reasons"] = dict(reconciliation.get("degraded_reasons") or {})

            if not reconciliation.get("balanced", False):
                verdict["reasons"].append(
                    f"resolution unbalanced: survivors={survivors_n} "
                    f"scored={reconciliation.get('scored')} degraded={degraded_n} "
                    f"rejected={reconciliation.get('rejected')}")
            if prospective_board is None:
                verdict["reasons"].append(
                    "deterministic resolution produced no prospective board "
                    "for the pre-write capacity check")
                verdict["degraded"] = True
                return verdict
            if usable_fundamentals is None:
                verdict["reasons"].append(
                    "deterministic resolution produced no usable-fundamentals "
                    "map for the prospective board")
                verdict["degraded"] = True
                return verdict

            planned = [str(t).strip().upper() for t in prospective_board if str(t).strip()]
            core = {str(t).strip().upper() for t in (core_tickers or set()) if str(t).strip()}
            usable = {
                str(t).strip().upper() for t in usable_fundamentals if str(t).strip()
            }
            # CORE is deliberately outside this check: `_prospective_board`
            # excludes it because CORE is preserved by contract regardless of
            # rank or metadata.  Only newly selected non-CORE names must prove
            # they came from this run's scored, fundamentals-eligible set.
            leaked = sorted(set(planned) - usable)
            if leaked:
                verdict["reasons"].append(
                    f"{len(leaked)} ticker(s) without usable fundamentals reached "
                    f"the prospective board: "
                    f"{', '.join(leaked[:12])}")

            planned_total = len(planned) + len(core)
            stats["resolution_eligible_candidates"] = len(planned)
            stats["resolution_planned_board"] = planned_total

            import scan_health
            minimum = min(self.max_tickers,
                          scan_health.minimum_healthy_board(self.config))
            required = minimum
            if (isinstance(board_before, int) and board_before > 0
                    and not force_rebuild):
                raw_delta = (self.config.get("scan_contract") or {}).get(
                    "board_delta_max", scan_health.DEFAULTS["board_delta_max"])
                try:
                    delta = float(raw_delta)
                    if not 0 <= delta < 1:
                        raise ValueError
                except (TypeError, ValueError):
                    delta = float(scan_health.DEFAULTS["board_delta_max"])
                required = max(required, math.ceil(board_before * (1 - delta)))
                required = min(required, self.max_tickers)
            stats["resolution_required_board"] = required

            if planned_total < required:
                verdict["reasons"].append(
                    f"eligible candidate pool would build only {planned_total} names; "
                    f"minimum safe capacity is {required}")

            if degraded_n:
                sample = ", ".join(stats["degraded_tickers"][:12])
                warning = (
                    f"{degraded_n} survivor(s) excluded for missing usable "
                    f"fundamentals; proposed board remains {planned_total}/{self.max_tickers}"
                    + (f": {sample}" if sample else "")
                )
                stats["resolution_warnings"] = [warning]
            verdict["degraded"] = bool(verdict["reasons"])
            return verdict
        except Exception as e:
            # The flag IS on and something here broke. Blocking is the only
            # safe reading: we cannot show the board is complete.
            print(f"  [scan_resolution] write guard error (FAIL-CLOSED): {e}")
            return {"degraded": True,
                    "reasons": [f"resolution write guard raised: {e}"]}

    def _metadata_coverage_gate(self, stats: Dict, candidates, core_tickers,
                                resolution, sector_map: Dict[str, str]) -> Dict:
        """Measure coverage, record telemetry on `stats`, and rule.

        Never raises, but its failure mode depends on what was asked for:

          * enforcement NOT requested — fail OPEN. A telemetry-only desk must
            not have its board frozen by a bug in the telemetry.
          * enforcement requested — fail CLOSED. An operator who set
            `sector_coverage_enforce` asked for this to be policed; if the
            check itself cannot run, "we could not tell" is not permission to
            rebuild. The board is preserved and the reason says the check
            failed, distinguishable from a genuine coverage shortfall.

        Either way the outcome is on `stats`, never silent.
        """
        import metadata_coverage
        requested = False
        try:
            import scan_health

            requested = metadata_coverage.enforcement_requested(self.config)

            board = self._prospective_board(candidates, core_tickers)
            report = metadata_coverage.measure(board, resolution, sector_map)

            # The COMPLETE eligible history, deliberately unwindowed. `evaluate`
            # is the single owner of both floor filtering and window selection,
            # and it must filter before it windows. Truncating here would cut
            # away older eligible observations whenever a full window of recent
            # sub-floor readings sat in front of them — leaving the relative
            # gate unarmed precisely when the desk had been running badly.
            history = []
            if self.portfolio_id:
                history = scan_health.trailing_metadata_coverage(
                    self.portfolio_id, n=None)

            verdict = metadata_coverage.evaluate(report, self.config, history)
            stats["metadata_coverage"] = {**report.to_dict(), **verdict}

            if verdict.get("config_error"):
                print(f"  Metadata coverage: CONFIGURATION ERROR — "
                      f"{'; '.join(verdict['reasons'])}")
                return verdict

            print(f"  Metadata coverage: {report.classified}/{report.denominator} "
                  f"classified ("
                  f"{report.fresh_record} fresh / {report.stale_record} stale / "
                  f"{report.sector_map_only} map / {report.scan_only} scan / "
                  f"{report.unclassified} unknown)"
                  + ("" if verdict["enforced"]
                     else " — telemetry only, enforcement not requested"))
            return verdict
        except Exception as e:
            try:
                requested = requested or metadata_coverage.enforcement_requested(self.config)
            except Exception:
                requested = False
            if requested:
                reason = (f"metadata coverage check failed while "
                          f"metadata.{metadata_coverage.ENFORCE_KEY} is on: {e}")
                print(f"  [watchlist] {reason} — failing closed")
                stats["metadata_coverage"] = {
                    "error": str(e), "enforcement_requested": True,
                    "enforced": True, "degraded": True, "config_error": True,
                    "reasons": [reason]}
                return {"degraded": True, "enforced": True, "config_error": True,
                        "reasons": [reason]}
            print(f"  [watchlist] metadata coverage check failed (non-fatal): {e}")
            stats["metadata_coverage"] = {"error": str(e),
                                          "enforcement_requested": False,
                                          "enforced": False, "degraded": False}
            return {"degraded": False, "enforced": False, "reasons": []}

    def _finish_preserved_run(self, stats: Dict, verdict: Dict,
                              run_discovery: bool, full_universe: bool) -> None:
        """Close out a run the coverage gate blocked.

        Health and history ARE written — a preserved run must be visible, not
        silent, and the honest bad number belongs in history. `trailing_
        metadata_coverage` skips degraded rows, so recording it cannot soften
        the baseline for the next run; both properties at once, not either.

        The board, its backup and the event log are not touched. The barrier is
        still up while this runs, so a future addition here that tried to write
        one of them raises instead of quietly voiding the promise.
        """
        stats["preserved"] = True
        stats["degraded_metadata"] = True
        stats["metadata_degraded_reasons"] = list(verdict.get("reasons") or [])
        stats["total_active"] = len(self.get_active_tickers())

        for reason in stats["metadata_degraded_reasons"]:
            print(f"[watchlist] REBUILD BLOCKED — {reason}; board preserved")

        if not (run_discovery and self.portfolio_id):
            return
        try:
            import scan_health
            coverage = stats.get("metadata_coverage") or {}
            scan_health.finish(
                self.portfolio_id,
                config=self.config,
                extra_reasons=stats["metadata_degraded_reasons"],
                board_after=stats["total_active"],
                full_universe=bool(full_universe),
                metadata_classified_pct=coverage.get("classified_pct"),
                metadata_coverage=coverage,
                warnings=list(stats.get("resolution_warnings") or []),
                degraded_survivors=stats.get("degraded_survivors"),
                eligible_candidates=stats.get("resolution_eligible_candidates"),
                planned_board=stats.get("resolution_planned_board"),
                mandate=stats.get("mandate"),
            )
        except Exception as he:
            print(f"[watchlist] preserved-run health write failed (non-fatal): {he}")

    def _apply_mandate_gate(self, stats: Dict, mode: str, ranked, scanned, candidates: Dict[str, Dict],
                            core_tickers, board_before, judge_now: bool):
        """Step 4.5. Returns (blocked, core_tickers, candidates).

        Records the gate's block in `stats["mandate"]`. In enforce a passing
        gate narrows the candidate pool to eligible names (filter BEFORE the
        2N cut) and swaps in the pins that survive Greg's excludes; a failing
        one sets `degraded_mandate` and the caller preserves the board.
        """
        import mandate_gate
        if ranked is None:
            if mode != "enforce":
                return False, core_tickers, candidates
            kept = "no board built yet" if not board_before else "board kept"
            stats["mandate"] = {"mode": mode, "status": "blocked", "pool": 0,
                                "reason": f"mandate gate: scores unavailable; {kept}"}
            stats["degraded_mandate"] = True
            return True, core_tickers, candidates
        extra = [t for t in candidates if t not in {r[0] for r in ranked}]
        decision = mandate_gate.scan_step(
            self.portfolio_id, self.config, ranked=ranked, scanned=scanned, extra=extra,
            core=set(core_tickers), board_before=board_before, judge_now=judge_now)
        if decision is None:
            return False, core_tickers, candidates
        stats["mandate"] = decision.block
        if mode != "shadow" and not decision.passed:
            stats["degraded_mandate"] = True
            return True, core_tickers, candidates
        from score_store import ScoreStore
        fossils = {r[0] for r in ranked if scanned is not None and r[0] not in scanned}
        if mode == "shadow":
            # Record the would-be board; candidates and core stay exactly as
            # they are, so the real board is built as today.
            try:
                top = decision.fit_first(ScoreStore(self.portfolio_id).get_top_by_blended(
                    n=None, delta_weight=0.3, allowed=decision.eligible - fossils))[:self.max_tickers]
                would_be = sorted(decision.core) + [t for t, _c, _d in top if t not in decision.core]
                mandate_gate.write_shadow(self.portfolio_id, decision,
                                          would_be[:max(self.max_tickers, len(decision.core))],
                                          self.get_active_tickers())
            except Exception as exc:
                print(f"[watchlist] mandate shadow record failed (non-fatal): {exc}")
            return False, core_tickers, candidates
        # Clear fits rank ahead of borderline names, and before the 2N cut.
        top = decision.fit_first(ScoreStore(self.portfolio_id).get_top_by_blended(
            n=None, delta_weight=0.3, allowed=decision.eligible - fossils))[:self.max_tickers * 2]
        narrowed: Dict[str, Dict] = {
            t: {"composite": c, "delta": d, "source": "SCORE_ALL"} for t, c, d in top}
        for t, meta in candidates.items():
            if t in decision.eligible and t not in narrowed and t not in fossils:
                narrowed[t] = meta
        # Live-discovered extras were appended last; a fit among them still goes first.
        narrowed = dict(decision.fit_first(list(narrowed.items())))
        self._mandate_fit = decision.fit
        stats["mandate_force_rebuild"] = decision.first_enforced
        return False, set(decision.core), narrowed

    def _is_borderline(self, ticker: str) -> bool:
        """True when this cycle's enforcing gate let `ticker` in as borderline only."""
        return self._mandate_fit is not None and ticker not in self._mandate_fit

    def _merge_discovered_candidates(self, pool: Dict[str, Dict],
                                     discovered_stocks) -> int:
        """Merge this run's discovery output into the rebuild candidate pool.

        Score-all writes every score to ScoreStore, so its blended rows remain
        the preferred ranking source and discovery is only a first-run
        fallback.  Specialized scan mode does not write ScoreStore; its live
        discoveries are therefore the authoritative candidate set and must
        replace any intersecting stale score rows.  The old empty-pool-only
        fallback silently discarded almost every MAX2 result whenever an old
        ScoreStore happened to exist.
        """
        discovery = self.config.get("discovery") or {}
        scan_led = not discovery.get("score_all_enabled", True)
        merged = 0
        for stock in discovered_stocks:
            if scan_led or stock.ticker not in pool:
                pool[stock.ticker] = {
                    "composite": stock.discovery_score,
                    "delta": 0.0,
                    "source": stock.source,
                }
                merged += 1
        return merged

    def update_watchlist(self, run_discovery: bool = True, full_universe: bool = False,
                         mandate_judge: bool = True) -> Dict:
        """Run one update cycle, guaranteeing the write barrier is released.

        The barrier must never outlive the call that opened it — the API holds
        a long-lived manager, and a leaked freeze would turn every later save
        into a hard error. `finally` covers the degraded early return and any
        exception path alike.

        `mandate_judge=False` lets the mandate gate rule on cached verdicts
        without judging new names (birth, where a full pass runs separately).
        """
        try:
            if mandate_judge:
                return self._run_update_cycle(run_discovery, full_universe)
            return self._run_update_cycle(run_discovery, full_universe, mandate_judge=False)
        finally:
            self._writes_frozen = False

    def _run_update_cycle(self, run_discovery: bool = True,
                          full_universe: bool = False, mandate_judge: bool = True) -> Dict:
        """
        Full watchlist update cycle — score-first daily rebuild.

        1. Remove poor performers (consistent losers from transaction history)
        2. Run discovery scans (score-all universe)
        3. Read ScoreStore for score deltas
        4. Build sector/market-cap/volume maps from discovered stocks
        5. Rebuild watchlist: CORE tickers always + top-N by blended rank (score + 0.3*delta)
        6. Backfill missing sectors
        7. Balance sectors / enforce size limits
        8. Enrich with social sentiment

        Stage 3 (flag ON) inserts a metadata-coverage decision between steps 4
        and 5, and moves step 1 to AFTER it. Everything before that decision is
        read-only, enforced by the `_writes_frozen` barrier. The reorder matters
        because `remove_poor_performers` is destructive in three ways at once — it
        rewrites `watchlist.jsonl`, appends removal events, and mints the day's
        backup as a side effect of the first save — so a gate placed after it
        cannot promise byte-identical preservation.

        Args:
            run_discovery: Whether to run discovery scans

        Returns:
            Dict with update statistics
        """
        stats = {
            "discovered": 0,
            "evaluated": 0,
            "added": 0,
            "sectors_backfilled": 0,
            "marked_stale": 0,
            "removed": 0,
            "poor_performers_removed": 0,
            "sector_balanced": {},
            "total_active": 0,
        }

        # Stage 3 master gate — its OWN flag, not `metadata.hydrate_all`.
        # A desk that has not opted in runs the pre-Stage-3 path byte for byte,
        # including a desk that HAS enabled local metadata hydration.
        stage3 = stage3_enabled(self.config)

        # Is ANY write-blocking gate armed this run? Both the metadata coverage
        # gate and the deterministic-resolution write guard can refuse the
        # rebuild, and either one refusing is only meaningful if no destructive
        # step has run first. So the write barrier is keyed on the union, not
        # on `stage3` alone.
        # ONE read for the whole cycle. A raise yields (True, error): armed,
        # with the reason carried forward so the guard blocks on it rather
        # than re-deriving — and rediscovering — the same failure.
        _determ, _determ_error = self._resolve_deterministic_gate(self.config)
        if _determ_error:
            print(f"[watchlist] {_determ_error} — arming guard")
        # The mandate gate is a third write gate: while it can still refuse the
        # rebuild, nothing destructive may have run. `off` (the default and the
        # absent-key behaviour) changes nothing below.
        from mandate_gate import gate_config as _mandate_gate_config
        _mandate_mode = _mandate_gate_config(self.config)["mode"]
        _gated = stage3 or _determ or _mandate_mode == "enforce"
        self._mandate_fit = None

        # Scan Contract (Phase 1): open a start-of-scan health record so a
        # hung or killed scan is a visible status:running with a deadline,
        # instead of silence that /scan/status reads back as "idle". The
        # discovery pass fills in the real universe + bars coverage; finish()
        # (Step 9) rules on the gates.
        _board_before = None
        if run_discovery and self.portfolio_id:
            try:
                import scan_health
                _board_before = len(self.get_active_tickers())
                scan_health.begin(self.portfolio_id, universe_intended=0,
                                  board_before=_board_before, config=self.config)
            except Exception as _e:
                print(f"[watchlist] scan-health begin failed (non-fatal): {_e}")

        # Step 1: Remove consistent losers (reads transaction history, unchanged).
        #
        # DESTRUCTIVE, in three ways at once: it rewrites `watchlist.jsonl`,
        # appends removal events, and mints the day's backup as a side effect
        # of that first save. So it must run AFTER every enabled guard, or a
        # guard that later blocks the rebuild can only ever preserve a board
        # this step has already modified.
        #
        # Deferred whenever EITHER gate is armed — the metadata coverage gate
        # or the deterministic-resolution write guard. Gating on `stage3`
        # alone was the bug: a desk with `deterministic_resolution` on and
        # `stage3_enabled` off removed poor performers here, before its guard
        # ever ran, which made "fail-closed" untrue for exactly the
        # configuration Stage 3 is canaried in.
        if _gated:
            self._writes_frozen = True
        else:
            stats["poor_performers_removed"] = self.remove_poor_performers()

        # Step 2: Run discovery (score-all universe → also writes ScoreStore)
        discovered_stocks = []
        # THIS run's population accounting, or None. Never read from a cache:
        # a stale verdict from an earlier scan must never be able to satisfy
        # this run's guard, and a run that produced none must block rather than
        # inherit someone else's numbers.
        run_reconciliation = None
        if run_discovery:
            try:
                import inspect as _inspect
                from stock_discovery import discover_stocks
                # Ask for the reconciliation only if this callable understands
                # the keyword. `discover_stocks` is a documented seam that
                # tests and tooling stub; a wrapper predating the keyword must
                # keep working rather than raise TypeError from inside the
                # scan. A stub that cannot supply one yields None — which the
                # guard treats as BLOCKING whenever the flag is on, so the
                # tolerant call never becomes a way to skip the check.
                _kwargs = {"portfolio_id": self.portfolio_id,
                           "full_universe": full_universe}
                try:
                    if "return_reconciliation" in _inspect.signature(
                            discover_stocks).parameters:
                        _kwargs["return_reconciliation"] = True
                except (TypeError, ValueError):
                    pass  # unintrospectable stub — call it the legacy way
                _result = discover_stocks(**_kwargs)
                if isinstance(_result, tuple) and len(_result) == 2:
                    discovered_stocks, run_reconciliation = _result
                else:
                    discovered_stocks, run_reconciliation = _result, None
                stats["discovered"] = len(discovered_stocks)
            except Exception as e:
                # Don't swallow this silently — a throttled/crashed discovery used
                # to report as a clean "0 discovered" success, hiding the failure.
                logger.error("Discovery failed for %s: %s\n%s",
                             self.portfolio_id, e, traceback.format_exc())
                print(f"Discovery error: {e}")
                stats["discovery_error"] = str(e)

        # Step 3: Load CORE tickers — always preserved regardless of score
        core_tickers = self._load_core_watchlist()

        # Step 4: Read ScoreStore for delta-ranked candidates
        candidate_tickers_with_meta: Dict[str, Dict] = {}
        # Mandate gate inputs; stay None with the gate off (and when the read fails).
        _mandate_ranked = None
        _mandate_scanned = None

        if self.portfolio_id:
            try:
                from score_store import ScoreStore
                store = ScoreStore(self.portfolio_id)
                store.cleanup(keep_days=30)  # prune stale score history
                # get_top_by_blended applies a recency filter (STALE_SCORE_DAYS),
                # so only freshly-scored tickers can rank — a ticker that scored
                # once then fell out of scoring no longer stays frozen at the top.
                top_by_blended = store.get_top_by_blended(
                    n=self.max_tickers * 2,  # Fetch 2x to leave room for filtering
                    delta_weight=0.3,
                )
                for ticker, composite, delta in top_by_blended:
                    candidate_tickers_with_meta[ticker] = {
                        "composite": composite,
                        "delta": delta,
                        "source": "SCORE_ALL",
                    }
                if _mandate_mode != "off":
                    # EVERY fresh row, best first: the gate must see names that
                    # sit far below the generic top-2N cut (ANT ranks 419th).
                    _mandate_ranked = store.get_top_by_blended(n=None, delta_weight=0.3)
                # Fossil guard (2026-07-10): when THIS cycle's discovery ran
                # healthy, a ticker absent from its output was excluded from
                # the universe (e.g. by the fund filter) — its ≤7-day-old
                # ScoreStore rows must not resurrect it onto the watchlist.
                # Under a failed/degraded scan we deliberately skip this and
                # keep the previous board (scan-health resilience). Observed
                # live: 14 CEFs rode this morning's pre-filter scores back
                # onto max's board after the filtered afternoon rescan.
                # Audit 0.4: the fossil guard must NOT prune the board on a
                # SILENTLY degraded scan. A scan starved by fd exhaustion returns
                # a handful of stocks WITHOUT raising (discovery_error unset), so
                # the old `discovered_stocks and not discovery_error` gate let it
                # wipe the board (max2 went 500 → 5). Judge degradation BEFORE the
                # destructive rebuild: a scan that discovered fewer stocks than
                # the healthy floor is not trustworthy enough to drop fossils.
                # Coverage signal: a healthy scan re-covers most of the recently
                # scored pool; a starved scan (fd exhaustion) discovers a handful.
                # Degraded = the scan covered < 10% of a non-trivial pool. max2's
                # 500→5 wipe was 5 discovered against a 961 pool (0.5% coverage);
                # a legitimate small scan (test pool of 2, 50% coverage) is not.
                _pool_size = len(candidate_tickers_with_meta)
                _scanned_n = len(discovered_stocks)
                _degraded_scan = _pool_size >= 50 and _scanned_n < 0.10 * _pool_size
                if _degraded_scan:
                    stats["degraded_scan"] = True
                    print(f"  Fossil guard SKIPPED: scan discovered {_scanned_n} of a "
                          f"{_pool_size}-name pool (<10% coverage) — degraded scan, "
                          f"keeping the prior board intact")
                # Scan Contract (Phase 1c): the 10% heuristic above is blind to
                # PARTIAL coverage — the failure mode MCR actually has. This
                # morning max scanned 24% of its universe, the heuristic passed,
                # and the fossil guard dropped 275 "missing" names it had simply
                # failed to fetch (495 -> 220). Extend the guard to G1: if bars
                # coverage is degraded vs this desk's own median, preserve the
                # board rather than pruning names a throttled scan never saw.
                if not _degraded_scan and self.portfolio_id:
                    try:
                        import scan_health
                        _cov_reason = scan_health.coverage_degraded(
                            self.portfolio_id, self.config)
                        if _cov_reason:
                            _degraded_scan = True
                            stats["degraded_scan"] = True
                            print(f"  Fossil guard SKIPPED (coverage gate): "
                                  f"{_cov_reason} — keeping the prior board intact")
                    except Exception as _ce:
                        print(f"  [scan-health] coverage gate skipped: {_ce}")
                if discovered_stocks and not stats.get("discovery_error") and not _degraded_scan:
                    scanned = {s.ticker for s in discovered_stocks}
                    _mandate_scanned = scanned
                    fossils = [t for t in candidate_tickers_with_meta
                               if t not in scanned]
                    for t in fossils:
                        candidate_tickers_with_meta.pop(t, None)
                    if fossils:
                        print(f"  Fossil guard: dropped {len(fossils)} ticker(s) "
                              f"no longer in the scanned universe")
            except Exception as e:
                print(f"  ScoreStore read failed (non-fatal): {e}")

        # Merge the live scan output. Score-all keeps ScoreStore's blended
        # ranking; specialized scan mode has no ScoreStore writer, so the live
        # results are authoritative even when stale score rows already exist.
        if discovered_stocks:
            merged = self._merge_discovered_candidates(
                candidate_tickers_with_meta, discovered_stocks)
            if merged and not (self.config.get("discovery") or {}).get(
                    "score_all_enabled", True):
                print(f"  Specialized discovery: merged {merged} live candidate(s)")

        # Step 4.5: mandate gate (third write gate). Read-only until it rules:
        # judging appends to the desk's own verdict files and touches no board
        # file, backup or event log. Blocked in enforce -> the board is kept.
        if _mandate_mode != "off":
            _blocked, core_tickers, candidate_tickers_with_meta = self._apply_mandate_gate(
                stats, _mandate_mode, _mandate_ranked, _mandate_scanned,
                candidate_tickers_with_meta, core_tickers, _board_before, mandate_judge)
            if _blocked:
                self._finish_preserved_run(
                    stats, {"reasons": [stats["mandate"]["reason"]]}, run_discovery, full_universe)
                return stats

        # Candidates actually evaluated for the watchlist this run (ScoreStore
        # pool + any live discovery). This is the meaningful "how many were in
        # play" number — the live `discovered` count is 0 on warm runs that
        # build entirely from cached scores, which made "0 discovered / N added"
        # look contradictory on the dashboard.
        stats["evaluated"] = len(candidate_tickers_with_meta)

        # Step 5: Build sector map from discovered stocks for sector data
        sector_map: Dict[str, str] = {}
        market_cap_map: Dict[str, float] = {}
        avg_volume_map: Dict[str, int] = {}
        for stock in discovered_stocks:
            sector_map[stock.ticker] = stock.sector or "Unknown"
            market_cap_map[stock.ticker] = stock.market_cap_m
            avg_volume_map[stock.ticker] = stock.avg_volume

        # Seed/upgrade sector + market cap from the canonical local caches
        # BEFORE any entry is built from these maps. Returns the shared
        # Resolution (flag ON) so Step 7 reuses it instead of re-reading the
        # ~33 MB pickle a second time in the same rebuild.
        resolution = self._resolve_scan_metadata(
            sector_map, market_cap_map, candidate_tickers_with_meta, core_tickers)

        # Step 5.4 (Stage 4): coverage capture. Read-only telemetry on its own
        # default-off flag, deliberately ABOVE the Stage-3 branch so it runs
        # identically whether or not this desk has the Stage-3 lifecycle — the
        # number is only useful for deciding about Stage 3 if collecting it does
        # not require Stage 3. Trigger-agnostic: any scan that ran discovery,
        # from cron, the API or `mcr`, captures the same way.
        #
        # Whether this is a pre-MUTATION seam is path-dependent. With NEITHER
        # gate armed, Step 1 above has already removed poor performers — so
        # the board is rewritten and today's backup minted before capture
        # runs. With either gate armed, Step 1 is deferred below both guards
        # and nothing has been written yet. Capture changes neither ordering;
        # see `_capture_coverage`.
        self._capture_coverage(candidate_tickers_with_meta, core_tickers,
                               resolution, sector_map, discovered_stocks,
                               run_discovery, full_universe, stats)

        # Step 5.5 (Stage 3): metadata-coverage telemetry and gate. This is the
        # LAST read-only step; every destructive one is below it. A degraded
        # verdict returns here with the board, its backup and the event log
        # untouched — see the `_writes_frozen` barrier.
        if stage3:
            verdict = self._metadata_coverage_gate(
                stats, candidate_tickers_with_meta, core_tickers,
                resolution, sector_map)
            if verdict.get("degraded"):
                self._finish_preserved_run(stats, verdict, run_discovery,
                                           full_universe)
                return stats

        # Step 5.6 (Stage 3 resolution): fail-closed write guard, ruling on
        # THIS run's reconciliation — passed in explicitly, never fetched from
        # a cache that a previous scan could have populated.
        #
        # Both gates are now evaluated while the barrier is STILL UP, so a
        # block from either one preserves a board that no step in this cycle
        # has touched. There is no longer a post-removal caveat: with either
        # flag armed, `remove_poor_performers` has not run yet.
        _force_rebuild = bool(
            full_universe
            or
            _board_before is not None
            and _board_before > self.max_tickers
            # The first enforced scan changes the board's make-up by design.
            or bool(stats.get("mandate_force_rebuild")))
        _prospective_board = None
        _usable_fundamentals = None
        if _determ:
            _prospective_board = self._prospective_board(
                candidate_tickers_with_meta, core_tickers)
            try:
                import resolution_audit
                # The scan reconciliation is the authoritative identity map:
                # these are the exact names that passed deterministic
                # fundamentals resolution and were scored this cycle.  Union
                # local metadata resolution when Stage 2 is active so direct
                # cached candidates retain the same proof.
                _usable_fundamentals = {
                    str(t).strip().upper()
                    for t in (run_reconciliation or {}).get(
                        "scored_tickers", [])
                    if str(t).strip()
                }
                _usable_fundamentals.update({
                    str(t).strip().upper()
                    for t, info in (getattr(resolution, "fundamentals", {}) or {}).items()
                    if resolution_audit.has_usable_fundamentals(info)
                })
            except Exception as _fundamentals_error:
                print(f"[watchlist] usable-fundamentals preview failed: "
                      f"{_fundamentals_error}")
        _guard = self._resolution_write_guard(
            stats, run_discovery,
            reconciliation=run_reconciliation,
            deterministic=_determ,
            flag_error=_determ_error,
            prospective_board=_prospective_board,
            core_tickers=core_tickers,
            usable_fundamentals=_usable_fundamentals,
            board_before=_board_before,
            force_rebuild=_force_rebuild,
        )
        if _guard.get("degraded"):
            # Distinct from the coverage gate's own flag so a reader can tell
            # WHICH gate blocked the rebuild; `_finish_preserved_run` also sets
            # `degraded_metadata`, which is what drives the shared health write.
            stats["degraded_resolution"] = True
            self._finish_preserved_run(stats, _guard, run_discovery, full_universe)
            return stats

        # ── every armed guard has passed; destructive work may begin ────────
        if _gated:
            # Barrier lifts here and ONLY here.
            self._writes_frozen = False

            # Step 1, deferred position. Below every guard so a preserved run
            # makes no write at all — no board rewrite, no removal event, no
            # backup. Its removals are then withheld from this cycle's
            # candidate pool: without that the rebuild re-adds the ticker it
            # just dropped, as a NEW entry with today's added_date, so the
            # removal silently becomes a date reset. Cycle-scoped only; nothing
            # is persisted, so the ticker is eligible again next run.
            stats["poor_performers_removed"] = self.remove_poor_performers()
            for ticker in self._last_poor_performer_removals:
                candidate_tickers_with_meta.pop(ticker, None)
            if self._last_poor_performer_removals:
                stats["poor_performers_excluded_this_cycle"] = sorted(
                    self._last_poor_performer_removals)

        # Step 6: Rebuild watchlist — CORE always + top-N candidates
        existing_entries = self._load_watchlist()
        existing_by_ticker = {e.ticker: e for e in existing_entries}

        new_entries: List[WatchlistEntry] = []

        # Always include CORE tickers first
        for ticker in core_tickers:
            existing = existing_by_ticker.get(ticker)
            if existing:
                # Update score from ScoreStore if available
                meta = candidate_tickers_with_meta.get(ticker, {})
                if meta:
                    existing.discovery_score = meta["composite"]
                    existing.score_delta = meta["delta"]
                    existing.last_checked = date.today().isoformat()
                    existing.status = "ACTIVE"
                new_entries.append(existing)
            else:
                # CORE ticker not yet in watchlist — add it
                meta = candidate_tickers_with_meta.get(ticker, {})
                new_entries.append(WatchlistEntry(
                    ticker=ticker,
                    source="CORE",
                    discovery_score=meta.get("composite", 0.0),
                    score_delta=meta.get("delta", 0.0),
                    sector=sector_map.get(ticker, ""),
                    market_cap_m=market_cap_map.get(ticker, 0.0),
                    avg_volume=avg_volume_map.get(ticker, 0),
                    last_checked=date.today().isoformat(),
                    status="ACTIVE",
                ))

        core_ticker_set = {e.ticker for e in new_entries}

        # Add top-N non-CORE candidates by blended rank
        slots_remaining = self.max_tickers - len(new_entries)
        added_count = 0
        for ticker, meta in candidate_tickers_with_meta.items():
            if slots_remaining <= 0:
                break
            if ticker in core_ticker_set:
                continue
            existing = existing_by_ticker.get(ticker)
            if existing:
                # Update existing entry with fresh scores
                existing.discovery_score = meta["composite"]
                existing.score_delta = meta["delta"]
                existing.last_checked = date.today().isoformat()
                existing.status = "ACTIVE"
                if meta.get("source") and existing.source != "CORE":
                    existing.source = meta["source"]
                new_entries.append(existing)
            else:
                new_entries.append(WatchlistEntry(
                    ticker=ticker,
                    source=meta.get("source", "SCORE_ALL"),
                    discovery_score=meta["composite"],
                    score_delta=meta["delta"],
                    sector=sector_map.get(ticker, "Unknown"),
                    market_cap_m=market_cap_map.get(ticker, 0.0),
                    avg_volume=avg_volume_map.get(ticker, 0),
                    last_checked=date.today().isoformat(),
                    status="ACTIVE",
                ))
                added_count += 1
            slots_remaining -= 1

        stats["added"] = added_count
        self._save_watchlist(new_entries)

        # Step 7: Self-healing metadata refresh
        try:
            entries = self._load_watchlist()
            if metadata_cache.hydrate_all_enabled(self.config):
                # Stage 2: EVERY entry, BOTH fields, no cap. The legacy branch
                # below only ever looked at entries whose sector was missing,
                # so an entry with a real sector and market_cap_m stuck at 0.0
                # was never even a candidate for repair.
                filled, caps = self._hydrate_entry_metadata(
                    entries, sector_map, resolution)
                if filled or caps:
                    self._save_watchlist(entries)
                stats["sectors_backfilled"] = filled
                stats["metadata_hydrated"] = {"sectors": filled, "caps": caps}
            else:
                filled = self._backfill_missing_sectors(entries, batch_limit=20)
                if filled > 0:
                    self._save_watchlist(entries)
                stats["sectors_backfilled"] = filled
        except Exception as e:
            print(f"Sector backfill error: {e}")

        # Step 8: Balance sectors / enforce size limits (unchanged)
        if not self._is_bucketed_mode():
            stats["sector_balanced"] = self.balance_sectors()
        stats["removed"] += self.enforce_bucket_sizes()
        stats["total_active"] = len(self.get_active_tickers())

        # Step 9: Enrich active entries with social sentiment (unchanged)
        if not os.environ.get("DISABLE_SOCIAL"):
            try:
                from social_sentiment import SocialSentimentProvider
                entries = self._load_watchlist()
                active_entries = [e for e in entries if e.status == "ACTIVE"]
                if active_entries:
                    provider = SocialSentimentProvider(portfolio_id=self.portfolio_id)
                    tickers = [e.ticker for e in active_entries]
                    signals = provider.get_signals(tickers)
                    for entry in active_entries:
                        sig = signals.get(entry.ticker)
                        if sig:
                            entry.social_heat = sig.heat
                            entry.social_rank = sig.ape_rank
                            entry.social_bullish_pct = sig.st_bullish_pct
                    self._save_watchlist(entries)
            except Exception as e:
                print(f"[watchlist] Social enrichment failed (non-fatal): {e}")

        # Scan Contract (Phase 1) — verdict. finish() merges the board_after
        # onto the real coverage the discovery pass heartbeat-ed, rules on the
        # gates (G1 coverage vs this desk's median, G3 board delta, G4 wall
        # clock, G6 thread leak), and folds in the still-valid legacy signals
        # below. The old absolute universe-size signal is deliberately retired:
        # it confused intentionally narrow DNA with a failed scan. A degraded
        # verdict forfeits the watchlist's freshness grace (data_freshness
        # re-triggers).
        if run_discovery and self.portfolio_id:
            try:
                import scan_health
                legacy_reasons = _legacy_scan_reasons(stats, self.config)

                # Stage 3: carry this run's classified-pct into the health
                # record so it lands in history and can seed the trailing
                # baseline. None on the flag-off path — `_append_history`
                # writes null, and the reader skips nulls rather than
                # counting them as 0.0.
                _cov = stats.get("metadata_coverage") or {}
                verdict = scan_health.finish(
                    self.portfolio_id,
                    config=self.config,
                    extra_reasons=legacy_reasons,
                    board_after=stats.get("total_active"),
                    full_universe=bool(full_universe),
                    # A configured max reduction intentionally contracts an
                    # oversized legacy board.  That is not the accidental
                    # board-collapse G3 exists to catch.
                    force_rebuild=_force_rebuild,
                    recovery_mode=bool(full_universe),
                    metadata_classified_pct=_cov.get("classified_pct"),
                    metadata_coverage=(_cov or None),
                    warnings=list(stats.get("resolution_warnings") or []),
                    degraded_survivors=stats.get("degraded_survivors"),
                    eligible_candidates=stats.get("resolution_eligible_candidates"),
                    planned_board=stats.get("resolution_planned_board"),
                    mandate=stats.get("mandate"),
                )
                if verdict.get("degraded"):
                    print(f"[watchlist] scan DEGRADED: {'; '.join(verdict.get('reasons') or [])}")
            except Exception as he:
                print(f"[watchlist] scan health verdict failed (non-fatal): {he}")

        return stats

    def get_summary(self) -> Dict:
        """Get watchlist summary statistics."""
        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()

        by_source = {}
        by_status = {}
        by_sector = {}

        for entry in entries:
            by_source[entry.source] = by_source.get(entry.source, 0) + 1
            by_status[entry.status] = by_status.get(entry.status, 0) + 1
            if entry.sector:
                by_sector[entry.sector] = by_sector.get(entry.sector, 0) + 1

        return {
            "total_entries": len(entries),
            "core_count": len([e for e in entries if e.ticker in core_tickers]),
            "active_count": by_status.get("ACTIVE", 0),
            "stale_count": by_status.get("STALE", 0),
            "by_source": by_source,
            "by_sector": by_sector,
        }

    def _remove_zero_score_tickers(self, min_days_old: int = 7) -> int:
        """Remove non-core ACTIVE tickers with discovery_score=0 that are at least
        min_days_old (gives newly-added tickers time to get a real score on next scan).
        """
        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()
        cutoff = date.today() - timedelta(days=min_days_old)

        new_entries = []
        removed = 0
        removed_tickers: list[str] = []
        for entry in entries:
            if (
                entry.status == "ACTIVE"
                and entry.ticker not in core_tickers
                and entry.discovery_score == 0.0
                and datetime.fromisoformat(entry.added_date).date() <= cutoff
            ):
                removed += 1
                removed_tickers.append(entry.ticker)
                continue
            new_entries.append(entry)

        if removed:
            self._save_watchlist(new_entries)
            try:
                from watchlist_events import record_many
                record_many(
                    portfolio_id=self.portfolio_id,
                    events=[
                        {"ticker": t, "type": "removed", "reason": "stale_low_score"}
                        for t in removed_tickers
                    ],
                )
            except Exception:
                pass
        return removed

    def remove_poor_performers(self, min_trades: int = 3, max_loss_rate: float = 0.75) -> int:
        """
        Remove tickers that consistently lose money when traded.

        Args:
            min_trades: Minimum trades to evaluate (default 3)
            max_loss_rate: Remove if loss rate exceeds this (default 75%)

        Returns:
            Number of tickers removed

        Also records the removed tickers on `_last_poor_performer_removals`.
        Stage 3 subtracts them from this cycle's candidate pool so the rebuild
        cannot immediately re-add what was just dropped; the set is per-call
        state, not a blacklist, and is replaced on the next invocation.
        """
        self._last_poor_performer_removals = set()
        tx_file = get_transactions_file_for_portfolio(self.portfolio_id)
        if not tx_file.exists():
            return 0

        import pandas as pd
        transactions = pd.read_csv(tx_file)

        if transactions.empty or "ticker" not in transactions.columns:
            return 0

        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()

        # Analyze completed trades (sells)
        sells = transactions[transactions["action"] == "SELL"]
        if sells.empty:
            return 0

        # Calculate win/loss by ticker
        ticker_stats = {}
        for ticker in sells["ticker"].unique():
            ticker_sells = sells[sells["ticker"] == ticker]
            total_trades = len(ticker_sells)

            if total_trades < min_trades:
                continue

            # Count losses (where reason is STOP_LOSS or realized negative)
            losses = len(ticker_sells[ticker_sells["reason"] == "STOP_LOSS"])
            loss_rate = losses / total_trades

            ticker_stats[ticker] = {
                "trades": total_trades,
                "losses": losses,
                "loss_rate": loss_rate,
            }

        # Remove poor performers.
        #
        # Order matters: decide, PERSIST, confirm what actually persisted, then
        # emit. The previous order wrote an event per removal inside this loop,
        # before `_save_watchlist` had run — so a save that raised (a frozen
        # window, a full disk, a lock timeout) left removal events for tickers
        # still on the board. The event log is the audit trail; it must record
        # what happened, not what was about to be attempted.
        reason_by_ticker: Dict[str, str] = {}
        new_entries = []

        for entry in entries:
            if entry.ticker in core_tickers:
                new_entries.append(entry)
                continue

            stats = ticker_stats.get(entry.ticker)
            if stats and stats["loss_rate"] > max_loss_rate:
                # Poor performer - remove
                print(f"  Removing {entry.ticker}: {stats['loss_rate']:.0%} loss rate ({stats['losses']}/{stats['trades']} trades)")
                reason_by_ticker[entry.ticker] = (
                    f"poor_performer:{stats['losses']}/{stats['trades']} "
                    f"loss rate {stats['loss_rate']:.0%}")
                continue

            new_entries.append(entry)

        if not reason_by_ticker:
            return 0

        # A raise here propagates with no event written — the point of the
        # reorder. Nothing below runs unless the board really changed.
        self._save_watchlist(new_entries)

        # Re-read rather than trusting `new_entries`: this is what "the actual
        # persisted removal diff" means, and it is the only thing entitled to
        # produce an event.
        before = {e.ticker for e in entries}
        after = {e.ticker for e in self._load_watchlist()}
        actually_removed = sorted(before - after)
        self._last_poor_performer_removals = set(actually_removed)

        self._record_events([
            {"ticker": t, "type": "removed",
             "reason": reason_by_ticker.get(t, "poor_performer")}
            for t in actually_removed
        ])
        return len(actually_removed)

    def balance_sectors(self, max_sector_pct: Optional[float] = None) -> Dict[str, int]:
        """
        Balance sectors to prevent over-concentration.

        Args:
            max_sector_pct: Maximum percentage per sector. None (the default)
                means "use the desk's configured value" on the Stage 3 path and
                the historical hardcoded 25.0 on the legacy path.

        Returns:
            Dict of sectors and how many removed from each
        """
        # Explicitly disabling concentration limits is an operator choice,
        # independent of the metadata/lifecycle rollout flag. Numeric call-site
        # overrides still win; omitted configuration keeps the legacy default.
        if (max_sector_pct is None
                and "max_sector_pct" in self.discovery_config
                and self.discovery_config["max_sector_pct"] is None):
            return {}

        if stage3_enabled(self.config):
            return self._balance_sectors_stage3(max_sector_pct)

        # Legacy path, byte-for-byte. The sentinel default replaces a literal
        # `25.0` default; every historical caller passed nothing, so this
        # resolves to the same number by the same route.
        max_sector_pct = 25.0 if max_sector_pct is None else max_sector_pct
        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()

        active_entries = [e for e in entries if e.status == "ACTIVE"]
        total_active = len(active_entries)

        if total_active == 0:
            return {}

        max_per_sector = int(total_active * max_sector_pct / 100)
        if max_per_sector < 3:
            max_per_sector = 3  # Minimum 3 per sector

        # Group by sector
        by_sector = {}
        for entry in active_entries:
            sector = entry.sector or "Unknown"
            if sector not in by_sector:
                by_sector[sector] = []
            by_sector[sector].append(entry)

        # Remove excess from over-represented sectors
        removed_by_sector = {}
        to_remove = set()

        for sector, sector_entries in by_sector.items():
            if len(sector_entries) > max_per_sector:
                # Sort by discovery score (keep highest)
                sector_entries.sort(key=lambda x: (self._is_borderline(x.ticker), -x.discovery_score))

                # Remove lowest scoring (but not core)
                for entry in sector_entries[max_per_sector:]:
                    if entry.ticker not in core_tickers:
                        to_remove.add(entry.ticker)
                        removed_by_sector[sector] = removed_by_sector.get(sector, 0) + 1

        if to_remove:
            new_entries = [e for e in entries if e.ticker not in to_remove]
            self._save_watchlist(new_entries)

        return removed_by_sector

    def _balance_sectors_stage3(self, max_sector_pct: Optional[float]) -> Dict[str, int]:
        """Sector balancing that caps classified sectors against the TARGET size.

        Four corrections to the legacy rule, each independently observable:

        1. `max_sector_pct` comes from `discovery.watchlist.max_sector_pct`.
           An explicit JSON null disables sector balancing for that desk; an
           omitted value retains the historical 25% default.
        2. The cap is a share of `max_tickers` — the TARGET board — not of the
           current board. Computing it from `total_active` ratchets: a board
           that shrinks to 200 gets a cap derived from 200, which shrinks it
           again next run, and so on down.
        3. Only genuinely classified sectors are capped. The legacy rule bucketed
           `entry.sector or "Unknown"`, so on a cold cache "Unknown" was the
           largest bucket and balancing evicted the highest-scoring unclassified
           names to force it under the cap. Unclassified is *unknown*, not
           *concentrated* — those names are counted and reported, never capped.
        4. Removals are deterministic. The legacy sort was by score alone, and
           Python's stable sort then resolved ties by watchlist FILE order —
           itself a product of the previous run — so identical inputs could
           evict different tickers. Ticker breaks the tie.

        CORE occupies its sector's slots (that is what "CORE crowds out
        non-CORE" means) but is never evicted.
        """
        if max_sector_pct is None:
            if ("max_sector_pct" in self.discovery_config
                    and self.discovery_config["max_sector_pct"] is None):
                print("  [watchlist] sector concentration cap disabled")
                return {}
            max_sector_pct = self.discovery_config.get("max_sector_pct", 25.0)
        try:
            pct = float(max_sector_pct)
        except (TypeError, ValueError):
            print(f"  [watchlist] unusable max_sector_pct {max_sector_pct!r} — using 25.0")
            pct = 25.0

        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()
        active_entries = [e for e in entries if e.status == "ACTIVE"]
        if not active_entries:
            return {}

        max_per_sector = max(3, int(self.max_tickers * pct / 100))

        by_sector: Dict[str, List[WatchlistEntry]] = {}
        unclassified = 0
        for entry in active_entries:
            if not metadata_cache.is_real_sector_field(entry.sector):
                unclassified += 1
                continue
            by_sector.setdefault(entry.sector, []).append(entry)

        to_remove: Set[str] = set()
        removed_by_sector: Dict[str, int] = {}
        for sector, sector_entries in sorted(by_sector.items()):
            if len(sector_entries) <= max_per_sector:
                continue
            # CORE claims its slots FIRST, then non-CORE fills the remainder.
            # Ranking everything together and evicting the tail would let a
            # high-scoring non-CORE name outrank CORE for a slot, which is not
            # what "CORE occupies the sector's slots" means — and when CORE
            # alone meets or exceeds the cap it would leave non-CORE names in
            # an already-over-cap sector.
            core_here = [e for e in sector_entries if e.ticker in core_tickers]
            non_core = [e for e in sector_entries if e.ticker not in core_tickers]
            available = max(0, max_per_sector - len(core_here))
            non_core.sort(key=lambda e: (self._is_borderline(e.ticker), -e.discovery_score, e.ticker))
            for entry in non_core[available:]:
                to_remove.add(entry.ticker)
                removed_by_sector[sector] = removed_by_sector.get(sector, 0) + 1

        if not to_remove:
            print(f"  Sector balance: cap {max_per_sector}/sector "
                  f"({pct:g}% of {self.max_tickers}), {len(by_sector)} classified "
                  f"sector(s), {unclassified} unclassified (uncapped) — no removals")
            return {}

        new_entries = [e for e in entries if e.ticker not in to_remove]
        self._save_watchlist(new_entries)

        # Events from the ACTUAL diff of what persisted, not from the intended
        # set. The two can only differ if a write is partial or a ticker was
        # already gone — and in exactly that case an intent-based event log
        # would claim a removal that never happened.
        actually_removed = ({e.ticker for e in entries}
                            - {e.ticker for e in new_entries})
        sector_of = {e.ticker: e.sector for e in active_entries}
        self._record_events([
            {"ticker": t, "type": "removed",
             "reason": f"sector_cap:{sector_of.get(t, 'Unknown')}"}
            for t in sorted(actually_removed)
        ])

        print(f"  Sector balance: cap {max_per_sector}/sector "
              f"({pct:g}% of {self.max_tickers}), removed {len(actually_removed)} "
              f"from {len(removed_by_sector)} sector(s), "
              f"{unclassified} unclassified left uncapped")
        return removed_by_sector

    def get_sector_balance(self) -> Dict[str, Dict]:
        """
        Get current sector balance analysis.

        Returns:
            Dict with sector counts and percentages
        """
        entries = self._load_watchlist()
        active_entries = [e for e in entries if e.status == "ACTIVE"]
        total = len(active_entries)

        if total == 0:
            return {}

        by_sector = {}
        for entry in active_entries:
            sector = entry.sector or "Unknown"
            by_sector[sector] = by_sector.get(sector, 0) + 1

        result = {}
        for sector, count in sorted(by_sector.items(), key=lambda x: x[1], reverse=True):
            result[sector] = {
                "count": count,
                "pct": round(count / total * 100, 1),
            }

        return result

    def get_underrepresented_sectors(self, target_sectors: List[str] = None) -> List[str]:
        """
        Identify sectors that are underrepresented.

        Args:
            target_sectors: List of sectors that should be represented

        Returns:
            List of underrepresented sector names
        """
        if target_sectors is None:
            target_sectors = [
                "Technology", "Healthcare", "Financial Services",
                "Consumer Cyclical", "Industrials", "Energy",
                "Communication Services", "Consumer Defensive",
            ]

        balance = self.get_sector_balance()
        current_sectors = set(balance.keys())

        missing = []
        for sector in target_sectors:
            if sector not in current_sectors:
                missing.append(sector)
            elif balance[sector]["pct"] < 5.0:  # Less than 5%
                missing.append(sector)

        return missing

    def _is_bucketed_mode(self) -> bool:
        """True when sector_weights config is present and non-empty."""
        return bool(self.sector_weights)

    def _compute_bucket_sizes(self) -> Dict[str, int]:
        """Compute per-sector slot limits proportional to sector_weights.

        Rounding correction ensures sum == total_watchlist_slots exactly.
        """
        total_weight = sum(self.sector_weights.values()) or 1
        total = self.total_watchlist_slots
        sorted_sectors = sorted(
            self.sector_weights.items(), key=lambda x: x[1], reverse=True
        )
        bucket_sizes: Dict[str, int] = {}
        allocated = 0
        for sector, weight in sorted_sectors:
            size = round(total * weight / total_weight)
            bucket_sizes[sector] = size
            allocated += size
        # Rounding correction: add/subtract from highest-weight sector
        diff = total - allocated
        if diff != 0 and sorted_sectors:
            bucket_sizes[sorted_sectors[0][0]] += diff
        return bucket_sizes

    def enforce_bucket_sizes(self) -> int:
        """Enforce per-sector slot limits when in bucketed mode.

        In global mode, delegates to enforce_max_size() (unchanged behavior).

        Returns:
            Number of tickers removed.
        """
        if not self._is_bucketed_mode():
            return self.enforce_max_size()

        entries = self._load_watchlist()
        core_tickers = self._load_core_watchlist()
        bucket_sizes = self._compute_bucket_sizes()

        to_remove: Set[str] = set()
        for sector, limit in bucket_sizes.items():
            sector_entries = [
                e for e in entries
                if e.status == "ACTIVE" and _sector_matches(e.sector, [sector])
            ]
            sector_entries.sort(key=lambda x: (self._is_borderline(x.ticker), -x.discovery_score))
            for entry in sector_entries[limit:]:
                if entry.ticker not in core_tickers:
                    to_remove.add(entry.ticker)

        if to_remove:
            new_entries = [e for e in entries if e.ticker not in to_remove]
            self._save_watchlist(new_entries)
            # Emit watchlist removal events for the position-lineage timeline.
            try:
                from watchlist_events import record_many
                record_many(
                    portfolio_id=self.portfolio_id,
                    events=[
                        {"ticker": t, "type": "removed", "reason": "bucket_overflow"}
                        for t in to_remove
                    ],
                )
            except Exception:
                pass

        return len(to_remove)


def get_watchlist_tickers(portfolio_id: str = None) -> List[str]:
    """
    Convenience function to get active watchlist tickers.

    Returns:
        List of ticker symbols
    """
    manager = WatchlistManager(portfolio_id=portfolio_id)
    return manager.get_active_tickers()


def update_watchlist(run_discovery: bool = True, portfolio_id: str = None,
                     full_universe: bool = False, mandate_judge: bool = True) -> Dict:
    """
    Convenience function to update the watchlist.

    Args:
        run_discovery: Whether to run discovery scans
        portfolio_id: Portfolio ID (default: registry default)
        full_universe: bypass the 3-day rotation (day-zero / degraded recovery)
        mandate_judge: False lets the mandate gate rule on cached verdicts only

    Returns:
        Update statistics
    """
    manager = WatchlistManager(portfolio_id=portfolio_id)
    if not mandate_judge:
        return manager.update_watchlist(run_discovery, full_universe=full_universe,
                                        mandate_judge=False)
    return manager.update_watchlist(run_discovery, full_universe=full_universe)


def format_watchlist_report(manager: WatchlistManager = None) -> str:
    """Format watchlist status as a text report."""
    if manager is None:
        manager = WatchlistManager()

    summary = manager.get_summary()
    entries = manager.get_all_entries()

    lines = []
    lines.append("=" * 60)
    lines.append("WATCHLIST STATUS REPORT")
    lines.append(f"Date: {date.today().isoformat()}")
    lines.append("=" * 60)

    lines.append(f"\nTotal Entries:  {summary['total_entries']}")
    lines.append(f"Core Tickers:   {summary['core_count']}")
    lines.append(f"Active:         {summary['active_count']}")
    lines.append(f"Stale:          {summary['stale_count']}")

    lines.append("\nBy Source:")
    for source, count in sorted(summary['by_source'].items(), key=lambda x: x[1], reverse=True):
        lines.append(f"  {source}: {count}")

    lines.append("\nBy Sector:")
    for sector, count in sorted(summary['by_sector'].items(), key=lambda x: x[1], reverse=True)[:8]:
        lines.append(f"  {sector}: {count}")

    # Top 10 by score
    active_entries = [e for e in entries if e.status == "ACTIVE"]
    active_entries.sort(key=lambda x: x.discovery_score, reverse=True)

    if active_entries:
        lines.append("\nTop 10 by Discovery Score:")
        lines.append(f"{'Ticker':<8} {'Score':<7} {'Source':<20} {'Sector'}")
        lines.append("-" * 60)
        for entry in active_entries[:10]:
            lines.append(
                f"{entry.ticker:<8} {entry.discovery_score:<7.1f} "
                f"{entry.source:<20} {entry.sector[:15]}"
            )

    return "\n".join(lines)


# ─── CLI for Testing ─────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="GScott Watchlist Manager")
    parser.add_argument("--update", action="store_true", help="Run full watchlist update")
    parser.add_argument("--status", action="store_true", help="Show watchlist status")
    parser.add_argument("--list", action="store_true", help="List all active tickers")
    parser.add_argument("--portfolio", default=None, help="Portfolio ID (default: registry default)")
    args = parser.parse_args()

    manager = WatchlistManager(portfolio_id=args.portfolio)

    if args.update:
        print("\n─── Running Watchlist Update ───\n")
        stats = manager.update_watchlist(run_discovery=True)
        print("\nUpdate Complete:")
        print(f"  Discovered: {stats['discovered']} candidates")
        print(f"  Added:      {stats['added']} new tickers")
        print(f"  Stale:      {stats['marked_stale']} marked stale")
        print(f"  Removed:    {stats['removed']} removed")
        print(f"  Active:     {stats['total_active']} total active")

    elif args.status:
        print(format_watchlist_report(manager))

    elif args.list:
        tickers = manager.get_active_tickers()
        print(f"\nActive Tickers ({len(tickers)}):")
        for i, ticker in enumerate(tickers, 1):
            print(f"  {i:3}. {ticker}")

    else:
        # Default: show status
        print(format_watchlist_report(manager))
