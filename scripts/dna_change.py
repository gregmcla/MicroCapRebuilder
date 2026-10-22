"""Keep a desk's mechanics in step with its Strategy DNA.

The DNA is text the PM reads; discovery filters and position limits are
separate settings nothing updated when the DNA changed (2026-10-22: a
"market caps under $300M" DNA ran against a no-limit filter, every watchlist
name was ineligible, and the PM sat in cash). This module:

  * build_proposal  maps the Hiring Desk interview of a new DNA onto concrete
                    setting changes (before / after / why) for owner review;
  * alignment       reports, without an AI call, where the current DNA, the
                    settings derived from it and the watchlist disagree;
  * strategy_change_block
                    a facts-only prompt note that the strategy changed, shown
                    until the PM writes its first journal after the change.

Nothing here writes config; the dashboard applies approved changes through the
existing validated config route.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

# (config path, label, interview source, kind)
_FIELDS = (
    ("universe.filters.min_market_cap_m", "Minimum market cap ($M)", ("screener", "market_cap_min"), "cap"),
    ("universe.filters.max_market_cap_m", "Maximum market cap ($M)", ("screener", "market_cap_max"), "cap"),
    ("max_positions", "Maximum positions", ("params", "max_positions"), "int"),
    ("max_position_pct", "Maximum position (%)", ("params", "max_position_pct"), "pct"),
    ("default_stop_loss_pct", "Default stop loss (%)", ("params", "stop_loss_pct"), "pct"),
)
_MIN_CAP, _MAX_CAP = "universe.filters.min_market_cap_m", "universe.filters.max_market_cap_m"


def dna_sha(dna: str) -> str:
    return hashlib.sha256((dna or "").strip().encode()).hexdigest()


def _read(config: dict, path: str):
    node = config
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _number(value) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _interview_value(interview: dict, source: tuple, kind: str):
    """(value, why) from the interview, or (None, None) when unusable."""
    group, key = source
    if group == "screener":
        block = interview.get("screener") or {}
        raw, why = block.get(key), block.get("why")
    else:
        entry = (interview.get("params") or {}).get(key) or {}
        raw, why = entry.get("value"), entry.get("why")
    number = _number(raw)
    if number is None:
        return None, None
    if kind == "cap":
        value = round(number / 1_000_000, 1)  # interview gives dollars; config is $M
    elif kind == "int":
        if number != int(number) or number > 999:
            return None, None
        value = int(number)
    else:
        if number >= 100:
            return None, None
        value = round(number, 2)
    return value, (str(why) if why else None)


def build_proposal(config: dict, interview: dict, dna: str) -> dict:
    """Setting changes the new DNA implies, for the owner to accept or skip."""
    proposed = {}
    reasons = {}
    for path, label, source, kind in _FIELDS:
        value, why = _interview_value(interview, source, kind)
        if value is not None:
            proposed[path] = (label, value)
            reasons[path] = why
    if _MIN_CAP in proposed and _MAX_CAP in proposed and proposed[_MIN_CAP][1] >= proposed[_MAX_CAP][1]:
        proposed.pop(_MIN_CAP); proposed.pop(_MAX_CAP)
    changes = []
    for path, (label, value) in proposed.items():
        before = _read(config, path)
        if before is not None and _number(before) == _number(value):
            continue
        changes.append({"path": path, "label": label, "before": before, "after": value,
                        "why": reasons.get(path)})
    return {
        "refined_dna": interview.get("refined_dna"),
        "dna_sha256": dna_sha(dna),
        "changes": changes,
        # Written with the approved changes so later checks know what the
        # settings were derived from.
        "derivation": {"dna_sha256": dna_sha(dna),
                       "values": {path: value for path, (_, value) in proposed.items()}},
    }


def alignment(config: dict, watchlist_rows: Iterable[dict]) -> dict:
    """Where DNA, derived settings and watchlist disagree. No AI call."""
    derivation = config.get("dna_derivation")
    report = {"derived": isinstance(derivation, dict), "warnings": [], "eligible_by_size": None}
    if not isinstance(derivation, dict):
        return report
    if derivation.get("dna_sha256") != dna_sha(config.get("strategy_dna", "")):
        report["warnings"].append({
            "code": "DNA_CHANGED_SINCE_DERIVATION",
            "message": "The Strategy DNA was edited after its settings were derived; "
                       "review the proposed settings for the current DNA."})
    values = derivation.get("values") or {}
    low, high = _number(values.get(_MIN_CAP)), _number(values.get(_MAX_CAP))
    if low is None and high is None:
        return report
    sized = [(str(r.get("ticker")), _number(r.get("market_cap_m"))) for r in watchlist_rows]
    sized = [(t, cap) for t, cap in sized if cap is not None]
    outside = [t for t, cap in sized
               if (low is not None and cap < low) or (high is not None and cap > high)]
    report["eligible_by_size"] = len(sized) - len(outside)
    if outside:
        report["warnings"].append({
            "code": "WATCHLIST_OUTSIDE_DNA_SIZE", "count": len(outside), "of": len(sized),
            "examples": outside[:5],
            "message": f"{len(outside)} of {len(sized)} watchlist names fall outside the "
                       f"DNA's market-cap range ({low or 0:g}-{high or 0:g} $M)."})
    return report


def _latest_journal_ts(history_path: Path) -> Optional[datetime]:
    latest = None
    try:
        lines = Path(history_path).read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            ts = datetime.fromisoformat(str(json.loads(line).get("ts")))
        except (ValueError, TypeError, AttributeError):
            continue
        ts = ts.replace(tzinfo=None)
        latest = ts if latest is None or ts > latest else latest
    return latest


def strategy_change_block(config: dict, history_path: Path) -> str:
    """Facts only: when the DNA changed. Disappears once the PM has written a
    journal after the change. States no direction (see operator-veto lesson)."""
    raw = config.get("strategy_dna_changed_at")
    if not raw:
        return ""
    try:
        changed = datetime.fromisoformat(str(raw)).replace(tzinfo=None)
    except ValueError:
        return ""
    latest = _latest_journal_ts(history_path)
    if latest is not None and latest >= changed:
        return ""
    return (
        "\nSTRATEGY CHANGED:\n"
        f"The Strategy DNA above was replaced on {changed:%Y-%m-%d %H:%M}. Your journal "
        "entries, theses and gradings dated before then were written under the previous "
        "strategy and describe that mandate, not the current one.\n"
    )
