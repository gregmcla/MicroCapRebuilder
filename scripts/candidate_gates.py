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

SUSPENSION (2026-07-23). A factor floor is a standing bet that the factor
predicts. When momentum inverted the week of 2026-06-22, max's
`price_momentum >= 70` gate kept forcing the board into the one factor that
had stopped working — gated top-20 returned -1.83% alpha at 10d vs -0.53%
ungated, and survivors fell from 32-40% of the board to 5.6-12.8%. So a gate
on a factor `factor_efficacy` measures as INVERTED is now SUSPENDED for that
cycle, with the reason stated in the note. Only the inverted factor's floor
drops; `composite_min` and every other gate stay armed.
"""
import logging
from typing import Dict, List, Optional, Tuple

_RESERVED_KEYS = {"composite_min", "min_survivors"}
DEFAULT_MIN_SURVIVORS = 10


def evaluate_candidate_gates(
    scored_candidates: List[dict],
    config: dict,
    efficacy: Optional[dict] = None,
) -> Tuple[List[dict], str, List[dict]]:
    """Apply gates and return one truthful effective outcome per input row.

    ``apply_candidate_gates`` predates the evaluation ledger and intentionally
    returned only the surviving board plus a human-readable note.  The live
    attribution path must not reverse-engineer machine facts from that prose,
    so this sibling API exposes the exact per-candidate result from the same
    branch that produced the board.

    When a configured gate is bypassed (malformed config or the
    ``min_survivors`` fail-open), every candidate is marked as effectively
    passing and the bypass reason is explicit.  ``would_fail_reason_codes``
    preserves the counterfactual floor failures without pretending those names
    were actually removed.
    """
    if not scored_candidates:
        return scored_candidates, "", []

    gates = (config or {}).get("candidate_gates") or {}
    if not gates:
        return scored_candidates, "", [
            {
                "ticker": str(candidate.get("ticker") or "").upper(),
                "passed": True,
                "reason_codes": ["NO_GATES_CONFIGURED"],
            }
            for candidate in scored_candidates
        ]

    try:
        min_survivors = int(gates.get("min_survivors", DEFAULT_MIN_SURVIVORS))
        composite_min = gates.get("composite_min")
        composite_min = float(composite_min) if composite_min is not None else None
        factor_mins = {
            k: float(v) for k, v in gates.items()
            if k not in _RESERVED_KEYS and v is not None
        }
    except (TypeError, ValueError) as e:
        note = (
            f"CANDIDATE GATES: config malformed ({e}) — gates bypassed, full board shown."
        )
        return scored_candidates, note, [
            {
                "ticker": str(candidate.get("ticker") or "").upper(),
                "passed": True,
                "reason_codes": ["GATES_BYPASSED_MALFORMED_CONFIG"],
            }
            for candidate in scored_candidates
        ]

    if composite_min is None and not factor_mins:
        return scored_candidates, "", [
            {
                "ticker": str(candidate.get("ticker") or "").upper(),
                "passed": True,
                "reason_codes": ["NO_ACTIVE_GATES"],
            }
            for candidate in scored_candidates
        ]

    suspended: Dict[str, float] = {}
    try:
        from factor_efficacy import GATE_FACTOR_ALIASES, inverted_factors
        bad = inverted_factors(efficacy)
        for gate_key in list(factor_mins):
            score_key = GATE_FACTOR_ALIASES.get(gate_key, gate_key)
            if score_key in bad:
                suspended[gate_key] = factor_mins.pop(gate_key)
    except Exception as e:
        logging.warning("factor efficacy unavailable, gates stay armed: %s", e)

    suspend_note = ""
    if suspended:
        keys = ", ".join(f"{k}>={v:g}" for k, v in suspended.items())
        suspend_note = (
            f"CANDIDATE GATES: {keys} SUSPENDED — measured INVERTED over the trailing "
            f"window (high scorers on that factor UNDERPERFORMED low scorers), so this "
            f"desk's floor on it is NOT being enforced this cycle. "
        )

    if composite_min is None and not factor_mins:
        note = suspend_note + "No gates remain; full board shown."
        return scored_candidates, note, [
            {
                "ticker": str(candidate.get("ticker") or "").upper(),
                "passed": True,
                "reason_codes": ["ALL_CONFIGURED_GATES_SUSPENDED"],
                "suspended_gates": sorted(suspended),
            }
            for candidate in scored_candidates
        ]

    raw_outcomes: List[dict] = []
    for candidate in scored_candidates:
        reasons: List[str] = []
        if composite_min is not None:
            try:
                composite = float(candidate.get("composite_score") or 0)
            except (TypeError, ValueError):
                composite = 0.0
            if composite < composite_min:
                reasons.append("COMPOSITE_BELOW_MIN")
        factors = candidate.get("factor_scores") or {}
        for name, floor in factor_mins.items():
            try:
                value = float(factors.get(name) or 0)
            except (TypeError, ValueError):
                value = 0.0
            if value < floor:
                reasons.append(f"FACTOR_BELOW_MIN:{name}")
        raw_outcomes.append({
            "ticker": str(candidate.get("ticker") or "").upper(),
            "passed": not reasons,
            "reason_codes": reasons,
            "suspended_gates": sorted(suspended),
        })

    kept = [
        candidate for candidate, outcome in zip(scored_candidates, raw_outcomes)
        if outcome["passed"]
    ]
    parts = [f"{k}>={v:g}" for k, v in factor_mins.items()]
    if composite_min is not None:
        parts.append(f"composite>={composite_min:g}")
    gates_str = ", ".join(parts)

    if len(kept) < min_survivors:
        note = suspend_note + (
            f"CANDIDATE GATES: {gates_str} would leave only {len(kept)} of "
            f"{len(scored_candidates)} candidates — gates BYPASSED this cycle "
            f"(fail-open floor is {min_survivors}); full board shown."
        )
        outcomes = []
        for outcome in raw_outcomes:
            would_fail = list(outcome["reason_codes"])
            outcomes.append({
                **outcome,
                "passed": True,
                "reason_codes": ["GATES_BYPASSED_MIN_SURVIVORS"],
                "would_fail_reason_codes": would_fail,
            })
        return scored_candidates, note, outcomes

    dropped = len(scored_candidates) - len(kept)
    note = suspend_note + (
        f"CANDIDATE GATES: {gates_str} — {dropped} of {len(scored_candidates)} "
        f"scored candidates removed as unfit for this desk's DNA; "
        f"{len(kept)} pass these gates (top-scoring shown below)."
    )
    return kept, note, raw_outcomes


def apply_candidate_gates(scored_candidates: List[dict], config: dict,
                          efficacy: Optional[dict] = None) -> Tuple[List[dict], str]:
    """Filter scored candidates by the portfolio's configured gates.

    Args:
        scored_candidates: the full scored board, highest composite first.
        config: the desk config; reads the `candidate_gates` key.
        efficacy: optional `factor_efficacy` report. Factor floors whose factor
            is measured INVERTED are suspended. Omitted/None/malformed leaves
            every gate armed — absence of evidence never disarms a live gate.

    Returns (candidates, note). With no gates configured, returns the input
    untouched and an empty note. Never raises on malformed config — a bad
    gate value fails open with a note rather than blocking analysis.
    """
    candidates, note, _ = evaluate_candidate_gates(
        scored_candidates, config, efficacy=efficacy
    )
    return candidates, note
