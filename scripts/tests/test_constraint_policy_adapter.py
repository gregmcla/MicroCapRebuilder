"""Config V4 -> canonical ConstraintPolicy projection."""

import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portfolio_config import (  # noqa: E402
    ConfigContractError,
    constraint_policy_from_config,
    migrate_config_document,
)
from portfolio_constraints import EnforcementMode  # noqa: E402


REPO = Path(__file__).resolve().parents[2]

EXPECTED_DESKS = {
    "asymmetric-catalyst-hunters": {"position": 55.0, "loss": 1.40, "count": 6},
    "consensus-lag": {"position": 15.0, "loss": 0.30, "count": 10},
    "max": {"position": 55.0, "loss": 0.75, "count": None},
    "max2": {"position": 55.0, "loss": 1.25, "count": 8, "invested": 98.0, "cash": 2.0},
    "maxfork": {"position": 12.0, "loss": 0.56, "count": None},
    "quiet-strength": {"position": 14.0, "loss": 0.18, "count": 9},
    "reality-override": {"position": 55.0, "loss": 5.0, "count": None},
    "reinvestment-engines": {"position": 12.0, "loss": 0.50, "count": 14},
    "unloved-microcap-cash-cows": {"position": 55.0, "loss": 2.40, "count": 8},
}


def _legacy(**overrides) -> dict:
    config = {
        "starting_capital": 1_000_000.0,
        "ai_driven": True,
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "max_positions": 10,
        "enforce_max_positions": True,
        "enhanced_trading": {"layer3": {
            "sector_limit_pct": 19.0,
            "top3_limit_pct": 37.0,
            "correlation_threshold": 0.42,
            "max_correlated_positions": 2,
        }},
    }
    config.update(overrides)
    return config


def _desk_config(portfolio_id: str) -> dict:
    path = REPO / "data" / "portfolios" / portfolio_id / "config.json"
    return json.loads(path.read_text())


def test_adapter_projects_only_the_canonical_hard_controls():
    config = migrate_config_document(_legacy())
    policy = constraint_policy_from_config(config)

    assert policy.enforcement_mode is EnforcementMode.OBSERVE
    assert policy.max_position_pct == 15.0
    assert policy.max_loss_at_stop_pct == 0.8
    assert policy.max_invested_pct == 100.0
    assert policy.min_cash_pct == 0.0
    assert policy.max_positions == 10
    assert policy.max_sector_pct is None
    assert policy.max_top3_pct is None
    assert policy.correlation_threshold is None
    assert policy.max_correlated_positions is None


def test_layer3_numbers_do_not_leak_into_the_policy_while_switched_off():
    config = migrate_config_document(_legacy())
    first = constraint_policy_from_config(config)
    mutated = deepcopy(config)
    mutated["enhanced_trading"]["layer3"].update({
        "sector_limit_pct": 99.0,
        "top3_limit_pct": 99.0,
        "correlation_threshold": 0.99,
        "max_correlated_positions": 99,
    })
    second = constraint_policy_from_config(mutated)

    assert second == first
    assert mutated["constraint_enforcement"]["sector_limit_pct"] == "disabled"
    assert mutated["constraint_enforcement"]["top3_limit_pct"] == "disabled"
    assert mutated["constraint_enforcement"]["max_correlated_positions"] == "disabled"
    assert mutated["constraint_enforcement"]["evidence_mode"] == "observe"


def test_adapter_is_pure_and_does_not_normalize_its_input_in_place():
    config = migrate_config_document(_legacy())
    before = deepcopy(config)
    first = constraint_policy_from_config(config)
    second = constraint_policy_from_config(config)
    assert first == second
    assert config == before


@pytest.mark.parametrize(
    "field",
    ["max_position_pct", "max_loss_at_stop_pct", "max_invested_pct", "min_cash_pct"],
)
def test_adapter_rejects_a_canonical_limit_mislabeled_non_hard(field):
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"][field] = "disabled"
    with pytest.raises(ConfigContractError, match="hard"):
        constraint_policy_from_config(config)


