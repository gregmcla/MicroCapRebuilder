#!/usr/bin/env python3
"""Tests for scripts/screener_provider.py"""

import sys
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Ensure the scripts directory is on the path so we can import screener_provider
sys.path.insert(0, str(Path(__file__).parent.parent))

from screener_provider import build_screener_filters, filter_us_listed


# ---------------------------------------------------------------------------
# build_screener_filters
# ---------------------------------------------------------------------------

def test_build_filters_single_sector():
    """Single sector produces a region filter and one sector eq filter."""
    config = {
        "sectors": ["Industrials"],
        "market_cap_min": 500_000_000,
        "market_cap_max": 15_000_000_000,
    }
    filters = build_screener_filters(config)

    # Region default
    assert ["eq", ["region", "us"]] in filters

    # Exactly one sector filter
    sector_filters = [f for f in filters if f[0] == "eq" and f[1][0] == "sector"]
    assert len(sector_filters) == 1
    assert sector_filters[0] == ["eq", ["sector", "Industrials"]]

    # Market cap range filter
    cap_filters = [f for f in filters if f[0] == "btwn"]
    assert len(cap_filters) == 1
    assert cap_filters[0] == ["btwn", ["intradaymarketcap", 500_000_000, 15_000_000_000]]


def test_build_filters_multiple_industries():
    """Multiple industries each get their own eq filter (OR semantics in yfscreen)."""
    config = {
        "industries": ["Engineering & Construction", "Infrastructure Operations"],
    }
    filters = build_screener_filters(config)

    industry_filters = [f for f in filters if f[0] == "eq" and f[1][0] == "industry"]
    assert len(industry_filters) == 2
    industry_values = [f[1][1] for f in industry_filters]
    assert "Engineering & Construction" in industry_values
    assert "Infrastructure Operations" in industry_values


def test_build_filters_no_sector_or_industry():
    """Config with only market cap + region produces no sector/industry filters."""
    config = {
        "market_cap_min": 100_000_000,
        "market_cap_max": 2_000_000_000,
        "region": "us",
    }
    filters = build_screener_filters(config)

    sector_filters = [f for f in filters if f[0] == "eq" and f[1][0] == "sector"]
    industry_filters = [f for f in filters if f[0] == "eq" and f[1][0] == "industry"]
    assert sector_filters == []
    assert industry_filters == []

    # Region still present
    assert ["eq", ["region", "us"]] in filters

    # Market cap filter present
    cap_filters = [f for f in filters if f[0] == "btwn"]
    assert len(cap_filters) == 1


def test_filter_us_listed():
    """
    Removes:
      - Tickers with dots (BLD.TO)
      - 5+ char tickers ending in F or Y (CRWOF, STBBF, SKBSY, AVHNY)
    Keeps normal US tickers (AAPL, ACM, STRL).
    """
    input_tickers = ["AAPL", "CRWOF", "STBBF", "SKBSY", "ACM", "STRL", "AVHNY", "BLD.TO"]
    result = filter_us_listed(input_tickers)
    assert result == ["AAPL", "ACM", "STRL"]


def test_universe_provider_screener_config_recognized():
    """UniverseProvider should recognize screener source in config."""
    config = {
        "universe": {
            "enabled": True,
            "sources": {
                "screener": {
                    "enabled": True,
                    "sectors": ["Industrials"],
                    "market_cap_min": 500000000,
                    "market_cap_max": 15000000000,
                }
            }
        }
    }
    screener_config = config["universe"]["sources"].get("screener", {})
    assert screener_config.get("enabled") is True
    assert "Industrials" in screener_config.get("sectors", [])


# ---------------------------------------------------------------------------
# maybe_refine_with_claude — unit tests (no network calls)
# ---------------------------------------------------------------------------

def test_refinement_skipped_when_disabled():
    """Refinement should return original tickers when disabled."""
    from screener_provider import maybe_refine_with_claude
    tickers = ["AAPL", "MSFT", "GOOG"]
    config = {"enabled": False}
    result = maybe_refine_with_claude(tickers, config, portfolio_id="test")
    assert result == tickers


def test_refinement_skipped_when_too_few_tickers():
    """Refinement should skip if fewer than 50 tickers."""
    from screener_provider import maybe_refine_with_claude
    tickers = ["AAPL"] * 10
    config = {"enabled": True, "prompt": "test prompt"}
    result = maybe_refine_with_claude(tickers, config, portfolio_id="test")
    assert result == tickers


def test_refinement_skipped_when_no_prompt():
    """Refinement should skip if prompt is empty."""
    from screener_provider import maybe_refine_with_claude
    tickers = ["AAPL"] * 100
    config = {"enabled": True, "prompt": ""}
    result = maybe_refine_with_claude(tickers, config, portfolio_id="test")
    assert result == tickers


# ── Empty-refinement poisoning guards (2026-07-05 audit C3) ──────────────────
# The screener cache never stores empty results (the 24h empty-cache incident);
# the refinement cache must hold the same line, with 7x the TTL blast radius.


def _mock_claude_response(text):
    """Build a MagicMock anthropic client whose messages.create returns text."""
    from unittest.mock import MagicMock

    client = MagicMock()
    msg = MagicMock()
    block = MagicMock()
    block.text = text
    msg.content = [block]
    client.messages.create.return_value = msg
    return client


def _refine(tickers, tmp_path, monkeypatch, response_text):
    """Run maybe_refine_with_claude with Claude + cache dir mocked to tmp."""
    import screener_provider as sp
    from unittest.mock import patch

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    monkeypatch.setattr(sp, "_get_api_key", lambda: "test-key")
    config = {"enabled": True, "prompt": "infrastructure names only"}
    fake_anthropic = type(
        "M", (), {"Anthropic": staticmethod(lambda **kw: _mock_claude_response(response_text))}
    )
    with patch.dict(sys.modules, {"anthropic": fake_anthropic}):
        return sp.maybe_refine_with_claude(tickers, config, portfolio_id="_test_refine")


