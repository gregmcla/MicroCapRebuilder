# Daily Digest Home — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Overview landing with an observational "Daily Digest" — book-level rollup + you-vs-SPY curve, a full-width GScott narrative read, a ranked per-portfolio comparison, and a since-yesterday timeline footer.

**Architecture:** A new pure-Python aggregation module (`scripts/digest_service.py`) composes existing `PortfolioState` data into one payload; two thin FastAPI routes expose it (`GET /api/digest`, `GET /api/digest/narrative`). The React frontend adds a `Digest/` component tree rendered when `portfolioId === "overview"`, consuming both endpoints via TanStack Query. Business logic lives in the service module, not the routes (project convention). The approved visual is `.superpowers/brainstorm/22132-1780085549/content/digest-design-v6.html` — **that file is the exact markup/visual source of truth for the frontend tasks.**

**Tech Stack:** Python 3 / FastAPI / pandas (backend); React 19 + Vite + Tailwind v4 + TanStack Query + Zustand (frontend). Tests: pytest (hermetic `tests/integration/` fixture pattern), `npx tsc --noEmit`.

**Spec:** `docs/superpowers/specs/2026-05-29-daily-digest-home-design.md`

---

## Conventions for every task
- Python: `#!/usr/bin/env python3`, `from pathlib import Path`, `except Exception as e:` never bare. Import column names from `schema.py`.
- Run backend tests with the project venv active: `python3 -m pytest <path> -v`.
- The digest scopes to portfolios that are **active (`active: true`) AND live (`not state.paper_mode`)** — both for the book aggregation and for the displayed comparison list. This mirrors the existing `/overview` `not state.paper_mode` filter. Paper-mode portfolios are excluded entirely (not shown, not summed). Also respect `exclude_from_aggregates` for book totals. (Mode is `config.json["mode"] = "live"|"paper"`, read via `is_paper_mode(portfolio_id)`. All 6 active portfolios are currently live.)
- Commit after each task. We are on branch `feature/daily-digest-home`.

---

## File structure

**Backend (create)**
- `scripts/digest_service.py` — all aggregation logic: `build_digest()`, `build_book_curve()`, `derive_trend()`, `compute_posture()`, `build_recap()`, `build_digest_narrative()`.
- `api/routes/digest.py` — two routes: `GET /api/digest`, `GET /api/digest/narrative`.
- `tests/test_digest_service.py` — unit tests for the service.
- `tests/integration/test_digest_api.py` — TestClient route tests.

**Backend (modify)**
- `api/main.py` — register the digest router.

**Frontend (create, under `dashboard/src/components/Digest/`)**
- `DailyDigest.tsx`, `BookHero.tsx`, `GScottRead.tsx`, `PortfolioCompare.tsx`, `SinceYesterdayStrip.tsx`, `digest.css` (scoped styles ported from v6).

**Frontend (modify)**
- `dashboard/src/lib/types.ts` — `DigestData`, `DigestNarrative` types.
- `dashboard/src/lib/api.ts` — `getDigest()`, `getDigestNarrative()`.
- `dashboard/src/hooks/useDigest.ts` — `useDigest()`, `useDigestNarrative()` (create).
- `dashboard/src/App.tsx` — render `<DailyDigest/>` instead of `<OverviewPage/>` on the overview route.

---

## PHASE A — Backend aggregation

### Task 1: digest_service book rollup

**Files:**
- Create: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import digest_service


def test_book_rollup_sums_provided_rows_and_counts_health():
    # `_roll_up_book` sums the rows it's given (live-filtering happens upstream
    # in build_digest — see Task 6). Two live, non-excluded portfolios.
    rows = [
        {"id": "max", "equity": 5_000_000.0, "day_pnl": 12_000.0, "total_return_pct": 18.4, "exclude": False},
        {"id": "gov-infra", "equity": 1_000_000.0, "day_pnl": 6_420.0, "total_return_pct": 9.3, "exclude": False},
    ]
    book = digest_service._roll_up_book(rows)
    assert book["equity"] == 6_000_000.0
    assert book["day_pnl"] == 18_420.0
    assert book["health"]["green"] == 2
    assert book["health"]["red"] == 0


def test_book_rollup_respects_exclude_from_aggregates():
    rows = [
        {"id": "max", "equity": 5_000_000.0, "day_pnl": 10.0, "total_return_pct": 1.0, "exclude": False},
        {"id": "max2", "equity": 4_960_000.0, "day_pnl": 5.0, "total_return_pct": 1.0, "exclude": True},
    ]
    book = digest_service._roll_up_book(rows)
    assert book["equity"] == 5_000_000.0  # max2 excluded
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: FAIL — `AttributeError: module 'digest_service' has no attribute '_roll_up_book'`

- [ ] **Step 3: Write minimal implementation**

```python
#!/usr/bin/env python3
"""Aggregation logic for the Daily Digest home screen.

Composes existing PortfolioState data into a single payload for GET /api/digest.
Aggregates ACTIVE portfolios (active: true) and respects exclude_from_aggregates,
but — unlike /overview — does NOT filter out paper_mode (the whole system is paper).
"""
import math
from pathlib import Path


def _f(v, default=0.0):
    """NaN/inf-safe float coercion (mirrors api/routes/portfolios.py)."""
    try:
        fv = float(v)
        return default if math.isnan(fv) or math.isinf(fv) else fv
    except Exception:
        return default


def _roll_up_book(rows: list[dict]) -> dict:
    """rows: per-portfolio dicts with equity/day_pnl/total_return_pct/exclude."""
    included = [r for r in rows if not r.get("exclude")]
    equity = round(sum(_f(r["equity"]) for r in included), 2)
    day_pnl = round(sum(_f(r["day_pnl"]) for r in included), 2)
    green = sum(1 for r in included if _f(r["total_return_pct"]) >= 0)
    red = sum(1 for r in included if _f(r["total_return_pct"]) < 0)
    prev_equity = equity - day_pnl
    day_pnl_pct = round((day_pnl / prev_equity * 100), 2) if prev_equity > 0 else 0.0
    return {
        "equity": equity,
        "day_pnl": day_pnl,
        "day_pnl_pct": day_pnl_pct,
        "health": {"green": green, "red": red},
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): book rollup over active portfolios (paper-inclusive)"
```

---

### Task 2: per-portfolio comparison rows + trend derivation

**Files:**
- Modify: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
def test_derive_trend_from_sparkline_and_alpha():
    rising = [100, 101, 103, 106, 110]
    falling = [110, 106, 103, 101, 98]
    flat = [100, 100.2, 99.9, 100.1, 100.0]
    assert digest_service.derive_trend(rising, vs_bench_pct=12.0) == "ahead"
    assert digest_service.derive_trend(falling, vs_bench_pct=-21.0) == "fading"
    assert digest_service.derive_trend(flat, vs_bench_pct=-0.5) == "flat"


