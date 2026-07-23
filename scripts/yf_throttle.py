#!/usr/bin/env python3
"""Restore the rate-limit signal yfinance emits and MCR was throwing away.

Background (2026-07-23 scan audit). `stock_discovery.py:42` did
`logging.getLogger("yfinance").setLevel(logging.CRITICAL)` to keep bare error
lines out of API output. But that logger is the ONLY channel carrying Yahoo's
429 / "Too Many Requests" and 404 / "possibly delisted" signals — `yf.download`
never raises them; it collects per-ticker errors and emits them through this
logger. Silencing it left `cached_download` unable to tell:

  - "rate limited, back off"   (429)
  - "delisted, stop asking"    (404 / no data)
  - "network/thread failure"   (transport)
  - "genuinely empty"

apart — all four arrived as an empty DataFrame. So the only available response
to being throttled was to fetch MORE (the amplification loop that hung the
2026-07-23 max2 scan).

This installs a `logging.Handler` on the yfinance logger that CLASSIFIES each
record into throttle / missing / transport counters and then SWALLOWS it (no
propagation), so the signal is captured without the stdout spam that motivated
the original silencing.

Phase 0 scope: RESTORE the signal only. Consuming it — gating the 1y fallback
on `throttle == 0`, a circuit breaker, a token bucket — is Phase 2. The
counters are process-wide; a scan resets them at its start and reads them at
its end.
"""
import logging
import re
import threading

# Ordered most-specific first; a record is counted in exactly one bucket.
_THROTTLE_RE = re.compile(r"429|too many requests|rate.?limit", re.I)
_MISSING_RE = re.compile(
    r"possibly delisted|no data found|no price data|404|symbol may be delisted", re.I
)

_lock = threading.Lock()
_stats = {"throttle": 0, "missing": 0, "transport": 0, "total": 0}
_installed = False


class _ThrottleMonitor(logging.Handler):
    """Counts yfinance error records by class, then discards them."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
        except Exception:
            # A malformed record must never break a scan; count it as noise.
            with _lock:
                _stats["total"] += 1
                _stats["transport"] += 1
            return
        with _lock:
            _stats["total"] += 1
            if _THROTTLE_RE.search(msg):
                _stats["throttle"] += 1
            elif _MISSING_RE.search(msg):
                _stats["missing"] += 1
            else:
                _stats["transport"] += 1


def install_throttle_monitor() -> None:
    """Attach the classifying handler to the yfinance logger (idempotent).

    Replaces the CRITICAL silencing. WARNING/ERROR records reach the handler
    and are counted; `propagate = False` keeps them off stdout, preserving the
    quiet output the original silencing wanted.
    """
    global _installed
    if _installed:
        return
    logger = logging.getLogger("yfinance")
    logger.setLevel(logging.WARNING)
    logger.addHandler(_ThrottleMonitor())
    logger.propagate = False
    _installed = True


def get_throttle_stats() -> dict:
    """Snapshot of the classified counters since the last reset."""
    with _lock:
        return dict(_stats)


def reset_throttle_stats() -> None:
    """Zero the counters — call at the start of a scan."""
    with _lock:
        for k in _stats:
            _stats[k] = 0
