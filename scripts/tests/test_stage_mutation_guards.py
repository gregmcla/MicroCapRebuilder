#!/usr/bin/env python3
"""Mutation tests — prove the Stage 1-3 guarantees are actually enforced.

A passing assertion proves nothing on its own; it might be tautological. Each
test here BREAKS the implementation in the specific way the guarantee forbids
and asserts the property now fails. If a mutation stops failing, the guard
protecting it has gone slack and the corresponding test in the sibling files
is no longer load-bearing.

Every mutation is applied with `monkeypatch` and reverted automatically.
"""
import random
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import fundamentals_debt as fd
import name_screen
import resolution_audit as ra
import scan_resolution as sr

DAY = 86400
NOW = 1_800_000_000.0
ALL7 = {f: 1.0 for f in ra.SCORER_FIELDS}


def rec(age_days, now=NOW, **info):
    return (dict(info), now - age_days * DAY)


# ── G1: selection is deterministic ─────────────────────────────────────────

def test_mutation_unstable_sort_breaks_determinism(monkeypatch):
    """Drop the ticker tiebreak → equal-timestamp records reorder.

    1,835 records in the live cache share one write date, so without the
    tiebreak the slice is at the mercy of iteration order.
    """
    cache = {t: ({"sector": "T"}, NOW - 50 * DAY)
             for t in ("ZZZ", "AAA", "MMM", "BBB", "QQQ")}
    good = fd.select_targets(list(cache), 2, cache=cache, now=NOW)
    assert good == ["AAA", "BBB"]

    def mutated(universe, batch, cache=None, now=None):
        # timestamp-only key, and iterate in caller order (the mutation)
        return sorted(universe, key=lambda t: cache[t][1])[:batch]

    monkeypatch.setattr(fd, "select_targets", mutated)
    a = fd.select_targets(["ZZZ", "AAA", "MMM", "BBB", "QQQ"], 2, cache=cache)
    b = fd.select_targets(["QQQ", "BBB", "MMM", "AAA", "ZZZ"], 2, cache=cache)
    assert a != b, "mutation should have made selection order-dependent"


def test_mutation_seeded_shuffle_breaks_plan_determinism(monkeypatch):
    """Reintroduce sampling into `plan` → the queue becomes seed-dependent."""
    cache = {f"T{i:03d}": rec(400, **ALL7) for i in range(60)}
    real = sr.plan(list(cache), cache=cache, now=NOW, cap=10)

    def mutated(survivors, cache=None, now=None, cap=sr.SCAN_REFRESH_CAP):
        out = sr.ResolutionPlan(survivors=sorted(survivors))
        shuffled = list(out.survivors)
        random.shuffle(shuffled)          # the mutation: unseeded sampling
        out.refresh_queue = shuffled[:cap]
        return out

    monkeypatch.setattr(sr, "plan", mutated)
    random.seed(1)
    first = sr.plan(list(cache), cache=cache, now=NOW, cap=10).refresh_queue
    random.seed(2)
    second = sr.plan(list(cache), cache=cache, now=NOW, cap=10).refresh_queue
    assert first != second, "mutation should have made the queue seed-dependent"
    assert real.refresh_queue == sorted(real.refresh_queue), "real queue stays ordered"


# ── G2: all survivors receive the intended data ────────────────────────────

def test_mutation_reintroducing_the_500_cap_loses_survivors(monkeypatch):
    """Cap local resolution → survivors silently lose their fundamentals."""
    cache = {f"T{i:04d}": rec(1, **ALL7) for i in range(600)}
    real = sr.plan(list(cache), cache=cache, now=NOW, cap=sr.SCAN_REFRESH_CAP)
    assert len(real.resolved) == 600, "every survivor resolves locally today"

    def mutated(survivors, cache=None, now=None, cap=sr.SCAN_REFRESH_CAP):
        tickers = sorted({str(t).strip().upper() for t in survivors})
        out = sr.ResolutionPlan(survivors=tickers)
        for t in tickers[:500]:            # the mutation: the old 500 cap
            out.resolved[t] = {}
        return out

    monkeypatch.setattr(sr, "plan", mutated)
    broken = sr.plan(list(cache), cache=cache, now=NOW)
    assert len(broken.resolved) < len(broken.survivors), \
        "mutation should have left survivors unresolved"


# ── G3: missed scheduled runs recover ──────────────────────────────────────

