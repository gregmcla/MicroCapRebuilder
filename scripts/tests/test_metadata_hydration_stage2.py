#!/usr/bin/env python3
"""Stage 2 — watchlist CONSUMPTION of the local metadata caches.

Stage 1 made the interactive paths resolve `.info` locally. Stage 2 makes the
watchlist rebuild actually *keep* what those caches know, in both directions:

  * a candidate carrying "Unknown" is upgraded before it is ever persisted;
  * an existing entry whose sector is Unknown, or whose market_cap_m is
    0.0/NaN, is refreshed;
  * a real stored value is never traded down for a worse one.

"Worse" is provenance, not membership. `Resolution.resolved` mixes three
sources — a fresh `.info` record, a STALE record, and the untimestamped
`sector_mapping.json` — and only the first is strong enough to correct an
existing real sector. Tests 1-4 below are the discriminating set: they use the
SAME incoming sector value and differ only in where it came from, so an
implementation that infers freshness from `resolved` membership fails 2 and 3
while still passing 1 and 4.

Flag OFF must remain byte-identical, which test 11 checks against the file the
pre-Stage-2 code path produces rather than against an expectation.
"""
import json
import math
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache as mc

FRESH_AGE = 5 * 86400
STALE_AGE = 200 * 86400


# ── harness ────────────────────────────────────────────────────────────────

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Full isolation for a real `update_watchlist()` run.

    `scripts/tests/conftest.py` already points MCR_DATA_DIR and
    `score_store.DEFAULT_DATA_DIR` at tmp_path. Two seams still resolve from
    IMPORT-time, repo-relative constants and would otherwise write into the
    live tree — `watchlist_manager.BACKUP_DIR` (a daily watchlist snapshot)
    and `data_files.PORTFOLIOS_DIR` (transaction history reads).

    `portfolio_lock` used to need a third patch here (`_DATA_DIR`, the
    `.write.lock`). It now resolves from MCR_DATA_DIR per call, like
    `scan_health` and `watchlist_events`, so the env var above covers it — one
    path mechanism for every file under a desk directory rather than a patch
    per module. `test_12b` asserts that; `test_desk_root_isolation.py` pins the
    per-call contract itself.
    """
    import watchlist_manager as wm
    import data_files

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    monkeypatch.delenv(mc.HYDRATE_ALL_ENV, raising=False)
    monkeypatch.setattr(wm, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    return tmp_path


def _mgr(tmp_path, hydrate: bool, portfolio_id: str = "test-desk", **config):
    """A WatchlistManager wired to tmp files, bypassing config discovery."""
    import watchlist_manager as wm

    cfg = {"metadata": {"hydrate_all": hydrate}} if hydrate is not None else {}
    cfg.update(config)

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    mgr.discovery_config = {}
    mgr.max_tickers = 250
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = 250
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    return mgr


def _entry(ticker, sector="Unknown", market_cap_m=0.0, **kw):
    from watchlist_manager import WatchlistEntry
    return WatchlistEntry(ticker=ticker, sector=sector,
                          market_cap_m=market_cap_m, status="ACTIVE", **kw)


def _seed_watchlist(mgr, entries):
    with open(mgr._watchlist_file, "w") as f:
        from dataclasses import asdict
        for e in entries:
            f.write(json.dumps(asdict(e)) + "\n")


def _stock(ticker, sector="Unknown", market_cap_m=0.0, score=80.0):
    """A DiscoveredStock as the score-all path emits one."""
    from stock_discovery import DiscoveredStock
    from datetime import date
    return DiscoveredStock(
        ticker=ticker, source="SCORE_ALL", discovery_score=score,
        sector=sector, market_cap_m=market_cap_m, avg_volume=100_000,
        current_price=5.0, momentum_20d=0.0, rsi_14=50.0, volume_ratio=1.0,
        near_52wk_high_pct=10.0, discovered_date=date.today().isoformat(),
        notes="fixture")


class _FakeStore:
    """ScoreStore stand-in: returns a fixed blended ranking."""
    rows = []

    def __init__(self, portfolio_id):
        pass

    def cleanup(self, keep_days=30):
        pass

    def get_top_by_blended(self, n=0, delta_weight=0.3):
        return list(self.rows)


def _run_update(mgr, discovered=(), scores=()):
    """Drive a real update_watchlist() with discovery and ScoreStore stubbed."""
    import score_store
    import stock_discovery

    _FakeStore.rows = [(t, c, d) for t, c, d in scores]
    with patch.object(stock_discovery, "discover_stocks",
                      return_value=list(discovered)), \
         patch.object(score_store, "ScoreStore", _FakeStore), \
         patch("yfinance.Ticker") as ticker_mock:
        stats = mgr.update_watchlist(run_discovery=True)
    return stats, ticker_mock


def _by_ticker(mgr):
    return {e.ticker: e for e in mgr._load_watchlist()}


# ── 1-4: provenance discriminators ─────────────────────────────────────────
#
# Same incoming sector ("Industrials"), four different provenances. Only the
# fresh record may displace a real stored sector.

def test_1_existing_real_sector_is_overwritten_by_a_fresh_record(isolated):
    """A fresh, timestamped record outranks a stored real sector.

    Reclassifications and re-domiciles are real; refusing them would freeze
    every sector at whatever it was the first time it resolved.
    """
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("AAA", sector="Technology")])
    mc.save_info_cache({"AAA": ({"sector": "Industrials"}, time.time() - FRESH_AGE)})

    _run_update(mgr, scores=[("AAA", 90.0, 1.0)])
    assert _by_ticker(mgr)["AAA"].sector == "Industrials"


def test_2_existing_real_sector_survives_a_stale_record(isolated):
    """Identical value and identical code path to test 1 — only the record's
    AGE differs. A stale record's sector is provisional: usable to fill a
    blank, never to overwrite something real."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("AAA", sector="Technology")])
    mc.save_info_cache({"AAA": ({"sector": "Industrials"}, time.time() - STALE_AGE)})

    _run_update(mgr, scores=[("AAA", 90.0, 1.0)])
    assert _by_ticker(mgr)["AAA"].sector == "Technology", \
        "a stale record displaced a real stored sector"


