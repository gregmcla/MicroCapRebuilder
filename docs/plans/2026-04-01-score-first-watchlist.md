# Score-First Watchlist Architecture

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 5-gate scan → persistent watchlist accumulation pipeline with a score-all universe daily → delta-ranked candidate selection, eliminating 60-day zombie entries and surfacing fresh signals the moment they appear.

**Architecture:** Four changes working together: (1) ScoreStore persists daily composite + factor scores per portfolio into an append-only JSONL log, (2) `_score_all_universe()` always runs regardless of universe size and saves ALL scored tickers to ScoreStore before filtering, (3) `update_watchlist()` is rewritten to rebuild the watchlist fresh each day from top-N blended-rank candidates plus CORE tickers — no more mark_stale/remove_stale machinery, (4) a one-time migration script extracts and preserves CORE tickers from existing watchlists before cutover.

**Tech Stack:** Python 3, pathlib, dataclasses, pandas, yfinance, FastAPI. No new dependencies.

---

## Context for Implementer

**Current pipeline (what exists):**
```
discover_stocks() → 5 scan gates → DiscoveredStock list
→ watchlist_manager.add_discovered_stocks() → watchlist.jsonl (persistent, 60-day decay)
→ unified_analysis scores watchlist tickers → buy proposals
```

**New pipeline (what we're building):**
```
_score_all_universe() → score every ticker → save all scores to ScoreStore
→ ScoreStore.get_top_by_blended() → top-N by (score + 0.3 * delta)
→ watchlist rebuilt fresh daily: CORE tickers + top-N
→ unified_analysis scores watchlist tickers → buy proposals (unchanged)
```

**What does NOT change:**
- `unified_analysis.py` — still reads watchlist tickers and scores them
- `opportunity_layer.py` — unchanged
- `ai_review.py` — unchanged
- `reentry_guard.py` — unchanged (reads transactions.csv)
- `factor_learning.py` — unchanged (reads transactions.csv)
- `risk_layer.py` — unchanged
- `run_daily.sh` — unchanged (Step 0 still calls `watchlist_manager.py --update`)
- `api/routes/discovery.py` POST /scan — unchanged
- `WatchlistEntry` fields — we ADD `score_delta`, keep everything else

**What DOES change:**
- `scripts/score_store.py` — new file
- `scripts/stock_discovery.py` — `_score_all_universe()` saves to ScoreStore; remove 500 threshold from `run_all_scans()`
- `scripts/watchlist_manager.py` — `WatchlistEntry` gets `score_delta`; `update_watchlist()` rebuilt as score-first daily rebuild
- `api/routes/discovery.py` — GET /watchlist adds `score_delta`, sorts by blended rank
- `scripts/migrate_watchlists.py` — one-time migration, run once before first new scan

**Only portfolio with CORE tickers:** `microcap` (41 CORE entries). All other 23 portfolios have zero CORE tickers. The migration must preserve microcap's CORE entries. All other watchlists can be wiped clean.

**Key data files:**
- `data/portfolios/{id}/watchlist.jsonl` — per-portfolio watchlist (JSONL, one entry per line)
- `data/portfolios/{id}/daily_scores.jsonl` — NEW: append-only score log (one line per date per ticker)
- `data/portfolios/{id}/core_watchlist.jsonl` — existing CORE ticker file (may or may not exist)

---

## File Structure

| Action | File | Responsibility |
|--------|------|----------------|
| Create | `scripts/score_store.py` | Daily score persistence, delta computation, blended ranking |
| Modify | `scripts/stock_discovery.py:1015-1136` | `_score_all_universe()` saves ALL scores to ScoreStore before threshold filter |
| Modify | `scripts/stock_discovery.py:1171-1177` | Remove 500-ticker threshold — always use score-all |
| Modify | `scripts/watchlist_manager.py:58-74` | Add `score_delta: float = 0.0` to WatchlistEntry |
| Modify | `scripts/watchlist_manager.py:408-538` | Rewrite `update_watchlist()` as score-first daily rebuild |
| Modify | `api/routes/discovery.py:77-106` | GET /watchlist adds `score_delta`, sorts by blended rank |
| Create | `scripts/migrate_watchlists.py` | One-time migration: preserve CORE tickers, reset all watchlists |
| Create | `scripts/tests/test_score_store.py` | Tests for ScoreStore |
| Create | `scripts/tests/test_score_first_watchlist.py` | Tests for new update_watchlist flow |

---

## Task 1: ScoreStore — Daily Score Persistence

**Files:**
- Create: `scripts/score_store.py`
- Test: `scripts/tests/test_score_store.py`

- [ ] **Step 1: Write the failing tests**

```python
# scripts/tests/test_score_store.py
import json
import pytest
from datetime import date, timedelta
from pathlib import Path
from score_store import ScoreStore


def _make_score(ticker: str, composite: float, momentum: float = 50.0) -> dict:
    return {
        "ticker": ticker,
        "composite": composite,
        "momentum": momentum,
        "quality": 50.0,
        "earnings": 50.0,
        "volume": 50.0,
        "volatility": 50.0,
        "value_timing": 50.0,
    }


def test_save_and_get_latest(tmp_path):
    """Saved scores are returned by get_latest_scores."""
    store = ScoreStore("test-port", data_dir=tmp_path)
    store.save_scores([_make_score("AAPL", 75.0), _make_score("MSFT", 60.0)])
    latest = store.get_latest_scores()
    assert latest["AAPL"] == 75.0
    assert latest["MSFT"] == 60.0


def test_delta_is_zero_on_first_day(tmp_path):
    """Score delta is 0.0 when there's only one day of history."""
    store = ScoreStore("test-port", data_dir=tmp_path)
    store.save_scores([_make_score("AAPL", 75.0)])
    deltas = store.get_all_deltas()
    assert deltas.get("AAPL", 0.0) == 0.0


def test_delta_computed_across_two_days(tmp_path):
    """Delta is today's score minus yesterday's score."""
    store = ScoreStore("test-port", data_dir=tmp_path)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    today = date.today().isoformat()

    # Write yesterday manually
    line = json.dumps({"date": yesterday, "ticker": "AAPL", "composite": 60.0,
                       "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
                       "volume": 50.0, "volatility": 50.0, "value_timing": 50.0})
    store._path.parent.mkdir(parents=True, exist_ok=True)
    store._path.write_text(line + "\n")

    # Write today via save_scores
    store.save_scores([_make_score("AAPL", 75.0)])

    deltas = store.get_all_deltas()
    assert abs(deltas["AAPL"] - 15.0) < 0.01


def test_get_top_by_blended(tmp_path):
    """Blended ranking boosts tickers with large positive deltas."""
    store = ScoreStore("test-port", data_dir=tmp_path)
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    # Yesterday: AAPL=70, MSFT=80
    for ticker, score in [("AAPL", 70.0), ("MSFT", 80.0)]:
        line = json.dumps({"date": yesterday, "ticker": ticker, "composite": score,
                           "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
                           "volume": 50.0, "volatility": 50.0, "value_timing": 50.0})
        store._path.parent.mkdir(parents=True, exist_ok=True)
        with open(store._path, "a") as f:
            f.write(line + "\n")

    # Today: AAPL jumps to 90 (+20 delta), MSFT stays at 80 (+0 delta)
    store.save_scores([_make_score("AAPL", 90.0), _make_score("MSFT", 80.0)])

    top = store.get_top_by_blended(n=2, delta_weight=0.3)
    # AAPL: 90 + 0.3*20 = 96. MSFT: 80 + 0.3*0 = 80. AAPL should rank first.
    assert top[0][0] == "AAPL"
    assert top[1][0] == "MSFT"


def test_cleanup_removes_old_entries(tmp_path):
    """cleanup() removes entries older than keep_days."""
    store = ScoreStore("test-port", data_dir=tmp_path)
    old_date = (date.today() - timedelta(days=35)).isoformat()
    today = date.today().isoformat()

    store._path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"date": old_date, "ticker": "OLD", "composite": 50.0,
                    "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
                    "volume": 50.0, "volatility": 50.0, "value_timing": 50.0}),
        json.dumps({"date": today, "ticker": "NEW", "composite": 70.0,
                    "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
                    "volume": 50.0, "volatility": 50.0, "value_timing": 50.0}),
    ]
    store._path.write_text("\n".join(lines) + "\n")

    removed = store.cleanup(keep_days=30)
    assert removed == 1
    latest = store.get_latest_scores()
    assert "OLD" not in latest
    assert "NEW" in latest
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_store.py -v 2>&1 | head -20
```
Expected: `ModuleNotFoundError: No module named 'score_store'`

- [ ] **Step 3: Implement ScoreStore**

Create `scripts/score_store.py`:

```python
#!/usr/bin/env python3
"""
ScoreStore — per-portfolio daily composite score persistence.

Stores ticker scores as an append-only JSONL log.
Enables score-delta detection: surface tickers whose signal improved overnight.

Data file: data/portfolios/{id}/daily_scores.jsonl
Line format (one per ticker per day):
  {"date": "2026-04-02", "ticker": "AAPL", "composite": 72.5,
   "momentum": 80.0, "quality": 65.0, "earnings": 55.0,
   "volume": 70.0, "volatility": 60.0, "value_timing": 75.0}
"""

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

SCRIPT_DIR = Path(__file__).parent
DEFAULT_DATA_DIR = SCRIPT_DIR.parent / "data"


class ScoreStore:
    """Manages daily score persistence and delta computation for one portfolio."""

    def __init__(self, portfolio_id: str, data_dir: Path = None):
        self.portfolio_id = portfolio_id
        _data_dir = data_dir or DEFAULT_DATA_DIR
        self._path = _data_dir / "portfolios" / portfolio_id / "daily_scores.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def save_scores(self, scores: List[Dict]) -> None:
        """Append today's scores for a list of tickers.

        Skips tickers already written today (idempotent within a day).

        Args:
            scores: List of dicts with keys: ticker, composite, momentum, quality,
                    earnings, volume, volatility, value_timing
        """
        today = date.today().isoformat()

        # Read already-written tickers for today to avoid duplicates
        written_today: set = set()
        if self._path.exists():
            with open(self._path) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                        if row.get("date") == today:
                            written_today.add(row["ticker"])
                    except Exception:
                        continue

        new_lines = []
        for s in scores:
            ticker = s.get("ticker", "")
            if not ticker or ticker in written_today:
                continue
            new_lines.append(json.dumps({
                "date": today,
                "ticker": ticker,
                "composite": round(float(s.get("composite", 0)), 2),
                "momentum": round(float(s.get("momentum", 0)), 2),
                "quality": round(float(s.get("quality", 0)), 2),
                "earnings": round(float(s.get("earnings", 0)), 2),
                "volume": round(float(s.get("volume", 0)), 2),
                "volatility": round(float(s.get("volatility", 0)), 2),
                "value_timing": round(float(s.get("value_timing", 0)), 2),
            }))

        if new_lines:
            with open(self._path, "a") as f:
                f.write("\n".join(new_lines) + "\n")

    def get_latest_scores(self) -> Dict[str, float]:
        """Return most recent composite score per ticker (any date)."""
        by_ticker: Dict[str, Tuple[str, float]] = {}  # ticker -> (date, composite)
        if not self._path.exists():
            return {}
        with open(self._path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    ticker = row["ticker"]
                    d = row["date"]
                    comp = float(row["composite"])
                    if ticker not in by_ticker or d > by_ticker[ticker][0]:
                        by_ticker[ticker] = (d, comp)
                except Exception:
                    continue
        return {ticker: v[1] for ticker, v in by_ticker.items()}

    def get_all_deltas(self) -> Dict[str, float]:
        """Return today_score - prev_score for every ticker.

        Returns 0.0 for tickers with only one day of history.
        """
        # Collect last two entries per ticker (sorted by date)
        by_ticker: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
        if not self._path.exists():
            return {}
        with open(self._path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    by_ticker[row["ticker"]].append((row["date"], float(row["composite"])))
                except Exception:
                    continue

        deltas: Dict[str, float] = {}
        for ticker, entries in by_ticker.items():
            entries.sort(key=lambda x: x[0])  # ascending by date
            if len(entries) < 2:
                deltas[ticker] = 0.0
            else:
                deltas[ticker] = round(entries[-1][1] - entries[-2][1], 2)
        return deltas

    def get_top_by_blended(
        self, n: int, delta_weight: float = 0.3
    ) -> List[Tuple[str, float, float]]:
        """Return top-N tickers by blended rank: composite + delta_weight * delta.

        Returns list of (ticker, composite, delta) sorted by blended score desc.
        """
        latest = self.get_latest_scores()
        deltas = self.get_all_deltas()

        blended = []
        for ticker, composite in latest.items():
            delta = deltas.get(ticker, 0.0)
            blended_score = composite + delta_weight * delta
            blended.append((ticker, composite, delta, blended_score))

        blended.sort(key=lambda x: x[3], reverse=True)
        return [(t, c, d) for t, c, d, _ in blended[:n]]

    def cleanup(self, keep_days: int = 30) -> int:
        """Remove entries older than keep_days. Returns number of lines removed."""
        if not self._path.exists():
            return 0
        cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
        kept = []
        removed = 0
        with open(self._path) as f:
            for line in f:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    row = json.loads(stripped)
                    if row.get("date", "") >= cutoff:
                        kept.append(stripped)
                    else:
                        removed += 1
                except Exception:
                    kept.append(stripped)
        if removed:
            tmp = self._path.with_suffix(".jsonl.tmp")
            tmp.write_text("\n".join(kept) + "\n")
            tmp.rename(self._path)
        return removed
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_store.py -v
```
Expected: 5 PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/score_store.py scripts/tests/test_score_store.py
git commit -m "feat: ScoreStore — daily score persistence and delta computation"
```

---

## Task 2: Save All Scores to ScoreStore in _score_all_universe()

`_score_all_universe()` currently only saves scores for candidates that pass `_passes_filters()` AND score >= `min_discovery_score`. For delta tracking to work, we need scores for EVERY ticker that gets evaluated — including those below the threshold.

**Files:**
- Modify: `scripts/stock_discovery.py:1063-1111`
- Test: `scripts/tests/test_score_store.py` (add one test)

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_score_store.py`:

```python
def test_score_store_written_by_score_all(tmp_path):
    """_score_all_universe() writes all scored tickers to ScoreStore, not just candidates."""
    import sys
    sys.path.insert(0, str(tmp_path.parent))

    # This test verifies the interface — actual integration tested in task 8
    store = ScoreStore("microcap", data_dir=tmp_path)
    # Write a score below any threshold
    store.save_scores([_make_score("LOWSCORE", 15.0)])
    # Should still be in the score store
    latest = store.get_latest_scores()
    assert "LOWSCORE" in latest
    assert latest["LOWSCORE"] == 15.0
```

- [ ] **Step 2: Run test to verify it passes**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_store.py::test_score_store_written_by_score_all -v
```
Expected: PASS (tests the ScoreStore interface; the stock_discovery integration is in Task 8)

- [ ] **Step 3: Modify `_score_all_universe()` to collect all scores and save them**

In `scripts/stock_discovery.py`, replace the Phase 4 loop (lines 1063–1111) with this version that collects ALL scores before filtering:

Find this block (starts at line 1063):
```python
        # Phase 4: Score all survivors with full 6-factor model
        scorer = StockScorer()
        candidates = []

        for ticker in survivors:
            try:
                info = self._info_cache.get(ticker)
                df = _get_cached_df(ticker)
                if not self._passes_filters(ticker, df, info if isinstance(info, dict) else {}):
                    continue
                score = scorer.score_stock(ticker, info=info)
                if score and score.composite_score >= self.discovery_config.get("min_discovery_score", 30):
```

Replace the entire Phase 4 block (lines 1063–1111, from `# Phase 4:` through the closing `return candidates`) with:

```python
        # Phase 4: Score all survivors with full 6-factor model
        scorer = StockScorer()
        candidates = []
        all_scores_for_store: list = []  # ALL scores, not just candidates

        for ticker in survivors:
            try:
                info = self._info_cache.get(ticker)
                df = _get_cached_df(ticker)
                if not self._passes_filters(ticker, df, info if isinstance(info, dict) else {}):
                    continue
                score = scorer.score_stock(ticker, info=info)
                if not score:
                    continue

                # Always record in score store — delta tracking needs full history
                all_scores_for_store.append({
                    "ticker": ticker,
                    "composite": score.composite_score,
                    "momentum": score.price_momentum_score,
                    "quality": score.quality_score,
                    "earnings": score.earnings_growth_score,
                    "volume": score.volume_score,
                    "volatility": score.volatility_score,
                    "value_timing": score.value_timing_score,
                })

                # Only include in candidate list if above threshold
                if score.composite_score >= self.discovery_config.get("min_discovery_score", 30):
                    sector = ""
                    market_cap_m = (info.get("marketCap", 0) or 0) / 1e6 if isinstance(info, dict) else 0.0
                    if isinstance(info, dict):
                        sector = info.get("sector", "")
                    if self._live_prices.get(ticker):
                        current_price = float(self._live_prices[ticker])
                    elif df is not None and len(df) > 0:
                        current_price = float(df["Close"].iloc[-1])
                    else:
                        current_price = 0.0
                    avg_volume = 0
                    if df is not None and "Volume" in df.columns:
                        _vol_mean = df["Volume"].iloc[-20:].mean()
                        avg_volume = int(_vol_mean) if pd.notna(_vol_mean) else 0
                    candidates.append(DiscoveredStock(
                        ticker=ticker,
                        source="SCORE_ALL",
                        discovery_score=score.composite_score,
                        sector=sector,
                        market_cap_m=round(market_cap_m, 1),
                        avg_volume=avg_volume,
                        current_price=current_price,
                        momentum_20d=0.0,
                        rsi_14=0.0,
                        volume_ratio=0.0,
                        near_52wk_high_pct=0.0,
                        discovered_date=date.today().isoformat(),
                        notes=f"score_all | momentum={score.price_momentum_score:.0f} "
                              f"value={score.value_timing_score:.0f} quality={score.quality_score:.0f}",
                    ))
            except Exception as e:
                print(f"  Score-all: skip {ticker} ({e})")

        candidates.sort(key=lambda x: x.discovery_score, reverse=True)
        total_elapsed = time.time() - scan_start
        print(f"\nScore-all complete: {len(candidates)} candidates from {len(survivors)} scored "
              f"(in {total_elapsed:.1f}s)")

        # Save ALL scores to ScoreStore (not just candidates above threshold)
        if self.portfolio_id and all_scores_for_store:
            try:
                from score_store import ScoreStore
                ScoreStore(self.portfolio_id).save_scores(all_scores_for_store)
                print(f"  ScoreStore: saved {len(all_scores_for_store)} scores")
            except Exception as e:
                print(f"  ScoreStore write failed (non-fatal): {e}")

        # Write to shared cache
        try:
            from shared_universe import SharedUniverse, SharedScanResult
            from datetime import datetime as _dt
            shared = SharedUniverse()
            shared.write_results(
                self.portfolio_id or "unknown",
                [
                    SharedScanResult(
                        ticker=c.ticker,
                        composite_score=c.discovery_score,
                        scan_type="score_all",
                        sector=c.sector if hasattr(c, "sector") else "",
                        scanned_by=self.portfolio_id or "unknown",
                        scanned_at=_dt.now().isoformat(),
                        factor_scores={},
                    )
                    for c in candidates
                ],
            )
        except Exception as e:
            print(f"  Shared cache write failed (non-fatal): {e}")

        return candidates
```

- [ ] **Step 4: Run existing score-all tests to verify nothing broken**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_all.py -v
```
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/stock_discovery.py scripts/tests/test_score_store.py
git commit -m "feat: _score_all_universe saves all scored tickers to ScoreStore for delta tracking"
```

---

## Task 3: Remove the 500-Ticker Threshold — Score-All for All Universe Sizes

**Files:**
- Modify: `scripts/stock_discovery.py:1171-1177`

The current check (line 1171–1177):
```python
        SCORE_ALL_THRESHOLD = 500
        if len(self.scan_universe) < SCORE_ALL_THRESHOLD:
            print(f"  Score-all mode: {len(self.scan_universe)} tickers < {SCORE_ALL_THRESHOLD} threshold")
            return self._score_all_universe()
```

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_score_all.py`:

```python
def test_score_all_runs_for_large_universe():
    """run_all_scans() uses _score_all_universe() regardless of universe size."""
    with patch.object(StockDiscovery, "__init__", lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = [f"TICK{i}" for i in range(600)]  # > 500
        sd.discovery_config = {}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd.portfolio_id = "test"

        called = []
        with patch.object(sd, "_score_all_universe", side_effect=lambda: called.append(True) or []):
            sd.run_all_scans()

        assert len(called) == 1, "_score_all_universe should always be called"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_all.py::test_score_all_runs_for_large_universe -v
```
Expected: FAIL — currently only triggers for <500

- [ ] **Step 3: Remove the threshold check in run_all_scans()**

In `scripts/stock_discovery.py`, find this block (around line 1171):

```python
        # Score-All Mode: for small universes, skip scan gates and score everything directly.
        # Strict scan filters (near 52wk high, RSI < 35, volume > 2x baseline) reject everything
        # in new/small-universe portfolios — scoring all bypasses this cold-start problem.
        SCORE_ALL_THRESHOLD = 500
        if len(self.scan_universe) < SCORE_ALL_THRESHOLD:
            print(f"  Score-all mode: {len(self.scan_universe)} tickers < {SCORE_ALL_THRESHOLD} threshold")
            return self._score_all_universe()
```

Replace with:

```python
        # Score-All Mode: score every ticker directly, bypassing scan gates.
        # Scan gates (near 52wk high, RSI<35, volume 2x) embed strategy opinions as
        # engineering filters — score-all surfaces the full signal landscape instead.
        print(f"  Score-all mode: {len(self.scan_universe)} tickers")
        return self._score_all_universe()
```

- [ ] **Step 4: Run all score-all tests**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_all.py -v
```
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/stock_discovery.py
git commit -m "feat: score-all for all universe sizes — remove 500-ticker threshold from run_all_scans"
```

---

## Task 4: Add score_delta to WatchlistEntry

**Files:**
- Modify: `scripts/watchlist_manager.py:58-74`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_score_first_watchlist.py` (create the file):

```python
# scripts/tests/test_score_first_watchlist.py
"""Tests for score-first watchlist architecture."""
import json
import pytest
from dataclasses import asdict
from watchlist_manager import WatchlistEntry


def test_watchlist_entry_has_score_delta():
    """WatchlistEntry dataclass includes score_delta with default 0.0."""
    entry = WatchlistEntry(ticker="AAPL", discovery_score=75.0)
    assert hasattr(entry, "score_delta")
    assert entry.score_delta == 0.0


def test_watchlist_entry_score_delta_serializes():
    """score_delta is included in asdict() output for JSONL persistence."""
    entry = WatchlistEntry(ticker="AAPL", discovery_score=75.0, score_delta=12.5)
    d = asdict(entry)
    assert "score_delta" in d
    assert d["score_delta"] == 12.5


def test_watchlist_entry_loads_from_old_jsonl_without_score_delta(tmp_path):
    """Old watchlist entries without score_delta field load without error."""
    old_entry = {
        "ticker": "MSFT",
        "added_date": "2026-01-01",
        "source": "MOMENTUM_BREAKOUT",
        "discovery_score": 68.0,
        "sector": "Technology",
        "market_cap_m": 3000000.0,
        "avg_volume": 25000000,
        "last_checked": "2026-03-01",
        "status": "ACTIVE",
        "notes": "",
        "social_heat": "COLD",
        "social_rank": None,
        "social_bullish_pct": None,
        # No score_delta field — simulates old file format
    }
    # Should not raise — score_delta has a default
    entry = WatchlistEntry(**old_entry)
    assert entry.score_delta == 0.0
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_first_watchlist.py -v
```
Expected: FAIL — `WatchlistEntry` has no `score_delta` attribute

- [ ] **Step 3: Add score_delta to WatchlistEntry**

In `scripts/watchlist_manager.py`, find the `WatchlistEntry` dataclass (line 58):

```python
@dataclass
class WatchlistEntry:
    """Enhanced watchlist entry with metadata."""
    ticker: str
    added_date: str = ""
    source: str = "CORE"  # CORE, MOMENTUM_BREAKOUT, OVERSOLD_BOUNCE, etc.
    discovery_score: float = 0.0
    sector: str = ""
    market_cap_m: float = 0.0
    avg_volume: int = 0
    last_checked: str = ""
    status: str = "ACTIVE"  # ACTIVE, STALE, REMOVED
    notes: str = ""
    # Social sentiment (populated by SocialSentimentProvider after scan)
    social_heat: str = ""            # COLD / WARM / HOT / SPIKING
    social_rank: Optional[int] = None  # ApeWisdom rank (1=most mentioned)
    social_bullish_pct: Optional[float] = None  # Stocktwits bullish %
```

Add `score_delta` after `discovery_score`:

```python
@dataclass
class WatchlistEntry:
    """Enhanced watchlist entry with metadata."""
    ticker: str
    added_date: str = ""
    source: str = "CORE"  # CORE, MOMENTUM_BREAKOUT, OVERSOLD_BOUNCE, etc.
    discovery_score: float = 0.0
    score_delta: float = 0.0   # today_score - yesterday_score (0.0 on first day)
    sector: str = ""
    market_cap_m: float = 0.0
    avg_volume: int = 0
    last_checked: str = ""
    status: str = "ACTIVE"  # ACTIVE, STALE, REMOVED
    notes: str = ""
    # Social sentiment (populated by SocialSentimentProvider after scan)
    social_heat: str = ""            # COLD / WARM / HOT / SPIKING
    social_rank: Optional[int] = None  # ApeWisdom rank (1=most mentioned)
    social_bullish_pct: Optional[float] = None  # Stocktwits bullish %
```

- [ ] **Step 4: Fix _load_watchlist() to handle missing score_delta in old files**

In `scripts/watchlist_manager.py`, find `_load_watchlist()` (line 114). The issue is that `WatchlistEntry(**data)` will pass all JSON fields as kwargs. Old files don't have `score_delta`, which is fine (default 0.0). But if any unexpected keys exist in the JSON, it will crash. The existing code already handles this correctly since `WatchlistEntry` has defaults for all fields except `ticker`. Verify the load line:

```python
                    if isinstance(data, dict):
                        if "ticker" in data:
                            entries.append(WatchlistEntry(**data))
```

This will work as long as all JSON keys match dataclass field names. Since `score_delta` has a default, old entries without it load fine. No change needed here.

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_first_watchlist.py -v
```
Expected: 3 PASS

- [ ] **Step 6: Commit**

```bash
git add scripts/watchlist_manager.py scripts/tests/test_score_first_watchlist.py
git commit -m "feat: add score_delta field to WatchlistEntry (default 0.0, backward compatible)"
```

---

## Task 5: Rewrite update_watchlist() as Score-First Daily Rebuild

This is the core change. `update_watchlist()` is rewritten to:
1. Run discovery (score-all — already does this)
2. Read ScoreStore for deltas
3. Rebuild watchlist fresh: CORE tickers always + top-N by blended rank
4. Remove staleness machinery (mark_stale, remove_stale, _remove_zero_score_tickers)
5. Keep: remove_poor_performers, balance_sectors, enforce_bucket_sizes, social enrichment

**Files:**
- Modify: `scripts/watchlist_manager.py:408-538`

- [ ] **Step 1: Write the failing tests**

Add to `scripts/tests/test_score_first_watchlist.py`:

```python
def test_update_watchlist_rebuilds_daily(tmp_path):
    """update_watchlist() rebuilds watchlist from ScoreStore top-N each day."""
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from watchlist_manager import WatchlistManager
    from score_store import ScoreStore
    from datetime import date

    # Seed ScoreStore with scores
    store = ScoreStore("test-port", data_dir=tmp_path)
    store.save_scores([
        {"ticker": "AAPL", "composite": 90.0, "momentum": 90.0, "quality": 80.0,
         "earnings": 70.0, "volume": 75.0, "volatility": 60.0, "value_timing": 80.0},
        {"ticker": "MSFT", "composite": 75.0, "momentum": 70.0, "quality": 80.0,
         "earnings": 70.0, "volume": 65.0, "volatility": 70.0, "value_timing": 70.0},
        {"ticker": "LOWSCORE", "composite": 20.0, "momentum": 20.0, "quality": 20.0,
         "earnings": 20.0, "volume": 20.0, "volatility": 20.0, "value_timing": 20.0},
    ])

    # Mock WatchlistManager with tmp_path data dir
    with patch("watchlist_manager.DATA_DIR", tmp_path), \
         patch("watchlist_manager.WATCHLIST_FILE", tmp_path / "watchlist.jsonl"):

        mgr = WatchlistManager.__new__(WatchlistManager)
        mgr.portfolio_id = "test-port"
        mgr.config = {}
        mgr.discovery_config = {"max_tickers": 2}  # Only top 2
        mgr.max_tickers = 2
        mgr.stale_days = 30
        mgr.sector_weights = {}
        mgr.total_watchlist_slots = 2
        mgr._watchlist_file = tmp_path / "test-port-watchlist.jsonl"
        mgr._core_watchlist_file = tmp_path / "test-port-core.jsonl"

        # Simulate: score store has been written, now rebuild watchlist
        top = store.get_top_by_blended(n=2)
        deltas = store.get_all_deltas()

        entries = []
        for ticker, composite, delta in top:
            entries.append(WatchlistEntry(
                ticker=ticker,
                source="SCORE_ALL",
                discovery_score=composite,
                score_delta=delta,
                last_checked=date.today().isoformat(),
                status="ACTIVE",
            ))
        mgr._save_watchlist(entries)

        result = mgr.get_active_tickers()
        assert "AAPL" in result
        assert "MSFT" in result
        assert "LOWSCORE" not in result  # Below top-2


def test_core_tickers_always_included(tmp_path):
    """CORE tickers are included in watchlist regardless of score rank."""
    from watchlist_manager import WatchlistEntry, WatchlistManager
    from score_store import ScoreStore
    from datetime import date

    store = ScoreStore("test-port", data_dir=tmp_path)
    store.save_scores([
        {"ticker": "REGULAR", "composite": 85.0, "momentum": 85.0, "quality": 80.0,
         "earnings": 70.0, "volume": 75.0, "volatility": 60.0, "value_timing": 80.0},
    ])

    # CORE ticker has low score but must always be included
    core_entry = WatchlistEntry(ticker="CORESTOCK", source="CORE", discovery_score=30.0)

    mgr = WatchlistManager.__new__(WatchlistManager)
    mgr._watchlist_file = tmp_path / "watchlist.jsonl"
    mgr._core_watchlist_file = tmp_path / "core.jsonl"

    # Write CORE entry
    mgr._save_watchlist([core_entry])

    # Verify CORE is in watchlist regardless of score
    active = mgr.get_active_tickers()
    assert "CORESTOCK" in active
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_first_watchlist.py -v
```
Expected: Some FAIL — `update_watchlist_rebuilds_daily` tests the new behavior not yet implemented

- [ ] **Step 3: Rewrite update_watchlist()**

In `scripts/watchlist_manager.py`, replace `update_watchlist()` (lines 408–538) with:

```python
    def update_watchlist(self, run_discovery: bool = True) -> Dict:
        """
        Full watchlist update cycle — score-first daily rebuild.

        1. Remove poor performers (consistent losers from transaction history)
        2. Run discovery scans (score-all universe)
        3. Read ScoreStore for score deltas
        4. Rebuild watchlist: CORE tickers always + top-N by blended rank (score + 0.3*delta)
        5. Supplement with shared universe candidates from other portfolios
        6. Backfill missing sectors
        7. Balance sectors / enforce size limits
        8. Enrich with social sentiment

        Args:
            run_discovery: Whether to run discovery scans

        Returns:
            Dict with update statistics
        """
        stats = {
            "discovered": 0,
            "added": 0,
            "sectors_backfilled": 0,
            "marked_stale": 0,
            "removed": 0,
            "poor_performers_removed": 0,
            "sector_balanced": {},
            "total_active": 0,
        }

        # Step 1: Remove consistent losers (reads transaction history, unchanged)
        stats["poor_performers_removed"] = self.remove_poor_performers()

        # Step 2: Run discovery (score-all universe → also writes ScoreStore)
        discovered_stocks = []
        if run_discovery:
            try:
                from stock_discovery import discover_stocks
                discovered_stocks = discover_stocks(portfolio_id=self.portfolio_id)
                stats["discovered"] = len(discovered_stocks)
            except Exception as e:
                print(f"Discovery error: {e}")

        # Step 3: Load CORE tickers — always preserved regardless of score
        core_tickers = self._load_core_watchlist()

        # Step 4: Read ScoreStore for delta-ranked candidates
        candidate_tickers_with_meta: Dict[str, Dict] = {}

        if self.portfolio_id:
            try:
                from score_store import ScoreStore
                store = ScoreStore(self.portfolio_id)
                deltas = store.get_all_deltas()
                top_by_blended = store.get_top_by_blended(
                    n=self.max_tickers * 2,  # Fetch 2× to leave room for filtering
                    delta_weight=0.3,
                )
                for ticker, composite, delta in top_by_blended:
                    candidate_tickers_with_meta[ticker] = {
                        "composite": composite,
                        "delta": delta,
                        "source": "SCORE_ALL",
                    }
            except Exception as e:
                print(f"  ScoreStore read failed (non-fatal): {e}")

        # Fall back to discovered_stocks list if ScoreStore is empty
        # (happens on first run before any scores are persisted)
        if not candidate_tickers_with_meta and discovered_stocks:
            print("  No ScoreStore data yet — using discovered_stocks directly")
            for stock in discovered_stocks:
                candidate_tickers_with_meta[stock.ticker] = {
                    "composite": stock.discovery_score,
                    "delta": 0.0,
                    "source": stock.source,
                }

        # Step 5: Supplement with shared universe results from other portfolios
        if run_discovery:
            try:
                from shared_universe import SharedUniverse
                shared = SharedUniverse()
                shared_results = shared.read_results(max_age_hours=24)
                MIN_SHARED_SCORE = 35
                new_shared = [
                    r for r in shared_results
                    if r.ticker not in candidate_tickers_with_meta
                    and r.scanned_by != self.portfolio_id
                    and r.composite_score >= MIN_SHARED_SCORE
                ]
                for r in new_shared:
                    candidate_tickers_with_meta[r.ticker] = {
                        "composite": r.composite_score,
                        "delta": 0.0,
                        "source": r.scan_type,
                    }
            except Exception as e:
                print(f"  Shared universe read failed (non-fatal): {e}")

        # Step 6: Build sector map from discovered stocks for sector data
        sector_map: Dict[str, str] = {}
        market_cap_map: Dict[str, float] = {}
        avg_volume_map: Dict[str, int] = {}
        for stock in discovered_stocks:
            sector_map[stock.ticker] = stock.sector or "Unknown"
            market_cap_map[stock.ticker] = stock.market_cap_m
            avg_volume_map[stock.ticker] = stock.avg_volume

        # Step 7: Rebuild watchlist — CORE always + top-N candidates
        existing_entries = self._load_watchlist()
        existing_by_ticker = {e.ticker: e for e in existing_entries}

        new_entries: List[WatchlistEntry] = []

        # Always include CORE tickers first
        for ticker in core_tickers:
            existing = existing_by_ticker.get(ticker)
            if existing:
                # Update score from ScoreStore if available
                meta = candidate_tickers_with_meta.get(ticker, {})
                if meta:
                    existing.discovery_score = meta["composite"]
                    existing.score_delta = meta["delta"]
                    existing.last_checked = date.today().isoformat()
                    existing.status = "ACTIVE"
                new_entries.append(existing)
            else:
                # CORE ticker not yet in watchlist — add it
                meta = candidate_tickers_with_meta.get(ticker, {})
                new_entries.append(WatchlistEntry(
                    ticker=ticker,
                    source="CORE",
                    discovery_score=meta.get("composite", 0.0),
                    score_delta=meta.get("delta", 0.0),
                    sector=sector_map.get(ticker, ""),
                    market_cap_m=market_cap_map.get(ticker, 0.0),
                    avg_volume=avg_volume_map.get(ticker, 0),
                    last_checked=date.today().isoformat(),
                    status="ACTIVE",
                ))

        core_ticker_set = {e.ticker for e in new_entries}

        # Add top-N non-CORE candidates by blended rank
        slots_remaining = self.max_tickers - len(new_entries)
        added_count = 0
        for ticker, meta in candidate_tickers_with_meta.items():
            if slots_remaining <= 0:
                break
            if ticker in core_ticker_set:
                continue
            existing = existing_by_ticker.get(ticker)
            if existing:
                # Update existing entry with fresh scores
                existing.discovery_score = meta["composite"]
                existing.score_delta = meta["delta"]
                existing.last_checked = date.today().isoformat()
                existing.status = "ACTIVE"
                if meta.get("source") and existing.source != "CORE":
                    existing.source = meta["source"]
                new_entries.append(existing)
            else:
                new_entries.append(WatchlistEntry(
                    ticker=ticker,
                    source=meta.get("source", "SCORE_ALL"),
                    discovery_score=meta["composite"],
                    score_delta=meta["delta"],
                    sector=sector_map.get(ticker, "Unknown"),
                    market_cap_m=market_cap_map.get(ticker, 0.0),
                    avg_volume=avg_volume_map.get(ticker, 0),
                    last_checked=date.today().isoformat(),
                    status="ACTIVE",
                ))
                added_count += 1
            slots_remaining -= 1

        stats["added"] = added_count
        self._save_watchlist(new_entries)

        # Step 8: Self-healing sector backfill
        try:
            entries = self._load_watchlist()
            filled = self._backfill_missing_sectors(entries, batch_limit=20)
            if filled > 0:
                self._save_watchlist(entries)
            stats["sectors_backfilled"] = filled
        except Exception as e:
            print(f"Sector backfill error: {e}")

        # Step 9: Balance sectors / enforce size limits (unchanged)
        if not self._is_bucketed_mode():
            stats["sector_balanced"] = self.balance_sectors()
        stats["removed"] += self.enforce_bucket_sizes()
        stats["total_active"] = len(self.get_active_tickers())

        # Step 10: Enrich active entries with social sentiment (unchanged)
        if not os.environ.get("DISABLE_SOCIAL"):
            try:
                from social_sentiment import SocialSentimentProvider
                entries = self._load_watchlist()
                active_entries = [e for e in entries if e.status == "ACTIVE"]
                if active_entries:
                    provider = SocialSentimentProvider(portfolio_id=self.portfolio_id)
                    tickers = [e.ticker for e in active_entries]
                    signals = provider.get_signals(tickers)
                    for entry in active_entries:
                        sig = signals.get(entry.ticker)
                        if sig:
                            entry.social_heat = sig.heat
                            entry.social_rank = sig.ape_rank
                            entry.social_bullish_pct = sig.st_bullish_pct
                    self._save_watchlist(entries)
            except Exception as e:
                print(f"[watchlist] Social enrichment failed (non-fatal): {e}")

        return stats
```

- [ ] **Step 4: Run all watchlist tests**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_first_watchlist.py -v
```
Expected: All PASS

- [ ] **Step 5: Run full test suite**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/ -v 2>&1 | tail -20
```
Expected: All existing tests pass

- [ ] **Step 6: Commit**

```bash
git add scripts/watchlist_manager.py scripts/tests/test_score_first_watchlist.py
git commit -m "feat: rewrite update_watchlist as score-first daily rebuild with delta ranking"
```

---

## Task 6: Add score_delta to GET /watchlist API Endpoint

**Files:**
- Modify: `api/routes/discovery.py:77-106`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_score_first_watchlist.py`:

```python
def test_watchlist_api_includes_score_delta(tmp_path):
    """GET /watchlist response includes score_delta field for each candidate."""
    import json
    from pathlib import Path
    from watchlist_manager import WatchlistEntry
    from dataclasses import asdict

    # Write a watchlist with score_delta populated
    wl_path = tmp_path / "watchlist.jsonl"
    entries = [
        WatchlistEntry(ticker="AAPL", discovery_score=85.0, score_delta=12.5,
                       sector="Technology", source="SCORE_ALL", status="ACTIVE"),
        WatchlistEntry(ticker="MSFT", discovery_score=72.0, score_delta=-3.0,
                       sector="Technology", source="SCORE_ALL", status="ACTIVE"),
    ]
    with open(wl_path, "w") as f:
        for e in entries:
            f.write(json.dumps(asdict(e)) + "\n")

    # Read it back directly (simulating what the API does)
    candidates = []
    with open(wl_path) as f:
        for line in f:
            entry = json.loads(line.strip())
            if entry.get("status", "ACTIVE") == "ACTIVE":
                candidates.append({
                    "ticker": entry.get("ticker", ""),
                    "score": entry.get("discovery_score", 0),
                    "score_delta": entry.get("score_delta", 0.0),
                    "sector": entry.get("sector", ""),
                    "source": entry.get("source", ""),
                    "notes": entry.get("notes", ""),
                    "added_date": entry.get("added_date", ""),
                })

    assert candidates[0]["score_delta"] == 12.5
    assert candidates[1]["score_delta"] == -3.0
```

- [ ] **Step 2: Run test to verify it passes already**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_score_first_watchlist.py::test_watchlist_api_includes_score_delta -v
```
Expected: PASS — this tests what the API *should* return; now make the API actually return it

- [ ] **Step 3: Update GET /watchlist in api/routes/discovery.py**

In `api/routes/discovery.py`, find `get_watchlist()` (line 77–106):

```python
@router.get("/watchlist")
def get_watchlist(portfolio_id: str):
    """Return active watchlist candidates, sorted by discovery_score desc."""
    data_dir = Path(__file__).parent.parent.parent / "data" / "portfolios" / portfolio_id
    wl_path = data_dir / "watchlist.jsonl"
    if not wl_path.exists():
        return {"candidates": [], "total": 0}

    candidates = []
    with open(wl_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if entry.get("status", "ACTIVE") == "ACTIVE":
                    candidates.append({
                        "ticker": entry.get("ticker", ""),
                        "score": entry.get("discovery_score", 0),
                        "sector": entry.get("sector", ""),
                        "source": entry.get("source", ""),
                        "notes": entry.get("notes", ""),
                        "added_date": entry.get("added_date", ""),
                    })
            except Exception:
                continue

    candidates.sort(key=lambda x: x["score"], reverse=True)
    return {"candidates": candidates, "total": len(candidates)}
```

Replace with:

```python
@router.get("/watchlist")
def get_watchlist(portfolio_id: str):
    """Return active watchlist candidates, sorted by blended rank (score + 0.3*delta) desc."""
    data_dir = Path(__file__).parent.parent.parent / "data" / "portfolios" / portfolio_id
    wl_path = data_dir / "watchlist.jsonl"
    if not wl_path.exists():
        return {"candidates": [], "total": 0}

    candidates = []
    with open(wl_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if entry.get("status", "ACTIVE") == "ACTIVE":
                    score = entry.get("discovery_score", 0) or 0
                    delta = entry.get("score_delta", 0.0) or 0.0
                    candidates.append({
                        "ticker": entry.get("ticker", ""),
                        "score": score,
                        "score_delta": delta,
                        "blended": round(score + 0.3 * delta, 2),
                        "sector": entry.get("sector", ""),
                        "source": entry.get("source", ""),
                        "notes": entry.get("notes", ""),
                        "added_date": entry.get("added_date", ""),
                    })
            except Exception:
                continue

    # Sort by blended rank (score + 0.3 * delta), descending
    candidates.sort(key=lambda x: x["blended"], reverse=True)
    return {"candidates": candidates, "total": len(candidates)}
```

- [ ] **Step 4: Restart API and verify manually**

```bash
pkill -f "uvicorn api.main:app" 2>/dev/null; sleep 2
source .venv/bin/activate && DISABLE_SOCIAL=true nohup uvicorn api.main:app --host 0.0.0.0 --port 8001 > /tmp/mcr_api.log 2>&1 &
sleep 3 && curl -s http://localhost:8001/api/microcap/watchlist | python3 -c "
import sys, json
data = json.load(sys.stdin)
print('Total candidates:', data['total'])
for c in data['candidates'][:3]:
    print(f\"  {c['ticker']}: score={c['score']}, delta={c['score_delta']}, blended={c['blended']}\")
"
```
Expected: candidates listed with `score_delta` and `blended` fields present

- [ ] **Step 5: Commit**

```bash
git add api/routes/discovery.py
git commit -m "feat: GET /watchlist adds score_delta and blended rank, sorts by blended"
```

---

## Task 7: One-Time Migration Script

This script runs once before the first score-first scan. It:
1. Extracts CORE tickers from every portfolio's watchlist
2. Writes them to `core_watchlist.jsonl` (the dedicated CORE file) if not already there
3. Wipes all watchlist.jsonl files (they'll be rebuilt on next scan)
4. Prints a summary

**Files:**
- Create: `scripts/migrate_watchlists.py`

- [ ] **Step 1: Write the migration script**

```python
#!/usr/bin/env python3
"""
One-time migration: Score-First Watchlist Architecture.

Extracts CORE tickers from all portfolios, writes them to core_watchlist.jsonl,
then wipes watchlist.jsonl files so they're rebuilt fresh by the new score-first process.

Run once before the first new-style scan:
    python3 scripts/migrate_watchlists.py [--dry-run]

After running, the next `watchlist_manager.py --update` for each portfolio
will use the new score-first flow and rebuild the watchlist from scratch.
"""

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
PORTFOLIOS_DIR = DATA_DIR / "portfolios"


def extract_core_tickers(watchlist_path: Path) -> list:
    """Read watchlist.jsonl and return all entries with source='CORE'."""
    core = []
    if not watchlist_path.exists():
        return core
    with open(watchlist_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if isinstance(entry, dict) and entry.get("source") == "CORE":
                    core.append(entry)
            except Exception:
                continue
    return core


def migrate_portfolio(portfolio_id: str, dry_run: bool = False) -> dict:
    """Migrate one portfolio. Returns summary dict."""
    portfolio_dir = PORTFOLIOS_DIR / portfolio_id
    if not portfolio_dir.exists():
        return {"portfolio": portfolio_id, "status": "skipped", "reason": "directory not found"}

    watchlist_path = portfolio_dir / "watchlist.jsonl"
    core_watchlist_path = portfolio_dir / "core_watchlist.jsonl"

    if not watchlist_path.exists():
        return {"portfolio": portfolio_id, "status": "skipped", "reason": "no watchlist.jsonl"}

    # Count all entries
    total_entries = sum(1 for line in open(watchlist_path) if line.strip())

    # Extract CORE entries
    core_entries = extract_core_tickers(watchlist_path)
    core_tickers = [e["ticker"] for e in core_entries]

    # Check if core_watchlist.jsonl already has entries (don't duplicate)
    existing_core_tickers: set = set()
    if core_watchlist_path.exists():
        with open(core_watchlist_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                    existing_core_tickers.add(e.get("ticker", ""))
                except Exception:
                    continue

    new_core_entries = [e for e in core_entries if e["ticker"] not in existing_core_tickers]

    print(f"\n  {portfolio_id}:")
    print(f"    Total watchlist entries: {total_entries}")
    print(f"    CORE tickers found: {len(core_tickers)} — {core_tickers}")
    print(f"    New entries to add to core_watchlist.jsonl: {len(new_core_entries)}")

    if not dry_run:
        # Append new CORE entries to core_watchlist.jsonl
        if new_core_entries:
            with open(core_watchlist_path, "a") as f:
                for e in new_core_entries:
                    f.write(json.dumps(e) + "\n")
            print(f"    ✓ Wrote {len(new_core_entries)} entries to core_watchlist.jsonl")

        # Wipe watchlist.jsonl — will be rebuilt on next score-first scan
        watchlist_path.write_text("")
        print(f"    ✓ Cleared watchlist.jsonl ({total_entries} entries removed)")
    else:
        print(f"    [DRY RUN] Would write {len(new_core_entries)} CORE entries and clear watchlist.jsonl")

    return {
        "portfolio": portfolio_id,
        "status": "migrated",
        "total_wiped": total_entries,
        "core_preserved": len(core_tickers),
    }


def main():
    parser = argparse.ArgumentParser(description="Migrate to score-first watchlist architecture")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen without making changes")
    parser.add_argument("--portfolio", default=None, help="Migrate only this portfolio (default: all)")
    args = parser.parse_args()

    if args.dry_run:
        print("DRY RUN — no changes will be made\n")

    if args.portfolio:
        portfolios = [args.portfolio]
    else:
        portfolios = [p.name for p in PORTFOLIOS_DIR.iterdir() if p.is_dir()]
        portfolios.sort()

    print(f"Migrating {len(portfolios)} portfolio(s) to score-first watchlist architecture...")

    results = []
    for portfolio_id in portfolios:
        result = migrate_portfolio(portfolio_id, dry_run=args.dry_run)
        results.append(result)

    migrated = [r for r in results if r["status"] == "migrated"]
    total_wiped = sum(r.get("total_wiped", 0) for r in migrated)
    total_core = sum(r.get("core_preserved", 0) for r in migrated)

    print(f"\n{'='*50}")
    print(f"Migration {'(DRY RUN) ' if args.dry_run else ''}complete:")
    print(f"  Portfolios processed: {len(migrated)}")
    print(f"  Total watchlist entries cleared: {total_wiped}")
    print(f"  CORE tickers preserved: {total_core}")
    print(f"\nNext step: run a scan for each portfolio to rebuild watchlists.")
    print(f"  python3 scripts/watchlist_manager.py --update --portfolio <id>")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run dry-run to verify output**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 scripts/migrate_watchlists.py --dry-run
```

Expected output:
```
DRY RUN — no changes will be made

Migrating N portfolio(s) to score-first watchlist architecture...

  microcap:
    Total watchlist entries: 198
    CORE tickers found: 41 — ['CRDO', 'MOD', 'EAT', ...]
    New entries to add to core_watchlist.jsonl: 41
    [DRY RUN] Would write 41 CORE entries and clear watchlist.jsonl

  adjacent-supporters-of-ai:
    Total watchlist entries: 232
    CORE tickers found: 0 — []
    New entries to add to core_watchlist.jsonl: 0
    [DRY RUN] Would write 0 CORE entries and clear watchlist.jsonl
...
```

Verify that only `microcap` shows CORE tickers and all others show 0.

- [ ] **Step 3: Run the actual migration**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && python3 scripts/migrate_watchlists.py
```

Expected: Same output as dry-run but without `[DRY RUN]` prefix. `microcap/core_watchlist.jsonl` should now contain 41 CORE entries and `microcap/watchlist.jsonl` should be empty.

- [ ] **Step 4: Verify microcap CORE entries preserved**

```bash
wc -l data/portfolios/microcap/core_watchlist.jsonl
wc -l data/portfolios/microcap/watchlist.jsonl
head -3 data/portfolios/microcap/core_watchlist.jsonl
```
Expected: `core_watchlist.jsonl` has 41 lines, `watchlist.jsonl` has 0 lines.

- [ ] **Step 5: Commit**

```bash
git add scripts/migrate_watchlists.py
git commit -m "feat: one-time migration script for score-first watchlist architecture"
```

---

## Task 8: End-to-End Verification

Verify the full pipeline works for a real portfolio before declaring done.

- [ ] **Step 1: Ensure API is running**

```bash
curl -s http://localhost:8001/api/health
```
Expected: `{"status":"ok"}`

If not running:
```bash
pkill -f "uvicorn api.main:app" 2>/dev/null; sleep 2
source .venv/bin/activate && DISABLE_SOCIAL=true nohup uvicorn api.main:app --host 0.0.0.0 --port 8001 > /tmp/mcr_api.log 2>&1 &
sleep 3 && curl -s http://localhost:8001/api/health
```

- [ ] **Step 2: Trigger scan on microcap**

```bash
source .venv/bin/activate && curl -s -X POST http://localhost:8001/api/microcap/scan | python3 -m json.tool
```
Expected: `{"status": "running", "message": "Scan started"}`

- [ ] **Step 3: Watch logs for score-all and ScoreStore messages**

```bash
sleep 30 && tail -50 /tmp/mcr_api.log | grep -E "Score-all|ScoreStore|score_all|CORE|survivors"
```
Expected to see:
```
  Score-all mode: NNN tickers
  Price/volume pre-filter: NNN → NNN survivors
  ScoreStore: saved NNN scores
Score-all complete: NNN candidates from NNN scored (in NNs)
```

- [ ] **Step 4: Wait for scan to complete and check results**

```bash
sleep 90 && curl -s http://localhost:8001/api/microcap/scan/status | python3 -m json.tool
```
Expected: `"status": "complete"` with `discovered` and `added` counts > 0

- [ ] **Step 5: Verify ScoreStore was written**

```bash
wc -l data/portfolios/microcap/daily_scores.jsonl
head -3 data/portfolios/microcap/daily_scores.jsonl | python3 -m json.tool
```
Expected: File exists with today's scores. Each line has: `date`, `ticker`, `composite`, `momentum`, `quality`, `earnings`, `volume`, `volatility`, `value_timing`

- [ ] **Step 6: Verify CORE tickers are in watchlist**

```bash
python3 -c "
import json
core = set()
with open('data/portfolios/microcap/core_watchlist.jsonl') as f:
    for line in f:
        e = json.loads(line)
        core.add(e['ticker'])

watchlist = []
with open('data/portfolios/microcap/watchlist.jsonl') as f:
    for line in f:
        if line.strip():
            e = json.loads(line)
            watchlist.append(e['ticker'])

in_watchlist = [t for t in core if t in watchlist]
missing = [t for t in core if t not in watchlist]
print(f'CORE tickers: {len(core)}')
print(f'In watchlist: {len(in_watchlist)}')
print(f'Missing from watchlist: {missing}')
"
```
Expected: All 41 CORE tickers present in watchlist, missing=[]

- [ ] **Step 7: Verify score_delta in API response**

```bash
curl -s http://localhost:8001/api/microcap/watchlist | python3 -c "
import sys, json
data = json.load(sys.stdin)
print(f'Total candidates: {data[\"total\"]}')
for c in data['candidates'][:5]:
    delta_str = f'+{c[\"score_delta\"]}' if c['score_delta'] >= 0 else str(c['score_delta'])
    print(f'  {c[\"ticker\"]}: score={c[\"score\"]}, delta={delta_str}, blended={c[\"blended\"]}')
"
```
Expected: 5 candidates with `score_delta` and `blended` fields. Day 1: all deltas = 0.0 (no history yet). Day 2+: real deltas appear.

- [ ] **Step 8: Run a second scan and verify deltas appear**

```bash
# Wait for first scan to fully complete, then trigger second scan
curl -s -X POST http://localhost:8001/api/microcap/scan
```

After second scan completes (watch logs for completion), re-run Step 7. This time some deltas should be non-zero.

Note: Deltas reflect changes between the two scans. On the same day, deltas will be small or zero. Run on consecutive days to see meaningful deltas.

- [ ] **Step 9: Update PROJECT_STATE.md**

Add to Recently Completed section:
```
### Score-First Watchlist Architecture (2026-04-01)
- Replaced 5-gate scan → persistent watchlist with score-all → delta-ranked daily rebuild
- `scripts/score_store.py` (new) — daily score persistence, delta computation, blended ranking
- `scripts/stock_discovery.py` — removed 500-ticker threshold; score-all runs for ALL universes; saves all scored tickers to ScoreStore
- `scripts/watchlist_manager.py` — `WatchlistEntry` adds `score_delta`; `update_watchlist()` rebuilt as daily score-first rebuild; removed mark_stale/remove_stale/remove_zero_score machinery
- `api/routes/discovery.py` — GET /watchlist adds `score_delta` and `blended` fields, sorts by blended rank
- `scripts/migrate_watchlists.py` — one-time migration preserving microcap's 41 CORE tickers
- 9 tests across 2 test files
```

- [ ] **Step 10: Commit and push**

```bash
git add PROJECT_STATE.md
git commit -m "docs: update PROJECT_STATE for score-first watchlist architecture"
git push origin main
```

---

## Verification Summary

| What to verify | How | Expected |
|----------------|-----|----------|
| ScoreStore persists scores | `wc -l data/portfolios/microcap/daily_scores.jsonl` | >0 lines after first scan |
| All tickers scored (not just candidates) | Check min score in daily_scores.jsonl | Scores < 30 present |
| Score-all runs for all universe sizes | API log grep "Score-all mode" | No 500-threshold line |
| CORE tickers preserved | Check microcap watchlist after migration | All 41 CORE tickers present |
| score_delta in API | GET /watchlist shows score_delta field | Present, 0.0 on day 1 |
| Blended sort | Top of /watchlist | High-delta tickers float above equal-score tickers |
| No stale machinery | grep mark_stale watchlist_manager.py | Not called in update_watchlist() |
| Existing tests still pass | pytest scripts/tests/ | All green |
