#!/usr/bin/env python3
"""Stage 3 — resolve every survivor the same way on every run.

Today `_prewarm_info_cache` does `shuffled[:500]` against 531 survivors with
an UNSEEDED shuffle. Two consequences, both measured:

  * ~31 randomly-chosen tickers per run reach the scorer with `info == {}`,
    so `_score_quality` and `_score_earnings` both return their 50.0 neutral.
    In the isolated A/B this moved 31 tickers' composites and swapped 11 of
    150 board names — a real, seed-dependent board.
  * `_passes_filters` skips the market-cap check when `marketCap` is falsy
    (`if market_cap:`). A ticker outside the sample therefore BYPASSES the
    ceiling entirely. Twelve >$1T names sit in the live universe against a
    999,999m ceiling; at ~6% exclusion each, roughly half of all runs let at
    least one mega-cap through a screen it should never clear.

So the cap is not merely a data-quality nuisance — it makes eligibility
nondeterministic. This module removes the sampling entirely: every survivor is
resolved from the local cache, and only genuinely stale-or-absent records are
queued for a BOUNDED network refresh.

The failure rule is the point of the whole exercise. When a ticker still has
no usable fundamentals after its refresh attempt (or after the cap denied it
one), that ticker is marked unresolved and **excluded from candidacy for that
cycle**. It does not get a score row, so nothing downstream —
`get_top_by_blended`, the board selector, the allocator prompt — can ever
consume a number that was invented rather than measured. The exclusion and
its reason are counted and surfaced; the whole scan is blocked only if the
prospective board itself is incomplete or loses safe capacity.

What this module deliberately does NOT touch: how a FRESH_PARTIAL record is
scored. A record carrying 5 of 7 fields still scores exactly as it does today,
neutral-filling the 2 it lacks. Changing that is a policy question about
sector-selective missingness (banks systematically lack `debtToEquity`), and
it is on a separate track with its own replay/backtest plan.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set

import metadata_cache
import resolution_audit

DETERMINISTIC_ENV = "MCR_DETERMINISTIC_RESOLUTION"
DETERMINISTIC_CONFIG_KEY = "deterministic_resolution"

#: Ceiling on `.info` network fetches ONE scan may issue — exactly one wave of
#: the eight existing workers.
#:
#: Scan-time refresh is an EMERGENCY FALLBACK, not a second ingestion job. The
#: nightly `fundamentals_slice` owns keeping the cache current; if it is
#: failing, the right outcome is a visibly degraded scan that someone fixes,
#: not a scan that quietly grows a long tail of network calls to paper over it.
#: A cold or unhealthy cache is surfaced as resolution debt. The write guard
#: blocks only when that debt reaches the prospective board or leaves too few
#: eligible candidates to rebuild it safely; a deep evidenced board is not
#: frozen by unrelated tail names.
SCAN_REFRESH_CAP = 8

#: Degradation reasons, kept as an explicit vocabulary so a count can always
#: be traced to a cause instead of a shrug.
REASON_REFRESH_FAILED = "refresh_failed"
REASON_REFRESH_CAPPED = "refresh_capped"
REASON_NO_FUNDAMENTALS = "no_fundamentals"


def deterministic_enabled(config: Optional[dict] = None) -> bool:
    """Per-desk opt-in: `discovery.deterministic_resolution`. Env wins.

    Per-desk (unlike Stage 2's global flag) because this changes one desk's
    board and nothing shared — the cache is only READ here; the bounded
    refresh writes through the same locked `metadata_cache.save_info_cache`
    every other writer uses.
    """
    raw = os.environ.get(DETERMINISTIC_ENV)
    if raw is not None:
        return metadata_cache.coerce_flag(raw, f"env {DETERMINISTIC_ENV}")
    if config:
        section = (config.get("discovery") or {})
        if isinstance(section, dict) and DETERMINISTIC_CONFIG_KEY in section:
            return metadata_cache.coerce_flag(
                section[DETERMINISTIC_CONFIG_KEY],
                f"config discovery.{DETERMINISTIC_CONFIG_KEY}")
    return False


@dataclass
class ResolutionPlan:
    """What one scan intends to do, computed before any fetch happens."""
    survivors: List[str] = field(default_factory=list)
    #: ticker -> info dict, straight from local caches. Usable ones only.
    resolved: Dict[str, dict] = field(default_factory=dict)
    #: Deterministically ordered, capped. Oldest-first.
    refresh_queue: List[str] = field(default_factory=list)
    #: Stale/absent but denied a refresh slot by the cap.
    capped_out: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"survivors": len(self.survivors),
                "resolved_local": len(self.resolved),
                "refresh_queue": len(self.refresh_queue),
                "capped_out": len(self.capped_out)}


def plan(survivors: Sequence[str], cache: Optional[dict] = None,
         now: Optional[float] = None, cap: int = SCAN_REFRESH_CAP) -> ResolutionPlan:
    """Decide, deterministically, what is already known and what needs fetching.

    Pure: reads the cache, touches the network never. The refresh queue is
    ordered `(as_of, ticker)` — the ticker tiebreak matters because 1,835
    records in the live cache share one write date, and timestamp-only
    ordering would leave the capped slice at the mercy of dict iteration.
    """
    cache = metadata_cache.load_info_cache() if cache is None else cache
    tickers = sorted({str(t).strip().upper() for t in survivors if str(t).strip()})
    out = ResolutionPlan(survivors=tickers)

    needs: List[str] = []
    for ticker in tickers:
        record = cache.get(ticker)
        cls = resolution_audit.classify_record(record, now=now)
        if cls in resolution_audit.USABLE_CLASSES:
            # FRESH_FULL and FRESH_PARTIAL both pass through UNCHANGED — the
            # partial record keeps exactly today's scoring semantics.
            out.resolved[ticker] = dict(metadata_cache.record_info(record))
        else:
            needs.append(ticker)

    def as_of(ticker: str) -> float:
        record = cache.get(ticker)
        if record is None:
            return -1.0
        ts = metadata_cache.record_ts(record)
        return -1.0 if ts is None or ts < 0 else float(ts)

    ordered = sorted(needs, key=lambda t: (as_of(t), t))
    limit = max(0, int(cap))
    out.refresh_queue = ordered[:limit]
    out.capped_out = ordered[limit:]
    return out


@dataclass
class Reconciliation:
    """survivors == scored + degraded + rejected, or the scan lied.

    Held as an explicit object because the previous audit could not say where
    26 of 531 survivors went — they vanished into a `return None` with three
    different meanings. Every exit now has a name and a count.
    """
    survivors: int = 0
    scored: int = 0
    # Exact identities behind ``scored``.  Counts prove the population
    # balances; identities prove the prospective board is drawn from that
    # population.  Keep both because the write barrier needs both guarantees.
    scored_tickers: Set[str] = field(default_factory=set)
    degraded: Dict[str, str] = field(default_factory=dict)   # ticker -> reason
    rejected: Dict[str, str] = field(default_factory=dict)   # ticker -> reason

    @property
    def balanced(self) -> bool:
        return self.survivors == self.scored + len(self.degraded) + len(self.rejected)

    def to_dict(self) -> dict:
        reasons: Dict[str, int] = {}
        for r in self.degraded.values():
            reasons[r] = reasons.get(r, 0) + 1
        rej: Dict[str, int] = {}
        for r in self.rejected.values():
            rej[r] = rej.get(r, 0) + 1
        return {"survivors": self.survivors,
                "scored": self.scored,
                "scored_tickers": sorted(self.scored_tickers),
                "degraded": len(self.degraded),
                "degraded_reasons": reasons,
                "degraded_tickers": sorted(self.degraded),
                "rejected": len(self.rejected),
                "rejected_reasons": rej,
                "balanced": self.balanced}


def degrade_reason(ticker: str, info: Optional[dict], plan_obj: ResolutionPlan) -> str:
    """Why this ticker has nothing usable — capped out, or fetched and empty."""
    if resolution_audit.has_usable_fundamentals(info):
        return ""
    if ticker in plan_obj.capped_out:
        return REASON_REFRESH_CAPPED
    if ticker in plan_obj.refresh_queue:
        return REASON_REFRESH_FAILED
    return REASON_NO_FUNDAMENTALS
