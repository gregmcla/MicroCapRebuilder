"""
Analysis Theater progress channel — the honest event stream (T1+T3).

Law under test: everything in the progress file is real pipeline state, the
stages arrive in pipeline order, streaming deltas land as thinking text, and
a progress failure can never break an analyze.
"""
import json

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

    analysis_service.analyze(sp.portfolio_id)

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
