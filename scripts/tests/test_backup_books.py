"""Book backups (P0, 2026-07-05 roadmap): the ledgers are gitignored — these
snapshots are the ONLY history the books have."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def _seed_portfolio_dir(root: Path, pid: str) -> Path:
    d = root / "portfolios" / pid
    d.mkdir(parents=True)
    (d / "transactions.csv").write_text("transaction_id,ticker\nabc,AAPL\n")
    (d / "positions.csv").write_text("ticker,shares\nAAPL,10\n")
    (d / "daily_snapshots.csv").write_text("date,cash\n2026-07-05,100\n")
    (d / "post_mortems.csv").write_text("transaction_id,ticker\n")
    (d / "config.json").write_text(json.dumps({"starting_capital": 1000}))
    (d / "journal.md").write_text("# Journal\n")
    (d / "journal_history.jsonl").write_text('{"entry_id":"j1"}\n')
    (d / "journal_pending").mkdir()
    (d / "journal_pending" / "pending.json").write_text('{"status":"pending"}\n')
    (d / "evaluation").mkdir()
    (d / "evaluation" / "ledger.jsonl").write_text('{"event_id":"e1"}\n')
    (d / "learning").mkdir()
    (d / "learning" / "baseline_weights.json").write_text('{"immutable":true}\n')
    (root / "portfolios.json").parent.mkdir(exist_ok=True)
    (root / "portfolios.json").write_text(json.dumps({"portfolios": {pid: {"id": pid}}}))
    return d


def test_backup_snapshots_all_book_files(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    _seed_portfolio_dir(tmp_path, "p1")

    dest = backup_books.backup_books()
    assert dest is not None
    files = {f.name for f in (dest / "p1").iterdir()}
    assert files == {"transactions.csv", "positions.csv", "daily_snapshots.csv",
                     "post_mortems.csv", "config.json", "journal.md",
                     "journal_history.jsonl", "journal_pending", "learning",
                     "evaluation"}
    # Content is a faithful copy
    assert (dest / "p1" / "transactions.csv").read_text() == "transaction_id,ticker\nabc,AAPL\n"
    assert (dest / "p1" / "evaluation" / "ledger.jsonl").read_text() == \
        '{"event_id":"e1"}\n'
    assert (dest / "p1" / "learning" / "baseline_weights.json").read_text() == \
        '{"immutable":true}\n'
    assert (dest / "p1" / "journal_pending" / "pending.json").read_text() == \
        '{"status":"pending"}\n'
    assert (dest / "_shared" / "portfolios.json").exists()


def test_backup_includes_shared_learning_history(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    _seed_portfolio_dir(tmp_path, "p1")
    (tmp_path / "shared_observations.json").write_text('{"observations":[]}\n')

    dest = backup_books.backup_books(portfolio_id="p1")

    assert (dest / "_shared" / "shared_observations.json").read_text() == \
        '{"observations":[]}\n'


def test_backup_single_portfolio(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    _seed_portfolio_dir(tmp_path, "p1")
    _seed_portfolio_dir(tmp_path, "p2")

    dest = backup_books.backup_books(portfolio_id="p1")
    assert (dest / "p1").exists()
    assert not (dest / "p2").exists()


def test_ensure_daily_backup_skips_when_fresh(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    _seed_portfolio_dir(tmp_path, "p1")

    first = backup_books.ensure_daily_backup()
    assert first is not None, "first call must create a backup"
    second = backup_books.ensure_daily_backup()
    assert second is None, "second call within 24h must be a no-op"


def test_retention_prunes_old_but_keeps_minimum(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    _seed_portfolio_dir(tmp_path, "p1")
    bdir = tmp_path / "backups"
    bdir.mkdir()
    # 15 fake old backup dirs, mtime 90 days ago
    old = time.time() - 90 * 86400
    for i in range(15):
        d = bdir / f"2026-01-{i+1:02d}_000000"
        d.mkdir()
        import os
        os.utime(d, (old, old))

    backup_books.backup_books()  # triggers prune
    remaining = [d for d in bdir.iterdir() if d.is_dir()]
    # 15 old + 1 new = 16; prune removes >30d-old dirs but keeps at least MIN_KEEP total
    assert len(remaining) >= backup_books.MIN_KEEP
    assert len(remaining) < 16, "nothing was pruned"


def test_missing_files_are_skipped_not_fatal(tmp_path, monkeypatch):
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path)
    d = tmp_path / "portfolios" / "sparse"
    d.mkdir(parents=True)
    (d / "transactions.csv").write_text("transaction_id\n")  # only one file exists
    (tmp_path / "portfolios.json").write_text(json.dumps({"portfolios": {"sparse": {}}}))

    dest = backup_books.backup_books()
    assert (dest / "sparse" / "transactions.csv").exists()
