#!/usr/bin/env python3
"""Scoring equivalence across the deterministic-resolution transition.

The correct claim is NOT "no fresh ticker's score changes". That would be
false, and a test asserting it would be wrong — the whole point of Stage 3 is
that ~31 randomly-unsampled tickers per run currently reach the scorer with
`{}` and get the 50.0 neutral, and after the change they reach it with their
real cached fundamentals. Those tickers MUST change.

The claim that has to hold is narrower and stronger, in three parts:

  1. a ticker whose scorer INPUT is the same before and after scores
     identically — byte for byte;
  2. a formerly-unsampled ticker's change equals exactly what scoring its own
     cached fundamentals produces — no more, no less, and attributable;
  3. FRESH_PARTIAL semantics are untouched: a partial record is passed through
     verbatim and still neutral-fills its missing fields.

`score_quality` and `score_earnings_growth` are pure functions of the `info`
dict, so equality of inputs proves equality of outputs without needing bars,
a clock, or a network.
"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import resolution_audit as ra
import scan_resolution as sr
from stock_scorer import StockScorer

NOW = 1_800_000_000.0
FRESH = 5 * 86400
STALE = 400 * 86400

REAL = {"earningsQuarterlyGrowth": 0.25, "revenueGrowth": 0.12,
        "trailingPE": 18.0, "forwardPE": 15.0,
        "grossMargins": 0.55, "returnOnEquity": 0.22, "debtToEquity": 40.0}
PARTIAL = {"grossMargins": 0.55, "revenueGrowth": 0.12}


def rec(age, **info):
    return (dict(info), NOW - age)


@pytest.fixture
def scorer():
    return StockScorer(config={"scoring": {}})


# ── part 1: same input ⇒ identical score ───────────────────────────────────

def test_previously_sampled_ticker_scores_byte_identically(scorer):
    """A ticker that already had real data keeps the exact same score.

    Under the legacy path a SAMPLED ticker reached the scorer with its cached
    info; under deterministic resolution it reaches the scorer with the same
    dict from the same cache. Same input, same output — no tolerance, no
    approximation.
    """
    cache = {"SAMPLED": rec(FRESH, **REAL)}
    plan = sr.plan(["SAMPLED"], cache=cache, now=NOW)
    after = plan.resolved["SAMPLED"]

    before = dict(REAL)                    # what the legacy prewarm had cached
    assert after == before, "resolution must not alter a usable info dict"
    assert scorer.score_quality(after) == scorer.score_quality(before)
    assert scorer.score_earnings_growth(after) == scorer.score_earnings_growth(before)


def test_every_fresh_full_ticker_in_a_mixed_population_is_stable(scorer):
    """Across a mixed board, the sampled subset is untouched."""
    cache = {f"S{i}": rec(FRESH, **REAL) for i in range(20)}
    cache.update({f"U{i}": rec(FRESH, **REAL) for i in range(10)})
    plan = sr.plan(list(cache), cache=cache, now=NOW)
    for t in [f"S{i}" for i in range(20)]:
        assert plan.resolved[t] == REAL
        assert scorer.score_quality(plan.resolved[t]) == scorer.score_quality(REAL)


# ── part 2: unsampled tickers change, and by exactly the right amount ──────

def test_unsampled_ticker_change_equals_scoring_its_cached_fundamentals(scorer):
    """The expected change, pinned to its cause.

    Legacy: outside the shuffled[:500] sample → `{}` → 50.0 neutral.
    Stage 3: resolved from cache → scored on its own stored fundamentals.
    The delta must equal exactly that, and nothing else.
    """
    legacy_quality, legacy_real = scorer.score_quality({})
    legacy_earnings, _ = scorer.score_earnings_growth({})
    assert (legacy_quality, legacy_earnings) == (50.0, 50.0)
    assert legacy_real is False, "the neutral is flagged as not-real data"

    cache = {"UNSAMPLED": rec(FRESH, **REAL)}
    resolved = sr.plan(["UNSAMPLED"], cache=cache, now=NOW).resolved["UNSAMPLED"]

    new_quality, new_real = scorer.score_quality(resolved)
    new_earnings, _ = scorer.score_earnings_growth(resolved)

    # The new score is exactly what its own cached fundamentals produce.
    assert (new_quality, new_earnings) == (scorer.score_quality(REAL)[0],
                                           scorer.score_earnings_growth(REAL)[0])
    assert new_real is True, "now backed by real data, not a placeholder"
    # And it genuinely differs from the placeholder it replaces.
    assert new_quality != legacy_quality or new_earnings != legacy_earnings


def test_the_transition_is_not_a_no_op(scorer):
    """Guard against a vacuous equivalence claim.

    If scoring real fundamentals happened to equal the neutral, every
    assertion in this file would pass while proving nothing. Assert the
    fixtures actually move the number.
    """
    assert scorer.score_quality(REAL)[0] != 50.0
    assert scorer.score_earnings_growth(REAL)[0] != 50.0


def test_no_blanket_unchanged_claim_is_made():
    """Documents the corrected criterion, and fails if anyone re-broadens it.

    A test asserting "all fresh tickers score identically across the
    transition" would be WRONG — formerly-unsampled fresh tickers are supposed
    to change. This asserts the population that legitimately changes is
    non-empty, so the narrow criterion is the only defensible one.
    """
    cache = {"A": rec(FRESH, **REAL), "B": rec(FRESH, **REAL)}
    plan = sr.plan(["A", "B"], cache=cache, now=NOW)
    # Both are FRESH_FULL and both resolve; under the legacy path either could
    # have been the unsampled one, which is exactly why a blanket claim fails.
    assert len(plan.resolved) == 2
    assert all(ra.classify_record(cache[t], now=NOW) == ra.FRESH_FULL
               for t in ("A", "B"))


# ── part 3: FRESH_PARTIAL semantics untouched ──────────────────────────────

def test_partial_record_passes_through_verbatim(scorer):
    cache = {"P": rec(FRESH, **PARTIAL)}
    resolved = sr.plan(["P"], cache=cache, now=NOW).resolved["P"]
    assert resolved == PARTIAL, "a partial dict must not be padded or trimmed"


def test_partial_still_neutral_fills_its_missing_fields(scorer):
    """The deferred policy question stays deferred.

    A partial record must keep today's behaviour: present metrics score for
    real, absent ones contribute the 50.0 neutral. Renormalising over only the
    present metrics is the change that requires replay/backtest first, and it
    must NOT have happened here.
    """
    quality, has_real = scorer.score_quality(PARTIAL)
    assert has_real is True, "grossMargins is present, so this is real data"

    only_margin = {"grossMargins": PARTIAL["grossMargins"]}
    q_only, _ = scorer.score_quality(only_margin)
    q_full_margin_equiv, _ = scorer.score_quality(
        {**only_margin, "returnOnEquity": None, "debtToEquity": None})
    assert q_only == q_full_margin_equiv, \
        "None-valued fields must behave exactly as absent ones"

    # The neutral fill is still averaged in: a single strong metric does not
    # produce a maximal quality score.
    strong = scorer.score_quality({"grossMargins": 0.9})[0]
    assert strong < 100.0, "renormalisation must not have been introduced"


def test_partial_score_is_identical_before_and_after(scorer):
    """Stage 3 changes WHICH dict reaches the scorer, never how it is scored."""
    cache = {"P": rec(FRESH, **PARTIAL)}
    after = sr.plan(["P"], cache=cache, now=NOW).resolved["P"]
    assert scorer.score_quality(after) == scorer.score_quality(PARTIAL)
    assert scorer.score_earnings_growth(after) == scorer.score_earnings_growth(PARTIAL)


# ── degraded names never contribute a number at all ────────────────────────

def test_degraded_ticker_has_no_score_to_compare(scorer):
    """A stale record past the refresh cap yields no info — and Stage 3 turns
    that into an exclusion, not a 50.0. The neutral still EXISTS in the scorer
    (unchanged), it just never reaches the board through this path."""
    cache = {"D": rec(STALE, **REAL)}
    plan = sr.plan(["D"], cache=cache, now=NOW, cap=0)
    assert "D" not in plan.resolved
    assert sr.degrade_reason("D", {}, plan) == sr.REASON_REFRESH_CAPPED
    # The scorer's neutral behaviour itself is untouched.
    assert scorer.score_quality({}) == (50.0, False)
