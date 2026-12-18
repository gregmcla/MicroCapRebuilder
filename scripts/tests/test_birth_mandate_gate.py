"""New desks enforce the mandate gate from birth; day zero scans, judges, then builds."""
import json
from unittest.mock import patch

import pytest

import mandate_gate
import mandate_store as ms
import portfolio_factory as factory
import watchlist_manager


def _interview(dna="Invest only in AI companies.", universe="microcap"):
    return {
        "refined_dna": dna, "name": "Test Desk", "universe": universe,
        "params": {
            "stop_loss_pct": {"value": 8.0, "why": "cut losers"},
            "risk_per_trade_pct": {"value": 1.5, "why": "small"},
            "max_position_pct": {"value": 15.0, "why": "spread"},
            "max_positions": {"value": 10, "why": "focus"},
        },
        "curated_tickers": [], "mandate_original": dna,
    }


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    import portfolio_journal
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    monkeypatch.setattr(portfolio_journal, "_ledger_stamp", lambda _pid: "[ledger stamp]")
    return tmp_path


def _config(pid):
    return json.loads(factory._config_path(pid).read_text())


def test_birth_writes_enforce_block(isolated):
    factory.birth("fresh-desk", 50_000.0, interview=_interview(), run_day_zero=False)
    assert _config("fresh-desk")["mandate_gate"] == {
        "mode": "enforce", "borderline": "include", "max_names_per_pass": 3000, "max_usd_per_day": 5.0}


def test_fork_writes_enforce_block_and_copies_no_verdicts(isolated):
    factory.birth("parent-desk", 50_000.0, interview=_interview(), run_day_zero=False)
    cfg = _config("parent-desk")
    cfg["mandate_gate"]["mode"] = "off"
    factory._save_config("parent-desk", cfg)
    ms.append_verdicts("parent-desk", [{
        "dna_hash": ms.dna_hash(cfg["strategy_dna"]), "ticker": "NVDA", "verdict": "in", "reason": "r",
        "basis": "description", "facts_hash": "x", "prompt_version": 1, "model": "m",
        "judged_at": "2026-12-18T10:00:00"}])
    factory.fork("parent-desk", "child-desk", 25_000.0, run_day_zero=False)
    assert _config("child-desk")["mandate_gate"]["mode"] == "enforce"
    assert not ms.verdicts_path("child-desk").exists()
    assert ms.verdicts_path("parent-desk").exists()


def test_birth_still_writes_etf_disabled_without_etfs(isolated):
    factory.birth("ai-only", 50_000.0, interview=_interview(universe="allcap"), run_day_zero=False)
    assert _config("ai-only")["universe"]["sources"]["etf_holdings"] == {"enabled": False, "etfs": []}


def _born(isolated, pid="gated-desk", mode="enforce"):
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    if mode != "enforce":
        cfg = _config(pid)
        cfg["mandate_gate"]["mode"] = mode
        factory._save_config(pid, cfg)
    return pid


def test_day_zero_scan_then_pass_then_rebuild(isolated):
    pid = _born(isolated)
    calls = []

    def fake_update(**kw):
        calls.append(("update", kw))
        return {"total_active": 0 if kw["run_discovery"] else 41, "discovered": 300,
                "mandate": {"status": "pass"}}

    def fake_pass(p, **kw):
        calls.append(("pass", p))
        return {"status": "complete", "judged": 300, "dna_hash": "h"}

    finishes = []
    with patch.object(watchlist_manager, "update_watchlist", side_effect=fake_update), \
         patch.object(mandate_gate, "run_full_pass", side_effect=fake_pass), \
         patch("scan_health.finish", side_effect=lambda *a, **k: finishes.append((a, k))):
        out = factory.day_zero(pid)
    assert [c[0] for c in calls] == ["update", "pass", "update"]
    first, last = calls[0][1], calls[2][1]
    assert first == {"run_discovery": True, "portfolio_id": pid, "full_universe": True, "mandate_judge": False}
    assert last == {"run_discovery": False, "portfolio_id": pid, "mandate_judge": False}
    assert finishes[0][1]["board_after"] == 41 and finishes[0][1]["force_rebuild"] is True
    assert finishes[0][1]["mandate"] == {"status": "pass"}
    assert out["mandate"]["board"] == 41 and out["mandate"]["pass"]["status"] == "complete"
    assert out["scan"]["active"] == 41


def test_day_zero_pass_failure_leaves_empty_board_and_born_desk(isolated):
    pid = _born(isolated)
    calls = []

    def fake_update(**kw):
        calls.append(kw)
        return {"total_active": 0, "discovered": 300}

    err = {"status": "error", "error": "No Anthropic key is set on this server."}
    with patch.object(watchlist_manager, "update_watchlist", side_effect=fake_update), \
         patch.object(mandate_gate, "run_full_pass", return_value=err), \
         patch("scan_health.finish") as finish:
        out = factory.day_zero(pid)
    assert len(calls) == 1 and calls[0]["run_discovery"] is True       # no rebuild after a failed pass
    finish.assert_not_called()
    assert out["mandate"] == {"pass": err, "board": 0}
    assert out["scan"]["active"] == 0 and factory._config_path(pid).exists()


def test_day_zero_unchanged_when_gate_off(isolated):
    pid = _born(isolated, "off-desk", mode="off")
    calls = []

    def fake_update(**kw):
        calls.append(kw)
        return {"total_active": 12, "discovered": 300}

    with patch.object(watchlist_manager, "update_watchlist", side_effect=fake_update), \
         patch.object(mandate_gate, "run_full_pass") as run_pass:
        out = factory.day_zero(pid)
    assert calls == [{"run_discovery": True, "portfolio_id": pid, "full_universe": True}]
    run_pass.assert_not_called()
    assert "mandate" not in out and out["scan"]["active"] == 12


def test_day_zero_survives_a_crashing_pass(isolated):
    pid = _born(isolated)
    with patch.object(watchlist_manager, "update_watchlist", return_value={"total_active": 0}), \
         patch.object(mandate_gate, "run_full_pass", side_effect=RuntimeError("boom")):
        out = factory.day_zero(pid)
    assert "boom" in out["scan"]["error"]