def test_3_existing_real_sector_survives_a_sector_map_only_value(isolated):
    """sector_mapping.json carries NO timestamp, so its age is unknowable and
    it can only ever rank provisional — even though `resolve()` files it in
    `resolved` exactly like a fresh hit. This is the case `provisional` alone
    cannot express: a sector-map hit never appears in that list."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("AAA", sector="Technology")])
    mc.save_sector_mapping({"AAA": "Industrials"})

    _run_update(mgr, scores=[("AAA", 90.0, 1.0)])
    assert _by_ticker(mgr)["AAA"].sector == "Technology", \
        "an untimestamped sector-map value displaced a real stored sector"


def test_4_existing_unknown_is_upgraded_by_a_sector_map_only_value(isolated):
    """The other half of test 3: provisional still beats nothing at all."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("AAA", sector="Unknown")])
    mc.save_sector_mapping({"AAA": "Industrials"})

    _run_update(mgr, scores=[("AAA", 90.0, 1.0)])
    assert _by_ticker(mgr)["AAA"].sector == "Industrials"


def test_4b_blank_none_and_malformed_never_displace_a_real_sector(isolated):
    """Unknown / "" / None / a non-string, straight at the merge rule."""
    for junk in ("Unknown", "", "  ", None, "None", "null", 17, object()):
        assert mc.merge_field("Technology", junk, mc.SOURCE_FRESH) == "Technology", \
            f"{junk!r} displaced a real sector"
    # ...and an ABSENT source cannot win even carrying a real-looking value.
    assert mc.merge_field("Technology", "Industrials", mc.SOURCE_ABSENT) == "Technology"


# ── the legacy/strict sector-predicate split ───────────────────────────────
#
# Stage 2 needs a strict "is this actually a sector string" test. The obvious
# move — tighten `is_real_sector()` — is wrong: that predicate is shared by
# `merge_meta()`, `save_sector_mapping()` and `resolve()`, all of which run on
# the flag-OFF path for every desk, so tightening it changes global behaviour
# behind a flag that must change nothing when off. The strictness lives in a
# separate predicate wired only into the Stage 2 merge.

# Value matrix spanning every branch of the legacy predicate, including the
# `str()`-coercion cases where the two predicates deliberately disagree.
_SECTOR_VALUES = [
    "Technology", "Industrials", " Energy ", "Unknown", "unknown", "None",
    "none", "null", "", "   ", None, 0, 17, 1.5, True, False, [], ["Tech"],
    {}, {"a": 1}, object(),
]


def _is_real_sector_at_head(value):
    """The implementation exactly as it stood at HEAD when Stage 2 began
    (commit 7b7d9d70, scripts/metadata_cache.py). Reproduced here so the test
    compares against the historical BEHAVIOUR, not against whatever the module
    currently does."""
    _blank = {"", "Unknown", "None", "none", "null"}
    return bool(value) and str(value).strip() not in _blank


def test_4d_legacy_is_real_sector_is_byte_for_byte_unchanged(isolated):
    """The shared predicate must behave exactly as it did at HEAD.

    Includes the lax cases (`17`, `["Tech"]` -> True via `str()` coercion). They
    look like defects, but flag-off callers have always seen them and Stage 2 is
    not the place to change that.
    """
    for value in _SECTOR_VALUES:
        assert mc.is_real_sector(value) == _is_real_sector_at_head(value), \
            f"is_real_sector({value!r}) diverged from HEAD"

    # Pin the two coercion cases explicitly, so a future tightening cannot slip
    # through by also being "fixed" in the reference implementation above.
    assert mc.is_real_sector(17) is True
    assert mc.is_real_sector(["Tech"]) is True


def test_4e_strict_field_predicate_rejects_what_legacy_coerces(isolated):
    """The two predicates must actually differ — otherwise the split is a
    no-op and Stage 2 is still running the lax rule."""
    diverged = [v for v in _SECTOR_VALUES
                if mc.is_real_sector(v) != mc.is_real_sector_field(v)]
    assert diverged, "is_real_sector_field is not stricter than is_real_sector"
    for value in diverged:
        assert mc.is_real_sector(value) and not mc.is_real_sector_field(value)
        assert not isinstance(value, str)

    # Agreement on everything that IS a string.
    for value in _SECTOR_VALUES:
        if isinstance(value, str):
            assert mc.is_real_sector(value) == mc.is_real_sector_field(value)


def test_4f_stage2_merge_rejects_non_string_sectors(isolated):
    """`merge_field` defaults to the strict predicate, so a non-string can
    neither displace a real sector nor fill a blank one."""
    for junk in (17, 1.5, True, ["Tech"], {"a": 1}, object()):
        assert mc.is_real_sector(junk), f"{junk!r} is not a legacy-lax case"
        assert mc.merge_field("Technology", junk, mc.SOURCE_FRESH) == "Technology", \
            f"{junk!r} displaced a real sector"
        assert mc.merge_field("Unknown", junk, mc.SOURCE_FRESH) == "Unknown", \
            f"{junk!r} filled a blank sector"


