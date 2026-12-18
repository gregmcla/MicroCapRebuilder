"""mandate_gate config block: defaults, reading, validation."""
import pytest

import mandate_gate as mg


def test_absent_block_reads_off():
    assert mg.gate_config({}) == mg.DEFAULTS
    assert mg.gate_config(None) == mg.DEFAULTS
    assert mg.gate_config({"mandate_gate": "enforce"})["mode"] == "off"
    assert mg.gate_config({"mandate_gate": None})["mode"] == "off"


def test_gate_config_merges_and_ignores_bad_values():
    cfg = mg.gate_config({"mandate_gate": {"mode": "enforce", "borderline": "exclude",
                                           "max_names_per_pass": True, "max_usd_per_day": 0}})
    assert cfg == {"mode": "enforce", "borderline": "exclude",
                   "max_names_per_pass": 3000, "max_usd_per_day": 5.0}
    assert mg.gate_config({"mandate_gate": {"mode": "ENFORCE"}})["mode"] == "off"


def test_enforce_refused_with_empty_dna():
    for dna in ("", "   \n", None):
        with pytest.raises(ValueError, match="mandate_gate.mode needs a non-empty strategy_dna"):
            mg.validate_mandate_block({"mode": "enforce"}, dna)
    mg.validate_mandate_block({"mode": "off"}, "")  # off needs no DNA
    mg.validate_mandate_block({"mode": "shadow"}, "AI companies")


def test_rejects_unknown_mode():
    with pytest.raises(ValueError, match="mandate_gate.mode"):
        mg.validate_mandate_block({"mode": "on"}, "dna")


def test_rejects_bool_as_int():
    with pytest.raises(ValueError, match="max_names_per_pass"):
        mg.validate_mandate_block({"max_names_per_pass": True}, "dna")


@pytest.mark.parametrize("block", [
    {"nope": 1}, {"borderline": "maybe"}, {"max_names_per_pass": 0}, {"max_names_per_pass": 20001},
    {"max_names_per_pass": 1.5}, {"max_usd_per_day": 0}, {"max_usd_per_day": 101},
    {"max_usd_per_day": float("nan")}, {"max_usd_per_day": float("inf")}, {"max_usd_per_day": True},
    {"max_usd_per_day": "5"}, "enforce", [],
])
def test_rejects_bad_blocks(block):
    with pytest.raises(ValueError):
        mg.validate_mandate_block(block, "dna")


def test_none_block_is_fine():
    mg.validate_mandate_block(None, "")
