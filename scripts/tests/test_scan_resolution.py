#!/usr/bin/env python3
"""Stage 3 — deterministic resolution, and the refusal to fabricate a score.

The guarantees pinned here:
  * every survivor gets a resolution result — none vanish into an unnamed exit
  * selection is deterministic and independent of `random.seed`
  * a ticker with no usable fundamentals is EXCLUDED from candidacy and never
    reaches ScoreStore with a 50.0 placeholder
  * scored + degraded + rejected reconciles exactly to the survivor count
  * FRESH_PARTIAL scoring semantics are untouched
  * a pre-screen rule cannot be bypassed because metadata was randomly omitted
"""
import random
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import resolution_audit as ra
import scan_resolution as sr

FRESH = 5 * 86400
STALE = 400 * 86400
ALL7 = {f: 1.0 for f in ra.SCORER_FIELDS}
NOW = 1_800_000_000.0


def rec(age, now=NOW, **info):
    return (dict(info), now - age)


# ── flag ───────────────────────────────────────────────────────────────────

def test_flag_defaults_off_and_coerces_strictly(monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    assert sr.deterministic_enabled(None) is False
    assert sr.deterministic_enabled({}) is False
    assert sr.deterministic_enabled({"discovery": {}}) is False
    assert sr.deterministic_enabled(
        {"discovery": {sr.DETERMINISTIC_CONFIG_KEY: "false"}}) is False
    assert sr.deterministic_enabled(
        {"discovery": {sr.DETERMINISTIC_CONFIG_KEY: True}}) is True


#: See test_resolution_audit.STAGE_ACTIVATED — same roster, mirrored so each
#: policy file stands alone. The full-US score desk also opts into resolution.
STAGE_ACTIVATED = frozenset({
    "maxfork", "asymmetric-catalyst-hunters", "unloved-microcap-cash-cows",
    "quiet-strength", "consensus-lag", "max", "max2", "pure-score-chaser",
})


def test_deterministic_resolution_is_on_only_where_intended():
    """Stage 3's resolver is active on the approved desks and nowhere else.

    "Ships dormant" expired with the approved rollout; an UNAPPROVED desk
    turning it on is the error still worth catching, so both directions are
    asserted against the REAL configs.
    """
    import json
    repo = Path(__file__).resolve().parent.parent.parent
    registry = json.loads((repo / "data" / "portfolios.json").read_text())
    checked = 0
    for desk in registry["portfolios"]:
        path = repo / "data" / "portfolios" / desk / "config.json"
        if not path.exists():
            continue
        checked += 1
        expected = desk in STAGE_ACTIVATED
        assert sr.deterministic_enabled(json.loads(path.read_text())) is expected, (
            f"{desk}: deterministic resolution is "
            f"{'off but should be on' if expected else 'ON but was never approved'}")
    assert checked >= 1


# ── planning ───────────────────────────────────────────────────────────────

def test_every_survivor_gets_a_result():
    """No survivor may be silently dropped: resolved ∪ queue ∪ capped == all."""
    cache = {"A": rec(FRESH, **ALL7), "B": rec(FRESH, grossMargins=0.4),
             "C": rec(STALE, **ALL7)}
    plan = sr.plan(["A", "B", "C", "D"], cache=cache, now=NOW, cap=10)
    accounted = set(plan.resolved) | set(plan.refresh_queue) | set(plan.capped_out)
    assert accounted == {"A", "B", "C", "D"}
    assert len(accounted) == len(plan.survivors)


def test_partial_records_resolve_locally_and_unchanged():
    """A FRESH_PARTIAL record is usable — it must NOT be queued for refresh,
    and its info dict must reach the scorer exactly as stored."""
    info = {"grossMargins": 0.42, "revenueGrowth": 0.1}
    plan = sr.plan(["P"], cache={"P": rec(FRESH, **info)}, now=NOW)
    assert "P" in plan.resolved
    assert plan.refresh_queue == []
    assert plan.resolved["P"] == info


def test_stale_and_absent_are_queued_oldest_first():
    cache = {"OLD": rec(300 * 86400, **ALL7), "MID": rec(100 * 86400, **ALL7)}
    plan = sr.plan(["MID", "OLD", "GONE"], cache=cache, now=NOW, cap=10)
    assert plan.refresh_queue == ["GONE", "OLD", "MID"], "unseen oldest, then by age"


def test_plan_is_deterministic_regardless_of_input_order_or_seed():
    cache = {f"T{i}": rec(STALE + i * 86400, **ALL7) for i in range(40)}
    tickers = list(cache)
    random.seed(1)
    first = sr.plan(tickers, cache=cache, now=NOW, cap=10)
    for seed in range(20):
        random.seed(seed)
        shuffled = list(tickers)
        random.shuffle(shuffled)
        again = sr.plan(shuffled, cache=cache, now=NOW, cap=10)
        assert again.refresh_queue == first.refresh_queue
        assert again.survivors == first.survivors


def test_ties_broken_by_ticker():
    same = NOW - STALE
    cache = {t: ({"sector": "T"}, same) for t in ("ZZZ", "AAA", "MMM")}
    plan = sr.plan(["ZZZ", "AAA", "MMM"], cache=cache, now=NOW, cap=2)
    assert plan.refresh_queue == ["AAA", "MMM"]


def test_cap_bounds_the_refresh_queue():
    cache = {f"T{i:03d}": rec(STALE, **ALL7) for i in range(200)}
    plan = sr.plan(list(cache), cache=cache, now=NOW, cap=sr.SCAN_REFRESH_CAP)
    assert len(plan.refresh_queue) == sr.SCAN_REFRESH_CAP
    assert len(plan.capped_out) == 200 - sr.SCAN_REFRESH_CAP


def test_zero_cap_queues_nothing():
    cache = {"A": rec(STALE, **ALL7)}
    plan = sr.plan(["A"], cache=cache, now=NOW, cap=0)
    assert plan.refresh_queue == [] and plan.capped_out == ["A"]


def test_plan_never_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    before = sorted(p.name for p in tmp_path.rglob("*"))
    sr.plan(["A", "B"], cache={"A": rec(FRESH, **ALL7)}, now=NOW)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


# ── degradation reasons ────────────────────────────────────────────────────

def test_degrade_reasons_are_specific():
    cache = {f"T{i:03d}": rec(STALE, **ALL7) for i in range(5)}
    plan = sr.plan(list(cache), cache=cache, now=NOW, cap=2)
    queued, capped = plan.refresh_queue[0], plan.capped_out[0]
    assert sr.degrade_reason(queued, {}, plan) == sr.REASON_REFRESH_FAILED
    assert sr.degrade_reason(capped, {}, plan) == sr.REASON_REFRESH_CAPPED
    assert sr.degrade_reason(queued, {"grossMargins": 0.4}, plan) == ""


def test_usable_fundamentals_clears_degradation():
    plan = sr.plan(["A"], cache={"A": rec(STALE, **ALL7)}, now=NOW, cap=5)
    assert sr.degrade_reason("A", {"revenueGrowth": 0.2}, plan) == ""
    assert sr.degrade_reason("A", {"sector": "Tech"}, plan) != "", \
        "sector alone is not a scorer input"


# ── reconciliation ─────────────────────────────────────────────────────────

def test_reconciliation_balances():
    r = sr.Reconciliation(survivors=10, scored=6)
    r.scored_tickers.update({"F", "A"})
    r.degraded.update({"A": sr.REASON_REFRESH_FAILED, "B": sr.REASON_REFRESH_CAPPED})
    r.rejected.update({"C": "prescreen", "D": "no_score"})
    assert r.balanced is True
    d = r.to_dict()
    assert d["scored"] + d["degraded"] + d["rejected"] == d["survivors"]
    assert d["degraded_reasons"] == {sr.REASON_REFRESH_FAILED: 1,
                                     sr.REASON_REFRESH_CAPPED: 1}
    assert d["degraded_tickers"] == ["A", "B"]
    assert d["scored_tickers"] == ["A", "F"]


def test_reconciliation_detects_a_lost_ticker():
    r = sr.Reconciliation(survivors=10, scored=6)
    r.rejected["C"] = "prescreen"
    assert r.balanced is False, "3 unaccounted survivors must not read as balanced"


# ── the scan path ──────────────────────────────────────────────────────────

def _discovery(config, info_cache=None, degraded=None):
    from stock_discovery import StockDiscovery
    with patch.object(StockDiscovery, "__init__", lambda self, **kw: None):
        sd = StockDiscovery()
    sd.config = config
    sd.discovery_config = config.get("discovery", {})
    sd._price_cache = {}
    sd._info_cache = dict(info_cache or {})
    sd._live_prices = {}
    sd._unresolved_info_set = set()
    sd._degraded_info = dict(degraded or {})
    sd._resolution_plan = None
    sd._reconciliation = None
    sd.portfolio_id = "t"
    sd.scan_universe = []
    return sd


def test_degraded_ticker_produces_no_score_row_and_no_candidate():
    """The core promise: a fabricated 50.0 can never reach the board.

    Runs the real `_score_all_universe` consumer loop with one degraded and
    one healthy ticker, and asserts the degraded one contributes NOTHING to
    ScoreStore — not a low row, not a neutral row, nothing.
    """
    import stock_discovery as sdm

    sd = _discovery({"discovery": {"min_discovery_score": 0}},
                    info_cache={"GOOD": dict(ALL7), "BAD": {}},
                    degraded={"BAD": sr.REASON_REFRESH_FAILED})
    sd.scan_universe = ["GOOD", "BAD"]

    class _Score:
        composite_score = 70.0
        price_momentum_score = quality_score = earnings_growth_score = 70.0
        volume_score = volatility_score = value_timing_score = 70.0

    saved = {}

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def save_scores(self, rows): saved["rows"] = list(rows)
        def get_top_by_blended(self, **kw): return []

    import pandas as pd
    df = pd.DataFrame({"Close": [10.0] * 30, "Volume": [500_000] * 30})
    sd._price_cache = {"GOOD_3mo": df, "BAD_3mo": df}

    import stock_scorer, score_store, analysis_progress
    with patch.object(stock_scorer, "StockScorer") as Scorer, \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(sd, "_prewarm_cache"), \
         patch.object(sd, "_prewarm_info_cache"), \
         patch.object(sd, "_passes_filters", return_value=True), \
         patch.object(analysis_progress, "emit_stage"), \
         patch.object(analysis_progress, "emit_counter"):
        Scorer.return_value.score_stock.return_value = _Score()
        Scorer.return_value._get_benchmark_data.return_value = None
        sd._score_all_universe()

    tickers = [r["ticker"] for r in saved.get("rows", [])]
    assert "GOOD" in tickers
    assert "BAD" not in tickers, "a degraded ticker leaked a score row"
    recon = sd._reconciliation
    assert recon.degraded == {"BAD": sr.REASON_REFRESH_FAILED}
    assert recon.scored == 1
    assert recon.balanced is True


def test_reconciliation_accounts_for_prescreen_rejects():
    """The 26-of-531 gap: a pre-screen reject must be counted, not vanish."""
    import stock_discovery as sdm
    import pandas as pd

    sd = _discovery({"discovery": {"min_discovery_score": 0}},
                    info_cache={"A": dict(ALL7), "B": dict(ALL7)})
    sd.scan_universe = ["A", "B"]
    df = pd.DataFrame({"Close": [10.0] * 30, "Volume": [500_000] * 30})
    sd._price_cache = {"A_3mo": df, "B_3mo": df}

    class _Score:
        composite_score = 70.0
        price_momentum_score = quality_score = earnings_growth_score = 70.0
        volume_score = volatility_score = value_timing_score = 70.0

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def save_scores(self, rows): pass
        def get_top_by_blended(self, **kw): return []

    import stock_scorer, score_store, analysis_progress
    with patch.object(stock_scorer, "StockScorer") as Scorer, \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(sd, "_prewarm_cache"), patch.object(sd, "_prewarm_info_cache"), \
         patch.object(sd, "_passes_filters", side_effect=lambda t, *a: t == "A"), \
         patch.object(analysis_progress, "emit_stage"), \
         patch.object(analysis_progress, "emit_counter"):
        Scorer.return_value.score_stock.return_value = _Score()
        Scorer.return_value._get_benchmark_data.return_value = None
        sd._score_all_universe()

    recon = sd._reconciliation
    assert recon.survivors == 2 and recon.scored == 1
    assert recon.rejected == {"B": "prescreen"}
    assert recon.balanced is True


def test_prewarm_routes_to_deterministic_only_when_enabled():
    sd = _discovery({"discovery": {sr.DETERMINISTIC_CONFIG_KEY: True}})
    with patch.object(sd, "_deterministic_prewarm") as det:
        sd._prewarm_info_cache(["A"])
        det.assert_called_once()

    sd_off = _discovery({"discovery": {}})
    with patch.object(sd_off, "_deterministic_prewarm") as det_off, \
         patch.object(sd_off, "_get_stock_info", return_value={}), \
         patch.object(sd_off, "_save_disk_info_cache"):
        sd_off._prewarm_info_cache(["A"])
        det_off.assert_not_called()


def test_mega_cap_cannot_bypass_the_ceiling_when_resolution_is_complete():
    """The eligibility bug: `_passes_filters` skips the cap check when
    `marketCap` is falsy, so an unsampled mega-cap slipped through. With
    complete resolution the ceiling is enforced every run."""
    cfg = {"discovery": {"filters": {"min_market_cap_m": 50,
                                     "max_market_cap_m": 999999}}}
    sd = _discovery(cfg)
    import pandas as pd
    df = pd.DataFrame({"Close": [10.0] * 30, "Volume": [500_000] * 30})
    with patch.object(sd, "_passes_price_volume_filter", return_value=True):
        # Randomly-omitted metadata → ceiling silently skipped (today's bug).
        assert sd._passes_filters("NVDA", df, {}) is True
        # Resolved metadata → ceiling enforced.
        assert sd._passes_filters("NVDA", df, {"marketCap": 5_056_376e6}) is False


# ── fail-closed watchlist-write guard ──────────────────────────────────────
#
# The guard is the difference between "we noticed the board was incomplete"
# and "we refused to ship an incomplete board". Once a desk opts in, EVERY way
# of not getting a readable verdict must block — missing, malformed, or a
# raise. Fail-open survives only while the flag is off.

def test_scan_refresh_cap_is_one_worker_wave():
    """Scan-time refresh is an emergency fallback, not a second ingest job."""
    assert sr.SCAN_REFRESH_CAP == 8


def test_no_process_global_reconciliation_exists():
    """A cached verdict could be consumed by a later, unrelated run."""
    import stock_discovery
    assert not hasattr(stock_discovery, "LAST_RECONCILIATION")


def _mgr(tmp_path, portfolio_id="guard-desk", deterministic=True):
    import watchlist_manager as wm
    cfg = {"discovery": {"watchlist": {"max_tickers": 50}}}
    if deterministic:
        cfg["discovery"][sr.DETERMINISTIC_CONFIG_KEY] = True
    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    mgr.discovery_config = cfg["discovery"]
    mgr.max_tickers = 50
    mgr._writes_frozen = False
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    return mgr


def _recon(degraded_n=0, balanced=True, survivors=100):
    return {"survivors": survivors, "scored": survivors - degraded_n,
            "degraded": degraded_n, "rejected": 0, "balanced": balanced,
            "degraded_tickers": [f"D{i}" for i in range(degraded_n)],
            "degraded_reasons": {sr.REASON_REFRESH_FAILED: degraded_n}}


def _guard(mgr, stats, reconciliation, *, planned=50, before=50,
           force_rebuild=False):
    return mgr._resolution_write_guard(
        stats, run_discovery=True, reconciliation=reconciliation,
        prospective_board=[f"P{i}" for i in range(planned)],
        core_tickers=set(),
        usable_fundamentals={f"P{i}" for i in range(planned)},
        board_before=before,
        force_rebuild=force_rebuild,
    )


@pytest.mark.parametrize("recon,should_block,why", [
    (_recon(2, balanced=False), True, "unbalanced"),
    (_recon(60, survivors=100), False, "tail debt cannot veto a full board"),
    (_recon(5), False, "small tail debt is excluded and reported"),
    (_recon(1), False, "one unresolved tail name is excluded"),
    (_recon(0), False, "clean run"),
])
def test_write_guard_verdicts(tmp_path, monkeypatch, recon, should_block, why):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    stats = {}
    verdict = _guard(mgr, stats, recon)
    assert verdict["degraded"] is should_block, why
    if should_block:
        assert verdict["reasons"], "a blocking verdict must say why"


@pytest.mark.parametrize("bad,fragment", [
    (None, "no reconciliation"),
    ("not-a-dict", "malformed"),
    (42, "malformed"),
    ([], "malformed"),
    ({}, "missing"),
    ({"survivors": 1}, "missing"),
    ({"survivors": 1, "scored": 1, "degraded": 0, "rejected": 0}, "missing"),
    ({"survivors": "x", "scored": 1, "degraded": "y", "rejected": 0,
      "balanced": True}, "non-integer"),
])
def test_missing_or_malformed_reconciliation_blocks(tmp_path, monkeypatch,
                                                    bad, fragment):
    """Every unreadable verdict is a blocking verdict, with a precise reason."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    stats = {}
    verdict = _guard(mgr, stats, bad)
    assert verdict["degraded"] is True, f"{bad!r} must block"
    assert any(fragment in r for r in verdict["reasons"]), verdict["reasons"]


def test_guard_raising_blocks_rather_than_consents(tmp_path, monkeypatch):
    """A guard that cannot decide must not be read as consent."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)

    class _Exploding(dict):
        def get(self, *a, **kw):
            raise RuntimeError("boom")

    payload = _Exploding({k: 1 for k in
                          ("survivors", "scored", "degraded", "rejected")})
    payload["balanced"] = True
    verdict = _guard(mgr, {}, payload)
    assert verdict["degraded"] is True
    assert any("raised" in r for r in verdict["reasons"]), verdict["reasons"]


def test_guard_is_inert_when_the_flag_is_off(tmp_path, monkeypatch):
    """Fail-OPEN survives in exactly one place: the desk never opted in."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path, deterministic=False)
    stats = {}
    for payload in (None, "garbage", _recon(99, balanced=False)):
        assert mgr._resolution_write_guard(
            stats, run_discovery=True, reconciliation=payload)["degraded"] is False
    assert "degraded_survivors" not in stats


def test_guard_is_inert_without_discovery(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    assert mgr._resolution_write_guard(
        {}, run_discovery=False, reconciliation=None)["degraded"] is False


def test_large_resolution_debt_warns_without_blocking_a_full_board(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    stats = {}
    verdict = _guard(mgr, stats, _recon(20))
    assert verdict["degraded"] is False
    assert stats["degraded_survivors"] == 20
    assert len(stats["degraded_tickers"]) == 20, "all degraded names enumerated"
    assert stats["degraded_reasons"] == {sr.REASON_REFRESH_FAILED: 20}
    assert "20 survivor(s) excluded" in stats["resolution_warnings"][0]


def test_degradation_enumerates_every_name(tmp_path, monkeypatch):
    """Excluded tail names remain fully enumerated in telemetry."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    stats = {}
    assert _guard(mgr, stats, _recon(3))["degraded"] is False
    assert stats["degraded_tickers"] == ["D0", "D1", "D2"]


def test_unresolved_ticker_on_prospective_board_blocks(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    verdict = mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=_recon(1),
        prospective_board=["D0"] + [f"P{i}" for i in range(49)],
        core_tickers=set(), usable_fundamentals={f"P{i}" for i in range(49)},
        board_before=50,
    )
    assert verdict["degraded"] is True
    assert "reached the prospective board" in verdict["reasons"][0]


def test_capacity_gate_uses_scan_contract_board_delta(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    assert _guard(mgr, {}, _recon(60), planned=38)["degraded"] is False
    blocked = _guard(mgr, {}, _recon(60), planned=37)
    assert blocked["degraded"] is True
    assert "minimum safe capacity is 38" in blocked["reasons"][0]


def test_explicit_recovery_uses_desk_minimum_not_prior_board(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    assert _guard(
        mgr, {}, _recon(60), planned=30, force_rebuild=True
    )["degraded"] is False


def test_missing_prospective_board_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    mgr = _mgr(tmp_path)
    verdict = mgr._resolution_write_guard(
        {}, run_discovery=True, reconciliation=_recon(0),
        prospective_board=None, core_tickers=set(), usable_fundamentals=set(),
        board_before=50,
    )
    assert verdict["degraded"] is True
    assert "no prospective board" in verdict["reasons"][0]


# ── discover_stocks contract ───────────────────────────────────────────────

def test_discover_stocks_default_return_is_the_legacy_list():
    """Ordinary callers must be untouched by the new keyword."""
    import stock_discovery as sdm
    sentinel = [object(), object()]

    class _Fake:
        def __init__(self, **kw): pass
        def run_all_scans(self): return sentinel

    with patch.object(sdm, "StockDiscovery", _Fake):
        got = sdm.discover_stocks(portfolio_id="x")
    assert got is sentinel, "default return must stay a bare list"
    assert not isinstance(got, tuple)


def test_discover_stocks_returns_this_runs_reconciliation():
    import stock_discovery as sdm
    recon = sr.Reconciliation(survivors=3, scored=3)

    class _Fake:
        def __init__(self, **kw): self._reconciliation = recon
        def run_all_scans(self): return ["A"]

    with patch.object(sdm, "StockDiscovery", _Fake):
        candidates, got = sdm.discover_stocks(portfolio_id="x",
                                              return_reconciliation=True)
    assert candidates == ["A"]
    assert got == recon.to_dict()


def test_discover_stocks_returns_none_when_no_reconciliation():
    """A run that produced none must yield None — the guard then blocks."""
    import stock_discovery as sdm

    class _Fake:
        def __init__(self, **kw): pass
        def run_all_scans(self): return []

    with patch.object(sdm, "StockDiscovery", _Fake):
        candidates, got = sdm.discover_stocks(return_reconciliation=True)
    assert candidates == [] and got is None


def test_two_runs_cannot_consume_each_others_reconciliation():
    """Each call returns its OWN instance's numbers, with no shared cache."""
    import stock_discovery as sdm
    made = []

    class _Fake:
        def __init__(self, **kw):
            self._reconciliation = sr.Reconciliation(survivors=len(made) + 1,
                                                     scored=len(made) + 1)
            made.append(self)
        def run_all_scans(self): return []

    with patch.object(sdm, "StockDiscovery", _Fake):
        _, first = sdm.discover_stocks(portfolio_id="deskA",
                                       return_reconciliation=True)
        _, second = sdm.discover_stocks(portfolio_id="deskB",
                                        return_reconciliation=True)
    assert first["survivors"] == 1 and second["survivors"] == 2
    assert first != second, "one run must not see another's numbers"

    # And a run that produces nothing does NOT inherit the previous verdict.
    class _Empty:
        def __init__(self, **kw): pass
        def run_all_scans(self): return []

    with patch.object(sdm, "StockDiscovery", _Empty):
        _, third = sdm.discover_stocks(portfolio_id="deskC",
                                       return_reconciliation=True)
    assert third is None, "stale reconciliation leaked into a later run"
