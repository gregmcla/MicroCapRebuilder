#!/usr/bin/env python3
"""Stage 2 — how many `.info` records does this run actually owe?

`fundamentals_slice` currently refreshes `ceil(len(universe)/30)` per
invocation. That divisor is 30 CALENDAR days, but cron fires `0 17 * * 1-5` —
weekdays only, ~21.7 runs per 30-day window. Measured against the production
fleet universe of 5,502 that is 131.4 refreshes per calendar day against the
183.4 required, i.e. **71.7% of the needed rate**, leaving ~1,638 names
permanently unable to refresh inside their own TTL. And on a laptop that
sleeps, a missed run is simply lost: the next run refreshes the same fixed
slice and the debt never appears anywhere.

This module computes the debt from ELAPSED CALENDAR TIME since the last
SUCCESSFUL run, so a machine that was asleep for a week catches up instead of
pretending nothing happened.

The batch formula, and why it is a `max` and not a sum:

    batch = min(max(due, stale_in_universe + expiring_soon),
                configured_batch, HARD_MAX_BATCH)

`expiring_soon` is the look-ahead: records still fresh now that will pass
their TTL within `LOOKAHEAD_DAYS`. Without it the schedule only reacts AFTER
expiry, and records written in one burst expire in one burst. On 2026-10-29,
1,635 records written on a single day lapsed together and every scan excluded
~200 names per desk until the backlog drained. It is disjoint from
`stale_in_universe` (a record is either already stale or about to be), so the
sum double-counts nothing.

`due` is newly-accrued work; `stale_in_universe` is the standing backlog. They
OVERLAP — a record that accrued into "due" is, once past TTL, also counted in
the backlog. Adding them double-counts exactly the records that are most
overdue, inflating the batch on precisely the runs already under the most
pressure. `max` asks the right question: "what is the larger of what just came
due and what is already broken?"

`stale_in_universe` counts tickers in the CURRENT universe only, so a name
that rotates out stops being debt the moment it leaves. Names still in the
universe that cannot be fetched — ~20 delisted/acquired symbols like SQ, PXD
and HES sit in the live cache — do keep consuming a refresh slot each cycle.
That waste is accepted deliberately: the alternative, a persistent quarantine
keyed on fetch failures, cannot distinguish "this ticker no longer exists"
from "yfinance timed out" or "we were throttled", and would evict perfectly
legitimate tickers from the schedule during exactly the provider outages when
the schedule matters most. Failures are logged and counted so the pattern is
visible; retiring dead symbols is universe hygiene and belongs there, not in a
new piece of persistent state inside the refresh loop.

Nothing here performs I/O or fetches. It is arithmetic over a cache snapshot,
so the whole schedule is testable without a network or a clock.
"""
from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

import metadata_cache

#: Absolute ceiling on one run's fetches. Configuration may lower this, never
#: raise it — `resolve_configured_batch` clamps. It is the backstop that makes
#: "no uncontrolled request burst" a property of the code rather than of
#: whoever last edited config.json.
HARD_MAX_BATCH = 600

#: Operational default, deliberately below the ceiling so there is headroom to
#: raise it without a code change if the backlog proves stubborn.
DEFAULT_BATCH = 400

TTL_DAYS = 30

#: Refresh records this many days BEFORE they expire. The nightly ingest runs
#: on weekdays only, so Friday's run must cover everything that lapses before
#: Monday's; one extra day absorbs a missed run.
LOOKAHEAD_DAYS = 4

CATCHUP_ENV = "MCR_FUNDAMENTALS_CATCHUP"
CATCHUP_CONFIG_KEY = "fundamentals_catchup"


def catchup_enabled(config: Optional[dict] = None) -> bool:
    """GLOBAL opt-in — env, else `data/config.json: fundamentals_catchup`.

    Global rather than per-desk because there is exactly one shared
    `stock_info_cache.pkl` and one ingest process writing it. A per-desk flag
    would be a lie: whichever desk flipped it would change the cache every
    other desk reads. So this is canaried as a supervised maintenance run, not
    as a desk feature.
    """
    raw = os.environ.get(CATCHUP_ENV)
    if raw is not None:
        return metadata_cache.coerce_flag(raw, f"env {CATCHUP_ENV}")
    if config and CATCHUP_CONFIG_KEY in config:
        return metadata_cache.coerce_flag(config[CATCHUP_CONFIG_KEY],
                                          f"config {CATCHUP_CONFIG_KEY}")
    return False


def resolve_configured_batch(value) -> int:
    """Operational batch size, clamped into (0, HARD_MAX_BATCH].

    Anything unusable — None, a bool, a string, a negative — falls back to
    DEFAULT_BATCH rather than raising or silently becoming 0 (which would stop
    all refresh) or something huge. A configured value ABOVE the ceiling is
    clamped down, never honoured: that is the whole point of a hard ceiling.
    """
    if isinstance(value, bool) or value is None:
        return DEFAULT_BATCH
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_BATCH
    if n <= 0:
        return DEFAULT_BATCH
    return min(n, HARD_MAX_BATCH)


