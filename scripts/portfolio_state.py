#!/usr/bin/env python3
"""
Portfolio State - Single source of truth for all portfolio data.

Consolidates cash calculation (12 places), config loading (30+ places),
regime detection (10+ places), and CSV reads/writes (60+) into one module.

Usage:
    from portfolio_state import load_portfolio_state, save_transaction, save_positions

    state = load_portfolio_state()
    print(f"Cash: ${state.cash:.2f}, Positions: {state.num_positions}")

    state = save_transaction(state, txn_dict)
    save_positions(state)
"""

import json
import math
import os
import tempfile
import time
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import pandas as pd
# Patch target: verify_system's price-failure check and tests patch
# portfolio_state.yf.download.
import yfinance as yf  # noqa: F401
from zoneinfo import ZoneInfo

from data_files import (
    load_config as _load_config_from_file,
    get_positions_file,
    get_transactions_file,
    get_daily_snapshots_file,
    get_watchlist_file,
)
from schema import (
    TRANSACTION_COLUMNS,
    POSITION_COLUMNS,
    POSITION_OPTIONAL_COLUMNS,
    DAILY_SNAPSHOT_COLUMNS,
    Action,
)
from market_regime import (
    MarketRegime,
    RegimeAnalysis,
    get_regime_analysis as _fetch_regime_analysis,
)


# ─── Regime Cache ────────────────────────────────────────────────────────────
# Keyed by benchmark symbol so different portfolios get the right regime.

_regime_cache: dict = {}  # benchmark_symbol -> (RegimeAnalysis, fetch_time)
_REGIME_CACHE_TTL = 3600  # 1 hour

# ─── Live Price Cache ─────────────────────────────────────────────────────────
# Short TTL cache for position prices so repeated state loads don't hammer the
# quote APIs. Keyed by (portfolio_id, session_status), so a last-close response
# cached at 03:59 can never leak into PRE_MARKET after 04:00.

_price_cache: dict = {}  # (portfolio_id, session) -> fetch tuple
_PRICE_CACHE_TTL = 60    # seconds

# A simulated off-session fill may fall back only to an actually observed
# one-minute market bar inside this window. Seven calendar days spans an
# ordinary weekend plus common US-market holiday closures while remaining
# finite and auditable. Daily bars, portfolio caches, and proposal prices are
# deliberately outside this contract.
LAST_OBSERVED_MAX_AGE_SECONDS = 7 * 24 * 60 * 60

from cache_layer import get_logger as _cl_get_logger
# Guarded OHLCV path — carries the mismatched-ticker check that raw
# yf.download lacks (see fetch_benchmark_value).
from yf_session import cached_download
_regime_log = _cl_get_logger("regime")
_price_log = _cl_get_logger("position_prices")

from logging_setup import get_logger as _get_diag_logger
_diag = _get_diag_logger(__name__)


def _fetch_current_prices(
    tickers: list,
    portfolio_id: str,
    bypass_cache: bool = False,
    crash_protection: bool = False,
) -> tuple[dict, list, dict, dict]:
    """
    Fetch current prices for a list of position tickers.

    Tries Public.com API first (real-time), falls back to yfinance.
    Results are cached per portfolio for _PRICE_CACHE_TTL seconds to avoid
    hammering the API on repeated state loads.

    ``crash_protection`` is the desk's crash-day protective-sell switch. In the
    regular session it lets a held position's fall to half its prior close or
    less through, when Public.com confirms the Yahoo price, so the stop check
    sees the crash. Other sessions have no second source and keep the filter.

    Returns:
        (price_cache, failures, prev_close_cache, today_close_cache)
    """
    global _price_cache

    if not tickers:
        return {}, [], {}, {}

    try:
        from data_freshness import market_status
        session_status = market_status()
    except Exception as e:
        session_status = "CLOSED"
        _diag.warning("market_status check failed — pricing as CLOSED: %s", e)

    now = time.time()
    cache_key = (portfolio_id, session_status)
    cached = _price_cache.get(cache_key)
    if not bypass_cache and cached:
        fetch_time, prices, failures, prev_closes, today_closes = cached
        age = now - fetch_time
        if age < _PRICE_CACHE_TTL:
            _price_log.hit(portfolio_id or "default", age, count=len(prices))
            return prices, failures, prev_closes, today_closes
        _price_log.miss(portfolio_id or "default", reason="ttl_expired", age_s=int(age))
    elif not bypass_cache:
        _price_log.miss(portfolio_id or "default", reason="absent")

    try:
        from public_quotes import fetch_live_quotes, is_configured as public_configured
        use_public = public_configured()
    except ImportError:
        use_public = False

    # 2026-07-05 stale-quote incident: outside the regular session Public.com served
    # weeks-old quotes (GNRC @ May prices, ATLC -42%) that corrupted 27
    # positions across 6 books via the dashboard's /state/refresh sweep.
    # A "real-time" source has no edge over yfinance's last close when the
    # market is closed — skip it entirely outside regular session.
    if session_status != "OPEN":
        use_public = False

    if session_status in {"PRE_MARKET", "AFTER_HOURS"}:
        # Display/analyze gets the same fresh extended quote used by execute.
        # Keep the daily close only as a display fallback for names with no
        # current quote, and report those names as failures so the decision
        # layer knows they are stale. Execute never permits that fallback.
        daily_prices, _, prev_closes, today_closes = fetch_prices_batch(tickers)
        extended, extended_failures, _ = fetch_extended_hours_prices(
            tickers, session_status=session_status,
        )
        prices = dict(daily_prices)
        prices.update(extended)
        failures = extended_failures
        if session_status == "PRE_MARKET":
            # Yesterday's regular close is the comparison baseline before the
            # open. Do not pretend it is the current price.
            prev_closes = dict(daily_prices)
            today_closes = {}
    elif use_public:
        pub_prices, pub_failures = fetch_live_quotes(tickers)
        # Always fetch yfinance for prev_closes (needed for day_change) and
        # cross-validate public.com prices — divergence >15% means bad data.
        yf_tickers = list(set(tickers) | set(pub_failures))
        crash_sink: dict = {}
        if crash_protection:
            yf_prices, yf_failures, prev_closes, today_closes = fetch_prices_batch(
                yf_tickers, crash_sink=crash_sink,
            )
        else:
            yf_prices, yf_failures, prev_closes, today_closes = fetch_prices_batch(yf_tickers)
        validated: dict = {}
        uncrossed: list = []
        for ticker, (crash_price, crash_prev) in crash_sink.items():
            pub = pub_prices.get(ticker)
            if ticker in tickers and crash_quote_confirmed(crash_price, pub):
                print(f"  [price] {ticker}: ${crash_price:.2f} is "
                      f"{crash_price / crash_prev:.2f}x prev_close ${crash_prev:.2f}, "
                      f"confirmed by public.com ${pub:.2f} — crash accepted")
                yf_prices[ticker] = crash_price
                prev_closes[ticker] = crash_prev
                yf_failures = [t for t in yf_failures if t != ticker]
        for ticker in tickers:
            pub = pub_prices.get(ticker)
            yf = yf_prices.get(ticker)
            if pub is not None and yf is not None and yf > 0:
                ratio = pub / yf
                if 0.85 <= ratio <= 1.15:
                    validated[ticker] = pub
                else:
                    print(f"  [price] {ticker}: public.com ${pub:.2f} vs yfinance ${yf:.2f} ({ratio:.2f}x) — using yfinance")
                    validated[ticker] = yf
            elif pub is not None:
                # No yfinance cross-check available. A lone Public.com quote is
                # exactly what poisoned the books on 2026-07-05 (stale ATLC $56
                # accepted unchecked) — treat as a failure, keep the old price.
                # Stale-by-a-day beats wrong-by-a-month; stale_alerts tracks it.
                print(f"  [price] {ticker}: public.com ${pub:.2f} has no yfinance cross-check — dropped")
                uncrossed.append(ticker)
            elif yf is not None:
                validated[ticker] = yf
        prices = validated
        failures = list(set(uncrossed) | set(yf_failures))
    else:
        prices, failures, prev_closes, today_closes = fetch_prices_batch(tickers)

    _price_cache[cache_key] = (now, prices, failures, prev_closes, today_closes)
    return prices, failures, prev_closes, today_closes


