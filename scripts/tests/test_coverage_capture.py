#!/usr/bin/env python3
"""Stage 4 — the capture must be invisible to everything except its own file.

The whole value of this telemetry is that it can be enabled on a live desk
without changing what that desk trades. Every claim that makes it safe is
mechanical and pinned here:

  * flag OFF is byte-identical to the pre-Stage-4 tree, including no new file;
  * both reports measure ONE board, so their gap is attributable to the flag
    rather than to `_prewarm_info_cache`'s unseeded 500-ticker sample;
  * the counterfactual resolves from local caches only — no fetch, no write,
    and in particular no mutation of the real sector map;
  * capture never activates any Stage-3 lifecycle behaviour;
  * a capture that fails, at any layer, cannot fail or alter the scan;
  * concurrent appends interleave whole records, never fragments;
  * the production data tree is untouched — the only new path is the telemetry
    file, inside the test root.
"""
import hashlib
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import coverage_capture as cc
import metadata_cache as mc
import metadata_coverage as cov

FRESH_AGE = 5 * 86400
STALE_AGE = 400 * 86400


# ── harness ────────────────────────────────────────────────────────────────

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Whole-tree isolation, plus every Stage-4 env override cleared.

    `MCR_DATA_DIR` is already redirected by the autouse conftest fixture; this
    adds the flag env vars, which would otherwise let a developer's shell decide
    the outcome of a flag-off test.
    """
    import watchlist_manager as wm
    import data_files

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    monkeypatch.delenv(cc.CAPTURE_ENV, raising=False)
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)
    monkeypatch.delenv(mc.HYDRATE_ALL_ENV, raising=False)
    monkeypatch.setattr(wm, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    return tmp_path


def _mgr(tmp_path, portfolio_id="s4-desk", capture=False, stage3=False,
         hydrate_all=False, max_tickers=250, metadata=None, **watchlist):
    import watchlist_manager as wm

    watchlist["stage3_enabled"] = stage3
    watchlist[cc.CAPTURE_CONFIG_KEY] = capture
    watchlist.setdefault("max_tickers", max_tickers)
    cfg = {"discovery": {"watchlist": dict(watchlist)},
           "metadata": dict(metadata or {})}
    cfg["metadata"].setdefault("hydrate_all", hydrate_all)

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    mgr.discovery_config = watchlist
    mgr.max_tickers = max_tickers
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = max_tickers
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    return mgr


def _entry(ticker, sector="Technology", score=50.0, source="SCORE_ALL", **kw):
    from watchlist_manager import WatchlistEntry
    return WatchlistEntry(ticker=ticker, sector=sector, discovery_score=score,
                          source=source, status="ACTIVE", **kw)


def _seed(mgr, entries):
    with open(mgr._watchlist_file, "w") as f:
        for e in entries:
            f.write(json.dumps(asdict(e)) + "\n")


def _stock(ticker, sector="Unknown", score=80.0):
    from datetime import date
    from stock_discovery import DiscoveredStock
    return DiscoveredStock(
        ticker=ticker, source="SCORE_ALL", discovery_score=score, sector=sector,
        market_cap_m=0.0, avg_volume=100_000, current_price=5.0,
        momentum_20d=0.0, rsi_14=50.0, volume_ratio=1.0,
        near_52wk_high_pct=10.0, discovered_date=date.today().isoformat(),
        notes="fixture")


class _FakeStore:
    rows = []

    def __init__(self, portfolio_id):
        pass

    def cleanup(self, keep_days=30):
        pass

    def get_top_by_blended(self, n=0, delta_weight=0.3):
        return list(self.rows)


def _run(mgr, discovered=(), scores=(), run_discovery=True):
    import score_store
    import stock_discovery

    _FakeStore.rows = [(t, c, d) for t, c, d in scores]
    with patch.object(stock_discovery, "discover_stocks", return_value=list(discovered)), \
         patch.object(score_store, "ScoreStore", _FakeStore), \
         patch("yfinance.Ticker"):
        return mgr.update_watchlist(run_discovery=run_discovery)


def _write_info_cache(tmp_path, records: dict):
    """Seed the isolated `.info` cache the counterfactual will resolve against."""
    import pickle
    import time
    path = tmp_path / "yf_cache" / mc.INFO_CACHE_BASENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    # Records are `(info_dict, timestamp)` TUPLES — see metadata_cache.record_ts.
    # A dict-shaped record reads as malformed (ts -1.0) and resolves to nothing.
    out = {}
    for ticker, (sector, age) in records.items():
        out[ticker] = ({"sector": sector}, now - age)
    with open(path, "wb") as f:
        pickle.dump(out, f)
    return path


def _write_sector_map(tmp_path, mapping: dict):
    path = tmp_path / mc.SECTOR_MAP_BASENAME
    path.write_text(json.dumps(mapping, indent=2, sort_keys=True))
    return path


def _manifest(root: Path) -> dict:
    """sha256 of every file under `root`, keyed by relative path.

    Hashes AND enumerates: a hash-only comparison is blind to a file being
    created, which is exactly the failure mode a telemetry feature introduces.
    """
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


#: Fields no two runs can ever share — wall-clock stamps, the pid, the desk id,
#: and the live thread count. Excluded from A/B comparison so the test measures
#: the capture's effect rather than the clock's.
_VOLATILE = {"portfolio_id", "pid", "started_at", "heartbeat_at", "deadline_at",
             "finished_at", "at", "thread_start", "thread_end", "thread_delta",
             "elapsed_seconds", "elapsed"}


def _normalized_manifest(root: Path) -> dict:
    """Manifest with JSON/JSONL records stripped of unavoidably-volatile fields.

    Byte-hashing `.scan_health.json` across two runs always differs (timestamps,
    pid, desk id), which would make a flag-off A/B test either impossible or —
    worse — quietly excluded and therefore unguarded. Normalising keeps the file
    IN the comparison: everything except the clock still has to match.
    """
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        key = str(p.relative_to(root))
        raw = p.read_bytes()
        if p.suffix in (".json", ".jsonl"):
            try:
                rows = [json.loads(l) for l in raw.decode().splitlines() if l.strip()]
            except (UnicodeDecodeError, json.JSONDecodeError):
                out[key] = hashlib.sha256(raw).hexdigest()
                continue
            scrubbed = [{k: v for k, v in r.items() if k not in _VOLATILE}
                        if isinstance(r, dict) else r for r in rows]
            out[key] = hashlib.sha256(
                json.dumps(scrubbed, sort_keys=True, default=str).encode()).hexdigest()
        else:
            out[key] = hashlib.sha256(raw).hexdigest()
    return out


# ══════════════════════════════════════════════════════════════════════════
# The flag
# ══════════════════════════════════════════════════════════════════════════

def test_the_flag_is_off_by_default(isolated):
    assert cc.capture_enabled(None) is False
    assert cc.capture_enabled({}) is False
    assert cc.capture_enabled({"discovery": {}}) is False
    assert cc.capture_enabled({"discovery": {"watchlist": {}}}) is False


def test_the_flag_is_strictly_coerced(isolated):
    """"false" must not be truthy. `bool("false")` is True, and a config that
    says off reading as on is how a canary becomes a fleet rollout."""
    def cfg(value):
        return {"discovery": {"watchlist": {cc.CAPTURE_CONFIG_KEY: value}}}

    for off in (False, "false", "False", "no", "off", "0", 0, None, "banana", 7, []):
        assert cc.capture_enabled(cfg(off)) is False, f"{off!r} read as ON"
    for on in (True, "true", "True", "yes", "on", "1", 1):
        assert cc.capture_enabled(cfg(on)) is True, f"{on!r} read as OFF"


def test_the_flag_is_independent_of_stage3_hydrate_all_and_enforcement(isolated):
    """The reason this flag exists at all. Enabling any of the other three must
    not switch capture on, and capture must not require any of them."""
    others = {
        "discovery": {"watchlist": {"stage3_enabled": True}},
        "metadata": {"hydrate_all": True, "sector_coverage_enforce": True,
                     "sector_coverage_abs_floor": 0.5},
    }
    assert cc.capture_enabled(others) is False

    alone = {"discovery": {"watchlist": {cc.CAPTURE_CONFIG_KEY: True}}}
    assert cc.capture_enabled(alone) is True
    import watchlist_manager as wm
    assert wm.stage3_enabled(alone) is False
    assert mc.hydrate_all_enabled(alone) is False
    assert cov.enforcement_requested(alone) is False


def test_the_env_override_wins_over_config(isolated, monkeypatch):
    cfg = {"discovery": {"watchlist": {cc.CAPTURE_CONFIG_KEY: False}}}
    monkeypatch.setenv(cc.CAPTURE_ENV, "1")
    assert cc.capture_enabled(cfg) is True
    monkeypatch.setenv(cc.CAPTURE_ENV, "false")
    assert cc.capture_enabled({"discovery": {"watchlist":
                                             {cc.CAPTURE_CONFIG_KEY: True}}}) is False


#: The one desk approved to run coverage capture. Stage 4 asserted the fleet was
#: entirely off; Stage 5 chose MAXFORK as the canary, so the guard now pins the
#: exact approved state instead — which is strictly stronger, because "off
#: everywhere except a named desk" also catches capture spreading to a SECOND
#: desk, an outcome the old blanket assertion could only have reported as the
#: same failure as the intended one.
CAPTURE_CANARY_DESK = "maxfork"


def test_only_the_named_canary_desk_enables_capture():
    """Capture is on for exactly one desk, and it is the approved one.

    Reads the REAL configs on purpose — this is an assertion about production,
    not about a fixture, so isolation would defeat it.
    """
    repo = Path(__file__).resolve().parent.parent.parent
    registry = json.loads((repo / "data" / "portfolios.json").read_text())
    enabled, checked = [], 0
    for desk in registry["portfolios"]:
        path = repo / "data" / "portfolios" / desk / "config.json"
        if not path.exists():
            continue
        checked += 1
        if cc.capture_enabled(json.loads(path.read_text())):
            enabled.append(desk)
    assert checked >= 1, "no desk configs found — the guard would pass vacuously"
    assert enabled == [CAPTURE_CANARY_DESK], (
        f"capture should be enabled on {CAPTURE_CANARY_DESK} alone, got {enabled}")


#: See test_resolution_audit.STAGE_ACTIVATED — same roster, mirrored.
STAGE_ACTIVATED = frozenset({
    "maxfork", "asymmetric-catalyst-hunters", "unloved-microcap-cash-cows",
    "quiet-strength", "consensus-lag", "max", "max2",
})


def test_capture_never_drags_an_unapproved_behaviour_flag_along():
    """Capture must never have dragged a BEHAVIOUR flag along with it.

    Stage 3 and coverage enforcement are now approved and on for the desks in
    `STAGE_ACTIVATED`, so the old fleet-wide "all off" premise is gone. Two
    things it was really protecting are NOT gone, and are asserted here:

      * `hydrate_all` was never part of this rollout and must still be off on
        EVERY desk, activated or not. Nothing above approved it, and it is the
        flag most likely to be picked up by accident alongside the others.
      * enforcement must never be half-configured. A desk that asks to be
        policed with an unusable floor fails closed and freezes its own board,
        so an activated desk needs a REAL floor, and a dormant desk must carry
        neither key.
    """
    import watchlist_manager as wm

    repo = Path(__file__).resolve().parent.parent.parent
    registry = json.loads((repo / "data" / "portfolios.json").read_text())
    checked = 0
    for desk in registry["portfolios"]:
        path = repo / "data" / "portfolios" / desk / "config.json"
        if not path.exists():
            continue
        checked += 1
        cfg = json.loads(path.read_text())
        meta = cfg.get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        expected = desk in STAGE_ACTIVATED

        # Never approved, anywhere — unchanged safeguard.
        assert mc.hydrate_all_enabled(cfg) is False, f"{desk} has hydrate_all"

        assert wm.stage3_enabled(cfg) is expected, (
            f"{desk}: stage3_enabled is "
            f"{'off but should be on' if expected else 'ON but was never approved'}")
        assert bool(meta.get(cov.ENFORCE_KEY)) is expected, (
            f"{desk}: coverage enforcement is "
            f"{'off but should be on' if expected else 'ON but was never approved'}")
        if expected:
            assert cov.absolute_floor(cfg) is not None, (
                f"{desk} enforces coverage with no usable "
                f"{cov.ABS_FLOOR_KEY} — it would fail closed on every scan")
        else:
            assert meta.get(cov.ABS_FLOOR_KEY) is None, \
                f"{desk} has an absolute floor but does not enforce"
    assert checked >= 1, "no desk configs found — guard would pass vacuously"
    assert checked >= 1, "no desk configs found — the guard would pass vacuously"


# ══════════════════════════════════════════════════════════════════════════
# Flag off: byte identity
# ══════════════════════════════════════════════════════════════════════════

def test_flag_off_produces_a_byte_identical_tree(isolated):
    """A/B on the whole data directory, not just the board.

    Compares two full runs — one with the capture code present but the flag off,
    one with every capture entry point patched to explode if reached. Any
    divergence, including a stray file, fails.

    The tripwires are `build_record`/`append`, not `_capture_coverage`: the
    latter is called unconditionally and returns early, so patching it could not
    tell "flag honoured" from "flag ignored".
    """
    seed = [_entry("H1", sector="Technology", score=50.0, added_date="2026-01-15"),
            _entry("H2", sector="Unknown", score=40.0, added_date="2026-02-20")]
    scores = [("H1", 90.0, 1.0), ("H2", 89.0, 0.0), ("H3", 88.0, 0.0)]
    discovered = [_stock("H1", sector="Technology"), _stock("H3", sector="Energy")]

    mgr_a = _mgr(isolated, portfolio_id="off-a", capture=False)
    _seed(mgr_a, seed)
    with patch.object(type(mgr_a), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_a, discovered=discovered, scores=scores)

    mgr_b = _mgr(isolated, portfolio_id="off-b", capture=False)
    _seed(mgr_b, seed)
    with patch.object(cc, "build_record",
                      side_effect=AssertionError("measured with flag off")), \
         patch.object(cc, "append",
                      side_effect=AssertionError("appended with flag off")), \
         patch.object(type(mgr_b), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_b, discovered=discovered, scores=scores)

    a = _normalized_manifest(isolated / "portfolios" / "off-a")
    b = _normalized_manifest(isolated / "portfolios" / "off-b")
    assert sorted(a) == sorted(b), \
        f"flag-off tree gained or lost a file\nA: {sorted(a)}\nB: {sorted(b)}"
    assert a == b, ("flag-off content diverged in: "
                    f"{sorted(k for k in a if a[k] != b.get(k))}")


def test_flag_off_writes_no_capture_file(isolated):
    mgr = _mgr(isolated, portfolio_id="off-nofile", capture=False)
    _seed(mgr, [_entry("AAA")])
    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[_stock("AAA")], scores=[("AAA", 90.0, 0.0)])

    assert not cc.capture_path("off-nofile").exists()
    assert "coverage_captured" not in stats


def test_capture_is_skipped_when_discovery_did_not_run(isolated):
    """A `run_discovery=False` run has no live scan sector map, so its
    `actual_shape` would describe a population no rebuild measures. Keeping it
    out preserves a homogeneous series."""
    mgr = _mgr(isolated, portfolio_id="s4-nodisc", capture=True)
    _seed(mgr, [_entry("AAA")])
    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, scores=[("AAA", 90.0, 0.0)], run_discovery=False)

    assert not cc.capture_path("s4-nodisc").exists()


# ══════════════════════════════════════════════════════════════════════════
# One board, two shapes
# ══════════════════════════════════════════════════════════════════════════

def test_both_reports_measure_the_identical_board(isolated):
    """The load-bearing property. If the two shapes ever measured different
    membership, their gap would be noise from `_prewarm_info_cache`'s unseeded
    sample rather than the flag's effect — which is the only thing capture is
    for."""
    seen = []
    real_measure = cov.measure

    def _spy(board, resolution, sector_map):
        seen.append(list(board))
        return real_measure(board, resolution, sector_map)

    with patch.object(cov, "measure", _spy):
        record = cc.build_record("b-desk", ["AAA", "BBB", "CCC"], None,
                                 {"AAA": "Technology"})

    assert len(seen) == 2, f"expected exactly two measurements, got {len(seen)}"
    assert seen[0] == seen[1] == ["AAA", "BBB", "CCC"]
    assert record["actual_shape"]["denominator"] == 3
    assert record["hydrate_all_counterfactual"]["denominator"] == 3


def test_the_board_is_the_stage3_prospective_board(isolated):
    """Capture must measure exactly what the gate would rule on — same helper,
    same arguments, same point in the cycle.

    That point is the pre-REBUILD seam, not a pre-mutation one: on this
    flag-off path `remove_poor_performers` has already run at Step 1 in its
    historical position. What matters for the measurement is that the candidate
    pool is untouched by the Stage-3 same-cycle exclusion, which is applied
    after the gate rather than before it.
    """
    import watchlist_manager as wm

    mgr = _mgr(isolated, portfolio_id="s4-board", capture=True, max_tickers=3)
    _seed(mgr, [_entry("AAA")])
    boards = []
    real = wm.WatchlistManager._prospective_board

    def _spy(self, candidates, core_tickers):
        out = real(self, candidates, core_tickers)
        boards.append(list(out))
        return out

    with patch.object(wm.WatchlistManager, "_prospective_board", _spy), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[_stock("AAA"), _stock("BBB"), _stock("CCC")],
             scores=[("AAA", 90.0, 0.0), ("BBB", 80.0, 0.0), ("CCC", 70.0, 0.0),
                     ("DDD", 60.0, 0.0)])

    assert boards, "capture did not build a prospective board"
    # max_tickers=3, no CORE -> the top three candidates in blended rank order,
    # and DDD (which the fossil guard dropped) is absent.
    assert boards[0] == ["AAA", "BBB", "CCC"]
    record = cc.read_records("s4-board")[0]
    assert record["board_size"] == 3


def test_the_two_shapes_diverge_exactly_where_hydrate_all_would_help(isolated):
    """The gap is the deliverable. A ticker the scan could not classify but the
    local cache can is `unclassified` in actual and `fresh_record`/
    `stale_record` in the counterfactual — measured on one board."""
    _write_info_cache(isolated, {"BBB": ("Healthcare", FRESH_AGE),
                                 "CCC": ("Energy", STALE_AGE)})
    _write_sector_map(isolated, {"DDD": "Utilities"})

    record = cc.build_record("gap-desk", ["AAA", "BBB", "CCC", "DDD"],
                             None, {"AAA": "Technology"})

    actual = record["actual_shape"]
    counter = record["hydrate_all_counterfactual"]

    # actual: resolution is None (hydrate_all off), so only the live scan map
    # classifies anything.
    assert (actual["scan_only"], actual["unclassified"]) == (1, 3)
    assert actual["fresh_record"] == actual["stale_record"] == 0
    assert actual["sector_map_only"] == 0

    # counterfactual: the local caches classify the other three.
    assert counter["fresh_record"] == 1        # BBB
    assert counter["stale_record"] == 1        # CCC
    assert counter["sector_map_only"] == 1     # DDD
    assert counter["scan_only"] == 1           # AAA — still only the scan knows it
    assert counter["unclassified"] == 0

    assert record["counterfactual_delta"]["classified"] == 3
    assert record["counterfactual_delta"]["classified_pct"] == pytest.approx(0.75)


def test_an_empty_board_reports_none_not_zero(isolated):
    """`classified_pct` None means "no board"; 0.0 means "board, nothing
    classified". Collapsing them would poison any later baseline."""
    record = cc.build_record("empty-desk", [], None, {})
    assert record["actual_shape"]["classified_pct"] is None
    assert record["hydrate_all_counterfactual"]["classified_pct"] is None
    assert record["counterfactual_delta"]["classified_pct"] is None
    assert record["board_size"] == 0