def test_derive_trend_handles_short_series():
    assert digest_service.derive_trend([], vs_bench_pct=0.0) == "flat"
    assert digest_service.derive_trend([100.0], vs_bench_pct=0.0) == "flat"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py::test_derive_trend_from_sparkline_and_alpha -v`
Expected: FAIL — `AttributeError: ... 'derive_trend'`

- [ ] **Step 3: Write minimal implementation** (append to `digest_service.py`)

```python
def derive_trend(sparkline: list[float], vs_bench_pct: float) -> str:
    """ahead / flat / fading from 30d slope + benchmark alpha.

    Slope = last vs first over the series. Combined with alpha sign:
      - clearly positive slope OR strong positive alpha → "ahead"
      - clearly negative slope OR strong negative alpha → "fading"
      - otherwise → "flat"
    """
    if not sparkline or len(sparkline) < 2:
        return "flat"
    first, last = _f(sparkline[0]), _f(sparkline[-1])
    slope_pct = ((last - first) / first * 100) if first > 0 else 0.0
    score = slope_pct + _f(vs_bench_pct)
    if score >= 4.0:
        return "ahead"
    if score <= -4.0:
        return "fading"
    return "flat"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): trend derivation (ahead/flat/fading)"
```

---

### Task 3: combined book curve + SPY line

**Files:**
- Modify: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
import pandas as pd


def test_build_book_curve_aligns_and_normalizes(monkeypatch):
    # Two portfolios' daily snapshots keyed by date.
    snaps = {
        "max":      pd.DataFrame({"date": ["2026-05-01", "2026-05-02"], "total_equity": [100.0, 110.0]}),
        "gov-infra":pd.DataFrame({"date": ["2026-05-01", "2026-05-02"], "total_equity": [50.0, 55.0]}),
    }
    # SPY closes for the same dates, indexed to 100 at the start.
    spy = pd.Series([400.0, 408.0], index=pd.to_datetime(["2026-05-01", "2026-05-02"]))
    monkeypatch.setattr(digest_service, "_fetch_spy_series", lambda start, end: spy)

    curve = digest_service.build_book_curve(snaps, range_key="ALL")
    # Book starts at 150 → normalized to 100; day 2 = 165 → 110.0
    assert curve["book"][0] == 100.0
    assert round(curve["book"][-1], 1) == 110.0
    # SPY normalized: 400→100, 408→102.0
    assert curve["spy"][0] == 100.0
    assert round(curve["spy"][-1], 1) == 102.0
    assert curve["range"] == "ALL"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py::test_build_book_curve_aligns_and_normalizes -v`
Expected: FAIL — `AttributeError: ... 'build_book_curve'`

- [ ] **Step 3: Write minimal implementation** (append)

```python
import pandas as pd

_RANGE_DAYS = {"1W": 7, "1M": 30, "3M": 90, "YTD": None, "ALL": None}


def _fetch_spy_series(start: str, end: str) -> "pd.Series":
    """SPY daily closes between start/end (inclusive). Isolated for test mocking."""
    from yf_session import cached_download
    df = cached_download("SPY", start=start, end=end)
    if df is None or df.empty:
        return pd.Series(dtype=float)
    close = df["Close"] if "Close" in df.columns else df.iloc[:, 0]
    close.index = pd.to_datetime(close.index)
    return close


def build_book_curve(snapshots_by_pid: dict, range_key: str = "3M") -> dict:
    """Sum per-portfolio total_equity by date, normalize to 100, overlay SPY."""
    frames = []
    for pid, df in snapshots_by_pid.items():
        if df is None or df.empty or "total_equity" not in df.columns:
            continue
        s = df.set_index(pd.to_datetime(df["date"]))["total_equity"].astype(float)
        frames.append(s.rename(pid))
    if not frames:
        return {"range": range_key, "book": [], "spy": []}
    book = pd.concat(frames, axis=1).sort_index().ffill().dropna(how="all").sum(axis=1)

    days = _RANGE_DAYS.get(range_key)
    if days:
        book = book.tail(days)

    if book.empty:
        return {"range": range_key, "book": [], "spy": []}

    base = book.iloc[0] or 1.0
    book_norm = (book / base * 100).round(3)

    start = book.index[0].strftime("%Y-%m-%d")
    end = book.index[-1].strftime("%Y-%m-%d")
    spy_raw = _fetch_spy_series(start, end)
    if spy_raw.empty:
        spy_norm = []
    else:
        spy_aligned = spy_raw.reindex(book.index, method="ffill").bfill()
        spy_base = spy_aligned.iloc[0] or 1.0
        spy_norm = (spy_aligned / spy_base * 100).round(3).tolist()

    return {"range": range_key, "book": book_norm.tolist(), "spy": spy_norm}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): combined book curve normalized vs SPY"
```

---

### Task 4: per-portfolio vs-benchmark (configured benchmark)

**Files:**
- Modify: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
def test_vs_bench_uses_configured_symbol(monkeypatch):
    # microcap benchmark is ^RUT; max is SPY (default).
    cfg_micro = {"benchmark_symbol": "^RUT"}
    cfg_max = {}
    assert digest_service.bench_symbol(cfg_micro) == "^RUT"
    assert digest_service.bench_symbol(cfg_max) == "SPY"


def test_vs_bench_pct_is_total_return_minus_bench_return(monkeypatch):
    # portfolio total return 31%, benchmark return 7% → alpha 24%
    monkeypatch.setattr(digest_service, "_bench_return_pct", lambda sym, snaps: 7.0)
    snaps = pd.DataFrame({"date": ["2026-01-01", "2026-05-01"], "total_equity": [100, 131]})
    alpha = digest_service.vs_bench_pct(total_return_pct=31.0, bench="^RUT", snapshots=snaps)
    assert round(alpha, 1) == 24.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py::test_vs_bench_uses_configured_symbol -v`
Expected: FAIL — `AttributeError: ... 'bench_symbol'`

- [ ] **Step 3: Write minimal implementation** (append)

```python
def bench_symbol(config: dict) -> str:
    """Each portfolio's configured benchmark; default SPY."""
    return config.get("benchmark_symbol") or "SPY"


def _bench_return_pct(symbol: str, snapshots: "pd.DataFrame") -> float:
    """Benchmark total return % over the snapshot window. Isolated for mocking."""
    if snapshots is None or snapshots.empty:
        return 0.0
    start = pd.to_datetime(snapshots["date"]).min().strftime("%Y-%m-%d")
    end = pd.to_datetime(snapshots["date"]).max().strftime("%Y-%m-%d")
    s = _fetch_spy_series_for(symbol, start, end)
    if s is None or len(s) < 2:
        return 0.0
    first, last = float(s.iloc[0]), float(s.iloc[-1])
    return round((last - first) / first * 100, 2) if first > 0 else 0.0


