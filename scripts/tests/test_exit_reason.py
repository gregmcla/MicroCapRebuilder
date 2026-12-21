"""The required sell reason: the PM's contract, validation, carriage and ledger.

Every PM sell and trim names why from a fixed list (exit_reasons.py). Only
`stop_hit` is ever checked; a missing or unknown reason is kept, unchecked and
recorded as absent. The stop-check behaviour itself is covered in
test_phantom_stop_breach.py.
"""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import exit_reasons as er  # noqa: E402
import pm_contract as pm  # noqa: E402
import unified_analysis as ua  # noqa: E402
from ai_allocator import (  # noqa: E402
    _build_claim_set,
    _convert_to_reviewed_actions,
    _rejected_proposals,
    _validate_allocation,
)
from ai_review import ReviewDecision  # noqa: E402
from market_regime import MarketRegime  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PM_IDS = ["stop_hit", "thesis_broken", "lock_gains", "make_room", "risk_flag", "mandate_drift"]


def _plan(**sell_extra):
    sell = {"ticker": "AAA", "shares": 5, "price": 10.0, "reasoning": "why", **sell_extra}
    return {"allocation_plan": [], "sells": [sell], "portfolio_thesis": "t", "decision_notes": []}


# ── the list ──────────────────────────────────────────────────────────────────

def test_the_pm_list_is_the_six_agreed_ids_and_labels():
    assert list(er.PM_EXIT_REASONS) == PM_IDS
    assert er.PM_EXIT_REASONS == {
        "stop_hit": "Stop hit",
        "thesis_broken": "Thesis broken",
        "lock_gains": "Trim to lock gains",
        "make_room": "Make room for a buy",
        "risk_flag": "Agreeing with a risk flag",
        "mandate_drift": "No longer fits the mandate",
    }


def test_system_reasons_are_not_offered_to_the_pm():
    assert set(er.SYSTEM_EXIT_REASONS) == {"sprint_close_out", "risk_layer"}
    assert er.normalize_exit_reason("sprint_close_out") is None
    assert er.normalize_exit_reason("sprint_close_out", allow_system=True) == "sprint_close_out"


def test_dashboard_copy_matches_the_python_list():
    """exitReasons.ts mirrors exit_reasons.py: same ids, same labels, same order."""
    ts = (ROOT / "dashboard/src/control-room/review/exitReasons.ts").read_text()
    pairs = re.findall(r'^\s*([a-z_]+):\s*"([^"]+)",?\s*$', ts, re.MULTILINE)
    assert dict(pairs) == er.ALL_EXIT_REASONS
    assert [k for k, _ in pairs] == list(er.ALL_EXIT_REASONS)
    assert er.REASON_NOT_GIVEN_LABEL in ts


# ── the PM contract ───────────────────────────────────────────────────────────

def test_provider_schema_requires_exit_reason_with_the_fixed_enum():
    item = pm.provider_schema(pm.schema_for(False))["properties"]["sells"]["items"]
    assert "exit_reason" in item["required"]
    assert item["properties"]["exit_reason"] == {"enum": PM_IDS}
    # Buys do not carry one.
    buy = pm.provider_schema(pm.schema_for(False))["properties"]["allocation_plan"]["items"]
    assert "exit_reason" not in buy["properties"]


def test_the_local_contract_rejects_an_off_list_reason_but_parse_keeps_the_plan():
    strict = Draft202012Validator(pm.LOCAL_SCHEMA)
    assert not list(strict.iter_errors(_plan(exit_reason="stop_hit")))
    assert list(strict.iter_errors(_plan(exit_reason="because")))
    assert list(strict.iter_errors(_plan()))            # the provider is told to send it
    for extra in ({}, {"exit_reason": "because"}, {"exit_reason": None}):
        data = pm.parse_plan(json.dumps(_plan(**extra)))
        assert [s["ticker"] for s in data["sells"]] == ["AAA"]


def test_parse_still_rejects_a_malformed_sell():
    bad = _plan(exit_reason="stop_hit")
    del bad["sells"][0]["price"]
    with pytest.raises(Exception):
        pm.parse_plan(json.dumps(bad))
    extra = _plan(exit_reason="stop_hit", surprise=1)
    with pytest.raises(Exception):
        pm.parse_plan(json.dumps(extra))


