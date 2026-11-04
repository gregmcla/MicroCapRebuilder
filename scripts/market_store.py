#!/usr/bin/env python3
"""Local Parquet bar store. Pure storage — never touches the network."""
import bisect
import datetime as dt
import logging
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Optional
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

try:
    import fcntl
    _HAS_FCNTL = True
except ImportError:
    fcntl = None
    _HAS_FCNTL = False

logger = logging.getLogger(__name__)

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

def _write_lock_path() -> Path:
    return _bars_dir() / ".write.lock"

@contextmanager
def _write_lock():
    """Advisory exclusive lock serializing the read-merge-write-replace
    critical section across concurrent writers (nightly ingest + manual
    backfill can overlap). Degrades gracefully — a write must never fail
    because locking isn't available or couldn't be acquired."""
    if not _HAS_FCNTL:
        logger.warning("market_store: fcntl unavailable on this platform, "
                        "proceeding without write lock")
        yield
        return
    lock_path = _write_lock_path()
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = open(lock_path, "a+")
    except OSError as e:
        logger.warning("market_store: could not open write lock file %s (%s), "
                        "proceeding without lock", lock_path, e)
        yield
        return
    try:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        except OSError as e:
            logger.warning("market_store: could not acquire write lock (%s), "
                            "proceeding without lock", e)
            yield
            return
        try:
            yield
        finally:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            except OSError as e:
                logger.warning("market_store: failed to release write lock (%s)", e)
    finally:
        lock_file.close()

def period_to_sessions(period: str) -> int:
    return _SESSIONS.get(period, 63)

