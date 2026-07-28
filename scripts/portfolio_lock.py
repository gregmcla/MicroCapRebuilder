"""Per-portfolio file lock for cross-process write coordination.

Why: cron jobs (update.sh, analyze.sh) and the API process can read+modify+write
positions.csv / transactions.csv / watchlist.jsonl concurrently. The atomic
tmp+replace pattern protects against in-process tearing but NOT cross-process
last-writer-wins races. fcntl.flock blocks across processes AND threads, and
the kernel releases automatically on process death.

Usage:
    from portfolio_lock import portfolio_lock

    with portfolio_lock(portfolio_id):
        # read-modify-write — guaranteed exclusive across processes
        ...

The lock file lives at {MCR_DATA_DIR}/portfolios/{id}/.write.lock — created
lazily.
"""

import fcntl
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional


def _portfolios_dir() -> Path:
    """Resolved per call from MCR_DATA_DIR, never cached at import.

    The same rule `scan_health.py`, `watchlist_events.py`, `market_store.py`
    and `ingest_daily.py` use — one contract for every file under a desk's
    directory, so a lock and the data it protects can never end up in
    different roots. A desk whose lock lives in one root and whose CSVs live
    in another is not locked at all.

    This used to be a module-level `Path(__file__).parent.parent / "data" /
    "portfolios"`, bound at import and blind to MCR_DATA_DIR — the same defect
    that let an unisolated run overwrite the real 33 MB `.info` cache. Here it
    meant `.write.lock` files accumulated under the LIVE `data/portfolios/`
    during test runs (the lock's `mkdir(parents=True)` mints the desk
    directory), and that an isolated test could believe it was serialising
    against a lock it did not actually share.
    """
    return Path(os.environ.get("MCR_DATA_DIR")
                or (Path(__file__).parent.parent / "data")) / "portfolios"

# Per-thread reentrancy bookkeeping. flock treats every open fd as an
# independent lock holder — even within one process/thread — so a nested
# `with portfolio_lock(pid)` (e.g. execute's whole-RMW lock around
# save_transactions_batch, which locks internally) would self-deadlock
# without this. Only the outermost frame per (thread, portfolio) touches
# the kernel lock; inner frames just bump a depth counter.
_local = threading.local()


def _lock_path(portfolio_id: str) -> Path:
    return _portfolios_dir() / portfolio_id / ".write.lock"


@contextmanager
def portfolio_lock(portfolio_id: Optional[str]):
    """Reentrant (per-thread) exclusive lock on a portfolio's writes.

    If portfolio_id is None or empty, this is a no-op (some legacy code
    paths don't carry a portfolio_id). Lock acquisition blocks until the
    holder releases — fine for the typical seconds-long write critical
    section, would need timeout handling if writes ever became long.

    Hold it across the FULL read-modify-write cycle (load → mutate → save),
    not just the save — a lock around the write alone still allows
    last-writer-wins erasure from state loaded before acquisition
    (the 2026-07-05 ledger lost-update audit finding).
    """
    if not portfolio_id:
        yield
        return

    if not hasattr(_local, "held"):
        _local.held = {}  # portfolio_id -> [depth, file_object]

    entry = _local.held.get(portfolio_id)
    if entry is not None:
        # Re-entrant acquire in the same thread: bump depth, no kernel call.
        entry[0] += 1
        try:
            yield
        finally:
            entry[0] -= 1
        return

    lock_file = _lock_path(portfolio_id)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    # Open in append mode so the file is created if missing without
    # truncating an existing one. The fd is what flock attaches to.
    f = open(lock_file, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX)  # blocks until acquired
        _local.held[portfolio_id] = [1, f]
        try:
            yield
        finally:
            del _local.held[portfolio_id]
            fcntl.flock(f, fcntl.LOCK_UN)
    finally:
        f.close()
