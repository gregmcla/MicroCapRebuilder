"""/state precomputes stop_distance_pct for the phone: one definition with the
Book (derive.ts stopDistance) and the risk scoreboard, as a percent of the
current price, to the operative stop (effective_stop, else stop_loss)."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import pandas as pd
import pytest

from api.routes.state import _serialize_state


def _state(positions: list[dict]):
    state = types.SimpleNamespace()
    state.cash = 1000.0
    state.positions = pd.DataFrame(positions)
    state.transactions = pd.DataFrame()
    state.snapshots = pd.DataFrame()
    state.regime = "BULL"
    state.regime_analysis = {}
    state.positions_value = sum(p.get("market_value", 0) for p in positions)
    state.total_equity = 1000.0 + state.positions_value
    state.num_positions = len(positions)
    state.config = {"starting_capital": 1000.0}
    state.stale_alerts = []
    state.price_failures = []
    state.timestamp = None
    return state


def _by_ticker(result):
    return {p["ticker"]: p for p in result["positions"]}


def test_stop_distance_is_percent_of_price_not_of_stop():
    # price 110, operative stop 100: 10/110 = 9.09% (the old (price-stop)/stop gave 10.0).
    rows = _by_ticker(_serialize_state(_state([{
        "ticker": "ASML", "shares": 1, "avg_cost_basis": 100.0, "current_price": 110.0,
        "market_value": 110.0, "stop_loss": 90.0, "effective_stop": 100.0,
    }])))
    assert rows["ASML"]["stop_distance_pct"] == pytest.approx(9.09, abs=0.01)


def test_stop_distance_falls_back_to_fixed_stop_when_effective_is_blank():
    rows = _by_ticker(_serialize_state(_state([
        {"ticker": "AAA", "shares": 1, "avg_cost_basis": 100.0, "current_price": 100.0,
         "market_value": 100.0, "stop_loss": 90.0, "effective_stop": None},
        {"ticker": "BBB", "shares": 1, "avg_cost_basis": 100.0, "current_price": 100.0,
         "market_value": 100.0, "stop_loss": 92.0},
    ])))
    assert rows["AAA"]["stop_distance_pct"] == pytest.approx(10.0)
    assert rows["BBB"]["stop_distance_pct"] == pytest.approx(8.0)


def test_stop_distance_is_negative_through_the_stop_and_blank_without_one():
    rows = _by_ticker(_serialize_state(_state([
        {"ticker": "CCC", "shares": 1, "avg_cost_basis": 100.0, "current_price": 95.0,
         "market_value": 95.0, "stop_loss": 90.0, "effective_stop": 100.0},
        {"ticker": "DDD", "shares": 1, "avg_cost_basis": 100.0, "current_price": 95.0,
         "market_value": 95.0, "stop_loss": 0.0, "effective_stop": None},
    ])))
    assert rows["CCC"]["stop_distance_pct"] == pytest.approx(-5.26, abs=0.01)
    assert rows["DDD"]["stop_distance_pct"] is None
