#!/usr/bin/env python3
"""Stage 1: local hydration must precede the network cap — behind a flag.

The defect: `_prewarm_info_cache` truncated the TICKER LIST to 500 before
consulting any cache, so a ticker that landed past index 500 never got its
free disk lookup even though the answer was already on disk. On max2 that left
~2,269 of ~2,769 scored names with no `.info` at all — hence `sector:
"Unknown"` and `market_cap_m: 0.0` across a third of the board.

Stage 1 removes the cap from local resolution behind `metadata.hydrate_all`
(default OFF): every interactive path — scan/discovery, watchlist rebuild, AI
prewarm, CompositionLayer — resolves `.info` metadata from the local caches and
performs ZERO interactive `.info` fetches. The unresolved remainder is reported,
not fetched; refreshing the caches belongs exclusively to the nightly
`ingest_daily.fundamentals_slice()` job. There is no "network residual" and no
network budget on these paths.

Scope: "local-only" is about `.info` METADATA. Price/bar downloads, Public.com
quotes and social-sentiment fetches are untouched in both flag states.

Flag OFF must be indistinguishable from pre-Stage-1 behaviour, including the
legacy load-once-per-path contract for the class-level cache.
"""
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache as mc
import stock_discovery as sd

FRESH_AGE = 5 * 86400
STALE_AGE = 200 * 86400


def _disc(config=None):
    """A StockDiscovery with just the attributes the prewarm path touches."""
    d = sd.StockDiscovery.__new__(sd.StockDiscovery)
    d._info_cache = {}
    d.config = config or {}
    d.discovery_config = {}
    return d


def _seed_cache(n_fresh=0, n_stale=0, prefix="T", now=None):
    now = now or time.time()
    cache = {}
    for i in range(n_fresh):
        cache[f"{prefix}{i:04d}"] = ({"sector": "Technology", "marketCap": 1e8}, now - FRESH_AGE)
    for i in range(n_fresh, n_fresh + n_stale):
        cache[f"{prefix}{i:04d}"] = ({"sector": "Utilities", "marketCap": 2e8}, now - STALE_AGE)
    return cache


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(mc.HYDRATE_ALL_ENV, raising=False)
    sd.StockDiscovery._disk_cache_loaded = False
    sd.StockDiscovery._disk_cache_source = None
    sd.StockDiscovery._disk_cache_signature = None
    sd.StockDiscovery._disk_info_cache = {}
    return tmp_path


# ── flag resolution ────────────────────────────────────────────────────────

def test_flag_defaults_off(isolated):
    assert mc.hydrate_all_enabled() is False
    assert mc.hydrate_all_enabled({}) is False
    assert mc.hydrate_all_enabled({"metadata": {}}) is False


def test_flag_reads_per_desk_config(isolated):
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": True}}) is True
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": False}}) is False


def test_env_overrides_config(isolated, monkeypatch):
    monkeypatch.setenv(mc.HYDRATE_ALL_ENV, "1")
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": False}}) is True
    monkeypatch.setenv(mc.HYDRATE_ALL_ENV, "0")
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": True}}) is False


def test_flag_tolerates_malformed_config(isolated):
    assert mc.hydrate_all_enabled({"metadata": "not-a-dict"}) is False


# ── THE ordering defect ────────────────────────────────────────────────────

def _run_prewarm(disc, tickers):
    """Run the prewarm with the network stubbed; return the fetched tickers."""
    fetched = []

    def _stub(ticker, timeout=5.0):
        fetched.append(ticker)
        return {"sector": "Energy", "marketCap": 3e8}

    with patch.object(disc, "_get_stock_info", side_effect=_stub):
        disc._prewarm_info_cache(tickers, max_workers=2)
    return fetched


def test_flag_off_drops_cached_tickers_beyond_the_cap(isolated):
    """Documents the pre-Stage-1 behaviour the flag gates: 600 tickers, ALL
    already cached on disk, cap 500 -> ~100 never get resolved at all."""
    tickers = [f"T{i:04d}" for i in range(600)]
    mc.save_info_cache(_seed_cache(n_fresh=600))
    disc = _disc(config={})  # flag off

    _run_prewarm(disc, tickers)
    assert len(disc._info_cache) == 500, (
        "flag-off behaviour changed; it must stay list-capped at 500")
    assert len([t for t in tickers if t not in disc._info_cache]) == 100


def test_flag_on_hydrates_every_cached_ticker_regardless_of_cap(isolated):
    """The fix: all 600 resolve locally, and NOTHING is fetched."""
    tickers = [f"T{i:04d}" for i in range(600)]
    mc.save_info_cache(_seed_cache(n_fresh=600))
    disc = _disc(config={"metadata": {"hydrate_all": True}})

    fetched = _run_prewarm(disc, tickers)
    assert len(disc._info_cache) == 600, "a cached ticker past the cap was dropped"
    assert fetched == [], "hydration must never fetch"
    assert all(disc._info_cache[t]["sector"] == "Technology" for t in tickers)
    assert disc._unresolved_info == set()


