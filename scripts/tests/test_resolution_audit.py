#!/usr/bin/env python3
"""Stage 0 + Stage 1 — classification vocabulary and the name screen.

Stage 0 must be pure measurement: it names what state a record is in and
changes nothing. Stage 1 corrects a string bug that silently excluded real
companies fleet-wide, and must stay byte-identical to today until a desk opts
in.
"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import metadata_cache as mc
import name_screen
import resolution_audit as ra

FRESH = 5 * 86400
STALE = 400 * 86400
ALL7 = {f: 1.0 for f in ra.SCORER_FIELDS}


def rec(age, **info):
    return (dict(info), time.time() - age)


# ── Stage 0: classification ────────────────────────────────────────────────

def test_every_class_is_reachable():
    """Each class must be produced by a real record shape, not just declared."""
    cases = {
        ra.FRESH_FULL: rec(FRESH, sector="Tech", **ALL7),
        ra.FRESH_PARTIAL: rec(FRESH, sector="Tech", grossMargins=0.5),
        ra.FRESH_SECTOR_ONLY: rec(FRESH, sector="Tech"),
        ra.FRESH_EMPTY: rec(FRESH),
        ra.STALE: rec(STALE, sector="Tech", **ALL7),
    }
    for expected, record in cases.items():
        assert ra.classify_record(record) == expected, expected
    assert ra.classify_record(None) == ra.ABSENT
    assert ra.classify_record(("not-a-tuple-pair",)) == ra.MALFORMED
    assert set(cases) | {ra.ABSENT, ra.MALFORMED} == set(ra.CLASSES)


def test_stale_verdict_ignores_completeness():
    """A stale record is STALE whether or not it carries every field.

    Folding completeness into the freshness verdict would smuggle the deferred
    per-field-TTL policy into what is supposed to be a measurement.
    """
    assert ra.classify_record(rec(STALE, sector="T", **ALL7)) == ra.STALE
    assert ra.classify_record(rec(STALE, sector="T")) == ra.STALE


def test_scorer_fields_match_what_stock_scorer_actually_reads():
    """Guard against drift between this list and the real scorer.

    A comment would rot silently; this reads `stock_scorer.py` and asserts the
    canonical list still matches, so adding a factor input to the scorer
    without updating the audit fails loudly here.
    """
    src = (Path(__file__).resolve().parent.parent / "stock_scorer.py").read_text()
    found = set(re.findall(r'info\.get\("([A-Za-z]+)"\)', src))
    scorer_inputs = {f for f in found
                     if f not in {"sector", "marketCap", "longName", "shortName",
                                  "quoteType", "longBusinessSummary"}}
    assert scorer_inputs == set(ra.SCORER_FIELDS), (
        f"drift: scorer reads {sorted(scorer_inputs)}, "
        f"audit declares {sorted(ra.SCORER_FIELDS)}")


def test_usable_means_the_scorer_sees_real_data():
    assert ra.has_usable_fundamentals({"grossMargins": 0.4}) is True
    assert ra.has_usable_fundamentals({"sector": "Tech"}) is False
    assert ra.has_usable_fundamentals({}) is False
    assert ra.has_usable_fundamentals(None) is False


def test_usable_pct_is_none_for_empty_population():
    """None ('nothing to measure') must not collapse into 0.0 ('nothing usable')."""
    empty = ra.classify_many([], cache={})
    assert empty.usable_pct is None
    assert empty.to_dict()["usable_pct"] is None
    real = ra.classify_many(["A"], cache={"A": rec(FRESH, **ALL7)})
    assert real.usable_pct == 1.0


def test_classify_many_counts_and_reconciles():
    cache = {"A": rec(FRESH, sector="T", **ALL7),
             "B": rec(FRESH, sector="T", grossMargins=0.5),
             "C": rec(STALE, sector="T", **ALL7)}
    audit = ra.classify_many(["A", "B", "C", "MISSING"], cache=cache)
    assert audit.total == 4
    assert sum(audit.counts.values()) == audit.total     # every ticker classified once
    assert audit.counts[ra.FRESH_FULL] == 1
    assert audit.counts[ra.ABSENT] == 1
    assert audit.usable == 2                              # FULL + PARTIAL
    assert audit.tickers_in(ra.ABSENT) == ["MISSING"]


def test_classify_many_normalises_and_skips_blanks():
    cache = {"AAA": rec(FRESH, **ALL7)}
    audit = ra.classify_many([" aaa ", "", "   "], cache=cache)
    assert audit.total == 1
    assert audit.per_ticker == {"AAA": ra.FRESH_FULL}


def test_age_percentiles_and_absent_records():
    now = time.time()
    cache = {"A": ({}, now - 1 * 86400), "B": ({}, now - 10 * 86400),
             "C": ({}, now - 100 * 86400)}
    audit = ra.classify_many(["A", "B", "C", "GONE"], cache=cache, now=now)
    ages = audit.age_percentiles()
    assert ages["median"] == pytest.approx(10.0, abs=0.05)
    assert ages["max"] == pytest.approx(100.0, abs=0.05)
    assert len(audit.ages) == 3, "an absent record must not contribute an age"


def test_audit_never_writes(tmp_path, monkeypatch):
    """Stage 0 is measurement. It must not create or touch a single file."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    before = sorted(p.name for p in tmp_path.rglob("*"))
    ra.classify_many(["A", "B"], cache={"A": rec(FRESH, **ALL7)})
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


