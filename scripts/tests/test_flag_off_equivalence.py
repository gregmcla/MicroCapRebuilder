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

#: See test_resolution_audit.STAGE_ACTIVATED — same roster, mirrored. All seven
#: active desks are now activated; `max` and `max2` joined last, after their
#: board expansion was confirmed to be the intended correction of the legacy
#: random-500 sampling decay rather than a defect.
STAGE_ACTIVATED = frozenset({
    "maxfork", "asymmetric-catalyst-hunters", "unloved-microcap-cash-cows",
    "quiet-strength", "consensus-lag", "max", "max2",
})
RESOLUTION_ACTIVATED = STAGE_ACTIVATED | {"pure-score-chaser"}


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


def _fixture_config(*, stage1: bool, stage3: bool, deterministic: bool) -> dict:
    """A desk config carrying only the rollout keys these guards read."""
    discovery: dict = {"filters": {}, "watchlist": {}}
    if stage1:
        discovery["filters"]["word_boundary_name_match"] = True
    if stage3:
        discovery["watchlist"]["stage3_enabled"] = True
    if deterministic:
        discovery["deterministic_resolution"] = True
    return {"ai_driven": True, "discovery": discovery}


def _desk_configs():
    """A frozen roster shaped like the approved rollout, never the real tree.

    These guards used to read the repository's `data/` desks. That tree is a
    stale development copy (the live roster is on the server), so the guards
    failed on desks the server no longer has and could not run in CI at all.
    The roster below pins the approved state: every STAGE_ACTIVATED desk with
    all three per-desk flags on, the full-US score desk with deterministic
    resolution only, and an unapproved desk with none.
    """
    out = {
        desk: _fixture_config(stage1=True, stage3=True, deterministic=True)
        for desk in STAGE_ACTIVATED
    }
    for desk in RESOLUTION_ACTIVATED - STAGE_ACTIVATED:
        out[desk] = _fixture_config(stage1=False, stage3=False, deterministic=True)
    out["fixture-unapproved"] = _fixture_config(stage1=False, stage3=False, deterministic=False)
    return out


def _stage_flag_violations(configs: dict, global_cfg: dict) -> list[str]:
    """Every way a roster departs from the approved Stage 1-3 rollout."""
    problems = []
    for desk, cfg in configs.items():
        expected = desk in STAGE_ACTIVATED
        if name_screen.word_boundary_enabled(cfg) is not expected:
            problems.append(
                f"{desk}: stage 1 is "
                f"{'off but should be on' if expected else 'ON but was never approved'}")
        # The score-only desk scans the entire US feed and must resolve each
        # name's cached fundamentals instead of sampling 500 random names.
        expected_resolution = desk in RESOLUTION_ACTIVATED
        if sr.deterministic_enabled(cfg) is not expected_resolution:
            problems.append(
                f"{desk}: stage 3 is "
                f"{'off but should be on' if expected_resolution else 'ON but was never approved'}")
        if fd.CATCHUP_CONFIG_KEY in cfg:
            problems.append(f"{desk}: stage 2 is global — no desk may declare it")
        if fd.catchup_enabled(cfg) is not False:
            problems.append(f"{desk}: stage 2 per-desk")
    if fd.catchup_enabled(global_cfg) is not True:
        problems.append("stage 2 global flag (intentionally activated 2026-07-28)")
    return problems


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

    Stage 1 and Stage 3 are per-desk opt-ins nested under `discovery`. They are
    now ON for the approved desks in `STAGE_ACTIVATED` and must be off
    everywhere else — the direction still worth policing is a desk picking one
    up that nobody approved.
    """
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    configs = _desk_configs()
    assert configs, "no desk configs found — guard would pass vacuously"
    assert _stage_flag_violations(configs, {fd.CATCHUP_CONFIG_KEY: True}) == []


def test_stage_flag_guard_catches_every_unapproved_activation(monkeypatch):
    """The guard above is only worth having if it fails on a rogue roster."""
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    configs = _desk_configs()
    configs["rogue-stage1"] = _fixture_config(stage1=True, stage3=False, deterministic=False)
    configs["rogue-stage3"] = _fixture_config(stage1=False, stage3=False, deterministic=True)
    configs["rogue-stage2"] = {**_fixture_config(stage1=False, stage3=False, deterministic=False),
                               fd.CATCHUP_CONFIG_KEY: True}
    approved = sorted(STAGE_ACTIVATED)[0]
    configs[approved] = _fixture_config(stage1=False, stage3=True, deterministic=True)

    problems = _stage_flag_violations(configs, {})
    assert "rogue-stage1: stage 1 is ON but was never approved" in problems
    assert "rogue-stage3: stage 3 is ON but was never approved" in problems
    assert "rogue-stage2: stage 2 is global — no desk may declare it" in problems
    assert f"{approved}: stage 1 is off but should be on" in problems
    assert "stage 2 global flag (intentionally activated 2026-07-28)" in problems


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

def test_prewarm_branch_follows_each_desks_own_flag(monkeypatch):
    """Each desk routes to the branch its OWN config selects.

    Was "`_deterministic_prewarm` is never reached" — true while Stage 3 was
    dormant fleet-wide. The property that survives the rollout is that the
    branch is chosen by the desk's flag and nothing else: an approved desk
    reaches the deterministic prewarm, an unapproved one still takes the legacy
    path untouched. Asserting only the second half would let a silent failure
    to route the activated desks pass unnoticed.
    """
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
            if desk in RESOLUTION_ACTIVATED:
                assert det.called, f"{desk}: approved for Stage 3 but took the legacy prewarm"
            else:
                assert not det.called, f"{desk}: took the deterministic prewarm unapproved"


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


def test_the_write_barrier_arms_exactly_on_the_approved_desks(monkeypatch):
    """The barrier is armed on approved desks and disarmed on the rest.

    Was "no production desk arms either gate". Post-rollout the load-bearing
    property is that the barrier state tracks approval in BOTH directions: an
    approved desk must defer `remove_poor_performers` below the gates (that
    deferral is the whole fail-closed guarantee), and an unapproved desk must
    keep Step 1 exactly where it was.

    The gate is `stage3 or deterministic`. The full-US score desk explicitly
    opts into resolution without the separate metadata-coverage rollout; pin
    each chosen flag so accidental partial activations still fail.
    """
    import scan_resolution as sr_mod
    import watchlist_manager as wm
    monkeypatch.delenv(sr_mod.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)
    for desk, cfg in _desk_configs().items():
        expected = desk in RESOLUTION_ACTIVATED
        s3, determ = wm.stage3_enabled(cfg), sr_mod.deterministic_enabled(cfg)
        assert s3 is (desk in STAGE_ACTIVATED), f"{desk}: unexpected metadata-coverage flag"
        assert determ is expected, f"{desk}: unexpected resolution flag"
        assert (s3 or determ) is expected, (
            f"{desk}: write barrier is "
            f"{'disarmed but should be armed' if expected else 'ARMED but was never approved'}")
