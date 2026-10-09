#!/usr/bin/env python3
"""Stage 4 — measure metadata coverage on a real scan, and change nothing else.

Stage 3 built `metadata_coverage.measure()`, but the only thing that calls it is
the coverage GATE, and the gate lives behind `discovery.watchlist.stage3_enabled`
— a flag that also reorders `remove_poor_performers`, adds same-cycle candidate
exclusions and swaps the sector balancer. Enabling it to collect telemetry would
change the trades. This module exists so the number can be collected without
that bargain.

What it captures, per desk, per scan, on ONE prospective board:

  * **actual_shape** — `measure()` against the resolution and sector map the
    desk's CURRENT configuration actually produced. This is production, exactly:
    with `metadata.hydrate_all` off (every live desk today) `_resolve_scan_
    metadata` returns None, so `fresh_record`/`stale_record`/`sector_map_only`
    are structurally zero and every board ticker buckets `scan_only` or
    `unclassified`.
  * **hydrate_all_counterfactual** — `measure()` against a LOCAL
    `metadata_cache.resolve()` over the same board, combined with the same live
    scan sector map. This is what the same board would have scored had
    `hydrate_all` been on.

  * **diagnostics** (Stage 5) — the same two shapes named rather than counted:
    which board tickers are unclassified today, which would STILL be
    unclassified with `hydrate_all` on, and which hydration recovers, each with
    its resolved sector, provenance and record age. A count says how big the
    gap is; only the names say whether it is the same ten tickers every run (a
    fixable data hole) or a different ten (sampling noise), and that is the
    distinction a rollout decision actually turns on. Purely derived from the
    two reports already computed — see `_diagnostics`.

Both run on identical membership, from the same candidate pool, past the same
fossil-guard decision, against the same random `.info` sample that one scan
happened to draw. That is the whole point: `_prewarm_info_cache` shuffles
UNSEEDED and truncates to 500 before fetching, so two scans never see the same
metadata. Measuring the two shapes in separate runs would produce a difference
dominated by that sampling noise rather than by the flag. Measuring them on one
board makes the gap attributable.

Non-negotiables, in the order they are most likely to be broken by a later edit:

  * **Default off, and its own flag.** `discovery.watchlist.coverage_capture` is
    independent of `stage3_enabled`, of `metadata.hydrate_all` and of
    `metadata.sector_coverage_enforce`. Nothing here reads or writes those, and
    capture never activates any Stage-3 lifecycle behaviour.
  * **The counterfactual is read-only.** `metadata_cache.resolve()` never
    fetches and never writes, and it is handed the board and nothing else. The
    real sector map is never mutated — the resolution is a local value that dies
    with the call.
  * **Capture cannot affect the scan.** Every failure path is caught, printed
    loudly and swallowed. A broken telemetry append must never cost a desk its
    rebuild; that is the whole reason this is not wired into the gate.
  * **Paths resolve per call from `MCR_DATA_DIR`**, never at import. An
    import-time constant is what let an incompletely-isolated test run overwrite
    the real 33 MB `.info` cache in Phase 3.10.

Where this sits in a scan: the shared pre-REBUILD seam — after the fossil-guard
decision and the sector-map build, immediately before the Stage-3 coverage gate.
Not a pre-mutation seam, and the distinction is path-dependent. On the legacy
flag-off path (every live desk) `remove_poor_performers` has already run in its
preserved historical position at Step 1, so the board has already been rewritten
and today's backup already minted by the time a record is written. On the
Stage-3 path that step is deferred below the gate and has not run. Capture
changes neither ordering — it only measures.

A known quirk of `actual_shape` worth reading before interpreting one: with
`hydrate_all` off, `_resolve_scan_metadata` seeds `sector_map` from
`sector_mapping.json` for candidates the live scan did not cover, so a
`scan_only` count is really "sector known to this run's map", not "sector the
scan itself fetched". The counterfactual is what separates those two.
"""
from __future__ import annotations

import fcntl
import json
import hashlib
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import metadata_cache

#: Record layout version. Bump when a field changes meaning, never when one is
#: added — readers must tolerate unknown keys.
#:
#: Stage 5 added the `diagnostics` block. That is an ADDITION, so the version
#: deliberately stays 1: a Stage-4 record (no `diagnostics` key) and a Stage-5
#: record must sit in one series and be read by one reader. `read_records`
#: never required the key, and nothing here does either — treat a missing
#: `diagnostics` as "this record predates the block", and a null one as
#: "the block was attempted and failed", which are different facts.
SCHEMA_VERSION = 1

CAPTURE_ENV = "MCR_COVERAGE_CAPTURE"
CAPTURE_CONFIG_KEY = "coverage_capture"
CAPTURE_BASENAME = "coverage_capture.jsonl"

