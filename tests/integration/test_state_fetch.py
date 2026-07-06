"""
POST /state/fetch — the dashboard UPDATE button's guarded writer.

Law under test: the explicit POST persists books (positions + today's daily
snapshot) through the same locked pipeline as mcr fetch, while the display
GET /state/refresh stays read-only (2026-07-05 incident: a GET that persisted
prices wrote stale weekend quotes into 27 positions).
"""
import pandas as pd

from fastapi.testclient import TestClient


def _client(app_deps):
    from api.main import app
    from api import deps as api_deps

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    return app, api_deps, TestClient(app)


def test_post_state_fetch_persists_snapshot(
    seed_portfolio, mock_yfinance, mock_public_com, isolate_backups,
):
    from api import deps as api_deps
    from api.main import app

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = seed_portfolio(starting_capital=50_000.0)
    app_, deps_, client = _client(None)
    try:
        snap = sp.portfolio_dir / "daily_snapshots.csv"
        before = len(pd.read_csv(snap)) if snap.exists() else 0

        r = client.post(f"/api/{sp.portfolio_id}/state/fetch")
        assert r.status_code == 200
        body = r.json()
        assert "num_positions" in body  # same contract as GET /state

        assert snap.exists(), "POST fetch must record the daily snapshot"
        rows = pd.read_csv(snap)
        assert len(rows) >= max(before, 1)
        from datetime import date
        assert str(rows.iloc[-1]["date"])[:10] == date.today().isoformat()
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def test_get_state_refresh_stays_readonly(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """The display refresh must never write — the incident guard."""
    from api import deps as api_deps
    from api.main import app

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = seed_portfolio(starting_capital=50_000.0)
    app_, deps_, client = _client(None)
    try:
        pos = sp.portfolio_dir / "positions.csv"
        before = pos.read_bytes()
        snap = sp.portfolio_dir / "daily_snapshots.csv"
        snap_before = snap.read_bytes() if snap.exists() else None

        r = client.get(f"/api/{sp.portfolio_id}/state/refresh")
        assert r.status_code == 200

        assert pos.read_bytes() == before, "GET refresh wrote positions.csv"
        snap_after = snap.read_bytes() if snap.exists() else None
        assert snap_after == snap_before, "GET refresh wrote a snapshot"
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)
