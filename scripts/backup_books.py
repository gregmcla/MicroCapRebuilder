#!/usr/bin/env python3
"""
Book backups — the only history the ledgers have.

data/portfolios/*/*.csv are gitignored (discovered 2026-07-05), so there is no
version control on the money files. This module snapshots the book files per
portfolio into data/backups/{timestamp}/{portfolio_id}/ with retention.

Manual-first design: no scheduler dependency. ensure_daily_backup() is called
from the analyze/update entry points and backs up at most once per 24h, so the
books get snapshotted whenever the system is actually used. Execute paths call
backup_books(portfolio_id=...) directly for a pre-trade snapshot.

Usage:
    python3 scripts/backup_books.py            # snapshot all portfolios now
    python3 scripts/backup_books.py --portfolio max
"""
import argparse
import json
import os
import uuid
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from logging_setup import get_logger as _get_diag_logger

_diag = _get_diag_logger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

BOOK_FILES = (
    "transactions.csv",
    "positions.csv",
    "daily_snapshots.csv",
    "post_mortems.csv",
    "config.json",
    "journal.md",
    "journal_history.jsonl",
    "journal_pending",
    "observations.json",  # audit 3.1: learned rules, gitignored, else unrecoverable
    "learning",  # governed baselines, shadow candidates, and state history
    "evaluation",  # hash-chained evidence + immutable promotion approvals
    "memory_archive",  # Clear Memory: what was moved aside, so it can be undone
    "memory_clears.jsonl",  # Clear Memory: who cleared what and when
    "memory_cutoff.json",  # Clear Memory: history hidden from the PM before this day
    "lesson_decisions.jsonl",  # who approved or demoted which lesson, and when
)
SHARED_BOOK_FILES = (
    "portfolios.json",
    "shared_observations.json",
)
RETENTION_DAYS = 30
MIN_KEEP = 10  # never prune below this many snapshots, regardless of age


def _backups_dir() -> Path:
    if os.getenv("MCR_PRIVATE_HOSTED") == "1":
        root = os.getenv("MCR_BOOK_BACKUP_DIR")
        if not root:
            raise ValueError("hosted book-backup directory must be explicit")
        path = Path(root)
        if not path.is_absolute() or path.is_symlink() or path.resolve() == (DATA_DIR / "backups").resolve():
            raise ValueError("hosted backups require a separate absolute, non-symlink namespace")
        return path
    return DATA_DIR / "backups"


def _portfolio_ids() -> list[str]:
    registry_path = DATA_DIR / "portfolios.json"
    if not registry_path.exists():
        return []
    registry = json.loads(registry_path.read_text())
    return list(registry.get("portfolios", {}))


def backup_books(portfolio_id: Optional[str] = None) -> Optional[Path]:
    """Snapshot book files for one or all portfolios. Returns the snapshot dir.

    Never raises on individual file problems — a failed backup must not block
    a trade — but returns None if nothing at all was copied.
    """
    from managed_backups import enabled as managed_enabled
    if managed_enabled():
        # Root local broker produces/seals NEW copies; caller can never sign or adopt archives.
        import socket
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(120)
                connection.connect(os.environ.get("MCR_BOOK_BROKER_SOCKET", "/run/mcr/book-backup.sock"))
                connection.sendall((json.dumps({"portfolio_id": portfolio_id}) + "\n").encode())
                blob = bytearray()
                while not blob.endswith(b"\n"):
                    part = connection.recv(4096)
                    if not part or len(blob) + len(part) > 65536:
                        raise ValueError("invalid book broker response")
                    blob.extend(part)
                reply = json.loads(blob)
                if reply.get("error"):
                    raise ValueError(reply["error"])
                return Path(reply["path"]) if reply.get("path") else None
        except (OSError, ValueError) as error:
            _diag.warning("managed book backup failed for %s: %s",
                          portfolio_id or "all desks", error)
            return None  # Existing backup failure semantics remain unchanged.
    pids = [portfolio_id] if portfolio_id else _portfolio_ids()
    if not pids:
        return None

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if os.getenv("MCR_PRIVATE_HOSTED") == "1":
        limit = int(os.getenv("MCR_BOOK_BACKUP_MAX_SNAPSHOTS", "100"))
        existing = [p for p in _backups_dir().glob("*") if p.is_dir()]
        if len(existing) >= limit:
            print("[backup] hosted snapshot limit reached; no history pruned")
            return None
        stamp += "_" + uuid.uuid4().hex[:8]
    dest_root = _backups_dir() / stamp
    copied = 0
    for pid in pids:
        src = DATA_DIR / "portfolios" / pid
        if not src.is_dir():
            continue
        dest = dest_root / pid
        for name in BOOK_FILES:
            f = src / name
            if f.exists():
                try:
                    dest.mkdir(parents=True, exist_ok=True)
                    if f.is_dir():
                        shutil.copytree(f, dest / name, dirs_exist_ok=True)
                    else:
                        shutil.copy2(f, dest / name)
                    copied += 1
                except OSError as e:
                    _diag.warning("book backup %s: could not copy %s: %s", stamp, f, e)

    # Shared learning evidence has the same no-git-history risk as each desk's
    # governed learning and evaluation directories. Include it in both fleet
    # and single-desk pre-trade snapshots.
    for name in SHARED_BOOK_FILES:
        source = DATA_DIR / name
        if not source.exists():
            continue
        try:
            shared_dest = dest_root / "_shared"
            shared_dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, shared_dest / name)
            copied += 1
        except OSError as e:
            _diag.warning("book backup %s: could not copy %s: %s", stamp, source, e)

    if copied == 0:
        shutil.rmtree(dest_root, ignore_errors=True)
        return None

    _prune_old()
    return dest_root


