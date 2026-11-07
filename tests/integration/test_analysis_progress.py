"""
Analysis Theater progress channel — the honest event stream (T1+T3).

Law under test: everything in the progress file is real pipeline state, the
stages arrive in pipeline order, streaming deltas land as thinking text, and
a progress failure can never break an analyze.
"""
import json
import time

from unittest.mock import MagicMock

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _alloc_response(plan=None, thinking_events=False):
    body = {"allocation_plan": plan or [], "sells": [], "portfolio_thesis": "Cash is a position too."}
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text=json.dumps(body))]
    resp.stop_reason = "end_turn"
    resp.usage = MagicMock(output_tokens=1234)
    if thinking_events:
        ev1 = MagicMock(type="content_block_delta",
                        delta=MagicMock(type="thinking_delta", thinking="Weighing HIPO vs FSTR on volume confirmation... "))
        ev2 = MagicMock(type="content_block_delta",
                        delta=MagicMock(type="thinking_delta", thinking="The 91-97 band held on both prior wins."))
        ev3 = MagicMock(type="content_block_delta",
                        delta=MagicMock(type="text_delta", text='{"allocation_plan"'))
        resp._stream_events = [ev1, ev2, ev3]
    return resp


def _seed(seed_portfolio):
    return seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )


def test_progress_file_records_real_stage_sequence(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    import analysis_service
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response()
    sp = _seed(seed_portfolio)

    result = analysis_service.analyze(sp.portfolio_id)

    doc = read_progress(sp.portfolio_id)
    assert doc is not None and doc["status"] == "complete"
    names = [s["name"] for s in doc["stages"]]
    # Pipeline order, all real stages present
    for expected in ("watchlist_fresh", "books_loaded", "stops_checked",
                     "scored", "pm_reading", "pm_decided", "done"):
        assert expected in names, f"missing stage {expected} in {names}"
    assert names.index("books_loaded") < names.index("pm_reading") < names.index("pm_decided")

    # Payloads carry real numbers, not decoration
    by_name = {s["name"]: s["payload"] for s in doc["stages"]}
    assert by_name["books_loaded"]["equity"] > 0
    assert by_name["pm_reading"]["prompt_chars"] > 1000
    assert by_name["pm_decided"]["thesis"].startswith("Cash is a position")
    assert doc["mode"] == "full"
    # Observatory contract: the scored stage carries the full cast (list, may
    # be empty here) and books_loaded names the held tickers.
    assert isinstance(by_name["scored"]["cast"], list)
    assert isinstance(by_name["books_loaded"]["held"], list)
    # Debrief contract: done carries the executable action tickets.
    assert isinstance(by_name["done"]["actions"], list)
    assert by_name["done"]["trace_id"] == result["trace_id"]
    assert "." in doc["started_at"], "launch identity needs millisecond precision"


def test_cast_carries_real_moves_and_never_a_fake_flat():
    from analysis_progress import cast_rows

    rows = cast_rows(
        [{"ticker": "UP", "composite_score": 71.26},
         {"ticker": "DOWN", "composite_score": 60},
         {"ticker": "NODATA", "composite_score": 50},
         {"ticker": "UNSEEN", "composite_score": 40}],
        {"UP": "Technology"},
        {"UP": 4.27, "DOWN": -3.14, "NODATA": 0.0},
    )
    assert rows[0] == {"t": "UP", "s": 71.3, "sec": "Technology", "m5": 4.3}
    assert rows[1]["m5"] == -3.1
    # The scorer's 0.0 means it couldn't compute a move, so it is unknown.
    assert rows[2]["m5"] is None
    assert rows[3]["m5"] is None
    assert len(cast_rows([{"ticker": "A"}] * 5, {}, {}, limit=3)) == 3


def test_streaming_thinking_lands_in_progress_file(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    import analysis_service
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response(thinking_events=True)
    sp = _seed(seed_portfolio)

    analysis_service.analyze(sp.portfolio_id)

    doc = read_progress(sp.portfolio_id)
    assert "Weighing HIPO vs FSTR" in doc["thinking"], "thinking summaries did not stream"
    assert "91-97 band" in doc["thinking"]


def test_stale_watchlist_scan_appears_in_progress(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
    monkeypatch,
):
    """A stale watchlist triggers the pre-analyze discovery scan, and the scan
    is real pipeline work — so it must land in the theater's stage feed:
    scan_started (with the true age) before the refresh, watchlist_refreshed
    (with real stats) after, and both before the books ever load."""
    import os
    import time as _time

    import analysis_service
    import watchlist_manager
    from analysis_progress import read_progress, emit_stage

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response()
    sp = _seed(seed_portfolio)

    # Age the watchlist past the 2h staleness threshold.
    old = _time.time() - 3 * 3600
    os.utime(sp.watchlist_path(), (old, old))

    def _fake_update_watchlist(run_discovery=True, portfolio_id=None, full_universe=False):
        # Stand-in for discovery: emit one deep scan stage the way
        # stock_discovery does, then return real-shaped stats.
        emit_stage("scan_universe", tickers=812)
        sp.watchlist_path().touch()  # a real refresh renews the mtime
        return {"discovered": 42, "total_active": 30}

    monkeypatch.setattr(watchlist_manager, "update_watchlist", _fake_update_watchlist)

    analysis_service.analyze(sp.portfolio_id)

    doc = read_progress(sp.portfolio_id)
    assert doc["status"] == "complete"
    names = [s["name"] for s in doc["stages"]]
    assert names.index("scan_started") < names.index("scan_universe") \
        < names.index("watchlist_refreshed") < names.index("books_loaded")
    assert "watchlist_fresh" not in names, "stale run must not claim freshness"

    by_name = {s["name"]: s["payload"] for s in doc["stages"]}
    assert by_name["scan_started"]["previous_age_hours"] >= 2.9
    assert by_name["watchlist_refreshed"]["discovered"] == 42
    assert by_name["watchlist_refreshed"]["active"] == 30


def test_scan_failure_is_honest_and_nonfatal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
    monkeypatch,
):
    """Discovery dying mid-scan must surface as scan_failed in the feed while
    the analyze itself continues on the existing watchlist (existing policy)."""
    import os
    import time as _time

    import analysis_service
    import watchlist_manager
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response()
    sp = _seed(seed_portfolio)

    old = _time.time() - 3 * 3600
    os.utime(sp.watchlist_path(), (old, old))

    def _boom(run_discovery=True, portfolio_id=None, full_universe=False):
        raise RuntimeError("yahoo throttled")

    monkeypatch.setattr(watchlist_manager, "update_watchlist", _boom)

    analysis_service.analyze(sp.portfolio_id)

    doc = read_progress(sp.portfolio_id)
    assert doc["status"] == "complete"  # analyze survived the scan failure
    names = [s["name"] for s in doc["stages"]]
    assert "scan_started" in names
    assert "scan_failed" in names
    assert "watchlist_refreshed" not in names, "failed scan must not claim a rebuild"


def test_counter_lands_in_progress_file(seed_portfolio):
    """emit_counter overwrites in place and survives the flush throttle
    (the next stage() force-flushes whatever the counter left in memory)."""
    from analysis_progress import activate, deactivate, emit_counter, read_progress

    sp = _seed(seed_portfolio)
    emitter, token = activate(sp.portfolio_id, "full")
    try:
        emit_counter("scoring", 5, 812)
        emit_counter("scoring", 214, 812)  # overwrites, throttled flush is fine
        emitter.stage("scan_scored", scored=812, candidates=57)
    finally:
        deactivate(token)

    doc = read_progress(sp.portfolio_id)
    assert doc["counters"]["scoring"] == {"current": 214, "total": 812}


def test_previous_run_candidates_carried_forward(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Ghost rings: a new run's doc remembers the previous run's cast."""
    import analysis_service
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response()
    sp = _seed(seed_portfolio)

    analysis_service.analyze(sp.portfolio_id)
    first = read_progress(sp.portfolio_id)
    assert first["previous"] is None  # nothing before the first run

    mock_anthropic.next_response = _alloc_response()
    analysis_service.analyze(sp.portfolio_id, force=True)
    second = read_progress(sp.portfolio_id)
    assert second["previous"] is not None
    assert second["previous"]["started_at"] == first["started_at"]
    assert isinstance(second["previous"]["candidates"], list)


def test_failed_run_is_marked_failed(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Allocator dies → mechanical fallback → run still completes (fallback is
    a valid outcome, not a crash) but the fallback stage trail shows it."""
    import analysis_service
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.side_effect = RuntimeError("api down")
    sp = _seed(seed_portfolio)

    result = analysis_service.analyze(sp.portfolio_id)
    assert result.get("ai_mode") == "mechanical_fallback"
    doc = read_progress(sp.portfolio_id)
    assert doc["status"] == "complete"  # pipeline completed via fallback
    names = [s["name"] for s in doc["stages"]]
    assert "pm_decided" not in names, "fallback run must not claim a PM decision"


def test_cached_result_marks_done_without_rerunning(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    import analysis_service
    from analysis_progress import read_progress

    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    mock_anthropic.next_response = _alloc_response()
    sp = _seed(seed_portfolio)

    analysis_service.analyze(sp.portfolio_id)
    n_calls = len(mock_anthropic.calls)
    analysis_service.analyze(sp.portfolio_id)  # within cooldown
    assert len(mock_anthropic.calls) == n_calls

    doc = read_progress(sp.portfolio_id)
    assert doc["status"] == "complete"
    assert doc["stages"][-1]["payload"].get("cached") is True
    assert doc["stages"][-1]["payload"]["trace_id"]


def test_progress_endpoint_serves_doc_and_idle(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app
    from api import deps as api_deps

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    try:
        sp = _seed(seed_portfolio)
        client = TestClient(app)
        r = client.get(f"/api/{sp.portfolio_id}/analyze/progress")
        assert r.status_code == 200
        assert r.json()["status"] == "idle"
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def test_pending_endpoint_serves_slot_and_empty(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """GET /analyze/pending rehydrates the dashboard after a reload: the
    un-executed slot comes back verbatim; no slot → {'pending': False}."""
    from fastapi.testclient import TestClient
    from api.main import app
    from api import deps as api_deps

    import analysis_service

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    try:
        mock_yfinance.prices = {}
        mock_public_com.prices = {}
        mock_anthropic.next_response = _alloc_response()
        sp = _seed(seed_portfolio)
        client = TestClient(app)

        r = client.get(f"/api/{sp.portfolio_id}/analyze/pending")
        assert r.status_code == 200 and r.json() == {"pending": False}

        analysis_service.analyze(sp.portfolio_id)
        r = client.get(f"/api/{sp.portfolio_id}/analyze/pending")
        assert r.status_code == 200
        body = r.json()
        assert "summary" in body and "timestamp" in body
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def test_typical_call_ms_from_traces(seed_portfolio):
    """Percentiles come from the portfolio's own decision traces."""
    import json as _json
    from analysis_progress import _typical_call_ms

    sp = _seed(seed_portfolio)
    ddir = sp.portfolio_dir / "decisions"
    ddir.mkdir(exist_ok=True)
    for i, dur in enumerate([30_000, 45_000, 60_000, 75_000, 90_000]):
        (ddir / f"{sp.portfolio_id}_2026070{i}_090000_ab{i:02d}.json").write_text(
            _json.dumps({"steps": [{"step_name": "ai_allocator_call", "duration_ms": dur}]})
        )
    t = _typical_call_ms(sp.portfolio_id)
    assert t is not None and t["n"] == 5
    assert t["p25"] <= t["p50"] <= t["p75"] <= t["p90"]
    assert 30_000 <= t["p50"] <= 90_000


# ── Orphan detection ─────────────────────────────────────────────────────────
# Law: `status: "running"` is only ever cleared from INSIDE the running process
# (done()/failed()). A process that dies abruptly — OOM kill, uvicorn restart,
# SIGKILL — leaves the doc frozen at "running" forever, and every consumer
# (Control Room Analyze button, fleet_status.analyzing) reads that as a live
# run and locks the desk out. The read path must decide liveness itself.


def _write_running_doc(tmp_path, monkeypatch, pid=None, age_s=0.0):
    """Plant a `running` progress doc for a fake desk and point the module at it."""
    import os
    import analysis_progress

    monkeypatch.setattr(analysis_progress, "DATA_DIR", tmp_path)
    pdir = tmp_path / "portfolios" / "orphan-desk"
    pdir.mkdir(parents=True, exist_ok=True)
    doc = {
        "portfolio_id": "orphan-desk",
        "mode": "full",
        "status": "running",
        "started_at": "2026-08-05T11:16:37.581",
        "stages": [{"name": "pm_reading", "at_ms": 105630, "payload": {}}],
        "thinking": "",
        "output_chars": 0,
        "counters": {},
        "previous": None,
    }
    if pid is not None:
        doc["pid"] = pid
    p = pdir / ".analyze_progress.json"
    p.write_text(json.dumps(doc))
    if age_s:
        old = time.time() - age_s
        os.utime(p, (old, old))
    return p


def _dead_pid():
    """A PID that is certain to be gone: run a child to completion and reap it.

    subprocess, not os.fork() — pytest runs multi-threaded and forking a
    threaded process can deadlock in the child.
    """
    import subprocess
    import sys
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    return proc.pid


def test_running_doc_from_a_dead_process_reads_as_failed(tmp_path, monkeypatch):
    """The MAX incident (2026-08-05): the analyze process died mid-PM-call and
    the doc said `running` for 24h, disabling the desk's Analyze button."""
    from analysis_progress import read_progress

    _write_running_doc(tmp_path, monkeypatch, pid=_dead_pid())

    doc = read_progress("orphan-desk")
    assert doc is not None
    assert doc["status"] == "failed", "a dead process must not read as a live run"
    assert doc.get("orphaned") is True
    assert doc["stages"][-1]["name"] == "failed"


def test_running_doc_with_no_heartbeat_reads_as_failed(tmp_path, monkeypatch):
    """Legacy docs carry no pid — a doc that has not been flushed in longer
    than the analyze lock's own stale window is not a live run either."""
    from analysis_progress import read_progress, ORPHAN_HEARTBEAT_SECONDS

    _write_running_doc(tmp_path, monkeypatch, pid=None, age_s=ORPHAN_HEARTBEAT_SECONDS + 60)

    doc = read_progress("orphan-desk")
    assert doc["status"] == "failed"
    assert doc.get("orphaned") is True


def test_live_run_is_left_alone(tmp_path, monkeypatch):
    """A genuinely running analyze — our own live pid, ticking heartbeat —
    must still read as running. False orphaning would let the operator launch
    a duplicate PM call on top of one already in flight."""
    import os
    from analysis_progress import read_progress

    _write_running_doc(tmp_path, monkeypatch, pid=os.getpid(), age_s=0.0)

    doc = read_progress("orphan-desk")
    assert doc["status"] == "running"
    assert "orphaned" not in doc


def test_stale_heartbeat_orphans_even_a_live_pid(tmp_path, monkeypatch):
    """PID reuse means an *alive* pid proves nothing on its own. A doc that
    stopped ticking past the stale window is dead regardless — the same
    threshold at which analysis_service already lets the lock be stolen."""
    import os
    from analysis_progress import read_progress, ORPHAN_HEARTBEAT_SECONDS

    _write_running_doc(tmp_path, monkeypatch, pid=os.getpid(),
                       age_s=ORPHAN_HEARTBEAT_SECONDS + 60)

    doc = read_progress("orphan-desk")
    assert doc["status"] == "failed"


def test_orphan_check_never_masks_a_finished_run(tmp_path, monkeypatch):
    """complete/failed docs pass through untouched, however old."""
    import os
    from analysis_progress import read_progress

    p = _write_running_doc(tmp_path, monkeypatch, pid=_dead_pid(), age_s=86_400)
    doc = json.loads(p.read_text())
    doc["status"] = "complete"
    p.write_text(json.dumps(doc))
    old = time.time() - 86_400
    os.utime(p, (old, old))

    out = read_progress("orphan-desk")
    assert out["status"] == "complete"
    assert "orphaned" not in out


def test_emitter_records_its_pid(tmp_path, monkeypatch):
    """Liveness needs an owner on the doc; without it only the heartbeat
    fallback works and a fast crash stays 'running' for the full window."""
    import os
    import analysis_progress

    monkeypatch.setattr(analysis_progress, "DATA_DIR", tmp_path)
    em = analysis_progress.ProgressEmitter("orphan-desk", "full")
    doc = json.loads(em.path.read_text())
    assert doc["pid"] == os.getpid()


def test_orphaned_run_clears_the_fleet_analyzing_flag(tmp_path, monkeypatch):
    """The second consumer: fleet_status.analyzing feeds the desk tiles and
    the Control Room button state through the same read seam."""
    from fleet_status import _running_analyses

    _write_running_doc(tmp_path, monkeypatch, pid=_dead_pid())
    assert _running_analyses("orphan-desk") == []
