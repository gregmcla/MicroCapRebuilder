"""Talk First, Task 2.5: the active plan steers exactly one Analyze, end to end.

A seeded AI desk under MCR_DATA_DIR, the PM stubbed (no model call). The plan is
read by run_unified_analysis, passed to the allocator, retired by
compare-and-swap once the PM output parsed, and recorded as steered in the slot,
the pending journal, the decision trace and its index line.
"""
import json
from datetime import datetime, timedelta

import pytest

from fixtures.mock_responses import _wrap, ai_allocator_buy_basket, ai_allocator_failure_factory
from test_analyze_pipeline import _bars, _wl_entry

LIMIT = {"text": "Leave HELDX alone", "tickers": ["HELDX"]}
GOAL = {"text": "Find one more technology name", "tickers": []}

RESPONSE = {"limits": [{"item": 1, "status": "followed", "why": "HELDX was left alone."}],
            "goals": [{"item": 1, "status": "done", "why": "AAPL is a technology name."}],
            "departures": []}


def _position(ticker):
    return {"ticker": ticker, "shares": 50, "avg_cost_basis": 90.0, "current_price": 100.0,
            "market_value": 5_000.0, "unrealized_pnl": 500.0, "unrealized_pnl_pct": 11.1,
            "stop_loss": 80.0, "take_profit": 130.0,
            "entry_date": (datetime.now() - timedelta(days=12)).date().isoformat(),
            "day_change": 0.0, "day_change_pct": 0.0, "price_high": 100.0}