# ══════════════════════════════════════════════════════════════════════════
# The counterfactual is read-only
# ══════════════════════════════════════════════════════════════════════════

def test_the_counterfactual_performs_no_fetches(isolated):
    """`resolve()` is local-only by contract. Pinned here because the whole
    safety argument for running this on a live desk rests on it."""
    import yfinance

    with patch.object(yfinance, "Ticker",
                      side_effect=AssertionError("network .info fetch from capture")), \
         patch.object(yfinance, "download",
                      side_effect=AssertionError("network download from capture")):
        record = cc.build_record("nofetch", ["AAA", "BBB"], None, {"AAA": "Technology"})

    assert record["hydrate_all_counterfactual"]["denominator"] == 2


def test_the_counterfactual_writes_no_cache(isolated):
    """Neither shared cache may be written — not the 33 MB pickle, not the
    sector map. A capture that refreshed a cache would change what the NEXT
    scan scores, which is the opposite of read-only."""
    _write_info_cache(isolated, {"BBB": ("Healthcare", FRESH_AGE)})
    _write_sector_map(isolated, {"CCC": "Utilities"})
    before = _manifest(isolated)

    with patch.object(mc, "save_info_cache",
                      side_effect=AssertionError("info cache written by capture")), \
         patch.object(mc, "save_sector_mapping",
                      side_effect=AssertionError("sector map written by capture")):
        cc.build_record("nowrite", ["AAA", "BBB", "CCC"], None, {"AAA": "Technology"})

    assert _manifest(isolated) == before, "capture mutated the data tree"


