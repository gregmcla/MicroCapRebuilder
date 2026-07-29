"""Truthful reconciliation for never-traded desks."""

from pathlib import Path

import pandas as pd

import verify_ledger


def _root(tmp_path: Path, monkeypatch, portfolio_id: str = "new-desk") -> Path:
    monkeypatch.setattr(verify_ledger, "DATA_DIR", tmp_path)
    desk = tmp_path / "portfolios" / portfolio_id
    desk.mkdir(parents=True)
    return desk


def test_missing_ledger_is_valid_for_empty_never_traded_desk(tmp_path, monkeypatch):
    desk = _root(tmp_path, monkeypatch)
    pd.DataFrame(columns=["ticker", "shares"]).to_csv(desk / "positions.csv", index=False)

    assert verify_ledger.verify_portfolio("new-desk") == []


def test_missing_ledger_still_fails_for_non_empty_book(tmp_path, monkeypatch):
    desk = _root(tmp_path, monkeypatch)
    pd.DataFrame([{"ticker": "ABC", "shares": 10}]).to_csv(
        desk / "positions.csv", index=False
    )

    assert verify_ledger.verify_portfolio("new-desk") == [
        "new-desk: transactions.csv missing for non-empty positions.csv"
    ]


def test_missing_ledger_and_positions_is_valid_zero_state(tmp_path, monkeypatch):
    _root(tmp_path, monkeypatch)

    assert verify_ledger.verify_portfolio("new-desk") == []
