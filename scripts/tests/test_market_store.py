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
