"""The mandate gate inside the real `_run_update_cycle`.

Flag off: byte-identical to today (pinned first, before any wiring existed).
Enforce: only eligible names rank; low coverage keeps the board untouched.
"""
import hashlib
import json
import threading
import time
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import pytest

import mandate_gate
import mandate_model
import mandate_store as ms
import scan_health

from .mandate_fakes import fake_client

PID = "mandate-desk"
DNA = "Invest only in AI companies."


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    import data_files
    import watchlist_manager as wm
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DISABLE_SOCIAL", "1")
    monkeypatch.delenv(wm.STAGE3_ENV, raising=False)
    monkeypatch.setattr(wm, "BACKUP_DIR", tmp_path / "backup")
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    return tmp_path


def _mgr(tmp_path, portfolio_id=PID, gate=None, max_tickers=50, dna=DNA):
    import watchlist_manager as wm
    watchlist = {"max_tickers": max_tickers, "remove_poor_performers": True,
                 "min_trades_for_removal": 1, "max_loss_rate_for_removal": 0.1}
    cfg = {"discovery": {"watchlist": watchlist}, "metadata": {}, "strategy_dna": dna}
    if gate is not None:
        cfg["mandate_gate"] = gate
    mgr = wm.WatchlistManager.__new__(wm.WatchlistManager)
    mgr.portfolio_id = portfolio_id
    mgr.config = cfg
    # max_sector_pct None: sector balancing would otherwise trim a board of all-"Unknown" names.
    mgr.discovery_config = {**watchlist, "max_sector_pct": None}
    mgr.max_tickers = max_tickers
    mgr.stale_days = 30
    mgr.sector_weights = {}
    mgr.total_watchlist_slots = max_tickers
    mgr._writes_frozen = False
    mgr._last_poor_performer_removals = set()
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True, exist_ok=True)
    mgr._watchlist_file = desk / "watchlist.jsonl"
    mgr._core_watchlist_file = desk / "core_watchlist.jsonl"
    return mgr


def _seed_board(mgr, tickers):
    from watchlist_manager import WatchlistEntry
    with open(mgr._watchlist_file, "w") as f:
        for t in tickers:
            f.write(json.dumps(asdict(WatchlistEntry(
                ticker=t, sector="Technology", discovery_score=50.0,
                source="SCORE_ALL", status="ACTIVE", last_checked="2026-12-18"))) + "\n")


def _seed_scores(pid, ranked):
    """ranked: tickers, best first. Real ScoreStore under the conftest-patched root."""
    from score_store import ScoreStore
    rows = [{"ticker": t, "composite": 95.0 - i * 0.1, "momentum": 50.0, "quality": 50.0,
             "earnings": 50.0, "volume": 50.0, "volatility": 50.0, "value_timing": 50.0}
            for i, t in enumerate(ranked)]
    ScoreStore(pid).save_scores(rows)


def _seed_verdicts(verdicts, dna=DNA):
    rows = [{"dna_hash": ms.dna_hash(dna), "ticker": t, "verdict": v, "reason": "r", "basis": "description",
             "facts_hash": "x", "prompt_version": mandate_model.PROMPT_VERSION, "model": "m",
             "judged_at": "2026-12-18T10:00:00"} for t, v in verdicts.items()]
    ms.append_verdicts(PID, rows)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run(mgr, *, client=None, removals=(), discovered=None, **kw):
    """Drive the real cycle with discovery, metadata and Yahoo stubbed out."""
    import stock_discovery
    import metadata_cache

    def fake_discover(portfolio_id=None, full_universe=False, return_reconciliation=False):
        found = discovered or []
        return (found, None) if return_reconciliation else found

    def fake_remove():
        mgr._last_poor_performer_removals = set(removals)
        mgr._save_watchlist([e for e in mgr._load_watchlist() if e.ticker not in removals])
        return len(removals)

    with patch.object(stock_discovery, "discover_stocks", fake_discover), \
         patch.object(mgr, "_resolve_scan_metadata", return_value=metadata_cache.Resolution()), \
         patch.object(mgr, "remove_poor_performers", side_effect=fake_remove), \
         patch.object(mgr, "_backfill_missing_sectors", return_value=0), \
         patch.object(mandate_model, "get_client", lambda: client), \
         patch("yfinance.Ticker"):
        return mgr.update_watchlist(run_discovery=True, **kw)