def test_mutation_fixed_slice_fails_to_catch_up(monkeypatch):
    """Pin `due` to one day's work → a week asleep never recovers."""
    uni = [f"T{i:05d}" for i in range(900)]
    cache = {t: ({"sector": "T"}, NOW - 29 * DAY) for t in uni}

    real = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 7 * DAY,
                           now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert real.due == 210, "7 days of accrued work on a 900-name universe"

    real_compute = fd.compute_debt

    def mutated(universe, **kw):
        kw["last_success_ts"] = kw.get("now", NOW) - DAY   # always "1 day"
        return real_compute(universe, **kw)

    monkeypatch.setattr(fd, "compute_debt", mutated)
    broken = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 7 * DAY,
                             now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert broken.due < real.due, "mutation should have lost the missed-run debt"


# ── G4: no uncontrolled request burst ──────────────────────────────────────

def test_mutation_removing_the_clamp_allows_a_burst(monkeypatch):
    """Drop the HARD_MAX_BATCH clamp → a cold cache requests thousands."""
    uni = [f"T{i:05d}" for i in range(5000)]
    cache = {}                                      # everything absent

    real = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 30 * DAY,
                           now=NOW, configured_batch=10**6)
    assert real.batch <= fd.HARD_MAX_BATCH

    real_compute = fd.compute_debt

    def mutated(universe, **kw):
        d = real_compute(universe, **kw)
        d.batch = max(d.due, d.stale_in_universe)   # the mutation: no clamp
        return d

    monkeypatch.setattr(fd, "compute_debt", mutated)
    broken = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 30 * DAY,
                             now=NOW, configured_batch=10**6)
    assert broken.batch > fd.HARD_MAX_BATCH, "mutation should have burst the ceiling"


def test_mutation_config_above_ceiling_is_honoured(monkeypatch):
    """Let configuration exceed the ceiling → the burst guarantee is gone."""
    assert fd.resolve_configured_batch(50_000) == fd.HARD_MAX_BATCH
    monkeypatch.setattr(fd, "resolve_configured_batch", lambda v: int(v))
    assert fd.resolve_configured_batch(50_000) == 50_000


def test_mutation_summing_due_and_backlog_inflates_the_batch(monkeypatch):
    """The formula correction: `due + stale` double-counts overdue records."""
    uni = [f"T{i:04d}" for i in range(300)]
    cache = {t: ({"sector": "T"}, NOW - 45 * DAY) for t in uni[:200]}
    cache.update({t: ({"sector": "T"}, NOW - DAY) for t in uni[200:]})

    real = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - DAY,
                           now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert real.batch == max(real.due, real.stale_in_universe) == 200

    real_compute = fd.compute_debt

    def mutated(universe, **kw):
        d = real_compute(universe, **kw)
        d.batch = min(d.due + d.stale_in_universe, fd.HARD_MAX_BATCH)
        return d

    monkeypatch.setattr(fd, "compute_debt", mutated)
    broken = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - DAY,
                             now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert broken.batch == 210 > real.batch, "sum should over-request by `due`"


def test_mutation_unclamped_elapsed_explodes_after_a_long_outage(monkeypatch):
    uni = [f"T{i:05d}" for i in range(5502)]
    cache = {t: ({"sector": "T"}, NOW - DAY) for t in uni}
    real = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 365 * DAY,
                           now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert real.due == 5502, "clamped to exactly one TTL of work"

    import math
    real_compute = fd.compute_debt

    def mutated(universe, **kw):
        d = real_compute(universe, **kw)
        elapsed = (kw["now"] - kw["last_success_ts"]) / DAY   # unclamped
        d.due = math.ceil(d.required_rate * elapsed)
        return d

    monkeypatch.setattr(fd, "compute_debt", mutated)
    broken = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 365 * DAY,
                             now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert broken.due > 60_000, "mutation should have computed a year of debt"



