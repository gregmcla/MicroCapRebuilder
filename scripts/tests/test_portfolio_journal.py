"""portfolio_journal — the PM's persistent memory (P2, 2026-07-05 roadmap)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import portfolio_journal


def _redirect(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)


def test_read_missing_returns_none(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    assert portfolio_journal.read_journal("p1") is None


def test_write_then_read_roundtrip(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    assert portfolio_journal.write_journal("p1", "## Thesis\nBULL tape, stay long.")
    assert portfolio_journal.read_journal("p1") == "## Thesis\nBULL tape, stay long."


def test_empty_update_is_noop_never_erase(tmp_path, monkeypatch):
    """A lazy/truncated response must not destroy accumulated memory."""
    _redirect(tmp_path, monkeypatch)
    portfolio_journal.write_journal("p1", "precious memory")
    assert portfolio_journal.write_journal("p1", "") is False
    assert portfolio_journal.write_journal("p1", "   \n  ") is False
    assert portfolio_journal.read_journal("p1") == "precious memory"


def test_history_appends_every_version(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    portfolio_journal.write_journal("p1", "v1")
    portfolio_journal.write_journal("p1", "v2")
    hist = (tmp_path / "portfolios" / "p1" / "journal_history.jsonl").read_text().strip().splitlines()
    assert len(hist) == 2
    assert json.loads(hist[0])["content"] == "v1"
    assert json.loads(hist[1])["content"] == "v2"


def test_oversized_journal_is_truncated_at_cap(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    portfolio_journal.write_journal("p1", "x" * (portfolio_journal.MAX_JOURNAL_CHARS + 5000))
    stored = portfolio_journal.read_journal("p1")
    assert len(stored) <= portfolio_journal.MAX_JOURNAL_CHARS + 50
    assert stored.endswith("[truncated at cap]")
