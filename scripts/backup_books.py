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
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

BOOK_FILES = (
    "transactions.csv",
    "positions.csv",
    "daily_snapshots.csv",
    "post_mortems.csv",
    "config.json",
)
RETENTION_DAYS = 30
MIN_KEEP = 10  # never prune below this many snapshots, regardless of age


def _backups_dir() -> Path:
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
    pids = [portfolio_id] if portfolio_id else _portfolio_ids()
    if not pids:
        return None

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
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
                    shutil.copy2(f, dest / name)
                    copied += 1
                except OSError as e:
                    print(f"[backup] warn: could not copy {f}: {e}")

    if copied == 0:
        shutil.rmtree(dest_root, ignore_errors=True)
        return None

    _prune_old()
    return dest_root


def ensure_daily_backup(max_age_hours: float = 24.0) -> Optional[Path]:
    """Backup all portfolios unless a snapshot newer than max_age_hours exists.

    Called from pipeline entry points — manual-first: backups happen whenever
    the system is used, no scheduler required. Returns the new snapshot dir,
    or None when a fresh one already exists.
    """
    bdir = _backups_dir()
    if bdir.is_dir():
        newest = max(
            (d.stat().st_mtime for d in bdir.iterdir() if d.is_dir()),
            default=0.0,
        )
        if time.time() - newest < max_age_hours * 3600:
            return None
    return backup_books()


def _prune_old() -> None:
    """Remove snapshot dirs older than RETENTION_DAYS, keeping MIN_KEEP newest."""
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
