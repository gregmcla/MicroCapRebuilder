#!/usr/bin/env python3
"""Validated, versioned contract for MCR desk configuration.

The repository still has many consumers that expect a plain ``dict``.  This
module therefore validates the money-relevant surface while preserving unknown
strategy/discovery extensions during the transition.  Callers receive a
normalized dict, but malformed critical controls never silently coerce.

``risk_per_trade_pct`` is a legacy name.  It has always meant a target
allocation fraction in the sizing code, not portfolio loss at the stop.  V5
makes that semantic explicit and projects only truthfully hard controls into
the pure Stage-2 constraint engine.  V5 also makes learning shadow-only:
models can produce candidates, but cannot mutate live config or promote them.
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

from portfolio_constraints import ConstraintPolicy, EnforcementMode

# Market-regime switches (first value is the default). Mirrors market_regime,
# which this module does not import: it pulls in the market-data stack.
REGIME_PM_VIEWS = ("trend_weather", "classic")
REGIME_STOP_MODES = ("flat", "by_label")
from llm_provider import SUPPORTED_PROVIDERS, SUPPORTED_REASONING_EFFORTS


CONFIG_SCHEMA_VERSION = 5
FORBIDDEN_DESK_KEYS = frozenset({
    "active", "status", "incubating", "mode", "paper_trading",
})
# execution.* switches added in review phase 6; off (false) by default.
PROTECTIVE_SELL_SWITCHES = (
    "protective_sells_on_crash_days",
    "protective_sells_skip_drift_guard",
)
ControlStatus = Literal["hard", "advisory", "display_only", "deprecated", "disabled"]


class ConfigContractError(ValueError):
    """A desk config cannot be migrated or validated safely."""


class ConstraintEnforcement(BaseModel):
    """Truthful status of each setting in the canonical constraint policy."""

    model_config = ConfigDict(extra="forbid", strict=True)

    max_position_pct: ControlStatus = "hard"
    max_positions: ControlStatus = "disabled"
    max_loss_at_stop_pct: ControlStatus = "hard"
    max_invested_pct: ControlStatus = "hard"
    min_cash_pct: ControlStatus = "hard"
    sector_limit_pct: ControlStatus = "disabled"
    top3_limit_pct: ControlStatus = "disabled"
    max_correlated_positions: ControlStatus = "disabled"
    evidence_mode: Literal["observe"] = "observe"


class Layer3Config(BaseModel):
    """Typed sector and top-three limit declarations.

    These are the limit values for the per-desk sector and top-three switches
    (``constraint_enforcement.sector_limit_pct`` / ``top3_limit_pct``). They are
    enforced only when that switch is "hard". Every other layer-3 key is
    ignored (see ``config_keys.IGNORED_KEYS``) and passes through as an extra.
    """

    model_config = ConfigDict(extra="allow", strict=True)

    sector_limit_pct: float = Field(default=40.0, gt=0.0, le=100.0)
    top3_limit_pct: float = Field(default=45.0, gt=0.0, le=100.0)


class EnhancedTradingConfig(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    layer3: Layer3Config = Field(default_factory=Layer3Config)


class LearningPromotionConfig(BaseModel):
    """Minimum gate for a future explicit promotion tool."""

    model_config = ConfigDict(extra="forbid", strict=True)

    min_independent_trades: int = Field(default=30, ge=10)
    min_validation_cycles: int = Field(default=3, ge=1)
    min_ledger_coverage_pct: float = Field(default=95.0, ge=90.0, le=100.0)
    require_same_dna: Literal[True] = True
    require_operator_approval: Literal[True] = True


class LearningConfig(BaseModel):
    """The learning settings that are read, plus the authoritative lifecycle.

    The old analytics blocks (``auto_tuning``, ``conviction_calibration``,
    ``fast_pattern_learning``, ``stop_optimization``, ``confidence_*``,
    ``review_period_trades``) are not declared: nothing reads them, and a
    declared field is written back with its default on every save. A desk file
    that still has them passes through as extras.
    """

    model_config = ConfigDict(extra="allow", strict=True)

    enabled: bool = True
    max_weight_change_pct: float = Field(default=5.0, gt=0.0, le=100.0)
    min_trades_for_adjustment: int = Field(default=10, ge=0)
    weight_cap: float = Field(default=0.40, gt=0.0, le=1.0)
    weight_floor: float = Field(default=0.05, ge=0.0, lt=1.0)
    mode: Literal["shadow"] = "shadow"
    cross_dna_transfer: Literal[False] = False
    promotion: LearningPromotionConfig = Field(default_factory=LearningPromotionConfig)


class PortfolioConfigV5(BaseModel):
    """The typed core of a desk config; non-core strategy keys are preserved."""

    model_config = ConfigDict(extra="allow", strict=True)

    schema_version: Literal[CONFIG_SCHEMA_VERSION]
    starting_capital: float = Field(gt=0.0)
    ai_driven: bool = False
    # Per-desk context policy. ``memory_enabled=False`` keeps historical
    # performance, trade/veto history, learned observations, and journals out
    # of the allocator prompt. ``journal_enabled=False`` additionally prevents
    # journal drafts/finalization and lifecycle/capital journal writes.
    memory_enabled: bool = True
    journal_enabled: bool = True
    default_stop_loss_pct: float = Field(default=8.0, gt=0.0, lt=100.0)

    # Compatibility name; explicitly target allocation, never loss-at-stop.
    risk_per_trade_pct: float = Field(default=10.0, gt=0.0, le=100.0)
    risk_per_trade_basis: Literal["target_allocation_pct"]

    # Independent loss-at-stop rail for the canonical validator.
    max_loss_at_stop_pct: float = Field(gt=0.0, le=5.0)
    max_loss_at_stop_source: Literal[
        "explicit", "derived_legacy_allocation_x_stop"
    ]
    max_invested_pct: float = Field(default=100.0, gt=0.0, le=100.0)
    min_cash_pct: float = Field(default=0.0, ge=0.0, lt=100.0)

    max_position_pct: float | None = Field(default=15.0, gt=0.0, le=100.0)
    # ``999`` remains accepted only as the legacy mechanical path's unbounded
    # compatibility value. AI desks use null + disabled instead.
    max_positions: int | None = Field(default=None, ge=1, le=999)
    enforce_max_positions: bool = False
    require_count_reduction_for_new_names_when_over_max_positions: bool = False
    constraint_enforcement: ConstraintEnforcement
    enhanced_trading: EnhancedTradingConfig = Field(default_factory=EnhancedTradingConfig)
    learning: LearningConfig = Field(default_factory=LearningConfig)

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

        # Provider/model controls are extension keys so older desk documents
        # remain byte-stable, but they still need a strict contract. A typo on
        # this surface would otherwise turn a money-critical model outage into
        # an unexplained mechanical fallback.
        for key in ("ai_provider", "journal_ai_provider"):
            if key not in value:
                continue
            provider = value[key]
            if (
                not isinstance(provider, str)
                or provider.strip().lower() not in SUPPORTED_PROVIDERS
            ):
                allowed = ", ".join(sorted(SUPPORTED_PROVIDERS))
                raise ValueError(f"{key} must be one of: {allowed}")

        for key in ("ai_model", "journal_ai_model"):
            if key in value and (
                not isinstance(value[key], str) or not value[key].strip()
            ):
                raise ValueError(f"{key} must be a non-empty string")

        for key in ("ai_effort", "journal_ai_effort"):
            if key not in value:
                continue
            effort = value[key]
            if (
                not isinstance(effort, str)
                or effort.strip().lower() not in SUPPORTED_REASONING_EFFORTS
            ):
                allowed = ", ".join(
                    sorted(SUPPORTED_REASONING_EFFORTS - {""})
                )
                raise ValueError(f"{key} must be empty or one of: {allowed}")

        if str(value.get("ai_provider") or "anthropic").lower() == "openai":
            if not str(value.get("ai_model") or "").strip():
                raise ValueError("ai_model is required when ai_provider=openai")
        journal_provider = str(
            value.get("journal_ai_provider")
            or value.get("ai_provider")
            or "anthropic"
        ).lower()
        if journal_provider == "openai" and not str(
            value.get("journal_ai_model") or value.get("ai_model") or ""
        ).strip():
            raise ValueError(
                "journal_ai_model or ai_model is required when "
                "journal_ai_provider=openai"
            )

        # Review phase 6 opt-in switches for protective sells. Optional and
        # off when absent; a present value must be a real boolean so a typo
        # like "true" cannot read as off on one path and on on another.
        execution = value.get("execution")
        if execution is not None and not isinstance(execution, dict):
            raise ValueError("execution must be an object")
        for key in PROTECTIVE_SELL_SWITCHES:
            if key in (execution or {}) and not isinstance(execution[key], bool):
                raise ValueError(f"execution.{key} must be true or false")

        # Social heat in the PM brief (ai_allocator). Optional and off when
        # absent, so existing desk files stay byte-stable; a present value must
        # be a real boolean, like the switches below.
        if "social_heat_prompt" in value and not isinstance(value["social_heat_prompt"], bool):
            raise ValueError("social_heat_prompt must be true or false")
        # Audience facts in the PM brief (analyst_count, volume_surge). Same
        # contract: optional, off when absent, a real boolean when present.
        if "audience_facts_prompt" in value and not isinstance(value["audience_facts_prompt"], bool):
            raise ValueError("audience_facts_prompt must be true or false")
        # Price-trajectory facts and the compact candidate tail in the PM brief
        # (ai_allocator). Same contract: optional, off when absent.
        # Measured factor efficacy in the PM brief. Same contract.
        for key in ("price_facts_prompt", "candidate_tail_prompt", "factor_efficacy_prompt"):
            if key in value and not isinstance(value[key], bool):
                raise ValueError(f"{key} must be true or false")
        if "candidate_tail_size" in value:
            size = value["candidate_tail_size"]
            if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 250:
                raise ValueError("candidate_tail_size must be a whole number from 1 to 250")
        # Mission tracker (scripts/mission.py): return-target sprints. Optional
        # and off when absent; a present block must be well formed.
        if "mission" in value:
            from mission import validate_mission_block
            validate_mission_block(value["mission"])
        # Mandate gate (scripts/mandate_gate.py): off when absent; a present
        # block must be well formed, and shadow/enforce need a DNA to judge by.
        if "mandate_gate" in value:
            from mandate_gate import validate_mandate_block
            validate_mandate_block(value["mandate_gate"], value.get("strategy_dna"))

        # Market regime switch. Optional and on when absent; a present value
        # must be a real boolean, like the protective-sell switches above.
        regime_cfg = value.get("regime")
        if regime_cfg is not None and not isinstance(regime_cfg, dict):
            raise ValueError("regime must be an object")
        if "enabled" in (regime_cfg or {}) and not isinstance(regime_cfg["enabled"], bool):
            raise ValueError("regime.enabled must be true or false")
        # The 2026-11 redesign's per-desk switches, new behaviour on when absent.
        # Same values as market_regime.PM_VIEWS / STOP_MODES (a test pins it).
        for key, allowed in (("pm_view", REGIME_PM_VIEWS), ("stop_mode", REGIME_STOP_MODES)):
            if key in (regime_cfg or {}) and regime_cfg[key] not in allowed:
                raise ValueError(f"regime.{key} must be one of: {', '.join(allowed)}")

        forbidden_secrets = {
            "api_key", "openai_api_key", "anthropic_api_key", "llm_api_key"
        }.intersection(value)
        if forbidden_secrets:
            raise ValueError(
                "desk config must not contain API credentials: "
                + ", ".join(sorted(forbidden_secrets))
            )
        return value

    @model_validator(mode="after")
    def enforcement_matches_values(self) -> "PortfolioConfigV5":
        position_status = self.constraint_enforcement.max_position_pct
        if self.max_position_pct is None:
            if position_status != "disabled":
                raise ValueError(
                    "constraint_enforcement.max_position_pct must be 'disabled' "
                    "when unbounded"
                )
        elif position_status != "hard":
            raise ValueError(
                "constraint_enforcement.max_position_pct must be 'hard' when finite"
            )

        count_status = self.constraint_enforcement.max_positions
        finite_count = self.max_positions is not None and self.max_positions != 999
        if finite_count:
            if not self.enforce_max_positions:
                raise ValueError("finite max_positions must be hard-enforced")
            if count_status != "hard":
                raise ValueError(
                    "constraint_enforcement.max_positions must be 'hard' when finite"
                )
        else:
            if self.enforce_max_positions:
                raise ValueError(
                    "max_positions is required and must be finite when enforcement is enabled"
                )
            if count_status != "disabled":
                raise ValueError(
                    "constraint_enforcement.max_positions must be 'disabled' when unbounded"
                )

        required_hard = {
            name: getattr(self.constraint_enforcement, name)
            for name in (
                "max_loss_at_stop_pct", "max_invested_pct", "min_cash_pct",
            )
            if getattr(self.constraint_enforcement, name) != "hard"
        }
        if required_hard:
            raise ValueError(
                "canonical hard controls must be labeled 'hard': "
                + ", ".join(sorted(required_hard))
            )
        # The sector and top-three limits are per-desk opt-in switches (review
        # phase 6): "hard" enforces enhanced_trading.layer3's value, "disabled"
        # (the default) leaves it unenforced. The correlation limit is not offered.
        switchable = {
            name: getattr(self.constraint_enforcement, name)
            for name in ("sector_limit_pct", "top3_limit_pct")
            if getattr(self.constraint_enforcement, name) not in ("hard", "disabled")
        }
        if switchable:
            raise ValueError(
                "sector and top-three limits must be 'hard' or 'disabled': "
                + ", ".join(sorted(switchable))
            )
        if self.constraint_enforcement.max_correlated_positions != "disabled":
            raise ValueError(
                "the correlation limit is not offered and must be disabled: "
                "max_correlated_positions"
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


def _normalized_in_original_order(config: dict, model: PortfolioConfigV5) -> dict:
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
    # The correlation limit is not offered. The field stays accepted so files
    # that carry it keep validating, but a file without it must not gain it.
    authored = config.get("constraint_enforcement")
    if isinstance(authored, dict) and "max_correlated_positions" not in authored:
        ordered.get("constraint_enforcement", {}).pop("max_correlated_positions", None)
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
    distance. V4 adopts it as a hard rail through the canonical policy adapter.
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
    """Return an idempotent V5 document without mutating ``raw``.

    Migration preserves current effective behavior:
    - finite legacy position limits are preserved as desk-specific hard rails;
    - ``999`` becomes ``null`` for AI desks; the still-supported mechanical
      path retains its numeric compatibility value because it does arithmetic
      directly on this field;
    - every finite count becomes a hard cap; null/999 remains disabled.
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
    if version not in (None, 1, 2, 3, 4, CONFIG_SCHEMA_VERSION):
        raise ConfigContractError(f"unsupported config schema_version {version!r}")

    if version != CONFIG_SCHEMA_VERSION:
        config["schema_version"] = CONFIG_SCHEMA_VERSION
        if version != 4:
            configured_max = _as_finite_float(config.get("max_position_pct", 15.0),
                                               "max_position_pct")
            config["max_position_pct"] = configured_max

            positions = config.get("max_positions", 999)
            if positions == 999:
                config["max_positions"] = None if config.get("ai_driven", False) else 999
            positions = config.get("max_positions")
            enforce_count = positions is not None and positions != 999
            config["enforce_max_positions"] = enforce_count

            config.setdefault("risk_per_trade_basis", "target_allocation_pct")
            if "max_loss_at_stop_pct" not in config:
                config["max_loss_at_stop_pct"] = _migration_loss_limit(config)
                config["max_loss_at_stop_source"] = "derived_legacy_allocation_x_stop"
            else:
                config.setdefault("max_loss_at_stop_source", "explicit")

            config["max_invested_pct"] = 100.0
            config["min_cash_pct"] = 0.0
            config["constraint_enforcement"] = {
                "max_position_pct": "hard",
                "max_positions": "hard" if enforce_count else "disabled",
                "max_loss_at_stop_pct": "hard",
                "max_invested_pct": "hard",
                "min_cash_pct": "hard",
                "sector_limit_pct": "disabled",
                "top3_limit_pct": "disabled",
                "max_correlated_positions": "disabled",
                "evidence_mode": "observe",
            }

        learning = config.setdefault("learning", {})
        learning["mode"] = "shadow"
        learning["cross_dna_transfer"] = False
        learning["promotion"] = {
            "min_independent_trades": 30,
            "min_validation_cycles": 3,
            "min_ledger_coverage_pct": 95.0,
            "require_same_dna": True,
            "require_operator_approval": True,
        }

    try:
        model = PortfolioConfigV5.model_validate(config)
    except ValidationError as exc:
        raise ConfigContractError(str(exc)) from exc
    # round_trip keeps unknown extension keys and their JSON-native types.
    return _normalized_in_original_order(config, model)


