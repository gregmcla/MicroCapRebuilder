#!/usr/bin/env python3
"""Market Trend and Risk weather: the regime view the PM sees (2026-11 redesign).

Replaces the PM's "Regime: SIDEWAYS (weak)" line with two plain facts about a
desk's benchmark, worked out from completed daily bars only:

- **Trend** UP or DOWN: which side of its 200-day average the index is on, with
  a 2% buffer. The trend turns DOWN only after a close more than 2% below the
  average and turns UP only after a close more than 2% above it, so a pullback
  that grazes the average does not flip it. On ^GSPC history this flips about
  2-3 times a year against about 16 for the old 3-day 50/200 rule.
- **Phase**: where the index sits against its 50-day average and how far it
  moved over 20 sessions ("pulling back", "rallying"). Described, never a switch.
- **Risk weather** CALM / NORMAL / STORMY from the VIX and the index's own
  20-day swings measured against their 1-year median, with entry and exit
  thresholds apart so it does not flicker. On history the next month's swings
  rise from CALM to NORMAL to STORMY on both ^GSPC and ^RUT.

The classifier reports its own health: the symbol, the bars it used and the date
of the last one. Too few bars, a stale last bar or a failed download gives
``status == "UNKNOWN"`` with a reason. It never falls back to another symbol
(the old reader silently swapped in IWM or SPY).

Completed bars only: during the session Yahoo's daily series carries today's
still-moving candle, and the bars cache can hold it for an hour. A bar dated
today is used only from 17:00 ET, and the download refuses cache entries
written before the latest 17:00 ET cutoff (the ingest's rule), so a mid-session
candle can never be read as a close.

``classify_market`` is a pure function over close series; ``fetch_market_view``
is the only part that reads market data, through ``price_layer``.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import asdict, dataclass
from typing import Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

# ─── Rule constants (calibrated on ^GSPC / ^RUT / ^VIX, 1996-2026) ───────────
SMA_SHORT = 50
SMA_LONG = 200
TREND_BUFFER = 0.02          # trend flips only on a close 2% past the 200-day
SLOPE_LOOKBACK = 20          # "rising" / "falling" 200-day: vs 20 sessions ago
RETURN_LOOKBACK = 20         # the phase line's 20-day move
SWING_WINDOW = 20            # realised swings: 20-day annualised volatility
SWING_MEDIAN_WINDOW = 252    # ... measured against its own 1-year median

# Risk weather thresholds: (enter, leave). STORMY on VIX >= 26 or swings >= 2x
# their median; it lasts until VIX < 20 and swings < 1.25x. CALM needs VIX < 14
# and swings < 0.75x; it lasts until VIX >= 18 or swings >= 1x.
VIX_STORMY = (26.0, 20.0)
SWINGS_STORMY = (2.0, 1.25)
VIX_CALM = (14.0, 18.0)
SWINGS_CALM = (0.75, 1.0)

# Enough bars for the 200-day average, the 1-year swing median and a settled
# buffered trend. A 2-year download gives about 500.
MIN_INDEX_BARS = 320
MIN_VIX_BARS = 60
FETCH_PERIOD = "2y"

# A daily bar is final from 17:00 ET (ingest_daily's _DAILY_BAR_FINAL_AFTER).
DAILY_BAR_FINAL_AFTER = dt.time(17, 0)
# Weekdays without a bar tolerated before the series counts as stale: one
# market holiday.
MAX_MISSING_SESSIONS = 1

TREND_UP = "UP"
TREND_DOWN = "DOWN"
CALM, NORMAL, STORMY = "CALM", "NORMAL", "STORMY"
STATUS_OK, STATUS_UNKNOWN = "OK", "UNKNOWN"
PHASE_PULLBACK = "pulling_back"
PHASE_RALLY = "rallying"
PHASE_WITH_TREND = "with_trend"


@dataclass
class MarketView:
    """Trend, phase and risk weather for one benchmark, with the input's health."""
    symbol: str
    status: str                       # OK | UNKNOWN
    reason: Optional[str] = None      # why UNKNOWN
    as_of: Optional[str] = None       # when it was worked out (ET, ISO)
    bars_used: int = 0
    last_bar_date: Optional[str] = None
    trend: Optional[str] = None       # UP | DOWN
    trend_since: Optional[str] = None
    trend_since_is_floor: bool = False  # True: no flip in the window; held at least since then
    close: Optional[float] = None
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    sma_200_rising: Optional[bool] = None
    gap_50_pct: Optional[float] = None
    gap_200_pct: Optional[float] = None
    return_20d_pct: Optional[float] = None
    phase: Optional[str] = None
    weather: Optional[str] = None     # CALM | NORMAL | STORMY, None when unknown
    weather_reason: Optional[str] = None
    vix: Optional[float] = None
    vix_last_bar_date: Optional[str] = None
    swings_20d_pct: Optional[float] = None
    swings_ratio: Optional[float] = None

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK

    def to_dict(self) -> dict:
        return asdict(self)


