#!/usr/bin/env python3
"""The yfinance rate-limit signal must be captured, classified, and silent.

Before this, stock_discovery silenced the yfinance logger to CRITICAL, so
cached_download could not tell a 429 from a delisting from an empty result —
which is why a throttled scan responded by fetching MORE.
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yf_throttle as yt


def test_classifies_each_signal_into_its_own_bucket():
    yt.install_throttle_monitor()
    yt.reset_throttle_stats()
    log = logging.getLogger("yfinance")
    log.error("YFRateLimitError('Too Many Requests. Rate limited. Try after a while.')")
    log.error("HTTP Error 429")
    log.error("$ABCD: possibly delisted; no price data found (period=3mo)")
    log.error("curl: (6) getaddrinfo() thread failed to start")
    s = yt.get_throttle_stats()
    assert s["throttle"] == 2, s
    assert s["missing"] == 1, s
    assert s["transport"] == 1, s
    assert s["total"] == 4, s


def test_classifies_the_wording_yfinance_1_8_logs():
    """Lines captured from yfinance 1.8.0 (2026-11-09): a missing symbol and a
    rate-limited download. The scan's circuit breaker reads only `throttle`, so
    a rate limit must still land there after an upgrade changes the wording."""
    yt.install_throttle_monitor()
    yt.reset_throttle_stats()
    log = logging.getLogger("yfinance")
    log.error('HTTP Error 404: {"quoteSummary":{"result":null,"error":{"code":"Not Found",'
              '"description":"Quote not found for symbol: ZZZQQNOTREAL"}}}')
    log.error("$ZZZQQNOTREAL: No data found, symbol may be delisted")
    log.error("['ZZZQQNOTREAL']: No data found, symbol may be delisted")
    s = yt.get_throttle_stats()
    assert (s["throttle"], s["missing"], s["transport"]) == (0, 3, 0), s

    yt.reset_throttle_stats()
    log.warning("Crumb fetch rate-limited (HTTP 429), continuing without crumb")
    log.error("\n3 Failed downloads:")
    log.error("['PHR', 'AAPL', 'MSFT']: YFRateLimitError('Too Many Requests. "
              "Rate limited. Try after a while.')")
    s = yt.get_throttle_stats()
    assert (s["throttle"], s["missing"], s["transport"]) == (2, 0, 1), s


def test_reset_zeroes_the_counters():
    yt.install_throttle_monitor()
    logging.getLogger("yfinance").error("429 Too Many Requests")
    yt.reset_throttle_stats()
    assert yt.get_throttle_stats() == {"throttle": 0, "missing": 0, "transport": 0, "total": 0}


def test_signal_does_not_propagate_to_stdout():
    """propagate=False keeps yfinance error lines off the root logger — the
    quiet output the original CRITICAL silencing wanted, without going blind."""
    yt.install_throttle_monitor()
    assert logging.getLogger("yfinance").propagate is False


def test_install_is_idempotent():
    yt.install_throttle_monitor()
    yt.install_throttle_monitor()
    n = len([h for h in logging.getLogger("yfinance").handlers
             if isinstance(h, yt._ThrottleMonitor)])
    assert n == 1, f"expected exactly one monitor handler, found {n}"


def test_malformed_record_counts_as_transport_not_crash():
    yt.install_throttle_monitor()
    yt.reset_throttle_stats()
    log = logging.getLogger("yfinance")
    # A record whose args don't match its format string raises in getMessage();
    # it must be swallowed, not propagated as an exception.
    log.error("value is %d and %d", 1)  # missing one arg
    s = yt.get_throttle_stats()
    assert s["total"] == 1 and s["transport"] == 1, s
