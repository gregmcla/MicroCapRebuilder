#!/usr/bin/env python3
"""Stage 3 — is the metadata layer healthy enough to rebuild a board?

The watchlist rebuild is destructive: it drops every ticker that is not CORE
or in this run's top-N, and rewrites `watchlist.jsonl` from the maps Step 5
produced. When those maps are thin — a cold `.info` cache, a stalled nightly
ingest, a sector map that lost its file — the rebuild does not fail. It
succeeds, quietly, and writes a board where most names carry "Unknown". The
sector balancer then treats Unknown as a sector and evicts the highest-scoring
of them. That is the failure this module exists to catch BEFORE any byte of
the board is rewritten.

Enforcement is opt-in twice over, and the two are not redundant:

  * **`metadata.sector_coverage_enforce`** must be explicitly true. Nothing
    below rules on anything without it — not the absolute floor, and in
    particular not the relative one. Accumulated history must never be what
    switches a gate on; a desk collecting telemetry is collecting telemetry,
    and it does not silently become a desk being policed on the day it happens
    to have three clean runs.
  * **`metadata.sector_coverage_abs_floor`** must be explicitly configured and
    valid. There is no default. The fleet's real classified-pct has never been
    measured, and a guessed 0.50 would either freeze every board or never fire.

Asking for enforcement without supplying a usable floor is a configuration
error, and it FAILS CLOSED — the board is preserved and the reason says so.
An operator who wrote `sector_coverage_enforce: true` has said they want this
policed; quietly not policing it is the one outcome that betrays the request.
When enforcement is NOT requested, everything here is telemetry and every
failure path is fail-open.

All settings are namespaced `sector_coverage_*` so they cannot be mistaken for
`scan_contract`'s bars-coverage settings, which govern a different quantity
(how much of the universe downloaded) and are read from a different config
section entirely.

Pure: no I/O, no clock, no config file reads. The caller supplies the board,
the resolution, the scan map and the history, so this is testable with real
incident numbers — the same shape as `scan_health.evaluate_gates`.
"""
from __future__ import annotations

import logging
import math
import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import metadata_cache

logger = logging.getLogger(__name__)

# Provenance buckets. Mutually exclusive; they sum to the denominator.
FRESH_RECORD = "fresh_record"
STALE_RECORD = "stale_record"
SECTOR_MAP_ONLY = "sector_map_only"
SCAN_ONLY = "scan_only"
UNCLASSIFIED = "unclassified"

BUCKETS = (FRESH_RECORD, STALE_RECORD, SECTOR_MAP_ONLY, SCAN_ONLY, UNCLASSIFIED)

DEFAULTS = {
    # NOTE: `sector_coverage_abs_floor` is deliberately ABSENT, and so is
    # `sector_coverage_enforce`. Both must be set explicitly per desk; neither
    # has a value that can be arrived at by omission.
    "sector_coverage_rel_factor": 0.60,
    "sector_coverage_history_window": 5,
    "sector_coverage_min_observations": 3,
}

ENFORCE_KEY = "sector_coverage_enforce"
ABS_FLOOR_KEY = "sector_coverage_abs_floor"

_SOURCE_TO_BUCKET = {
    metadata_cache.SECTOR_FRESH_RECORD: FRESH_RECORD,
    metadata_cache.SECTOR_STALE_RECORD: STALE_RECORD,
    metadata_cache.SECTOR_MAP: SECTOR_MAP_ONLY,
}


@dataclass
class CoverageReport:
    """Per-provenance counts over the prospective board.

    Five buckets rather than one ratio because they fail differently and are
    fixed differently. `sector_map_only` climbing while `fresh_record` falls is
    the signature of a dead nightly ingest — the board still classifies, so a
    single merged number stays green while the underlying data ages out.
    """
    denominator: int = 0
    fresh_record: int = 0
    stale_record: int = 0
    sector_map_only: int = 0
    scan_only: int = 0
    unclassified: int = 0
    per_ticker: Dict[str, str] = field(default_factory=dict)

    @property
    def classified(self) -> int:
        return self.denominator - self.unclassified

    @property
    def classified_pct(self) -> Optional[float]:
        """None — not 0.0 — when there is nothing to measure.

        The distinction is load-bearing. 0.0 means "we looked and found
        nothing classified", which is a degradation; None means "there was no
        board to look at", which is not. Writing 0.0 here is also what would
        poison the trailing baseline for every later run.
        """
        if not self.denominator:
            return None
        return self.classified / self.denominator

    @property
    def fresh_pct(self) -> Optional[float]:
        """Fresh-record share. Reported, never gated on — it is the
        ingest-health signal, and gating on it would mark every desk degraded
        given the 30-day `.info` TTL."""
        if not self.denominator:
            return None
        return self.fresh_record / self.denominator

    def to_dict(self) -> dict:
        return {
            "denominator": self.denominator,
            FRESH_RECORD: self.fresh_record,
            STALE_RECORD: self.stale_record,
            SECTOR_MAP_ONLY: self.sector_map_only,
            SCAN_ONLY: self.scan_only,
            UNCLASSIFIED: self.unclassified,
            "classified": self.classified,
            "classified_pct": (round(self.classified_pct, 4)
                               if self.classified_pct is not None else None),
            "fresh_pct": (round(self.fresh_pct, 4)
                          if self.fresh_pct is not None else None),
        }


