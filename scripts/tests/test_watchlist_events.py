#!/usr/bin/env python3
"""Tests for watchlist_events append-only log."""
import hashlib
import shutil
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

import watchlist_events
from watchlist_events import record_watchlist_event, record_many, read_events


_TEST_PID = "_test_watchlist_events"

# The REAL tree, resolved independently of the module under test so the guard
# below cannot be fooled by the same bug it is checking for.
_REPO_PORTFOLIOS = Path(__file__).resolve().parent.parent.parent / "data" / "portfolios"


@pytest.fixture(autouse=True)
def _cleanup():
    """Sweep the repo-relative desk dir, before and after.

    `conftest._isolate_data_dir` points MCR_DATA_DIR at a fresh tmp_path per
    test, so the isolated location needs no cleanup. This sweeps the LIVE tree
    instead: a regression that writes there must not leave a stray dir behind
    for the next run to inherit. The guard tests are what fail; this only keeps
    the working tree from accumulating debris while they do.

    Deliberately does NOT call `_events_path()` — that helper mkdirs, so using
    it here would create the very directory the guards assert is absent.
    """
    def _sweep():
        for stray in _REPO_PORTFOLIOS.glob(_TEST_PID + "*"):
            shutil.rmtree(stray, ignore_errors=True)

    _sweep()
    yield
    _sweep()


def test_record_and_read_single_event():
    assert record_watchlist_event(_TEST_PID, "AAPL", "added",
                                   reason="scan:momentum", source="discovery")
    events = read_events(_TEST_PID)
    assert len(events) == 1
    assert events[0]["ticker"] == "AAPL"
    assert events[0]["type"] == "added"
    assert events[0]["reason"] == "scan:momentum"
    assert events[0]["source"] == "discovery"


def test_ticker_normalized_to_upper():
    record_watchlist_event(_TEST_PID, "aapl", "added")
    events = read_events(_TEST_PID, ticker="AAPL")
    assert len(events) == 1
    assert events[0]["ticker"] == "AAPL"


def test_invalid_kind_rejected():
    assert not record_watchlist_event(_TEST_PID, "AAPL", "weird_kind")
    assert read_events(_TEST_PID) == []


def test_filter_by_ticker():
    record_watchlist_event(_TEST_PID, "AAPL", "added")
    record_watchlist_event(_TEST_PID, "NVDA", "added")
    record_watchlist_event(_TEST_PID, "AAPL", "removed", reason="poor_performer")
    aapl = read_events(_TEST_PID, ticker="AAPL")
    assert len(aapl) == 2
    nvda = read_events(_TEST_PID, ticker="NVDA")
    assert len(nvda) == 1


def test_record_many_batch():
    n = record_many(_TEST_PID, [
        {"ticker": "AAPL", "type": "added", "reason": "x"},
        {"ticker": "NVDA", "type": "added", "reason": "y"},
        {"ticker": "INVALID"},  # missing type — skipped
    ])
    assert n == 2
    events = read_events(_TEST_PID)
    assert len(events) == 2


def test_missing_file_returns_empty():
    assert read_events(_TEST_PID) == []
    assert read_events(_TEST_PID, ticker="AAPL") == []


def test_concurrent_writes_under_flock():
    """Two threads each writing 10 events should produce 20 valid lines."""
    def _hammer(prefix):
        for i in range(10):
            record_watchlist_event(_TEST_PID, f"{prefix}{i}", "added", reason="concurrent")

    t1 = threading.Thread(target=_hammer, args=("A",))
    t2 = threading.Thread(target=_hammer, args=("B",))
    t1.start(); t2.start()
    t1.join(); t2.join()
    events = read_events(_TEST_PID)
    assert len(events) == 20
    tickers = sorted(e["ticker"] for e in events)
    assert tickers == sorted([f"A{i}" for i in range(10)] + [f"B{i}" for i in range(10)])


def test_record_failure_returns_false_without_raising():
    # Pass portfolio_id="" → record_watchlist_event short-circuits to False.
    assert not record_watchlist_event("", "AAPL", "added")


