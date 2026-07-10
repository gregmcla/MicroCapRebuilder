# Macro Context Block Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `MACRO CONTEXT` block to GScott's AI allocator prompt so Claude sees market-wide indicator moves and recent news for every held position before making sell/hold/trim decisions.

**Architecture:** New module `scripts/macro_context.py` exposes a single entry point `get_macro_context(held_tickers)` that returns indicator snapshots + per-position headlines. Indicator prices reuse the existing 4hr `yf_session` disk cache. Headlines use a separate 60min JSON disk cache at `data/news_cache/`. `scripts/ai_allocator.py` calls this once per analyze run, formats the result into a prompt block, and injects it between the existing `regime_block` and `l1_block`. All failures are caught — the analyze pipeline never breaks because of a news fetch issue.

**Tech Stack:** Python 3, yfinance (existing dependency), pathlib, json, datetime, pytest (existing test runner).

---

## File Structure

**New files:**
- `scripts/macro_context.py` — fetcher + cache + formatter for macro indicators and per-position headlines (~150 lines, single responsibility)
- `scripts/tests/test_macro_context.py` — unit tests with mocked yfinance + cache

**Modified files:**
- `scripts/ai_allocator.py` — import macro_context, call it inside `_build_allocation_prompt`, format `macro_block`, inject between `regime_block` and `l1_block` (~15 lines added)
- `.gitignore` — add `data/news_cache/`

**Bedrock principle (from first-principles drill):** This block contains **data only**, no policy. The prompt does not tell Claude how to interpret macro moves — that's strategy DNA's job.

---

## Task 1: Create macro_context module skeleton + indicator constants

**Files:**
- Create: `scripts/macro_context.py`
- Create: `scripts/tests/test_macro_context.py`

- [ ] **Step 1: Write the failing test**

```python
# scripts/tests/test_macro_context.py
"""Tests for macro_context module."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from macro_context import INDICATORS


def test_indicators_constant_has_expected_symbols():
    symbols = {ind["symbol"] for ind in INDICATORS}
    assert symbols == {"CL=F", "BZ=F", "GC=F", "DX-Y.NYB", "^VIX", "^TNX", "SPY"}


def test_indicators_have_display_names():
    for ind in INDICATORS:
        assert "symbol" in ind
        assert "name" in ind
        assert ind["name"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'macro_context'`

- [ ] **Step 3: Write minimal implementation**

```python
# scripts/macro_context.py
#!/usr/bin/env python3
"""
Macro context provider for the AI allocator prompt.

Two responsibilities:
  1. Snapshot key macro indicators (oil, gold, dxy, vix, 10y, spy) — current
     price + day % change. Reuses yf_session disk cache.
  2. Fetch recent headlines for each held position via yfinance Ticker.news,
     cached to disk for 60 minutes.

Failure mode: every public function catches Exception and returns an empty
result. The analyze pipeline must never break because of a news fetch issue.
"""

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yfinance as yf

from yf_session import cached_download

logger = logging.getLogger(__name__)

# Hardcoded macro indicator universe — pure market data, no policy
INDICATORS: list[dict] = [
    {"symbol": "CL=F",     "name": "WTI Crude"},
    {"symbol": "BZ=F",     "name": "Brent"},
    {"symbol": "GC=F",     "name": "Gold"},
    {"symbol": "DX-Y.NYB", "name": "DXY"},
    {"symbol": "^VIX",     "name": "VIX"},
    {"symbol": "^TNX",     "name": "US 10Y"},
    {"symbol": "SPY",      "name": "SPY"},
]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/macro_context.py scripts/tests/test_macro_context.py
git commit -m "feat(macro_context): add module skeleton + indicator constants"
```

---

## Task 2: Indicator snapshot fetcher

**Files:**
- Modify: `scripts/macro_context.py`
- Modify: `scripts/tests/test_macro_context.py`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_macro_context.py`:

```python
from unittest.mock import patch
import pandas as pd


