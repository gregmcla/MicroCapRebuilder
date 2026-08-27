#!/usr/bin/env python3
"""Regression tests for /performance: date parsing + portfolio scoping.

Two defects, found 2026-08-26, that together made
`GET /api/{portfolio_id}/performance` return HTTP 500 on EVERY desk in the
fleet:

  1. `PerformanceAttributor.__init__` called
     `pd.to_datetime(transactions_df["date"])` with no format. A desk's
     transactions.csv carries both legacy bare dates ("2026-03-10") and
     timestamps ("2026-03-25T10:20:30"). pandas infers the format from row 0,
     locked onto "%Y-%m-%d", and raised
     `ValueError: unconverted data remains ... "T10:20:30", at position 10`
     at the first timestamped row. max's book crossed that boundary at row
     104 of 632, so the route had been dead since 2026-03-25.

  2. `__init__` called `load_portfolio_state(fetch_prices=False)` with NO
     portfolio_id, so it silently attributed the default desk (max). Fixing
     the date parse alone would have made `/api/quiet-strength/performance`
     return 200 while serving max's numbers — a wrong answer is worse than a
     500. Same portfolio-blind-singleton class as the fleet-halt incident.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import attribution  # noqa: E402


MIXED_DATES = [
    "2026-03-10",           # legacy bare date
    "2026-03-10",
    "2026-03-25T10:20:30",  # everything since
    "2026-08-06T14:28:43",
]


def _fake_state(dates=MIXED_DATES):
    """A state whose transactions carry both date formats."""
    return SimpleNamespace(
        transactions=pd.DataFrame({
            "date": dates,
            "ticker": ["AAA", "BBB", "CCC", "DDD"][: len(dates)],
            "action": ["BUY"] * len(dates),
            "shares": [10] * len(dates),
            "price": [100.0] * len(dates),
        }),
        positions=pd.DataFrame(columns=["ticker", "shares"]),
        snapshots=pd.DataFrame({
            "date": ["2026-08-25", "2026-08-26T16:00:00"],
            "day_pnl": [10.0, 20.0],
            "day_pnl_pct": [0.1, 0.2],
        }),
    )


@pytest.fixture
def captured(monkeypatch):
    """Patch state loading; record the portfolio_id it was asked for."""
    calls = []

    def fake_load(fetch_prices=True, portfolio_id=None, **kwargs):
        calls.append(portfolio_id)
        return _fake_state()

    monkeypatch.setattr(attribution, "load_portfolio_state", fake_load)
    return calls


# ─── ISO8601 date parsing ───────────────────────────────────────────────────

def test_mixed_bare_and_timestamped_dates_parse(captured):
    """The exact shape that 500'd the route on every desk."""
    attributor = attribution.PerformanceAttributor(portfolio_id="some-desk")

    parsed = attributor.transactions_df["date"]
    assert pd.api.types.is_datetime64_any_dtype(parsed), parsed.dtype
    assert parsed.isna().sum() == 0, parsed
    assert parsed.iloc[0].date().isoformat() == "2026-03-10"
    assert parsed.iloc[2].date().isoformat() == "2026-03-25"
    assert parsed.iloc[2].hour == 10


def test_pandas_would_have_raised_without_an_explicit_format():
    """Pin the root cause, so a future 'simplify' can't quietly reintroduce it."""
    with pytest.raises(ValueError, match="unconverted data remains"):
        pd.to_datetime(pd.Series(MIXED_DATES))


def test_snapshots_with_mixed_formats_also_parse(captured):
    attributor = attribution.PerformanceAttributor(portfolio_id="some-desk")
    parsed = attributor.snapshots_df["date"]
    assert pd.api.types.is_datetime64_any_dtype(parsed)
    assert parsed.isna().sum() == 0


def test_unparseable_date_coerces_instead_of_raising(monkeypatch):
    """One junk row must not take the whole route down again."""
    monkeypatch.setattr(
        attribution, "load_portfolio_state",
        lambda **kw: _fake_state(["2026-03-10", "not-a-date",
                                  "2026-03-25T10:20:30", "2026-08-06T14:28:43"]),
    )
    attributor = attribution.PerformanceAttributor(portfolio_id="some-desk")
    parsed = attributor.transactions_df["date"]
    assert parsed.isna().sum() == 1
    assert parsed.notna().sum() == 3


# ─── Portfolio scoping ──────────────────────────────────────────────────────

def test_attributor_loads_the_desk_it_was_given(captured):
    attribution.PerformanceAttributor(portfolio_id="quiet-strength")
    assert captured == ["quiet-strength"], captured


def test_module_level_helper_threads_portfolio_id(captured):
    attribution.get_daily_attribution(portfolio_id="quiet-strength")
    assert captured == ["quiet-strength"], captured


def test_attributor_records_its_desk(captured):
    attributor = attribution.PerformanceAttributor(portfolio_id="trump")
    assert attributor.portfolio_id == "trump"


# ─── Call sites ─────────────────────────────────────────────────────────────

def test_performance_route_passes_its_portfolio_id():
    """The route must not fall back to the default desk.

    Pinned at the source: the fix is one keyword argument, and dropping it
    reintroduces a wrong-answer bug that returns 200 rather than failing.
    """
    src = (Path(__file__).resolve().parents[2]
           / "api" / "routes" / "performance.py").read_text()
    assert "get_daily_attribution(portfolio_id=portfolio_id)" in src, src


def test_generate_report_passes_its_portfolio_id():
    src = (Path(__file__).resolve().parents[1] / "generate_report.py").read_text()
    assert "get_daily_attribution(portfolio_id=" in src, src


def test_no_call_site_invokes_attribution_portfolio_blind():
    """No production caller may use the default-desk fallback."""
    root = Path(__file__).resolve().parents[2]
    offenders = []
    for path in list((root / "scripts").rglob("*.py")) + list((root / "api").rglob("*.py")):
        if path.name in {"attribution.py"} or "tests" in path.parts or "archive" in path.parts:
            continue
        text = path.read_text()
        if "get_daily_attribution()" in text or "PerformanceAttributor()" in text:
            offenders.append(str(path.relative_to(root)))
    assert offenders == [], offenders
