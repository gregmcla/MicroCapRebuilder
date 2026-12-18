#!/usr/bin/env python3
"""
Portfolio registry — manages the list of portfolios and their metadata.

Each portfolio gets its own directory under data/portfolios/{id}/ with its own
config.json, positions, transactions, snapshots, and watchlist files.
"""

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from config_keys import strip_ignored_keys

# ─── Paths ────────────────────────────────────────────────────────────────────
#
# Resolved PER CALL from `MCR_DATA_DIR`. These were import-time constants bound
# to the repo root, which meant the test suite rewrote the LIVE `portfolios.json`
# on every run — the desk registry, a git-TRACKED file. It happened to stay
# byte-identical, so `git status` never showed it and the churn was invisible;
# a test that added or renamed a desk would have edited the real registry
# silently. `data/portfolios/{id}/` directories were created in the real tree
# for the same reason.
#
# The module-level `REGISTRY_FILE` / `PORTFOLIOS_DIR` constants are deliberately
# GONE rather than kept as aliases. A leftover constant is worse than none: it
# reads as the path, so a test patches it, believes it is isolated, and the
# production functions carry on resolving their own. Nothing outside this module
# referenced them.
_REPO_DATA_DIR = Path(__file__).parent.parent / "data"


def data_dir() -> Path:
    """Resolved per call, never cached at import — same rule as metadata_cache.

    With `MCR_DATA_DIR` absent this returns exactly the previous repo-root path,
    so production behaviour and every default path are unchanged.
    """
    return Path(os.environ.get("MCR_DATA_DIR") or _REPO_DATA_DIR)


def registry_file() -> Path:
    return data_dir() / "portfolios.json"


def portfolios_dir() -> Path:
    """The per-desk directory root. NOT created here — creation belongs to the
    write paths (`save_registry`, `create_portfolio`), so merely resolving a
    path, or reading a registry that does not exist, mints nothing."""
    return data_dir() / "portfolios"

# ─── Universe Presets ─────────────────────────────────────────────────────────
UNIVERSE_PRESETS = {
    "microcap": {
        "label": "Micro-Cap ($50M–$300M)",
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^RUT",
        "fallback_benchmark": "IWM",
        "discovery_filters": {
            "min_market_cap_m": 50,
            "max_market_cap_m": 2000,
            "min_avg_volume": 100000,
            "min_price": 2.0,
            "max_price": 500.0,
        },
        "etf_sources": ["IWM", "IJR", "VB"],
    },
    "smallcap": {
        "label": "Small-Cap ($300M–$2B)",
        "default_stop_loss_pct": 7.0,
        "risk_per_trade_pct": 8.0,
        "max_position_pct": 12.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^RUT",
        "fallback_benchmark": "IWM",
        "discovery_filters": {
            "min_market_cap_m": 300,
            "max_market_cap_m": 5000,
            "min_avg_volume": 200000,
            "min_price": 5.0,
            "max_price": 500.0,
        },
        "etf_sources": ["IWM", "IJR", "VB"],
        "exchange_listings_enabled": True,
        "extended_max": 6000,
        "total_watchlist_slots": 300,
    },
    "midcap": {
        "label": "Mid-Cap ($2B–$10B)",
        "default_stop_loss_pct": 6.0,
        "risk_per_trade_pct": 7.0,
        "max_position_pct": 10.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^MID",
        "fallback_benchmark": "MDY",
        "discovery_filters": {
            "min_market_cap_m": 2000,
            "max_market_cap_m": 15000,
            "min_avg_volume": 300000,
            "min_price": 10.0,
            "max_price": 1000.0,
        },
        "etf_sources": ["IJH", "VO", "MDY"],
        "exchange_listings_enabled": True,
        "extended_max": 6000,
        "total_watchlist_slots": 300,
    },
    "largecap": {
        "label": "Large-Cap ($10B+)",
        "default_stop_loss_pct": 5.0,
        "risk_per_trade_pct": 6.0,
        "max_position_pct": 10.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^GSPC",
        "fallback_benchmark": "SPY",
        "discovery_filters": {
            "min_market_cap_m": 10000,
            "max_market_cap_m": 999999,
            "min_avg_volume": 500000,
            "min_price": 20.0,
            "max_price": 5000.0,
        },
        "etf_sources": ["SPY", "IVV", "VOO"],
        "exchange_listings_enabled": True,
        "extended_max": 6000,
        "total_watchlist_slots": 300,
    },
    "allcap": {
        "label": "All-Cap (Everything)",
        "default_stop_loss_pct": 7.0,
        "risk_per_trade_pct": 8.0,
        "max_position_pct": 12.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^GSPC",
        "fallback_benchmark": "SPY",
        "discovery_filters": {
            "min_market_cap_m": 50,
            "max_market_cap_m": 999999,
            "min_avg_volume": 100000,
            "min_price": 2.0,
            "max_price": 5000.0,
        },
        "etf_sources": [],  # Uses all DEFAULT_ETFS — no restriction
        "exchange_listings_enabled": True,
        "extended_max": 6000,
        "total_watchlist_slots": 300,
    },
    "custom": {
        "label": "Custom Universe",
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "benchmark_symbol": "^RUT",
        "fallback_benchmark": "IWM",
        "discovery_filters": {
            "min_market_cap_m": 300,
            "max_market_cap_m": 50000,
            "min_avg_volume": 200000,
            "min_price": 5.0,
            "max_price": 1000.0,
        },
        "etf_sources": ["IWM", "IJR", "VB"],
    },
}

