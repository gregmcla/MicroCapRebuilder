"""Full pass, estimate, pass status and `mcr mandate`. The model is always a mock transport."""
import argparse
import fcntl
import json
import threading
import time
from pathlib import Path

import pytest

import mandate_gate as mg
import mandate_model as mm
import mandate_store as ms
import metadata_cache as mc
from portfolio_config import migrate_config_document

from .mandate_fakes import fake_client

PID = "aifrontier"
DNA = "Invest only in AI companies."


def _config(**gate):
    legacy = {"starting_capital": 1_000_000.0, "ai_driven": True, "default_stop_loss_pct": 8.0,
              "risk_per_trade_pct": 10.0, "max_position_pct": 15.0, "max_positions": 10,
              "enforce_max_positions": True, "strategy_dna": DNA,
              "mandate_gate": {"mode": "enforce", **gate},
              "enhanced_trading": {"layer3": {"enable_composition": True, "sector_limit_pct": 40.0,
                                              "correlation_threshold": 0.7, "max_correlated_positions": 3,
                                              "top3_limit_pct": 45.0, "correlation_lookback_days": 60}}}
    return migrate_config_document(legacy)


def _names(n, prefix="T"):
    return [f"{prefix}{i:03d}" for i in range(n)]


def _scored(names, pid=PID):
    from score_store import ScoreStore
    ScoreStore(pid).save_scores([
        {"ticker": t, "composite": 90.0 - i * 0.01, "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
         "volume": 50.0, "volatility": 50.0, "value_timing": 50.0} for i, t in enumerate(names)])


def _facts(names, summary="Makes AI things."):
    mc.save_info_cache({t: ({"longName": t, "longBusinessSummary": summary}, time.time()) for t in names})


def _write_config(cfg, pid=PID):
    import data_files
    d = data_files.PORTFOLIOS_DIR / pid
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text(json.dumps(cfg))


def test_pool_is_rank_order_then_pins_then_creation_seeds():
    import data_files
    _scored(["A1", "A2"])
    d = data_files.PORTFOLIOS_DIR / PID
    d.mkdir(parents=True, exist_ok=True)
    (d / "core_watchlist.jsonl").write_text(json.dumps({"ticker": "PIN1"}) + "\n" + json.dumps("PIN2") + "\n")
    (d / "curated_universe.json").write_text(json.dumps(
        {"s": {"tier_1_core": ["SEED1", "a1"], "tier_2_extended": ["SEED2"]}, "meta": 3}))
    assert mg.pass_pool(PID, _config()) == ["A1", "A2", "PIN1", "PIN2", "SEED1", "SEED2"]


def test_pass_judges_whole_pool_in_batches_of_40():
    names = _names(100)
    _scored(names)
    _facts(names)
    client, cap = fake_client()
    doc = mg.run_full_pass(PID, client=client, config=_config())
    assert [len(b) for b in cap.sent_batches] in ([40, 40, 20], [40, 20, 40], [20, 40, 40])
    assert doc["status"] == "complete" and doc["judged"] == 100 and doc["failed"] == 0 and doc["cost_usd"] > 0
    assert len(ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker) == 100
    saved = json.loads(ms.pass_status_path(PID).read_text())
    assert saved["status"] == "complete" and saved["done"] == 100 and saved["total"] == 100
    assert mg.full_pass_exists(PID, ms.dna_hash(DNA))
    assert not mg.full_pass_exists(PID, "some other hash")


def test_second_pass_refused_while_running():
    _scored(_names(10))
    _facts(_names(10))
    lock = ms.pass_lock_path(PID)
    lock.parent.mkdir(parents=True, exist_ok=True)
    got, release = threading.Event(), threading.Event()

    def hold():
        with lock.open("a") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            got.set()
            release.wait(10)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    t = threading.Thread(target=hold)
    t.start()
    assert got.wait(5)
    client, cap = fake_client()
    with pytest.raises(mg.PassRunning):
        mg.run_full_pass(PID, client=client, config=_config())
    assert cap.n == 0
    release.set()
    t.join(5)


def test_stale_running_status_reads_interrupted():
    ms.write_json_atomic(ms.pass_status_path(PID), {"status": "running", "done": 40, "total": 500})
    assert mg.pass_status(PID)["status"] == "interrupted"
    assert mg.pass_status(PID)["done"] == 40
    assert mg.pass_status("never-ran") == {"status": "none"}


def test_running_status_is_believed_while_the_lock_is_held():
    _scored(_names(5))
    _facts(_names(5))
    seen = []
    client, _ = fake_client()
    mg.run_full_pass(PID, client=client, config=_config(), on_progress=lambda d, t: seen.append(mg.pass_status(PID)))
    assert seen and seen[0]["status"] == "running"


def test_pass_and_scan_append_concurrently_lose_no_lines():
    a, b = _names(120, "A"), _names(120, "B")
    _scored(a)
    _facts(a + b)
    client_a, _ = fake_client()
    client_b, _ = fake_client()
    errors = []

    def do_pass():
        try:
            mg.run_full_pass(PID, client=client_a, config=_config())
        except Exception as exc:  # pragma: no cover - surfaced by the assertion below
            errors.append(exc)

    def do_scan():
        try:
            mg.judge(PID, DNA, b, client=client_b, kind="scan", max_names=500, max_usd_per_day=5.0,
                     deadline_s=60, concurrency=2)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=do_pass), threading.Thread(target=do_scan)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    lines = ms.verdicts_path(PID).read_text().splitlines()
    assert len(lines) == 240 and all(isinstance(json.loads(l), dict) for l in lines)
    assert len(ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker) == 240


