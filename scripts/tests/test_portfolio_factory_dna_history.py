"""Desk creation and forks record the first DNA version (Talk First, Task 1.2)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dna_history  # noqa: E402
import portfolio_factory as factory  # noqa: E402


def _interview(dna="Hunt catalysts in unloved microcaps."):
    return {
        "refined_dna": dna,
        "name": "Test Desk",
        "universe": "microcap",
        "params": {
            "stop_loss_pct": {"value": 8.0, "why": "cut losers"},
            "risk_per_trade_pct": {"value": 1.5, "why": "small"},
            "max_position_pct": {"value": 15.0, "why": "spread"},
            "max_positions": {"value": 10, "why": "focus"},
        },
        "curated_tickers": [],
        "mandate_original": dna,
    }


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    import portfolio_journal
    # portfolio_journal binds its data root at import; MCR_DATA_DIR does not reach it.
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    # The journal's ledger stamp loads desk state, which reaches the regime
    # benchmark on Yahoo; the birth note is not what this file tests.
    monkeypatch.setattr(portfolio_journal, "_ledger_stamp", lambda _pid: "[ledger stamp]")
    return tmp_path


def test_birth_and_fork_record_history(isolated):
    factory.birth("parent-desk", 50_000.0, interview=_interview(), run_day_zero=False)
    parent_cfg = factory._config_path("parent-desk")
    rows = dna_history.read_history(parent_cfg)
    assert len(rows) == 1
    assert rows[0]["source"] == "created" and rows[0]["parent_id"] is None
    assert rows[0]["dna"] == "Hunt catalysts in unloved microcaps."
    assert rows[0]["settings"]["max_positions"] == 10
    assert rows[0]["settings"]["constraint_enforcement.max_positions"] == "hard"

    factory.fork("parent-desk", "child-desk", 25_000.0, mandate_tweak="Only healthcare.",
                 run_day_zero=False)
    child = dna_history.read_history(factory._config_path("child-desk"))
    assert [r["source"] for r in child] == ["forked"]
    assert child[0]["parent_id"] == "parent-desk"
    assert "Only healthcare." in child[0]["dna"]
    # the parent's history is untouched by the fork
    assert len(dna_history.read_history(parent_cfg)) == 1


def test_history_failure_does_not_abort_birth(isolated, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(dna_history, "record_birth", boom)
    result = factory.birth("hist-fails", 50_000.0, interview=_interview(), run_day_zero=False)
    assert result["status"] == "active"
    assert factory._config_path("hist-fails").exists()
    assert not dna_history.history_path(factory._config_path("hist-fails")).exists()