def test_flag_on_reports_unresolved_instead_of_fetching(isolated):
    """900 tickers, 600 locally cached -> 600 hydrated, 300 unresolved,
    ZERO network calls. The scan never fetches; ingest_daily owns refresh."""
    tickers = [f"T{i:04d}" for i in range(900)]
    mc.save_info_cache(_seed_cache(n_fresh=600))
    disc = _disc(config={"metadata": {"hydrate_all": True}})

    fetched = _run_prewarm(disc, tickers)
    assert fetched == [], "the scan fetched a residual ticker"
    assert len(disc._info_cache) == 600, "expected exactly the 600 cached names"
    assert len(disc._unresolved_info) == 300, "unresolved must be reported"
    assert disc._unresolved_info == {f"T{i:04d}" for i in range(600, 900)}


def test_flag_on_prewarm_makes_no_network_calls_at_all(isolated):
    """Belt and braces on the same shape, with yf.Ticker itself booby-trapped
    rather than _get_stock_info stubbed."""
    tickers = [f"T{i:04d}" for i in range(900)]
    mc.save_info_cache(_seed_cache(n_fresh=600))
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    with patch.object(sd.yf, "Ticker", side_effect=AssertionError("network!")):
        disc._prewarm_info_cache(tickers, max_workers=2)
    assert len(disc._info_cache) == 600
    assert len(disc._unresolved_info) == 300


def test_flag_on_does_not_refetch_already_in_memory(isolated):
    tickers = ["AAA", "BBB"]
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    disc._info_cache["AAA"] = {"sector": "Preloaded"}
    fetched = _run_prewarm(disc, tickers)
    assert fetched == [], "local-only: BBB is reported unresolved, not fetched"
    assert disc._info_cache["AAA"] == {"sector": "Preloaded"}
    assert disc._unresolved_info == {"BBB"}


def test_flag_on_stale_record_gives_sector_only_not_fundamentals(isolated):
    """Stage-0 field policy, preserved: a stale record's real sector IS a usable
    provisional fallback; its stale fundamentals are NOT and must never reach
    the scorer's quality/earnings factors."""
    tickers = ["S0000", "S0001"]
    mc.save_info_cache(_seed_cache(n_fresh=0, n_stale=2, prefix="S"))
    disc = _disc(config={"metadata": {"hydrate_all": True}})

    fetched = _run_prewarm(disc, tickers)
    assert fetched == []
    for t in tickers:
        assert disc._info_cache[t] == {"sector": "Utilities"}, \
            "expected a sector-only provisional view"
        assert "marketCap" not in disc._info_cache[t], \
            "stale fundamentals leaked into the scan"
    assert disc._unresolved_info == set(), \
        "a stale-but-classifiable name is resolved, not unresolved"


def test_flag_on_reports_unresolved_only_when_nothing_is_known(isolated):
    """No record and no sector-map entry -> genuinely unresolved."""
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    fetched = _run_prewarm(disc, ["GHOST"])
    assert fetched == []
    assert disc._unresolved_info == {"GHOST"}
    # Bulk hydration leaves unresolved tickers OUT of _info_cache; the {}
    # placeholder is inserted later by _get_stock_info if anything asks.
    assert "GHOST" not in disc._info_cache
    with patch.object(sd.yf, "Ticker", side_effect=AssertionError("network!")):
        assert disc._get_stock_info("GHOST") == {}


def test_flag_on_hydrates_from_sector_map_when_pkl_has_nothing(isolated):
    """The canonical resolver consults BOTH caches, not just the pickle."""
    mc.save_sector_mapping({"MAPONLY": "Financial Services"})
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    _run_prewarm(disc, ["MAPONLY"])
    assert disc._info_cache["MAPONLY"] == {"sector": "Financial Services"}
    assert disc._unresolved_info == set()


# ── #4: real mapped sector merged into fresh-but-blank fundamentals ────────

def test_fresh_blank_sector_gets_real_sector_merged_from_sector_map(isolated):
    """A fresh record with a blank/Unknown sector, where sector_mapping.json
    knows the real one: the resolver must MERGE, not choose. Otherwise the
    scorer sees good fundamentals stamped "Unknown" and the board shows an
    unclassified name we could already classify."""
    now = time.time()
    mc.save_info_cache({"BLANK": ({"sector": "Unknown", "marketCap": 4.2e8,
                                   "grossMargins": 0.4}, now - FRESH_AGE)})
    mc.save_sector_mapping({"BLANK": "Industrials"})

    resolution = mc.resolve(["BLANK"])
    view = mc.info_view(resolution, "BLANK")
    assert view["sector"] == "Industrials", "real mapped sector was not merged in"
    assert view["marketCap"] == 4.2e8, "fresh fundamentals were discarded"
    assert view["grossMargins"] == 0.4