def test_estimate_counts_only_unjudged_with_facts():
    names = _names(100)
    _scored(names)
    _facts(names[:90])                       # 10 names have no company record yet
    client, _ = fake_client()
    mg.judge(PID, DNA, names[:30], client=client, kind="pass", max_names=500, max_usd_per_day=5.0,
             deadline_s=60, concurrency=1)
    est = mg.estimate_pass(PID, _config())
    assert est["names"] == 60 and est["waiting_for_facts"] == 10 and est["requests"] == 2
    assert est["est_usd"] == pytest.approx(round(mm.estimate_request_usd(40) + mm.estimate_request_usd(20), 2))
    assert est["max_names"] == 3000 and est["usd_left_today"] <= 5.0


def test_no_client_status_error_message():
    _scored(_names(5))
    _facts(_names(5))
    import unittest.mock as um
    with um.patch.object(mm, "get_client", lambda: None):
        doc = mg.run_full_pass(PID, config=_config())
    assert doc["status"] == "error" and doc["error"] == "No Anthropic key is set on this server."
    assert not ms.verdicts_path(PID).exists()
    assert mg.pass_status(PID)["status"] == "error"


def test_failed_batches_make_an_error_status_only_when_nothing_worked():
    _scored(_names(10))
    _facts(_names(10))
    bad, _ = fake_client(status=500)
    doc = mg.run_full_pass(PID, client=bad, config=_config())
    assert doc["status"] == "error" and doc["error"]
    assert not ms.verdicts_path(PID).exists()


def test_empty_dna_is_an_error_not_a_call():
    cfg = _config()
    cfg["strategy_dna"] = " "
    client, cap = fake_client()
    doc = mg.run_full_pass(PID, client=client, config=cfg)
    assert doc["status"] == "error" and "no strategy DNA" in doc["error"] and cap.n == 0


def test_scan_skips_incremental_while_pass_runs():
    names = _names(20)
    _scored(names)
    _facts(names)
    lock = ms.pass_lock_path(PID)
    lock.parent.mkdir(parents=True, exist_ok=True)
    client, cap = fake_client()
    with lock.open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        ranked = [(t, 80.0, 0.0) for t in names]
        decision = mg.scan_step(PID, _config(), ranked=ranked, scanned=None, extra=[], core=set(),
                                board_before=50, judge_now=True, client=client)
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    assert cap.n == 0 and not decision.passed and "a full pass is running" in decision.reason


# ── command line ────────────────────────────────────────────────────────────

def _args(cmd, desk=PID, yes=False):
    return argparse.Namespace(mandate_cmd=cmd, desk=desk, yes=yes)


def test_cli_without_yes_makes_no_call(capsys, monkeypatch):
    import mcr
    names = _names(50)
    _scored(names)
    _facts(names)
    _write_config(_config())
    client, cap = fake_client()
    monkeypatch.setattr(mm, "get_client", lambda: client)
    assert mcr.cmd_mandate(_args("judge")) == 0
    out = capsys.readouterr().out
    assert cap.n == 0 and "50 companies to judge in 2 requests, about $" in out
    assert "Add --yes to start (paid)." in out


def test_cli_with_yes_runs_pass(capsys, monkeypatch):
    import mcr
    names = _names(50)
    _scored(names)
    _facts(names)
    _write_config(_config())
    client, cap = fake_client()
    monkeypatch.setattr(mm, "get_client", lambda: client)
    assert mcr.cmd_mandate(_args("judge", yes=True)) == 0
    out = capsys.readouterr().out
    assert cap.n == 2 and "Judged 50 companies" in out
    assert f"Next scan rebuilds the board; or run: mcr fetch --portfolio {PID} --scan" in out


def test_cli_with_yes_and_no_key_fails_in_words(capsys, monkeypatch):
    import mcr
    _scored(_names(5))
    _facts(_names(5))
    _write_config(_config())
    monkeypatch.setattr(mm, "get_client", lambda: None)
    assert mcr.cmd_mandate(_args("judge", yes=True)) == 1
    assert "The full pass failed: No Anthropic key is set on this server." in capsys.readouterr().out


def test_cli_status_reports_counts_and_pass(capsys):
    import mcr
    names = _names(10)
    _scored(names)
    _facts(names)
    _write_config(_config())
    client, _ = fake_client(lambda t: "out" if t.endswith("0") else "in")
    mg.run_full_pass(PID, client=client, config=_config())
    assert mcr.cmd_mandate(_args("status")) == 0
    out = capsys.readouterr().out
    assert "mandate gate enforce; 9 in, 0 borderline, 1 out" in out and "Last full pass: complete" in out


def test_parser_has_the_mandate_subcommands():
    import mcr
    args = mcr.build_parser().parse_args(["mandate", "judge", "aifrontier", "--yes"])
    assert (args.mandate_cmd, args.desk, args.yes) == ("judge", "aifrontier", True)
    assert mcr.build_parser().parse_args(["mandate", "status", "x"]).mandate_cmd == "status"