def validate_config_document(raw: dict) -> dict:
    """Validate an already-V5 document; never silently upgrades API input."""
    if not isinstance(raw, dict) or raw.get("schema_version") != CONFIG_SCHEMA_VERSION:
        raise ConfigContractError(
            f"config must declare schema_version={CONFIG_SCHEMA_VERSION}"
        )
    try:
        model = PortfolioConfigV5.model_validate(raw)
        return _normalized_in_original_order(raw, model)
    except ValidationError as exc:
        raise ConfigContractError(str(exc)) from exc


def constraint_policy_from_config(raw: dict) -> ConstraintPolicy:
    """Project a validated config into the pure canonical hard-risk policy.

    The sector and top-three limits are projected only when their switch is
    "hard"; the limit values come from ``enhanced_trading.layer3``. The
    correlation limit is never projected.

    Evidence mode stays OBSERVE, which decides what an unknown sector does: a
    buy whose sector is unknown is not blocked by the sector limit, and a
    holding whose sector is unknown counts toward no sector. The engine records
    a ``SECTOR_EVIDENCE_*`` reason on that decision so it is visible. Blocking
    instead would let one unclassified holding stop every buy on the desk.
    """
    config = validate_config_document(raw)
    enforcement = config["constraint_enforcement"]
    layer3 = (config.get("enhanced_trading") or {}).get("layer3") or {}
    layer3_defaults = Layer3Config()
    return ConstraintPolicy(
        enforcement_mode=EnforcementMode.OBSERVE,
        max_positions=(
            config["max_positions"]
            if enforcement["max_positions"] == "hard"
            else None
        ),
        require_count_reduction_for_new_names_when_over_max_positions=(
            config["require_count_reduction_for_new_names_when_over_max_positions"]
        ),
        max_position_pct=(
            config["max_position_pct"]
            if enforcement["max_position_pct"] == "hard"
            else None
        ),
        max_loss_at_stop_pct=config["max_loss_at_stop_pct"],
        max_invested_pct=config["max_invested_pct"],
        max_sector_pct=(
            float(layer3.get("sector_limit_pct", layer3_defaults.sector_limit_pct))
            if enforcement["sector_limit_pct"] == "hard"
            else None
        ),
        max_top3_pct=(
            float(layer3.get("top3_limit_pct", layer3_defaults.top3_limit_pct))
            if enforcement["top3_limit_pct"] == "hard"
            else None
        ),
        min_cash_pct=config["min_cash_pct"],
        correlation_threshold=None,
        max_correlated_positions=None,
    )


def atomic_write_config(
    path: Path, config: dict, *, migrate: bool = False, normalize: bool = True,
) -> dict:
    """Validate and atomically replace one config on the same filesystem.

    ``normalize=False`` validates but writes ``config`` exactly as given, so a
    caller that only removes keys changes nothing else in the file.
    """
    validated = (
        migrate_config_document(config) if migrate else validate_config_document(config)
    )
    normalized = validated if normalize else config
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