@dataclass
class Debt:
    """The arithmetic of one run, kept whole so it can be logged verbatim."""
    universe_size: int = 0
    elapsed_days: float = 0.0
    required_rate: float = 0.0
    due: int = 0
    stale_in_universe: int = 0
    expiring_soon: int = 0
    lookahead_days: float = LOOKAHEAD_DAYS
    configured_batch: int = DEFAULT_BATCH
    batch: int = 0

    def to_dict(self) -> dict:
        return {"universe_size": self.universe_size,
                "elapsed_days": round(self.elapsed_days, 3),
                "required_rate": round(self.required_rate, 2),
                "due": self.due,
                "stale_in_universe": self.stale_in_universe,
                "expiring_soon": self.expiring_soon,
                "lookahead_days": self.lookahead_days,
                "configured_batch": self.configured_batch,
                "hard_max_batch": HARD_MAX_BATCH,
                "batch": self.batch}


def compute_debt(universe: Sequence[str], cache: Optional[dict] = None,
                 last_success_ts: Optional[float] = None,
                 now: Optional[float] = None,
                 configured_batch: Optional[int] = None,
                 ttl_days: int = TTL_DAYS,
                 lookahead_days: float = LOOKAHEAD_DAYS) -> Debt:
    """Size this run's slice. Pure arithmetic — no fetch, no write, no clock
    unless `now` is omitted.

    `elapsed_days` is clamped to `[0, ttl_days]`. The upper clamp matters: a
    Mac powered off for three months would otherwise compute a due of ~16,500
    and, absent the clamp, make the ceiling the only thing standing between us
    and a self-inflicted throttling incident. Past one full TTL every record is
    stale anyway, so the backlog term already describes the work correctly.
    The lower clamp handles a clock that went backwards.
    """
    cache = metadata_cache.load_info_cache() if cache is None else cache
    now = time.time() if now is None else now

    uni = sorted({str(t).strip().upper() for t in universe if str(t).strip()})
    n = len(uni)
    batch_cap = resolve_configured_batch(configured_batch)

    lookahead_days = max(0.0, float(lookahead_days))
    debt = Debt(universe_size=n, configured_batch=batch_cap,
                lookahead_days=lookahead_days)
    if not n:
        return debt

    debt.required_rate = n / float(ttl_days)

    if last_success_ts is None:
        # No prior successful run on record. Claim no accrued work and let the
        # standing backlog speak for itself — a first run must not be able to
        # invent an arbitrarily large `due` out of a missing timestamp.
        debt.elapsed_days = 0.0
    else:
        raw = (now - float(last_success_ts)) / 86400.0
        debt.elapsed_days = max(0.0, min(raw, float(ttl_days)))

    debt.due = math.ceil(debt.required_rate * debt.elapsed_days)

    ttl_seconds = ttl_days * 86400
    horizon = now + lookahead_days * 86400
    stale = 0
    expiring = 0
    for ticker in uni:
        record = cache.get(ticker)
        if record is None:
            stale += 1
            continue
        ts = metadata_cache.record_ts(record)
        if ts is None or ts < 0 or not metadata_cache.is_fresh(ts, now, ttl=ttl_seconds):
            stale += 1
        elif not metadata_cache.is_fresh(ts, horizon, ttl=ttl_seconds):
            expiring += 1
    debt.stale_in_universe = stale
    debt.expiring_soon = expiring

    debt.batch = min(max(debt.due, stale + expiring),
                     batch_cap, HARD_MAX_BATCH)
    return debt


def select_targets(universe: Sequence[str], batch: int,
                   cache: Optional[dict] = None,
                   now: Optional[float] = None) -> List[str]:
    """The `batch` most-overdue tickers, deterministically.

    Sort key is `(as_of, ticker)`. The ticker tiebreak is load-bearing, not
    cosmetic: 1,835 records in the live cache share a single write date, so
    ordering by timestamp alone leaves their relative order at the mercy of
    dict iteration and the slice becomes non-reproducible run to run. An
    unseen ticker sorts oldest of all (-1.0), so genuinely new names are
    picked up before merely-stale ones.
    """
    cache = metadata_cache.load_info_cache() if cache is None else cache
    now = time.time() if now is None else now
    if batch <= 0:
        return []

    uni = sorted({str(t).strip().upper() for t in universe if str(t).strip()})

    def as_of(ticker: str) -> float:
        record = cache.get(ticker)
        if record is None:
            return -1.0
        ts = metadata_cache.record_ts(record)
        return -1.0 if ts is None or ts < 0 else float(ts)

    return sorted(uni, key=lambda t: (as_of(t), t))[:batch]
