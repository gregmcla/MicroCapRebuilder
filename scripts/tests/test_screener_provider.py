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


# ── Dashed industries (Yahoo returns 0 rows for any industry named "X - Y") ───
# Every desk that names a dashed industry gets the local filter; a config with
# no dashed name is unchanged, including its cache key.


def _yahoo(monkeypatch, sp, sector_pool, plain_hits=None):
    """Stand in for Yahoo: a dashed `industry` filter returns 0 rows (the bug),
    a plain one returns `plain_hits`, a sector-only query returns `sector_pool`.
    Returns the list of payloads sent."""
    import pandas as pd

    sent = []

    def fake_get_data(payload):
        text = json.dumps(payload)
        sent.append(text)
        if payload["offset"]:
            return pd.DataFrame()
        if '"industry"' in text:
            if " - " in text:
                return pd.DataFrame()
            return pd.DataFrame({"symbol": plain_hits or [], "quoteType": "EQUITY"})
        return pd.DataFrame({"symbol": sector_pool, "quoteType": "EQUITY"})

    monkeypatch.setattr(sp, "get_data", fake_get_data)
    import security_type
    monkeypatch.setattr(security_type, "is_fund_like", lambda *a, **k: False)
    return sent


def _industries(monkeypatch, sp, cached, fetched=None, answered=None):
    """Cached `.info` industries plus what a `.info` fetch would find. Names in
    `answered` get a reply with no industry (not a failure)."""
    import metadata_cache

    monkeypatch.setattr(metadata_cache, "load_info_cache",
                        lambda path=None: {t: ({"industry": i}, 1.0) for t, i in cached.items()})
    asked = []

    def fake_fetch(tickers):
        asked.append(list(tickers))
        found = {t: (fetched or {})[t] for t in tickers if t in (fetched or {})}
        return found, {t for t in tickers if t not in (fetched or {}) and t not in (answered or set())}

    monkeypatch.setattr(sp, "_fetch_industries", fake_fetch)
    return asked


LOCAL = {"sectors": ["Financial Services"], "industries": ["Insurance - Life", "Insurance - Property & Casualty"],
         "market_cap_min": 2_000_000_000}


def test_dashed_names_are_all_known_and_really_dashed():
    import screener_provider as sp

    assert len(sp.DASHED_INDUSTRY_SECTOR) == 31
    assert all(" - " in name for name in sp.DASHED_INDUSTRY_SECTOR)
    assert sp.DASHED_INDUSTRY_SECTOR["Insurance - Life"] == "Financial Services"
    assert sp.DASHED_INDUSTRY_SECTOR["Software - Application"] == "Technology"


def test_a_config_with_no_dashed_industry_is_sent_to_yahoo_exactly_as_before(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["AAA"], plain_hits=["AJG"])
    asked = _industries(monkeypatch, sp, {})

    assert sp.run_screen({"sectors": ["Financial Services"], "industries": ["Insurance Brokers"]},
                         portfolio_id=None) == ["AJG"]
    assert len(sent) == 1 and '"Insurance Brokers"' in sent[0] and '"industry"' in sent[0]
    assert asked == []


def test_cache_keys_change_only_for_configs_that_name_a_dashed_industry():
    import screener_provider as sp

    plain = {"sectors": ["Financial Services"], "industries": ["Insurance Brokers"]}
    assert "local_industry_filter" not in sp._filter_signature(plain)
    assert "local_industry_filter" not in sp._filter_signature({"market_cap_max": 2_000_000_000})
    assert sp._filter_signature(LOCAL)["local_industry_filter"] is True


def test_the_flag_screens_by_sector_and_keeps_the_named_industries(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["TRV", "BIG", "MET", "NEW", "PGR"])
    asked = _industries(
        monkeypatch, sp,
        cached={"TRV": "Insurance - Property & Casualty", "BIG": "Banks - Diversified",
                "MET": "Insurance - Life", "PGR": "Insurance - Property & Casualty"},
        fetched={"NEW": "Insurance - Life"},
    )

    result = sp.run_screen(LOCAL, portfolio_id=None)

    assert result == ["TRV", "MET", "NEW", "PGR"]            # BIG is a bank; pool order kept
    assert len(sent) == 1 and '"industry"' not in sent[0] and "Financial Services" in sent[0]
    assert asked == [["NEW"]]                                # only the name with no cached industry


def test_plain_industries_still_go_to_yahoo_and_are_joined_with_the_local_matches(monkeypatch):
    import screener_provider as sp

    config = dict(LOCAL, industries=["Insurance Brokers", "Insurance - Life"])
    sent = _yahoo(monkeypatch, sp, sector_pool=["MET", "BIG"], plain_hits=["AJG", "MET"])
    _industries(monkeypatch, sp, cached={"MET": "Insurance - Life", "BIG": "Banks - Diversified"})

    assert sp.run_screen(config, portfolio_id=None) == ["AJG", "MET"]    # MET once
    assert any('"Insurance Brokers"' in s for s in sent)


