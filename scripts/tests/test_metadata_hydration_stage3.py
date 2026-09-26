#!/usr/bin/env python3
"""Stage 3, lifecycle layer — the coverage gate, the reorder, the balancer.

Everything here is behind `discovery.watchlist.stage3_enabled`, which no desk
sets — deliberately its OWN flag rather than `metadata.hydrate_all`, so a desk
canarying local metadata hydration does not silently also acquire a coverage
gate, a reordered rebuild and a different balancer. The flag-off half of this
file is therefore the most important half: it pins that a desk which has not
opted in produces byte-identical artifacts.

The gate's promise is byte-identical PRESERVATION, and preservation is only as
strong as the ordering that supports it. `remove_poor_performers` is
destructive three ways at once — it rewrites the board, appends removal events,
and mints the day's backup as a side effect of the first save — so it moves
below the gate. The write barrier is what keeps that true when someone later
adds a step in the wrong place.
"""
import hashlib
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import metadata_cache as mc
import metadata_coverage as cov
import scan_health
import watchlist_events

FRESH_AGE = 5 * 86400


# ── harness (mirrors the Stage-2 file's, kept local so the two can diverge) ─

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    import watchlist_manager as wm
    import data_files

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    monkeypatch.delenv(mc.HYDRATE_ALL_ENV, raising=False)
    monkeypatch.setattr(wm, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    return tmp_path


def _mgr(tmp_path, stage3: bool, portfolio_id="s3-desk", max_tickers=250,
         metadata=None, hydrate_all=False, **watchlist):
    """A manager wired to tmp files.

    `stage3` sets `discovery.watchlist.stage3_enabled` — the Stage-3 flag —
    which is deliberately NOT `metadata.hydrate_all`. `hydrate_all` is a
    separate parameter here precisely so the flag-combination tests can set one
    without the other.
    """
    import watchlist_manager as wm

    watchlist["stage3_enabled"] = stage3
    cfg = {"discovery": {"watchlist": dict(watchlist)},
           "metadata": dict(metadata or {})}
    cfg["metadata"].setdefault("hydrate_all", hydrate_all)

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    mgr.discovery_config = watchlist
    mgr.max_tickers = max_tickers
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = max_tickers
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    return mgr


def _entry(ticker, sector="Technology", score=50.0, source="SCORE_ALL", **kw):
    from watchlist_manager import WatchlistEntry
    return WatchlistEntry(ticker=ticker, sector=sector, discovery_score=score,
                          source=source, status="ACTIVE", **kw)


def _seed(mgr, entries):
    with open(mgr._watchlist_file, "w") as f:
        for e in entries:
            f.write(json.dumps(asdict(e)) + "\n")


def _seed_core(mgr, tickers):
    with open(mgr._core_watchlist_file, "w") as f:
        for t in tickers:
            f.write(json.dumps({"ticker": t}) + "\n")


def _stock(ticker, sector="Unknown", score=80.0):
    from stock_discovery import DiscoveredStock
    from datetime import date
    return DiscoveredStock(
        ticker=ticker, source="SCORE_ALL", discovery_score=score, sector=sector,
        market_cap_m=0.0, avg_volume=100_000, current_price=5.0,
        momentum_20d=0.0, rsi_14=50.0, volume_ratio=1.0,
        near_52wk_high_pct=10.0, discovered_date=date.today().isoformat(),
        notes="fixture")


class _FakeStore:
    rows = []

    def __init__(self, portfolio_id):
        pass

    def cleanup(self, keep_days=30):
        pass

    def get_top_by_blended(self, n=0, delta_weight=0.3):
        return list(self.rows)


def _run(mgr, discovered=(), scores=(), run_discovery=True):
    import score_store
    import stock_discovery

    _FakeStore.rows = [(t, c, d) for t, c, d in scores]
    with patch.object(stock_discovery, "discover_stocks", return_value=list(discovered)), \
         patch.object(score_store, "ScoreStore", _FakeStore), \
         patch("yfinance.Ticker"):
        return mgr.update_watchlist(run_discovery=run_discovery)


def _by_ticker(mgr):
    return {e.ticker: e for e in mgr._load_watchlist()}


def _losing_transactions(tmp_path, portfolio_id, ticker):
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    (desk / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n"
        + "".join(f"2026-0{i}-01,{ticker},SELL,10,5.0,STOP_LOSS\n" for i in (1, 2, 3)))


def _artifacts(mgr, tmp_path):
    """Every file the gate promises to leave byte-identical.

    The backup is included as a PRESENCE check, not just a hash: `_save_watchlist`
    mints today's snapshot as a side effect of its first call, so a blocked run
    that wrote once would create a backup where there was none — spending the
    day's snapshot on a board it should never have touched.
    """
    wl = mgr._watchlist_file
    events = watchlist_events._events_path(mgr.portfolio_id)
    backup_dir = tmp_path / "backup" / mgr.portfolio_id
    return {
        "watchlist": wl.read_bytes() if wl.exists() else None,
        "events": events.read_bytes() if events.exists() else None,
        "backups": sorted(p.name for p in backup_dir.iterdir()) if backup_dir.exists() else [],
    }


# ══════════════════════════════════════════════════════════════════════════
# R1 / R2 / R3 — sector balancing
# ══════════════════════════════════════════════════════════════════════════

def test_r1_configured_max_sector_pct_is_honoured(isolated):
    """40, not the hardcoded 25.

    Most live desks configure `max_sector_pct: 25`, which is also the legacy
    hardcoded default — so a test using 25 could not tell the config from the
    constant. 40 can: at max_tickers=100 it means a cap of 40, and 12 names in
    one sector survive untouched where a 25% cap would evict none either... so
    the fixture uses 30 names to make the two caps differ observably.
    """
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=40)
    _seed(mgr, [_entry(f"T{i:02d}", sector="Technology", score=100 - i)
                for i in range(30)])

    removed = mgr.balance_sectors()

    survivors = _by_ticker(mgr)
    assert len(survivors) == 30, "cap 40 should not have evicted anything"
    assert removed == {}

    # Same board, same target, pct 25 -> cap 25 -> five evicted.
    mgr25 = _mgr(isolated, stage3=True, portfolio_id="s3-pct25",
                 max_tickers=100, max_sector_pct=25)
    _seed(mgr25, [_entry(f"T{i:02d}", sector="Technology", score=100 - i)
                  for i in range(30)])
    assert mgr25.balance_sectors() == {"Technology": 5}
    assert len(_by_ticker(mgr25)) == 25


