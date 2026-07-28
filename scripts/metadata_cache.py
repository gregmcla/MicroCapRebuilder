#!/usr/bin/env python3
"""Single owner of the shared fundamentals metadata caches.

Two files hold every desk's ticker metadata:

  data/yf_cache/stock_info_cache.pkl   ticker -> (info_dict, unix_ts)
  data/sector_mapping.json             ticker -> sector string

Before this module, FOUR independent implementations read and wrote them,
each with its own rules:

  1. `StockDiscovery._load/_save_disk_info_cache` — paths from a class
     attribute fixed at IMPORT time off a hardcoded `DATA_DIR`, i.e. NOT
     `MCR_DATA_DIR`-aware. This is the seam that overwrote the real ~33 MB
     production cache with an empty dict during Phase 3.10 development.
  2. `ingest_daily._load/_save_info_cache` — same file, same atomic
     technique, but resolving the directory per call from `MCR_DATA_DIR`
     (the correct rule) and deliberately not importing stock_discovery.
  3. `sector_mapper.load/save_sector_mapping` — the JSON map, whole-dict
     overwrite, no locking.
  4. `prewarm_info_for_tickers` — consulted no cache at all.

Divergent rules across writers to one file is how updates get lost. This
module is now the ONLY code that opens either file. Everything else calls
in here.

Three properties this module guarantees that no previous caller did:

  * **One path rule.** `MCR_DATA_DIR`-aware, resolved per call, with an
    explicit `_PATH_OVERRIDE` seam for tests. No import-time constants.
  * **Writes never lose a concurrent writer's updates.** Every write takes
    an interprocess `flock` on a sidecar lock file, re-reads the current
    on-disk contents under that lock, merges, then does the tmp+atomic
    replace. The nightly ingest and an operator-invoked maintenance
    backfill can run concurrently without clobbering each other.
  * **Tests cannot touch the real files.** Under pytest, any read or write
    resolving to the repo's production cache raises instead of proceeding.
    Set `MCR_ALLOW_REAL_CACHE=1` to opt out deliberately.

Resolution policy (`resolve()`) is local-only and non-writing by
construction: there is no network code path in this module. Network refresh
is owned by `ingest_daily.fundamentals_slice()`.
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import pickle
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:  # cache_layer imports nothing from this project — no cycle.
    from cache_layer import TTL
    FUNDAMENTALS_TTL_SECONDS = TTL.FUNDAMENTALS_QUARTERLY
except Exception:  # pragma: no cover - defensive
    FUNDAMENTALS_TTL_SECONDS = 2_592_000  # 30 days

INFO_CACHE_BASENAME = "stock_info_cache.pkl"
SECTOR_MAP_BASENAME = "sector_mapping.json"

_REPO_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Test seam. When set, overrides the MCR_DATA_DIR-derived data directory for
# BOTH cache files. Fixtures patch this; production never sets it.
_PATH_OVERRIDE: Optional[Path] = None

UNKNOWN = "Unknown"
_BLANK_SECTORS = {"", UNKNOWN, "None", "none", "null"}


# ── paths ──────────────────────────────────────────────────────────────────

def data_dir() -> Path:
    """Resolved per call, never cached at import — the whole point."""
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    return Path(os.environ.get("MCR_DATA_DIR") or _REPO_DATA_DIR)


def cache_dir() -> Path:
    return data_dir() / "yf_cache"


def info_cache_file() -> Path:
    return cache_dir() / INFO_CACHE_BASENAME


def sector_map_file() -> Path:
    return data_dir() / SECTOR_MAP_BASENAME


def _lock_path(target: Path) -> Path:
    """Sidecar lock file. The target itself can't be flock'd — it is replaced
    by rename on every write, so a held fd would point at the orphaned inode."""
    return target.with_name(target.name + ".lock")


# ── production-path guard ──────────────────────────────────────────────────

def _real_paths() -> Tuple[Path, Path]:
    return (_REPO_DATA_DIR / "yf_cache" / INFO_CACHE_BASENAME,
            _REPO_DATA_DIR / SECTOR_MAP_BASENAME)


def _under_pytest() -> bool:
    """True anywhere inside a pytest process — including COLLECTION.

    `PYTEST_CURRENT_TEST` alone is not enough: pytest sets it per test, so it
    is absent while conftest and test modules are being imported. Module-level
    code in a test file runs at collection time, and that is exactly when an
    unisolated `load_info_cache()` would read the real 33 MB file. `pytest` in
    `sys.modules` covers the whole process lifetime.
    """
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in sys.modules


def _guard(path: Path, op: str) -> None:
    """Hard stop if a test would touch the real production cache.

    A 2026-07-23 incident emptied the real 33 MB fundamentals cache because
    isolation was applied per-file instead of structurally. Fixtures are the
    first line of defence; this is the backstop that does not depend on any
    fixture being correct — or on a fixture having run at all yet.
    """
    if not _under_pytest():
        return
    if os.environ.get("MCR_ALLOW_REAL_CACHE") == "1":
        return
    try:
        resolved = Path(path).resolve()
        if resolved in {p.resolve() for p in _real_paths()}:
            raise RuntimeError(
                f"metadata_cache: refusing to {op} the REAL production cache "
                f"({resolved}) from a test. Isolation is broken — patch "
                f"metadata_cache._PATH_OVERRIDE or set MCR_DATA_DIR. "
                f"Override deliberately with MCR_ALLOW_REAL_CACHE=1."
            )
    except RuntimeError:
        raise
    except OSError:  # pragma: no cover - unresolvable path is not the real one
        return


# ── record helpers ─────────────────────────────────────────────────────────

def record_ts(record) -> float:
    """Timestamp of a `(info, ts)` record; -1.0 for anything malformed."""
    try:
        if isinstance(record, tuple) and len(record) == 2:
            return float(record[1])
    except (TypeError, ValueError):
        pass
    return -1.0


def record_info(record) -> dict:
    if isinstance(record, tuple) and len(record) == 2 and isinstance(record[0], dict):
        return record[0]
    return {}


def is_fresh(ts: float, now: Optional[float] = None,
             ttl: float = FUNDAMENTALS_TTL_SECONDS) -> bool:
    return ((now if now is not None else time.time()) - ts) < ttl


def is_real_sector(value) -> bool:
    return bool(value) and str(value).strip() not in _BLANK_SECTORS


def merge_meta(existing: Optional[dict], incoming: Optional[dict]) -> dict:
    """One-way upgrade: a real value is NEVER replaced by Unknown/blank.

    Used wherever two metadata views of one ticker are combined. Keeps the
    "discovered Unknown beats a known-good cached sector" bug structurally
    impossible rather than relying on each call site to check.
    """
    out = dict(existing or {})
    for key, val in (incoming or {}).items():
        if key == "sector":
            if is_real_sector(val) or not is_real_sector(out.get("sector")):
                out[key] = val
            continue
        if val is None and out.get(key) is not None:
            continue
        out[key] = val
    return out


def merge_records(base: dict, incoming: dict) -> dict:
    """Merge two `ticker -> (info, ts)` maps; the newer record wins per ticker.

    Ties go to `incoming` so a same-second rewrite still lands.
    """
    out = dict(base or {})
    for ticker, rec in (incoming or {}).items():
        current = out.get(ticker)
        if current is None or record_ts(rec) >= record_ts(current):
            out[ticker] = rec
    return out


# ── info cache I/O ─────────────────────────────────────────────────────────

def load_info_cache(path: Optional[Path] = None) -> dict:
    """Read `ticker -> (info, ts)`. Missing/corrupt/wrong-type -> {}, never raises."""
    target = Path(path) if path is not None else info_cache_file()
    _guard(target, "read")
    if not target.exists():
        return {}
    try:
        with open(target, "rb") as f:
            data = pickle.load(f)
        if not isinstance(data, dict):
            logger.warning("metadata_cache: %s held %s, not a dict — ignoring",
                           target, type(data).__name__)
            return {}
        return data
    except Exception as e:
        logger.warning("metadata_cache: failed to load %s (%s)", target, e)
        return {}


def save_info_cache(cache: dict, path: Optional[Path] = None) -> bool:
    """Atomically persist `cache`, merged over whatever is on disk right now.

    Holds an exclusive interprocess lock across reload → merge → replace, so
    a concurrent ingest and maintenance backfill cannot lose each other's
    entries. Returns True on success; logs and returns False on failure,
    leaving any existing file byte-identical.
    """
    target = Path(path) if path is not None else info_cache_file()
    _guard(target, "write")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = _lock_path(target)
        with open(lock, "a+") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                merged = merge_records(_load_unguarded(target), cache)
                tmp = target.with_suffix(".pkl.tmp")
                try:
                    with open(tmp, "wb") as f:
                        pickle.dump(merged, f)
                    tmp.replace(target)  # atomic on the same filesystem
                finally:
                    tmp.unlink(missing_ok=True)  # no-op after a successful replace
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        return True
    except Exception as e:
        logger.warning("metadata_cache: failed to save %s (%s)", target, e)
        return False


def _load_unguarded(target: Path) -> dict:
    """Reload under an already-held lock; the guard ran on the way in."""
    if not target.exists():
        return {}
    try:
        with open(target, "rb") as f:
            data = pickle.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("metadata_cache: reload-before-merge failed for %s (%s)",
                       target, e)
        return {}


# ── sector map I/O ─────────────────────────────────────────────────────────

def load_sector_mapping(path: Optional[Path] = None) -> Dict[str, str]:
    target = Path(path) if path is not None else sector_map_file()
    _guard(target, "read")
    if not target.exists():
        return {}
    try:
        with open(target) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("metadata_cache: failed to load %s (%s)", target, e)
        return {}


def save_sector_mapping(mapping: Dict[str, str], path: Optional[Path] = None) -> bool:
    """Persist the sector map, merged over the current on-disk contents under
    an exclusive lock. A real sector already on disk is never overwritten by
    an incoming Unknown/blank (`merge_meta`'s rule, applied per ticker)."""
    target = Path(path) if path is not None else sector_map_file()
    _guard(target, "write")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = _lock_path(target)
        with open(lock, "a+") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                merged = dict(_load_sector_unguarded(target))
                for ticker, sector in (mapping or {}).items():
                    if is_real_sector(sector) or not is_real_sector(merged.get(ticker)):
                        merged[ticker] = sector
                tmp = target.with_suffix(".json.tmp")
                try:
                    with open(tmp, "w") as f:
                        json.dump(merged, f, indent=2, sort_keys=True)
                    tmp.replace(target)
                finally:
                    tmp.unlink(missing_ok=True)
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        return True
    except Exception as e:
        logger.warning("metadata_cache: failed to save %s (%s)", target, e)
        return False


def _load_sector_unguarded(target: Path) -> Dict[str, str]:
    if not target.exists():
        return {}
    try:
        with open(target) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("metadata_cache: sector reload-before-merge failed (%s)", e)
        return {}


# ── local resolution (no network, no writes) ───────────────────────────────

@dataclass
class Resolution:
    """Outcome of resolving a ticker list against local caches only.

    `sector` values in `resolved` are usable immediately. A ticker in
    `provisional` has a real sector from a record past its TTL — usable as a
    fallback, but its fundamentals are NOT (see `fundamentals`), and it is
    queued for refresh.
    """
    resolved: Dict[str, str] = field(default_factory=dict)      # ticker -> sector
    fundamentals: Dict[str, dict] = field(default_factory=dict)  # fresh info only
    provisional: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    refresh_queue: List[str] = field(default_factory=list)

    @property
    def sector_coverage(self) -> float:
        total = len(self.resolved) + len(self.missing)
        return (len(self.resolved) / total) if total else 0.0

    @property
    def fresh_coverage(self) -> float:
        """Fresh-record coverage — provisional sectors do NOT count here."""
        total = len(self.resolved) + len(self.missing)
        return (len(self.fundamentals) / total) if total else 0.0


def resolve(tickers: Iterable[str], cache: Optional[dict] = None,
            sector_map: Optional[Dict[str, str]] = None,
            now: Optional[float] = None) -> Resolution:
    """Resolve `tickers` from local caches only. Never fetches, never writes.

    Field policy, deliberately different per field volatility:
      * sector — a fresh record's sector is used; a STALE record's real
        sector is used as a fallback (flagged provisional) and queued for
        refresh. Sectors change rarely but they do change (re-domiciles,
        reclassifications), so this is a bounded fallback, not permanent trust.
      * fundamentals (marketCap, margins, growth) — fresh only. A stale
        record's fundamentals are treated as absent and queued.
    """
    cache = load_info_cache() if cache is None else cache
    sector_map = load_sector_mapping() if sector_map is None else sector_map
    now = time.time() if now is None else now

    out = Resolution()
    for raw in tickers:
        ticker = str(raw).strip().upper()
        if not ticker:
            continue
        record = cache.get(ticker)
        info = record_info(record)
        fresh = record is not None and is_fresh(record_ts(record), now)
        sector = info.get("sector")

        if fresh:
            out.fundamentals[ticker] = info
            if is_real_sector(sector):
                out.resolved[ticker] = sector
                continue
        elif record is not None and is_real_sector(sector):
            out.resolved[ticker] = sector
            out.provisional.append(ticker)
            out.refresh_queue.append(ticker)
            continue

        mapped = sector_map.get(ticker)
        if is_real_sector(mapped):
            out.resolved[ticker] = mapped
            if not fresh:
                out.refresh_queue.append(ticker)
            continue

        out.missing.append(ticker)
        out.refresh_queue.append(ticker)

    return out