def test_prompt_defines_the_field_and_each_reason(monkeypatch):
    from ai_allocator import _build_allocation_prompt
    import pandas as pd

    class _State:
        positions = pd.DataFrame()
        total_equity = 1_000.0
        cash = 1_000.0
        portfolio_id = "test"
        config = {}
        price_cache = {}
        num_positions = 0
        regime = MarketRegime.SIDEWAYS

    monkeypatch.setattr("ai_allocator.get_macro_context", lambda tickers: "")
    prompt, _ = _build_allocation_prompt(
        state=_State(), layer1_sells=[], scored_candidates=[], sector_map={},
        regime=MarketRegime.SIDEWAYS, strategy_dna="dna", available_cash=1_000.0,
        portfolio_id="test")
    assert '"exit_reason": "thesis_broken"' in prompt
    assert 'must carry an "exit_reason"' in prompt
    for reason in PM_IDS:
        assert f"- {reason}:" in prompt
    assert "Use it only then." in prompt
    assert "rejected mechanically" not in prompt        # the old keyword rule is gone


# ── validation and carriage ───────────────────────────────────────────────────

def _validated(sells, held=("AAA",)):
    return _validate_allocation(
        {"allocation_plan": [], "sells": sells},
        available_cash=0.0, total_equity=1_000_000.0, scored_candidates=[],
        held_tickers=set(held), held_shares_map={t: 100 for t in held},
        held_price_map={t: 10.0 for t in held}, held_stop_map={t: 9.0 for t in held},
        triggered_stop_tickers=set(),
    )[1]


@pytest.mark.parametrize("reason", PM_IDS[1:])
def test_every_non_stop_reason_is_kept_with_no_check(reason):
    (sell,) = _validated([{"ticker": "AAA", "shares": 5, "price": 10.0,
                           "reasoning": "stop breach honoring the stop", "exit_reason": reason,
                           "_proposal_id": "p"}])
    assert sell["exit_reason"] == reason and "warnings" not in sell


def test_reason_reaches_the_reviewed_action_and_survives_the_slot_round_trip():
    sells = _validated([{"ticker": "AAA", "shares": 5, "price": 10.0, "reasoning": "r",
                         "exit_reason": "lock_gains", "_proposal_id": "p"}])
    (action,) = _convert_to_reviewed_actions([], sells, MarketRegime.SIDEWAYS)
    assert action.exit_reason == "lock_gains"
    slot = json.loads(json.dumps({"original": action.original.__dict__,
                                  "decision": "APPROVE", "ai_reasoning": "r",
                                  "confidence": None, "exit_reason": action.exit_reason},
                                 default=str))
    assert ua._normalize_reviewed_action(slot).exit_reason == "lock_gains"
    assert ua._normalize_reviewed_action({"original": {}, "decision": "APPROVE"}).exit_reason is None


def test_buys_never_carry_a_reason():
    buy = {"ticker": "NEW", "shares": 1, "price": 10.0, "stop_loss": 9.0, "take_profit": 12.0,
           "reasoning": "r", "_proposal_id": "b"}
    (action,) = _convert_to_reviewed_actions([buy], [], MarketRegime.SIDEWAYS)
    assert action.exit_reason is None


def test_claim_set_trace_and_rejections_carry_the_reason():
    data = {"allocation_plan": [], "sells": [
        {"ticker": "AAA", "shares": 5, "price": 10.0, "reasoning": "r",
         "exit_reason": "make_room", "_proposal_id": "kept"},
        {"ticker": "GONE", "shares": 5, "price": 10.0, "reasoning": "r",
         "exit_reason": "risk_flag", "_proposal_id": "dropped"},
        {"ticker": "NOGONE", "shares": 5, "price": 10.0, "reasoning": "r",
         "_proposal_id": "dropped2"},
    ]}
    sells = _validate_allocation(
        data, 0.0, 1_000_000.0, [], held_tickers={"AAA"}, held_shares_map={"AAA": 100},
        held_price_map={"AAA": 10.0}, held_stop_map={}, triggered_stop_tickers=set())[1]
    actions = _convert_to_reviewed_actions([], sells, MarketRegime.SIDEWAYS)
    claim = {c["proposal_id"]: c for c in _build_claim_set(data, actions)}
    assert claim["kept"]["exit_reason"] == "make_room"
    assert claim["dropped"]["exit_reason"] == "risk_flag"
    assert claim["dropped2"]["exit_reason"] is None
    rejected = {r["proposal_id"]: r for r in _rejected_proposals(data, actions)}
    assert rejected["dropped"]["exit_reason"] == "risk_flag"


