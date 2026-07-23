#!/usr/bin/env python3
"""Concurrent yfinance downloads must be serialized process-wide.

2026-07-23 scan audit: yf.download's 60s timeout abandons a live orchestrator
thread that keeps hammering Yahoo, and yfinance's result state (shared._DFS) is
a module global — so overlapping downloads amplify throttling and can
cross-contaminate. A process-wide lock around the actual download bounds the
blast radius: at most one download's worth of Yahoo load in flight from MCR at
a time. (True thread cancellation is impossible in CPython; the full transport
rewrite — token bucket, circuit breaker, right-sized chunks — is Phase 2.)
"""
import sys
import threading
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yf_session as yfs


def test_concurrent_downloads_do_not_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(yfs, "_content_matches_tickers", lambda *a, **k: True)

    active = {"n": 0, "max": 0}
    guard = threading.Lock()

    def fake_download(tickers, **kwargs):
        with guard:
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
        time.sleep(0.1)
        with guard:
            active["n"] -= 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    monkeypatch.setattr(yfs.yf, "download", fake_download)

    # Four DISTINCT tickers -> four distinct cache keys -> four distinct per-key
    # locks, so the only thing that can serialize them is the download lock.
    threads = [
        threading.Thread(target=lambda s=s: yfs.cached_download(s, period="5d"))
        for s in ("AAA", "BBB", "CCC", "DDD")
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert active["max"] == 1, f"downloads overlapped: peak concurrency {active['max']}"


def test_download_lock_exists():
    assert hasattr(yfs, "_DOWNLOAD_LOCK")
    assert isinstance(yfs._DOWNLOAD_LOCK, type(threading.Lock()))