def test_get_indicator_snapshots_returns_one_dict_per_indicator():
    fake_df = pd.DataFrame({
        "Close": [100.0, 95.0],  # yesterday, today
    }, index=pd.date_range("2026-04-07", periods=2))

    with patch("macro_context.cached_download", return_value=fake_df):
        from macro_context import get_indicator_snapshots
        result = get_indicator_snapshots()

    assert len(result) == len(INDICATORS)
    for entry in result:
        assert "symbol" in entry
        assert "name" in entry
        assert "price" in entry
        assert "day_pct" in entry
    # -5% drop expected on every indicator with this fake data
    for entry in result:
        assert entry["price"] == 95.0
        assert round(entry["day_pct"], 1) == -5.0


def test_get_indicator_snapshots_handles_fetch_failure():
    with patch("macro_context.cached_download", side_effect=Exception("network err")):
        from macro_context import get_indicator_snapshots
        result = get_indicator_snapshots()
    # Failure mode: empty list, no crash
    assert result == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 2 new tests FAIL with `ImportError: cannot import name 'get_indicator_snapshots'`

- [ ] **Step 3: Write minimal implementation**

Append to `scripts/macro_context.py`:

```python
def get_indicator_snapshots() -> list[dict]:
    """
    Fetch current price + day % change for each macro indicator.

    Returns list of dicts: [{symbol, name, price, day_pct}, ...].
    Returns [] on any failure — caller must handle empty result.
    """
    try:
        results: list[dict] = []
        for ind in INDICATORS:
            try:
                df = cached_download(ind["symbol"], period="5d", progress=False)
                if df is None or df.empty or "Close" not in df.columns:
                    continue
                closes = df["Close"].dropna()
                if len(closes) < 2:
                    continue
                today = float(closes.iloc[-1])
                prev = float(closes.iloc[-2])
                if prev == 0:
                    continue
                day_pct = (today - prev) / prev * 100.0
                results.append({
                    "symbol": ind["symbol"],
                    "name": ind["name"],
                    "price": today,
                    "day_pct": day_pct,
                })
            except Exception as e:
                logger.warning("macro_context: indicator fetch failed for %s: %s", ind["symbol"], e)
                continue
        return results
    except Exception as e:
        logger.warning("macro_context: get_indicator_snapshots failed: %s", e)
        return []
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/macro_context.py scripts/tests/test_macro_context.py
git commit -m "feat(macro_context): add indicator snapshot fetcher with cache + failure handling"
```

---

## Task 3: Headline cache layer

**Files:**
- Modify: `scripts/macro_context.py`
- Modify: `scripts/tests/test_macro_context.py`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_macro_context.py`:

```python
import tempfile
import os


def test_headline_cache_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    from macro_context import _save_cached_headlines, _load_cached_headlines
    payload = [{"title": "test", "publisher": "Reuters", "age_minutes": 10}]
    _save_cached_headlines("AAPL", payload)
    loaded = _load_cached_headlines("AAPL", ttl_seconds=3600)
    assert loaded == payload


