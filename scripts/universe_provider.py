#!/usr/bin/env python3
"""
Universe Provider for GScott.

Aggregates stock tickers from multiple sources into a two-tier universe:
- Tier 1 (Core): Hand-curated quality stocks, scanned daily
- Tier 2 (Extended): ETF holdings, scanned on 3-day rotation

Usage:
    from universe_provider import UniverseProvider

    provider = UniverseProvider()
    todays_tickers = provider.get_todays_scan_universe()
    print(f"Scanning {len(todays_tickers)} tickers today")
"""

import json
import random
from dataclasses import dataclass, asdict, field
from datetime import datetime, date
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Set

# ─── Paths ────────────────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
CONFIG_FILE = DATA_DIR / "config.json"
CURATED_UNIVERSE_FILE = DATA_DIR / "curated_universe.json"
UNIVERSE_CACHE_FILE = DATA_DIR / "universe_cache.json"


class UniverseTier(Enum):
    """Universe tier for scan frequency."""
    CORE = 1       # Daily scan
    EXTENDED = 2   # 3-day rotation


class UniverseSource(Enum):
    """Source of the ticker."""
    CURATED_CORE = "CURATED_CORE"
    CURATED_EXTENDED = "CURATED_EXTENDED"
    ETF_IWM = "ETF_IWM"
    ETF_IJR = "ETF_IJR"
    ETF_VB = "ETF_VB"
    ETF_OTHER = "ETF_OTHER"


@dataclass
class UniverseTicker:
    """A ticker in the universe with metadata."""
    ticker: str
    tier: int  # 1 = Core, 2 = Extended
    source: str
    sector: str = ""
    added_date: str = ""


def load_config(portfolio_id: str = None) -> dict:
    """Load configuration, optionally portfolio-scoped."""
    if portfolio_id:
        from data_files import load_config as load_config_from_files
        return load_config_from_files(portfolio_id)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {}


def load_curated_universe() -> Dict[str, List[str]]:
    """Load curated universe from JSON file."""
    if CURATED_UNIVERSE_FILE.exists():
        with open(CURATED_UNIVERSE_FILE) as f:
            data = json.load(f)
            return data.get("sectors", {})
    return {}


