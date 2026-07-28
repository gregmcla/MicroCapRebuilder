#!/usr/bin/env python3
"""
Watchlist event log — append-only history of every add/remove from a
portfolio's watchlist.

Consumed by position_lineage.py to surface "entered/left watchlist" events
in a position's story. Without this log, removed-ticker history was lost
(watchlist.jsonl only carries current state).

Storage: {MCR_DATA_DIR}/portfolios/{id}/watchlist_events.jsonl (gitignored,
append-only). Line format:
  {"ts": "2026-06-23T09:30:12-04:00", "ticker": "AAPL",
   "type": "added"|"removed", "reason": "scan:momentum", "source": "discovery"}

Writes are fcntl-locked for cron + API concurrency safety. Read paths swallow
errors and return empty lists — never block a watchlist mutation on event
logging failures.
"""

import fcntl
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional


def _data_dir() -> Path:
    """Resolved per call from MCR_DATA_DIR, never cached at import.

    This log sits in the same per-portfolio directory as `.scan_health.json`
    and follows the same rule its writer does (`scan_health._data_dir`, and
    likewise `market_store` / `ingest_daily`).

    It used to be a module-level `Path(__file__).parent.parent / "data"`, fixed
    at import and blind to MCR_DATA_DIR — the same class of defect that let an
    unisolated run overwrite the real 33 MB `.info` cache. Two consequences
    here, both reproduced before the fix:

      * `_events_path()` mkdirs unconditionally, so merely READING a
        nonexistent portfolio's events created a directory in the live tree.
      * Any test asserting on an isolated event file was silently vacuous — it
        watched a path this module never wrote to. Stage 2's test 12 compared
        `None == None` for exactly this reason.

    `portfolio_lock` had the same import-time form (the source of the stray
    `.write.lock` files under the live `data/portfolios/`) and was converted in
    the same patch. `scan_health`, `market_store` and `ingest_daily` already
    followed this rule; `watchlist_manager.BACKUP_DIR` and
    `data_files.PORTFOLIOS_DIR` still do not.
    """
    return Path(os.environ.get("MCR_DATA_DIR")
                or (Path(__file__).parent.parent / "data"))


def _events_path(portfolio_id: str) -> Path:
    p = _data_dir() / "portfolios" / portfolio_id / "watchlist_events.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def record_watchlist_event(
    portfolio_id: str,
    ticker: str,
    kind: str,                    # "added" or "removed"
    reason: str = "",
    source: str = "",
    ts: Optional[str] = None,
) -> bool:
    """Append a single watchlist event. Returns True on success, False on
    any failure (logged but non-fatal — never raises)."""
    if not portfolio_id or not ticker or kind not in ("added", "removed"):
        return False
    try:
        path = _events_path(portfolio_id)
        line = {
            "ts": ts or datetime.now().isoformat(),
            "ticker": ticker.upper(),
            "type": kind,
            "reason": reason or "",
            "source": source or "",
        }
        with path.open("a") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                f.write(json.dumps(line) + "\n")
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return True
    except Exception as e:
        # Best-effort logging; the watchlist mutation must not fail because of
        # the audit trail.
        print(f"  [watchlist_events] record failed for {ticker} ({kind}): {e}")
        return False


def record_many(
    portfolio_id: str,
    events: Iterable[dict],
) -> int:
    """Append multiple events under a single lock. Returns number written.
    Each event dict: {ticker, type, reason?, source?, ts?}."""
    if not portfolio_id:
        return 0
    written = 0
    try:
        path = _events_path(portfolio_id)
        with path.open("a") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                for ev in events:
                    if not isinstance(ev, dict):
                        continue
                    ticker = (ev.get("ticker") or "").upper()
                    kind = ev.get("type")
                    if not ticker or kind not in ("added", "removed"):
                        continue
                    line = {
                        "ts": ev.get("ts") or datetime.now().isoformat(),
                        "ticker": ticker,
                        "type": kind,
                        "reason": ev.get("reason") or "",
                        "source": ev.get("source") or "",
                    }
                    f.write(json.dumps(line) + "\n")
                    written += 1
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except Exception as e:
        print(f"  [watchlist_events] batch write failed: {e}")
    return written


def read_events(portfolio_id: str, ticker: Optional[str] = None) -> list[dict]:
    """Read all events for a portfolio, oldest first. Optionally filter to one ticker."""
    path = _events_path(portfolio_id)
    if not path.exists():
        return []
    out: list[dict] = []
    try:
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if ticker and (row.get("ticker") or "").upper() != ticker.upper():
                continue
            out.append(row)
    except Exception:
        return out
    return out
