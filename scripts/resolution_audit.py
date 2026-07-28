#!/usr/bin/env python3
"""Stage 0 — name what state every ticker's `.info` record is actually in.

Pure classification, no I/O of its own beyond an optional cache read, no
behaviour. It exists so that Stages 1-3 and every operator surface argue from
ONE vocabulary instead of each re-deriving "is this record any good?" with a
slightly different predicate — which is how the fleet ended up with
`_get_stock_info` refetching a stale record, `info_view` collapsing the same
record to sector-only, and the scorer quietly turning both outcomes into the
same 50.0.

The classes are ordered by how much a scorer can actually do with the record:

  FRESH_FULL         within TTL, all seven scorer fields present
  FRESH_PARTIAL      within TTL, 1-6 scorer fields present
  FRESH_SECTOR_ONLY  within TTL, zero scorer fields, but a real sector
  FRESH_EMPTY        within TTL, nothing usable at all
  STALE              past TTL (fields may be present; freshness is the verdict)
  ABSENT             no record
  MALFORMED          record present but its timestamp is unreadable

`STALE` deliberately does NOT look at field completeness: a stale record's
fields are a separate policy question (see the deferred per-field-TTL work),
and folding completeness into the freshness verdict here would smuggle that
policy in through the audit.

Nothing in this module decides anything. `classify_many` is a measurement, and
the histogram it returns is what `mcr doctor` prints and what the coverage
record embeds.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

import metadata_cache

#: The exact `.info` keys `StockScorer` reads for its quality and earnings
#: factors. Kept here as the single canonical list; `test_resolution_audit.py`
#: asserts it still matches what `stock_scorer.py` actually reads, so this
#: cannot silently drift out of date the way a comment would.
EARNINGS_FIELDS = ("earningsQuarterlyGrowth", "revenueGrowth",
                   "trailingPE", "forwardPE")
QUALITY_FIELDS = ("grossMargins", "returnOnEquity", "debtToEquity")
SCORER_FIELDS = EARNINGS_FIELDS + QUALITY_FIELDS

FRESH_FULL = "fresh_full"
FRESH_PARTIAL = "fresh_partial"
FRESH_SECTOR_ONLY = "fresh_sector_only"
FRESH_EMPTY = "fresh_empty"
STALE = "stale"
ABSENT = "absent"
MALFORMED = "malformed"

#: Ordered worst-last, so a printed histogram reads top-down from healthiest.
CLASSES = (FRESH_FULL, FRESH_PARTIAL, FRESH_SECTOR_ONLY, FRESH_EMPTY,
           STALE, MALFORMED, ABSENT)

#: Classes carrying at least one real scorer field — i.e. the scorer can
#: compute quality/earnings from something other than a placeholder.
USABLE_CLASSES = frozenset({FRESH_FULL, FRESH_PARTIAL})


def scorer_fields_present(info: Optional[dict]) -> List[str]:
    """Which scorer fields this info dict actually carries, sorted."""
    if not isinstance(info, dict):
        return []
    return [f for f in SCORER_FIELDS if info.get(f) is not None]


def has_usable_fundamentals(info: Optional[dict]) -> bool:
    """True when the scorer would compute a factor from real data.

    The negation of this is exactly the condition under which today's scorer
    falls back to its 50.0 neutral for BOTH quality and earnings — i.e. the
    fabricated-average case Stage 3 refuses to let reach the board.
    """
    return bool(scorer_fields_present(info))


def classify_record(record, now: Optional[float] = None,
                    ttl: Optional[float] = None) -> str:
    """Classify one raw `(info, ts)` cache record."""
    if record is None:
        return ABSENT
    ttl = metadata_cache.FUNDAMENTALS_TTL_SECONDS if ttl is None else ttl
    now = time.time() if now is None else now
    ts = metadata_cache.record_ts(record)
    if ts is None or ts < 0:
        return MALFORMED
    if not metadata_cache.is_fresh(ts, now, ttl=ttl):
        return STALE
    info = metadata_cache.record_info(record)
    present = scorer_fields_present(info)
    if not present:
        return (FRESH_SECTOR_ONLY
                if metadata_cache.is_real_sector_field(info.get("sector"))
                else FRESH_EMPTY)
    return FRESH_FULL if len(present) == len(SCORER_FIELDS) else FRESH_PARTIAL


def record_age_days(record, now: Optional[float] = None) -> Optional[float]:
    """Age in days, or None when there is no readable timestamp.

    None rather than a sentinel: `record_ts` returns -1.0 for a malformed
    record, and a negative age would read as "fetched in the future" in any
    percentile summary built on top of this.
    """
    if record is None:
        return None
    ts = metadata_cache.record_ts(record)
    if ts is None or ts < 0:
        return None
    now = time.time() if now is None else now
    return (now - ts) / 86400.0


@dataclass
class ResolutionAudit:
    """Per-class counts plus the age distribution, over one ticker population."""
    total: int = 0
    counts: Dict[str, int] = field(default_factory=dict)
    per_ticker: Dict[str, str] = field(default_factory=dict)
    ages: List[float] = field(default_factory=list)

    @property
    def usable(self) -> int:
        return sum(self.counts.get(c, 0) for c in USABLE_CLASSES)

    @property
    def usable_pct(self) -> Optional[float]:
        """None — not 0.0 — when the population was empty.

        Same distinction `CoverageReport.classified_pct` draws, and for the
        same reason: "measured nothing usable" and "there was nothing to
        measure" must not collapse into one number.
        """
        if not self.total:
            return None
        return self.usable / self.total

    def tickers_in(self, *classes: str) -> List[str]:
        wanted = set(classes)
        return sorted(t for t, c in self.per_ticker.items() if c in wanted)

    def age_percentiles(self) -> Dict[str, Optional[float]]:
        if not self.ages:
            return {"median": None, "p90": None, "p95": None, "max": None}
        ordered = sorted(self.ages)

        def pct(p: float) -> float:
            return ordered[min(len(ordered) - 1, int(len(ordered) * p))]

        return {"median": round(statistics.median(ordered), 2),
                "p90": round(pct(0.90), 2),
                "p95": round(pct(0.95), 2),
                "max": round(max(ordered), 2)}

    def to_dict(self) -> dict:
        return {"total": self.total,
                "counts": {c: self.counts.get(c, 0) for c in CLASSES},
                "usable": self.usable,
                "usable_pct": (round(self.usable_pct, 4)
                               if self.usable_pct is not None else None),
                "age_days": self.age_percentiles()}


def classify_many(tickers: Iterable[str], cache: Optional[dict] = None,
                  now: Optional[float] = None,
                  ttl: Optional[float] = None) -> ResolutionAudit:
    """Classify a whole population. Reads the cache once, never writes."""
    cache = metadata_cache.load_info_cache() if cache is None else cache
    ttl = metadata_cache.FUNDAMENTALS_TTL_SECONDS if ttl is None else ttl
    now = time.time() if now is None else now

    out = ResolutionAudit()
    for raw in tickers:
        ticker = str(raw).strip().upper()
        if not ticker:
            continue
        record = cache.get(ticker)
        cls = classify_record(record, now=now, ttl=ttl)
        out.total += 1
        out.counts[cls] = out.counts.get(cls, 0) + 1
        out.per_ticker[ticker] = cls
        age = record_age_days(record, now=now)
        if age is not None:
            out.ages.append(age)
    return out


def format_histogram(audit: ResolutionAudit, indent: str = "  ") -> str:
    """One compact block for `mcr doctor`. Presentation only."""
    if not audit.total:
        return f"{indent}(no tickers)"
    lines = []
    for cls in CLASSES:
        n = audit.counts.get(cls, 0)
        if not n:
            continue
        lines.append(f"{indent}{cls:<18} {n:>6}  ({n / audit.total * 100:5.1f}%)")
    ages = audit.age_percentiles()
    if ages["median"] is not None:
        lines.append(f"{indent}{'age (days)':<18} "
                     f"median {ages['median']:.1f}  p90 {ages['p90']:.1f}  "
                     f"p95 {ages['p95']:.1f}  max {ages['max']:.1f}")
    return "\n".join(lines)
