import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backfill_store as bf
import market_store as ms


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    """Backoff math is exercised for real (via `_backoff_seconds`), but tests
    must never actually block on it — stub `time.sleep` in this module only."""
    monkeypatch.setattr(bf.time, "sleep", lambda s: None)


def _yf_frame(n, start=100.0):
    idx = pd.bdate_range("2026-01-01", periods=n)
    return pd.DataFrame({
        "Open": start, "High": start + 1, "Low": start - 1, "Close": start,
        "Adj Close": start * 0.99, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=idx)


def _seed_store(ticker: str, n_bars: int, start_date="2024-01-01"):
    """Write `n_bars` rows for `ticker` directly into the store, bypassing
    any fetch — used to simulate a ticker that is already adequately covered."""
    idx = pd.bdate_range(start_date, periods=n_bars)
    df = pd.DataFrame({
        "ticker": ticker,
        "date": [d.date() for d in idx],
        "open": 10.0, "high": 10.5, "low": 9.5, "close": 10.0, "adj_close": 10.0,
        "volume": 1_000_000, "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp.now(),
    })
    ms.write_bars(df)


# ─── (a) already-covered tickers are skipped — fetch never called for them ──

def test_skips_already_covered_tickers(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_store("AAA", 504)  # full 2y worth of sessions -- already covered

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA", "BBB"], fetch=fetch)

    assert calls == ["BBB"]                  # AAA never fetched
    assert summary["already_covered"] == 1
    assert summary["backfilled"] == 1
    assert summary["failed"] == 0
    assert summary["requested"] == 2
    assert len(ms.read_bars(tickers=["BBB"])) == 10


def test_partially_covered_ticker_still_needs_backfill(tmp_path, monkeypatch):
    """A ticker below the 80% coverage threshold is NOT considered done."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_store("AAA", 50)  # far below 504*0.8 for the default 2y period

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA"], fetch=fetch)
    assert calls == ["AAA"]
    assert summary["already_covered"] == 0
    assert summary["backfilled"] == 1


# ─── (b) --limit bounds how many tickers are fetched this run ──────────────

def test_limit_bounds_number_fetched(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    universe = [f"T{i:02d}" for i in range(5)]

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return _yf_frame(10)

    summary = bf.backfill(tickers=universe, limit=2, fetch=fetch)

    assert len(calls) == 2
    assert summary["backfilled"] == 2
    assert summary["requested"] == 5
    assert summary["already_covered"] == 0


def test_limit_larger_than_need_backfill_fetches_all(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    universe = ["AAA", "BBB"]
    fetch = lambda t, **k: _yf_frame(10)
    summary = bf.backfill(tickers=universe, limit=100, fetch=fetch)
    assert summary["backfilled"] == 2


# ─── (c) one ticker's fetch failure never aborts the run ───────────────────

def test_per_ticker_failure_is_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    def fetch(t, **k):
        if t == "BBB":
            raise RuntimeError("throttled")
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA", "BBB", "CCC"], fetch=fetch)

    assert summary["backfilled"] == 2
    assert summary["failed"] == 1
    assert len(ms.read_bars(tickers=["AAA"])) == 10
    assert len(ms.read_bars(tickers=["CCC"])) == 10
    assert ms.read_bars(tickers=["BBB"]).empty


def test_empty_fetch_response_is_isolated_not_fatal(tmp_path, monkeypatch):
    """A ticker whose fetch returns an empty/None frame (delisted, no data)
    counts as failed, never as a crash, and never blocks the rest."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    def fetch(t, **k):
        if t == "BBB":
            return pd.DataFrame()
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA", "BBB", "CCC"], fetch=fetch)
    assert summary["backfilled"] == 2
    assert summary["failed"] == 1


# ─── (d) --dry-run makes zero fetch calls ───────────────────────────────────

def test_dry_run_makes_zero_fetch_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_store("AAA", 504)

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA", "BBB", "CCC"], dry_run=True, fetch=fetch)

    assert calls == []                      # zero fetches, period.
    assert summary["backfilled"] == 0
    assert summary["failed"] == 0
    assert summary["requested"] == 3
    assert summary["already_covered"] == 1
    # nothing written either
    assert ms.read_bars(tickers=["BBB", "CCC"]).empty


def test_plan_backfill_reports_budget_and_never_calls_fetch(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_store("AAA", 504)
    plan = bf.plan_backfill(tickers=["AAA", "BBB", "CCC"], limit=1)
    assert plan["requested"] == 3
    assert plan["already_covered"] == 1
    assert plan["need_backfill"] == 2
    assert plan["estimated_request_budget"] == 1   # bounded by limit
    assert plan["to_fetch"] == ["BBB"]


# ─── Circuit breaker: repeated throttling stops the run early ──────────────

def test_circuit_breaker_stops_after_consecutive_failures(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(bf, "CIRCUIT_BREAK_AFTER", 2)

    universe = [f"T{i:02d}" for i in range(5)]

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return pd.DataFrame()   # every attempt "throttled" (empty response)

    summary = bf.backfill(tickers=universe, fetch=fetch)

    assert summary["throttled_stop"] is True
    assert len(calls) == 2                 # stopped after 2 consecutive bad attempts
    assert summary["failed"] == 2
    assert summary["backfilled"] == 0


def test_circuit_breaker_resets_on_success(tmp_path, monkeypatch):
    """A success in between bad attempts resets the consecutive counter, so
    the breaker only trips on a genuinely CONSECUTIVE streak."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(bf, "CIRCUIT_BREAK_AFTER", 2)

    universe = ["AAA", "BBB", "CCC", "DDD"]

    def fetch(t, **k):
        if t == "BBB":
            return pd.DataFrame()   # one bad attempt, then a good one resets it
        return _yf_frame(10)

    summary = bf.backfill(tickers=universe, fetch=fetch)

    assert summary["throttled_stop"] is False
    assert summary["backfilled"] == 3
    assert summary["failed"] == 1


# ─── Progress is checkpointed, not held until one final write ──────────────

def test_progress_is_flushed_periodically_not_only_at_the_end(tmp_path, monkeypatch):
    """A crash mid-run must only cost the batch in flight, not the whole run.
    Proven here by spying on `ms.write_bars` and asserting it fires more than
    once for a run whose successful-ticker count exceeds the batch size."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(bf, "_WRITE_BATCH_SIZE", 2)

    write_calls = []
    real_write_bars = ms.write_bars
    def spy_write_bars(df):
        write_calls.append(len(df))
        return real_write_bars(df)
    monkeypatch.setattr(bf.ms, "write_bars", spy_write_bars)

    universe = [f"T{i:02d}" for i in range(5)]
    fetch = lambda t, **k: _yf_frame(10)

    summary = bf.backfill(tickers=universe, fetch=fetch)

    assert summary["backfilled"] == 5
    assert len(write_calls) == 3          # flush at 2, flush at 2, final remainder of 1
    assert write_calls == [20, 20, 10]    # 2 tickers*10 rows, 2*10, then 1*10
    # and the data really is durable, not just "returned"
    for t in universe:
        assert len(ms.read_bars(tickers=[t])) == 10


# ─── --portfolio scopes to one desk's universe ──────────────────────────────

def test_portfolio_scoping_unions_scan_and_held(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(bf, "get_todays_scan_universe", lambda pid: ["aaa", "bbb"])
    monkeypatch.setattr(bf, "_held_tickers", lambda pid: ["ZZZ"])  # ingest_daily's real
                                                                    # _held_tickers already
                                                                    # upper-cases its output

    universe = bf._resolve_universe(portfolio="max")
    assert universe == ["AAA", "BBB", "ZZZ"]


def test_backfill_with_no_tickers_needed_is_a_noop(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_store("AAA", 504)

    calls = []
    def fetch(t, **k):
        calls.append(t)
        return _yf_frame(10)

    summary = bf.backfill(tickers=["AAA"], fetch=fetch)
    assert calls == []
    assert summary == {
        "requested": 1, "already_covered": 1,
        "backfilled": 0, "failed": 0, "throttled_stop": False,
    }
