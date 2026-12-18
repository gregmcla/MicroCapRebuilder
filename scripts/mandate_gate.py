#!/usr/bin/env python3
"""Mandate gate: only names that fit a desk's DNA reach its watchlist.

Design: docs/superpowers/specs/2026-12-18-dna-relevance-filter-design.md.
Plan:   docs/superpowers/plans/2026-12-18-mandate-gate.md.

Each desk that opts in has every company in its scored pool judged once
against its DNA (in | out | borderline, one-line reason). The scan ranks only
eligible names and preserves the previous board whenever too few names have a
verdict. This module holds the logic; routes and the scan are thin callers.

Sections: config -> judge -> decide -> scan step -> full pass -> summary.
"""
import math
from typing import Optional

MODES = ("off", "shadow", "enforce")
BORDERLINE = ("include", "exclude")
DEFAULTS = {"mode": "off", "borderline": "include", "max_names_per_pass": 3000, "max_usd_per_day": 5.0}


# ── config ────────────────────────────────────────────────────────────────────

def gate_config(config: Optional[dict]) -> dict:
    """Defaults merged with the desk's `mandate_gate` block. Never raises.

    A non-dict block, an unknown key, or a value of the wrong type reads as the
    default for that key, so a malformed file can never turn the gate on.
    """
    out = dict(DEFAULTS)
    block = (config or {}).get("mandate_gate") if isinstance(config, dict) else None
    if not isinstance(block, dict):
        return out
    if block.get("mode") in MODES:
        out["mode"] = block["mode"]
    if block.get("borderline") in BORDERLINE:
        out["borderline"] = block["borderline"]
    n = block.get("max_names_per_pass")
    if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 20000:
        out["max_names_per_pass"] = n
    usd = block.get("max_usd_per_day")
    if isinstance(usd, (int, float)) and not isinstance(usd, bool) and math.isfinite(usd) and 0 < usd <= 100:
        out["max_usd_per_day"] = float(usd)
    return out


def validate_mandate_block(block, strategy_dna) -> None:
    """Raise ValueError (field-named) for a malformed `mandate_gate` block."""
    if block is None:
        return
    if not isinstance(block, dict):
        raise ValueError("mandate_gate must be an object")
    unknown = sorted(set(block) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"mandate_gate has unknown keys: {', '.join(unknown)}")
    mode = block.get("mode", DEFAULTS["mode"])
    if mode not in MODES:
        raise ValueError(f"mandate_gate.mode must be one of: {', '.join(MODES)}")
    if block.get("borderline", DEFAULTS["borderline"]) not in BORDERLINE:
        raise ValueError(f"mandate_gate.borderline must be one of: {', '.join(BORDERLINE)}")
    if "max_names_per_pass" in block:
        n = block["max_names_per_pass"]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 20000:
            raise ValueError("mandate_gate.max_names_per_pass must be a whole number from 1 to 20000")
    if "max_usd_per_day" in block:
        usd = block["max_usd_per_day"]
        if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or not 0 < usd <= 100:
            raise ValueError("mandate_gate.max_usd_per_day must be a number above 0 and at most 100")
    if mode in ("shadow", "enforce") and not (isinstance(strategy_dna, str) and strategy_dna.strip()):
        raise ValueError("mandate_gate.mode needs a non-empty strategy_dna")
