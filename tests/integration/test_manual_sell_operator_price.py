"""
Manual sell of a held name that no longer has a live quote (delisted or
bought out): the owner enters the price.

Laws under test:
  * An entered price is accepted only when the live quote fetch FAILS. A real
    quote always wins (409), so an entered price can never override the market.
  * The ledger row, cash and position all use the entered price.
  * A bad price is a 400 and leaves the books untouched.
  * A sell with no price behaves exactly as before (sells at the fetched price).
"""
import logging

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)

START_CASH = 100_000.0
DV_COST = 5.00
DV_SHARES = 7_400
DV_STORED_PRICE = 4.20  # stale: what the books last recorded


@pytest.fixture
def quotes(monkeypatch, mock_public_com):
    """Controllable fetch_prices_batch. Tickers not in `.prices` fail, like a delisted name.

    Public.com is switched off entirely: `is_configured()` would otherwise build
    the real client (an account lookup over the network) from the local .env.
    """
    class Holder:
        prices: dict = {}
        calls: list = []

    h = Holder()
    h.prices = {}
    h.calls = []

    def _fetch(tickers, crash_sink=None):
        h.calls.append(list(tickers))
        got = {t: h.prices[t] for t in tickers if t in h.prices}
        failures = [t for t in tickers if t not in h.prices]
        return got, failures, dict(got), dict(got)

    monkeypatch.setattr("public_quotes.is_configured", lambda: False)
    monkeypatch.setattr("price_layer.fetch_prices_batch", _fetch)
    monkeypatch.setattr("portfolio_state.fetch_prices_batch", _fetch)
    return h


@pytest.fixture
def desk(seed_portfolio):
    sp = seed_portfolio(
        starting_capital=START_CASH,
        config_overrides={"ai_driven": True},
        positions=[{
            "ticker": "DV", "shares": DV_SHARES, "avg_cost_basis": DV_COST,
            "current_price": DV_STORED_PRICE, "market_value": DV_SHARES * DV_STORED_PRICE,
            "unrealized_pnl": DV_SHARES * (DV_STORED_PRICE - DV_COST),
            "unrealized_pnl_pct": -16.0, "stop_loss": 4.0, "take_profit": 7.0,
            "entry_date": "2026-04-01", "day_change": 0.0, "day_change_pct": 0.0,
            "price_high": 5.5,
        }],
        transactions=[{
            "transaction_id": "seed-dv", "date": "2026-04-01T09:30:00",
            "ticker": "DV", "action": "BUY", "shares": DV_SHARES, "price": DV_COST,
            "total_value": DV_SHARES * DV_COST, "stop_loss": 4.0, "take_profit": 7.0,
            "reason": "MIGRATION", "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
            "trade_rationale": "{}",
        }],
    )
    return sp


@pytest.fixture
def client():
    from api.main import app
    return TestClient(app)


def _sells(sp):
    txns = pd.read_csv(sp.transactions_path())
    return txns[txns["action"] == "SELL"]


def _held(sp):
    return pd.read_csv(sp.positions_path())


def _cash(sp):
    from portfolio_state import load_portfolio_state
    return load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id).cash


def test_entered_price_refused_when_a_live_quote_exists(desk, quotes, client):
    quotes.prices = {"DV": 4.50}
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 3.00})
    assert r.status_code == 409
    assert r.json()["detail"] == "A live quote is available for DV; sell at market instead."
    assert _sells(desk).empty
    assert int(_held(desk).iloc[0]["shares"]) == DV_SHARES


def test_entered_price_full_sell_when_quote_fails(desk, quotes, client):
    cash_before = _cash(desk)
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 3.25})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["price_source"] == "operator"
    assert body["price"] == 3.25
    assert body["shares"] == DV_SHARES and body["partial"] is False
    assert body["total_value"] == round(DV_SHARES * 3.25, 2)
    assert body["unrealized_pnl"] == round(DV_SHARES * (3.25 - DV_COST), 2)

    sells = _sells(desk)
    assert len(sells) == 1
    row = sells.iloc[0]
    assert float(row["price"]) == 3.25
    assert float(row["total_value"]) == round(DV_SHARES * 3.25, 2)
    assert row["reason"] == "MANUAL"
    assert _held(desk).empty
    assert _cash(desk) == pytest.approx(cash_before + DV_SHARES * 3.25)

    from verify_ledger import verify_portfolio
    assert verify_portfolio(desk.portfolio_id) == []


