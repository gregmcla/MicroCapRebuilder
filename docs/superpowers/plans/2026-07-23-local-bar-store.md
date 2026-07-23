# Local Bar Store + Nightly Ingest — Phase 3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decouple price-bar ingestion from scanning. One nightly job pulls the whole fleet's universe into a local Parquet store at a governed rate; scans read the store and become CPU-bound (~2–6s), with a scan that no longer depends on Yahoo's mood and can never again silently corrupt a factor score on a split day.

**Architecture:** A Parquet market store (`data/market_store/`, Hive-partitioned by year) holds ~2 years of daily bars for the union of all active desks' scan universes. A single-writer pre-market/evening ingest job fetches each distinct ticker once, detects corporate actions from a 5-bar fetch overlap and heals them by re-fetch, and writes each year partition atomically. `cached_download` becomes a read-through over the store for the *scan* periods (3mo/1y/6mo/2y); the live/execute path (5d, benchmark, macro) always goes to the network, unchanged. The change is score-neutral by construction: the read-through returns the same split+dividend-adjusted `Close` the scan gets today.

**Tech Stack:** Python 3.12, `pyarrow` 23.0.0 (already installed — **no new dependencies**), pandas, yfinance via the existing `yf_session.cached_download` for the ingest fetch, cron on macOS.

## Global Constraints

- **No new Python dependencies.** `pyarrow 23.0.0` is present; `duckdb` is NOT installed and must not be added. That is the entire budget.
- **`python3`, never `python`.** Tests via `.venv/bin/python -m pytest`. `except Exception as e:` — never bare `except:`. `pathlib.Path` for all paths. Import column names from `schema.py` where they exist.
- **The store MUST NEVER serve the execute/live path.** `execute_approved_actions`, `portfolio_state.fetch_prices_batch`, `fetch_benchmark_value`, `public_quotes`, and every `period="5d"` call go to the network exactly as today. The store serves only the scan's scoring windows.
- **Score neutrality is the primary acceptance test.** For a fixed date and ticker with no corporate action in the window, a composite score computed via the store must equal the score computed via today's path to within 1e-6. The read-through returns split+dividend-adjusted `Close` (matching today's `auto_adjust=True`).
- **`data/portfolios/**` and `data/market_store/**` are gitignored, no version history.** Anything the ingest writes must be fully reconstructible from the network — never the sole copy of anything. Copy files aside before destructive edits.
- **No `git stash` / `reset --hard` / `checkout <ref>`,** including inside debug one-liners.
- **Guarded files** (run `tests/integration/` before AND after touching): `scripts/yf_session.py`, `scripts/stock_discovery.py`, `scripts/watchlist_manager.py`, `execute_approved_actions` (do not touch).
- **`max`/`max2`/`maxfork` configs and DNA are protected** — the store changes what data feeds scoring, never a desk's config.
- Peak RSS of the ingest job under **1.5 GB** (single 8 GB Mac; the API already gets OOM-killed during scans).
- Every new threshold reads from config or an env var with a documented default.
- Suite baseline at plan time: **757 green** (`.venv/bin/python -m pytest tests/ scripts/tests/`); integration **112**.

## Already done (Phase 0 — do not repeat)

The Data Architect brief listed two "same-day hotfixes"; both shipped in Phase 0 (`16ead6f9`): the leaked download thread is bounded (`_DOWNLOAD_LOCK`), and the 33 MB info-cache write is atomic. Do not re-implement them.

---

## File Structure

