#!/usr/bin/env python3
"""How much of an audience a stock has, from data MCR already holds.

Two readings per ticker, for the PM brief behind the per-desk
``audience_facts_prompt`` switch (``ai_allocator._apply_audience_facts``):

* ``analyst_count``: Yahoo's ``numberOfAnalystOpinions``, the number of
  sell-side analysts covering the stock. Taken from the ``.info`` this Analyze
  already scored the candidate with, else from the shared ``.info`` cache
  record (``metadata_cache``). No network call is made here.
* ``volume_surge``: average daily volume over the last 10 sessions divided by
  the average over the last 63, from the local bar store under the same
  current-frame rule Analyze's scoring uses (``market_store.current_frames``).
  Yahoo's ``averageVolume10days``/``averageVolume`` are not used: they ride on
  the ``.info`` record and can be days old.

Yahoo leaves the analyst field out when nobody covers a stock, so a real
company record without it reads 0 ("Yahoo lists no analyst coverage"). A
ticker with no figure at all (no record, or a failed or partial fetch) has no
entry: callers show UNKNOWN, never a guessed 0. Nothing here feeds scoring,
gates or sizing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from typing import Callable, Iterable, Optional
from zoneinfo import ZoneInfo

import pandas as pd

from logging_setup import get_logger
from mandate_evidence import EvidenceStatus

_log = get_logger(__name__)

ANALYST_INFO_KEY = "numberOfAnalystOpinions"
VOLUME_RECENT_SESSIONS = 10
VOLUME_BASE_SESSIONS = 63
# A Friday close read on the Tuesday after a Monday holiday is ~4 days old.
VOLUME_CURRENT_MAX_AGE_DAYS = 5.0
_SESSION_CLOSE_ET = time(16, 0)
_ET = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Observation:
    """One value with its provenance, ready to become an ``EvidenceFact``."""

    value: int | float
    as_of: Optional[datetime]
    age_days: Optional[float]
    status: EvidenceStatus


@dataclass
class AudienceReading:
    """Readings by upper-case ticker. A missing ticker means UNKNOWN."""

    analysts: dict[str, Observation] = field(default_factory=dict)
    volume: dict[str, Observation] = field(default_factory=dict)


def is_company_record(info: Optional[dict]) -> bool:
    """True for a populated Yahoo ``.info`` of a listed company.

    The test is ``quoteType == "EQUITY"`` and a positive, finite
    ``marketCap``. A failed or partial fetch does not pass: an empty dict, a
    lone ``trailingPegRatio``, a ``quoteType: NONE`` shell for a delisted
    name, or a sector-only view of a stale record. Nor does an ETF or fund,
    which has no analyst coverage to speak of.
    """
    info = info or {}
    if str(info.get("quoteType") or "").upper() != "EQUITY":
        return False
    try:
        cap = float(info.get("marketCap"))
    except (TypeError, ValueError):
        return False
    return math.isfinite(cap) and cap > 0


def _has_count(info: Optional[dict]) -> bool:
    return (info or {}).get(ANALYST_INFO_KEY) is not None


def analyst_count(info: Optional[dict]) -> Optional[int]:
    """Sell-side analysts covering the stock; None when it cannot be told.

    Yahoo never reports a count of 0: for a stock nobody covers it leaves
    ``numberOfAnalystOpinions`` out. So a real company record without the
    field is 0, unless it still carries a rating (``recommendationKey`` other
    than "none"), which contradicts "no coverage". Anything that is not a
    real company record, or a count that is not a non-negative whole number,
    is None (UNKNOWN).
    """
    info = info or {}
    raw = info.get(ANALYST_INFO_KEY)
    if raw is None:
        if not is_company_record(info):
            return None
        rating = str(info.get("recommendationKey") or "none").strip().lower()
        return 0 if rating == "none" else None
    if isinstance(raw, bool):
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0 or number != int(number):
        return None
    return int(number)


def volume_surge(frame: Optional[pd.DataFrame]) -> Optional[float]:
    """Mean volume of the last 10 sessions over the mean of the last 63, 2 dp.

    None with fewer than 63 bars, any missing or negative volume in the
    window, or a zero 63-session average: too little to say, not "no surge".
    """
    if frame is None or frame.empty or "Volume" not in frame.columns:
        return None
    window = pd.to_numeric(frame["Volume"], errors="coerce").tail(VOLUME_BASE_SESSIONS)
    if len(window) < VOLUME_BASE_SESSIONS or window.isna().any() or (window < 0).any():
        return None
    base = float(window.mean())
    if not math.isfinite(base) or base <= 0:
        return None
    recent = float(window.tail(VOLUME_RECENT_SESSIONS).mean())
    return round(recent / base, 2)


def _age_days(as_of: datetime, now: datetime) -> float:
    return round(max(0.0, (now - as_of).total_seconds() / 86400), 2)


def _parse_as_of(value) -> Optional[datetime]:
    """A timezone-aware datetime from an ISO string, else None."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else None
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None
    return parsed if parsed is not None and parsed.tzinfo is not None else None