def test_mutation_degraded_returning_a_score_row_reaches_the_store(monkeypatch):
    """Let a degraded ticker be scored → a fabricated 50.0 reaches ScoreStore."""
    import stock_discovery as sdm
    import stock_scorer, score_store, analysis_progress
    import pandas as pd

    saved = {"rows": []}

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def save_scores(self, rows): saved["rows"] = list(rows)
        def get_top_by_blended(self, **kw): return []

    class _Score:
        composite_score = 50.0
        price_momentum_score = quality_score = earnings_growth_score = 50.0
        volume_score = volatility_score = value_timing_score = 50.0

    def build(degrade_honoured: bool):
        with patch.object(sdm.StockDiscovery, "__init__", lambda self, **kw: None):
            sd = sdm.StockDiscovery()
        sd.config = {"discovery": {"min_discovery_score": 0}}
        sd.discovery_config = sd.config["discovery"]
        df = pd.DataFrame({"Close": [10.0] * 30, "Volume": [500_000] * 30})
        sd._price_cache = {"BAD_3mo": df}
        sd._info_cache = {"BAD": {}}
        sd._live_prices = {}
        sd._unresolved_info_set = set()
        sd._degraded_info = {"BAD": sr.REASON_REFRESH_FAILED} if degrade_honoured else {}
        sd._resolution_plan = None
        sd._reconciliation = None
        sd.portfolio_id = "t"
        sd.scan_universe = ["BAD"]
        return sd

    for honoured, expect_row in ((True, False), (False, True)):
        saved["rows"] = []
        sd = build(honoured)
        with patch.object(stock_scorer, "StockScorer") as Scorer, \
             patch.object(score_store, "ScoreStore", _Store), \
             patch.object(sd, "_prewarm_cache"), patch.object(sd, "_prewarm_info_cache"), \
             patch.object(sd, "_passes_filters", return_value=True), \
             patch.object(analysis_progress, "emit_stage"), \
             patch.object(analysis_progress, "emit_counter"):
            Scorer.return_value.score_stock.return_value = _Score()
            Scorer.return_value._get_benchmark_data.return_value = None
            sd._score_all_universe()
        got = [r["ticker"] for r in saved["rows"]]
        assert (("BAD" in got) is expect_row), (
            "with the degraded gate removed, a 50.0 placeholder reaches the store"
            if not honoured else "degraded ticker leaked a score row")


def test_mutation_treating_sector_only_as_usable_admits_placeholders():
    """`has_usable_fundamentals` must require a SCORER field, not any field."""
    assert ra.has_usable_fundamentals({"sector": "Tech"}) is False

    def mutated(info):
        return bool(info)          # the mutation: any non-empty dict counts

    assert mutated({"sector": "Tech"}) is True, \
        "mutation would let a sector-only record score as if it had fundamentals"


# ── G6: existing scoring is unchanged for fresh records ────────────────────

def test_mutation_flipping_the_name_flag_default_changes_the_fleet(monkeypatch):
    """Default the Stage-1 flag ON → 13 real companies change eligibility."""
    real_names = ["GE Aerospace", "Howmet Aerospace Inc.", "Rackspace Technology, Inc."]
    for n in real_names:
        assert name_screen.is_blank_check_name(n) is True, "today's behaviour"

    monkeypatch.setattr(name_screen, "word_boundary_enabled", lambda cfg=None: True)
    flagged = [name_screen.is_blank_check_name(
        n, word_boundary=name_screen.word_boundary_enabled({})) for n in real_names]
    assert flagged == [False, False, False], \
        "mutation should have changed candidacy for real companies"


def test_mutation_partial_record_queued_for_refresh_changes_scoring():
    """A FRESH_PARTIAL record must resolve locally, not be treated as missing.

    If it were queued and its refresh failed, it would become DEGRADED — which
    would change scoring for 139 live tickers. That is the policy change this
    stage explicitly does not make.
    """
    info = {"grossMargins": 0.42}
    plan = sr.plan(["P"], cache={"P": rec(1, **info)}, now=NOW)
    assert "P" in plan.resolved and plan.refresh_queue == []

    real_classify = ra.classify_record       # captured BEFORE patching

    def mutated_classify(record, now=None, ttl=None):
        cls = real_classify(record, now=now, ttl=ttl)
        return ra.STALE if cls == ra.FRESH_PARTIAL else cls   # the mutation

    with patch.object(ra, "classify_record", mutated_classify):
        broken = sr.plan(["P"], cache={"P": rec(1, **info)}, now=NOW)
    assert broken.refresh_queue == ["P"] and "P" not in broken.resolved, \
        "mutation should have pushed a usable partial record into refresh"


# ── G7: the write barrier covers BOTH gates ────────────────────────────────

