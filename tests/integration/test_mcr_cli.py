"""
mcr CLI — manual trading and approve must ride the SAME guarded money path
as the AI (P1 roadmap: no more side-doors with fewer protections).
"""
import json

import pandas as pd

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _run(argv):
    import mcr
    return mcr.main(argv)


def _seed(seed_portfolio, **kw):
    defaults = dict(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True},
    )
    defaults.update(kw)
    return seed_portfolio(**defaults)


# ── mcr trade ────────────────────────────────────────────────────────────────


def test_trade_buy_writes_ledger_through_guarded_path(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio)

    rc = _run(["trade", "buy", "AAPL", "--portfolio", sp.portfolio_id,
               "--dollars", "10000", "--yes"])
    assert rc == 0

    txns = pd.read_csv(sp.transactions_path())
    buys = txns[(txns["ticker"] == "AAPL") & (txns["action"] == "BUY")]
    assert len(buys) == 1
    assert int(buys["shares"].iloc[0]) == 100  # $10k @ $100

    pos = pd.read_csv(sp.positions_path())
    assert "AAPL" in set(pos["ticker"])

    # Rationale marks it as operator-authorized manual
    rationale = json.loads(buys["trade_rationale"].iloc[0])
    assert "Manual trade" in rationale.get("ai_reasoning", "")

    # And the books reconcile (trade rode the verified path)
    from verify_ledger import verify_portfolio
    assert verify_portfolio(sp.portfolio_id) == []


def test_trade_buy_gets_default_stop_target_from_config(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(
        seed_portfolio,
        config_overrides={
            "ai_driven": True,
            "default_stop_loss_pct": 10.0,
            "default_take_profit_pct": 25.0,
        },
    )
    rc = _run(["trade", "buy", "AAPL", "--portfolio", sp.portfolio_id,
               "--shares", "50", "--yes"])
    assert rc == 0
    txns = pd.read_csv(sp.transactions_path())
    row = txns[txns["ticker"] == "AAPL"].iloc[0]
    assert float(row["stop_loss"]) == 90.0
    assert float(row["take_profit"]) == 125.0


def test_trade_sell_all_shares(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"MSFT": 300.0}
    mock_yfinance.prev_closes = {"MSFT": 295.0}
    mock_public_com.prices = {"MSFT": 300.0}
    sp = _seed(
        seed_portfolio,
        positions=[{
            "ticker": "MSFT", "shares": 50, "avg_cost_basis": 280.0,
            "current_price": 300.0, "market_value": 15_000.0,
            "unrealized_pnl": 1_000.0, "unrealized_pnl_pct": 7.1,
            "stop_loss": 250.0, "take_profit": 350.0,
            "entry_date": "2026-04-01", "day_change": 0.0,
            "day_change_pct": 0.0, "price_high": 305.0,
        }],
        transactions=[{
            "transaction_id": "seed-msft", "date": "2026-04-01T09:30:00",
            "ticker": "MSFT", "action": "BUY", "shares": 50, "price": 280.0,
            "total_value": 14_000.0, "stop_loss": 250.0, "take_profit": 350.0,
            "reason": "MIGRATION", "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
            "trade_rationale": "{}",
        }],
    )
    rc = _run(["trade", "sell", "MSFT", "--portfolio", sp.portfolio_id,
               "--all-shares", "--yes"])
    assert rc == 0
    txns = pd.read_csv(sp.transactions_path())
    sells = txns[txns["action"] == "SELL"]
    assert len(sells) == 1 and int(sells["shares"].iloc[0]) == 50
    pos = pd.read_csv(sp.positions_path())
    assert "MSFT" not in set(pos["ticker"])

    from verify_ledger import verify_portfolio
    assert verify_portfolio(sp.portfolio_id) == []


def test_trade_sell_unheld_refused(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"TSLA": 200.0}
    mock_public_com.prices = {"TSLA": 200.0}
    sp = _seed(seed_portfolio)
    rc = _run(["trade", "sell", "TSLA", "--portfolio", sp.portfolio_id,
               "--all-shares", "--yes"])
    assert rc == 1
    txns = pd.read_csv(sp.transactions_path())
    assert len(txns[txns["action"] == "SELL"]) == 0


def test_trade_buy_insufficient_cash_refused(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio, starting_capital=1_000.0)
    rc = _run(["trade", "buy", "AAPL", "--portfolio", sp.portfolio_id,
               "--dollars", "50000", "--yes"])
    assert rc == 1
    txns = pd.read_csv(sp.transactions_path())
    assert len(txns) == 0


def test_trade_no_live_price_refused(seed_portfolio, mock_yfinance, mock_public_com):
    """Blind orders are refused — same no-stale-data policy as the AI path."""
    mock_yfinance.prices = {"AAPL": 0}
    mock_public_com.prices = {"AAPL": 0}
    sp = _seed(seed_portfolio)
    rc = _run(["trade", "buy", "AAPL", "--portfolio", sp.portfolio_id,
               "--dollars", "5000", "--yes"])
    assert rc == 1


def test_trade_without_yes_prompts_and_n_aborts(
    seed_portfolio, mock_yfinance, mock_public_com, monkeypatch,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio)
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    rc = _run(["trade", "buy", "AAPL", "--portfolio", sp.portfolio_id,
               "--dollars", "5000"])
    assert rc == 1
    txns = pd.read_csv(sp.transactions_path())
    assert len(txns) == 0, "aborted trade still wrote to the ledger"


# ── mcr approve ──────────────────────────────────────────────────────────────


def _write_slot(sp, mode="full"):
    import analysis_service
    slot = analysis_service.slot_path(sp.portfolio_id, mode)
    slot.write_text(json.dumps({
        "approved": [{
            "original": {
                "action_type": "BUY", "ticker": "AAPL", "shares": 10,
                "price": 100.0, "stop_loss": 90.0, "take_profit": 120.0,
                "quant_score": 70, "factor_scores": {}, "regime": "BULL",
                "reason": "AI allocation", "proposal_id": "p1",
            },
            "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
        }],
        "modified": [],
        "ai_mode": "claude",
    }))
    return slot


def test_approve_executes_pending_slot(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio)
    _write_slot(sp)

    rc = _run(["approve", "--portfolio", sp.portfolio_id, "--yes"])
    assert rc == 0
    txns = pd.read_csv(sp.transactions_path())
    assert len(txns[txns["ticker"] == "AAPL"]) == 1

    import analysis_service
    assert not analysis_service.slot_path(sp.portfolio_id).exists(), "slot not consumed"


def test_approve_without_yes_aborts_and_slot_survives(
    seed_portfolio, mock_yfinance, mock_public_com, monkeypatch,
):
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio)
    _write_slot(sp)
    monkeypatch.setattr("builtins.input", lambda *a: "n")

    rc = _run(["approve", "--portfolio", sp.portfolio_id])
    assert rc == 1
    import analysis_service
    assert analysis_service.slot_path(sp.portfolio_id).exists(), "abort consumed the slot"
    txns = pd.read_csv(sp.transactions_path())
    assert len(txns) == 0


