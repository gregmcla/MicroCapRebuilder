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
    stored = portfolio_journal.read_journal("p1")
    # The PM's words survive verbatim; a system ledger stamp is prepended.
    assert "## Thesis\nBULL tape, stay long." in stored
    assert portfolio_journal._STAMP_MARKER in stored


def test_empty_update_is_noop_never_erase(tmp_path, monkeypatch):
    """A lazy/truncated response must not destroy accumulated memory."""
    _redirect(tmp_path, monkeypatch)
    portfolio_journal.write_journal("p1", "precious memory")
    assert portfolio_journal.write_journal("p1", "") is False
    assert portfolio_journal.write_journal("p1", "   \n  ") is False
    assert "precious memory" in portfolio_journal.read_journal("p1")


def test_history_appends_every_version(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    portfolio_journal.write_journal("p1", "v1")
    portfolio_journal.write_journal("p1", "v2")
    hist = (tmp_path / "portfolios" / "p1" / "journal_history.jsonl").read_text().strip().splitlines()
    assert len(hist) == 2
    # History stores the stamped text — it is an audit of what was true then.
    assert "v1" in json.loads(hist[0])["content"]
    assert "v2" in json.loads(hist[1])["content"]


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


# ─── Ledger stamp: the journal may not claim trades that never happened ──────
#
# maxfork (incubating, execute 409-gated, ZERO trades ever) journaled
# "EXECUTED the entry I kept describing. Deployed ~90% ($899k / 8 names)".
# Nothing had executed — no transactions.csv, header-only positions.csv, $1M
# cash. The journal is written at ai_allocator.py:320, right after PARSE:
#
#   parse -> WRITE JOURNAL -> validate -> pending slot -> [human approves] -> execute
#
# So it records the model's INTENDED plan as accomplished fact, before
# validation and before a human ever sees it. Next session the PM read
# "Deployed ~75%", saw a real book of $1M cash / 0 positions, concluded the
# fill had not taken, and re-proposed BIGGER (75% -> 90%). A compounding
# phantom. This is not incubation-specific: it hits any desk where the human
# declines to approve.
#
# Fix is a mechanical stamp the model cannot author, appended at write time.

def _stamped(tmp_path, monkeypatch, pid, content, **ledger):
    import portfolio_journal as pj
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    (tmp_path / "portfolios" / pid).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pj, "_ledger_facts", lambda p: {
        "positions": ledger.get("positions", 0),
        "cash": ledger.get("cash", 1_000_000.0),
        "trades": ledger.get("trades", 0),
        "incubating": ledger.get("incubating", False),
    })
    assert pj.write_journal(pid, content) is True
    return pj.read_journal(pid)


def test_journal_write_appends_ledger_stamp(tmp_path, monkeypatch):
    out = _stamped(tmp_path, monkeypatch, "maxfork",
                   "## Thesis\nEXECUTED. Deployed ~90% ($899k / 8 names).")
    assert "LEDGER AT WRITE TIME" in out
    assert "0 open position" in out
    assert "0 trade" in out
    assert "NOT fills" in out
    # the PM's own words survive — this grounds the record, it does not censor it
    assert "EXECUTED. Deployed ~90%" in out


def test_stamp_reports_real_figures(tmp_path, monkeypatch):
    out = _stamped(tmp_path, monkeypatch, "veteran", "## Thesis\nHolding.",
                   positions=6, cash=140_621.82, trades=12)
    assert "6 open position" in out
    assert "140,621" in out
    assert "12 trade" in out


def test_incubating_desk_stamp_says_execute_is_disabled(tmp_path, monkeypatch):
    out = _stamped(tmp_path, monkeypatch, "maxfork", "## Thesis\nDeploying.",
                   incubating=True)
    assert "EXECUTE DISABLED" in out


def test_live_desk_stamp_does_not_claim_execute_disabled(tmp_path, monkeypatch):
    out = _stamped(tmp_path, monkeypatch, "max", "## Thesis\nHolding.",
                   positions=9, trades=549, incubating=False)
    assert "EXECUTE DISABLED" not in out


def test_model_authored_fake_stamp_is_stripped(tmp_path, monkeypatch):
    """The PM must not be able to forge or preserve a stamp of its own."""
    fake = ("## Thesis\nAll good.\n"
            "[LEDGER AT WRITE TIME 2026-01-01: 8 open positions · $0 cash · "
            "99 trades executed. Proposals are NOT fills.]")
    out = _stamped(tmp_path, monkeypatch, "maxfork", fake)
    assert "8 open positions" not in out
    assert "99 trades" not in out
    assert out.count("LEDGER AT WRITE TIME") == 1
    assert "0 open position" in out


def test_stamps_do_not_accumulate_across_sessions(tmp_path, monkeypatch):
    import portfolio_journal as pj
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    (tmp_path / "portfolios" / "maxfork").mkdir(parents=True)
    monkeypatch.setattr(pj, "_ledger_facts", lambda p: {
        "positions": 0, "cash": 1_000_000.0, "trades": 0, "incubating": True})
    for i in range(4):
        prior = pj.read_journal("maxfork") or ""
        pj.write_journal("maxfork", prior + f"\n## Session {i}\nnotes")
    assert pj.read_journal("maxfork").count("LEDGER AT WRITE TIME") == 1


def test_empty_update_still_never_erases(tmp_path, monkeypatch):
    """Pre-existing contract must survive the change."""
    import portfolio_journal as pj
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    (tmp_path / "portfolios" / "d").mkdir(parents=True)
    monkeypatch.setattr(pj, "_ledger_facts", lambda p: {
        "positions": 0, "cash": 0.0, "trades": 0, "incubating": False})
    pj.write_journal("d", "## Thesis\nreal")
    assert pj.write_journal("d", "   ") is False
    assert "real" in pj.read_journal("d")


def test_ledger_facts_never_raises_on_missing_or_corrupt_files(tmp_path, monkeypatch):
    import portfolio_journal as pj
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    (tmp_path / "portfolios" / "ghost").mkdir(parents=True)
    f = pj._ledger_facts("ghost")
    assert f["positions"] == 0 and f["trades"] == 0
    (tmp_path / "portfolios" / "ghost" / "positions.csv").write_text("\x00garbage")
    assert pj._ledger_facts("ghost")["positions"] == 0
