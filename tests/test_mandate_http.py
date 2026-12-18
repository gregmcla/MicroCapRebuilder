"""The mandate routes over real HTTP (FastAPI TestClient): paths, bodies, status codes and
JSON shapes the dashboard relies on. Scratch data only; no model is called."""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "tests"))

import mandate_gate as mg  # noqa: E402
from api.deps import validate_portfolio_id  # noqa: E402
from api.main import app  # noqa: E402
from api.routes import mandate as routes  # noqa: E402
from mandate_fakes import mandate_config  # noqa: E402

PID = "aifrontier"
H = {"X-MCR-Operator-Request": "1"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    import data_files
    monkeypatch.setattr(data_files, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    (tmp_path / "portfolios" / PID).mkdir(parents=True)
    cfg = {"mode": "enforce"}
    monkeypatch.setattr(routes, "_config", lambda _pid: mandate_config(**({} if cfg["mode"] == "enforce" else {"mode": "off"})))
    monkeypatch.setattr(mg, "_held_tickers", lambda _pid: set())
    app.dependency_overrides[validate_portfolio_id] = lambda: PID
    try:
        yield TestClient(app), cfg
    finally:
        app.dependency_overrides.pop(validate_portfolio_id, None)


def test_get_mandate_has_the_shape_the_dashboard_reads(client):
    c, _ = client
    r = c.get(f"/api/portfolios/{PID}/mandate", headers=H)
    assert r.status_code == 200
    doc = r.json()
    assert set(doc) >= {"mode", "dna_hash", "dna_saved_at", "counts", "last_scan", "pass", "estimate", "rows"}
    assert doc["mode"] == "enforce" and doc["pass"] == {"status": "none"} and doc["rows"] == []
    assert set(doc["counts"]) == {"in", "borderline", "out", "waiting"}


def test_override_and_pin_round_trip_over_http(client):
    c, _ = client
    put = c.put(f"/api/portfolios/{PID}/mandate/overrides/ant", json={"action": "out", "note": "not AI"}, headers=H)
    assert put.status_code == 200 and put.json()["override"]["action"] == "out"
    clash = c.put(f"/api/portfolios/{PID}/core/ANT", json={}, headers=H)
    assert clash.status_code == 409 and "out override" in clash.json()["detail"]
    assert c.put(f"/api/portfolios/{PID}/mandate/overrides/ANT", json={"action": "clear"}, headers=H).json() == {
        "ticker": "ANT", "override": None}
    assert c.put(f"/api/portfolios/{PID}/core/ant", json={}, headers=H).json() == {"ticker": "ANT", "pinned": True}
    refused = c.put(f"/api/portfolios/{PID}/mandate/overrides/ANT", json={"action": "out"}, headers=H)
    assert refused.status_code == 409 and refused.json()["detail"].startswith("Remove the pin first")
    gone = c.delete(f"/api/portfolios/{PID}/core/ANT", headers=H)
    assert gone.json() == {"ticker": "ANT", "pinned": False, "still_core_via_watchlist": False}


def test_bad_bodies_and_tickers_are_refused(client):
    c, _ = client
    assert c.put(f"/api/portfolios/{PID}/mandate/overrides/ANT", json={"action": "maybe"}, headers=H).status_code == 422
    assert c.put(f"/api/portfolios/{PID}/mandate/overrides/ANT", json={"action": "in", "note": "x" * 201}, headers=H).status_code == 422
    assert c.put(f"/api/portfolios/{PID}/mandate/overrides/-bad", json={"action": "in"}, headers=H).status_code == 400
    assert c.put(f"/api/portfolios/{PID}/core/A%20B", json={}, headers=H).status_code == 400


def test_judge_one_without_a_key_is_a_503_in_words(client, monkeypatch):
    import mandate_model
    import metadata_cache as mc
    import time
    c, _ = client
    mc.save_info_cache({"ANT": ({"longName": "ANT", "longBusinessSummary": "AI"}, time.time())})
    monkeypatch.setattr(mandate_model, "get_client", lambda: None)
    r = c.post(f"/api/portfolios/{PID}/mandate/judge/ANT", json={}, headers=H)
    assert r.status_code == 503 and r.json()["detail"] == "No Anthropic key is set on this server."


def test_pass_is_refused_when_the_gate_is_off(client):
    c, cfg = client
    cfg["mode"] = "off"
    r = c.post(f"/api/portfolios/{PID}/mandate/pass", json={}, headers=H)
    assert r.status_code == 400 and r.json()["detail"] == "Turn the mandate gate on first."
    assert c.get(f"/api/portfolios/{PID}/mandate/pass", headers=H).json() == {"status": "none"}


def test_the_core_file_stays_json_lines(client, tmp_path):
    c, _ = client
    c.put(f"/api/portfolios/{PID}/core/AAA", json={}, headers=H)
    c.put(f"/api/portfolios/{PID}/core/BBB", json={}, headers=H)
    lines = (tmp_path / "portfolios" / PID / "core_watchlist.jsonl").read_text().splitlines()
    assert [json.loads(line)["ticker"] for line in lines] == ["AAA", "BBB"]
