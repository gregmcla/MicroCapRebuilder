#!/usr/bin/env python3
"""Phase 0 (2026-07-10) tests: open-gap guard + shadow-bench pure logic."""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))

from unified_analysis import _open_gap_defer
from shadow_bench import parse_shown_candidates, grade_cohort, summarize

ET = ZoneInfo("America/New_York")


def _et(h, m, weekday_date="2026-07-08"):  # a Wednesday
    y, mo, d = map(int, weekday_date.split("-"))
    return datetime(y, mo, d, h, m, tzinfo=ET)


# ── open-gap guard ─────────────────────────────────────────────────────────────

def test_gap_sell_deferred_in_open_window():
    # KLIC case: -15.7% gap at 09:30
    assert _open_gap_defer(0.843, {}, now_et=_et(9, 30)) is True
    assert _open_gap_defer(0.843, {}, now_et=_et(9, 44)) is True


def test_small_gap_or_late_session_executes():
    assert _open_gap_defer(0.99, {}, now_et=_et(9, 31)) is False   # gap < 3%
    assert _open_gap_defer(0.843, {}, now_et=_et(9, 46)) is False  # window passed
    assert _open_gap_defer(0.70, {}, now_et=_et(11, 52)) is False  # midday
    assert _open_gap_defer(0.843, {}, now_et=_et(8, 45)) is False  # pre-market


def test_guard_config_overrides():
    assert _open_gap_defer(0.843, {"enabled": False}, now_et=_et(9, 31)) is False
    assert _open_gap_defer(0.98, {"gap_pct": 1.0}, now_et=_et(9, 31)) is True
    assert _open_gap_defer(0.843, {"window_minutes": 45}, now_et=_et(10, 10)) is True


def test_guard_skips_weekends():
    sat = datetime(2026, 7, 11, 9, 31, tzinfo=ET)
    assert _open_gap_defer(0.5, {}, now_et=sat) is False


# ── shadow bench: prompt parsing ───────────────────────────────────────────────

PROMPT_SNIPPET = """WATCHLIST CANDIDATES (top 50 by quant score — advisory):
  BHK: score=75/100, $9.06, sector=Financial Services    factors: [price_momentum=47]
  ECPG: score=71/100, $37.50, sector=Financial Services    factors: [price_momentum=83]
  not a candidate line
  V: score=71/100, $339.10, sector=Financial Services    factors: [price_momentum=67]
"""


def test_parse_shown_candidates():
    got = parse_shown_candidates(PROMPT_SNIPPET)
    assert [c["ticker"] for c in got] == ["BHK", "ECPG", "V"]
    assert got[1]["price"] == 37.50


# ── shadow bench: cohort grading with synthetic series ────────────────────────

class _FakeCloses:
    """Duck-typed pandas-Series stand-in: .index (date strings) + .iloc."""
    def __init__(self, pairs):
        self.index = [p[0] for p in pairs]
        self._vals = [p[1] for p in pairs]
        self.iloc = self._vals
    def __len__(self):
        return len(self._vals)


def test_grade_cohort_returns_and_sanity_band():
    series = {
        "GOOD": _FakeCloses([("2026-07-01", 100.0), ("2026-07-02", 101.0),
                              ("2026-07-03", 102.0), ("2026-07-06", 103.0),
                              ("2026-07-07", 104.0), ("2026-07-08", 110.0)]),
        # prompt price wildly off the entry close (the IESC $2.41-vs-$600 class)
        "POISON": _FakeCloses([("2026-07-01", 600.0), ("2026-07-02", 601.0),
                                ("2026-07-03", 602.0), ("2026-07-06", 603.0),
                                ("2026-07-07", 604.0), ("2026-07-08", 610.0)]),
    }
    entries = [{"ticker": "GOOD", "price": 100.0}, {"ticker": "POISON", "price": 2.41}]
    out = grade_cohort(entries, "2026-07-01", 5, series)
    assert out["n"] == 1                      # POISON skipped by sanity band
    assert out["skipped"] == 1
    assert abs(out["avg_return_pct"] - 10.0) < 0.01   # 100 -> 110
    assert out["win_rate"] == 1.0


def test_grade_cohort_too_young_returns_none():
    series = {"X": _FakeCloses([("2026-07-01", 10.0), ("2026-07-02", 10.5)])}
    assert grade_cohort([{"ticker": "X", "price": 10.0}], "2026-07-01", 5, series) is None


def test_summarize_computes_alpha():
    rows = [{"date": "2026-07-01", "horizons": {"5": {
        "spy_pct": 1.0,
        "menu": {"n": 10, "skipped": 0, "avg_return_pct": 2.0, "win_rate": 0.6},
        "proposed": {"n": 2, "skipped": 0, "avg_return_pct": 4.0, "win_rate": 1.0},
        "refused": {"n": 8, "skipped": 0, "avg_return_pct": 1.5, "win_rate": 0.5},
    }}}]
    s = summarize(rows)
    assert s["5"]["menu"]["alpha_vs_spy_pct"] == 1.0
    assert s["5"]["proposed"]["alpha_vs_spy_pct"] == 3.0
    assert s["5"]["refused"]["alpha_vs_spy_pct"] == 0.5
    assert s["20"]["menu"] is None