class UniverseProvider:
    """
    Provides a dynamic stock universe from multiple sources.

    Features:
    - Two-tier system: Core (daily) and Extended (rotating)
    - Smart rotation for extended tier (1/3 scanned each day)
    - Deduplication across sources
    - Configurable via config.json
    """

    def __init__(self, portfolio_id: str = None):
        """Initialize the universe provider."""
        self.portfolio_id = portfolio_id
        self.config = load_config(portfolio_id)
        self.universe_config = self.config.get("universe", {})

        # Default settings if not in config
        self.enabled = self.universe_config.get("enabled", True)
        self.core_max = self.universe_config.get("tiers", {}).get("core", {}).get("max_tickers", 100)
        self.extended_max = self.universe_config.get("tiers", {}).get("extended", {}).get("max_tickers", 300)

        # Source toggles
        sources_config = self.universe_config.get("sources", {})
        self.curated_enabled = sources_config.get("curated", {}).get("enabled", True)
        self.etf_enabled = sources_config.get("etf_holdings", {}).get("enabled", True)
        self.exchange_listings_enabled = sources_config.get("exchange_listings", {}).get("enabled", False)
        self.screener_enabled = sources_config.get("screener", {}).get("enabled", False)
        self.screener_config = sources_config.get("screener", {})

        # Build the universe
        self._universe: Dict[str, UniverseTicker] = {}
        self._core_tickers: List[str] = []
        self._extended_tickers: List[str] = []

        self._build_universe()

    def _build_universe(self):
        """Build the universe from all sources."""
        # 1. Load curated universe
        if self.curated_enabled:
            self._load_curated()

        # 2. Load ETF holdings
        if self.etf_enabled:
            self._load_etf_holdings()

        # 3. Load exchange listings (full NASDAQ/NYSE file)
        if self.exchange_listings_enabled:
            self._load_exchange_listings()

        # 4. Load screener results
        if self.screener_enabled:
            self._load_screener_universe()

        # 5. Deduplicate and assign final tiers
        self._finalize_tiers()

        # 6. Save cache
        self._save_cache()

    def _load_curated(self):
        """Load tickers from curated universe file.

        Priority:
        1. Portfolio-level curated file (data/portfolios/{id}/curated_universe.json)
           — created by AI at portfolio genesis
        2. Global curated file (data/curated_universe.json)
           — only for microcap/smallcap portfolios
        """
        # Check for portfolio-level curated universe first
        if self.portfolio_id:
            portfolio_curated = (
                Path(__file__).parent.parent / "data" / "portfolios"
                / self.portfolio_id / "curated_universe.json"
            )
            if portfolio_curated.exists():
                try:
                    with open(portfolio_curated) as f:
                        curated = json.load(f)
                    self._ingest_curated_dict(curated)
                    return  # Portfolio-level curated replaces global
                except Exception as e:
                    print(f"Warning: failed to load portfolio curated universe: {e}")

        # Fall back to global curated file (microcap/smallcap only)
        if self.portfolio_id:
            try:
                from portfolio_registry import load_registry
                registry = load_registry()
                universe = registry.get("portfolios", {}).get(self.portfolio_id, {}).get("universe", "microcap")
                if universe not in ("microcap", "smallcap"):
                    return  # Skip curated file for mid/large-cap portfolios
            except Exception as e:
                print(f"Warning: failed to determine universe, loading curated as fallback: {e}")

        curated = load_curated_universe()
        self._ingest_curated_dict(curated)

    def _ingest_curated_dict(self, curated: dict):
        """Ingest a curated universe dict (sector -> tickers) into the universe."""
        for sector, tickers in curated.items():
            if isinstance(tickers, dict):
                for ticker in tickers.get("tier_1_core", []):
                    self._add_ticker(ticker, UniverseTier.CORE, "CURATED_CORE", sector)
                for ticker in tickers.get("tier_2_extended", []):
                    self._add_ticker(ticker, UniverseTier.EXTENDED, "CURATED_EXTENDED", sector)
            elif isinstance(tickers, list):
                # Old format - all core
                for ticker in tickers:
                    self._add_ticker(ticker, UniverseTier.CORE, "CURATED_CORE", sector)

    def _load_etf_holdings(self):
        """Load tickers from ETF holdings."""
        try:
            from etf_holdings_provider import ETFHoldingsProvider, seed_cache_with_fallbacks

            # Ensure we have fallback data for this portfolio's ETFs
            seed_cache_with_fallbacks(portfolio_id=self.portfolio_id)

            provider = ETFHoldingsProvider(portfolio_id=self.portfolio_id)
            holdings = provider.get_all_holdings(use_cache=True)

            for ticker in holdings:
                # ETF holdings go to extended tier
                self._add_ticker(ticker, UniverseTier.EXTENDED, "ETF_HOLDINGS", "")

        except ImportError as e:
            print(f"Warning: Could not load ETF holdings: {e}")
        except Exception as e:
            print(f"Warning: Error loading ETF holdings: {e}")

    def _load_exchange_listings(self):
        """Load tickers from the full NASDAQ/NYSE exchange listing files."""
        try:
            from exchange_universe_provider import ExchangeUniverseProvider
            provider = ExchangeUniverseProvider()
            tickers = provider.get_tickers()
            for ticker in tickers:
                # Exchange listings go to extended tier
                self._add_ticker(ticker, UniverseTier.EXTENDED, "EXCHANGE_LISTING", "")
        except ImportError as e:
            print(f"Warning: Could not load exchange listings: {e}")
        except Exception as e:
            print(f"Warning: Error loading exchange listings: {e}")

    def _load_screener_universe(self):
        """Load tickers from the screener provider."""
        try:
            from screener_provider import run_screen
            tickers = run_screen(self.screener_config, portfolio_id=self.portfolio_id)

            # Optional AI refinement for thematic portfolios
            refinement_config = self.universe_config.get("sources", {}).get("ai_refinement", {})
            if refinement_config.get("enabled", False):
                from screener_provider import maybe_refine_with_claude
                tickers = maybe_refine_with_claude(tickers, refinement_config, portfolio_id=self.portfolio_id)

            for ticker in tickers:
                self._add_ticker(ticker=ticker, tier=UniverseTier.CORE, source="screener", sector="")
            print(f"Screener: {len(tickers)} tickers loaded as CORE")
        except ImportError as e:
            print(f"Warning: Could not load screener provider: {e}")
        except Exception as e:
            print(f"Warning: Error loading screener universe: {e}")

    def _add_ticker(self, ticker: str, tier: UniverseTier, source: str, sector: str):
        """Add a ticker to the universe."""
        ticker = ticker.upper().strip()

        if not ticker or len(ticker) > 10:
            return

        # Skip certain problematic tickers
        if ticker in ["", "N/A", "NONE", "NULL"]:
            return

        # If ticker already exists, prefer higher tier (Core over Extended)
        if ticker in self._universe:
            existing = self._universe[ticker]
            if tier.value < existing.tier:  # Lower value = higher priority
                self._universe[ticker] = UniverseTicker(
                    ticker=ticker,
                    tier=tier.value,
                    source=source,
                    sector=sector or existing.sector,
                    added_date=date.today().isoformat()
                )
        else:
            self._universe[ticker] = UniverseTicker(
                ticker=ticker,
                tier=tier.value,
                source=source,
                sector=sector,
                added_date=date.today().isoformat()
            )

    def _finalize_tiers(self):
        """Finalize tier assignments and create tier lists."""
        self._core_tickers = []
        self._extended_tickers = []

        for ticker, data in self._universe.items():
            if data.tier == UniverseTier.CORE.value:
                self._core_tickers.append(ticker)
            else:
                self._extended_tickers.append(ticker)

        # If no core tickers exist, promote extended tickers to core
        # (up to core_max). This ensures ETF-only portfolios get their
        # full universe scanned daily instead of rotating_3day.
        if not self._core_tickers and self._extended_tickers:
            promote = self._extended_tickers[:self.core_max]
            self._core_tickers = promote
            self._extended_tickers = self._extended_tickers[self.core_max:]
            for ticker in promote:
                if ticker in self._universe:
                    self._universe[ticker] = UniverseTicker(
                        ticker=ticker,
                        tier=UniverseTier.CORE.value,
                        source=self._universe[ticker].source,
                        sector=self._universe[ticker].sector,
                        added_date=self._universe[ticker].added_date,
                    )

        # Enforce limits
        if len(self._core_tickers) > self.core_max:
            # Keep first N (curated tickers are added first)
            overflow = self._core_tickers[self.core_max:]
            self._core_tickers = self._core_tickers[:self.core_max]
            # Move overflow to extended
            self._extended_tickers = overflow + self._extended_tickers

        # Shuffle extended tickers before truncating so we get alphabet-diverse
        # coverage rather than only A-C stocks (which come first alphabetically
        # from exchange listings).  Stable weekly seed means the same 1000
        # tickers are used all week, rotating fresh every 7 days.
        week_seed = int(datetime.now().strftime("%Y%W"))
        rng = random.Random(week_seed)
        rng.shuffle(self._extended_tickers)

        # An explicit null opts into the entire source universe. Omitted or
        # numeric limits retain the existing per-desk sampling behavior.
        if self.extended_max is not None and len(self._extended_tickers) > self.extended_max:
            self._extended_tickers = self._extended_tickers[:self.extended_max]

        # Core stays sorted (small curated list); extended keeps shuffled order
        # so rotating_3day batches contain a mix of all letters.
        self._core_tickers.sort()

    def _save_cache(self):
        """Save universe to cache file."""
        cache_data = {
            "last_refresh": datetime.now().isoformat(),
            "core_count": len(self._core_tickers),
            "extended_count": len(self._extended_tickers),
            "total_count": len(self._universe),
            "tickers": {
                ticker: asdict(data) for ticker, data in self._universe.items()
            }
        }

        try:
            with open(UNIVERSE_CACHE_FILE, "w") as f:
                json.dump(cache_data, f, indent=2)
        except IOError as e:
            print(f"Warning: Could not save universe cache: {e}")

    def get_core_tickers(self) -> List[str]:
        """Get all core tier tickers (scanned daily)."""
        return self._core_tickers.copy()

    def get_extended_tickers(self) -> List[str]:
        """Get all extended tier tickers."""
        return self._extended_tickers.copy()

    def get_full_universe(self) -> List[str]:
        """Get all tickers in the universe."""
        return self._core_tickers + self._extended_tickers

    def get_todays_extended_batch(self) -> List[str]:
        """
        Get ~1/3 of the extended tier as a deterministic daily partition.

        Uses a real rotation (slot = day_of_year % 3) over the week-stable extended
        order rather than a fresh random sample each call. Two consequences:
          - The same day always yields the same batch, so repeat scans hit warm
            caches instead of re-downloading a different random third every time.
          - Three consecutive days cover 100% of the tier (the old random sample
            averaged only ~70%, despite the "~95%" claim).
        """
        if not self._extended_tickers:
            return []

        slot = datetime.now().timetuple().tm_yday % 3
        return self._extended_tickers[slot::3]

    def get_todays_scan_universe(self) -> List[str]:
        """
        Get the tickers to scan today.

        Returns:
            All core tickers + extended tickers (all or rotating batch based on config)
        """
        if not self.enabled:
            # Fallback to legacy hardcoded list
            return self._get_legacy_universe()

        core = self.get_core_tickers()

        # Respect scan_frequency setting: "daily" scans all extended, otherwise rotate
        extended_freq = self.universe_config.get("tiers", {}).get("extended", {}).get("scan_frequency", "rotating_3day")
        if extended_freq == "daily":
            extended_batch = self.get_extended_tickers()
        else:
            extended_batch = self.get_todays_extended_batch()

        # Deduplicate (core takes priority)
        core_set = set(core)
        extended_filtered = [t for t in extended_batch if t not in core_set]

        # Deterministic order so the download chunks are identical across same-day
        # scans (stable batch cache keys). The extended pool is already week-seed
        # shuffled in _finalize_tiers, and the MAX_UNIVERSE cap (3000) never bites
        # at real universe sizes (~1.2k), so a sort introduces no selection bias.
        return sorted(core + extended_filtered)

    def _get_legacy_universe(self) -> List[str]:
        """Get the legacy hardcoded universe as fallback."""
        return [
            "CRDO", "MOD", "EAT", "JBT", "OKLO", "AVAV", "IDCC", "SMR", "ITRI", "UPST",
            "GH", "FOLD", "ADMA", "AXSM", "ARWR", "ADUS", "CRSP", "SFBS", "WSBC", "BOH",
            "CBU", "BANF", "PFSI", "ANF", "URBN", "SMPL", "FUN", "AEO", "CAKE", "GOLF",
            "SM", "MGY", "TDW", "CRC", "BTU", "TEX", "KTB", "HASI", "SBRA", "OUT", "KRG",
            "AWR", "ALE", "MGEE", "WDFC", "AGYS", "CALX", "MGRC", "ABM", "RIOT", "AI",
            "LMND", "AX", "BANR", "IDYA", "VAC", "HURN", "MTRN", "KFY", "ACLS", "SYNA",
            "MGNI", "BELFB", "GFF", "VC", "EXTR"
        ]

    def get_ticker_info(self, ticker: str) -> Optional[UniverseTicker]:
        """Get metadata for a specific ticker."""
        return self._universe.get(ticker.upper())

    def get_tier_for_ticker(self, ticker: str) -> Optional[int]:
        """Get the tier for a specific ticker."""
        info = self.get_ticker_info(ticker)
        return info.tier if info else None

    def get_stats(self) -> Dict:
        """Get universe statistics."""
        return {
            "enabled": self.enabled,
            "core_count": len(self._core_tickers),
            "extended_count": len(self._extended_tickers),
            "total_count": len(self._universe),
            "todays_scan_count": len(self.get_todays_scan_universe()),
            "sources": self._get_source_breakdown()
        }

    def _get_source_breakdown(self) -> Dict[str, int]:
        """Get count of tickers by source."""
        breakdown: Dict[str, int] = {}
        for data in self._universe.values():
            source = data.source
            breakdown[source] = breakdown.get(source, 0) + 1
        return breakdown

    def refresh(self):
        """Refresh the universe from all sources."""
        self._universe = {}
        self._core_tickers = []
        self._extended_tickers = []
        self._build_universe()


