"""
Scan health + content-aware watchlist freshness (quiet-strength incident,
2026-07-06).

Law under test: a watchlist written by a degraded scan, or with very few
entries, must not coast on a fresh mtime — it re-triggers a rescan after the
damping window, and the PM's briefing says so honestly. Mtime-freshness is
necessary but never sufficient.
"""
import json
import os
import time

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)

from data_freshness import (
    DEGRADED_RESCAN_SECONDS,
    WATCHLIST_THIN_ENTRIES,
    build_freshness_context,
    scan_health_path,
    watchlist_staleness_reason,
)


def _age_watchlist(sp, seconds: float) -> None:
    t = time.time() - seconds
    os.utime(sp.watchlist_path(), (t, t))


def _write_thin_watchlist(sp, n: int) -> None:
    with open(sp.watchlist_path(), "w") as f:
        for i in range(n):
            f.write(json.dumps({"ticker": f"T{i:03d}", "status": "ACTIVE"}) + "\n")


def _write_healthy_watchlist(sp) -> None:
    _write_thin_watchlist(sp, WATCHLIST_THIN_ENTRIES + 40)


def test_thin_watchlist_goes_stale_after_damping_window(seed_portfolio):
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_thin_watchlist(sp, 13)

    # Inside the damping window: thin but NOT stale (no scan storms while a
    # data source is down).
    _age_watchlist(sp, 5 * 60)
    assert watchlist_staleness_reason(sp.portfolio_id) is None

    # Past the damping window: thin forfeits the freshness grace.
    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)
    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "thin" in reason and "13" in reason


def test_degraded_scan_marker_forfeits_freshness(seed_portfolio):
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_healthy_watchlist(sp)  # plenty of entries — thin check won't fire
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 38, "degraded": True, "reasons": ["universe 38 < 150"],
    }))

    _age_watchlist(sp, 5 * 60)
    assert watchlist_staleness_reason(sp.portfolio_id) is None  # damped

    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)
    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "degraded" in reason and "universe 38" in reason


def test_healthy_fresh_watchlist_stays_fresh(seed_portfolio):
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_healthy_watchlist(sp)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 1200, "degraded": False, "reasons": [],
    }))
    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)  # 31min — healthy grace is 2h
    assert watchlist_staleness_reason(sp.portfolio_id) is None

    _age_watchlist(sp, 3 * 3600)  # normal age-out still applies
    reason = watchlist_staleness_reason(sp.portfolio_id)
    assert reason is not None and "h old" in reason


def test_concentrated_desk_does_not_retry_a_two_x_position_bench(seed_portfolio):
    sp = seed_portfolio(
        starting_capital=50_000.0, watchlist=[],
        config_overrides={"max_positions": 5},
    )
    _write_thin_watchlist(sp, 11)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "status": "healthy", "degraded": False, "reasons": [],
    }))
    _age_watchlist(sp, DEGRADED_RESCAN_SECONDS + 60)

    assert watchlist_staleness_reason(sp.portfolio_id) is None


def test_pm_briefing_has_no_board_quality_caveats(seed_portfolio):
    """A thin board still forfeits freshness and triggers a rescan (above),
    but the PM is not told to treat its candidates as partial: it picks from
    the board it is given."""
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_thin_watchlist(sp, 13)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 38, "degraded": True, "reasons": ["universe 38 < 150"],
    }))
    ctx = build_freshness_context(sp.portfolio_id)
    assert ctx["watchlist_entries"] == 13
    assert ctx["warnings"] == []


def test_degraded_scan_is_never_in_the_pm_briefing(seed_portfolio):
    """The PM picks from the board it is given; scan health is for the
    operator (dashboard, `mcr`), not the prompt. 2026-10-23: asymmetric's
    real $900M cap lowered its scored ratio, the relative gate called every
    scan degraded, and the PM was told its candidate list 'does not
    represent the full universe' about a complete 150/150 board."""
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_healthy_watchlist(sp)
    scan_health_path(sp.portfolio_id).write_text(json.dumps({
        "universe": 2770, "degraded": True,
        "reasons": ["scored 27% far below this desk's median 88%"],
    }))
    ctx = build_freshness_context(sp.portfolio_id)
    assert ctx["warnings"] == []


def test_off_session_briefing_states_the_real_execution_policy(seed_portfolio, monkeypatch):
    """2026-10-24: the briefing said a closed market "requires a fresh
    extended-hours quote; a prior regular-session close is not a valid fill".
    Off-session commits fill at the latest actual one-minute print, so MAX's
    PM held cash on a false premise. The briefing now quotes the same policy
    execution enforces (data_freshness.execution_window)."""
    import data_freshness
    sp = seed_portfolio(starting_capital=50_000.0, watchlist=[])
    _write_healthy_watchlist(sp)
    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: "WEEKEND")
    warnings = " | ".join(build_freshness_context(sp.portfolio_id)["warnings"])
    assert "not a valid fill" not in warnings
    assert "requires a fresh extended-hours quote" not in warnings
    assert data_freshness.execution_window(status="WEEKEND")["message"] in warnings
