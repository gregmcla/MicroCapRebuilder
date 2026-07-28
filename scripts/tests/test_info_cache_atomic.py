#!/usr/bin/env python3
"""The 33 MB info cache must be written atomically, and must not lose a
concurrent writer's entries.

2026-07-23 scan audit: `_save_disk_info_cache` did `open(f,'wb'); pickle.dump`
directly on a 33 MB / 5,528-ticker file, rewritten at the end of every desk's
info prewarm (7x per cron run). A crash or `kill -9` mid-write — exactly what a
watchdog pkill during a scan produces — truncates the file, and the next scan
loses all 5,528 fundamentals and re-scrapes thousands of `.info` calls: a second
amplification spiral stacked on the first. A tmp + atomic replace makes a
partial write impossible.

Metadata-cache seam (Stage 0): the write path moved out of stock_discovery into
`scripts/metadata_cache.py`, the single owner of this file. Atomicity is
unchanged and still asserted here, through StockDiscovery's delegating
classmethod. Two properties are new — writes reload-and-merge under an
interprocess lock (so ingest_daily's nightly slice and a maintenance backfill
cannot clobber each other), and the module refuses to touch the real production
cache from a test at all.
"""
import pickle
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache
import stock_discovery as sd


def test_failed_write_leaves_existing_cache_intact(tmp_path):
    cache_file = tmp_path / "yf_cache" / "stock_info_cache.pkl"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    good = {"AAPL": ({"sector": "Technology", "marketCap": 3_000_000_000}, 111.0)}
    with open(cache_file, "wb") as f:
        pickle.dump(good, f)

    with patch.object(metadata_cache, "_PATH_OVERRIDE", tmp_path):
        sd.StockDiscovery._disk_info_cache = {"NVDA": ({"sector": "Technology"}, 222.0)}
        # Simulate a crash mid-serialization.
        with patch.object(metadata_cache.pickle, "dump",
                          side_effect=RuntimeError("killed mid-write")):
            try:
                sd.StockDiscovery._save_disk_info_cache()
            except RuntimeError:
                pass  # surfacing or swallowing both fine; the file must survive

    # The original 33MB-equivalent file is intact and still loads.
    with open(cache_file, "rb") as f:
        restored = pickle.load(f)
    assert restored == good, "a failed write corrupted the existing info cache"
    # No stray tmp file left behind.
    assert list(cache_file.parent.glob("*.tmp")) == [], "temp file not cleaned up"


def test_successful_write_persists_content(tmp_path):
    with patch.object(metadata_cache, "_PATH_OVERRIDE", tmp_path):
        payload = {"MSFT": ({"sector": "Technology"}, 333.0)}
        sd.StockDiscovery._disk_info_cache = payload
        sd.StockDiscovery._save_disk_info_cache()
        assert metadata_cache.load_info_cache() == payload
    assert list((tmp_path / "yf_cache").glob("*.tmp")) == []


def test_write_merges_over_concurrent_on_disk_entries(tmp_path):
    """The lost-update case the interprocess lock + reload-before-merge exists
    for: this process loaded the cache, ANOTHER process (ingest_daily's nightly
    slice) added entries, then this process saves its older view. Before the
    merge, the whole-dict overwrite silently dropped the other writer's work."""
    with patch.object(metadata_cache, "_PATH_OVERRIDE", tmp_path):
        mine = {"AAA": ({"sector": "Energy"}, 100.0)}
        metadata_cache.save_info_cache(mine)

        # Another process writes an unrelated ticker in the meantime.
        metadata_cache.save_info_cache({"BBB": ({"sector": "Utilities"}, 200.0)})

        # This process now saves its stale view — BBB must survive.
        metadata_cache.save_info_cache(mine)

        merged = metadata_cache.load_info_cache()
    assert merged["AAA"] == ({"sector": "Energy"}, 100.0)
    assert merged["BBB"] == ({"sector": "Utilities"}, 200.0), \
        "concurrent writer's entry was clobbered"


def test_newer_record_wins_on_merge(tmp_path):
    with patch.object(metadata_cache, "_PATH_OVERRIDE", tmp_path):
        metadata_cache.save_info_cache({"AAA": ({"sector": "Energy"}, 100.0)})
        metadata_cache.save_info_cache({"AAA": ({"sector": "Technology"}, 500.0)})
        assert metadata_cache.load_info_cache()["AAA"] == (
            {"sector": "Technology"}, 500.0)


def test_older_record_does_not_overwrite_newer(tmp_path):
    with patch.object(metadata_cache, "_PATH_OVERRIDE", tmp_path):
        metadata_cache.save_info_cache({"AAA": ({"sector": "Technology"}, 500.0)})
        metadata_cache.save_info_cache({"AAA": ({"sector": "Energy"}, 100.0)})
        assert metadata_cache.load_info_cache()["AAA"] == (
            {"sector": "Technology"}, 500.0)
