#!/usr/bin/env python3
"""
Data-age awareness for the manual-first pipeline (P1, 2026-07-05 roadmap).

The laptop is not always on: analyze can run at 9:35 via cron or at 2pm when
the lid opens. Instead of implicitly assuming market-open freshness, every
analyze (a) refreshes a stale watchlist first and (b) stamps the true age of
its inputs into the prompt and the decision trace.
"""
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Watchlist older than this triggers a pre-analyze refresh (same 2h threshold
# the analyze.sh shell self-heal used — promoted from patch to principle).
WATCHLIST_STALE_SECONDS = 2 * 3600

_ET = ZoneInfo("America/New_York")


def watchlist_age_seconds(portfolio_id: str) -> Optional[float]:
    """Age of the portfolio's watchlist file, or None if missing."""
    wl = DATA_DIR / "portfolios" / portfolio_id / "watchlist.jsonl"
    if not wl.exists():
        return None
    return max(0.0, datetime.now().timestamp() - wl.stat().st_mtime)


def watchlist_is_stale(portfolio_id: str, threshold_s: float = WATCHLIST_STALE_SECONDS) -> bool:
    age = watchlist_age_seconds(portfolio_id)
    return age is None or age >= threshold_s


def market_status(now: Optional[datetime] = None) -> str:
    """Coarse US-equity session label: OPEN / CLOSED / WEEKEND.

    Regular session only (9:30–16:00 ET, Mon–Fri). Holidays are not modeled —
    a holiday reads as OPEN; the live-price cross-checks at execute time are
    the guard that actually matters there.
    """
    now_et = (now or datetime.now(tz=_ET)).astimezone(_ET)
    if now_et.weekday() >= 5:
        return "WEEKEND"
    minutes = now_et.hour * 60 + now_et.minute
    return "OPEN" if (9 * 60 + 30) <= minutes < 16 * 60 else "CLOSED"


def build_freshness_context(portfolio_id: str) -> dict:
    """Freshness dict for prompt_extras['data_freshness'] and the trace."""
    age_s = watchlist_age_seconds(portfolio_id)
    status = market_status()
    ctx = {
        "as_of": datetime.now(tz=_ET).strftime("%Y-%m-%d %H:%M ET"),
        "market_status": status,
        "watchlist_age_hours": None if age_s is None else round(age_s / 3600, 2),
        "watchlist_refreshed": age_s is not None and age_s < 300,
        "warnings": [],
    }
    if age_s is None:
        ctx["warnings"].append("watchlist file missing — candidates may be empty")
    elif age_s >= WATCHLIST_STALE_SECONDS:
        ctx["warnings"].append(
            f"watchlist is {age_s / 3600:.1f}h old — candidate scores/prices predate this session"
        )
    if status != "OPEN":
        ctx["warnings"].append(
            f"market is {status} — quotes are last-close values; sizing should reflect that fills happen next session"
        )
    return ctx