_REPO_ROOT = Path(__file__).parent.parent


def capture_enabled(config: Optional[dict] = None) -> bool:
    """True only when this desk explicitly opted into capture.

    Strict coercion via `metadata_cache.coerce_flag`, so the string "false" is
    OFF rather than truthy, and anything unrecognised is OFF with a warning.
    Precedence matches `stage3_enabled` and `hydrate_all`: env > per-desk config
    > off.

    Deliberately reads NEITHER `stage3_enabled` nor `hydrate_all` nor
    `sector_coverage_enforce`. Telemetry that could only be switched on together
    with a behaviour change would be useless for measuring that change.
    """
    raw = os.environ.get(CAPTURE_ENV)
    if raw is not None:
        return metadata_cache.coerce_flag(raw, f"env {CAPTURE_ENV}")
    if config:
        section = (config.get("discovery") or {}).get("watchlist")
        if isinstance(section, dict) and CAPTURE_CONFIG_KEY in section:
            return metadata_cache.coerce_flag(
                section[CAPTURE_CONFIG_KEY],
                f"config discovery.watchlist.{CAPTURE_CONFIG_KEY}")
    return False


# ── paths ──────────────────────────────────────────────────────────────────

def data_dir() -> Path:
    """Resolved per call, never cached at import — same rule as metadata_cache."""
    return Path(os.environ.get("MCR_DATA_DIR") or (_REPO_ROOT / "data"))


def capture_path(portfolio_id: str) -> Path:
    return data_dir() / "portfolios" / str(portfolio_id) / CAPTURE_BASENAME


# ── provenance ─────────────────────────────────────────────────────────────

def git_sha() -> Optional[str]:
    """The checked-out commit, read from `.git` directly — no subprocess.

    A scan is not the place to fork a process for a label. Reads HEAD, follows a
    symbolic ref into `refs/`, and falls back to `packed-refs` for a repo whose
    loose ref has been packed away. Returns None rather than raising: an
    unreadable `.git` is a missing label, not a failed capture.
    """
    location = _REPO_ROOT / ".git"
    try:
        if location.is_file():
            text = location.read_text().strip()
            if not text.startswith("gitdir: "):
                return None
            location = (_REPO_ROOT / text[8:]).resolve()
        head = (location / "HEAD").read_text().strip()
        common = location
        if (location / "commondir").is_file():
            common = (location / (location / "commondir").read_text().strip()).resolve()
        if not head.startswith("ref:"):
            return head or None
        ref = head[4:].strip()
        if (common / ref).is_file():
            return (common / ref).read_text().strip() or None
        for line in (common / "packed-refs").read_text().splitlines():
            if line.strip() and not line.startswith(("#", "^")):
                sha, _, name = line.partition(" ")
                if name.strip() == ref:
                    return sha
    except OSError:
        pass
    return None


def artifact_provenance() -> Optional[dict]:
    """A packaged dirty build is labeled separately from its base Git commit."""
    path = _REPO_ROOT / "BUILD-MANIFEST.json"
    try:
        raw = path.read_bytes()
        manifest = json.loads(raw)
        return {"base_commit": manifest["base_commit"],
                "source_overlays": manifest["source_overlays"],
                "manifest_sha256": hashlib.sha256(raw).hexdigest()}
    except (OSError, ValueError, KeyError):
        return None


def _signature(path: Path) -> Optional[List[int]]:
    """(mtime_ns, size) of a cache file, or None when absent.

    A list rather than a tuple because it round-trips through JSON as one. Lets
    a later reader tell whether two captures saw the same underlying caches
    without either storing or re-hashing 33 MB.
    """
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def _flag_snapshot(config: Optional[dict]) -> dict:
    """The flags that determine how to read the two reports.

    Recorded, never acted on. A capture whose `hydrate_all` is true describes a
    desk where the two shapes are expected to converge; without the flag in the
    record, a later reader cannot tell a converged desk from a bug.
    """
    cfg = config or {}
    watchlist = (cfg.get("discovery") or {}).get("watchlist") or {}
    metadata = cfg.get("metadata") or {}
    if not isinstance(watchlist, dict):
        watchlist = {}
    if not isinstance(metadata, dict):
        metadata = {}
    return {
        "hydrate_all": metadata.get("hydrate_all"),
        "stage3_enabled": watchlist.get("stage3_enabled"),
        "sector_coverage_enforce": metadata.get("sector_coverage_enforce"),
        "sector_coverage_abs_floor": metadata.get("sector_coverage_abs_floor"),
        "coverage_capture": watchlist.get(CAPTURE_CONFIG_KEY),
        "max_tickers": watchlist.get("max_tickers"),
    }


# ── diagnostics ────────────────────────────────────────────────────────────

