#!/usr/bin/env python3
"""Phase 0 (2026-07-10) tests: open-gap guard + shadow-bench pure logic."""
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))

import shadow_bench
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
        "unbought": {"n": 8, "skipped": 0, "avg_return_pct": 1.5, "win_rate": 0.5},
    }}}]
    s = summarize(rows)
    assert s["5"]["menu"]["alpha_vs_spy_pct"] == 1.0
    assert s["5"]["proposed"]["alpha_vs_spy_pct"] == 3.0
    assert s["5"]["unbought"]["alpha_vs_spy_pct"] == 0.5
    assert "refused" not in s["5"]          # renamed: no longer conflated with discipline
    assert s["20"]["menu"] is None


# ── shadow bench: merge-forward (data-loss guard, 2026-07-21) ──────────────────

def _row(date, *, menu_n, prop_n=None, unbought_n=None, spy=1.0, key="unbought"):
    """One graded row at the 5d horizon (helper for merge tests)."""
    def cell(n, avg):
        return None if n is None else {"n": n, "skipped": 0, "avg_return_pct": avg, "win_rate": 0.5}
    hz = {"spy_pct": spy, "menu": cell(menu_n, 2.0),
          "proposed": cell(prop_n, 4.0), key: cell(unbought_n, 1.5)}
    return {"date": date, "horizons": {"5": hz}}


def test_merge_forward_restores_vanished_horizon_and_migrates_legacy_key():
    # Prior graded the board; the new (cold-cache) run lost the whole horizon.
    prior = [_row("2026-07-01", menu_n=3, prop_n=1, unbought_n=2, key="refused")]  # legacy key
    new = [{"date": "2026-07-01", "horizons": {}}]                                 # blank
    merged = shadow_bench._merge_forward(new, prior)
    h = merged[0]["horizons"]["5"]
    assert h["menu"]["n"] == 3
    assert h["unbought"]["n"] == 2          # legacy 'refused' migrated to 'unbought'
    assert "refused" not in h


def test_merge_forward_keeps_more_complete_cell():
    # New run graded fewer names (partial coldness); prior is more complete.
    prior = [_row("2026-07-01", menu_n=3, prop_n=1, unbought_n=2)]
    new = [_row("2026-07-01", menu_n=1, prop_n=None, unbought_n=None)]
    merged = shadow_bench._merge_forward(new, prior)
    h = merged[0]["horizons"]["5"]
    assert h["menu"]["n"] == 3               # larger-n prior cell wins
    assert h["unbought"]["n"] == 2           # None-now restored from prior


def test_merge_forward_prefers_newly_matured_cell():
    # New run is MORE mature (more names graded) — keep it, don't regress to prior.
    prior = [_row("2026-07-01", menu_n=3)]
    new = [_row("2026-07-01", menu_n=5)]
    merged = shadow_bench._merge_forward(new, prior)
    assert merged[0]["horizons"]["5"]["menu"]["n"] == 5


def test_merge_forward_does_not_resurrect_aged_out_decisions():
    # A prior decision no longer in the new window must not reappear.
    prior = [_row("2026-06-01", menu_n=3)]
    new = [_row("2026-07-01", menu_n=2)]
    merged = shadow_bench._merge_forward(new, prior)
    assert [r["date"] for r in merged] == ["2026-07-01"]


# ── shadow bench: run_bench cold-cache guard (the 2026-07-21 clobber) ──────────

def _seed_decision(data_dir, pid, date, candidates, buys):
    """Write one full-mode decision trace the bench can harvest.
    candidates: [(ticker, price)]; buys: [ticker]."""
    ddir = Path(data_dir) / "portfolios" / pid / "decisions"
    ddir.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(f"  {t}: score=70/100, ${p:.2f}, sector=Test    factors: [price_momentum=80]"
                      for t, p in candidates)
    trace = {
        "trace_id": f"{pid}_{date}", "analyze_mode": "full",
        "started_at": f"{date}T10:00:00",
        "steps": [
            {"step_name": "ai_allocator_prompt",
             "prompt_text": "WATCHLIST CANDIDATES (top 50):\n" + lines + "\n"},
            {"step_name": "ai_allocator_parse",
             "parsed_buys": [{"ticker": t, "price": dict(candidates)[t]} for t in buys]},
        ],
    }
    (ddir / f"{date}_full.json").write_text(json.dumps(trace))


def _fake_series(pairs):
    """Build a _FakeCloses covering `pairs` (list of (date, close))."""
    return _FakeCloses(pairs)


def test_run_bench_blind_run_does_not_clobber_prior(tmp_path, monkeypatch):
    """The exact 2026-07-21 incident: a cold-cache run (no SPY bars) must NOT
    overwrite the last good report with blank horizons."""
    import json as _json
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pid = "bench-guard"
    cands = [("AAA", 100.0), ("BBB", 50.0), ("CCC", 25.0)]
    _seed_decision(tmp_path, pid, "2026-07-01", cands, buys=["AAA"])

    bars = [("2026-07-01", 100.0), ("2026-07-02", 101.0), ("2026-07-03", 102.0),
            ("2026-07-06", 103.0), ("2026-07-07", 104.0), ("2026-07-08", 110.0)]
    warm = {"SPY": _fake_series([(d, 400.0 + i) for i, (d, _) in enumerate(bars)]),
            "AAA": _fake_series(bars),
            "BBB": _fake_series([(d, 50.0 + i) for i, (d, _) in enumerate(bars)]),
            "CCC": _fake_series([(d, 25.0 + i) for i, (d, _) in enumerate(bars)])}

    # Warm run: grades and writes.
    monkeypatch.setattr(shadow_bench, "_close_series", lambda t: warm.get(t))
    rep = shadow_bench.run_bench(pid, lookback_days=36500)
    assert rep["summary"]["5"]["unbought"] is not None
    out = tmp_path / "portfolios" / pid / "shadow_bench.json"
    good = out.read_text()
    assert '"unbought"' in good

    # Cold run: every series None (the clobber condition).
    monkeypatch.setattr(shadow_bench, "_close_series", lambda t: None)
    rep2 = shadow_bench.run_bench(pid, lookback_days=36500)
    assert rep2.get("stale") is True
    assert rep2.get("write_skipped_reason") == "benchmark_unavailable"
    # File on disk is byte-for-byte the good report — not overwritten.
    assert out.read_text() == good
    disk = _json.loads(out.read_text())
    assert disk["summary"]["5"]["unbought"] is not None


