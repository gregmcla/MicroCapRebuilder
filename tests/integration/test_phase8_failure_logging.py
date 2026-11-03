"""Review phase 8: a failure that is survived is still logged, with the desk.

A sample of the money-path catches that used to print (or say nothing): each
test forces the failure and checks the warning/error record names the desk.
"""
import json
import logging

from fastapi.testclient import TestClient


def _records(caplog, level, *needles):
    return [r for r in caplog.records
            if r.levelno == level and all(n in r.getMessage() for n in needles)]


def _client():
    from api.main import app
    from api import deps as api_deps

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    return app, api_deps, TestClient(app)


def test_execute_500_keeps_the_traceback_in_the_server_log(
    seed_portfolio, monkeypatch, caplog,
):
    import analysis_service

    sp = seed_portfolio(starting_capital=10_000.0)

    def _boom(*args, **kwargs):
        raise RuntimeError("slot torn")

    monkeypatch.setattr(analysis_service, "execute_slot", _boom)
    app, api_deps, client = _client()
    try:
        with caplog.at_level(logging.ERROR):
            r = client.post(f"/api/{sp.portfolio_id}/execute")
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)
    assert r.status_code == 500 and r.json()["detail"] == "slot torn"
    (record,) = _records(caplog, logging.ERROR, "execute failed for", sp.portfolio_id)
    assert record.exc_info and "slot torn" in str(record.exc_info[1])


def test_books_update_500_keeps_the_traceback_in_the_server_log(
    seed_portfolio, monkeypatch, caplog,
):
    import update_positions

    sp = seed_portfolio(starting_capital=10_000.0)

    def _boom(portfolio_id=None):
        raise RuntimeError("ledger locked")

    monkeypatch.setattr(update_positions, "main", _boom)
    app, api_deps, client = _client()
    try:
        with caplog.at_level(logging.ERROR):
            r = client.post(f"/api/{sp.portfolio_id}/state/fetch")
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)
    assert r.status_code == 500
    (record,) = _records(caplog, logging.ERROR, "books update failed for", sp.portfolio_id)
    assert record.exc_info


def test_unreadable_slot_and_decisions_are_logged_not_silent(seed_portfolio, caplog):
    import analysis_service

    sp = seed_portfolio(starting_capital=10_000.0)
    analysis_service.slot_path(sp.portfolio_id, "full").write_text("{torn")
    decisions = analysis_service.decisions_path(sp.portfolio_id, "full")
    decisions.parent.mkdir(parents=True, exist_ok=True)
    decisions.write_text("{torn")
    with caplog.at_level(logging.WARNING):
        assert analysis_service.pending_proposals(sp.portfolio_id) is None
        assert analysis_service._read_decisions_file(sp.portfolio_id, "full") is None
    assert _records(caplog, logging.WARNING, "pending slot", sp.portfolio_id)
    assert _records(caplog, logging.WARNING, "decisions sidecar", sp.portfolio_id)


def test_operative_stop_failure_keeps_stops_and_is_logged(
    seed_portfolio, mock_yfinance, mock_public_com, isolate_backups, monkeypatch, caplog,
):
    import update_positions

    sp = seed_portfolio(
        starting_capital=10_000.0,
        positions=[{
            "ticker": "MSFT", "shares": 5, "avg_cost_basis": 280.0, "current_price": 300.0,
            "market_value": 1_500.0, "unrealized_pnl": 100.0, "unrealized_pnl_pct": 7.1,
            "stop_loss": 250.0, "take_profit": 350.0, "entry_date": "2026-04-01",
        }],
        transactions=[{
            "transaction_id": "seed-msft", "date": "2026-04-01T09:30:00", "ticker": "MSFT",
            "action": "BUY", "shares": 5, "price": 280.0, "total_value": 1_400.0,
            "stop_loss": 250.0, "take_profit": 350.0, "reason": "MIGRATION",
        }],
    )
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}

    def _boom(state):
        raise RuntimeError("scorer down")

    monkeypatch.setattr(update_positions, "persist_operative_stops", _boom)
    with caplog.at_level(logging.WARNING):
        update_positions.main(portfolio_id=sp.portfolio_id)
    assert _records(caplog, logging.WARNING, "operative stops not recomputed",
                    sp.portfolio_id, "scorer down")


def test_store_bars_failure_is_a_warning(monkeypatch, caplog):
    import market_store
    from unified_analysis import _store_scoring_bars

    def _boom(*args, **kwargs):
        raise OSError("store offline")

    monkeypatch.setattr(market_store, "current_frames", _boom)
    with caplog.at_level(logging.WARNING):
        assert _store_scoring_bars(["AAA", "BBB"]) == {}
    assert _records(caplog, logging.WARNING, "store read failed for 2 tickers")


def test_corrupt_alert_payload_is_shown(seed_portfolio):
    """A JSON list where an object belongs still reads as an alert, not None."""
    import execution_alerts as ea

    sp = seed_portfolio(starting_capital=10_000.0)
    (sp.portfolio_dir / f".alert_{ea.BLOCKED_SELL}.json").write_text(json.dumps(["x"]))
    assert ea.read_alert(sp.portfolio_id, ea.BLOCKED_SELL)["lines"] == [
        "alert file could not be read: AttributeError"]


def test_unreadable_drawdown_is_an_error_naming_the_desk(monkeypatch, caplog):
    """Drawdown that cannot be read is judged 0%: preservation cannot fire."""
    import capital_preservation

    def _boom(portfolio_id=None):
        raise OSError("snapshots unreadable")

    monkeypatch.setattr(capital_preservation, "get_risk_scoreboard", _boom)
    manager = capital_preservation.CapitalPreservationManager("desk-x")
    with caplog.at_level(logging.ERROR):
        assert manager._get_current_drawdown() == 0.0
        assert manager._get_risk_score() is None
    assert _records(caplog, logging.ERROR, "preservation desk-x: drawdown unreadable")
    assert _records(caplog, logging.ERROR, "preservation desk-x: risk score unreadable")


def test_malformed_pm_sell_is_dropped_with_an_error(caplog):
    from ai_allocator import _validate_ai_sells

    with caplog.at_level(logging.ERROR):
        kept = _validate_ai_sells(
            {"sells": [{"ticker": "MSFT", "shares": "all of it", "price": 300.0}]},
            held_tickers={"MSFT"}, held_shares_map={"MSFT": 5},
            held_price_map={"MSFT": 300.0}, held_stop_map={},
            triggered_stop_tickers=set(),
        )
    assert kept == []
    assert _records(caplog, logging.ERROR, "PM sell MSFT dropped", "'all of it'")


def test_torn_watchlist_lines_are_counted_not_silent(seed_portfolio, caplog):
    from portfolio_state import load_watchlist

    sp = seed_portfolio(starting_capital=10_000.0)
    (sp.portfolio_dir / "watchlist.jsonl").write_text(
        json.dumps({"ticker": "AAA"}) + "\n{torn\n" + json.dumps({"ticker": "BBB"}) + "\n")
    with caplog.at_level(logging.WARNING):
        rows = load_watchlist(sp.portfolio_id)
    assert rows == ["AAA", "BBB"]
    assert _records(caplog, logging.WARNING, "1 unreadable line(s) skipped, 2 kept")