# ─── Sector ETF Map ──────────────────────────────────────────────────────────
# Maps GICS sectors to ETF tickers used as data sources for stock discovery.
# We never buy ETFs — these are used to find individual stocks.
SECTOR_ETF_MAP = {
    "Technology": ["XLK", "SOXX"],
    "Communication": ["XLC"],
    "Healthcare": ["XLV", "XBI"],
    "Financials": ["XLF"],
    "Consumer Discretionary": ["XLY"],
    "Consumer Staples": ["XLP"],
    "Industrials": ["XLI"],
    "Energy": ["XLE", "XOP"],
    "Materials": ["XLB"],
    "Utilities": ["XLU"],
    "Real Estate": ["XLRE"],
}

ALL_SECTORS = list(SECTOR_ETF_MAP.keys())

# ─── Trading Style Presets ────────────────────────────────────────────────────
TRADING_STYLES = {
    "aggressive_momentum": {
        "label": "Aggressive Momentum",
        "description": "High momentum + relative strength, tight stops, larger positions",
        "scoring_weights": {
            "price_momentum": 0.40,
            "earnings_growth": 0.10,
            "quality": 0.05,
            "volume": 0.15,
            "volatility": 0.10,
            "value_timing": 0.20,
        },
        "default_stop_loss_pct": 5.0,
        "risk_per_trade_pct": 5.0,
        "max_position_pct": 10.0,
        "trailing_stop_trigger_pct": 8.0,
        "trailing_stop_distance_pct": 5.0,
        "scan_types": {
            "momentum_breakouts": True,
            "oversold_bounces": False,
            "sector_leaders": True,
            "volume_anomalies": True,
        },
    },
    "balanced": {
        "label": "Balanced",
        "description": "Even factor weights, moderate risk, all scan types",
        "scoring_weights": {
            "price_momentum": 0.25,
            "earnings_growth": 0.15,
            "quality": 0.15,
            "volume": 0.10,
            "volatility": 0.15,
            "value_timing": 0.20,
        },
        "default_stop_loss_pct": 7.0,
        "risk_per_trade_pct": 3.0,
        "max_position_pct": 8.0,
        "trailing_stop_trigger_pct": 12.0,
        "trailing_stop_distance_pct": 7.0,
        "scan_types": {
            "momentum_breakouts": True,
            "oversold_bounces": True,
            "sector_leaders": True,
            "volume_anomalies": True,
        },
    },
    "conservative_value": {
        "label": "Conservative Value",
        "description": "Low volatility preference, wide stops, smaller positions",
        "scoring_weights": {
            "price_momentum": 0.10,
            "earnings_growth": 0.15,
            "quality": 0.25,
            "volume": 0.10,
            "volatility": 0.20,
            "value_timing": 0.20,
        },
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 2.0,
        "max_position_pct": 6.0,
        "trailing_stop_trigger_pct": 15.0,
        "trailing_stop_distance_pct": 8.0,
        "scan_types": {
            "momentum_breakouts": False,
            "oversold_bounces": True,
            "sector_leaders": True,
            "volume_anomalies": False,
        },
    },
    "mean_reversion": {
        "label": "Mean Reversion",
        "description": "Buy dips in quality stocks, oversold bounces, moderate risk",
        "scoring_weights": {
            "price_momentum": 0.10,
            "earnings_growth": 0.10,
            "quality": 0.15,
            "volume": 0.15,
            "volatility": 0.10,
            "value_timing": 0.40,
        },
        "default_stop_loss_pct": 6.0,
        "risk_per_trade_pct": 3.0,
        "max_position_pct": 8.0,
        "trailing_stop_trigger_pct": 10.0,
        "trailing_stop_distance_pct": 6.0,
        "scan_types": {
            "momentum_breakouts": False,
            "oversold_bounces": True,
            "sector_leaders": False,
            "volume_anomalies": True,
        },
    },
}