def _get_cached_regime_analysis(config: dict = None) -> RegimeAnalysis:
    """Get regime analysis with TTL-based per-benchmark caching."""
    cfg = config or {}
    benchmark = cfg.get("benchmark_symbol", "^RUT")
    fallback = cfg.get("fallback_benchmark", "IWM")

    now = time.time()
    cached = _regime_cache.get(benchmark)
    if cached is not None:
        age = now - cached[1]
        if age < _REGIME_CACHE_TTL:
            _regime_log.hit(benchmark, age)
            return cached[0]
        _regime_log.miss(benchmark, reason="ttl_expired", age_s=int(age))
    else:
        _regime_log.miss(benchmark, reason="absent")

    analysis = _fetch_regime_analysis(benchmark_symbol=benchmark,
                                      fallback_benchmark=fallback)
    _regime_cache[benchmark] = (analysis, now)
    _regime_log.write(benchmark)
    return analysis


def invalidate_regime_cache() -> None:
    """Force regime to be re-fetched on next load (all benchmarks)."""
    _regime_cache.clear()


# ─── Portfolio State ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PortfolioState:
    """Immutable snapshot of complete portfolio state."""
    cash: float
    positions: pd.DataFrame
    transactions: pd.DataFrame
    snapshots: pd.DataFrame
    regime: MarketRegime
    regime_analysis: RegimeAnalysis
    positions_value: float
    total_equity: float
    num_positions: int
    config: dict
    timestamp: datetime
    price_cache: dict = field(default_factory=dict)
    price_failures: list = field(default_factory=list)
    # Current holdings with >=2 consecutive quote-refresh failures.
    # Values are failure counts, not elapsed days.
    stale_alerts: dict = field(default_factory=dict)  # ticker -> consecutive_failures
    portfolio_id: str = ""

    class Config:
        # Allow pandas DataFrames in frozen dataclass
        arbitrary_types_allowed = True

    def __hash__(self):
        return id(self)

    def __eq__(self, other):
        return self is other


# ─── Loading ─────────────────────────────────────────────────────────────────

def load_portfolio_state(fetch_prices: bool = True, portfolio_id: str | None = None) -> PortfolioState:
    """
    Single entry point to load complete portfolio state.

    Loads config, positions, transactions, snapshots, calculates cash,
    detects regime (cached), and optionally fetches current prices.

    Args:
        fetch_prices: If True, fetch current prices for all positions via yfinance.
        portfolio_id: Portfolio to load. If None, resolves from registry default.

    Returns:
        PortfolioState with all data loaded.
    """
    if portfolio_id is None:
        from portfolio_registry import get_default_portfolio_id
        portfolio_id = get_default_portfolio_id() or ""

    config = _load_config_from_file(portfolio_id)
    # Load CSVs
    positions = _load_csv(get_positions_file(portfolio_id), POSITION_COLUMNS,
                          optional=POSITION_OPTIONAL_COLUMNS)
    transactions = _load_csv(get_transactions_file(portfolio_id), TRANSACTION_COLUMNS)
    snapshots = _load_csv(get_daily_snapshots_file(portfolio_id), DAILY_SNAPSHOT_COLUMNS)

    # Calculate cash from transactions
    cash = calculate_cash(transactions, config["starting_capital"])

    # Get market regime (cached, using portfolio-specific benchmark)
    regime_analysis = _get_cached_regime_analysis(config)
    regime = regime_analysis.regime

    # Fetch prices and update positions if requested
    price_cache = {}
    price_failures = []

    # Always load stale alerts from the tracker (even without a fresh price
    # fetch), but never surface entries for positions the desk no longer owns.
    # A sold ticker will never be requested again, so relying on a later
    # successful fetch to clear it leaves a permanent phantom warning.
    tickers = positions["ticker"].dropna().astype(str).tolist() if not positions.empty else []
    stale_tracker = _load_stale_tracker(portfolio_id)
    stale_alerts = _stale_alerts_for_active_tickers(stale_tracker, tickers)

    if fetch_prices and not positions.empty:
        if protective_sells_on_crash_days(config):
            price_cache, price_failures, prev_close_cache, today_close_cache = _fetch_current_prices(
                tickers, portfolio_id, crash_protection=True,
            )
        else:
            price_cache, price_failures, prev_close_cache, today_close_cache = _fetch_current_prices(tickers, portfolio_id)

        # Update positions with fetched prices and day change
        positions = _update_positions_with_prices(positions, price_cache, prev_close_cache, today_close_cache)

        # Track consecutive price fetch failures. "Successful" = actually present
        # in the price cache (the correct idiom — see controls.py), NOT merely
        # "absent from the failures list". Belt-and-suspenders with the truthful
        # failures set from fetch_prices_batch: on a total outage price_cache is
        # empty, so successful is empty, and the stale tracker is NOT cleared.
        successful = [t for t in tickers if t in price_cache]
        stale_alerts = update_stale_tracker(
            price_failures,
            successful,
            active_tickers=tickers,
            portfolio_id=portfolio_id,
        )
    elif fetch_prices:
        # A desk with no positions has no valid stale-price entries. Prune any
        # remnants from positions sold since the previous refresh.
        stale_alerts = update_stale_tracker(
            [], [], active_tickers=[], portfolio_id=portfolio_id,
        )

    # Calculate derived values
    positions_value = float(positions["market_value"].sum()) if not positions.empty else 0.0
    total_equity = positions_value + cash
    num_positions = len(positions)

    return PortfolioState(
        cash=cash,
        positions=positions,
        transactions=transactions,
        snapshots=snapshots,
        regime=regime,
        regime_analysis=regime_analysis,
        positions_value=positions_value,
        total_equity=total_equity,
        num_positions=num_positions,
        config=config,
        timestamp=datetime.now(),
        price_cache=price_cache,
        price_failures=price_failures,
        stale_alerts=stale_alerts,
        portfolio_id=portfolio_id,
    )


def _load_csv(path, columns, optional=()) -> pd.DataFrame:
    """Load a CSV file, returning empty DataFrame with correct columns if missing.

    Validates loaded headers against the expected column list. Missing columns
    are added (filled with NaN) so downstream code sees the expected schema.
    Extra columns are PRESERVED — they're typically forward-compat fields
    (newer code added them; older _load_csv shouldn't silently drop). Both
    drifts are logged loudly so the next reader can investigate.

    `optional` names known additive columns: they are preserved when present,
    never added when absent, and never reported as drift."""
    if path.exists():
        df = pd.read_csv(path)
        if not df.empty:
            expected = set(columns)
            actual = set(df.columns)
            missing = expected - actual
            known_optional = actual & set(optional)
            extra = actual - expected - known_optional
            if missing or extra:
                print(
                    f"[WARN] CSV schema drift in {path}: "
                    f"missing={sorted(missing)}, extra={sorted(extra)} — "
                    f"adding missing as NaN, preserving extras"
                )
                # Expected columns first (preserve declared order), then extras
                keep_cols = list(columns) + sorted(extra | known_optional)
                df = df.reindex(columns=keep_cols)
            return df
    return pd.DataFrame(columns=columns)


