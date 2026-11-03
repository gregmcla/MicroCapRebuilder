#!/usr/bin/env python3
"""
Capital Preservation Mode for GScott.

Auto-protects portfolio when risk thresholds are exceeded:
- Halts new buys
- Tightens stop losses
- Reduces position sizes

Triggers:
- Drawdown exceeds threshold (e.g., 10%)
- Risk score drops below threshold (e.g., 40)
- Bear market regime detected
"""

from dataclasses import dataclass, field
from typing import List, Optional
from pathlib import Path
from enum import Enum
import json

from logging_setup import get_logger as _get_diag_logger
from risk_scoreboard import get_risk_scoreboard

_diag = _get_diag_logger(__name__)

# ─── Paths ───
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
CONFIG_PATH = DATA_DIR / "config.json"


def load_config(portfolio_id: Optional[str] = None) -> dict:
    """Load configuration — the desk's own config.json when given a portfolio_id.

    Every desk carries its own `risk_management.capital_preservation` block
    (max/max2 differ from the rest), but this module used to read only the
    global data/config.json, so none of them were honored. Falls back to the
    global config when the desk has no config of its own.
    """
    if portfolio_id:
        desk_path = DATA_DIR / "portfolios" / portfolio_id / "config.json"
        if desk_path.exists():
            try:
                with open(desk_path) as f:
                    return json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                _diag.warning("preservation %s: desk config unreadable, using the global "
                              "config: %s", portfolio_id, e)
    with open(CONFIG_PATH) as f:
        return json.load(f)


class PreservationTrigger(Enum):
    """Reasons for activating capital preservation."""
    DRAWDOWN = "drawdown_threshold"
    RISK_SCORE = "risk_score_threshold"
    BEAR_MARKET = "bear_market"
    MANUAL = "manual_override"


@dataclass
class PreservationAction:
    """Action taken during capital preservation."""
    name: str
    description: str
    value: Optional[float] = None


@dataclass
class PreservationStatus:
    """Current capital preservation status."""
    active: bool
    trigger_reasons: List[str] = field(default_factory=list)
    actions_taken: List[PreservationAction] = field(default_factory=list)
    exit_conditions: List[str] = field(default_factory=list)

    # Modifiers when active
    halt_new_buys: bool = False
    stop_loss_tightening_pct: float = 0.0  # e.g., 5.0 means tighten by 5%
    position_size_multiplier: float = 1.0  # e.g., 0.5 means half size


class CapitalPreservationManager:
    """Manages capital preservation mode."""

    # Default configuration if not in config.json
    DEFAULT_CONFIG = {
        "enabled": True,
        "triggers": {
            "drawdown_threshold_pct": 10.0,
            "risk_score_threshold": 40,
            "regime_bear_auto_enable": True
        },
        "actions": {
            "halt_new_buys": True,
            "tighten_stops_pct": 5.0,
            "reduce_position_size_multiplier": 0.5
        }
    }

    def __init__(self, portfolio_id: Optional[str] = None):
        # A desk is judged on ITS OWN book. Without this, every call fell
        # through to load_portfolio_state's default portfolio (max) and the
        # whole fleet inherited max's verdict — see the module tests.
        self.portfolio_id = portfolio_id
        self.config = load_config(portfolio_id)
        self.preservation_config = self._get_preservation_config()
        # Inputs that could not be read during check_status (each was judged
        # "not triggered"); get_preservation_status shows them on the desk.
        self.read_errors: list[str] = []

    def _get_preservation_config(self) -> dict:
        """Get preservation config from the desk's config or use defaults."""
        risk_mgmt = self.config.get("risk_management", {})
        return risk_mgmt.get("capital_preservation", self.DEFAULT_CONFIG)

    def check_status(self) -> PreservationStatus:
        """Check if capital preservation mode should be active."""
        if not self.preservation_config.get("enabled", True):
            return PreservationStatus(active=False)

        triggers = self.preservation_config.get("triggers", {})
        actions_config = self.preservation_config.get("actions", {})

        trigger_reasons = []
        exit_conditions = []

        # Check drawdown trigger
        drawdown_threshold = triggers.get("drawdown_threshold_pct", 10.0)
        current_drawdown = self._get_current_drawdown()
        if current_drawdown >= drawdown_threshold:
            trigger_reasons.append(
                f"Drawdown ({current_drawdown:.1f}%) exceeds threshold ({drawdown_threshold:.1f}%)"
            )
            exit_conditions.append(
                f"Drawdown recovers below {drawdown_threshold:.1f}%"
            )

        # Check risk score trigger
        risk_threshold = triggers.get("risk_score_threshold", 40)
        current_risk_score = self._get_risk_score()
        if current_risk_score is not None and current_risk_score < risk_threshold:
            trigger_reasons.append(
                f"Risk score ({current_risk_score:.0f}) below threshold ({risk_threshold})"
            )
            exit_conditions.append(
                f"Risk score recovers above {risk_threshold}"
            )

        # Bear market regime no longer auto-triggers capital preservation —
        # Claude handles regime-aware positioning via strategy DNA.

        # Determine if active
        is_active = len(trigger_reasons) > 0

        if not is_active:
            return PreservationStatus(active=False)

        # Build actions
        actions_taken = []

        halt_buys = actions_config.get("halt_new_buys", True)
        if halt_buys:
            actions_taken.append(PreservationAction(
                name="Halt New Buys",
                description="No new positions will be opened"
            ))

        tighten_pct = actions_config.get("tighten_stops_pct", 5.0)
        if tighten_pct > 0:
            actions_taken.append(PreservationAction(
                name="Tighten Stops",
                description=f"Stop losses tightened by {tighten_pct:.1f}%",
                value=tighten_pct
            ))

        size_multiplier = actions_config.get("reduce_position_size_multiplier", 0.5)
        if size_multiplier < 1.0:
            actions_taken.append(PreservationAction(
                name="Reduce Position Size",
                description=f"New positions sized at {size_multiplier*100:.0f}% of normal",
                value=size_multiplier
            ))

        return PreservationStatus(
            active=True,
            trigger_reasons=trigger_reasons,
            actions_taken=actions_taken,
            exit_conditions=exit_conditions,
            halt_new_buys=halt_buys,
            stop_loss_tightening_pct=tighten_pct,
            position_size_multiplier=size_multiplier
        )

    def _get_current_drawdown(self) -> float:
        """Get this desk's current drawdown percentage."""
        try:
            scoreboard = get_risk_scoreboard(portfolio_id=self.portfolio_id)
            for c in scoreboard.components:
                if c.name == "Drawdown":
                    return c.value  # This is the drawdown percentage
            return 0.0
        except Exception as e:
            _diag.error("preservation %s: drawdown unreadable, judged as 0%% (so "
                        "preservation cannot trigger on drawdown): %s", self.portfolio_id, e)
            self.read_errors.append(f"drawdown unreadable: {type(e).__name__}: {str(e)[:160]}")
            return 0.0

    def _get_risk_score(self) -> Optional[float]:
        """Get this desk's overall risk score."""
        try:
            scoreboard = get_risk_scoreboard(portfolio_id=self.portfolio_id)
            return scoreboard.overall_score
        except Exception as e:
            _diag.error("preservation %s: risk score unreadable, so preservation "
                        "cannot trigger on it: %s", self.portfolio_id, e)
            self.read_errors.append(f"risk score unreadable: {type(e).__name__}: {str(e)[:160]}")
            return None

    def get_adjusted_stop_loss(self, current_price: float, original_stop: float) -> float:
        """
        Get tightened stop loss when preservation mode is active.

        Args:
            current_price: Current stock price
            original_stop: Original stop loss price

        Returns:
            Adjusted stop loss (higher = tighter)
        """
        status = self.check_status()

        if not status.active or status.stop_loss_tightening_pct <= 0:
            return original_stop

        # Calculate tightened stop
        # If price is $100, original stop is $92 (8% below)
        # Tightening by 5% means new stop is $95 (5% below)
        tighten_pct = status.stop_loss_tightening_pct
        tightened_stop = current_price * (1 - tighten_pct / 100)

        # Only tighten if it raises the stop (more protective)
        return max(original_stop, tightened_stop)

    def get_position_size_multiplier(self) -> float:
        """Get position size multiplier (1.0 = normal, 0.5 = half)."""
        status = self.check_status()

        if not status.active:
            return 1.0

        return status.position_size_multiplier

    def should_halt_buys(self) -> bool:
        """Check if new buys should be halted."""
        status = self.check_status()
        return status.active and status.halt_new_buys