# ─── Data Classes ─────────────────────────────────────────────────────────────
VALID_STATUSES = ("active", "incubating", "paused", "retired")
REGISTRY_SCHEMA_VERSION = 2
ALLOWED_TRANSITIONS = {
    "active": {"paused", "retired"},
    "incubating": {"active", "retired"},
    "paused": {"active", "retired"},
    "retired": set(),
}


class RegistryError(RuntimeError):
    """The lifecycle registry is missing, malformed, or internally invalid."""


def _legacy_status(meta: dict) -> str:
    """Read pre-v2 entries without letting legacy booleans remain authoritative."""
    status = meta.get("status")
    if status is None:
        status = "active" if meta.get("active", True) else "paused"
    status = str(status).lower()
    if status not in VALID_STATUSES:
        raise RegistryError(
            f"invalid portfolio status {status!r}; expected one of {VALID_STATUSES}"
        )
    return status


@dataclass
class PortfolioMeta:
    id: str
    name: str
    universe: str
    created: str
    starting_capital: float
    status: str = "active"
    exclude_from_aggregates: bool = False
    # API fields. These are always derived from `status`; they are never stored
    # in portfolios.json and cannot become a second source of lifecycle truth.
    in_rotation: bool = field(init=False)
    can_execute: bool = field(init=False)
    counts_toward_aggregates: bool = field(init=False)

    def __post_init__(self) -> None:
        if self.status not in VALID_STATUSES:
            raise RegistryError(
                f"invalid portfolio status {self.status!r}; expected one of {VALID_STATUSES}"
            )
        self._stored_exclude_from_aggregates = self.exclude_from_aggregates
        self.in_rotation = self.status in ("active", "incubating")
        self.can_execute = self.status == "active"
        self.counts_toward_aggregates = (
            self.status == "active" and not self._stored_exclude_from_aggregates
        )
        # Preserve the long-standing API meaning: this is the effective
        # exclusion, including lifecycle-derived exclusion. The stored opt-out
        # remains private and is what round-trips to portfolios.json.
        self.exclude_from_aggregates = not self.counts_toward_aggregates
    def to_registry_dict(self) -> dict:
        """Persistent representation: lifecycle source fields only."""
        return {
            "id": self.id,
            "name": self.name,
            "universe": self.universe,
            "created": self.created,
            "starting_capital": self.starting_capital,
            "status": self.status,
            "exclude_from_aggregates": self._stored_exclude_from_aggregates,
        }


# ─── Registry I/O ─────────────────────────────────────────────────────────────
def load_registry(*, strict: bool = False) -> dict:
    """Load the registry.

    Read-only/display callers may use the historical empty fallback. Any path
    that can analyze, execute, or mutate state must request ``strict=True`` so
    a missing or corrupt registry fails closed instead of silently treating a
    desk as active.
    """
    path = registry_file()
    if not path.exists():
        if strict:
            raise RegistryError(f"portfolio registry is missing: {path}")
        return {"default_portfolio": None, "portfolios": {}}
    try:
        with open(path) as f:
            registry = json.load(f)
        if not isinstance(registry, dict) or not isinstance(
                registry.get("portfolios"), dict):
            raise RegistryError("portfolio registry must contain a portfolios object")
        return registry
    except RegistryError:
        raise
    except Exception as e:
        if strict:
            raise RegistryError(f"failed to load portfolio registry: {e}") from e
        print(f"Warning: failed to load registry: {e}")
        return {"default_portfolio": None, "portfolios": {}}