def test_r1_an_explicit_argument_still_overrides_the_config(isolated):
    """CLI/ad-hoc callers keep working."""
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=40)
    _seed(mgr, [_entry(f"T{i:02d}", sector="Technology", score=100 - i)
                for i in range(30)])
    assert mgr.balance_sectors(max_sector_pct=25) == {"Technology": 5}


def test_r1_explicit_null_disables_desk_sector_cap(isolated):
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=None)
    _seed(mgr, [_entry(f"T{i:02d}", sector="Technology", score=100 - i)
                for i in range(80)])

    assert mgr.balance_sectors() == {}
    assert len(_by_ticker(mgr)) == 80

    # An explicit ad-hoc argument still overrides the disabled desk default.
    assert mgr.balance_sectors(max_sector_pct=25) == {"Technology": 55}


def test_r2_cap_is_a_share_of_max_tickers_not_of_the_current_board(isolated):
    """The ratchet. Board 30 against a 200 target: 25% of the TARGET is 50, so
    nothing is evicted. 25% of the current board would be 7 and would cut 23 —
    and next run would compute the cap from 7."""
    mgr = _mgr(isolated, stage3=True, max_tickers=200, max_sector_pct=25)
    _seed(mgr, [_entry(f"T{i:02d}", sector="Technology", score=100 - i)
                for i in range(30)])

    assert mgr.balance_sectors() == {}
    assert len(_by_ticker(mgr)) == 30


def test_r2_repeated_runs_cannot_ratchet_the_cap_downward(isolated):
    """Three consecutive runs over an over-full sector converge, not spiral.

    Under the legacy current-board rule each run shrinks the board and so
    shrinks the next run's cap: 100 -> 25 -> 6 -> 3. Against the target it
    settles at the cap and stays there.
    """
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=25)
    _seed(mgr, [_entry(f"T{i:03d}", sector="Technology", score=1000 - i)
                for i in range(100)])

    sizes = []
    for _ in range(3):
        mgr.balance_sectors()
        sizes.append(len(_by_ticker(mgr)))

    assert sizes == [25, 25, 25], f"cap ratcheted: {sizes}"


def test_r3_unclassified_names_are_never_capped(isolated):
    """The Unknown-sector bug, straight at the balancer.

    60 unclassified names and 5 Technology, cap 25. The legacy rule buckets
    `entry.sector or "Unknown"` and evicts 35 of the highest-scoring
    unclassified names to force that bucket under the cap.
    """
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=25)
    unknowns = ([_entry(f"U{i:02d}", sector="Unknown", score=900 - i) for i in range(20)]
                + [_entry(f"B{i:02d}", sector="", score=800 - i) for i in range(20)]
                + [_entry(f"N{i:02d}", sector=None, score=700 - i) for i in range(20)])
    _seed(mgr, unknowns + [_entry(f"T{i}", sector="Technology", score=100) for i in range(5)])

    removed = mgr.balance_sectors()

    assert removed == {}, f"unclassified names were capped: {removed}"
    assert len(_by_ticker(mgr)) == 65
    # The top scorer is unclassified — exactly the name the legacy rule dropped.
    assert "U00" in _by_ticker(mgr)


def test_r3_classified_sectors_are_still_capped_on_an_unknown_heavy_board(isolated):
    """The other half: skipping Unknown must not skip the whole loop."""
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=25)
    _seed(mgr, [_entry(f"U{i:02d}", sector="Unknown", score=900 - i) for i in range(50)]
          + [_entry(f"T{i:02d}", sector="Technology", score=100 - i) for i in range(30)])

    assert mgr.balance_sectors() == {"Technology": 5}
    got = _by_ticker(mgr)
    assert len([t for t in got if t.startswith("U")]) == 50
    assert len([t for t in got if t.startswith("T")]) == 25


def test_r3_core_occupies_slots_but_is_never_evicted(isolated):
    """CORE crowds out non-CORE — that is what preserving it means — but a
    sector whose CORE count alone exceeds the cap loses only its non-CORE."""
    mgr = _mgr(isolated, stage3=True, max_tickers=20, max_sector_pct=25)  # cap 5
    _seed_core(mgr, [f"C{i}" for i in range(8)])
    _seed(mgr, [_entry(f"C{i}", sector="Technology", score=10 + i, source="CORE")
                for i in range(8)]
          + [_entry(f"N{i}", sector="Technology", score=900 + i) for i in range(2)])

    mgr.balance_sectors()

    got = set(_by_ticker(mgr))
    assert {f"C{i}" for i in range(8)} <= got, "a CORE ticker was evicted"
    assert not any(f"N{i}" in got for i in range(2)), \
        "non-CORE survived a sector already over cap on CORE alone"


def test_r3_removals_are_deterministic_under_score_ties(isolated):
    """Five-way tie, two different file orders, identical removal set.

    The legacy sort was by score alone; Python's stable sort then resolved ties
    by watchlist FILE order — itself a product of the previous run — so the same
    inputs could evict different tickers on different days.
    """
    mgr = _mgr(isolated, stage3=True, max_tickers=12, max_sector_pct=25)  # cap 3
    names = ["EEE", "AAA", "CCC", "BBB", "DDD"]

    _seed(mgr, [_entry(t, sector="Technology", score=50.0) for t in names])
    mgr.balance_sectors()
    first = set(_by_ticker(mgr))

    mgr2 = _mgr(isolated, stage3=True, portfolio_id="s3-tie2",
                max_tickers=12, max_sector_pct=25)
    _seed(mgr2, [_entry(t, sector="Technology", score=50.0) for t in reversed(names)])
    mgr2.balance_sectors()

    assert first == set(_by_ticker(mgr2)), "tie-break depended on file order"
    assert first == {"AAA", "BBB", "CCC"}, f"expected lexical winners, got {first}"


