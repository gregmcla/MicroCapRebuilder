"""Why a sell was proposed: the fixed list the PM chooses from.

Every PM sell and trim carries one `exit_reason`. The ids are stable snake_case
strings that travel through the pending slot, the decision trace and the ledger's
`trade_rationale` JSON; the labels are what the operator reads in Trade Review.
`dashboard/src/control-room/review/exitReasons.ts` mirrors this file, and a test
keeps the two lists equal.

Only `stop_hit` is ever checked against the risk layer (see
`ai_allocator._validate_ai_sells`). A missing or unknown reason is recorded as
absent: the sell is kept and no check runs.
"""
from __future__ import annotations

from typing import Optional

# What the PM may choose. The order is the order the PM and the schema see.
PM_EXIT_REASONS: dict[str, str] = {
    "stop_hit": "Stop hit",
    "thesis_broken": "Thesis broken",
    "lock_gains": "Trim to lock gains",
    "make_room": "Make room for a buy",
    "risk_flag": "Agreeing with a risk flag",
    "mandate_drift": "No longer fits the mandate",
}

# Reasons only the system writes, for sells no PM proposed. The PM schema does
# not offer them.
SYSTEM_EXIT_REASONS: dict[str, str] = {
    "sprint_close_out": "Sprint close-out",
    "risk_layer": "Flagged by the risk layer",
}

ALL_EXIT_REASONS: dict[str, str] = {**PM_EXIT_REASONS, **SYSTEM_EXIT_REASONS}

# Shown when a sell carries no valid reason.
REASON_NOT_GIVEN_LABEL = "Reason not given"

SPRINT_CLOSE_OUT = "sprint_close_out"
RISK_LAYER = "risk_layer"
STOP_HIT = "stop_hit"


def normalize_exit_reason(value, *, allow_system: bool = False) -> Optional[str]:
    """The reason id for `value`, or None when it is missing or not on the list.

    The PM's own output only ever resolves to a PM reason. `allow_system` is for
    sells the code itself generated.
    """
    if not isinstance(value, str):
        return None
    reason = value.strip().lower()
    allowed = ALL_EXIT_REASONS if allow_system else PM_EXIT_REASONS
    return reason if reason in allowed else None


def exit_reason_label(reason: Optional[str]) -> str:
    """The plain label for a reason id; "Reason not given" when there is none."""
    return ALL_EXIT_REASONS.get(reason or "", REASON_NOT_GIVEN_LABEL)