def _fetch_spy_series_for(symbol: str, start: str, end: str) -> "pd.Series":
    from yf_session import cached_download
    df = cached_download(symbol, start=start, end=end)
    if df is None or df.empty:
        return pd.Series(dtype=float)
    return (df["Close"] if "Close" in df.columns else df.iloc[:, 0]).astype(float)


def vs_bench_pct(total_return_pct: float, bench: str, snapshots: "pd.DataFrame") -> float:
    """Alpha = portfolio total return − benchmark return over the same window."""
    return round(_f(total_return_pct) - _bench_return_pct(bench, snapshots), 2)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): per-portfolio alpha vs configured benchmark"
```

---

### Task 5: since-yesterday recap

**Files:**
- Modify: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
def test_build_recap_classifies_buys_and_sells():
    txns = pd.DataFrame({
        "date": ["2026-05-29", "2026-05-29", "2026-05-28"],
        "ticker": ["NVDA", "INTC", "OLD"],
        "action": ["BUY", "SELL", "BUY"],
        "total_value": [50000.0, 30000.0, 9999.0],
        "reason": ["SIGNAL", "STOP_LOSS", "SIGNAL"],
    })
    recap = digest_service.build_recap(
        txns_by_pid={"max": txns}, since="2026-05-29",
        movers=[{"ticker": "CRDO", "pct": 9.1}, {"ticker": "HUT", "pct": -7.2}],
        regime={"label": "SIDEWAYS", "risk": 41, "risk_prev": 47},
    )
    assert recap["buys"]["count"] == 1     # only 2026-05-29 BUY counts
    assert recap["exits"]["count"] == 1
    assert recap["swings"][0]["ticker"] == "CRDO"
    assert recap["regime"]["label"] == "SIDEWAYS"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py::test_build_recap_classifies_buys_and_sells -v`
Expected: FAIL — `AttributeError: ... 'build_recap'`

- [ ] **Step 3: Write minimal implementation** (append)

```python
def build_recap(txns_by_pid: dict, since: str, movers: list[dict], regime: dict) -> dict:
    """Classify trades since `since` (prior session close, YYYY-MM-DD) into buys/exits."""
    buys, exits = [], []
    for pid, df in txns_by_pid.items():
        if df is None or df.empty or "action" not in df.columns:
            continue
        recent = df[df["date"].astype(str) >= since]
        for _, tx in recent.iterrows():
            entry = {"pid": pid, "ticker": str(tx.get("ticker", "")),
                     "value": _f(tx.get("total_value")), "reason": str(tx.get("reason", ""))}
            if str(tx.get("action")) == "BUY":
                buys.append(entry)
            elif str(tx.get("action")) == "SELL":
                exits.append(entry)
    return {
        "buys":  {"count": len(buys),  "items": buys,  "deployed": round(sum(b["value"] for b in buys), 2)},
        "exits": {"count": len(exits), "items": exits},
        "swings": sorted(movers, key=lambda m: abs(_f(m.get("pct"))), reverse=True)[:4],
        "regime": regime,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (8 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): since-yesterday recap (buys/exits/swings/regime)"
```

---

### Task 6: `build_digest()` orchestrator + `GET /api/digest` route

**Files:**
- Modify: `scripts/digest_service.py` (add `build_digest()`)
- Create: `api/routes/digest.py`
- Modify: `api/main.py`
- Test: `tests/integration/test_digest_api.py`

- [ ] **Step 1: Write the failing test**

```python
#!/usr/bin/env python3
from fastapi.testclient import TestClient
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
from main import app

client = TestClient(app)


def test_digest_endpoint_shape():
    r = client.get("/api/digest")
    assert r.status_code == 200
    body = r.json()
    assert "book" in body and "portfolios" in body and "recap" in body
    assert "equity" in body["book"] and "health" in body["book"]
    assert "curve" in body["book"] and "book" in body["book"]["curve"]
    for p in body["portfolios"]:
        assert {"id", "name", "equity", "vs_bench_pct", "bench_symbol", "trend"} <= set(p)


def test_digest_excludes_paper_mode_portfolios(monkeypatch):
    # A paper-mode portfolio must not appear in the digest at all.
    import digest_service as ds

    class _S:  # minimal stub
        def __init__(self, paper): self.paper_mode = paper; self.total_equity = 1.0
        snapshots = __import__("pandas").DataFrame()
        transactions = __import__("pandas").DataFrame()
        positions = __import__("pandas").DataFrame()
        config = {"starting_capital": 1.0}
        all_time_pnl = 0.0
    class _P:
        def __init__(self, pid): self.id = pid; self.name = pid; self.exclude_from_aggregates = False
    # build_digest does lazy `from portfolio_registry import list_portfolios` /
    # `from portfolio_state import load_portfolio_state`, so patch the SOURCE modules.
    import portfolio_registry, portfolio_state
    monkeypatch.setattr(portfolio_registry, "list_portfolios", lambda active_only=True: [_P("live1"), _P("paper1")])
    monkeypatch.setattr(portfolio_state, "load_portfolio_state",
                        lambda fetch_prices, portfolio_id: _S(portfolio_id == "paper1"))
    monkeypatch.setattr(ds, "_fetch_spy_series", lambda s, e: __import__("pandas").Series(dtype=float))
    monkeypatch.setattr(ds, "_book_movers", lambda: [])
    monkeypatch.setattr(ds, "_book_regime", lambda: {"label": "SIDEWAYS", "risk": 0, "risk_prev": 0})
    out = ds.build_digest(range_key="ALL")
    ids = [p["id"] for p in out["portfolios"]]
    assert "live1" in ids and "paper1" not in ids
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/integration/test_digest_api.py -v`
Expected: FAIL — 404 (route not registered)

- [ ] **Step 3a: Add `build_digest()` to `digest_service.py`**

