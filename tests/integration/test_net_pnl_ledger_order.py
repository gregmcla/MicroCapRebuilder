"""
Net P&L equals equity minus contributed capital, on the desk page, Home and the digest.

2026-11-09 audit: MAX's Net P&L read $73.86 above equity minus starting capital. Close
Every Position had written date-only rows ("2026-11-06") after that day's timestamped
buys; each route sorted the ledger by date before replaying it, so those sells met no
holding and their P&L was dropped. The ledger's own order is the order things happened.
"""
import pytest
from fastapi.testclient import TestClient

STARTING = 50_000.0
LEDGER = [
    {"transaction_id": "b1", "date": "2026-11-06T13:22:39", "ticker": "TTC", "action": "BUY",
     "shares": 10, "price": 100.0, "total_value": 1000.0, "reason": "SIGNAL"},
    {"transaction_id": "s1", "date": "2026-11-06", "ticker": "TTC", "action": "SELL",
     "shares": 10, "price": 105.0, "total_value": 1050.0, "reason": "EMERGENCY_CLOSE"},
    {"transaction_id": "b2", "date": "2026-11-07T00:02:17", "ticker": "ADP", "action": "BUY",
     "shares": 5, "price": 50.0, "total_value": 250.0, "reason": "SIGNAL"},
]
HOLDING = [{"ticker": "ADP", "shares": 5, "avg_cost_basis": 50.0, "current_price": 52.0,
            "market_value": 260.0, "unrealized_pnl": 10.0, "unrealized_pnl_pct": 4.0,
            "stop_loss": 45.0, "take_profit": 60.0, "entry_date": "2026-11-07",
            "day_change": 0.0, "day_change_pct": 0.0, "price_high": 52.0, "sector": "Industrials"}]
# Cash 50,000 - 1,000 + 1,050 - 250 = 49,800; equity 49,800 + 260 = 50,060.
NET = 60.0


@pytest.fixture
def desk(seed_portfolio, mock_yfinance, mock_public_com, isolate_backups, monkeypatch):
    import data_freshness
    from api import deps as api_deps
    from api.main import app

    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: "CLOSED")

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    sp = seed_portfolio(starting_capital=STARTING, positions=HOLDING, transactions=LEDGER)
    yield sp, TestClient(app)
    app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def test_desk_page_net_pnl_counts_a_date_only_sale(desk):
    sp, client = desk
    body = client.get(f"/api/{sp.portfolio_id}/state").json()
    assert round(body["total_equity"] - STARTING, 2) == NET
    assert body["all_time_pnl"] == NET
    assert body["realized_pnl"] == 50.0


def test_home_net_pnl_counts_a_date_only_sale(desk):
    sp, client = desk
    body = client.get("/api/portfolios/overview").json()
    row = next(p for p in body["portfolios"] if p["id"] == sp.portfolio_id)
    assert round(row["equity"] - STARTING, 2) == NET
    assert row["all_time_pnl"] == NET


def test_digest_net_pnl_counts_a_date_only_sale(desk):
    import digest_service
    from portfolio_state import load_portfolio_state

    sp, _client = desk
    state = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    assert digest_service._compute_all_time_pnl(state) == NET
