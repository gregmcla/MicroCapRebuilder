#!/usr/bin/env python3
"""Behaviour pins for every caller moved onto price_layer (review phase 9).

Each pin stubs Yahoo itself (`yfinance.download`, `yfinance.Ticker`) or
Public.com's module, never a name in the caller or the layer, and asserts what
the caller asked for and what it did with the answer. This file passes
unchanged on the pre-phase-9 code, which is the evidence the moves are neutral.
Do not import price_layer here.
"""

from types import SimpleNamespace

import pandas as pd
import pytest


DATES = pd.to_datetime(["2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"])


def _bars(closes=(10.0, 11.0, 12.0, 13.0), index=DATES):
    closes = list(closes)
    return pd.DataFrame(
        {"Open": closes, "High": closes, "Low": closes, "Close": closes,
         "Volume": [1000] * len(closes)},
        index=index[-len(closes):],
    )


@pytest.fixture
def yahoo(monkeypatch):
    """Records each yfinance.download call; serves `.frame` (or `.frames[ticker]`)."""
    state = SimpleNamespace(calls=[], frame=_bars(), frames={})

    def download(tickers, **kwargs):
        kwargs.pop("timeout", None)  # set by the transport, not the caller
        state.calls.append((tickers, kwargs))
        if isinstance(tickers, str) and tickers in state.frames:
            return state.frames[tickers]
        return state.frame

    monkeypatch.setattr("yfinance.download", download)
    return state


@pytest.fixture
def ticker_info(monkeypatch):
    """Records each yfinance.Ticker symbol; serves `.info` or raises `.error`."""
    state = SimpleNamespace(symbols=[], info={"sector": "Technology"}, error=None)

    def ticker(symbol, *args, **kwargs):
        state.symbols.append(symbol)
        if state.error:
            raise state.error
        return SimpleNamespace(info=state.info)

    monkeypatch.setattr("yfinance.Ticker", ticker)
    return state


# ── Reporting: read-only, no decision depends on these ──────────────────────

def test_digest_bench_series_asks_for_a_period_and_slices_to_the_window(yahoo):
    import digest_service

    closes = digest_service._fetch_bench_series("SPY", "2026-10-30", "2026-11-02")

    assert yahoo.calls == [("SPY", {"period": digest_service._period_for("2026-10-30")})]
    assert closes.tolist() == [11.0, 12.0]


def test_digest_bench_series_is_empty_when_yahoo_is(yahoo):
    import digest_service

    yahoo.frame = pd.DataFrame()
    assert digest_service._fetch_bench_series("SPY", "2026-10-30", "2026-11-02").empty


def test_desk_efficacy_bench_return(yahoo):
    import desk_efficacy

    result = desk_efficacy._bench_return("^RUT", "2026-10-29", "2026-11-02")

    assert yahoo.calls == [("^RUT", {"period": "1y", "start": "2026-10-29",
                                     "progress": False, "auto_adjust": True})]
    assert result == pytest.approx(20.0)


def test_factor_efficacy_close_series(yahoo):
    import factor_efficacy

    closes = factor_efficacy._close_series("SPY")

    assert yahoo.calls == [("SPY", {"period": "3mo"})]
    assert closes.to_dict() == {"2026-10-29": 10.0, "2026-10-30": 11.0,
                                "2026-11-02": 12.0, "2026-11-03": 13.0}


def test_factor_efficacy_batch_close_series(yahoo):
    import factor_efficacy

    columns = pd.MultiIndex.from_product([["Close"], ["AAA", "BBB"]])
    yahoo.frame = pd.DataFrame([[10.0, 20.0], [11.0, 21.0]], columns=columns, index=DATES[-2:])

    out = factor_efficacy._batch_close_series(["AAA", "BBB"], min_sessions=2)

    assert yahoo.calls == [(["AAA", "BBB"], {"period": "3mo", "interval": "1d", "progress": False})]
    assert out["AAA"].tolist() == [10.0, 11.0]
    assert out["BBB"].tolist() == [20.0, 21.0]


def test_shadow_bench_close_series(yahoo):
    import shadow_bench

    closes = shadow_bench._close_series("SPY")

    assert yahoo.calls == [("SPY", {"period": "3mo"})]
    assert closes.tolist() == [10.0, 11.0, 12.0, 13.0]


def test_analytics_benchmark_never_uses_the_cache_and_falls_back(yahoo, monkeypatch):
    from analytics import PortfolioAnalytics

    analytics = PortfolioAnalytics.__new__(PortfolioAnalytics)
    analytics.config = {"benchmark_symbol": "^GSPC", "fallback_benchmark": "SPY"}
    yahoo.frames = {"^GSPC": pd.DataFrame(), "SPY": _bars((100.0, 110.0))}

    for _ in range(2):
        returns = analytics.fetch_benchmark_data("2026-11-02", "2026-11-04")

    asked = {"period": None, "start": "2026-11-02", "end": "2026-11-04", "progress": False}
    assert yahoo.calls == [("^GSPC", asked), ("SPY", asked)] * 2
    assert returns.tolist() == pytest.approx([0.10])