def _board(mgr):
    return {e.ticker for e in mgr._load_watchlist() if e.status == "ACTIVE"}


def _history(pid=PID):
    p = scan_health.history_path(pid)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


# ── flag off: pinned byte-identical ─────────────────────────────────────────

def test_flag_off_board_and_calls_are_unchanged(isolated):
    """Pinned BEFORE any wiring: no mandate_gate key, then mode off, scan identically."""
    import score_store
    calls, boards, healths = [], [], []

    class _Store:
        def __init__(self, pid): pass
        def cleanup(self, **kw): pass
        def get_top_by_blended(self, **kw):
            calls.append(kw)
            return [(f"P{i}", 80.0 - i / 100, 0.0) for i in range(5)]
        def save_scores(self, rows): pass

    def boom(*a, **k):
        raise AssertionError("mandate code must not run with the gate off")

    for pid, gate in (("flagoff-a", None), ("flagoff-b", {"mode": "off"})):
        mgr = _mgr(isolated, portfolio_id=pid, gate=gate)
        _seed_board(mgr, ["KEEP1", "KEEP2", "KEEP3"])
        with patch.object(score_store, "ScoreStore", _Store), \
             patch.object(mandate_model, "get_client", side_effect=boom), \
             patch.object(mandate_gate, "scan_step", side_effect=boom, create=True):
            stats = _run(mgr)
        assert "mandate" not in stats and "mandate_force_rebuild" not in stats
        boards.append(mgr._watchlist_file.read_bytes())
        healths.append(scan_health.read(pid))
        assert not any("mandate" in row for row in _history(pid))
        assert "mandate" not in scan_health.read(pid)
    assert boards[0] == boards[1]
    assert calls == [{"n": 100, "delta_weight": 0.3}] * 2


# ── enforce ─────────────────────────────────────────────────────────────────

def _shape(n_out_first=60, n_in=60):
    """Off-mandate names outrank in-mandate ones, as Altria outranks Anthropic."""
    outs = [f"OUT{i:03d}" for i in range(n_out_first)]
    ins = [f"IN{i:03d}" for i in range(n_in)]
    return outs, ins


def test_enforce_off_mandate_names_cannot_rank(isolated):
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({**{t: "out" for t in outs}, **{t: "in" for t in ins}})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    stats = _run(mgr)
    board = _board(mgr)
    assert board and board <= set(ins) and len(board) == 50
    assert stats["mandate"]["status"] == "pass" and stats["mandate"]["eligible"] == 60


def test_enforce_in_mandate_name_below_old_cut_makes_board(isolated):
    """ANT at 419 of 516 reaches the board: the allowed filter runs before the 2N cut."""
    others = [f"X{i:03d}" for i in range(418)]
    mid = [f"M{i:03d}" for i in range(97)]
    ranked = others + ["ANT"] + mid
    assert ranked.index("ANT") == 418
    _seed_scores(PID, ranked)
    _seed_verdicts({**{t: "out" for t in others}, "ANT": "in", **{t: "in" for t in mid[:40]},
                    **{t: "out" for t in mid[40:]}})
    mgr = _mgr(isolated, gate={"mode": "enforce"}, max_tickers=59)
    _run(mgr)
    board = _board(mgr)
    assert "ANT" in board and board <= {"ANT"} | set(mid[:40])


def test_enforce_exclude_override_removes_core_name(isolated):
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({**{t: "out" for t in outs}, **{t: "in" for t in ins}})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    mgr._core_watchlist_file.write_text(json.dumps({"ticker": "IN000"}) + "\n" +
                                        json.dumps({"ticker": "OUT000"}) + "\n")
    ms.append_override(PID, "IN000", "out")
    _run(mgr)
    board = _board(mgr)
    assert "IN000" not in board          # Greg's exclude beats the pin
    assert "OUT000" in board             # a pin beats the model's out verdict


