#!/usr/bin/env python3
"""Ledger-grounded observations survive a regime change (audit 4.4).

Every observation on every desk is tagged BULL; the old code filtered to the
current regime, so a SIDEWAYS tape dropped ALL of them — including max's
ledger-grounded rules, on the days around the APPF incident when the model was
described as overriding rules it could not actually see.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reflection import format_observations_block  # noqa: E402


LEDGER_RULE = {
    "id": "obs-2026-07-10-bad652", "regime": "BULL", "sample_size": 8,
    "win_rate": 0.125, "stats_source": "ledger",
    "claim": "pmom 91-97 + vol>=68 entries closed <=7d went 1/8; time-gate must be >=14d",
}
MODEL_RULE = {
    "id": "obs-model-1", "regime": "BULL", "sample_size": 3, "win_rate": 0.33,
    "stats_source": "model", "claim": "model-asserted claim",
}


def test_ledger_rule_survives_sideways():
    block = format_observations_block([LEDGER_RULE], regime="SIDEWAYS")
    assert "obs-2026-07-10-bad652" in block, "ledger-grounded rule must survive a SIDEWAYS tape"
    assert "from BULL" in block, "cross-regime origin should be noted"


def test_model_rule_still_regime_gated():
    block = format_observations_block([MODEL_RULE], regime="SIDEWAYS")
    assert "obs-model-1" not in block, "model-asserted BULL rule stays gated in SIDEWAYS"


def test_both_shown_in_matching_regime():
    block = format_observations_block([LEDGER_RULE, MODEL_RULE], regime="BULL")
    assert "obs-2026-07-10-bad652" in block and "obs-model-1" in block
