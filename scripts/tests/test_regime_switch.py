#!/usr/bin/env python3
"""The per-desk market regime switch.

Off removes the regime stop and the PM's market regime block. A desk that never
set the switch behaves exactly as before.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import risk_layer  # noqa: E402
from market_regime import MarketRegime, regime_enabled  # noqa: E402
from portfolio_config import ConfigContractError, validate_config_document  # noqa: E402
from reflection import build_reflection_prompt, format_observations_block  # noqa: E402

OFF = {"regime": {"enabled": False}}


@pytest.mark.parametrize("config,expected", [
    (None, True), ({}, True), ({"regime": {}}, True), ({"regime": {"enabled": True}}, True), (OFF, False),
])
def test_regime_is_on_unless_explicitly_false(config, expected):
    assert regime_enabled(config) is expected


def _stops(monkeypatch, config, *, stop_loss, regime=MarketRegime.SIDEWAYS, atr=3.0):
    monkeypatch.setattr(risk_layer, "get_preservation_status", lambda pid: None)
    monkeypatch.setattr(
        risk_layer, "StockScorer",
        lambda **kw: SimpleNamespace(
            score_watchlist=lambda tickers: [SimpleNamespace(ticker=t, atr_pct=atr) for t in tickers]),
    )
    positions = pd.DataFrame([{
        "ticker": "AAA", "current_price": 100.0, "avg_cost_basis": 100.0,
        "stop_loss": stop_loss, "price_high": 100.0,
    }])
    state = SimpleNamespace(positions=positions, regime=regime, price_cache={}, portfolio_id="t")
    return risk_layer.RiskLayer(config).calculate_dynamic_stops(state)["AAA"]


def test_regime_stop_governs_when_on(monkeypatch):
    stop = _stops(monkeypatch, {"enhanced_trading": {}}, stop_loss=88.0)
    assert stop.regime_adjusted_stop == pytest.approx(93.0)
    assert stop.recommended_stop == pytest.approx(93.0)
    assert stop.stop_type == "regime"


def test_off_falls_back_to_the_volatility_stop_not_the_pms(monkeypatch):
    """Normal volatility is entry -8%, which still beats a wider PM stop."""
    stop = _stops(monkeypatch, {"enhanced_trading": {}, **OFF}, stop_loss=88.0)
    assert stop.regime_adjusted_stop is None
    assert stop.recommended_stop == pytest.approx(92.0)
    assert stop.stop_type == "volatility"


def test_off_keeps_a_tighter_pm_stop(monkeypatch):
    stop = _stops(monkeypatch, {"enhanced_trading": {}, **OFF}, stop_loss=95.0)
    assert stop.recommended_stop == pytest.approx(95.0)
    assert stop.stop_type == "fixed"


def test_off_ignores_a_tight_regime_stop_setting(monkeypatch):
    """MAX2 sets 5/5/5 through this key, so off removes that 5% stop too."""
    layer1 = {"regime_stops": {"BULL": 5.0, "SIDEWAYS": 5.0, "BEAR": 5.0}}
    on = _stops(monkeypatch, {"enhanced_trading": {"layer1": layer1}}, stop_loss=88.0)
    off = _stops(monkeypatch, {"enhanced_trading": {"layer1": layer1}, **OFF}, stop_loss=88.0)
    assert on.recommended_stop == pytest.approx(95.0)
    assert off.recommended_stop == pytest.approx(92.0)


def test_observations_are_not_gated_or_labelled_when_off(monkeypatch):
    import reflection
    monkeypatch.setattr(reflection, "observation_is_live", lambda o, **kw: True)
    bull = {"id": "o1", "regime": "BULL", "sample_size": 5, "win_rate": .5, "claim": "a bull lesson"}
    assert "o1" not in format_observations_block([bull], regime="SIDEWAYS")
    block = format_observations_block([bull], regime=None)
    assert "o1" in block
    assert "regime" not in block.lower() and "from BULL" not in block


def test_reflection_prompt_wording():
    on = build_reflection_prompt("t", "BULL", [], [], "", "")
    off = build_reflection_prompt("t", "ALL", [], [], "", "")
    assert "Current market regime: BULL" in on
    assert "Current market regime" not in off and "does not use a market regime" in off


@pytest.mark.parametrize("bad", [{"regime": False}, {"regime": {"enabled": "no"}}])
def test_validator_refuses_a_non_boolean_switch(bad):
    doc = {"schema_version": 5, "starting_capital": 1000.0, **bad}
    with pytest.raises(ConfigContractError) as exc:
        validate_config_document(doc)
    assert "regime" in str(exc.value)