def test_entered_price_partial_sell_when_quote_fails(desk, quotes, client):
    cash_before = _cash(desk)
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"shares": 2_000, "price": 3.10})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["partial"] is True
    assert body["remaining_shares"] == DV_SHARES - 2_000
    assert body["price_source"] == "operator"

    row = _sells(desk).iloc[0]
    assert int(row["shares"]) == 2_000 and float(row["price"]) == 3.10
    held = _held(desk)
    assert int(held.iloc[0]["shares"]) == DV_SHARES - 2_000
    assert _cash(desk) == pytest.approx(cash_before + 2_000 * 3.10)


@pytest.mark.parametrize("bad", [0, -1.5, 0.004, "abc"])
def test_invalid_entered_price_is_rejected_and_books_untouched(desk, quotes, client, bad):
    payload = {"price": bad}
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json=payload)
    assert r.status_code in (400, 422)
    assert _sells(desk).empty
    assert int(_held(desk).iloc[0]["shares"]) == DV_SHARES


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_price_is_a_400_not_a_sale(desk, quotes, client, token):
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", content='{"price": %s}' % token,
                    headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 422)
    assert _sells(desk).empty


def test_zero_price_is_a_400(desk, quotes, client):
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 0})
    assert r.status_code == 400
    assert "price" in r.json()["detail"].lower()
    assert _sells(desk).empty


def test_entered_price_is_stored_to_the_cent(desk, quotes, client):
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 3.256})
    assert r.status_code == 200, r.text
    assert r.json()["price"] == 3.26
    assert float(_sells(desk).iloc[0]["total_value"]) == round(DV_SHARES * 3.26, 2)
    from verify_ledger import verify_portfolio
    assert verify_portfolio(desk.portfolio_id) == []


def test_entered_price_still_validates_shares(desk, quotes, client):
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV",
                    json={"shares": DV_SHARES + 1, "price": 3.0})
    assert r.status_code == 400
    assert _sells(desk).empty


def test_entered_price_for_unheld_ticker_is_404(desk, quotes, client):
    r = client.post(f"/api/{desk.portfolio_id}/sell/ZZZ", json={"price": 3.0})
    assert r.status_code == 404
    assert _sells(desk).empty


def test_quote_check_error_fails_closed(desk, quotes, monkeypatch, client):
    def boom(tickers, crash_sink=None):
        raise RuntimeError("network down")
    monkeypatch.setattr("price_layer.fetch_prices_batch", boom)
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 3.0})
    assert r.status_code == 503
    assert _sells(desk).empty


def test_operator_priced_sell_is_logged(desk, quotes, client, caplog):
    with caplog.at_level(logging.INFO, logger="api.routes.controls"):
        r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"price": 3.25})
    assert r.status_code == 200
    line = next(rec.getMessage() for rec in caplog.records if "operator-priced" in rec.getMessage())
    assert desk.portfolio_id in line and "DV" in line and "7400" in line and "3.25" in line


def test_sell_without_price_sells_at_the_fetched_price(desk, quotes, client):
    quotes.prices = {"DV": 4.50}
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["price_source"] == "market"
    assert body["price"] == 4.50
    row = _sells(desk).iloc[0]
    assert float(row["price"]) == 4.50 and row["reason"] == "MANUAL"
    assert _held(desk).empty


def test_sell_without_price_and_no_quote_uses_stored_price_as_before(desk, quotes, client):
    """Behaviour with no price is exactly as today: the stored price is used."""
    r = client.post(f"/api/{desk.portfolio_id}/sell/DV", json={"shares": 100})
    assert r.status_code == 200
    assert r.json()["price"] == DV_STORED_PRICE
    assert r.json()["price_source"] == "market"

