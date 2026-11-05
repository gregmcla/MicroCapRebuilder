#!/usr/bin/env python3
"""The session figures on the overview and state routes."""

import sys
import types
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import data_freshness
from api.routes import portfolios as portfolios_route
from api.routes import state as state_route
from api.routes.state import _serialize_state
from session_figures import last_session_date


def _state(reg, ext, equity=10000.0, dates=("2026-11-03", "2026-11-04")):
    state = types.SimpleNamespace()
    state.cash = 1000.0
    state.positions = pd.DataFrame({
        "ticker": [f"T{i}" for i in range(len(reg))],
        "shares": [10] * len(reg),
        "avg_cost_basis": [10.0] * len(reg),
        "current_price": [10.0] * len(reg),
        "market_value": [100.0] * len(reg),
        "unrealized_pnl": [0.0] * len(reg),
        "unrealized_pnl_pct": [0.0] * len(reg),
        "day_change": [0.0] * len(reg),
        "day_change_pct": [0.0] * len(reg),
        "regular_session_change": reg,
        "extended_hours_change": ext,
    })
    state.transactions = pd.DataFrame()
    state.snapshots = pd.DataFrame({
        "date": list(dates),
        "total_equity": [equity] * len(dates),
        "day_pnl": [1.0] * len(dates),
        "day_pnl_pct": [0.01] * len(dates),
    })
    state.regime = None
    state.regime_analysis = {}
    state.positions_value = 100.0 * len(reg)
    state.total_equity = equity
    state.num_positions = len(reg)
    state.config = {"starting_capital": 5000.0}
    state.stale_alerts = []
    state.price_failures = []
    state.timestamp = None
    return state


def _desk(pid, counts=True):
    return types.SimpleNamespace(id=pid, name=pid.upper(), universe="all", status="active",
                                 exclude_from_aggregates=not counts, counts_toward_aggregates=counts)


@pytest.fixture
def overview(monkeypatch):
    def run(states, status, counts=None):
        counts = counts or {}
        monkeypatch.setattr(data_freshness, "market_status", lambda *_a, **_k: status)
        monkeypatch.setattr(portfolios_route, "list_portfolios",
                            lambda active_only=True: [_desk(k, counts.get(k, True)) for k in states])
        calls = []

        def load(fetch_prices=False, portfolio_id=None):
            calls.append(fetch_prices)
            return states[portfolio_id]

        monkeypatch.setattr(portfolios_route, "load_portfolio_state", load)
        return portfolios_route.get_overview(), calls
    return run


def test_overview_adds_session_and_keeps_day_pnl(overview):
    data, _ = overview({"a": _state([60, 40], [0, 0])}, "OPEN")
    assert data["total_day_pnl"] == 100.0
    assert data["portfolios"][0]["day_pnl"] == 100.0
    assert data["portfolios"][0]["session"]["regular_pnl"] == 100.0
    assert data["session"]["regular_pnl"] == 100.0 and data["session"]["extended_kind"] is None


def test_overnight_overview_keeps_after_hours(overview):
    data, calls = overview({"a": _state([60], [25])}, "CLOSED")
    assert calls == [False]                                    # no live fetch
    assert data["total_extended_hours_pnl"] == 0.0             # the old field is unchanged
    assert data["session"]["extended_pnl"] == 25.0             # the on-disk move still stands
    assert data["session"]["extended_kind"] == "after_hours"


def test_excluded_desk_not_in_fleet_session(overview):
    data, _ = overview({"a": _state([60], [0]), "b": _state([900], [0])}, "OPEN", counts={"b": False})
    assert data["session"]["regular_pnl"] == 60.0
    assert next(p for p in data["portfolios"] if p["id"] == "b")["session"]["regular_pnl"] == 900.0


def test_state_session_survives_a_broken_market_clock(monkeypatch):
    monkeypatch.setattr(state_route, "_compute_benchmark_comparison", lambda *_a, **_k: {})

    def broken():
        raise RuntimeError("clock down")

    monkeypatch.setattr(state_route, "now_status", broken)
    assert _serialize_state(_state([60], [0]))["session"]["regular_pnl"] == 60.0


def test_state_adds_session_and_keeps_day_pnl(monkeypatch):
    monkeypatch.setattr(state_route, "_compute_benchmark_comparison", lambda *_a, **_k: {})
    result = _serialize_state(_state([60, 40], [5, 5]))
    assert result["session"]["regular_pnl"] == 100.0
    assert set(result["session"]) == {"session_date", "is_today", "regular_pnl", "regular_pct",
                                      "extended_pnl", "extended_pct", "extended_kind"}
    assert "day_pnl" in result and "session_status" in result


def test_last_session_date_is_the_newest_weekday():
    assert last_session_date(pd.DataFrame({"date": ["2026-11-06", "2026-11-07"]})) == "2026-11-06"
    assert last_session_date(pd.DataFrame({"date": ["2026-11-05 16:00:00"]})) == "2026-11-05"
    assert last_session_date(pd.DataFrame()) is None
