"""Serialization for pending approval replacement/claim/expiry only."""
import fcntl
import re
from contextlib import contextmanager


@contextmanager
def pending_guard(directory, portfolio_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", portfolio_id):
        raise ValueError("invalid portfolio id")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f".{portfolio_id}.pending.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
