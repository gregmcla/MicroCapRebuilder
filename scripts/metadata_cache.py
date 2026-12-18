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
import math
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

# Stage 1 feature flag. OFF by default: with it off, every caller keeps its
# pre-Stage-1 behaviour byte-for-byte. Resolved here so there is exactly one
# definition of "is hydrate-all on" rather than a per-call-site guess.
#
# Precedence: env var (ops/test override) > per-desk config > off. No portfolio
# config declares the key yet, so every desk reads False until one opts in.
HYDRATE_ALL_ENV = "MCR_METADATA_HYDRATE_ALL"
_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off", ""}


def _coerce_flag(value, source: str) -> bool:
    """Strict truthiness. `bool(value)` is NOT good enough here.

    A config holding the STRING "false" is truthy to `bool()`, which would
    silently enable a behaviour change on a desk whose config says it is off.
    Only a real boolean, or an explicitly supported truthy/falsy token, counts;
    anything else is refused and logged rather than guessed at.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        token = value.strip().lower()
        if token in _TRUTHY:
            return True
        if token in _FALSY:
            return False
        logger.warning("metadata_cache: unrecognised %s value %r for "
                       "hydrate_all — treating as OFF", source, value)
        return False
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if value is None:
        return False
    logger.warning("metadata_cache: non-boolean %s value %r for hydrate_all "
                   "— treating as OFF", source, value)
    return False


def coerce_flag(value, source: str) -> bool:
    """Public alias for the strict flag rule, for other opt-in flags to share.

    Every feature flag in this codebase must refuse the string "false" rather
    than let `bool()` read it as on. Exporting the rule keeps one definition
    instead of a per-flag reimplementation that drifts.
    """
    return _coerce_flag(value, source)


def hydrate_all_enabled(config: Optional[dict] = None) -> bool:
    """True when interactive paths resolve metadata locally instead of fetching.

    OFF (default) => legacy behaviour: the 500-ticker cap is applied BEFORE
    consulting the cache, so a ticker beyond the cap never gets its free local
    lookup — the defect this flag gates the fix for.

    ON => every interactive path (scan/discovery, watchlist rebuild, AI prewarm,
    CompositionLayer) resolves `.info` metadata from the local caches only and
    makes ZERO `.info` network calls. Refreshing those caches belongs to the
    nightly ingest_daily.fundamentals_slice() job.

    Scope note: "local-only" here is about `.info` METADATA. It does not touch
    price/bar downloads, Public.com quotes, or social-sentiment fetches — those
    paths are unchanged in both flag states.
    """
    raw = os.environ.get(HYDRATE_ALL_ENV)
    if raw is not None:
        return _coerce_flag(raw, f"env {HYDRATE_ALL_ENV}")
    if config:
        section = config.get("metadata")
        if isinstance(section, dict) and "hydrate_all" in section:
            return _coerce_flag(section["hydrate_all"], "config metadata.hydrate_all")
    return False


def cache_signature(path: Optional[Path] = None):
    """Cheap identity of the on-disk cache: (mtime_ns, size), or None if absent.

    Lets a long-running process (the API) notice that ANOTHER process replaced
    the cache at the same path — the nightly ingest does exactly that, via
    atomic rename. Keying an in-memory copy on the path alone makes those
    refreshes invisible until restart. A stat() is microseconds; re-reading the
    33 MB pickle is not, so this is checked per bulk load, never per ticker.
    """
    target = Path(path) if path is not None else info_cache_file()
    try:
        st = target.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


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
    """Legacy predicate — UNCHANGED, and deliberately so.

    It coerces with `str()`, so a non-string truthy value (an int, a list) reads
    as a real sector. That is lax, but it is the rule `merge_meta()`,
    `save_sector_mapping()` and `resolve()` have always applied, and those run
    on the flag-OFF path for every desk. Tightening it here would change
    global behaviour behind a flag that is supposed to change nothing when off.

    Stage 2 needs the strict rule; it gets it from `is_real_sector_field()`
    below, scoped to the new merge path only.
    """
    return bool(value) and str(value).strip() not in _BLANK_SECTORS


def is_real_sector_field(value) -> bool:
    """Strict: a real sector AND actually a string. Stage 2 merge path only.

    A sector is always a string. Without the type check, `str(value)` coerces a
    stray int or object into something that passes as real and can then fill —
    or displace — a watchlist entry's sector. Kept separate from
    `is_real_sector()` so the legacy flag-off callers keep their exact
    behaviour.
    """
    return isinstance(value, str) and is_real_sector(value)


def is_real_cap(value) -> bool:
    """True only for a usable market cap. `bool(value)` is NOT good enough.

    A NaN float is TRUTHY in Python, so `value or 0` returns NaN and every
    downstream comparison against it is False — the footgun that put NaN in the
    benchmark column fleet-wide. 0.0 is equally not a real cap: it is what
    `info.get("marketCap", 0) / 1e6` yields for a ticker whose `.info` never
    resolved, i.e. "absent", not "this company is worth nothing".
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    if math.isnan(v) or math.isinf(v):
        return False
    return v > 0


