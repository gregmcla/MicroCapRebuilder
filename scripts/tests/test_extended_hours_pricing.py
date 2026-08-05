"""Fresh extended-hours pricing contract for simulated fills."""

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from data_freshness import execution_window, market_status
import portfolio_state
from portfolio_state import fetch_extended_hours_prices
from portfolio_state import fetch_last_observed_prices


ET = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    ("clock", "expected"),
    [
        ("2026-07-29 03:59", "CLOSED"),
        ("2026-07-29 04:00", "PRE_MARKET"),
        ("2026-07-29 09:29", "PRE_MARKET"),
        ("2026-07-29 09:30", "OPEN"),
        ("2026-07-29 15:59", "OPEN"),
        ("2026-07-29 16:00", "AFTER_HOURS"),
        ("2026-07-29 19:59", "AFTER_HOURS"),
        ("2026-07-29 20:00", "CLOSED"),
        ("2026-08-01 10:00", "WEEKEND"),
    ],
)
def test_market_status_distinguishes_extended_sessions(clock, expected):
    when = datetime.strptime(clock, "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    assert market_status(when) == expected


@pytest.mark.parametrize("clock", [
    "2026-07-29 03:59",
    "2026-07-29 06:59",
    "2026-07-29 09:30",
    "2026-07-29 19:59",
    "2026-07-29 20:00",
    "2026-08-01 10:00",
])
def test_human_execution_window_is_always_available(clock):
    when = datetime.strptime(clock, "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    assert execution_window(when)["allowed"] is True


def test_closed_window_advertises_last_observed_policy():
    when = datetime(2026, 8, 1, 10, 0, tzinfo=ET)
    window = execution_window(when)
    assert window["market_status"] == "WEEKEND"
    assert window["quote_policy"] == "last_observed_1m"
    assert "timestamp" in window["message"]


@pytest.mark.parametrize("clock", ["2026-07-29 08:00", "2026-07-29 18:00"])
def test_extended_window_advertises_fresh_then_observed_policy(clock):
    when = datetime.strptime(clock, "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    window = execution_window(when)
    assert window["quote_policy"] == "fresh_extended_then_last_observed_1m"
    assert "five minutes" in window["message"]
    assert "bounded one-minute observation" in window["message"]


def _frame(at: str, price: float, volume: int = 0) -> pd.DataFrame:
    index = pd.DatetimeIndex([pd.Timestamp(at, tz=ET)])
    columns = pd.MultiIndex.from_tuples([
        ("Close", "CBZ"), ("Volume", "CBZ"),
    ])
    return pd.DataFrame([[price, volume]], index=index, columns=columns)


def test_fresh_zero_volume_premarket_bar_is_accepted():
    now = datetime(2026, 7, 29, 8, 29, 11, tzinfo=ET)
    df = _frame("2026-07-29 08:29", 54.50, volume=0)
    with patch("yf_session.uncached_download", return_value=df) as download:
        prices, failures, times = fetch_extended_hours_prices(
            ["CBZ"], session_status="PRE_MARKET", now=now,
        )

    assert prices == {"CBZ": 54.50}
    assert failures == []
    assert times["CBZ"].startswith("2026-07-29T08:29:00")
    assert download.call_args.kwargs["interval"] == "1m"
    assert download.call_args.kwargs["prepost"] is True


def test_stale_extended_bar_is_rejected():
    now = datetime(2026, 7, 29, 8, 29, 11, tzinfo=ET)
    df = _frame("2026-07-29 08:20", 54.50)
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, times = fetch_extended_hours_prices(
            ["CBZ"], session_status="PRE_MARKET", now=now,
        )
    assert prices == {}
    assert failures == ["CBZ"]
    assert times == {}


def test_regular_session_bar_cannot_price_after_hours():
    now = datetime(2026, 7, 29, 16, 1, tzinfo=ET)
    df = _frame("2026-07-29 15:59", 54.50)
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, _ = fetch_extended_hours_prices(
            ["CBZ"], session_status="AFTER_HOURS", now=now,
        )
    assert prices == {}
    assert failures == ["CBZ"]


def test_weekend_execution_uses_the_last_observed_tradable_minute():
    now = datetime(2026, 8, 1, 10, 0, tzinfo=ET)  # Saturday
    df = _frame("2026-07-31 19:59", 54.75)
    with patch("yf_session.uncached_download", return_value=df) as download:
        prices, failures, times = fetch_last_observed_prices(["CBZ"], now=now)

    assert prices == {"CBZ": 54.75}
    assert failures == []
    assert times["CBZ"].startswith("2026-07-31T19:59:00")
    assert download.call_args.kwargs["period"] == "5d"
    assert download.call_args.kwargs["interval"] == "1m"
    assert download.call_args.kwargs["prepost"] is True


def test_last_observed_quote_older_than_seven_days_is_rejected():
    now = datetime(2026, 8, 10, 10, 0, tzinfo=ET)
    df = _frame("2026-07-31 19:59", 54.75)
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, times = fetch_last_observed_prices(["CBZ"], now=now)

    assert prices == {}
    assert failures == ["CBZ"]
    assert times == {}


def test_last_observed_skips_a_non_session_boundary_bar():
    now = datetime(2026, 8, 1, 10, 0, tzinfo=ET)
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-07-31 19:59", tz=ET),
        pd.Timestamp("2026-07-31 20:00", tz=ET),
    ])
    df = pd.DataFrame({"Close": [54.75, 1.0], "Volume": [100, 0]}, index=index)
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, times = fetch_last_observed_prices(["CBZ"], now=now)

    assert prices == {"CBZ": 54.75}
    assert failures == []
    assert times["CBZ"].startswith("2026-07-31T19:59:00")


def test_position_price_path_prefers_extended_quote_over_daily_close(monkeypatch):
    """Analyze/display must see $54.50, not CBZ's $46.70 daily close."""
    monkeypatch.setattr(portfolio_state, "_price_cache", {})
    monkeypatch.setattr(
        portfolio_state, "fetch_prices_batch",
        lambda tickers: ({"CBZ": 46.70}, [], {}, {}),
    )
    monkeypatch.setattr(
        portfolio_state, "fetch_extended_hours_prices",
        lambda tickers, **kwargs: (
            {"CBZ": 54.50}, [], {"CBZ": "2026-07-29T08:29:00-04:00"},
        ),
    )
    with patch("data_freshness.market_status", return_value="PRE_MARKET"), \
         patch("public_quotes.is_configured", return_value=False):
        prices, failures, baselines, _ = portfolio_state._fetch_current_prices(
            ["CBZ"], "quiet-strength", bypass_cache=True,
        )
    assert prices == {"CBZ": 54.50}
    assert failures == []
    assert baselines == {"CBZ": 46.70}


@pytest.mark.parametrize("status", ["OPEN", "CLOSED", "WEEKEND"])
def test_non_extended_status_never_fetches(status):
    with patch("yf_session.uncached_download") as download:
        prices, failures, times = fetch_extended_hours_prices(
            ["CBZ"], session_status=status,
        )
    assert prices == {}
    assert failures == ["CBZ"]
    assert times == {}
    download.assert_not_called()
