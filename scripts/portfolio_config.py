#!/usr/bin/env python3
"""Validated, versioned contract for MCR desk configuration.

The repository still has many consumers that expect a plain ``dict``.  This
module therefore validates the money-relevant surface while preserving unknown
strategy/discovery extensions during the transition.  Callers receive a
normalized dict, but malformed critical controls never silently coerce.

``risk_per_trade_pct`` is a legacy name.  It has always meant a target
allocation fraction in the sizing code, not portfolio loss at the stop.  V3
makes that semantic explicit and introduces ``max_loss_at_stop_pct`` as a
separate (currently declared, not yet enforced) control for the Stage-2 risk
engine.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


CONFIG_SCHEMA_VERSION = 3
FORBIDDEN_DESK_KEYS = frozenset({
    "active", "status", "incubating", "mode", "paper_trading",
})
ControlStatus = Literal["hard", "advisory", "display_only", "deprecated", "disabled"]


class ConfigContractError(ValueError):
    """A desk config cannot be migrated or validated safely."""


class ConstraintEnforcement(BaseModel):
    """Truthful status of each declared risk setting on the current live path."""

    model_config = ConfigDict(extra="forbid", strict=True)

    max_position_pct: ControlStatus = "hard"
    max_positions: ControlStatus = "disabled"
    max_loss_at_stop_pct: ControlStatus = "disabled"
    sector_limit_pct: ControlStatus = "disabled"
    top3_limit_pct: ControlStatus = "disabled"
    max_correlated_positions: ControlStatus = "disabled"


class Layer3Config(BaseModel):
    """Typed legacy composition declaration.

    The active AI path does not call the legacy CompositionLayer.  The values
    remain so the upcoming canonical constraint engine can adopt them, while
    ``constraint_enforcement`` states honestly that they are not hard today.
    """

    model_config = ConfigDict(extra="allow", strict=True)

    enable_composition: bool = True
    sector_limit_pct: float = Field(default=40.0, gt=0.0, le=100.0)
    correlation_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    max_correlated_positions: int = Field(default=3, ge=1, le=100)
    top3_limit_pct: float = Field(default=45.0, gt=0.0, le=100.0)
    correlation_lookback_days: int = Field(default=60, ge=10, le=756)
    enable_rebalancing: bool = True
    rebalance_trigger_pct: float = Field(default=20.0, ge=0.0, le=100.0)
    rebalance_target_pct: float = Field(default=15.0, gt=0.0, le=100.0)


class EnhancedTradingConfig(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    layer3: Layer3Config = Field(default_factory=Layer3Config)


class PortfolioConfigV3(BaseModel):
    """The typed core of a desk config; non-core strategy keys are preserved."""

    model_config = ConfigDict(extra="allow", strict=True)

    schema_version: Literal[CONFIG_SCHEMA_VERSION]
    starting_capital: float = Field(gt=0.0)
    ai_driven: bool = False
    default_stop_loss_pct: float = Field(default=8.0, gt=0.0, lt=100.0)

    # Compatibility name; explicitly target allocation, never loss-at-stop.
    risk_per_trade_pct: float = Field(default=10.0, gt=0.0, le=100.0)
    risk_per_trade_basis: Literal["target_allocation_pct"]

    # New independent risk declaration for the future canonical validator.
    max_loss_at_stop_pct: float = Field(gt=0.0, le=5.0)
    max_loss_at_stop_source: Literal[
        "explicit", "derived_legacy_allocation_x_stop"
    ]

    max_position_pct: float = Field(default=15.0, gt=0.0, le=25.0)
    # ``999`` remains accepted only as the legacy mechanical path's unbounded
    # compatibility value. AI desks use null + disabled instead.
    max_positions: int | None = Field(default=None, ge=1, le=999)
    enforce_max_positions: bool = False
    constraint_enforcement: ConstraintEnforcement
    enhanced_trading: EnhancedTradingConfig = Field(default_factory=EnhancedTradingConfig)

    @model_validator(mode="before")
    @classmethod
    def desk_config_must_not_own_lifecycle(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        forbidden = sorted(FORBIDDEN_DESK_KEYS.intersection(value))
        if forbidden:
            raise ValueError(
                "desk config cannot contain lifecycle/paper fields: "
                + ", ".join(forbidden)
            )
        return value

    @model_validator(mode="after")
    def enforcement_matches_values(self) -> "PortfolioConfigV3":
        count_status = self.constraint_enforcement.max_positions
        if self.enforce_max_positions:
            if self.max_positions is None:
                raise ValueError(
                    "max_positions is required when enforce_max_positions is true"
                )
            if count_status != "hard":
                raise ValueError(
                    "constraint_enforcement.max_positions must be 'hard' when enabled"
                )
        elif count_status != "disabled":
            raise ValueError(
                "constraint_enforcement.max_positions must be 'disabled' when not enabled"
            )
        if self.constraint_enforcement.max_position_pct != "hard":
            raise ValueError("max_position_pct is hard-enforced on the active AI path")
        not_yet_hard = {
            name: getattr(self.constraint_enforcement, name)
            for name in (
                "max_loss_at_stop_pct", "sector_limit_pct", "top3_limit_pct",
                "max_correlated_positions",
            )
            if getattr(self.constraint_enforcement, name) != "disabled"
        }
        if not_yet_hard:
            raise ValueError(
                "controls not enforced until the canonical risk engine must be disabled: "
                + ", ".join(sorted(not_yet_hard))
            )
        if self.max_loss_at_stop_source == "derived_legacy_allocation_x_stop":
            expected = round(
                self.risk_per_trade_pct * self.default_stop_loss_pct / 100.0,
                4,
            )
            if not math.isclose(self.max_loss_at_stop_pct, expected, abs_tol=1e-9):
                raise ValueError(
                    "derived max_loss_at_stop_pct must equal "
                    "risk_per_trade_pct × default_stop_loss_pct"
                )
        return self


def _normalized_in_original_order(config: dict, model: PortfolioConfigV3) -> dict:
    """Keep human-authored config ordering while replacing validated values."""
    dump = model.model_dump(mode="json", round_trip=True)
    ordered: dict = {}
    for key in config:
        if key in dump:
            # Pydantic places declared fields before allowed extension fields.
            # Preserve the authored order of this extension-heavy subtree; the
            # model has already validated its typed layer3 controls.
            if key == "enhanced_trading":
                ordered[key] = deepcopy(config[key])
                dump.pop(key)
            else:
                ordered[key] = dump.pop(key)
    ordered.update(dump)
    return ordered


def _as_finite_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigContractError(f"{name} must be a JSON number")
    out = float(value)
    if not math.isfinite(out):
        raise ConfigContractError(f"{name} must be finite")
    return out


def _migration_loss_limit(config: dict) -> float:
    """Preserve the legacy sizing intent without pretending it was risk.

    The migration-derived loss rail is target allocation × default stop
    distance.  It is recorded as disabled until the canonical risk engine lands.
    """
    allocation = _as_finite_float(config.get("risk_per_trade_pct", 10.0),
                                  "risk_per_trade_pct")
    stop = _as_finite_float(config.get("default_stop_loss_pct", 8.0),
                            "default_stop_loss_pct")
    derived = allocation * stop / 100.0
    if not 0.0 < derived <= 5.0:
        raise ConfigContractError(
            "derived max_loss_at_stop_pct is outside (0, 5]; set it explicitly"
        )
    return round(derived, 4)


def migrate_config_document(raw: dict) -> dict:
    """Return an idempotent V3 document without mutating ``raw``.

    Migration preserves current effective behavior:
    - the active path already imposes a 25% house position ceiling, so legacy
      declarations above 25 are normalized to 25;
    - ``999`` becomes ``null`` for AI desks; the still-supported mechanical
      path retains its numeric compatibility value because it does arithmetic
      directly on this field;
    - an absent count-enforcement flag remains disabled.
    """
    if not isinstance(raw, dict):
        raise ConfigContractError("config root must be a JSON object")
    config = deepcopy(raw)
    forbidden = sorted(FORBIDDEN_DESK_KEYS.intersection(config))
    if forbidden:
        raise ConfigContractError(
            "desk config cannot contain lifecycle/paper fields: " + ", ".join(forbidden)
        )

    version = config.get("schema_version")
    if version not in (None, 1, 2, CONFIG_SCHEMA_VERSION):
        raise ConfigContractError(f"unsupported config schema_version {version!r}")

    if version != CONFIG_SCHEMA_VERSION:
        config["schema_version"] = CONFIG_SCHEMA_VERSION
        configured_max = _as_finite_float(config.get("max_position_pct", 15.0),
                                           "max_position_pct")
        config["max_position_pct"] = min(configured_max, 25.0)

        positions = config.get("max_positions", 999)
        enforce_count = bool(config.get("enforce_max_positions", False))
        if positions == 999:
            config["max_positions"] = None if config.get("ai_driven", False) else 999
            enforce_count = False
        config["enforce_max_positions"] = enforce_count

        config.setdefault("risk_per_trade_basis", "target_allocation_pct")
        if "max_loss_at_stop_pct" not in config:
            config["max_loss_at_stop_pct"] = _migration_loss_limit(config)
            config["max_loss_at_stop_source"] = "derived_legacy_allocation_x_stop"
        else:
            config.setdefault("max_loss_at_stop_source", "explicit")

        config.setdefault("constraint_enforcement", {
            "max_position_pct": "hard",
            "max_positions": "hard" if enforce_count else "disabled",
            "max_loss_at_stop_pct": "disabled",
            "sector_limit_pct": "disabled",
            "top3_limit_pct": "disabled",
            "max_correlated_positions": "disabled",
        })

    try:
        model = PortfolioConfigV3.model_validate(config)
    except ValidationError as exc:
        raise ConfigContractError(str(exc)) from exc
    # round_trip keeps unknown extension keys and their JSON-native types.
    return _normalized_in_original_order(config, model)


def validate_config_document(raw: dict) -> dict:
    """Validate an already-V3 document; never silently upgrades API input."""
    if not isinstance(raw, dict) or raw.get("schema_version") != CONFIG_SCHEMA_VERSION:
        raise ConfigContractError(
            f"config must declare schema_version={CONFIG_SCHEMA_VERSION}"
        )
    try:
        model = PortfolioConfigV3.model_validate(raw)
        return _normalized_in_original_order(raw, model)
    except ValidationError as exc:
        raise ConfigContractError(str(exc)) from exc


def atomic_write_config(path: Path, config: dict, *, migrate: bool = False) -> dict:
    """Validate and atomically replace one config on the same filesystem."""
    normalized = (
        migrate_config_document(config) if migrate else validate_config_document(config)
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(normalized, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return normalized