def test_run_bench_partial_coldness_merges_forward(tmp_path, monkeypatch):
    """SPY present but an equity's bars missing this run: the previously graded
    cell survives via merge-forward instead of shrinking."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pid = "bench-merge"
    cands = [("AAA", 100.0), ("BBB", 50.0), ("CCC", 25.0)]
    _seed_decision(tmp_path, pid, "2026-07-01", cands, buys=["AAA"])
    bars = [("2026-07-01", 100.0), ("2026-07-02", 101.0), ("2026-07-03", 102.0),
            ("2026-07-06", 103.0), ("2026-07-07", 104.0), ("2026-07-08", 110.0)]
    spy = _fake_series([(d, 400.0 + i) for i, (d, _) in enumerate(bars)])
    warm = {"SPY": spy, "AAA": _fake_series(bars),
            "BBB": _fake_series([(d, 50.0 + i) for i, (d, _) in enumerate(bars)]),
            "CCC": _fake_series([(d, 25.0 + i) for i, (d, _) in enumerate(bars)])}
    monkeypatch.setattr(shadow_bench, "_close_series", lambda t: warm.get(t))
    rep = shadow_bench.run_bench(pid, lookback_days=36500)
    unbought_n_warm = rep["summary"]["5"]["unbought"] is not None
    assert unbought_n_warm

    # Now BBB and CCC vanish (SPY + AAA only): unbought would drop to None.
    partial = {"SPY": spy, "AAA": _fake_series(bars)}
    monkeypatch.setattr(shadow_bench, "_close_series", lambda t: partial.get(t))
    rep2 = shadow_bench.run_bench(pid, lookback_days=36500)
    # unbought cohort preserved from the prior warm run rather than lost.
    assert rep2["summary"]["5"]["unbought"] is not None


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
         patch.dict(os.environ, {"DISABLE_SOCIAL": "1"}):
        # Scoped to the ONE variable these tests need. The previous
        # `patch("os.environ.get", return_value="true")` made EVERY environment
        # lookup return "true" — including `MCR_DATA_DIR` inside scan_health —
        # so each run wrote a `true/portfolios/...` tree into the repository
        # root. Same pattern appears twice more below.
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
         patch.dict(os.environ, {"DISABLE_SOCIAL": "1"}):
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


def test_fossil_guard_preserves_board_on_silent_degraded_scan(tmp_path):
    """Audit 0.4: a scan that returns FEW stocks WITHOUT raising must NOT prune
    the board. This is the axis the existing tests miss (they cover raise vs
    no-raise, not healthy vs silently-thin). max2 went 500 → 5 this way."""
    from unittest.mock import MagicMock, patch
    from watchlist_manager import WatchlistManager

    mgr = WatchlistManager.__new__(WatchlistManager)
    mgr.portfolio_id = "test-fossil-degraded"
    mgr.max_tickers = 600
    mgr.config = {}
    mgr.discovery_config = {}
    mgr._watchlist_file = tmp_path / "watchlist.jsonl"
    mgr._core_watchlist_file = tmp_path / "core.jsonl"

    # A 100-name recently-scored pool; a starved scan discovers just 3 (no error).
    pool = [(f"T{i}", 80.0 - i * 0.1, 0.0) for i in range(100)]
    survivors = [MagicMock(ticker=f"T{i}", discovery_score=70.0, source="SCORE_ALL",
                           sector="Tech", market_cap_m=500, avg_volume=1e6)
                 for i in range(3)]  # only 3 of 100 discovered → 3% coverage
    mock_store = MagicMock()
    mock_store.get_top_by_blended.return_value = pool

    with patch("score_store.ScoreStore", return_value=mock_store), \
         patch("stock_discovery.discover_stocks", return_value=survivors), \
         patch.object(mgr, "remove_poor_performers", return_value=0), \
         patch.object(mgr, "_load_core_watchlist", return_value=set()), \
         patch.object(mgr, "_backfill_missing_sectors", return_value=0), \
         patch.object(mgr, "_is_bucketed_mode", return_value=True), \
         patch.object(mgr, "enforce_bucket_sizes", return_value=0), \
         patch.object(mgr, "get_active_tickers", return_value=[]), \
         patch.dict(os.environ, {"DISABLE_SOCIAL": "1"}):
        mgr.update_watchlist(run_discovery=True)

    import json as _json
    active = [_json.loads(l)["ticker"] for l in mgr._watchlist_file.read_text().splitlines() if l.strip()]
    # The board should NOT be wiped to 3 — the 97 "fossils" survive a degraded scan.
    assert len(active) > 50, f"degraded scan wiped the board to {len(active)} names"
