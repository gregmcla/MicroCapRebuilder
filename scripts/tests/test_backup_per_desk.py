#!/usr/bin/env python3
"""ensure_daily_backup must protect every desk, not just the fleet aggregate.

Audit 0.6: freshness was `max(mtime)` across ALL snapshot dirs. A single-desk
pre-execute backup created a fresh dir that reset that global clock, so the
all-desk daily backup was skipped whenever ANY desk executed in the last 24h.
Result: active desks that didn't execute (max2, quiet-strength) went days with
no backup — on books that have no git history.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backup_books as bb  # noqa: E402


def _setup(tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "portfolios").mkdir(parents=True)
    # Two desks, each with a positions file so backup_books has something to copy.
    for pid in ("deskA", "deskB"):
        d = data / "portfolios" / pid
        d.mkdir()
        (d / "positions.csv").write_text("ticker,shares\nAAA,10\n")
    (data / "portfolios.json").write_text('{"portfolios": {"deskA": {}, "deskB": {}}}')
    monkeypatch.setattr(bb, "DATA_DIR", data)
    return data


def test_stale_desk_gets_backed_up_even_if_another_is_fresh(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    backups = data / "backups"

    # deskA backed up just now; deskB last backed up ~2 days ago.
    fresh = backups / "2026-07-22_090000" / "deskA"
    fresh.mkdir(parents=True)
    (fresh / "positions.csv").write_text("x")
    stale = backups / "2026-07-20_090000" / "deskB"
    stale.mkdir(parents=True)
    (stale / "positions.csv").write_text("x")
    two_days_ago = time.time() - 2 * 86400
    os.utime(stale, (two_days_ago, two_days_ago))
    os.utime(stale.parent, (two_days_ago, two_days_ago))

    result = bb.ensure_daily_backup()

    assert result is not None, "a stale desk (deskB) must trigger a backup"
    # deskB must now have a backup dir dated today.
    newest_b = bb._newest_backup_mtime("deskB")
    assert time.time() - newest_b < 3600, "deskB should be freshly backed up"


def test_all_desks_fresh_skips(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    backups = data / "backups"
    for pid in ("deskA", "deskB"):
        d = backups / "2026-07-22_090000" / pid
        d.mkdir(parents=True)
        (d / "positions.csv").write_text("x")
    assert bb.ensure_daily_backup() is None, "all desks fresh → no backup"


def test_observations_json_is_backed_up(tmp_path, monkeypatch):
    """Audit 3.1: observations.json (learned rules) must be in BOOK_FILES."""
    assert "observations.json" in bb.BOOK_FILES


def test_governed_learning_directory_is_backed_up(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    learning = data / "portfolios" / "deskA" / "learning"
    learning.mkdir()
    (learning / "baseline_weights.json").write_text('{"immutable": true}\n')

    result = bb.backup_books(portfolio_id="deskA")

    assert result is not None
    assert (result / "deskA" / "learning" / "baseline_weights.json").exists()


def test_evaluation_ledger_and_promotion_approvals_are_backed_up(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    evaluation = data / "portfolios" / "deskA" / "evaluation"
    evaluation.mkdir()
    (evaluation / "ledger.jsonl").write_text('{"event_type":"PROMOTION_EVIDENCE"}\n')

    result = bb.backup_books(portfolio_id="deskA")

    assert result is not None
    assert (result / "deskA" / "evaluation" / "ledger.jsonl").exists()


def test_shared_observation_history_is_backed_up(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    (data / "shared_observations.json").write_text('{"observations": []}\n')

    result = bb.backup_books(portfolio_id="deskA")

    assert result is not None
    assert (result / "_shared" / "shared_observations.json").exists()


def test_journals_pending_records_and_registry_are_backed_up(tmp_path, monkeypatch):
    data = _setup(tmp_path, monkeypatch)
    desk = data / "portfolios" / "deskA"
    (desk / "journal.md").write_text("# Journal\n")
    (desk / "journal_history.jsonl").write_text('{"entry_id":"j1"}\n')
    (desk / "journal_pending").mkdir()
    (desk / "journal_pending" / "pending.json").write_text(
        '{"status":"pending"}\n')

    result = bb.backup_books(portfolio_id="deskA")

    assert result is not None
    assert (result / "deskA" / "journal.md").exists()
    assert (result / "deskA" / "journal_history.jsonl").exists()
    assert (result / "deskA" / "journal_pending" / "pending.json").exists()
    assert (result / "_shared" / "portfolios.json").read_text() == \
        (data / "portfolios.json").read_text()
