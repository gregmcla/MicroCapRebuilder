"""Portfolio config V5: migration, validation, and atomic persistence."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portfolio_config import (  # noqa: E402
    CONFIG_SCHEMA_VERSION,
    ConfigContractError,
    atomic_write_config,
    migrate_config_document,
    validate_config_document,
)


def _legacy(**overrides):
    config = {
        "starting_capital": 1_000_000.0,
        "ai_driven": True,
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "max_positions": 10,
        "enforce_max_positions": True,
        "enhanced_trading": {"layer3": {
            "enable_composition": True,
            "sector_limit_pct": 40.0,
            "correlation_threshold": 0.7,
            "max_correlated_positions": 3,
            "top3_limit_pct": 45.0,
            "correlation_lookback_days": 60,
        }},
        "custom_strategy_extension": {"keep_me": True},
    }
    config.update(overrides)
    return config


def test_migration_is_idempotent_and_preserves_extensions():
    first = migrate_config_document(_legacy())
    second = migrate_config_document(first)
    assert second == first
    assert first["schema_version"] == CONFIG_SCHEMA_VERSION
    assert first["custom_strategy_extension"] == {"keep_me": True}
    assert list(first["enhanced_trading"]) == list(_legacy()["enhanced_trading"])


def test_legacy_risk_is_labeled_allocation_and_loss_limit_is_separate():
    migrated = migrate_config_document(_legacy(
        risk_per_trade_pct=8.0, default_stop_loss_pct=7.0,
    ))
    assert migrated["risk_per_trade_pct"] == 8.0
    assert migrated["risk_per_trade_basis"] == "target_allocation_pct"
    assert migrated["max_loss_at_stop_pct"] == 0.56
    assert migrated["max_loss_at_stop_source"] == "derived_legacy_allocation_x_stop"
    assert migrated["constraint_enforcement"]["max_loss_at_stop_pct"] == "hard"
    assert migrated["max_invested_pct"] == 100.0
    assert migrated["constraint_enforcement"]["max_invested_pct"] == "hard"
    assert migrated["min_cash_pct"] == 0.0
    assert migrated["constraint_enforcement"]["min_cash_pct"] == "hard"


def test_unbounded_999_sentinel_becomes_explicitly_disabled():
    migrated = migrate_config_document(_legacy(
        max_positions=999, enforce_max_positions=True,
    ))
    assert migrated["max_positions"] is None
    assert migrated["enforce_max_positions"] is False
    assert migrated["constraint_enforcement"]["max_positions"] == "disabled"


def test_mechanical_legacy_keeps_numeric_unbounded_compatibility():
    migrated = migrate_config_document(_legacy(
        ai_driven=False, max_positions=999, enforce_max_positions=False,
    ))
    assert migrated["max_positions"] == 999
    assert migrated["enforce_max_positions"] is False
    assert migrated["constraint_enforcement"]["max_positions"] == "disabled"


def test_legacy_position_limit_above_25_is_preserved():
    migrated = migrate_config_document(_legacy(max_position_pct=60.0))
    assert migrated["max_position_pct"] == 60.0


@pytest.mark.parametrize(
    "key", ["active", "status", "incubating", "mode", "paper_trading"],
)
def test_lifecycle_and_paper_fields_are_rejected(key):
    with pytest.raises(ConfigContractError, match="lifecycle/paper"):
        migrate_config_document(_legacy(**{key: "bad"}))


@pytest.mark.parametrize("version", [0, 6, "5"])
def test_unsupported_schema_versions_are_rejected(version):
    with pytest.raises(ConfigContractError, match="schema_version"):
        migrate_config_document(_legacy(schema_version=version))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"starting_capital": -1.0}, "starting_capital"),
        ({"risk_per_trade_pct": "8"}, "risk_per_trade_pct"),
        ({"max_position_pct": 101.0}, "max_position_pct"),
        ({"max_loss_at_stop_pct": 5.1}, "max_loss_at_stop_pct"),
        ({"max_positions": 0}, "max_positions"),
    ],
)
def test_critical_ranges_and_types_are_rejected(changes, message):
    config = migrate_config_document(_legacy())
    config.update(changes)
    with pytest.raises(ConfigContractError, match=message):
        validate_config_document(config)


def test_count_enforcement_and_status_cannot_disagree():
    config = migrate_config_document(_legacy())
    config["enforce_max_positions"] = False
    with pytest.raises(ConfigContractError, match="max_positions"):
        validate_config_document(config)


def test_unbounded_position_limit_must_be_explicitly_disabled():
    config = migrate_config_document(_legacy())
    config["max_position_pct"] = None
    with pytest.raises(ConfigContractError, match="max_position_pct"):
        validate_config_document(config)

    config["constraint_enforcement"]["max_position_pct"] = "disabled"
    assert validate_config_document(config)["max_position_pct"] is None


def test_every_finite_position_count_migrates_to_a_hard_cap():
    migrated = migrate_config_document(_legacy(
        max_positions=8,
        enforce_max_positions=False,
    ))
    assert migrated["max_positions"] == 8
    assert migrated["enforce_max_positions"] is True
    assert migrated["constraint_enforcement"]["max_positions"] == "hard"


def test_derived_loss_limit_cannot_drift_from_its_inputs():
    config = migrate_config_document(_legacy())
    config["risk_per_trade_pct"] = 9.0
    with pytest.raises(ConfigContractError, match="derived max_loss"):
        validate_config_document(config)


def test_correlation_limit_cannot_claim_to_be_hard():
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"]["max_correlated_positions"] = "hard"
    with pytest.raises(ConfigContractError, match="correlation limit is not offered"):
        validate_config_document(config)


def test_sector_and_top3_switches_validate_when_hard():
    config = migrate_config_document(_legacy())
    config["constraint_enforcement"]["sector_limit_pct"] = "hard"
    config["constraint_enforcement"]["top3_limit_pct"] = "hard"
    validated = validate_config_document(config)
    assert validated["constraint_enforcement"]["sector_limit_pct"] == "hard"
    assert validated["constraint_enforcement"]["top3_limit_pct"] == "hard"


def test_learning_migrates_to_shadow_only_with_explicit_promotion_gate():
    migrated = migrate_config_document(_legacy())
    learning = migrated["learning"]
    assert learning["mode"] == "shadow"
    assert learning["cross_dna_transfer"] is False
    assert learning["promotion"] == {
        "min_independent_trades": 30,
        "min_validation_cycles": 3,
        "min_ledger_coverage_pct": 95.0,
        "require_same_dna": True,
        "require_operator_approval": True,
    }


def test_v4_to_v5_preserves_every_non_learning_value_and_fundamentals_catchup():
    v5_seed = migrate_config_document(_legacy(fundamentals_catchup=True))
    v4 = json.loads(json.dumps(v5_seed))
    v4["schema_version"] = 4
    for key in ("mode", "cross_dna_transfer", "promotion"):
        v4["learning"].pop(key, None)
    before_non_learning = {
        key: value for key, value in v4.items()
        if key not in ("learning", "schema_version")
    }
    before_learning = json.loads(json.dumps(v4["learning"]))

    migrated = migrate_config_document(v4)

    assert {
        key: value for key, value in migrated.items()
        if key not in ("learning", "schema_version")
    } == before_non_learning
    assert migrated["fundamentals_catchup"] is True
    for key, value in before_learning.items():
        assert migrated["learning"][key] == value


def test_config_cannot_enable_automatic_or_cross_dna_learning():
    config = migrate_config_document(_legacy())
    config["learning"]["mode"] = "live"
    with pytest.raises(ConfigContractError, match="learning.mode"):
        validate_config_document(config)
    config = migrate_config_document(_legacy())
    config["learning"]["cross_dna_transfer"] = True
    with pytest.raises(ConfigContractError, match="cross_dna_transfer"):
        validate_config_document(config)


def test_openai_routes_are_validated_and_preserved():
    config = migrate_config_document(_legacy())
    config.update({
        "ai_provider": "openai",
        "ai_model": "gpt-5.6-sol",
        "ai_effort": "high",
        "journal_ai_provider": "openai",
        "journal_ai_model": "gpt-5.6-terra",
        "journal_ai_effort": "medium",
    })
    assert validate_config_document(config) == config


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"ai_provider": "mystery"}, "ai_provider"),
        ({"ai_provider": "openai"}, "ai_model"),
        ({"ai_effort": "turbo"}, "ai_effort"),
        ({"journal_ai_provider": "openai"}, "journal_ai_model or ai_model"),
        ({"openai_api_key": "must-not-land-here"}, "API credentials"),
    ],
)
def test_invalid_or_secret_model_controls_are_rejected(changes, message):
    config = migrate_config_document(_legacy())
    config.update(changes)
    with pytest.raises(ConfigContractError, match=message):
        validate_config_document(config)


def test_atomic_write_replaces_valid_document_and_leaves_no_temp(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("old")
    config = migrate_config_document(_legacy())
    atomic_write_config(path, config)
    assert json.loads(path.read_text()) == config
    assert not list(tmp_path.glob(".config.json.*.tmp"))


def test_invalid_atomic_write_preserves_existing_bytes(tmp_path):
    path = tmp_path / "config.json"
    before = b'{"sentinel": true}\n'
    path.write_bytes(before)
    invalid = migrate_config_document(_legacy())
    invalid["max_position_pct"] = 101.0
    with pytest.raises(ConfigContractError):
        atomic_write_config(path, invalid)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".config.json.*.tmp"))


def test_every_tracked_production_config_migrates_and_validates():
    repo = Path(__file__).resolve().parents[2]
    registry = json.loads((repo / "data" / "portfolios.json").read_text())
    portfolio_ids = registry["portfolios"]
    assert len(portfolio_ids) == len(set(portfolio_ids)), "duplicate portfolio ids"
    paths = [repo / "data" / "config.json"] + [
        repo / "data" / "portfolios" / pid / "config.json"
        for pid in portfolio_ids
    ]
    for path in paths:
        migrated = migrate_config_document(json.loads(path.read_text()))
        assert validate_config_document(migrated) == migrated, path


@pytest.mark.parametrize("portfolio_id", ["max", "max2"])
def test_max_family_declares_no_sector_concentration_cap(portfolio_id):
    repo = Path(__file__).resolve().parents[2]
    config = json.loads(
        (repo / "data" / "portfolios" / portfolio_id / "config.json").read_text())
    assert config["discovery"]["watchlist"]["max_sector_pct"] is None
    assert config["enhanced_trading"]["layer3"]["sector_limit_pct"] == 100.0
    assert config["constraint_enforcement"]["sector_limit_pct"] == "disabled"


def test_mandate_gate_block_roundtrips_through_validate_config_document():
    block = {"mode": "enforce", "borderline": "exclude",
             "max_names_per_pass": 1500, "max_usd_per_day": 2.5}
    config = migrate_config_document(_legacy(strategy_dna="Only AI companies.", mandate_gate=block))
    saved = validate_config_document(config)
    assert saved["mandate_gate"] == block


def test_mandate_gate_enforce_needs_dna_in_the_config_contract():
    with pytest.raises(ConfigContractError, match="strategy_dna"):
        migrate_config_document(_legacy(strategy_dna="", mandate_gate={"mode": "enforce"}))
