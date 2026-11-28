"""End to end: the ``mission`` desk switch through ``run_unified_analysis`` and the API.

The unit tests (scripts/tests/test_mission.py) pin the arithmetic, the ledger
and the prompt text. This proves the wiring: an Analyze that finds a daily close
above the target writes the won sprint, tells the PM, rejects the PM's buys and
proposes a full sell of every holding; the API reads it back without writing and
never 500s on a corrupt ledger. With the switch off nothing changes.
"""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from fixtures.mock_responses import ai_allocator_buy_basket
from test_analyze_pipeline import _bars, _wl_entry

TODAY = date.today()


def _position(ticker: str) -> dict:
    return {
        "ticker": ticker, "shares": 50, "avg_cost_basis": 90.0,
        "current_price": 100.0, "market_value": 5_000.0, "unrealized_pnl": 500.0,
        "unrealized_pnl_pct": 11.1, "stop_loss": 80.0, "take_profit": 130.0,
        "entry_date": (TODAY - timedelta(days=12)).isoformat(), "day_change": 0.0,
        "day_change_pct": 0.0, "price_high": 100.0,
    }


def _buy_row(ticker: str) -> dict:
    return {
        "transaction_id": f"seed-{ticker}", "date": f"{TODAY - timedelta(days=12)}T09:30:00",
        "ticker": ticker, "action": "BUY", "shares": 50, "price": 90.0,
        "total_value": 4_500.0, "stop_loss": 80.0, "take_profit": 130.0,
        "reason": "SIGNAL", "regime_at_entry": "BULL", "composite_score": 70.0,
        "factor_scores": "{}", "signal_rank": 1, "trade_rationale": "{}",
    }


def _snapshot(day: date, equity: float) -> dict:
    return {"date": day.isoformat(), "cash": 95_500.0, "positions_value": equity - 95_500.0,
            "total_equity": equity, "day_pnl": 0.0, "day_pnl_pct": 0.0}


def _prompt(mock_anthropic) -> str:
    texts = [str(m.get("content"))
             for call in mock_anthropic.calls for m in (call.get("messages") or [])]
    assert texts, "the PM was never called"
    return "\n".join(texts)


@pytest.fixture
def won_desk(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
             mock_news_off, mock_bars, mock_info_prewarm, request):
    switch = getattr(request, "param", True)
    for t in ("AAPL", "MSFT", "HELDX"):
        bars = _bars([90.0 + i * 0.15 for i in range(70)])
        mock_bars.bars[t] = bars
        mock_bars.bars_by_period[(t, "3mo")] = bars
        mock_bars.bars_by_period[(t, "1y")] = bars
    prices = {"AAPL": 100.0, "MSFT": 100.0, "HELDX": 100.0}
    mock_yfinance.prices = dict(prices)
    mock_public_com.prices = dict(prices)
    mock_anthropic.next_response = ai_allocator_buy_basket(["AAPL"], shares_each=10, price_each=100.0)
    overrides = {"ai_driven": True, "full_watchlist_prompt": False,
                 "enhanced_trading": {"enable_layers": False},
                 "created_at": f"{TODAY - timedelta(days=20)}T09:00:00"}
    if switch:
        overrides["mission"] = {"enabled": True, "target_pct": 15.0, "floor_pct": 10.0,
                                "on_target": "rearm", "on_floor": "stop"}
    # A close above $115,000 between Analyzes; equity is back near $100,500 now.
    return seed_portfolio(
        starting_capital=100_000.0, config_overrides=overrides,
        positions=[_position("HELDX")], transactions=[_buy_row("HELDX")],
        watchlist=[_wl_entry("AAPL", 82.0), _wl_entry("MSFT", 78.0)],
        snapshots=[_snapshot(TODAY - timedelta(days=6), 108_000.0),
                   _snapshot(TODAY - timedelta(days=5), 115_200.0)],
    )


def test_a_won_sprint_rejects_buys_and_sells_every_holding(won_desk, mock_anthropic):
    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=won_desk.portfolio_id)

    ledger = json.loads((won_desk.portfolio_dir / "mission.json").read_text())
    [s1] = ledger["sprints"]
    assert (s1["status"], s1["hit_source"], s1["hit_equity"]) == ("won", "daily_close", 115_200.0)
    assert (s1["start_equity"], s1["target_equity"]) == (100_000.0, 115_000.0)

    prompt = _prompt(mock_anthropic)
    assert "MISSION (system-tracked" in prompt and "Sprint 1 WON" in prompt
    assert "MISSION DIRECTIVE" in prompt

    approved = [(r.original.action_type, r.original.ticker, r.original.shares)
                for r in result["approved"]]
    assert not [a for a in approved if a[0] == "BUY"]
    assert ("SELL", "HELDX", 50) in approved


@pytest.mark.parametrize("won_desk", [False], indirect=True)
def test_switch_off_changes_nothing(won_desk, mock_anthropic):
    from unified_analysis import run_unified_analysis
    result = run_unified_analysis(dry_run=True, portfolio_id=won_desk.portfolio_id)
    assert not (won_desk.portfolio_dir / "mission.json").exists()
    assert "MISSION" not in _prompt(mock_anthropic)
    assert [r.original.ticker for r in result["approved"] if r.original.action_type == "BUY"] == ["AAPL"]


@pytest.fixture
def client():
    from api.main import app
    return TestClient(app)


def test_api_reads_without_writing_and_restart_follows_the_rules(won_desk, client):
    pid = won_desk.portfolio_id
    ledger = won_desk.portfolio_dir / "mission.json"

    view = client.get(f"/api/{pid}/mission").json()
    assert view["status"] == "no_ledger" and not ledger.exists()
    assert view["current"]["target_equity"] == 115_000.0

    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=pid)
    before = ledger.read_bytes()
    view = client.get(f"/api/{pid}/mission").json()
    assert view["status"] == "won" and view["positions"] == 1 and not view["awaiting_rearm"]
    assert ledger.read_bytes() == before

    # Won but still holding: no manual re-arm.
    r = client.post(f"/api/{pid}/mission/restart")
    assert r.status_code == 409 and "sell every position" in r.json()["detail"]
    assert ledger.read_bytes() == before

    ledger.write_text("{corrupt")
    r = client.get(f"/api/{pid}/mission")
    assert r.status_code == 200 and r.json()["status"] == "unavailable"
    assert client.post(f"/api/{pid}/mission/restart").status_code == 409
    assert ledger.read_text() == "{corrupt"


@pytest.mark.parametrize("won_desk", [False], indirect=True)
def test_api_says_off_for_a_desk_without_the_switch(won_desk, client):
    view = client.get(f"/api/{won_desk.portfolio_id}/mission").json()
    assert view == {"enabled": False, "status": "off"}
