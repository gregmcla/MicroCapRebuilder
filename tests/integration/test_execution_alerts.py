"""Execution alerts that used to go only to Telegram now reach the dashboard.

A protective sale dropped on price validation and a ledger divergence found
right after a fill are written to a per-desk file (``execution_alerts``) and
read by ``fleet_status`` as a desk exception and a dock obligation. The next
execute that finds the condition absent clears the alert.
"""
import pytest

import capital_preservation

# The integration conftest stubs this for every test (preservation inactive);
# the preservation-alert tests below need the real one.
_REAL_PRESERVATION_STATUS = capital_preservation.get_preservation_status


def _real_preservation(monkeypatch):
    """The real status function on an explicit config with preservation on.

    capital_preservation reads configs from the repository's data/ (not
    MCR_DATA_DIR), so the seeded desk's config is never what it sees.
    """
    monkeypatch.setattr(capital_preservation, "get_preservation_status",
                        _REAL_PRESERVATION_STATUS)
    monkeypatch.setattr(capital_preservation, "load_config", lambda portfolio_id=None: {
        "risk_management": {"capital_preservation": capital_preservation
                            .CapitalPreservationManager.DEFAULT_CONFIG}})


@pytest.fixture(autouse=True)
def _no_claude_client(monkeypatch):
    import ai_review
    import reflection
    monkeypatch.setattr(ai_review, "get_ai_client", lambda: None)
    monkeypatch.setattr(reflection, "get_ai_client", lambda: None)


def _sell(ticker: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": 0.0, "take_profit": 0.0, "quant_score": 0, "factor_scores": {},
            "regime": "BULL", "reason": "STOP LOSS triggered",
            "proposal_id": f"proposal-sell-{ticker}-{shares}",
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _desk_with_msft(seed_portfolio):
    return seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True},
        positions=[{
            "ticker": "MSFT", "shares": 50, "avg_cost_basis": 280.0, "current_price": 300.0,
            "market_value": 15_000.0, "unrealized_pnl": 1_000.0, "unrealized_pnl_pct": 7.1,
            "stop_loss": 250.0, "take_profit": 350.0, "entry_date": "2026-04-01",
        }],
        transactions=[{
            "transaction_id": "seed-msft", "date": "2026-04-01T09:30:00", "ticker": "MSFT",
            "action": "BUY", "shares": 50, "price": 280.0, "total_value": 14_000.0,
            "stop_loss": 250.0, "take_profit": 350.0, "reason": "MIGRATION",
        }],
    )


def _kinds(portfolio_id):
    from fleet_status import fleet_obligations
    return [o["kind"] for o in fleet_obligations()["items"] if o["portfolio_id"] == portfolio_id]


def _desk(portfolio_id):
    from fleet_status import fleet_status_vector
    return next(d for d in fleet_status_vector()["desks"] if d["portfolio_id"] == portfolio_id)


def test_alert_file_round_trip_and_clear(seed_portfolio):
    import execution_alerts as ea

    sp = _desk_with_msft(seed_portfolio)
    assert ea.read_alert(sp.portfolio_id, ea.BLOCKED_SELL) is None
    ea.set_alert(sp.portfolio_id, ea.BLOCKED_SELL, ["MSFT (bad data)"])
    got = ea.read_alert(sp.portfolio_id, ea.BLOCKED_SELL)
    assert got["lines"] == ["MSFT (bad data)"] and got["at"]
    assert ea.read_alert(sp.portfolio_id, ea.LEDGER_DIVERGENCE) is None  # kinds are independent
    ea.set_alert(sp.portfolio_id, ea.BLOCKED_SELL, [])
    assert ea.read_alert(sp.portfolio_id, ea.BLOCKED_SELL) is None


def test_alert_never_mints_a_desk_directory_or_raises(tmp_path):
    import execution_alerts as ea

    ea.set_alert("no-such-desk", ea.LEDGER_DIVERGENCE, ["x"])
    ea.set_alert(None, ea.LEDGER_DIVERGENCE, ["x"])
    ea.set_alert("no-such-desk", "not-a-kind", ["x"])
    assert ea.read_alert("no-such-desk", ea.LEDGER_DIVERGENCE) is None


