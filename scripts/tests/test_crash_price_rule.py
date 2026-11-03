"""Review phase 6: the crash rule behind the crash-day protective-sell switch.

The daily fetch throws out any move to half the prior close or less. With the
desk switch on, such a fall is kept for a held position only when it looks
like a real fall and a second source (Public.com) quotes the same price.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import portfolio_state  # noqa: E402
from portfolio_config import ConfigContractError, migrate_config_document  # noqa: E402
from portfolio_state import (  # noqa: E402
    crash_move_is_plausible,
    crash_quote_confirmed,
    fetch_prices_batch,
    protective_sells_on_crash_days,
)


@pytest.mark.parametrize("ratio, plausible", [
    (0.40, True),    # a real 60% fall
    (0.12, True),    # an 88% fall: bankruptcies do this
    (0.65, True),
    (0.04, False),   # more than 95%: treated as a broken quote
    (0.50, False),   # exactly 1/2, 1/3, 1/4, 1/5, 1/10: unadjusted split shape
    (1 / 3, False),
    (0.252, False),
    (0.20, False),
    (0.101, False),
    (1.0, False),    # not a fall
    (2.5, False),    # up-moves never use this rule
    (float("nan"), False),
])
def test_crash_move_is_plausible(ratio, plausible):
    assert crash_move_is_plausible(ratio) is plausible


@pytest.mark.parametrize("price, second, confirmed", [
    (120.0, 120.0, True),
    (120.0, 125.9, True),    # within 5%
    (120.0, 127.0, False),
    (120.0, 290.0, False),   # a stale second source
    (120.0, None, False),
    (120.0, 0.0, False),
    (None, 120.0, False),
])
def test_crash_quote_confirmed(price, second, confirmed):
    assert crash_quote_confirmed(price, second) is confirmed


def _bars(closes: dict) -> pd.DataFrame:
    index = pd.to_datetime(["2026-11-02", "2026-11-03"])
    frame = pd.DataFrame({t: v for t, v in closes.items()}, index=index)
    frame.columns = pd.MultiIndex.from_product([["Close"], frame.columns])
    return frame


def test_fetch_without_a_sink_drops_the_crash_exactly_as_before():
    df = _bars({"AAA": [300.0, 120.0], "BBB": [50.0, 51.0]})
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, prev, _ = fetch_prices_batch(["AAA", "BBB"])
    assert prices == {"BBB": 51.0}
    assert failures == ["AAA"]
    assert "AAA" not in prev


def test_fetch_with_a_sink_still_fails_the_ticker_but_records_the_fall():
    df = _bars({"AAA": [300.0, 120.0], "BBB": [50.0, 51.0], "CCC": [30.0, 10.0]})
    sink: dict = {}
    with patch("yf_session.uncached_download", return_value=df):
        prices, failures, _, _ = fetch_prices_batch(["AAA", "BBB", "CCC"], crash_sink=sink)
    assert prices == {"BBB": 51.0}
    assert set(failures) == {"AAA", "CCC"}
    assert sink == {"AAA": (120.0, 300.0)}  # CCC is exactly 1/3: split-shaped


def _refresh(monkeypatch, *, public: dict, crash_protection: bool):
    monkeypatch.setattr(portfolio_state, "_price_cache", {})
    df = _bars({"AAA": [300.0, 120.0], "BBB": [50.0, 51.0]})
    with patch("public_quotes.is_configured", return_value=True), \
         patch("public_quotes.fetch_live_quotes", return_value=(public, [])), \
         patch("data_freshness.market_status", return_value="OPEN"), \
         patch("yf_session.uncached_download", return_value=df):
        return portfolio_state._fetch_current_prices(
            ["AAA", "BBB"], "_test_crash", bypass_cache=True,
            crash_protection=crash_protection,
        )


def test_state_refresh_off_keeps_the_old_price(monkeypatch):
    prices, failures, _, _ = _refresh(
        monkeypatch, public={"AAA": 120.5, "BBB": 51.0}, crash_protection=False,
    )
    assert "AAA" not in prices
    assert "AAA" in failures


def test_state_refresh_on_accepts_a_confirmed_crash(monkeypatch):
    prices, failures, prev, _ = _refresh(
        monkeypatch, public={"AAA": 120.5, "BBB": 51.0}, crash_protection=True,
    )
    assert prices["AAA"] == 120.5
    assert prev["AAA"] == 300.0
    assert "AAA" not in failures


def test_state_refresh_on_rejects_an_unconfirmed_crash(monkeypatch):
    prices, failures, _, _ = _refresh(
        monkeypatch, public={"AAA": 295.0, "BBB": 51.0}, crash_protection=True,
    )
    assert "AAA" not in prices
    assert "AAA" in failures


def test_state_refresh_closed_market_has_no_second_source(monkeypatch):
    monkeypatch.setattr(portfolio_state, "_price_cache", {})
    df = _bars({"AAA": [300.0, 120.0]})
    with patch("public_quotes.is_configured", return_value=True), \
         patch("data_freshness.market_status", return_value="CLOSED"), \
         patch("yf_session.uncached_download", return_value=df):
        prices, failures, _, _ = portfolio_state._fetch_current_prices(
            ["AAA"], "_test_crash", bypass_cache=True, crash_protection=True,
        )
    assert prices == {}
    assert failures == ["AAA"]


def _config(**execution):
    return migrate_config_document({
        "starting_capital": 1_000.0, "ai_driven": True,
        "execution": execution,
    })


def test_switch_reads_off_when_missing_or_false():
    assert protective_sells_on_crash_days({}) is False
    assert protective_sells_on_crash_days(_config()) is False
    assert protective_sells_on_crash_days(_config(protective_sells_on_crash_days=False)) is False
    assert protective_sells_on_crash_days(_config(protective_sells_on_crash_days=True)) is True


@pytest.mark.parametrize("key", [
    "protective_sells_on_crash_days", "protective_sells_skip_drift_guard",
])
def test_switch_values_must_be_booleans(key):
    with pytest.raises(ConfigContractError, match=f"execution.{key} must be true or false"):
        _config(**{key: "true"})


def test_execution_block_must_be_an_object():
    with pytest.raises(ConfigContractError, match="execution must be an object"):
        migrate_config_document({"starting_capital": 1_000.0, "execution": True})