def test_merge_applies_through_the_scan_hydration_path(isolated):
    now = time.time()
    mc.save_info_cache({"BLANK": ({"sector": "", "marketCap": 1e8}, now - FRESH_AGE)})
    mc.save_sector_mapping({"BLANK": "Energy"})
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    _run_prewarm(disc, ["BLANK"])
    assert disc._info_cache["BLANK"]["sector"] == "Energy"
    assert disc._info_cache["BLANK"]["marketCap"] == 1e8


def test_real_record_sector_is_not_overwritten_by_the_map(isolated):
    """One-way merge only: a real sector on the record wins."""
    now = time.time()
    mc.save_info_cache({"REAL": ({"sector": "Technology", "marketCap": 1e8},
                                 now - FRESH_AGE)})
    mc.save_sector_mapping({"REAL": "Energy"})
    view = mc.info_view(mc.resolve(["REAL"]), "REAL")
    assert view["sector"] == "Technology"


def test_flag_on_get_stock_info_is_local_only(isolated):
    """The choke point: _analyze_stock and the prewarm both route through here."""
    mc.save_info_cache(_seed_cache(n_fresh=1))
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    with patch.object(sd.yf, "Ticker", side_effect=AssertionError("network!")):
        assert disc._get_stock_info("T0000")["sector"] == "Technology"
        assert disc._get_stock_info("MISSING") == {}
    assert "MISSING" in disc._unresolved_info


def test_flag_off_get_stock_info_still_fetches(isolated):
    """Equivalence: flag off must still reach the network on a local miss."""
    calls = []

    class _T:
        def __init__(self, sym):
            calls.append(sym)

        @property
        def info(self):
            return {"sector": "FromNetwork"}

    disc = _disc(config={})
    with patch.object(sd.yf, "Ticker", _T):
        assert disc._get_stock_info("MISSING") == {"sector": "FromNetwork"}
    assert calls == ["MISSING"]


def test_hydrate_helper_is_uncapped_and_makes_no_network_calls(isolated):
    mc.save_info_cache(_seed_cache(n_fresh=1200))
    disc = _disc()
    with patch.object(sd.yf, "Ticker", side_effect=AssertionError("network!")):
        n = disc._hydrate_info_from_local([f"T{i:04d}" for i in range(1200)])
    assert n == 1200


# ── Analyze path: zero network ─────────────────────────────────────────────

def test_analyze_prewarm_makes_zero_network_calls_when_flag_on(isolated):
    mc.save_info_cache(_seed_cache(n_fresh=50))
    tickers = [f"T{i:04d}" for i in range(50)]
    with patch.object(sd.yf, "Ticker",
                      side_effect=AssertionError("Analyze hit the network")):
        out = sd.prewarm_info_for_tickers(
            tickers, config={"metadata": {"hydrate_all": True}})
    assert len(out) == 50
    assert all(out[t]["sector"] == "Technology" for t in tickers)


def test_analyze_prewarm_unresolved_ticker_yields_empty_dict(isolated):
    """An unresolved ticker yields {} — the same shape a failed fetch returns,
    so existing callers already handle it.

    COUNT invocations rather than raise. `prewarm_info_for_tickers`'s legacy
    `_fetch_one` wraps its fetch in `except Exception`, so a raising mock is
    swallowed and it returns `{"NOPE": {}}` too — the `out` assertion alone
    passes with the flag OFF and is therefore vacuous. The call-count
    assertion is what makes this test discriminate.
    """
    with patch.object(sd.yf, "Ticker") as ticker_mock:
        out = sd.prewarm_info_for_tickers(
            ["NOPE"], config={"metadata": {"hydrate_all": True}})
    assert ticker_mock.call_count == 0, (
        f"Analyze prewarm made {ticker_mock.call_count} network call(s)")
    assert out == {"NOPE": {}}, "callers already handle {} from a failed fetch"


def test_analyze_prewarm_gives_stale_sector_but_no_stale_fundamentals(isolated):
    """Field policy: a stale sector is a usable fallback; stale fundamentals
    must never reach the scorer's quality/earnings factors."""
    mc.save_info_cache(_seed_cache(n_fresh=0, n_stale=1, prefix="S"))
    with patch.object(sd.yf, "Ticker", side_effect=AssertionError("network!")):
        out = sd.prewarm_info_for_tickers(
            ["S0000"], config={"metadata": {"hydrate_all": True}})
    assert out["S0000"] == {"sector": "Utilities"}
    assert "marketCap" not in out["S0000"]


