#!/usr/bin/env python3
"""
AI review types and client.

Holds the ReviewDecision / ReviewedAction shapes every proposal travels in, and
the Anthropic client factory. Importing this module also loads the repository
``.env`` (override=True); several modules rely on that side effect.
"""

import os
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field

from enhanced_structures import ProposedAction

# Load environment
try:
    from dotenv import load_dotenv
    for env_path in [
        Path(__file__).resolve().parent.parent / ".env",
        Path.cwd() / ".env",
    ]:
        if env_path.exists():
            load_dotenv(env_path, override=True)
            break
except ImportError:
    pass

# ─── Review Decision Types ────────────────────────────────────────────────────

class ReviewDecision:
    APPROVE = "APPROVE"
    MODIFY = "MODIFY"
    VETO = "VETO"


@dataclass
class ReviewedAction:
    """An action after AI review."""
    original: ProposedAction
    decision: str  # APPROVE, MODIFY, VETO
    ai_reasoning: str
    # Optional model self-assessment, NOT a calibrated probability. AI-driven
    # allocation leaves this unset instead of fabricating a fixed score.
    confidence: Optional[float]
    # Modified values (only if decision == MODIFY)
    modified_shares: Optional[int] = None
    modified_stop: Optional[float] = None
    modified_target: Optional[float] = None
    # Model identifier — populated from response.model; used for cohort analysis
    ai_model: Optional[str] = None
    # Plain-language cautions the operator reads in Trade Review before deciding
    # (e.g. a sell whose reason claims a stop breach the risk layer did not
    # flag). Display only: they never change what executes.
    warnings: list = field(default_factory=list)
    # Why a SELL was proposed: an id from exit_reasons.py (the PM's six, or a
    # system reason for sells the code generated). None means no valid reason
    # was given; Trade Review then reads "Reason not given". Always None on buys.
    exit_reason: Optional[str] = None


def get_ai_client():
    """Get the Anthropic client."""
    anthropic_key = os.getenv("ANTHROPIC_API_KEY")
    if anthropic_key:
        try:
            import anthropic
            return anthropic.Anthropic(api_key=anthropic_key, timeout=120.0)
        except ImportError:
            pass
    return None
