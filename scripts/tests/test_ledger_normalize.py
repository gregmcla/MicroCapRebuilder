"""`mcr ledger normalize`: add the declared columns a ledger lacks, safely."""
import csv
import io
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ledger_normalize  # noqa: E402
import mcr  # noqa: E402
import verify_ledger  # noqa: E402
from ledger_normalize import NormalizeRefused, normalize_all, normalize_desk, plan_normalize  # noqa: E402
from schema import TRANSACTION_COLUMNS  # noqa: E402

OLD_COLUMNS = TRANSACTION_COLUMNS[:-2]  # what agenteconomy's ledger has
ROWS = [
    {"transaction_id": "a1", "date": "2026-10-01T10:00:00", "ticker": "AAA", "action": "BUY",
     "shares": "100", "price": "10.10", "decision_price": "10.0", "total_value": "1010.0",
     "stop_loss": "9.0", "take_profit": "12.0", "reason": "SIGNAL", "regime_at_entry": "BULL",
     "composite_score": "71.5", "factor_scores": '{"momentum": 65, "note": "has, comma"}',
     "signal_rank": "", "trade_rationale": '{"why": "line one\nline two \\"quoted\\""}',
     "source_proposal_id": "p1", "source_trace_id": "t1"},
    {"transaction_id": "a2", "date": "2026-10-02T10:00:00", "ticker": "AAA", "action": "SELL",
     "shares": "40", "price": "11.00", "decision_price": "11.0", "total_value": "440.0",
     "stop_loss": "", "take_profit": "", "reason": "TAKE_PROFIT", "regime_at_entry": "",
     "composite_score": "", "factor_scores": "", "signal_rank": "", "trade_rationale": "",
     "source_proposal_id": "p2", "source_trace_id": "t2"},
]


def _write_ledger(path: Path, columns=OLD_COLUMNS, rows=ROWS) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([row.get(c, "") for c in columns])
    path.write_bytes(out.getvalue().encode())
    return path.read_bytes()


def _cells(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(), newline="")))


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "portfolios" / "alpha" / "transactions.csv"
    _write_ledger(path)
    return path


def _clean(desk):
    return []


def test_dry_run_reports_the_change_and_writes_nothing(ledger):
    before = ledger.read_bytes()
    plan, backup = normalize_desk("alpha", ledger, apply=False)
    assert backup is None
    assert plan.columns_to_add == ["heat_at_entry", "market_cap_at_entry_m"]
    assert plan.rows == 2
    assert any("row count unchanged" in c for c in plan.checks)
    assert any("identical" in c for c in plan.checks)
    assert ledger.read_bytes() == before
    assert [p.name for p in ledger.parent.iterdir()] == ["transactions.csv"]


def test_apply_adds_blank_columns_at_the_end_and_changes_nothing_else(ledger):
    before_cells = _cells(ledger)
    original = ledger.read_bytes()
    mode = stat.S_IMODE(ledger.stat().st_mode)
    plan, backup = normalize_desk("alpha", ledger, apply=True, verify=_clean)

    after = _cells(ledger)
    width = len(before_cells[0])
    assert after[0] == before_cells[0] + ["heat_at_entry", "market_cap_at_entry_m"]
    assert len(after) == len(before_cells)
    for old, new in zip(before_cells[1:], after[1:]):
        assert new[:width] == old
        assert new[width:] == ["", ""]
    assert backup.read_bytes() == original
    assert stat.S_IMODE(ledger.stat().st_mode) == mode
    assert not [p for p in ledger.parent.iterdir() if p.name.startswith(".transactions.csv")]
    # The loader no longer sees drift.
    from portfolio_state import _load_csv
    assert set(_load_csv(ledger, TRANSACTION_COLUMNS).columns) == set(TRANSACTION_COLUMNS)


def test_tricky_cells_survive_exactly(ledger):
    normalize_desk("alpha", ledger, apply=True, verify=_clean)
    after = _cells(ledger)
    assert after[1][OLD_COLUMNS.index("price")] == "10.10"          # not 10.1
    assert after[1][OLD_COLUMNS.index("factor_scores")] == ROWS[0]["factor_scores"]
    assert after[1][OLD_COLUMNS.index("trade_rationale")] == ROWS[0]["trade_rationale"]


def test_cash_and_holdings_are_identical(ledger):
    import pandas as pd
    from portfolio_state import calculate_cash
    before = pd.read_csv(ledger)
    normalize_desk("alpha", ledger, apply=True, verify=_clean)
    after = pd.read_csv(ledger)
    assert calculate_cash(before, 1000.0) == calculate_cash(after, 1000.0)
    assert verify_ledger.derive_holdings(before) == verify_ledger.derive_holdings(after) == {"AAA": 60}
    assert before.equals(after[list(before.columns)])


def test_the_write_happens_under_the_desk_lock(ledger, monkeypatch):
    events = []

    @contextmanager
    def recording_lock(desk):
        events.append(("lock", desk))
        yield
        events.append(("unlock", desk))

    monkeypatch.setattr(ledger_normalize, "portfolio_lock", recording_lock)

    def verify(desk):
        events.append(("verify", desk))
        return []

    normalize_desk("alpha", ledger, apply=True, verify=verify)
    assert events == [("lock", "alpha"), ("verify", "alpha"), ("verify", "alpha"), ("unlock", "alpha")]
    assert len(_cells(ledger)[0]) == len(TRANSACTION_COLUMNS)