# ── Stage 1: the name screen ───────────────────────────────────────────────

def test_legacy_match_reproduces_the_bug_verbatim():
    """The flag-off path must keep today's behaviour, false positives included.

    If this ever starts passing "GE Aerospace", the flag-off equivalence claim
    is broken and the fleet changed without anyone opting in.
    """
    assert name_screen.legacy_substring_match("GE Aerospace") is True
    assert name_screen.legacy_substring_match("Rackspace Technology, Inc.") is True
    assert name_screen.legacy_substring_match("Churchill Capital Acquisition") is True


@pytest.mark.parametrize("name", [
    "GE Aerospace", "Howmet Aerospace Inc.", "Park Aerospace Corp.",
    "Vertical Aerospace Ltd.", "Firefly Aerospace Inc.", "XTI Aerospace, Inc.",
    "Centerspace", "Geospace Technologies Corporation",
    "Rackspace Technology, Inc.", "Talkspace, Inc.",
])
def test_word_boundary_rescues_real_companies(name):
    assert name_screen.word_boundary_match(name) is False, name
    assert name_screen.legacy_substring_match(name) is True, "should be a live bug today"


@pytest.mark.parametrize("name", [
    "Churchill Capital Acquisition Corp", "Ajax Acquisitions Ltd",
    "SPAC Holdings", "Some Blank Check Company", "spac", "SPAC",
])
def test_word_boundary_still_rejects_genuine_shells(name):
    assert name_screen.word_boundary_match(name) is True, name


def test_flag_defaults_off_and_coerces_strictly():
    assert name_screen.word_boundary_enabled(None) is False
    assert name_screen.word_boundary_enabled({}) is False
    assert name_screen.word_boundary_enabled(
        {"discovery": {"filters": {}}}) is False
    assert name_screen.word_boundary_enabled(
        {"discovery": {"filters": {"word_boundary_name_match": "false"}}}) is False
    assert name_screen.word_boundary_enabled(
        {"discovery": {"filters": {"word_boundary_name_match": True}}}) is True


def test_dispatch_defaults_to_legacy():
    """`is_blank_check_name` with no flag == today's rule, exactly."""
    for name in ("GE Aerospace", "Churchill Acquisition", "Apple Inc."):
        assert (name_screen.is_blank_check_name(name)
                == name_screen.legacy_substring_match(name)), name


#: Desks where the Stage-1/Stage-3 sector-resolution rollout is INTENTIONALLY
#: active (canaried on maxfork 2026-07-29, then rolled out fleet-wide). `max`
#: and `max2` joined last: their first activation swung their boards 359->500
#: and 390->500, past their own 25% health limit, and they were held back until
#: that was confirmed to be the intended correction of the legacy random-500
#: sampling decay rather than a defect.
#:
#: Mirrored in test_scan_resolution.py, test_coverage_capture.py,
#: test_metadata_hydration_stage3.py and test_flag_off_equivalence.py. A desk
#: added to the configs but not to these rosters fails loudly — that is the
#: tripwire, and it is the whole reason the roster is pinned rather than
#: derived from the configs it is supposed to be policing.
STAGE_ACTIVATED = frozenset({
    "maxfork", "asymmetric-catalyst-hunters", "unloved-microcap-cash-cows",
    "quiet-strength", "consensus-lag", "max", "max2",
})


def test_word_boundary_flag_is_on_only_where_intended():
    """Stage 1 is active on the approved desks and nowhere else.

    The original premise — "Stage 1 ships dormant" — expired when the rollout
    was approved. What still needs policing is the OPPOSITE error: a desk
    picking the flag up without anybody deciding it should. So this asserts
    both directions, on a frozen roster rather than the repository's `data/`
    desks: that tree is a stale development copy (the live roster is on the
    server), so reading it failed on desks the server no longer has and could
    not run in CI. The roster pins the approved state plus one unapproved desk
    and one rogue desk that must be caught.
    """
    def cfg_with(enabled: bool) -> dict:
        filters = {"word_boundary_name_match": True} if enabled else {}
        return {"ai_driven": True, "discovery": {"filters": filters}}

    def violations(roster: dict) -> list[str]:
        return [
            desk for desk, cfg in roster.items()
            if name_screen.word_boundary_enabled(cfg) is not (desk in STAGE_ACTIVATED)
        ]

    roster = {desk: cfg_with(True) for desk in STAGE_ACTIVATED}
    roster["fixture-unapproved"] = cfg_with(False)
    assert violations(roster) == []

    approved = sorted(STAGE_ACTIVATED)[0]
    rogue = {**roster, "fixture-rogue": cfg_with(True), approved: cfg_with(False)}
    assert sorted(violations(rogue)) == sorted([approved, "fixture-rogue"])
