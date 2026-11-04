"""Behaviour pins for the API routes moved onto price_layer (review phase 9).

Same rule as scripts/tests/test_price_layer_pins.py: stub Yahoo itself, assert
what the route asked for and returned, and pass unchanged on the old code.
"""
from types import SimpleNamespace

import pandas as pd
import pytest


DATES = pd.to_datetime(["2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"])


def _bars(closes=(10.0, 11.0, 12.0, 13.0)):
    closes = list(closes)
    return pd.DataFrame(
        {"Open": closes, "High": closes, "Low": closes, "Close": closes,
         "Volume": [1000] * len(closes)},
        index=DATES[-len(closes):],
    )


@pytest.fixture
def yahoo(monkeypatch):
    state = SimpleNamespace(calls=[], frame=_bars(), frames={})

    def download(tickers, **kwargs):
        kwargs.pop("timeout", None)
        state.calls.append((tickers, kwargs))
        if isinstance(tickers, str) and tickers in state.frames:
            return state.frames[tickers]
        return state.frame

    monkeypatch.setattr("yfinance.download", download)
    return state


@pytest.fixture
def yahoo_ticker(monkeypatch):
    state = SimpleNamespace(symbols=[], info={}, history=None, error=None, periods=[])

    class Ticker:
        def __init__(self, symbol):
            state.symbols.append(symbol)

        @property
        def info(self):
            if state.error:
                raise state.error
            return state.info

        def history(self, period):
            state.periods.append(period)
            if state.error:
                raise state.error
            return state.history

    monkeypatch.setattr("yfinance.Ticker", Ticker)
    return state


def test_market_index_tile_reads_ticker_history_not_the_shared_download(yahoo, yahoo_ticker):
    from api.routes.market import _fetch_index

    yahoo_ticker.history = _bars()
    tile = _fetch_index("^GSPC")

    assert yahoo_ticker.symbols == ["^GSPC"] and yahoo_ticker.periods == ["1mo"]
    assert yahoo.calls == []
    assert tile == {"value": 13.0, "change_pct": 8.33, "sparkline": [10.0, 11.0, 12.0, 13.0]}


def test_market_index_tile_is_zero_when_yahoo_fails(yahoo_ticker):
    from api.routes.market import _fetch_index

    yahoo_ticker.error = OSError("down")
    assert _fetch_index("^GSPC") == {"value": 0.0, "change_pct": 0.0, "sparkline": []}


@pytest.mark.parametrize("chart_range, period, interval", [
    ("1D", "1d", "5m"), ("5D", "5d", "15m"), ("1M", "1mo", "1d"), ("ALL", "max", "1d"),
])
def test_chart_asks_yahoo_for_the_ranges_bar_size(yahoo, chart_range, period, interval):
    from api.routes.market import get_chart_data

    result = get_chart_data("AAA", range=chart_range)

    assert yahoo.calls == [("AAA", {"period": period, "interval": interval, "progress": False})]
    assert [bar["close"] for bar in result["data"]] == [10.0, 11.0, 12.0, 13.0]


def test_chart_is_cached_by_period_and_interval(yahoo):
    from api.routes.market import get_chart_data

    get_chart_data("AAA", range="1M")
    get_chart_data("AAA", range="1M")
    get_chart_data("AAA", range="3M")

    assert [call[1]["period"] for call in yahoo.calls] == ["1mo", "3mo"]


def test_benchmark_comparison_returns_and_alpha(yahoo):
    from api.routes.state import _compute_benchmark_comparison

    snapshots = pd.DataFrame({"date": ["2026-10-29"]})
    result = _compute_benchmark_comparison(snapshots, 50.0)

    assert sorted(call[0] for call in yahoo.calls) == ["^GSPC", "^NDX", "^RUT"]
    for _, asked in yahoo.calls:
        assert asked == {"period": "1y", "start": "2026-10-29", "progress": False, "auto_adjust": True}
    assert result["spx_return_pct"] == 30.0 and result["spx_alpha"] == 20.0
    assert result["rut_return_pct"] == 30.0 and result["ndx_alpha"] == 20.0


def test_position_alphas_fall_back_when_the_benchmark_is_empty(yahoo):
    from api.routes.state import _compute_position_alphas

    yahoo.frames = {"^GSPC": pd.DataFrame(), "SPY": _bars()}
    positions = pd.DataFrame([{"ticker": "AAA", "entry_date": "2026-10-29",
                               "unrealized_pnl_pct": 50.0}])

    alphas = _compute_position_alphas(positions, {"benchmark_symbol": "^GSPC",
                                                  "fallback_benchmark": "SPY"})

    asked = {"period": "1y", "start": "2026-10-29", "progress": False, "auto_adjust": True}
    assert yahoo.calls == [("^GSPC", asked), ("SPY", asked)]
    assert alphas == {"AAA": 20.0}


