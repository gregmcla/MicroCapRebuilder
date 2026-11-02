"""
GET /{portfolio_id}/equity-intraday — the desk chart's 1D view.

Law under test: equity at each 5-minute bar is cash plus the current holdings
priced at that bar; a holding with no intraday bars keeps its stored price and
is reported as missing; a desk with no holdings gets an empty curve.
"""
from types import SimpleNamespace

import pandas as pd
from fastapi.testclient import TestClient


def _client():
    from api.main import app
    return TestClient(app)


def _state(cash, rows):
    return SimpleNamespace(
        cash=cash,
        positions=pd.DataFrame(rows, columns=["ticker", "shares", "current_price"]),
    )


def test_equity_is_cash_plus_holdings_at_each_bar(monkeypatch, seed_portfolio, mock_yfinance, mock_public_com):
    import api.routes.state as routes
    import yf_session

    sp = seed_portfolio()
    index = pd.date_range("2026-11-02 09:30", periods=3, freq="5min", tz="America/New_York")
    bars = {"AAA": [10.0, 11.0, 12.0], "BBB": [20.0, None, 22.0]}

    def fake_download(ticker, **kwargs):
        assert kwargs["period"] == "1d" and kwargs["interval"] == "5m"
        if ticker not in bars:
            return pd.DataFrame()
        return pd.DataFrame({"Close": bars[ticker]}, index=index)

    monkeypatch.setattr(routes, "load_portfolio_state", lambda **kwargs: _state(
        1_000.0, [["AAA", 10, 12.5], ["BBB", 5, 21.0], ["CCC", 2, 50.0]]))
    monkeypatch.setattr(yf_session, "cached_download", fake_download)

    body = _client().get(f"/api/{sp.portfolio_id}/equity-intraday").json()
    # cash 1000 + CCC held at its stored 50 x 2 = 1100 fixed; BBB's gap carries 20 forward
    assert [p["equity"] for p in body["points"]] == [1100 + 100 + 100, 1100 + 110 + 100, 1100 + 120 + 110]
    assert body["missing"] == ["CCC"]
    assert body["session"] == "2026-11-02"


def test_no_holdings_is_an_empty_curve(monkeypatch, seed_portfolio, mock_yfinance, mock_public_com):
    import api.routes.state as routes

    sp = seed_portfolio()
    monkeypatch.setattr(routes, "load_portfolio_state", lambda **kwargs: _state(5_000.0, []))
    assert _client().get(f"/api/{sp.portfolio_id}/equity-intraday").json() == {
        "points": [], "session": None, "missing": [],
    }


def test_state_reports_the_model_analyze_uses(seed_portfolio, mock_yfinance, mock_public_com):
    from schema import CLAUDE_MODEL

    plain = seed_portfolio()
    chosen = seed_portfolio(config_overrides={"ai_model": "claude-sonnet-5-5"})
    client = _client()
    without = client.get(f"/api/{plain.portfolio_id}/state").json()
    assert without["pm_model"] == (without["config"].get("ai_model") or CLAUDE_MODEL)
    assert client.get(f"/api/{chosen.portfolio_id}/state").json()["pm_model"] == "claude-sonnet-5-5"