def test_approve_cherry_pick(seed_portfolio, mock_yfinance, mock_public_com):
    import analysis_service

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0}
    sp = _seed(seed_portfolio)
    slot = analysis_service.slot_path(sp.portfolio_id)
    slot.write_text(json.dumps({
        "approved": [
            {"original": {"action_type": "BUY", "ticker": t, "shares": 10,
                          "price": p, "stop_loss": p * 0.9, "take_profit": p * 1.2,
                          "quant_score": 70, "factor_scores": {}, "regime": "BULL",
                          "reason": "AI", "proposal_id": t},
             "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "t"}
            for t, p in (("AAPL", 100.0), ("MSFT", 200.0))
        ],
        "modified": [], "ai_mode": "claude",
    }))

    rc = _run(["approve", "--portfolio", sp.portfolio_id, "--tickers", "AAPL", "--yes"])
    assert rc == 0
    txns = pd.read_csv(sp.transactions_path())
    assert set(txns["ticker"]) == {"AAPL"}, "cherry-pick executed unselected tickers"


def test_approve_cherry_pick_by_proposal_id(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    import analysis_service

    mock_yfinance.prices = {"AAPL": 100.0, "MSFT": 200.0}
    mock_public_com.prices = {"AAPL": 100.0, "MSFT": 200.0}
    sp = _seed(seed_portfolio)
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps({
        "approved": [
            {"original": {"action_type": "BUY", "ticker": ticker, "shares": 10,
                          "price": price, "stop_loss": price * 0.9,
                          "take_profit": price * 1.2, "quant_score": 70,
                          "factor_scores": {}, "regime": "BULL", "reason": "AI",
                          "proposal_id": proposal_id},
             "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test"}
            for ticker, price, proposal_id in (
                ("AAPL", 100.0, "proposal-a"),
                ("MSFT", 200.0, "proposal-b"),
            )
        ],
        "modified": [], "ai_mode": "claude",
    }))

    rc = _run(["approve", "--portfolio", sp.portfolio_id,
               "--proposal-ids", "proposal-b", "--yes"])
    assert rc == 0
    txns = pd.read_csv(sp.transactions_path())
    assert set(txns["ticker"]) == {"MSFT"}


def test_approve_yes_refuses_a_warned_proposal_unless_it_is_named(
    seed_portfolio, mock_yfinance, mock_public_com, capsys,
):
    """--yes skips the question, so it must not carry a warned trade along."""
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = _seed(seed_portfolio)
    slot = _write_slot(sp)
    data = json.loads(slot.read_text())
    data["approved"][0]["warnings"] = ["The PM’s reason mentions a stop breach."]
    slot.write_text(json.dumps(data))

    rc = _run(["approve", "--portfolio", sp.portfolio_id, "--yes"])
    assert rc == 2
    out = capsys.readouterr().out
    assert "Warning: The PM’s reason mentions a stop breach." in out
    assert slot.exists(), "refused approval must leave the slot pending"
    assert pd.read_csv(sp.transactions_path()).empty or \
        "AAPL" not in pd.read_csv(sp.transactions_path())["ticker"].tolist()

    # Naming it is a deliberate choice, and goes through.
    rc = _run(["approve", "--portfolio", sp.portfolio_id, "--tickers", "AAPL", "--yes"])
    assert rc == 0


def test_approve_no_pending(seed_portfolio):
    sp = _seed(seed_portfolio)
    rc = _run(["approve", "--portfolio", sp.portfolio_id, "--yes"])
    assert rc == 1


# ── mcr verify / status smoke ────────────────────────────────────────────────


def test_verify_command(seed_portfolio):
    sp = _seed(seed_portfolio)
    assert _run(["verify", "--portfolio", sp.portfolio_id]) == 0


def test_status_command_runs(seed_portfolio):
    sp = _seed(seed_portfolio)
    assert _run(["status", "--portfolio", sp.portfolio_id]) == 0