def test_analyze_prewarm_still_uses_network_when_flag_off(isolated):
    """Flag off must be unchanged: it fetches, cache or no cache."""
    mc.save_info_cache(_seed_cache(n_fresh=3))
    calls = []

    class _T:
        def __init__(self, sym):
            calls.append(sym)

        @property
        def info(self):
            return {"sector": "FromNetwork"}

    with patch.object(sd.yf, "Ticker", _T):
        out = sd.prewarm_info_for_tickers(["T0000", "T0001", "T0002"], config={})
    assert sorted(calls) == ["T0000", "T0001", "T0002"]
    assert out["T0000"] == {"sector": "FromNetwork"}


# ── cache-path isolation ───────────────────────────────────────────────────

def test_hydration_reads_the_isolated_path_not_production(isolated, monkeypatch):
    """Hydration must go through the Stage-0 seam, so MCR_DATA_DIR governs it."""
    mc.save_info_cache(_seed_cache(n_fresh=5))
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    assert disc._hydrate_info_from_local([f"T{i:04d}" for i in range(5)]) == 5

    # Move the root: the same tickers must no longer resolve.
    other = isolated.parent / "other_root"
    monkeypatch.setenv("MCR_DATA_DIR", str(other))
    disc2 = _disc(config={"metadata": {"hydrate_all": True}})
    assert disc2._hydrate_info_from_local([f"T{i:04d}" for i in range(5)]) == 0


def test_hydration_never_touches_the_real_production_cache(isolated):
    """The Stage-0 guard still covers the Stage-1 path."""
    with patch.object(mc, "_PATH_OVERRIDE", None), \
         patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("MCR_DATA_DIR", None)
        disc = _disc(config={"metadata": {"hydrate_all": True}})
        with pytest.raises(RuntimeError, match="REAL production cache"):
            disc._hydrate_info_from_local(["AAA"])


# ── watchlist rebuilding: zero network ─────────────────────────────────────

def _wl_entry(ticker, sector="Unknown"):
    from watchlist_manager import WatchlistEntry
    return WatchlistEntry(ticker=ticker, sector=sector, status="ACTIVE")


def test_watchlist_backfill_makes_zero_network_calls_when_flag_on(isolated):
    """The sector backfill in the watchlist rebuild must not fetch."""
    import watchlist_manager as wm

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "test-desk"
    mgr.config = {"metadata": {"hydrate_all": True}}
    entries = [_wl_entry(f"W{i:03d}") for i in range(30)]

    mc.save_sector_mapping({"W000": "Healthcare", "W001": "Energy"})
    # watchlist_manager imports yfinance lazily inside the fetch helper, so
    # patch the library itself — stricter: it also catches any new import site.
    #
    # COUNT invocations rather than raise. `_fetch_sector_with_timeout` wraps
    # its fetch in `except Exception`, so a raising mock is swallowed and the
    # assertion would pass whether or not the call was made — a vacuous test.
    with patch("yfinance.Ticker") as ticker_mock:
        filled = mgr._backfill_missing_sectors(entries, batch_limit=20)
    assert ticker_mock.call_count == 0, (
        f"watchlist rebuild made {ticker_mock.call_count} network call(s)")

    assert filled == 2, "the two locally known sectors must still resolve"
    assert entries[0].sector == "Healthcare"
    assert entries[1].sector == "Energy"
    assert all(e.sector == "Unknown" for e in entries[2:20]), \
        "unresolved entries are reported as Unknown, not fetched"


def test_watchlist_backfill_repairs_every_entry_not_just_batch_limit(isolated):
    """#2: batch_limit bounds NETWORK wall-clock, not free local lookups.

    30 entries whose sectors are all locally known, batch_limit=20 — every one
    must be repaired. The old code sliced to 20 first and abandoned 10 names on
    "Unknown" for no reason at all."""
    import watchlist_manager as wm

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "test-desk"
    mgr.config = {"metadata": {"hydrate_all": True}}
    entries = [_wl_entry(f"B{i:03d}") for i in range(30)]

    # Half known via the sector map, half only via the .info pickle — proving
    # the resolver consults BOTH.
    mc.save_sector_mapping({f"B{i:03d}": "Healthcare" for i in range(15)})
    now = time.time()
    mc.save_info_cache({f"B{i:03d}": ({"sector": "Energy"}, now - FRESH_AGE)
                        for i in range(15, 30)})

    with patch("yfinance.Ticker") as ticker_mock:
        filled = mgr._backfill_missing_sectors(entries, batch_limit=20)

    assert ticker_mock.call_count == 0
    assert filled == 30, f"only {filled}/30 repaired — batch_limit capped local work"
    assert all(e.sector != "Unknown" for e in entries)
    assert sum(1 for e in entries if e.sector == "Healthcare") == 15
    assert sum(1 for e in entries if e.sector == "Energy") == 15