def _update_positions_with_prices(
    positions: pd.DataFrame,
    price_cache: dict,
    prev_close_cache: dict = None,
    today_close_cache: dict = None,
) -> pd.DataFrame:
    """Update positions DataFrame with fetched prices and recalculate P&L.

    Emits four day-change fields per position:
      - regular_session_change(_pct): (today_close - prev_close); frozen after 4pm
      - extended_hours_change(_pct):  (current - today_close); only non-zero after 4pm
      - day_change(_pct): sum of the two — kept for backwards compatibility
    """
    df = positions.copy()
    if prev_close_cache is None:
        prev_close_cache = {}
    if today_close_cache is None:
        today_close_cache = {}

    # Ensure session-split columns exist (new schema, additive)
    for col in (
        "day_change", "day_change_pct",
        "regular_session_change", "regular_session_change_pct",
        "extended_hours_change", "extended_hours_change_pct",
    ):
        if col not in df.columns:
            df[col] = 0.0
    # Ensure price_high column exists — tracks highest price since entry for trailing stops
    if "price_high" not in df.columns:
        df["price_high"] = df["current_price"]

    for idx, row in df.iterrows():
        ticker = row["ticker"]
        current_price = price_cache.get(ticker)

        if current_price is None or current_price <= 0:
            # Keep existing price as fallback
            continue

        shares = row["shares"]
        avg_cost = row["avg_cost_basis"]
        market_value = shares * current_price
        cost_value = shares * avg_cost
        unrealized_pnl = market_value - cost_value
        unrealized_pnl_pct = (unrealized_pnl / cost_value * 100) if cost_value > 0 else 0

        df.at[idx, "current_price"] = round(current_price, 2)
        df.at[idx, "market_value"] = round(market_value, 2)
        df.at[idx, "unrealized_pnl"] = round(unrealized_pnl, 2)
        df.at[idx, "unrealized_pnl_pct"] = round(unrealized_pnl_pct, 2)

        # Update high watermark — never decreases
        existing_high = float(row.get("price_high", 0) or 0)
        df.at[idx, "price_high"] = round(max(current_price, existing_high), 2)

        # Day change: for positions entered today, use avg_cost as baseline
        # (we didn't own it at yesterday's close, so prev_close is misleading)
        entry_date = str(row.get("entry_date", ""))
        bought_today = entry_date == date.today().isoformat()

        reg_change = 0.0
        reg_change_pct = 0.0
        ah_change = 0.0
        ah_change_pct = 0.0
        has_day_change = False  # only write day-change fields when we can compute them

        if bought_today:
            # Whole move since entry is "regular session" attributable; no AH split.
            reg_change = (current_price - avg_cost) * shares
            reg_change_pct = ((current_price - avg_cost) / avg_cost * 100) if avg_cost > 0 else 0.0
            has_day_change = True
        else:
            prev_close = prev_close_cache.get(ticker)
            today_close = today_close_cache.get(ticker)
            if today_close and today_close > 0 and prev_close and prev_close > 0:
                # Have both — full split available.
                reg_change = (today_close - prev_close) * shares
                reg_change_pct = ((today_close - prev_close) / prev_close) * 100
                ah_change = (current_price - today_close) * shares
                ah_change_pct = ((current_price - today_close) / today_close) * 100
                has_day_change = True
            elif prev_close and prev_close > 0:
                # No today_close (yfinance lag) — attribute entire move to regular session.
                # During the session this is correct; in the post-close lag window it
                # slightly conflates session + early AH but resolves once yfinance refreshes.
                reg_change = (current_price - prev_close) * shares
                reg_change_pct = ((current_price - prev_close) / prev_close) * 100
                has_day_change = True
            # else: prev_close unavailable (yfinance throttled) — preserve existing values
            # on disk rather than overwriting with 0. has_day_change stays False.

        if has_day_change:
            day_change = reg_change + ah_change
            day_change_pct = reg_change_pct + ah_change_pct
            df.at[idx, "regular_session_change"] = round(reg_change, 2)
            df.at[idx, "regular_session_change_pct"] = round(reg_change_pct, 2)
            df.at[idx, "extended_hours_change"] = round(ah_change, 2)
            df.at[idx, "extended_hours_change_pct"] = round(ah_change_pct, 2)
            df.at[idx, "day_change"] = round(day_change, 2)
            df.at[idx, "day_change_pct"] = round(day_change_pct, 2)

    return df


# ─── Cash Calculation ────────────────────────────────────────────────────────

def calculate_cash(transactions: pd.DataFrame, starting_capital: float) -> float:
    """
    Calculate available cash from transaction history.

    This is THE single source of truth for cash. All scripts should use this
    (via load_portfolio_state) instead of their own calculation.

    Args:
        transactions: DataFrame with transaction history.
        starting_capital: Starting capital from config.

    Returns:
        Available cash balance.
    """
    if transactions.empty:
        return starting_capital

    buy_mask = transactions["action"].isin([Action.BUY, "BUY", Action.ADD, "ADD"])
    sell_mask = transactions["action"].isin([Action.SELL, "SELL", Action.TRIM, "TRIM"])
    total_spent = transactions.loc[buy_mask, "total_value"].astype(float).sum()
    total_received = transactions.loc[sell_mask, "total_value"].astype(float).sum()

    # Capital moves are ledger events (portfolio_factory.recapitalize):
    # deposits add cash, withdrawals remove it. total_value is stored abs.
    deposit_mask = transactions["action"].isin([Action.DEPOSIT, "DEPOSIT"])
    withdraw_mask = transactions["action"].isin([Action.WITHDRAW, "WITHDRAW"])
    net_deposits = (
        transactions.loc[deposit_mask, "total_value"].astype(float).sum()
        - transactions.loc[withdraw_mask, "total_value"].astype(float).sum()
    )

    return starting_capital - total_spent + total_received + net_deposits


# ─── yfinance Helpers ───────────────────────────────────────────────────────