def _newest_backup_mtime(portfolio_id: str) -> float:
    """Newest backup mtime FOR ONE DESK across all snapshot dirs (0.0 if none)."""
    from managed_backups import enabled as managed_enabled, public_policy
    if managed_enabled():
        policy = public_policy()
        times = []
        for folder in (Path(policy["root"]) / "books").iterdir():
            receipt = folder / "receipt.json"
            if not receipt.is_file():
                continue
            row = json.loads(receipt.read_text())["payload"]
            if portfolio_id in row["desks"]:
                times.append(datetime.fromisoformat(row["created_at"]).timestamp())
        return max(times, default=0.0)
    bdir = _backups_dir()
    if not bdir.is_dir():
        return 0.0
    times = [
        (snap / portfolio_id).stat().st_mtime
        for snap in bdir.iterdir()
        if snap.is_dir() and (snap / portfolio_id).is_dir()
    ]
    return max(times, default=0.0)


def ensure_daily_backup(max_age_hours: float = 24.0) -> Optional[Path]:
    """Backup all portfolios if ANY desk's own newest backup is stale.

    Audit 0.6: freshness was `max(mtime)` across ALL snapshot dirs, so a single
    desk's pre-execute backup reset the global clock and the all-desk backup was
    skipped — leaving desks that didn't execute (max2, quiet-strength) days
    unprotected on ungit-tracked books. Now freshness is PER DESK: if any
    portfolio's own newest backup is older than max_age_hours, snapshot all of
    them. Returns the new snapshot dir, or None when every desk is fresh.
    """
    cutoff = max_age_hours * 3600
    now = time.time()
    pids = _portfolio_ids()
    if not pids:
        return None
    any_stale = any((now - _newest_backup_mtime(pid)) >= cutoff for pid in pids)
    if not any_stale:
        return None
    return backup_books()


def _prune_old() -> None:
    """Remove snapshot dirs older than RETENTION_DAYS, keeping MIN_KEEP newest."""
    if os.getenv("MCR_PRIVATE_HOSTED") == "1":
        return  # Preview-only retention; existing history is never pruned.
    bdir = _backups_dir()
    if not bdir.is_dir():
        return
    dirs = sorted(
        (d for d in bdir.iterdir() if d.is_dir()),
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    cutoff = time.time() - RETENTION_DAYS * 86400
    for d in dirs[MIN_KEEP:]:
        if d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Snapshot portfolio book files")
    parser.add_argument("--portfolio", default=None, help="Single portfolio (default: all)")
    args = parser.parse_args()
    dest = backup_books(portfolio_id=args.portfolio)
    print(f"Backed up to {dest}" if dest else "Nothing backed up")