def test_watchlist_backfill_loads_the_cache_once_for_the_whole_set(isolated):
    """EXACTLY once for the batch — not once per entry, and not never.

    `<= 1` would also pass on the legacy flag-off branch, which never calls
    `load_info_cache` at all (it sees only the sector map); `== 1` pins that
    the bulk resolver ran and read the pickle a single time for all 40.
    """
    import watchlist_manager as wm

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "test-desk"
    mgr.config = {"metadata": {"hydrate_all": True}}
    entries = [_wl_entry(f"C{i:03d}") for i in range(40)]

    with patch.object(mc, "load_info_cache", wraps=mc.load_info_cache) as loader, \
         patch("yfinance.Ticker"):
        mgr._backfill_missing_sectors(entries, batch_limit=20)
    assert loader.call_count == 1, \
        f"loaded the .info cache {loader.call_count}x for 40 entries (expected 1)"


def test_watchlist_backfill_still_fetches_when_flag_off(isolated):
    """Equivalence: flag off keeps the legacy network backfill."""
    import watchlist_manager as wm

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "test-desk"
    mgr.config = {}
    entries = [_wl_entry("W999")]

    with patch.object(mgr, "_fetch_sector_with_timeout",
                      return_value="Industrials") as fetch:
        filled = mgr._backfill_missing_sectors(entries, batch_limit=20)
    assert filled == 1
    assert fetch.called, "flag off must still use the network backfill"
    assert entries[0].sector == "Industrials"


# ── CompositionLayer (reached during Analyze): zero network ────────────────

def test_composition_layer_sector_lookup_is_local_only_when_flag_on(isolated):
    """get_sector's yfinance fallback — and its whole-map JSON write — had no
    business on a decision path."""
    import sector_mapper

    # Count, don't raise: get_sector swallows exceptions and returns "Unknown",
    # so a raising mock would make this pass with or without the gate.
    with patch.object(sector_mapper.yf, "Ticker") as ticker_mock:
        assert sector_mapper.get_sector(
            "NOPE", mapping={}, config={"metadata": {"hydrate_all": True}}) == "Unknown"
    assert ticker_mock.call_count == 0, (
        f"CompositionLayer made {ticker_mock.call_count} network call(s)")


def test_composition_layer_sector_lookup_writes_nothing_when_flag_on(isolated):
    import sector_mapper

    mc.save_sector_mapping({"AAA": "Technology"})
    before = mc.sector_map_file().read_bytes()
    with patch.object(sector_mapper.yf, "Ticker") as ticker_mock:
        sector_mapper.get_sector("NOPE", mapping={},
                                 config={"metadata": {"hydrate_all": True}})
    assert ticker_mock.call_count == 0
    assert mc.sector_map_file().read_bytes() == before


def _state_with_positions(rows):
    """Minimal PortfolioState stand-in for CompositionLayer.

    Carries the columns process() touches (`_check_top3_limit` reads shares and
    current_price), defaulted so callers only specify what the test is about.
    """
    import pandas as pd
    from types import SimpleNamespace
    filled = []
    for r in rows:
        row = {"shares": 1, "current_price": float(r.get("market_value", 0.0))}
        row.update(r)
        filled.append(row)
    df = pd.DataFrame(filled)
    return SimpleNamespace(positions=df,
                           total_equity=float(df["market_value"].sum()))


def test_composition_layer_held_position_lookup_is_local_only(isolated):
    """CALLER-level (#1): drive CompositionLayer itself with a held position
    whose sector is missing. Testing sector_mapper.get_sector directly misses
    this — _analyze_sectors had its own call site that never passed config."""
    from composition_layer import CompositionLayer

    cl = CompositionLayer(config={"metadata": {"hydrate_all": True}})
    state = _state_with_positions([
        {"ticker": "HELD1", "market_value": 1000.0, "sector": ""},
        {"ticker": "HELD2", "market_value": 500.0, "sector": "nan"},
        {"ticker": "HELD3", "market_value": 500.0, "sector": "Technology"},
    ])
    mc.save_sector_mapping({"HELD1": "Healthcare"})
    before = mc.sector_map_file().read_bytes()

    with patch("yfinance.Ticker") as ticker_mock:
        out = cl._analyze_sectors(state)

    assert ticker_mock.call_count == 0, (
        f"held-position sector lookup made {ticker_mock.call_count} network call(s)")
    assert mc.sector_map_file().read_bytes() == before, \
        "a live decision path rewrote the sector map"
    assert out["Healthcare"] == pytest.approx(50.0)   # HELD1 resolved locally
    assert out["Technology"] == pytest.approx(25.0)   # stored sector honoured
    assert out["Unknown"] == pytest.approx(25.0)      # HELD2 genuinely unknown