def flatten_yf_close(df: pd.DataFrame) -> pd.Series:
    """
    Extract Close prices as a flat Series from a yfinance DataFrame.

    Handles the multi-level column issue where newer yfinance versions
    return MultiIndex columns (e.g., ('Close', 'AAPL')) instead of flat ones.
    """
    close = df["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    return close


# ─── Price Fetching ──────────────────────────────────────────────────────────

# Crash-day protective sells (review phase 6, per-desk switch
# ``execution.protective_sells_on_crash_days``, off by default). The bad-data
# filters below throw out any move to half the prior close or less. With the
# switch on, a fall that deep is accepted for a held position only when it
# passes ``crash_move_is_plausible`` AND a second, independent source quotes
# the same price (``crash_quote_confirmed``). Broken quotes rarely survive
# both: a bad Yahoo tick or a stale Public.com quote disagree with each other,
# and an unadjusted forward split lands on an exact split ratio. Up-moves and
# buys keep the old filters.
CRASH_FLOOR_RATIO = 0.05          # a fall of more than 95% is treated as broken
CRASH_CONFIRM_TOLERANCE = 0.05    # the two sources must agree within 5%
_SPLIT_RATIOS = (1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10)
_SPLIT_RATIO_TOLERANCE = 0.015    # within 1.5% of 1/N reads as an unadjusted split


def crash_move_is_plausible(ratio: float) -> bool:
    """True when ``price / prior close`` can be a real fall, not a broken quote."""
    if not (isinstance(ratio, (int, float)) and math.isfinite(ratio)):
        return False
    if not CRASH_FLOOR_RATIO <= ratio < 1.0:
        return False
    return not any(abs(ratio - split) <= split * _SPLIT_RATIO_TOLERANCE
                   for split in _SPLIT_RATIOS)


def crash_quote_confirmed(price: float, second_source: Optional[float]) -> bool:
    """True when an independent quote agrees with ``price`` within tolerance."""
    if not price or price <= 0 or not second_source or second_source <= 0:
        return False
    return abs(second_source - price) / price <= CRASH_CONFIRM_TOLERANCE


def protective_sells_on_crash_days(config: Optional[dict]) -> bool:
    """The desk's crash-day protective-sell switch; missing means off."""
    return ((config or {}).get("execution") or {}).get("protective_sells_on_crash_days") is True


def fetch_prices_batch(tickers: list, crash_sink: Optional[dict] = None) -> tuple[dict, list, dict, dict]:
    """
    Fetch current and previous close prices for multiple tickers in a single yfinance call.

    Args:
        tickers: List of ticker symbols.
        crash_sink: Only for the crash-day protective-sell switch. When given,
            a fall the bad-data filter rejects but ``crash_move_is_plausible``
            accepts is recorded here as ``{ticker: (price, prev_close)}``. The
            ticker still counts as a failure; the caller must confirm it with
            a second source before using the price.

    Returns:
        Tuple of (price_cache dict, failed_tickers list, prev_close_cache dict, today_close_cache dict).
        today_close_cache contains the yfinance daily-bar close for today when available
        (becomes the frozen 4pm regular-session close after market close).
    """
    if not tickers:
        return {}, [], {}, {}

    prices = {}
    prev_closes = {}
    today_closes = {}
    # `failures` is DERIVED at the return as "every requested ticker not
    # successfully priced" — the piecemeal appends below are advisory only.
    # 2026-07-22 bug (audit 0.2): appending only inside `if not df.empty` meant
    # an empty frame or a timeout returned failures=[] on a total outage. A
    # caller then read "nothing failed", cleared the stale tracker on the cycle
    # data went dark (E1a), and fell back to stale prices for stop checks (E1b).
    # Deriving from `prices` covers empty-frame, timeout, and partial uniformly.
    failures = []

    def _extract_prices(close_col, ticker, is_series=False):
        """Extract current price and previous close from close column.

        Rejects physically-implausible day-over-day moves as bad data. A single
        source (yfinance) occasionally returns an unadjusted-split price or a bad
        tick; feeding that into the dashboard or stop/target trigger detection can
        record a phantom sell. A >2x or <0.5x move from the prior close is the
        classic bad-data signature — far wider than any legitimate intraday move —
        so we drop it (treated as a fetch failure → caller keeps last-known price)
        rather than poison the price cache. The execute path has its own tighter
        cross-source check (Public.com vs yfinance) for buys.
        """
        if is_series:
            vals = close_col.dropna()
        else:
            if ticker not in close_col.columns:
                return None, None
            vals = close_col[ticker].dropna()
        if len(vals) == 0:
            return None, None
        current = float(vals.iloc[-1])
        prev = float(vals.iloc[-2]) if len(vals) >= 2 else None
        if prev and prev > 0 and current > 0:
            ratio = current / prev
            if ratio > 2.0 or ratio < 0.5:
                _diag.warning(
                    "rejected implausible price for %s: $%.2f is %.2fx prev_close $%.2f — bad data, dropped",
                    ticker, current, ratio, prev,
                )
                if crash_sink is not None and crash_move_is_plausible(ratio):
                    crash_sink[ticker] = (current, prev)
                return None, None
        return current, prev

    # Use 5d to ensure we get at least 2 trading days for prev close
    # All daily and execution requests share transport ownership. A raw
    # yf.download here can reset yfinance's global result map while a scan is
    # still filling it, stranding the original downloader indefinitely.
    # This remains uncached; daily bars remain display/sanity inputs only.
    from yf_session import uncached_download
    df = uncached_download(tickers, period="5d", timeout_s=60,
                           progress=False, auto_adjust=True)

    try:
        if not df.empty:
            # Decide whether today counts as a trading day for day_change purposes.
            # - last_trade_date_is_today: yfinance's last bar is dated today (true
            #   during session and shortly after close once the bar refreshes).
            # - today_was_trading_day: it's a US weekday past 9:30am ET. Covers
            #   the after-close window where yfinance may still be lagging.
            # On weekends/holidays both flags are False — prev_closes stays empty
            # so we don't show yesterday's gain as "today".
            last_trade_date = df.index[-1].date()
            today = date.today()
            last_trade_date_is_today = (last_trade_date == today)
            today_was_trading_day = last_trade_date_is_today
            try:
                from zoneinfo import ZoneInfo
                _now_et = datetime.now(ZoneInfo("America/New_York"))
                if _now_et.weekday() < 5 and (_now_et.hour, _now_et.minute) >= (9, 30):
                    today_was_trading_day = True
            except Exception:
                pass

            close_col = df["Close"]
            if isinstance(close_col, pd.Series):
                # Single ticker - close_col is a Series
                if len(tickers) == 1:
                    current, prev = _extract_prices(close_col, tickers[0], is_series=True)
                    if current and current > 0:
                        prices[tickers[0]] = current
                        if today_was_trading_day and prev and prev > 0:
                            prev_closes[tickers[0]] = prev
                        if last_trade_date_is_today and current > 0:
                            today_closes[tickers[0]] = current
                    else:
                        failures.append(tickers[0])
            else:
                # Multiple tickers - close_col is a DataFrame
                for ticker in tickers:
                    current, prev = _extract_prices(close_col, ticker)
                    if current and current > 0:
                        prices[ticker] = current
                        if today_was_trading_day and prev and prev > 0:
                            prev_closes[ticker] = prev
                        if last_trade_date_is_today:
                            today_closes[ticker] = current
                    else:
                        failures.append(ticker)
    except Exception as e:
        _diag.warning("batch price fetch failed for %d tickers, falling back to "
                      "one-by-one fetches: %s", len(tickers), e)
        # Fall back to individual fetches
        for ticker in tickers:
            try:
                single_df = uncached_download(ticker, period="5d",
                                              progress=False, auto_adjust=True)
                if not single_df.empty:
                    close_col = flatten_yf_close(single_df)
                    current, prev = _extract_prices(close_col, ticker, is_series=True)
                    if current and current > 0:
                        prices[ticker] = current
                        if prev and prev > 0:
                            prev_closes[ticker] = prev
                    else:
                        failures.append(ticker)
                else:
                    failures.append(ticker)
            except Exception as e:
                _diag.warning("price fetch failed for %s: %s", ticker, e)
                failures.append(ticker)

    # Authoritative failure set: any requested ticker we could not price.
    # Union with the piecemeal `failures` so an explicitly-flagged bad tick is
    # still reported even in the (impossible) case it also landed in `prices`.
    truthful_failures = [t for t in tickers if t not in prices]
    for t in failures:
        if t not in prices and t not in truthful_failures:
            truthful_failures.append(t)
    return prices, truthful_failures, prev_closes, today_closes


def fetch_extended_hours_prices(
    tickers: list,
    *,
    session_status: str,
    now: Optional[datetime] = None,
    max_age_seconds: int = 300,
) -> tuple[dict, list, dict]:
    """Fetch fresh one-minute pre/post-market prices for execution.

    A daily yfinance bar returns the prior regular close before 09:30. That is
    useful for display, but it is not the current extended-hours price and must
    never be booked as a fill. This path is deliberately uncached and accepts a
    bar only when it belongs to the current extended session and is no more
    than ``max_age_seconds`` old.

    Returns ``(prices, failures, quote_times)``. A zero-volume minute bar is
    allowed: yfinance may represent a current extended-hours quote that way;
    timestamp freshness, not volume, is the execution invariant.
    """
    requested = list(dict.fromkeys(str(t).upper() for t in tickers if t))
    if not requested:
        return {}, [], {}
    if session_status not in {"PRE_MARKET", "AFTER_HOURS"}:
        return {}, requested, {}

    from yf_session import uncached_download

    df = uncached_download(
        requested,
        period="1d",
        interval="1m",
        prepost=True,
        progress=False,
        auto_adjust=True,
        threads=False,
    )
    if df.empty or "Close" not in df:
        return {}, requested, {}

    now_et = now or datetime.now(tz=ZoneInfo("America/New_York"))
    if now_et.tzinfo is None:
        now_et = now_et.replace(tzinfo=ZoneInfo("America/New_York"))
    else:
        now_et = now_et.astimezone(ZoneInfo("America/New_York"))

    close = df["Close"]
    prices: dict[str, float] = {}
    quote_times: dict[str, str] = {}
    for ticker in requested:
        if isinstance(close, pd.Series):
            series = close if len(requested) == 1 else pd.Series(dtype=float)
        elif ticker in close.columns:
            series = close[ticker]
        else:
            series = pd.Series(dtype=float)
        series = series.dropna()
        if series.empty:
            continue

        quote_at = pd.Timestamp(series.index[-1])
        if quote_at.tzinfo is None:
            quote_at = quote_at.tz_localize(ZoneInfo("America/New_York"))
        else:
            quote_at = quote_at.tz_convert(ZoneInfo("America/New_York"))
        quote_dt = quote_at.to_pydatetime()
        age = (now_et - quote_dt).total_seconds()
        if age < -60 or age > max_age_seconds:
            continue

        from data_freshness import market_status
        if market_status(quote_dt) != session_status:
            continue

        try:
            price = float(series.iloc[-1])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(price) or price <= 0:
            continue
        prices[ticker] = price
        quote_times[ticker] = quote_at.isoformat()

    failures = [ticker for ticker in requested if ticker not in prices]
    return prices, failures, quote_times


def fetch_last_observed_prices(
    tickers: list,
    *,
    now: Optional[datetime] = None,
    max_age_seconds: int = LAST_OBSERVED_MAX_AGE_SECONDS,
    threads: bool = False,
) -> tuple[dict, list, dict]:
    """Fetch the latest actual one-minute market print for closed execution.

    This is the 24/7 simulated-ledger price path.  It deliberately never falls
    back to a daily bar: accepted prices must come from an observed one-minute
    regular, pre-market, or after-hours bar and be no more than
    ``LAST_OBSERVED_MAX_AGE_SECONDS`` old (seven calendar days by default).
    The returned timestamp is persisted with every fill so an older observed
    price cannot be mistaken for a live quote.
    """
    requested = list(dict.fromkeys(str(t).upper() for t in tickers if t))
    if not requested:
        return {}, [], {}

    from yf_session import uncached_download

    df = uncached_download(
        requested,
        period="5d",
        interval="1m",
        prepost=True,
        progress=False,
        auto_adjust=True,
        # Execution prices a handful of names serially; Analyze's board-wide
        # decision-price refresh opts into parallel batches like the scan.
        threads=threads,
    )
    if df.empty or "Close" not in df:
        return {}, requested, {}

    now_et = now or datetime.now(tz=ZoneInfo("America/New_York"))
    if now_et.tzinfo is None:
        now_et = now_et.replace(tzinfo=ZoneInfo("America/New_York"))
    else:
        now_et = now_et.astimezone(ZoneInfo("America/New_York"))

    from data_freshness import market_status

    close = df["Close"]
    prices: dict[str, float] = {}
    quote_times: dict[str, str] = {}
    for ticker in requested:
        if isinstance(close, pd.Series):
            series = close if len(requested) == 1 else pd.Series(dtype=float)
        elif ticker in close.columns:
            series = close[ticker]
        else:
            series = pd.Series(dtype=float)

        for index, raw_price in reversed(list(series.dropna().items())):
            quote_at = pd.Timestamp(index)
            if quote_at.tzinfo is None:
                quote_at = quote_at.tz_localize(ZoneInfo("America/New_York"))
            else:
                quote_at = quote_at.tz_convert(ZoneInfo("America/New_York"))
            quote_dt = quote_at.to_pydatetime()
            if market_status(quote_dt) not in {"PRE_MARKET", "OPEN", "AFTER_HOURS"}:
                continue
            age = (now_et - quote_dt).total_seconds()
            if age < -60 or age > max_age_seconds:
                continue
            try:
                price = float(raw_price)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(price) or price <= 0:
                continue
            prices[ticker] = price
            quote_times[ticker] = quote_at.isoformat()
            break

    failures = [ticker for ticker in requested if ticker not in prices]
    return prices, failures, quote_times


# ─── Stale Price Tracking ───────────────────────────────────────────────────

_STALE_TRACKER_FILE = Path(__file__).parent.parent / "data" / "stale_prices.json"


def _get_stale_tracker_file(portfolio_id: str = "") -> Path:
    """Get the stale tracker file path, portfolio-aware."""
    if portfolio_id:
        from portfolio_registry import get_portfolio_dir
        return get_portfolio_dir(portfolio_id) / "stale_prices.json"
    return _STALE_TRACKER_FILE


def _load_stale_tracker(portfolio_id: str = "") -> dict:
    """Load stale price tracker: {ticker: consecutive_failures}.

    FAIL-SOFT BY CONTRACT. This file is append-only telemetry about price
    freshness — it is not trading authority, and nothing downstream of it
    decides a trade. It is read at the very top of `load_portfolio_state`,
    so an unhandled decode error here takes down cash, positions, equity and
    every API route for the desk. That is exactly what happened to
    quiet-strength on 2026-08-26: a stray trailing `}` (121 bytes of a
    120-byte document, left by two unlocked concurrent writers) turned
    `GET /api/quiet-strength/state` into a hard 500 and blanked the desk.

    A corrupt or malformed tracker degrades to "no staleness known" and logs
    loudly; the next successful fetch rewrites it cleanly. Matches the
    already-correct soft read in `fleet_status._frozen_quotes`.
    """
    tracker_file = _get_stale_tracker_file(portfolio_id)
    if not tracker_file.exists():
        return {}
    try:
        with open(tracker_file) as f:
            payload = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        _diag.error(
            "stale tracker unreadable for %s (%s) — degrading to empty; "
            "next successful price fetch will rewrite it: %s",
            portfolio_id or "default", tracker_file, e,
        )
        return {}

    # Top-level shape validation. A JSON scalar/list parses fine but would
    # blow up on `.items()` one frame later, in the same critical path.
    if not isinstance(payload, dict):
        _diag.error(
            "stale tracker for %s is %s, expected dict — degrading to empty (%s)",
            portfolio_id or "default", type(payload).__name__, tracker_file,
        )
        return {}
    return payload


def _save_stale_tracker(tracker: dict, portfolio_id: str = "") -> None:
    """Persist stale tracker atomically (tmp + os.replace).

    A bare `open(path, "w")` truncates in place, so two concurrent writers
    can interleave and leave the shorter payload followed by the tail bytes
    of the longer one. Writing to a temp file in the same directory and
    renaming makes every reader see either the whole old file or the whole
    new one, never a spliced hybrid.

    Identical content is not rewritten. Every dashboard poll refreshes
    prices, and replacing an unchanged file still moves its mtime: on
    2026-10-23 that alone tripped the v14 deploy's post-activation
    state-parity check and forced a rollback.
    """
    tracker_file = _get_stale_tracker_file(portfolio_id)
    payload = json.dumps(tracker, indent=2) + "\n"
    try:
        if tracker_file.read_text(encoding="utf-8") == payload:
            return
    except FileNotFoundError:
        pass  # first save for this desk
    except (OSError, UnicodeDecodeError) as e:
        _diag.warning(
            "stale tracker for %s unreadable before save (%s); rewriting: %s",
            portfolio_id or "default", tracker_file, e,
        )
    tracker_file.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=tracker_file.parent,
            prefix=f".{tracker_file.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, tracker_file)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _stale_alerts_for_active_tickers(tracker: dict, active_tickers: list) -> dict:
    """Return alert-worthy consecutive failures for current holdings only."""
    active = set(active_tickers)
    alerts = {}
    for ticker, failures in tracker.items():
        if ticker not in active:
            continue
        try:
            failure_count = int(failures)
        except (TypeError, ValueError):
            continue
        if failure_count >= 2:
            alerts[ticker] = failure_count
    return alerts


def update_stale_tracker(
    price_failures: list,
    successful_tickers: list,
    active_tickers: list,
    portfolio_id: str = "",
) -> dict:
    """
    Update stale price tracker after a price fetch.

    The counter measures consecutive failed refreshes, not elapsed days.
    Entries for tickers no longer held are pruned because they will never be
    fetched successfully again.

    Returns {ticker: consecutive_failures} for current holdings with >=2.

    The lock spans the FULL load → mutate → save cycle, not just the save.
    Locking the write alone still loses updates: a process that read the
    tracker before acquiring would write back a dict computed from a stale
    basis, silently erasing another process's resets. That is how
    quiet-strength accumulated phantom counters (MLI 25, APAM 17, CBZ 15)
    while every live fetch succeeded — the desk's own journal flagged
    "stale-quote flags fired again yet live fetch succeeded" for four
    consecutive cycles, and wrote itself a standing rule to exit names on
    2+ weeks unpriced. False telemetry was steering allocation.
    """
    from portfolio_lock import portfolio_lock

    active = set(active_tickers)
    with portfolio_lock(portfolio_id):
        tracker = {
            ticker: failures
            for ticker, failures in _load_stale_tracker(portfolio_id).items()
            if ticker in active
        }

        # Reset successful fetches
        for t in successful_tickers:
            tracker.pop(t, None)

        # Increment failures for current holdings only. The fetch path should
        # already satisfy this, but enforcing it here keeps the persisted file
        # truthful if a caller hands us an obsolete ticker.
        for t in price_failures:
            if t not in active:
                continue
            try:
                current = int(tracker.get(t, 0))
            except (TypeError, ValueError):
                current = 0
            tracker[t] = current + 1

        _save_stale_tracker(tracker, portfolio_id)

    return _stale_alerts_for_active_tickers(tracker, active_tickers)


# ─── Benchmark ──────────────────────────────────────────────────────────────

# An index level below this is not an index — it is a stock price that leaked
# into the benchmark column. Every benchmark in use (^GSPC ~7400, ^RUT ~2900,
# ^MID ~3750) is far above it; every corrupt value observed (32.74, 179.28,
# 247.64, 263.70) is far below.
_MIN_PLAUSIBLE_INDEX_LEVEL = 1000.0

# Widest one-session move an index can plausibly make. Black Monday 1987 was
# -20.5%; anything past this is bad data, not a market event.
_MAX_PLAUSIBLE_DAILY_MOVE = 0.25


def fetch_benchmark_value(config: dict, last_good: Optional[float] = None) -> Optional[float]:
    """Today's level of the desk's configured benchmark index, or None.

    Returns None rather than a substitute. Two failure modes made this column
    unusable on every desk (21-50% of rows corrupt, found 2026-07-23):

    1. It called `yf.download` directly, bypassing `cached_download`'s
       mismatched-ticker guard. yfinance hands back a previously-downloaded
       frame often enough that POSITION PRICES were written into the benchmark
       column — exact matches on max included HCI@179.28, UNF@263.94, TS@53.80.
    2. It silently fell back to `fallback_benchmark`, an ETF an order of
       magnitude below the index (^GSPC 7407 vs SPY 738), and wrote it into the
       same unlabelled numeric column. There is no way to read that series
       correctly afterwards.

    So: the primary symbol only, through the guarded path, sanity-banded. A
    blank cell is honest and chartable; a wrong number is neither. The fallback
    ETF is still used by `market_regime` for regime detection, where a
    same-shape proxy is fine — it is only unusable as a *level* in this series.

    Args:
        config: desk config; reads `benchmark_symbol`.
        last_good: most recent trusted level for this symbol, when known.
    """
    symbol = config.get("benchmark_symbol", "^RUT")
    try:
        df = cached_download(symbol, period="5d", interval="1d", progress=False)
    except Exception as e:
        _diag.warning("benchmark fetch failed for %s: %s", symbol, e)
        return None

    if df is None or getattr(df, "empty", True):
        _diag.warning("benchmark fetch returned no rows for %s", symbol)
        return None

    try:
        value = round(float(flatten_yf_close(df).iloc[-1]), 2)
    except (IndexError, TypeError, ValueError) as e:
        _diag.warning("benchmark frame unreadable for %s: %s", symbol, e)
        return None

    # NaN must be rejected explicitly: every NaN comparison below is False, so
    # it would sail through both guards — and `save_snapshot` writes on
    # truthiness, where NaN is TRUE. That is how blank/garbage cells got in.
    if math.isnan(value):
        _diag.warning("benchmark %s returned NaN, discarding", symbol)
        return None

    if value < _MIN_PLAUSIBLE_INDEX_LEVEL:
        _diag.warning(
            "benchmark %s came back at %.2f — below any index level, discarding "
            "(this is the wrong-ticker class)", symbol, value
        )
        return None

    if last_good and last_good > 0:
        move = abs(value / last_good - 1.0)
        if move > _MAX_PLAUSIBLE_DAILY_MOVE:
            _diag.warning(
                "benchmark %s moved %.1f%% vs last good %.2f -> %.2f, discarding "
                "as bad data", symbol, 100 * move, last_good, value
            )
            return None

    return value


def last_good_benchmark(state) -> Optional[float]:
    """The most recent plausible benchmark level already on file, if any."""
    try:
        snaps = state.snapshots
        if snaps is None or snaps.empty or "benchmark_value" not in snaps.columns:
            return None
        for v in reversed(snaps["benchmark_value"].tolist()):
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if f >= _MIN_PLAUSIBLE_INDEX_LEVEL:
                return f
    except Exception as e:
        _diag.warning("last_good_benchmark failed: %s", e)
    return None


# ─── Transaction Validation ─────────────────────────────────────────────────

class TransactionValidationError(ValueError):
    """Raised when a transaction fails validation."""
    pass


def validate_transaction(txn: dict, state: PortfolioState) -> None:
    """
    Validate a transaction before persisting.

    Raises TransactionValidationError on failure. This is a money decision —
    invalid transactions must halt execution, not silently pass.

    Args:
        txn: Transaction dict to validate.
        state: Current portfolio state for context (cash, positions).
    """
    required = ["ticker", "action", "shares", "price", "total_value"]
    for f in required:
        if f not in txn or txn[f] is None or txn[f] == "":
            raise TransactionValidationError(f"Missing required field: {f}")

    if float(txn["price"]) <= 0:
        raise TransactionValidationError(f"Invalid price for {txn['ticker']}: {txn['price']}")
    if int(txn["shares"]) <= 0:
        raise TransactionValidationError(f"Invalid shares for {txn['ticker']}: {txn['shares']}")

    # For BUYs: verify cash covers cost
    if txn["action"] in ("BUY", Action.BUY, "ADD", Action.ADD):
        cost = float(txn["shares"]) * float(txn["price"])
        if cost > state.cash + 0.01:  # Small float tolerance
            raise TransactionValidationError(
                f"Insufficient cash for {txn['ticker']}: need ${cost:.2f}, have ${state.cash:.2f}"
            )

    # For SELLs: verify position exists
    if txn["action"] in ("SELL", Action.SELL, "TRIM", Action.TRIM):
        if state.positions.empty or txn["ticker"] not in state.positions["ticker"].values:
            raise TransactionValidationError(f"No position to sell: {txn['ticker']}")


# ─── Transaction Operations ──────────────────────────────────────────────────

def save_transaction(state: PortfolioState, transaction: dict) -> PortfolioState:
    """
    Append a single transaction to the ledger and return updated state.

    Persists to disk immediately and recalculates cash.

    Args:
        state: Current portfolio state.
        transaction: Transaction dict matching TRANSACTION_COLUMNS.

    Returns:
        New PortfolioState with updated transactions and cash.
    """
    return save_transactions_batch(state, [transaction])


def save_transactions_batch(state: PortfolioState, transactions: list) -> PortfolioState:
    """
    Append multiple transactions to the ledger and return updated state.

    Persists to disk immediately and recalculates cash.

    Args:
        state: Current portfolio state.
        transactions: List of transaction dicts.

    Returns:
        New PortfolioState with updated transactions and cash.
    """
    if not transactions:
        return state

    # Validate all transactions before persisting any
    for txn in transactions:
        validate_transaction(txn, state)

    df_new = pd.DataFrame(transactions)
    tx_file = get_transactions_file(state.portfolio_id)

    # Cross-process lock — blocks concurrent writers (cron + API races).
    # The ledger is append-only, so we re-read the ON-DISK file under the
    # lock and append to THAT — never to state.transactions, which may be
    # stale by the time we get here. Rebuilding from in-memory state was
    # the 2026-07-05 lost-update bug: two writers loading state seconds
    # apart erased each other's rows, last-writer-wins.
    from portfolio_lock import portfolio_lock
    with portfolio_lock(state.portfolio_id):
        if tx_file.exists():
            try:
                df_disk = pd.read_csv(tx_file)
            except Exception as e:
                # Unreadable ledger is a stop-the-world problem — never
                # overwrite it with a partial view. Surface loudly.
                raise RuntimeError(
                    f"transactions.csv unreadable — refusing to write over it: {e}"
                ) from e
            df_combined = pd.concat([df_disk, df_new], ignore_index=True)
        else:
            df_combined = df_new

        # Persist to disk (atomic write — prevents corruption on crash)
        tmp_file = tx_file.with_name(tx_file.name + ".tmp")
        try:
            df_combined.to_csv(tmp_file, index=False)
            tmp_file.replace(tx_file)
        except Exception:
            tmp_file.unlink(missing_ok=True)
            raise

    # Recalculate cash
    new_cash = calculate_cash(df_combined, state.config["starting_capital"])

    # Recalculate derived values
    positions_value = float(state.positions["market_value"].sum()) if not state.positions.empty else 0.0
    new_equity = positions_value + new_cash

    return replace(
        state,
        transactions=df_combined,
        cash=new_cash,
        total_equity=new_equity,
        timestamp=datetime.now(),
    )


# ─── Position Operations ─────────────────────────────────────────────────────

def update_position(
    state: PortfolioState,
    ticker: str,
    shares: int,
    price: float,
    stop_loss: float,
    take_profit: float,
    sector: str = "",
) -> PortfolioState:
    """
    Add a new position or average into an existing one.

    Does NOT persist to disk — call save_positions() when ready.

    Args:
        state: Current portfolio state.
        ticker: Stock symbol.
        shares: Number of shares bought.
        price: Purchase price per share.
        stop_loss: Stop loss price.
        take_profit: Take profit price.

    Returns:
        New PortfolioState with updated positions.
    """
    df = state.positions.copy()

    if ticker in df["ticker"].values:
        # Average into existing position
        idx = df[df["ticker"] == ticker].index[0]
        existing_shares = df.at[idx, "shares"]
        existing_cost = df.at[idx, "avg_cost_basis"]
        new_shares = existing_shares + shares
        new_cost = ((existing_shares * existing_cost) + (shares * price)) / new_shares

        df.at[idx, "shares"] = new_shares
        df.at[idx, "avg_cost_basis"] = round(new_cost, 2)
        df.at[idx, "current_price"] = price
        df.at[idx, "market_value"] = round(new_shares * price, 2)
        df.at[idx, "unrealized_pnl"] = round(new_shares * price - new_shares * new_cost, 2)
        df.at[idx, "unrealized_pnl_pct"] = round(
            (price - new_cost) / new_cost * 100 if new_cost > 0 else 0, 2
        )
        df.at[idx, "stop_loss"] = stop_loss
        df.at[idx, "take_profit"] = take_profit
        # Update sector if we now have one and didn't before
        if sector and ("sector" not in df.columns or not df.at[idx, "sector"]):
            if "sector" not in df.columns:
                df["sector"] = ""
            df.at[idx, "sector"] = sector
    else:
        # Add new position
        new_row = {
            "ticker": ticker,
            "shares": shares,
            "avg_cost_basis": price,
            "current_price": price,
            "market_value": round(shares * price, 2),
            "unrealized_pnl": 0.0,
            "unrealized_pnl_pct": 0.0,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "entry_date": date.today().isoformat(),
            "sector": sector,
            "price_high": price,  # high watermark for trailing stop — updated on every price refresh
        }
        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)

    positions_value = float(df["market_value"].sum())
    return replace(
        state,
        positions=df,
        positions_value=positions_value,
        total_equity=positions_value + state.cash,
        num_positions=len(df),
        timestamp=datetime.now(),
    )