def _fundamentals_status(age_days: Optional[float]) -> EvidenceStatus:
    import metadata_cache
    if age_days is None:
        return EvidenceStatus.UNKNOWN
    return (EvidenceStatus.CURRENT
            if float(age_days) * 86400 < metadata_cache.FUNDAMENTALS_TTL_SECONDS
            else EvidenceStatus.STALE)


def _analysts_from_this_run(candidate: dict, info: dict) -> Optional[Observation]:
    """The count from the ``.info`` Analyze scored this candidate with.

    Provenance is the candidate's own fundamentals as-of, exactly as the other
    ``yfinance.info`` facts on the candidate carry it.
    """
    count = analyst_count(info)
    if count is None:
        return None
    as_of = _parse_as_of(candidate.get("fundamentals_as_of"))
    age = candidate.get("fundamentals_age_days")
    if as_of is None or age is None:
        return Observation(count, None, None, EvidenceStatus.UNKNOWN)
    return Observation(count, as_of, round(float(age), 2), _fundamentals_status(age))


def _analysts_from_cache(record, now: datetime) -> Optional[Observation]:
    """The count from a shared ``.info`` cache record, with the record's age."""
    import metadata_cache
    count = analyst_count(metadata_cache.record_info(record))
    if count is None:
        return None
    ts = metadata_cache.record_ts(record)
    if ts < 0:
        return Observation(count, None, None, EvidenceStatus.UNKNOWN)
    as_of = datetime.fromtimestamp(ts, timezone.utc)
    age = _age_days(as_of, now)
    return Observation(count, as_of, age, _fundamentals_status(age))


def _read_volume(tickers: list[str], now: datetime,
                 frames_reader: Optional[Callable] = None) -> dict[str, Observation]:
    """One bar-store read for every ticker, under the scoring's current-frame rule."""
    if not tickers:
        return {}
    try:
        if frames_reader is None:
            from market_store import current_frames as frames_reader
        got = frames_reader(tickers, lookback_sessions=VOLUME_BASE_SESSIONS)
    except Exception as exc:
        _log.warning("audience facts: bar store read failed for %d tickers, "
                     "volume_surge shown UNKNOWN: %s", len(tickers), exc)
        return {}
    if not got:
        return {}
    out: dict[str, Observation] = {}
    for ticker, frame in (got.get("frames") or {}).items():
        ratio = volume_surge(frame)
        if ratio is None:
            continue
        last = pd.Timestamp(frame.index.max()).date()
        as_of = datetime.combine(last, _SESSION_CLOSE_ET, tzinfo=_ET)
        age = _age_days(as_of, now)
        # current_frames already refuses a store more than a session behind;
        # this keeps any other reader from labelling old bars CURRENT.
        status = (EvidenceStatus.CURRENT if age <= VOLUME_CURRENT_MAX_AGE_DAYS
                  else EvidenceStatus.STALE)
        out[str(ticker).upper()] = Observation(ratio, as_of, age, status)
    return out


def read_audience(candidates: Iterable[dict], held_tickers: Iterable[str], *,
                  info_cache: Optional[dict] = None,
                  now: Optional[datetime] = None,
                  cache_loader: Optional[Callable[[], dict]] = None,
                  frames_reader: Optional[Callable] = None) -> AudienceReading:
    """Both readings for every candidate and holding. Local data only; never raises.

    A candidate whose ``.info`` in this run's ``info_cache`` is a real company
    record (or carries a count) takes its analyst count from that record
    alone: a fresh record without the field is 0, never an older cached
    number. Holdings, and candidates the run has no real ``.info`` for (a
    failed fetch, or a sector-only view of a stale record), use the shared
    cache record, loaded once and only if needed.
    """
    now = now or datetime.now(timezone.utc)
    info_cache = info_cache or {}
    reading = AudienceReading()

    candidates = list(candidates or [])
    from_cache: list[str] = []
    for candidate in candidates:
        ticker = str(candidate.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        info = info_cache.get(candidate.get("ticker")) or info_cache.get(ticker)
        if _has_count(info) or is_company_record(info):
            obs = _analysts_from_this_run(candidate, info)
            if obs is not None:
                reading.analysts[ticker] = obs
        else:
            from_cache.append(ticker)
    held = [str(t).strip().upper() for t in (held_tickers or []) if str(t).strip()]
    from_cache.extend(t for t in held if t not in reading.analysts)

    if from_cache:
        try:
            if cache_loader is None:
                import metadata_cache
                cache_loader = metadata_cache.load_info_cache
            cache = cache_loader() or {}
        except Exception as exc:
            _log.warning("audience facts: .info cache read failed, analyst_count "
                         "shown UNKNOWN for %d tickers: %s", len(from_cache), exc)
            cache = {}
        for ticker in from_cache:
            obs = _analysts_from_cache(cache.get(ticker), now)
            if obs is not None:
                reading.analysts[ticker] = obs

    tickers = sorted(({str(c.get("ticker") or "").strip().upper() for c in candidates}
                      | set(held)) - {""})
    reading.volume = _read_volume(tickers, now, frames_reader)
    return reading