| File | Responsibility |
|---|---|
| `scripts/market_store.py` | **Create.** The store: schema, `read_bars`, `read_bars_dict`, `write_bars` (atomic per-partition upsert), `coverage`, `holes`, `sessions`, `staleness`. Pure storage — no network. |
| `scripts/corporate_actions.py` | **Create.** Overlap-ratio split/dividend detector, `adj_basis_id`, the heal/quarantine decision. Pure functions over DataFrames. |
| `scripts/ingest_daily.py` | **Create.** The nightly job: union universe → incremental fetch (5-bar overlap) → action detect/heal → hole fill → fundamentals slice → atomic write → `ingest_log`. |
| `scripts/yf_session.py` | **Modify.** `cached_download` reads through the store for scan periods; live/5d fall through unchanged. |
| `scripts/stock_discovery.py` | **Modify.** `_prewarm_cache`/`_score_all_universe` read the store; delete the now-meaningless `<50%` 1y-fallback branch. |
| `cron/ingest.sh` | **Create.** 17:00 ET singleton (flock), `caffeinate`, `ulimit -n 8192`. |
| `scripts/backfill_store.py` | **Create.** One-time 2-year backfill, resumable from `coverage`. |
| `scripts/tests/test_market_store.py` | **Create.** Store round-trip, atomicity, predicate pushdown, per-ticker shape. |
| `scripts/tests/test_corporate_actions.py` | **Create.** Split detected/healed, Yahoo-forgot-the-split case, single-bar error quarantined. |
| `scripts/tests/test_ingest_daily.py` | **Create.** Union, incremental, partial-failure, idempotency (all with mocked fetch). |
| `scripts/tests/test_cached_download_store.py` | **Create.** Store hit shape-equivalence; 5d/live always network; miss falls through. |
| `tests/integration/test_store_scan.py` | **Create.** Score-neutrality harness; degraded-mode (network blocked → T-1 scan, flagged). |

---

## Store schema (referenced by every task)

`data/market_store/bars/year=YYYY/part-0.parquet`, long format, one row per `(ticker, date)`:

| column | pyarrow type | meaning |
|---|---|---|
| `ticker` | `string` (dict-encoded) | symbol |
| `date` | `date32` | session date |
| `open` `high` `low` `close` | `float64` | **split-adjusted to current basis, dividend-UNadjusted** (yfinance `auto_adjust=False` OHLC/`Close`) |
| `adj_close` | `float64` | **split + dividend adjusted** (yfinance `auto_adjust=False` `Adj Close`) — this is what the scan reads as `Close`, matching today's `auto_adjust=True` |
| `volume` | `int64` | inverse-split-adjusted in lockstep with prices |
| `dividend` | `float64` | cash dividend on ex-date, else 0.0 |
| `split_factor` | `float64` | split ratio on ex-date, else 1.0 |
| `source` | `string` | `"yf"` (later `"alpaca"`, `"stooq"`) |
| `ingested_at` | `timestamp[s]` | dedupe tiebreak |

Sidecar tables (single files): `data/market_store/coverage.parquet` (`ticker, first_date, last_date, n_bars, adj_basis_id, last_ok_at, status`), `data/market_store/meta/ingest_log.jsonl` (one JSON line per run). Compression: `zstd` level 3, `use_dictionary=["ticker"]`.

The **`close` vs `adj_close` contract**: the scan reads `adj_close` (returned in the `"Close"` column) so momentum/RS are total-return-correct and identical to today. `close` (split-only) exists for a future price-filter refinement — **not used by the read-through in this plan** (that would break score neutrality). Volume is inverse-split-adjusted so `min_avg_volume` survives a split.

---

## Task 0 (parallel, non-blocking): Alpaca free-tier volume spike

**Files:** Create `<scratchpad>/alpaca_spike.py` (throwaway).

Not on the critical path — run it while Task 1 proceeds. It decides whether Phase 5 can use Alpaca as a bulk primary.

- [ ] **Step 1:** With a free Alpaca key, fetch 20 microcap daily bars from `/v2/stocks/bars` at `adjustment=raw` and `adjustment=all`; compare OHLC and especially **Volume** against `cached_download` for the same tickers/dates.
- [ ] **Step 2:** Record the median volume ratio vs yfinance in the plan's follow-up notes. **Go criterion: within 5%** (proves full SIP, not IEX-only). This gates a future `AlpacaBarProvider`; it does not block any task here.

---

## Task 1: `market_store.py` — schema, write, and per-ticker read

**Files:**
- Create: `scripts/market_store.py`
- Test: `scripts/tests/test_market_store.py`

