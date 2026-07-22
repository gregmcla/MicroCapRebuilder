#!/usr/bin/env python3
"""The operative stop is persisted, and a failed compute doesn't null it.

Audit 0.7 follow-up: RiskLayer.recommended_stop (the stop that actually fires)
was computed every run and dropped. It must be persisted to positions.csv so
the API and dashboard can show the stop that fires, not the looser fixed stop.
"""

import sys
import types
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import update_positions as up  # noqa: E402
from schema import POSITION_COLUMNS  # noqa: E402


class _FakeState:
    def __init__(self, rows):
        self.positions = pd.DataFrame(rows)
        self.num_positions = len(self.positions)
        self.config = {}


def _stub_stops(mapping):
    """mapping: ticker -> (recommended_stop, stop_type) or None."""
    def _calc(self, state):
        out = {}
        for tk, v in mapping.items():
            if v is None:
                continue
            rec, typ = v
            out[tk] = types.SimpleNamespace(recommended_stop=rec, stop_type=typ)
        return out
    return _calc


def test_schema_has_operative_stop_columns():
    assert "effective_stop" in POSITION_COLUMNS
    assert "effective_stop_type" in POSITION_COLUMNS


def test_persist_writes_operative_stop(monkeypatch):
    from risk_layer import RiskLayer
    monkeypatch.setattr(RiskLayer, "calculate_dynamic_stops",
                        _stub_stops({"AAA": (64.54, "regime"), "BBB": (80.34, "regime")}))
    state = _FakeState([
        {"ticker": "AAA", "stop_loss": 62.41, "current_price": 65.0},
        {"ticker": "BBB", "stop_loss": 77.72, "current_price": 82.0},
    ])
    n = up.persist_operative_stops(state)
    assert n == 2
    assert state.positions.loc[0, "effective_stop"] == 64.54
    assert state.positions.loc[0, "effective_stop_type"] == "regime"
    assert state.positions.loc[1, "effective_stop"] == 80.34


def test_failed_compute_does_not_null_prior_value(monkeypatch):
    """Write-guard: a ticker RiskLayer can't evaluate keeps its old value."""
    from risk_layer import RiskLayer
    # BBB returns nothing this cycle.
    monkeypatch.setattr(RiskLayer, "calculate_dynamic_stops",
                        _stub_stops({"AAA": (64.54, "regime"), "BBB": None}))
    state = _FakeState([
        {"ticker": "AAA", "stop_loss": 62.41, "current_price": 65.0,
         "effective_stop": 63.0, "effective_stop_type": "regime"},
        {"ticker": "BBB", "stop_loss": 77.72, "current_price": 82.0,
         "effective_stop": 79.0, "effective_stop_type": "trailing"},
    ])
    n = up.persist_operative_stops(state)
    assert n == 1  # only AAA updated
    assert state.positions.loc[0, "effective_stop"] == 64.54  # AAA updated
    assert state.positions.loc[1, "effective_stop"] == 79.0   # BBB PRESERVED, not nulled
    assert state.positions.loc[1, "effective_stop_type"] == "trailing"


def test_zero_or_negative_recommended_is_skipped(monkeypatch):
    from risk_layer import RiskLayer
    monkeypatch.setattr(RiskLayer, "calculate_dynamic_stops",
                        _stub_stops({"AAA": (0.0, "regime")}))
    state = _FakeState([
        {"ticker": "AAA", "stop_loss": 62.41, "current_price": 65.0,
         "effective_stop": 63.0, "effective_stop_type": "regime"},
    ])
    n = up.persist_operative_stops(state)
    assert n == 0
    assert state.positions.loc[0, "effective_stop"] == 63.0  # untouched
