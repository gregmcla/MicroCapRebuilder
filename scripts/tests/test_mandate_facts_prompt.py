"""The mandate gate's verdict and reason in the PM brief (enforcing desks only).

AI Frontier, 2026-12-18: the gate had judged GOOGL, MSFT, AMZN and META in, but
the brief showed only a 140-character description, so the PM skipped all four
because "the displayed summaries do not show AI economic leverage".
"""
import json
import logging
from types import SimpleNamespace

import pytest

import data_files
import mandate_gate as mg
import mandate_model as mm
import mandate_store as ms
from ai_allocator import (
    MANDATE_KEY_LINE,
    _apply_mandate_facts,
    _validate_allocation,
    run_ai_allocation,
)
from market_regime import MarketRegime
from .test_price_facts_and_tail_prompt import DNA, _board, _buy, _cite, _now, _state

REASON = "Builds Gemini models, TPUs and Google Cloud \u2014 \"full-stack\" AI."


def _config(mode="enforce", **extra):
    return {"strategy_dna": DNA, "mandate_gate": {"mode": mode}, **extra}


def _seed(pid, verdicts, dna=DNA):
    ms.append_verdicts(pid, [{
        "dna_hash": ms.dna_hash(dna), "ticker": t, "verdict": v, "reason": reason,
        "basis": "description", "facts_hash": "f", "prompt_version": mm.PROMPT_VERSION,
        "model": "m", "judged_at": "2026-12-18T10:00:00"} for t, (v, reason) in verdicts.items()])


def _fields(candidate):
    return {f["field"]: f["value"] for f in candidate["evidence_facts"]}


# ── what the gate hands over ─────────────────────────────────────────────────


def test_verdict_and_reason_for_judged_names_only():
    _seed("d1", {"T001": ("in", REASON), "T002": ("borderline", "Sells some chips."),
                 "T003": ("out", "Sells soap.")})
    got = mg.pm_verdicts("d1", _config(), ["T001", "T002", "T003", "T004"])
    assert {t: (v["verdict"], v["reason"]) for t, v in got.items()} == {
        "T001": ("in", REASON), "T002": ("borderline", "Sells some chips."),
        "T003": ("out", "Sells soap.")}


@pytest.mark.parametrize("config", [
    {}, {"strategy_dna": DNA}, _config("off"), _config("shadow"),
], ids=["empty", "no-block", "off", "shadow"])
def test_nothing_unless_the_gate_is_enforcing(config):
    _seed("d1", {"T001": ("in", REASON)})
    assert mg.pm_verdicts("d1", config, ["T001"]) == {}


def test_verdicts_under_another_dna_are_not_shown():
    _seed("d1", {"T001": ("in", REASON)}, dna="An older mandate.")
    assert mg.pm_verdicts("d1", _config(), ["T001"]) == {}


def test_the_owners_word_wins_over_the_models():
    _seed("d1", {"T001": ("out", "Sells soap."), "T002": ("borderline", "Some chips."),
                 "T003": ("in", REASON), "T004": ("in", REASON)})
    ms.append_override("d1", "T001", "in")
    ms.append_override("d1", "T004", "out")
    path = data_files.get_core_watchlist_file("d1")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"ticker": "T002"}\n{"ticker": "T003"}\n{"ticker": "T005"}\n')
    got = mg.pm_verdicts("d1", _config(), ["T001", "T002", "T003", "T004", "T005"])
    assert {t: (v["verdict"], v["reason"]) for t, v in got.items()} == {
        "T001": ("in", mg.OWNER_PICK_REASON), "T002": ("in", mg.OWNER_PICK_REASON),
        "T003": ("in", REASON),  # a pin the model also judged in keeps the useful reason
        "T005": ("in", mg.OWNER_PICK_REASON)}


# ── the facts on each candidate ──────────────────────────────────────────────


def test_off_returns_the_same_object():
    board = _board(3)
    out, key = _apply_mandate_facts({}, board, portfolio_id="d1", now=_now())
    assert out is board and key is None


def test_facts_are_added_without_mutating_and_unjudged_names_get_none():
    _seed("d1", {"T001": ("in", REASON)})
    board = _board(2)
    before = json.dumps(board, default=str)
    out, key = _apply_mandate_facts(_config(), board, portfolio_id="d1", now=_now())
    assert key == MANDATE_KEY_LINE and json.dumps(board, default=str) == before
    assert _fields(out[0])["mandate_verdict"] == "in" and _fields(out[0])["mandate_reason"] == REASON
    assert "mandate_verdict" not in _fields(out[1])