def test_r8_balance_events_match_what_actually_persisted(isolated):
    """One event per ticker that really left, with its sector in the reason."""
    mgr = _mgr(isolated, stage3=True, max_tickers=12, max_sector_pct=25)  # cap 3
    _seed(mgr, [_entry(f"T{i}", sector="Technology", score=100 - i) for i in range(5)])

    mgr.balance_sectors()

    events = watchlist_events.read_events(mgr.portfolio_id)
    removed = {e["ticker"] for e in events if e["type"] == "removed"}
    survivors = set(_by_ticker(mgr))
    assert removed == {"T3", "T4"}
    assert removed.isdisjoint(survivors), "an event names a ticker still on the board"
    assert all(e["reason"] == "sector_cap:Technology" for e in events)


def test_r8_a_no_op_balance_emits_no_events(isolated):
    """No removals, no event log at all — not an empty file, no file."""
    mgr = _mgr(isolated, stage3=True, max_tickers=100, max_sector_pct=25)
    _seed(mgr, [_entry(f"T{i}", sector="Technology", score=100 - i) for i in range(5)])

    assert mgr.balance_sectors() == {}
    assert watchlist_events.read_events(mgr.portfolio_id) == []


# ══════════════════════════════════════════════════════════════════════════
# R4 / R5 — the coverage gate
# ══════════════════════════════════════════════════════════════════════════

def _unclassified_run(mgr, n=10):
    """A run whose whole prospective board is unclassified."""
    return _run(mgr, discovered=[], scores=[(f"X{i:02d}", 90.0 - i, 0.0) for i in range(n)])


def _partial_run(mgr, classified, total):
    """A run at a chosen classified-pct, via the scan's own sector map.

    Every candidate is also discovered, so the fossil guard has nothing to
    prune and the prospective board is exactly `total` names.
    """
    stocks = [_stock(f"X{i:02d}", sector=("Technology" if i < classified else "Unknown"))
              for i in range(total)]
    return _run(mgr, discovered=stocks,
                scores=[(f"X{i:02d}", 90.0 - i, 0.0) for i in range(total)])


def test_r5_no_configured_floor_means_the_gate_never_blocks(isolated):
    """0% coverage, no floor configured: measured, reported, allowed.

    This is the state of every desk on day one, and it must not freeze boards.
    """
    mgr = _mgr(isolated, stage3=True)
    stats = _unclassified_run(mgr)

    assert stats["metadata_coverage"]["classified_pct"] == 0.0
    assert stats["metadata_coverage"]["enforced"] is False
    assert not stats.get("preserved")
    assert len(_by_ticker(mgr)) == 10, "the rebuild was blocked without a floor"


def test_r4_a_configured_floor_blocks_and_preserves(isolated):
    """The gate firing, and the board surviving untouched."""
    mgr = _mgr(isolated, stage3=True,
               metadata={"sector_coverage_enforce": True, "sector_coverage_abs_floor": 0.5})
    _seed(mgr, [_entry("KEEP", sector="Technology", score=10.0)])
    watchlist_events.record_watchlist_event(mgr.portfolio_id, "PRIOR", "added",
                                            reason="seeded")
    before = _artifacts(mgr, isolated)
    assert before["watchlist"] and before["events"], "fixture is not seeded"

    stats = _unclassified_run(mgr)

    assert stats["preserved"] is True
    assert stats["degraded_metadata"] is True
    assert stats["metadata_degraded_reasons"], "blocked with no stated reason"
    assert _artifacts(mgr, isolated) == before, "a preserved run mutated an artifact"


def test_r4_a_preserved_run_does_not_mint_the_daily_backup(isolated):
    """The subtle one. `_save_watchlist` snapshots today's backup on its FIRST
    call, so a blocked run that wrote even once would spend the day's snapshot
    on a board it should never have touched — and the next healthy run of the
    same day would not re-snapshot."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-backup",
               metadata={"sector_coverage_enforce": True, "sector_coverage_abs_floor": 0.5})
    _seed(mgr, [_entry("KEEP", sector="Technology"),
                _entry("LOSER", sector="Technology")])
    # A removable poor performer, so a run that reached step 1 before the gate
    # would save — and therefore snapshot. Without it this test passes against
    # the old ordering and proves nothing about placement.
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    backup_dir = isolated / "backup" / mgr.portfolio_id
    assert not backup_dir.exists()

    _unclassified_run(mgr)

    assert not backup_dir.exists(), "a blocked run minted today's backup"


def test_r8_a_preserved_run_emits_no_events_even_with_a_poor_performer(isolated):
    """No phantom events. The desk HAS a removable poor performer, so a run
    that reached `remove_poor_performers` would append a removal event —
    proving the gate really is upstream of it rather than just of the save."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-phantom",
               metadata={"sector_coverage_enforce": True, "sector_coverage_abs_floor": 0.5})
    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    before = _artifacts(mgr, isolated)

    stats = _unclassified_run(mgr)

    assert stats["preserved"] is True
    assert stats["poor_performers_removed"] == 0
    assert "LOSER" in _by_ticker(mgr), "a preserved run removed a poor performer"
    assert _artifacts(mgr, isolated) == before