# ── provenance ─────────────────────────────────────────────────────────────
#
# Stage 2. Membership in `Resolution.resolved` says a sector was FOUND; it says
# nothing about how much that finding is worth. Three different sources land
# there and they are NOT interchangeable:
#
#   fresh_record  a `.info` record inside its TTL — timestamped and current.
#                 Strong enough to correct an existing real sector
#                 (re-domiciles and reclassifications are real).
#   stale_record  a real sector off a record PAST its TTL. Usable to fill a
#                 blank, never to overwrite something real.
#   sector_map    `sector_mapping.json` — a flat ticker->sector JSON with NO
#                 timestamp at all. Its age is unknowable, so it can only ever
#                 be treated as provisional, even when the ticker also has a
#                 fresh record whose own `sector` field was blank.
#
# Inferring freshness from `resolved` membership would silently promote the
# bottom two to the top. Hence an explicit per-ticker source, recorded at
# resolution time by the one function that actually knows.
SECTOR_FRESH_RECORD = "fresh_record"
SECTOR_STALE_RECORD = "stale_record"
SECTOR_MAP = "sector_map"

SOURCE_ABSENT = 0
SOURCE_PROVISIONAL = 1
SOURCE_FRESH = 2

# A value already persisted on a watchlist entry. Ranked at PROVISIONAL, which
# is what makes the whole policy one comparison: an incoming PROVISIONAL value
# ties and therefore loses, an incoming FRESH value outranks and therefore
# wins, and an ABSENT value never gets that far.
SOURCE_EXISTING = SOURCE_PROVISIONAL

_SECTOR_SOURCE_RANK = {
    SECTOR_FRESH_RECORD: SOURCE_FRESH,
    SECTOR_STALE_RECORD: SOURCE_PROVISIONAL,
    SECTOR_MAP: SOURCE_PROVISIONAL,
}


def sector_source_rank(resolution: "Resolution", ticker: str) -> int:
    """How much this resolution's sector for `ticker` is worth. ABSENT if none."""
    key = str(ticker).strip().upper()
    source = getattr(resolution, "sector_source", {}).get(key)
    return _SECTOR_SOURCE_RANK.get(source, SOURCE_ABSENT)