def measure(board: Sequence[str], resolution, sector_map: Optional[dict]) -> CoverageReport:
    """Bucket every ticker on the prospective board by where its sector came from.

    `board` is the population the rebuild will actually persist as non-CORE
    entries — see `WatchlistManager._prospective_board`. CORE is excluded by
    the caller: CORE is written regardless of its metadata, so counting it
    would let a desk with unclassifiable CORE names sit degraded forever.

    Classification uses `is_real_sector_field`, the STRICT predicate — the same
    one `merge_field` applies when the value is written to an entry. Membership
    in `resolution.resolved` is not enough: `resolve()` uses the lax legacy
    predicate, so a `.info` record carrying `sector: 17` lands in `resolved`
    but is refused at the merge and the entry stays Unknown. Counting it as
    classified would overstate coverage by exactly the names that are broken.
    """
    report = CoverageReport()
    sector_map = sector_map or {}
    resolved = getattr(resolution, "resolved", {}) or {}
    sources = getattr(resolution, "sector_source", {}) or {}

    for raw in board:
        ticker = str(raw).strip().upper()
        if not ticker:
            continue
        report.denominator += 1

        bucket = None
        if metadata_cache.is_real_sector_field(resolved.get(ticker)):
            bucket = _SOURCE_TO_BUCKET.get(sources.get(ticker))
        if bucket is None:
            scan = sector_map.get(raw, sector_map.get(ticker))
            bucket = (SCAN_ONLY if metadata_cache.is_real_sector_field(scan)
                      else UNCLASSIFIED)

        setattr(report, bucket, getattr(report, bucket) + 1)
        report.per_ticker[ticker] = bucket

    return report


def _setting(config: Optional[dict], key: str):
    section = (config or {}).get("metadata")
    if isinstance(section, dict) and key in section:
        return section[key]
    return DEFAULTS.get(key)


def _as_fraction(value, key: str) -> Optional[float]:
    """A coverage fraction in (0, 1], or None if absent/unusable.

    Refuses rather than guesses. A malformed floor must not silently become a
    permissive one — nor a strict one that freezes a desk's board — so anything
    that is not a real number in range is logged and dropped, leaving that gate
    simply unarmed.
    """
    if value is None:
        return None
    # `bool` is a subclass of `int`, so `float(True)` is 1.0 — a coverage floor
    # of 100%, silently accepted from a config that plainly meant something
    # else. A boolean is never a fraction.
    if isinstance(value, bool):
        logger.warning("metadata_coverage: boolean %s %r is not a fraction "
                       "— gate unarmed", key, value)
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        logger.warning("metadata_coverage: non-numeric %s %r — gate unarmed", key, value)
        return None
    if math.isnan(out) or math.isinf(out) or not (0 < out <= 1):
        logger.warning("metadata_coverage: %s %r out of range (0, 1] — gate unarmed",
                       key, value)
        return None
    return out


def absolute_floor(config: Optional[dict]) -> Optional[float]:
    """The configured absolute floor, or None when absent/malformed.

    There is no fallback. `DEFAULTS` deliberately has no
    `sector_coverage_abs_floor` entry, so a desk that never configures it never
    gets an absolute gate — and, because enforcement requires this value, never
    gets a relative one either.
    """
    section = (config or {}).get("metadata")
    if not isinstance(section, dict) or ABS_FLOOR_KEY not in section:
        return None
    return _as_fraction(section[ABS_FLOOR_KEY], ABS_FLOOR_KEY)


def enforcement_requested(config: Optional[dict]) -> bool:
    """True only when the desk explicitly asked to be policed.

    Strict coercion, the same rule `metadata_cache.hydrate_all_enabled` uses:
    the string "false" is truthy to `bool()`, and a config that says off must
    never read as on. Anything unrecognised is refused, logged, and treated as
    NOT requested — an unparseable value is not an explicit request, so it
    cannot trip the fail-closed path either.
    """
    section = (config or {}).get("metadata")
    if not isinstance(section, dict) or ENFORCE_KEY not in section:
        return False
    return metadata_cache.coerce_flag(section[ENFORCE_KEY],
                                      f"config metadata.{ENFORCE_KEY}")