# ─── Convenience Functions ────────────────────────────────────────────────────

def get_todays_scan_universe(portfolio_id: str = None) -> List[str]:
    """Get today's scan universe (convenience function)."""
    provider = UniverseProvider(portfolio_id=portfolio_id)
    return provider.get_todays_scan_universe()


def get_universe_stats(portfolio_id: str = None) -> Dict:
    """Get universe statistics (convenience function)."""
    provider = UniverseProvider(portfolio_id=portfolio_id)
    return provider.get_stats()


# ─── Main ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 60)
    print("UNIVERSE PROVIDER")
    print("=" * 60)

    provider = UniverseProvider()
    stats = provider.get_stats()

    print(f"\nUniverse Statistics:")
    print(f"  Enabled: {stats['enabled']}")
    print(f"  Core Tier: {stats['core_count']} tickers (daily)")
    print(f"  Extended Tier: {stats['extended_count']} tickers (3-day rotation)")
    print(f"  Total Universe: {stats['total_count']} tickers")
    print(f"  Today's Scan: {stats['todays_scan_count']} tickers")

    print(f"\nSources:")
    for source, count in sorted(stats['sources'].items()):
        print(f"  {source}: {count}")

    print(f"\nCore Tickers (first 20):")
    for ticker in provider.get_core_tickers()[:20]:
        print(f"  {ticker}")

    print(f"\nToday's Extended Batch (first 20):")
    for ticker in provider.get_todays_extended_batch()[:20]:
        print(f"  {ticker}")

    print(f"\nToday's Full Scan Universe (first 30):")
    for ticker in provider.get_todays_scan_universe()[:30]:
        info = provider.get_ticker_info(ticker)
        tier = "Core" if info and info.tier == 1 else "Extended"
        print(f"  {ticker} ({tier})")
