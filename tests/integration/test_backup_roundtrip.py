"""Local book backups round-trip: back up every desk, restore into a fresh
tree, and the restore verifier finds the same books and evaluation evidence.

Uses the real writers (seed_portfolio's CSVs, evaluation_ledger.append_event)
and MCR's own restore verifier. Everything lives under tmp_path.
"""
import importlib.util
import json
import shutil
from pathlib import Path

import backup_books
import evaluation_ledger
from evaluation_ledger import EventDraft, EventType


def _verifier():
    path = Path(__file__).resolve().parents[2] / "deploy/private-hosted/verify_restore.py"
    spec = importlib.util.spec_from_file_location("roundtrip_verify_restore", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _open_cycle(portfolio_id: str, trace_id: str) -> EventDraft:
    return EventDraft(
        portfolio_id=portfolio_id, trace_id=trace_id, event_type=EventType.CYCLE_OPENED,
        occurred_at="2026-10-30T14:30:00+00:00", event_id=f"{trace_id}-open", source="test",
        payload={"decision_session_date": "2026-10-30", "analyze_mode": "test"},
    )


def _buy(ticker, shares, price, tid):
    return {"transaction_id": tid, "date": "2026-10-30T10:00:00", "ticker": ticker,
            "action": "BUY", "shares": shares, "price": price, "total_value": shares * price,
            "stop_loss": price * 0.9, "take_profit": price * 1.5, "reason": "SIGNAL"}


def _position(ticker, shares, price):
    return {"ticker": ticker, "shares": shares, "avg_cost_basis": price, "current_price": price,
            "market_value": shares * price, "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
            "stop_loss": price * 0.9, "take_profit": price * 1.5, "entry_date": "2026-10-30"}


def test_backup_restore_round_trip_preserves_books_and_evidence(seed_portfolio, monkeypatch, tmp_path):
    data = tmp_path / "live/data"
    data.mkdir(parents=True)
    monkeypatch.setenv("MCR_DATA_DIR", str(data))
    desks = []
    for tickers in (("AAA",), ("BBB", "CCC")):
        sp = seed_portfolio(
            starting_capital=100_000,
            transactions=[_buy(t, 10, 20.0, f"t{i}") for i, t in enumerate(tickers)],
            positions=[_position(t, 10, 20.0) for t in tickers],
        )
        ledger = sp.portfolio_dir / "evaluation/ledger.jsonl"
        evaluation_ledger.append_event(_open_cycle(sp.portfolio_id, f"{sp.portfolio_id}-trace"), ledger)
        (sp.portfolio_dir / "journal.md").write_text(f"# {sp.portfolio_id}\n")
        desks.append(sp)
    monkeypatch.setattr(backup_books, "DATA_DIR", data)

    snapshot = backup_books.backup_books()
    assert snapshot is not None and snapshot.parent == data / "backups"

    # Restore exactly as an operator would: desk folders back under
    # portfolios/, the shared registry back at the data root.
    restored = tmp_path / "restored"
    for sp in desks:
        shutil.copytree(snapshot / sp.portfolio_id, restored / "data/portfolios" / sp.portfolio_id)
    shutil.copy2(snapshot / "_shared/portfolios.json", restored / "data/portfolios.json")

    for sp in desks:
        books = {name: blob for name, blob in _tree(sp.portfolio_dir).items()
                 if name.split("/")[0] in backup_books.BOOK_FILES}
        assert _tree(restored / "data/portfolios" / sp.portfolio_id) == books
        # Scan output is rebuilt by the next scan, so it is not a book.
        assert "watchlist.jsonl" in _tree(sp.portfolio_dir) and "watchlist.jsonl" not in books
    registered = set(json.loads((restored / "data/portfolios.json").read_text())["portfolios"])
    assert registered == {sp.portfolio_id for sp in desks}

    import data_files
    import portfolio_state
    # verify() repoints these globals; register them so teardown restores them.
    for attr in ("DATA_DIR", "PORTFOLIOS_DIR", "CONFIG_FILE"):
        monkeypatch.setattr(data_files, attr, getattr(data_files, attr))
    monkeypatch.setattr(portfolio_state, "_get_cached_regime_analysis",
                        portfolio_state._get_cached_regime_analysis)
    result = _verifier().verify(restored)
    assert result["ok"], result
    by_desk = {row["desk"]: row for row in result["desks"]}
    for sp in desks:
        assert by_desk[sp.portfolio_id]["holdings_reconcile"] is True
        assert by_desk[sp.portfolio_id]["evaluation_events"] == 1


def test_a_restore_from_a_damaged_backup_is_caught(seed_portfolio, monkeypatch, tmp_path):
    data = tmp_path / "live/data"
    data.mkdir(parents=True)
    monkeypatch.setenv("MCR_DATA_DIR", str(data))
    sp = seed_portfolio(starting_capital=100_000, transactions=[_buy("AAA", 10, 20.0, "t1")],
                        positions=[_position("AAA", 10, 20.0)])
    ledger = sp.portfolio_dir / "evaluation/ledger.jsonl"
    evaluation_ledger.append_event(_open_cycle(sp.portfolio_id, "trace-x"), ledger)
    monkeypatch.setattr(backup_books, "DATA_DIR", data)
    snapshot = backup_books.backup_books(sp.portfolio_id)

    restored = tmp_path / "restored"
    shutil.copytree(snapshot / sp.portfolio_id, restored / "data/portfolios" / sp.portfolio_id)
    shutil.copy2(snapshot / "_shared/portfolios.json", restored / "data/portfolios.json")
    copy = restored / "data/portfolios" / sp.portfolio_id / "evaluation/ledger.jsonl"
    copy.write_bytes(copy.read_bytes().replace(b"test", b"tset", 1))

    import data_files
    import portfolio_state
    for attr in ("DATA_DIR", "PORTFOLIOS_DIR", "CONFIG_FILE"):
        monkeypatch.setattr(data_files, attr, getattr(data_files, attr))
    monkeypatch.setattr(portfolio_state, "_get_cached_regime_analysis",
                        portfolio_state._get_cached_regime_analysis)
    result = _verifier().verify(restored)
    assert not result["ok"]
    assert f"{sp.portfolio_id}: sequence 1: event_hash mismatch" in result["errors"]
