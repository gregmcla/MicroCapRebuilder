#!/usr/bin/env python3
"""The 33 MB info cache must be written atomically.

2026-07-23 scan audit: `_save_disk_info_cache` did `open(f,'wb'); pickle.dump`
directly on a 33 MB / 5,528-ticker file, rewritten at the end of every desk's
info prewarm (7x per cron run). A crash or `kill -9` mid-write — exactly what a
watchdog pkill during a scan produces — truncates the file, and the next scan
loses all 5,528 fundamentals and re-scrapes thousands of `.info` calls: a second
amplification spiral stacked on the first. A tmp + atomic replace makes a
partial write impossible.
"""
import pickle
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import stock_discovery as sd


def test_failed_write_leaves_existing_cache_intact(tmp_path):
    cache_file = tmp_path / "stock_info_cache.pkl"
    good = {"AAPL": ({"sector": "Technology", "marketCap": 3_000_000_000}, 111.0)}
    with open(cache_file, "wb") as f:
        pickle.dump(good, f)

    with patch.object(sd.StockDiscovery, "_INFO_DISK_CACHE_DIR", tmp_path), \
         patch.object(sd.StockDiscovery, "_INFO_DISK_CACHE_FILE", cache_file):
        sd.StockDiscovery._disk_info_cache = {"NVDA": ({"sector": "Technology"}, 222.0)}
        # Simulate a crash mid-serialization.
        with patch.object(sd.pickle, "dump", side_effect=RuntimeError("killed mid-write")):
            try:
                sd.StockDiscovery._save_disk_info_cache()
            except RuntimeError:
                pass  # surfacing or swallowing both fine; the file must survive

    # The original 33MB-equivalent file is intact and still loads.
    with open(cache_file, "rb") as f:
        restored = pickle.load(f)
    assert restored == good, "a failed write corrupted the existing info cache"
    # No stray tmp file left behind.
    assert list(tmp_path.glob("*.tmp")) == [], "temp file not cleaned up"


def test_successful_write_replaces_content(tmp_path):
    cache_file = tmp_path / "stock_info_cache.pkl"
    with patch.object(sd.StockDiscovery, "_INFO_DISK_CACHE_DIR", tmp_path), \
         patch.object(sd.StockDiscovery, "_INFO_DISK_CACHE_FILE", cache_file):
        payload = {"MSFT": ({"sector": "Technology"}, 333.0)}
        sd.StockDiscovery._disk_info_cache = payload
        sd.StockDiscovery._save_disk_info_cache()
    with open(cache_file, "rb") as f:
        assert pickle.load(f) == payload
    assert list(tmp_path.glob("*.tmp")) == []