def save_registry(registry: dict) -> None:
    """Save the portfolio registry to disk, creating parent dirs if needed.

    Canonical format is `json.dumps(..., indent=2)` plus exactly ONE trailing
    newline — byte-for-byte what the committed file holds. `json.dump` emits
    no trailing newline, so every save used to strip it and leave the tracked
    registry permanently dirty in `git status`: one byte of churn on a file
    written by the test suite, the API, and portfolio_factory alike. Do NOT
    add `sort_keys=True` here — the committed file is in insertion order and
    sorting would rewrite the whole thing.

    The path is resolved per call, so a save follows whatever root is current
    rather than the one that happened to be in effect at import.
    """
    registry["schema_version"] = REGISTRY_SCHEMA_VERSION
    path = registry_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(registry, indent=2) + "\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _meta_from_record(portfolio_id: str, meta: dict) -> PortfolioMeta:
    if not isinstance(meta, dict):
        raise RegistryError(f"registry entry for {portfolio_id!r} is not an object")
    return PortfolioMeta(
        id=portfolio_id,
        name=meta.get("name", portfolio_id),
        universe=meta.get("universe", "microcap"),
        created=meta.get("created", ""),
        starting_capital=float(meta.get("starting_capital", 50000.0)),
        status=_legacy_status(meta),
        exclude_from_aggregates=bool(meta.get("exclude_from_aggregates", False)),
    )


def get_portfolio_meta(portfolio_id: str) -> PortfolioMeta:
    """Return validated metadata for a state-affecting caller (fail closed)."""
    registry = load_registry(strict=True)
    meta = registry["portfolios"].get(portfolio_id)
    if meta is None:
        raise RegistryError(f"portfolio {portfolio_id!r} is not registered")
    return _meta_from_record(portfolio_id, meta)


def get_portfolio_status(portfolio_id: str) -> str:
    return get_portfolio_meta(portfolio_id).status


def is_rotation_member(portfolio_id: str) -> bool:
    return get_portfolio_meta(portfolio_id).in_rotation


def can_execute(portfolio_id: str) -> bool:
    return get_portfolio_meta(portfolio_id).can_execute


def counts_toward_aggregates(portfolio_id: str) -> bool:
    return get_portfolio_meta(portfolio_id).counts_toward_aggregates


def set_portfolio_status(portfolio_id: str, status: str) -> tuple[str, PortfolioMeta]:
    """Atomically persist the canonical lifecycle status in the registry."""
    if status not in VALID_STATUSES:
        raise RegistryError(f"invalid status {status!r}; expected one of {VALID_STATUSES}")
    registry = load_registry(strict=True)
    record = registry["portfolios"].get(portfolio_id)
    if record is None:
        raise RegistryError(f"portfolio {portfolio_id!r} is not registered")
    previous = _legacy_status(record)
    if status != previous and status not in ALLOWED_TRANSITIONS[previous]:
        raise RegistryError(f"cannot transition portfolio from {previous} to {status}")
    record.pop("active", None)
    record["status"] = status
    meta = _meta_from_record(portfolio_id, record)
    registry["portfolios"][portfolio_id] = meta.to_registry_dict()
    if status in ("paused", "retired") and registry.get("default_portfolio") == portfolio_id:
        registry["default_portfolio"] = next(
            (pid for pid, raw in registry["portfolios"].items()
             if pid != portfolio_id and _legacy_status(raw) in ("active", "incubating")),
            None,
        )
    elif status in ("active", "incubating") and registry.get("default_portfolio") is None:
        registry["default_portfolio"] = portfolio_id
    save_registry(registry)
    return previous, meta


def remove_portfolio_record(portfolio_id: str) -> PortfolioMeta:
    """Atomically drop a portfolio from the registry; the caller owns its files."""
    registry = load_registry(strict=True)
    record = registry["portfolios"].pop(portfolio_id, None)
    if record is None:
        raise RegistryError(f"portfolio {portfolio_id!r} is not registered")
    if registry.get("default_portfolio") == portfolio_id:
        registry["default_portfolio"] = next(
            (pid for pid, raw in registry["portfolios"].items()
             if _legacy_status(raw) in ("active", "incubating")),
            None,
        )
    save_registry(registry)
    return _meta_from_record(portfolio_id, record)


def list_portfolios(active_only: bool = True) -> list[PortfolioMeta]:
    """List all portfolios, optionally filtering to active only."""
    registry = load_registry()
    result = []
    for pid, meta in registry.get("portfolios", {}).items():
        pm = _meta_from_record(pid, meta)
        if active_only and not pm.in_rotation:
            continue
        result.append(pm)
    return result