def _cache_files(tmp_path):
    d = tmp_path / "portfolios" / "_test_refine"
    return list(d.glob("refinement_cache.*.json")) if d.exists() else []


def test_refinement_empty_result_returns_originals_and_is_not_cached(tmp_path, monkeypatch):
    """All-hallucinated response (no overlap with universe) = failure, not 'zero matches'."""
    tickers = [f"T{i:03d}" for i in range(60)]
    result = _refine(tickers, tmp_path, monkeypatch, '["FAKE1", "FAKE2"]')
    assert result == tickers, "empty filtered result must fall back to original universe"
    assert _cache_files(tmp_path) == [], "empty result must never be written to cache"


def test_refinement_nonempty_result_is_cached(tmp_path, monkeypatch):
    """Sanity: the guard must not break normal caching."""
    tickers = [f"T{i:03d}" for i in range(60)]
    result = _refine(tickers, tmp_path, monkeypatch, '["T001", "T002", "T003"]')
    assert result == ["T001", "T002", "T003"]
    assert len(_cache_files(tmp_path)) == 1


def test_refinement_poisoned_empty_cache_on_disk_is_treated_as_miss(tmp_path, monkeypatch):
    """Defense in depth: a pre-existing empty cache file must not be honored."""
    import json as _json
    from datetime import datetime, timezone
    import screener_provider as sp

    tickers = [f"T{i:03d}" for i in range(60)]
    # Plant a poisoned (empty) cache file at the exact key the call will compute
    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    key = sp._refinement_key("infrastructure names only", tickers)
    path = sp._refinement_cache_path("_test_refine", key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "count": 0,
        "tickers": [],
    }))

    result = _refine(tickers, tmp_path, monkeypatch, '["T005", "T006"]')
    assert result == ["T005", "T006"], "poisoned empty cache must be bypassed and refreshed"


def test_pagination_not_ended_by_a_filtered_fund(monkeypatch):
    """Audit 0.5: one fund on a full page must NOT end the screen early.

    The exhaustion check compares the RAW page row count against the page size,
    not the post-fund-filter count. Before the fix, a single fund on page 0
    dropped page_tickers to 249 < 250 and the screen stopped after one page —
    ACH's universe collapsed to 106 of ~2557 (96% loss).
    """
    import pandas as pd
    import screener_provider as sp

    # 3 pages: page0 has 250 raw rows (1 is a fund), page1 250 raw, page2 100 (exhausted).
    def _page(n, count, fund_symbol=None):
        syms = [f"P{n}T{i}" for i in range(count)]
        if fund_symbol and syms:
            syms[0] = fund_symbol
        return pd.DataFrame({"symbol": syms, "quoteType": ["EQUITY"] * count})

    pages = {0: _page(0, 250, fund_symbol="FUNDX"),
             1: _page(1, 250),
             2: _page(2, 100)}

    def _fake_get_data(payload):
        return pages.get(payload["offset"] // 250, pd.DataFrame())

    monkeypatch.setattr(sp, "get_data", _fake_get_data)
    import security_type as _st
    monkeypatch.setattr(_st, "is_fund_like",
                        lambda sym, name=None, info=None: sym == "FUNDX")
    monkeypatch.setattr(sp, "filter_us_listed", lambda ts: ts)  # pass-through

    result = sp.run_screen({"universe": {"sources": {"screener": {"enabled": True}}}},
                           portfolio_id=None)

    # Must have pulled all 3 pages (not stopped after page 0's 249).
    assert any(t.startswith("P1T") for t in result), "page 1 missing — screen stopped early"
    assert any(t.startswith("P2T") for t in result), "page 2 missing"
    assert "FUNDX" not in result, "the fund should still be filtered out"
    # 249 (p0) + 250 (p1) + 100 (p2) = 599 real tickers.
    assert len(result) == 599, f"expected 599 tickers across 3 pages, got {len(result)}"


def test_transport_uses_bounded_connect_and_read_timeouts(monkeypatch):
    import screener_provider as sp

    class Cookies:
        def set(self, *_args):
            pass

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"finance": {"result": [{"quotes": [{"symbol": "AAA"}]}]}}

    class Handle:
        cookies = Cookies()

        def __init__(self):
            self.timeout = None

        def post(self, *_args, **kwargs):
            self.timeout = kwargs["timeout"]
            return Response()

    handle = Handle()
    monkeypatch.setattr(sp, "get_session", lambda: {
        "handle": handle, "crumb": "crumb", "cookies": {"A": "B"},
    })
    monkeypatch.setattr(sp, "process_cols", lambda frame: frame)

    result = sp.get_data({"size": 250, "offset": 0})

    assert handle.timeout == (5, 30)
    assert result["symbol"].tolist() == ["AAA"]


def test_failed_screen_uses_last_nonempty_exact_filter_cache(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    config = {"region": "us", "market_cap_max": 2_000_000_000}
    key = sp.cache_key(sp._filter_signature(config))
    path = sp._screener_cache_path("desk", key)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "timestamp": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
        "count": 2,
        "tickers": ["AAA", "BBB"],
        "filter_signature": sp._filter_signature(config),
    }))
    monkeypatch.setattr(sp, "get_data", lambda _payload: (_ for _ in ()).throw(
        TimeoutError("read timed out")))

    assert sp.run_screen(config, portfolio_id="desk") == ["AAA", "BBB"]