def merge_field(existing, incoming, incoming_rank: int,
                is_real=is_real_sector_field,
                existing_rank: int = SOURCE_EXISTING):
    """Upgrade-or-keep for ONE field. The single definition of the Stage 2 rule.

    Returns the value the field should hold:
      * incoming is not real, or its source is ABSENT  -> keep `existing`.
        Unknown, "", None, malformed, NaN and 0.0 can never win.
      * existing is not real                           -> take `incoming`.
        Anything real beats a blank, including a provisional value.
      * both real                                      -> `incoming` only if it
        strictly outranks `existing`. Fresh wins; provisional ties and loses.

    Both call sites (scan-map construction and entry hydration) go through this
    so neither can invent a different notion of "better".
    """
    if incoming_rank <= SOURCE_ABSENT or not is_real(incoming):
        return existing
    if not is_real(existing):
        return incoming
    return incoming if incoming_rank > existing_rank else existing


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
    # ticker -> SECTOR_FRESH_RECORD | SECTOR_STALE_RECORD | SECTOR_MAP.
    # Parallel to `resolved`: same keys, but says WHERE each sector came from.
    # `provisional` is not a substitute — it lists only stale-record hits, so a
    # sector_map-only hit is absent from it and would read as fresh.
    sector_source: Dict[str, str] = field(default_factory=dict)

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
                out.sector_source[ticker] = SECTOR_FRESH_RECORD
                continue
        elif record is not None and is_real_sector(sector):
            out.resolved[ticker] = sector
            out.sector_source[ticker] = SECTOR_STALE_RECORD
            out.provisional.append(ticker)
            out.refresh_queue.append(ticker)
            continue

        mapped = sector_map.get(ticker)
        if is_real_sector(mapped):
            out.resolved[ticker] = mapped
            # SECTOR_MAP even when the record itself is fresh: the sector did
            # not come from that record, it came from an untimestamped JSON map
            # whose age nobody can establish.
            out.sector_source[ticker] = SECTOR_MAP
            if fresh:
                # The record is fresh but its sector is blank/Unknown while the
                # sector map knows the real one. Merge it INTO the fundamentals
                # so the consumer gets one coherent info dict — otherwise the
                # scorer sees good fundamentals carrying "Unknown" and the
                # board shows an unclassified name we could already classify.
                out.fundamentals[ticker] = merge_meta(
                    out.fundamentals.get(ticker, {}), {"sector": mapped})
            else:
                out.refresh_queue.append(ticker)
            continue

        out.missing.append(ticker)
        out.refresh_queue.append(ticker)

    return out


def info_view(resolution: Resolution, ticker: str) -> dict:
    """The info dict a consumer should use for `ticker`, per the field policy.

    One definition, shared by every flag-on caller, so nobody invents their own
    freshness rule:
      * fresh record  -> its full info dict (with a real mapped sector merged
        in when the record's own sector was blank)
      * stale record with a real sector -> `{"sector": ...}` ONLY. The sector is
        a usable provisional fallback; the stale fundamentals are NOT, and must
        never reach the scorer's quality/earnings factors.
      * unresolved -> `{}` — identical to what a failed fetch returns today, so
        existing callers already handle it.
    """
    key = str(ticker).strip().upper()
    info = resolution.fundamentals.get(key)
    if info:
        return dict(info)
    sector = resolution.resolved.get(key)
    if is_real_sector(sector):
        return {"sector": sector}
    return {}


COMPANY_SUMMARY_CHARS = 1500


def company_facts(tickers: Iterable[str], cache: Optional[dict] = None,
                  sector_map: Optional[Dict[str, str]] = None) -> Dict[str, dict]:
    """Descriptive company fields from ANY cached record, ignoring the TTL.

    The mandate gate judges what a company *is* (name, sector, industry, market
    cap, business summary). A description does not go stale the way margins do,
    and `info_view()` deliberately hides everything but sector on a stale
    record, so the gate needs its own read. Read-only: never fetches, never
    writes. A ticker with no record at all is absent from the result — that
    ticker is *waiting*, not judged.
    """
    cache = load_info_cache() if cache is None else cache
    out: Dict[str, dict] = {}
    for raw in tickers:
        ticker = str(raw).strip().upper()
        if not ticker or ticker in out:
            continue
        record = cache.get(ticker)
        if record is None:
            continue
        info = record_info(record)
        sector = info.get("sector")
        if not is_real_sector_field(sector):
            if sector_map is None:
                sector_map = load_sector_mapping()
            mapped = sector_map.get(ticker)
            sector = mapped if is_real_sector_field(mapped) else ""
        name = info.get("longName") or info.get("shortName") or ""
        summary = info.get("longBusinessSummary") or ""
        cap = info.get("marketCap")
        out[ticker] = {
            "name": name if isinstance(name, str) else "",
            "sector": sector,
            "industry": info.get("industry") if isinstance(info.get("industry"), str) else "",
            "market_cap": float(cap) if is_real_cap(cap) else None,
            "summary": summary[:COMPANY_SUMMARY_CHARS] if isinstance(summary, str) else "",
        }
    return out