def reduce_position(state: PortfolioState, ticker: str, sell_shares: int) -> PortfolioState:
    """
    Reduce a position by a given number of shares (partial sell).

    Does NOT persist to disk — call save_positions() when ready.
    """
    df = state.positions.copy()
    idx = df[df["ticker"] == ticker].index
    if idx.empty:
        raise ValueError(f"No position found for {ticker}")

    i = idx[0]
    current_shares = int(df.at[i, "shares"])
    if sell_shares >= current_shares:
        raise ValueError(f"sell_shares ({sell_shares}) >= position ({current_shares}); use remove_position for full exit")

    remaining = current_shares - sell_shares
    price = float(df.at[i, "current_price"])
    avg_cost = float(df.at[i, "avg_cost_basis"])
    df.at[i, "shares"] = remaining
    df.at[i, "market_value"] = round(remaining * price, 2)
    df.at[i, "unrealized_pnl"] = round(remaining * (price - avg_cost), 2)

    positions_value = float(df["market_value"].sum())
    return replace(
        state,
        positions=df,
        positions_value=positions_value,
        total_equity=positions_value + state.cash,
        num_positions=len(df),
        timestamp=datetime.now(),
    )


def remove_position(state: PortfolioState, ticker: str) -> PortfolioState:
    """
    Remove a position (after a full sell).

    Does NOT persist to disk — call save_positions() when ready.

    Args:
        state: Current portfolio state.
        ticker: Ticker to remove.

    Returns:
        New PortfolioState with position removed.
    """
    df = state.positions.copy()
    df = df[df["ticker"] != ticker]

    positions_value = float(df["market_value"].sum()) if not df.empty else 0.0
    return replace(
        state,
        positions=df,
        positions_value=positions_value,
        total_equity=positions_value + state.cash,
        num_positions=len(df),
        timestamp=datetime.now(),
    )


