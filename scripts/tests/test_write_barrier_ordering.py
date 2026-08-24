#!/usr/bin/env python3
"""The write barrier covers BOTH gates, end to end.

The defect this file exists to prevent: `remove_poor_performers` is
destructive in three ways at once — it rewrites `watchlist.jsonl`, appends
removal events, and mints the day's backup as a side effect of that first
save. It used to be deferred only when `stage3_enabled` was on. A desk running
`deterministic_resolution` with `stage3_enabled` off therefore removed poor
performers BEFORE its guard ran, so a blocked run could only ever preserve a
board it had already modified. "Fail-closed" was not true for exactly the
configuration Stage 3 is canaried in.

These tests run the real `_run_update_cycle` against a seeded board with a
genuinely removable poor performer, and assert a blocked run leaves the file
byte-identical, mints no backup, and writes no removal event.
"""
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import scan_resolution as sr


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    import data_files
    import watchlist_manager as wm
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    monkeypatch.delenv(sr.DETERMINISTIC_ENV, raising=False)
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)
    monkeypatch.setattr(wm, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    return tmp_path


def _mgr(tmp_path, portfolio_id="barrier-desk", deterministic=True, stage3=False):
    import watchlist_manager as wm
    watchlist = {"max_tickers": 50, "remove_poor_performers": True,
                 "min_trades_for_removal": 1, "max_loss_rate_for_removal": 0.1,
                 "stage3_enabled": stage3}
    cfg = {"discovery": {"watchlist": watchlist}, "metadata": {}}
    if deterministic:
        cfg["discovery"][sr.DETERMINISTIC_CONFIG_KEY] = True

    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    mgr.discovery_config = cfg["discovery"]
    mgr.max_tickers = 50
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = 50
    mgr._writes_frozen = False
    mgr._last_poor_performer_removals = set()
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    return mgr


def _seed(mgr, tickers=("LOSER", "KEEP")):
    from watchlist_manager import WatchlistEntry
    with open(mgr._watchlist_file, "w") as f:
        for t in tickers:
            f.write(json.dumps(asdict(WatchlistEntry(
                ticker=t, sector="Technology", discovery_score=50.0,
                source="SCORE_ALL", status="ACTIVE"))) + "\n")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run(mgr, reconciliation, removals=("LOSER",), candidate_count=50):
    """Drive the real cycle with discovery and scoring stubbed out."""
    import stock_discovery
    import score_store
    import watchlist_manager as wm
    import metadata_cache

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw):
            return [(f"P{i}", 80.0 - i / 100, 0.0)
                    for i in range(candidate_count)]
        def save_scores(self, rows): pass

    def fake_discover(portfolio_id=None, full_universe=False,
                      return_reconciliation=False):
        return ([], reconciliation) if return_reconciliation else []

    def fake_remove():
        mgr._last_poor_performer_removals = set(removals)
        # The REAL method's destructive footprint, reproduced faithfully.
        mgr._save_watchlist([e for e in mgr._load_watchlist()
                             if e.ticker not in removals])
        return len(removals)

    resolution = metadata_cache.Resolution()
    resolution.fundamentals = {
        f"P{i}": {"grossMargins": 0.4} for i in range(candidate_count)
    }

    with patch.object(stock_discovery, "discover_stocks", fake_discover), \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(mgr, "_resolve_scan_metadata", return_value=resolution), \
         patch.object(mgr, "remove_poor_performers", side_effect=fake_remove), \
         patch.object(wm, "_scan_semaphore_acquire", create=True,
                      side_effect=lambda *a, **k: None), \
         patch("yfinance.Ticker"):
        return mgr.update_watchlist(run_discovery=True)


def _recon(degraded_n=0, balanced=True, survivors=100):
    return {"survivors": survivors, "scored": survivors - degraded_n,
            "degraded": degraded_n, "rejected": 0, "balanced": balanced,
            "degraded_tickers": [f"D{i}" for i in range(degraded_n)],
            "degraded_reasons": {sr.REASON_REFRESH_FAILED: degraded_n}}