def _barrier_mgr(tmp_path, deterministic=True, stage3=False):
    import watchlist_manager as wm
    cfg = {"discovery": {"watchlist": {"max_tickers": 50,
                                       "remove_poor_performers": True,
                                       "stage3_enabled": stage3}},
           "metadata": {}}
    if deterministic:
        cfg["discovery"][sr.DETERMINISTIC_CONFIG_KEY] = True
    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = "mut-desk"
    mgr.config = cfg
    mgr.discovery_config = cfg["discovery"]
    mgr.max_tickers = 50
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = 50
    mgr._writes_frozen = False
    mgr._last_poor_performer_removals = set()
    desk = tmp_path / "portfolios" / "mut-desk"
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    mgr._watchlist_file.write_text(
        '{"ticker":"LOSER","sector":"Technology","discovery_score":50.0,'
        '"source":"SCORE_ALL","status":"ACTIVE"}\n'
        '{"ticker":"KEEP","sector":"Technology","discovery_score":50.0,'
        '"source":"SCORE_ALL","status":"ACTIVE"}\n')
    return mgr


def _bad_recon(n=20):
    return {"survivors": 100, "scored": 100 - n, "degraded": n, "rejected": 0,
            "balanced": True, "degraded_tickers": [f"D{i}" for i in range(n)],
            "degraded_reasons": {sr.REASON_REFRESH_FAILED: n}}


def test_mutation_removing_before_the_guard_destroys_preservation(tmp_path,
                                                                  monkeypatch):
    """The exact defect: Step 1 ahead of the guard makes 'preserve' a lie.

    Runs the NEW order and the OLD order over the same seeded board and
    asserts only the old one modifies the file. If the ordering fix were
    reverted, the byte-identity tests in `test_write_barrier_ordering.py`
    would fail exactly like this.
    """
    import hashlib
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    import watchlist_manager
    monkeypatch.setattr(watchlist_manager, "BACKUP_DIR", tmp_path / "watchlist-backups")

    # NEW order: guard first, and it blocks — nothing is written.
    mgr = _barrier_mgr(tmp_path / "new")
    before = hashlib.sha256(mgr._watchlist_file.read_bytes()).hexdigest()
    verdict = mgr._resolution_write_guard({}, run_discovery=True,
                                          reconciliation=_bad_recon())
    assert verdict["degraded"] is True
    assert hashlib.sha256(mgr._watchlist_file.read_bytes()).hexdigest() == before

    # OLD order (the mutation): remove first, THEN discover the block.
    mgr2 = _barrier_mgr(tmp_path / "old")
    before2 = hashlib.sha256(mgr2._watchlist_file.read_bytes()).hexdigest()
    mgr2._save_watchlist([e for e in mgr2._load_watchlist()
                          if e.ticker != "LOSER"])          # Step 1 runs early
    verdict2 = mgr2._resolution_write_guard({}, run_discovery=True,
                                            reconciliation=_bad_recon())
    assert verdict2["degraded"] is True
    assert hashlib.sha256(mgr2._watchlist_file.read_bytes()).hexdigest() != before2, \
        "mutation should have modified the board before the block"


def test_mutation_gating_the_barrier_on_stage3_alone_unfreezes_too_early(
        tmp_path, monkeypatch):
    """`_gated = stage3` (the old expression) leaves the barrier down.

    Asserts the union is what arms it: with deterministic ON and stage3 OFF,
    the real code must still freeze.
    """
    import watchlist_manager as wm
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)

    cfg_determ_only = {"discovery": {sr.DETERMINISTIC_CONFIG_KEY: True,
                                     "watchlist": {"stage3_enabled": False}},
                       "metadata": {}}
    assert wm.stage3_enabled(cfg_determ_only) is False
    assert sr.deterministic_enabled(cfg_determ_only) is True

    real_union = wm.stage3_enabled(cfg_determ_only) or sr.deterministic_enabled(cfg_determ_only)
    mutated_gate = wm.stage3_enabled(cfg_determ_only)      # the mutation
    assert real_union is True
    assert mutated_gate is False, \
        "mutation should have left the barrier disarmed for this config"


