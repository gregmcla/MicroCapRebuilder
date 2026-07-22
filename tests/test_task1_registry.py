import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from portfolio_registry import UNIVERSE_PRESETS


def test_total_watchlist_slots_in_presets():
    assert UNIVERSE_PRESETS["smallcap"]["total_watchlist_slots"] == 300
    assert UNIVERSE_PRESETS["midcap"]["total_watchlist_slots"] == 300
    assert UNIVERSE_PRESETS["largecap"]["total_watchlist_slots"] == 300
    assert UNIVERSE_PRESETS["allcap"]["total_watchlist_slots"] == 300
    # microcap stays flat — no bucketing, no slot count needed
    assert "total_watchlist_slots" not in UNIVERSE_PRESETS["microcap"]


def test_create_portfolio_accepts_sector_weights():
    """create_portfolio() signature must accept sector_weights param."""
    import inspect
    from portfolio_registry import create_portfolio
    sig = inspect.signature(create_portfolio)
    assert "sector_weights" in sig.parameters


# ── aggregates: only a status:active desk counts ──────────────────────────────

_FLEET = {
    "portfolios": {
        # Live desk, modern status key.
        "live": {"name": "Live", "active": True, "status": "active"},
        # Legacy desk: no status key at all, just the old bool. Must still count.
        "legacy": {"name": "Legacy", "active": True},
        # Shadow money — already excluded via the stored flag.
        "incubating": {"name": "Inc", "active": True, "status": "incubating",
                       "exclude_from_aggregates": True},
        # Paused/retired carried a stale exclude=False and leaked into totals.
        "paused": {"name": "Paused", "active": False, "status": "paused"},
        "retired": {"name": "Retired", "active": False, "status": "retired",
                    "exclude_from_aggregates": False},
        # Legacy out-of-rotation: active:false, no status → reads as paused.
        "legacy_off": {"name": "LegacyOff", "active": False},
        # Explicit opt-out on a live desk must still be honored.
        "live_optout": {"name": "OptOut", "active": True, "status": "active",
                        "exclude_from_aggregates": True},
    }
}


def _fleet(monkeypatch):
    import portfolio_registry as pr
    monkeypatch.setattr(pr, "load_registry", lambda: _FLEET)
    return {p.id: p for p in pr.list_portfolios(active_only=False)}


def test_only_status_active_counts_toward_aggregates(monkeypatch):
    by_id = _fleet(monkeypatch)
    aggregated = {pid for pid, p in by_id.items() if not p.exclude_from_aggregates}
    # A legacy desk with no status key but active:true is a live desk.
    assert aggregated == {"live", "legacy"}


def test_paused_and_retired_are_excluded_from_aggregates(monkeypatch):
    by_id = _fleet(monkeypatch)
    # The regression: set_status never wrote the flag on pause/retire, so these
    # contributed their equity/P&L to fleet totals on any all=true surface.
    for pid in ("paused", "retired", "legacy_off"):
        assert by_id[pid].exclude_from_aggregates is True, pid


def test_explicit_optout_survives_on_a_live_desk(monkeypatch):
    by_id = _fleet(monkeypatch)
    # Derivation is an OR, not a replacement — a live desk can still opt out.
    assert by_id["live_optout"].status == "active"
    assert by_id["live_optout"].exclude_from_aggregates is True


def test_exclusion_does_not_change_rotation_membership(monkeypatch):
    import portfolio_registry as pr
    monkeypatch.setattr(pr, "load_registry", lambda: _FLEET)
    rotation = {p.id for p in pr.list_portfolios(active_only=True)}
    # active_only filters on the `active` bool (rotation), which is a separate
    # question from aggregation — incubating desks still scan and analyze.
    assert rotation == {"live", "legacy", "incubating", "live_optout"}