def test_repair_benchmark_reference_closes(yahoo):
    import repair_benchmark_history as repair

    closes = repair._closes("^GSPC", "2026-10-30", "2026-11-02")

    assert yahoo.calls == [("^GSPC", {"period": "1y", "interval": "1d", "progress": False})]
    assert list(closes.values) == [10.0, 11.0, 12.0, 13.0]


# ── Company info outside the scan ───────────────────────────────────────────

def test_sector_mapper_fetches_and_saves_an_unknown_ticker(ticker_info, monkeypatch):
    import sector_mapper

    saved = []
    monkeypatch.setattr(sector_mapper, "save_sector_mapping", saved.append)

    assert sector_mapper.get_sector("AAA", mapping={}) == "Technology"
    assert ticker_info.symbols == ["AAA"]
    assert saved == [{"AAA": "Technology"}]


def test_sector_mapper_reads_unknown_when_yahoo_fails(ticker_info, monkeypatch):
    import sector_mapper

    saved = []
    monkeypatch.setattr(sector_mapper, "save_sector_mapping", saved.append)
    ticker_info.error = OSError("down")

    assert sector_mapper.get_sector("AAA", mapping={}) == "Unknown"
    assert saved == []


@pytest.mark.parametrize("info, sector", [
    ({"sector": " Energy "}, "Energy"),
    ({"quoteType": "etf"}, "ETF"),
    ({"quoteType": "EQUITY"}, ""),
    (None, ""),
])
def test_backfill_sectors_resolve(ticker_info, info, sector):
    import backfill_sectors

    ticker_info.info = info
    assert backfill_sectors._resolve_sector("AAA") == sector


def test_backfill_sectors_resolve_blank_when_yahoo_fails(ticker_info):
    import backfill_sectors

    ticker_info.error = OSError("down")
    assert backfill_sectors._resolve_sector("AAA") == ""


@pytest.mark.parametrize("info, cap", [
    ({"marketCap": 2_500_000_000}, 2500.0), ({"marketCap": None}, 0.0), ({"marketCap": -1}, 0.0),
])
def test_backfill_dna_market_cap(ticker_info, info, cap):
    import backfill_dna_signals

    ticker_info.info = info
    assert backfill_dna_signals._fetch_market_cap_m("AAA") == cap


def test_backfill_dna_market_cap_zero_when_yahoo_fails(ticker_info):
    import backfill_dna_signals

    ticker_info.error = OSError("down")
    assert backfill_dna_signals._fetch_market_cap_m("AAA") == 0.0


def test_watchlist_sector_fetch(ticker_info):
    from watchlist_manager import WatchlistManager

    manager = WatchlistManager.__new__(WatchlistManager)
    assert manager._fetch_sector_with_timeout("AAA", timeout=2.0) == "Technology"
    assert ticker_info.symbols == ["AAA"]


def test_watchlist_sector_fetch_blank_when_yahoo_fails(ticker_info):
    from watchlist_manager import WatchlistManager

    manager = WatchlistManager.__new__(WatchlistManager)
    ticker_info.error = OSError("down")
    assert manager._fetch_sector_with_timeout("AAA", timeout=2.0) == ""


def _etf_provider(holdings):
    from etf_holdings_provider import ETFHoldingsProvider

    provider = ETFHoldingsProvider.__new__(ETFHoldingsProvider)
    provider.filters = {"min_market_cap_m": 100, "max_market_cap_m": 5000,
                        "min_avg_volume": 1000, "min_price": 5.0, "max_price": 1000.0}
    provider.get_all_holdings = lambda use_cache=True: set(holdings)
    return provider


def test_etf_filter_reads_price_and_cap_from_company_info(ticker_info):
    ticker_info.info = {"marketCap": 1_000_000_000, "averageVolume": 5000, "regularMarketPrice": 20.0}
    assert _etf_provider(["AAA"]).get_filtered_holdings() == ["AAA"]
    assert ticker_info.symbols == ["AAA"]

    ticker_info.info = {"marketCap": 1_000_000_000, "averageVolume": 5000, "previousClose": 1.0}
    assert _etf_provider(["AAA"]).get_filtered_holdings() == []


def test_etf_filter_drops_a_ticker_yahoo_fails_on(ticker_info):
    ticker_info.error = OSError("down")
    assert _etf_provider(["AAA"]).get_filtered_holdings() == []


def test_etf_sector_breakdown(ticker_info):
    assert _etf_provider([]).get_sector_breakdown(["AAA"]) == {"Technology": ["AAA"]}
    ticker_info.error = OSError("down")
    assert _etf_provider([]).get_sector_breakdown(["AAA"]) == {"Unknown": ["AAA"]}
