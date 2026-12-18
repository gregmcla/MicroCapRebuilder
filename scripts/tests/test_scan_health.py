#!/usr/bin/env python3
"""The Scan Contract: a scan self-reports health mechanically, and a degraded
scan is a named, machine-detectable fact — not silence.

Motivating incident (2026-07-23): max scanned at 24% coverage, lost 56% of its
board, and `.scan_health.json` said `degraded: false`. The four legacy
degradation criteria were all structurally blind to partial coverage. These
gates are calibrated so that morning's scan reads DEGRADED and a normal ~54%
scan reads HEALTHY.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scan_health as sh
from watchlist_manager import _legacy_scan_reasons


# ── gate evaluation (pure) ─────────────────────────────────────────────────────

def _cfg(**over):
    c = dict(sh.DEFAULTS)
    c.update(over)
    return c


def test_this_mornings_collapse_reads_degraded():
    # max, 2026-07-23 AM: 733/3000 bars, board 495 -> 220, against a ~50% median.
    health = {"universe": 3000, "bars_covered": 733, "scored": 733,
              "board_before": 495, "board_after": 220,
              "elapsed_seconds": 120, "thread_delta": 3}
    medians = {"coverage_pct": 0.50, "scored_ratio": 0.50}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=120)
    assert status == sh.STATUS_DEGRADED
    assert any("coverage" in r for r in reasons), reasons
    assert any("board" in r for r in reasons), reasons


def test_a_normal_54pct_scan_reads_healthy():
    # The good afternoon scan: 1643/3000 bars, board 431 -> 397.
    health = {"universe": 3000, "bars_covered": 1643, "scored": 1621,
              "board_before": 431, "board_after": 397,
              "elapsed_seconds": 238, "thread_delta": 2}
    medians = {"coverage_pct": 0.50, "scored_ratio": 0.48}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=238)
    assert status == sh.STATUS_HEALTHY, reasons


def test_g1_absolute_floor_catches_catastrophe_with_no_history():
    # New desk, no median: only the absolute floor applies. 5% coverage fails.
    health = {"universe": 3000, "bars_covered": 150, "scored": 150,
              "board_before": None, "board_after": 40,
              "elapsed_seconds": 30, "thread_delta": 1}
    status, reasons = sh.evaluate_gates(health, {}, _cfg(), elapsed=30)
    assert status == sh.STATUS_DEGRADED
    assert any("coverage" in r for r in reasons)


def test_g1_relative_gate_catches_a_desk_specific_collapse():
    # 40% coverage would pass the 30% absolute floor, but it's far below this
    # desk's own 80% norm -> relative gate fires.
    health = {"universe": 3000, "bars_covered": 1200, "scored": 1200,
              "board_before": 400, "board_after": 380,
              "elapsed_seconds": 60, "thread_delta": 1}
    medians = {"coverage_pct": 0.80, "scored_ratio": 0.80}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=60)
    assert status == sh.STATUS_DEGRADED
    assert any("coverage" in r for r in reasons)


def test_g3_board_delta_gate():
    # Good coverage but the board swung 40% -> flag it.
    health = {"universe": 3000, "bars_covered": 1600, "scored": 1600,
              "board_before": 400, "board_after": 240,
              "elapsed_seconds": 60, "thread_delta": 1}
    medians = {"coverage_pct": 0.50, "scored_ratio": 0.50}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=60)
    assert status == sh.STATUS_DEGRADED
    assert any("board" in r for r in reasons)


def test_g4_wall_clock_budget():
    health = {"universe": 3000, "bars_covered": 1600, "scored": 1600,
              "board_before": 400, "board_after": 390,
              "elapsed_seconds": 400, "thread_delta": 1}
    medians = {"coverage_pct": 0.50, "scored_ratio": 0.50}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(budget_seconds=240), elapsed=400)
    assert status == sh.STATUS_DEGRADED
    assert any("budget" in r or "wall" in r.lower() for r in reasons)


def test_g6_thread_leak_gate():
    health = {"universe": 3000, "bars_covered": 1600, "scored": 1600,
              "board_before": 400, "board_after": 390,
              "elapsed_seconds": 60, "thread_delta": 200}
    medians = {"coverage_pct": 0.50, "scored_ratio": 0.50}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=60)
    assert status == sh.STATUS_DEGRADED
    assert any("thread" in r for r in reasons)


def test_healthy_when_all_gates_pass():
    health = {"universe": 3000, "bars_covered": 2700, "scored": 2650,
              "board_before": 400, "board_after": 410,
              "elapsed_seconds": 30, "thread_delta": 2}
    medians = {"coverage_pct": 0.85, "scored_ratio": 0.85}
    status, reasons = sh.evaluate_gates(health, medians, _cfg(), elapsed=30)
    assert status == sh.STATUS_HEALTHY
    assert reasons == []


def test_intentionally_narrow_universe_is_not_a_legacy_failure():
    # quiet-strength's mandate produces an 89-name universe. A complete scan
    # with a healthy 39-name board must not fail a generic 150-name threshold.
    assert _legacy_scan_reasons({"universe": 89, "total_active": 39}) == []


def test_concentrated_desk_needs_two_benches_not_generic_thirty():
    config = {"max_positions": 5}
    assert sh.minimum_healthy_board(config) == 10
    assert _legacy_scan_reasons(
        {"universe": 86, "total_active": 11}, config) == []
    assert "watchlist thin (9)" in _legacy_scan_reasons(
        {"universe": 86, "total_active": 9}, config)


def test_still_valid_legacy_failures_remain_visible():
    reasons = _legacy_scan_reasons({
        "discovery_error": "provider unavailable",
        "degraded_scan": True,
        "total_active": 12,
    })
    assert any("discovery error" in reason for reason in reasons)
    assert any("board preserved" in reason for reason in reasons)
    assert any("watchlist thin (12)" in reason for reason in reasons)


# ── lifecycle: begin / heartbeat / finish (writes files) ───────────────────────

def test_begin_writes_running_status(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("max", universe_intended=3000, board_before=431, config={})
    h = sh.read("max")
    assert h["status"] == sh.STATUS_RUNNING
    assert h["universe"] == 3000
    assert h["board_before"] == 431
    assert h["pid"] > 0
    assert h["started_at"] and h["deadline_at"]


def test_degraded_or_thin_desk_requires_full_universe_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("degraded", universe_intended=100, board_before=40, config={})
    sh.abort("degraded", "provider failure")
    assert "previous scan status" in sh.recovery_reason("degraded")

    sh.begin("thin", universe_intended=100, board_before=2, config={})
    sh.finish("thin", bars_covered=100, scored=100, board_after=2,
              force_rebuild=True, config={})
    assert "thin" in sh.recovery_reason("thin")

    sh.begin("healthy", universe_intended=100, board_before=40, config={})
    sh.finish("healthy", bars_covered=100, scored=100, board_after=40, config={})
    assert sh.recovery_reason("healthy") is False


def test_full_rebuild_exempts_only_expected_board_delta():
    health = {"universe": 100, "bars_covered": 20, "scored": 20,
              "board_before": 2, "board_after": 50,
              "force_rebuild": True, "thread_delta": 0}
    status, reasons = sh.evaluate_gates(health, {}, _cfg(), elapsed=1)
    assert status == sh.STATUS_DEGRADED
    assert any("coverage" in reason for reason in reasons)
    assert not any("board" in reason for reason in reasons)


def test_finish_evaluates_and_appends_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("max", universe_intended=3000, board_before=431, config={})
    sh.finish("max", bars_covered=1643, scored=1621, survivors=1643,
              candidates=1504, board_after=397, config={},
              warnings=["12 tail names excluded"], degraded_survivors=12,
              eligible_candidates=397, planned_board=397)
    h = sh.read("max")
    assert h["status"] in (sh.STATUS_HEALTHY, sh.STATUS_DEGRADED)
    assert h["bars_covered"] == 1643
    assert h["finished_at"]
    # Back-compat keys the rest of the system reads.
    assert "degraded" in h and "reasons" in h and "watchlist_active" in h
    assert h["watchlist_active"] == 397
    assert h["degraded"] == (h["status"] == sh.STATUS_DEGRADED)
    assert h["warnings"] == ["12 tail names excluded"]
    # History appended.
    hist = sh.history_path("max")
    assert hist.exists()
    rows = [json.loads(l) for l in hist.read_text().splitlines() if l.strip()]
    assert len(rows) == 1 and rows[0]["bars_covered"] == 1643
    assert rows[0]["warnings"] == ["12 tail names excluded"]
    assert rows[0]["degraded_survivors"] == 12
    assert rows[0]["eligible_candidates"] == 397


def test_trailing_medians_uses_only_healthy_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # Three healthy scans + one degraded; the degraded one must not drag the median.
    for cov in (1500, 1600, 1700):
        sh.begin("d", universe_intended=3000, board_before=400, config={})
        sh.finish("d", bars_covered=cov, scored=cov, survivors=cov,
                  candidates=cov, board_after=400, config={})
    sh.begin("d", universe_intended=3000, board_before=400, config={})
    sh.finish("d", bars_covered=100, scored=100, survivors=100,
              candidates=100, board_after=400, config={})  # degraded
    m = sh.trailing_medians("d", n=5)
    # median coverage of the 3 healthy scans ≈ 1600/3000 = 0.533
    assert 0.45 < m["coverage_pct"] < 0.60, m


def test_is_stalled_detects_a_silent_running_scan():
    from datetime import datetime, timedelta
    started = datetime(2026, 7, 23, 12, 0, 0)
    health = {"status": sh.STATUS_RUNNING,
              "heartbeat_at": started.isoformat(),
              "stage": "prewarm"}
    now = started + timedelta(seconds=200)
    stalled = sh.is_stalled(health, now=now, gap_seconds=120)
    assert stalled  # 200s of silence > 120s gap
    # A fresh heartbeat is not stalled.
    health["heartbeat_at"] = (now).isoformat()
    assert not sh.is_stalled(health, now=now, gap_seconds=120)


def test_coverage_degraded_preserves_board_on_partial_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # Build 3 healthy-history scans at ~54% so a median exists.
    for cov in (1600, 1620, 1640):
        sh.begin("max", universe_intended=3000, board_before=400, config={})
        sh.finish("max", bars_covered=cov, scored=cov, survivors=cov,
                  candidates=cov, board_after=400, config={})
    # Now a running scan at 24% coverage — must be judged degraded (board preserved).
    sh.begin("max", universe_intended=3000, board_before=400, config={})
    sh.heartbeat("max", "bars_ready", universe=3000, bars_covered=733)
    reason = sh.coverage_degraded("max", config={})
    assert reason and "coverage" in reason, reason

    # A 54% scan against the same median is NOT degraded.
    sh.begin("max", universe_intended=3000, board_before=400, config={})
    sh.heartbeat("max", "bars_ready", universe=3000, bars_covered=1643)
    assert sh.coverage_degraded("max", config={}) is False


def test_coverage_degraded_absolute_floor_no_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("new", universe_intended=1000, board_before=None, config={})
    sh.heartbeat("new", "bars_ready", universe=1000, bars_covered=200)  # 20% < 30% floor
    assert sh.coverage_degraded("new", config={})
    sh.begin("new2", universe_intended=1000, board_before=None, config={})
    sh.heartbeat("new2", "bars_ready", universe=1000, bars_covered=500)  # 50% > floor, no history
    assert sh.coverage_degraded("new2", config={}) is False


def test_aborted_scan_is_visible(tmp_path, monkeypatch):
    """A begin() with no finish() (killed scan) leaves status=running, which
    read+is_stalled surfaces as a problem instead of reverting to 'idle'."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("max", universe_intended=3000, board_before=431, config={})
    h = sh.read("max")
    assert h["status"] == sh.STATUS_RUNNING  # never silently 'idle'