def test_composition_layer_held_position_uses_stale_sector_provisionally(isolated):
    from composition_layer import CompositionLayer

    mc.save_info_cache(_seed_cache(n_fresh=0, n_stale=1, prefix="H"))
    cl = CompositionLayer(config={"metadata": {"hydrate_all": True}})
    state = _state_with_positions([
        {"ticker": "H0000", "market_value": 1000.0, "sector": ""},
    ])
    with patch("yfinance.Ticker") as ticker_mock:
        out = cl._analyze_sectors(state)
    assert ticker_mock.call_count == 0
    assert out["Utilities"] == pytest.approx(100.0)


def _buy_proposal(ticker, total_value=100.0):
    """A minimal, valid BuyProposal for driving CompositionLayer.process()."""
    from enhanced_structures import (BuyProposal, ConvictionScore,
                                     ConvictionLevel)
    conviction = ConvictionScore(
        ticker=ticker, composite_score=70.0, conviction_multiplier=1.0,
        final_conviction=70.0, conviction_level=ConvictionLevel.GOOD)
    return BuyProposal(ticker=ticker, shares=10, price=total_value / 10.0,
                       total_value=total_value, conviction_score=conviction,
                       position_size_pct=1.0, rationale="test")


def test_composition_process_resolves_proposal_sector_from_the_pkl(isolated):
    """#1, at the CALLER: a buy proposal known ONLY through
    stock_info_cache.pkl must get its real sector in process().

    Reproduction of the gap: metadata_cache.resolve(["CACHED"]) returned
    Healthcare while CompositionLayer._resolve_sector("CACHED", {}) returned
    Unknown, because it fell through to get_sector() — which only ever reads
    sector_mapping.json. Every such name collapsed into one phantom "Unknown"
    bucket, distorting the sector limit that gates real money."""
    from composition_layer import CompositionLayer

    now = time.time()
    mc.save_info_cache({"CACHED": ({"sector": "Healthcare", "marketCap": 1e8},
                                   now - FRESH_AGE)})
    assert mc.resolve(["CACHED"]).resolved == {"CACHED": "Healthcare"}

    # Discriminating setup: the desk already holds 900 of Healthcare and the
    # sector limit is 40%. If CACHED resolves to Healthcare the buy takes the
    # sector to 100% and MUST be blocked; if it wrongly resolves to "Unknown"
    # it lands in a phantom bucket and sails through. The outcome therefore
    # observes the resolution rather than restating it.
    state = _state_with_positions([
        {"ticker": "HELD", "market_value": 900.0, "sector": "Healthcare"},
    ])
    cache_before = mc.info_cache_file().read_bytes()
    map_before = (mc.sector_map_file().read_bytes()
                  if mc.sector_map_file().exists() else None)

    cl = CompositionLayer(config={"metadata": {"hydrate_all": True}})
    cl.enabled = True
    with patch("yfinance.Ticker") as ticker_mock:
        out = cl.process(state, {}, {"buy_proposals": [_buy_proposal("CACHED", 100.0)]},
                         sector_map=None)

    assert ticker_mock.call_count == 0, (
        f"proposal sector resolution made {ticker_mock.call_count} network call(s)")
    assert mc.info_cache_file().read_bytes() == cache_before, "cache was written"
    after_map = (mc.sector_map_file().read_bytes()
                 if mc.sector_map_file().exists() else None)
    assert after_map == map_before, "sector map was written from a decision path"

    assert len(out["blocked_buys"]) == 1, (
        "the proposal was NOT classified as Healthcare — it fell into the "
        "phantom Unknown bucket and bypassed the sector limit")
    assert out["violations"][0].violation_type == "SECTOR"

    # A/B against flag OFF, which cannot see the pickle: same inputs, the
    # proposal lands in a DIFFERENT sector bucket, so the Healthcare limit does
    # not bind and any block comes from another rule. Proves the assertion
    # above is driven by the new resolution path, not by the setup.
    class _T:
        def __init__(self, sym):
            pass

        @property
        def info(self):
            return {"sector": "Basic Materials"}

    cl_off = CompositionLayer(config={})
    cl_off.enabled = True
    with patch("yfinance.Ticker", _T):
        out_off = cl_off.process(
            state, {}, {"buy_proposals": [_buy_proposal("CACHED", 100.0)]},
            sector_map=None)
    off_types = {v.violation_type for v in out_off["violations"]}
    assert "SECTOR" not in off_types, (
        "flag-off hit the Healthcare sector limit too — the A/B does not "
        "isolate the pickle-backed resolution")


def test_composition_process_bulk_resolves_proposals_once(isolated):
    """Not once per proposal — the pickle is ~33 MB."""
    from composition_layer import CompositionLayer

    cl = CompositionLayer(config={"metadata": {"hydrate_all": True}})
    cl.enabled = True
    proposals = [_buy_proposal(f"Q{i:03d}", total_value=1.0) for i in range(30)]
    state = _state_with_positions([
        {"ticker": "HELD", "market_value": 10_000.0, "sector": "Technology"},
    ])
    with patch.object(mc, "load_info_cache", wraps=mc.load_info_cache) as loader, \
         patch("yfinance.Ticker") as ticker_mock:
        cl.process(state, {}, {"buy_proposals": proposals}, sector_map=None)
    assert ticker_mock.call_count == 0
    assert loader.call_count <= 1, \
        f"loaded the .info cache {loader.call_count}x for 30 proposals"


