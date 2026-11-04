#!/usr/bin/env python3
"""
The one way to ask for market data.

Price fetching has been MCR's most frequent source of incidents, and each fix
used to land on one path and miss the others. Callers go through this module so
a guard added here reaches all of them. It owns no cache and makes no new
decisions: it wraps the existing ones.

    Ask for                 Use                Goes through
    Daily bars              daily_bars         yf_session.cached_download
    Bars at any interval    interval_bars      yf_session.cached_download
    A bar newer than cache  live_bars          yf_session.uncached_download
    Index close history     index_history      yfinance Ticker.history
    Public.com quotes       live_quotes        public_quotes.fetch_live_quotes
    Company info            company_info       yfinance Ticker.info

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

import yfinance as yf

import yf_session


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
    except ImportError:
        return False
    return public_quotes.is_configured() and session_status == "OPEN"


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