# ── the blocking cases leave the board untouched ───────────────────────────

@pytest.mark.parametrize("recon,candidate_count,label", [
    (_recon(20), 20, "resolution debt left insufficient capacity"),
    (_recon(0, balanced=False), 50, "unbalanced"),
    (None, 50, "missing reconciliation"),
    ("garbage", 50, "malformed reconciliation"),
])
def test_blocked_run_leaves_watchlist_byte_identical(
        isolated, recon, candidate_count, label):
    """Even with a removable poor performer queued, nothing is written."""
    mgr = _mgr(isolated)
    _seed(mgr)
    before = _sha(mgr._watchlist_file)

    stats = _run(mgr, recon, candidate_count=candidate_count)

    assert stats.get("preserved") is True, label
    assert stats.get("degraded_resolution") is True, label
    assert _sha(mgr._watchlist_file) == before, \
        f"{label}: blocked run modified the board"
    # remove_poor_performers must not have run at all.
    assert stats.get("poor_performers_removed", 0) == 0, label
    assert "LOSER" in mgr._watchlist_file.read_text(), \
        f"{label}: poor performer was removed despite the block"


@pytest.mark.parametrize("recon,candidate_count", [
    (_recon(20), 20), (_recon(0, balanced=False), 50), (None, 50),
])
def test_blocked_run_creates_no_backup_and_no_event(
        isolated, recon, candidate_count):
    """The other two destructive side effects of Step 1 are also absent."""
    import watchlist_manager as wm
    mgr = _mgr(isolated)
    _seed(mgr)
    backup_dir = wm.BACKUP_DIR
    events = isolated / "portfolios" / "barrier-desk" / "watchlist_events.jsonl"

    _run(mgr, recon, candidate_count=candidate_count)

    assert not backup_dir.exists() or not any(backup_dir.rglob("*")), \
        "a blocked run minted a backup"
    assert not events.exists(), "a blocked run appended a watchlist event"


def test_barrier_is_up_during_a_blocked_run(isolated):
    """The write barrier must actually be armed, not merely intended."""
    mgr = _mgr(isolated)
    _seed(mgr)
    seen = {}

    real_guard = mgr._resolution_write_guard

    def spy(stats, run_discovery, **kw):
        seen["frozen"] = mgr._writes_frozen
        return real_guard(stats, run_discovery, **kw)

    with patch.object(mgr, "_resolution_write_guard", side_effect=spy):
        _run(mgr, _recon(20), candidate_count=20)
    assert seen["frozen"] is True, "guard ran with writes unfrozen"


# ── the passing case still removes, and excludes from the same cycle ───────

def test_passing_run_removes_after_the_guard(isolated):
    mgr = _mgr(isolated)
    _seed(mgr)
    stats = _run(mgr, _recon(0))

    assert stats.get("preserved") is not True
    assert stats.get("poor_performers_removed") == 1
    assert stats.get("poor_performers_excluded_this_cycle") == ["LOSER"]
    assert mgr._writes_frozen is False


def test_resolution_debt_outside_a_deep_board_still_rebuilds(isolated):
    """Unresolved tail names warn; a full prospective board still rebuilds."""
    mgr = _mgr(isolated)
    _seed(mgr)
    stats = _run(mgr, _recon(20))
    assert stats.get("preserved") is not True
    assert stats.get("poor_performers_removed") == 1
    assert stats.get("degraded_survivors") == 20
    assert "20 survivor(s) excluded" in stats["resolution_warnings"][0]


# ── flag off: byte-identical legacy ordering ───────────────────────────────

