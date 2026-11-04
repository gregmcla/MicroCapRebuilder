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


# ── Live daily prices: the input to marks, stops and fills ──────────────────

@pytest.mark.parametrize("prior, close, priced", [
    (100.0, 200.0, True), (100.0, 200.01, False), (100.0, 50.0, True), (100.0, 49.99, False),
])
def test_daily_price_bad_tick_band_edges(yahoo, prior, close, priced):
    from portfolio_state import fetch_prices_batch

    yahoo.frame = _bars((prior, close))
    prices, failures, _, _ = fetch_prices_batch(["AAA"])

    assert yahoo.calls == [(["AAA"], {"period": "5d", "progress": False, "auto_adjust": True})]
    assert prices == ({"AAA": close} if priced else {})
    assert failures == ([] if priced else ["AAA"])


def test_daily_price_crash_sink_offers_only_a_plausible_fall(yahoo):
    from portfolio_state import fetch_prices_batch

    yahoo.frame = _bars((100.0, 40.0))
    sink: dict = {}
    assert fetch_prices_batch(["AAA"], crash_sink=sink)[0] == {}
    assert sink == {"AAA": (40.0, 100.0)}

    yahoo.frame = _bars((100.0, 50.0 / 2))  # lands on 1/4: an unadjusted split
    sink = {}
    assert fetch_prices_batch(["AAA"], crash_sink=sink)[0] == {}
    assert sink == {}


def test_daily_price_failures_partition_the_request(yahoo):
    from portfolio_state import fetch_prices_batch

    columns = pd.MultiIndex.from_product([["Close"], ["AAA", "BBB"]])
    yahoo.frame = pd.DataFrame([[10.0, 20.0], [11.0, None]], columns=columns, index=DATES[-2:])
    yahoo.frame.loc[DATES[-2], ("Close", "BBB")] = None

    prices, failures, _, _ = fetch_prices_batch(["AAA", "BBB"])

    assert prices == {"AAA": 11.0} and failures == ["BBB"]


def test_daily_price_outage_marks_everything_failed(yahoo):
    from portfolio_state import fetch_prices_batch

    yahoo.frame = pd.DataFrame()
    assert fetch_prices_batch(["AAA", "BBB"]) == ({}, ["AAA", "BBB"], {}, {})


def test_daily_price_refuses_a_frame_labelled_for_another_ticker(yahoo):
    from portfolio_state import fetch_prices_batch

    columns = pd.MultiIndex.from_product([["Close"], ["MNDY"]])
    yahoo.frame = pd.DataFrame([[10.0], [11.0]], columns=columns, index=DATES[-2:])

    assert fetch_prices_batch(["HUT"]) == ({}, ["HUT"], {}, {})


CFG = {"benchmark_symbol": "^GSPC"}


def test_benchmark_value_asks_the_guarded_path_for_the_index_only(yahoo):
    import portfolio_state as state

    yahoo.frame = _bars((7400.0, 7407.46))
    assert state.fetch_benchmark_value(CFG) == 7407.46
    assert yahoo.calls == [("^GSPC", {"period": "5d", "interval": "1d", "progress": False})]


@pytest.mark.parametrize("level, last_good, value", [
    (999.99, None, None),            # a stock price in the index column
    (1000.0, None, 1000.0),
    (7500.0, 6000.0, 7500.0),        # exactly +25%
    (7500.01, 6000.0, None),         # past the widest plausible session
    (4500.0, 6000.0, 4500.0),        # exactly -25%
    (float("nan"), None, None),
])
def test_benchmark_value_guards(yahoo, level, last_good, value):
    import portfolio_state as state

    yahoo.frame = _bars((level,))
    assert state.fetch_benchmark_value(CFG, last_good=last_good) == value


def test_benchmark_value_is_none_on_no_rows(yahoo):
    import portfolio_state as state

    yahoo.frame = pd.DataFrame()
    assert state.fetch_benchmark_value(CFG) is None


# ── State loader: Public.com only in session, cross-checked ─────────────────

@pytest.fixture
def state_prices(monkeypatch):
    """_fetch_current_prices with a fixed session and stubbed Yahoo and Public.com."""
    import data_freshness
    import portfolio_state as state
    import public_quotes

    knobs = SimpleNamespace(status="OPEN", public={}, configured=True, public_calls=[], yahoo=[])
    monkeypatch.setattr(state, "_price_cache", {})
    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: knobs.status)
    monkeypatch.setattr(public_quotes, "is_configured", lambda: knobs.configured)

    def fetch_public(tickers):
        knobs.public_calls.append(list(tickers))
        return dict(knobs.public), [t for t in tickers if t not in knobs.public]

    def fetch_yahoo(tickers, crash_sink=None):
        return dict(knobs.yahoo_prices), [t for t in tickers if t not in knobs.yahoo_prices], {}, {}

    monkeypatch.setattr(public_quotes, "fetch_live_quotes", fetch_public)
    monkeypatch.setattr(state, "fetch_prices_batch", fetch_yahoo)
    knobs.yahoo_prices = {}
    knobs.call = lambda tickers: state._fetch_current_prices(tickers, "p", bypass_cache=True)
    return knobs


