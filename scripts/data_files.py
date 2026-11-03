#!/usr/bin/env python3
"""
Shared canonical data-file path management.

Supports multi-portfolio mode: pass portfolio_id to resolve paths under
data/portfolios/{id}/ instead of data/. When portfolio_id is None (default),
paths resolve to data/ for backward compatibility.
"""

import json
from pathlib import Path
from typing import Optional

from config_keys import note_ignored_keys
from portfolio_config import atomic_write_config, migrate_config_document

# ─── Base Paths ───────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent.parent / "data"
PORTFOLIOS_DIR = DATA_DIR / "portfolios"
CONFIG_FILE = DATA_DIR / "config.json"


def _resolve_data_dir(portfolio_id: Optional[str] = None) -> Path:
    """Resolve the data directory for a given portfolio, or the global data dir."""
    if portfolio_id is not None:
        return PORTFOLIOS_DIR / portfolio_id
    return DATA_DIR


def load_config(portfolio_id: Optional[str] = None) -> dict:
    """Load and validate configuration, upgrading legacy documents in memory.

    Settings that nothing reads are reported (an info log line, once per
    process); they never stop a load.
    """
    config_path = _resolve_data_dir(portfolio_id) / "config.json"
    if config_path.exists():
        with open(config_path) as f:
            config = migrate_config_document(json.load(f))
        note_ignored_keys(portfolio_id, config)
        return config
    if portfolio_id is not None:
        raise FileNotFoundError(f"portfolio config not found: {config_path}")
    return migrate_config_document({"starting_capital": 50000.0})


def save_config(config: dict, portfolio_id: Optional[str] = None) -> None:
    """Validate and atomically save configuration to config.json."""
    config_path = _resolve_data_dir(portfolio_id) / "config.json"
    atomic_write_config(config_path, config, migrate=True)


# ─── Data File Paths ──────────────────────────────────────────────────────────
def get_positions_file(portfolio_id: Optional[str] = None) -> Path:
    return _resolve_data_dir(portfolio_id) / "positions.csv"


def get_transactions_file(portfolio_id: Optional[str] = None) -> Path:
    return _resolve_data_dir(portfolio_id) / "transactions.csv"


def get_daily_snapshots_file(portfolio_id: Optional[str] = None) -> Path:
    return _resolve_data_dir(portfolio_id) / "daily_snapshots.csv"


# Alias for compatibility
get_snapshots_file = get_daily_snapshots_file


def get_config_file(portfolio_id: Optional[str] = None) -> Path:
    """Get the config file path."""
    return _resolve_data_dir(portfolio_id) / "config.json"


def get_watchlist_file(portfolio_id: Optional[str] = None) -> Path:
    """Get the watchlist file path."""
    return _resolve_data_dir(portfolio_id) / "watchlist.jsonl"


def get_core_watchlist_file(portfolio_id: Optional[str] = None) -> Path:
    """Get the core watchlist file path."""
    return _resolve_data_dir(portfolio_id) / "core_watchlist.jsonl"


def get_post_mortems_file(portfolio_id: Optional[str] = None) -> Path:
    """Get the post-mortems file path."""
    return _resolve_data_dir(portfolio_id) / "post_mortems.csv"


def get_factor_performance_file(portfolio_id: Optional[str] = None) -> Path:
    """Get the factor performance file path."""
    return _resolve_data_dir(portfolio_id) / "factor_performance.csv"


def get_all_data_files(portfolio_id: Optional[str] = None) -> dict:
    """Get the canonical ledger and snapshot paths."""
    data_dir = _resolve_data_dir(portfolio_id)
    return {
        "positions": data_dir / "positions.csv",
        "transactions": data_dir / "transactions.csv",
        "snapshots": data_dir / "daily_snapshots.csv",
    }


# ─── Convenience Properties ───────────────────────────────────────────────────
# These can be imported directly for simpler usage
POSITIONS_FILE = property(lambda self: get_positions_file())
TRANSACTIONS_FILE = property(lambda self: get_transactions_file())
DAILY_SNAPSHOTS_FILE = property(lambda self: get_daily_snapshots_file())
