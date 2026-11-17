#!/usr/bin/env python3
"""
Market Regime Detection for MicroCapRebuilder.

Detects market regime based on benchmark position relative to moving averages:
- BULL: Benchmark above both 50-day and 200-day SMA
- BEAR: Benchmark below both 50-day and 200-day SMA
- SIDEWAYS: Mixed signals (above one, below the other)

The label is recorded on trades and drives the regime stop only in
``regime.stop_mode: by_label``. What the PM sees by default is the Trend and
Risk-weather view in ``market_trend.py`` (``regime.pm_view``). Nothing blocks
buys or sizes positions by the label.

Usage:
    from market_regime import get_market_regime, MarketRegime
    regime = get_market_regime(benchmark_symbol="^GSPC")
"""

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

import pandas as pd
from price_layer import daily_bars

# ─── Paths ────────────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent.parent / "data"
CONFIG_FILE = DATA_DIR / "config.json"


class MarketRegime(Enum):
    """Market regime classification."""
    BULL = "BULL"
    BEAR = "BEAR"
    SIDEWAYS = "SIDEWAYS"
    UNKNOWN = "UNKNOWN"


@dataclass
class RegimeAnalysis:
    """Detailed regime analysis data."""
    regime: MarketRegime
    benchmark_symbol: str
    current_price: float
    sma_50: float
    sma_200: float
    above_50: bool
    above_200: bool
    regime_strength: str  # "strong", "weak"
    sma_200_gap_pct: float = 0.0   # (price - sma_200) / sma_200 * 100, signed
    recent_return_20d: float = 0.0  # benchmark % return over last 20 trading days


def load_config() -> dict:
    """Load configuration."""
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return json.load(f)
    return {
        "benchmark_symbol": "^RUT",
        "fallback_benchmark": "IWM",
    }


def fetch_benchmark_data(symbol: str, period: str = "1y") -> Optional[pd.DataFrame]:
    """Fetch benchmark historical data."""
    try:
        df = daily_bars(symbol, period=period, progress=False, auto_adjust=True)
        if df.empty:
            return None
        return df
    except Exception as e:
        print(f"Warning: benchmark data fetch failed for {symbol}: {e}")
        return None


def analyze_regime(df: pd.DataFrame, symbol: str) -> RegimeAnalysis:
    """
    Analyze market regime from price data.

    Args:
        df: DataFrame with price data (needs 200+ days ideally)
        symbol: Benchmark symbol name

    Returns:
        RegimeAnalysis with detailed breakdown
    """
    if df is None or len(df) < 50:
        return RegimeAnalysis(
            regime=MarketRegime.UNKNOWN,
            benchmark_symbol=symbol,
            current_price=0,
            sma_50=0,
            sma_200=0,
            above_50=False,
            above_200=False,
            regime_strength="unknown",
        )

    # Handle multi-level columns from yfinance
    from portfolio_state import flatten_yf_close
    close_col = flatten_yf_close(df)

    current_price = float(close_col.iloc[-1])
    sma_50 = float(close_col.iloc[-50:].mean())

    # Use available data for 200 SMA, or fall back to what we have
    if len(df) >= 200:
        sma_200 = float(close_col.iloc[-200:].mean())
    else:
        sma_200 = float(close_col.mean())  # Use all available data

    # Require 3 consecutive closes on the same side of each MA to avoid
    # whipsawing when price oscillates around the moving average.
    recent_3 = close_col.iloc[-3:] if len(close_col) >= 3 else close_col
    above_50 = bool((recent_3 > sma_50).all())
    above_200 = bool((recent_3 > sma_200).all())
    below_50 = bool((recent_3 < sma_50).all())
    below_200 = bool((recent_3 < sma_200).all())

    # Determine regime
    if above_50 and above_200:
        regime = MarketRegime.BULL
        distance_50 = (current_price - sma_50) / sma_50
        distance_200 = (current_price - sma_200) / sma_200
        strength = "strong" if distance_50 > 0.05 and distance_200 > 0.05 else "weak"
    elif below_50 and below_200:
        regime = MarketRegime.BEAR
        distance_50 = (sma_50 - current_price) / sma_50
        distance_200 = (sma_200 - current_price) / sma_200
        strength = "strong" if distance_50 > 0.05 and distance_200 > 0.05 else "weak"
    else:
        regime = MarketRegime.SIDEWAYS
        strength = "weak"

    # SMA 200 gap: signed percentage distance from 200d SMA
    sma_200_gap_pct = round((current_price - sma_200) / sma_200 * 100, 2) if sma_200 > 0 else 0.0

    # 20-day benchmark return
    if len(close_col) >= 21:
        price_20d_ago = float(close_col.iloc[-21])
        recent_return_20d = round((current_price - price_20d_ago) / price_20d_ago * 100, 2) if price_20d_ago > 0 else 0.0
    else:
        recent_return_20d = 0.0

    return RegimeAnalysis(
        regime=regime,
        benchmark_symbol=symbol,
        current_price=round(current_price, 2),
        sma_50=round(sma_50, 2),
        sma_200=round(sma_200, 2),
        above_50=above_50,
        above_200=above_200,
        regime_strength=strength,
        sma_200_gap_pct=sma_200_gap_pct,
        recent_return_20d=recent_return_20d,
    )


