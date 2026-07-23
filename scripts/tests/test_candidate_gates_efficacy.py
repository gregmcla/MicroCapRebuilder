#!/usr/bin/env python3
"""Candidate gates must not enforce a floor on a factor that has inverted.

The 2026-07-10 gate (`price_momentum >= 70` on max) was a static bet on one
factor. When momentum inverted the week of 06-22 the gate hard-wired the desk
deeper into the failing factor and strangled the board (32-40% survival in late
June -> 5.6-12.8% in late July). These tests pin the fix: a gate whose factor
the ledger says has INVERTED is suspended for that cycle, loudly.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from candidate_gates import apply_candidate_gates

CONFIG = {"candidate_gates": {"price_momentum": 70, "volume": 40, "min_survivors": 5}}


def _cand(t, mom, vol, comp):
    # A candidate's factor_scores use the scorer's PUBLIC names
    # (unified_analysis.py:183-190) — `price_momentum`, not `momentum`.
    return {"ticker": t, "composite_score": comp,
            "factor_scores": {"price_momentum": mom, "volume": vol}}


# 6 high-momentum names, 14 low — all pass the volume floor.
BOARD = [_cand(f"T{i}", mom=90 if i < 6 else 20, vol=60, comp=60 - i) for i in range(20)]


def test_without_efficacy_behaviour_is_unchanged():
    kept, note = apply_candidate_gates(BOARD, CONFIG)
    assert len(kept) == 6
    assert "price_momentum>=70" in note
    assert "SUSPENDED" not in note


def test_inverted_momentum_suspends_only_that_gate():
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 20                      # the momentum floor is gone
    assert "SUSPENDED" in note and "price_momentum" in note
    assert "volume>=40" in note                 # the surviving gate is still stated


def test_predictive_factor_gate_still_enforced():
    eff = {"factors": {"momentum": {"verdict": "PREDICTIVE"}}}
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 6


def test_neutral_verdict_leaves_gate_armed():
    eff = {"factors": {"momentum": {"verdict": "NEUTRAL"}}}
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 6


def test_unknown_verdict_leaves_gate_armed():
    # Not enough evidence is NOT a licence to disarm a live gate.
    eff = {"factors": {"momentum": {"verdict": "UNKNOWN"}}}
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 6


def test_all_factor_gates_suspended_returns_full_board():
    eff = {"factors": {"momentum": {"verdict": "INVERTED"},
                       "volume": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 20
    assert "SUSPENDED" in note


def test_malformed_efficacy_fails_open_to_armed_gates():
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy={"factors": "nonsense"})
    assert len(kept) == 6


def test_none_efficacy_is_same_as_omitted():
    assert len(apply_candidate_gates(BOARD, CONFIG, efficacy=None)[0]) == 6


def test_composite_min_unaffected_by_factor_inversion():
    # composite_min is not a bet on one factor, so an inverted factor must not
    # silently drop the composite floor too.
    cfg = {"candidate_gates": {"price_momentum": 70, "composite_min": 55, "min_survivors": 1}}
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, cfg, efficacy=eff)
    assert kept and all(c["composite_score"] >= 55 for c in kept)
    assert "composite>=55" in note
    assert "SUSPENDED" in note


def test_suspension_still_honours_the_fail_open_floor():
    # Suspending momentum leaves the volume gate; if that alone would leave too
    # few names, the existing bypass must still fire.
    cfg = {"candidate_gates": {"price_momentum": 70, "volume": 99, "min_survivors": 10}}
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, cfg, efficacy=eff)
    assert len(kept) == 20
    assert "BYPASSED" in note or "SUSPENDED" in note


def test_no_gates_configured_stays_a_noop_with_efficacy():
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, {}, efficacy=eff)
    assert kept == BOARD
    assert note == ""


def test_earnings_growth_gate_maps_to_the_earnings_score_key():
    # The second of the two namespace mismatches: a gate on `earnings_growth`
    # must be suspended by an INVERTED verdict on the `earnings` score key.
    board = [{"ticker": f"E{i}", "composite_score": 60 - i,
              "factor_scores": {"earnings_growth": 90 if i < 3 else 10}}
             for i in range(20)]
    cfg = {"candidate_gates": {"earnings_growth": 70, "min_survivors": 2}}
    kept, _ = apply_candidate_gates(board, cfg)
    assert len(kept) == 3
    eff = {"factors": {"earnings": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(board, cfg, efficacy=eff)
    assert len(kept) == 20
    assert "SUSPENDED" in note and "earnings_growth" in note