def _age_days(record, now: Optional[float] = None) -> Optional[float]:
    """Age of an `.info` record in days, or None when it has no usable stamp.

    None rather than a sentinel number: `record_ts` returns -1.0 for a malformed
    record, and -1.0 days would read as "fetched tomorrow" in any later summary.
    """
    ts = metadata_cache.record_ts(record)
    if ts is None or ts < 0:
        return None
    now = time.time() if now is None else now
    return round((now - ts) / 86400.0, 2)


def _diagnostics(actual, counterfactual, cf_resolution,
                 info_cache: Optional[dict] = None,
                 now: Optional[float] = None) -> Optional[dict]:
    """Which tickers, by name — the part a count cannot tell you.

    Three deterministic, sorted lists, every one of them a subset of the board
    that `measure()` already bucketed. Nothing here re-derives membership, opens
    a file, or resolves a ticker the two reports did not already resolve; the
    inputs are the two `CoverageReport`s and the counterfactual `Resolution`
    that `build_record` has in hand. So this cannot change what is measured, and
    cannot cost a second cache scan.

    `recovered_by_hydrate_all` is exactly `unclassified_actual −
    unclassified_counterfactual` — the names hydration would rescue. It carries
    the resolved sector plus the provenance that produced it (`fresh_record`,
    `stale_record` or `sector_map`) and the record's age in days, because
    "hydration recovers 10 names" and "hydration recovers 10 names off records
    averaging 300 days old" argue for opposite decisions.

    Its own try/except, one layer inside `capture()`'s: a bug in the diagnostic
    detail must not cost the counts, which are the load-bearing measurement.
    Returns None on failure so a reader can tell an attempted-and-failed block
    from a record written before the block existed.
    """
    try:
        import metadata_coverage

        a_bad = {t for t, bucket in (getattr(actual, "per_ticker", None) or {}).items()
                 if bucket == metadata_coverage.UNCLASSIFIED}
        c_bad = {t for t, bucket in (getattr(counterfactual, "per_ticker", None) or {}).items()
                 if bucket == metadata_coverage.UNCLASSIFIED}

        resolved = getattr(cf_resolution, "resolved", {}) or {}
        sources = getattr(cf_resolution, "sector_source", {}) or {}
        cache = info_cache or {}

        recovered = []
        for ticker in sorted(a_bad - c_bad):
            recovered.append({
                "ticker": ticker,
                "sector": resolved.get(ticker),
                "source": sources.get(ticker),
                "age_days": _age_days(cache.get(ticker), now),
            })

        return {
            "unclassified_actual": sorted(a_bad),
            "unclassified_counterfactual": sorted(c_bad),
            "recovered_by_hydrate_all": recovered,
        }
    except Exception as e:
        print(f"  [coverage_capture] diagnostics failed (non-fatal): {e}")
        return None


# ── measurement ────────────────────────────────────────────────────────────

def build_record(portfolio_id: str, board, resolution, sector_map: Optional[dict],
                 config: Optional[dict] = None, **context) -> dict:
    """Both shapes over ONE board, plus the metadata needed to interpret them.

    `board` must be the caller's already-computed prospective non-CORE board —
    it is measured twice and never recomputed here, so the two reports cannot
    drift onto different membership. That property is the reason this function
    takes a board rather than the inputs to build one.

    The counterfactual resolves the board and only the board. Resolving the
    wider `sector_map ∪ candidates ∪ core` union that `_resolve_scan_metadata`
    uses would cost a larger pickle scan for entries `measure()` never looks up.
    """
    import metadata_coverage

    board = list(board or [])
    sector_map = sector_map or {}

    actual = metadata_coverage.measure(board, resolution, sector_map)
    # Local caches only: `resolve()` never fetches and never writes. The result
    # is a value local to this call — the live sector map is passed through
    # untouched, exactly as `actual` saw it.
    #
    # The cache is loaded HERE and handed to `resolve()` rather than letting it
    # load its own, so that `_diagnostics` can read record ages off the same
    # dict. That keeps this at ONE 34 MB read, exactly as before Stage 5 — the
    # alternative (resolve loads it, diagnostics loads it again) would double
    # the cost of a capture for a few age stamps.
    info_cache = metadata_cache.load_info_cache()
    cf_resolution = metadata_cache.resolve(board, cache=info_cache)
    counterfactual = metadata_coverage.measure(board, cf_resolution, sector_map)

    actual_dict = actual.to_dict()
    counter_dict = counterfactual.to_dict()

    record = {
        "schema": SCHEMA_VERSION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "portfolio_id": str(portfolio_id),
        "git_sha": git_sha(),
        "artifact_provenance": artifact_provenance(),
        "board_size": actual.denominator,
        "sector_map_size": len(sector_map),
        "config_flags": _flag_snapshot(config),
        "cache_signatures": {
            "info_cache": _signature(metadata_cache.info_cache_file()),
            "sector_map": _signature(metadata_cache.sector_map_file()),
        },
        "actual_shape": actual_dict,
        "hydrate_all_counterfactual": counter_dict,
        "counterfactual_delta": {
            "classified": counter_dict["classified"] - actual_dict["classified"],
            "classified_pct": _delta(counter_dict["classified_pct"],
                                     actual_dict["classified_pct"]),
        },
        "diagnostics": _diagnostics(actual, counterfactual, cf_resolution,
                                    info_cache),
    }
    # Caller-supplied run context (candidate_pool_size, core_count, discovered
    # count, degraded_scan, ...). Kept separate from the computed fields so a new
    # context key can never shadow one of them.
    for key, value in context.items():
        record.setdefault(key, value)
    return record