def test_reconciliation_carries_the_reason_to_the_journal_record():
    from journal_finalizer import build_reconciliation
    claim = [{"proposal_id": "p1", "ticker": "AAA", "action_type": "SELL", "shares": 5,
              "exit_reason": "thesis_broken"},
             {"proposal_id": "p2", "ticker": "BBB", "action_type": "SELL", "shares": 5,
              "exit_reason": None}]
    rec = build_reconciliation(claim, [{"source_proposal_id": "p1", "shares": 5, "price": 10.0,
                                        "transaction_id": "t1"}])
    assert rec["executed"][0]["exit_reason"] == "thesis_broken"
    assert rec["not_executed"][0]["exit_reason"] is None


# ── the ledger ────────────────────────────────────────────────────────────────

def _rationale(action_type, reason):
    reviewed = SimpleNamespace(decision=ReviewDecision.APPROVE, confidence=None,
                               ai_reasoning="r", ai_model="m", exit_reason=reason)
    action = SimpleNamespace(factor_scores={}, mandate_fit=None, reason="", regime="BULL",
                             ticker="AAA", action_type=action_type)
    quotes = SimpleNamespace(quote_times={}, quote_sources={}, quote_provenance={},
                             public_tickers=set())
    return json.loads(ua._trade_rationale_json(reviewed, action, quotes=quotes,
                                               _off_session=False))


def test_trade_rationale_json_records_the_reason_inside_the_json():
    assert _rationale("SELL", "lock_gains")["exit_reason"] == "lock_gains"
    assert _rationale("SELL", "sprint_close_out")["exit_reason"] == "sprint_close_out"


def test_a_sell_without_a_reason_records_it_as_absent_and_a_buy_has_no_key():
    assert "exit_reason" in _rationale("SELL", None) and _rationale("SELL", None)["exit_reason"] is None
    assert "exit_reason" not in _rationale("BUY", None)


def test_the_ledger_schema_gains_no_column():
    import schema
    assert not any("exit_reason" in c for c in schema.TRANSACTION_COLUMNS)


# ── system-generated sells ────────────────────────────────────────────────────

def test_sprint_close_out_sells_are_labelled_and_pass_validation():
    import pandas as pd
    import mission
    view = {"status": mission.WON, "current": {"n": 3}}
    positions = pd.DataFrame([{"ticker": "AAA", "shares": 100, "current_price": 10.0}])
    (sell,) = mission.close_out_sells(view, [], positions)
    assert sell["exit_reason"] == "sprint_close_out"
    (kept,) = _validated([sell])
    assert kept["exit_reason"] == "sprint_close_out" and "warnings" not in kept


def test_a_pm_cannot_claim_a_system_reason_for_itself():
    (kept,) = _validated([{"ticker": "AAA", "shares": 5, "price": 10.0, "reasoning": "r",
                           "exit_reason": "sprint_close_out", "_proposal_id": "p"}])
    assert kept["exit_reason"] is None


def test_mechanical_fallback_sells_are_labelled_as_the_risk_layer(monkeypatch):
    import ai_allocator
    from enhanced_structures import ProposedAction

    monkeypatch.setattr(ai_allocator, "get_ai_client", lambda: None)
    layer1 = ProposedAction(action_type="SELL", ticker="AAA", shares=5, price=10.0,
                            stop_loss=0.0, take_profit=0.0, quant_score=0, factor_scores={},
                            regime="SIDEWAYS", reason="STOP LOSS triggered", proposal_id="L1")
    import pandas as pd
    state = SimpleNamespace(portfolio_id="_test_exit_reason", config={}, positions=pd.DataFrame())
    result = ai_allocator.run_ai_allocation(
        state, [layer1], [], {}, MarketRegime.SIDEWAYS, strategy_dna="d")
    assert result.ai_mode == "mechanical_fallback"
    assert [a.exit_reason for a in result.actions] == [er.RISK_LAYER]