def test_blocked_sell_reaches_the_dashboard_then_clears(
    seed_portfolio, mock_yfinance, mock_public_com
):
    sp = _desk_with_msft(seed_portfolio)
    pid = sp.portfolio_id
    from unified_analysis import execute_approved_actions

    # Live print is 0.33x the prior close: the sale is dropped as bad data.
    mock_yfinance.prices = {"MSFT": 100.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 100.0}
    execute_approved_actions(
        {"approved": [_sell("MSFT", 50, 300.0)], "modified": [], "ai_mode": "claude"},
        portfolio_id=pid,
    )
    assert "blocked_sell" in _kinds(pid)
    desk = _desk(pid)
    assert "BLOCKED_SELL" in [e["code"] for e in desk["exceptions"]]
    assert desk["led"] == "warn"

    # A later execute with sane prices fills the sale and clears the alert.
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}
    result = execute_approved_actions(
        {"approved": [_sell("MSFT", 49, 300.0)], "modified": [], "ai_mode": "claude"},
        portfolio_id=pid,
    )
    assert result["executed"] == 1
    assert "blocked_sell" not in _kinds(pid)


def test_ledger_divergence_after_a_fill_reaches_the_dashboard_then_clears(
    seed_portfolio, mock_yfinance, mock_public_com, monkeypatch
):
    sp = _desk_with_msft(seed_portfolio)
    pid = sp.portfolio_id
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}
    from unified_analysis import execute_approved_actions
    import verify_ledger

    monkeypatch.setattr(verify_ledger, "verify_portfolio", lambda portfolio_id: ["MSFT: ledger 10 vs book 20"])
    execute_approved_actions(
        {"approved": [_sell("MSFT", 20, 300.0)], "modified": [], "ai_mode": "claude"},
        portfolio_id=pid,
    )
    assert "ledger_divergence" in _kinds(pid)
    desk = _desk(pid)
    assert "LEDGER_DIVERGENCE" in [e["code"] for e in desk["exceptions"]]
    assert desk["led"] == "fault"

    monkeypatch.setattr(verify_ledger, "verify_portfolio", lambda portfolio_id: [])
    execute_approved_actions(
        {"approved": [_sell("MSFT", 10, 300.0)], "modified": [], "ai_mode": "claude"},
        portfolio_id=pid,
    )
    assert "ledger_divergence" not in _kinds(pid)
    assert _desk(pid)["led"] == "ok"


def test_ai_bypass_shows_as_a_dock_obligation(seed_portfolio):
    import json
    sp = seed_portfolio(starting_capital=10_000.0)
    ddir = sp.portfolio_dir / "decisions"
    ddir.mkdir(parents=True, exist_ok=True)
    trace_id = f"{sp.portfolio_id}_20260730_090000_abcd"
    (ddir / f"{trace_id}.json").write_text(json.dumps({
        "trace_id": trace_id, "steps": [{"step_type": "ai_allocator_fallback"}],
    }))
    (ddir / ".index.jsonl").write_text(json.dumps({"trace_id": trace_id}) + "\n")
    assert "ai_bypassed" in _kinds(sp.portfolio_id)


# ── Review phase 8: failures that used to leave the desk looking clean ───────


def test_unreadable_alert_file_shows_instead_of_hiding(seed_portfolio, caplog):
    """Before phase 8 a corrupt alert file read as None: "no divergence"."""
    import logging
    import execution_alerts as ea

    sp = _desk_with_msft(seed_portfolio)
    (sp.portfolio_dir / f".alert_{ea.LEDGER_DIVERGENCE}.json").write_text("{torn")
    with caplog.at_level(logging.WARNING):
        got = ea.read_alert(sp.portfolio_id, ea.LEDGER_DIVERGENCE)
    assert got == {"at": None, "lines": ["alert file could not be read: JSONDecodeError"]}
    assert "ledger_divergence" in _kinds(sp.portfolio_id)
    assert any(sp.portfolio_id in r.getMessage() and r.levelno == logging.WARNING
               for r in caplog.records)