def test_composition_layer_resolves_all_held_positions_in_one_bulk_call(isolated):
    """Not once per ticker: the 33 MB pickle must be read once for the batch."""
    from composition_layer import CompositionLayer

    cl = CompositionLayer(config={"metadata": {"hydrate_all": True}})
    state = _state_with_positions([
        {"ticker": f"P{i:03d}", "market_value": 100.0, "sector": ""} for i in range(25)
    ])
    with patch.object(mc, "load_info_cache", wraps=mc.load_info_cache) as loader, \
         patch("yfinance.Ticker") as ticker_mock:
        cl._analyze_sectors(state)
    assert ticker_mock.call_count == 0
    assert loader.call_count <= 1, (
        f"loaded the .info cache {loader.call_count}x for 25 held positions")


def test_sector_lookup_still_fetches_when_flag_off(isolated):
    """Equivalence: flag off keeps the legacy fallback."""
    import sector_mapper

    class _T:
        def __init__(self, sym):
            pass

        @property
        def info(self):
            return {"sector": "Basic Materials"}

    with patch.object(sector_mapper.yf, "Ticker", _T):
        assert sector_mapper.get_sector("NOPE", mapping={}, config={}) == "Basic Materials"


# ── #5: an external same-path replacement must become visible ──────────────

def test_external_cache_replacement_at_same_path_is_seen(isolated):
    """The long-running API loads A; the nightly ingest atomically replaces the
    file at the SAME path with B. Under the flag the next read must see B, not
    keep serving A until restart."""
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, time.time() - FRESH_AGE)})
    sd.StockDiscovery._load_disk_info_cache(refresh_on_change=True)
    assert "AAA" in sd.StockDiscovery._disk_info_cache
    assert "BBB" not in sd.StockDiscovery._disk_info_cache

    # Another process replaces the same path (atomic rename, as ingest does).
    time.sleep(0.01)  # ensure a distinguishable mtime
    mc.save_info_cache({"BBB": ({"sector": "Utilities"}, time.time() - FRESH_AGE)})

    sd.StockDiscovery._load_disk_info_cache(refresh_on_change=True)
    assert "BBB" in sd.StockDiscovery._disk_info_cache, \
        "an external refresh at the same path stayed invisible"


def test_flag_off_keeps_legacy_load_once_per_path(isolated):
    """DYNAMIC EQUIVALENCE (#3): the signature probe must not run with the flag
    off. Pre-Stage-1, the class cache loaded once per path for the life of the
    process and an external same-path replacement stayed invisible until
    restart. Making that visible by default would be a silent behaviour change
    on every desk, none of which has opted in."""
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, time.time() - FRESH_AGE)})
    sd.StockDiscovery._load_disk_info_cache()          # default: legacy
    assert "AAA" in sd.StockDiscovery._disk_info_cache

    time.sleep(0.01)
    mc.save_info_cache({"BBB": ({"sector": "Utilities"}, time.time() - FRESH_AGE)})

    sd.StockDiscovery._load_disk_info_cache()          # default: legacy
    assert "BBB" not in sd.StockDiscovery._disk_info_cache, \
        "flag-off started seeing same-path replacements — not byte-identical"


def test_flag_off_get_stock_info_does_not_see_replacement(isolated):
    """Same equivalence, through the real caller rather than the classmethod."""
    now = time.time()
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, now - FRESH_AGE)})
    disc_off = _disc(config={})
    assert disc_off._get_stock_info("AAA")["sector"] == "Energy"

    time.sleep(0.01)
    mc.save_info_cache({"AAA": ({"sector": "Healthcare"}, now - FRESH_AGE)})

    disc_off2 = _disc(config={})   # new instance, same process/class cache
    assert disc_off2._get_stock_info("AAA")["sector"] == "Energy", \
        "flag-off saw an external replacement — legacy contract broken"


def test_flag_on_get_stock_info_does_see_replacement(isolated):
    """The other half: with the flag on, a nightly refresh IS picked up."""
    now = time.time()
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, now - FRESH_AGE)})
    disc_on = _disc(config={"metadata": {"hydrate_all": True}})
    assert disc_on._get_stock_info("AAA")["sector"] == "Energy"

    time.sleep(0.01)
    mc.save_info_cache({"AAA": ({"sector": "Healthcare"}, now - FRESH_AGE)})

    disc_on2 = _disc(config={"metadata": {"hydrate_all": True}})
    assert disc_on2._get_stock_info("AAA")["sector"] == "Healthcare", \
        "flag-on missed a nightly ingest refresh"