def test_the_live_sector_map_is_not_mutated(isolated):
    """`measure()` reads the map; nothing in the capture path may upgrade it.
    A mutated map would leak the counterfactual into the real rebuild's Step 6,
    changing the sectors actually persisted to the board."""
    sector_map = {"AAA": "Technology"}
    _write_info_cache(isolated, {"BBB": ("Healthcare", FRESH_AGE)})

    cc.build_record("nomutate", ["AAA", "BBB", "CCC"], None, sector_map)

    assert sector_map == {"AAA": "Technology"}


def test_capture_does_not_read_through_to_the_real_production_cache(isolated):
    """metadata_cache's pytest guard is the backstop; this proves capture goes
    through it rather than around it via its own file handle."""
    with patch.object(mc, "load_info_cache",
                      side_effect=AssertionError("bypassed")) as _:
        with pytest.raises(AssertionError):
            mc.resolve(["AAA"])
    # And the real paths are never what an isolated run resolves.
    assert str(isolated) in str(mc.info_cache_file())
    assert str(isolated) in str(cc.capture_path("any-desk"))


# ══════════════════════════════════════════════════════════════════════════
# No Stage-3 lifecycle activation
# ══════════════════════════════════════════════════════════════════════════

def test_capture_activates_no_stage3_behaviour(isolated):
    """Capture ON, Stage 3 OFF: the gate, the Stage-3 balancer and the write
    barrier must all stay dormant."""
    import watchlist_manager as wm

    mgr = _mgr(isolated, portfolio_id="s4-nostage3", capture=True, stage3=False)
    _seed(mgr, [_entry("AAA")])

    with patch.object(wm.WatchlistManager, "_metadata_coverage_gate",
                      side_effect=AssertionError("Stage 3 gate reached")), \
         patch.object(wm.WatchlistManager, "_balance_sectors_stage3",
                      side_effect=AssertionError("Stage 3 balancer reached")), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[_stock("AAA")], scores=[("AAA", 90.0, 0.0)])

    assert stats.get("coverage_captured") is True
    assert mgr._writes_frozen is False
    assert cc.capture_path("s4-nostage3").exists()