def test_ledger_check_that_cannot_run_raises_the_alert(
    seed_portfolio, mock_yfinance, mock_public_com, monkeypatch, caplog
):
    """Before phase 8 a crashed post-fill check only printed; the desk read clean."""
    import logging
    sp = _desk_with_msft(seed_portfolio)
    pid = sp.portfolio_id
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_yfinance.prev_closes = {"MSFT": 300.0}
    mock_public_com.prices = {"MSFT": 300.0}
    from unified_analysis import execute_approved_actions
    import verify_ledger

    def _boom(portfolio_id):
        raise OSError("positions.csv busy")

    monkeypatch.setattr(verify_ledger, "verify_portfolio", _boom)
    with caplog.at_level(logging.ERROR):
        result = execute_approved_actions(
            {"approved": [_sell("MSFT", 20, 300.0)], "modified": [], "ai_mode": "claude"},
            portfolio_id=pid,
        )
    assert result["executed"] == 1  # the fill itself is unchanged
    import execution_alerts as ea
    alert = ea.read_alert(pid, ea.LEDGER_DIVERGENCE)
    assert alert["lines"] == [
        "post-execute ledger check could not run: OSError: positions.csv busy"]
    assert _desk(pid)["led"] == "fault"
    assert any(r.levelno == logging.ERROR and pid in r.getMessage()
               and "ledger check failed to run" in r.getMessage() for r in caplog.records)


def test_rollback_that_cannot_restore_raises_the_alert_and_reraises(
    seed_portfolio, monkeypatch
):
    """A failed write whose rollback also fails used to print only."""
    from pathlib import Path
    import execution_alerts as ea
    from unified_analysis import _atomic_state_writes

    sp = _desk_with_msft(seed_portfolio)
    pid = sp.portfolio_id
    real_replace = Path.replace

    def _replace(self, target):
        if self.name.endswith(".rollback.tmp"):
            raise OSError("disk full")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", _replace)
    with pytest.raises(RuntimeError, match="write failed"):
        with _atomic_state_writes(pid):
            raise RuntimeError("write failed")
    lines = ea.read_alert(pid, ea.LEDGER_DIVERGENCE)["lines"]
    assert any(line.startswith("rollback could not restore positions.csv: disk full")
               for line in lines)


def test_unreadable_preservation_status_alerts_then_clears(seed_portfolio, monkeypatch):
    """Greg's call (2026-11-03): stays fail-open, but the desk shows it."""
    from types import SimpleNamespace
    import execution_alerts as ea

    _real_preservation(monkeypatch)
    sp = seed_portfolio(starting_capital=10_000.0)
    pid = sp.portfolio_id

    def _boom(portfolio_id=None):
        raise OSError("snapshots unreadable")

    monkeypatch.setattr(capital_preservation, "get_risk_scoreboard", _boom)
    status = capital_preservation.get_preservation_status(pid)
    assert status.active is False  # fail-open, as before: no halt, no size cut
    lines = ea.read_alert(pid, ea.PRESERVATION_UNREADABLE)["lines"]
    assert lines[0].startswith(
        "capital preservation status unreadable — preservation rules skipped this run")
    assert "drawdown unreadable: OSError: snapshots unreadable" in lines[0]
    assert "preservation_unreadable" in _kinds(pid)
    desk = _desk(pid)
    assert "PRESERVATION_UNREADABLE" in [e["code"] for e in desk["exceptions"]]
    assert desk["led"] == "warn"

    # The next clean read clears it.
    monkeypatch.setattr(capital_preservation, "get_risk_scoreboard",
                        lambda portfolio_id=None: SimpleNamespace(components=[], overall_score=10.0))
    capital_preservation.get_preservation_status(pid)
    assert ea.read_alert(pid, ea.PRESERVATION_UNREADABLE) is None
    assert "preservation_unreadable" not in _kinds(pid)


def test_preservation_status_that_raises_alerts_and_still_raises(seed_portfolio, monkeypatch):
    import execution_alerts as ea

    _real_preservation(monkeypatch)
    sp = seed_portfolio(starting_capital=10_000.0)

    def _boom(self):
        raise ValueError("bad preservation config")

    monkeypatch.setattr(capital_preservation.CapitalPreservationManager, "check_status", _boom)
    with pytest.raises(ValueError, match="bad preservation config"):
        capital_preservation.get_preservation_status(sp.portfolio_id)
    (line,) = ea.read_alert(sp.portfolio_id, ea.PRESERVATION_UNREADABLE)["lines"]
    assert "status unavailable: ValueError: bad preservation config" in line
