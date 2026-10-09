#!/usr/bin/env python3
"""Every per-desk file must follow the CURRENTLY resolved data root.

`data/portfolios/{id}/` is written by more than one module, and they did not
agree on how to find it:

  * `scan_health.py`      — `MCR_DATA_DIR` per call. Correct.
  * `watchlist_events.py` — repo-relative constant fixed at import. Fixed (F3).
  * `portfolio_lock.py`   — repo-relative constant fixed at import. Fixed here.

The import-time form is the same defect that let an unisolated run overwrite
the real 33 MB `.info` cache, and it is why stray `.write.lock` files
accumulated under the live `data/portfolios/` during test runs.

These tests are two-root and SAME-PROCESS on purpose. A module that reads the
env var once — at import, or into a cached module global — passes a
single-root test and fails these: the second root proves the resolution is
re-done per call rather than frozen by whatever happened to be set first.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import portfolio_lock
import scan_health
import watchlist_events
from portfolio_lock import portfolio_lock as lock

_PID = "_test_two_root_desk"

# Resolved independently of every module under test, so a guard cannot be
# fooled by the same bug it is checking for.
_REPO_PORTFOLIOS = Path(__file__).resolve().parent.parent.parent / "data" / "portfolios"


@pytest.fixture(autouse=True)
def _preserve_live_tree():
    """Detect escaped writes without deleting pre-existing fixture history."""
    before = _live_fingerprint()
    yield
    assert _live_fingerprint() == before


def _desk(root: Path) -> Path:
    return root / "portfolios" / _PID


def _live_fingerprint():
    """(files+hashes, dir names) of the real data/portfolios tree."""
    import hashlib
    files = {
        str(p.relative_to(_REPO_PORTFOLIOS)): hashlib.md5(p.read_bytes()).hexdigest()
        for p in sorted(_REPO_PORTFOLIOS.rglob("*")) if p.is_file()
    }
    dirs = sorted(str(p.relative_to(_REPO_PORTFOLIOS))
                  for p in _REPO_PORTFOLIOS.rglob("*") if p.is_dir())
    return files, dirs


# ── the two-root contract ──────────────────────────────────────────────────

def test_lock_and_health_follow_a_mid_process_root_change(tmp_path, monkeypatch):
    """Both files land in root A, then both land in root B, same process.

    Pre-fix this fails on `.write.lock`: `portfolio_lock._DATA_DIR` is bound at
    import to the repo tree, so the lock never appears under either root.
    """
    root_a, root_b = tmp_path / "root_a", tmp_path / "root_b"

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    with lock(_PID):
        pass
    scan_health.begin(_PID, universe_intended=10, board_before=1, config={})

    assert (_desk(root_a) / ".write.lock").exists(), "lock did not land in root A"
    assert (_desk(root_a) / ".scan_health.json").exists(), "health did not land in root A"

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    with lock(_PID):
        pass
    scan_health.begin(_PID, universe_intended=20, board_before=2, config={})

    assert (_desk(root_b) / ".write.lock").exists(), \
        "lock stayed on the first root after MCR_DATA_DIR moved"
    assert (_desk(root_b) / ".scan_health.json").exists(), \
        "health stayed on the first root after MCR_DATA_DIR moved"


def test_the_first_root_is_not_reused_or_mutated_after_the_move(tmp_path, monkeypatch):
    """Root A must be frozen once the process moves to root B.

    The assertion that actually discriminates is the CONTENT one: a module
    caching its root would keep writing `.scan_health.json` into root A, and a
    mere `exists()` check on root B could still pass if both were written.
    """
    root_a, root_b = tmp_path / "root_a", tmp_path / "root_b"

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    with lock(_PID):
        pass
    scan_health.begin(_PID, universe_intended=10, board_before=1, config={})
    # Pin BOTH files into root A before snapshotting. Without this the snapshot
    # would be `['.scan_health.json']` under a portfolio_lock regression and the
    # comparison below would hold trivially — the test would stop discriminating
    # the very bug it exists for.
    assert (_desk(root_a) / ".write.lock").exists(), "lock did not land in root A"
    a_snapshot = sorted(p.name for p in _desk(root_a).iterdir())
    a_health = (_desk(root_a) / ".scan_health.json").read_bytes()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    with lock(_PID):
        pass
    scan_health.begin(_PID, universe_intended=20, board_before=2, config={})

    assert sorted(p.name for p in _desk(root_a).iterdir()) == a_snapshot, \
        "a new file appeared in the abandoned root"
    assert (_desk(root_a) / ".scan_health.json").read_bytes() == a_health, \
        "the abandoned root was written through after the move"
    # ...and root B really holds the new state, so this is not vacuous.
    assert json.loads((_desk(root_b) / ".scan_health.json").read_text())["universe"] == 20
    assert scan_health.read(_PID)["universe"] == 20


def test_every_desk_writer_agrees_on_the_resolved_root(tmp_path, monkeypatch):
    """All three modules must resolve the SAME desk directory.

    Agreement is the property that matters: a desk whose lock lives in one root
    and whose events live in another is not locked at all.
    """
    root = tmp_path / "shared_root"
    monkeypatch.setenv("MCR_DATA_DIR", str(root))

    assert portfolio_lock._lock_path(_PID).parent == _desk(root)
    assert scan_health._path(_PID).parent == _desk(root)
    assert watchlist_events._events_path(_PID).parent == _desk(root)


# ── the live tree stays clean ──────────────────────────────────────────────

def test_locking_an_unknown_desk_creates_nothing_under_the_real_tree(tmp_path, monkeypatch):
    """`portfolio_lock` mkdirs its parent, so locking a desk that does not
    exist was enough to mint a directory in `data/portfolios/`."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    before = _live_fingerprint()

    with lock(_PID + "_absent"):
        pass

    assert _live_fingerprint() == before, "locking created a live directory"


def test_the_live_fingerprint_actually_detects_a_change(tmp_path, monkeypatch):
    """Positive control: a helper that silently returned `({}, [])` would make
    every guard above pass unconditionally."""
    import shutil
    # Exercise the same detector on a synthetic reference tree. The other
    # guards still fingerprint the real checkout, which is never writable.
    with monkeypatch.context() as probe_patch:
        reference = tmp_path / "reference-portfolios"
        reference.mkdir()
        probe_patch.setattr(sys.modules[__name__], "_REPO_PORTFOLIOS", reference)
        before = _live_fingerprint()
        probe = _REPO_PORTFOLIOS / (_PID + "_probe")
        try:
            probe.mkdir(parents=True, exist_ok=True)
            assert _live_fingerprint() != before, \
                "the fingerprint is blind to a new directory in the live tree"
        finally:
            shutil.rmtree(probe, ignore_errors=True)
        assert _live_fingerprint() == before
