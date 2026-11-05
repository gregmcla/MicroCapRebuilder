#!/usr/bin/env python3
"""The one source for Today and after-hours figures.

Regular-session and extended-hours moves are kept apart, summed from what each
position already reports. Display only: nothing here reads or writes the books.
"""

from datetime import date, timedelta


def last_session_date(snapshots):
    """The newest weekday in a desk's snapshots, as YYYY-MM-DD, or None."""
    if snapshots is None or getattr(snapshots, "empty", True) or "date" not in snapshots.columns:
        return None
    days = sorted({str(d)[:10] for d in snapshots["date"].dropna()})
    for day in reversed(days):
        try:
            if date.fromisoformat(day).weekday() < 5:
                return day
        except ValueError:
            continue
    return None


def now_status() -> tuple:
    """(session_status, today in New York), using the holiday-aware market clock."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from data_freshness import market_status

    now = datetime.now(ZoneInfo("America/New_York"))
    status = {"OPEN": "regular_hours", "PRE_MARKET": "pre_market",
              "AFTER_HOURS": "after_hours"}.get(market_status(now), "closed")
    return status, now.date()


def _column_sum(positions, column: str) -> float:
    if positions is None or getattr(positions, "empty", True) or column not in positions.columns:
        return 0.0
    return float(positions[column].fillna(0).sum())


def _weekday_before(day: date) -> date:
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _session_date(session_status: str, last_session_date, today: date) -> str:
    if session_status in ("regular_hours", "after_hours"):
        return today.isoformat()
    if session_status == "pre_market":
        # Today's session has not opened, whatever a morning snapshot says.
        if last_session_date and last_session_date < today.isoformat():
            return last_session_date
        return _weekday_before(today).isoformat()
    return last_session_date or _weekday_before(today).isoformat()


def _kind(session_status: str, extended_pnl: float):
    if session_status == "after_hours":
        return "after_hours"
    if session_status == "pre_market":
        return "pre_market"
    if session_status == "closed" and extended_pnl != 0:
        return "after_hours"  # overnight: the last after-hours move still stands
    return None


def _pct(pnl: float, base: float) -> float:
    return round(pnl / base * 100, 4) if base > 0 else 0.0


def session_figures(positions, total_equity: float, *, session_status: str,
                    last_session_date, today: date) -> dict:
    regular = _column_sum(positions, "regular_session_change")
    extended = _column_sum(positions, "extended_hours_change")
    kind = _kind(session_status, extended)
    if kind is None:
        extended = 0.0
    session_date = _session_date(session_status, last_session_date, today)
    return {
        "session_date": session_date,
        "is_today": session_date == today.isoformat(),
        "regular_pnl": round(regular, 2),
        "regular_pct": _pct(regular, total_equity - regular - extended),
        "extended_pnl": round(extended, 2),
        "extended_pct": _pct(extended, total_equity - extended),
        "extended_kind": kind,
    }


def combine_session_figures(rows: list) -> dict:
    """Fleet totals from (figures, equity) pairs, with percents on summed bases."""
    if not rows:
        return {
            "session_date": None, "is_today": False, "regular_pnl": 0.0, "regular_pct": 0.0,
            "extended_pnl": 0.0, "extended_pct": 0.0, "extended_kind": None,
        }
    regular = sum(f["regular_pnl"] for f, _ in rows)
    extended = sum(f["extended_pnl"] for f, _ in rows)
    equity = sum(e for _, e in rows)
    newest = max(f["session_date"] for f, _ in rows)
    kinds = [f["extended_kind"] for f, _ in rows if f["extended_kind"]]
    return {
        "session_date": newest,
        "is_today": any(f["is_today"] for f, _ in rows),
        "regular_pnl": round(regular, 2),
        "regular_pct": _pct(regular, equity - regular - extended),
        "extended_pnl": round(extended, 2),
        "extended_pct": _pct(extended, equity - extended),
        "extended_kind": kinds[0] if kinds else None,
    }
