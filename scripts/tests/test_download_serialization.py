#!/usr/bin/env python3
"""Concurrent yfinance downloads must be serialized process-wide.

2026-07-23 scan audit: yf.download's 60s timeout can abandon a live orchestrator
thread that keeps hammering Yahoo, and yfinance's result state (shared._DFS) is
a module global — so overlapping downloads amplify throttling and can
cross-contaminate. The worker must retain the process-wide lock after the caller
times out, while later callers fail fast until that transport really exits.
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


def test_timed_out_worker_blocks_successor_until_transport_exits(tmp_path, monkeypatch):
    """A hard timeout must not release exclusivity while curl is still alive."""
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(yfs, "_CACHED_DOWNLOAD_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(yfs, "_content_matches_tickers", lambda *a, **k: True)
    yfs._DOWNLOAD_STUCK.clear()

    release = threading.Event()
    first_started = threading.Event()
    active = {"n": 0, "max": 0, "calls": []}
    guard = threading.Lock()

    def fake_download(tickers, **kwargs):
        with guard:
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
            active["calls"].append(tickers)
        if tickers == "AAA":
            first_started.set()
            release.wait(timeout=2)
        with guard:
            active["n"] -= 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    monkeypatch.setattr(yfs.yf, "download", fake_download)

    first = yfs.cached_download("AAA", period="5d")
    assert first.empty
    assert first_started.is_set()
    assert yfs._DOWNLOAD_STUCK.is_set()

    # This call must not start another yf.download while AAA's abandoned
    # worker is still alive.
    second = yfs.cached_download("BBB", period="5d")
    assert second.empty
    assert active["calls"] == ["AAA"]
    assert active["max"] == 1

    release.set()
    deadline = time.time() + 2
    while yfs._DOWNLOAD_STUCK.is_set() and time.time() < deadline:
        time.sleep(0.01)
    assert not yfs._DOWNLOAD_STUCK.is_set()

    third = yfs.cached_download("BBB", period="5d")
    assert not third.empty
    assert active["calls"] == ["AAA", "BBB"]
    assert active["max"] == 1
