#!/usr/bin/env python3
"""An observation state label alone never grants prompt authority.

Every observation on every desk is tagged BULL; the old code filtered to the
current regime, so a SIDEWAYS tape dropped ALL of them — including max's
ledger-grounded rules. Stage 3 now fails closed until Stage 4 can prove a
promotion against its hash-chained evaluation ledger; a mutable PROMOTED string
must not restore the old leak.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reflection import format_observations_block  # noqa: E402


LEDGER_RULE = {
    "id": "obs-2026-07-10-bad652", "state": "PROMOTED", "regime": "BULL", "sample_size": 8,
    "win_rate": 0.125, "stats_source": "ledger",
    "claim": "pmom 91-97 + vol>=68 entries closed <=7d went 1/8; time-gate must be >=14d",
}
MODEL_RULE = {
    "id": "obs-model-1", "state": "QUARANTINED", "regime": "BULL", "sample_size": 3, "win_rate": 0.33,
    "stats_source": "model", "claim": "model-asserted claim",
}


def test_promoted_string_cannot_impersonate_ledger_bound_promotion():
    block = format_observations_block([LEDGER_RULE], regime="SIDEWAYS")
    assert "obs-2026-07-10-bad652" not in block


def test_model_rule_still_regime_gated():
    block = format_observations_block([MODEL_RULE], regime="SIDEWAYS")
    assert "obs-model-1" not in block, "model-asserted BULL rule stays gated in SIDEWAYS"


def test_unverified_model_rule_stays_hidden_even_in_matching_regime():
    block = format_observations_block([LEDGER_RULE, MODEL_RULE], regime="BULL")
    assert "obs-2026-07-10-bad652" not in block
    assert "obs-model-1" not in block