def _delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """Difference of two ratios, or None when either side had no board.

    None propagates rather than degrading to 0.0 — the same distinction
    `CoverageReport.classified_pct` draws. A zero delta means "measured, and
    identical"; None means "there was nothing to compare."
    """
    if a is None or b is None:
        return None
    return round(a - b, 4)


# ── append ─────────────────────────────────────────────────────────────────

def append(portfolio_id: str, record: dict) -> bool:
    """Append one JSON line under an exclusive lock. True when it landed.

    The lock is held on the target itself, which is safe here precisely because
    this file is only ever appended to — never replaced by rename, so no fd can
    end up pointing at an orphaned inode and no sidecar is needed. The write is
    a single `write()` of one line under `LOCK_EX` with the fd opened `"a"`, so
    two desks (or a cron scan racing an API scan) interleave whole records
    rather than fragments of one.

    Raises nothing that reaches a caller doing its own error handling — but this
    is the low-level primitive; `capture()` is what the scan calls.
    """
    path = capture_path(portfolio_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, default=str, sort_keys=True) + "\n"
    with open(path, "a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    return True


def capture(portfolio_id: str, board, resolution, sector_map: Optional[dict],
            config: Optional[dict] = None, **context) -> Optional[dict]:
    """Measure and append. Never raises. Returns the record, or None on failure.

    The one entry point a scan calls, and the one place the "telemetry cannot
    break the scan" promise is kept. `except Exception` is deliberately broad
    and deliberately loud: a silent failure here would look identical to a desk
    that simply had capture off, which is the one outcome that makes the
    collected series untrustworthy.

    The caller is expected to have checked `capture_enabled()` already, so that
    a disabled desk does not pay for building a board or resolving a cache.
    """
    try:
        record = build_record(portfolio_id, board, resolution, sector_map,
                              config=config, **context)
    except Exception as e:
        print(f"  [coverage_capture] measurement failed (non-fatal): {e}")
        return None
    try:
        append(portfolio_id, record)
    except Exception as e:
        print(f"  [coverage_capture] append failed (non-fatal): {e}")
        return None
    a = record["actual_shape"]
    c = record["hydrate_all_counterfactual"]
    print(f"  Coverage capture: board {record['board_size']} — "
          f"actual {a['classified']}/{a['denominator']} classified "
          f"({a['scan_only']} scan / {a['unclassified']} unknown), "
          f"hydrate_all counterfactual {c['classified']}/{c['denominator']} "
          f"({c['fresh_record']} fresh / {c['stale_record']} stale / "
          f"{c['sector_map_only']} map)")
    # Bounded echo of the names, so a supervised run can be read without
    # opening the file. Truncated at 12 because an operator staring at a scan
    # log wants the shape, and the record already holds the full list.
    diag = record.get("diagnostics")
    if diag:
        unknown = diag.get("unclassified_actual") or []
        recovered = diag.get("recovered_by_hydrate_all") or []
        if unknown:
            print(f"    unknown ({len(unknown)}): "
                  f"{', '.join(unknown[:12])}{' …' if len(unknown) > 12 else ''}")
        if recovered:
            print(f"    recovered by hydrate_all ({len(recovered)}): "
                  + ", ".join(f"{r['ticker']}={r['sector']}" for r in recovered[:12])
                  + (" …" if len(recovered) > 12 else ""))
    return record


def read_records(portfolio_id: str) -> List[Dict]:
    """Every well-formed record for a desk, oldest first. Corrupt lines skipped.

    A truncated tail is possible in principle (a process killed mid-write), so
    an unparseable line is dropped rather than allowed to abort the read of an
    otherwise good series.
    """
    path = capture_path(portfolio_id)
    if not path.exists():
        return []
    out = []
    try:
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError as e:
        print(f"  [coverage_capture] read failed: {e}")
        return []
    return out
