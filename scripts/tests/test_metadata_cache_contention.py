#!/usr/bin/env python3
"""Genuine multi-process contention on the metadata cache's writer lock.

The other tests in this area are sequential — they prove reload-and-merge, but
a sequential call never actually contends for the `flock`, so they would still
pass if the lock were removed. These two do not:

  * `test_writer_blocks_while_lock_is_held` holds the sidecar lock in the
    parent and proves a child's write BLOCKS until it is released. Remove the
    flock and the child completes immediately — the assertion fails.
  * `test_two_concurrent_writers_both_survive` starts two processes on a
    barrier and has them interleave many writes. Without the lock, a
    reload-merge-replace cycle is a read-modify-write race and entries are
    lost.

Both are deterministic: synchronisation is by file barrier and lock state, not
by sleeping and hoping.
"""
import fcntl

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache as mc

SCRIPTS_DIR = Path(__file__).resolve().parent.parent


def _child_source(data_dir: Path, tickers, done_flag: Path, barrier: Path = None) -> str:
    """A standalone writer process. Runs outside pytest deliberately — it must
    exercise the real production code path, guard and all."""
    return textwrap.dedent(f"""
        import os, sys, time
        os.environ["MCR_DATA_DIR"] = {str(data_dir)!r}
        sys.path.insert(0, {str(SCRIPTS_DIR)!r})
        import metadata_cache as mc
        barrier = {str(barrier)!r} if {barrier is not None} else None
        if barrier:
            while not os.path.exists(barrier):
                time.sleep(0.005)
        for t in {list(tickers)!r}:
            mc.save_info_cache({{t: ({{"sector": "S" + t}}, float(len(t)))}})
        open({str(done_flag)!r}, "w").close()
    """)


def _run_child(source: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", source],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def test_writer_blocks_while_lock_is_held(tmp_path, monkeypatch):
    """Hold the sidecar lock; a real writer must not be able to proceed."""
    data_dir = tmp_path / "root"
    cache_file = data_dir / "yf_cache" / "stock_info_cache.pkl"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file = mc._lock_path(cache_file)
    done = tmp_path / "child.done"

    child_src = _child_source(data_dir, ["BLOCKED"], done)

    with open(lock_file, "a+") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        proc = _run_child(child_src)
        try:
            # Give the child ample time to start, import, and reach the lock.
            with pytest.raises(subprocess.TimeoutExpired):
                proc.wait(timeout=4)
            assert not done.exists(), (
                "child completed its write while the lock was held — the "
                "interprocess lock is not being taken")
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    # Released: the child must now finish promptly and its entry must land.
    proc.wait(timeout=20)
    assert proc.returncode == 0, proc.stderr.read().decode()[-2000:]
    assert done.exists()

    monkeypatch.setenv("MCR_DATA_DIR", str(data_dir))
    assert "BLOCKED" in mc.load_info_cache()


def test_two_concurrent_writers_both_survive(tmp_path, monkeypatch):
    """Two processes interleaving many writes: every entry from both must
    survive. Without the lock this is a lost-update race."""
    data_dir = tmp_path / "root"
    (data_dir / "yf_cache").mkdir(parents=True, exist_ok=True)
    barrier = tmp_path / "go"
    done_a, done_b = tmp_path / "a.done", tmp_path / "b.done"

    n = 40
    a_tickers = [f"A{i:03d}" for i in range(n)]
    b_tickers = [f"B{i:03d}" for i in range(n)]

    pa = _run_child(_child_source(data_dir, a_tickers, done_a, barrier))
    pb = _run_child(_child_source(data_dir, b_tickers, done_b, barrier))

    # Both children are spinning on the barrier; release them together.
    time.sleep(0.5)
    barrier.touch()

    for p in (pa, pb):
        p.wait(timeout=120)
        assert p.returncode == 0, p.stderr.read().decode()[-2000:]

    monkeypatch.setenv("MCR_DATA_DIR", str(data_dir))
    final = mc.load_info_cache()

    missing_a = [t for t in a_tickers if t not in final]
    missing_b = [t for t in b_tickers if t not in final]
    assert not missing_a and not missing_b, (
        f"lost updates under contention — missing {len(missing_a)} A-entries "
        f"and {len(missing_b)} B-entries of {n} each")
    assert len(final) == 2 * n


def test_lock_file_is_a_sidecar_not_the_target(tmp_path):
    """The lock must NOT be the cache file itself: the cache is replaced by
    rename on every write, so a held fd would point at an orphaned inode."""
    target = tmp_path / "yf_cache" / "stock_info_cache.pkl"
    assert mc._lock_path(target) != target
    assert mc._lock_path(target).name == "stock_info_cache.pkl.lock"
    assert mc._lock_path(target).parent == target.parent
