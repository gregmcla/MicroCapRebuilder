#!/usr/bin/env python3
"""
Sector Mapper - Maps tickers to sectors for composition analysis.

Uses static JSON file with yfinance fallback for missing tickers.
"""

from typing import Optional, Dict
from price_layer import company_info

import metadata_cache

# Storage (path resolution, locking, merge-on-write) belongs to
# metadata_cache. The former module-level `DATA_DIR` / `SECTOR_FILE`
# constants are gone: they were fixed at import time and not MCR_DATA_DIR-
# aware. Call metadata_cache.sector_map_file() if you need the path.


def load_sector_mapping() -> Dict[str, str]:
    """Load sector mapping from JSON file."""
    return metadata_cache.load_sector_mapping()


def save_sector_mapping(mapping: Dict[str, str]) -> None:
    """Save sector mapping, merged over current on-disk contents under an
    interprocess lock. A real sector on disk is never overwritten by an
    incoming Unknown/blank."""
    metadata_cache.save_sector_mapping(mapping)


def get_sector(ticker: str, mapping: Optional[Dict[str, str]] = None,
               config: Optional[dict] = None) -> str:
    """
    Get sector for ticker.

    Args:
        ticker: Stock ticker
        mapping: Optional pre-loaded mapping (for performance)
        config: Portfolio config, used only to resolve the Stage 1
            local-only flag.

    Returns:
        Sector name or "Unknown" if not found
    """
    if mapping is None:
        mapping = load_sector_mapping()

    # Check static mapping first
    if ticker in mapping:
        return mapping[ticker]

    # Stage 1 flag ON: local-only and non-writing. This function is reached
    # from CompositionLayer during Analyze, where a per-ticker yfinance call —
    # and the whole-map JSON write that followed it — had no business being on
    # a decision path. Unresolved reads as "Unknown"; nightly ingest refreshes.
    if metadata_cache.hydrate_all_enabled(config):
        return "Unknown"

    # Fallback to yfinance
    try:
        info = company_info(ticker)
        sector = info.get("sector", "Unknown")

        # Cache for next time
        mapping[ticker] = sector
        save_sector_mapping(mapping)

        return sector
    except Exception as e:
        print(f"Warning: sector lookup failed for ticker: {e}")
        return "Unknown"


def update_sector_mapping(tickers: list) -> Dict[str, str]:
    """
    Update sector mapping for list of tickers.

    Fetches missing sectors from yfinance and updates JSON file.

    Args:
        tickers: List of ticker symbols

    Returns:
        Updated mapping dict
    """
    mapping = load_sector_mapping()

    for ticker in tickers:
        if ticker not in mapping:
            sector = get_sector(ticker, mapping)
            print(f"  {ticker}: {sector}")

    return mapping
