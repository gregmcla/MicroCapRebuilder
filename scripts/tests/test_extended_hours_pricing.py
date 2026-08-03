"""Fresh extended-hours pricing contract for simulated fills."""

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from data_freshness import execution_window, market_status
import portfolio_state
from portfolio_state import fetch_extended_hours_prices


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


@pytest.mark.parametrize(
    ("clock", "allowed"),
    [
        ("2026-07-29 06:59", False),
        ("2026-07-29 07:00", True),
        ("2026-07-29 09:29", True),
        ("2026-07-29 09:30", True),
        ("2026-07-29 19:59", True),
        ("2026-07-29 20:00", False),
        ("2026-08-01 10:00", False),
    ],
)
def test_execution_window_starts_premarket_at_seven(clock, allowed):
    when = datetime.strptime(clock, "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    assert execution_window(when)["allowed"] is allowed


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