def test_4g_a_non_string_sector_in_the_cache_never_reaches_an_entry(isolated):
    """End to end: corrupt `.info` sector, flag ON. The entry stays Unknown
    rather than acquiring `17` — and the corrupt value must not be laundered
    into a real-looking sector on the way through."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("JUNK", sector="Unknown"),
                          _entry("REAL", sector="Technology")])
    now = time.time()
    mc.save_info_cache({
        "JUNK": ({"sector": 17, "marketCap": 2e8}, now - FRESH_AGE),
        "REAL": ({"sector": ["Industrials"], "marketCap": 2e8}, now - FRESH_AGE),
    })

    _run_update(mgr, scores=[("JUNK", 90.0, 0.0), ("REAL", 89.0, 0.0)])

    got = _by_ticker(mgr)
    assert got["JUNK"].sector == "Unknown", f"got {got['JUNK'].sector!r}"
    assert got["REAL"].sector == "Technology", f"got {got['REAL'].sector!r}"
    # Fundamentals were fresh and well-formed, so the caps still refresh —
    # rejecting a bad sector must not throw away the rest of the record.
    assert got["JUNK"].market_cap_m == pytest.approx(200.0)


def test_4h_legacy_flag_off_callers_keep_the_lax_rule(isolated):
    """`merge_meta` and `save_sector_mapping` are flag-off-path code. They must
    still see the lax predicate — proof the tightening did not leak out of the
    Stage 2 merge."""
    # merge_meta: a non-string incoming sector is "real" to the legacy rule and
    # therefore still overwrites, exactly as at HEAD.
    assert mc.merge_meta({"sector": "Technology"}, {"sector": 17}) == {"sector": 17}

    # save_sector_mapping: same rule, at the file layer.
    mc.save_sector_mapping({"ZZZ": "Technology"})
    mc.save_sector_mapping({"ZZZ": 17})
    assert mc.load_sector_mapping()["ZZZ"] == 17


def test_4c_stale_record_still_fills_a_blank(isolated):
    """Provisional > nothing, at the entry-hydration seam."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("AAA", sector="Unknown")])
    mc.save_info_cache({"AAA": ({"sector": "Industrials"}, time.time() - STALE_AGE)})

    _run_update(mgr, scores=[("AAA", 90.0, 1.0)])
    assert _by_ticker(mgr)["AAA"].sector == "Industrials"


# ── 5-6: market cap ────────────────────────────────────────────────────────

def test_5_market_cap_refreshes_from_fresh_fundamentals(isolated):
    """Real, 0.0 and NaN starting values all end at the fresh cap.

    0.0 is what `info.get("marketCap", 0) / 1e6` yields when `.info` never
    resolved — "absent", not "worthless" — and NaN is truthy, so neither can be
    detected by `if entry.market_cap_m`.
    """
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [
        _entry("REAL", sector="Technology", market_cap_m=412.0),
        _entry("ZERO", sector="Technology", market_cap_m=0.0),
        _entry("NANN", sector="Technology", market_cap_m=float("nan")),
    ])
    now = time.time()
    mc.save_info_cache({t: ({"sector": "Technology", "marketCap": 388_500_000}, now - FRESH_AGE)
                        for t in ("REAL", "ZERO", "NANN")})

    _run_update(mgr, scores=[(t, 90.0, 1.0) for t in ("REAL", "ZERO", "NANN")])

    got = _by_ticker(mgr)
    for t in ("REAL", "ZERO", "NANN"):
        assert got[t].market_cap_m == pytest.approx(388.5), \
            f"{t} cap is {got[t].market_cap_m}"
        assert not math.isnan(got[t].market_cap_m)


def test_6_stale_market_cap_is_never_written(isolated):
    """A stale record's SECTOR is usable; its fundamentals are not.

    The stale record here carries both, so an implementation that reads the cap
    off the same record it took the sector from is caught: the sector must
    upgrade and the cap must not move.
    """
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [
        _entry("KEEP", sector="Technology", market_cap_m=412.0),
        _entry("BLNK", sector="Unknown", market_cap_m=0.0),
    ])
    old = time.time() - STALE_AGE
    mc.save_info_cache({
        "KEEP": ({"sector": "Industrials", "marketCap": 999_000_000}, old),
        "BLNK": ({"sector": "Industrials", "marketCap": 999_000_000}, old),
    })

    _run_update(mgr, scores=[("KEEP", 90.0, 1.0), ("BLNK", 89.0, 1.0)])

    got = _by_ticker(mgr)
    assert got["KEEP"].market_cap_m == pytest.approx(412.0), "stale cap overwrote a real one"
    assert got["BLNK"].market_cap_m == 0.0, "stale cap was written into a blank"
    assert got["BLNK"].sector == "Industrials", "the stale SECTOR should still fill a blank"


def test_6b_is_real_cap_rejects_the_absent_encodings(isolated):
    for junk in (None, 0, 0.0, -5.0, float("nan"), float("inf"), "", "abc", {}):
        assert not mc.is_real_cap(junk), f"{junk!r} accepted as a real cap"
    for good in (1, 0.1, 388.5, "42"):
        assert mc.is_real_cap(good)


# ── 7: candidates get locally known metadata before persistence ────────────

def test_7a_discovered_unknown_candidate_is_upgraded_before_persistence(isolated):
    """The scan filed AAA as the literal string "Unknown". The pre-Stage-2
    seed guard was `if ticker not in sector_map`, which reads that as an
    occupied slot and skips the upgrade — the entry lands Unknown and only a
    later run can fix it."""
    mgr = _mgr(isolated, hydrate=True)
    now = time.time()
    mc.save_info_cache({"AAA": ({"sector": "Healthcare", "marketCap": 250_000_000}, now - FRESH_AGE)})

    _run_update(mgr, discovered=[_stock("AAA", sector="Unknown")],
                scores=[("AAA", 90.0, 1.0)])

    got = _by_ticker(mgr)["AAA"]
    assert got.sector == "Healthcare", "discovered Unknown was persisted as-is"
    assert got.market_cap_m == pytest.approx(250.0)