def _held_threads(n, name=None):
    """n live threads blocked until the returned release() is called."""
    import threading
    stop = threading.Event()
    ts = [threading.Thread(target=stop.wait, daemon=True, name=name) for _ in range(n)]
    for t in ts:
        t.start()

    def release():
        stop.set()
        for t in ts:
            t.join(timeout=2)
    return release


def test_api_request_workers_are_not_a_thread_leak(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "history_path", lambda pid: tmp_path / "history.jsonl")
    store = {}
    monkeypatch.setattr(sh, "_write", lambda pid, h: store.__setitem__(pid, dict(h)))
    monkeypatch.setattr(sh, "read", lambda pid: dict(store[pid]) if pid in store else None)
    sh.begin("d", 100, 10)
    release = _held_threads(12, name="AnyIO worker thread")
    try:
        h = sh.finish("d", bars_covered=100, board_after=10)
    finally:
        release()
    assert h["thread_delta"] == 0
    assert h["status"] == sh.STATUS_HEALTHY, h["reasons"]


def test_download_threads_that_outlive_a_scan_still_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "history_path", lambda pid: tmp_path / "history.jsonl")
    store = {}
    monkeypatch.setattr(sh, "_write", lambda pid, h: store.__setitem__(pid, dict(h)))
    monkeypatch.setattr(sh, "read", lambda pid: dict(store[pid]) if pid in store else None)
    sh.begin("d", 100, 10)
    release = _held_threads(12)
    try:
        h = sh.finish("d", bars_covered=100, board_after=10)
    finally:
        release()
    assert h["thread_delta"] == 12
    assert h["status"] == sh.STATUS_DEGRADED
    assert any("thread leak" in r for r in h["reasons"])