def test_a_read_failure_is_logged_and_never_stops_the_brief(caplog):
    def boom(*_a):
        raise RuntimeError("disk")
    board = _board(2)
    with caplog.at_level(logging.ERROR):
        out, key = _apply_mandate_facts(_config(), board, portfolio_id="d1", now=_now(), read=boom)
    assert out is board and key is None and "mandate facts for d1 unavailable" in caplog.text


# ── end to end: what the PM reads is what it may buy on ──────────────────────


def _run(monkeypatch, config, plan_rows):
    state = _state({"ai_model": "claude-opus-4-8", **config})
    board, seen = _board(60), {}
    monkeypatch.setattr("capital_preservation.get_preservation_status", lambda _pid: None)
    monkeypatch.setattr("ai_allocator.get_ai_client", lambda: object())
    monkeypatch.setattr("ai_allocator.get_macro_context", lambda *a, **k: "")
    monkeypatch.setattr("portfolio_config.constraint_policy_from_config", lambda _c: object())
    monkeypatch.setattr("portfolio_constraint_bridge.apply_constraints", lambda **k: SimpleNamespace(
        actions=seen.setdefault("actions", list(k["actions"])),
        report=SimpleNamespace(decisions=[]), drops=[]))
    for name in ("record_menu", "record_model_proposals", "record_validator_decisions"):
        monkeypatch.setattr(f"evaluation_runtime.{name}", lambda **_k: None)
    monkeypatch.setattr("analysis_progress.emit_stage", lambda *a, **k: None)

    def _call_plan(client, *, prompt, **_k):
        seen["prompt"] = prompt
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps({
                "allocation_plan": plan_rows, "sells": [], "portfolio_thesis": "t",
                "decision_notes": []}))],
            model="claude-opus-4-8", stop_reason="end_turn",
            usage=SimpleNamespace(output_tokens=10))
    monkeypatch.setattr("pm_contract.call_plan", _call_plan)
    run_ai_allocation(
        state=state, layer1_sells=[], scored_candidates=board,
        sector_map={c["ticker"]: "Industrials" for c in board},
        regime=MarketRegime.SIDEWAYS, strategy_dna=DNA, info_cache={}, trace=None)
    return seen, state.portfolio_id


def test_the_pm_reads_the_reason_and_can_buy_on_it(monkeypatch):
    pid = _state().portfolio_id
    _seed(pid, {"T001": ("in", REASON), "T055": ("borderline", "Sells some chips."),
                "HELD": ("out", "Sells soap.")})
    buy = _buy("T001", [_cite("mandate_reason", REASON, "RAW_VALUE", "BUSINESS_IDENTITY")], 10.10)
    seen, _ = _run(monkeypatch, _config(candidate_tail_prompt=True), [buy])
    prompt = seen["prompt"]
    assert prompt.count(MANDATE_KEY_LINE) == 1
    assert f'"mandate_verdict":"in","mandate_reason":{json.dumps(REASON, ensure_ascii=False)}' in prompt
    tail = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T055 |"))
    assert '"mandate_verdict":"borderline","mandate_reason":"Sells some chips."' in tail
    assert "not_current" not in tail
    assert "Sells soap." not in prompt  # the gate never argues for selling a holding
    assert [a.original.ticker for a in seen["actions"]] == ["T001"]


def test_a_gate_that_is_off_leaves_the_prompt_untouched(monkeypatch):
    _seed(_state().portfolio_id, {"T001": ("in", REASON)})
    seen, _ = _run(monkeypatch, _config("off"), [])
    assert "mandate_verdict" not in seen["prompt"] and "MANDATE KEY" not in seen["prompt"]


def test_a_made_up_reason_is_refused():
    _seed("d1", {"T001": ("in", REASON)})
    board, _ = _apply_mandate_facts(_config(), _board(2), portfolio_id="d1", now=_now())
    buy = _buy("T001", [_cite("mandate_reason", "Owns a chip fab.", "RAW_VALUE", "BUSINESS_IDENTITY")], 10.10)
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 45_000, 50_000, board,
        strategy_dna=DNA, require_mandate_evidence=True)
    assert buys == []
