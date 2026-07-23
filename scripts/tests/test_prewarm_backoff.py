#!/usr/bin/env python3
"""Transport correctness (Phase 2): a throttled prewarm must BACK OFF and STOP,
never fetch more.

2026-07-23: a 3mo prewarm at 1400/3000 tripped a coverage cliff that re-fetched
ALL 3000 at 1y — the recovery path treated "Yahoo refused us" as "we didn't ask
hard enough." These tests pin the two fixes: a circuit breaker that stops the
prewarm after N consecutive throttled chunks, and exponential backoff between
retries instead of a flat 5s.
"""
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import stock_discovery as sd


def test_backoff_is_exponential_and_capped():
    assert sd._backoff_seconds(0) == 0.0
    assert sd._backoff_seconds(1) == sd.BACKOFF_BASE_S
    assert sd._backoff_seconds(2) == sd.BACKOFF_BASE_S * 2
    assert sd._backoff_seconds(3) == sd.BACKOFF_BASE_S * 4
    # Capped — never grows without bound.
    assert sd._backoff_seconds(20) == sd.BACKOFF_CAP_S


def _bare_discovery():
    obj = sd.StockDiscovery.__new__(sd.StockDiscovery)
    obj._price_cache = {}
    return obj


def test_circuit_breaker_stops_a_throttled_prewarm(monkeypatch):
    """When every chunk comes back empty (throttled), the breaker must stop after
    CIRCUIT_BREAK_AFTER chunks — not grind through all of them."""
    monkeypatch.setattr(time, "sleep", lambda *_a, **_k: None)  # no real backoff waits
    calls = {"n": 0}

    def fake_download(chunk, **kwargs):
        calls["n"] += 1
        return pd.DataFrame()  # empty == throttled

    monkeypatch.setattr(sd, "cached_download", fake_download)
    obj = _bare_discovery()
    tickers = [f"T{i:03d}" for i in range(200)]  # 20 chunks at size 10
    obj._prewarm_cache(tickers, chunk_size=10, periods=("3mo",))

    assert calls["n"] == sd.CIRCUIT_BREAK_AFTER, (
        f"breaker should stop after {sd.CIRCUIT_BREAK_AFTER} throttled chunks, "
        f"but made {calls['n']} calls")


def test_healthy_prewarm_runs_all_chunks(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a, **_k: None)
    calls = {"n": 0}

    def fake_download(chunk, **kwargs):
        calls["n"] += 1
        idx = pd.date_range("2026-01-01", periods=3)
        cols = pd.MultiIndex.from_product([chunk, ["Close", "Open", "High", "Low", "Volume"]])
        return pd.DataFrame(1.0, index=idx, columns=cols)

    monkeypatch.setattr(sd, "cached_download", fake_download)
    obj = _bare_discovery()
    tickers = [f"T{i:03d}" for i in range(50)]  # 5 chunks at size 10
    obj._prewarm_cache(tickers, chunk_size=10, periods=("3mo",))

    assert calls["n"] == 5, "a healthy prewarm must run every chunk"
    assert len(obj._price_cache) == 50, "all tickers should be cached"


def test_partial_chunk_is_cached_even_when_a_later_chunk_throttles(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a, **_k: None)
    state = {"n": 0}

    def fake_download(chunk, **kwargs):
        state["n"] += 1
        if state["n"] == 1:
            idx = pd.date_range("2026-01-01", periods=3)
            cols = pd.MultiIndex.from_product([chunk, ["Close", "Open", "High", "Low", "Volume"]])
            return pd.DataFrame(1.0, index=idx, columns=cols)
        return pd.DataFrame()  # subsequent chunks throttled

    monkeypatch.setattr(sd, "cached_download", fake_download)
    obj = _bare_discovery()
    tickers = [f"T{i:03d}" for i in range(200)]
    obj._prewarm_cache(tickers, chunk_size=10, periods=("3mo",))

    # The first (successful) chunk's 10 tickers are cached; the breaker then trips.
    assert len(obj._price_cache) == 10