def test_the_worker_name_matches_the_real_server_pool():
    """Pins the name to anyio itself, so an upgrade that renames it fails here."""
    import threading

    import anyio

    async def main():
        return await anyio.to_thread.run_sync(lambda: threading.current_thread().name)

    assert anyio.run(main).startswith(sh._SERVER_WORKER_PREFIX)


# ── screener search names (2026-11-09) ───────────────────────────────────────

def test_screener_names_land_on_a_running_scan_and_survive_finish(tmp_path, monkeypatch):
    import scan_health as sh
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    names = {"translated": [{"kind": "sector", "given": "Financials", "yahoo": ["Financial Services"]}],
             "unmatched": [{"kind": "industry", "given": "Payroll & HR Services"}],
             "sector_added": [{"industry": "Insurance Brokers", "sector": "Financial Services"}]}

    sh.begin("desk", universe_intended=10, board_before=5)
    assert sh.record_screener_names("desk", names) is True
    sh.finish("desk", board_after=5, bars_covered=10, scored=10)

    assert sh.read("desk")["screener_names"] == names


def test_screener_names_never_rewrite_a_finished_or_missing_record(tmp_path, monkeypatch):
    import scan_health as sh
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    names = {"translated": [], "unmatched": [{"kind": "sector", "given": "X"}]}

    assert sh.record_screener_names("nobody", names) is False
    sh.begin("desk", universe_intended=10, board_before=5)
    sh.finish("desk", board_after=5, bars_covered=10, scored=10)
    before = sh.read("desk")
    assert sh.record_screener_names("desk", names) is False
    assert sh.read("desk") == before