def test_external_replacement_visible_to_the_scan_hydration(isolated):
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, time.time() - FRESH_AGE)})
    _run_prewarm(disc, ["AAA"])
    assert disc._info_cache["AAA"]["sector"] == "Energy"

    time.sleep(0.01)
    mc.save_info_cache({"AAA": ({"sector": "Healthcare"}, time.time() - FRESH_AGE)})
    disc2 = _disc(config={"metadata": {"hydrate_all": True}})
    _run_prewarm(disc2, ["AAA"])
    assert disc2._info_cache["AAA"]["sector"] == "Healthcare"


def test_unchanged_file_is_not_reloaded(isolated, monkeypatch):
    """Signature keying must not degenerate into reloading the 33 MB pickle on
    every call — an unchanged file reloads exactly once."""
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, time.time() - FRESH_AGE)})
    sd.StockDiscovery._disk_cache_loaded = False
    sd.StockDiscovery._disk_cache_source = None
    sd.StockDiscovery._disk_cache_signature = None

    calls = {"n": 0}
    real = mc.load_info_cache

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(mc, "load_info_cache", counting)
    for _ in range(5):
        sd.StockDiscovery._load_disk_info_cache(refresh_on_change=True)
    assert calls["n"] == 1, f"reloaded {calls['n']}x for an unchanged file"


def test_reload_happens_once_per_change_not_per_call(isolated, monkeypatch):
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, time.time() - FRESH_AGE)})
    sd.StockDiscovery._disk_cache_loaded = False
    sd.StockDiscovery._disk_cache_source = None
    sd.StockDiscovery._disk_cache_signature = None

    calls = {"n": 0}
    real = mc.load_info_cache

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(mc, "load_info_cache", counting)
    for _ in range(3):
        sd.StockDiscovery._load_disk_info_cache(refresh_on_change=True)
    time.sleep(0.01)
    with patch.object(mc, "load_info_cache", real):
        mc.save_info_cache({"BBB": ({"sector": "Utilities"}, time.time() - FRESH_AGE)})
    for _ in range(3):
        sd.StockDiscovery._load_disk_info_cache(refresh_on_change=True)
    assert calls["n"] == 2, f"expected 1 initial + 1 post-change load, got {calls['n']}"


# ── #6: flag-resolution failure must NOT fail open to the network ──────────

def test_flag_resolution_error_does_not_fall_back_to_network(isolated):
    """A broad try/except around the flag check would turn any error while
    RESOLVING the flag into a silent network fallback — the exact outcome the
    flag exists to prevent."""
    import watchlist_manager as wm

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "test-desk"
    mgr.config = {"metadata": {"hydrate_all": True}}
    entries = [_wl_entry("W000")]

    with patch.object(wm.metadata_cache, "hydrate_all_enabled",
                      side_effect=RuntimeError("flag resolution blew up")), \
         patch("yfinance.Ticker") as ticker_mock:
        with pytest.raises(RuntimeError):
            mgr._backfill_missing_sectors(entries, batch_limit=20)
    assert ticker_mock.call_count == 0, (
        "a flag-resolution error fell back to the network")


# ── #7: strict flag parsing ────────────────────────────────────────────────

@pytest.mark.parametrize("value", [False, "false", "False", "0", "no", "off", "",
                                   None, 0, "maybe", "yes-please", 2, [], {}])
def test_these_values_do_not_enable_the_flag(isolated, value):
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": value}}) is False


@pytest.mark.parametrize("value", [True, "true", "True", "1", "yes", "on", 1])
def test_these_values_do_enable_the_flag(isolated, value):
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": value}}) is True


def test_string_false_does_not_enable_via_env(isolated, monkeypatch):
    monkeypatch.setenv(mc.HYDRATE_ALL_ENV, "false")
    assert mc.hydrate_all_enabled({"metadata": {"hydrate_all": True}}) is False


# ── #9: telemetry is per-run, not cumulative ───────────────────────────────

def test_unresolved_telemetry_does_not_accumulate_across_runs(isolated):
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    _run_prewarm(disc, ["GHOST1", "GHOST2"])
    assert disc._unresolved_info == {"GHOST1", "GHOST2"}

    # Same instance reused for a second scan with a different universe.
    _run_prewarm(disc, ["GHOST3"])
    assert disc._unresolved_info == {"GHOST3"}, \
        "telemetry accumulated across runs on a reused instance"


def test_hydration_performs_no_writes(isolated):
    mc.save_info_cache(_seed_cache(n_fresh=5))
    target = mc.info_cache_file()
    before = target.read_bytes()
    disc = _disc(config={"metadata": {"hydrate_all": True}})
    disc._hydrate_info_from_local([f"T{i:04d}" for i in range(5)])
    assert target.read_bytes() == before, "hydration must be read-only"
