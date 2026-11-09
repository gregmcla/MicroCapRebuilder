#!/usr/bin/env python3
"""Veto feedback — what the operator declined, back into the next prompt.

Why (2026-07-23). Every proposal unchecked before EXECUTE is recorded as an
audit drop (`execute_step.drops`, `dropped_at="user_unchecked"`) and rendered in
the decision trace and position lineage. Nothing carried it back to the model.

The cost, measured: 18 vetoes across the fleet, **15 of them the same SPCX
sell**, on max / gov-infra / manualbuy, from 2026-06-23 to 2026-07-10. max
alone re-proposed it eight times. The desk never learned the sale had been
declined, so it spent eight Opus calls and eight candidate blocks re-asking the
same question, and never got to address the operator's actual reasoning.

The audit record also discarded `shares` and `price`, so all 18 live records
read $0 notional and nobody could quantify what had been declined.

DESIGN NOTE — this block states facts and stops. A prompt block's job is to
remove a false belief (here: "nobody responded to my proposal"), not to install
a new one. It must not tell the desk what to conclude, because the last time a
block argued for a direction the next run visibly obeyed it (PROJECT_STATE
2026-07-22, the NO TRACK RECORD block). A veto is the operator's call on the
operator's book — not an error, and not a prohibition. So the block reports what
happened and asks only that a repeat proposal say what has changed.
"""
import json
import logging
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set

DEFAULT_LOOKBACK_DAYS = 30
USER_VETO_MARKER = "user_unchecked"
# Trade Review "Pass": the operator turned a proposal down and the PM is NOT
# told. Recorded in the decision trace for the operator only. It deliberately
# differs from USER_VETO_MARKER, so recent_vetoes() (which matches the veto
# marker exactly) never sees it, and journal_finalizer.build_reconciliation()
# ignores it, so the cycle's journal record does not carry it either.
OPERATOR_PASS_MARKER = "operator_passed"

_ACTION_IN_REASON = re.compile(r"user_unchecked\s*\(([A-Za-z_]+)\)")


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _action_of(drop: dict) -> str:
    """The proposed action. Prefer the explicit field; fall back to parsing the
    legacy reason string, which is all the pre-2026-07-23 records carry."""
    explicit = drop.get("action_type")
    if explicit:
        return str(explicit).upper()
    m = _ACTION_IN_REASON.search(str(drop.get("reason") or ""))
    return m.group(1).upper() if m else "ACTION"


def recent_vetoes(portfolio_id: str,
                  lookback_days: int = DEFAULT_LOOKBACK_DAYS) -> List[dict]:
    """Operator vetoes in the window, aggregated per (ticker, action).

    Returns [{ticker, action, times, last_date, shares, price}], most recently
    declined first. Never raises — an unreadable trace is skipped.
    """
    ddir = _data_dir() / "portfolios" / portfolio_id / "decisions"
    if not ddir.exists():
        return []

    cutoff = (date.today() - timedelta(days=lookback_days)).isoformat()
    # Clear Memory's history option: older rejections stop reaching the PM.
    from memory_clear import history_hidden_before
    cutoff = max(cutoff, history_hidden_before(portfolio_id) or cutoff)
    agg: Dict[tuple, dict] = {}

    for f in sorted(ddir.glob("*.json")):
        try:
            trace = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError) as e:
            logging.debug("veto_feedback: skipping %s: %s", f.name, e)
            continue

        step = trace.get("execute_step")
        if not isinstance(step, dict):
            continue
        when = str(step.get("started_at") or trace.get("started_at") or "")[:10]
        if not when or when < cutoff:
            continue

        for drop in (step.get("drops") or []):
            if not isinstance(drop, dict):
                continue
            if str(drop.get("dropped_at") or "") != USER_VETO_MARKER:
                continue
            ticker = drop.get("ticker")
            if not ticker:
                continue
            action = _action_of(drop)
            key = (str(ticker), action)
            cell = agg.setdefault(key, {
                "ticker": str(ticker), "action": action, "times": 0,
                "last_date": "", "shares": None, "price": None,
                "reason_code": None, "note": None,
            })
            cell["times"] += 1
            if when >= cell["last_date"]:
                cell["last_date"] = when
                # Keep the most recent known size; legacy records have none.
                if drop.get("shares") is not None:
                    cell["shares"] = drop.get("shares")
                if drop.get("price") is not None:
                    cell["price"] = drop.get("price")
                # Control Room task 1.6: keep the operator's most recent stated
                # reason when one was recorded (legacy vetoes have none).
                if drop.get("reason_code"):
                    cell["reason_code"] = drop.get("reason_code")
                    cell["note"] = drop.get("note") or None

    return sorted(agg.values(), key=lambda c: (c["last_date"], c["times"]), reverse=True)


def format_veto_block(vetoes: Optional[List[dict]],
                      held_tickers: Optional[Set[str]] = None) -> str:
    """The allocator prompt block. Empty string when there is nothing to report."""
    if not vetoes:
        return ""

    held = {str(t).upper() for t in (held_tickers or set())}
    lines = []
    for v in vetoes:
        ticker = str(v.get("ticker", "")).upper()
        times = int(v.get("times") or 0)
        occasions = "once" if times == 1 else f"{times} times"
        size = ""
        shares, price = v.get("shares"), v.get("price")
        if shares:
            size = f" {shares:,.0f} sh" if isinstance(shares, (int, float)) else f" {shares} sh"
            if price:
                try:
                    size += f" (~${float(shares) * float(price):,.0f})"
                except (TypeError, ValueError):
                    pass
        state = " — still held" if ticker in held else ""
        # Stated fact, not an argument (see DESIGN NOTE): when the operator
        # recorded a reason for the veto, report it verbatim.
        reason = ""
        if v.get("reason_code"):
            reason = f" Reason given: {v['reason_code']}"
            if v.get("note"):
                reason += f' ("{v["note"]}")'
            reason += "."
        lines.append(
            f"    {ticker}: you proposed {v.get('action', 'ACTION')}{size} and it was "
            f"declined {occasions}, most recently {v.get('last_date')}{state}.{reason}"
        )

    total = sum(int(v.get("times") or 0) for v in vetoes)
    return (
        f"OPERATOR VETOES ({total} declined proposal(s) in the last "
        f"{DEFAULT_LOOKBACK_DAYS} days). These proposals reached the operator and "
        f"were NOT executed — the operator unchecked them before approving the "
        f"rest of the batch:\n"
        + "\n".join(lines)
        + "\n    A veto is the operator's decision on the operator's book. It is not "
          "an error on your part and it is not a standing prohibition — you may "
          "propose any of these again. If you do, state what has CHANGED since it "
          "was last declined, so the operator is answering a new question rather "
          "than the same one.\n"
    )


def veto_block_for(portfolio_id: str,
                   held_tickers: Optional[Set[str]] = None,
                   lookback_days: int = DEFAULT_LOOKBACK_DAYS) -> str:
    """Convenience for the allocator: collect and format in one call."""
    try:
        return format_veto_block(recent_vetoes(portfolio_id, lookback_days), held_tickers)
    except Exception as e:
        logging.warning("veto_feedback failed (non-fatal): %s", e)
        return ""
