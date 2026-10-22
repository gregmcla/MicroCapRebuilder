"""DNA edit routes: proposal, alignment, and the strategy-change stamp."""
import json

import pytest
from fastapi.testclient import TestClient

INTERVIEW = {
    "refined_dna": "Sub-$300M names after an inflection.",
    "screener": {"market_cap_min": 50_000_000, "market_cap_max": 300_000_000, "why": "under $300M"},
    "params": {"max_positions": {"value": 6, "why": "4-6 positions"}},
}


@pytest.fixture
def desk(seed_portfolio, monkeypatch):
    from api.main import app
    from api.routes import portfolios
    import portfolio_factory
    from portfolio_config import atomic_write_config
    sp = seed_portfolio(starting_capital=100_000.0)
    path = sp.portfolio_dir / "config.json"
    atomic_write_config(path, json.loads(path.read_text()), migrate=True)  # seed is pre-v5
    monkeypatch.setattr(portfolios, "DATA_DIR", sp.portfolio_dir.parent.parent)
    monkeypatch.setattr(portfolios, "_trigger_scan", lambda pid: None)
    calls = []
    monkeypatch.setattr(portfolio_factory, "interview_mandate",
                        lambda dna, capital: calls.append((dna, capital)) or INTERVIEW)
    return sp, TestClient(app), calls


def _config(sp):
    return json.loads((sp.portfolio_dir / "config.json").read_text())


def test_proposal_runs_one_interview_and_writes_nothing(desk):
    sp, client, calls = desk
    before = (sp.portfolio_dir / "config.json").read_bytes()
    r = client.post(f"/api/portfolios/{sp.portfolio_id}/dna/proposal",
                    json={"strategy_dna": "Sub-$300M inflections"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert calls == [("Sub-$300M inflections", 100_000.0)]
    paths = {c["path"]: c for c in body["changes"]}
    assert paths["universe.filters.max_market_cap_m"]["after"] == 300.0
    assert body["derivation"]["dna_sha256"] == body["dna_sha256"]
    assert (sp.portfolio_dir / "config.json").read_bytes() == before


def test_dna_edit_stamps_strategy_change_and_keeps_derivation(desk):
    sp, client, _ = desk
    derivation = {"dna_sha256": "a" * 64, "values": {"universe.filters.max_market_cap_m": 300.0}}
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "strategy_dna": "Sub-$300M inflections", "dna_derivation": derivation}})
    assert r.status_code == 200, r.text
    cfg = _config(sp)
    assert cfg["strategy_dna_changed_at"]
    assert cfg["dna_derivation"] == derivation


def test_unchanged_dna_does_not_restamp(desk):
    sp, client, _ = desk
    dna = _config(sp).get("strategy_dna") or ""
    r = client.put(f"/api/portfolios/{sp.portfolio_id}/config",
                   json={"changes": {"strategy_dna": dna, "max_position_pct": 19.0}})
    assert r.status_code == 200, r.text
    assert "strategy_dna_changed_at" not in _config(sp)


def test_alignment_reports_watchlist_outside_derived_range(desk):
    import dna_change
    sp, client, _ = desk
    dna = "Sub-$300M inflections"
    client.put(f"/api/portfolios/{sp.portfolio_id}/config", json={"changes": {
        "strategy_dna": dna, "dna_derivation": {"dna_sha256": dna_change.dna_sha(dna),
                                                "values": {"universe.filters.max_market_cap_m": 300.0}}}})
    (sp.portfolio_dir / "watchlist.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"ticker": "SMOL", "market_cap_m": 120.0, "status": "ACTIVE"},
        {"ticker": "BIGG", "market_cap_m": 9000.0, "status": "ACTIVE"},
        {"ticker": "GONE", "market_cap_m": 9000.0, "status": "REMOVED"}]) + "\n")
    r = client.get(f"/api/portfolios/{sp.portfolio_id}/dna/alignment")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["eligible_by_size"] == 1
    assert [w["code"] for w in body["warnings"]] == ["WATCHLIST_OUTSIDE_DNA_SIZE"]
