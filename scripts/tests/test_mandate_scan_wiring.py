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
    import watchlist_manager as wm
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
    import watchlist_manager as wm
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
