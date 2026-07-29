#!/usr/bin/env python3
"""
Enhanced data structures for 4-layer trading system.

Defines dataclasses for:
- Sell proposals with urgency scoring
- Buy proposals with conviction scoring
- Pattern signals
- Portfolio constraints
- Execution priorities
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, TYPE_CHECKING
from enum import Enum

if TYPE_CHECKING:
    from social_sentiment import SocialSignal


class UrgencyLevel(Enum):
    """Urgency levels for sell signals."""
    EMERGENCY = "EMERGENCY"  # 90-100: Stop loss hit
    HIGH = "HIGH"  # 70-89: Pattern break + deterioration
    MEDIUM = "MEDIUM"  # 50-69: Score drop significant
    LOW = "LOW"  # <50: Monitoring only


class ConvictionLevel(Enum):
    """Conviction levels for buy signals."""
    EXCEPTIONAL = "EXCEPTIONAL"  # 90+
    STRONG = "STRONG"  # 80-89
    GOOD = "GOOD"  # 70-79
    ACCEPTABLE = "ACCEPTABLE"  # 60-69


class PatternType(Enum):
    """Entry/exit pattern types."""
    BREAKOUT = "BREAKOUT"
    MOMENTUM_SURGE = "MOMENTUM_SURGE"
    MEAN_REVERSION = "MEAN_REVERSION"
    VOLUME_SPIKE = "VOLUME_SPIKE"
    PULLBACK = "PULLBACK"
    REGIME_CATALYST = "REGIME_CATALYST"
    DETERIORATION = "DETERIORATION"
    VOLUME_DISTRIBUTION = "VOLUME_DISTRIBUTION"
    SUPPORT_BREAK = "SUPPORT_BREAK"


@dataclass
class PatternSignal:
    """Detected technical pattern."""
    pattern_type: PatternType
    confidence: int  # 0-100
    description: str
    detected_at_price: float


@dataclass
class DeteriorationSignal:
    """Position deterioration detection."""
    ticker: str
    entry_score: float
    current_score: float
    score_drop: float
    patterns_detected: List[PatternSignal] = field(default_factory=list)
    urgency_score: int = 0  # 0-100


@dataclass
class SellProposal:
    """Sell proposal from Layer 1."""
    ticker: str
    shares: int
    current_price: float
    reason: str
    urgency_level: UrgencyLevel
    urgency_score: int  # 0-100
    deterioration: Optional[DeteriorationSignal] = None
    stop_loss: float = 0.0
    take_profit: float = 0.0


@dataclass
class ConvictionScore:
    """Conviction scoring for buy candidates."""
    ticker: str
    composite_score: float  # Base 6-factor score
    conviction_multiplier: float  # 0.75-2.0
    final_conviction: float  # composite * multiplier (capped at 100)
    conviction_level: ConvictionLevel
    patterns_detected: List[PatternSignal] = field(default_factory=list)
    factors: Dict[str, float] = field(default_factory=dict)
    atr_pct: float = 0.0


@dataclass
class BuyProposal:
    """Buy proposal from Layer 2."""
    ticker: str
    shares: int
    price: float
    total_value: float
    conviction_score: ConvictionScore
    position_size_pct: float  # % of portfolio
    rationale: str  # Human-readable explanation
    social_signal: Optional["SocialSignal"] = None  # populated by unified_analysis
    reentry_context: Optional[dict] = None  # reentry context from OpportunityLayer


@dataclass
class CompositionViolation:
    """Portfolio composition limit violation."""
    ticker: str
    violation_type: str  # "SECTOR", "CORRELATION", "TOP3"
    current_value: float
    limit_value: float
    description: str


@dataclass
class RebalanceTrigger:
    """Rebalancing action trigger."""
    ticker: str
    current_pct: float  # % of portfolio
    target_pct: float
    trim_amount: float  # Dollar amount to trim
    reason: str


@dataclass
class PortfolioConstraint:
    """Portfolio composition constraint violation."""
    constraint_type: str  # "sector_limit", "correlation_cluster", "position_overgrowth"
    severity: str  # "VETO", "REDUCE", "WARNING"
    description: str
    affected_ticker: str
    suggested_action: Optional[str] = None


@dataclass
class ProposedAction:
    """
    A proposed action from the quant system or layer outputs.

    This is the canonical action representation used across:
    - AI review workflow (ai_review.py)
    - Layer 4 execution sequencing (execution_sequencer.py)
    - Unified analysis pipeline (unified_analysis.py)
    """
    action_type: str  # "BUY", "SELL", or "HOLD"
    ticker: str
    shares: int
    price: float
    stop_loss: float
    take_profit: float
    quant_score: float
    factor_scores: dict  # Dict[str, float] but use dict for compatibility
    regime: str
    reason: str
    # Optional: Link back to original typed proposal (SellProposal or BuyProposal)
    source_proposal: Optional[object] = None
    reentry_context: Optional[dict] = None  # reentry context through mechanical trading path
    # Stable per-analyze-cycle ID. Set by the analyze pipeline at proposal time.
    # Persisted into .last_analysis.json and transactions.csv (source_proposal_id)
    # so a trade can be linked back to the decision trace that created it.
    proposal_id: Optional[str] = None
    # Grounding contract for AI-driven BUYs. The model quotes a real DNA
    # requirement and cites only evidence fields supplied in its prompt.
    mandate_fit: Optional[dict] = None


@dataclass
class PrioritizedAction:
    """Action with assigned priority for execution sequencing."""
    action: ProposedAction
    priority: int  # 0-100
    priority_reason: str
    execution_order: int  # Assigned during sequencing


@dataclass
class ExecutionPlan:
    """Final sequenced execution plan."""
    sequenced_actions: List[PrioritizedAction]
    initial_cash: float
    final_cash_estimate: float
    skipped_actions: List[Dict] = field(default_factory=list)
    execution_notes: List[str] = field(default_factory=list)


@dataclass
class StopLevels:
    """Dynamic stop loss levels for a position."""
    ticker: str
    current_price: float
    fixed_stop: float
    trailing_stop: Optional[float] = None
    volatility_adjusted_stop: Optional[float] = None
    regime_adjusted_stop: Optional[float] = None
    recommended_stop: float = 0.0  # Best stop to use
    stop_type: str = "fixed"  # "fixed", "trailing", "volatility", "regime"
