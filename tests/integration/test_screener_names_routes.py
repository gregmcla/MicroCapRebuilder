"""Screener search names on the API: the settings save and the scan status.

A name Yahoo does not know matches nothing and used to fail silently. A save
now says how each name reads on Yahoo, and the scan status carries the last
screen's translations and misses for the Watchlist line in both views.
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


def test_a_settings_save_reports_how_screener_names_read(desk):
    sp, client = desk
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "universe": {"sources": {"screener": {
            "enabled": True, "sectors": ["Financials"],
            "industries": ["Insurance Brokers", "Payroll & HR Services"]}}}}})
    assert r.status_code == 200, r.text
    assert r.json()["screener_names"] == {
        "translated": [{"kind": "sector", "given": "Financials", "yahoo": ["Financial Services"]}],
        "unmatched": [{"kind": "industry", "given": "Payroll & HR Services"}],
        "sector_added": [],
    }
    # The config is saved as written; the scan translates the same way.
    saved = json.loads((sp.portfolio_dir / "config.json").read_text())
    assert saved["universe"]["sources"]["screener"]["sectors"] == ["Financials"]


def test_a_save_on_a_desk_without_a_screener_reports_nothing(desk):
    sp, client = desk
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config",
                   json={"changes": {"regime": {"enabled": False}}})
    assert r.status_code == 200, r.text
    config = json.loads((sp.portfolio_dir / "config.json").read_text())
    if not ((config.get("universe") or {}).get("sources") or {}).get("screener"):
        assert r.json()["screener_names"] is None


def test_scan_status_carries_the_last_screens_names(desk):
    import scan_health
    sp, client = desk
    names = {"translated": [], "unmatched": [{"kind": "industry", "given": "Power Infrastructure"}],
             "sector_added": []}
    scan_health.begin(sp.portfolio_id, universe_intended=10, board_before=0)
    scan_health.record_screener_names(sp.portfolio_id, names)
    scan_health.finish(sp.portfolio_id, board_after=0, bars_covered=10, scored=10)

    r = client.get(f"/api/{sp.portfolio_id}/scan/status")
    assert r.status_code == 200, r.text
    assert r.json()["screener_names"] == names


def test_scan_status_without_a_record_has_no_names(desk):
    sp, client = desk
    r = client.get(f"/api/{sp.portfolio_id}/scan/status")
    assert r.status_code == 200, r.text
    assert r.json().get("screener_names") is None


def test_a_settings_save_reports_an_industry_outside_the_listed_sectors(desk):
    sp, client = desk
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "universe": {"sources": {"screener": {
            "enabled": True, "sectors": ["Industrials"], "industries": ["Insurance Brokers", "Software"]}}}}})
    assert r.status_code == 200, r.text
    names = r.json()["screener_names"]
    assert names["translated"] == [{"kind": "industry", "given": "Software",
                                    "yahoo": ["Software - Application", "Software - Infrastructure"]}]
    assert {item["sector"] for item in names["sector_added"]} == {"Financial Services", "Technology"}
