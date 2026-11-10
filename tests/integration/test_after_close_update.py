"""
POST /state/fetch after the close: what an Update marks, counts and says.

2026-11-09: an Update at 20:43 ET reported every holding as a failed fetch and the
dashboard showed the whole fleet "using stale prices", although every mark already
was the day's close. Two things counted against a holding that had nothing newer
to fetch: Yahoo's blank newest close (now recovered in price_layer), and the
after-hours path naming every holding without a five-minute-old after-hours trade
as a failure even though it was priced at today's close.

Pinned here, through the real route and the real stale tracker:
  * a holding priced at today's close is never counted stale, in any session;
  * a holding with no new price keeps its mark, is counted, and is named;
  * the response carries one plain statement of what the Update did.
"""
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

HOLDINGS = [
    {"ticker": "KO", "shares": 100, "avg_cost_basis": 90.0, "current_price": 95.67,
     "market_value": 9567.0, "unrealized_pnl": 567.0, "unrealized_pnl_pct": 6.3,
     "stop_loss": 80.0, "take_profit": 120.0, "entry_date": "2026-10-01",
     "day_change": 0.0, "day_change_pct": 0.0, "price_high": 96.0, "sector": "Consumer Defensive"},
    {"ticker": "PG", "shares": 50, "avg_cost_basis": 160.0, "current_price": 165.40,
     "market_value": 8270.0, "unrealized_pnl": 270.0, "unrealized_pnl_pct": 3.4,
     "stop_loss": 140.0, "take_profit": 200.0, "entry_date": "2026-10-01",
     "day_change": 0.0, "day_change_pct": 0.0, "price_high": 166.0, "sector": "Consumer Defensive"},
]


@pytest.fixture
def desk(seed_portfolio, isolate_backups, monkeypatch):
    from api import deps as api_deps
    from api.main import app

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    sp = seed_portfolio(starting_capital=50_000.0, positions=HOLDINGS)
    yield sp, TestClient(app)
    app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def _session(monkeypatch, status, prices, failures, today_closes):
    import data_freshness
    import portfolio_state

    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: status)
    prev = {"KO": 95.67, "PG": 165.40}
    monkeypatch.setattr(
        portfolio_state, "_fetch_current_prices",
        lambda tickers, portfolio_id, **kw: (dict(prices), list(failures), dict(prev), dict(today_closes)),
    )


def _tracker(sp):
    path = sp.portfolio_dir / "stale_prices.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _marks(sp):
    rows = pd.read_csv(sp.portfolio_dir / "positions.csv")
    return dict(zip(rows["ticker"], rows["current_price"]))


def test_closed_update_at_todays_close_is_not_stale(desk, monkeypatch):
    sp, client = desk
    (sp.portfolio_dir / "stale_prices.json").write_text('{"KO": 1, "PG": 1}')
    _session(monkeypatch, "CLOSED", {"KO": 96.03, "PG": 168.32}, [], {"KO": 96.03, "PG": 168.32})

    body = client.post(f"/api/{sp.portfolio_id}/state/fetch").json()

    assert body["price_update"]["message"] == "Market Closed. Prices Are Today's Close."
    assert body["price_failures"] == []
    assert body["stale_alerts"] == {}
    assert _tracker(sp) == {}
    assert _marks(sp) == {"KO": 96.03, "PG": 168.32}


def test_after_hours_holding_at_todays_close_is_not_counted(desk, monkeypatch):
    """No fresh after-hours trade: priced at the close, reported a failure by the fetch."""
    sp, client = desk
    (sp.portfolio_dir / "stale_prices.json").write_text('{"KO": 1}')
    _session(monkeypatch, "AFTER_HOURS", {"KO": 96.03, "PG": 168.32}, ["KO", "PG"],
             {"KO": 96.03, "PG": 168.32})

    body = client.post(f"/api/{sp.portfolio_id}/state/fetch").json()

    assert body["price_update"]["message"] == "After Hours. Prices Are Today's Close."
    assert body["price_failures"] == []
    assert _tracker(sp) == {}, "a holding priced at today's close is not a failed refresh"


def test_a_holding_with_no_new_price_keeps_its_mark_and_is_flagged(desk, monkeypatch):
    sp, client = desk
    (sp.portfolio_dir / "stale_prices.json").write_text('{"PG": 1}')
    _session(monkeypatch, "CLOSED", {"KO": 96.03}, ["PG"], {"KO": 96.03})

    body = client.post(f"/api/{sp.portfolio_id}/state/fetch").json()

    assert body["price_failures"] == ["PG"]
    assert body["price_update"]["kept"] == ["PG"]
    assert body["price_update"]["message"] == (
        "Market Closed. Prices Are Today's Close. "
        "No New Price For PG. It Keeps Its Last Saved Price.")
    assert _marks(sp) == {"KO": 96.03, "PG": 165.40}, "PG keeps its saved mark"
    assert _tracker(sp) == {"PG": 2}
    assert body["stale_alerts"] == {"PG": 2}