def test_enforce_held_positions_untouched(isolated):
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({**{t: "out" for t in outs}, **{t: "in" for t in ins}})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    positions = isolated / "portfolios" / PID / "positions.csv"
    positions.write_text("ticker,shares,avg_cost_basis\nOUT005,10,5.0\n")
    before = _sha(positions)
    _run(mgr)
    assert _sha(positions) == before


def test_enforce_first_run_sets_force_rebuild_and_g3_quiet(isolated):
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({**{t: "out" for t in outs}, **{t: "in" for t in ins}})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    _seed_board(mgr, [f"OLD{i}" for i in range(30)])        # 30 -> 50 is a 67% swing
    stats = _run(mgr)
    assert stats["mandate_force_rebuild"] is True
    health = scan_health.read(PID)
    assert not any("board swung" in r for r in health["reasons"]), health["reasons"]
    assert health["mandate"]["first_enforced"] is True
    # The same swing without the gate's force flag does trip G3.
    mgr2 = _mgr(isolated, portfolio_id="control", gate=None)
    _seed_scores("control", outs + ins)
    _seed_board(mgr2, [f"OLD{i}" for i in range(30)])
    _run(mgr2)
    assert any("board swung" in r for r in scan_health.read("control")["reasons"])


def test_mandate_judge_false_sends_nothing(isolated):
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({t: "out" for t in outs})                # ins have no verdict yet
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    client, cap = fake_client()
    _run(mgr, client=client, mandate_judge=False)
    assert cap.n == 0
    assert not ms.spend_path(PID).exists()


def test_mandate_judge_true_judges_new_names_with_a_stub_client(isolated):
    import metadata_cache as mc
    outs, ins = _shape()
    _seed_scores(PID, outs + ins)
    _seed_verdicts({t: "out" for t in outs})
    mc.save_info_cache({t: ({"longName": t, "longBusinessSummary": "AI"}, time.time()) for t in ins})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    client, cap = fake_client()
    stats = _run(mgr, client=client)
    assert cap.n == 2 and stats["mandate"]["requests"] == 2
    assert stats["mandate"]["cost_usd"] > 0 and stats["mandate"]["model"] == "claude-sonnet-5-5"
    assert _board(mgr) and _board(mgr) <= set(ins)
    assert not [t for t in threading.enumerate() if t.name.startswith("mandate-judge")]


# ── preserve, shadow, DNA edit, corrupt file ────────────────────────────────

def _pool(n_in, n_out, n_waiting=0):
    ins = [f"IN{i:03d}" for i in range(n_in)]
    outs = [f"OUT{i:03d}" for i in range(n_out)]
    waits = [f"NEW{i:03d}" for i in range(n_waiting)]
    return ins, outs, waits


def _setup(ins, outs, waits=(), dna=DNA, extra_verdicts=None):
    _seed_scores(PID, list(outs) + list(waits) + list(ins))
    _seed_verdicts({**{t: "out" for t in outs}, **{t: "in" for t in ins}}, dna=dna)


def _frozen_seed(mgr):
    _seed_board(mgr, ["LOSER", "KEEP", "OLD1", "OLD2"])
    return _sha(mgr._watchlist_file)


def _assert_preserved(isolated, mgr, before, stats):
    import watchlist_manager as wm
    assert stats.get("preserved") is True and stats.get("degraded_mandate") is True
    assert _sha(mgr._watchlist_file) == before
    assert "LOSER" in mgr._watchlist_file.read_text()          # the removal never ran
    assert stats.get("poor_performers_removed", 0) == 0
    assert not wm.BACKUP_DIR.exists() or not any(wm.BACKUP_DIR.rglob("*"))
    assert not (isolated / "portfolios" / PID / "watchlist_events.jsonl").exists()


def test_94pct_preserves_board_byte_identical_no_backup_no_event(isolated):
    ins, outs, waits = _pool(40, 54, 6)                       # 94 judged of 100
    _setup(ins, outs, waits)
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    before = _frozen_seed(mgr)
    stats = _run(mgr, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)
    health = scan_health.read(PID)
    assert health["degraded"] and "6 of 100 names have no verdict" in " ".join(health["reasons"])
    assert health["mandate"]["status"] == "blocked"
    assert any(row.get("mandate", {}).get("status") == "blocked" for row in _history())