def clean_observations(history: Optional[Sequence],
                       floor: Optional[float] = None) -> List[float]:
    """Usable classified-pct samples from a caller-supplied history.

    Drops None and out-of-range values. The caller (`scan_health`) is what
    drops DEGRADED runs; keeping the two filters separate means a degraded run
    can still be recorded honestly in history while being excluded from the
    baseline it would otherwise soften.

    A literal 0.0 is dropped too, and that is deliberate rather than incidental
    to the range check. A run that classified nothing is not a baseline sample —
    it is the outage.

    `floor` drops every sample BELOW the configured absolute floor, and that is
    the one filter that matters most in practice. Enforcement is switched on
    after a period of telemetry-only running, and that period is exactly when
    the desk was recording its worst numbers — nobody turns a gate on while
    things look fine. Admitting those samples would set the first enforced
    baseline from the outage they were meant to catch. A sample the desk would
    now be blocked for is not evidence of what normal looks like.

    Every filter here moves the median UP, never down, so each can only make
    the relative gate stricter. That direction is the safe one to be wrong in.
    """
    out = []
    for value in (history or []):
        frac = _as_fraction(value, "observation")
        if frac is None:
            continue
        if floor is not None and frac < floor:
            continue
        out.append(frac)
    return out


def _verdict(enforced: bool, reasons: List[str], **extra) -> dict:
    out = {
        "enforcement_requested": extra.pop("enforcement_requested", enforced),
        "enforced": enforced,
        "degraded": bool(reasons),
        "reasons": reasons,
        "config_error": extra.pop("config_error", False),
        "abs_floor": None,
        "rel_factor": None,
        "rel_floor": None,
        "median_classified_pct": None,
        "observations": 0,
        "min_observations": DEFAULTS["sector_coverage_min_observations"],
    }
    out.update(extra)
    return out


def evaluate(report: CoverageReport, config: Optional[dict],
             history: Optional[Sequence] = None) -> dict:
    """Rule on the report. Returns the verdict block, never raises.

    Three states, not two:

      * **not requested** — `enforced` False, `degraded` False, full telemetry.
        Every desk, today. Nothing here can block a rebuild.
      * **requested but unconfigurable** — `config_error` True and `degraded`
        True. An operator asked to be policed and the policy is unusable; the
        board is preserved and the reason names the key. Silently not policing
        is the one response that betrays the request.
      * **requested and armed** — the floors apply.
    """
    requested = enforcement_requested(config)
    abs_floor = absolute_floor(config)

    if not requested:
        # Telemetry only. The absolute floor is still reported when present, so
        # an operator can see what WOULD have happened before switching it on,
        # but nothing is enforced and no failure path here can block.
        return _verdict(False, [], enforcement_requested=False,
                        abs_floor=abs_floor)

    if abs_floor is None:
        raw = ((config or {}).get("metadata") or {}).get(ABS_FLOOR_KEY, "<absent>")
        return _verdict(
            True,
            [f"metadata.{ENFORCE_KEY} is on but metadata.{ABS_FLOOR_KEY} is "
             f"absent or unusable ({raw!r}); refusing to rebuild on an "
             f"unenforceable policy"],
            enforcement_requested=True, config_error=True)

    window = _setting(config, "sector_coverage_history_window")
    try:
        window = max(1, int(window))
    except (TypeError, ValueError):
        window = DEFAULTS["sector_coverage_history_window"]

    try:
        min_obs = max(1, int(_setting(config, "sector_coverage_min_observations")))
    except (TypeError, ValueError):
        min_obs = DEFAULTS["sector_coverage_min_observations"]

    rel_factor = _as_fraction(_setting(config, "sector_coverage_rel_factor"),
                              "sector_coverage_rel_factor")

    # Samples below the configured floor never enter the baseline — see
    # `clean_observations`. Applied BEFORE the window, so the window selects
    # from eligible samples rather than being spent on discarded ones.
    observations = clean_observations(history, floor=abs_floor)[-window:]

    rel_floor = None
    median = None
    if len(observations) >= min_obs and rel_factor is not None:
        median = statistics.median(observations)
        rel_floor = rel_factor * median

    pct = report.classified_pct
    reasons: List[str] = []

    # An empty board is a discovery problem, not a metadata one. Ruling on it
    # here would freeze a desk for a reason this gate cannot diagnose.
    if pct is not None:
        if pct < abs_floor:
            reasons.append(
                f"metadata coverage {pct:.0%} below configured absolute floor "
                f"{abs_floor:.0%} ({report.classified}/{report.denominator} classified)")
        if rel_floor is not None and pct < rel_floor:
            reasons.append(
                f"metadata coverage {pct:.0%} far below this desk's median "
                f"{median:.0%} (< {rel_factor:.0%} x median, "
                f"{len(observations)} eligible observation(s))")

    return _verdict(
        True, reasons,
        enforcement_requested=True,
        abs_floor=abs_floor,
        rel_factor=rel_factor,
        rel_floor=round(rel_floor, 4) if rel_floor is not None else None,
        median_classified_pct=round(median, 4) if median is not None else None,
        observations=len(observations),
        min_observations=min_obs)
