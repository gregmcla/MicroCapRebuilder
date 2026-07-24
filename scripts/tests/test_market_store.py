import sys, datetime as dt
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import market_store as ms

def _bars(ticker, n, start_close=100.0):
    idx = pd.bdate_range("2026-01-02", periods=n)
    return pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": start_close, "high": start_close+1, "low": start_close-1,
        "close": start_close, "adj_close": start_close*0.99,
        "volume": 1_000_000, "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    })

def test_write_then_read_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    res = ms.write_bars(_bars("AAA", 10))
    assert res["rows"] == 10 and res["tickers"] == 1
    out = ms.read_bars(tickers=["AAA"])
    assert len(out) == 10 and set(out["ticker"]) == {"AAA"}

def test_read_bars_dict_shape_matches_scorer(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 80, start_close=50.0))
    d = ms.read_bars_dict(["AAA"], lookback_sessions=63)
    df = d["AAA"]
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(df) == 63                         # last 63 sessions
    assert abs(df["Close"].iloc[-1] - 50.0*0.99) < 1e-9   # Close == adj_close

def _bars_with_dividend(ticker, n, close=100.0, adj_close=99.0, high=110.0, low=90.0):
    """Bars where adj_close != close (a dividend-paying ticker) — the
    factor f = adj_close/close != 1.0, so a fix regression would show up
    as unscaled Open/High/Low."""
    idx = pd.bdate_range("2026-01-02", periods=n)
    return pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": close, "high": high, "low": low,
        "close": close, "adj_close": adj_close,
        "volume": 1_000_000, "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    })

def test_read_bars_dict_returns_fully_adjusted_ohlc(tmp_path, monkeypatch):
    """close=100, adj_close=99 -> factor 0.99; Open/High/Low must scale by
    the same factor as Close so the frame reproduces auto_adjust=True."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars_with_dividend("AAA", 5, close=100.0, adj_close=99.0,
                                       high=110.0, low=90.0))
    d = ms.read_bars_dict(["AAA"], lookback_sessions=5)
    df = d["AAA"]
    assert (abs(df["Close"] - 99.0) < 1e-9).all()
    assert (abs(df["Open"] - 99.0) < 1e-9).all()
    assert (abs(df["High"] - 108.9) < 1e-9).all()
    assert (abs(df["Low"] - 89.1) < 1e-9).all()
    assert (df["Volume"] == 1_000_000).all()

def test_read_bars_dict_no_dividend_leaves_ohlc_unchanged(tmp_path, monkeypatch):
    """adj_close == close -> factor 1.0 -> O/H/L come back equal to the
    stored raw values; proves the fix is a no-op for non-dividend tickers."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars_with_dividend("AAA", 5, close=100.0, adj_close=100.0,
                                       high=110.0, low=90.0))
    d = ms.read_bars_dict(["AAA"], lookback_sessions=5)
    df = d["AAA"]
    assert (abs(df["Open"] - 100.0) < 1e-9).all()
    assert (abs(df["High"] - 110.0) < 1e-9).all()
    assert (abs(df["Low"] - 90.0) < 1e-9).all()
    assert (abs(df["Close"] - 100.0) < 1e-9).all()