def test_capture_does_not_reorder_poor_performer_removal(isolated):
    """Stage 3 moves `remove_poor_performers` below the gate and withholds its
    removals from the cycle. Capture must do neither — a flag-off desk keeps the
    legacy order exactly.

    The asserted order is `remove` THEN `capture`, and that is the point: on the
    flag-off path removal is Step 1 and has already mutated the board before
    capture measures. Capture is downstream of it, not ahead of it. Stage 3 is
    the only thing that inverts this, and only for desks that opt in.
    """
    import watchlist_manager as wm

    order = []
    real_remove = wm.WatchlistManager.remove_poor_performers
    real_capture = wm.WatchlistManager._capture_coverage

    def _remove(self):
        order.append("remove")
        return real_remove(self)

    def _capture(self, *a, **kw):
        order.append("capture")
        return real_capture(self, *a, **kw)

    mgr = _mgr(isolated, portfolio_id="s4-order", capture=True, stage3=False)
    _seed(mgr, [_entry("AAA")])
    with patch.object(wm.WatchlistManager, "remove_poor_performers", _remove), \
         patch.object(wm.WatchlistManager, "_capture_coverage", _capture), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[_stock("AAA")], scores=[("AAA", 90.0, 0.0)])

    assert order == ["remove", "capture"], \
        f"capture changed the flag-off step order: {order}"