# ── watchlist fossil guard ─────────────────────────────────────────────────────

def test_fossil_guard_drops_unscanned_tickers(tmp_path):
    """A ticker absent from a HEALTHY scan's output must not ride stale
    ScoreStore rows back onto the watchlist (the CEF-resurrection bug,
    observed live 2026-07-10)."""
    from unittest.mock import MagicMock, patch
    from watchlist_manager import WatchlistManager

    mgr = WatchlistManager.__new__(WatchlistManager)
    mgr.portfolio_id = "test-fossil"
    mgr.max_tickers = 10
    mgr.config = {}
    mgr.discovery_config = {}
    mgr._watchlist_file = tmp_path / "watchlist.jsonl"
    mgr._core_watchlist_file = tmp_path / "core.jsonl"

    fresh = MagicMock(ticker="FRESH", discovery_score=70.0, source="SCORE_ALL",
                      sector="Tech", market_cap_m=500, avg_volume=1e6)
    mock_store = MagicMock()
    mock_store.get_top_by_blended.return_value = [("FOSSIL", 80.0, 0.0), ("FRESH", 70.0, 0.0)]

    with patch("score_store.ScoreStore", return_value=mock_store), \
         patch("stock_discovery.discover_stocks", return_value=[fresh]), \
         patch.object(mgr, "remove_poor_performers", return_value=0), \
         patch.object(mgr, "_load_core_watchlist", return_value=set()), \
         patch.object(mgr, "_backfill_missing_sectors", return_value=0), \
         patch.object(mgr, "_is_bucketed_mode", return_value=True), \
         patch.object(mgr, "enforce_bucket_sizes", return_value=0), \
         patch.object(mgr, "get_active_tickers", return_value=[]), \
         patch("os.environ.get", return_value="true"):
        mgr.update_watchlist(run_discovery=True)

    import json as _json
    active = [_json.loads(l)["ticker"] for l in mgr._watchlist_file.read_text().splitlines() if l.strip()]
    assert "FRESH" in active
    assert "FOSSIL" not in active   # dropped by the fossil guard


def test_fossil_guard_skips_when_scan_failed(tmp_path):
    """Under a failed scan the previous board must survive (scan-health
    resilience) — the guard only fires on healthy discovery output."""
    from unittest.mock import MagicMock, patch
    from watchlist_manager import WatchlistManager

    mgr = WatchlistManager.__new__(WatchlistManager)
    mgr.portfolio_id = "test-fossil2"
    mgr.max_tickers = 10
    mgr.config = {}
    mgr.discovery_config = {}
    mgr._watchlist_file = tmp_path / "watchlist.jsonl"
    mgr._core_watchlist_file = tmp_path / "core.jsonl"

    mock_store = MagicMock()
    mock_store.get_top_by_blended.return_value = [("FOSSIL", 80.0, 0.0)]

    with patch("score_store.ScoreStore", return_value=mock_store), \
         patch("stock_discovery.discover_stocks", side_effect=RuntimeError("yahoo down")), \
         patch.object(mgr, "remove_poor_performers", return_value=0), \
         patch.object(mgr, "_load_core_watchlist", return_value=set()), \
         patch.object(mgr, "_backfill_missing_sectors", return_value=0), \
         patch.object(mgr, "_is_bucketed_mode", return_value=True), \
         patch.object(mgr, "enforce_bucket_sizes", return_value=0), \
         patch.object(mgr, "get_active_tickers", return_value=[]), \
         patch("os.environ.get", return_value="true"):
        mgr.update_watchlist(run_discovery=True)

    import json as _json
    active = [_json.loads(l)["ticker"] for l in mgr._watchlist_file.read_text().splitlines() if l.strip()]
    assert "FOSSIL" in active   # previous board preserved on scan failure


# ── sticky fund blocklist ──────────────────────────────────────────────────────

def test_blocklist_makes_fund_verdicts_sticky(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    import security_type
    security_type._bl_cache = None  # reset process cache for the tmp dir
    from security_type import is_fund_like, record_fund

    # No info this scan (outside the prewarm window) → passes
    assert not is_fund_like("GGT", name="The Gabelli Multimedia Trust Inc.")
    # A later scan HAS info and catches it → recorded
    record_fund("GGT")
    # Next scan without info: still blocked
    assert is_fund_like("GGT", name="The Gabelli Multimedia Trust Inc.")
    assert is_fund_like("GGT")           # even with no name at all
    # Allowlist always wins over the blocklist
    assert not is_fund_like("GGT", allowlist={"GGT"})
    security_type._bl_cache = None       # don't leak tmp state to other tests