def test_flag_off_removes_at_step_one_as_before(isolated):
    """With NEITHER gate armed, Step 1 keeps its historical position."""
    mgr = _mgr(isolated, deterministic=False, stage3=False)
    _seed(mgr)
    order = []

    real_guard = mgr._resolution_write_guard

    def spy_guard(stats, run_discovery, **kw):
        order.append("guard")
        return real_guard(stats, run_discovery, **kw)

    def fake_remove():
        order.append("remove")
        mgr._last_poor_performer_removals = {"LOSER"}
        mgr._save_watchlist([e for e in mgr._load_watchlist()
                             if e.ticker != "LOSER"])
        return 1

    import stock_discovery
    import score_store

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw): return []
        def save_scores(self, rows): pass

    with patch.object(stock_discovery, "discover_stocks",
                      lambda **kw: ([], None) if kw.get("return_reconciliation") else []), \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(mgr, "remove_poor_performers", side_effect=fake_remove), \
         patch.object(mgr, "_resolution_write_guard", side_effect=spy_guard), \
         patch("yfinance.Ticker"):
        stats = mgr.update_watchlist(run_discovery=True)

    assert order[0] == "remove", "legacy path must remove BEFORE the guard"
    assert stats.get("preserved") is not True
    assert stats.get("poor_performers_removed") == 1
    assert mgr._writes_frozen is False


def test_flag_off_never_blocks_on_a_missing_reconciliation(isolated):
    """A desk that never opted in must not be freezable by the new guard."""
    mgr = _mgr(isolated, deterministic=False, stage3=False)
    _seed(mgr)
    stats = _run(mgr, None)
    assert stats.get("preserved") is not True
    assert stats.get("degraded_resolution") is not True


# ── the tolerant call site must not become a bypass ────────────────────────

def test_legacy_stub_returning_a_bare_list_still_blocks_when_armed(isolated):
    """A wrapper predating the keyword yields no reconciliation — so it BLOCKS.

    The call site tolerates a legacy `discover_stocks` (returning a bare list)
    so a stub or wrapper cannot raise TypeError from inside the scan. That
    tolerance must not double as a way to skip the guard: with the flag on,
    no reconciliation means fail-closed.
    """
    import score_store
    import stock_discovery
    mgr = _mgr(isolated)
    _seed(mgr)
    before = _sha(mgr._watchlist_file)

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw): return []
        def save_scores(self, rows): pass

    def legacy_discover(portfolio_id=None, full_universe=False):
        return []                      # no keyword, no reconciliation

    with patch.object(stock_discovery, "discover_stocks", legacy_discover), \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(mgr, "remove_poor_performers",
                      side_effect=AssertionError("must not run")), \
         patch("yfinance.Ticker"):
        stats = mgr.update_watchlist(run_discovery=True)

    assert stats.get("preserved") is True
    assert stats.get("degraded_resolution") is True
    assert _sha(mgr._watchlist_file) == before


def test_legacy_stub_is_harmless_when_the_flag_is_off(isolated):
    """The same stub on a non-opted-in desk proceeds exactly as before."""
    import score_store
    import stock_discovery
    mgr = _mgr(isolated, deterministic=False, stage3=False)
    _seed(mgr)

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw): return []
        def save_scores(self, rows): pass

    def legacy_discover(portfolio_id=None, full_universe=False):
        return []

    with patch.object(stock_discovery, "discover_stocks", legacy_discover), \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(mgr, "remove_poor_performers", return_value=0), \
         patch("yfinance.Ticker"):
        stats = mgr.update_watchlist(run_discovery=True)

    assert stats.get("preserved") is not True
    assert stats.get("degraded_resolution") is not True


# ── flag-read failure must not become consent ──────────────────────────────