def test_capture_records_stage3_state_without_depending_on_it(isolated):
    """Capture works with Stage 3 on too, and says so in the record — the two
    are orthogonal in both directions."""
    mgr = _mgr(isolated, portfolio_id="s4-both", capture=True, stage3=True)
    _seed(mgr, [_entry("AAA")])
    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[_stock("AAA")], scores=[("AAA", 90.0, 0.0)])

    record = cc.read_records("s4-both")[0]
    assert record["stage3_active"] is True
    assert record["config_flags"]["stage3_enabled"] is True


# ══════════════════════════════════════════════════════════════════════════
# Failure cannot touch the scan
# ══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("target", ["build_record", "append"])
def test_a_capture_failure_neither_fails_nor_alters_the_scan(isolated, target):
    """Both layers, and the artifact is compared against a clean run.

    A telemetry feature that can take down a rebuild is worse than no telemetry.
    """
    mgr_ok = _mgr(isolated, portfolio_id="fail-ok", capture=False)
    _seed(mgr_ok, [_entry("AAA"), _entry("BBB", sector="Energy")])
    with patch.object(type(mgr_ok), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_ok, discovered=[_stock("AAA")],
             scores=[("AAA", 90.0, 0.0), ("BBB", 80.0, 0.0)])
    expected = mgr_ok._watchlist_file.read_bytes()

    mgr = _mgr(isolated, portfolio_id="fail-boom", capture=True)
    _seed(mgr, [_entry("AAA"), _entry("BBB", sector="Energy")])
    with patch.object(cc, target, side_effect=RuntimeError("boom")), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[_stock("AAA")],
                     scores=[("AAA", 90.0, 0.0), ("BBB", 80.0, 0.0)])

    assert stats["total_active"] >= 1
    assert "coverage_captured" not in stats
    assert mgr._watchlist_file.read_bytes() == expected


def test_an_unwritable_capture_path_is_survivable(isolated):
    """The realistic failure, produced for real rather than mocked: the desk
    directory is occupied by a FILE, so `mkdir` raises exactly as it would on a
    read-only mount. Patching `Path.mkdir` globally would break scan_health too
    and prove nothing about capture specifically."""
    blocked = isolated / "blocked"
    blocked.write_text("not a directory")

    mgr = _mgr(isolated, portfolio_id="fail-path", capture=True)
    _seed(mgr, [_entry("AAA")])
    with patch.object(cc, "capture_path",
                      return_value=blocked / "fail-path" / cc.CAPTURE_BASENAME), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[_stock("AAA")], scores=[("AAA", 90.0, 0.0)])

    assert stats["total_active"] >= 1
    assert "coverage_captured" not in stats


def test_capture_failure_is_loud(isolated, capsys):
    """Silent failure would be indistinguishable from a desk that had capture
    off — which would make the whole collected series untrustworthy."""
    with patch.object(cc, "append", side_effect=RuntimeError("disk full")):
        assert cc.capture("loud-desk", ["AAA"], None, {}) is None
    assert "coverage_capture" in capsys.readouterr().out


def test_a_measurement_failure_does_not_attempt_an_append(isolated):
    with patch.object(cc, "build_record", side_effect=RuntimeError("bad board")), \
         patch.object(cc, "append",
                      side_effect=AssertionError("appended a failed measurement")):
        assert cc.capture("no-append", ["AAA"], None, {}) is None


# ══════════════════════════════════════════════════════════════════════════
# Concurrency
# ══════════════════════════════════════════════════════════════════════════

