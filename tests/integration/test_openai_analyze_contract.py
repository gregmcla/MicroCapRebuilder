"""Real Analyze service and OpenAI SDK, synthetic HTTP/prices/books only."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "tests"))

from openai_sse import client_for_events, stream_events
from fixtures.mock_responses import ai_allocator_buy_basket
from test_analyze_pipeline import _bars, _wl_entry


@pytest.mark.parametrize("terminal,receipt_failure,tail_failure", [
    ("completed", False, False),
    ("completed", True, False),
    ("completed", False, True),
    ("incomplete", False, False),
    ("eof", False, False),
])
def test_openai_analyze_preserves_books_and_requires_a_complete_plan(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off, mock_bars, mock_info_prewarm,
    monkeypatch, terminal, receipt_failure, tail_failure,
):
    import ai_allocator
    import analysis_service
    from decision_trace import DecisionTrace

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 100.0}
    mock_public_com.prices = dict(mock_yfinance.prices)
    for ticker in ("AAPL", "MSFT"):
        mock_info_prewarm.info[ticker] = {"sector": "Technology", "marketCap": 5_000_000_000}
    for ticker in ("AAPL", "MSFT"):
        bars = _bars([90.0 + i * 0.3 for i in range(70)])
        mock_bars.bars[ticker] = bars
        mock_bars.bars_by_period[(ticker, "3mo")] = bars
        mock_bars.bars_by_period[(ticker, "1y")] = bars
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={
            "ai_driven": True, "ai_provider": "openai", "ai_model": "gpt-test",
            "ai_effort": "high", "full_watchlist_prompt": False,
            "enhanced_trading": {"enable_layers": False},
        },
        positions=[], transactions=[],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )
    books = {path: path.read_bytes() for path in (sp.positions_path(), sp.transactions_path())}
    requests = []
    factory = ai_allocator_buy_basket(["AAPL", "MSFT"], shares_each=10, price_each=100.0)
    def wire(request):
        plan = factory(messages=[{"role": "user", "content": request["input"]}]).content[0].text
        return stream_events(terminal=terminal, text=plan,
                             reason="max_output_tokens" if terminal == "incomplete" else None)
    monkeypatch.setattr(ai_allocator, "get_openai_client", lambda: client_for_events(
        wire, requests=requests, interrupt="read_error" if tail_failure else False,
    ))
    if receipt_failure:
        real_add = DecisionTrace.add_step
        def add_step(trace, step):
            if step.step_name == "ai_allocator_call":
                raise OSError("synthetic receipt storage failure")
            return real_add(trace, step)
        monkeypatch.setattr(DecisionTrace, "add_step", add_step)

    result = analysis_service.analyze(sp.portfolio_id)
    assert len(requests) == 1  # No generation recovery or paid/network calls.
    assert requests[0]["json"]["model"] == "gpt-test"
    assert requests[0]["json"]["max_output_tokens"] == 32000
    assert requests[0]["json"]["store"] is False
    assert all(path.read_bytes() == before for path, before in books.items())
    assert not (sp.portfolio_dir / "journal.md").exists()
    saved = json.loads(sp.last_analysis_path().read_text())
    if terminal == "completed":
        assert result["ai_mode"] == "openai"
        buys = [action for action in result["reviewed_actions"]
                if action["original"]["action_type"] == "BUY"]
        assert {action["original"]["ticker"] for action in buys} == {"AAPL", "MSFT"}
        assert all(action["original"]["proposal_id"] for action in buys)
        assert saved["ai_mode"] == "openai"
        assert len(saved["approved"]) == 2
    else:
        assert result["ai_mode"] == "mechanical_fallback"
        assert result["reviewed_actions"] == []
        assert saved["approved"] == []


def test_isolated_api_health_endpoint():
    from fastapi.testclient import TestClient
    from api.main import app
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
