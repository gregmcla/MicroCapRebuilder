"""verify_ledger: positions.csv must be pure derived state of transactions.csv.

test_verify_ledger_empty_desk.py covers desks with no ledger; this pins each
divergence message for traded desks and the fleet-wide exit code. All books
are written under tmp_path.
"""
import json
import sys

import pandas as pd
import pytest

import verify_ledger


def _desk(tmp_path, monkeypatch, pid="desk", *, transactions, positions):
    monkeypatch.setattr(verify_ledger, "DATA_DIR", tmp_path)
    base = tmp_path / "portfolios" / pid
    base.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(transactions, columns=["ticker", "action", "shares"]).to_csv(
        base / "transactions.csv", index=False)
    if positions is not None:
        pd.DataFrame(positions, columns=["ticker", "shares"]).to_csv(
            base / "positions.csv", index=False)
    return pid


BOUGHT = [("AAA", "BUY", 100), ("BBB", "BUY", 50), ("BBB", "SELL", 20)]


def test_books_that_replay_exactly_reconcile(tmp_path, monkeypatch):
    pid = _desk(tmp_path, monkeypatch, transactions=BOUGHT, positions=[("AAA", 100), ("BBB", 30)])
    assert verify_ledger.verify_portfolio(pid) == []


def test_fully_sold_name_is_dropped_from_the_derived_book(tmp_path, monkeypatch):
    pid = _desk(tmp_path, monkeypatch, transactions=BOUGHT + [("BBB", "SELL", 30)],
                positions=[("AAA", 100)])
    assert verify_ledger.verify_portfolio(pid) == []


def test_cash_ledger_events_do_not_create_holdings(tmp_path, monkeypatch):
    pid = _desk(tmp_path, monkeypatch, transactions=BOUGHT + [("CASH", "DEPOSIT", 0)],
                positions=[("AAA", 100), ("BBB", 30)])
    assert verify_ledger.verify_portfolio(pid) == []


@pytest.mark.parametrize("transactions,positions,message", [
    (BOUGHT, [("AAA", 100), ("BBB", 50)], "desk: BBB ledger says 30 shares, positions.csv says 50"),
    (BOUGHT, [("AAA", 100)], "desk: BBB in ledger (30 shares) but missing from positions.csv"),
    (BOUGHT, [("AAA", 100), ("BBB", 30), ("ZZZ", 5)],
     "desk: ZZZ in positions.csv (5 shares) but not derivable from ledger"),
    (BOUGHT + [("AAA", "SELL", 150)], [("BBB", 30)],
     "desk: AAA ledger-derived shares NEGATIVE (-50) — phantom sell in ledger"),
], ids=["share-mismatch", "missing-position", "underived-position", "phantom-sell"])
def test_each_divergence_is_named(tmp_path, monkeypatch, transactions, positions, message):
    pid = _desk(tmp_path, monkeypatch, transactions=transactions, positions=positions)
    assert message in verify_ledger.verify_portfolio(pid)


def test_ledger_without_positions_file_reports_every_holding(tmp_path, monkeypatch):
    pid = _desk(tmp_path, monkeypatch, transactions=BOUGHT, positions=None)
    assert sorted(verify_ledger.verify_portfolio(pid)) == [
        "desk: AAA in ledger (100 shares) but missing from positions.csv",
        "desk: BBB in ledger (30 shares) but missing from positions.csv",
    ]


@pytest.mark.xfail(strict=True, reason=(
    "Latent inconsistency found in phase 2 (2026-11-02): cash (portfolio_state."
    "calculate_cash) and validate_transaction treat TRIM as a sell and ADD as a "
    "buy, but derive_holdings replays only BUY/SELL. No current writer emits "
    "TRIM/ADD, so nothing live diverges today"))
def test_trim_and_add_rows_replay_like_sells_and_buys(tmp_path, monkeypatch):
    pid = _desk(tmp_path, monkeypatch,
                transactions=BOUGHT + [("AAA", "TRIM", 40), ("BBB", "ADD", 10)],
                positions=[("AAA", 60), ("BBB", 40)])
    assert verify_ledger.verify_portfolio(pid) == []


def test_fleet_run_exits_nonzero_when_any_desk_diverges(tmp_path, monkeypatch, capsys):
    _desk(tmp_path, monkeypatch, "good", transactions=BOUGHT, positions=[("AAA", 100), ("BBB", 30)])
    _desk(tmp_path, monkeypatch, "bad", transactions=BOUGHT, positions=[("AAA", 1)])
    (tmp_path / "portfolios.json").write_text(json.dumps({"portfolios": {"good": {}, "bad": {}}}))
    monkeypatch.setattr(sys, "argv", ["verify_ledger.py"])
    assert verify_ledger.main() == 1
    out = capsys.readouterr().out
    assert "good" in out and "❌" in out and "cannot be reproduced" in out

    monkeypatch.setattr(sys, "argv", ["verify_ledger.py", "--portfolio", "good"])
    assert verify_ledger.main() == 0
    assert "All portfolios reconcile" in capsys.readouterr().out