def get_market_regime(
    benchmark_symbol: str = None,
    fallback_benchmark: str = None,
) -> MarketRegime:
    """
    Get current market regime.

    Returns:
        MarketRegime enum value
    """
    analysis = get_regime_analysis(benchmark_symbol=benchmark_symbol,
                                   fallback_benchmark=fallback_benchmark)
    return analysis.regime


def get_regime_analysis(
    benchmark_symbol: str = None,
    fallback_benchmark: str = None,
) -> RegimeAnalysis:
    """
    Get detailed market regime analysis.

    Args:
        benchmark_symbol: Override benchmark (e.g. "^GSPC" for allcap portfolios).
                          Defaults to the global config value.
        fallback_benchmark: Override fallback ETF. Defaults to global config value.

    Returns:
        RegimeAnalysis with full breakdown
    """
    config = load_config()
    primary = benchmark_symbol or config["benchmark_symbol"]
    fallback = fallback_benchmark or config.get("fallback_benchmark", "IWM")

    # Try primary benchmark first
    for symbol in [primary, fallback]:
        df = fetch_benchmark_data(symbol, period="1y")
        if df is not None and not df.empty:
            return analyze_regime(df, symbol)

    # Return unknown if all benchmarks fail
    return RegimeAnalysis(
        regime=MarketRegime.UNKNOWN,
        benchmark_symbol="N/A",
        current_price=0,
        sma_50=0,
        sma_200=0,
        above_50=False,
        above_200=False,
        regime_strength="unknown",
    )


def regime_enabled(config: Optional[dict]) -> bool:
    """Whether the market regime affects this desk's decisions (default on).

    Off (``regime.enabled: false``) removes the regime stop and the PM's market
    regime block. The label is still calculated and recorded on trades, so a
    desk with it off can be compared with one that has it on.
    """
    return ((config or {}).get("regime") or {}).get("enabled") is not False


# ─── Per-desk regime switches (2026-11 redesign, both on by default) ─────────
PM_VIEW_TREND_WEATHER = "trend_weather"
PM_VIEW_CLASSIC = "classic"
PM_VIEWS = (PM_VIEW_TREND_WEATHER, PM_VIEW_CLASSIC)
STOP_MODE_FLAT = "flat"
STOP_MODE_BY_LABEL = "by_label"
STOP_MODES = (STOP_MODE_FLAT, STOP_MODE_BY_LABEL)

# Regime stop % below entry by label (by_label mode, and the flat value's source).
DEFAULT_REGIME_STOPS = {"BULL": 8.0, "SIDEWAYS": 7.0, "BEAR": 6.0}
DEFAULT_FLAT_STOP_PCT = 7.0


def _regime_block(config: Optional[dict]) -> dict:
    block = (config or {}).get("regime")
    return block if isinstance(block, dict) else {}


def pm_view(config: Optional[dict]) -> str:
    """What the PM is told about the market: ``trend_weather`` (default) or ``classic``."""
    value = _regime_block(config).get("pm_view")
    return value if value in PM_VIEWS else PM_VIEW_TREND_WEATHER


def stop_mode(config: Optional[dict]) -> str:
    """How the regime stop is set: ``flat`` (default) or ``by_label``."""
    value = _regime_block(config).get("stop_mode")
    return value if value in STOP_MODES else STOP_MODE_FLAT


def regime_stop_pct(config: Optional[dict], regime: MarketRegime) -> float:
    """The regime stop's distance below entry, in percent.

    ``by_label``: the desk's ``enhanced_trading.layer1.regime_stops`` for the
    label (8/7/6 when absent; 8 for a label it does not list, UNKNOWN included).
    ``flat``: one distance whatever the label, the desk's SIDEWAYS value (7%
    unless the desk set its own; MAX2's 5/5/5 stays 5%). Every desk read
    SIDEWAYS when this shipped, so flat keeps each live stop where it was.
    """
    layer1 = ((config or {}).get("enhanced_trading") or {}).get("layer1") or {}
    stops = layer1.get("regime_stops") or DEFAULT_REGIME_STOPS
    if stop_mode(config) == STOP_MODE_FLAT:
        return float(stops.get("SIDEWAYS", DEFAULT_FLAT_STOP_PCT))
    return float(stops.get(regime.value, 8.0))


def print_regime_report():
    """Print a formatted regime analysis report."""
    analysis = get_regime_analysis()

    emoji = {
        MarketRegime.BULL: "🐂",
        MarketRegime.BEAR: "🐻",
        MarketRegime.SIDEWAYS: "↔️",
        MarketRegime.UNKNOWN: "❓",
    }

    print("\n─── Market Regime Analysis ───\n")
    print(f"  Benchmark: {analysis.benchmark_symbol}")
    print(f"  Current:   ${analysis.current_price:,.2f}")
    print(f"  50-day SMA:  ${analysis.sma_50:,.2f} ({'above' if analysis.above_50 else 'below'})")
    print(f"  200-day SMA: ${analysis.sma_200:,.2f} ({'above' if analysis.above_200 else 'below'})")
    print(f"\n  Regime: {emoji.get(analysis.regime, '')} {analysis.regime.value} ({analysis.regime_strength})")
    print()


if __name__ == "__main__":
    print_regime_report()
