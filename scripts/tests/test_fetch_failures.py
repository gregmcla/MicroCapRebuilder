#!/usr/bin/env python3
"""Regression tests for the empty-failures cascade (audit 0.2 / E1, E1a).

`fetch_prices_batch` only appended to `failures` inside `if not df.empty:`.
On a total fetch failure — a 429, a timeout, or an empty frame — it returned
`({}, [], {}, {})`: zero prices AND zero failures. Downstream code reads an
empty `failures` list as "everything fetched fine," so:

  - the stale-price tracker clears on the cycle data goes dark (E1a), and
  - the Layer-1 stop check falls back to the stale CSV price (E1b).

The invariant these tests pin: every requested ticker that was NOT successfully
priced must appear in `failures`. `prices` and `failures` together must cover
the full request, with no overlap.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio_state as ps  # noqa: E402


TICKERS = ["AAA", "BBB", "CCC"]


def _assert_partition(prices, failures, requested):
    """prices ∪ failures == requested, and they are disjoint."""
    priced = set(prices)
    failed = set(failures)
    assert priced | failed == set(requested), (
        f"tickers unaccounted for: {set(requested) - (priced | failed)}"
    )
    assert priced & failed == set(), f"ticker both priced and failed: {priced & failed}"


def test_download_raises_marks_all_as_failures():
    """A batch download that raises must report every ticker as failed, not []."""
    def _boom(*a, **k):
        raise RuntimeError("429 Too Many Requests")
    with patch.object(ps.yf, "download", side_effect=_boom):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert prices == {}
    assert set(failures) == set(TICKERS), f"expected all failed, got {failures}"
    _assert_partition(prices, failures, TICKERS)


def test_empty_frame_marks_all_as_failures():
    """An empty DataFrame (the throttled-batch case) must fail all tickers."""
    with patch.object(ps.yf, "download", return_value=pd.DataFrame()):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert prices == {}
    assert set(failures) == set(TICKERS), f"expected all failed, got {failures}"
    _assert_partition(prices, failures, TICKERS)


def test_partial_frame_fails_only_the_missing_ticker():
    """A frame with 2 of 3 tickers must fail exactly the third."""
    idx = pd.to_datetime([pd.Timestamp.today().normalize() - pd.Timedelta(days=1),
                          pd.Timestamp.today().normalize()])
    close = pd.DataFrame({"AAA": [10.0, 10.5], "BBB": [20.0, 20.4]}, index=idx)
    df = pd.concat({"Close": close}, axis=1)
    with patch.object(ps.yf, "download", return_value=df):
        prices, failures, prev, today = ps.fetch_prices_batch(list(TICKERS))
    assert "CCC" in failures
    assert "AAA" in prices and "BBB" in prices
    _assert_partition(prices, failures, TICKERS)


def test_update_stale_tracker_survives_a_total_outage(tmp_path, monkeypatch):
    """E1a: a total-batch failure must NOT clear an accumulated stale tracker."""
    monkeypatch.setattr(ps, "_get_stale_tracker_file",
                        lambda portfolio_id="": tmp_path / "stale.json")
    # 3 prior days of real per-ticker failures build a tracker.
    for _ in range(3):
        ps.update_stale_tracker(list(TICKERS), [], portfolio_id="x")
    tracker = ps._load_stale_tracker("x")
    assert tracker == {"AAA": 3, "BBB": 3, "CCC": 3}, tracker

    # A total outage: fetch returns all-failures (post-fix), so the load path's
    # `successful` list is empty and nothing is popped.
    failures = list(TICKERS)
    successful = [t for t in TICKERS if t not in failures]  # == [] post-fix
    alerts = ps.update_stale_tracker(failures, successful, portfolio_id="x")
    assert ps._load_stale_tracker("x") == {"AAA": 4, "BBB": 4, "CCC": 4}
    assert set(alerts) == set(TICKERS)
