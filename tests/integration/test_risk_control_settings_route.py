"""Review phase 6: the Settings save path for the four risk-control switches.

The dashboard sends these through the ordinary PUT /config, so the server's
validator is the final word: the two limit switches take only "hard" or
"disabled", the protective-sell switches only true or false.
"""
import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def desk(seed_portfolio, monkeypatch):
    from api.main import app
    from api.routes import portfolios
    from portfolio_config import atomic_write_config
    sp = seed_portfolio(starting_capital=100_000.0)
    path = sp.portfolio_dir / "config.json"
    atomic_write_config(path, json.loads(path.read_text()), migrate=True)  # seed is pre-v5
    monkeypatch.setattr(portfolios, "DATA_DIR", sp.portfolio_dir.parent.parent)
    monkeypatch.setattr(portfolios, "_trigger_scan", lambda pid: None)
    return sp, TestClient(app)


def _config(sp):
    return json.loads((sp.portfolio_dir / "config.json").read_text())


def test_switching_all_four_on_saves_and_projects_the_limits(desk):
    sp, client = desk
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "constraint_enforcement": {"sector_limit_pct": "hard", "top3_limit_pct": "hard"},
        "enhanced_trading": {"layer3": {"sector_limit_pct": 30.0, "top3_limit_pct": 60.0}},
        "execution": {"protective_sells_on_crash_days": True,
                      "protective_sells_skip_drift_guard": True},
    }})
    assert r.status_code == 200, r.text
    cfg = _config(sp)
    from portfolio_config import constraint_policy_from_config
    policy = constraint_policy_from_config(cfg)
    assert (policy.max_sector_pct, policy.max_top3_pct) == (30.0, 60.0)
    assert cfg["execution"]["protective_sells_on_crash_days"] is True
    assert cfg["execution"]["protective_sells_skip_drift_guard"] is True


def test_market_regime_switch_saves_as_a_boolean(desk):
    sp, client = desk
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config",
                   json={"changes": {"regime": {"enabled": False}}})
    assert r.status_code == 200, r.text
    assert _config(sp)["regime"]["enabled"] is False


def test_regime_view_and_stop_switches_save_alongside_enabled(desk):
    # Turning both off (the classic view and the by-label stop) keeps the
    # sibling regime.enabled key: the save merges nested changes.
    sp, client = desk
    client.put(f"/api/portfolios/{sp.portfolio_id}/config",
               json={"changes": {"regime": {"enabled": True}}})
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "regime": {"pm_view": "classic", "stop_mode": "by_label"}}})
    assert r.status_code == 200, r.text
    assert _config(sp)["regime"] == {"enabled": True, "pm_view": "classic", "stop_mode": "by_label"}


@pytest.mark.parametrize("changes", [
    {"constraint_enforcement": {"sector_limit_pct": "advisory"}},
    {"constraint_enforcement": {"max_correlated_positions": "hard"}},
    {"execution": {"protective_sells_on_crash_days": "yes"}},
    {"regime": {"enabled": "no"}},
    {"regime": False},
    {"regime": {"pm_view": "trend"}},
    {"regime": {"stop_mode": "flat_7"}},
    {"enhanced_trading": {"layer3": {"top3_limit_pct": 0}}},
])
def test_invalid_values_are_refused_and_nothing_is_written(desk, changes):
    sp, client = desk
    before = (sp.portfolio_dir / "config.json").read_bytes()
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": changes})
    assert r.status_code == 400, r.text
    assert (sp.portfolio_dir / "config.json").read_bytes() == before
