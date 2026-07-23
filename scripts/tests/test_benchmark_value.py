#!/usr/bin/env python3
"""benchmark_value must be the configured index or nothing at all.

Root cause (2026-07-23): `fetch_benchmark_value` called raw `yf.download`,
bypassing `cached_download`'s mismatched-ticker guard, so yfinance's habit of
handing back a previously-downloaded frame wrote POSITION PRICES into the
benchmark column — verified exact matches on max (HCI@179.28, UNF@263.94,
TS@53.80, KOP@43.09). It also silently fell back to an ETF at a different
scale (^GSPC 7407 vs SPY 738), mixing two instruments in one unlabelled series.
21-50% of rows were corrupt on every desk.
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_state as ps


def _frame(value: float, ticker: str = "^GSPC"):
    return pd.DataFrame(
        {"Close": [value]},
        index=pd.to_datetime(["2026-07-23"]),
    ).rename(columns={"Close": "Close"}).assign(_t=ticker).drop(columns=["_t"])


CFG = {"benchmark_symbol": "^GSPC", "fallback_benchmark": "SPY"}


def test_returns_the_index_level_on_a_clean_fetch():
    with patch.object(ps, "cached_download", return_value=_frame(7407.46)):
        assert ps.fetch_benchmark_value(CFG) == 7407.46


def test_empty_frame_returns_none_not_a_guess():
    with patch.object(ps, "cached_download", return_value=pd.DataFrame()):
        assert ps.fetch_benchmark_value(CFG) is None


def test_never_substitutes_the_fallback_etf_scale():
    # SPY (~738) must never land in a ^GSPC (~7407) series. A failed primary
    # fetch yields None so the row is written blank.
    with patch.object(ps, "cached_download", return_value=pd.DataFrame()):
        assert ps.fetch_benchmark_value(CFG) is None


def test_rejects_a_value_far_from_the_last_known_good():
    # A position price (HCI @ 179.28) offered against a ~7400 index.
    with patch.object(ps, "cached_download", return_value=_frame(179.28)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) is None


def test_accepts_a_normal_daily_move_against_last_good():
    with patch.object(ps, "cached_download", return_value=_frame(7391.23)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) == 7391.23


def test_accepts_a_large_but_plausible_move():
    # -8% is a crash day, not a data error — must still be recorded.
    with patch.object(ps, "cached_download", return_value=_frame(6884.58)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) == 6884.58


def test_no_last_good_still_rejects_absurd_scale():
    # First-ever row: nothing to compare against, but an index quoted at 32.74
    # is not an index. The floor is a static plausibility band per symbol class.
    with patch.object(ps, "cached_download", return_value=_frame(32.74)):
        assert ps.fetch_benchmark_value(CFG, last_good=None) is None


def test_nan_is_rejected():
    """NaN comparisons are ALL False, so a NaN sails through every threshold —
    and `save_snapshot` writes on truthiness, where NaN is True. This is how
    blank/garbage cells got written in the first place."""
    with patch.object(ps, "cached_download", return_value=_frame(float("nan"))):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) is None
        assert ps.fetch_benchmark_value(CFG, last_good=None) is None


def test_nan_is_truthy_the_footgun_this_guards():
    # Documents why the guard is needed at all.
    assert bool(float("nan")) is True
    assert (float("nan") < 1000.0) is False


def test_repair_treats_nan_cell_as_corrupt():
    from repair_benchmark_history import disagrees_with_reference, is_implausible
    nan = float("nan")
    assert is_implausible(nan, "^GSPC")
    assert disagrees_with_reference(nan, 7407.46)


def test_fetch_exception_returns_none():
    with patch.object(ps, "cached_download", side_effect=RuntimeError("throttled")):
        assert ps.fetch_benchmark_value(CFG) is None


def test_uses_cached_download_not_raw_yf_download():
    """CLAUDE.md: never call yf.download directly — cached_download carries the
    mismatched-ticker guard that this bug needed.

    Checked on the AST, not the text: the docstring legitimately *names*
    yf.download while explaining the bug, so a substring search would fail on
    its own explanation.
    """
    import ast

    src = (Path(__file__).resolve().parent.parent / "portfolio_state.py").read_text()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "fetch_benchmark_value")
    called = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                base = f.value
                called.add(f"{getattr(base, 'id', '')}.{f.attr}")
            elif isinstance(f, ast.Name):
                called.add(f.id)
    assert "yf.download" not in called, f"raw yf.download is back: {called}"
    assert "cached_download" in called


# ── the repair tool ───────────────────────────────────────────────────────────

def test_is_implausible_flags_position_prices_and_passes_index_levels():
    from repair_benchmark_history import is_implausible
    assert is_implausible(179.28, "^GSPC")      # HCI's price
    assert is_implausible(247.64, "^RUT")       # IWM-scale, not ^RUT
    assert is_implausible(32.74, "^GSPC")
    assert not is_implausible(7391.23, "^GSPC")
    assert not is_implausible(2931.90, "^RUT")
    assert not is_implausible(3757.39, "^MID")


def test_is_implausible_handles_blank_and_garbage():
    from repair_benchmark_history import is_implausible
    assert is_implausible(None, "^GSPC")
    assert is_implausible("", "^GSPC")
    assert is_implausible("abc", "^GSPC")


def test_scale_floor_alone_misses_a_wrong_INDEX():
    """The floor catches stock prices but not another index at similar scale —
    this is the class the first repair pass missed (^RUT 2931 in a ^GSPC series,
    ^GSPC 7483 in a ^MID series)."""
    from repair_benchmark_history import is_implausible
    assert not is_implausible(2931.90, "^GSPC")   # passes the floor...
    assert not is_implausible(7483.24, "^MID")


def test_reference_comparison_catches_the_wrong_index():
    from repair_benchmark_history import disagrees_with_reference
    assert disagrees_with_reference(2931.90, 7407.46)    # ^RUT in a ^GSPC row
    assert disagrees_with_reference(7483.24, 3757.39)    # ^GSPC in a ^MID row
    assert disagrees_with_reference(29298.0, 2931.90)    # 10x artifact
    assert disagrees_with_reference(179.28, 7407.46)     # stock price


def test_reference_comparison_tolerates_rounding_and_stale_session():
    from repair_benchmark_history import disagrees_with_reference
    assert not disagrees_with_reference(7407.46, 7407.46)
    assert not disagrees_with_reference(7401.00, 7407.46)   # within 2%


def test_reference_comparison_leaves_cells_alone_without_a_reference():
    from repair_benchmark_history import disagrees_with_reference
    assert not disagrees_with_reference(7407.46, None)
    assert not disagrees_with_reference(7407.46, 0)