def save_positions(state: PortfolioState) -> None:
    """Persist current positions to CSV.

    Side effect: emits a "manual" stop/take_profit adjustment event for any
    delta between the about-to-be-saved positions and the last-known shadow
    snapshot — catches direct CSV edits (Greg's SPCX adjustment 2026-06-16
    type scenario) so they show up in the Position Lineage timeline. The
    detector dedupes against pipeline-emitted adjustments from the last 60s
    so writes from execute_approved_actions aren't double-counted.
    """
    from portfolio_lock import portfolio_lock
    positions_file = get_positions_file(state.portfolio_id)
    tmp_file = positions_file.with_name(positions_file.name + ".tmp")
    with portfolio_lock(state.portfolio_id):
        # Drift detection BEFORE the write so the shadow snapshot reflects
        # what's about to land. Non-fatal on any failure.
        try:
            from risk_adjustments import detect_and_log_drift
            detect_and_log_drift(state.portfolio_id, state.positions)
        except Exception as _drift_err:
            _diag.warning("save_positions %s: drift detector failed (positions are "
                          "still saved): %s", state.portfolio_id, _drift_err)
        try:
            state.positions.to_csv(tmp_file, index=False)
            tmp_file.replace(positions_file)
        except Exception:
            tmp_file.unlink(missing_ok=True)
            raise