def test_correlation_limit_cannot_be_switched_on():
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"]["max_correlated_positions"] = "hard"
    with pytest.raises(ConfigContractError, match="correlation limit is not offered"):
        constraint_policy_from_config(config)


@pytest.mark.parametrize("field", ["sector_limit_pct", "top3_limit_pct"])
@pytest.mark.parametrize("status", ["advisory", "display_only", "deprecated"])
def test_sector_and_top3_switches_are_only_hard_or_disabled(field, status):
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"][field] = status
    with pytest.raises(ConfigContractError, match="'hard' or 'disabled'"):
        constraint_policy_from_config(config)


# Review phase 6: the sector and top-three switches (off by default).

def test_sector_switch_on_projects_the_layer3_sector_limit():
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"]["sector_limit_pct"] = "hard"
    policy = constraint_policy_from_config(config)
    assert policy.max_sector_pct == 19.0
    assert policy.max_top3_pct is None
    assert policy.correlation_threshold is None
    assert policy.enforcement_mode is EnforcementMode.OBSERVE


def test_top3_switch_on_projects_the_layer3_top3_limit():
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"]["top3_limit_pct"] = "hard"
    policy = constraint_policy_from_config(config)
    assert policy.max_top3_pct == 37.0
    assert policy.max_sector_pct is None


def test_switch_on_without_layer3_values_uses_the_documented_defaults():
    config = migrate_config_document(_legacy(enhanced_trading={}))
    config["constraint_enforcement"]["sector_limit_pct"] = "hard"
    config["constraint_enforcement"]["top3_limit_pct"] = "hard"
    policy = constraint_policy_from_config(config)
    assert policy.max_sector_pct == 40.0
    assert policy.max_top3_pct == 45.0


def test_switching_on_changes_only_the_switched_limit():
    from dataclasses import replace
    config = migrate_config_document(_legacy())
    off = constraint_policy_from_config(config)
    config["constraint_enforcement"]["sector_limit_pct"] = "hard"
    config["constraint_enforcement"]["top3_limit_pct"] = "hard"
    on = constraint_policy_from_config(config)
    assert replace(on, max_sector_pct=None, max_top3_pct=None) == off


def test_unbounded_count_is_disabled_in_the_policy():
    config = migrate_config_document(_legacy(max_positions=999))
    policy = constraint_policy_from_config(config)
    assert config["max_positions"] is None
    assert config["constraint_enforcement"]["max_positions"] == "disabled"
    assert policy.max_positions is None


@pytest.mark.parametrize("portfolio_id", sorted(EXPECTED_DESKS))
def test_tracked_desk_projects_the_approved_loss_and_count_rails(portfolio_id):
    expected = EXPECTED_DESKS[portfolio_id]
    config = _desk_config(portfolio_id)
    policy = constraint_policy_from_config(config)

    assert config["max_position_pct"] == expected["position"]
    assert policy.max_position_pct == expected["position"]
    assert policy.max_loss_at_stop_pct == expected["loss"]
    assert policy.max_invested_pct == expected.get("invested", 100.0)
    assert policy.min_cash_pct == expected.get("cash", 0.0)
    assert policy.max_positions == expected["count"]
    if portfolio_id == "max2":
        assert policy.require_count_reduction_for_new_names_when_over_max_positions is True
    assert config["constraint_enforcement"]["max_loss_at_stop_pct"] == "hard"
    assert config["constraint_enforcement"]["max_invested_pct"] == "hard"
    assert config["constraint_enforcement"].get("min_cash_pct", "hard") == "hard"
    assert config["constraint_enforcement"]["max_positions"] == (
        "hard" if expected["count"] is not None else "disabled"
    )
    assert config["constraint_enforcement"]["max_position_pct"] == (
        "hard" if expected["position"] is not None else "disabled"
    )


def test_base_config_keeps_legacy_999_count_disabled_but_projects_other_hard_rails():
    config = json.loads((REPO / "data" / "config.json").read_text())
    policy = constraint_policy_from_config(config)
    assert policy.max_positions is None
    assert policy.max_position_pct == 15.0
    assert policy.max_loss_at_stop_pct == 0.8
    assert policy.max_invested_pct == 100.0
