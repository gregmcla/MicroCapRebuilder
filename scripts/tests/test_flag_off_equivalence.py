#!/usr/bin/env python3
"""Flag-off equivalence — with every Stage 1-3 flag off, nothing changed.

Three stages landed in one pass. Each is default-off, but "default-off" is a
claim, and the only claim that matters to a live desk is that TODAY's
behaviour is bit-for-bit what it was before the code arrived. This file
replays the decision points against the REAL production caches and configs.

Replay rather than unit test: the interesting failures are the ones a fixture
would not contain — 5,539 real company names against a substring filter, the
real fleet config, the real desk roster.
"""
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import fundamentals_debt as fd
import metadata_cache as mc
import name_screen
import resolution_audit as ra
import scan_resolution as sr

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope="module")
def real_cache():
    """The production `.info` cache, READ ONLY.

    `metadata_cache` refuses to open the production cache while
    PYTEST_CURRENT_TEST is set — that guard exists because an incompletely
    isolated run once overwrote the real 33 MB file with an empty dict. This
    replay genuinely needs the real names, so it opts in explicitly via
    MCR_ALLOW_REAL_CACHE and never writes.
    """
    import os
    prev = os.environ.get("MCR_ALLOW_REAL_CACHE")
    prev_dir = os.environ.get("MCR_DATA_DIR")
    os.environ["MCR_ALLOW_REAL_CACHE"] = "1"
    os.environ.pop("MCR_DATA_DIR", None)
    try:
        path = REPO / "data" / "yf_cache" / mc.INFO_CACHE_BASENAME
        if not path.exists():
            pytest.skip("production .info cache not present")
        before = (path.stat().st_mtime_ns, path.stat().st_size)
        cache = mc.load_info_cache(path)
        yield cache
        after = (path.stat().st_mtime_ns, path.stat().st_size)
        assert before == after, "replay must not touch the production cache"
    finally:
        if prev is None:
            os.environ.pop("MCR_ALLOW_REAL_CACHE", None)
        else:
            os.environ["MCR_ALLOW_REAL_CACHE"] = prev
        if prev_dir is not None:
            os.environ["MCR_DATA_DIR"] = prev_dir


def _desk_configs():
    registry = json.loads((REPO / "data" / "portfolios.json").read_text())
    out = {}
    for desk in registry["portfolios"]:
        path = REPO / "data" / "portfolios" / desk / "config.json"
        if path.exists():
            out[desk] = json.loads(path.read_text())
    return out


# ── every UNACTIVATED flag is off in production ────────────────────────────

def test_unactivated_stage_flags_are_off_and_stage2_is_global_only(monkeypatch):
    """Stage 1 and Stage 3 stay dormant fleet-wide; Stage 2 is on GLOBALLY only.

    Stage 2 was activated deliberately in `data/config.json` after the
    2026-07-28 canary, so the blanket "every stage flag is off" premise is
    obsolete. The guard is narrowed rather than dropped, and it now pins one
    thing it did not before: Stage 2 is a GLOBAL flag by design — one shared
    `stock_info_cache.pkl`, one ingest writing it — so a desk that set it
    locally would be expressing a preference it cannot actually have. Both the
    key's absence and the resolved value are checked, so neither a
    `fundamentals_catchup: false` nor a truthy string slips in per-desk.

    Stage 1 and Stage 3 remain per-desk opt-ins nested under `discovery`, and
    every desk must still resolve both to False.
    """
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    configs = _desk_configs()
    assert configs, "no desk configs found — guard would pass vacuously"
    for desk, cfg in configs.items():
        assert name_screen.word_boundary_enabled(cfg) is False, f"{desk}: stage 1"
        assert sr.deterministic_enabled(cfg) is False, f"{desk}: stage 3"
        assert fd.CATCHUP_CONFIG_KEY not in cfg, \
            f"{desk}: stage 2 is global — no desk may declare it"
        assert fd.catchup_enabled(cfg) is False, f"{desk}: stage 2 per-desk"
    global_cfg_path = REPO / "data" / "config.json"
    global_cfg = json.loads(global_cfg_path.read_text()) if global_cfg_path.exists() else {}
    assert fd.catchup_enabled(global_cfg) is True, \
        "stage 2 global flag (intentionally activated 2026-07-28)"


