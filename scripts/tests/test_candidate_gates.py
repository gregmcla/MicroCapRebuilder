#!/usr/bin/env python3
"""Tests for candidate_gates — DNA-aware board filtering (2026-07-10).

The gates sit on a money path (they shape what the allocator sees), so the
contract under test is: correct filtering, honest notes, and fail-open on
anything ambiguous — a mis-tuned gate must never blind the PM.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from candidate_gates import apply_candidate_gates


def _cand(ticker, composite, **factors):
    return {"ticker": ticker, "composite_score": composite, "factor_scores": factors}


def _board(n_fit=12, n_unfit=8):
    """A board with n_fit momentum names and n_unfit CEF-like names."""
    fit = [_cand(f"FIT{i}", 60 + i, price_momentum=85, volume=70) for i in range(n_fit)]
    unfit = [_cand(f"CEF{i}", 55 + i, price_momentum=55, volume=20) for i in range(n_unfit)]
    return fit + unfit


def test_no_gates_configured_is_passthrough():
    board = _board()
    out, note = apply_candidate_gates(board, {})
    assert out == board and note == ""
    out, note = apply_candidate_gates(board, {"candidate_gates": {}})
    assert out == board and note == ""


def test_factor_gates_filter_and_note_counts():
    board = _board(n_fit=12, n_unfit=8)
    cfg = {"candidate_gates": {"price_momentum": 70, "volume": 40}}
    out, note = apply_candidate_gates(board, cfg)
    assert len(out) == 12
    assert all(c["ticker"].startswith("FIT") for c in out)
    assert "8 of 20" in note and "price_momentum>=70" in note


def test_composite_min_gate():
    board = [_cand("A", 80, price_momentum=90), _cand("B", 30, price_momentum=90)]
    cfg = {"candidate_gates": {"composite_min": 50, "min_survivors": 1}}
    out, note = apply_candidate_gates(board, cfg)
    assert [c["ticker"] for c in out] == ["A"]
    assert "composite>=50" in note


def test_fail_open_when_too_few_survivors():
    board = _board(n_fit=3, n_unfit=17)  # only 3 pass, floor is 10
    cfg = {"candidate_gates": {"price_momentum": 70, "volume": 40}}
    out, note = apply_candidate_gates(board, cfg)
    assert out == board                       # full board, untouched
    assert "BYPASSED" in note and "only 3 of 20" in note


def test_missing_factor_score_fails_the_gate_not_the_run():
    # Candidate missing the gated factor is treated as 0 → filtered out;
    # if that guts the board, the fail-open floor restores it.
    board = [_cand(f"X{i}", 60) for i in range(20)]  # no factor_scores at all
    cfg = {"candidate_gates": {"price_momentum": 70}}
    out, note = apply_candidate_gates(board, cfg)
    assert out == board and "BYPASSED" in note


def test_malformed_gate_value_fails_open_with_note():
    board = _board()
    cfg = {"candidate_gates": {"price_momentum": "very high"}}
    out, note = apply_candidate_gates(board, cfg)
    assert out == board
    assert "malformed" in note and "bypassed" in note.lower()


def test_empty_board_is_passthrough():
    out, note = apply_candidate_gates([], {"candidate_gates": {"price_momentum": 70}})
    assert out == [] and note == ""