# ─── Series rules (used by the classifier and the history replay) ─────────────

def trend_series(close: pd.Series) -> pd.Series:
    """Buffered trend per bar: "UP", "DOWN", or None before the 200-day exists."""
    close = close.astype(float)
    sma = close.rolling(SMA_LONG).mean()
    out: list = []
    up: Optional[bool] = None
    for price, avg in zip(close.to_numpy(), sma.to_numpy()):
        if np.isnan(avg):
            out.append(None)
            continue
        if up is None:
            up = bool(price > avg)
        elif up and price < avg * (1 - TREND_BUFFER):
            up = False
        elif not up and price > avg * (1 + TREND_BUFFER):
            up = True
        out.append(TREND_UP if up else TREND_DOWN)
    return pd.Series(out, index=close.index, dtype=object)


def swings(close: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(20-day annualised volatility, that volatility over its 1-year median)."""
    vol = np.log(close.astype(float)).diff().rolling(SWING_WINDOW).std() * np.sqrt(252)
    median = vol.rolling(SWING_MEDIAN_WINDOW, min_periods=SWING_MEDIAN_WINDOW).median()
    return vol, vol / median


def weather_series(close: pd.Series, vix: pd.Series) -> pd.Series:
    """Buffered risk weather per index bar, or None where an input is missing.

    VIX is matched to the index's dates exactly; a day without a VIX close
    resets nothing but reads None.
    """
    _vol, ratio = swings(close)
    vix_on = vix.astype(float).reindex(close.index)
    out: list = []
    state: Optional[str] = None
    for v, r in zip(vix_on.to_numpy(), ratio.to_numpy()):
        if np.isnan(v) or np.isnan(r):
            out.append(None)
            continue
        if state == STORMY and v < VIX_STORMY[1] and r < SWINGS_STORMY[1]:
            state = NORMAL
        elif state == CALM and (v >= VIX_CALM[1] or r >= SWINGS_CALM[1]):
            state = NORMAL
        if state in (None, NORMAL):
            if v >= VIX_STORMY[0] or r >= SWINGS_STORMY[0]:
                state = STORMY
            elif v < VIX_CALM[0] and r < SWINGS_CALM[0]:
                state = CALM
            else:
                state = NORMAL
        out.append(state)
    return pd.Series(out, index=close.index, dtype=object)


# ─── Completed bars and staleness ─────────────────────────────────────────────

def _et(now: Optional[dt.datetime]) -> dt.datetime:
    if now is None:
        return dt.datetime.now(tz=ET)
    if now.tzinfo is None:
        return now.replace(tzinfo=ET)
    return now.astimezone(ET)


def final_bar_cutoff(now: Optional[dt.datetime] = None) -> dt.datetime:
    """The latest 17:00 ET at or before ``now``: bars cached before it may be partial."""
    now_et = _et(now)
    cutoff = now_et.replace(hour=DAILY_BAR_FINAL_AFTER.hour, minute=DAILY_BAR_FINAL_AFTER.minute,
                            second=0, microsecond=0)
    if now_et.time() < DAILY_BAR_FINAL_AFTER:
        cutoff -= dt.timedelta(days=1)
    return cutoff


def completed_bars(close: pd.Series, now: Optional[dt.datetime] = None) -> pd.Series:
    """Drop any bar that may still be moving: today's before 17:00 ET, and any future date."""
    now_et = _et(now)
    today = now_et.date()
    close = close.dropna()
    if close.empty:
        return close
    dates = pd.Index([pd.Timestamp(ts).date() for ts in close.index])
    keep = dates < today if now_et.time() < DAILY_BAR_FINAL_AFTER else dates <= today
    return close[np.asarray(keep)]


def last_final_session(now: Optional[dt.datetime] = None) -> dt.date:
    """The latest weekday whose daily bar is final at ``now`` (holidays not modelled)."""
    now_et = _et(now)
    day = now_et.date()
    if now_et.time() < DAILY_BAR_FINAL_AFTER:
        day -= dt.timedelta(days=1)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day


def missing_sessions(last_bar: dt.date, now: Optional[dt.datetime] = None) -> int:
    """Weekdays after ``last_bar`` up to the latest final session that have no bar."""
    expected = last_final_session(now)
    if last_bar >= expected:
        return 0
    return int(np.busday_count(last_bar + dt.timedelta(days=1), expected + dt.timedelta(days=1)))


# ─── The classifier ───────────────────────────────────────────────────────────

def _unknown(symbol: str, reason: str, now_et: dt.datetime, bars: int = 0,
             last_bar: Optional[dt.date] = None) -> MarketView:
    return MarketView(symbol=symbol, status=STATUS_UNKNOWN, reason=reason,
                      as_of=now_et.isoformat(timespec="seconds"), bars_used=bars,
                      last_bar_date=last_bar.isoformat() if last_bar else None)


def classify_market(index_close: Optional[pd.Series], vix_close: Optional[pd.Series],
                    symbol: str, now: Optional[dt.datetime] = None) -> MarketView:
    """Trend, phase and risk weather from daily closes. Pure; never raises on data.

    ``index_close`` and ``vix_close`` are close series indexed by bar date. Bars
    that may still be moving at ``now`` are dropped first. A short or stale index
    series gives UNKNOWN; a missing or stale VIX leaves the trend standing and
    the weather unknown.
    """
    now_et = _et(now)
    if index_close is None or len(index_close) == 0:
        return _unknown(symbol, "no bars", now_et)
    close = completed_bars(pd.Series(index_close, dtype=float), now_et)
    if close.empty:
        return _unknown(symbol, "no completed bars", now_et)
    last_bar = pd.Timestamp(close.index[-1]).date()
    if len(close) < MIN_INDEX_BARS:
        return _unknown(symbol, f"{len(close)} completed bars, need {MIN_INDEX_BARS}",
                        now_et, len(close), last_bar)
    gap = missing_sessions(last_bar, now_et)
    if gap > MAX_MISSING_SESSIONS:
        return _unknown(symbol, f"last bar {last_bar.isoformat()} is {gap} sessions old",
                        now_et, len(close), last_bar)

    trend = trend_series(close)
    sma50 = close.rolling(SMA_SHORT).mean()
    sma200 = close.rolling(SMA_LONG).mean()
    price = float(close.iloc[-1])
    s50 = float(sma50.iloc[-1])
    s200 = float(sma200.iloc[-1])
    current = trend.iloc[-1]
    valid = trend.dropna()
    changes = valid.ne(valid.shift())
    spell_start = valid.index[changes.to_numpy()][-1]
    since_is_floor = spell_start == valid.index[0]

    phase = PHASE_WITH_TREND
    if current == TREND_UP and price < s50:
        phase = PHASE_PULLBACK
    elif current == TREND_DOWN and price > s50:
        phase = PHASE_RALLY

    view = MarketView(
        symbol=symbol, status=STATUS_OK,
        as_of=now_et.isoformat(timespec="seconds"),
        bars_used=len(close), last_bar_date=last_bar.isoformat(),
        trend=current, trend_since=pd.Timestamp(spell_start).date().isoformat(),
        trend_since_is_floor=bool(since_is_floor),
        close=round(price, 2), sma_50=round(s50, 2), sma_200=round(s200, 2),
        sma_200_rising=bool(s200 > float(sma200.iloc[-1 - SLOPE_LOOKBACK])),
        gap_50_pct=round((price / s50 - 1) * 100, 2),
        gap_200_pct=round((price / s200 - 1) * 100, 2),
        return_20d_pct=round((price / float(close.iloc[-1 - RETURN_LOOKBACK]) - 1) * 100, 2),
        phase=phase,
    )

    vol, ratio = swings(close)
    view.swings_20d_pct = round(float(vol.iloc[-1]) * 100, 1)
    view.swings_ratio = round(float(ratio.iloc[-1]), 2)
    if vix_close is None or len(vix_close) == 0:
        view.weather_reason = "no VIX bars"
        return view
    vix = completed_bars(pd.Series(vix_close, dtype=float), now_et)
    if len(vix) < MIN_VIX_BARS:
        view.weather_reason = f"{len(vix)} completed VIX bars, need {MIN_VIX_BARS}"
        return view
    view.vix_last_bar_date = pd.Timestamp(vix.index[-1]).date().isoformat()
    vix.index = pd.DatetimeIndex([pd.Timestamp(ts).normalize().tz_localize(None)
                                  if pd.Timestamp(ts).tzinfo else pd.Timestamp(ts).normalize()
                                  for ts in vix.index])
    close_n = close.copy()
    close_n.index = pd.DatetimeIndex([pd.Timestamp(ts).normalize().tz_localize(None)
                                      if pd.Timestamp(ts).tzinfo else pd.Timestamp(ts).normalize()
                                      for ts in close.index])
    if close_n.index[-1] not in vix.index:
        view.weather_reason = (f"no VIX close for {last_bar.isoformat()} "
                               f"(last VIX bar {view.vix_last_bar_date})")
        return view
    weather = weather_series(close_n, vix).iloc[-1]
    view.vix = round(float(vix.loc[close_n.index[-1]]), 2)
    if weather is None:
        view.weather_reason = "not enough history for the swing median"
        return view
    view.weather = weather
    return view


# ─── What the PM reads ────────────────────────────────────────────────────────

def _pct(value: float) -> str:
    return f"{abs(value):.1f}%"


def format_pm_block(view: Optional[MarketView]) -> str:
    """The PM's market block: facts only. Empty when the view is unknown.

    Health problems are operator telemetry, never a caveat in the prompt: an
    UNKNOWN view leaves the block out, and an unknown weather leaves its line out.
    """
    if view is None or not view.ok:
        return ""
    side = "above" if view.gap_200_pct >= 0 else "below"
    slope = "rising" if view.sma_200_rising else "falling"
    since = (f"trend has held since at least {view.trend_since}" if view.trend_since_is_floor
             else f"trend has held since {view.trend_since}")
    trend_line = f"  Trend: {view.trend} — {_pct(view.gap_200_pct)} {side} a {slope} 200-day average"
    if view.trend == TREND_UP and view.gap_200_pct < 0:
        trend_line += f"; it turns DOWN only after a close {TREND_BUFFER:.0%} below it"
    elif view.trend == TREND_DOWN and view.gap_200_pct > 0:
        trend_line += f"; it turns UP only after a close {TREND_BUFFER:.0%} above it"
    trend_line += f" ({since})\n"

    side50 = "above" if view.gap_50_pct >= 0 else "below"
    phase_word = {PHASE_PULLBACK: "pulling back", PHASE_RALLY: "rallying"}.get(
        view.phase, "moving with the trend")
    phase_line = (f"  Right now: {phase_word} — {_pct(view.gap_50_pct)} {side50} the 50-day, "
                  f"{view.return_20d_pct:+.1f}% over 20 days\n")

    weather_line = ""
    if view.weather:
        ratio = view.swings_ratio
        if ratio < 0.85:
            swings_text = f"index swings below their 1-year median ({ratio:.2f}x)"
        elif ratio <= 1.25:
            swings_text = "index swings near their 1-year median"
        else:
            swings_text = f"index swings {ratio:.1f}x their 1-year median"
        weather_line = f"  Risk weather: {view.weather} — VIX {view.vix:.1f}; {swings_text}\n"

    return f"MARKET ({view.symbol}):\n{trend_line}{phase_line}{weather_line}"


# ─── Reading the data ─────────────────────────────────────────────────────────

def _closes(symbol: str, now: dt.datetime) -> Optional[pd.Series]:
    from portfolio_state import flatten_yf_close
    from price_layer import daily_bars

    df = daily_bars(symbol, period=FETCH_PERIOD, progress=False, auto_adjust=True,
                    not_before=final_bar_cutoff(now).timestamp())
    if df is None or df.empty:
        return None
    return flatten_yf_close(df).dropna().astype(float)


def fetch_market_view(symbol: str, now: Optional[dt.datetime] = None) -> MarketView:
    """Download completed bars for ``symbol`` and ^VIX, then classify. Never raises.

    No fallback symbol: a failed download is UNKNOWN, logged for the operator.
    """
    now_et = _et(now)
    try:
        index_close = _closes(symbol, now_et)
    except Exception as e:
        log.warning("market view %s: benchmark download failed: %s", symbol, e)
        return _unknown(symbol, f"download failed: {e}", now_et)
    if index_close is None:
        view = _unknown(symbol, "download returned no bars", now_et)
    else:
        vix_close = None
        try:
            vix_close = _closes("^VIX", now_et)
        except Exception as e:
            log.warning("market view %s: VIX download failed: %s", symbol, e)
        view = classify_market(index_close, vix_close, symbol, now_et)
    if not view.ok:
        log.warning("market view %s UNKNOWN: %s (bars %d, last bar %s)",
                    symbol, view.reason, view.bars_used, view.last_bar_date)
    elif view.weather is None:
        log.warning("market view %s: risk weather unknown: %s", symbol, view.weather_reason)
    return view
