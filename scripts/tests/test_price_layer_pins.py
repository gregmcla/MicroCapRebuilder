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
