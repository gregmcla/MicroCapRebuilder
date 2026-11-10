#!/usr/bin/env python3
"""After the close, Yahoo's 5-day daily series leaves today's close blank.

Seen 2026-11-09 from 20:43 ET: all 47 holdings came back with a blank 11-09 close
in ``period="5d"`` while ``period="1d"`` returned the official close for every one.
The v49 guard turned each blank into a failed fetch, so an evening Update marked
nothing and pushed the whole fleet to "stale prices".

Pinned here: the batch fetch takes the newest close from the one-day series when
the five-day series left it blank, and only when that bar is the same session's,
after its open, and inside the bad-tick band. Anything else stays a failure, so a
holding is never marked at an older day's close. Also pinned: the plain statement
an Update reports in each session.
"""

import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio_state as ps  # noqa: E402
import price_layer  # noqa: E402
from update_positions import describe_price_update  # noqa: E402

TODAY = pd.Timestamp.today().normalize()
DAYS = pd.to_datetime([TODAY - pd.Timedelta(days=2), TODAY - pd.Timedelta(days=1), TODAY])


def _evening(hour=20, minute=43):
    return datetime(TODAY.year, TODAY.month, TODAY.day, hour, minute, tzinfo=ZoneInfo("America/New_York"))


def _multi(index, **closes):
    return pd.concat({"Close": pd.DataFrame(closes, index=index)}, axis=1)


def _yahoo(five_day, one_day):
    """yf.download stand-in that answers by period, recording each request."""
    calls = []

    def _download(tickers, **kwargs):
        calls.append((tickers, kwargs.get("period")))
        return {"5d": five_day, "1d": one_day}[kwargs.get("period")]

    return _download, calls


@pytest.fixture
def evening(monkeypatch):
    monkeypatch.setattr(price_layer, "_et_now", lambda: _evening())


def test_a_blank_newest_close_is_taken_from_the_one_day_series(evening):
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")], BBB=[5.17, 5.04, 4.92])
    one = _multi(DAYS[-1:], AAA=[27.50])
    download, calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, prev, today = ps.fetch_prices_batch(["AAA", "BBB"])
    assert prices == {"AAA": 27.50, "BBB": 4.92}
    assert failures == []
    assert prev["AAA"] == 27.08, "the prior session's close is the day-change baseline"
    assert today["AAA"] == 27.50
    assert calls[1] == (["AAA"], "1d"), "only the blank names are asked for again"


def test_no_second_request_when_nothing_is_blank(evening):
    five = _multi(DAYS, AAA=[29.13, 27.08, 26.95])
    download, calls = _yahoo(five, None)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, _prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {"AAA": 26.95} and failures == []
    assert [period for _t, period in calls] == ["5d"]


def test_a_one_day_bar_from_an_older_session_is_still_a_failure(evening):
    """The v49 rule holds: never mark a holding at an older day's close."""
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")])
    one = _multi(DAYS[1:2], AAA=[27.08])
    download, _calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, prev, today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"] and prev == {} and today == {}


def test_a_blank_one_day_bar_is_still_a_failure(evening):
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")])
    one = _multi(DAYS[-1:], AAA=[float("nan")])
    download, _calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, _prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"]


def test_an_empty_one_day_answer_is_still_a_failure(evening):
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")])
    download, _calls = _yahoo(five, pd.DataFrame())
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, _prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"]


def test_a_one_day_close_outside_the_bad_tick_band_is_dropped(evening):
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")])
    one = _multi(DAYS[-1:], AAA=[81.0])
    download, _calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, _prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"]


def test_before_the_open_the_one_day_series_is_not_asked(monkeypatch):
    """Before 09:30 a one-day bar for today could only hold a pre-market print."""
    monkeypatch.setattr(price_layer, "_et_now", lambda: _evening(7, 15))
    five = _multi(DAYS, AAA=[29.13, 27.08, float("nan")])
    one = _multi(DAYS[-1:], AAA=[27.50])
    download, calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, _prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {} and failures == ["AAA"]
    assert [period for _t, period in calls] == ["5d"]


