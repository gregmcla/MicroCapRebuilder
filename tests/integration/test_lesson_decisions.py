"""The operator approves or demotes lessons, and only approved ones reach the PM."""
import json

import pytest
from fastapi.testclient import TestClient

from test_memory_switch import _prompt, _seed_desk

CLAIM = "SENTINEL-OPERATOR-LESSON pyramiding into extended winners failed"


def _write_lessons(d, *lessons):
    (d / "observations.json").write_text(json.dumps({"cycle_count": 3, "observations": list(lessons)}))


def _lesson(id_="o1", state="SHADOW", claim=CLAIM, regime="BULL"):
    return {"id": id_, "state": state, "claim": claim, "regime": regime, "sample_size": 9,
            "win_rate": 0.33, "stats_source": "ledger"}


@pytest.fixture
def client(seed_portfolio, monkeypatch):
    from api.main import app
    sp = seed_portfolio(starting_capital=100_000.0)
    _write_lessons(sp.portfolio_dir, _lesson(), _lesson("o2", "RETIRED", "retired claim"),
                   _lesson("o3", "PROMOTED", "unbacked promoted string"))
    return sp, TestClient(app)


def _lessons(sp, client):
    r = client.get(f"/api/portfolios/{sp.portfolio_id}/lessons")
    assert r.status_code == 200, r.text
    return r.json()


def _decide(sp, client, lesson_id, decision):
    return client.post(f"/api/portfolios/{sp.portfolio_id}/lessons/{lesson_id}/decision", json={"decision": decision})


def test_approve_then_demote_changes_only_the_approval(client):
    sp, c = client
    assert {x["id"]: x["status"] for x in _lessons(sp, c)["lessons"]}["o1"] == "not_approved"
    assert _lessons(sp, c)["reach_pm"] == 0
    r = _decide(sp, c, "o1", "approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    doc = json.loads((sp.portfolio_dir / "observations.json").read_text())
    rec = next(o for o in doc["observations"] if o["id"] == "o1")
    assert rec["state"] == "SHADOW", "approval must not change the lesson's lifecycle state"
    assert doc["cycle_count"] == 3, "a decision is not a reflection cycle"
    assert _lessons(sp, c)["reach_pm"] == 1
    r = _decide(sp, c, "o1", "demote")
    assert r.status_code == 200 and r.json()["status"] == "not_approved"
    log = [json.loads(x) for x in (sp.portfolio_dir / "lesson_decisions.jsonl").read_text().splitlines()]
    assert [x["decision"] for x in log] == ["approve", "demote"]


@pytest.mark.parametrize("lesson_id,decision,code", [
    ("nope", "approve", 404),
    ("o2", "approve", 400),      # retired
    ("o1", "demote", 400),       # never approved
    ("o3", "demote", 400),       # a promoted state isn't ours to change
    ("o1", "promote", 400),
])
def test_refused_decisions_change_nothing(client, lesson_id, decision, code):
    sp, c = client
    before = (sp.portfolio_dir / "observations.json").read_bytes()
    assert _decide(sp, c, lesson_id, decision).status_code == code
    assert (sp.portfolio_dir / "observations.json").read_bytes() == before


def test_a_hand_written_promoted_string_still_reaches_nobody(client):
    sp, c = client
    assert {x["id"]: x["status"] for x in _lessons(sp, c)["lessons"]}["o3"] == "not_approved"


def _run_analyze(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic, *, memory_on, approve=True, after=None):
    sp, _ = _seed_desk(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic, memory_on=memory_on)
    _write_lessons(sp.portfolio_dir, _lesson(regime="BEAR"))
    if approve:
        from lesson_decisions import decide_lesson
        decide_lesson(sp.portfolio_id, "o1", "approve")
    if after:
        after(sp)
    from unified_analysis import run_unified_analysis
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    return _prompt(mock_anthropic)


@pytest.fixture
def analyze(seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, mock_bars):
    def run(**kw):
        return _run_analyze(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic, **kw)
    return run


def test_an_approved_lesson_reaches_the_pm_whatever_the_regime_label(analyze):
    prompt = analyze(memory_on=True)
    assert CLAIM in prompt
    assert "approved by your operator" in prompt


def test_an_unapproved_lesson_does_not_reach_the_pm(analyze):
    assert CLAIM not in analyze(memory_on=True, approve=False)


def test_memory_off_withholds_an_approved_lesson(analyze):
    assert CLAIM not in analyze(memory_on=False)


def test_approval_lapses_when_the_dna_changes(analyze):
    def change_dna(sp):
        p = sp.portfolio_dir / "config.json"
        cfg = json.loads(p.read_text())
        cfg["strategy_dna"] = (cfg.get("strategy_dna") or "") + " A different strategy now."
        p.write_text(json.dumps(cfg))
    assert CLAIM not in analyze(memory_on=True, after=change_dna)


def test_approval_lapses_when_the_wording_changes(analyze):
    def reword(sp):
        p = sp.portfolio_dir / "observations.json"
        doc = json.loads(p.read_text())
        doc["observations"][0]["claim"] = "SENTINEL-REWORDED"
        p.write_text(json.dumps(doc))
    assert "SENTINEL-REWORDED" not in analyze(memory_on=True, after=reword)


def test_reflection_revision_is_a_new_unapproved_record():
    import reflection
    approved = dict(_lesson(), operator_approval={"approved_by": "operator", "dna_id": "d", "claim_sha256": "x"})
    out = reflection.apply_curation_operations([approved], {"update": [{"id": "o1", "claim": "rewritten"}]}, now="2026-01-01")
    original = next(o for o in out if o["id"] == "o1")
    revision = next(o for o in out if o["id"] != "o1")
    assert original["claim"] == CLAIM
    assert revision["claim"] == "rewritten"
    assert "operator_approval" in original
    assert "operator_approval" not in revision


def test_a_revision_without_new_wording_is_not_approved_either():
    import reflection
    approved = dict(_lesson(), operator_approval={"approved_by": "operator", "dna_id": "d", "claim_sha256": "x"})
    out = reflection.apply_curation_operations([approved], {"update": [{"id": "o1", "evidence_tickers": ["AAPL"]}]}, now="2026-01-01")
    assert "operator_approval" not in next(o for o in out if o["id"] != "o1")