def test_a_dashed_name_outside_the_desks_sectors_is_searched_anyway(monkeypatch, capsys):
    """Review of PR 19: the industry is the more specific statement. Before,
    this returned nothing, as Yahoo's AND of sector and industry would."""
    import screener_provider as sp

    config = dict(LOCAL, sectors=["Technology"])             # Insurance is in Financial Services
    sent = _yahoo(monkeypatch, sp, sector_pool=["TRV"])
    _industries(monkeypatch, sp, cached={"TRV": "Insurance - Property & Casualty"})

    assert sp.run_screen(config, portfolio_id=None) == ["TRV"]
    assert len(sent) == 1 and '"Financial Services"' in sent[0]
    assert ("Insurance - Life is in Financial Services, which this desk did not list; "
            "it is searched anyway") in capsys.readouterr().out


def test_an_empty_local_result_is_never_cached(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    _yahoo(monkeypatch, sp, sector_pool=["BIG"])
    _industries(monkeypatch, sp, cached={"BIG": "Banks - Diversified"})

    assert sp.run_screen(LOCAL, portfolio_id="desk") == []
    assert list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json")) == []


def test_a_name_yahoo_answers_for_with_no_industry_is_not_a_failure(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    _yahoo(monkeypatch, sp, sector_pool=["TRV", "ODD"])
    _industries(monkeypatch, sp, cached={"TRV": "Insurance - Property & Casualty"}, answered={"ODD"})

    assert sp.run_screen(LOCAL, portfolio_id="desk") == ["TRV"]
    assert len(list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json"))) == 1


def test_names_whose_fetch_failed_make_the_result_partial_and_uncached(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    _yahoo(monkeypatch, sp, sector_pool=["TRV", "SLOW"])
    _industries(monkeypatch, sp, cached={"TRV": "Insurance - Property & Casualty"}, fetched={})

    assert sp.run_screen(LOCAL, portfolio_id="desk") == ["TRV"]
    assert list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json")) == []   # retried next scan


def test_a_complete_local_result_is_cached_under_its_own_key(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    _yahoo(monkeypatch, sp, sector_pool=["MET"])
    _industries(monkeypatch, sp, cached={"MET": "Insurance - Life"})

    assert sp.run_screen(LOCAL, portfolio_id="desk") == ["MET"]
    key = sp.cache_key(sp._filter_signature(LOCAL))
    cached = json.loads(sp._screener_cache_path("desk", key).read_text())
    assert cached["tickers"] == ["MET"] and cached["filter_signature"]["local_industry_filter"] is True


def test_the_stale_cache_from_the_old_screen_is_not_served_for_the_new_one(tmp_path, monkeypatch):
    """Before this change a config naming a dashed industry cached only its plain
    industries' hits. That file has the old key and must not answer the new screen."""
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    old_signature = {k: v for k, v in sp._filter_signature(LOCAL).items() if k != "local_industry_filter"}
    path = sp._screener_cache_path("desk", sp.cache_key(old_signature))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), "count": 1,
                                "tickers": ["OLD"], "filter_signature": old_signature}))
    _yahoo(monkeypatch, sp, sector_pool=["MET"])
    _industries(monkeypatch, sp, cached={"MET": "Insurance - Life"})

    assert sp.run_screen(LOCAL, portfolio_id="desk") == ["MET"]


def test_fetching_industries_persists_what_it_found_through_the_locked_writer(monkeypatch):
    import metadata_cache
    import price_layer
    import screener_provider as sp

    saved = {}
    monkeypatch.setattr(metadata_cache, "save_info_cache", lambda records, path=None: saved.update(records) or True)

    def fake_info(ticker):
        if ticker == "BAD":
            raise TimeoutError("read timed out")
        return {"industry": "Insurance - Life", "symbol": ticker}

    monkeypatch.setattr(price_layer, "company_info", fake_info)

    assert sp._fetch_industries(["MET", "BAD"]) == ({"MET": "Insurance - Life"}, {"BAD"})
    assert set(saved) == {"MET"} and saved["MET"][0]["industry"] == "Insurance - Life"


# ── Search-name translation (2026-11-09) ─────────────────────────────────────
# Configs written by the creation interview held names Yahoo does not know.
# The screen now translates each name to Yahoo's before the query is built.


def test_translated_names_are_what_yahoo_is_asked_for(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=[], plain_hits=["CHRW", "ETN"])
    _industries(monkeypatch, sp, {})
    config = {"sectors": ["Industrials"], "industries": ["Logistics", "Electrical Equipment"]}

    assert sp.run_screen(config, portfolio_id=None) == ["CHRW", "ETN"]
    assert len(sent) == 1
    assert '"Integrated Freight & Logistics"' in sent[0]
    assert '"Electrical Equipment & Parts"' in sent[0]
    assert '"Logistics"' not in sent[0]


def test_a_translated_sector_queries_yahoos_sector(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["JPM"])
    assert sp.run_screen({"sectors": ["Financials"]}, portfolio_id=None) == ["JPM"]
    assert '"Financial Services"' in sent[0] and '"Financials"' not in sent[0]


def test_a_long_dash_industry_takes_the_dashed_path(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["TEVA", "PFE"])
    _industries(monkeypatch, sp, cached={"TEVA": "Drug Manufacturers - Specialty & Generic",
                                         "PFE": "Drug Manufacturers - General"})
    config = {"sectors": ["Health Care"], "industries": ["Drug Manufacturers—Specialty & Generic"]}

    assert sp.run_screen(config, portfolio_id=None) == ["TEVA"]
    assert len(sent) == 1 and '"industry"' not in sent[0] and '"Healthcare"' in sent[0]


def test_unmatched_names_are_left_out_of_the_query(monkeypatch, capsys):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=[], plain_hits=["ADP"])
    _industries(monkeypatch, sp, {})
    config = {"sectors": ["Industrials"],
              "industries": ["Payroll & HR Services", "Staffing & Employment Services",
                             "Power Infrastructure"]}

    assert sp.run_screen(config, portfolio_id=None) == ["ADP"]
    assert '"Staffing & Employment Services"' in sent[0]
    assert "Payroll" not in sent[0] and "Power Infrastructure" not in sent[0]
    out = capsys.readouterr().out
    assert "These search names matched nothing on Yahoo: Payroll & HR Services, Power Infrastructure" in out