def test_r4_health_and_history_are_still_written_when_preserved(isolated):
    """A blocked run must be visible, not silent — and its honest bad number
    belongs in history even though it is excluded from the baseline."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-health",
               metadata={"sector_coverage_enforce": True, "sector_coverage_abs_floor": 0.5})
    scan_health.begin(mgr.portfolio_id, universe_intended=100, board_before=1,
                      config=mgr.config)

    _unclassified_run(mgr)

    health = scan_health.read(mgr.portfolio_id)
    assert health["degraded"] is True
    assert any("metadata coverage" in r for r in health["reasons"])
    assert health["metadata_classified_pct"] == 0.0

    rows = [json.loads(l) for l in
            scan_health.history_path(mgr.portfolio_id).read_text().splitlines() if l.strip()]
    assert len(rows) == 1 and rows[0]["degraded"] is True


def test_r5_a_degraded_run_never_enters_the_trailing_baseline(isolated):
    """Recorded in history AND excluded from the median — both, not either."""
    pid = "s3-baseline"
    (isolated / "portfolios" / pid).mkdir(parents=True, exist_ok=True)
    hp = scan_health.history_path(pid)
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text("".join(json.dumps(r) + "\n" for r in [
        {"degraded": False, "metadata_classified_pct": 0.90},
        {"degraded": True, "metadata_classified_pct": 0.05},   # the outage
        {"degraded": False, "metadata_classified_pct": 0.92},
        {"degraded": False, "metadata_classified_pct": 0.94},
        {"degraded": False, "metadata_classified_pct": None},  # unmeasured
    ]))

    observations = scan_health.trailing_metadata_coverage(pid, n=10)
    assert observations == [0.90, 0.92, 0.94], \
        f"degraded and/or null rows entered the baseline: {observations}"


def test_r5_relative_gate_needs_three_clean_runs_before_it_can_block(isolated):
    """Two eligible observations: unarmed. A third arms it.

    The floor is 0.10 and coverage is 0.50, so the ABSOLUTE gate cannot be what
    fires — only the relative one (0.60 x 0.95 = 0.57) can. Without that
    separation this test would pass on the absolute gate alone and prove
    nothing about the observation count.
    """
    enforced = {"sector_coverage_enforce": True, "sector_coverage_abs_floor": 0.10}

    def _history(pid, n):
        hp = scan_health.history_path(pid)
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_text("".join(
            json.dumps({"degraded": False, "metadata_classified_pct": 0.95}) + "\n"
            for _ in range(n)))

    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-rel2", metadata=enforced)
    _history(mgr.portfolio_id, 2)
    stats = _partial_run(mgr, 5, 10)
    assert stats["metadata_coverage"]["classified_pct"] == 0.5
    assert stats["metadata_coverage"]["rel_floor"] is None
    assert not stats.get("preserved"), "blocked on two observations"

    mgr3 = _mgr(isolated, stage3=True, portfolio_id="s3-rel3", metadata=enforced)
    _history(mgr3.portfolio_id, 3)
    stats3 = _partial_run(mgr3, 5, 10)
    assert stats3["metadata_coverage"]["rel_floor"] == pytest.approx(0.57)
    assert stats3["preserved"] is True
    assert any("median" in r for r in stats3["metadata_degraded_reasons"])


def test_r5_sub_floor_history_cannot_soften_the_first_enforced_baseline(isolated):
    """C5 end to end. The desk ran badly under telemetry-only and recorded it;
    those samples must not become the baseline the day enforcement goes on."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-contam",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.60})
    hp = scan_health.history_path(mgr.portfolio_id)
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text("".join(json.dumps(r) + "\n" for r in [
        {"degraded": False, "metadata_classified_pct": 0.10},   # telemetry-only
        {"degraded": False, "metadata_classified_pct": 0.12},   # ...bad days
        {"degraded": False, "metadata_classified_pct": 0.15},
        {"degraded": False, "metadata_classified_pct": 0.90},
        {"degraded": False, "metadata_classified_pct": 0.92},
        {"degraded": False, "metadata_classified_pct": 0.94},
    ]))

    stats = _partial_run(mgr, 7, 10)   # 70%: clears the 60% absolute floor

    coverage = stats["metadata_coverage"]
    assert coverage["observations"] == 3, "sub-floor samples entered the baseline"
    assert coverage["median_classified_pct"] == pytest.approx(0.92)
    # 70% < 0.60 x 0.92 = 0.552? No — so this run passes; the point is the
    # median, which contamination would have dragged to ~0.525 and which must
    # be computed from the eligible samples only.
    assert coverage["rel_floor"] == pytest.approx(0.552)


# ══════════════════════════════════════════════════════════════════════════
# R6 — remove_poor_performers ordering and no same-cycle re-add
# ══════════════════════════════════════════════════════════════════════════

def test_r6_a_removed_poor_performer_is_not_re_added_in_the_same_cycle(isolated):
    """It is still a ranked candidate this cycle, so nothing stops the rebuild
    from re-creating it — as a NEW entry with today's added_date, turning the
    removal into a silent date reset."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-loser")
    _seed(mgr, [_entry("LOSER", sector="Technology", added_date="2026-01-15"),
                _entry("OTHER", sector="Energy", added_date="2026-01-15")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")

    stats = _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0), ("OTHER", 80.0, 0.0)])

    assert stats["poor_performers_removed"] == 1
    got = _by_ticker(mgr)
    assert "LOSER" not in got, "the poor performer was re-added in the same cycle"
    assert "OTHER" in got, "an unrelated ticker was dropped"
    assert stats["poor_performers_excluded_this_cycle"] == ["LOSER"]


def test_r6_the_exclusion_is_cycle_scoped_not_a_blacklist(isolated):
    """Next cycle, with the losing history gone, the ticker is eligible again.

    Nothing about the exclusion is persisted — no file, no config, no cooldown.
    """
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-cycle")
    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])
    assert "LOSER" not in _by_ticker(mgr)

    # Second cycle: the transaction history no longer marks it a loser.
    (isolated / "portfolios" / mgr.portfolio_id / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n")
    _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])

    assert "LOSER" in _by_ticker(mgr), "the exclusion outlived its cycle"
    assert mgr._last_poor_performer_removals == set()


def test_r6_no_persisted_state_records_the_exclusion(isolated):
    """Structural: only the expected files exist after a removal cycle."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-nostate")
    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")

    _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])

    present = {p.name for p in (isolated / "portfolios" / mgr.portfolio_id).iterdir()}
    assert present <= {"watchlist.jsonl", "core_watchlist.jsonl", "transactions.csv",
                       "watchlist_events.jsonl", ".scan_health.json",
                       ".scan_health_history.jsonl", ".write.lock"}, \
        f"unexpected persisted state: {present}"


def test_r6_flag_off_keeps_the_legacy_re_add_behaviour(isolated):
    """Flag OFF must not inherit the fix. The legacy path re-adds the removed
    ticker with a reset added_date, and that is what a desk which has not opted
    in still gets."""
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-legacy")
    _seed(mgr, [_entry("LOSER", sector="Technology", added_date="2026-01-15")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")

    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])

    assert stats["poor_performers_removed"] == 1
    got = _by_ticker(mgr)
    assert "LOSER" in got, "legacy re-add behaviour changed"
    from datetime import date
    assert got["LOSER"].added_date == date.today().isoformat(), \
        "legacy added_date reset behaviour changed"


# ══════════════════════════════════════════════════════════════════════════
# R7 — flag-off inertness
# ══════════════════════════════════════════════════════════════════════════