def test_96pct_builds_board_with_waiting_count_in_health(isolated):
    ins, outs, waits = _pool(40, 56, 4)                       # 96 judged of 100
    _setup(ins, outs, waits)
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    _frozen_seed(mgr)
    stats = _run(mgr, removals=("LOSER",))
    assert not stats.get("preserved")
    board = _board(mgr)
    assert board == set(ins) and "LOSER" not in board and "NEW000" not in board
    assert scan_health.read(PID)["mandate"]["waiting"] == 4
    assert scan_health.read(PID)["mandate"]["status"] == "pass"


def test_collapse_preserves_board(isolated):
    ins, outs, _ = _pool(25, 75)
    _setup(ins, outs)
    hp = scan_health.history_path(PID)
    hp.parent.mkdir(parents=True, exist_ok=True)
    hist = [{"degraded": False, "mandate": {"mode": "enforce", "status": "pass",
                                            "dna_hash": ms.dna_hash(DNA), "eligible": 100}}] * 3
    hp.write_text("".join(json.dumps(r) + "\n" for r in hist))
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    before = _frozen_seed(mgr)
    stats = _run(mgr, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)
    assert "under half this desk's usual 100" in scan_health.read(PID)["reasons"][0]


def test_zero_eligible_preserves_board(isolated):
    ins, outs, _ = _pool(0, 100)
    _setup(ins, outs)
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    before = _frozen_seed(mgr)
    stats = _run(mgr, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)


def test_dna_edit_preserves_with_previous_dna_reason(isolated):
    ins, outs, _ = _pool(40, 60)
    _setup(ins, outs, dna="The old mandate.")
    mgr = _mgr(isolated, gate={"mode": "enforce"}, dna="A brand new mandate.")
    before = _frozen_seed(mgr)
    stats = _run(mgr, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)
    assert "board built under the previous DNA; re-judging" in scan_health.read(PID)["reasons"][0]


def test_rollback_rebuilds_from_old_verdicts_without_a_call(isolated):
    ins, outs, _ = _pool(40, 60)
    _setup(ins, outs, dna="Mandate A.")
    _seed_verdicts({t: "out" for t in ins + outs}, dna="Mandate B.")
    client, cap = fake_client()
    mgr = _mgr(isolated, gate={"mode": "enforce"}, dna="Mandate A.")
    stats = _run(mgr, client=client)
    assert cap.n == 0 and not stats.get("preserved") and _board(mgr) == set(ins)


def test_corrupt_verdict_file_preserves_and_moves_aside_no_raise(isolated):
    ins, outs, _ = _pool(40, 60)
    _setup(ins, outs)
    path = ms.verdicts_path(PID)
    path.write_text(path.read_text() + "{garbage\n")
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    before = _frozen_seed(mgr)
    client, cap = fake_client()
    stats = _run(mgr, client=client, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)
    assert not path.exists() and list(path.parent.glob("mandate_verdicts.corrupt-*"))
    assert "verdict file unreadable (moved aside)" in scan_health.read(PID)["reasons"][0]
    assert cap.n == 0


def test_model_unavailable_uses_cached_verdicts(isolated):
    ins, outs, waits = _pool(40, 57, 3)                       # 97 cached of 100
    _setup(ins, outs, waits)
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    stats = _run(mgr, client=None)
    assert not stats.get("preserved") and _board(mgr) == set(ins)