def test_7b_scorestore_only_candidate_gets_local_metadata(isolated):
    """Warm run: discovery returns nothing, every candidate comes from the
    ScoreStore. Those tickers appear in NO scan map, so they are the ones that
    used to be created Unknown/0.0 and stay that way."""
    mgr = _mgr(isolated, hydrate=True)
    now = time.time()
    mc.save_info_cache({"BBB": ({"sector": "Energy", "marketCap": 150_000_000}, now - FRESH_AGE)})
    mc.save_sector_mapping({"CCC": "Utilities"})

    _run_update(mgr, discovered=[], scores=[("BBB", 90.0, 1.0), ("CCC", 88.0, 0.5)])

    got = _by_ticker(mgr)
    assert got["BBB"].sector == "Energy"
    assert got["BBB"].market_cap_m == pytest.approx(150.0)
    assert got["CCC"].sector == "Utilities", "sector-map-only candidate stayed Unknown"
    assert got["CCC"].market_cap_m == 0.0, "no fundamentals exist for CCC — none may be invented"


def test_7c_a_scan_sector_fills_an_unknown_entry(isolated):
    """Requirement: "refreshed from current scan/local metadata". A sector the
    scan resolved but that is absent from the caches still fills a blank."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry("DDD", sector="Unknown")])

    _run_update(mgr, discovered=[_stock("DDD", sector="Financials")],
                scores=[("DDD", 90.0, 1.0)])
    assert _by_ticker(mgr)["DDD"].sector == "Financials"


# ── 8: the whole watchlist, not one network-era batch ──────────────────────

def test_8_every_entry_is_processed_not_just_twenty(isolated):
    """30 repairable entries. `batch_limit=20` bounded NETWORK wall-clock; a
    dict lookup costs nothing, so capping local work just abandons 10 names."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry(f"E{i:03d}") for i in range(30)])
    now = time.time()
    mc.save_info_cache({f"E{i:03d}": ({"sector": "Energy", "marketCap": (i + 1) * 1e6},
                                      now - FRESH_AGE) for i in range(30)})

    stats, _ = _run_update(mgr, scores=[(f"E{i:03d}", 90.0 - i, 0.0) for i in range(30)])

    got = _by_ticker(mgr)
    assert len(got) == 30
    assert all(e.sector == "Energy" for e in got.values()), \
        f"{sum(1 for e in got.values() if e.sector != 'Energy')} entries left Unknown"
    assert all(mc.is_real_cap(e.market_cap_m) for e in got.values())
    assert stats["metadata_hydrated"]["caps"] == 30


# ── 9-10: flag ON does no network and no cache writes ──────────────────────

