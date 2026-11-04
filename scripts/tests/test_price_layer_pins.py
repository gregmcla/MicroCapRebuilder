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


# ── Nightly ingest and the store backfill ───────────────────────────────────

def test_ingest_default_fetch_passes_arguments_and_honours_the_final_bar_cutoff(yahoo, monkeypatch):
    import datetime as dt

    import ingest_daily

    now_at = dt.datetime(2026, 11, 3, 18, 0, tzinfo=ingest_daily._ET)
    fetch = ingest_daily._default_fetch(now_at)
    kwargs = dict(start="2026-11-01", period=None, auto_adjust=False, actions=True)

    fetch("AAA", **kwargs)
    assert yahoo.calls == [("AAA", kwargs)]

    # Inside the TTL but written before the cutoff: refetched, never served.
    monkeypatch.setattr(ingest_daily, "_final_bar_cutoff",
                        lambda now: dt.datetime.now(tz=ingest_daily._ET) + dt.timedelta(hours=1))
    ingest_daily._default_fetch(now_at)("AAA", **kwargs)
    assert len(yahoo.calls) == 2

    # Written after the cutoff: a normal cache hit.
    monkeypatch.setattr(ingest_daily, "_final_bar_cutoff",
                        lambda now: dt.datetime.now(tz=ingest_daily._ET) - dt.timedelta(hours=1))
    ingest_daily._default_fetch(now_at)("AAA", **kwargs)
    assert len(yahoo.calls) == 2


def test_ingest_default_info_fetch(ticker_info):
    import ingest_daily

    assert ingest_daily._default_fetch_info("AAA") == {"sector": "Technology"}
    ticker_info.info = None
    assert ingest_daily._default_fetch_info("AAA") == {}
    ticker_info.error = OSError("down")
    assert ingest_daily._default_fetch_info("AAA") == {}


def test_backfill_store_default_fetch_asks_for_unadjusted_bars_with_actions(yahoo, monkeypatch):
    import backfill_store

    monkeypatch.setattr(backfill_store, "plan_backfill", lambda **kwargs: {
        "requested": 1, "already_covered": 0, "to_fetch": ["AAA"]})
    backfill_store.backfill(tickers=["AAA"], period="2y")

    assert yahoo.calls == [("AAA", {"period": "2y", "auto_adjust": False, "actions": True})]


# ── Scan: bars and company info ─────────────────────────────────────────────

def _discovery(config=None):
    import stock_discovery as sd

    obj = sd.StockDiscovery.__new__(sd.StockDiscovery)
    obj._price_cache = {}
    obj._info_cache = {}
    obj.config = config or {}
    return obj


def test_scorer_price_data_flattens_and_returns_none_when_empty(yahoo):
    from stock_scorer import StockScorer

    scorer = StockScorer.__new__(StockScorer)
    frame = scorer._fetch_price_data("AAA", period="3mo")

    assert yahoo.calls == [("AAA", {"period": "3mo", "progress": False, "auto_adjust": True})]
    assert frame["Close"].tolist() == [10.0, 11.0, 12.0, 13.0]

    yahoo.frame = pd.DataFrame()
    assert scorer._fetch_price_data("BBB", period="3mo") is None


def test_discovery_price_data(yahoo):
    frame = _discovery()._fetch_price_data("AAA", period="3mo")

    assert yahoo.calls == [("AAA", {"period": "3mo", "progress": False, "auto_adjust": True})]
    assert frame["Close"].tolist() == [10.0, 11.0, 12.0, 13.0]


def test_discovery_prewarm_asks_for_grouped_batches(yahoo, monkeypatch):
    columns = pd.MultiIndex.from_product([["AAA", "BBB"], ["Close"]])
    yahoo.frame = pd.DataFrame([[10.0, 20.0]] * 2, columns=columns, index=DATES[-2:])
    obj = _discovery()

    obj._prewarm_cache(["AAA", "BBB"], chunk_size=10, periods=("3mo",))

    assert yahoo.calls == [(["AAA", "BBB"], {"period": "3mo", "progress": False,
                                             "auto_adjust": True, "group_by": "ticker"})]
    assert obj._price_cache["AAA_3mo"]["Close"].tolist() == [10.0, 10.0]


def test_discovery_info_fetch_keeps_a_real_answer_and_not_an_empty_one(ticker_info):
    import stock_discovery as sd

    obj = _discovery()
    assert obj._get_stock_info("AAA") == {"sector": "Technology"}
    assert "AAA" in sd.StockDiscovery._disk_info_cache

    ticker_info.info = {}
    assert obj._get_stock_info("BBB") == {}
    assert "BBB" not in sd.StockDiscovery._disk_info_cache

    ticker_info.error = OSError("down")
    assert obj._get_stock_info("CCC") == {}
    assert ticker_info.symbols == ["AAA", "BBB", "CCC"]


def test_discovery_raw_info_fetch(ticker_info):
    obj = _discovery()

    assert obj._raw_info_fetch("AAA") == {"sector": "Technology"}
    ticker_info.info = None
    assert obj._raw_info_fetch("AAA") == {}
    ticker_info.error = OSError("down")
    assert obj._raw_info_fetch("AAA") == {}


def test_prewarm_info_for_tickers(ticker_info):
    import stock_discovery as sd

    assert sd.prewarm_info_for_tickers(["AAA"], config={}) == {"AAA": {"sector": "Technology"}}
    ticker_info.error = OSError("down")
    assert sd.prewarm_info_for_tickers(["AAA"], config={}) == {"AAA": {}}


# ── Analysis inputs: regime and macro ───────────────────────────────────────

def test_regime_benchmark_data(yahoo):
    import market_regime

    frame = market_regime.fetch_benchmark_data("^RUT", period="1y")

    assert yahoo.calls == [("^RUT", {"period": "1y", "progress": False, "auto_adjust": True})]
    assert frame["Close"].tolist() == [10.0, 11.0, 12.0, 13.0]

    yahoo.frame = pd.DataFrame()
    assert market_regime.fetch_benchmark_data("^GSPC", period="1y") is None


def test_macro_indicators_ask_for_five_days_of_each_symbol(yahoo):
    import macro_context

    snapshots = macro_context.get_indicator_snapshots()

    assert [call[0] for call in yahoo.calls] == [i["symbol"] for i in macro_context.INDICATORS]
    assert all(call[1] == {"period": "5d", "progress": False} for call in yahoo.calls)
    assert len(snapshots) == len(macro_context.INDICATORS)
