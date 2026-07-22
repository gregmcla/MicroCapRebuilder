#!/usr/bin/env python3
"""DNA-aware candidate gates — keep the board fit for the desk's mandate.

Why (2026-07-10): the watchlist ranks by composite score, and in weak-BULL
regimes value_timing promotes low-momentum CEF/income names that a momentum
desk can never buy. MAX spent 41% of its allocator prompt (15.6K chars)
enumerating candidates its own journal had pre-rejected five sessions running.
Gates cut that chaff BEFORE the prompt, per desk, from config.

Config (per portfolio, top-level key, all optional):

    "candidate_gates": {
        "price_momentum": 70,     // any factor-score name -> minimum value
        "volume": 40,
        "composite_min": 50,      // minimum composite score
        "min_survivors": 10       // fail-open floor (default 10)
    }

Fail-open by design: if the gates would leave fewer than min_survivors
candidates, the ungated board is used and the note says so — a mis-tuned gate
must never blind the PM on a money path. The note is injected into the
candidates block header so the PM always knows the board was pre-filtered.
"""
from typing import Dict, List, Tuple

_RESERVED_KEYS = {"composite_min", "min_survivors"}
DEFAULT_MIN_SURVIVORS = 10


def apply_candidate_gates(scored_candidates: List[dict], config: dict) -> Tuple[List[dict], str]:
    """Filter scored candidates by the portfolio's configured gates.

    Returns (candidates, note). With no gates configured, returns the input
    untouched and an empty note. Never raises on malformed config — a bad
    gate value fails open with a note rather than blocking analysis.
    """
    gates = (config or {}).get("candidate_gates") or {}
    if not gates or not scored_candidates:
        return scored_candidates, ""

    try:
        min_survivors = int(gates.get("min_survivors", DEFAULT_MIN_SURVIVORS))
        composite_min = gates.get("composite_min")
        composite_min = float(composite_min) if composite_min is not None else None
        factor_mins = {
            k: float(v) for k, v in gates.items()
            if k not in _RESERVED_KEYS and v is not None
        }
    except (TypeError, ValueError) as e:
        return scored_candidates, (
            f"CANDIDATE GATES: config malformed ({e}) — gates bypassed, full board shown."
        )

    if composite_min is None and not factor_mins:
        return scored_candidates, ""

    def _passes(c: dict) -> bool:
        if composite_min is not None and float(c.get("composite_score") or 0) < composite_min:
            return False
        factors = c.get("factor_scores") or {}
        for name, floor in factor_mins.items():
            try:
                if float(factors.get(name) or 0) < floor:
                    return False
            except (TypeError, ValueError):
                return False
        return True

    kept = [c for c in scored_candidates if _passes(c)]
    parts = [f"{k}>={v:g}" for k, v in factor_mins.items()]
    if composite_min is not None:
        parts.append(f"composite>={composite_min:g}")
    gates_str = ", ".join(parts)

    if len(kept) < min_survivors:
        return scored_candidates, (
            f"CANDIDATE GATES: {gates_str} would leave only {len(kept)} of "
            f"{len(scored_candidates)} candidates — gates BYPASSED this cycle "
            f"(fail-open floor is {min_survivors}); full board shown."
        )

    dropped = len(scored_candidates) - len(kept)
    # Audit 4.10: don't claim "all N shown below" — the prompt caps the candidate
    # list at the top 50 by score, so len(kept) can exceed what's rendered. State
    # how many PASS; the candidate header states the display cap.
    return kept, (
        f"CANDIDATE GATES: {gates_str} — {dropped} of {len(scored_candidates)} "
        f"scored candidates removed as unfit for this desk's DNA; "
        f"{len(kept)} pass these gates (top-scoring shown below)."
    )