def get_default_portfolio_id() -> Optional[str]:
    """Get the default portfolio ID, or None if not set."""
    registry = load_registry()
    return registry.get("default_portfolio")


def get_portfolio_dir(portfolio_id: str) -> Path:
    """Get the data directory for a specific portfolio.

    Resolved per call, so `create_portfolio` (its only in-module caller) cannot
    mint a desk directory in a root the caller has since moved away from.
    """
    return portfolios_dir() / portfolio_id


def _save_curated_universe(portfolio_dir: Path, curated_tickers: list):
    """Save AI-curated tickers as the portfolio's curated universe file.

    Groups creation seeds by sector into tier_1_core format matching the
    structure of data/curated_universe.json. These seed the scan universe; they
    do not bypass liquidity, price, metadata, or score filters and are not
    guaranteed to survive onto the watchlist.
    """
    if not curated_tickers:
        return

    sectors = {}
    for entry in curated_tickers:
        sector = entry.get("sector", "Unknown") or "Unknown"
        if sector not in sectors:
            sectors[sector] = {"tier_1_core": [], "tier_2_extended": []}
        ticker = entry.get("ticker", "").upper().strip()
        if ticker:
            sectors[sector]["tier_1_core"].append(ticker)

    curated_path = portfolio_dir / "curated_universe.json"
    with open(curated_path, "w") as f:
        json.dump(sectors, f, indent=2)