def test_r7_flag_off_never_measures_coverage(isolated):
    """No telemetry key, and no extra cache read to produce one.

    Flag OFF has no Resolution (Step 5 returns None), so measuring would mean a
    new 33 MB pickle read on every desk every scan — the opposite of inert.
    """
    import metadata_coverage
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-off")
    _seed(mgr, [_entry("AAA", sector="Technology")])

    with patch.object(metadata_coverage, "measure") as measure, \
         patch.object(mc, "load_info_cache", wraps=mc.load_info_cache) as loader, \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        stats = _run(mgr, discovered=[], scores=[("AAA", 90.0, 0.0)])

    assert measure.call_count == 0, "flag OFF measured coverage"
    assert loader.call_count == 0, "flag OFF read the .info cache"
    assert "metadata_coverage" not in stats


def test_r7_flag_off_never_enters_the_frozen_window(isolated):
    """The barrier is Stage-3 machinery; flag OFF must not arm it."""
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-nofreeze")
    _seed(mgr, [_entry("AAA", sector="Technology")])
    seen = []
    original = type(mgr)._save_watchlist

    def _spy(self, entries):
        seen.append(self._writes_frozen)
        return original(self, entries)

    with patch.object(type(mgr), "_save_watchlist", _spy), \
         patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[], scores=[("AAA", 90.0, 0.0)])

    assert seen and not any(seen), "flag OFF froze writes"


def test_explicit_no_sector_cap_without_stage3(isolated):
    """A desk can disable sector caps without enabling other rollout changes."""
    mgr = _mgr(isolated, stage3=False, max_tickers=100, max_sector_pct=None)
    _seed(mgr, [_entry(f"T{i:02d}", score=100 - i) for i in range(40)])
    before = mgr._watchlist_file.read_bytes()

    assert mgr.balance_sectors() == {}
    assert mgr._watchlist_file.read_bytes() == before

    # An explicit per-call cap still applies, even on an uncapped desk.
    assert mgr.balance_sectors(max_sector_pct=25) == {"Technology": 30}
    assert len(_by_ticker(mgr)) == 10


def test_r7_flag_off_uses_the_legacy_balancer(isolated):
    """Structural, not observational: the Stage-3 method is unreachable."""
    import watchlist_manager as wm
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-oldbal")
    _seed(mgr, [_entry(f"U{i}", sector="Unknown", score=100 - i) for i in range(40)])

    with patch.object(wm.WatchlistManager, "_balance_sectors_stage3") as s3:
        mgr.balance_sectors()
    assert s3.call_count == 0


def test_r7_flag_off_balancer_still_caps_unknown_as_a_sector(isolated):
    """The legacy defect, pinned. Flag OFF must keep behaving exactly as it did
    — including the part Stage 3 exists to fix."""
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-oldunk")
    _seed(mgr, [_entry(f"U{i:02d}", sector="Unknown", score=100 - i) for i in range(40)])

    removed = mgr.balance_sectors()

    assert removed == {"Unknown": 30}, \
        f"legacy Unknown-capping behaviour changed: {removed}"
    assert len(_by_ticker(mgr)) == 10


def test_r7_flag_off_full_run_is_byte_identical_to_the_pre_stage3_path(isolated):
    """A/B on the artifact itself.

    The B side runs with every Stage-3 entry point patched out, so this compares
    against BEHAVIOUR rather than an expectation written to match the new code.
    """
    import watchlist_manager as wm

    seed = [_entry("H1", sector="Technology", score=50.0, added_date="2026-01-15"),
            _entry("H2", sector="Unknown", score=40.0, added_date="2026-02-20")]
    scores = [("H1", 90.0, 1.0), ("H2", 89.0, 0.0), ("H3", 88.0, 0.0)]

    mgr_a = _mgr(isolated, stage3=False, portfolio_id="ab-a")
    _seed(mgr_a, seed)
    with patch.object(type(mgr_a), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_a, scores=scores)
    produced = mgr_a._watchlist_file.read_bytes()

    mgr_b = _mgr(isolated, stage3=False, portfolio_id="ab-b")
    _seed(mgr_b, seed)
    with patch.object(wm.WatchlistManager, "_metadata_coverage_gate",
                      side_effect=AssertionError("Stage 3 gate reached with flag off")), \
         patch.object(wm.WatchlistManager, "_balance_sectors_stage3",
                      side_effect=AssertionError("Stage 3 balancer reached with flag off")), \
         patch.object(type(mgr_b), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr_b, scores=scores)
    expected = mgr_b._watchlist_file.read_bytes()

    assert produced == expected, (
        f"flag-off output diverged\nproduced: {produced.decode()}\n"
        f"expected: {expected.decode()}")


def test_r7_flag_off_writes_a_null_coverage_history_cell(isolated):
    """Null, not 0.0 — so a flag-off desk's history cannot arm a softened
    relative gate for the day someone turns Stage 3 on."""
    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-nullcell")
    _seed(mgr, [_entry("AAA", sector="Technology")])
    scan_health.begin(mgr.portfolio_id, universe_intended=10, board_before=1,
                      config=mgr.config)

    with patch.object(type(mgr), "_fetch_sector_with_timeout", return_value=""):
        _run(mgr, discovered=[], scores=[("AAA", 90.0, 0.0)])

    rows = [json.loads(l) for l in
            scan_health.history_path(mgr.portfolio_id).read_text().splitlines() if l.strip()]
    assert rows and "metadata_classified_pct" in rows[0]
    assert rows[0]["metadata_classified_pct"] is None
    assert scan_health.trailing_metadata_coverage(mgr.portfolio_id) == []


# ══════════════════════════════════════════════════════════════════════════
# The write barrier itself
# ══════════════════════════════════════════════════════════════════════════

def test_no_unused_freeze_abstraction_survives(isolated):
    """C7. The production path sets `_writes_frozen` directly, so a context
    manager only tests exercised would be a mechanism production bypasses."""
    import watchlist_manager as wm
    assert not hasattr(wm.WatchlistManager, "_frozen_writes")


def test_the_barrier_raises_on_a_board_write_inside_the_window(isolated):
    """Same mechanism production uses: the attribute, not a wrapper."""
    import watchlist_manager as wm
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-barrier")
    mgr._writes_frozen = True
    with pytest.raises(wm.WatchlistWriteFrozen):
        mgr._save_watchlist([_entry("AAA")])