**Interfaces:**
- Produces:
  - `SCAN_PERIODS: frozenset` = `{"3mo", "6mo", "1y", "2y"}` (periods the store serves)
  - `store_dir() -> Path`
  - `write_bars(df: pd.DataFrame) -> dict` — upsert on `(ticker, date)`, last-write-wins by `ingested_at`; atomic per-year partition; returns `{"rows": int, "tickers": int, "partitions": [int]}`. Input columns: the schema above (long).
  - `read_bars(tickers=None, start=None, end=None, columns=None) -> pd.DataFrame` — long, predicate-pushed.
  - `read_bars_dict(tickers: list[str], lookback_sessions: int) -> dict[str, pd.DataFrame]` — per-ticker WIDE frames with columns `Open, High, Low, Close, Volume` where **`Close` is `adj_close`**, index = `date` (matching `stock_scorer.score_stock`'s expected `df`).
  - `period_to_sessions(period: str) -> int` — `{"3mo":63,"6mo":126,"1y":252,"2y":504}`.

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run — expect FAIL** (`ModuleNotFoundError: market_store`).

Run: `.venv/bin/python -m pytest scripts/tests/test_market_store.py -q`

- [ ] **Step 3: Implement `market_store.py`.** Use `pyarrow.dataset` for partitioned reads with filters; write a full year partition by reading the existing partition, concatenating, dropping duplicate `(ticker, date)` keeping max `ingested_at`, and `os.replace`-ing a temp file. `read_bars_dict` slices the last `lookback_sessions` rows per ticker, renames `adj_close→Close`/`open→Open` etc., sets a `DatetimeIndex` on `date`.

```python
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
```

- [ ] **Step 4: Run — expect PASS.**

Run: `.venv/bin/python -m pytest scripts/tests/test_market_store.py -q`
Expected: 4 passed.

- [ ] **Step 5: Commit.**

```bash
git add scripts/market_store.py scripts/tests/test_market_store.py
git commit -m "feat(store): Phase 3.1 — Parquet bar store: schema, atomic write, per-ticker read"
```

---

## Task 2: coverage, holes, sessions, staleness

**Files:**
- Modify: `scripts/market_store.py`
- Test: `scripts/tests/test_market_store.py` (extend)

**Interfaces:**
- Consumes: `read_bars`
- Produces:
  - `sessions() -> list[date]` — trading dates derived from data (dates where ≥60% of the 500 most-covered tickers have a bar).
  - `coverage(tickers=None) -> pd.DataFrame` — one row per ticker: `first_date, last_date, n_bars, last_date_age_sessions`.
  - `holes(tickers, as_of) -> pd.DataFrame` — `(ticker, date)` pairs expected (in `sessions()` ≤ as_of, within the ticker's active span) but absent.
  - `staleness() -> dict` — `{"last_session": date|None, "age_sessions": int}` (how many sessions the newest bar is behind today).

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run — expect FAIL** (`AttributeError: sessions`).
- [ ] **Step 3: Implement** `sessions`/`coverage`/`holes`/`staleness` in `market_store.py` using `read_bars`. `sessions`: group by date, count tickers, threshold at 0.6 × the 500-most-covered. `holes`: for each ticker, `set(sessions ≤ as_of within [first,last]) − set(observed)`.
- [ ] **Step 4: Run — expect PASS.** `.venv/bin/python -m pytest scripts/tests/test_market_store.py -q` → 7 passed.
- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.2 — coverage, holes, session calendar, staleness"`

---

## Task 3: `corporate_actions.py` — detect / heal / quarantine (the entry price)

**Files:**
- Create: `scripts/corporate_actions.py`
- Test: `scripts/tests/test_corporate_actions.py`

**Why this task is non-optional:** yfinance's `Close` is *always* retroactively split-adjusted. A persistent store that appends across a split day carries a discontinuity of exactly the split ratio at the seam; `stock_scorer._calculate_momentum` then reads a 1:10 reverse split as **+900% momentum** and ranks that name #1. MCR trades microcaps, where Nasdaq's $1-bid rule makes reverse splits common. Today MCR survives this only because the bars cache expires in 12h; a persistent store removes that accidental protection. Detection is free — it comes from the 5-bar overlap the ingest already fetches.

**Interfaces:**
- Produces:
  - `detect_adjustment(stored: pd.DataFrame, fresh: pd.DataFrame) -> dict` — compares overlap bars (same dates in both). Returns `{"kind": "adjustment"|"error"|"none", "ratio": float|None, "detail": str}`. **Uniform** shift across all overlap bars (`max(r)/min(r) < 1.001` and `|median(r)-1| > 0.005`) ⇒ `"adjustment"`. A shift on **one** bar ⇒ `"error"` (quarantine). No shift ⇒ `"none"`.
  - `adj_basis_id(ticker_bars: pd.DataFrame) -> str` — hash of (cumulative `split_factor` product, latest ex-dividend date). Lets a run prove a ticker's basis didn't drift.

- [ ] **Step 1: Write the failing tests**

```python
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import corporate_actions as ca

def _overlap(dates, closes):
    return pd.DataFrame({"date": dates, "close": closes})

def test_uniform_shift_is_an_adjustment():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh  = _overlap(dates, [10.0, 10.2, 10.1, 10.3])   # 10:1 split, uniform /10
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "adjustment" and abs(r["ratio"] - 0.1) < 1e-6

def test_split_yahoo_forgot_to_stamp_still_detected():
    # No Stock Splits column at all — the ratio shift is the only signal.
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [8.0, 8.4, 8.2, 8.6])
    fresh  = _overlap(dates, [1.0, 1.05, 1.025, 1.075])  # uniform /8
    assert ca.detect_adjustment(stored, fresh)["kind"] == "adjustment"

def test_single_bar_error_is_not_an_adjustment():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh  = _overlap(dates, [100.0, 51.0, 101.0, 103.0])  # one bad bar
    assert ca.detect_adjustment(stored, fresh)["kind"] == "error"

def test_no_shift_is_none():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh  = _overlap(dates, [100.0, 102.0, 101.0, 103.05])  # within noise
    assert ca.detect_adjustment(stored, fresh)["kind"] == "none"

def test_adj_basis_id_changes_after_a_split():
    b1 = pd.DataFrame({"split_factor": [1.0, 1.0], "dividend": [0.0, 0.0],
                       "date": pd.bdate_range("2026-06-01", periods=2).date})
    b2 = b1.copy(); b2.loc[1, "split_factor"] = 10.0
    assert ca.adj_basis_id(b1) != ca.adj_basis_id(b2)
```

- [ ] **Step 2: Run — expect FAIL** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** `corporate_actions.py`. `detect_adjustment` joins on `date`, computes `r = fresh.close / stored.close` over the overlap, returns per the thresholds above. `adj_basis_id` hashes `(round(prod(split_factor),6), max ex-div date)`.
- [ ] **Step 4: Run — expect PASS.** `.venv/bin/python -m pytest scripts/tests/test_corporate_actions.py -q` → 5 passed.
- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.3 — corporate-action detector (overlap ratio) + adj_basis_id"`

---

## Task 4: `ingest_daily.py` — the nightly single-writer ingest

**Files:**
- Create: `scripts/ingest_daily.py`
- Test: `scripts/tests/test_ingest_daily.py`

**Interfaces:**
- Consumes: `market_store.write_bars/read_bars/coverage/holes`, `corporate_actions.detect_adjustment`, `yf_session.cached_download`, `universe_provider.get_todays_scan_universe`, `portfolio_registry.list_portfolios`.
- Produces:
  - `fleet_universe() -> list[str]` — sorted union of every active desk's `get_todays_scan_universe`, plus held tickers from each book (never drop a name you own).
  - `_yf_to_store_rows(ticker: str, raw: pd.DataFrame) -> pd.DataFrame` — converts a `cached_download(..., auto_adjust=False, actions=True)` frame to the store schema (long). `close`=Close (split-adj), `adj_close`=`Adj Close`, `dividend`=Dividends, `split_factor`=Stock Splits (0→1.0).
  - `ingest(tickers=None, now_date=None, fetch=None) -> dict` — the run. `fetch` is injectable (defaults to `cached_download`) so tests never hit the network. Returns the `ingest_log` record: `{requested, covered, healed, quarantined, holes_filled, elapsed_s, throttled}`.

- [ ] **Step 1: Write the failing tests** (fully mocked `fetch`)

```python
import sys, datetime as dt
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ingest_daily as ing
import market_store as ms

def _yf_frame(n, start=100.0, last_split=1.0):
    idx = pd.bdate_range("2026-06-01", periods=n)
    df = pd.DataFrame({
        "Open": start, "High": start+1, "Low": start-1, "Close": start,
        "Adj Close": start*0.99, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=idx)
    df.loc[idx[-1], "Stock Splits"] = last_split
    return df

def test_ingest_writes_the_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    fetch = lambda t, **k: _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert log["covered"] == 2
    assert len(ms.read_bars(tickers=["AAA"])) == 10

def test_partial_failure_isolated_per_ticker(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    def fetch(t, **k):
        if t == "BBB":
            raise RuntimeError("throttled")
        return _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert log["covered"] == 1
    assert len(ms.read_bars(tickers=["AAA"])) == 10   # AAA still landed

def test_rerun_same_day_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    fetch = lambda t, **k: _yf_frame(10)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert len(ms.read_bars(tickers=["AAA"])) == 10   # not doubled

def test_split_triggers_heal_refetch(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # Seed the store on the OLD basis.
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 10),
               fetch=lambda t, **k: _yf_frame(8, start=80.0))
    # Next run: a 10:1 split — fresh bars come back on the new basis (/10).
    calls = {"n": 0}
    def fetch(t, **k):
        calls["n"] += 1
        return _yf_frame(8, start=8.0, last_split=10.0)   # uniform /10 vs stored
    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 11), fetch=fetch)
    assert log["healed"] == 1
    assert calls["n"] >= 2   # detect on the incremental fetch, then a full re-fetch
```

- [ ] **Step 2: Run — expect FAIL** (`ModuleNotFoundError`).
- [ ] **Step 3: Implement `ingest_daily.py`.** Phase order per ticker: fetch `period` sized to `max(5, expected new)` with 5-bar overlap (`cached_download(ticker, period="1mo", auto_adjust=False, actions=True)` on a warm store; `period="2y"` on an empty one), convert, `detect_adjustment` against the stored overlap → on `adjustment` re-fetch full `2y` and replace, on `error` mark `quarantined` and skip the ticker this run, on `none` upsert the new rows. Assemble per-ticker frames, `write_bars` once. Emit the `ingest_log` line. Per-ticker `try/except` isolation. Honors the Phase 2 throttle counter — stop early if `get_throttle_stats()["throttle"]` crosses a threshold and record `throttled`.
- [ ] **Step 4: Run — expect PASS.** `.venv/bin/python -m pytest scripts/tests/test_ingest_daily.py -q` → 4 passed.
- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.4 — nightly ingest: union universe, incremental, heal, idempotent"`

---

## Task 5: fundamentals slice in the ingest (30-day TTL, amortized)

**Files:**
- Modify: `scripts/ingest_daily.py`
- Test: `scripts/tests/test_ingest_daily.py` (extend)

The `.info` fundamentals (sector, market cap, revenue growth, gross margins, `longBusinessSummary`) are on a 30-day TTL. Instead of the current shuffled 500-cap per scan, the ingest refreshes `ceil(len(universe)/30)` tickers/day (oldest-`as_of` first), so every name gets fresh fundamentals within its TTL and the scan never scrapes `.info` on the hot path.

**Interfaces:**
- Consumes: `stock_discovery.StockDiscovery._get_stock_info` (or the underlying `.info` fetch), the existing `data/yf_cache/stock_info_cache.pkl`.
- Produces: `fundamentals_slice(universe, per_day=None, now_date=None, fetch_info=None) -> int` — number refreshed. `fetch_info` injectable for tests.

- [ ] **Step 1: Write the failing test**

```python
def test_fundamentals_refreshes_oldest_slice(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    got = []
    def fetch_info(t):
        got.append(t)
        return {"sector": "Technology", "marketCap": 1e9}
    n = ing.fundamentals_slice([f"T{i:02d}" for i in range(60)],
                               per_day=2, fetch_info=fetch_info)
    assert n == 2 and len(got) == 2   # only ceil(universe/30)=2 per run
```

- [ ] **Step 2: Run — expect FAIL** (`AttributeError: fundamentals_slice`).
- [ ] **Step 3: Implement** `fundamentals_slice`: sort universe by stored `as_of` (oldest first, unseen first), take `per_day = per_day or ceil(len(universe)/30)`, fetch each via `fetch_info`, write through the (atomic) info cache. Call it from `ingest()`.
- [ ] **Step 4: Run — expect PASS.** `.venv/bin/python -m pytest scripts/tests/test_ingest_daily.py -q` → 5 passed.
- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.5 — amortized fundamentals refresh in the ingest"`

---

## Task 6: `cached_download` reads through the store

**Files:**
- Modify: `scripts/yf_session.py` (**guarded**)
- Test: `scripts/tests/test_cached_download_store.py`

**Interfaces:**
- Consumes: `market_store.SCAN_PERIODS`, `market_store.read_bars_dict`, `market_store.period_to_sessions`.
- Produces: `cached_download` unchanged signature/return. New behavior: for a **single ticker** in a `SCAN_PERIODS` window, if the store has ≥ the needed sessions, return the store frame (flat columns, matching today's single-ticker shape). For 5d / non-scan periods / multi-ticker / store-miss, fall through to the existing network path **unchanged**.

**Why single-ticker only:** `stock_scorer.score_stock(df=...)` and the prewarm consume single-ticker frames; the multi-ticker batch path is the ingest's own fetch and must stay network. This keeps the seam small and the return-shape contract trivial.

- [ ] **Step 1: Write the failing tests**

```python
import sys, datetime as dt
from pathlib import Path
from unittest.mock import patch
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yf_session as yfs
import market_store as ms

def _seed(tmp_path, ticker="AAA", n=80):
    idx = pd.bdate_range("2026-01-02", periods=n)
    ms.write_bars(pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
        "adj_close": 49.5, "volume": 1_000_000, "dividend": 0.0,
        "split_factor": 1.0, "source": "yf",
        "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    }))

def test_scan_period_served_from_store_no_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)
    def boom(*a, **k):
        raise AssertionError("network must not be hit for a store-served scan period")
    with patch.object(yfs.yf, "download", boom):
        df = yfs.cached_download("AAA", period="3mo")
    assert len(df) == 63 and "Close" in df.columns

def test_5d_always_goes_to_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)
    called = {"n": 0}
    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})
    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period="5d")
    assert called["n"] == 1   # store never serves the live 5d path

def test_store_miss_falls_through_to_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    called = {"n": 0}
    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})
    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("ZZZ", period="3mo")   # not in store
    assert called["n"] == 1
```

- [ ] **Step 2: Run — expect FAIL** (network hit for the store-served case).
- [ ] **Step 3: Implement** the read-through at the TOP of `cached_download`, before the disk-cache block:

```python
    # Store read-through (Phase 3): serve the scan's scoring windows from the
    # local bar store so scans never hit the network. Single-ticker only; 5d and
    # the live/execute path always fall through unchanged.
    if isinstance(tickers, str) and period in _SCAN_PERIODS_STORE:
        try:
            from market_store import read_bars_dict, period_to_sessions
            need = period_to_sessions(period)
            d = read_bars_dict([tickers], lookback_sessions=need)
            got = d.get(tickers)
            if got is not None and len(got) >= min(need, _STORE_MIN_BARS):
                return got
        except Exception as e:
            _diag.warning("store read-through miss for %s (%s): %s", tickers, period, e)
```

with module constants `_SCAN_PERIODS_STORE = frozenset({"3mo","6mo","1y","2y"})` and `_STORE_MIN_BARS = 40` (enough for the 60-day momentum window with headroom; below this, fall through so a thin store doesn't degrade a score). An env flag `MCR_STORE_READTHROUGH` (default `"1"`) lets the whole read-through be disabled for instant rollback.

- [ ] **Step 4: Run — expect PASS**, then the guarded integration suite.

Run: `.venv/bin/python -m pytest scripts/tests/test_cached_download_store.py -q && .venv/bin/python -m pytest tests/integration/ -q`
Expected: 3 passed; 112 passed.

- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.6 — cached_download reads scan periods through the store"`

---

## Task 7: scan reads the store; delete the coverage-cliff fallback

**Files:**
- Modify: `scripts/stock_discovery.py` (**guarded**)
- Test: `tests/integration/test_store_scan.py` (created in Task 10 verifies; a unit check here)

**Interfaces:**
- Consumes: the Task 6 read-through (transparent — `_prewarm_cache` already calls `cached_download`).

- [ ] **Step 1:** With the read-through live, `_prewarm_cache` served from a warm store makes zero network calls. The `<50%` coverage → 1y-fallback branch (`_score_all_universe`, the throttle-gated block from Phase 2) is now dead when the store is warm. Change it to: if the store staleness is within 1 session, skip the network prewarm entirely and read the store; only fall to the network prewarm when the store is cold/stale, and keep the Phase-2 throttle gate on that path.

```python
        # Phase 3: prefer the local store. A warm store makes the scan CPU-bound
        # and independent of Yahoo; only fetch when the store can't cover today.
        from market_store import staleness as _store_staleness
        _st = _store_staleness()
        _store_warm = _st.get("age_sessions") is not None and _st["age_sessions"] <= 1
        if not _store_warm:
            reset_throttle_stats()
            self._prewarm_cache(self.scan_universe, periods=("3mo",))
            cov = sum(1 for t in self.scan_universe if f"{t}_3mo" in self._price_cache)
            _thr = get_throttle_stats().get("throttle", 0)
            if cov < len(self.scan_universe) * 0.5 and _thr == 0:
                self._prewarm_cache(self.scan_universe, periods=("1y",))
```

Downstream `score_stock(df=...)` calls still go through `cached_download` per ticker → served by the store when warm. Bars coverage in `.scan_health.json` now reflects store coverage.

- [ ] **Step 2: Run** the integration suite and a real scan (Task 10 covers the score-neutrality proof).

Run: `.venv/bin/python -m pytest tests/integration/ -q`
Expected: 112 passed.

- [ ] **Step 3: Commit.** `git commit -m "feat(store): Phase 3.7 — scan prefers the warm store; network only when cold"`

---

## Task 8: `cron/ingest.sh` + crontab line

**Files:**
- Create: `cron/ingest.sh`
- Modify: crontab (via `crontab -e`; document the line — do not edit programmatically without Greg)

- [ ] **Step 1:** Write `cron/ingest.sh` mirroring `cron/scan.sh`'s hardening: atomic `mkdir /tmp/mcr_ingest.lock` singleton with a trap to remove it, `caffeinate -i`, `ulimit -n 8192`, `source .venv`, `DISABLE_SOCIAL=true`, run `python3 scripts/ingest_daily.py`, log to `cron/logs/ingest_$(date +%Y%m%d)_$$.log`, and tail a one-line verdict.
- [ ] **Step 2:** Verify it runs and writes an `ingest_log` line.

Run: `bash cron/ingest.sh && tail -1 data/market_store/meta/ingest_log.jsonl`
Expected: a JSON line with `covered`/`healed`/`elapsed_s`.

- [ ] **Step 3:** Document the crontab line for Greg to install (evening, after close): `0 17 * * 1-5 /Users/gregmclaughlin/MicroCapRebuilder/cron/ingest.sh`. **Do not install it programmatically** — crontab changes are Greg's.
- [ ] **Step 4:** Add the syntax/existence assertions to `tests/test_cron_scripts.py` (append `"ingest.sh"` to `SCRIPTS`).
- [ ] **Step 5: Commit.** `git commit -m "feat(store): Phase 3.8 — cron/ingest.sh nightly singleton (crontab line documented for Greg)"`

---

## Task 9: `backfill_store.py` — one-time 2-year history, resumable

**Files:**
- Create: `scripts/backfill_store.py`

- [ ] **Step 1:** Write a script that computes `fleet_universe()`, and for each ticker NOT already covered ≥ 2y in the store, fetches `cached_download(ticker, period="2y", auto_adjust=False, actions=True)`, converts, and writes — resumable via `coverage()` (skip tickers already covered), under the Phase-2 backoff/breaker, `--dry-run` and `--limit N` flags.
- [ ] **Step 2:** Dry-run it: `python3 scripts/backfill_store.py --dry-run` prints the count of tickers needing backfill and the estimated request budget.
- [ ] **Step 3:** Run a bounded slice live: `python3 scripts/backfill_store.py --limit 50` and confirm 50 tickers land with ~2y of bars via `python3 -c "import scripts... ; print(ms.coverage().n_bars.median())"`.
- [ ] **Step 4: Commit.** `git commit -m "feat(store): Phase 3.9 — resumable 2y backfill script"`

---

## Task 10: Verification — score neutrality, latency, degraded mode; docs

**Files:**
- Create: `tests/integration/test_store_scan.py`
- Modify: `PROJECT_STATE.md`, `CLAUDE.md`

- [ ] **Step 1: Score-neutrality harness.** For a fixed 200-ticker sample and a fixed date, compute each ticker's composite via `score_stock` (a) with the store read-through ON and (b) with `MCR_STORE_READTHROUGH=0` (network path). Assert composites match within **1e-6** on tickers with no corporate action in the window; any divergence is individually explained (split/dividend/missing bar) or the task is not done.

```python
def test_store_scores_match_network_scores(seed_portfolio, monkeypatch):
    # Seed the store from the same bars the network path would return, then
    # assert score_stock(df_from_store) == score_stock(df_from_network) within 1e-6.
    ...  # concrete harness written against stock_scorer.score_stock
```

- [ ] **Step 2: Latency.** A full `_score_all_universe` over a warm store completes in **< 10s** with **zero** outbound HTTP (assert via a `yf.download` monkeypatch that raises). Record the measured time.
- [ ] **Step 3: Degraded mode.** With all network egress blocked and a store one session stale, `update_watchlist` still produces a board from T-1 data and `.scan_health.json` reports coverage honestly (Phase 1 contract) — a silent success on stale data fails this step.
- [ ] **Step 4: Atomicity.** `kill -9` the ingest at three phases; after each, `read_bars` returns the pre-kill data unchanged and the next `ingest` repairs the gap. Record the runs.
- [ ] **Step 5: Full suite + system check.** `.venv/bin/python -m pytest tests/ scripts/tests/` ≥ 757 + new tests, 0 failures; `.venv/bin/python scripts/verify_system.py` green (maxfork ledger FAIL is known noise).
- [ ] **Step 6: Docs.** `PROJECT_STATE.md` + `CLAUDE.md`: document the store as a load-bearing rule, the `close`/`adj_close` contract, `cached_download`'s new read-through semantics, the store-never-serves-execute invariant, and the retired 1y-fallback path. Commit.

```bash
git add tests/integration/test_store_scan.py PROJECT_STATE.md CLAUDE.md
git commit -m "test+docs(store): Phase 3.10 — score-neutrality, latency, degraded-mode proofs"
```

---

## Self-Review

**Spec coverage (against the Data Architect brief):** store schema + layout → Task 1/2 (schema table above). `market_store` API (`read_bars`/`read_bars_dict`/`write_bars`/`coverage`/`holes`/`sessions`/`staleness`) → Tasks 1–2. Ingest spec (union, 5-bar overlap, per-ticker isolation, assemble-then-atomic) → Task 4. Corporate-action correctness (overlap detector, heal-by-refetch, quarantine, `adj_basis_id`, volume inverse-adjust) → Task 3 + Task 4 conversion. Idempotency/atomicity/failure matrix → Tasks 4, 10. Scan integration + delete the 1y branch → Tasks 6, 7. Backfill → Task 9. Fundamentals amortization → Task 5. Alpaca spike → Task 0. Test plan → each task's tests + Task 10. **Gap check:** the brief's "negative caching for delisted tickers" is deliberately **out of scope** (needs the restored 429/404 signal first, and a 2.5%-of-columns false-empty rate makes it risky) — flagged, not built, matching the Caching expert's "deferred" note.

**Placeholder scan:** every code step carries real code; Task 10's harness step names the exact function under test (`stock_scorer.score_stock`) and the 1e-6 tolerance rather than "add appropriate assertions." Task 0/8/9 are script/ops tasks whose deliverables are commands with expected output.

**Type consistency:** `read_bars_dict(tickers, lookback_sessions) -> dict[str, DataFrame]` with columns `[Open,High,Low,Close,Volume]` is defined in Task 1 and consumed identically in Task 6. `SCAN_PERIODS`/`_SCAN_PERIODS_STORE` hold the same four periods (Task 1 exports `SCAN_PERIODS`; Task 6's local `_SCAN_PERIODS_STORE` mirrors it — noted so they can't drift; an implementer may import `SCAN_PERIODS` directly). `detect_adjustment(stored, fresh) -> {"kind","ratio","detail"}` defined in Task 3, consumed in Task 4. `ingest(tickers, now_date, fetch)` signature consistent across Task 4/5 tests. `close`=split-only vs `adj_close`=split+div, with the read-through returning `adj_close` as `Close`, is stated in the schema section and every task that touches frames.

**Known risk (carried, not hidden):** the read-through is single-ticker only, so the ingest's own multi-ticker fetches and any multi-ticker caller stay on the network — correct, but it means a caller that batches scan bars wouldn't benefit; grep confirmed the scan consumes single-ticker frames via `score_stock(df=...)`. If a future caller batches, extend the read-through then.