```python
def build_digest(range_key: str = "3M") -> dict:
    """Top-level: load active portfolios, assemble book + portfolios + recap.

    Imports portfolio_state lazily so unit tests of helpers don't require yfinance.
    """
    from datetime import date, timedelta
    from portfolio_registry import list_portfolios
    from portfolio_state import load_portfolio_state

    portfolios = list_portfolios(active_only=True)
    rows, comp, snaps_by_pid, txns_by_pid = [], [], {}, {}
    prev_close = (date.today() - timedelta(days=1)).isoformat()

    for p in portfolios:
        try:
            state = load_portfolio_state(fetch_prices=False, portfolio_id=p.id)
            # Live-mode only: paper-mode portfolios are excluded entirely from the
            # digest (not shown, not summed) — mirrors /overview's not-paper filter.
            if state.paper_mode:
                continue
            snaps = state.snapshots
            spark = [float(v) for v in snaps["total_equity"].tail(30).tolist()] if len(snaps) >= 2 else []
            day_pnl = 0.0
            if len(snaps) >= 1:
                row = snaps.iloc[-1]
                if str(row.get("date", "")).startswith(date.today().isoformat()):
                    day_pnl = _f(row.get("day_pnl"))
            starting = _f(state.config.get("starting_capital", 50000), 50000)
            total_ret = round((_f(getattr(state, "all_time_pnl", 0)) / starting * 100), 2) if starting else 0.0
            bench = bench_symbol(state.config)
            alpha = vs_bench_pct(total_ret, bench, snaps)
            rows.append({"id": p.id, "equity": state.total_equity, "day_pnl": day_pnl,
                         "total_return_pct": total_ret, "exclude": p.exclude_from_aggregates})
            comp.append({"id": p.id, "name": p.name,
                         "strategy": state.config.get("strategy", {}).get("trading_style", ""),
                         "equity": round(state.total_equity, 2),
                         "day_pct": round(day_pnl / state.total_equity * 100, 2) if state.total_equity else 0.0,
                         "total_pct": total_ret, "vs_bench_pct": alpha, "bench_symbol": bench,
                         "sparkline": spark, "trend": derive_trend(spark, alpha)})
            snaps_by_pid[p.id] = snaps
            txns_by_pid[p.id] = state.transactions
        except Exception as e:
            comp.append({"id": p.id, "name": p.name, "error": str(e)})

    book = _roll_up_book(rows)
    book["curve"] = build_book_curve(snaps_by_pid, range_key)
    book["vs_spy_alltime_pct"] = _book_vs_spy(book["curve"])
    book["vs_spy_today_pct"] = 0.0  # refined later if needed; safe default
    regime = _book_regime()
    recap = build_recap(txns_by_pid, since=prev_close, movers=_book_movers(), regime=regime)
    comp.sort(key=lambda c: c.get("vs_bench_pct", -999), reverse=True)
    return {"book": book, "portfolios": comp, "recap": recap}


def _book_vs_spy(curve: dict) -> float:
    b, s = curve.get("book", []), curve.get("spy", [])
    if not b or not s:
        return 0.0
    return round((b[-1] - 100) - (s[-1] - 100), 2)


def _book_regime() -> dict:
    try:
        from market_regime import detect_regime
        r = detect_regime()
        return {"label": getattr(r, "value", str(r)), "risk": 0, "risk_prev": 0}
    except Exception:
        return {"label": "UNKNOWN", "risk": 0, "risk_prev": 0}


def _book_movers() -> list[dict]:
    """Top/bottom day movers across active portfolios (best-effort, never raises)."""
    try:
        from portfolio_registry import list_portfolios
        from portfolio_state import load_portfolio_state
        out = []
        for p in list_portfolios(active_only=True):
            st = load_portfolio_state(fetch_prices=False, portfolio_id=p.id)
            pos = st.positions
            if len(pos) and "day_change_pct" in pos.columns:
                for _, r in pos.iterrows():
                    out.append({"ticker": str(r["ticker"]), "pct": _f(r.get("day_change_pct"))})
        return out
    except Exception:
        return []
```

> Note: `_book_regime` risk fields are placeholder zeros wired to a real source in Task 7 if `risk_scoreboard` is cheap to call; otherwise leave 0 and the frontend hides the "down from N" clause when `risk == 0`.

- [ ] **Step 3b: Create `api/routes/digest.py`**

```python
#!/usr/bin/env python3
from fastapi import APIRouter, Query
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import digest_service
from deps import serialize

router = APIRouter(prefix="/api", tags=["digest"])


@router.get("/digest")
def get_digest(range: str = Query("3M", pattern="^(1W|1M|3M|YTD|ALL)$")):
    return serialize(digest_service.build_digest(range_key=range))
```

- [ ] **Step 3c: Register router in `api/main.py`**

Find the block where routers are imported and `app.include_router(...)` is called, and add:

```python
from routes import digest as digest_routes
app.include_router(digest_routes.router)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/integration/test_digest_api.py -v`
Expected: PASS (1 passed). If yfinance network calls slow the test, set `YF_CACHE_TTL_SECONDS=999999` and pre-warm, or mock `digest_service._fetch_spy_series`.

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py api/routes/digest.py api/main.py tests/integration/test_digest_api.py
git commit -m "feat(digest): GET /api/digest aggregation endpoint"
```

---

## PHASE B — Structured narrative

### Task 7: deterministic posture

**Files:**
- Modify: `scripts/digest_service.py`
- Test: `tests/test_digest_service.py`

- [ ] **Step 1: Write the failing test**

```python
def test_compute_posture_maps_regime_and_exposure():
    # Bull regime + high deployment + positive alpha → risk-on (>0.6)
    p = digest_service.compute_posture(regime="BULL", deployed_pct=85.0, book_alpha=4.2)
    assert p["value"] > 0.6 and "risk-on" in p["label"].lower()
    # Bear + low deployment → defensive (<0.4)
    d = digest_service.compute_posture(regime="BEAR", deployed_pct=20.0, book_alpha=-1.0)
    assert d["value"] < 0.4
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_digest_service.py::test_compute_posture_maps_regime_and_exposure -v`
Expected: FAIL — `AttributeError: ... 'compute_posture'`

- [ ] **Step 3: Write minimal implementation** (append)

```python
def compute_posture(regime: str, deployed_pct: float, book_alpha: float) -> dict:
    """Deterministic 0..1 posture (0=defensive, 1=aggressive) + label."""
    regime_base = {"BULL": 0.72, "SIDEWAYS": 0.5, "BEAR": 0.28}.get((regime or "").upper(), 0.5)
    exposure = max(0.0, min(1.0, _f(deployed_pct) / 100.0))
    alpha_tilt = max(-0.1, min(0.1, _f(book_alpha) / 100.0))
    value = max(0.0, min(1.0, regime_base * 0.6 + exposure * 0.4 + alpha_tilt))
    if value >= 0.6:
        label = "Risk-on · leaning momentum"
    elif value <= 0.4:
        label = "Defensive · capital-preserving"
    else:
        label = "Balanced · selective"
    return {"value": round(value, 2), "label": label}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_digest_service.py -v`
Expected: PASS (9 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py tests/test_digest_service.py
git commit -m "feat(digest): deterministic posture computation"
```

---

### Task 8: structured narrative + `GET /api/digest/narrative`

**Files:**
- Modify: `scripts/digest_service.py` (add `build_digest_narrative()`)
- Modify: `api/routes/digest.py`
- Test: `tests/integration/test_digest_api.py`

- [ ] **Step 1: Write the failing test**

