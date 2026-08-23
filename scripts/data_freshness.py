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

# Content-aware staleness (2026-07-06, quiet-strength incident): a watchlist
# written by a DEGRADED scan (starved universe, discovery errors) or with very
# few entries must not coast on a fresh mtime. It re-triggers a scan after a
# short damping window — long enough to avoid scan storms while a data source
# is down, short enough to self-heal within the hour.
WATCHLIST_THIN_ENTRIES = 30
DEGRADED_RESCAN_SECONDS = 30 * 60

# Human-approved simulated execution is available at every hour. Session status
# selects the pricing policy; it no longer doubles as an execution lock.

_ET = ZoneInfo("America/New_York")


def watchlist_thin_threshold(portfolio_id: str) -> int:
    """Desk-aware thin-board threshold; fail closed to the fleet default."""
    try:
        from data_files import load_config
        from scan_health import minimum_healthy_board
        return minimum_healthy_board(load_config(portfolio_id))
    except Exception:
        return WATCHLIST_THIN_ENTRIES


def watchlist_age_seconds(portfolio_id: str) -> Optional[float]:
    """Age of the portfolio's watchlist file, or None if missing."""
    wl = DATA_DIR / "portfolios" / portfolio_id / "watchlist.jsonl"
    if not wl.exists():
        return None
    return max(0.0, datetime.now().timestamp() - wl.stat().st_mtime)


def scan_health_path(portfolio_id: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / ".scan_health.json"


def read_scan_health(portfolio_id: str) -> Optional[dict]:
    """Last scan's self-reported health (written by the scan pipeline)."""
    p = scan_health_path(portfolio_id)
    if not p.exists():
        return None
    try:
        import json
        return json.loads(p.read_text())
    except Exception:
        return None


def watchlist_entry_count(portfolio_id: str) -> Optional[int]:
    wl = DATA_DIR / "portfolios" / portfolio_id / "watchlist.jsonl"
    if not wl.exists():
        return None
    try:
        with open(wl) as f:
            return sum(1 for line in f if line.strip())
    except Exception:
        return None


def watchlist_staleness_reason(
    portfolio_id: str, threshold_s: float = WATCHLIST_STALE_SECONDS
) -> Optional[str]:
    """Why the watchlist needs a rescan, or None if it's genuinely healthy.

    Age is necessary but not sufficient: a minutes-old watchlist written by a
    degraded scan is NOT fresh, it's a fresh-looking failure.
    """
    age = watchlist_age_seconds(portfolio_id)
    if age is None:
        return "watchlist missing"
    if age >= threshold_s:
        return f"watchlist {age / 3600:.1f}h old"
    if age >= DEGRADED_RESCAN_SECONDS:
        n = watchlist_entry_count(portfolio_id)
        if n is not None and n < watchlist_thin_threshold(portfolio_id):
            return f"watchlist thin ({n} entries)"
        health = read_scan_health(portfolio_id)
        if health and health.get("degraded"):
            reasons = "; ".join(health.get("reasons") or []) or "unspecified"
            return f"last scan degraded ({reasons})"
    return None


def watchlist_is_stale(portfolio_id: str, threshold_s: float = WATCHLIST_STALE_SECONDS) -> bool:
    return watchlist_staleness_reason(portfolio_id, threshold_s) is not None


def market_status(now: Optional[datetime] = None) -> str:
    """US-equity session label used by display and execution safety gates.

    Labels: PRE_MARKET (04:00–09:30), OPEN (09:30–16:00), AFTER_HOURS
    (16:00–20:00), CLOSED, or WEEKEND. Holidays are not modeled; regular-hours
    source validation remains the final guard on those days.
    """
    now_et = (now or datetime.now(tz=_ET)).astimezone(_ET)
    if now_et.weekday() >= 5:
        return "WEEKEND"
    minutes = now_et.hour * 60 + now_et.minute
    if 4 * 60 <= minutes < 9 * 60 + 30:
        return "PRE_MARKET"
    if 9 * 60 + 30 <= minutes < 16 * 60:
        return "OPEN"
    if 16 * 60 <= minutes < 20 * 60:
        return "AFTER_HOURS"
    return "CLOSED"


def execution_window(
    now: Optional[datetime] = None,
    *,
    status: Optional[str] = None,
) -> dict:
    """Return the authoritative human execution window for ``now``.

    MCR records simulated ledger fills, so a human-approved batch is available
    at any hour. The session still selects the price policy: regular hours use
    cross-checked live prices; active extended sessions prefer a minute quote no
    more than five minutes old, then use the bounded last-observed one-minute
    policy; and fully closed periods use that same bounded observed-price path.
    Price validation remains the final guard.
    """
    now_et = (now or datetime.now(tz=_ET)).astimezone(_ET)
    session = status or market_status(now_et)

    if session == "OPEN":
        message = "Regular-hours execution is available."
        quote_policy = "live_cross_checked"
    elif session == "PRE_MARKET":
        message = (
            "Pre-market execution is available; fills prefer a quote no more than "
            "five minutes old and otherwise use a timestamped, bounded one-minute observation."
        )
        quote_policy = "fresh_extended_then_last_observed_1m"
    elif session == "AFTER_HOURS":
        message = (
            "After-hours execution is available; fills prefer a quote no more than "
            "five minutes old and otherwise use a timestamped, bounded one-minute observation."
        )
        quote_policy = "fresh_extended_then_last_observed_1m"
    else:
        message = (
            "Closed-market execution is available using the most recent actual "
            "one-minute market print; its source and timestamp will be recorded."
        )
        quote_policy = "last_observed_1m"

    return {
        "allowed": True,
        "market_status": session,
        "requires_extended_quote": session != "OPEN",
        "quote_policy": quote_policy,
        "message": message,
    }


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
    ctx["watchlist_entries"] = watchlist_entry_count(portfolio_id)
    if age_s is None:
        ctx["warnings"].append("watchlist file missing — candidates may be empty")
    elif age_s >= WATCHLIST_STALE_SECONDS:
        ctx["warnings"].append(
            f"watchlist is {age_s / 3600:.1f}h old — candidate scores/prices predate this session"
        )
    # Honest briefing: thin or degraded candidate lists are flagged to the PM
    # even when the file is minutes old.
    _n = ctx["watchlist_entries"]
    if _n is not None and _n < watchlist_thin_threshold(portfolio_id):
        ctx["warnings"].append(
            f"candidate list is unusually thin ({_n} entries) — treat coverage as partial"
        )
    _health = read_scan_health(portfolio_id)
    if _health and _health.get("degraded"):
        ctx["warnings"].append(
            "last discovery scan was DEGRADED ("
            + ("; ".join(_health.get("reasons") or []) or "unspecified")
            + ") — the candidate list does not represent the full universe"
        )
    if status != "OPEN":
        ctx["warnings"].append(
            f"market is {status} — execution requires a fresh extended-hours quote; "
            "a prior regular-session close is not a valid fill"
        )
    return ctx
