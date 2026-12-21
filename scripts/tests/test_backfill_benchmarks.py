"""scripts/backfill_benchmarks.py: dry-run by default, writes only through the store seam."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

import backfill_benchmarks as bb
import ingest_daily as ing
import market_store as ms

NOW = dt.datetime(2026, 12, 21, 18, 0, tzinfo=ing._ET)


def _yf(start, periods, level=100.0, adj_factor=1.0):
    index = pd.bdate_range(start, periods=periods)
    close = pd.Series([level + i for i in range(periods)], index=index)
    return pd.DataFrame({
        "Open": close - 0.5, "High": close + 1, "Low": close - 1, "Close": close,
        "Adj Close": close * adj_factor, "Volume": 0, "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=index)


def _seed(symbol, start, periods, level=100.0, adj_factor=1.0):
    rows = ing._yf_to_store_rows(symbol, _yf(start, periods, level, adj_factor))
    ms.write_bars(rows)
    return rows


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MCR_INGEST_LOCKDIR", str(tmp_path / "ingest.lock"))

    def forbidden(*args, **kwargs):
        raise AssertionError("the backfill reached the network")

    monkeypatch.setattr(bb, "_default_fetch", forbidden)


def test_default_run_is_a_dry_run_that_fetches_and_writes_nothing(capsys):
    _seed("SPY", "2026-09-01", 20)
    before = ms.read_bars().copy()
    calls = []
    code = bb.main(["--symbols", "SPY", "^GSPC"], fetch=lambda *a, **k: calls.append(a))
    out = capsys.readouterr().out
    assert code == 0 and calls == []
    assert "DRY RUN" in out and "--apply" in out
    assert "SPY: 20 bars stored 2026-09-01..2026-09-28" in out
    assert "^GSPC: nothing stored; would fetch from 2026-07-31" in out
    pd.testing.assert_frame_equal(ms.read_bars().reset_index(drop=True), before.reset_index(drop=True))


def test_apply_seeds_a_missing_benchmark_from_the_since_date(capsys):
    calls = []

    def fetch(symbol, **kwargs):
        calls.append((symbol, kwargs))
        return _yf("2026-07-31", 100)

    code = bb.main(["--symbols", "^GSPC", "--apply"], fetch=fetch)
    assert code == 0
    symbol, kwargs = calls[0]
    assert symbol == "^GSPC"
    assert pd.Timestamp(kwargs["start"]) == pd.Timestamp("2026-07-31")
    assert kwargs["period"] is None and kwargs["auto_adjust"] is False
    stored = ms.read_bars(tickers=["^GSPC"])
    assert len(stored) == 100 and stored["date"].min() == dt.date(2026, 7, 31)
    assert "wrote 100 rows" in capsys.readouterr().out


def test_apply_refetches_a_stale_symbols_whole_stored_span_so_basis_stays_consistent():
    # SPY stored from before --since on an older adjusted basis; a dividend since
    # has shifted adj_close, so the whole stored span is rewritten, not just the tail.
    _seed("SPY", "2026-06-01", 40, adj_factor=0.99)
    calls = []

    def fetch(symbol, **kwargs):
        calls.append(kwargs)
        return _yf("2026-06-01", 120, adj_factor=0.98)

    assert bb.main(["--symbols", "SPY", "--apply"], fetch=fetch) == 0
    assert pd.Timestamp(calls[0]["start"]) == pd.Timestamp("2026-06-01")
    stored = ms.read_bars(tickers=["SPY"]).sort_values("date")
    assert len(stored) == 120
    assert (stored["adj_close"] / stored["close"]).round(4).eq(0.98).all()


def test_apply_refuses_a_fetch_that_disagrees_with_the_stored_tail(capsys):
    _seed("SPY", "2026-09-01", 20, level=100.0)
    before = ms.read_bars(tickers=["SPY"]).copy()
    # Same dates, one close off by +30%: a bad tick, not a rebase.
    bad = _yf("2026-09-01", 40, level=100.0)
    bad.iloc[19, bad.columns.get_loc("Close")] *= 1.3
    code = bb.main(["--symbols", "SPY", "--apply"], fetch=lambda s, **k: bad)
    assert code == 1
    assert "REFUSED" in capsys.readouterr().out
    pd.testing.assert_frame_equal(ms.read_bars(tickers=["SPY"]).reset_index(drop=True),
                                  before.reset_index(drop=True))


@pytest.mark.parametrize("fetched, reason", [
    (lambda: pd.DataFrame(), "no bars"),
    (lambda: _yf("2026-10-15", 10), "after the"),
])
def test_apply_refuses_empty_or_too_short_fetches_and_still_does_the_rest(fetched, reason, capsys):
    def fetch(symbol, **kwargs):
        return fetched() if symbol == "^BAD" else _yf("2026-07-31", 30)

    code = bb.main(["--symbols", "^BAD", "^GSPC", "--apply"], fetch=fetch)
    out = capsys.readouterr().out
    assert code == 1 and reason in out
    assert ms.read_bars(tickers=["^BAD"]).empty
    assert len(ms.read_bars(tickers=["^GSPC"])) == 30


def test_apply_refuses_to_run_while_the_nightly_ingest_holds_the_lock(capsys):
    with ing.ingest_lock():
        code = bb.main(["--symbols", "^GSPC", "--apply"],
                       fetch=lambda *a, **k: pytest.fail("fetched while locked"))
    assert code == 75
    assert ms.read_bars(tickers=["^GSPC"]).empty


def test_default_symbols_follow_the_nightly_ingest(monkeypatch):
    monkeypatch.setattr(ing, "benchmark_symbols", lambda: ["SPY", "^GSPC", "^RUT"])
    assert bb.default_symbols() == ["SPY", "^GSPC", "^RUT"]