def test_the_barrier_raises_on_an_event_write_inside_the_window(isolated):
    import watchlist_manager as wm
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-barrier2")
    mgr._writes_frozen = True
    with pytest.raises(wm.WatchlistWriteFrozen):
        mgr._record_events([{"ticker": "AAA", "type": "removed", "reason": "x"}])


def test_the_barrier_is_armed_during_a_real_production_run(isolated):
    """The one that matters: not a unit poke at the flag, but proof the real
    lifecycle raises if a step above the gate tries to write.

    Injected at Step 5, which sits inside the window on the production path.
    """
    import watchlist_manager as wm
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-live-barrier")
    _seed(mgr, [_entry("AAA")])

    def _sneaky_write(self, *a, **kw):
        self._save_watchlist([_entry("SNUCK")])

    with patch.object(wm.WatchlistManager, "_resolve_scan_metadata", _sneaky_write):
        with pytest.raises(wm.WatchlistWriteFrozen):
            _run(mgr, discovered=[], scores=[("AAA", 90.0, 0.0)])

    assert "SNUCK" not in _by_ticker(mgr)
    assert mgr._writes_frozen is False, "barrier leaked after the raise"


def test_the_barrier_is_released_even_when_the_run_raises(isolated):
    """A leaked freeze would make every later save on a long-lived manager
    (the API holds one) a hard error."""
    import score_store
    import stock_discovery
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-release")

    _FakeStore.rows = []
    with patch.object(stock_discovery, "discover_stocks", return_value=[]), \
         patch.object(score_store, "ScoreStore", _FakeStore), \
         patch.object(type(mgr), "_prospective_board",
                      side_effect=RuntimeError("boom")), \
         patch("yfinance.Ticker"):
        # The gate swallows its own errors, so force the raise past it.
        with patch.object(type(mgr), "_resolve_scan_metadata",
                          side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                mgr.update_watchlist(run_discovery=True)

    assert mgr._writes_frozen is False, "the write barrier leaked past the call"
    mgr._save_watchlist([_entry("AAA")])  # must not raise


# ══════════════════════════════════════════════════════════════════════════
# The denominator
# ══════════════════════════════════════════════════════════════════════════

def test_the_denominator_is_the_prospective_board_excluding_core(isolated):
    """CORE is written regardless of its metadata, so counting it would let a
    desk with unclassifiable CORE names sit degraded — and frozen — forever."""
    mgr = _mgr(isolated, stage3=True, max_tickers=5)
    board = mgr._prospective_board(
        {f"T{i}": {} for i in range(10)}, {"T0", "T1"})

    assert "T0" not in board and "T1" not in board
    assert board == ["T2", "T3", "T4"], f"got {board}"


def test_the_denominator_stops_at_max_tickers(isolated):
    """Names below the cut are never persisted; measuring them is noise. On max
    the ranked pool is ~2x the board."""
    mgr = _mgr(isolated, stage3=True, max_tickers=3)
    assert mgr._prospective_board({f"T{i}": {} for i in range(50)}, set()) == \
        ["T0", "T1", "T2"]


def test_core_alone_filling_the_board_leaves_an_empty_denominator(isolated):
    """Which `evaluate` then declines to rule on, rather than reading as 0%."""
    mgr = _mgr(isolated, stage3=True, max_tickers=2)
    assert mgr._prospective_board({"X": {}}, {"A", "B", "C"}) == []
    report = cov.measure([], None, {})
    assert cov.evaluate(report, {"metadata": {"coverage_abs_floor": 0.9}})["degraded"] is False


# ══════════════════════════════════════════════════════════════════════════
# C1 — the Stage-3 flag is independent of metadata.hydrate_all
# ══════════════════════════════════════════════════════════════════════════

def test_c1_hydrate_all_alone_activates_nothing_in_stage3(isolated):
    """The whole point of the split. A desk canarying local `.info` hydration
    must not silently acquire a coverage gate, a reordered rebuild, a different
    balancer, or the re-add fix.

    Every Stage-3 entry point is asserted unreachable, and the one behaviour
    visible from outside — the same-cycle re-add — is asserted to be the legacy
    one.
    """
    import watchlist_manager as wm

    mgr = _mgr(isolated, stage3=False, hydrate_all=True, portfolio_id="s3-hydonly",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.99})
    assert mc.hydrate_all_enabled(mgr.config) is True, "fixture is not hydrating"
    assert wm.stage3_enabled(mgr.config) is False

    _seed(mgr, [_entry("LOSER", sector="Technology", added_date="2026-01-15")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")

    with patch.object(wm.WatchlistManager, "_metadata_coverage_gate") as gate, \
         patch.object(wm.WatchlistManager, "_balance_sectors_stage3") as bal, \
         patch.object(wm.WatchlistManager, "_prospective_board") as board:
        stats = _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])

    assert gate.call_count == 0, "hydrate_all alone reached the coverage gate"
    assert bal.call_count == 0, "hydrate_all alone reached the Stage-3 balancer"
    assert board.call_count == 0
    assert "metadata_coverage" not in stats
    # An abs floor of 0.99 with enforcement on would certainly have blocked.
    assert not stats.get("preserved"), "hydrate_all alone triggered the gate"
    # ...and the legacy re-add is intact.
    assert "LOSER" in _by_ticker(mgr), "hydrate_all alone applied the re-add fix"


def test_c1_stage3_works_without_hydrate_all(isolated):
    """The other direction. The two flags are orthogonal, not layered."""
    import watchlist_manager as wm

    mgr = _mgr(isolated, stage3=True, hydrate_all=False, portfolio_id="s3-nohyd")
    assert mc.hydrate_all_enabled(mgr.config) is False
    assert wm.stage3_enabled(mgr.config) is True

    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    stats = _run(mgr, discovered=[], scores=[("LOSER", 99.0, 0.0)])

    assert "metadata_coverage" in stats, "Stage 3 needs hydrate_all to work"
    assert "LOSER" not in _by_ticker(mgr), "the re-add fix needs hydrate_all"