def test_a_screen_whose_names_all_miss_returns_nothing_and_never_widens(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    sent = _yahoo(monkeypatch, sp, sector_pool=["EVERY", "COMPANY"])
    config = {"industries": ["Payroll & HR Services", "Multi-location Services"],
              "market_cap_min": 1_000_000_000}

    assert sp.run_screen(config, portfolio_id="desk") == []
    assert sent == []                                       # no whole-market screen
    assert list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json")) == []


def test_an_already_exact_config_keeps_its_cache_key():
    import screener_provider as sp

    exact = {"sectors": ["Financial Services"], "industries": ["Insurance Brokers", "Insurance - Life"],
             "market_cap_min": 2_000_000_000, "region": "us"}
    translated, names = sp.translate_screener_names(exact)
    assert names == {"translated": [], "unmatched": [], "sector_added": []}
    assert translated["sectors"] == exact["sectors"]
    assert sp.cache_key(sp._filter_signature(translated)) == sp.cache_key(sp._filter_signature(exact))


def test_an_exact_config_is_served_from_its_existing_cache_file(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    exact = {"sectors": ["Industrials"], "industries": ["Trucking"]}
    path = sp._screener_cache_path("desk", sp.cache_key(sp._filter_signature(exact)))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), "count": 1,
                                "tickers": ["ODFL"], "filter_signature": sp._filter_signature(exact)}))
    sent = _yahoo(monkeypatch, sp, sector_pool=["X"], plain_hits=["Y"])

    assert sp.run_screen(exact, portfolio_id="desk") == ["ODFL"]
    assert sent == []


def test_a_translated_config_shares_the_cache_of_its_exact_twin(tmp_path, monkeypatch):
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    _yahoo(monkeypatch, sp, sector_pool=[], plain_hits=["CHRW"])
    _industries(monkeypatch, sp, {})

    assert sp.run_screen({"industries": ["Logistics"]}, portfolio_id="desk") == ["CHRW"]
    files = list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json"))
    assert len(files) == 1
    exact_key = sp.cache_key(sp._filter_signature({"industries": ["Integrated Freight & Logistics"]}))
    assert files[0] == sp._screener_cache_path("desk", exact_key)
    assert json.loads(files[0].read_text())["filter_signature"]["industries"] == ["Integrated Freight & Logistics"]


def test_the_running_scan_records_translations_and_misses(tmp_path, monkeypatch):
    import scan_health
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    scan_health.begin("desk", universe_intended=0, board_before=0)
    _yahoo(monkeypatch, sp, sector_pool=["JPM"])

    sp.run_screen({"sectors": ["Financials", "Power Infrastructure"]}, portfolio_id="desk")

    names = scan_health.read("desk")["screener_names"]
    assert names == {
        "translated": [{"kind": "sector", "given": "Financials", "yahoo": ["Financial Services"]}],
        "unmatched": [{"kind": "sector", "given": "Power Infrastructure"}],
        "sector_added": [],
    }