```python
def test_digest_narrative_parses_json(monkeypatch):
    import digest_service as ds
    fake = ('{"thesis":"Momentum is working.","body":"defense-tech leads.",'
            '"callout":"Watch microcap.","working":["defense-tech"],"watching":["microcap"]}')
    monkeypatch.setattr(ds, "_call_claude_json", lambda prompt: fake)
    out = ds.build_digest_narrative(digest={"book": {"health": {"green": 4, "red": 2}},
                                            "portfolios": [], "recap": {}},
                                    posture={"value": 0.74, "label": "Risk-on · leaning momentum"})
    assert out["thesis"].startswith("Momentum")
    assert out["posture"] == 0.74
    assert out["working"] == ["defense-tech"]


def test_digest_narrative_falls_back_on_bad_json(monkeypatch):
    import digest_service as ds
    monkeypatch.setattr(ds, "_call_claude_json", lambda prompt: "not json at all")
    out = ds.build_digest_narrative(digest={"book": {"health": {"green": 4, "red": 2}},
                                            "portfolios": [], "recap": {}},
                                    posture={"value": 0.5, "label": "Balanced · selective"})
    assert "thesis" in out and out["thesis"]   # deterministic fallback, never blank
    assert out["posture"] == 0.5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/integration/test_digest_api.py::test_digest_narrative_parses_json -v`
Expected: FAIL — `AttributeError: ... 'build_digest_narrative'`

- [ ] **Step 3a: Append to `digest_service.py`**

```python
import json
import logging


def _call_claude_json(prompt: str) -> str:
    """Single Claude call returning raw text. Isolated for test mocking."""
    import anthropic
    from schema import CLAUDE_MODEL
    client = anthropic.Anthropic(timeout=180.0)
    msg = client.messages.create(model=CLAUDE_MODEL, max_tokens=900,
                                 messages=[{"role": "user", "content": prompt}])
    return msg.content[0].text


def _clean_json(text: str) -> dict:
    """Strip markdown fences / prose, parse the first JSON object. Raises on failure."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1] if t.count("```") >= 2 else t
        t = t.replace("json", "", 1).strip() if t.lower().startswith("json") else t
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object")
    return json.loads(t[start:end + 1])


def _narrative_fallback(digest: dict, posture: dict) -> dict:
    h = digest.get("book", {}).get("health", {})
    ports = [p for p in digest.get("portfolios", []) if "vs_bench_pct" in p]
    best = max(ports, key=lambda p: p["vs_bench_pct"], default=None)
    worst = min(ports, key=lambda p: p["vs_bench_pct"], default=None)
    thesis = f"{h.get('green', 0)} of {h.get('green', 0) + h.get('red', 0)} strategies are ahead."
    body = (f"{best['name']} leads the book." if best else "Book holding steady.")
    return {"thesis": thesis, "body": body,
            "callout": (f"{worst['name']} is the laggard — worth watching." if worst else ""),
            "working": [best["name"]] if best else [],
            "watching": [worst["name"]] if worst else []}


def build_digest_narrative(digest: dict, posture: dict) -> dict:
    """Structured book-level narrative. Never raises; falls back deterministically."""
    prompt = _build_digest_narrative_prompt(digest, posture)
    try:
        parsed = _clean_json(_call_claude_json(prompt))
    except Exception as e:
        logging.warning("digest narrative failed, using fallback: %s", e)
        parsed = _narrative_fallback(digest, posture)
    parsed.setdefault("working", [])
    parsed.setdefault("watching", [])
    parsed["posture"] = posture.get("value", 0.5)
    parsed["posture_label"] = posture.get("label", "")
    return parsed


def _build_digest_narrative_prompt(digest: dict, posture: dict) -> str:
    book = digest.get("book", {})
    lines = "\n".join(
        f"  {p.get('name')}: total {p.get('total_pct')}%, vs {p.get('bench_symbol')} {p.get('vs_bench_pct')}%, trend {p.get('trend')}"
        for p in digest.get("portfolios", []) if "total_pct" in p)
    recap = digest.get("recap", {})
    return f"""You are GScott, the trading system's daily analyst. Read the whole book and explain it in plain English.

BOOK: equity ${book.get('equity')}, day P&L ${book.get('day_pnl')} ({book.get('day_pnl_pct')}%), {book.get('health', {}).get('green')} green / {book.get('health', {}).get('red')} red, vs SPY all-time {book.get('vs_spy_alltime_pct')}%.
POSTURE: {posture.get('label')} ({posture.get('value')}).
PORTFOLIOS:
{lines}
SINCE YESTERDAY: {recap.get('buys', {}).get('count', 0)} buys, {recap.get('exits', {}).get('count', 0)} exits; regime {recap.get('regime', {}).get('label')}.

Return ONLY a JSON object, no markdown, with keys:
  "thesis": one punchy sentence — the headline take on the whole book.
  "body": 2-3 sentences synthesizing what's carrying the book and why.
  "callout": one sentence naming the single strategy worth questioning.
  "working": array of portfolio names that are carrying the book.
  "watching": array of portfolio name(s) to question.
Write in second person ("your book"). Be specific with names and numbers.""".strip()
```

- [ ] **Step 3b: Add route to `api/routes/digest.py`**

```python
@router.get("/digest/narrative")
def get_digest_narrative(range: str = Query("3M", pattern="^(1W|1M|3M|YTD|ALL)$")):
    d = digest_service.build_digest(range_key=range)
    book = d["book"]
    deployed = 0.0  # optional: compute book deployed_pct if cheap; 0 is a safe posture input
    posture = digest_service.compute_posture(
        regime=d["recap"].get("regime", {}).get("label", "SIDEWAYS"),
        deployed_pct=deployed, book_alpha=book.get("vs_spy_alltime_pct", 0.0))
    return serialize(digest_service.build_digest_narrative(d, posture))
```

> Add 10-minute in-memory caching mirroring `api/routes/system.py` (`_narrative_cache` keyed by date+range) once correctness is verified — same pattern, optional in this task.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/integration/test_digest_api.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/digest_service.py api/routes/digest.py tests/integration/test_digest_api.py
git commit -m "feat(digest): structured GScott narrative with deterministic fallback"
```

---

## PHASE C — Frontend

> **Visual source of truth:** `.superpowers/brainstorm/22132-1780085549/content/digest-design-v6.html`. Port its markup and CSS into React/`digest.css`, **swapping all hard-coded colors/fonts for the app's CSS variables** from `dashboard/src/index.css` (`var(--accent)`, `var(--green)`, `var(--red)`, `var(--text-*)`, `var(--surface-*)`, `var(--font-mono)`, etc.). The mockup already uses matching values; reference the real vars so light mode and theming work.

### Task 9: types, api fetchers, hooks

**Files:**
- Modify: `dashboard/src/lib/types.ts`
- Modify: `dashboard/src/lib/api.ts`
- Create: `dashboard/src/hooks/useDigest.ts`

- [ ] **Step 1: Add types** to `types.ts`