def test_concurrent_appends_cannot_corrupt_records(isolated):
    """Real processes, real `flock` — a threaded test would prove nothing about
    an interprocess lock. Cron and the API genuinely race here.
    """
    import subprocess
    import textwrap

    scripts = str(Path(__file__).resolve().parent.parent)
    program = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {scripts!r})
        import coverage_capture as cc
        writer = sys.argv[1]
        for i in range(60):
            cc.append("race-desk", {{"writer": writer, "i": i,
                                     "pad": "x" * 4000}})
    """)
    env = {**os.environ, "MCR_DATA_DIR": str(isolated)}
    procs = [subprocess.Popen([sys.executable, "-c", program, f"w{n}"], env=env)
             for n in range(4)]
    for p in procs:
        assert p.wait(timeout=120) == 0

    path = cc.capture_path("race-desk")
    lines = [l for l in path.read_text().splitlines() if l.strip()]
    assert len(lines) == 240, f"lost or duplicated records: {len(lines)}"
    rows = [json.loads(l) for l in lines]          # raises on any torn line
    for writer in ("w0", "w1", "w2", "w3"):
        got = sorted(r["i"] for r in rows if r["writer"] == writer)
        assert got == list(range(60)), f"{writer} lost records"


def test_read_records_skips_a_torn_tail(isolated):
    cc.append("torn-desk", {"ok": 1})
    with open(cc.capture_path("torn-desk"), "a") as f:
        f.write('{"truncated": ')
    rows = cc.read_records("torn-desk")
    assert rows == [{"ok": 1}]


# ══════════════════════════════════════════════════════════════════════════
# Paths, record shape, manifest
# ══════════════════════════════════════════════════════════════════════════

def test_paths_resolve_per_call_from_the_env(isolated, tmp_path, monkeypatch):
    """Never an import-time constant. An import-time path is precisely what let
    an incompletely-isolated run overwrite the real `.info` cache."""
    first = cc.capture_path("p-desk")
    assert str(isolated) in str(first)

    other = tmp_path / "elsewhere"
    monkeypatch.setenv("MCR_DATA_DIR", str(other))
    assert cc.capture_path("p-desk") != first
    assert str(other) in str(cc.capture_path("p-desk"))


def test_the_record_carries_what_a_reader_needs(isolated):
    _write_info_cache(isolated, {"BBB": ("Healthcare", FRESH_AGE)})
    _write_sector_map(isolated, {"CCC": "Utilities"})

    mgr = _mgr(isolated, portfolio_id="s4-shape", capture=True, max_tickers=10)
    _seed(mgr, [_entry("AAA")])
    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[_stock("AAA", sector="Technology")],
             scores=[("AAA", 90.0, 0.0), ("BBB", 80.0, 0.0), ("CCC", 70.0, 0.0)])

    rows = cc.read_records("s4-shape")
    assert len(rows) == 1
    r = rows[0]
    for key in ("schema", "captured_at", "portfolio_id", "git_sha", "board_size",
                "sector_map_size", "config_flags", "cache_signatures",
                "actual_shape", "hydrate_all_counterfactual",
                "counterfactual_delta", "candidate_pool_size", "core_count",
                "max_tickers", "discovered_count", "degraded_scan",
                "discovery_error", "full_universe", "stage3_active"):
        assert key in r, f"missing field {key}"
    assert r["schema"] == cc.SCHEMA_VERSION
    assert r["portfolio_id"] == "s4-shape"
    assert r["cache_signatures"]["info_cache"] is not None
    assert r["cache_signatures"]["sector_map"] is not None
    for shape in ("actual_shape", "hydrate_all_counterfactual"):
        assert set(r[shape]) >= set(cov.BUCKETS) | {"denominator", "classified",
                                                    "classified_pct", "fresh_pct"}


def test_only_problem_tickers_are_persisted(isolated):
    """Stage 5 persists names — but only the ones a reader has to act on.

    Stage 4 persisted no ticker at all, on the grounds that a board's worth of
    `per_ticker` every scan turns telemetry into a data set. That concern is
    still right, and this is the narrowed form of it: the raw `per_ticker` map
    never lands, a CLASSIFIED name never lands, and what does land is bounded by
    the unclassified count rather than by the board size. On a healthy desk that
    is a handful of names; the pathological case is a fully-unclassified board,
    which is itself the thing worth recording in full.
    """
    _write_info_cache(isolated, {"BBB": ("Healthcare", FRESH_AGE)})
    record = cc.build_record("s4-noticker", ["AAA", "BBB"], None,
                             {"AAA": "Technology"})
    blob = json.dumps(record)

    assert "per_ticker" not in blob, "the raw bucket map must never be persisted"
    # AAA is classified by the live scan map — it is not a problem, so it is not
    # named anywhere in the record.
    assert "AAA" not in blob, "a classified ticker leaked into the record"
    # BBB is unclassified today and recovered by hydration — that is the whole
    # point of the block, so it must be named.
    diag = record["diagnostics"]
    assert diag["unclassified_actual"] == ["BBB"]
    assert [r["ticker"] for r in diag["recovered_by_hydrate_all"]] == ["BBB"]


def test_the_capture_file_is_the_only_new_path(isolated):
    """The manifest claim, end to end: an enabled run adds its telemetry file
    and nothing else beyond what the same run makes with the flag off."""
    seed = [_entry("H1", sector="Technology", score=50.0, added_date="2026-01-15")]
    scores = [("H1", 90.0, 1.0), ("H2", 89.0, 0.0)]
    discovered = [_stock("H1", sector="Technology"), _stock("H2", sector="Energy")]

    mgr_off = _mgr(isolated, portfolio_id="man-off", capture=False)
    _seed(mgr_off, seed)
    with patch.object(type(mgr_off), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_off, discovered=discovered, scores=scores)

    mgr_on = _mgr(isolated, portfolio_id="man-on", capture=True)
    _seed(mgr_on, seed)
    with patch.object(type(mgr_on), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_on, discovered=discovered, scores=scores)

    off = set(_manifest(isolated / "portfolios" / "man-off"))
    on = set(_manifest(isolated / "portfolios" / "man-on"))
    assert on - off == {cc.CAPTURE_BASENAME}, f"unexpected new paths: {on - off}"
    assert not off - on, f"capture suppressed a file: {off - on}"


def test_the_manifest_helper_detects_a_planted_write(isolated):
    """Negative control. A manifest that cannot fail proves nothing, and every
    read-only claim in this file leans on it."""
    (isolated / "canary.txt").write_text("before")
    before = _manifest(isolated)
    (isolated / "canary.txt").write_text("after")
    assert _manifest(isolated) != before
    (isolated / "new.txt").write_text("x")
    assert set(_manifest(isolated)) - set(before) == {"new.txt"}


def test_the_normalizer_scrubs_only_the_clock(isolated):
    """Second negative control, for the helper the flag-off A/B leans on.

    A scrubber that dropped too much would make every tree compare equal and the
    byte-identity test would pass no matter what capture did. So: a volatile
    field must be invisible, and a substantive one must not be.
    """
    root = isolated / "norm"
    (root).mkdir()
    base = {"status": "healthy", "degraded": False, "universe": 100}

    (root / "a.json").write_text(json.dumps({**base, "started_at": "2026-01-01",
                                             "pid": 1}))
    before = _normalized_manifest(root)

    (root / "a.json").write_text(json.dumps({**base, "started_at": "2999-12-31",
                                             "pid": 99999}))
    assert _normalized_manifest(root) == before, "normalizer failed to scrub the clock"

    (root / "a.json").write_text(json.dumps({**base, "universe": 101,
                                             "started_at": "2026-01-01", "pid": 1}))
    assert _normalized_manifest(root) != before, "normalizer scrubbed real content"


def test_git_sha_is_a_sha_or_none(isolated):
    sha = cc.git_sha()
    assert sha is None or (len(sha) == 40 and all(c in "0123456789abcdef" for c in sha))


# ── Stage 5: per-ticker diagnostics ────────────────────────────────────────
#
# The counts alone could not distinguish "the same ten tickers are unclassified
# every run" from "a different ten each run", and those argue for opposite
# rollout decisions. These pin the properties that make the named lists worth
# trusting: they reconcile with the counts, they are deterministic, and the
# recovered set is exactly the actual→counterfactual difference.

def _resolution(pairs):
    """A `Resolution` carrying `ticker -> (sector, source)`."""
    res = mc.Resolution()
    for ticker, (sector, source) in pairs.items():
        res.resolved[ticker] = sector
        res.sector_source[ticker] = source
    return res


def _record_for(board, actual_res, sector_map, tmp_path, info=None):
    """Build a record against an isolated `.info` cache."""
    _write_info_cache(tmp_path, info or {})
    return cc.build_record("diag-desk", board, actual_res, sector_map)


def test_diagnostics_counts_reconcile_with_the_lists(isolated):
    """Every count in both shapes must be re-derivable from the named lists.

    This is the property that makes the lists usable at all: if `unclassified`
    said 10 and the list held 8, neither number could be trusted, and a reader
    would have no way to tell which one was wrong.
    """
    board = ["AAA", "BBB", "CCC", "DDD"]
    # Live scan classified only AAA/BBB; the .info cache additionally knows CCC.
    rec = _record_for(board, mc.Resolution(), {"AAA": "Tech", "BBB": "Energy"},
                      isolated, info={"CCC": ("Utilities", FRESH_AGE)})

    diag = rec["diagnostics"]
    assert diag is not None

    assert len(diag["unclassified_actual"]) == rec["actual_shape"]["unclassified"]
    assert (len(diag["unclassified_counterfactual"])
            == rec["hydrate_all_counterfactual"]["unclassified"])
    # And the classified counts are the board minus those lists.
    assert (rec["actual_shape"]["classified"]
            == len(board) - len(diag["unclassified_actual"]))
    assert (rec["hydrate_all_counterfactual"]["classified"]
            == len(board) - len(diag["unclassified_counterfactual"]))


def test_recovered_is_exactly_the_actual_to_counterfactual_difference(isolated):
    """`recovered` == unclassified_actual − unclassified_counterfactual.

    Pinned as a set identity rather than a count, because a recovered list that
    merely had the right LENGTH while naming the wrong tickers would send a
    rollout decision after the wrong data hole.
    """
    board = ["AAA", "BBB", "CCC", "DDD"]
    rec = _record_for(board, mc.Resolution(), {"AAA": "Tech"}, isolated,
                      info={"BBB": ("Energy", FRESH_AGE),
                            "CCC": ("Utilities", STALE_AGE)})

    diag = rec["diagnostics"]
    recovered = {r["ticker"] for r in diag["recovered_by_hydrate_all"]}

    assert recovered == (set(diag["unclassified_actual"])
                         - set(diag["unclassified_counterfactual"]))
    assert recovered == {"BBB", "CCC"}
    # DDD is in neither cache nor map — unrecoverable, and must stay listed.
    assert "DDD" in diag["unclassified_counterfactual"]
    # The delta the Stage-4 record already reported must agree with the names.
    assert rec["counterfactual_delta"]["classified"] == len(recovered)


def test_recovered_carries_sector_provenance_and_age(isolated):
    """A recovered name is only actionable with WHERE and HOW OLD attached."""
    board = ["FRESHT", "STALET"]
    rec = _record_for(board, mc.Resolution(), {}, isolated,
                      info={"FRESHT": ("Technology", FRESH_AGE),
                            "STALET": ("Energy", STALE_AGE)})

    by_ticker = {r["ticker"]: r
                 for r in rec["diagnostics"]["recovered_by_hydrate_all"]}

    assert by_ticker["FRESHT"]["sector"] == "Technology"
    assert by_ticker["FRESHT"]["source"] == mc.SECTOR_FRESH_RECORD
    assert 4 <= by_ticker["FRESHT"]["age_days"] <= 6

    assert by_ticker["STALET"]["sector"] == "Energy"
    assert by_ticker["STALET"]["source"] == mc.SECTOR_STALE_RECORD
    assert by_ticker["STALET"]["age_days"] > 300


def test_diagnostics_ordering_is_deterministic(isolated):
    """Sorted, and stable across input order — the series is diffed by humans.

    Board order is shuffled between the two builds; if the lists tracked
    insertion order, a run-to-run diff would show churn that was never real.
    """
    board = ["ZZZ", "AAA", "MMM", "BBB"]
    info = {"MMM": ("Tech", FRESH_AGE)}

    first = _record_for(board, mc.Resolution(), {}, isolated, info=info)
    second = _record_for(list(reversed(board)), mc.Resolution(), {}, isolated,
                         info=info)

    d1, d2 = first["diagnostics"], second["diagnostics"]
    assert d1["unclassified_actual"] == sorted(d1["unclassified_actual"])
    assert d1["unclassified_actual"] == d2["unclassified_actual"]
    assert d1["unclassified_counterfactual"] == d2["unclassified_counterfactual"]
    assert ([r["ticker"] for r in d1["recovered_by_hydrate_all"]]
            == sorted(r["ticker"] for r in d1["recovered_by_hydrate_all"]))
    # Serialized form identical too — that is what a reader actually diffs.
    assert json.dumps(d1, sort_keys=True) == json.dumps(d2, sort_keys=True)


def test_diagnostics_is_bounded_to_the_board(isolated):
    """Names outside the evaluated board must never leak into a record.

    The cache holds thousands of tickers; a diagnostics block that enumerated
    the cache rather than the board would grow the telemetry file without bound
    and describe a population the gate never rules on.
    """
    board = ["AAA"]
    rec = _record_for(board, mc.Resolution(), {}, isolated,
                      info={"AAA": ("Tech", FRESH_AGE),
                            "OFFBRD": ("Energy", FRESH_AGE),
                            "ALSOOFF": ("Utilities", FRESH_AGE)})

    diag = rec["diagnostics"]
    named = (set(diag["unclassified_actual"])
             | set(diag["unclassified_counterfactual"])
             | {r["ticker"] for r in diag["recovered_by_hydrate_all"]})
    assert named <= set(board), f"leaked non-board tickers: {named - set(board)}"


def test_stage4_records_without_diagnostics_still_read(isolated):
    """Backward compatibility: the block is additive, and the schema stays 1.

    A mixed file — Stage-4 lines with no `diagnostics` key, Stage-5 lines with
    one — must read as one series, because that is exactly what MAXFORK's file
    will be after this lands.
    """
    legacy = {"schema": 1, "portfolio_id": "diag-desk", "board_size": 2,
              "actual_shape": {"unclassified": 1, "classified": 1},
              "hydrate_all_counterfactual": {"unclassified": 0, "classified": 2}}
    cc.append("diag-desk", legacy)

    rec = _record_for(["AAA", "BBB"], mc.Resolution(), {"AAA": "Tech"}, isolated,
                      info={"BBB": ("Energy", FRESH_AGE)})
    cc.append("diag-desk", rec)

    rows = cc.read_records("diag-desk")
    assert len(rows) == 2
    assert "diagnostics" not in rows[0]          # legacy line survives untouched
    assert rows[1]["diagnostics"] is not None    # new line carries the block
    assert rows[0]["schema"] == rows[1]["schema"] == cc.SCHEMA_VERSION


def test_diagnostics_failure_costs_only_the_block(isolated, capsys):
    """A broken diagnostics helper must not cost the counts, nor the record.

    This is the inner layer of the same promise `capture()` makes: telemetry
    detail is strictly less important than the measurement it annotates.
    """
    board = ["AAA", "BBB"]
    _write_info_cache(isolated, {"BBB": ("Energy", FRESH_AGE)})

    with patch.object(cc, "_diagnostics", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            cc.build_record("diag-desk", board, mc.Resolution(), {"AAA": "Tech"})

    # ...and through `capture()`, the public entry point, it is swallowed whole.
    with patch.object(cc, "_diagnostics", side_effect=RuntimeError("boom")):
        assert cc.capture("diag-desk", board, mc.Resolution(), {"AAA": "Tech"}) is None
    assert "coverage_capture" in capsys.readouterr().out


def test_diagnostics_helper_returns_none_rather_than_raising(isolated, capsys):
    """Its own guard: a malformed report yields None, not an exception.

    None is distinguishable from `{}` on purpose — "attempted and failed" is a
    different fact from "computed, and there was nothing to report".
    """
    class _Exploding:
        @property
        def per_ticker(self):
            raise RuntimeError("bad report")

    assert cc._diagnostics(_Exploding(), _Exploding(), mc.Resolution()) is None
    assert "diagnostics failed" in capsys.readouterr().out


def test_capture_still_cannot_fail_or_alter_a_scan_with_diagnostics_on(isolated):
    """The Stage-4 invariant, re-pinned now that capture writes more.

    A scan whose capture explodes must still rebuild its board and report
    success; the extra field must not have widened the blast radius.
    """
    mgr = _mgr(isolated, capture=True, max_tickers=10)
    _seed(mgr, [_entry("HELD")])

    with patch.object(cc, "build_record", side_effect=RuntimeError("boom")):
        stats = _run(mgr, discovered=[_stock("NEWA"), _stock("NEWB")],
                     scores=[("NEWA", 80.0, 1.0), ("NEWB", 70.0, 1.0)])

    assert stats is not None
    assert "coverage_captured" not in stats
    assert not cc.capture_path("s4-desk").exists(), "no record should have landed"
    # The board was still rebuilt — the scan did its job.
    assert mgr._watchlist_file.exists()