@pytest.mark.parametrize("public, chosen", [
    (85.0, 85.0), (84.99, 100.0), (115.0, 115.0), (115.01, 100.0),
])
def test_state_mark_cross_source_band_edges(state_prices, public, chosen):
    state_prices.public = {"AAA": public}
    state_prices.yahoo_prices = {"AAA": 100.0}

    assert state_prices.call(["AAA"])[0] == {"AAA": chosen}


def test_state_drops_a_public_quote_with_no_yahoo_cross_check(state_prices):
    state_prices.public = {"AAA": 56.0}

    prices, failures, _, _ = state_prices.call(["AAA"])

    assert prices == {} and failures == ["AAA"]


@pytest.mark.parametrize("status", ["CLOSED", "WEEKEND"])
def test_state_never_asks_public_when_the_market_is_closed(state_prices, status):
    state_prices.status = status
    state_prices.public = {"AAA": 56.0}
    state_prices.yahoo_prices = {"AAA": 100.0}

    assert state_prices.call(["AAA"])[0] == {"AAA": 100.0}
    assert state_prices.public_calls == []


def test_state_skips_public_when_it_is_not_configured(state_prices):
    state_prices.configured = False
    state_prices.public = {"AAA": 101.0}
    state_prices.yahoo_prices = {"AAA": 100.0}

    assert state_prices.call(["AAA"])[0] == {"AAA": 100.0}
    assert state_prices.public_calls == []


def test_state_day_change_columns_are_kept_when_prev_close_is_missing():
    import portfolio_state as state

    row = {"ticker": "AAA", "shares": 10, "avg_cost_basis": 50.0, "current_price": 50.0,
           "market_value": 500.0, "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
           "stop_loss": 40.0, "take_profit": 80.0, "entry_date": "2026-01-01",
           "day_change": 7.0, "day_change_pct": 1.5,
           "regular_session_change": 7.0, "regular_session_change_pct": 1.5,
           "extended_hours_change": 0.0, "extended_hours_change_pct": 0.0, "price_high": 60.0}
    positions = pd.DataFrame([row])

    kept = state._update_positions_with_prices(positions, {"AAA": 55.0}, {}, {})
    assert kept.iloc[0]["day_change"] == 7.0 and kept.iloc[0]["regular_session_change_pct"] == 1.5

    written = state._update_positions_with_prices(positions, {"AAA": 55.0}, {"AAA": 50.0}, {})
    assert written.iloc[0]["day_change"] == 50.0
    assert written.iloc[0]["regular_session_change_pct"] == 10.0

    split = state._update_positions_with_prices(
        positions, {"AAA": 55.0}, {"AAA": 50.0}, {"AAA": 52.0})
    assert split.iloc[0]["regular_session_change"] == 20.0
    assert split.iloc[0]["extended_hours_change"] == 30.0

    from datetime import date

    positions.loc[0, "entry_date"] = date.today().isoformat()
    bought = state._update_positions_with_prices(positions, {"AAA": 55.0}, {}, {})
    assert bought.iloc[0]["day_change"] == 50.0
    assert bought.iloc[0]["extended_hours_change"] == 0.0


# ── Stop-loss step: optional exits read daily bars, never the store ─────────

def _risk_layer(threshold=0.30):
    from risk_layer import RiskLayer

    layer = RiskLayer.__new__(RiskLayer)
    layer.layer1_config = {"liquidity_drop_threshold": threshold}
    return layer


def _volume_bars(volumes, closes):
    index = pd.date_range("2026-08-01", periods=len(volumes), freq="B")
    return pd.DataFrame({"Close": closes, "Volume": volumes}, index=index)


def test_liquidity_exit_reads_three_months_of_daily_bars(yahoo):
    yahoo.frame = _volume_bars([1000] * 20 + [100] * 5, [100.0] * 25)

    sell = _risk_layer()._check_liquidity_drop("AAA", 100.0, 10)

    assert yahoo.calls == [("AAA", {"period": "3mo", "interval": "1d"})]
    assert sell.reason.startswith("LIQUIDITY DROP: 5d avg vol is 10% of 3mo baseline")


def test_momentum_fade_reads_three_months_of_daily_bars(yahoo):
    yahoo.frame = _volume_bars([1000] * 12,
                               [100, 101, 102, 103, 104, 105, 106, 107, 108, 100, 99, 98])

    sell = _risk_layer()._check_momentum_fade("AAA", 98.0, 10)

    assert yahoo.calls == [("AAA", {"period": "3mo", "interval": "1d"})]
    assert sell.reason.startswith("MOMENTUM FADE")


def test_optional_exits_propose_nothing_on_no_bars(yahoo):
    yahoo.frame = pd.DataFrame()

    assert _risk_layer()._check_liquidity_drop("AAA", 100.0, 10) is None
    assert _risk_layer()._check_momentum_fade("BBB", 100.0, 10) is None


# ── Fill facts: the BUY row's Yahoo lookups ─────────────────────────────────

def test_buy_facts_keep_a_real_answer_and_blank_a_failed_one(ticker_info, monkeypatch):
    import entry_signals

    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    assert entry_signals.fetch_buy_facts(["aaa"], deadline_s=2.0).info == {"AAA": {"sector": "Technology"}}
    assert ticker_info.symbols == ["AAA"]

    ticker_info.info = {}
    assert entry_signals.fetch_buy_facts(["AAA"], deadline_s=2.0).info == {}

    ticker_info.error = OSError("down")
    assert entry_signals.fetch_buy_facts(["AAA"], deadline_s=2.0).info == {}