def test_headline_cache_expires(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    from macro_context import _save_cached_headlines, _load_cached_headlines
    _save_cached_headlines("AAPL", [{"title": "test", "publisher": "X", "age_minutes": 1}])
    # Force the cache file to look 2 hours old
    cache_file = tmp_path / "AAPL.json"
    old_time = time.time() - 7200
    os.utime(cache_file, (old_time, old_time))
    loaded = _load_cached_headlines("AAPL", ttl_seconds=3600)
    assert loaded is None


def test_headline_cache_missing_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    from macro_context import _load_cached_headlines
    assert _load_cached_headlines("NEVERHEARD", ttl_seconds=3600) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 3 new tests FAIL with `ImportError: cannot import name '_save_cached_headlines'`

- [ ] **Step 3: Write minimal implementation**

Append to `scripts/macro_context.py` (after the imports, before `INDICATORS`):

```python
_NEWS_CACHE_DIR = Path(__file__).parent.parent / "data" / "news_cache"
```

Then append at the bottom of the file:

```python
def _save_cached_headlines(ticker: str, headlines: list[dict]) -> None:
    """Save headlines for a ticker to disk cache. Silent on failure."""
    try:
        _NEWS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file = _NEWS_CACHE_DIR / f"{ticker.upper()}.json"
        with open(cache_file, "w") as f:
            json.dump(headlines, f)
    except Exception as e:
        logger.warning("macro_context: cache write failed for %s: %s", ticker, e)


def _load_cached_headlines(ticker: str, ttl_seconds: int) -> Optional[list[dict]]:
    """Load headlines from disk cache if fresh, else None."""
    try:
        cache_file = _NEWS_CACHE_DIR / f"{ticker.upper()}.json"
        if not cache_file.exists():
            return None
        age = time.time() - cache_file.stat().st_mtime
        if age > ttl_seconds:
            return None
        with open(cache_file) as f:
            return json.load(f)
    except Exception as e:
        logger.warning("macro_context: cache read failed for %s: %s", ticker, e)
        return None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/macro_context.py scripts/tests/test_macro_context.py
git commit -m "feat(macro_context): add disk cache for per-ticker headlines"
```

---

## Task 4: Per-ticker headline fetcher

**Files:**
- Modify: `scripts/macro_context.py`
- Modify: `scripts/tests/test_macro_context.py`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_macro_context.py`:

```python
def test_get_position_headlines_uses_cache_when_fresh(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    from macro_context import _save_cached_headlines, get_position_headlines
    cached = [{"title": "Cached AAPL story", "publisher": "Reuters", "age_minutes": 30}]
    _save_cached_headlines("AAPL", cached)
    # yfinance should NOT be called when cache is fresh
    with patch("macro_context.yf.Ticker") as mock_ticker:
        result = get_position_headlines(["AAPL"], max_per_ticker=2, ttl_seconds=3600)
    mock_ticker.assert_not_called()
    assert result["AAPL"] == cached


def test_get_position_headlines_fetches_when_cache_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    fake_news = [
        {"title": "Test headline 1", "publisher": "Reuters",
         "providerPublishTime": int(time.time()) - 600},
        {"title": "Test headline 2", "publisher": "Bloomberg",
         "providerPublishTime": int(time.time()) - 1800},
        {"title": "Test headline 3", "publisher": "WSJ",
         "providerPublishTime": int(time.time()) - 3600},
    ]
    mock_ticker = type("T", (), {"news": fake_news})()
    with patch("macro_context.yf.Ticker", return_value=mock_ticker):
        from macro_context import get_position_headlines
        result = get_position_headlines(["TSLA"], max_per_ticker=2, ttl_seconds=3600)
    assert "TSLA" in result
    assert len(result["TSLA"]) == 2
    assert result["TSLA"][0]["title"] == "Test headline 1"
    assert result["TSLA"][0]["publisher"] == "Reuters"
    assert "age_minutes" in result["TSLA"][0]


def test_get_position_headlines_handles_per_ticker_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    with patch("macro_context.yf.Ticker", side_effect=Exception("network err")):
        from macro_context import get_position_headlines
        result = get_position_headlines(["FOO"], max_per_ticker=2, ttl_seconds=3600)
    # One bad ticker yields empty headline list, not a crash
    assert result == {"FOO": []}


def test_get_position_headlines_empty_input():
    from macro_context import get_position_headlines
    assert get_position_headlines([], max_per_ticker=2, ttl_seconds=3600) == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 4 new tests FAIL with `ImportError: cannot import name 'get_position_headlines'`

- [ ] **Step 3: Write minimal implementation**

Append to `scripts/macro_context.py`:

```python
def get_position_headlines(
    tickers: list[str],
    max_per_ticker: int = 2,
    ttl_seconds: int = 3600,
) -> dict[str, list[dict]]:
    """
    Fetch recent headlines for each ticker.

    For each ticker, returns up to max_per_ticker dicts:
        {"title": str, "publisher": str, "age_minutes": int}

    Uses disk cache (TTL ttl_seconds). Cache miss → yfinance Ticker.news call.
    Per-ticker failures yield empty lists, never raise.
    """
    if not tickers:
        return {}

    result: dict[str, list[dict]] = {}
    now = time.time()

    for ticker in tickers:
        try:
            ticker_uc = ticker.strip().upper()
            cached = _load_cached_headlines(ticker_uc, ttl_seconds)
            if cached is not None:
                result[ticker_uc] = cached[:max_per_ticker]
                continue

            # Cache miss — fetch from yfinance
            t = yf.Ticker(ticker_uc)
            raw_news = getattr(t, "news", None) or []
            parsed: list[dict] = []
            for n in raw_news[:max_per_ticker]:
                title = n.get("title") or ""
                publisher = n.get("publisher") or "unknown"
                pub_ts = n.get("providerPublishTime")
                if pub_ts:
                    age_minutes = max(0, int((now - pub_ts) / 60))
                else:
                    age_minutes = -1
                if title:
                    parsed.append({
                        "title": title,
                        "publisher": publisher,
                        "age_minutes": age_minutes,
                    })

            _save_cached_headlines(ticker_uc, parsed)
            result[ticker_uc] = parsed
        except Exception as e:
            logger.warning("macro_context: headline fetch failed for %s: %s", ticker, e)
            result[ticker.strip().upper()] = []

    return result
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 11 passed.

- [ ] **Step 5: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/macro_context.py scripts/tests/test_macro_context.py
git commit -m "feat(macro_context): add per-ticker headline fetcher with cache fallthrough"
```

---

## Task 5: Top-level orchestrator + prompt formatter

**Files:**
- Modify: `scripts/macro_context.py`
- Modify: `scripts/tests/test_macro_context.py`

- [ ] **Step 1: Write the failing test**

Add to `scripts/tests/test_macro_context.py`:

```python
def test_format_macro_block_renders_indicators_and_headlines():
    indicators = [
        {"symbol": "CL=F", "name": "WTI Crude", "price": 95.10, "day_pct": -15.2},
        {"symbol": "^VIX", "name": "VIX",        "price": 21.4,  "day_pct": 8.1},
    ]
    headlines = {
        "AAPL": [
            {"title": "Apple beats earnings", "publisher": "Reuters", "age_minutes": 240},
        ],
        "TSLA": [],
    }
    from macro_context import format_macro_block
    block = format_macro_block(indicators, headlines)

    assert "MACRO CONTEXT" in block
    assert "WTI Crude" in block
    assert "$95.10" in block
    assert "-15.2%" in block
    assert "VIX" in block
    assert "+8.1%" in block
    assert "AAPL" in block
    assert "Apple beats earnings" in block
    assert "Reuters" in block
    assert "4h" in block  # 240 minutes formatted as ~4h
    # TSLA had no headlines — should be omitted or marked, not crash
    assert block  # non-empty


def test_format_macro_block_empty_inputs_returns_empty_string():
    from macro_context import format_macro_block
    assert format_macro_block([], {}) == ""


def test_get_macro_context_orchestrator_returns_block_string(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    fake_df = pd.DataFrame(
        {"Close": [100.0, 95.0]}, index=pd.date_range("2026-04-07", periods=2)
    )
    with patch("macro_context.cached_download", return_value=fake_df), \
         patch("macro_context.yf.Ticker") as mock_ticker:
        mock_ticker.return_value = type("T", (), {"news": []})()
        from macro_context import get_macro_context
        block = get_macro_context(["AAPL"])
    assert "MACRO CONTEXT" in block
    assert "WTI Crude" in block


def test_get_macro_context_returns_empty_string_on_total_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("macro_context._NEWS_CACHE_DIR", tmp_path)
    with patch("macro_context.cached_download", side_effect=Exception("boom")), \
         patch("macro_context.yf.Ticker", side_effect=Exception("boom")):
        from macro_context import get_macro_context
        block = get_macro_context(["AAPL"])
    # Indicators failed AND no headlines → returns empty string, no crash
    assert block == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 4 new tests FAIL with `ImportError: cannot import name 'format_macro_block'`

- [ ] **Step 3: Write minimal implementation**

Append to `scripts/macro_context.py`:

```python
def _fmt_age(minutes: int) -> str:
    if minutes < 0:
        return "?"
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    days = hours // 24
    return f"{days}d"


def format_macro_block(
    indicators: list[dict],
    headlines: dict[str, list[dict]],
) -> str:
    """
    Render indicator snapshots + per-ticker headlines as a prompt block.

    Returns an empty string if both inputs are empty (caller drops the block).
    No policy language — pure data, per the data-vs-policy bedrock.
    """
    if not indicators and not any(headlines.values()):
        return ""

    lines: list[str] = []
    fetched = datetime.now(timezone.utc).strftime("%H:%M UTC")
    lines.append(f"MACRO CONTEXT (fetched {fetched}):")

    # Indicators — single line, comma-separated
    if indicators:
        parts: list[str] = []
        for ind in indicators:
            sign = "+" if ind["day_pct"] >= 0 else ""
            parts.append(
                f"{ind['name']} ${ind['price']:,.2f} ({sign}{ind['day_pct']:.1f}%)"
            )
        lines.append("  INDICATORS: " + ", ".join(parts))

    # Headlines — one section per ticker that has any
    tickers_with_news = [t for t, hs in headlines.items() if hs]
    if tickers_with_news:
        lines.append("  POSITION HEADLINES (last 24-48h):")
        for ticker in tickers_with_news:
            for h in headlines[ticker]:
                age = _fmt_age(h.get("age_minutes", -1))
                title = h["title"]
                pub = h.get("publisher", "?")
                lines.append(f"    {ticker}: {title} — {pub}, {age}")

    return "\n".join(lines) + "\n"


def get_macro_context(held_tickers: list[str]) -> str:
    """
    Top-level entry point. Returns a fully formatted MACRO CONTEXT block,
    or empty string on total failure.

    Caller (ai_allocator) should treat empty string as "no block to inject".
    """
    try:
        indicators = get_indicator_snapshots()
        headlines = get_position_headlines(held_tickers, max_per_ticker=2, ttl_seconds=3600)
        return format_macro_block(indicators, headlines)
    except Exception as e:
        logger.warning("macro_context: get_macro_context failed: %s", e)
        return ""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`

Expected: 15 passed.

- [ ] **Step 5: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/macro_context.py scripts/tests/test_macro_context.py
git commit -m "feat(macro_context): add format_macro_block + get_macro_context orchestrator"
```

---

## Task 6: Update .gitignore

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: Inspect current .gitignore**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && grep -n "yf_cache\|news_cache" .gitignore`
Expected: a line for `data/yf_cache/` exists; no line for `data/news_cache/` yet.

- [ ] **Step 2: Append the new ignore entry**

Add a new line to `.gitignore`:

```
data/news_cache/
```

(Place it next to the existing `data/yf_cache/` entry for consistency.)

- [ ] **Step 3: Verify**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && grep "news_cache" .gitignore`
Expected: `data/news_cache/`

- [ ] **Step 4: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add .gitignore
git commit -m "chore: gitignore data/news_cache/"
```

---

## Task 7: Wire macro_context into ai_allocator prompt

**Files:**
- Modify: `scripts/ai_allocator.py`

- [ ] **Step 1: Add the import**

Open `scripts/ai_allocator.py` and locate the existing import of `_format_reentry_block`:

```python
from reentry_guard import _format_reentry_block
```

Add immediately below it:

```python
from macro_context import get_macro_context
```

- [ ] **Step 2: Build the macro_block inside _build_allocation_prompt**

Locate the existing block where `regime_block` is constructed (search for `regime_block = (` and `regime_block = f"MARKET REGIME`).

Immediately after the regime_block construction (before the prompt template `prompt = f"""...`), add:

```python
    # ─── Macro context block (data only — no policy) ────────────────────────────
    held_for_news: list[str] = []
    if not state.positions.empty:
        held_for_news = [str(t).strip().upper() for t in state.positions["ticker"].tolist()]
    try:
        macro_block = get_macro_context(held_for_news)
    except Exception as e:
        print(f"  [AI Allocator] macro_context failed (non-fatal): {e}")
        macro_block = ""
```

- [ ] **Step 3: Inject macro_block into the prompt template**

In the prompt f-string template, find this section:

```python
{regime_block}
{l1_block}
{recently_sold_block}
{candidates_block}
```

Change it to:

```python
{regime_block}
{macro_block}
{l1_block}
{recently_sold_block}
{candidates_block}
```

- [ ] **Step 4: Verify the module imports cleanly**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -c "from ai_allocator import _build_allocation_prompt; print('import OK')"`
Expected: `import OK`

- [ ] **Step 5: Run all macro_context tests once more to confirm nothing regressed**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/test_macro_context.py -v`
Expected: 15 passed.

- [ ] **Step 6: Commit**

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add scripts/ai_allocator.py
git commit -m "feat(ai_allocator): inject MACRO CONTEXT block into prompt"
```

---

## Task 8: End-to-end smoke test on a real portfolio

**Files:** none (manual verification)

- [ ] **Step 1: Restart the API**

Run:
```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
pkill -f "uvicorn api.main:app"; sleep 1
source .venv/bin/activate && DISABLE_SOCIAL=true nohup uvicorn api.main:app --host 0.0.0.0 --port 8001 > /tmp/mcr_api.log 2>&1 &
sleep 3
curl -s -o /dev/null -w "api:%{http_code}\n" http://localhost:8001/api/portfolios
```
Expected: `api:200`

- [ ] **Step 2: Trigger an analyze on a small portfolio (microcap recommended)**

Run:
```bash
curl -s -X POST http://localhost:8001/api/microcap/analyze | python3 -m json.tool | head -50
```
Expected: a JSON response with `proposed_actions` / `reviewed_actions` and an `ai_mode` field set to `"claude"`.

- [ ] **Step 3: Inspect the actual prompt sent to Claude**

The prompt is built but not logged by default. Add a one-shot debug print to verify the macro_block rendered:

Run a Python REPL check:
```bash
cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -c "
from macro_context import get_macro_context
print(get_macro_context(['AAPL', 'MSFT', 'XOM']))
"
```
Expected: A block starting with `MACRO CONTEXT (fetched HH:MM UTC):` with an `INDICATORS:` line and a `POSITION HEADLINES:` section. Indicator values should be real (not zeros). Some headline lines may or may not appear depending on yfinance's news for those tickers — that's fine.

- [ ] **Step 4: Confirm cache files were created**

Run: `ls /Users/gregmclaughlin/MicroCapRebuilder/data/news_cache/`
Expected: `AAPL.json`, `MSFT.json`, `XOM.json` (each containing a JSON list of headlines, possibly empty).

- [ ] **Step 5: Confirm second call hits cache (no fresh fetch)**

Run the same Python command from Step 3 again. It should be noticeably faster on the second run because every ticker is now cached.

- [ ] **Step 6: Final regression test pass**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && source .venv/bin/activate && cd scripts && python3 -m pytest tests/ -v 2>&1 | tail -30`
Expected: All previously-passing tests still pass; 15 new macro_context tests pass; no regressions in existing test suite.

- [ ] **Step 7: Commit any final tweaks (if needed) and update PROJECT_STATE.md**

If smoke test surfaced any small fixes, commit them. Then update `PROJECT_STATE.md` with a one-line entry under the appropriate "Recently Completed" section noting the macro context block was added.

```bash
cd /Users/gregmclaughlin/MicroCapRebuilder
git add PROJECT_STATE.md
git commit -m "docs: note macro context block in PROJECT_STATE"
```

---

## Token budget rationale

**Indicator block:** 7 indicators × ~15 tokens each ≈ 105 tokens, plus header ≈ **120 tokens**.

**Headline block:** average portfolio ~15 positions × 2 headlines × ~25 tokens (title + publisher + age) ≈ **750 tokens**.

**Total per typical prompt: ~870 tokens.** Comfortably under the 1.5-2K target. For MAX (23 positions): ~1,270 tokens. For a 4-position portfolio: ~320 tokens. Scales linearly with held_tickers length.

The compact `full_watchlist` mode prompt (~25K tokens) gains ≈3-5%. The detailed-mode prompt (~10K tokens) gains ≈8-12%. Both well within the 16K max_tokens output budget.

## What this plan does NOT include

- **Per-candidate news.** Buy candidates are not enriched with news. Quant factors + fundamentals + reentry guard already cover the buy side, and fetching news for 50+ candidates would blow the token budget.
- **Scheduled-event awareness** (FOMC, CPI, OPEC, earnings dates). Different data source, separate plan.
- **Headline sentiment scoring.** Claude reads raw text fine.
- **Policy language about how to interpret macro moves.** Per the first-principles drill bedrock: data goes in prompt scaffolding, policy goes in strategy DNA. The block contains zero "you should do X when Y" guidance.
- **Backfilling cache for portfolios that never run analyze.** Cache is built lazily on first fetch.

## Files touched (final tally)

- **NEW:** `scripts/macro_context.py` (~200 lines)
- **NEW:** `scripts/tests/test_macro_context.py` (~200 lines, 15 tests)
- **MODIFIED:** `scripts/ai_allocator.py` (~12 lines added)
- **MODIFIED:** `.gitignore` (1 line added)
- **MODIFIED:** `PROJECT_STATE.md` (1 line added)
