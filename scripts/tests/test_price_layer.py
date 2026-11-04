#!/usr/bin/env python3
"""The fetch layer keeps the guards of the paths it wraps."""

from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

import price_layer


def _flat(close=10.0):
    return pd.DataFrame({"Close": [close, close]},
                        index=pd.to_datetime(["2026-11-02", "2026-11-03"]))


def _labelled(ticker, close=10.0):
    columns = pd.MultiIndex.from_product([["Close"], [ticker]])
    return pd.DataFrame([[close], [close]], columns=columns,
                        index=pd.to_datetime(["2026-11-02", "2026-11-03"]))


def test_daily_bars_caches_a_real_answer():
    with patch("yfinance.download", return_value=_flat()) as download:
        first = price_layer.daily_bars("AAA", period="3mo", progress=False)
        second = price_layer.daily_bars("AAA", period="3mo", progress=False)
    assert download.call_count == 1
    pd.testing.assert_frame_equal(first, second)


def test_daily_bars_never_caches_an_empty_result():
    with patch("yfinance.download", return_value=pd.DataFrame()) as download:
        assert price_layer.daily_bars("AAA", period="3mo").empty
        assert price_layer.daily_bars("AAA", period="3mo").empty
    assert download.call_count == 2


def test_daily_bars_discards_another_tickers_frame_and_does_not_cache_it():
    with patch("yfinance.download", return_value=_labelled("MNDY")):
        assert price_layer.daily_bars("HUT", period="3mo").empty
    with patch("yfinance.download", return_value=_labelled("HUT")) as download:
        assert not price_layer.daily_bars("HUT", period="3mo").empty
    assert download.call_count == 1


def test_daily_bars_refuses_the_bar_store():
    with pytest.raises(TypeError, match="scan-only"):
        price_layer.daily_bars("AAA", period="3mo", allow_store=True)


def test_daily_bars_keeps_the_final_bar_cutoff():
    with patch("yf_session.cached_download", return_value=_flat()) as cached:
        price_layer.daily_bars("AAA", period=None, not_before=123.0, start="2026-01-01")
    cached.assert_called_once_with("AAA", period=None, not_before=123.0, start="2026-01-01")


def test_interval_bars_sends_the_interval_to_yahoo():
    with patch("yfinance.download", return_value=_flat()) as download:
        price_layer.interval_bars("AAA", period="1d", interval="5m", progress=False)
    assert download.call_args.args == ("AAA",)
    assert download.call_args.kwargs["period"] == "1d"
    assert download.call_args.kwargs["interval"] == "5m"


def test_live_bars_never_uses_the_cache():
    with patch("yfinance.download", return_value=_flat()) as download:
        price_layer.live_bars("AAA", period="5d", timeout_s=60, progress=False)
        price_layer.live_bars("AAA", period="5d", timeout_s=60, progress=False)
    assert download.call_count == 2


def test_live_bars_discards_another_tickers_frame():
    with patch("yfinance.download", return_value=_labelled("MNDY")):
        assert price_layer.live_bars("HUT", period="5d").empty


@pytest.mark.parametrize("status", ["PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND", ""])
def test_live_quotes_skip_public_outside_the_regular_session(status):
    with patch("public_quotes.fetch_live_quotes") as fetch:
        assert price_layer.live_quotes(["AAA", "BBB"], session_status=status) == ({}, ["AAA", "BBB"])
    fetch.assert_not_called()


def test_live_quotes_ask_public_in_the_regular_session():
    with patch("public_quotes.fetch_live_quotes", return_value=({"AAA": 1.0}, ["BBB"])) as fetch:
        result = price_layer.live_quotes(["AAA", "BBB"], session_status="OPEN")
    assert result == ({"AAA": 1.0}, ["BBB"])
    fetch.assert_called_once_with(["AAA", "BBB"])


@pytest.mark.parametrize("configured, status, available", [
    (True, "OPEN", True), (False, "OPEN", False), (True, "CLOSED", False), (False, "CLOSED", False),
])
def test_live_quotes_available(configured, status, available):
    with patch("public_quotes.is_configured", return_value=configured):
        assert price_layer.live_quotes_available(status) is available


def test_company_info_is_the_raw_yahoo_dict_and_raises_what_yahoo_raises():
    with patch("yfinance.Ticker", return_value=SimpleNamespace(info={"sector": "Tech"})) as ticker:
        assert price_layer.company_info("AAA") == {"sector": "Tech"}
    ticker.assert_called_once_with("AAA")
    with patch("yfinance.Ticker", side_effect=OSError("down")):
        with pytest.raises(OSError):
            price_layer.company_info("AAA")


def test_index_history_asks_the_ticker_api():
    frame = _flat()
    history = SimpleNamespace(history=lambda period: frame if period == "1mo" else None)
    with patch("yfinance.Ticker", return_value=history) as ticker:
        assert price_layer.index_history("^GSPC", "1mo") is frame
    ticker.assert_called_once_with("^GSPC")


@pytest.mark.parametrize("prev_close, today_close, expected", [
    (None, None, None),
    (None, 52.0, None),
    (0.0, 52.0, None),
    (50.0, None, (50.0, 10.0, 0.0, 0.0)),
    (50.0, 0.0, (50.0, 10.0, 0.0, 0.0)),
    (50.0, 52.0, (20.0, 4.0, 30.0, pytest.approx(5.769230769))),
])
def test_session_change_writes_nothing_without_a_prior_close(prev_close, today_close, expected):
    assert price_layer.session_change(55.0, prev_close, today_close, 10) == expected
