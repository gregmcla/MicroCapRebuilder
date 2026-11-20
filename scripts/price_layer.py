#!/usr/bin/env python3
"""
The one way to ask for market data.

Price fetching has been MCR's most frequent source of incidents, and each fix
used to land on one path and miss the others. Callers go through this module so
a guard added here reaches all of them. It owns no cache and makes no new
decisions: it wraps the existing ones.

    Ask for                      Use                          Goes through
    Daily bars                   daily_bars                   yf_session.cached_download
    Bars at any interval         interval_bars                yf_session.cached_download
    Bars newer than the cache    live_bars                    yf_session.uncached_download
    Index close history          index_history                yfinance Ticker.history
    Current price, prior close   fetch_prices_batch           live_bars, 5d daily
    Extended-hours print         fetch_extended_hours_prices  live_bars, 1m
    Last observed print          fetch_last_observed_prices   live_bars, 1m
    Benchmark level              fetch_benchmark_value        live_bars, index guards
    Public.com quotes            live_quotes                  public_quotes.fetch_live_quotes
    Company info                 company_info                 yfinance Ticker.info

Guards every caller gets from the paths underneath:
  * Never cache an empty result (a failed fetch is retried, not remembered).
  * Never accept a frame labelled for another ticker (HUT@$74, the benchmark
    column holding position prices).
  * Never overlap a Yahoo download (process-wide lock, stuck-transport latch).
  * Never ask Public.com outside the regular session (2026-07-05: weeks-old
    quotes corrupted 27 positions). See ``live_quotes``.

Deliberately not here: the local Parquet bar store. It is scan-only and lives in
``StockDiscovery._load_universe_from_store()``; serving it from a shared helper
is how it would leak into a stop or a fill, so ``allow_store`` is refused below.
"""

import math
from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from logging_setup import get_logger as _get_diag_logger
from price_sanity import (
    MAX_PLAUSIBLE_INDEX_DAILY_MOVE,
    MIN_PLAUSIBLE_INDEX_LEVEL,
    crash_move_is_plausible,
    daily_close_is_bad_tick,
)
import yf_session

_diag = _get_diag_logger(__name__)

# A simulated off-session fill may fall back only to an actually observed
# one-minute market bar inside this window. Seven calendar days spans an
# ordinary weekend plus common US-market holiday closures while remaining
# finite and auditable. Daily bars, portfolio caches, and proposal prices are
# deliberately outside this contract.
LAST_OBSERVED_MAX_AGE_SECONDS = 7 * 24 * 60 * 60


def daily_bars(tickers, period="1y", **kwargs):
    """Cached OHLCV frame, empty on failure. Keyword arguments go to yfinance.

    The cache key includes every keyword, so a caller keeps its cache entries
    only by keeping its exact arguments.
    """
    if "allow_store" in kwargs:
        raise TypeError("the bar store is scan-only and never served by price_layer")
    return yf_session.cached_download(tickers, period=period, **kwargs)


def interval_bars(tickers, *, period, interval, **kwargs):
    """``daily_bars`` at an explicit bar size, such as a 5-minute chart."""
    return daily_bars(tickers, period=period, interval=interval, **kwargs)


def live_bars(tickers, period="1d", *, timeout_s=20, **kwargs):
    """OHLCV frame that never reads or writes the disk cache. For live pricing."""
    return yf_session.uncached_download(tickers, period=period, timeout_s=timeout_s, **kwargs)


def index_history(symbol, period):
    """Close history from ``Ticker.history``, outside the shared download lock.

    Raises what yfinance raises. The Ticker API keeps no shared result map, so
    the header's market-index tiles need neither the lock nor the bars cache.
    """
    return yf.Ticker(symbol).history(period=period)


def live_quotes_available(session_status):
    """True when Public.com is configured and may be asked in this session."""
    try:
        import public_quotes
        configured = public_quotes.is_configured()
    except ImportError:
        return False
    return configured and session_status == "OPEN"


def live_quotes(tickers, *, session_status):
    """Public.com quotes as ``(prices, failures)``, regular session only.

    Outside the regular session every ticker is a failure and Public.com is not
    called. It has no edge over Yahoo's last close when the market is closed,
    and it serves stale quotes then (2026-07-05).
    """
    if session_status != "OPEN":
        return {}, list(tickers)
    import public_quotes
    return public_quotes.fetch_live_quotes(tickers)


def company_info(ticker):
    """Yahoo's ``.info`` dict for one ticker, uncached. Raises what yfinance raises.

    Needs a per-ticker timeout around it on any path that must not hang; each
    caller still owns its own deadline and failure handling.
    """
    return yf.Ticker(ticker).info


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


def session_change(current_price, prev_close, today_close, shares):
    """Day change as ``(regular, regular_pct, extended, extended_pct)``, or None.

    None means there is no usable prior close, and the caller must not write
    the day-change columns: a throttled Yahoo would otherwise overwrite correct
    values with zero (never write them when ``prev_close`` is None).
    """
    if today_close and today_close > 0 and prev_close and prev_close > 0:
        # Have both — full split available.
        return (
            (today_close - prev_close) * shares,
            ((today_close - prev_close) / prev_close) * 100,
            (current_price - today_close) * shares,
            ((current_price - today_close) / today_close) * 100,
        )
    if prev_close and prev_close > 0:
        # No today_close (yfinance lag) — attribute entire move to regular session.
        # During the session this is correct; in the post-close lag window it
        # slightly conflates session + early AH but resolves once yfinance refreshes.
        return (
            (current_price - prev_close) * shares,
            ((current_price - prev_close) / prev_close) * 100,
            0.0,
            0.0,
        )
    return None