def test_an_unreadable_yahoo_list_screens_the_names_as_written(monkeypatch):
    import screener_provider as sp
    import yahoo_taxonomy

    def unavailable(*_a, **_k):
        raise yahoo_taxonomy.TaxonomyUnavailable("gone")

    monkeypatch.setattr(yahoo_taxonomy, "resolve_names", unavailable)
    sent = _yahoo(monkeypatch, sp, sector_pool=["JPM"])
    assert sp.run_screen({"sectors": ["Financial Services"]}, portfolio_id=None) == ["JPM"]
    assert '"Financial Services"' in sent[0]



# ── Review of PR 19: screen semantics ─────────────────────────────────────────

def test_industries_that_all_miss_never_fall_back_to_their_whole_sectors(tmp_path, monkeypatch, capsys):
    """Sectors matched, every named industry missed: dropping the industries
    would screen the whole of Industrials. Return nothing, uncached."""
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    sent = _yahoo(monkeypatch, sp, sector_pool=["EVERY", "INDUSTRIAL"], plain_hits=["X"])
    config = {"sectors": ["Industrials"], "industries": ["Payroll & HR Services", "Power Infrastructure"]}

    assert sp.run_screen(config, portfolio_id="desk") == []
    assert sent == []
    assert list((tmp_path / "portfolios" / "desk").glob("screener_cache.*.json")) == []
    assert "No industry this desk names matched Yahoo" in capsys.readouterr().out


def test_some_industries_matching_still_screens_those(monkeypatch):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["EVERY"], plain_hits=["ODFL"])
    config = {"sectors": ["Industrials"], "industries": ["Payroll & HR Services", "Trucking"]}
    assert sp.run_screen(config, portfolio_id=None) == ["ODFL"]
    assert '"Trucking"' in sent[0] and '"industry"' in sent[0]


def test_a_plain_industry_outside_the_listed_sectors_adds_its_sector(monkeypatch, capsys):
    """Paperwork Arbitrage's case: a misnamed sector hid Insurance Brokers."""
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=[], plain_hits=["AJG", "GWW"])
    config = {"sectors": ["Industrials"], "industries": ["Insurance Brokers", "Industrial Distribution"]}

    assert sp.run_screen(config, portfolio_id=None) == ["AJG", "GWW"]
    assert '"Financial Services"' in sent[0] and '"Industrials"' in sent[0]
    out = capsys.readouterr().out
    assert out.count("Insurance Brokers is in Financial Services, which this desk did not list; "
                     "it is searched anyway") == 1


def test_a_family_name_screens_every_member(monkeypatch, capsys):
    import screener_provider as sp

    sent = _yahoo(monkeypatch, sp, sector_pool=["MSFT", "ADBE", "TRV"])
    _industries(monkeypatch, sp, cached={"MSFT": "Software - Infrastructure",
                                         "ADBE": "Software - Application", "TRV": "Insurance - Life"})

    assert sp.run_screen({"sectors": ["Technology"], "industries": ["Software"]}, portfolio_id=None) == ["MSFT", "ADBE"]
    assert len(sent) == 1 and '"Technology"' in sent[0]
    assert ('Industry "Software" is read as Yahoo\'s "Software - Application" and '
            '"Software - Infrastructure"') in capsys.readouterr().out


def test_an_exact_consistent_config_keeps_its_cache_key_and_adds_no_sector():
    import screener_provider as sp

    exact = {"sectors": ["Industrials", "Financial Services"],
             "industries": ["Insurance Brokers", "Trucking"], "market_cap_min": 1}
    translated, names = sp.translate_screener_names(exact)
    assert names["sector_added"] == [] and translated["sectors"] == exact["sectors"]
    assert sp.cache_key(sp._filter_signature(translated)) == sp.cache_key(sp._filter_signature(exact))


def test_the_added_sector_is_recorded_on_the_running_scan(tmp_path, monkeypatch):
    import scan_health
    import screener_provider as sp

    monkeypatch.setattr(sp, "DATA_DIR", tmp_path)
    scan_health.begin("desk", universe_intended=0, board_before=0)
    _yahoo(monkeypatch, sp, sector_pool=[], plain_hits=["AJG"])

    sp.run_screen({"sectors": ["Industrials"], "industries": ["Insurance Brokers"]}, portfolio_id="desk")

    assert scan_health.read("desk")["screener_names"]["sector_added"] == [
        {"industry": "Insurance Brokers", "sector": "Financial Services"}]