# ─── Snapshot Operations ─────────────────────────────────────────────────────

def save_snapshot(state: PortfolioState, benchmark_value: Optional[float] = None) -> tuple:
    """
    Append today's daily snapshot. Fetches benchmark if not provided.

    Args:
        state: Current portfolio state.
        benchmark_value: Optional pre-fetched benchmark value.

    Returns:
        Tuple of (total_equity, day_pnl).
    """
    today = date.today().isoformat()

    # Fetch benchmark if not provided. Band it against the last trusted level
    # on file so a wrong-ticker frame can never be appended to the series.
    if benchmark_value is None:
        benchmark_value = fetch_benchmark_value(
            state.config, last_good=last_good_benchmark(state)
        )

    # Calculate day's P&L from previous day's snapshot (skip today's row)
    day_pnl = 0.0
    day_pnl_pct = 0.0

    if not state.snapshots.empty:
        prior = state.snapshots[state.snapshots["date"] != today]
        if not prior.empty:
            prev_equity = prior.iloc[-1]["total_equity"]
            if prev_equity and prev_equity > 0:
                day_pnl = state.total_equity - prev_equity
                day_pnl_pct = (day_pnl / prev_equity) * 100

    snapshot = {
        "date": today,
        "cash": round(state.cash, 2),
        "positions_value": round(state.positions_value, 2),
        "total_equity": round(state.total_equity, 2),
        "day_pnl": round(day_pnl, 2),
        "day_pnl_pct": round(day_pnl_pct, 2),
        "benchmark_value": benchmark_value if benchmark_value else "",
    }

    # Load existing snapshots, remove today's entry if exists, append new
    snapshots_file = get_daily_snapshots_file(state.portfolio_id)
    # Cross-process lock: read+filter+write must be atomic across cron + API
    from portfolio_lock import portfolio_lock
    with portfolio_lock(state.portfolio_id):
        if snapshots_file.exists():
            df = pd.read_csv(snapshots_file)
            df = df[df["date"] != today]
        else:
            df = pd.DataFrame(columns=DAILY_SNAPSHOT_COLUMNS)

        df = pd.concat([df, pd.DataFrame([snapshot])], ignore_index=True)
        tmp_file = snapshots_file.with_name(snapshots_file.name + ".tmp")
        try:
            df.to_csv(tmp_file, index=False)
            tmp_file.replace(snapshots_file)
        except Exception:
            tmp_file.unlink(missing_ok=True)
            raise

    return state.total_equity, day_pnl