def get_preservation_status(portfolio_id: Optional[str] = None) -> PreservationStatus:
    """Get one desk's capital preservation status.

    A status that could not be read in full stays fail-open (Greg,
    2026-11-03): no buy halt, size cut or stop tightening that run. It is
    shown as a desk alert instead, which the next clean read clears.
    Exceptions still reach the caller, which treats them as "no status".
    """
    try:
        manager = CapitalPreservationManager(portfolio_id)
        status = manager.check_status()
    except Exception as exc:
        _show_unreadable(portfolio_id, [f"status unavailable: {type(exc).__name__}: {str(exc)[:160]}"])
        raise
    _show_unreadable(portfolio_id, list(dict.fromkeys(manager.read_errors)))
    return status


def _show_unreadable(portfolio_id: Optional[str], problems: list) -> None:
    """Set (problems) or clear (none) the desk's preservation alert. Never raises."""
    try:
        from execution_alerts import set_alert, PRESERVATION_UNREADABLE
        set_alert(portfolio_id, PRESERVATION_UNREADABLE, [
            "capital preservation status unreadable — preservation rules skipped "
            f"this run ({problem})" for problem in problems
        ])
    except Exception as exc:
        _diag.error("preservation alert for %s not recorded: %s", portfolio_id, exc)


def should_halt_buys(portfolio_id: Optional[str] = None) -> bool:
    """Quick check if this desk's buys should be halted."""
    manager = CapitalPreservationManager(portfolio_id)
    return manager.should_halt_buys()


def get_position_size_multiplier(portfolio_id: Optional[str] = None) -> float:
    """Get this desk's position size multiplier."""
    manager = CapitalPreservationManager(portfolio_id)
    return manager.get_position_size_multiplier()


# ─── CLI for Testing ───
if __name__ == "__main__":
    print("\n─── Capital Preservation Status ───\n")

    status = get_preservation_status()

    if status.active:
        print("⚠️  CAPITAL PRESERVATION MODE: ACTIVE")
        print()
        print("Trigger Reasons:")
        for reason in status.trigger_reasons:
            print(f"  - {reason}")
        print()
        print("Actions Taken:")
        for action in status.actions_taken:
            print(f"  - {action.name}: {action.description}")
        print()
        print("Exit Conditions:")
        for condition in status.exit_conditions:
            print(f"  - {condition}")
        print()
        print(f"Halt New Buys: {status.halt_new_buys}")
        print(f"Stop Tightening: {status.stop_loss_tightening_pct}%")
        print(f"Position Size Multiplier: {status.position_size_multiplier}x")
    else:
        print("✅ Capital Preservation Mode: INACTIVE")
        print("   Portfolio operating normally")
