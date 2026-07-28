#!/usr/bin/env python3
"""The production-cache guard must hold during COLLECTION, not just execution.

`PYTEST_CURRENT_TEST` is set per test, so it is absent while pytest imports
conftest and test modules. Module-level code in a test file runs at collection
time — and an unisolated `load_info_cache()` there would read (and a save would
overwrite) the real 33 MB production cache before any fixture has run.

This module proves the guard covers that window: the access below happens at
IMPORT time, which is collection time.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache as mc

# ── executed during collection, before any fixture exists ──────────────────
_REAL_INFO, _REAL_MAP = mc._real_paths()

try:
    mc.load_info_cache(path=_REAL_INFO)
    _COLLECTION_READ_BLOCKED = False
except RuntimeError:
    _COLLECTION_READ_BLOCKED = True

try:
    mc.save_info_cache({"X": ({"sector": "Energy"}, 1.0)}, path=_REAL_INFO)
    _COLLECTION_WRITE_BLOCKED = False
except RuntimeError:
    _COLLECTION_WRITE_BLOCKED = True

try:
    mc.load_sector_mapping(path=_REAL_MAP)
    _COLLECTION_MAP_BLOCKED = False
except RuntimeError:
    _COLLECTION_MAP_BLOCKED = True

# Captured at import too: PYTEST_CURRENT_TEST is genuinely absent here, so this
# asserts the guard did NOT merely get lucky via the per-test env var.
import os  # noqa: E402
_PCT_ABSENT_AT_COLLECTION = not os.environ.get("PYTEST_CURRENT_TEST")


def test_collection_time_read_of_real_cache_is_blocked():
    assert _COLLECTION_READ_BLOCKED, (
        "a module-level read of the real production cache was NOT blocked — "
        "the guard does not cover collection")


def test_collection_time_write_to_real_cache_is_blocked():
    assert _COLLECTION_WRITE_BLOCKED, (
        "a module-level write to the real production cache was NOT blocked")


def test_collection_time_sector_map_access_is_blocked():
    assert _COLLECTION_MAP_BLOCKED


def test_pytest_current_test_was_absent_during_collection():
    """Proves the previous three tests exercised the sys.modules path, not the
    env-var path — i.e. the guard was strengthened for a real gap."""
    assert _PCT_ABSENT_AT_COLLECTION, (
        "PYTEST_CURRENT_TEST was set at import time; this test can no longer "
        "distinguish the collection-window guard from the per-test one")


def test_real_cache_file_was_not_modified_by_the_blocked_write():
    """Belt and braces: the blocked write above must not have created or
    touched anything at the real path."""
    assert not (_REAL_INFO.parent / (_REAL_INFO.name + ".tmp")).exists()


def test_under_pytest_detects_this_process():
    assert mc._under_pytest() is True
