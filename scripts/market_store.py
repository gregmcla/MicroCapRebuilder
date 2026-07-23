#!/usr/bin/env python3
"""Local Parquet bar store. Pure storage — never touches the network."""
import os
from pathlib import Path
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

SCAN_PERIODS = frozenset({"3mo", "6mo", "1y", "2y"})
_SESSIONS = {"3mo": 63, "6mo": 126, "1y": 252, "2y": 504}
_COLS = ["ticker", "date", "open", "high", "low", "close", "adj_close",
         "volume", "dividend", "split_factor", "source", "ingested_at"]

def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))

def store_dir() -> Path:
    return _data_dir() / "market_store"

def _bars_dir() -> Path:
    return store_dir() / "bars"

def period_to_sessions(period: str) -> int:
    return _SESSIONS.get(period, 63)

def write_bars(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return {"rows": 0, "tickers": 0, "partitions": []}
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["year"] = pd.to_datetime(df["date"]).dt.year
    parts = []
    for year, chunk in df.groupby("year"):
        pdir = _bars_dir() / f"year={year}"
        pdir.mkdir(parents=True, exist_ok=True)
        target = pdir / "part-0.parquet"
        combined = chunk[_COLS]
        if target.exists():
            prior = pd.read_parquet(target)
            combined = pd.concat([prior, chunk[_COLS]], ignore_index=True)
        combined = (combined.sort_values("ingested_at")
                    .drop_duplicates(["ticker", "date"], keep="last")
                    .sort_values(["ticker", "date"]))
        tmp = pdir / "part-0.parquet.tmp"
        pq.write_table(pa.Table.from_pandas(combined[_COLS], preserve_index=False),
                       tmp, compression="zstd", compression_level=3,
                       use_dictionary=["ticker"])
        os.replace(tmp, target)
        parts.append(int(year))
    return {"rows": len(df), "tickers": df["ticker"].nunique(), "partitions": parts}

def read_bars(tickers=None, start=None, end=None, columns=None) -> pd.DataFrame:
    if not _bars_dir().exists():
        return pd.DataFrame(columns=_COLS)
    dataset = ds.dataset(_bars_dir(), format="parquet", partitioning="hive")
    filt = None
    if tickers:
        filt = ds.field("ticker").isin(list(tickers))
    if start:
        f = ds.field("date") >= pd.Timestamp(start).date()
        filt = f if filt is None else (filt & f)
    if end:
        f = ds.field("date") <= pd.Timestamp(end).date()
        filt = f if filt is None else (filt & f)
    tbl = dataset.to_table(filter=filt, columns=columns)
    out = tbl.to_pandas()
    drop = [c for c in ("year",) if c in out.columns]
    return out.drop(columns=drop) if drop else out

def read_bars_dict(tickers, lookback_sessions: int) -> dict:
    raw = read_bars(tickers=tickers)
    out = {}
    if raw.empty:
        return out
    raw = raw.sort_values("date")
    for tkr, g in raw.groupby("ticker"):
        g = g.tail(lookback_sessions)
        w = pd.DataFrame({
            "Open": g["open"].values, "High": g["high"].values,
            "Low": g["low"].values, "Close": g["adj_close"].values,
            "Volume": g["volume"].values,
        }, index=pd.DatetimeIndex(pd.to_datetime(g["date"])))
        out[str(tkr)] = w
    return out