def create_portfolio(
    portfolio_id: str,
    name: str,
    universe: str,
    starting_capital: float,
    sectors: list[str] = None,
    trading_style: str = None,
    ai_config: dict = None,
    sector_weights: dict = None,
    ai_driven: bool = False,
    strategy_dna: str = None,
    initial_status: str = "active",
) -> PortfolioMeta:
    """Create a new portfolio: directory, config, and registry entry.

    Clones the current data/config.json and applies:
    1. Universe preset overrides (cap size)
    2. Trading style overrides (scoring weights, risk params, scan types)
    3. Sector focus (ETF sources, sector filter)
    4. AI-generated config overrides (if provided)
    """
    if universe not in UNIVERSE_PRESETS:
        raise ValueError(
            f"Unknown universe '{universe}'. "
            f"Valid options: {', '.join(UNIVERSE_PRESETS.keys())}"
        )
    if initial_status not in ("active", "incubating"):
        raise ValueError("new portfolios must start active or incubating")

    # Validate before writing any desk files. A corrupt existing registry must
    # never be treated as an empty fleet and overwritten by a create request.
    registry = load_registry(strict=registry_file().exists())
    if portfolio_id in registry.get("portfolios", {}):
        raise ValueError(f"Portfolio '{portfolio_id}' already exists in registry")

    portfolio_dir = get_portfolio_dir(portfolio_id)
    portfolio_dir.mkdir(parents=True, exist_ok=True)

    # Clone base config
    base_config_file = Path(__file__).parent.parent / "data" / "config.json"
    if base_config_file.exists():
        with open(base_config_file) as f:
            config = json.load(f)
    else:
        config = {}

    # Fleet-owned switches describe one shared resource/job and cannot be a
    # desk preference. Cloning this into every newborn config made the new desk
    # falsely claim ownership of the global fundamentals catch-up process.
    config.pop("fundamentals_catchup", None)

    # The template (data/config.json) still carries settings nothing reads. A new
    # desk starts without them. On the server the template is a separate file
    # under /var/lib/mcr/data, so this must not depend on the template itself.
    config = strip_ignored_keys(config)

    # --- Layer 1: Universe preset (cap size) ---
    preset = UNIVERSE_PRESETS[universe]
    config["starting_capital"] = starting_capital
    config["default_stop_loss_pct"] = preset["default_stop_loss_pct"]
    config["risk_per_trade_pct"] = preset["risk_per_trade_pct"]
    config["max_position_pct"] = preset["max_position_pct"]
    config["benchmark_symbol"] = preset["benchmark_symbol"]
    config["fallback_benchmark"] = preset["fallback_benchmark"]

    if "scoring" not in config:
        config["scoring"] = {}
    config["scoring"]["default_weights"] = dict(preset["scoring_weights"])

    if "discovery" not in config:
        config["discovery"] = {}
    config["discovery"]["filters"] = dict(preset["discovery_filters"])

    if "universe" not in config:
        config["universe"] = {}
    if "sources" not in config["universe"]:
        config["universe"]["sources"] = {}
    if "etf_holdings" not in config["universe"]["sources"]:
        config["universe"]["sources"]["etf_holdings"] = {}
    config["universe"]["sources"]["etf_holdings"]["etfs"] = list(preset["etf_sources"])
    config["universe"]["filters"] = dict(preset["discovery_filters"])

    # Exchange listings: enabled for smallcap/midcap/largecap/allcap, off for microcap
    if "exchange_listings" not in config["universe"]["sources"]:
        config["universe"]["sources"]["exchange_listings"] = {}
    config["universe"]["sources"]["exchange_listings"]["enabled"] = preset.get("exchange_listings_enabled", False)

    # Extended tier size: larger for exchange-listing-enabled portfolios
    if "tiers" not in config["universe"]:
        config["universe"]["tiers"] = {}
    if "extended" not in config["universe"]["tiers"]:
        config["universe"]["tiers"]["extended"] = {}
    config["universe"]["tiers"]["extended"]["max_tickers"] = preset.get("extended_max", 1000)

    # --- Layer 2: Trading style overrides ---
    if trading_style and trading_style in TRADING_STYLES:
        style = TRADING_STYLES[trading_style]
        config["scoring"]["default_weights"] = dict(style["scoring_weights"])
        config["default_stop_loss_pct"] = style["default_stop_loss_pct"]
        config["risk_per_trade_pct"] = style["risk_per_trade_pct"]
        config["max_position_pct"] = style["max_position_pct"]
        config["discovery"]["scan_types"] = dict(style["scan_types"])

        # Apply trailing stop settings
        if "enhanced_trading" not in config:
            config["enhanced_trading"] = {}
        if "layer1" not in config["enhanced_trading"]:
            config["enhanced_trading"]["layer1"] = {}
        config["enhanced_trading"]["layer1"]["trailing_stop_trigger_pct"] = style["trailing_stop_trigger_pct"]
        config["enhanced_trading"]["layer1"]["trailing_stop_distance_pct"] = style["trailing_stop_distance_pct"]


    # --- Layer 3: Sector focus ---
    if sectors and len(sectors) < len(ALL_SECTORS):
        # Build ETF sources from selected sectors + cap-size base ETF
        sector_etfs = []
        for sector in sectors:
            sector_etfs.extend(SECTOR_ETF_MAP.get(sector, []))
        # Keep first cap-size ETF for breadth
        base_etf = preset["etf_sources"][0] if preset["etf_sources"] else None
        if base_etf and base_etf not in sector_etfs:
            sector_etfs.insert(0, base_etf)
        # Deduplicate while preserving order
        seen = set()
        unique_etfs = []
        for etf in sector_etfs:
            if etf not in seen:
                seen.add(etf)
                unique_etfs.append(etf)
        config["universe"]["sources"]["etf_holdings"]["etfs"] = unique_etfs
        config["discovery"]["sector_filter"] = list(sectors)
    else:
        # "All" sectors — no filter
        config["discovery"].pop("sector_filter", None)

    # --- Sector watchlist config ---
    if "watchlist" not in config["discovery"]:
        config["discovery"]["watchlist"] = {}
    config["discovery"]["watchlist"]["total_watchlist_slots"] = preset.get(
        "total_watchlist_slots", config["discovery"].get("watchlist", {}).get("max_tickers", 250)
    )
    if sector_weights:
        config["discovery"]["watchlist"]["sector_weights"] = dict(sector_weights)
        # Ensure sector_filter is set from sector_weights keys when sectors param not provided
        if not sectors:
            config["discovery"]["sector_filter"] = list(sector_weights.keys())
    else:
        config["discovery"]["watchlist"].pop("sector_weights", None)

    # --- Layer 4: AI-generated overrides ---
    if ai_config:
        if "scoring_weights" in ai_config:
            from stock_scorer import StockScorer
            config["scoring"]["default_weights"] = StockScorer._migrate_weight_keys(ai_config["scoring_weights"])
        if "stop_loss_pct" in ai_config:
            config["default_stop_loss_pct"] = ai_config["stop_loss_pct"]
        if "take_profit_pct" in ai_config:
            config["default_take_profit_pct"] = ai_config["take_profit_pct"]
        if "risk_per_trade_pct" in ai_config:
            config["risk_per_trade_pct"] = ai_config["risk_per_trade_pct"]
        if "max_position_pct" in ai_config:
            config["max_position_pct"] = ai_config["max_position_pct"]
        if "max_positions" in ai_config:
            config["max_positions"] = ai_config["max_positions"]
        if "scan_types" in ai_config:
            config["discovery"]["scan_types"] = ai_config["scan_types"]
        if "sectors" in ai_config:
            sector_etfs = []
            for sector in ai_config["sectors"]:
                sector_etfs.extend(SECTOR_ETF_MAP.get(sector, []))
            base_etf = preset["etf_sources"][0] if preset["etf_sources"] else None
            if base_etf and base_etf not in sector_etfs:
                sector_etfs.insert(0, base_etf)
            config["universe"]["sources"]["etf_holdings"]["etfs"] = list(dict.fromkeys(sector_etfs))
            config["discovery"]["sector_filter"] = ai_config["sectors"]
        if "sector_weights" in ai_config:
            if "watchlist" not in config["discovery"]:
                config["discovery"]["watchlist"] = {}
            config["discovery"]["watchlist"]["sector_weights"] = ai_config["sector_weights"]
            # Ensure sector_filter is set from sector_weights keys when not already set via sectors
            if "sector_filter" not in config["discovery"]:
                config["discovery"]["sector_filter"] = list(ai_config["sector_weights"].keys())
        if "etf_sources" in ai_config:
            existing = config["universe"]["sources"]["etf_holdings"]["etfs"]
            for etf in ai_config["etf_sources"]:
                if etf not in existing:
                    existing.append(etf)
        if "reentry_guard" in ai_config:
            if "enhanced_trading" not in config:
                config["enhanced_trading"] = {}
            config["enhanced_trading"]["reentry_guard"] = {
                "enabled": True,
                "lookback_days": int(
                    ai_config["reentry_guard"].get("lookback_days", 30)
                ),
                "meaningful_change_threshold_pts": float(
                    ai_config["reentry_guard"].get("meaningful_change_threshold_pts", 10)
                ),
            }
        if "screener" in ai_config:
            config["universe"]["sources"]["screener"] = dict(ai_config["screener"])
        if "ai_refinement" in ai_config:
            config["universe"]["sources"]["ai_refinement"] = dict(ai_config["ai_refinement"])

    # An empty ETF list means "no restriction" to ETFHoldingsProvider: it falls
    # back to ALL DEFAULT_ETFS, quietly adding hundreds of broad-market names a
    # narrow mandate never asked for (AI Frontier got 414 on its first scan).
    # A newborn desk with nothing assembled therefore turns the source off
    # rather than inheriting the template's enabled=true. Desks that already
    # exist keep whatever they saved; the provider's semantics are unchanged.
    etf_source = config["universe"]["sources"]["etf_holdings"]
    if not etf_source.get("etfs"):
        etf_source["enabled"] = False

    # Store strategy metadata
    created_via = "ai_driven" if ai_driven else ("ai" if ai_config else "wizard")
    config["strategy"] = {
        "name": (TRADING_STYLES[trading_style]["label"] if trading_style and trading_style in TRADING_STYLES
                 else ai_config.get("strategy_name", "Custom") if ai_config else "Default"),
        "sectors": sectors or [],
        "trading_style": trading_style or (ai_config.get("trading_style") if ai_config else None),
        "created_via": created_via,
        "ai_prompt": ai_config.get("prompt") if ai_config else None,
        "ai_rationale": ai_config.get("rationale") if ai_config else None,
    }

    # AI-driven mode: store flag, strategy DNA, harden defaults
    if ai_driven:
        config["ai_driven"] = True
        if strategy_dna:
            config["strategy_dna"] = strategy_dna
        # Hardened scan defaults — prevent timeout issues
        config["universe"]["tiers"]["extended"]["max_tickers"] = 3000
        config["universe"]["tiers"]["extended"]["scan_frequency"] = "rotating_3day"
        config["universe"]["sources"]["exchange_listings"]["enabled"] = False
        # Larger watchlist gives Claude more candidates to reason across
        config.setdefault("discovery", {}).setdefault("watchlist", {})
        config["discovery"]["watchlist"]["total_watchlist_slots"] = 500
        # Enforce max_positions cap on AI proposals from creation onward.
        # Existing portfolios don't set this and keep their pre-2026-05-06
        # behavior (Claude's max_positions in the prompt is advisory only).
        # New portfolios opt in by default; cap is enforced in
        # ai_allocator._validate_allocation when this flag is true.
        config["enforce_max_positions"] = True
        # The V4 contract uses null only for an explicitly unbounded, disabled
        # count rail.  A newborn AI desk is count-capped from creation, before
        # portfolio_factory can replace this default with its interview result.
        if config.get("max_positions") in (None, 999):
            config["max_positions"] = 12

    # Finalize the V4 risk contract. risk_per_trade_pct remains the legacy
    # target-allocation input; loss-at-stop is a separate explicit declaration.
    from portfolio_config import CONFIG_SCHEMA_VERSION, atomic_write_config
    config["schema_version"] = CONFIG_SCHEMA_VERSION
    config["risk_per_trade_basis"] = "target_allocation_pct"
    if ai_config and "max_loss_at_stop_pct" in ai_config:
        config["max_loss_at_stop_pct"] = ai_config["max_loss_at_stop_pct"]
        config["max_loss_at_stop_source"] = "explicit"
    else:
        config["max_loss_at_stop_pct"] = round(
            float(config["risk_per_trade_pct"])
            * float(config["default_stop_loss_pct"]) / 100.0,
            4,
        )
        config["max_loss_at_stop_source"] = "derived_legacy_allocation_x_stop"
    _constraint_status = config.setdefault("constraint_enforcement", {})
    _constraint_status["max_position_pct"] = "hard"
    _constraint_status["max_positions"] = (
        "hard" if config.get("enforce_max_positions") else "disabled"
    )
    config["max_invested_pct"] = 100.0
    config["min_cash_pct"] = 0.0
    _constraint_status["max_loss_at_stop_pct"] = "hard"
    _constraint_status["max_invested_pct"] = "hard"
    _constraint_status["min_cash_pct"] = "hard"
    _constraint_status.setdefault("sector_limit_pct", "disabled")
    _constraint_status.setdefault("top3_limit_pct", "disabled")
    # Review phase 6 protective-sell switches: written explicitly off so a new
    # desk's file shows them; a fork keeps its parent's choice.
    from portfolio_config import PROTECTIVE_SELL_SWITCHES
    _execution = config.setdefault("execution", {})
    for _switch in PROTECTIVE_SELL_SWITCHES:
        _execution.setdefault(_switch, False)
    _constraint_status["evidence_mode"] = "observe"

    # Write config
    config_path = portfolio_dir / "config.json"
    atomic_write_config(config_path, config, migrate=True)

    # Save AI-curated universe if provided
    if ai_config and ai_config.get("curated_tickers"):
        _save_curated_universe(portfolio_dir, ai_config["curated_tickers"])

    # Register
    meta = PortfolioMeta(
        id=portfolio_id,
        name=name,
        universe=universe,
        created=datetime.now().isoformat(timespec="seconds"),
        starting_capital=starting_capital,
        status=initial_status,
    )
    registry["portfolios"][portfolio_id] = meta.to_registry_dict()
    if registry.get("default_portfolio") is None:
        registry["default_portfolio"] = portfolio_id
    save_registry(registry)

    return meta


def rename_portfolio(portfolio_id: str, new_name: str) -> None:
    """Update the display name for a portfolio in the registry."""
    registry = load_registry(strict=True)
    portfolios = registry.get("portfolios", {})
    if portfolio_id not in portfolios:
        raise ValueError(f"Portfolio '{portfolio_id}' not found in registry")
    portfolios[portfolio_id]["name"] = new_name
    save_registry(registry)


def archive_portfolio(portfolio_id: str) -> None:
    """Backward-compatible alias for explicit retirement."""
    set_portfolio_status(portfolio_id, "retired")


if __name__ == "__main__":
    # Show current registry status
    portfolios = list_portfolios(active_only=False)
    if not portfolios:
        print("No portfolios registered yet.")
    else:
        default_id = get_default_portfolio_id()
        for p in portfolios:
            marker = " (default)" if p.id == default_id else ""
            print(f"  {p.id}: {p.name} [{p.universe}] ${p.starting_capital:,.0f} — {p.status}{marker}")
