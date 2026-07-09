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


# ─── journal_lookback (accountability loop, 2026-07-09) ────────────────────────

def _write_versions(pid, texts, source="ai_allocator"):
    for t in texts:
        assert portfolio_journal.write_journal(pid, t, source=source)


def test_lookback_returns_none_with_fewer_than_two_versions(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    assert portfolio_journal.journal_lookback("p1") is None
    _write_versions("p1", ["only one version"])
    assert portfolio_journal.journal_lookback("p1") is None


def test_lookback_picks_n_versions_back_clamped(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    _write_versions("p1", [f"version {i}" for i in range(5)])  # v0..v4, current=v4
    lb = portfolio_journal.journal_lookback("p1", versions_back=3)
    assert lb["excerpt"].startswith("version 1")
    assert lb["versions_back"] == 3
    # Ask further back than history holds → clamps to the oldest
    lb = portfolio_journal.journal_lookback("p1", versions_back=99)
    assert lb["excerpt"].startswith("version 0")
    assert lb["versions_back"] == 4


def test_lookback_prefers_thesis_section_and_truncates(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    body = "# Journal\n\n## Thesis (current read)\n" + ("T" * 700) + "\n\n## Watching\nstuff"
    _write_versions("p1", [body, "newer version"])
    lb = portfolio_journal.journal_lookback("p1", versions_back=1)
    assert lb["excerpt"].startswith("## Thesis")
    assert "## Watching" not in lb["excerpt"]
    assert lb["excerpt"].endswith("…")            # truncated at cap
    assert len(lb["excerpt"]) <= 601


def test_lookback_ignores_non_allocator_versions(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    _write_versions("p1", ["factory seed"], source="factory")
    _write_versions("p1", ["allocator v1"])
    # Only one allocator-written version → nothing to grade against
    assert portfolio_journal.journal_lookback("p1") is None
    _write_versions("p1", ["allocator v2"])
    lb = portfolio_journal.journal_lookback("p1", versions_back=1)
    assert lb["excerpt"].startswith("allocator v1")