def test_c1_the_stage3_flag_is_strictly_coerced(isolated):
    """The string "false" is truthy to `bool()`; a config that says off must
    never read as on."""
    import watchlist_manager as wm

    def cfg(value):
        return {"discovery": {"watchlist": {"stage3_enabled": value}}}

    for off in (False, "false", "off", "no", 0, "", None, "banana"):
        assert wm.stage3_enabled(cfg(off)) is False, f"{off!r} read as ON"
    for on in (True, "true", "yes", "on", 1):
        assert wm.stage3_enabled(cfg(on)) is True, f"{on!r} read as OFF"
    assert wm.stage3_enabled({}) is False
    assert wm.stage3_enabled(None) is False
    assert wm.stage3_enabled({"discovery": {}}) is False


#: See test_resolution_audit.STAGE_ACTIVATED — same roster, mirrored.
STAGE_ACTIVATED = frozenset({
    "maxfork", "asymmetric-catalyst-hunters", "unloved-microcap-cash-cows",
    "quiet-strength", "consensus-lag", "max", "max2",
})


def test_c1_stage3_is_live_only_on_the_approved_desks(isolated):
    """Reads the real configs. Stage 3 is on exactly where it was approved.

    Was "Stage 3 must be inert on the fleet" — true until the rollout was
    approved. The half of it that still matters is that the two flags move
    TOGETHER and only where intended: `stage3_enabled` without enforcement (or
    the reverse) is a half-activated desk nobody decided on.
    """
    import json as _json
    import watchlist_manager as wm

    repo = Path(wm.__file__).resolve().parent.parent
    registry = _json.loads((repo / "data" / "portfolios.json").read_text())
    for desk in registry["portfolios"]:
        cfg = _json.loads((repo / "data" / "portfolios" / desk / "config.json").read_text())
        expected = desk in STAGE_ACTIVATED
        assert wm.stage3_enabled(cfg) is expected, (
            f"{desk}: Stage 3 is "
            f"{'off but should be on' if expected else 'ON but was never approved'}")
        assert cov.enforcement_requested(cfg) is expected, (
            f"{desk}: coverage enforcement is "
            f"{'off but should be on' if expected else 'ON but was never approved'}")


# ══════════════════════════════════════════════════════════════════════════
# C4 — measurement failure follows the enforcement request
# ══════════════════════════════════════════════════════════════════════════

def test_c4_a_measurement_exception_fails_closed_when_enforcement_is_on(isolated):
    """"We could not tell" is not permission to rebuild. An operator who asked
    to be policed gets the board preserved, with a reason distinguishable from
    a genuine coverage shortfall."""
    import metadata_coverage
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-boom-on",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.5})
    _seed(mgr, [_entry("KEEP", sector="Technology")])
    before = _artifacts(mgr, isolated)

    with patch.object(metadata_coverage, "measure",
                      side_effect=RuntimeError("measurement blew up")):
        stats = _partial_run(mgr, 10, 10)   # would otherwise be 100% and pass

    assert stats["preserved"] is True
    assert stats["metadata_coverage"]["config_error"] is True
    assert "measurement blew up" in stats["metadata_degraded_reasons"][0]
    assert "check failed" in stats["metadata_degraded_reasons"][0]
    assert _artifacts(mgr, isolated) == before


def test_c4_a_measurement_exception_fails_open_when_enforcement_is_off(isolated):
    """The mirror. A telemetry-only desk must not have its board frozen by a
    bug in the telemetry."""
    import metadata_coverage
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-boom-off")
    _seed(mgr, [_entry("KEEP", sector="Technology")])

    with patch.object(metadata_coverage, "measure",
                      side_effect=RuntimeError("measurement blew up")):
        stats = _partial_run(mgr, 5, 10)

    assert not stats.get("preserved")
    assert stats["metadata_coverage"]["error"] == "measurement blew up"
    assert stats["metadata_coverage"]["degraded"] is False
    assert len(_by_ticker(mgr)) == 10, "a telemetry bug froze the board"


def test_c4_an_evaluation_exception_also_fails_closed(isolated):
    """Not just `measure` — the whole gate body."""
    import metadata_coverage
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-evalboom",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.5})
    _seed(mgr, [_entry("KEEP", sector="Technology")])

    with patch.object(metadata_coverage, "evaluate",
                      side_effect=RuntimeError("evaluate blew up")):
        stats = _partial_run(mgr, 10, 10)

    assert stats["preserved"] is True
    assert "evaluate blew up" in stats["metadata_degraded_reasons"][0]