```ts
export interface DigestPortfolio {
  id: string; name: string; strategy?: string; equity: number;
  day_pct: number; total_pct: number; vs_bench_pct: number; bench_symbol: string;
  sparkline: number[]; trend: "ahead" | "flat" | "fading"; error?: string;
}
export interface DigestData {
  book: {
    equity: number; day_pnl: number; day_pnl_pct: number;
    health: { green: number; red: number };
    vs_spy_alltime_pct: number; vs_spy_today_pct: number;
    curve: { range: string; book: number[]; spy: number[] };
  };
  portfolios: DigestPortfolio[];
  recap: {
    buys: { count: number; deployed: number; items: any[] };
    exits: { count: number; items: any[] };
    swings: { ticker: string; pct: number }[];
    regime: { label: string; risk: number; risk_prev: number };
  };
}
export interface DigestNarrative {
  thesis: string; body: string; callout: string;
  posture: number; posture_label: string;
  working: string[]; watching: string[];
}
```

- [ ] **Step 2: Add fetchers** to `api.ts` (match the file's existing fetch style)

```ts
export const getDigest = (range = "3M"): Promise<DigestData> =>
  fetch(`${API}/api/digest?range=${range}`).then(r => r.json());
export const getDigestNarrative = (range = "3M"): Promise<DigestNarrative> =>
  fetch(`${API}/api/digest/narrative?range=${range}`).then(r => r.json());
```

- [ ] **Step 3: Create `useDigest.ts`**

```ts
import { useQuery } from "@tanstack/react-query";
import { getDigest, getDigestNarrative } from "../lib/api";

export const useDigest = (range = "3M") =>
  useQuery({ queryKey: ["digest", range], queryFn: () => getDigest(range), staleTime: 45_000 });

export const useDigestNarrative = (range = "3M") =>
  useQuery({ queryKey: ["digest-narrative", range], queryFn: () => getDigestNarrative(range), staleTime: 600_000 });
```

- [ ] **Step 4: Verify types compile**

Run: `cd dashboard && npx tsc --noEmit`
Expected: no new errors referencing these files.

- [ ] **Step 5: Commit**

```bash
git add dashboard/src/lib/types.ts dashboard/src/lib/api.ts dashboard/src/hooks/useDigest.ts
git commit -m "feat(digest): frontend types, fetchers, query hooks"
```

---

### Task 10: BookHero component

**Files:**
- Create: `dashboard/src/components/Digest/BookHero.tsx`
- Create: `dashboard/src/components/Digest/digest.css`

- [ ] **Step 1: Create `digest.css`** — port the `.v6` styles from the v6 mockup, renaming the root class to `.digest`, and replace literal colors/fonts with `var(--*)` tokens from `index.css`. Include the aurora, chart, narrative, table, and timeline-strip styles. Gate `@keyframes` usage behind `@media (prefers-reduced-motion: no-preference)`.

- [ ] **Step 2: Create `BookHero.tsx`**

```tsx
import type { DigestData } from "../../lib/types";

const fmt$ = (n: number) => "$" + Math.round(n).toLocaleString();
const RANGES = ["1W", "1M", "3M", "YTD", "ALL"] as const;

export default function BookHero({ data, range, onRange }:
  { data: DigestData["book"]; range: string; onRange: (r: string) => void }) {
  const { book, spy } = data.curve;
  const pts = (arr: number[]) => {
    if (arr.length < 2) return "";
    const max = Math.max(...arr), min = Math.min(...arr), span = max - min || 1;
    return arr.map((v, i) =>
      `${(i / (arr.length - 1)) * 600},${118 - ((v - min) / span) * 92 - 13}`).join(" ");
  };
  const up = data.day_pnl >= 0;
  return (
    <div className="reg r1">
      <div className="left">
        <div className="lbl">Total Book · {data.health.green + data.health.red} active</div>
        <div className="big mono">{fmt$(data.equity)}</div>
        <div className={`day ${up ? "grn" : "red"}`}>
          <span className="mono">{up ? "+" : ""}{fmt$(data.day_pnl)}</span>
          <span className="t1">·</span>
          <span className="mono">{up ? "+" : ""}{data.day_pnl_pct}%</span> <span className="t1">today</span>
        </div>
        <div className="chips">
          <div className="chip"><div className="k">Health</div>
            <div className="v"><span className="grn">{data.health.green}</span><span className="t0"> / </span><span className="red">{data.health.red}</span></div></div>
          <div className="chip"><div className="k">vs SPY · all-time</div>
            <div className={`v mono ${data.vs_spy_alltime_pct >= 0 ? "grn" : "red"}`}>{data.vs_spy_alltime_pct >= 0 ? "+" : ""}{data.vs_spy_alltime_pct}%</div></div>
          <div className="chip"><div className="k">vs SPY · today</div>
            <div className="v acc mono">{data.vs_spy_today_pct >= 0 ? "+" : ""}{data.vs_spy_today_pct}%</div></div>
        </div>
      </div>
      <div className="chartwrap">
        <div className="charttop">
          <div className="legend"><span><i style={{ background: "var(--green)" }} />You</span><span><i className="dashed" />SPY</span></div>
          <div className="ranges">{RANGES.map(r =>
            <span key={r} className={r === range ? "on" : ""} onClick={() => onRange(r)}>{r}</span>)}</div>
        </div>
        <div className="chartbox">
          <div className="delta">▲ {up ? "+" : ""}{fmt$(data.day_pnl)}</div>
          <svg className="chart" viewBox="0 0 600 118" preserveAspectRatio="none">
            {spy.length >= 2 && <polyline points={pts(spy)} fill="none" stroke="rgba(255,255,255,.26)" strokeWidth="1.5" strokeDasharray="5 5" />}
            {book.length >= 2 && <polyline points={pts(book)} fill="none" stroke="var(--green)" strokeWidth="2.6" strokeLinejoin="round" strokeLinecap="round" className="curveline" />}
          </svg>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: Verify compile**

Run: `cd dashboard && npx tsc --noEmit`
Expected: no new errors.

- [ ] **Step 4: Commit**

```bash
git add dashboard/src/components/Digest/BookHero.tsx dashboard/src/components/Digest/digest.css
git commit -m "feat(digest): BookHero region (equity + you-vs-SPY curve)"
```

---

### Task 11: GScottRead component

**Files:**
- Create: `dashboard/src/components/Digest/GScottRead.tsx`

- [ ] **Step 1: Create `GScottRead.tsx`** — port the v6 `.nar` block. Render `narrative.thesis` (with the highlight span on a key phrase — render the whole thesis, no parsing), `narrative.body`, the red `.callout` from `narrative.callout`, the posture gauge thumb at `left: ${narrative.posture * 100}%`, the `posture_label`, and Working/Watching tags from `narrative.working`/`narrative.watching`.

```tsx
import type { DigestNarrative } from "../../lib/types";

export default function GScottRead({ n, time }: { n?: DigestNarrative; time: string }) {
  if (!n) return <div className="reg"><div className="lbl">GScott's read</div><div className="nar skeleton" style={{ height: 220 }} /></div>;
  return (
    <div className="reg">
      <div className="lbl">GScott's read</div>
      <div className="nar">
        <div className="head">
          <div className="ava">G</div>
          <div><div className="who">GScott</div><div className="sub">Daily intelligence · the whole book, in plain English</div></div>
          <div className="live"><i />Live read · {time}</div>
        </div>
        <div className="body">
          <div className="main">
            <div className="thesis">{n.thesis}</div>
            <p>{n.body}</p>
            {n.callout && <div className="callout"><div className="cdot" /><div className="ctx">{n.callout}</div></div>}
          </div>
          <div className="vr" />
          <div className="rail">
            <div className="posture">{n.posture_label}</div>
            <div className="gauge">
              <div className="grow"><span>Defensive</span><span>Neutral</span><span>Aggressive</span></div>
              <div className="gtrack"><div className="gthumb" style={{ left: `${Math.round(n.posture * 100)}%` }} /></div>
            </div>
            <div className="tag"><div className="meta"><div className="h">Working</div><div className="v grn">{n.working.join(" · ")}</div></div></div>
            <div className="tag"><div className="meta"><div className="h">Watching</div><div className="v red">{n.watching.join(" · ")}</div></div></div>
          </div>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Verify compile** — `cd dashboard && npx tsc --noEmit` → no new errors.

- [ ] **Step 3: Commit**

```bash
git add dashboard/src/components/Digest/GScottRead.tsx
git commit -m "feat(digest): GScottRead full-width narrative panel"
```

---

### Task 12: PortfolioCompare component (+ Grid toggle)

**Files:**
- Create: `dashboard/src/components/Digest/PortfolioCompare.tsx`

- [ ] **Step 1: Create `PortfolioCompare.tsx`** — port the v6 `.colhdr`/`.prow` table. Map `data.portfolios` to ranked rows (index+1 → `01`..), leader class on index 0, the diverging vs-bench bar (positive → fill right of midpoint green; negative → left of midpoint red, width ∝ |alpha| capped), a sparkline polyline from `p.sparkline`, and a trend pill (`up`/`fl`/`dn` from `p.trend`). Include the sort segmented control (client-side sort) and a "Grid view" toggle that calls an `onGrid` prop.

```tsx
import { useState } from "react";
import type { DigestPortfolio } from "../../lib/types";

const SORTS = ["Working", "Today", "Equity", "vs SPY", "Name"] as const;
const fmtM = (n: number) => n >= 1e6 ? `$${(n / 1e6).toFixed(2)}M` : `$${Math.round(n / 1e3)}k`;
const sgn = (v: number) => (v >= 0 ? "+" : "") + v + "%";

function sparkPts(arr: number[]) {
  if (arr.length < 2) return "";
  const max = Math.max(...arr), min = Math.min(...arr), span = max - min || 1;
  return arr.map((v, i) => `${(i / (arr.length - 1)) * 84},${26 - ((v - min) / span) * 23 - 1}`).join(" ");
}

export default function PortfolioCompare({ rows, onGrid }: { rows: DigestPortfolio[]; onGrid: () => void }) {
  const [sort, setSort] = useState<string>("Working");
  const sorted = [...rows].sort((a, b) => {
    switch (sort) {
      case "Today": return b.day_pct - a.day_pct;
      case "Equity": return b.equity - a.equity;
      case "vs SPY": return b.vs_bench_pct - a.vs_bench_pct;
      case "Name": return a.name.localeCompare(b.name);
      default: return b.vs_bench_pct - a.vs_bench_pct; // "Working"
    }
  });
  const cls = (v: number) => (v >= 0 ? "grn" : "red");
  return (
    <div className="reg">
      <div className="r3head">
        <div className="sorts">{SORTS.map(s =>
          <span key={s} className={s === sort ? "on" : ""} onClick={() => setSort(s)}>{s}</span>)}</div>
        <div className="gridtoggle" onClick={onGrid}>▦ Grid view</div>
      </div>
      <div className="colhdr"><div>#</div><div>Portfolio</div><div>Equity</div><div>Today</div><div>Total</div><div>vs Bench</div><div style={{ textAlign: "right" }}>30d</div><div>Trend</div></div>
      {sorted.map((p, i) => {
        const pill = p.trend === "ahead" ? "up" : p.trend === "fading" ? "dn" : "fl";
        const w = Math.min(44, Math.abs(p.vs_bench_pct));
        return (
          <div className={`prow ${i === 0 ? "leader" : ""}`} key={p.id}>
            <div className="rank">{String(i + 1).padStart(2, "0")}</div>
            <div><div className="pname">{p.name}</div><div className="pstrat">{p.strategy}</div></div>
            <div className="num mono">{fmtM(p.equity)}</div>
            <div className={`num ${cls(p.day_pct)}`}>{sgn(p.day_pct)}</div>
            <div className={`num ${cls(p.total_pct)}`}>{sgn(p.total_pct)}</div>
            <div className="vsbar"><span className={`num ${cls(p.vs_bench_pct)}`}>{sgn(p.vs_bench_pct)}</span>
              <span className="track"><span className="fill" style={p.vs_bench_pct >= 0
                ? { left: "50%", right: `${50 - w}%`, background: "var(--green)" }
                : { right: "50%", left: `${50 - w}%`, background: "var(--red)" }} /></span></div>
            <svg className="spark" viewBox="0 0 84 26"><polyline points={sparkPts(p.sparkline)} fill="none"
              stroke={p.trend === "fading" ? "var(--red)" : p.trend === "flat" ? "rgba(255,255,255,.4)" : "var(--green)"} strokeWidth="2" strokeLinecap="round" /></svg>
            <span className={`pill ${pill}`}>{p.trend}</span>
          </div>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 2: Verify compile** — `cd dashboard && npx tsc --noEmit` → no new errors.

- [ ] **Step 3: Commit**

```bash
git add dashboard/src/components/Digest/PortfolioCompare.tsx
git commit -m "feat(digest): PortfolioCompare ranked table + sort + grid toggle"
```

---

### Task 13: SinceYesterdayStrip component

**Files:**
- Create: `dashboard/src/components/Digest/SinceYesterdayStrip.tsx`

- [ ] **Step 1: Create `SinceYesterdayStrip.tsx`** — port the v6 `.tlrow`/`.tlnode` horizontal timeline. Render 4 nodes from `recap`: buys (count + deployed), exits (count), biggest swings (top from `recap.swings`), regime (label + risk, hiding the "down from N" clause when `risk === 0`).

```tsx
import type { DigestData } from "../../lib/types";

export default function SinceYesterdayStrip({ recap }: { recap: DigestData["recap"] }) {
  const swing = recap.swings.map(s => `${s.ticker} ${s.pct >= 0 ? "+" : ""}${s.pct}%`).join(" · ");
  return (
    <div className="reg" style={{ borderBottom: "none" }}>
      <div className="lbl">Since yesterday's close</div>
      <div className="tlrow">
        <div className="tlnode"><div className="dot"><span className="d-grn" /></div>
          <div className="h">{recap.buys.count} buys executed</div>
          <div className="d">Deployed ${Math.round(recap.buys.deployed).toLocaleString()}.</div></div>
        <div className="tlnode"><div className="dot"><span className="d-red" /></div>
          <div className="h">{recap.exits.count} exits</div>
          <div className="d">Stops & take-profits triggered.</div></div>
        <div className="tlnode"><div className="dot"><span className="d-acc" /></div>
          <div className="h">Biggest swings <span className="tm">live</span></div>
          <div className="d mono">{swing}</div></div>
        <div className="tlnode"><div className="dot"><span className="d-out" /></div>
          <div className="h">Regime steady</div>
          <div className="d"><span className="acc">{recap.regime.label}</span>
            {recap.regime.risk > 0 && <> · risk <span className="mono">{recap.regime.risk}</span>{recap.regime.risk_prev > 0 && <>, down from <span className="mono">{recap.regime.risk_prev}</span></>}</>}</div></div>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Verify compile** — `cd dashboard && npx tsc --noEmit` → no new errors.

- [ ] **Step 3: Commit**

```bash
git add dashboard/src/components/Digest/SinceYesterdayStrip.tsx
git commit -m "feat(digest): SinceYesterdayStrip timeline footer"
```

---

### Task 14: DailyDigest orchestrator + App routing

**Files:**
- Create: `dashboard/src/components/Digest/DailyDigest.tsx`
- Modify: `dashboard/src/App.tsx`

- [ ] **Step 1: Create `DailyDigest.tsx`**

```tsx
import { useState } from "react";
import "./digest.css";
import { useDigest, useDigestNarrative } from "../../hooks/useDigest";
import BookHero from "./BookHero";
import GScottRead from "./GScottRead";
import PortfolioCompare from "./PortfolioCompare";
import SinceYesterdayStrip from "./SinceYesterdayStrip";
import OverviewPage from "../OverviewPage"; // reused as the "Grid view" secondary

export default function DailyDigest() {
  const [range, setRange] = useState("3M");
  const [gridView, setGridView] = useState(false);
  const { data, isLoading } = useDigest(range);
  const { data: narrative } = useDigestNarrative(range);
  const now = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  if (gridView) {
    // Secondary view: the preserved 35-card grid. Provide a way back.
    return (
      <div className="digest">
        <div className="reg" style={{ borderBottom: "none" }}>
          <div className="gridtoggle" onClick={() => setGridView(false)}>◂ Back to Digest</div>
        </div>
        <OverviewPage />
      </div>
    );
  }
  if (isLoading || !data) return <div className="digest"><div className="reg skeleton" style={{ height: 600 }} /></div>;

  return (
    <div className="digest">
      <div className="aurora" />
      <BookHero data={data.book} range={range} onRange={setRange} />
      <GScottRead n={narrative} time={now} />
      <PortfolioCompare rows={data.portfolios.filter(p => !p.error)} onGrid={() => setGridView(true)} />
      <SinceYesterdayStrip recap={data.recap} />
    </div>
  );
}
```

- [ ] **Step 2: Modify `App.tsx`** — render `DailyDigest` on the overview route.

Find the line (~123) `) : isOverview ? (` followed by `<OverviewPage />` and replace `<OverviewPage />` with `<DailyDigest />`. Add the import at top: `import DailyDigest from "./components/Digest/DailyDigest";`. Leave the `OverviewPage` import (still used by DailyDigest's grid toggle).

- [ ] **Step 3: Verify compile + run**

Run: `cd dashboard && npx tsc --noEmit` (expect clean), then `./run_dashboard.sh` and open the dashboard. Confirm: digest renders on load, range toggle re-fetches the curve, narrative panel populates, sort works, "Grid view" swaps to the 35-card grid and "Back to Digest" returns. (Project rule: verify in the running app before claiming success.)

- [ ] **Step 4: Commit**

```bash
git add dashboard/src/components/Digest/DailyDigest.tsx dashboard/src/App.tsx
git commit -m "feat(digest): DailyDigest orchestrator + default landing route"
```

---

### Task 15: accessibility & motion polish

**Files:**
- Modify: `dashboard/src/components/Digest/digest.css`

- [ ] **Step 1:** Wrap all animation declarations (aurora, curve glow-pulse, live-dot pulse) so they only run under `@media (prefers-reduced-motion: no-preference)`. Add `:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }` to `.ranges span`, `.sorts span`, `.gridtoggle`, `.prow`, `.tlnode`. Add `cursor: pointer` to those. Ensure muted label text uses `var(--text-1)` (48%) not `var(--text-0)` (32%) for anything carrying meaning.

- [ ] **Step 2:** Add `role="button"`, `tabIndex={0}`, and an `onKeyDown` (Enter/Space) to the clickable range pills, sort pills, grid toggle, rows, and timeline nodes in their components (small edits to Tasks 10/12/13 components).

- [ ] **Step 3: Verify** — `cd dashboard && npx tsc --noEmit` clean; tab through the digest in the browser and confirm visible focus rings; toggle OS "reduce motion" and confirm the aurora/pulses stop.

- [ ] **Step 4: Commit**

```bash
git add dashboard/src/components/Digest/
git commit -m "feat(digest): a11y — focus states, reduced-motion, contrast"
```

---

## Self-review (completed)

**Spec coverage:** Region 1 → Tasks 1,3,10. Region 2 → Tasks 7,8,11. Region 3 → Tasks 2,4,12. Region 4 → Tasks 5,13. New `/api/digest` → Task 6. Structured narrative → Task 8. SPY book / per-portfolio bench (§9.1) → Tasks 3,4. Deterministic posture (§9.2) → Task 7. New endpoint not extending overview (§9.3) → Task 6. Routing replace + Grid preserved + Map/Chart retired (§8) → Task 14. A11y/motion (§7) → Task 15. Live-mode-only scope (active AND not paper) → Tasks 6 (`build_digest` skip + `test_digest_excludes_paper_mode_portfolios`). **No gaps.**

**Placeholder scan:** Two intentional "optional/later" notes (narrative caching in Task 8, regime risk source in Task 6) are explicitly marked optional with safe defaults, not blocking placeholders. All code steps contain real code.

**Type consistency:** `vs_bench_pct`/`bench_symbol` used consistently across service (Task 4/6), types (Task 9), and components (Task 12). `derive_trend`, `compute_posture`, `build_book_curve`, `build_recap`, `build_digest_narrative`, `build_digest` names match between definition and call sites. `DigestData`/`DigestNarrative` shapes match the route payloads.

**Open risk to watch during execution:** the `/api/digest` test (Task 6) hits live yfinance for SPY unless mocked; prefer mocking `_fetch_spy_series` in the integration test or pre-warming the cache. Verify `state.config` exposes `strategy.trading_style` and `all_time_pnl` is available on `PortfolioState` (the overview computes it inline — if `state.all_time_pnl` doesn't exist, reuse the transaction-replay snippet from `portfolios.py:257-278`).
```
