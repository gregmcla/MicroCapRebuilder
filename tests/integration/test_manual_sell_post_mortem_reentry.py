"""Manual Sell and Close All write a post-mortem over the sale's OWN round trip.

The desk held DV once (100 @ $10, sold @ $12), went flat, then re-entered
(3,400 @ $5 on 2026-04-01, adding 4,000 @ $5 on 04-20). Selling the re-entry must
cost it at $5 and count days from the episode's FIRST buy (04-01), never
averaging in the closed trip's $10 buy or dating from the last add.
"""
from datetime import datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)

SHARES, COST = 7_400, 5.00


def _tx(tid, date, action, shares, price):
    return {"transaction_id": tid, "date": date, "ticker": "DV", "action": action,
            "shares": shares, "price": price, "total_value": shares * price,
            "stop_loss": 4.0, "take_profit": 7.0, "reason": "MIGRATION",
            "regime_at_entry": "BULL", "composite_score": 70.0, "factor_scores": "{}",
            "signal_rank": 1, "trade_rationale": "{}"}


@pytest.fixture
def desk(seed_portfolio, monkeypatch, mock_public_com):
    def _fetch(tickers, crash_sink=None):
        got = {t: 6.0 for t in tickers}
        return got, [], dict(got), dict(got)
    monkeypatch.setattr("public_quotes.is_configured", lambda: False)
    monkeypatch.setattr("price_layer.fetch_prices_batch", _fetch)
    monkeypatch.setattr("portfolio_state.fetch_prices_batch", _fetch)
    return seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True},
        positions=[{
            "ticker": "DV", "shares": SHARES, "avg_cost_basis": COST,
            "current_price": 6.0, "market_value": SHARES * 6.0,
            "unrealized_pnl": SHARES * 1.0, "unrealized_pnl_pct": 20.0,
            "stop_loss": 4.0, "take_profit": 7.0, "entry_date": "2026-04-01",
            "day_change": 0.0, "day_change_pct": 0.0, "price_high": 6.0,
        }],
        transactions=[
            _tx("old-buy", "2026-01-05T09:30:00", "BUY", 100, 10.0),
            _tx("old-sell", "2026-02-05T09:30:00", "SELL", 100, 12.0),
            _tx("re-buy", "2026-04-01T09:30:00", "BUY", 3_400, COST),
            _tx("add", "2026-04-20T09:30:00", "BUY", 4_000, COST),
        ],
    )


@pytest.fixture
def client():
    from api.main import app
    return TestClient(app)


def _post_mortem(pid):
    from data_files import get_post_mortems_file
    pms = pd.read_csv(get_post_mortems_file(pid))
    assert len(pms) == 1
    return pms.iloc[0]


def _expected_days():
    return (datetime.now() - datetime(2026, 4, 1, 9, 30)).days


@pytest.mark.parametrize("route", ["sell/DV", "close-all"])
def test_reentry_sale_costs_its_own_round_trip(desk, client, route):
    r = client.post(f"/api/{desk.portfolio_id}/{route}", json={})
    assert r.status_code == 200, r.text
    pm = _post_mortem(desk.portfolio_id)
    assert float(pm["entry_price"]) == pytest.approx(COST)
    assert float(pm["pnl_pct"]) == pytest.approx(20.0)
    assert abs(int(pm["holding_days"]) - _expected_days()) <= 1