def test_c4_enforcement_without_a_floor_preserves_the_board(isolated):
    """Config error end to end: perfect coverage, still blocked, board intact."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-nofloor",
               metadata={"sector_coverage_enforce": True})
    _seed(mgr, [_entry("KEEP", sector="Technology")])
    before = _artifacts(mgr, isolated)

    stats = _partial_run(mgr, 10, 10)

    assert stats["preserved"] is True
    assert stats["metadata_coverage"]["config_error"] is True
    assert "sector_coverage_abs_floor" in stats["metadata_degraded_reasons"][0]
    assert _artifacts(mgr, isolated) == before


# ══════════════════════════════════════════════════════════════════════════
# C6 — poor-performer events follow the persisted diff
# ══════════════════════════════════════════════════════════════════════════

def test_c6_a_failed_save_produces_no_removal_event(isolated):
    """The ordering bug. Events used to be written inside the decision loop,
    before the save — so a save that raised left removal events for tickers
    still on the board, and the audit trail recorded an intent as a fact."""
    import watchlist_manager as wm

    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-failsave")
    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    before = _artifacts(mgr, isolated)

    with patch.object(wm.WatchlistManager, "_save_watchlist",
                      side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            mgr.remove_poor_performers()

    after = _artifacts(mgr, isolated)
    assert after["events"] == before["events"], \
        "a removal event was written for a save that never happened"
    assert after["watchlist"] == before["watchlist"]
    assert "LOSER" in _by_ticker(mgr)


def test_c6_events_are_emitted_after_a_successful_save(isolated):
    """The success path still records exactly one event per real removal, with
    the loss-rate reason preserved."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-goodsave")
    _seed(mgr, [_entry("LOSER", sector="Technology"),
                _entry("KEEP", sector="Energy")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")

    assert mgr.remove_poor_performers() == 1

    events = watchlist_events.read_events(mgr.portfolio_id)
    assert [e["ticker"] for e in events] == ["LOSER"]
    assert events[0]["type"] == "removed"
    assert events[0]["reason"].startswith("poor_performer:3/3")
    assert set(_by_ticker(mgr)) == {"KEEP"}


def test_c6_the_return_value_is_the_persisted_count(isolated):
    """Derived from re-reading the file, not from the intended list — so it
    cannot over-report a partial write."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-count")
    _seed(mgr, [_entry("L1", sector="Technology"), _entry("L2", sector="Technology"),
                _entry("KEEP", sector="Energy")])
    desk = isolated / "portfolios" / mgr.portfolio_id
    (desk / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n"
        + "".join(f"2026-0{i}-01,L1,SELL,10,5.0,STOP_LOSS\n" for i in (1, 2, 3))
        + "".join(f"2026-0{i}-01,L2,SELL,10,5.0,STOP_LOSS\n" for i in (1, 2, 3)))

    assert mgr.remove_poor_performers() == 2
    assert mgr._last_poor_performer_removals == {"L1", "L2"}
    assert set(_by_ticker(mgr)) == {"KEEP"}


def test_c6_no_removals_writes_nothing_at_all(isolated):
    """No save, no events, no backup — an untouched run must be untouched."""
    import watchlist_manager as wm
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-norm")
    _seed(mgr, [_entry("KEEP", sector="Technology")])
    (isolated / "portfolios" / mgr.portfolio_id / "transactions.csv").write_text(
        "date,ticker,action,shares,price,reason\n")
    before = _artifacts(mgr, isolated)

    with patch.object(wm.WatchlistManager, "_save_watchlist") as save:
        assert mgr.remove_poor_performers() == 0
    assert save.call_count == 0
    assert _artifacts(mgr, isolated) == before


def test_c6_flag_off_also_gets_the_ordering_fix(isolated):
    """This correction is unconditional: preserving a phantom-event bug is not
    what flag-off byte-identity was protecting. The watchlist artifact is
    unchanged either way — only the failed-save case differs, and there the old
    behaviour was simply wrong."""
    import watchlist_manager as wm

    mgr = _mgr(isolated, stage3=False, portfolio_id="s3-offorder")
    _seed(mgr, [_entry("LOSER", sector="Technology")])
    _losing_transactions(isolated, mgr.portfolio_id, "LOSER")
    before = _artifacts(mgr, isolated)

    with patch.object(wm.WatchlistManager, "_save_watchlist",
                      side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            mgr.remove_poor_performers()

    assert _artifacts(mgr, isolated)["events"] == before["events"]


# ══════════════════════════════════════════════════════════════════════════
# Filter-before-window: the reader must not truncate ahead of the floor filter
# ══════════════════════════════════════════════════════════════════════════

def test_older_eligible_observations_survive_a_full_window_of_bad_readings(isolated):
    """Three good runs, then a WHOLE WINDOW of sub-floor ones.

    Truncating history to the window before the floor filter runs cuts the
    three eligible samples away entirely: zero observations, relative gate
    unarmed, and the desk sails through at 30% — silently, at exactly the
    moment its telemetry had been screaming for six runs straight.

    Numbers chosen so ONLY the relative gate can fire: 30% coverage clears the
    20% absolute floor, and 0.60 x 0.92 = 0.552 is what fails it.
    """
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-window",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.20})
    hp = scan_health.history_path(mgr.portfolio_id)
    hp.parent.mkdir(parents=True, exist_ok=True)
    rows = ([{"degraded": False, "metadata_classified_pct": v}
             for v in (0.90, 0.92, 0.94)]                       # older, eligible
            + [{"degraded": False, "metadata_classified_pct": 0.10}] * 6)  # > 1 window
    hp.write_text("".join(json.dumps(r) + "\n" for r in rows))

    default_window = cov.DEFAULTS["sector_coverage_history_window"]
    assert sum(1 for r in rows if r["metadata_classified_pct"] < 0.20) >= default_window, \
        "fixture does not bury the eligible samples under a full window"

    stats = _partial_run(mgr, 3, 10)

    coverage = stats["metadata_coverage"]
    assert coverage["classified_pct"] == 0.3
    assert coverage["observations"] == 3, \
        "older eligible observations were truncated away before filtering"
    assert coverage["median_classified_pct"] == pytest.approx(0.92)
    assert coverage["rel_floor"] == pytest.approx(0.552)
    assert stats["preserved"] is True
    assert any("median" in r for r in stats["metadata_degraded_reasons"])


def test_the_gate_asks_for_the_complete_history(isolated):
    """Structural companion to the behavioural test above: the reader is
    called unwindowed, so `evaluate` owns the ordering."""
    mgr = _mgr(isolated, stage3=True, portfolio_id="s3-nowindow",
               metadata={"sector_coverage_enforce": True,
                         "sector_coverage_abs_floor": 0.20})
    _seed(mgr, [_entry("AAA", sector="Technology")])

    with patch.object(scan_health, "trailing_metadata_coverage",
                      return_value=[]) as reader:
        _partial_run(mgr, 5, 10)

    assert reader.call_count == 1
    assert reader.call_args.kwargs.get("n", "MISSING") is None, \
        f"the gate windowed the history itself: {reader.call_args}"


def test_reader_returns_everything_when_n_is_none(isolated):
    """`n=None` is the whole eligible history; an int still windows, for any
    caller that genuinely wants the recent slice."""
    pid = "s3-readerN"
    (isolated / "portfolios" / pid).mkdir(parents=True, exist_ok=True)
    hp = scan_health.history_path(pid)
    hp.write_text("".join(json.dumps(
        {"degraded": False, "metadata_classified_pct": v}) + "\n"
        for v in (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70)))

    assert scan_health.trailing_metadata_coverage(pid, n=None) == \
        [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70]
    assert scan_health.trailing_metadata_coverage(pid, n=3) == [0.50, 0.60, 0.70]
    # Degraded and null rows are still dropped regardless of n.
    hp.write_text(hp.read_text()
                  + json.dumps({"degraded": True, "metadata_classified_pct": 0.99}) + "\n"
                  + json.dumps({"degraded": False, "metadata_classified_pct": None}) + "\n")
    assert scan_health.trailing_metadata_coverage(pid, n=None)[-1] == 0.70
