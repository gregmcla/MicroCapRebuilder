"""Mandate API routes, called as functions the way test_portfolio_config_api.py does."""
import fcntl
import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "tests"))

import mandate_gate as mg  # noqa: E402
import mandate_model as mm  # noqa: E402
import mandate_store as ms  # noqa: E402
import metadata_cache as mc  # noqa: E402
from api.routes import mandate as routes  # noqa: E402
from mandate_fakes import fake_client, mandate_config  # noqa: E402

PID = "aifrontier"
DNA = "Invest only in AI companies."


@pytest.fixture(autouse=True)
def _desk(monkeypatch, tmp_path):
    # tests/conftest.py does not bridge data_files (scripts/tests/conftest.py does): pin it here,
    # or the pin, watchlist and curated files land in the real data/ tree.
    import data_files
    monkeypatch.setattr(data_files, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    cfg = mandate_config()
    cfg["created_at"] = "2026-12-18T09:00:00"
    monkeypatch.setattr(routes, "_config", lambda _pid: cfg)
    monkeypatch.setattr(mg, "_held_tickers", lambda _pid: set())
    return cfg


def _scored(names):
    from score_store import ScoreStore
    ScoreStore(PID).save_scores([
        {"ticker": t, "composite": 90.0 - i * 0.1, "momentum": 50.0, "quality": 50.0, "earnings": 50.0,
         "volume": 50.0, "volatility": 50.0, "value_timing": 50.0} for i, t in enumerate(names)])


def _verdicts(verdicts, reason="r"):
    ms.append_verdicts(PID, [{
        "dna_hash": ms.dna_hash(DNA), "ticker": t, "verdict": v, "reason": f"{reason} {t}", "basis": "description",
        "facts_hash": "x", "prompt_version": mm.PROMPT_VERSION, "model": "m",
        "judged_at": "2026-12-18T10:00:00"} for t, v in verdicts.items()])


def _desk_dir():
    import data_files
    d = data_files.PORTFOLIOS_DIR / PID
    d.mkdir(parents=True, exist_ok=True)
    return d


def _board(names):
    (_desk_dir() / "watchlist.jsonl").write_text(
        "".join(json.dumps({"ticker": t, "status": "ACTIVE"}) + "\n" for t in names))


def _by(rows):
    return {r["ticker"]: r for r in rows}


def test_summary_joins_scores_and_board():
    _scored(["OUT1", "IN1", "IN2", "BORD", "NEW1"])
    _verdicts({"OUT1": "out", "IN1": "in", "IN2": "in", "BORD": "borderline"})
    _board(["IN1"])
    (_desk_dir() / "core_watchlist.jsonl").write_text(json.dumps({"ticker": "PIN1"}) + "\n")
    doc = routes.get_mandate(portfolio_id=PID)
    assert doc["mode"] == "enforce" and doc["dna_hash"] == ms.dna_hash(DNA) and doc["dna_saved_at"] == "2026-12-18T09:00:00"
    assert doc["counts"] == {"in": 2, "borderline": 1, "out": 1, "waiting": 2}      # NEW1 and PIN1 wait
    rows = _by(doc["rows"])
    assert rows["IN1"]["status"] == "on_board" and rows["IN1"]["on_board"] and rows["IN1"]["rank"] == 2
    assert rows["IN2"]["status"] == "eligible_below_cutoff"
    assert rows["OUT1"]["status"] == "out" and rows["OUT1"]["reason"] == "r OUT1" and rows["OUT1"]["rank"] == 1
    assert rows["OUT1"]["score"] == pytest.approx(90.0)
    assert rows["BORD"]["status"] == "eligible_below_cutoff" and rows["BORD"]["verdict"] == "borderline"
    assert rows["NEW1"]["status"] == "waiting" and rows["NEW1"]["verdict"] is None
    assert rows["PIN1"]["pinned"] and rows["PIN1"]["rank"] is None
    assert doc["pass"] == {"status": "none"} and doc["estimate"]["names"] == 0


def test_summary_flags_held_names_judged_out(monkeypatch):
    _scored(["OUT1", "IN1"])
    _verdicts({"OUT1": "out", "IN1": "in"})
    monkeypatch.setattr(mg, "_held_tickers", lambda _pid: {"OUT1"})
    rows = _by(routes.get_mandate(portfolio_id=PID)["rows"])
    assert rows["OUT1"]["held"] is True and rows["OUT1"]["status"] == "out"
    assert rows["IN1"]["held"] is False


def test_summary_survives_unreadable_positions(monkeypatch):
    _scored(["IN1"])
    _verdicts({"IN1": "in"})

    def boom(_pid):
        raise RuntimeError("state unreadable")

    monkeypatch.setattr(mg, "_held_tickers", boom)
    doc = routes.get_mandate(portfolio_id=PID)
    assert doc["rows"][0]["held"] is False and "rows_error" not in doc


def test_summary_survives_corrupt_verdict_file():
    _scored(["IN1", "IN2"])
    _verdicts({"IN1": "in"})
    p = ms.verdicts_path(PID)
    p.write_text(p.read_text() + "{garbage\n")
    doc = routes.get_mandate(portfolio_id=PID)
    assert doc["verdict_error"] == "verdict file unreadable (moved aside)"
    assert doc["counts"]["waiting"] == 2 and doc["counts"]["in"] == 0


def test_summary_marks_creation_names_judged_out():
    _scored(["NAMED", "IN1"])
    _verdicts({"NAMED": "out", "IN1": "in"})
    (_desk_dir() / "curated_universe.json").write_text(json.dumps({"x": {"tier_1_core": ["named"]}}))
    rows = _by(routes.get_mandate(portfolio_id=PID)["rows"])
    assert rows["NAMED"]["named_at_creation"] and rows["NAMED"]["status"] == "out"
    assert not rows["IN1"]["named_at_creation"]


def test_override_changes_effective_class_and_predating_flag():
    _scored(["OUT1", "IN1"])
    _verdicts({"OUT1": "out", "IN1": "in"})
    ms.overrides_path(PID).write_text(json.dumps(
        {"ticker": "OUT1", "action": "in", "note": "early", "at": "2026-12-01T09:00:00"}) + "\n")
    doc = routes.get_mandate(portfolio_id=PID)
    row = _by(doc["rows"])["OUT1"]
    assert row["status"] == "eligible_below_cutoff" and row["override"]["action"] == "in"
    assert row["override_predates_dna"] is True and doc["counts"]["in"] == 2


def test_pass_refused_when_gate_off(monkeypatch):
    monkeypatch.setattr(routes, "_config", lambda _pid: mandate_config(mode="off"))
    with patch.object(routes, "start_pass") as sp, pytest.raises(HTTPException) as exc:
        routes.post_mandate_pass(portfolio_id=PID)
    assert exc.value.status_code == 400 and exc.value.detail == "Turn the mandate gate on first."
    sp.assert_not_called()


def test_pass_409_when_running():
    lock = ms.pass_lock_path(PID)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        with pytest.raises(HTTPException) as exc:
            routes.post_mandate_pass(portfolio_id=PID)
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    assert exc.value.status_code == 409


def test_pass_starts_a_named_background_thread():
    started = []

    def fake_thread(**kw):
        class T:
            def start(self):
                started.append(kw)
        return T()

    with patch.object(routes, "tracked_thread", fake_thread):
        assert routes.post_mandate_pass(portfolio_id=PID) == {"status": "running"}
    assert started[0]["name"] == f"mandate-pass-{PID}" and started[0]["daemon"] is True
    assert started[0]["args"] == (PID,)


def test_pass_thread_rescans_after_a_complete_pass():
    calls = []
    with patch.object(mg, "run_full_pass", return_value={"status": "complete", "dna_hash": "h"}), \
         patch.object(mg, "full_pass_exists", return_value=True), \
         patch("api.routes.discovery.start_scan", lambda pid: calls.append(pid)):
        routes._pass_thread(PID)
    assert calls == [PID]


def test_pass_thread_does_not_rescan_after_an_error_or_thin_pass():
    calls = []
    with patch("api.routes.discovery.start_scan", lambda pid: calls.append(pid)):
        with patch.object(mg, "run_full_pass", return_value={"status": "error", "dna_hash": "h"}):
            routes._pass_thread(PID)
        with patch.object(mg, "run_full_pass", return_value={"status": "complete", "dna_hash": "h"}), \
             patch.object(mg, "full_pass_exists", return_value=False):
            routes._pass_thread(PID)
        with patch.object(mg, "run_full_pass", side_effect=mg.PassRunning("busy")):
            routes._pass_thread(PID)
    assert calls == []


def test_pass_status_route():
    assert routes.get_mandate_pass(portfolio_id=PID) == {"status": "none"}
    ms.write_json_atomic(ms.pass_status_path(PID), {"status": "running", "done": 3, "total": 9})
    assert routes.get_mandate_pass(portfolio_id=PID)["status"] == "interrupted"


def test_override_out_refused_on_pinned():
    (_desk_dir() / "core_watchlist.jsonl").write_text(json.dumps({"ticker": "PIN1"}) + "\n")
    with pytest.raises(HTTPException) as exc:
        routes.put_mandate_override("pin1", routes.OverrideRequest(action="out"), portfolio_id=PID)
    assert exc.value.status_code == 409
    assert exc.value.detail == "Remove the pin first: a pin and an out override contradict each other."
    assert not ms.overrides_path(PID).exists()
    routes.put_mandate_override("PIN1", routes.OverrideRequest(action="in"), portfolio_id=PID)


def test_override_roundtrip():
    out = routes.put_mandate_override("ant", routes.OverrideRequest(action="out", note="not AI"), portfolio_id=PID)
    assert out["ticker"] == "ANT" and out["override"]["action"] == "out" and out["override"]["note"] == "not AI"
    assert ms.load_overrides(PID)["ANT"]["action"] == "out"
    cleared = routes.put_mandate_override("ANT", routes.OverrideRequest(action="clear"), portfolio_id=PID)
    assert cleared == {"ticker": "ANT", "override": None} and "ANT" not in ms.load_overrides(PID)


def test_override_note_is_capped():
    with pytest.raises(ValueError):
        routes.OverrideRequest(action="in", note="x" * 201)
    with pytest.raises(ValueError):
        routes.OverrideRequest(action="maybe")


@pytest.mark.parametrize("bad", ["../etc", "A B", "", "-X", "TOOLONGTICKER123", "A/B"])
def test_bad_ticker_400(bad):
    with pytest.raises(HTTPException) as exc:
        routes.put_mandate_override(bad, routes.OverrideRequest(action="in"), portfolio_id=PID)
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        routes.post_mandate_judge(bad, portfolio_id=PID)
    assert exc.value.status_code == 400


def _facts(names):
    mc.save_info_cache({t: ({"longName": t, "longBusinessSummary": "AI"}, time.time()) for t in names})


def test_judge_one_forces_rejudge(monkeypatch):
    _scored(["ANT"])
    _facts(["ANT"])
    client, cap = fake_client(lambda t: "in")
    monkeypatch.setattr(mm, "get_client", lambda: client)
    _verdicts({"ANT": "out"})
    out = routes.post_mandate_judge("ant", portfolio_id=PID)
    assert cap.n == 1 and out["ticker"] == "ANT"
    assert out["row"]["verdict"] == "in" and out["row"]["reason"] == "Judged ANT."
    assert ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker["ANT"]["verdict"] == "in"


def test_judge_one_without_a_key_says_so(monkeypatch):
    _facts(["ANT"])
    monkeypatch.setattr(mm, "get_client", lambda: None)
    with pytest.raises(HTTPException) as exc:
        routes.post_mandate_judge("ANT", portfolio_id=PID)
    assert exc.value.status_code == 503 and exc.value.detail == "No Anthropic key is set on this server."


def test_judge_one_waiting_and_gate_off(monkeypatch):
    with pytest.raises(HTTPException) as exc:
        routes.post_mandate_judge("ANT", portfolio_id=PID)
    assert exc.value.status_code == 409 and "waiting for company data" in exc.value.detail
    monkeypatch.setattr(routes, "_config", lambda _pid: mandate_config(mode="off"))
    with pytest.raises(HTTPException) as exc:
        routes.post_mandate_judge("ANT", portfolio_id=PID)
    assert exc.value.status_code == 400


def test_judge_one_failed_call_is_a_502_and_saves_nothing(monkeypatch):
    _facts(["ANT"])
    client, _ = fake_client(status=500)
    monkeypatch.setattr(mm, "get_client", lambda: client)
    with pytest.raises(HTTPException) as exc:
        routes.post_mandate_judge("ANT", portfolio_id=PID)
    assert exc.value.status_code == 502 and not ms.verdicts_path(PID).exists()


def test_router_is_mounted_on_the_app():
    from api.main import app
    paths = {r.path for r in app.routes}
    assert "/api/portfolios/{portfolio_id}/mandate" in paths
    assert "/api/portfolios/{portfolio_id}/mandate/overrides/{ticker}" in paths


def test_threads_are_not_left_behind():
    assert not [t for t in threading.enumerate() if t.name.startswith("mandate-")]
