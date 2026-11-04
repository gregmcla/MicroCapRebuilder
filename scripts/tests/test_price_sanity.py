#!/usr/bin/env python3
"""The price sanity rules: each keeps the threshold and the form it had."""

import pytest

import price_sanity as ps


NAN = float("nan")


@pytest.mark.parametrize("ratio, bad", [
    (0.4999, True), (0.5, False), (1.0, False), (2.0, False), (2.0001, True),
    (NAN, False),  # the old `ratio > 2.0 or ratio < 0.5` lets NaN through
])
def test_daily_bad_tick_band(ratio, bad):
    assert ps.daily_close_is_bad_tick(ratio) is bad


@pytest.mark.parametrize("ratio, out", [
    (0.6999, True), (0.70, False), (1.0, False), (1.30, False), (1.3001, True),
    (NAN, False),  # same form as the daily filter
])
def test_fill_move_band(ratio, out):
    assert ps.fill_move_out_of_band(ratio) is out


@pytest.mark.parametrize("ratio, below", [(0.6999, True), (0.70, False), (1.5, False), (NAN, False)])
def test_fill_move_floor(ratio, below):
    assert ps.fill_move_below_band(ratio) is below


@pytest.mark.parametrize("ratio, agree", [
    (0.8499, False), (0.85, True), (1.0, True), (1.15, True), (1.1501, False),
    (NAN, False),  # the old `0.85 <= ratio <= 1.15` reads NaN as disagreement
])
def test_mark_cross_source_band(ratio, agree):
    assert ps.mark_sources_agree(ratio) is agree


@pytest.mark.parametrize("public, yahoo, agree", [
    (100.0, 100.0, True), (102.0, 100.0, True), (98.0, 100.0, True),
    (102.01, 100.0, False), (97.99, 100.0, False),
])
def test_fill_cross_source_tolerance(public, yahoo, agree):
    assert ps.fill_sources_agree(public, yahoo) is agree


@pytest.mark.parametrize("public, yahoo", [
    (107.1, 105.0), (49.0, 50.0), (51.0, 50.0), (10.2, 10.0), (9.8, 10.0),
    (33.66, 33.0), (1.02, 1.0), (0.98, 1.0), (299.88, 294.0), (4.08, 4.0),
])
def test_fill_tolerance_is_the_exact_formula_the_callers_had(public, yahoo):
    # abs(a - b) / b and a ratio band differ at the edge in floating point, so
    # the rule keeps the callers' expression rather than a tidier one.
    assert ps.fill_sources_agree(public, yahoo) is (abs(public - yahoo) / yahoo <= 0.02)
    assert ps.fill_source_disagreement(public, yahoo) == abs(public - yahoo) / yahoo


def test_the_four_thresholds_are_not_unified():
    assert (ps.DAILY_BAD_TICK_BAND.low, ps.DAILY_BAD_TICK_BAND.high) == (0.5, 2.0)
    assert (ps.FILL_MOVE_BAND.low, ps.FILL_MOVE_BAND.high) == (0.70, 1.30)
    assert (ps.MARK_CROSS_SOURCE_BAND.low, ps.MARK_CROSS_SOURCE_BAND.high) == (0.85, 1.15)
    assert ps.FILL_CROSS_SOURCE_TOLERANCE == 0.02


def test_benchmark_limits_are_the_values_the_state_loader_had():
    assert ps.MIN_PLAUSIBLE_INDEX_LEVEL == 1000.0
    assert ps.MAX_PLAUSIBLE_INDEX_DAILY_MOVE == 0.25


def test_module_has_no_project_imports():
    # The fetch layer, state loader and execution all import this; a project
    # import here is how an import cycle would start.
    import ast
    from pathlib import Path

    tree = ast.parse(Path(ps.__file__).read_text())
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add(node.module.split(".")[0])
    assert roots <= {"math", "dataclasses"}
