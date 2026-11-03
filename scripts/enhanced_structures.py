#!/usr/bin/env python3
"""
Data structures shared by the risk layer and the AI-driven pipeline.

Defines the dataclasses for:
- Sell proposals with urgency scoring and pattern / deterioration signals
- The canonical ProposedAction every proposal travels as
- Dynamic stop levels
"""

from dataclasses import dataclass, field
from typing import List, Optional
from enum import Enum


class UrgencyLevel(Enum):
    """Urgency levels for sell signals."""
    EMERGENCY = "EMERGENCY"  # 90-100: Stop loss hit
    HIGH = "HIGH"  # 70-89: Pattern break + deterioration
    MEDIUM = "MEDIUM"  # 50-69: Score drop significant
    LOW = "LOW"  # <50: Monitoring only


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
class ProposedAction:
    """
    A proposed action from the quant system or layer outputs.

    This is the canonical action representation used across:
    - AI review types (ai_review.py)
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
    # Optional: Link back to original typed proposal (SellProposal)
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
