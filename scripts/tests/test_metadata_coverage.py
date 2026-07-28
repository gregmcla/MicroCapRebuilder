#!/usr/bin/env python3
"""Stage 3, unit layer — the coverage report and the enforcement policy.

Pure functions, so these run with real incident-shaped numbers and no I/O.

The policy has three states and the tests are organised around them, because
the middle one is the one that is easy to get wrong:

  * NOT REQUESTED — telemetry only. No floor, no median, no ruling, whatever
    the history says. This is every desk today.
  * REQUESTED BUT UNCONFIGURABLE — fail closed. An operator asked to be
    policed and the policy is unusable; silently not policing is the response
    that betrays the request.
  * REQUESTED AND ARMED — the floors apply.

Settings are namespaced `sector_coverage_*`; `scan_contract`'s bars-coverage
settings are a different quantity in a different config section.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import metadata_cache as mc
import metadata_coverage as cov

FLOOR = cov.ABS_FLOOR_KEY
ENFORCE = cov.ENFORCE_KEY


def _cfg(**metadata):
    return {"metadata": metadata}


def _armed(**metadata):
    """Enforcement requested with a usable floor — the only state that rules."""
    base = {ENFORCE: True, FLOOR: 0.50}
    base.update(metadata)
    return {"metadata": base}


def _resolution(**sources):
    r = mc.Resolution()
    for ticker, (sector, source) in sources.items():
        r.resolved[ticker] = sector
        r.sector_source[ticker] = source
    return r


def _covered(n_classified, n_total):
    tickers = [f"T{i:02d}" for i in range(n_total)]
    resolution = _resolution(**{t: ("Technology", mc.SECTOR_FRESH_RECORD)
                                for t in tickers[:n_classified]})
    return cov.measure(tickers, resolution, {})


# ══════════════════════════════════════════════════════════════════════════
# Telemetry: the five buckets
# ══════════════════════════════════════════════════════════════════════════

def test_buckets_are_mutually_exclusive_and_sum_to_the_denominator():
    resolution = _resolution(
        FRESH=("Technology", mc.SECTOR_FRESH_RECORD),
        STALE=("Energy", mc.SECTOR_STALE_RECORD),
        MAPPED=("Utilities", mc.SECTOR_MAP),
    )
    report = cov.measure(
        ["FRESH", "STALE", "MAPPED", "SCANNED", "NOBODY"],
        resolution, {"SCANNED": "Healthcare", "NOBODY": "Unknown"})

    assert report.denominator == 5
    assert (report.fresh_record, report.stale_record, report.sector_map_only,
            report.scan_only, report.unclassified) == (1, 1, 1, 1, 1)
    assert sum(getattr(report, b) for b in cov.BUCKETS) == report.denominator
    assert report.classified_pct == pytest.approx(0.8)
    # Reported separately: a dead nightly ingest shows up here, not in
    # classified_pct, because the sector map keeps the board classified.
    assert report.fresh_pct == pytest.approx(0.2)


def test_a_lax_but_unusable_sector_counts_as_unclassified():
    """`resolve()` files `sector: 17` in `resolved` (the legacy predicate is
    lax), but `merge_field` refuses it and the entry stays Unknown. Counting
    resolved-membership as classified would overstate coverage by exactly the
    names the gate exists to notice."""
    assert mc.is_real_sector(17), "not a legacy-lax case; test proves nothing"
    report = cov.measure(["JUNK"], _resolution(JUNK=(17, mc.SECTOR_FRESH_RECORD)), {})
    assert (report.unclassified, report.fresh_record) == (1, 0)


def test_an_empty_board_reports_none_not_zero():
    """None means 'nothing to measure'; 0.0 means 'measured, all broken'.
    Conflating them writes 0.0 into history and drags the baseline down."""
    report = cov.measure([], mc.Resolution(), {})
    assert report.denominator == 0
    assert report.classified_pct is None
    assert report.to_dict()["classified_pct"] is None


# ══════════════════════════════════════════════════════════════════════════
# C2 — enforcement requires the explicit switch
# ══════════════════════════════════════════════════════════════════════════

def test_no_enforcement_switch_means_no_ruling_at_all():
    """0% coverage, a configured floor, and plenty of clean history — and it
    still does not block. Only the switch turns policing on."""
    verdict = cov.evaluate(_covered(0, 4), _cfg(**{FLOOR: 0.9}),
                           history=[0.95, 0.95, 0.95, 0.95])
    assert verdict["enforcement_requested"] is False
    assert verdict["enforced"] is False
    assert verdict["degraded"] is False
    assert verdict["rel_floor"] is None


def test_history_alone_can_never_arm_the_relative_gate():
    """The specific failure this switch exists to prevent: a telemetry-only
    desk quietly becoming a policed one on the day it accumulates enough
    history."""
    for n in range(0, 10):
        verdict = cov.evaluate(_covered(1, 10), _cfg(), history=[0.95] * n)
        assert verdict["enforced"] is False, f"armed on {n} observations"
        assert verdict["degraded"] is False


def test_the_switch_is_strictly_coerced():
    """The string "false" is truthy to `bool()`. A config that says off must
    never read as on."""
    assert cov.enforcement_requested(_cfg(**{ENFORCE: "false"})) is False
    assert cov.enforcement_requested(_cfg(**{ENFORCE: "off"})) is False
    assert cov.enforcement_requested(_cfg(**{ENFORCE: 0})) is False
    assert cov.enforcement_requested(_cfg(**{ENFORCE: "banana"})) is False
    assert cov.enforcement_requested(_cfg(**{ENFORCE: True})) is True
    assert cov.enforcement_requested(_cfg(**{ENFORCE: "true"})) is True
    assert cov.enforcement_requested({}) is False


def test_an_unparseable_switch_is_not_an_explicit_request():
    """...and therefore must not trip the fail-closed path either. Garbage in
    the switch means 'not asked for', which is fail-open."""
    verdict = cov.evaluate(_covered(0, 4), _cfg(**{ENFORCE: "banana"}))
    assert verdict["enforcement_requested"] is False
    assert verdict["degraded"] is False
    assert verdict["config_error"] is False


# ══════════════════════════════════════════════════════════════════════════
# C4 — fail closed on invalid configuration
# ══════════════════════════════════════════════════════════════════════════

def test_enforcement_without_a_floor_fails_closed():
    """Requested, unconfigurable. Perfect coverage and it still blocks — the
    verdict is about the policy, not the number."""
    verdict = cov.evaluate(_covered(10, 10), _cfg(**{ENFORCE: True}))
    assert verdict["enforcement_requested"] is True
    assert verdict["config_error"] is True
    assert verdict["degraded"] is True
    assert FLOOR in verdict["reasons"][0]


@pytest.mark.parametrize("bad", [0, -0.5, 1.5, float("nan"), float("inf"),
                                 "half", None, {}, [], True])
def test_enforcement_with_a_malformed_floor_fails_closed(bad):
    """Every unusable shape. Previously these disarmed the gate silently —
    which is fail-OPEN on a desk that explicitly asked to be policed."""
    verdict = cov.evaluate(_covered(10, 10), _cfg(**{ENFORCE: True, FLOOR: bad}))
    assert verdict["config_error"] is True, f"{bad!r} did not fail closed"
    assert verdict["degraded"] is True


@pytest.mark.parametrize("bad", [0, -0.5, 1.5, float("nan"), "half", None])
def test_a_malformed_floor_without_the_switch_stays_fail_open(bad):
    """The mirror. No request, no ruling — a broken key on an unenforced desk
    must not freeze its board."""
    verdict = cov.evaluate(_covered(0, 4), _cfg(**{FLOOR: bad}))
    assert verdict["degraded"] is False
    assert verdict["config_error"] is False


def test_the_module_ships_no_default_floor_and_no_default_switch():
    """Structural. A default for either would police every desk the moment
    Stage 3 turns on — the outcome review rejected."""
    assert FLOOR not in cov.DEFAULTS
    assert ENFORCE not in cov.DEFAULTS
    assert cov.absolute_floor({}) is None
    assert cov.absolute_floor({"metadata": {}}) is None
    assert cov.absolute_floor(None) is None
    assert cov.absolute_floor(_cfg(**{FLOOR: 0.5})) == 0.5


# ══════════════════════════════════════════════════════════════════════════
# The absolute floor, once armed
# ══════════════════════════════════════════════════════════════════════════

def test_an_armed_floor_blocks_below_it():
    verdict = cov.evaluate(_covered(1, 4), _armed())
    assert verdict["enforced"] is True
    assert verdict["degraded"] is True
    assert "absolute floor" in verdict["reasons"][0]


def test_coverage_exactly_at_the_floor_passes():
    """`<` not `<=`. A desk sitting precisely on its floor is not degraded."""
    assert cov.evaluate(_covered(2, 4), _armed())["degraded"] is False


# ══════════════════════════════════════════════════════════════════════════
# The relative floor: three ELIGIBLE observations
# ══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("n", [0, 1, 2])
def test_relative_gate_stays_unarmed_below_three_observations(n):
    """Cold start. The absolute floor still applies — this pins that the
    RELATIVE one does not."""
    verdict = cov.evaluate(_covered(3, 4), _armed(), history=[0.95] * n)
    assert verdict["rel_floor"] is None
    assert verdict["degraded"] is False, "75% is above the 50% floor"


def test_relative_gate_arms_at_exactly_three_observations():
    verdict = cov.evaluate(_covered(55, 100), _armed(), history=[0.95, 0.95, 0.95])
    assert verdict["observations"] == 3
    assert verdict["rel_floor"] == pytest.approx(0.57)  # 0.60 x 0.95
    # 55% clears the 50% absolute floor, so only the relative gate can be
    # what fails this — the point of the test.
    assert verdict["degraded"] is True, "55% vs a 95% median should fail"
    assert len(verdict["reasons"]) == 1 and "median" in verdict["reasons"][0]


def test_relative_gate_passes_a_normal_run():
    """66% against a 70% median is not a collapse."""
    verdict = cov.evaluate(_covered(66, 100), _armed(), history=[0.70, 0.70, 0.70])
    assert verdict["degraded"] is False


# ══════════════════════════════════════════════════════════════════════════
# C5 — baseline contamination
# ══════════════════════════════════════════════════════════════════════════

def test_observations_below_the_floor_never_enter_the_baseline():
    """The contamination this guards against is not hypothetical: enforcement
    gets switched on precisely because the desk has been running badly, so the
    telemetry-only history is full of exactly the numbers it must now block.

    Those samples would set the first enforced baseline from the outage.
    """
    history = [0.10, 0.12, 0.15, 0.90, 0.92, 0.94]
    assert cov.clean_observations(history, floor=0.50) == [0.90, 0.92, 0.94]

    verdict = cov.evaluate(_covered(55, 100),
                           _armed(**{"sector_coverage_history_window": 6}),
                           history=history)
    assert verdict["observations"] == 3, "sub-floor samples entered the baseline"
    assert verdict["median_classified_pct"] == pytest.approx(0.92)
    assert verdict["degraded"] is True

    # Admitted, the median collapses to ~0.53 -> rel_floor ~0.32, and the
    # same 55% run sails through.
    contaminated = cov.clean_observations(history)
    assert len(contaminated) == 6
    import statistics
    assert statistics.median(contaminated) == pytest.approx(0.525)


def test_sub_floor_filtering_can_leave_too_few_observations_to_arm():
    """Six raw samples, five below the floor: one eligible, so the relative
    gate stays unarmed rather than arming on a single point."""
    verdict = cov.evaluate(_covered(3, 4), _armed(),
                           history=[0.10, 0.11, 0.12, 0.13, 0.14, 0.95])
    assert verdict["observations"] == 1
    assert verdict["rel_floor"] is None
    assert verdict["degraded"] is False


def test_nulls_in_history_are_skipped_not_counted_as_zero():
    """Flag-off runs, `run_discovery=False` runs and aborts all write null."""
    assert cov.clean_observations([None, None, 0.90, None, 0.92, 0.94]) == \
        [0.90, 0.92, 0.94]

    verdict = cov.evaluate(_covered(3, 4),
                           _armed(**{"sector_coverage_history_window": 6}),
                           history=[None, None, 0.90, None, 0.92, 0.94])
    assert verdict["observations"] == 3, "nulls were counted as observations"
    assert verdict["median_classified_pct"] == pytest.approx(0.92)


def test_a_zero_coverage_observation_never_enters_the_baseline():
    """A run that classified nothing is the outage, not a sample of normal."""
    assert cov.clean_observations([0.0, 0.90, 0.92, 0.94]) == [0.90, 0.92, 0.94]


def test_every_baseline_filter_moves_the_median_up_never_down():
    """The safety property behind all three filters: each can only make the
    relative gate stricter, so being wrong errs toward preserving a board."""
    import statistics
    raw = [0.0, 0.05, 0.40, 0.90, 0.92, 0.94]
    kept = cov.clean_observations(raw, floor=0.50)
    assert statistics.median(kept) >= statistics.median(
        [v for v in raw if v is not None])


def test_history_is_truncated_to_the_configured_window():
    verdict = cov.evaluate(_covered(3, 4),
                           _armed(**{"sector_coverage_history_window": 3}),
                           history=[0.55, 0.55, 0.55, 0.95, 0.95, 0.95])
    assert verdict["observations"] == 3
    assert verdict["median_classified_pct"] == pytest.approx(0.95), \
        "the window did not drop the stale low samples"


# ══════════════════════════════════════════════════════════════════════════
# Edge cases
# ══════════════════════════════════════════════════════════════════════════

def test_an_empty_board_is_never_ruled_degraded():
    """Zero candidates is a discovery failure, already covered by the scan
    gates. Ruling here would freeze a desk for a reason this cannot diagnose."""
    verdict = cov.evaluate(cov.measure([], mc.Resolution(), {}),
                           _armed(**{FLOOR: 0.9}), history=[0.95, 0.95, 0.95])
    assert verdict["degraded"] is False
    assert verdict["reasons"] == []


def test_both_gates_can_fire_together_and_are_reported_separately():
    verdict = cov.evaluate(_covered(3, 10), _armed(**{FLOOR: 0.8}),
                           history=[0.95, 0.95, 0.95])
    assert verdict["degraded"] is True
    assert len(verdict["reasons"]) == 2
    assert any("absolute floor" in r for r in verdict["reasons"])
    assert any("median" in r for r in verdict["reasons"])


def test_the_verdict_always_carries_the_same_keys():
    """Consumers (telemetry, the health record) index this dict; a missing key
    on one path is a KeyError in production, on the degraded path, at the worst
    possible moment."""
    expected = {"enforcement_requested", "enforced", "degraded", "reasons",
                "config_error", "abs_floor", "rel_factor", "rel_floor",
                "median_classified_pct", "observations", "min_observations"}
    for config in (_cfg(), _cfg(**{ENFORCE: True}), _armed(),
                   _armed(**{FLOOR: "junk"})):
        assert set(cov.evaluate(_covered(1, 2), config,
                                history=[0.9, 0.9, 0.9])) == expected