def test_9_flag_on_full_update_makes_zero_fetches_and_zero_cache_writes(isolated):
    """Counted, not raised: `_backfill_missing_sectors` swallows exceptions
    from its fetch helper, so a raising mock would make this vacuous."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry(f"F{i:03d}") for i in range(10)])
    now = time.time()
    mc.save_info_cache({f"F{i:03d}": ({"sector": "Energy", "marketCap": 1e8}, now - FRESH_AGE)
                        for i in range(5)})
    mc.save_sector_mapping({"F005": "Utilities"})

    with patch.object(mc, "save_info_cache") as save_info, \
         patch.object(mc, "save_sector_mapping") as save_sectors:
        stats, ticker_mock = _run_update(
            mgr, scores=[(f"F{i:03d}", 90.0, 0.0) for i in range(10)])

    assert ticker_mock.call_count == 0, \
        f"flag ON made {ticker_mock.call_count} .info call(s)"
    assert save_info.call_count == 0, "flag ON wrote the .info cache"
    assert save_sectors.call_count == 0, "flag ON wrote the sector map"
    assert stats["metadata_hydrated"]["sectors"] == 6


def test_10_the_shared_cache_is_loaded_once_per_update(isolated):
    """`== 1`, not `<= 1`. The scan-map pass and the entry-hydration pass each
    need a Resolution; re-resolving in Step 7 would re-read the ~33 MB pickle a
    second time in the same rebuild, and `<= 1` would not catch it."""
    mgr = _mgr(isolated, hydrate=True)
    _seed_watchlist(mgr, [_entry(f"G{i:03d}") for i in range(20)])
    now = time.time()
    mc.save_info_cache({f"G{i:03d}": ({"sector": "Energy"}, now - FRESH_AGE)
                        for i in range(20)})

    import score_store
    import stock_discovery
    _FakeStore.rows = [(f"G{i:03d}", 90.0, 0.0) for i in range(20)]
    with patch.object(mc, "load_info_cache", wraps=mc.load_info_cache) as loader, \
         patch.object(stock_discovery, "discover_stocks", return_value=[]), \
         patch.object(score_store, "ScoreStore", _FakeStore), \
         patch("yfinance.Ticker"):
        mgr.update_watchlist(run_discovery=True)

    assert loader.call_count == 1, \
        f"loaded the .info cache {loader.call_count}x in one update (expected 1)"


# ── 11: flag OFF is byte-identical ─────────────────────────────────────────

def test_11_flag_off_output_is_byte_identical_to_the_legacy_path(isolated):
    """A/B on the artifact itself.

    The B side calls the pre-Stage-2 seed inline — the same source, guard and
    iteration order the old code used — so this compares against the legacy
    BEHAVIOUR rather than against an expectation written to match the new code.
    """
    import watchlist_manager as wm

    now = time.time()
    seed_entries = [_entry("H001", sector="Technology", market_cap_m=412.0),
                    _entry("H002", sector="Unknown"),
                    _entry("H003", sector="")]
    cache = {"H001": ({"sector": "Industrials", "marketCap": 5e8}, now - FRESH_AGE),
             "H002": ({"sector": "Energy", "marketCap": 2e8}, now - FRESH_AGE)}
    sectors = {"H003": "Utilities", "H004": "Healthcare"}
    scores = [("H001", 90.0, 1.0), ("H002", 89.0, 0.0),
              ("H003", 88.0, 0.0), ("H004", 87.0, 0.0)]

    mc.save_info_cache(cache)
    mc.save_sector_mapping(sectors)

    # A: the real flag-off run.
    mgr_a = _mgr(isolated, hydrate=False, portfolio_id="ab-a")
    _seed_watchlist(mgr_a, seed_entries)
    with patch.object(mgr_a, "_fetch_sector_with_timeout", return_value=""):
        _run_update(mgr_a, scores=scores)
    produced = mgr_a._watchlist_file.read_bytes()

    # B: the legacy seed, reproduced inline, driving the same rebuild.
    mgr_b = _mgr(isolated, hydrate=False, portfolio_id="ab-b")
    _seed_watchlist(mgr_b, seed_entries)

    def _legacy_seed(self, sector_map, market_cap_map, candidate_tickers,
                     core_tickers):
        from sector_mapper import load_sector_mapping
        global_sectors = load_sector_mapping()
        for ticker in candidate_tickers:
            if ticker not in sector_map and global_sectors.get(ticker):
                sector_map[ticker] = global_sectors[ticker]
        return None

    with patch.object(wm.WatchlistManager, "_resolve_scan_metadata", _legacy_seed), \
         patch.object(mgr_b, "_fetch_sector_with_timeout", return_value=""):
        _run_update(mgr_b, scores=scores)
    expected = mgr_b._watchlist_file.read_bytes()

    assert produced == expected, (
        "flag-off output diverged from the legacy path\n"
        f"produced: {produced.decode()}\nexpected: {expected.decode()}")

    # And the flag-off run must NOT have hydrated: H001 keeps its stored
    # sector, H004 is seeded from the map, market caps stay put.
    got = _by_ticker(mgr_a)
    assert got["H001"].sector == "Technology"
    assert got["H001"].market_cap_m == pytest.approx(412.0)
    assert got["H004"].sector == "Healthcare"


def test_11b_flag_off_never_calls_the_stage2_hydrator(isolated):
    """Structural, not observational: the new code must be unreachable."""
    import watchlist_manager as wm

    mgr = _mgr(isolated, hydrate=False)
    _seed_watchlist(mgr, [_entry("I001")])
    with patch.object(wm.WatchlistManager, "_hydrate_entry_metadata") as hyd, \
         patch.object(mgr, "_fetch_sector_with_timeout", return_value=""):
        _run_update(mgr, scores=[("I001", 90.0, 0.0)])
    assert hyd.call_count == 0


# ── 12: everything else is preserved ───────────────────────────────────────

def test_12_core_status_history_events_and_unrelated_fields_survive(isolated):
    """Hydration may touch `sector` and `market_cap_m`. Nothing else."""
    from dataclasses import asdict

    mgr = _mgr(isolated, hydrate=True)
    kept = _entry("KEEP", sector="Technology", market_cap_m=412.0,
                  added_date="2026-01-15", source="CORE", notes="hand-curated",
                  avg_volume=987_654, social_heat="HOT", social_rank=3,
                  social_bullish_pct=71.5)
    other = _entry("OTHR", sector="Unknown", added_date="2026-02-20",
                   source="SCORE_ALL", notes="from a scan", avg_volume=123)
    _seed_watchlist(mgr, [kept, other])
    with open(mgr._core_watchlist_file, "w") as f:
        f.write(json.dumps({"ticker": "KEEP"}) + "\n")

    before = {e.ticker: asdict(e) for e in mgr._load_watchlist()}
    now = time.time()
    mc.save_info_cache({"OTHR": ({"sector": "Energy", "marketCap": 3e8}, now - FRESH_AGE)})

    # Seed a real event, then resolve the file THROUGH the module rather than
    # reconstructing the path by hand. Both halves were wrong before:
    # `watchlist_events` resolved a repo-relative import-time constant, so the
    # hand-built `isolated / portfolios / ...` path was one this module never
    # wrote to; and with no event seeded the assertion below compared
    # `None == None` and could not have failed either way. See
    # `test_12c_the_event_assertion_in_test_12_can_actually_fail`.
    import watchlist_events
    watchlist_events.record_watchlist_event(
        mgr.portfolio_id, "PRIOR", "added", reason="seeded-history")
    events_file = watchlist_events._events_path(mgr.portfolio_id)
    assert events_file.is_relative_to(isolated), \
        f"event log escaped isolation: {events_file}"
    events_before = events_file.read_bytes()
    assert events_before, "the seeded event did not land — the guard would be vacuous"

    _run_update(mgr, scores=[("KEEP", 95.0, 2.0), ("OTHR", 90.0, 1.0)])

    after = {e.ticker: asdict(e) for e in mgr._load_watchlist()}
    assert set(after) == {"KEEP", "OTHR"}
    assert after["KEEP"]["source"] == "CORE", "CORE designation lost"

    # Only score/recency fields (updated by the rebuild itself) and the two
    # hydrated fields may differ.
    mutable = {"discovery_score", "score_delta", "last_checked", "status",
               "sector", "market_cap_m"}
    for ticker in ("KEEP", "OTHR"):
        changed = {k for k in before[ticker]
                   if before[ticker][k] != after[ticker][k]}
        assert changed <= mutable, f"{ticker} unrelated fields changed: {changed - mutable}"

    # KEEP's real sector and cap were not downgraded; OTHR's Unknown was fixed.
    assert after["KEEP"]["sector"] == "Technology"
    assert after["KEEP"]["market_cap_m"] == pytest.approx(412.0)
    assert after["KEEP"]["social_heat"] == "HOT"
    assert after["KEEP"]["notes"] == "hand-curated"
    assert after["KEEP"]["added_date"] == "2026-01-15"
    assert after["OTHR"]["sector"] == "Energy"
    assert after["OTHR"]["added_date"] == "2026-02-20"

    events_after = events_file.read_bytes()
    assert events_after == events_before, "watchlist event history was mutated"


def test_12c_the_event_assertion_in_test_12_can_actually_fail(isolated):
    """Positive control for test 12's byte-identity guard.

    Test 12 asserts an `update_watchlist()` run appends nothing to the event
    log. That assertion is only worth anything if an actual append WOULD break
    it — so drive the one event-emitting path reachable from `update_watchlist`
    today (`remove_poor_performers`) and assert the bytes move.

    Without this, a future regression that stops resolving the event path
    correctly, or stops writing events at all, would leave test 12 green.
    """
    import watchlist_events

    mgr = _mgr(isolated, hydrate=True, portfolio_id="control-desk")
    # NOT source="CORE" (the `_entry` default) — CORE is exempt from removal,
    # which would make the control silently do nothing.
    _seed_watchlist(mgr, [_entry("LOSER", sector="Technology", source="SCORE_ALL")])

    # 3 sells, all STOP_LOSS -> 100% loss rate, over the 75% removal threshold.
    desk = isolated / "portfolios" / "control-desk"
    (desk / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n"
        + "".join(f"2026-0{i}-01,LOSER,SELL,10,5.0,STOP_LOSS\n" for i in (1, 2, 3)))

    watchlist_events.record_watchlist_event(
        mgr.portfolio_id, "PRIOR", "added", reason="seeded-history")
    events_file = watchlist_events._events_path(mgr.portfolio_id)
    assert events_file.is_relative_to(isolated), \
        f"event log escaped isolation: {events_file}"
    events_before = events_file.read_bytes()

    stats, _ = _run_update(mgr, scores=[("LOSER", 90.0, 0.0)])

    assert stats["poor_performers_removed"] == 1, \
        "the control never removed anything — it proves nothing"
    events_after = events_file.read_bytes()
    assert events_after != events_before, \
        "an event WAS emitted but the byte-identity guard did not notice"
    assert b"poor_performer" in events_after


def test_12b_the_real_data_tree_is_never_touched(isolated):
    """Every desk-directory seam points away from the live tree.

    Two are still import-time constants the fixture patches; the rest resolve
    from MCR_DATA_DIR per call and need no patch. If any one is missed the live
    tree gets written, which is exactly how the production `.info` cache was
    emptied once already.
    """
    import watchlist_manager as wm
    import portfolio_lock
    import data_files
    import scan_health
    import watchlist_events

    repo = Path(wm.__file__).resolve().parent.parent

    # Patched constants.
    assert Path(wm.BACKUP_DIR).resolve() != (repo / "backup").resolve()
    assert Path(data_files.PORTFOLIOS_DIR).resolve() != (repo / "data" / "portfolios").resolve()

    # Per-call resolvers: the assertion is that MCR_DATA_DIR alone moves them.
    live = (repo / "data" / "portfolios").resolve()
    assert Path(portfolio_lock._portfolios_dir()).resolve() != live
    assert Path(scan_health._path("any-desk")).resolve().parent.parent != live
    assert Path(watchlist_events._data_dir()).resolve() != (repo / "data").resolve()
    assert Path(mc.info_cache_file()).resolve() != (
        repo / "data" / "yf_cache" / "stock_info_cache.pkl").resolve()


def test_12d_a_full_update_leaves_the_production_event_logs_byte_identical(isolated):
    """The live tree's event logs, hashed either side of a real rebuild.

    `test_12b` proves the PATHS point elsewhere; this proves the FILES did not
    move — the difference between checking the lock and checking the door. The
    directory set is compared too, because `_events_path` mkdirs
    unconditionally: a regression can leave a directory in `data/portfolios/`
    while changing no file at all, so a files-only fingerprint would miss it.

    The run MUST emit a real event, or this guard is vacuous — a rebuild that
    writes no events leaves the live tree untouched no matter where the module
    resolves. The first draft of this test made exactly that mistake and passed
    against a deliberately reverted `_data_dir`. The poor-performer setup below
    is what forces an actual `_events_path()` call.
    """
    import hashlib
    import watchlist_events

    repo_portfolios = Path(
        watchlist_events.__file__).resolve().parent.parent / "data" / "portfolios"

    def _fingerprint():
        files = {
            str(p.relative_to(repo_portfolios)): hashlib.md5(p.read_bytes()).hexdigest()
            for p in sorted(repo_portfolios.glob("*/watchlist_events.jsonl"))
        }
        dirs = sorted(p.name for p in repo_portfolios.iterdir() if p.is_dir())
        return files, dirs

    before = _fingerprint()

    mgr = _mgr(isolated, hydrate=True, portfolio_id="prod-guard-desk")
    _seed_watchlist(mgr, [_entry("LOSER", sector="Technology", source="SCORE_ALL")])
    desk = isolated / "portfolios" / "prod-guard-desk"
    (desk / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n"
        + "".join(f"2026-0{i}-01,LOSER,SELL,10,5.0,STOP_LOSS\n" for i in (1, 2, 3)))

    stats, _ = _run_update(mgr, discovered=[_stock("BBB", sector="Energy")],
                           scores=[("LOSER", 90.0, 1.0), ("BBB", 88.0, 0.0)])

    assert stats["poor_performers_removed"] == 1, \
        "no event was emitted — the guard below would pass vacuously"
    assert watchlist_events.read_events(mgr.portfolio_id), \
        "the event landed nowhere readable"
    assert _fingerprint() == before, "a real update_watchlist run touched the live tree"


# ── 33-34: the Step-5 seam, tested directly ────────────────────────────────
#
# `_resolve_scan_metadata` (Step 5) and `_hydrate_entry_metadata` (Step 7)
# apply the SAME `merge_field` rule over overlapping ticker sets, and every
# test above asserts on the FINAL file — which Step 7 produces. So Step 7
# repairs whatever Step 5 failed to do, and the tests cannot tell the
# difference. Measured, not assumed: neutralising `_resolve_scan_metadata` to
# a no-op returning None leaves all 26 tests above GREEN.
#
# That was tolerable while nothing consumed Step 5's distinctive output. Its
# `Resolution` covers `sector_map ∪ the WHOLE candidate pool ∪ CORE` — on max,
# `max_tickers * 2` ≈ 1000 names against the ~500 Step 7 sees — and today
# nothing reads the surplus. Stage 3's coverage denominator would be its first
# real consumer, and a wrong universe there either freezes every board or never
# fires. So the seam needs tests that fail when Step 5 is removed, BEFORE
# anything is built on it.
#
# Scope note: Step 5 mutates `sector_map` and `market_cap_map`. There is no
# industry map at this seam and no `industry` field on `WatchlistEntry`.


def _step5_fixture():
    """The four inputs Step 5 takes, covering every provenance in one call."""
    sector_map = {
        "SCANUNK": "Unknown",     # scan filed it Unknown; a fresh record knows better
        "SCANREAL": "Technology",  # scan knows a real sector; a STALE record disagrees
        "RECLASS": "Technology",   # scan knows a real sector; a FRESH record disagrees
    }
    market_cap_map = {"SCANUNK": 0.0, "SCANREAL": 100.0, "RECLASS": 50.0}
    candidates = {"STOREONLY": {"composite": 90.0, "delta": 0.0, "source": "SCORE_ALL"}}
    core = {"COREMAP"}
    return sector_map, market_cap_map, candidates, core


def _seed_step5_caches():
    now = time.time()
    mc.save_info_cache({
        "SCANUNK": ({"sector": "Healthcare", "marketCap": 250_000_000}, now - FRESH_AGE),
        # Stale: its SECTOR must not displace a real one, and its cap never lands.
        "SCANREAL": ({"sector": "Energy", "marketCap": 999_000_000}, now - STALE_AGE),
        "RECLASS": ({"sector": "Industrials", "marketCap": 400_000_000}, now - FRESH_AGE),
        "STOREONLY": ({"sector": "Energy", "marketCap": 150_000_000}, now - FRESH_AGE),
    })
    mc.save_sector_mapping({"COREMAP": "Utilities"})


def test_33a_resolution_universe_is_exactly_scanmap_plus_candidates_plus_core(isolated):
    """The universe contract, captured at the call.

    Asserted two ways because they fail differently. The spy pins the exact
    argument Step 5 hands `resolve()`; the `resolved | missing` identity pins
    what the returned Resolution actually covers. A Step 5 that resolved the
    right list but returned a filtered Resolution passes the first and fails
    the second.
    """
    mgr = _mgr(isolated, hydrate=True)
    sector_map, market_cap_map, candidates, core = _step5_fixture()
    _seed_step5_caches()

    expected = {"SCANUNK", "SCANREAL", "RECLASS", "STOREONLY", "COREMAP"}

    with patch.object(mc, "resolve", wraps=mc.resolve) as spy:
        resolution = mgr._resolve_scan_metadata(
            sector_map, market_cap_map, candidates, core)

    assert spy.call_count == 1, f"resolve() called {spy.call_count}x (expected 1)"
    asked = [str(t).strip().upper() for t in spy.call_args.args[0]]
    assert set(asked) == expected, f"universe was {sorted(set(asked))}"
    assert len(asked) == len(set(asked)), f"universe carries duplicates: {asked}"

    covered = set(resolution.resolved) | set(resolution.missing)
    assert covered == expected, f"Resolution covers {sorted(covered)}"


def test_33b_step5_upgrades_the_sector_map_by_provenance(isolated):
    """Sector-map mutations, one case per source rank.

    RECLASS is the discriminator against the legacy `ticker not in sector_map`
    guard AND against a rank-blind merge: it is already present with a real
    sector, so a membership test skips it, and only a FRESH record may replace
    it. SCANREAL is the mirror — same shape, stale source, must not move.
    """
    mgr = _mgr(isolated, hydrate=True)
    sector_map, market_cap_map, candidates, core = _step5_fixture()
    _seed_step5_caches()

    mgr._resolve_scan_metadata(sector_map, market_cap_map, candidates, core)

    # A scan "Unknown" is ABSENT, not occupied — a fresh record fills it.
    assert sector_map["SCANUNK"] == "Healthcare"
    # A fresh record outranks a real stored sector: reclassifications are real.
    assert sector_map["RECLASS"] == "Industrials"
    # A stale record does not.
    assert sector_map["SCANREAL"] == "Technology", "a stale record displaced a real sector"
    # Tickers the scan never saw are ADDED to the map, from both sources.
    assert sector_map["STOREONLY"] == "Energy", "ScoreStore-only candidate not mapped"
    assert sector_map["COREMAP"] == "Utilities", "CORE ticker not mapped"


def test_33c_step5_writes_only_fresh_market_caps(isolated):
    """Cap mutations. A stale record's SECTOR is usable; its cap is not.

    SCANREAL carries both on one record, so an implementation that reads the
    cap off whatever record it took the sector from is caught here.
    """
    mgr = _mgr(isolated, hydrate=True)
    sector_map, market_cap_map, candidates, core = _step5_fixture()
    _seed_step5_caches()

    mgr._resolve_scan_metadata(sector_map, market_cap_map, candidates, core)

    assert market_cap_map["SCANUNK"] == pytest.approx(250.0), "0.0 not filled from fresh"
    assert market_cap_map["RECLASS"] == pytest.approx(400.0), "fresh cap did not refresh"
    assert market_cap_map["SCANREAL"] == pytest.approx(100.0), "stale cap was written"
    assert market_cap_map["STOREONLY"] == pytest.approx(150.0)
    assert "COREMAP" not in market_cap_map, \
        "a cap was invented for a ticker with no fundamentals"


def test_33d_flag_off_step5_is_the_legacy_seed_unchanged(isolated):
    """Flag OFF: returns None, seeds from the sector map only, keeps the
    `ticker not in sector_map` blind spot, and never touches caps.

    Pinned deliberately. The blind spot is a defect, but it is flag-OFF
    behaviour on every live desk and Stage 2 is not where it changes.
    """
    mgr = _mgr(isolated, hydrate=False)
    sector_map = {"OCCUPIED": "Unknown"}
    market_cap_map = {"OCCUPIED": 0.0}
    mc.save_sector_mapping({"OCCUPIED": "Energy", "FRESHSLOT": "Utilities"})
    mc.save_info_cache({"OCCUPIED": ({"sector": "Healthcare", "marketCap": 5e8},
                                     time.time() - FRESH_AGE)})

    with patch.object(mc, "resolve", wraps=mc.resolve) as spy:
        out = mgr._resolve_scan_metadata(
            sector_map, market_cap_map,
            {"OCCUPIED": {}, "FRESHSLOT": {}}, set())

    assert out is None, "flag OFF must not return a Resolution"
    assert spy.call_count == 0, "flag OFF consulted the bulk resolver"
    assert sector_map["OCCUPIED"] == "Unknown", "the legacy blind spot was 'fixed'"
    assert sector_map["FRESHSLOT"] == "Utilities"
    assert market_cap_map == {"OCCUPIED": 0.0}, "flag OFF touched market caps"


def test_33e_an_empty_universe_resolves_nothing(isolated):
    """No candidates, no scan, no CORE: an empty Resolution and no cache read.

    Guards the `if not universe` short circuit — without it, `resolve([])`
    would load the ~33 MB pickle to answer a question about zero tickers.
    """
    mgr = _mgr(isolated, hydrate=True)
    with patch.object(mc, "resolve", wraps=mc.resolve) as spy:
        out = mgr._resolve_scan_metadata({}, {}, {}, set())

    assert spy.call_count == 0
    assert isinstance(out, mc.Resolution)
    assert out.resolved == {} and out.missing == []


# ── 34: Step 5's output survives to disk without Step 7 ────────────────────
#
# Tests 33* pin Step 5 in isolation. These two pin that its work actually
# reaches the persisted file, by disabling the pass that would otherwise
# reproduce it. With `_hydrate_entry_metadata` a no-op the watchlist on disk is
# Step 6's output built from Step 5's maps, and nothing else.


def _run_update_without_step7(mgr, **kw):
    """Drive a real update with Step 7 neutralised.

    Returns `(stats, hydrate_mock)`. The mock returns `(0, 0)` so Step 7's
    `if filled or caps: save` is skipped too — the file on disk is Step 6's.
    """
    import watchlist_manager as wm
    with patch.object(wm.WatchlistManager, "_hydrate_entry_metadata",
                      return_value=(0, 0)) as hyd:
        stats, _ = _run_update(mgr, **kw)
    return stats, hyd


def test_34a_step5_metadata_reaches_disk_for_scorestore_only_candidates(isolated):
    """Warm run: discovery returns nothing, every candidate is from ScoreStore.

    These tickers appear in NO scan map, so `sector_map.get(t, "Unknown")` at
    entry construction is the whole story — Step 5 is the only thing that can
    put anything there. Fails with Step 5 removed: Unknown / 0.0.
    """
    mgr = _mgr(isolated, hydrate=True, portfolio_id="step5-warm")
    now = time.time()
    mc.save_info_cache({"STORE": ({"sector": "Energy", "marketCap": 150_000_000},
                                  now - FRESH_AGE)})
    mc.save_sector_mapping({"MAPD": "Utilities"})

    stats, hyd = _run_update_without_step7(
        mgr, discovered=[], scores=[("STORE", 90.0, 0.0), ("MAPD", 88.0, 0.0)])

    assert hyd.call_count == 1, "Step 7 did not run — the neutralisation is wrong"
    assert stats["metadata_hydrated"] == {"sectors": 0, "caps": 0}, \
        "Step 7 reported work despite being a no-op"

    got = _by_ticker(mgr)
    assert got["STORE"].sector == "Energy", \
        "fresh-record sector never reached the entry without Step 7"
    assert got["STORE"].market_cap_m == pytest.approx(150.0), \
        "fresh-record cap never reached the entry without Step 7"
    assert got["MAPD"].sector == "Utilities", \
        "sector-map-only sector never reached the entry without Step 7"
    assert got["MAPD"].market_cap_m == 0.0, "a cap was invented for MAPD"


def test_34b_step5_upgrades_a_discovered_unknown_before_it_is_persisted(isolated):
    """The scan filed AAA as the literal string "Unknown".

    Step 6 builds the entry from `sector_map`, so the upgrade has to happen in
    Step 5 or the Unknown is what gets written. Test 7a asserts the same
    outcome but cannot attribute it — Step 7 reproduces it. Here Step 7 is off.

    Single discovered ticker that is also the only candidate, so the fossil
    guard has nothing to prune.
    """
    mgr = _mgr(isolated, hydrate=True, portfolio_id="step5-scan")
    mc.save_info_cache({"AAA": ({"sector": "Healthcare", "marketCap": 250_000_000},
                                time.time() - FRESH_AGE)})

    _, hyd = _run_update_without_step7(
        mgr, discovered=[_stock("AAA", sector="Unknown")],
        scores=[("AAA", 90.0, 1.0)])

    assert hyd.call_count == 1
    got = _by_ticker(mgr)["AAA"]
    assert got.sector == "Healthcare", "discovered Unknown was persisted as-is"
    assert got.market_cap_m == pytest.approx(250.0)