# ─── Refresh ─────────────────────────────────────────────────────────────────

def refresh_prices(state: PortfolioState) -> PortfolioState:
    """
    Re-fetch all position prices and return updated state.

    Args:
        state: Current portfolio state.

    Returns:
        New PortfolioState with refreshed prices.
    """
    if state.positions.empty:
        return state

    tickers = state.positions["ticker"].tolist()
    # `_fetch_current_prices` returns a 4-tuple. This unpacked three and
    # raised ValueError on every call — the function had no live callers, so
    # the break stayed latent. today_close_cache is what splits day_change
    # into its regular-session and extended-hours halves; dropping it would
    # silently zero extended_hours_change on every refreshed position.
    if protective_sells_on_crash_days(state.config):
        price_cache, price_failures, prev_close_cache, today_close_cache = _fetch_current_prices(
            tickers, state.portfolio_id, bypass_cache=True, crash_protection=True,
        )
    else:
        price_cache, price_failures, prev_close_cache, today_close_cache = _fetch_current_prices(
            tickers, state.portfolio_id, bypass_cache=True
        )
    positions = _update_positions_with_prices(
        state.positions, price_cache, prev_close_cache, today_close_cache
    )
    positions_value = float(positions["market_value"].sum())

    return replace(
        state,
        positions=positions,
        positions_value=positions_value,
        total_equity=positions_value + state.cash,
        price_cache=price_cache,
        price_failures=price_failures,
        timestamp=datetime.now(),
    )


# ─── Watchlist ───────────────────────────────────────────────────────────────

def load_watchlist(portfolio_id: str = "") -> list:
    """Load tickers from watchlist.jsonl."""
    watchlist_path = get_watchlist_file(portfolio_id)
    if not watchlist_path.exists():
        return []

    watchlist = []
    skipped = 0
    with open(watchlist_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                watchlist.append(json.loads(line))
            except json.JSONDecodeError:
                skipped += 1
                continue
    if skipped:
        # A torn file reads as a shorter watchlist, which looks like a real one.
        _diag.warning("watchlist %s: %d unreadable line(s) skipped, %d kept",
                      watchlist_path, skipped, len(watchlist))

    return [item["ticker"] for item in watchlist]


# ─── Main (for testing) ─────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    pid = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"Loading portfolio state (portfolio_id={pid!r})...")
    state = load_portfolio_state(fetch_prices=False, portfolio_id=pid)

    print(f"\n  Portfolio:  {state.portfolio_id or '(default)'}")
    print(f"  Cash:       ${state.cash:,.2f}")
    print(f"  Positions:  {state.num_positions}")
    print(f"  Pos Value:  ${state.positions_value:,.2f}")
    print(f"  Equity:     ${state.total_equity:,.2f}")
    print(f"  Regime:     {state.regime.value}")
    print(f"  Timestamp:  {state.timestamp.isoformat()}")

    if not state.positions.empty:
        print(f"\n  Holdings:")
        for _, row in state.positions.iterrows():
            pnl_pct = row.get("unrealized_pnl_pct", 0)
            print(f"    {row['ticker']:6s}  {int(row['shares']):3d} shares  ${row['market_value']:>8.2f}  ({pnl_pct:+.1f}%)")