# ── path isolation (F3) ────────────────────────────────────────────────────
#
# `_DATA_DIR` used to be `Path(__file__).parent.parent / "data"`, fixed at
# IMPORT time and blind to MCR_DATA_DIR — the same class of defect that let an
# unisolated run empty the real 33 MB `.info` cache (see metadata_cache's
# module docstring). Here the damage is quieter: `_events_path()` mkdirs
# unconditionally, so merely READING a nonexistent portfolio's events created
# a directory in the live tree. Writing the test below against the unfixed
# module reproduced it — `data/portfolios/_never_existed_desk/` appeared from
# a single `read_events()` call.
#
# The rule is the one scan_health.py, market_store.py and ingest_daily.py
# already follow: resolve from MCR_DATA_DIR, per call, never at import.


def _event_files_and_dirs():
    """Fingerprint of the LIVE tree: every event log's hash, plus the dir set.

    Both halves matter. The hash catches an appended or rewritten event; the
    dir set catches `_events_path`'s mkdir, which leaves an empty directory and
    changes no file at all.
    """
    files = {
        str(p.relative_to(_REPO_PORTFOLIOS)): hashlib.md5(p.read_bytes()).hexdigest()
        for p in sorted(_REPO_PORTFOLIOS.glob("*/watchlist_events.jsonl"))
    }
    dirs = sorted(p.name for p in _REPO_PORTFOLIOS.iterdir() if p.is_dir())
    return files, dirs


def test_events_path_resolves_under_mcr_data_dir(tmp_path, monkeypatch):
    """The path contract itself, straight at the helper.

    Fails pre-fix: `_DATA_DIR` is an import-time repo-relative constant, so the
    resolved path ignores MCR_DATA_DIR entirely.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    resolved = watchlist_events._events_path(_TEST_PID)
    assert resolved == tmp_path / "portfolios" / _TEST_PID / "watchlist_events.jsonl"


def test_events_path_is_resolved_per_call_not_at_import(tmp_path, monkeypatch):
    """Moving MCR_DATA_DIR mid-process must move the file.

    A module that reads the env var once at import passes the test above (if it
    happens to be imported late enough) and fails this one. Per-call resolution
    is the actual contract — the API is long-running and the nightly ingest
    re-points roots under it.
    """
    first = tmp_path / "root_a"
    second = tmp_path / "root_b"
    monkeypatch.setenv("MCR_DATA_DIR", str(first))
    assert watchlist_events._events_path(_TEST_PID).is_relative_to(first)
    monkeypatch.setenv("MCR_DATA_DIR", str(second))
    assert watchlist_events._events_path(_TEST_PID).is_relative_to(second)


def test_writing_events_never_touches_the_live_tree(tmp_path, monkeypatch):
    """Every write entry point, against a real before/after fingerprint.

    Pre-fix this fails on the dir set: the writes land in
    `data/portfolios/_test_watchlist_events/`.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    before = _event_files_and_dirs()

    record_watchlist_event(_TEST_PID, "AAPL", "added", reason="isolation-probe")
    record_many(_TEST_PID, [{"ticker": "NVDA", "type": "removed", "reason": "x"}])

    assert _event_files_and_dirs() == before, "a write escaped into the live tree"
    # ...and the events really were written somewhere, so this is not vacuous.
    assert len(read_events(_TEST_PID)) == 2


def test_reading_a_missing_portfolio_creates_no_live_directory(tmp_path, monkeypatch):
    """`_events_path` mkdirs unconditionally, so a pure READ was destructive.

    A test that only exercised the WRITE path would have missed this entirely —
    the read side has no obvious side effect to look for.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    before = _event_files_and_dirs()

    assert read_events(_TEST_PID + "_absent") == []

    assert _event_files_and_dirs() == before, "a read created a live directory"


def test_the_fingerprint_helper_actually_detects_a_change(tmp_path):
    """Positive control for the guard above.

    Without this, a helper that silently returned `({}, [])` — e.g. after a
    typo'd glob — would make all three guards pass unconditionally.
    """
    before = _event_files_and_dirs()
    probe = _REPO_PORTFOLIOS / _TEST_PID
    try:
        probe.mkdir(parents=True, exist_ok=True)
        assert _event_files_and_dirs() != before, \
            "the fingerprint is blind to a new directory in the live tree"
    finally:
        shutil.rmtree(probe, ignore_errors=True)
    assert _event_files_and_dirs() == before