def test_without_an_adjacent_prior_close_the_day_change_is_not_written(evening):
    five = _multi(DAYS, AAA=[29.13, float("nan"), float("nan")])
    one = _multi(DAYS[-1:], AAA=[27.50])
    download, _calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {"AAA": 27.50} and failures == []
    assert "AAA" not in prev


def test_a_single_ticker_frame_is_recovered_too(evening):
    five = pd.DataFrame({"Close": [29.13, 27.08, float("nan")]}, index=DAYS)
    one = pd.DataFrame({"Close": [27.50]}, index=DAYS[-1:])
    download, _calls = _yahoo(five, one)
    with patch.object(ps.yf, "download", side_effect=download):
        prices, failures, prev, _today = ps.fetch_prices_batch(["AAA"])
    assert prices == {"AAA": 27.50} and failures == [] and prev["AAA"] == 27.08


# ─── What the operator is told ───────────────────────────────────────────────

def test_closed_and_every_holding_at_todays_close():
    out = describe_price_update("CLOSED", ["KO", "PG"], {"KO": 96.03, "PG": 168.32}, [],
                                {"KO": 96.03, "PG": 168.32})
    assert out == {"session": "CLOSED", "message": "Market Closed. Prices Are Today's Close.",
                   "kept": []}


def test_weekend_prices_are_the_last_close():
    out = describe_price_update("WEEKEND", ["KO"], {"KO": 96.03}, [], {})
    assert out["message"] == "Market Closed. Prices Are The Last Close."


def test_a_holding_with_no_new_price_is_named_and_kept():
    out = describe_price_update("CLOSED", ["KO", "PG"], {"KO": 96.03}, ["PG"], {"KO": 96.03})
    assert out["kept"] == ["PG"]
    assert out["message"] == ("Market Closed. Prices Are Today's Close. "
                              "No New Price For PG. It Keeps Its Last Saved Price.")


def test_nothing_priced_says_only_what_was_kept():
    out = describe_price_update("CLOSED", ["KO", "PG"], {}, ["KO", "PG"], {})
    assert out["message"] == "No New Price For KO, PG. They Keep Their Last Saved Price."


def test_after_hours_without_fresh_trades_is_todays_close_not_a_failure():
    """16:01 on 2026-11-09: every holding priced at the close, none had a trade in five minutes."""
    out = describe_price_update("AFTER_HOURS", ["KO", "PG"], {"KO": 96.03, "PG": 168.32},
                                ["KO", "PG"], {"KO": 96.03, "PG": 168.32})
    assert out["message"] == "After Hours. Prices Are Today's Close." and out["kept"] == []


def test_after_hours_mix_counts_the_trades():
    out = describe_price_update("AFTER_HOURS", ["V", "KO", "PG"],
                                {"V": 422.56, "KO": 96.03, "PG": 168.32}, ["KO", "PG"],
                                {"V": 422.16, "KO": 96.03, "PG": 168.32})
    assert out["message"] == "After Hours. 1 Price Is An After-Hours Trade, The Rest Are Today's Close."


def test_after_hours_every_holding_traded():
    out = describe_price_update("AFTER_HOURS", ["V", "EBAY"], {"V": 422.56, "EBAY": 120.40}, [],
                                {"V": 422.16, "EBAY": 120.97})
    assert out["message"] == "After Hours. Prices Are After-Hours Trades."


def test_pre_market_mix():
    out = describe_price_update("PRE_MARKET", ["V", "KO", "PG"],
                                {"V": 423.10, "KO": 96.03, "PG": 168.32}, ["KO", "PG"], {})
    assert out["message"] == "Pre-Market. 1 Price Is A Pre-Market Trade, The Rest Are The Last Close."


def test_open_market():
    out = describe_price_update("OPEN", ["KO"], {"KO": 96.10}, [], {"KO": 96.10})
    assert out["message"] == "Market Open. Prices Are Live."
