#!/usr/bin/env python3
"""Capital preservation must judge each desk on ITS OWN book.

The bug (2026-07-22): `CapitalPreservationManager` took no portfolio_id and
called `get_risk_scoreboard()` with no argument, so `load_portfolio_state`
fell through to the DEFAULT portfolio (max). Every desk in the fleet was
handed max's verdict. With max 11.6% off its peak, a brand-new desk at 0.0%
drawdown was halted from buying — and because remediation task 4.1 had just
made the halt actually enforce, that meant NO desk could open a position.

The config was portfolio-blind too: `load_config()` read the global
data/config.json while every desk carries its own
`risk_management.capital_preservation` block that was never read.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import capital_preservation as cp


class _Component:
    def __init__(self, name, value):
        self.name = name
        self.value = value


class _Board:
    def __init__(self, drawdown, score=70.0):
        self.components = [_Component("Drawdown", drawdown)]
        self.overall_score = score


# The live numbers from the incident.
_DRAWDOWN = {"max": 11.6, "consensus-lag": 0.0, "maxfork": 0.0, "max2": 9.1}


def _patch_scoreboard(monkeypatch, seen=None):
    def fake(portfolio_id=None):
        if seen is not None:
            seen.append(portfolio_id)
        # None == "whatever the default portfolio is" == max. That fallthrough
        # IS the bug, so the fake reproduces it faithfully.
        return _Board(_DRAWDOWN.get(portfolio_id, _DRAWDOWN["max"]))
    monkeypatch.setattr(cp, "get_risk_scoreboard", fake)


@pytest.fixture
def armed_fleet(monkeypatch, tmp_path):
    """A vendored fleet with the rule ARMED on every desk.

    These tests verify the portfolio_id PLUMBING, which must stay correct
    whether or not the rule is switched on. Reading the live
    data/portfolios/*/config.json made them fail the moment Greg disabled
    preservation fleet-wide — a fixture coupled to live data, which is a
    known bug class in this repo. Vendor the configs instead.
    """
    import json
    data = tmp_path / "data"
    (data / "portfolios").mkdir(parents=True)
    (data / "config.json").write_text(json.dumps({"risk_management": {}}))
    for desk in _DRAWDOWN:
        d = data / "portfolios" / desk
        d.mkdir()
        (d / "config.json").write_text(json.dumps({
            "risk_management": {"capital_preservation": {
                "enabled": True,
                "triggers": {"drawdown_threshold_pct": 10.0,
                             "risk_score_threshold": 40},
                "actions": {"halt_new_buys": True,
                            "tighten_stops_pct": 5.0,
                            "reduce_position_size_multiplier": 0.5},
            }}
        }))
    monkeypatch.setattr(cp, "DATA_DIR", data)
    monkeypatch.setattr(cp, "CONFIG_PATH", data / "config.json")
    return data


def test_fresh_desk_is_not_halted_by_another_desks_drawdown(monkeypatch, armed_fleet):
    """The regression: maxfork at 0.0% must not inherit max's 11.6% halt."""
    _patch_scoreboard(monkeypatch)
    status = cp.get_preservation_status("maxfork")
    assert status.active is False, (
        f"fresh desk halted by another desk's drawdown: {status.trigger_reasons}"
    )
    assert status.halt_new_buys is False


def test_desk_over_threshold_is_still_halted_on_its_own_book(monkeypatch, armed_fleet):
    """Fixing the blindness must not disarm the rule where it genuinely applies."""
    _patch_scoreboard(monkeypatch)
    status = cp.get_preservation_status("max")
    assert status.active is True
    assert status.halt_new_buys is True
    assert "11.6" in " ".join(status.trigger_reasons)


def test_portfolio_id_reaches_the_scoreboard(monkeypatch, armed_fleet):
    """Direct assertion on the seam that was dropping the id."""
    seen = []
    _patch_scoreboard(monkeypatch, seen)
    cp.get_preservation_status("consensus-lag")
    assert seen, "scoreboard was never consulted"
    assert set(seen) == {"consensus-lag"}, f"portfolio_id lost on the way down: {seen}"


def test_helpers_are_portfolio_scoped(monkeypatch, armed_fleet):
    """should_halt_buys / size multiplier must be per-desk too."""
    _patch_scoreboard(monkeypatch)
    assert cp.should_halt_buys("max") is True
    assert cp.should_halt_buys("maxfork") is False
    assert cp.get_position_size_multiplier("max") == 0.5
    assert cp.get_position_size_multiplier("maxfork") == 1.0


def test_desk_config_overrides_global(monkeypatch, tmp_path):
    """Each desk's own risk_management.capital_preservation must be honored.

    max2 sits at 9.1% — under the global 10% threshold but over an 8% one.
    A desk that tightens its own threshold should halt; the global config
    must not silently win.
    """
    data = tmp_path / "data"
    (data / "portfolios" / "max2").mkdir(parents=True)
    (data / "config.json").write_text(json.dumps({
        "risk_management": {"capital_preservation": {
            "enabled": True,
            "triggers": {"drawdown_threshold_pct": 10.0},
            "actions": {"halt_new_buys": True},
        }}
    }))
    (data / "portfolios" / "max2" / "config.json").write_text(json.dumps({
        "risk_management": {"capital_preservation": {
            "enabled": True,
            "triggers": {"drawdown_threshold_pct": 8.0},
            "actions": {"halt_new_buys": True},
        }}
    }))
    monkeypatch.setattr(cp, "DATA_DIR", data)
    monkeypatch.setattr(cp, "CONFIG_PATH", data / "config.json")
    _patch_scoreboard(monkeypatch)

    status = cp.get_preservation_status("max2")
    assert status.active is True, "desk-level 8% threshold ignored in favor of global 10%"


def test_disabled_desk_never_activates(monkeypatch, tmp_path):
    """`enabled: false` is the off-switch — Greg disabled this fleet-wide
    2026-07-22 ("remove that rule bc it's stupid").

    A drawdown-triggered halt/downsize/stop-tighten fights a trend-following
    desk exactly when its edge requires trading through the drawdown. Stops and
    the PM's own judgment do the risk work now. This guards the off-switch: no
    drawdown, however large, may revive the rule while enabled is false.
    """
    data = tmp_path / "data"
    (data / "portfolios" / "max").mkdir(parents=True)
    (data / "config.json").write_text(json.dumps({"risk_management": {}}))
    (data / "portfolios" / "max" / "config.json").write_text(json.dumps({
        "risk_management": {"capital_preservation": {
            "enabled": False,
            "triggers": {"drawdown_threshold_pct": 10.0},
            "actions": {"halt_new_buys": True,
                        "reduce_position_size_multiplier": 0.5},
        }}
    }))
    monkeypatch.setattr(cp, "DATA_DIR", data)
    monkeypatch.setattr(cp, "CONFIG_PATH", data / "config.json")
    monkeypatch.setattr(cp, "get_risk_scoreboard",
                        lambda portfolio_id=None: _Board(50.0, score=5.0))

    status = cp.get_preservation_status("max")
    assert status.active is False
    assert status.halt_new_buys is False
    assert status.position_size_multiplier == 1.0
    assert cp.should_halt_buys("max") is False
    assert cp.get_position_size_multiplier("max") == 1.0