def test_a_ledger_with_every_column_is_left_alone_whatever_its_order(tmp_path):
    path = tmp_path / "portfolios" / "beta" / "transactions.csv"
    shuffled = list(reversed(TRANSACTION_COLUMNS))
    original = _write_ledger(path, columns=shuffled)
    plan, backup = normalize_desk("beta", path, apply=True, verify=_clean)
    assert not plan.changes and backup is None
    assert path.read_bytes() == original
    assert not list(path.parent.glob("*pre-normalize*"))


def test_second_apply_has_nothing_to_do(ledger):
    normalize_desk("alpha", ledger, apply=True, verify=_clean)
    after_first = ledger.read_bytes()
    plan, backup = normalize_desk("alpha", ledger, apply=True, verify=_clean)
    assert not plan.changes and backup is None
    assert ledger.read_bytes() == after_first
    assert len(list(ledger.parent.glob("transactions.csv.pre-normalize-*"))) == 1


@pytest.mark.parametrize("damage, message", [
    (lambda raw: b"\xef\xbb\xbf" + raw, "byte-order mark"),
    (lambda raw: raw.replace(b"\n", b"\r\n"), "Windows line endings"),
    (lambda raw: raw.rstrip(b"\n").rsplit(b",", 3)[0] + b"\n", "do not have"),
])
def test_an_odd_file_is_refused_and_untouched(ledger, damage, message):
    damaged = damage(ledger.read_bytes())
    ledger.write_bytes(damaged)
    with pytest.raises(NormalizeRefused, match=message):
        normalize_desk("alpha", ledger, apply=True, verify=_clean)
    assert ledger.read_bytes() == damaged
    assert not list(ledger.parent.glob("*pre-normalize*"))


def test_a_ledger_that_cannot_be_replayed_is_refused(ledger):
    text = ledger.read_text().replace("1010.0", "not-a-number")
    ledger.write_text(text)
    with pytest.raises(NormalizeRefused, match="cannot be replayed"):
        plan_normalize("alpha", ledger)
    assert ledger.read_text() == text


def test_a_missing_ledger_is_refused(tmp_path):
    with pytest.raises(NormalizeRefused, match="no ledger"):
        normalize_desk("alpha", tmp_path / "nope" / "transactions.csv", apply=True, verify=_clean)
    assert not (tmp_path / "nope").exists()


def test_a_new_problem_after_the_write_puts_the_original_back(ledger):
    original = ledger.read_bytes()
    calls = []

    def verify(desk):
        calls.append(1)
        return [] if len(calls) == 1 else ["alpha: AAA ledger says 60 shares, positions.csv says 61"]

    with pytest.raises(NormalizeRefused, match="new problem"):
        normalize_desk("alpha", ledger, apply=True, verify=verify)
    assert ledger.read_bytes() == original


def test_a_problem_the_books_already_had_does_not_block_the_repair(ledger):
    existing = ["alpha: BBB in positions.csv (5 shares) but not derivable from ledger"]
    plan, backup = normalize_desk("alpha", ledger, apply=True, verify=lambda desk: list(existing))
    assert plan.changes and backup.exists()


def test_normalize_all_writes_nothing_if_any_desk_is_refused(tmp_path):
    good = tmp_path / "portfolios" / "good" / "transactions.csv"
    bad = tmp_path / "portfolios" / "bad" / "transactions.csv"
    original = _write_ledger(good)
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"\xef\xbb\xbf" + _write_ledger(bad))
    with pytest.raises(NormalizeRefused):
        normalize_all({"good": good, "bad": bad}, apply=True, verify=_clean)
    assert good.read_bytes() == original


def _registry(tmp_path, *desks):
    import json
    (tmp_path / "portfolios.json").write_text(json.dumps({
        "default_portfolio": desks[0],
        "portfolios": {d: {"id": d, "name": d, "universe": "microcap", "created": "2026-01-01T00:00:00",
                            "starting_capital": 1000.0, "status": "active"} for d in desks},
    }))


def test_cli_dry_run_then_apply(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(verify_ledger, "DATA_DIR", tmp_path)
    path = tmp_path / "portfolios" / "alpha" / "transactions.csv"
    before = _write_ledger(path)
    pd_positions = tmp_path / "portfolios" / "alpha" / "positions.csv"
    pd_positions.write_text("ticker,shares\nAAA,60\n")

    assert mcr.main(["ledger", "normalize", "--desk", "alpha"]) == 0
    out = capsys.readouterr().out
    assert "would add 2 column(s) to 2 row(s): heat_at_entry, market_cap_at_entry_m" in out
    assert "nothing was written" in out
    assert path.read_bytes() == before

    assert mcr.main(["ledger", "normalize", "--desk", "alpha", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "added 2 column(s)" in out and "backup copy" in out
    assert "verify_ledger" in out
    assert verify_ledger.verify_portfolio("alpha") == []


def test_cli_all_is_dry_run_only_and_covers_every_desk(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _registry(tmp_path, "alpha", "beta", "gamma")
    _write_ledger(tmp_path / "portfolios" / "alpha" / "transactions.csv")
    _write_ledger(tmp_path / "portfolios" / "beta" / "transactions.csv", columns=TRANSACTION_COLUMNS)
    assert mcr.main(["ledger", "normalize", "--all", "--apply"]) == 2
    capsys.readouterr()
    assert mcr.main(["ledger", "normalize", "--all"]) == 0
    out = capsys.readouterr().out
    assert "alpha: would add 2 column(s)" in out
    assert "beta: nothing to add" in out
    assert "gamma: no transactions.csv" in out
    assert not list((tmp_path / "portfolios").glob("*/*pre-normalize*"))


def test_cli_needs_exactly_one_target(capsys):
    assert mcr.main(["ledger", "normalize"]) == 2
    assert mcr.main(["ledger", "normalize", "--desk", "a", "--all"]) == 2