def test_a_new_scan_starts_without_the_last_scans_names(tmp_path, monkeypatch):
    import scan_health as sh
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("desk", universe_intended=10, board_before=5)
    sh.record_screener_names("desk", {"translated": [], "unmatched": [{"kind": "sector", "given": "X"}]})
    sh.begin("desk", universe_intended=10, board_before=5)
    assert "screener_names" not in sh.read("desk")


# ── mandate gate block ─────────────────────────────────────────────────────────

_BASE_ROW_KEYS = {
    "finished_at", "status", "universe", "bars_covered", "scored", "survivors", "candidates",
    "board_after", "elapsed_seconds", "degraded", "warnings", "degraded_survivors",
    "eligible_candidates", "planned_board", "metadata_classified_pct"}


def _finish_row(pid, **kw):
    sh.begin(pid, universe_intended=3000, board_before=400, config={})
    sh.finish(pid, bars_covered=1600, scored=1600, survivors=1600, candidates=1500,
              board_after=400, config={}, **kw)


def _history_rows(pid):
    return [json.loads(l) for l in sh.history_path(pid).read_text().splitlines() if l.strip()]


def test_history_row_has_no_mandate_key_when_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _finish_row("d")
    assert set(_history_rows("d")[0]) == _BASE_ROW_KEYS
    assert "mandate" not in sh.read("d")


def test_history_row_keeps_mandate_block(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    block = {"mode": "enforce", "status": "pass", "eligible": 77, "dna_hash": "abc"}
    _finish_row("d", mandate=block)
    assert _history_rows("d")[0]["mandate"] == block
    assert sh.read("d")["mandate"] == block


def test_mandate_history_skips_degraded_and_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _finish_row("d")                                              # no block
    _finish_row("d", mandate={"status": "pass", "eligible": 50})  # kept
    sh.begin("d", universe_intended=3000, board_before=400, config={})
    sh.finish("d", bars_covered=100, scored=100, survivors=100, candidates=100, board_after=400,
              config={}, mandate={"status": "pass", "eligible": 9})   # degraded run: skipped
    _finish_row("d", mandate={"status": "pass", "eligible": 60})
    assert [b["eligible"] for b in sh.mandate_history("d")] == [50, 60]
    assert [b["eligible"] for b in sh.mandate_history("d", n=1)] == [60]
    assert sh.mandate_history("never-scanned") == []


def test_mandate_history_survives_a_garbled_history_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _finish_row("d", mandate={"status": "pass", "eligible": 50})
    with sh.history_path("d").open("a") as fh:
        fh.write("{garbled\n[1]\n")
    assert len(sh.mandate_history("d")) == 1


def test_mandate_threads_not_counted_as_leak(tmp_path, monkeypatch):
    import threading
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    sh.begin("d", universe_intended=3000, board_before=400, config={})
    stop = threading.Event()
    threads = [threading.Thread(target=stop.wait, name=n, daemon=True)
               for n in ("mandate-pass-d", "mandate-judge_0", "mandate-judge_1")]
    for t in threads:
        t.start()
    try:
        sh.finish("d", bars_covered=1600, scored=1600, survivors=1600, candidates=1500,
                  board_after=400, config={})
        assert sh.read("d")["thread_delta"] == 0
    finally:
        stop.set()
        for t in threads:
            t.join(2)