def _arrow_table(frame: pd.DataFrame) -> pa.Table:
    """Keep the column types the store has always held: string and timestamp[ns].

    pandas 3 hands Arrow large_string and timestamp[us]. A dataset takes its
    schema from its first file, so a new oldest partition of those types could
    stop an older file reading: its nanosecond times do not cast to microseconds.
    """
    table = pa.Table.from_pandas(frame, preserve_index=False)
    fields = []
    for field in table.schema:
        if pa.types.is_large_string(field.type):
            field = field.with_type(pa.string())
        elif pa.types.is_timestamp(field.type):
            field = field.with_type(pa.timestamp("ns"))
        fields.append(field)
    return table.cast(pa.schema(fields, metadata=table.schema.metadata))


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
        with _write_lock():
            combined = chunk[_COLS]
            if target.exists():
                prior = pd.read_parquet(target)
                combined = pd.concat([prior, chunk[_COLS]], ignore_index=True)
            combined = (combined.sort_values("ingested_at", kind="stable")
                        .drop_duplicates(["ticker", "date"], keep="last")
                        .sort_values(["ticker", "date"]))
            tmp = pdir / "part-0.parquet.tmp"
            pq.write_table(_arrow_table(combined[_COLS]),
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

_LOOKBACK_CALENDAR_MULTIPLIER = 1.6   # trading-day -> calendar-day headroom
_LOOKBACK_CALENDAR_PAD_DAYS = 10      # flat extra pad for holidays/gaps

def read_bars_dict(tickers, lookback_sessions: int) -> dict:
    """Returns FULLY-adjusted OHLC per ticker — Open/High/Low are scaled by
    the per-row dividend-adjustment factor (adj_close / close) so the frame
    reproduces yfinance's `auto_adjust=True` basis (every scan consumer's
    basis today). Close is `adj_close` unchanged; Volume is unchanged (the
    store is already inverse-split-adjusted, and yfinance never dividend-
    adjusts volume). Where `close` is 0/NaN/non-finite the factor is forced
    to 1.0 so a bad row can never inject inf/NaN into O/H/L.

    Read pushdown: this used to call `read_bars(tickers=tickers)` with no
    date predicate at all — pulling every stored row (all 12 columns) for
    every requested ticker into pandas just to `tail(lookback_sessions)` it
    (measured: 1500 tickers x 504 rows -> 524MB peak RSS, on an 8GB Mac where
    the API is already documented as getting OOM-killed during scans). A
    lightweight ticker+date-only probe first finds, for EACH requested
    ticker, its own last stored date; the EARLIEST of those per-ticker last
    dates anchors a generous calendar-day window (not "today" — the store's
    data need not reach real-world "today", e.g. in tests or a stale/
    quarantined ticker, and anchoring on wall-clock time would silently
    truncate a ticker whose stored span predates it) that is pushed into the
    real `read_bars(..., start=...)` call before the tail slice. Using the
    EARLIEST per-ticker last date (not the latest, and not a global/whole-
    store value) guarantees no single requested ticker's own tail gets
    truncated even when other tickers in the same batch are fresher. Must
    stay generous, not tight: under-covering here would silently return
    FEWER than lookback_sessions rows for a ticker that has them — a
    correctness bug, not just a perf regression."""
    if not tickers:
        return {}
    meta = read_bars(tickers=tickers, columns=["ticker", "date"])
    if meta.empty:
        return {}
    worst_last_date = pd.Timestamp(meta.groupby("ticker")["date"].max().min())
    calendar_days_back = int(lookback_sessions * _LOOKBACK_CALENDAR_MULTIPLIER) + _LOOKBACK_CALENDAR_PAD_DAYS
    start = (worst_last_date - pd.Timedelta(days=calendar_days_back)).date()
    raw = read_bars(tickers=tickers, start=start)
    out = {}
    if raw.empty:
        return out
    raw = raw.sort_values("date")
    for tkr, g in raw.groupby("ticker"):
        g = g.tail(lookback_sessions)
        close = g["close"].to_numpy(dtype=float)
        adj_close = g["adj_close"].to_numpy(dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            factor = adj_close / close
        factor = np.where(np.isfinite(factor), factor, 1.0)
        w = pd.DataFrame({
            "Open": g["open"].to_numpy(dtype=float) * factor,
            "High": g["high"].to_numpy(dtype=float) * factor,
            "Low": g["low"].to_numpy(dtype=float) * factor,
            "Close": adj_close,
            "Volume": g["volume"].values,
        }, index=pd.DatetimeIndex(pd.to_datetime(g["date"])))
        out[str(tkr)] = w
    return out

_TOP_N_FOR_CALENDAR = 500
_CALENDAR_COVERAGE_THRESHOLD = 0.6

def sessions() -> list:
    """Trading dates derived from the data itself (no external market
    calendar). A date counts as a session when at least 60% of the 500
    most-covered tickers (by total bar count) have a bar for it — this
    keeps a handful of sparse/late-starting tickers from splitting the
    calendar. Returns dates sorted ascending; [] for an empty store."""
    df = read_bars(columns=["ticker", "date"])
    if df.empty:
        return []
    counts = df.groupby("ticker").size().sort_values(ascending=False)
    top = counts.head(_TOP_N_FOR_CALENDAR).index
    subset = df[df["ticker"].isin(top)]
    threshold = _CALENDAR_COVERAGE_THRESHOLD * len(top)
    per_date = subset.groupby("date")["ticker"].nunique()
    return sorted(d for d, n in per_date.items() if n >= threshold)

def coverage(tickers=None) -> pd.DataFrame:
    """One row per ticker: its bar span, bar count, and how many known
    sessions behind the calendar's newest session its last bar is. Tickers
    are drawn from the store (all of them if `tickers` is None); a requested
    ticker with zero bars in the store contributes no row. An explicit empty
    `tickers` list returns an empty frame rather than scanning the whole
    store — `read_bars([])` would otherwise be indistinguishable from
    `read_bars(None)` (full scan)."""
    out_cols = ["ticker", "first_date", "last_date", "n_bars", "last_date_age_sessions"]
    if tickers is not None:
        tickers = list(tickers)
        if not tickers:
            return pd.DataFrame(columns=out_cols)
    df = read_bars(tickers=tickers, columns=["ticker", "date"])
    if df.empty:
        return pd.DataFrame(columns=out_cols)
    sess = sessions()
    rows = []
    for tkr, g in df.groupby("ticker"):
        last_date = g["date"].max()
        age = len(sess) - bisect.bisect_right(sess, last_date)
        rows.append({
            "ticker": tkr,
            "first_date": g["date"].min(),
            "last_date": last_date,
            "n_bars": len(g),
            "last_date_age_sessions": age,
        })
    return pd.DataFrame(rows, columns=out_cols)

def holes(tickers, as_of) -> pd.DataFrame:
    """(ticker, date) pairs that are expected — a session on or before
    `as_of`, on or after the ticker's own first observed bar — but absent
    from the store. A ticker with no bars at all in the store has no known
    span to check holes within, so it contributes no rows (nothing to
    backfill against; the caller decides whether an entirely-missing ticker
    is itself a problem).

    Callers MUST scope `tickers` to currently-active names. This module has
    no delisting concept, so a delisted ticker shows ever-growing holes
    against any later `as_of` — the nightly ingest must pass only active
    universe tickers, never every historical ticker.

    An explicit empty `tickers` list returns an empty frame rather than
    scanning the whole store — `read_bars([])` would otherwise be
    indistinguishable from `read_bars(None)` (full scan)."""
    out_cols = ["ticker", "date"]
    as_of = pd.Timestamp(as_of).date()
    tickers = list(tickers)  # materialize once — a generator would exhaust on the read below
    if not tickers:
        return pd.DataFrame(columns=out_cols)
    sess = [d for d in sessions() if d <= as_of]
    df = read_bars(tickers=tickers, columns=["ticker", "date"])
    rows = []
    if not df.empty:
        first_dates = df.groupby("ticker")["date"].min()
        observed_by_ticker = {tkr: set(g["date"]) for tkr, g in df.groupby("ticker")}
        for tkr in tickers:
            if tkr not in observed_by_ticker:
                continue
            first_date = first_dates[tkr]
            observed = observed_by_ticker[tkr]
            for d in sess:
                if d >= first_date and d not in observed:
                    rows.append({"ticker": tkr, "date": d})
    return pd.DataFrame(rows, columns=out_cols)

def current_frames(tickers, lookback_sessions: int) -> Optional[dict]:
    """The one rule set for reading bars from the store in place of the
    network: the scan's universe load and Analyze's candidate scoring.

    None when the MCR_STORE_READTHROUGH kill switch is off, the store is
    empty, or its newest session is more than one session behind today
    (an empty store's `age_sessions` is 0 too, so `last_session` is checked
    first). Otherwise {"frames", "last_session", "age_sessions"}, where
    `frames` holds read_bars_dict frames only for tickers whose own bars
    reach `last_session`: a ticker stranded on an older bar after ingest
    quarantine is left out so the caller fetches it instead of scoring it
    from old history. Errors propagate; each caller decides its fallback.
    """
    from yf_session import _store_readthrough_enabled
    if not _store_readthrough_enabled():
        return None
    st = staleness()
    if st.get("last_session") is None or st.get("age_sessions") is None \
            or st["age_sessions"] > 1:
        return None
    latest = st["last_session"]
    frames = read_bars_dict(tickers, lookback_sessions=lookback_sessions)
    fresh = {
        t: frame for t, frame in frames.items()
        if not frame.empty and frame.index.max().date() >= latest
    }
    return {"frames": fresh, "last_session": latest, "age_sessions": st["age_sessions"]}

def staleness() -> dict:
    """How many sessions behind today's real-world date the store's newest
    bar is. There's no external trading calendar here, so the gap between
    the newest known session and today is approximated with business days
    (Mon-Fri) — close enough to flag "we're behind" without a holiday
    calendar dependency. Empty store -> last_session is None, age 0."""
    sess = sessions()
    if not sess:
        return {"last_session": None, "age_sessions": 0}
    last_session = sess[-1]
    today = dt.date.today()
    if last_session >= today:
        return {"last_session": last_session, "age_sessions": 0}
    age = len(pd.bdate_range(last_session, today)) - 1
    return {"last_session": last_session, "age_sessions": int(age)}
