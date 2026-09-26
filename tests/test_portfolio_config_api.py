"""Config API validates the complete merge before its atomic replacement."""

import json
import sys
from pathlib import Path

import pytest
from fastapi import BackgroundTasks, HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.routes import portfolios as routes  # noqa: E402
from portfolio_config import migrate_config_document  # noqa: E402


def _config():
    return migrate_config_document({
        "starting_capital": 100_000.0,
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "max_positions": 10,
        "enforce_max_positions": True,
    })


def test_settings_universe_bounds_reach_discovery_and_screener(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    config = _config()
    config["discovery"] = {"filters": {"min_price": 2, "strict_min_avg_volume": True}}
    config["universe"] = {"sources": {"screener": {"enabled": True, "market_cap_min": 50e6}}}
    path.write_text(json.dumps(config))
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    bounds = {"min_market_cap_m": 5, "max_market_cap_m": 9999999999,
              "min_price": .5, "max_price": 50000, "min_avg_volume": 1000}
    routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"universe": {"filters": bounds}}),
                                   BackgroundTasks(), portfolio_id="desk")
    saved = json.loads(path.read_text())
    assert saved["universe"]["filters"] == bounds
    assert saved["discovery"]["filters"] == {**bounds, "strict_min_avg_volume": True}
    assert saved["universe"]["sources"]["screener"]["market_cap_min"] == 5e6
    assert saved["universe"]["sources"]["screener"]["market_cap_max"] == 9999999999e6


def test_conflicting_filter_edits_leave_config_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()
    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={
            "universe": {"filters": {"min_price": .5}},
            "discovery": {"filters": {"min_price": 2}},
        }), tasks, portfolio_id="desk")
    assert exc.value.status_code == 400
    assert path.read_bytes() == before
    assert not tasks.tasks


def test_conflicting_screener_bound_is_not_silently_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"universe": {
            "filters": {"min_market_cap_m": 5},
            "sources": {"screener": {"enabled": True, "market_cap_min": 50e6}},
        }}), BackgroundTasks(), portfolio_id="desk")
    assert exc.value.status_code == 400
    assert path.read_bytes() == before


def test_invalid_update_does_not_touch_existing_file(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()

    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(
            routes.UpdateConfigRequest(changes={"max_position_pct": 101.0}),
            tasks, portfolio_id="desk",
        )
    assert exc.value.status_code == 400
    assert path.read_bytes() == before
    assert tasks.tasks == []


def test_valid_update_is_persisted_as_valid_v3(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()

    result = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={"max_position_pct": 12.0}),
        tasks, portfolio_id="desk",
    )
    assert result["success"] is True
    assert json.loads(path.read_text())["max_position_pct"] == 12.0
    assert len(tasks.tasks) == 1


def test_position_limit_can_be_disabled(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)

    result = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={
            "max_position_pct": None,
            "constraint_enforcement": {"max_position_pct": "disabled"},
        }),
        BackgroundTasks(), portfolio_id="desk",
    )

    saved = json.loads(path.read_text())
    assert result["success"] is True
    assert saved["max_position_pct"] is None
    assert saved["constraint_enforcement"]["max_position_pct"] == "disabled"


def test_api_recomputes_a_derived_loss_limit_when_its_input_changes(
    tmp_path, monkeypatch,
):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)

    routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={"default_stop_loss_pct": 6.0}),
        BackgroundTasks(), portfolio_id="desk",
    )
    saved = json.loads(path.read_text())
    assert saved["max_loss_at_stop_pct"] == 0.6
    assert saved["max_loss_at_stop_source"] == "derived_legacy_allocation_x_stop"