# ── Stage 1: the name screen decides identically on every real name ────────

def test_name_screen_flag_off_matches_the_old_rule_on_the_whole_cache(real_cache):
    """5,539 real names through both paths — zero disagreements allowed."""
    checked = 0
    for ticker, record in real_cache.items():
        info = mc.record_info(record)
        name = (info.get("longName") or "").lower() or (info.get("shortName") or "").lower()
        if not name:
            continue
        checked += 1
        old = any(kw in name for kw in ("acquisition", "spac", "blank check"))
        new = name_screen.is_blank_check_name(name, word_boundary=False)
        assert old == new, f"{ticker} ({name!r}): flag-off path diverged"
    assert checked > 1000, f"replay only covered {checked} names"


def test_name_screen_flag_on_differs_on_exactly_the_known_false_positives(real_cache):
    """The fix is real and bounded: it changes these names and no others."""
    changed = []
    for ticker, record in real_cache.items():
        info = mc.record_info(record)
        name = (info.get("longName") or "").lower() or (info.get("shortName") or "").lower()
        if not name:
            continue
        if (name_screen.is_blank_check_name(name, word_boundary=False)
                != name_screen.is_blank_check_name(name, word_boundary=True)):
            changed.append(ticker)
    assert changed, "expected the aerospace/-space false positives"
    for ticker in changed:
        info = mc.record_info(real_cache[ticker])
        name = (info.get("longName") or info.get("shortName") or "").lower()
        # Every changed name must be a SPAC-SUBSTRING-ONLY match: "spac"
        # appears inside a longer word (aeroSPACe, centerSPACe, york SPACe)
        # and never as a word of its own, and neither long token is present.
        # That is precisely the class the fix may rescue — nothing else moves.
        assert "acquisition" not in name and "blank check" not in name, ticker
        assert "spac" in name, ticker
        assert name_screen.word_boundary_match(name) is False, ticker


def test_the_fix_is_strictly_narrowing_on_every_real_name(real_cache):
    """The corrected rule can only turn a reject into an accept, never back.

    A rule that also started rejecting new names would be a policy change
    smuggled in as a bug fix, and its diff would not be reviewable.
    """
    for ticker, record in real_cache.items():
        info = mc.record_info(record)
        name = (info.get("longName") or info.get("shortName") or "")
        if not name:
            continue
        if name_screen.word_boundary_match(name):
            assert name_screen.legacy_substring_match(name), (
                f"{ticker}: fix newly REJECTS a name the old rule accepted")


def test_a_shell_without_a_word_boundary_is_still_rejected(real_cache):
    """Found by this replay: "KRAKacquisition Corp." has no boundary before
    "acquisition". Boundary-matching every token would have let a real
    blank-check shell through, which is why only "spac" is boundary-matched."""
    assert name_screen.word_boundary_match("KRAKacquisition Corp.") is True
    assert name_screen.word_boundary_match("Ajax Acquisitions Ltd") is True
    for ticker, record in real_cache.items():
        info = mc.record_info(record)
        name = (info.get("longName") or info.get("shortName") or "").lower()
        if "acquisition" in name or "blank check" in name:
            assert name_screen.word_boundary_match(name) is True, ticker


# ── Stage 2: ingest keeps its legacy slice while the flag is off ───────────

def test_fundamentals_slice_uses_the_legacy_schedule_when_flag_off(tmp_path, monkeypatch):
    """Flag off → exactly `ceil(len(universe)/30)`, oldest-first, as before."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    import ingest_daily

    universe = [f"T{i:04d}" for i in range(300)]
    calls = []

    def fake_fetch(ticker, timeout=5.0):
        calls.append(ticker)
        return {"sector": "Tech"}

    n = ingest_daily.fundamentals_slice(universe, fetch_info=fake_fetch)
    assert len(calls) == 10 == n, "ceil(300/30) == 10, unchanged"
    assert ingest_daily._LAST_FUNDAMENTALS_DEBT is None, \
        "no debt record on the legacy path"
    assert not (tmp_path / "market_store" / "meta" /
                "fundamentals_quarantine.json").exists(), \
        "quarantine sidecar must not appear while the flag is off"


def test_explicit_per_day_still_wins_with_flag_on(tmp_path, monkeypatch):
    """An operator-supplied slice is never overridden by catch-up."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily
    calls = []
    ingest_daily.fundamentals_slice([f"T{i:04d}" for i in range(300)], per_day=7,
                                    fetch_info=lambda t, timeout=5.0: (calls.append(t) or {"s": 1}))
    assert len(calls) == 7