def _et_now() -> datetime:
    return datetime.now(ZoneInfo("America/New_York"))


def _newest_closes_from_one_day_bars(tickers: list, session) -> dict:
    """``{ticker: close}`` for ``session`` from Yahoo's one-day daily series.

    Yahoo's five-day daily series leaves the newest close blank in the evening
    while its one-day series still carries it: on 2026-11-09 from 20:43 ET every
    one of 47 holdings had a blank 11-09 close in the 5-day series, and the
    1-day series returned the official close for all 47. Only a bar dated
    ``session`` is accepted, and only once that session's regular hours have
    begun, so an older day's close or a pre-market print can never stand in.
    """
    session_date = pd.Timestamp(session).date()
    now = _et_now()
    if session_date > now.date():
        return {}
    if session_date == now.date() and (now.hour, now.minute) < (9, 30):
        return {}
    df = live_bars(tickers, period="1d", timeout_s=30, progress=False, auto_adjust=True)
    if df.empty or "Close" not in df:
        return {}
    close_col = df["Close"]
    found = {}
    for ticker in tickers:
        if isinstance(close_col, pd.Series):
            series = close_col if len(tickers) == 1 else None
        elif ticker in close_col.columns:
            series = close_col[ticker]
        else:
            series = None
        if series is None or series.empty:
            continue
        if pd.Timestamp(series.index[-1]).date() != session_date:
            continue
        try:
            value = float(series.iloc[-1])
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            found[ticker] = value
    return found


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

    # {ticker: (prior session's close or None, date of its last non-blank bar)}
    blank_newest: dict = {}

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
        # A blank newest bar must not turn the day before into today: dropping it would
        # book the older close as the price and the older move as the day change (Yahoo
        # did this to 4 of 14 names on 2026-11-06). The ticker fails here and keeps its
        # last saved mark unless _recover_blank_newest finds that session's own close.
        if vals.index[-1] != close_col.index[-1]:
            prior_session = len(close_col.index) >= 2 and vals.index[-1] == close_col.index[-2]
            blank_newest[ticker] = (float(vals.iloc[-1]) if prior_session else None, vals.index[-1])
            return None, None
        return _checked(ticker, float(vals.iloc[-1]), float(vals.iloc[-2]) if len(vals) >= 2 else None)

    def _checked(ticker, current, prev):
        if prev and prev > 0 and current > 0:
            ratio = current / prev
            if daily_close_is_bad_tick(ratio):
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
    df = live_bars(tickers, period="5d", timeout_s=60,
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

            if blank_newest:
                session = close_col.index[-1]
                try:
                    recovered = _newest_closes_from_one_day_bars(list(blank_newest), session)
                except Exception as e:
                    _diag.warning("one-day close lookup failed for %d tickers: %s", len(blank_newest), e)
                    recovered = {}
                for ticker, (prior_close, _last) in blank_newest.items():
                    if ticker not in recovered:
                        continue
                    current, prev = _checked(ticker, recovered[ticker], prior_close)
                    if not current:
                        continue
                    _diag.info("newest close for %s was blank in the 5-day series; "
                               "took %s's close $%.2f from the 1-day series", ticker,
                               pd.Timestamp(session).date(), current)
                    prices[ticker] = current
                    if today_was_trading_day and prev and prev > 0:
                        prev_closes[ticker] = prev
                    if last_trade_date_is_today:
                        today_closes[ticker] = current
    except Exception as e:
        _diag.warning("batch price fetch failed for %d tickers, falling back to "
                      "one-by-one fetches: %s", len(tickers), e)
        # Fall back to individual fetches
        for ticker in tickers:
            try:
                single_df = live_bars(ticker, period="5d",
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

    for ticker, (_prior, last_bar) in blank_newest.items():
        if ticker not in prices:
            _diag.warning("no %s bar for %s (last is %s), treated as a failed fetch",
                          df.index[-1] if not df.empty else "newest", ticker, last_bar)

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

    df = live_bars(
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

    df = live_bars(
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

    Uncached (2026-11-19): it used `daily_bars`, whose cache keeps a frame 4h in
    session and 12h after it. The 09:32 update cached a 5-day frame ending in
    the still-open session; the 12:00 and 16:15 runs reused it, so the saved
    level was the morning print, not the close (MAX 2026-11-19: 7406.57 against
    a 7175.83 ^GSPC close, 3.2% off; 75-100% of live rows since late July). The
    after-ingest true-up keeps `benchmark_value` as saved, so nothing corrected
    it. `live_bars` never reads or writes the cache and keeps the same
    mismatched-ticker guard, so each run records the level at that moment.

    Args:
        config: desk config; reads `benchmark_symbol`.
        last_good: most recent trusted level for this symbol, when known.
    """
    symbol = config.get("benchmark_symbol", "^RUT")
    try:
        df = live_bars(symbol, period="5d", interval="1d", progress=False)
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

    if value < MIN_PLAUSIBLE_INDEX_LEVEL:
        _diag.warning(
            "benchmark %s came back at %.2f — below any index level, discarding "
            "(this is the wrong-ticker class)", symbol, value
        )
        return None

    if last_good and last_good > 0:
        move = abs(value / last_good - 1.0)
        if move > MAX_PLAUSIBLE_INDEX_DAILY_MOVE:
            _diag.warning(
                "benchmark %s moved %.1f%% vs last good %.2f -> %.2f, discarding "
                "as bad data", symbol, 100 * move, last_good, value
            )
            return None

    return value