def test_read_bars_dict_guards_zero_close(tmp_path, monkeypatch):
    """A row with close == 0 must never produce inf/NaN in O/H/L — the
    adjustment factor falls back to 1.0 for that row instead of dividing
    by zero."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars_with_dividend("AAA", 3, close=0.0, adj_close=0.0,
                                       high=1.0, low=0.0))
    d = ms.read_bars_dict(["AAA"], lookback_sessions=3)
    df = d["AAA"]
    import numpy as np
    assert np.isfinite(df["Open"].to_numpy()).all()
    assert np.isfinite(df["High"].to_numpy()).all()
    assert np.isfinite(df["Low"].to_numpy()).all()
    assert np.isfinite(df["Close"].to_numpy()).all()

def test_upsert_is_last_write_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 5, start_close=10.0))
    newer = _bars("AAA", 5, start_close=20.0)
    newer["ingested_at"] = pd.Timestamp("2026-07-24T17:00:00")
    ms.write_bars(newer)
    out = ms.read_bars(tickers=["AAA"])
    assert len(out) == 5 and abs(out["close"].iloc[0] - 20.0) < 1e-9

def test_predicate_pushdown_filters_by_ticker_and_date(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(pd.concat([_bars("AAA", 20), _bars("BBB", 20)], ignore_index=True))
    out = ms.read_bars(tickers=["BBB"], start=dt.date(2026, 1, 15))
    assert set(out["ticker"]) == {"BBB"} and out["date"].min() >= dt.date(2026, 1, 15)

def _bars_from(ticker, start, n, start_close=100.0):
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": start_close, "high": start_close+1, "low": start_close-1,
        "close": start_close, "adj_close": start_close*0.99,
        "volume": 1_000_000, "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    })

def test_write_spans_multiple_year_partitions(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    df = _bars_from("AAA", "2025-12-26", 10)  # crosses the 2025->2026 year boundary
    assert set(pd.to_datetime(df["date"]).dt.year) == {2025, 2026}
    res = ms.write_bars(df)
    assert set(res["partitions"]) == {2025, 2026}
    bars_dir = tmp_path / "market_store" / "bars"
    assert (bars_dir / "year=2025").exists()
    assert (bars_dir / "year=2026").exists()
    out = ms.read_bars(tickers=["AAA"])
    assert len(out) == len(df)
    assert set(out["date"]) == set(df["date"])

def test_read_bars_dict_multiple_tickers(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(pd.concat([
        _bars("AAA", 20, start_close=10.0),
        _bars("BBB", 20, start_close=200.0),
    ], ignore_index=True))
    d = ms.read_bars_dict(["AAA", "BBB"], lookback_sessions=20)
    assert set(d.keys()) == {"AAA", "BBB"}
    for tkr in ("AAA", "BBB"):
        assert list(d[tkr].columns) == ["Open", "High", "Low", "Close", "Volume"]
        assert len(d[tkr]) == 20
    # No cross-contamination: each ticker's frame reflects only its own prices.
    assert abs(d["AAA"]["Close"].iloc[-1] - 10.0*0.99) < 1e-9
    assert abs(d["BBB"]["Close"].iloc[-1] - 200.0*0.99) < 1e-9

def test_read_bars_dict_pushes_down_start_date(tmp_path, monkeypatch):
    """C3 fix: read_bars_dict must not materialize the WHOLE stored history
    just to tail() it — it pushes a start-date predicate into read_bars() so
    only a generous window around the needed lookback is ever read. Seed far
    more history than the lookback and assert (a) the returned frame still
    has exactly lookback_sessions rows with the correct (most recent)
    values, unchanged from the pre-fix full-materialize behavior, and (b)
    the main (all-column) read_bars() call received a non-None start."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 800, start_close=42.0))   # far more than any real lookback

    captured_starts = []
    real_read_bars = ms.read_bars

    def spy_read_bars(*args, **kwargs):
        if kwargs.get("columns") is None:   # the main (all-column) read, not the metadata probe
            captured_starts.append(kwargs.get("start"))
        return real_read_bars(*args, **kwargs)

    monkeypatch.setattr(ms, "read_bars", spy_read_bars)

    d = ms.read_bars_dict(["AAA"], lookback_sessions=63)
    df = d["AAA"]

    assert len(df) == 63                                  # exactly the lookback, not all 800
    assert abs(df["Close"].iloc[-1] - 42.0 * 0.99) < 1e-9  # most-recent row still correct
    assert captured_starts and captured_starts[0] is not None, (
        "read_bars_dict must push a start= predicate into the main read_bars() call"
    )


