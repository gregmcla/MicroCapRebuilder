#!/usr/bin/env python3
"""Stage 1 — reject blank-check/SPAC shells by NAME, without eating real companies.

The live rule in `stock_discovery._passes_filters` is a bare substring test:

    any(kw in company_name for kw in ("acquisition", "spac", "blank check"))

`"spac"` is a substring of `"aerospace"`. Measured against the production
5,539-record `.info` cache: 180 names match the rule, and 13 of them match
ONLY through an embedded substring — GE Aerospace, Howmet Aerospace, Applied
Aerospace, Bridger Aerospace, Vertical Aerospace, Firefly Aerospace, Honeywell
Aerospace, Park Aerospace, XTI Aerospace, plus Centerspace, Geospace,
Rackspace and Talkspace. Every one of those is silently excluded from every
desk's candidate pool, permanently and deterministically. That is not a
strategy choice anybody made; it is a string bug.

The corrected rule boundary-matches **only `"spac"`**, and leaves
`"acquisition"` and `"blank check"` as plain substrings exactly as today.

That asymmetry is not laziness — it was forced by replaying the candidate fix
against all 5,539 real names. Boundary-matching every token also rescued
`KRAQ — "KRAKacquisition Corp."`, a genuine blank-check shell whose name has
no word boundary before "acquisition". Widening the tokens uniformly would
have fixed 22 false positives and opened one real hole. "spac" is short enough
to collide with ordinary English ("aerospace", "Centerspace", "Rackspace",
"York Space Systems"); "acquisition" and "blank check" are long enough that a
substring hit is essentially always a real hit. So only the token that
actually collides gets the stricter matcher.

Default OFF. `legacy_substring_match` reproduces the current behaviour
byte-for-byte, and the caller passes `word_boundary=False` unless the desk has
explicitly opted in — so this module lands dormant and the fleet is unchanged
until a canary says otherwise.
"""
from __future__ import annotations

import re
from typing import Optional

#: The substrings the live rule tests today. Kept verbatim — the Stage-1 fix
#: changes HOW one of them is matched, never WHICH tokens are considered
#: disqualifying. Changing the token list would be a policy change.
BLANK_CHECK_KEYWORDS = ("acquisition", "spac", "blank check")

#: Tokens that stay plain substrings under the corrected rule.
SUBSTRING_KEYWORDS = ("acquisition", "blank check")

#: The one colliding token. `\b` on both sides stops "aerospace" matching;
#: the optional plural keeps "SPACs".
_SPAC_RE = re.compile(r"\bspacs?\b", re.IGNORECASE)


def legacy_substring_match(name: Optional[str]) -> bool:
    """EXACTLY the production rule as it stands today, bug included.

    Preserved as a named function rather than left inline so the flag-off
    equivalence test can assert the new code path and the old one agree on
    every name in the real cache when the flag is off.
    """
    lowered = (name or "").lower()
    return any(kw in lowered for kw in BLANK_CHECK_KEYWORDS)


def word_boundary_match(name: Optional[str]) -> bool:
    """The corrected rule: "spac" as a whole word, other tokens as substrings.

    Strictly narrower than `legacy_substring_match` — it can only ever turn a
    True into a False, never the reverse. That property is what makes the
    Stage-1 diff bounded and reviewable, and it is asserted directly in the
    flag-off replay against every real name in the cache.
    """
    lowered = (name or "").lower()
    if any(kw in lowered for kw in SUBSTRING_KEYWORDS):
        return True
    return bool(_SPAC_RE.search(lowered))


def is_blank_check_name(name: Optional[str], word_boundary: bool = False) -> bool:
    """Dispatch. `word_boundary=False` is byte-identical to today's behaviour."""
    return (word_boundary_match(name) if word_boundary
            else legacy_substring_match(name))


def word_boundary_enabled(config: Optional[dict] = None) -> bool:
    """Per-desk opt-in: `discovery.filters.word_boundary_name_match`.

    Per-desk rather than global even though the bug is fleet-wide, because
    fixing it CHANGES CANDIDACY — 13 names become eligible — and a candidacy
    change has to be canaried on one desk before it reaches the fleet. Strict
    coercion through `metadata_cache.coerce_flag` so the string "false" is off
    rather than truthy, matching every other rollout flag in the system.
    """
    if not config:
        return False
    import metadata_cache
    filters = ((config.get("discovery") or {}).get("filters") or {})
    if not isinstance(filters, dict) or "word_boundary_name_match" not in filters:
        return False
    return metadata_cache.coerce_flag(filters["word_boundary_name_match"],
                                      "config discovery.filters.word_boundary_name_match")