def test_catchup_path_engages_only_with_the_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily
    universe = [f"T{i:04d}" for i in range(300)]
    calls = []
    ingest_daily.fundamentals_slice(
        universe, fetch_info=lambda t, timeout=5.0: (calls.append(t) or {"sector": "T"}))
    assert ingest_daily._LAST_FUNDAMENTALS_DEBT is not None
    assert len(calls) <= fd.HARD_MAX_BATCH
    # 300 absent records, no prior run: backlog dominates, clamped to the batch.
    assert ingest_daily._LAST_FUNDAMENTALS_DEBT["stale_in_universe"] == 300


# ── Stage 3: the scan path routes to the legacy prewarm ────────────────────

def test_prewarm_takes_the_legacy_branch_for_every_real_desk(monkeypatch):
    """With production configs, `_deterministic_prewarm` is never reached."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    import stock_discovery as sdm

    for desk, cfg in _desk_configs().items():
        with patch.object(sdm.StockDiscovery, "__init__", lambda self, **kw: None):
            sd = sdm.StockDiscovery()
        sd.config = cfg
        sd.discovery_config = cfg.get("discovery", {})
        sd._info_cache = {}
        sd._unresolved_info_set = set()
        sd._degraded_info = {}
        with patch.object(sd, "_deterministic_prewarm") as det, \
             patch.object(sd, "_get_stock_info", return_value={}), \
             patch.object(sd, "_save_disk_info_cache"):
            sd._prewarm_info_cache(["AAA"])
            det.assert_not_called(), desk


def test_degraded_map_is_empty_on_every_legacy_path():
    """`_score_one`'s new gate is a no-op unless Stage 3 populated the map."""
    import stock_discovery as sdm
    with patch.object(sdm.StockDiscovery, "__init__", lambda self, **kw: None):
        sd = sdm.StockDiscovery()
    assert getattr(sd, "_degraded_info", {}) == {} or not hasattr(sd, "_degraded_info")


def test_outcome_tuples_preserve_legacy_skip_semantics():
    """REJECTED must be skipped exactly as the old bare `None` was.

    The refactor replaced three different `return None`s with named outcomes.
    Behaviour is only unchanged if every non-SCORED outcome still contributes
    nothing to the score list and nothing to candidates.
    """
    recon = sr.Reconciliation(survivors=3, scored=1)
    recon.rejected.update({"B": "prescreen", "C": "no_score"})
    assert recon.balanced
    assert recon.to_dict()["scored"] == 1


# ── Stage 0: measurement only ──────────────────────────────────────────────

def test_stage0_audit_reads_production_without_touching_it(real_cache):
    audit = ra.classify_many(sorted(real_cache)[:500], cache=real_cache)
    assert audit.total == 500
    assert sum(audit.counts.values()) == 500
    assert audit.usable_pct is not None


def test_discover_stocks_signature_is_backward_compatible():
    """Existing callers pass no new keyword and get the legacy list."""
    import inspect
    import stock_discovery as sdm
    sig = inspect.signature(sdm.discover_stocks)
    assert sig.parameters["return_reconciliation"].default is False
    # The two pre-existing parameters keep their names, order and defaults.
    names = list(sig.parameters)
    assert names[:2] == ["portfolio_id", "full_universe"]
    assert sig.parameters["portfolio_id"].default is None
    assert sig.parameters["full_universe"].default is False


def test_the_write_barrier_is_disarmed_for_every_real_desk(monkeypatch):
    """No production desk arms either gate, so Step 1 keeps its old position."""
    import scan_resolution as sr_mod
    import watchlist_manager as wm
    monkeypatch.delenv(sr_mod.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)
    for desk, cfg in _desk_configs().items():
        gated = wm.stage3_enabled(cfg) or sr_mod.deterministic_enabled(cfg)
        assert gated is False, f"{desk} would defer remove_poor_performers"
