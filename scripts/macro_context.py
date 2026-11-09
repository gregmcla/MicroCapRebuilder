#!/usr/bin/env python3
"""
Macro context provider for the AI allocator prompt.

Two responsibilities:
  1. Snapshot key macro indicators (oil, gold, dxy, vix, 10y, spy) — current
     price + day % change. Reuses the price_layer bars cache.
  2. Fetch recent headlines for each held position via yfinance Ticker.news,
     cached to disk for 60 minutes.

Failure mode: every public function catches Exception and returns an empty
result. The analyze pipeline must never break because of a news fetch issue.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yfinance as yf

from price_layer import daily_bars
from cache_layer import get_logger as _get_cache_logger

_cache_log = _get_cache_logger("news")

logger = logging.getLogger(__name__)

_REPO_DATA_DIR = Path(__file__).parent.parent / "data"


def data_dir() -> Path:
    """Resolved per call from `MCR_DATA_DIR`, never bound at import.

    `_NEWS_CACHE_DIR` used to be an import-time constant off the repo root, so
    the headline cache ignored `MCR_DATA_DIR` entirely and the test suite wrote
    real ticker headlines into the live `data/news_cache/` — occasionally making
    real outbound news calls to refresh entries whose TTL had lapsed. Nine tests
    worked around it by patching the constant; the tenth caller would not have.

    Same defect class as `social_sentiment`'s cache dir and the import-time
    `StockDiscovery._INFO_DISK_CACHE_FILE` constants behind the Phase 3.10
    incident. With the variable absent this returns exactly the previous path,
    so production behaviour is unchanged.
    """
    return Path(os.environ.get("MCR_DATA_DIR") or _REPO_DATA_DIR)


def news_cache_dir() -> Path:
    """Headline-cache directory. NOT created here — see `_save_cached_headlines`.

    Creating on resolution would reinstate the import-time side effect one call
    further down: every read, and every test that merely resolves the path,
    would mint the directory in whichever root happened to be current.
    """
    return data_dir() / "news_cache"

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
                df = daily_bars(ind["symbol"], period="5d", progress=False)
                if df is None or df.empty or "Close" not in df.columns:
                    continue
                closes = df["Close"].dropna()
                if len(closes) < 2:
                    continue
                today_val = closes.iloc[-1]
                prev_val = closes.iloc[-2]
                # Handle both scalar and 1-element Series (yfinance can return either)
                today = float(today_val.iloc[0]) if hasattr(today_val, "iloc") else float(today_val)
                prev = float(prev_val.iloc[0]) if hasattr(prev_val, "iloc") else float(prev_val)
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


def _save_cached_headlines(ticker: str, headlines: list[dict]) -> None:
    """Save headlines for a ticker to disk cache. Silent on failure."""
    try:
        # The ONLY place the directory may come into existence — write-only
        # creation is what makes "importing or reading creates nothing" hold.
        cache_dir = news_cache_dir()
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / f"{ticker.upper()}.json"
        with open(cache_file, "w") as f:
            json.dump(headlines, f)
        _cache_log.write(ticker.upper(), count=len(headlines))
    except Exception as e:
        logger.warning("macro_context: cache write failed for %s: %s", ticker, e)


def _load_cached_headlines(ticker: str, ttl_seconds: int) -> Optional[list[dict]]:
    """Load headlines from disk cache if fresh, else None."""
    try:
        cache_file = news_cache_dir() / f"{ticker.upper()}.json"
        if not cache_file.exists():
            _cache_log.miss(ticker.upper(), reason="absent")
            return None
        age = time.time() - cache_file.stat().st_mtime
        if age > ttl_seconds:
            _cache_log.miss(ticker.upper(), reason="ttl_expired", age_s=int(age))
            return None
        with open(cache_file) as f:
            data = json.load(f)
        _cache_log.hit(ticker.upper(), age, count=len(data) if isinstance(data, list) else 0)
        return data
    except Exception as e:
        logger.warning("macro_context: cache read failed for %s: %s", ticker, e)
        return None


#: Off by default; set MCR_NEWS_HEADLINES=1 to turn it on. yfinance 0.2.65's
#: `Ticker.news` stopped returning anything about 2026-10-01, and because empty
#: results are never cached, every Analyze re-asked for every ticker at ~0.9s
#: each, about 100s per desk, for no headlines. yfinance 1.8.0 reads Yahoo's
#: current feed and returns headlines again (checked live 2026-11-09). The
#: switch stays off until Greg turns it on: headlines change what the PM reads.
NEWS_ENV = "MCR_NEWS_HEADLINES"


def headlines_enabled() -> bool:
    return os.environ.get(NEWS_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def get_position_headlines(
    tickers: list[str],
    max_per_ticker: int = 2,
    ttl_seconds: int = 3600,
    max_age_minutes: int = 2880,  # 48h freshness window
) -> dict[str, list[dict]]:
    """
    Fetch recent headlines for each ticker.

    For each ticker, returns up to max_per_ticker dicts:
        {"title": str, "publisher": str, "age_minutes": int}

    Uses disk cache (TTL ttl_seconds). Cache miss → yfinance Ticker.news call.
    Per-ticker failures yield empty lists, never raise.
    """
    if not tickers or not headlines_enabled():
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
            # Don't slice raw_news yet — we filter by age first, then take top N
            parsed: list[dict] = []
            for n in raw_news:
                if len(parsed) >= max_per_ticker:
                    break
                # yfinance news shape (current): {id, content: {title, provider: {displayName}, pubDate, ...}}
                # legacy shape (kept as fallback): {title, publisher, providerPublishTime}
                content = n.get("content") if isinstance(n, dict) else None
                if isinstance(content, dict):
                    title = content.get("title") or ""
                    provider = content.get("provider") or {}
                    publisher = provider.get("displayName") or "unknown"
                    summary = content.get("summary") or content.get("description") or ""
                    pub_date = content.get("pubDate") or content.get("displayTime")
                    if pub_date:
                        try:
                            # ISO 8601 with trailing Z
                            dt = datetime.fromisoformat(str(pub_date).replace("Z", "+00:00"))
                            age_minutes = max(0, int((now - dt.timestamp()) / 60))
                        except Exception:
                            age_minutes = -1
                    else:
                        age_minutes = -1
                else:
                    title = n.get("title") or ""
                    publisher = n.get("publisher") or "unknown"
                    summary = n.get("summary") or n.get("description") or ""
                    pub_ts = n.get("providerPublishTime")
                    if pub_ts:
                        age_minutes = max(0, int((now - pub_ts) / 60))
                    else:
                        age_minutes = -1
                if title and 0 <= age_minutes <= max_age_minutes:
                    parsed.append({
                        "title": title,
                        "publisher": publisher,
                        "age_minutes": age_minutes,
                        "summary": _clean_summary(summary),
                    })

            # Only cache when the fetch actually returned items — an empty
            # raw_news is indistinguishable from a transient yfinance failure,
            # and caching it suppresses this ticker's news for the full TTL
            # (same class as the empty-screener-cache incident). An empty
            # `parsed` with non-empty raw_news is legitimate (all items stale)
            # and safe to cache.
            if raw_news:
                _save_cached_headlines(ticker_uc, parsed)
            result[ticker_uc] = parsed
        except Exception as e:
            logger.warning("macro_context: headline fetch failed for %s: %s", ticker, e)
            result[ticker.strip().upper()] = []

    return result


_SUMMARY_MAX_CHARS = 300


def _clean_summary(summary: str) -> str:
    """Collapse whitespace and truncate a news summary for the prompt block.

    yfinance summaries are 1-3 sentences; cap length so the macro block stays
    lean even with many held positions. Returns "" for empty/missing input.
    """
    if not summary:
        return ""
    collapsed = " ".join(str(summary).split())
    if len(collapsed) <= _SUMMARY_MAX_CHARS:
        return collapsed
    return collapsed[:_SUMMARY_MAX_CHARS].rsplit(" ", 1)[0] + "…"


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
    # Audit 4.8: the indicators are the LATEST DAILY CLOSE (during a session
    # that's the prior close), not a live "fetched now" value — two prompts
    # 2h apart across the market open showed byte-identical figures under a
    # moving "fetched HH:MM" stamp. Label them for what they are; the headline
    # ages below ARE live and stay as-is.
    retrieved = datetime.now(timezone.utc).strftime("%H:%M UTC")
    lines.append(f"MACRO CONTEXT (indicators = latest daily close; retrieved {retrieved}):")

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
        lines.append("  CANDIDATE / POSITION HEADLINES (last 24-48h):")
        for ticker in tickers_with_news:
            for h in headlines[ticker]:
                age = _fmt_age(h.get("age_minutes", -1))
                title = h["title"]
                pub = h.get("publisher", "?")
                lines.append(f"    {ticker}: {title} — {pub}, {age}")
                summary = h.get("summary") or ""
                if summary:
                    lines.append(f"        ↳ {summary}")

    return "\n".join(lines) + "\n"


def get_macro_context(tickers: list[str]) -> str:
    """
    Top-level entry point. Returns a fully formatted MACRO CONTEXT block,
    or empty string on total failure.

    Caller (ai_allocator) should treat empty string as "no block to inject".
    """
    try:
        indicators = get_indicator_snapshots()
        headlines = get_position_headlines(
            tickers, max_per_ticker=2, ttl_seconds=3600, max_age_minutes=2880
        )
        return format_macro_block(indicators, headlines)
    except Exception as e:
        logger.warning("macro_context: get_macro_context failed: %s", e)
        return ""
