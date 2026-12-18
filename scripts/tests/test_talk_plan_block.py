"""OPERATOR PLAN block, plan-response checks and the Trade Review payload (Task 2.2)."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import talk_plan  # noqa: E402


def _plan(**over):
    plan = {
        "plan_id": "a" * 32, "desk": "max", "chat_id": "c" * 32, "model": "claude-opus-5-5",
        "created_at": "2026-12-11T16:04:00", "approved_at": "2026-12-11T16:05:00",
        "as_of": "2026-12-11T16:01:00",
        "limits": [{"text": "Leave SPCX alone", "tickers": ["SPCX"]},
                   {"text": "Keep 20% cash", "tickers": []}],
        "goals": [{"text": "Find an energy name", "tickers": []}],
        "notes": "The market is down; be selective.",
        "baseline": {"SPCX": {"held_shares": 300, "price": 12.5, "stop": 11.0, "source": "books"},
                     "XYZ": {"held_shares": 0, "price": None, "stop": None, "source": "unknown"}},
        "edited_from_draft": False, "reactivated_from": None,
    }
    plan.update(over)
    return plan


def test_block_quotes_items_verbatim_and_states_rules():
    block = talk_plan.operator_plan_block(_plan(), mode="full")
    assert block.startswith("OPERATOR PLAN (written by the operator, Greg, in a conversation with you "
                            "before this run. Approved 2026-12-11 16:05. The data in that conversation "
                            "was as of 2026-12-11 16:01.)")
    assert 'Limits, to follow strictly:\n  L1. "Leave SPCX alone"\n  L2. "Keep 20% cash"' in block
    assert 'Goals, to attempt:\n  G1. "Find an energy name"' in block
    assert 'Notes: "The market is down; be selective."' in block
    assert "Rules of use:" in block
    assert "- Follow every limit." in block
    assert "forcing a trade to satisfy a goal is not." in block
    assert "Report each departure in plan_response.departures." in block
    assert block.rstrip().endswith("- The plan does not change stops, sizing, validation or approval.")
    assert "buys-only" not in block and "sells-only" not in block


def test_block_prints_baseline_for_days_old_plan():
    plan = _plan(approved_at="2026-12-11T16:05:00", as_of="2026-12-11T16:01:00",
                 baseline={"SPCX": {"held_shares": 300, "price": 12.5, "stop": 11.0, "source": "books"},
                           "XYZ": {"held_shares": 0, "price": None, "stop": None, "source": "unknown"},
                           "NEWC": {"held_shares": 0, "price": 4.2, "stop": None, "source": "chat"}})
    block = talk_plan.operator_plan_block(plan, mode="full")
    assert "as of 2026-12-11 16:01" in block
    assert "At the time of the conversation:" in block
    assert "SPCX: held 300 sh, price $12.50, stop $11.00" in block
    assert "XYZ: not in the books or the candidates then" in block
    assert "NEWC: not held, price $4.20" in block


def test_hand_written_plan_does_not_claim_a_conversation():
    block = talk_plan.operator_plan_block(_plan(chat_id=None, model="operator"), mode="full")
    assert "conversation" not in block
    assert block.startswith("OPERATOR PLAN (written by the operator, Greg, before this run. "
                            "Approved 2026-12-11 16:05.)")
    assert "At approval:" in block
    assert "XYZ: not held then" in block
    assert "something changed since the plan was approved" in block


def test_block_omits_empty_sections():
    block = talk_plan.operator_plan_block(
        _plan(limits=[], goals=[{"text": "Trim", "tickers": []}], notes="", baseline={}), mode="full")
    assert "Limits" not in block and "Notes:" not in block
    assert "At the time of the conversation" not in block
    assert "Compare the prices above" not in block
    assert 'G1. "Trim"' in block


def test_block_has_no_scan_or_health_words():
    for mode in ("full", "buys_only", "sells_only"):
        for plan in (_plan(), _plan(chat_id=None, model="operator")):
            block = talk_plan.operator_plan_block(plan, mode=mode)
            assert not re.search(r"scan|pipeline|health|degraded|stale", block, re.I)


def test_sells_only_block_names_not_done_mode():
    block = talk_plan.operator_plan_block(_plan(), mode="sells_only")
    assert "- This run is sells-only. Report a goal this mode cannot reach as not_done_mode." in block
    block = talk_plan.operator_plan_block(_plan(), mode="buys_only")
    assert "- This run is buys-only." in block


def test_held_without_price_or_stop_is_worded():
    plan = _plan(baseline={"SPCX": {"held_shares": 3, "price": None, "stop": None, "source": "books"}})
    assert "SPCX: held 3 sh, price unknown, stop none set" in talk_plan.operator_plan_block(plan, mode="full")


def test_plan_response_example_shape():
    assert '"plan_response": {' in talk_plan.PLAN_RESPONSE_EXAMPLE
    assert talk_plan.PLAN_RESPONSE_EXAMPLE.startswith(",\n")
    assert talk_plan.PLAN_RESPONSE_REQUIRED.startswith("plan_response is required this run")


# ─── parse_plan_response ─────────────────────────────────────────────────────

def _response(**over):
    r = {"limits": [{"item": 1, "status": "followed", "why": "Left it."},
                    {"item": 2, "status": "not_followed", "why": "Stop breached."}],
         "goals": [{"item": 1, "status": "not_done", "why": "Nothing fit."}],
         "departures": [{"plan_said": "Leave SPCX alone", "proposed": "Sell SPCX",
                         "because": "Its stop was breached overnight."}]}
    r.update(over)
    return r


def test_parse_plan_response_accepts_valid():
    resp, problem = talk_plan.parse_plan_response(_response(), _plan())
    assert problem is None and resp == _response()


def test_parse_plan_response_rejects_out_of_range_item():
    resp, problem = talk_plan.parse_plan_response(
        _response(goals=[{"item": 2, "status": "done", "why": "x"}]), _plan())
    assert resp is None and "G2" in problem
    resp, problem = talk_plan.parse_plan_response(
        _response(limits=[{"item": 3, "status": "followed", "why": "x"}]), _plan())
    assert resp is None and "L3" in problem


def test_parse_plan_response_missing_and_malformed():
    assert talk_plan.parse_plan_response(None, _plan()) == (None, "The PM did not include a plan response.")
    resp, problem = talk_plan.parse_plan_response({"limits": "nope"}, _plan())
    assert resp is None and problem.startswith("The plan response did not match")


def test_missing_items_are_not_an_error():
    resp, problem = talk_plan.parse_plan_response(_response(limits=[], goals=[]), _plan())
    assert problem is None


# ─── Departures, flags and the review ────────────────────────────────────────

REJECTED = [
    {"proposal_id": "p1", "ticker": "SPCX", "action_type": "SELL",
     "validation_status": "dropped in validation (not-held / phantom stop-breach / share-cap)"},
    {"proposal_id": "p2", "ticker": "ABCD", "action_type": "BUY",
     "validation_status": "dropped in validation (off-universe / cap / budget / stop-target)"},
]


def test_system_departures_only_for_plan_tickers():
    deps = talk_plan.system_departures(_plan(), REJECTED)
    assert deps == [{"ticker": "SPCX", "action_type": "SELL", "proposal_id": "p1",
                     "because": REJECTED[0]["validation_status"], "source": "system"}]


def _action(pid, ticker, kind):
    return {"original": {"proposal_id": pid, "ticker": ticker, "action_type": kind}}


def test_limit_flag_for_proposal_on_limited_ticker():
    review = talk_plan.plan_review(_plan(), response=_response(), problem=None, system_deps=[],
                                   actions=[_action("q1", "SPCX", "SELL"), _action("q2", "MSFT", "BUY")])
    named = [f for f in review["limit_flags"] if f["kind"] == "names_limited_ticker"]
    assert named == [{"kind": "names_limited_ticker", "limit": 1, "limit_text": "Leave SPCX alone",
                      "proposal_id": "q1", "ticker": "SPCX", "action_type": "SELL"}]
    reported = [f for f in review["limit_flags"] if f["kind"] == "pm_reported_not_followed"]
    assert reported == [{"kind": "pm_reported_not_followed", "limit": 2, "limit_text": "Keep 20% cash",
                         "why": "Stop breached."}]


def test_review_lists_missing_response():
    review = talk_plan.plan_review(_plan(), response=None, problem="The PM did not include a plan response.",
                                   system_deps=[], actions=[])
    assert review["state"] == "steered"
    assert review["response_missing"] is True
    assert review["unanswered"] == {"limits": [1, 2], "goals": [1]}
    assert review["departures"] == []


def test_review_merges_pm_and_system_departures():
    sys_deps = talk_plan.system_departures(_plan(), REJECTED)
    review = talk_plan.plan_review(_plan(), response=_response(goals=[]), problem=None,
                                   system_deps=sys_deps, actions=[])
    assert [d["source"] for d in review["departures"]] == ["pm", "system"]
    assert review["departures"][0]["plan_said"] == "Leave SPCX alone"
    assert review["unanswered"] == {"limits": [], "goals": [1]}
    assert review["response_missing"] is False


def test_not_used_and_unreadable_reviews():
    nu = talk_plan.not_used_review(_plan(), "The PM call did not complete.")
    assert nu["state"] == "not_used" and nu["notice"] == "The PM call did not complete."
    assert nu["plan"]["plan_id"] == "a" * 32
    ur = talk_plan.unreadable_review("active_plan.json is not valid JSON")
    assert ur["state"] == "unreadable" and ur["plan"] is None
    assert ur["notice"].startswith("The desk's plan could not be read, so this run was not steered.")
    assert ur["error"] == "active_plan.json is not valid JSON"