def test_shadow_board_unchanged_and_shadow_file_written(isolated):
    ins, outs, _ = _pool(40, 60)
    _setup(ins, outs)
    shadow = _mgr(isolated, gate={"mode": "shadow"})
    _seed_board(shadow, ["KEEP1", "KEEP2"])
    _run(shadow)
    control = _mgr(isolated, portfolio_id="control", gate=None)
    _seed_scores("control", outs + ins)
    _seed_board(control, ["KEEP1", "KEEP2"])
    _run(control)
    assert shadow._watchlist_file.read_bytes() == control._watchlist_file.read_bytes()
    doc = json.loads(ms.shadow_path(PID).read_text())
    assert set(doc["would_be_board"]) == set(ins) and doc["block"]["status"] == "shadow"
    assert set(doc["would_add"]) == set(ins) and doc["would_drop"] == ["KEEP1", "KEEP2"]
    health = scan_health.read(PID)
    assert health["mandate"]["status"] == "shadow" and health["mandate"]["mode"] == "shadow"


def test_judging_pool_shut_before_finish(isolated):
    import metadata_cache as mc
    ins, outs, _ = _pool(60, 40)
    _seed_scores(PID, outs + ins)
    mc.save_info_cache({t: ({"longName": t, "longBusinessSummary": "x"}, time.time()) for t in ins + outs})
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    alive_at_finish = []
    real_finish = scan_health.finish

    def spy(*a, **k):
        alive_at_finish.append([t.name for t in threading.enumerate() if t.name.startswith("mandate-judge")])
        return real_finish(*a, **k)

    client, cap = fake_client()
    with patch.object(scan_health, "finish", side_effect=spy):
        _run(mgr, client=client)
    assert cap.n >= 1 and alive_at_finish == [[]]


def test_scores_unavailable_blocks_enforce(isolated):
    """A failed ScoreStore read must never read as "no gate"."""
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    before = _frozen_seed(mgr)
    import score_store
    with patch.object(score_store.ScoreStore, "get_top_by_blended", side_effect=OSError("disk")):
        stats = _run(mgr, removals=("LOSER",))
    _assert_preserved(isolated, mgr, before, stats)
    assert "scores unavailable" in scan_health.read(PID)["reasons"][0]


# ── clear fits before borderline ────────────────────────────────────────────

def _seed_mixed(n_border, n_in):
    """Borderline names outscore every clear fit, as IBM outscored Micron."""
    borders = [f"BRD{i:03d}" for i in range(n_border)]
    ins = [f"IN{i:03d}" for i in range(n_in)]
    _seed_scores(PID, borders + ins)
    _seed_verdicts({**{t: "borderline" for t in borders}, **{t: "in" for t in ins}})
    return borders, ins


def test_fits_take_slots_first_and_borderline_fills_the_rest(isolated):
    borders, ins = _seed_mixed(120, 30)          # 120 borderline > the 2N cut of 100
    mgr = _mgr(isolated, gate={"mode": "enforce"})
    _run(mgr)
    assert _board(mgr) == set(ins) | set(borders[:20])


@pytest.mark.parametrize("stage3", [False, True])
def test_sector_cap_drops_borderline_before_fits(isolated, monkeypatch, stage3):
    import watchlist_manager as wm
    mgr = _mgr(isolated, gate={"mode": "enforce"}, max_tickers=40)
    mgr.discovery_config["max_sector_pct"] = 25.0
    monkeypatch.setattr(wm, "stage3_enabled", lambda cfg: stage3)
    _seed_board(mgr, [f"BRD{i}" for i in range(20)] + [f"IN{i}" for i in range(20)])
    entries = mgr._load_watchlist()
    for e in entries:
        e.discovery_score = 90.0 if e.ticker.startswith("BRD") else 50.0
    mgr._save_watchlist(entries)
    mgr._mandate_fit = {f"IN{i}" for i in range(20)}
    mgr.balance_sectors()
    board = _board(mgr)
    assert len(board) == 10 and all(t.startswith("IN") for t in board)


def test_sector_cap_without_a_gate_still_keeps_the_best_scores(isolated):
    mgr = _mgr(isolated, gate=None, max_tickers=40)
    mgr.discovery_config["max_sector_pct"] = 25.0
    _seed_board(mgr, [f"T{i:02d}" for i in range(40)])
    entries = mgr._load_watchlist()
    for i, e in enumerate(entries):
        e.discovery_score = float(i)
    mgr._save_watchlist(entries)
    mgr.balance_sectors()
    assert _board(mgr) == {f"T{i:02d}" for i in range(30, 40)}