def test_read_bars_dict_no_truncation_across_uneven_staleness(tmp_path, monkeypatch):
    """The pushdown anchors on the EARLIEST per-ticker last date in the
    batch, not the latest — so a stale ticker sharing a request with a
    fresher one must not get its own tail truncated."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # AAA: fresh, 100 bars starting 2026-01-02. BBB: same length but starts
    # (and ends) 40 sessions EARLIER — i.e. staler than AAA within the batch.
    fresh = _bars("AAA", 100, start_close=10.0)
    stale_idx = pd.bdate_range("2025-10-01", periods=100)
    stale = pd.DataFrame({
        "ticker": "BBB", "date": [d.date() for d in stale_idx],
        "open": 20.0, "high": 21.0, "low": 19.0,
        "close": 20.0, "adj_close": 20.0 * 0.99,
        "volume": 1_000_000, "dividend": 0.0, "split_factor": 1.0,
        "source": "yf", "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    })
    ms.write_bars(pd.concat([fresh, stale], ignore_index=True))

    d = ms.read_bars_dict(["AAA", "BBB"], lookback_sessions=63)
    assert len(d["AAA"]) == 63
    assert len(d["BBB"]) == 63, "the staler ticker's own tail must not be truncated"


def test_sessions_are_derived_from_data(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(pd.concat([_bars(f"T{i:02d}", 30) for i in range(20)], ignore_index=True))
    s = ms.sessions()
    assert len(s) == 30 and s == sorted(s)

def test_holes_finds_a_missing_session(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    full = pd.concat([_bars(f"T{i:02d}", 30) for i in range(20)], ignore_index=True)
    ms.write_bars(full)
    # AAA is missing its last 3 sessions.
    partial = _bars("AAA", 27)
    ms.write_bars(partial)
    import datetime as dt
    h = ms.holes(["AAA"], as_of=ms.sessions()[-1])
    assert len(h) == 3 and set(h["ticker"]) == {"AAA"}

def test_coverage_reports_span_and_age(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 40))
    c = ms.coverage(["AAA"])
    assert int(c.iloc[0]["n_bars"]) == 40

def test_coverage_reports_nonzero_last_date_age_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    full = pd.concat([_bars(f"T{i:02d}", 30) for i in range(20)], ignore_index=True)
    ms.write_bars(full)
    # AAA is missing its last 3 sessions relative to the store's newest session
    # (same scenario as test_holes_finds_a_missing_session, where the answer is 3).
    partial = _bars("AAA", 27)
    ms.write_bars(partial)
    c = ms.coverage(["AAA"])
    assert int(c.iloc[0]["last_date_age_sessions"]) == 3

def test_coverage_empty_tickers_returns_empty_not_full_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 10))
    c = ms.coverage([])
    assert c.empty
    assert list(c.columns) == ["ticker", "first_date", "last_date", "n_bars", "last_date_age_sessions"]

def test_holes_empty_tickers_returns_empty_not_full_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ms.write_bars(_bars("AAA", 10))
    h = ms.holes([], as_of=dt.date(2026, 1, 15))
    assert h.empty
    assert list(h.columns) == ["ticker", "date"]

def test_staleness_empty_store_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    st = ms.staleness()
    assert st == {"last_session": None, "age_sessions": 0}

def test_staleness_reflects_newest_session_age(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    import datetime as dt
    today = dt.date.today()
    # 5 business-day session calendar ending today.
    idx = pd.bdate_range(end=today, periods=5)
    df = pd.concat([_bars_from(f"T{i:02d}", idx[0].date(), 5) for i in range(20)], ignore_index=True)
    ms.write_bars(df)
    st = ms.staleness()
    assert st["last_session"] == idx[-1].date()
    assert st["age_sessions"] == 0

def test_staleness_reflects_nonzero_age_when_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    today = dt.date.today()
    # Store's newest session is several business days behind today (not today) —
    # hits the nonzero branch of staleness()'s age computation.
    last_session = pd.bdate_range(end=today, periods=8)[0].date()
    idx = pd.bdate_range(end=last_session, periods=5)
    df = pd.concat([_bars_from(f"T{i:02d}", idx[0].date(), 5) for i in range(20)], ignore_index=True)
    ms.write_bars(df)
    st = ms.staleness()
    assert st["last_session"] == last_session
    # Same business-day approximation the implementation uses.
    expected_age = len(pd.bdate_range(last_session, today)) - 1
    assert expected_age > 0
    assert st["age_sessions"] == expected_age