def _buy_row(ticker):
    day = (datetime.now() - timedelta(days=12)).date()
    return {"transaction_id": f"seed-{ticker}", "date": f"{day}T09:30:00", "ticker": ticker,
            "action": "BUY", "shares": 50, "price": 90.0, "total_value": 4_500.0,
            "stop_loss": 80.0, "take_profit": 130.0, "reason": "SIGNAL", "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1, "trade_rationale": "{}"}


def _with_plan_response(base, response=RESPONSE, on_call=None):
    """Wrap a prompt-aware canned PM so its JSON carries a plan_response."""
    def _factory(**kwargs):
        if on_call is not None:
            on_call(kwargs)
        resp = base(**kwargs) if getattr(base, "_mcr_prompt_factory", False) else base
        body = json.loads(resp.content[0].text)
        if response is not None:
            body["plan_response"] = response
        return _wrap(json.dumps(body))
    _factory._mcr_prompt_factory = True
    return _factory


@pytest.fixture
def desk(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
         mock_bars, mock_info_prewarm):
    for t in ("AAPL", "MSFT", "HELDX"):
        bars = _bars([90.0 + i * 0.15 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    prices = {"AAPL": 100.0, "MSFT": 100.0, "HELDX": 100.0}
    mock_yfinance.prices = dict(prices)
    mock_public_com.prices = dict(prices)
    mock_anthropic.next_response = _with_plan_response(
        ai_allocator_buy_basket(["AAPL"], shares_each=10, price_each=100.0))
    return seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False,
                          "enhanced_trading": {"enable_layers": False}},
        positions=[_position("HELDX")], transactions=[_buy_row("HELDX")],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
    )


def _approve(pid, **kw):
    import talk_plan
    return talk_plan.approve(pid, {"limits": [LIMIT], "goals": [GOAL], "notes": ""}, **kw)


def _prompts(mock_anthropic):
    return [str(m.get("content")) for call in mock_anthropic.calls for m in (call.get("messages") or [])]


def _index_lines(sp):
    path = sp.portfolio_dir / "decisions" / ".index.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _analyze(pid, **kw):
    import analysis_service
    return analysis_service.analyze(pid, refresh_watchlist=False, **kw)


def test_plan_consumed_once_and_recorded(desk, mock_anthropic):
    import decision_trace
    import talk_plan
    pid = desk.portfolio_id
    plan = _approve(pid)

    slot = _analyze(pid)
    assert slot["steered"] is True
    review = slot["operator_plan"]
    assert review["state"] == "steered" and review["plan"]["plan_id"] == plan["plan_id"]
    assert review["response"] == RESPONSE and review["response_missing"] is False
    assert review["plan"]["baseline"]["HELDX"]["held_shares"] == 50
    assert slot["pending_journal"]["steered"] is True
    assert slot["pending_journal"]["operator_plan_id"] == plan["plan_id"]
    assert "OPERATOR PLAN" in _prompts(mock_anthropic)[0]

    trace = decision_trace.load_trace(pid, slot["trace_id"])
    assert trace.steered is True and trace.operator_plan_id == plan["plan_id"]
    assert _index_lines(desk)[-1]["steered"] is True
    assert _index_lines(desk)[-1]["operator_plan_id"] == plan["plan_id"]
    assert talk_plan.read_active(pid) is None
    consumed = [json.loads(l) for l in (talk_plan.talk_dir(pid) / talk_plan.HISTORY_FILE)
                .read_text().splitlines() if '"consumed"' in l]
    assert consumed[-1]["trace_id"] == slot["trace_id"]

    mock_anthropic.calls.clear()
    second = _analyze(pid, force=True)
    assert "operator_plan" not in second and "steered" not in second
    assert "OPERATOR PLAN" not in _prompts(mock_anthropic)[0]
    assert "steered" not in (second.get("pending_journal") or {})
    assert _index_lines(desk)[-1]["steered"] is False
    assert _index_lines(desk)[-1]["operator_plan_id"] is None


def test_plan_made_days_earlier_is_used_with_baseline(desk):
    import decision_trace
    pid = desk.portfolio_id
    week_ago = datetime.now() - timedelta(days=7)
    plan = _approve(pid, now=week_ago)
    slot = _analyze(pid)
    assert slot["steered"] is True and slot["operator_plan"]["plan"]["plan_id"] == plan["plan_id"]
    trace = decision_trace.load_trace(pid, slot["trace_id"])
    prompt = next(s for s in trace.steps if s.step_name == "ai_allocator_prompt").prompt_text
    assert f"Approved {week_ago.strftime('%Y-%m-%d %H:%M')}" in prompt
    assert "HELDX: held 50 sh, price $100.00, stop $80.00" in prompt


def test_new_plan_approved_mid_run_survives(desk, mock_anthropic):
    import talk_plan
    pid = desk.portfolio_id
    a = _approve(pid)
    holder = {}

    def _approve_b(_kwargs):
        if "b" not in holder:
            holder["b"] = talk_plan.approve(pid, {"limits": [], "goals": [GOAL], "notes": "B"})
    mock_anthropic.next_response = _with_plan_response(
        ai_allocator_buy_basket(["AAPL"], shares_each=10, price_each=100.0), on_call=_approve_b)

    slot = _analyze(pid)
    assert slot["operator_plan"]["plan"]["plan_id"] == a["plan_id"]
    assert slot["steered"] is True
    assert talk_plan.read_active(pid)["plan_id"] == holder["b"]["plan_id"]


def test_lock_refusal_leaves_plan_active(desk):
    import analysis_service
    import talk_plan
    pid = desk.portfolio_id
    plan = _approve(pid)
    lock = analysis_service._claim_analyze_lock(pid, "full")
    try:
        with pytest.raises(analysis_service.AnalyzeInProgress):
            _analyze(pid)
    finally:
        lock.unlink(missing_ok=True)
    assert talk_plan.read_active(pid)["plan_id"] == plan["plan_id"]


def test_fallback_leaves_plan_active_and_says_so(desk, mock_anthropic):
    import decision_trace
    import talk_plan
    pid = desk.portfolio_id
    plan = _approve(pid)
    mock_anthropic.next_response = None
    mock_anthropic.side_effect = ai_allocator_failure_factory()
    slot = _analyze(pid)
    assert slot["ai_mode"] == "mechanical_fallback"
    assert slot["steered"] is False
    review = slot["operator_plan"]
    assert review["state"] == "not_used" and review["plan"]["plan_id"] == plan["plan_id"]
    assert review["notice"] == ("The PM call did not complete, so the plan was not used. "
                                "It is still waiting for the next Analyze.")
    assert talk_plan.read_active(pid)["plan_id"] == plan["plan_id"]
    assert decision_trace.load_trace(pid, slot["trace_id"]).steered is False


def test_unreadable_plan_runs_unsteered_and_says_so(desk, mock_anthropic, caplog):
    import talk_plan
    pid = desk.portfolio_id
    d = talk_plan.talk_dir(pid)
    d.mkdir(parents=True)
    (d / talk_plan.ACTIVE_FILE).write_text("{corrupt")
    with caplog.at_level("ERROR"):
        slot = _analyze(pid)
    assert slot["steered"] is False
    review = slot["operator_plan"]
    assert review["state"] == "unreadable" and "not valid JSON" in review["error"]
    assert review["notice"].startswith("The desk's plan could not be read, so this run was not steered.")
    assert "OPERATOR PLAN" not in _prompts(mock_anthropic)[0]
    assert any("plan" in r.getMessage() and r.levelname == "ERROR" for r in caplog.records)
    assert (d / talk_plan.ACTIVE_FILE).read_text() == "{corrupt"  # left for the operator


def test_missing_plan_response_is_flagged_and_trades_kept(desk, mock_anthropic):
    pid = desk.portfolio_id
    _approve(pid)
    mock_anthropic.next_response = _with_plan_response(
        ai_allocator_buy_basket(["AAPL"], shares_each=10, price_each=100.0), response=None)
    slot = _analyze(pid)
    assert slot["steered"] is True
    assert slot["operator_plan"]["response_missing"] is True
    assert slot["operator_plan"]["problem"] == "The PM did not include a plan response."
    assert [a["original"]["ticker"] for a in slot["approved"]] == ["AAPL"]


def test_discard_does_not_revive(desk):
    import analysis_service
    import talk_plan
    pid = desk.portfolio_id
    plan = _approve(pid)
    slot = _analyze(pid)
    analysis_service.discard_slot(pid, expected_trace_id=slot["trace_id"])
    assert talk_plan.read_active(pid) is None
    assert talk_plan.reusable(pid)["plan_id"] == plan["plan_id"]


def test_no_plan_slot_is_unchanged(desk, mock_anthropic):
    import decision_trace
    pid = desk.portfolio_id
    slot = _analyze(pid)
    assert "operator_plan" not in slot and "steered" not in slot
    assert "steered" not in (slot.get("pending_journal") or {})
    assert "OPERATOR PLAN" not in _prompts(mock_anthropic)[0]
    assert "plan_response" not in _prompts(mock_anthropic)[0]
    fmt = mock_anthropic.calls[0]["output_config"]["format"]["schema"]
    assert "plan_response" not in fmt["properties"]
    assert decision_trace.load_trace(pid, slot["trace_id"]).steered is False