def test_equity_intraday_asks_for_five_minute_bars(yahoo, monkeypatch):
    import api.routes.state as routes

    state = SimpleNamespace(cash=100.0, positions=pd.DataFrame(
        [{"ticker": "AAA", "shares": 2, "current_price": 13.0}]))
    monkeypatch.setattr(routes, "load_portfolio_state", lambda **kwargs: state)

    result = routes.get_equity_intraday(portfolio_id="p")

    assert yahoo.calls == [("AAA", {"period": "1d", "interval": "5m", "progress": False})]
    assert [point["equity"] for point in result["points"]] == [120.0, 122.0, 124.0, 126.0]


def test_ticker_info_route_maps_yahoos_info_and_caches_a_real_answer(yahoo_ticker, monkeypatch):
    import api.routes.state as routes

    monkeypatch.setattr(routes, "_ticker_info_cache", {})
    yahoo_ticker.info = {"longName": "Alpha Inc", "sector": "Technology", "marketCap": 5e9}

    first = routes.get_ticker_info("AAA", portfolio_id="p")
    second = routes.get_ticker_info("AAA", portfolio_id="p")

    assert yahoo_ticker.symbols == ["AAA"]
    assert first["name"] == "Alpha Inc" and first["sector"] == "Technology"
    assert first["market_cap"] == 5e9 and second == first


def test_ticker_info_route_does_not_cache_a_failed_lookup(yahoo_ticker, monkeypatch):
    import api.routes.state as routes

    monkeypatch.setattr(routes, "_ticker_info_cache", {})
    yahoo_ticker.error = OSError("throttled")

    assert routes.get_ticker_info("AAA", portfolio_id="p")["name"] == "AAA"
    assert routes.get_ticker_info("AAA", portfolio_id="p")["sector"] is None
    assert yahoo_ticker.symbols == ["AAA", "AAA"]


def test_quote_route_prices_from_the_live_daily_fetch_and_names_from_info(
    yahoo, yahoo_ticker, seed_portfolio
):
    from api.routes.controls import get_quote

    sp = seed_portfolio()
    yahoo_ticker.info = {"shortName": "Alpha", "sector": "Technology"}

    quote = get_quote("AAA", portfolio_id=sp.portfolio_id)

    asked = [call for call in yahoo.calls if call[0] == ["AAA"]]
    assert asked == [(["AAA"], {"period": "5d", "progress": False, "auto_adjust": True})]
    assert quote["price"] == 13.0
    assert quote["name"] == "Alpha" and quote["sector"] == "Technology"


def test_quote_route_survives_a_failed_info_lookup(yahoo, yahoo_ticker, seed_portfolio):
    from api.routes.controls import get_quote

    sp = seed_portfolio()
    yahoo_ticker.error = OSError("throttled")

    quote = get_quote("AAA", portfolio_id=sp.portfolio_id)

    assert quote["name"] == "AAA" and quote["sector"] == ""


def test_quote_route_is_404_with_no_price(yahoo, yahoo_ticker, seed_portfolio):
    from fastapi import HTTPException

    from api.routes.controls import get_quote

    sp = seed_portfolio()
    yahoo.frame = pd.DataFrame()
    with pytest.raises(HTTPException) as refused:
        get_quote("AAA", portfolio_id=sp.portfolio_id)
    assert refused.value.status_code == 404


def test_manual_buy_prices_from_the_live_daily_fetch(yahoo, yahoo_ticker, seed_portfolio, monkeypatch):
    from api.routes.controls import BuyRequest, buy_position

    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    sp = seed_portfolio(starting_capital=100_000.0, positions=[], transactions=[])
    yahoo_ticker.info = {"sector": "Technology", "marketCap": 2_000_000_000}

    buy_position(BuyRequest(ticker="AAA", shares=10), portfolio_id=sp.portfolio_id)

    asked = [call for call in yahoo.calls if call[0] == ["AAA"]]
    assert asked == [(["AAA"], {"period": "5d", "progress": False, "auto_adjust": True})]
    txns = pd.read_csv(sp.transactions_path())
    assert txns.iloc[-1]["ticker"] == "AAA" and txns.iloc[-1]["price"] == 13.0


def test_manual_buy_is_404_with_no_price(yahoo, seed_portfolio):
    from fastapi import HTTPException

    from api.routes.controls import BuyRequest, buy_position

    sp = seed_portfolio(starting_capital=100_000.0, positions=[], transactions=[])
    yahoo.frame = pd.DataFrame()
    with pytest.raises(HTTPException) as refused:
        buy_position(BuyRequest(ticker="AAA", shares=10), portfolio_id=sp.portfolio_id)
    assert refused.value.status_code == 404


def test_cli_trade_refuses_to_size_without_a_price(yahoo, seed_portfolio, capsys):
    import mcr

    sp = seed_portfolio(starting_capital=100_000.0, positions=[], transactions=[])
    yahoo.frame = pd.DataFrame()
    args = SimpleNamespace(portfolio=sp.portfolio_id, ticker="aaa", side="buy", dollars=1000.0,
                           shares=None, price=None)

    assert mcr.cmd_trade(args) == 1
    assert "no live price for AAA" in capsys.readouterr().out
    asked = [call for call in yahoo.calls if call[0] == ["AAA"]]
    assert asked == [(["AAA"], {"period": "5d", "progress": False, "auto_adjust": True})]