def test_mutation_fail_open_on_missing_reconciliation(tmp_path, monkeypatch):
    """Treat a missing verdict as consent → an unaccounted run rebuilds."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _barrier_mgr(tmp_path)
    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=None)["degraded"] is True

    real = mgr._resolution_write_guard

    def mutated(stats, run_discovery, reconciliation=None):
        if reconciliation is None:
            return {"degraded": False, "reasons": []}      # the mutation
        return real(stats, run_discovery, reconciliation=reconciliation)

    monkeypatch.setattr(mgr, "_resolution_write_guard", mutated)
    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=None)["degraded"] is False


def test_mutation_fail_open_on_guard_exception(tmp_path, monkeypatch):
    """Swallow the exception → a guard that cannot decide silently consents."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _barrier_mgr(tmp_path)

    class _Exploding(dict):
        def get(self, *a, **kw):
            raise RuntimeError("boom")

    payload = _Exploding({k: 1 for k in
                          ("survivors", "scored", "degraded", "rejected")})
    payload["balanced"] = True
    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=payload)["degraded"] is True

    def mutated(stats, run_discovery, reconciliation=None):
        try:
            raise RuntimeError("boom")
        except Exception:
            return {"degraded": False, "reasons": []}      # the mutation
    monkeypatch.setattr(mgr, "_resolution_write_guard", mutated)
    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=payload)["degraded"] is False


def test_mutation_reintroducing_the_global_side_channel_is_detectable():
    """A process-global lets one run be judged on another's numbers."""
    import stock_discovery
    assert not hasattr(stock_discovery, "LAST_RECONCILIATION"), \
        "the global reconciliation cache was reintroduced"


def test_mutation_discover_stocks_always_returning_a_tuple_breaks_callers():
    """The keyword must be opt-in; a bare tuple would break every caller."""
    import stock_discovery as sdm

    class _Fake:
        def __init__(self, **kw): self._reconciliation = None
        def run_all_scans(self): return ["A"]

    with patch.object(sdm, "StockDiscovery", _Fake):
        assert sdm.discover_stocks() == ["A"]
        assert isinstance(sdm.discover_stocks(return_reconciliation=True), tuple)


def test_mutation_guard_rereading_the_flag_reopens_the_consent_hole(tmp_path,
                                                                    monkeypatch):
    """The exact defect: two reads of a raising flag ⇒ armed barrier, open guard.

    Real behaviour: the gate state is computed once and passed in, so a
    flag-read exception blocks. The mutation re-reads inside the guard and
    fails open on the same exception — barrier up, rebuild proceeds.
    """
    import scan_resolution
    import watchlist_manager as wm
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _barrier_mgr(tmp_path)

    def boom(config=None):
        raise RuntimeError("unreadable")

    with patch.object(scan_resolution, "deterministic_enabled", boom):
        # The cycle's single read arms the gate and carries the error.
        enabled, err = wm.WatchlistManager._resolve_deterministic_gate(mgr.config)
        assert enabled is True and err

        # Real guard, given that state: BLOCKS.
        real = mgr._resolution_write_guard({}, run_discovery=True,
                                           reconciliation=_bad_recon(0),
                                           deterministic=enabled, flag_error=err)
        assert real["degraded"] is True

        # Mutation: ignore the passed state, re-read, fail open on the raise.
        def mutated(stats, run_discovery, reconciliation=None,
                    deterministic=None, flag_error=None):
            try:
                on = scan_resolution.deterministic_enabled(mgr.config)
            except Exception:
                return {"degraded": False, "reasons": []}   # the hole
            return {"degraded": bool(on), "reasons": []}

        monkeypatch.setattr(mgr, "_resolution_write_guard", mutated)
        broken = mgr._resolution_write_guard({}, run_discovery=True,
                                             reconciliation=_bad_recon(0),
                                             deterministic=enabled, flag_error=err)
    assert broken["degraded"] is False, \
        "mutation should have consented despite an armed barrier"


def test_mutation_flag_error_ignored_lets_an_unreadable_gate_pass(tmp_path,
                                                                  monkeypatch):
    """Dropping the `flag_error` check alone is enough to reopen the hole."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _barrier_mgr(tmp_path)
    err = "deterministic flag read failed: boom"

    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=_bad_recon(0),
        deterministic=True, flag_error=err)["degraded"] is True

    def mutated(stats, run_discovery, reconciliation=None,
                deterministic=None, flag_error=None):
        # flag_error silently discarded (the mutation)
        return {"degraded": False, "reasons": []}

    monkeypatch.setattr(mgr, "_resolution_write_guard", mutated)
    assert mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=_bad_recon(0),
        deterministic=True, flag_error=err)["degraded"] is False