def test_flag_read_exception_blocks_end_to_end(isolated):
    """The hole this closes: barrier armed on a flag exception, guard consents.

    `_run_update_cycle` armed `_gated` when `deterministic_enabled` raised, but
    the guard then re-read the same flag, hit the same exception, and failed
    OPEN — so the rebuild proceeded with the barrier up. The gate state is now
    computed once and threaded through, so the same exception blocks.
    """
    import score_store
    import scan_resolution
    import stock_discovery
    import watchlist_manager as wm

    mgr = _mgr(isolated)
    _seed(mgr)
    before = _sha(mgr._watchlist_file)
    events = isolated / "portfolios" / "barrier-desk" / "watchlist_events.jsonl"

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw): return []
        def save_scores(self, rows): pass

    def boom(config=None):
        raise RuntimeError("flag store unreadable")

    with patch.object(scan_resolution, "deterministic_enabled", boom), \
         patch.object(stock_discovery, "discover_stocks",
                      lambda **kw: ([], _recon(0)) if kw.get("return_reconciliation") else []), \
         patch.object(score_store, "ScoreStore", _Store), \
         patch.object(mgr, "remove_poor_performers",
                      side_effect=AssertionError("remove_poor_performers must not run")), \
         patch("yfinance.Ticker"):
        stats = mgr.update_watchlist(run_discovery=True)

    # 1. blocked, and for the right reason
    assert stats.get("preserved") is True
    assert stats.get("degraded_resolution") is True
    reasons = stats.get("metadata_degraded_reasons") or []
    assert any("flag read failed" in r for r in reasons), reasons
    assert any("flag store unreadable" in r for r in reasons), reasons

    # 2. the board is byte-identical
    assert _sha(mgr._watchlist_file) == before
    assert "LOSER" in mgr._watchlist_file.read_text()

    # 3. remove_poor_performers never ran (its stub would have raised)
    assert stats.get("poor_performers_removed", 0) == 0

    # 4. no backup, no event
    assert not wm.BACKUP_DIR.exists() or not any(wm.BACKUP_DIR.rglob("*"))
    assert not events.exists()

    # 5. scan health records the flag-read failure as the blocking reason
    health = isolated / "portfolios" / "barrier-desk" / ".scan_health.json"
    if health.exists():
        payload = json.loads(health.read_text())
        assert payload.get("degraded") is True or payload.get("status") == "degraded"
        assert any("flag read failed" in str(r) for r in (payload.get("reasons") or [])), \
            payload.get("reasons")


def test_gate_resolution_treats_a_raise_as_armed():
    """Unit-level: derivation must never answer OFF on an exception."""
    import scan_resolution
    import watchlist_manager as wm

    def boom(config=None):
        raise RuntimeError("nope")

    with patch.object(scan_resolution, "deterministic_enabled", boom):
        enabled, err = wm.WatchlistManager._resolve_deterministic_gate({})
    assert enabled is True, "a raise must arm the gate, not disable it"
    assert err and "nope" in err


def test_guard_derives_armed_state_when_none_supplied(isolated):
    """A direct unit call with no explicit state must not fail open on a raise."""
    import scan_resolution
    mgr = _mgr(isolated)

    def boom(config=None):
        raise RuntimeError("unreadable")

    with patch.object(scan_resolution, "deterministic_enabled", boom):
        verdict = mgr._resolution_write_guard({}, run_discovery=True,
                                              reconciliation=_recon(0))
    assert verdict["degraded"] is True
    assert any("unreadable" in r for r in verdict["reasons"])


def test_guard_does_not_reread_the_flag_when_state_is_supplied(isolated):
    """The explicit state wins — no second read for that cycle."""
    import scan_resolution
    mgr = _mgr(isolated)
    calls = []

    def counting(config=None):
        calls.append(1)
        raise AssertionError("guard re-read the flag")

    with patch.object(scan_resolution, "deterministic_enabled", counting):
        verdict = mgr._resolution_write_guard(
            {}, run_discovery=True, reconciliation=_recon(0),
            deterministic=True, flag_error=None,
            prospective_board=[f"P{i}" for i in range(50)],
            usable_fundamentals={f"P{i}" for i in range(50)},
            core_tickers=set(), board_before=50)
    assert calls == [], "guard must not re-read the flag when state was passed"
    assert verdict["degraded"] is False
