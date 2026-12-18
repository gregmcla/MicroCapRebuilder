"""A neutral 50 from a blank fundamentals category is marked 'no data' for the PM.

score_earnings_growth / score_quality return (50.0, False) when a whole
category has no data. That flag used to stop at score_stock; it now reaches the
candidate dict and the prompt. A single missing sub-stat is NOT a blank category.
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_prompt_render_extraction import GOLDEN, MACRO, golden_inputs  # noqa: E402
from test_scorer_minimal_config import _fake_bars  # noqa: E402
from stock_scorer import StockScorer  # noqa: E402
from unified_analysis import _blank_fundamental_factors  # noqa: E402


def _score(info):
    # Bars are caller-provided; the benchmark fetch is stubbed (no network).
    with patch.object(StockScorer, "_fetch_price_data", return_value=_fake_bars(60)):
        return StockScorer(config={}).score_stock("ANT", info=info, df=_fake_bars(60))


def test_score_stock_flags_blank_categories():
    s = _score(None)
    assert (s.earnings_real, s.quality_real) == (False, False)
    assert (s.earnings_growth_score, s.quality_score) == (50.0, 50.0)
    assert _blank_fundamental_factors(s) == ["earnings_growth_score", "quality_score"]


def test_missing_single_stat_is_still_real_data():
    # ANT-like: returnOnEquity None, but gross margin and debt present.
    s = _score({"returnOnEquity": None, "grossMargins": 0.55, "debtToEquity": 30.0})
    assert s.quality_real is True and s.quality_score == 82.5
    assert s.earnings_real is False
    assert _blank_fundamental_factors(s) == ["earnings_growth_score"]


def test_full_data_name_has_no_blank_factors():
    s = _score({"earningsQuarterlyGrowth": 0.3, "grossMargins": 0.5, "returnOnEquity": 0.2})
    assert (s.earnings_real, s.quality_real) == (True, True)
    assert _blank_fundamental_factors(s) == []


def test_old_score_without_flags_means_real_data():
    assert _blank_fundamental_factors(SimpleNamespace()) == []


def _cards(extra_first=None, full=False):
    inputs = golden_inputs()
    if extra_first:
        inputs["scored_candidates"][0].update(extra_first)
    inputs["full_watchlist"] = full
    from ai_allocator import _build_allocation_prompt
    with patch("ai_allocator.get_macro_context", return_value=MACRO):
        return _build_allocation_prompt(**inputs)[0]


def test_detailed_card_marks_blank_names_only():
    base, marked = _cards(), _cards({"no_data_factors": ["earnings_growth_score", "quality_score"]})
    mark = ("    NO DATA: earnings_growth_score and quality_score "
            "(the 50 shown is blank, not a rating)")
    assert mark in marked and "NO DATA" not in base
    assert marked.replace(mark, "") == base  # nothing else moved; EFGH untouched


def test_single_blank_factor_names_just_that_one():
    p = _cards({"no_data_factors": ["quality_score"]})
    assert "NO DATA: quality_score (the 50 shown is blank, not a rating)" in p


def test_compact_full_watchlist_card_marks_blank_names():
    base, marked = _cards(full=True), _cards({"no_data_factors": ["quality_score"]}, full=True)
    assert "NO DATA" not in base
    assert "| factor_coverage=6/6 | NO DATA: quality_score (the 50 shown is blank, not a rating) | typed_facts=" in marked


def test_golden_prompt_has_no_mark():
    assert "NO DATA" not in GOLDEN.read_text()
