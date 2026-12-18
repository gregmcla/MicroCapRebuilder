"""Talk First: the operator's run plan for a desk's next Analyze.

A plan is a short list of limits (followed strictly), goals (attempted) and
notes, written by the operator (by hand with ``mcr plan``, or approved from a
Talk First chat). Only an approved plan is stored, as the desk's single active
plan in ``data/portfolios/{id}/talk/active_plan.json``. The next Analyze of that
desk reads it into the PM brief as an OPERATOR PLAN block and retires it once a
PM call has finished and parsed; every event is kept in ``plan_history.jsonl``.

Nothing here writes config, books, journal or the mission ledger. Plans never
override stops, sizing, the risk layer, validation, the constraint engine or
approval: they are words in the brief and a record beside the proposals.

The data root is resolved per call from ``MCR_DATA_DIR`` (like
``veto_feedback._data_dir``), so tests that point it at a temporary directory
are isolated without patching anything here.
"""
from __future__ import annotations

import fcntl
import json
import logging
import math
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)

TALK_DIR = "talk"
ACTIVE_FILE = "active_plan.json"
HISTORY_FILE = "plan_history.jsonl"
LOCK_FILE = ".plan.lock"

MAX_ITEMS = 12            # per list: at most 12 limits and at most 12 goals
MAX_ITEM_CHARS = 400
MAX_NOTES_CHARS = 2000
MAX_TICKERS_PER_ITEM = 10

OPERATOR_MODEL = "operator"   # the "model" of a plan written by hand

_TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
_DESK_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_REQUIRED_KEYS = ("plan_id", "desk", "approved_at", "as_of", "limits", "goals",
                  "notes", "baseline")


class PlanInvalid(ValueError):
    """The plan's items break the plan rules (empty, too long, bad ticker...)."""


class PlanUnreadable(RuntimeError):
    """``active_plan.json`` exists but cannot be read as a plan."""


class PlanConflict(RuntimeError):
    """The request does not fit the desk's state (not in rotation, not reusable)."""


# ─── Paths and small helpers ─────────────────────────────────────────────────

def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))


def talk_dir(pid: str) -> Path:
    """``<data>/portfolios/{pid}/talk``, resolved now. Refuses a path-like id."""
    pid = str(pid or "")
    if pid in ("", ".", "..") or not _DESK_ID.match(pid):
        raise PlanInvalid(f"not a desk id: {pid!r}")
    return _data_dir() / "portfolios" / pid / TALK_DIR


def _now_iso(now: Optional[datetime]) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


@contextmanager
def _locked(pid: str):
    d = talk_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    with (d / LOCK_FILE).open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield d
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _append_history(d: Path, event: dict) -> None:
    with (d / HISTORY_FILE).open("a") as fh:
        fh.write(json.dumps(event, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _write_active(d: Path, plan: dict) -> None:
    path = d / ACTIVE_FILE
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w") as fh:
        json.dump(plan, fh, indent=2, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _read_history(pid: str) -> list[dict]:
    path = talk_dir(pid) / HISTORY_FILE
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            log.warning("talk plan history %s line %d skipped: %s", pid, n, exc)
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _require_in_rotation(pid: str) -> None:
    """The same rule as ``analysis_service.analyze``: only an active or
    incubating desk can analyze, so only one can hold a plan for its next run."""
    from portfolio_registry import RegistryError, get_portfolio_meta
    try:
        meta = get_portfolio_meta(pid)
    except RegistryError as exc:
        raise PlanConflict(str(exc)) from exc
    if not meta.in_rotation:
        raise PlanConflict(
            f"'{pid}' is {meta.status}; only active or incubating desks can analyze, "
            "so a plan would never be used")


# ─── Items ───────────────────────────────────────────────────────────────────

def _validate_list(raw, name: str) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise PlanInvalid(f"{name} must be a list")
    if len(raw) > MAX_ITEMS:
        raise PlanInvalid(f"at most {MAX_ITEMS} {name}; got {len(raw)}")
    out = []
    for i, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise PlanInvalid(f"{name} item {i} must be an object with text and tickers")
        extra = set(item) - {"text", "tickers"}
        if extra:
            raise PlanInvalid(f"{name} item {i} has unknown fields: {', '.join(sorted(extra))}")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise PlanInvalid(f"{name} item {i} has no text")
        text = text.strip()
        if len(text) > MAX_ITEM_CHARS:
            raise PlanInvalid(f"{name} item {i} is {len(text)} characters; at most {MAX_ITEM_CHARS}")
        raw_tickers = item.get("tickers") or []
        if not isinstance(raw_tickers, list):
            raise PlanInvalid(f"{name} item {i}: tickers must be a list")
        tickers: list[str] = []
        for t in raw_tickers:
            if not isinstance(t, str):
                raise PlanInvalid(f"{name} item {i}: ticker {t!r} is not text")
            sym = t.strip().upper()
            if not _TICKER.match(sym):
                raise PlanInvalid(f"{name} item {i}: {t!r} is not a ticker")
            if sym not in tickers:
                tickers.append(sym)
        if len(tickers) > MAX_TICKERS_PER_ITEM:
            raise PlanInvalid(f"{name} item {i} names {len(tickers)} tickers; at most {MAX_TICKERS_PER_ITEM}")
        out.append({"text": text, "tickers": tickers})
    return out


def validate_items(items: dict) -> dict:
    """``{"limits": [{text, tickers}], "goals": [...], "notes": str}``, cleaned.

    Strips text, upper-cases and de-duplicates tickers, enforces the maxima and
    requires at least one limit, one goal or some notes. Raises ``PlanInvalid``.
    """
    if not isinstance(items, dict):
        raise PlanInvalid("a plan must be an object with limits, goals and notes")
    extra = set(items) - {"limits", "goals", "notes"}
    if extra:
        raise PlanInvalid(f"unknown plan fields: {', '.join(sorted(extra))}")
    limits = _validate_list(items.get("limits"), "limits")
    goals = _validate_list(items.get("goals"), "goals")
    notes = items.get("notes")
    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        raise PlanInvalid("notes must be text")
    notes = notes.strip()
    if len(notes) > MAX_NOTES_CHARS:
        raise PlanInvalid(f"notes are {len(notes)} characters; at most {MAX_NOTES_CHARS}")
    if not limits and not goals and not notes:
        raise PlanInvalid("a plan needs at least one limit, one goal or some notes")
    return {"limits": limits, "goals": goals, "notes": notes}


def plan_tickers(plan: dict) -> set[str]:
    out: set[str] = set()
    for key in ("limits", "goals"):
        for item in plan.get(key) or []:
            for t in item.get("tickers") or []:
                out.add(str(t).upper())
    return out


# ─── Baseline ────────────────────────────────────────────────────────────────

def _num(value) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def baseline_for(tickers: set[str], state, *, chat_facts: Optional[dict] = None) -> dict:
    """What the plan's tickers looked like when it was written.

    Per ticker ``{"held_shares", "price", "stop", "source"}``. A chat's own
    as-of facts win (``source`` as the chat recorded it, ``"chat"`` by
    default); otherwise a held position in ``state``'s books (``"books"``);
    otherwise ``"unknown"`` with no price.
    """
    facts = {str(k).upper(): v for k, v in (chat_facts or {}).items() if isinstance(v, dict)}
    held: dict[str, dict] = {}
    positions = getattr(state, "positions", None) if state is not None else None
    if positions is not None and not positions.empty and "ticker" in positions.columns:
        for _, row in positions.iterrows():
            t = str(row.get("ticker") or "").strip().upper()
            if not t:
                continue
            try:
                shares = int(float(row.get("shares") or 0))
            except (TypeError, ValueError):
                shares = 0
            held[t] = {"held_shares": shares, "price": _num(row.get("current_price")),
                       "stop": _num(row.get("stop_loss")), "source": "books"}
    out: dict[str, dict] = {}
    for t in sorted(tickers):
        f = facts.get(t)
        if f is not None:
            try:
                shares = int(f.get("held_shares") or 0)
            except (TypeError, ValueError):
                shares = 0
            out[t] = {"held_shares": shares, "price": _num(f.get("price")),
                      "stop": _num(f.get("stop")), "source": str(f.get("source") or "chat")}
        elif t in held:
            out[t] = held[t]
        else:
            out[t] = {"held_shares": 0, "price": None, "stop": None, "source": "unknown"}
    return out


def _default_load_state(pid: str):
    from portfolio_state import load_portfolio_state
    return load_portfolio_state(fetch_prices=False, portfolio_id=pid)


# ─── Store ───────────────────────────────────────────────────────────────────

def read_active(pid: str) -> Optional[dict]:
    """The desk's active plan, or ``None``. Raises ``PlanUnreadable`` when the
    file exists but is not a readable plan."""
    path = talk_dir(pid) / ACTIVE_FILE
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PlanUnreadable(f"{path.name}: {exc}") from exc
    try:
        plan = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlanUnreadable(f"{path.name} is not valid JSON: {exc}") from exc
    if not isinstance(plan, dict):
        raise PlanUnreadable(f"{path.name} does not hold a plan")
    missing = [k for k in _REQUIRED_KEYS if k not in plan]
    if missing:
        raise PlanUnreadable(f"{path.name} is missing {', '.join(missing)}")
    if not isinstance(plan["limits"], list) or not isinstance(plan["goals"], list) \
            or not isinstance(plan["baseline"], dict):
        raise PlanUnreadable(f"{path.name} has malformed items")
    return plan


def active_approved_at(pid: str) -> Optional[float]:
    """Epoch seconds of the active plan's approval; ``None`` when no plan is
    active or it cannot be read."""
    try:
        plan = read_active(pid)
    except (PlanUnreadable, PlanInvalid) as exc:
        log.warning("talk plan %s unreadable: %s", pid, exc)
        return None
    if not plan:
        return None
    try:
        return datetime.fromisoformat(str(plan["approved_at"])).timestamp()
    except (TypeError, ValueError):
        return None


def approve(pid: str, items: dict, *, chat_id: Optional[str] = None,
            model: Optional[str] = None, as_of: Optional[str] = None,
            chat_facts: Optional[dict] = None, edited_from_draft: bool = False,
            now: Optional[datetime] = None,
            load_state: Optional[Callable] = None) -> dict:
    """Validate, record the baseline, and make this the desk's active plan.

    Replaces any active plan. Never touches ``config.json``.
    """
    clean = validate_items(items)
    _require_in_rotation(pid)
    stamp = _now_iso(now)
    tickers = plan_tickers(clean)
    state = None
    if tickers - {str(k).upper() for k in (chat_facts or {})}:
        state = (load_state or _default_load_state)(pid)
    plan = {
        "plan_id": uuid.uuid4().hex,
        "desk": pid,
        "chat_id": chat_id,
        "model": model or OPERATOR_MODEL,
        "created_at": stamp,
        "approved_at": stamp,
        "as_of": as_of or stamp,
        "limits": clean["limits"],
        "goals": clean["goals"],
        "notes": clean["notes"],
        "baseline": baseline_for(tickers, state, chat_facts=chat_facts),
        "edited_from_draft": bool(edited_from_draft),
        "reactivated_from": None,
    }
    _install(pid, plan, stamp)
    return plan


def _install(pid: str, plan: dict, stamp: str, precheck: Optional[Callable] = None) -> None:
    with _locked(pid) as d:
        if precheck is not None:
            precheck()
        try:
            old = read_active(pid)
        except PlanUnreadable as exc:
            log.error("talk plan %s: replacing an unreadable active plan: %s", pid, exc)
            old = None
        _write_active(d, plan)
        if old:
            _append_history(d, {"event": "replaced", "plan_id": old.get("plan_id"),
                                "by": plan["plan_id"], "at": stamp})
        _append_history(d, {"event": "approved", "plan": plan, "at": stamp})


def _retire(pid: str, plan_id: str, event: dict) -> bool:
    with _locked(pid) as d:
        try:
            active = read_active(pid)
        except PlanUnreadable as exc:
            log.error("talk plan %s: cannot retire %s, active plan unreadable: %s",
                      pid, plan_id, exc)
            return False
        if not active or active.get("plan_id") != plan_id:
            return False
        _append_history(d, event)
        (d / ACTIVE_FILE).unlink(missing_ok=True)
        return True


def retire(pid: str, plan_id: str, *, trace_id: str, now: Optional[datetime] = None) -> bool:
    """Consume the active plan, but only if it is still ``plan_id``.

    A run retires only the plan it read: a plan approved while it ran stays
    active for the next run (returns ``False`` and changes nothing)."""
    return _retire(pid, plan_id, {"event": "consumed", "plan_id": plan_id,
                                  "trace_id": trace_id, "at": _now_iso(now)})


def withdraw(pid: str, plan_id: str, *, now: Optional[datetime] = None) -> bool:
    """Drop the active plan without a run (same compare-and-swap as ``retire``)."""
    return _retire(pid, plan_id, {"event": "withdrawn", "plan_id": plan_id,
                                  "at": _now_iso(now)})


def reusable(pid: str) -> Optional[dict]:
    """The most recently consumed or withdrawn plan, when no plan is active
    and it has not been reactivated since. ``None`` otherwise."""
    try:
        if read_active(pid):
            return None
    except PlanUnreadable:
        return None
    events = _read_history(pid)
    last_idx = None
    for i in range(len(events) - 1, -1, -1):
        if events[i].get("event") in ("consumed", "withdrawn"):
            last_idx = i
            break
    if last_idx is None:
        return None
    plan_id = events[last_idx].get("plan_id")
    for later in events[last_idx + 1:]:
        if later.get("event") == "approved" and \
                (later.get("plan") or {}).get("reactivated_from") == plan_id:
            return None
    for e in reversed(events[:last_idx]):
        plan = e.get("plan") if e.get("event") == "approved" else None
        if isinstance(plan, dict) and plan.get("plan_id") == plan_id:
            out = dict(plan)
            out["retired"] = {"event": events[last_idx]["event"],
                              "at": events[last_idx].get("at"),
                              "trace_id": events[last_idx].get("trace_id")}
            return out
    return None


def reactivate(pid: str, plan_id: str, *, now: Optional[datetime] = None) -> dict:
    """Make the reusable plan active again: a new id and approval time, the
    same items, as-of time and baseline. Only the plan ``reusable`` returns."""
    _require_in_rotation(pid)

    def _check() -> dict:
        old = reusable(pid)
        if not old or old.get("plan_id") != plan_id:
            raise PlanConflict("only the most recently used or withdrawn plan can be used "
                               "again, and only while no plan is waiting")
        return old

    old = _check()
    stamp = _now_iso(now)
    plan = {k: old[k] for k in old if k != "retired"}
    plan.update({"plan_id": uuid.uuid4().hex, "approved_at": stamp,
                 "reactivated_from": plan_id})
    _install(pid, plan, stamp, precheck=_check)  # re-checked under the lock
    return plan


# ─── The OPERATOR PLAN block ─────────────────────────────────────────────────
# Facts and the rules of use, nothing else (like the operator-veto block): the
# plan quoted as the operator's, the as-of prices of the names it mentions so
# the PM can see what moved, and the follow / attempt / depart rule. No scan or
# pipeline-health wording: as-of times are labels on data, not health reports.

def _stamp(value) -> str:
    try:
        return datetime.fromisoformat(str(value)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(value or "an unknown time")


def _money(value) -> Optional[str]:
    v = _num(value)
    return None if v is None else f"${v:,.2f}"


def _baseline_line(ticker: str, b: dict, *, from_chat: bool) -> str:
    shares = int(b.get("held_shares") or 0)
    price = _money(b.get("price"))
    if shares > 0:
        stop = _money(b.get("stop"))
        return (f"{ticker}: held {shares} sh, price {price or 'unknown'}, "
                f"stop {stop or 'none set'}")
    if b.get("source") == "unknown" or (price is None and not from_chat):
        return (f"{ticker}: not in the books or the candidates then" if from_chat
                else f"{ticker}: not held then")
    return f"{ticker}: not held, price {price or 'unknown'}"


def operator_plan_block(plan: dict, *, mode: str) -> str:
    """The OPERATOR PLAN block for the PM brief. ``mode`` is the Analyze mode."""
    from_chat = bool(plan.get("chat_id"))
    if from_chat:
        lines = [f"OPERATOR PLAN (written by the operator, Greg, in a conversation with you "
                 f"before this run. Approved {_stamp(plan.get('approved_at'))}. The data in "
                 f"that conversation was as of {_stamp(plan.get('as_of'))}.)"]
    else:
        # A plan written by hand (mcr plan) had no conversation; don't claim one.
        lines = [f"OPERATOR PLAN (written by the operator, Greg, before this run. "
                 f"Approved {_stamp(plan.get('approved_at'))}.)"]
    limits = plan.get("limits") or []
    goals = plan.get("goals") or []
    if limits:
        lines.append("Limits, to follow strictly:")
        lines += [f'  L{i}. "{item.get("text", "")}"' for i, item in enumerate(limits, start=1)]
    if goals:
        lines.append("Goals, to attempt:")
        lines += [f'  G{i}. "{item.get("text", "")}"' for i, item in enumerate(goals, start=1)]
    notes = str(plan.get("notes") or "").strip()
    if notes:
        lines.append(f'Notes: "{notes}"')
    baseline = plan.get("baseline") or {}
    if baseline:
        lines.append("At the time of the conversation:" if from_chat else "At approval:")
        lines += [f"  {_baseline_line(t, baseline[t] or {}, from_chat=from_chat)}"
                  for t in sorted(baseline)]
    since = "since the conversation" if from_chat else "since the plan was approved"
    compare = (" Compare the prices above with CURRENT POSITIONS and the candidates."
               if baseline else "")
    lines += [
        "Rules of use:",
        "- Follow every limit. If one cannot be followed, for example a breached stop on a "
        "name a limit says to leave alone, say so in plan_response.",
        "- Attempt every goal. Coming back with nothing and saying why is acceptable; "
        "forcing a trade to satisfy a goal is not.",
        f"- Depart from the plan only when something changed {since}: a price gap, a stop "
        f"trigger, news, or a safety check.{compare} Report each departure in "
        "plan_response.departures.",
        "- The plan does not change stops, sizing, validation or approval.",
    ]
    if mode in ("buys_only", "sells_only"):
        label = "buys-only" if mode == "buys_only" else "sells-only"
        lines.append(f"- This run is {label}. Report a goal this mode cannot reach as not_done_mode.")
    return "\n".join(lines) + "\n"


# Inserted into the brief's JSON format right after "decision_notes": [] (so it
# begins with the comma), only when the run was given a plan.
PLAN_RESPONSE_EXAMPLE = (
    ',\n'
    '  "plan_response": {\n'
    '    "limits": [{"item": 1, "status": "followed", "why": "..."}],\n'
    '    "goals": [{"item": 1, "status": "done", "why": "..."}],\n'
    '    "departures": [{"plan_said": "...", "proposed": "...", "because": "..."}]\n'
    '  }'
)
# Follows the format block, only when the run was given a plan.
PLAN_RESPONSE_REQUIRED = (
    "plan_response is required this run: one entry for every limit (L1, L2...) and goal "
    "(G1, G2...) in the OPERATOR PLAN, by number, and one entry for each departure. "
    "Limit status is followed or not_followed; goal status is done, partly_done, not_done "
    "or not_done_mode.\n"
)


# ─── The PM's plan response ──────────────────────────────────────────────────

def parse_plan_response(raw, plan: dict) -> tuple[Optional[dict], Optional[str]]:
    """``(response, None)`` when ``raw`` fits the contract and every item number
    names one of the plan's limits or goals; else ``(None, reason)``.
    Items the PM left out are not an error: the review marks them unanswered."""
    from jsonschema import Draft202012Validator
    from pm_contract import PLAN_RESPONSE
    if raw is None:
        return None, "The PM did not include a plan response."
    errors = list(Draft202012Validator(PLAN_RESPONSE).iter_errors(raw))
    if errors:
        e = errors[0]
        where = ".".join(str(p) for p in e.absolute_path) or "plan_response"
        return None, f"The plan response did not match its format ({e.validator} at {where})."
    for key, prefix in (("limits", "L"), ("goals", "G")):
        count = len(plan.get(key) or [])
        for entry in raw.get(key) or []:
            if entry["item"] > count:
                return None, (f"The plan response answers {prefix}{entry['item']}, "
                              f"but the plan has {count} {key}.")
    return raw, None


def system_departures(plan: dict, rejected: list[dict]) -> list[dict]:
    """Safety-check drops that touch a name the plan mentions. The PM answers
    before the checks run, so it cannot report these itself."""
    named = plan_tickers(plan)
    out = []
    for r in rejected or []:
        ticker = str(r.get("ticker") or "").strip().upper()
        if ticker and ticker in named:
            out.append({"ticker": ticker, "action_type": r.get("action_type"),
                        "proposal_id": r.get("proposal_id"),
                        "because": r.get("validation_status"), "source": "system"})
    return out


def _original(action) -> dict:
    if isinstance(action, dict):
        return action.get("original") or {}
    o = getattr(action, "original", None)
    return {"proposal_id": getattr(o, "proposal_id", None), "ticker": getattr(o, "ticker", None),
            "action_type": getattr(o, "action_type", None)}


def plan_review(plan: dict, *, response: Optional[dict], problem: Optional[str],
                system_deps: list[dict], actions: list) -> dict:
    """What Trade Review shows for a steered run, in the order it is shown."""
    limits = plan.get("limits") or []
    goals = plan.get("goals") or []
    departures = [{**d, "source": "pm"} for d in ((response or {}).get("departures") or [])]
    departures += list(system_deps or [])
    flags: list[dict] = []
    for action in actions or []:
        o = _original(action)
        ticker = str(o.get("ticker") or "").upper()
        for i, item in enumerate(limits, start=1):
            if ticker and ticker in (item.get("tickers") or []):
                flags.append({"kind": "names_limited_ticker", "limit": i,
                              "limit_text": item.get("text"), "proposal_id": o.get("proposal_id"),
                              "ticker": ticker, "action_type": o.get("action_type")})
    for entry in (response or {}).get("limits") or []:
        if entry.get("status") == "not_followed" and 1 <= entry["item"] <= len(limits):
            flags.append({"kind": "pm_reported_not_followed", "limit": entry["item"],
                          "limit_text": limits[entry["item"] - 1].get("text"),
                          "why": entry.get("why")})
    answered_l = {e["item"] for e in (response or {}).get("limits") or []}
    answered_g = {e["item"] for e in (response or {}).get("goals") or []}
    return {
        "state": "steered",
        "plan": plan,
        "response": response,
        "response_missing": response is None,
        "problem": problem,
        "departures": departures,
        "limit_flags": flags,
        "unanswered": {"limits": [i for i in range(1, len(limits) + 1) if i not in answered_l],
                       "goals": [i for i in range(1, len(goals) + 1) if i not in answered_g]},
    }


def _empty_review(state: str, plan: Optional[dict], notice: str) -> dict:
    return {"state": state, "plan": plan, "notice": notice, "response": None,
            "response_missing": False, "problem": None, "departures": [], "limit_flags": [],
            "unanswered": {"limits": [], "goals": []}}


def not_used_review(plan: dict, reason: str) -> dict:
    """A plan was waiting but this run did not use it (it is still waiting)."""
    return _empty_review("not_used", plan, reason)


def unreadable_review(error: str) -> dict:
    """The active plan file could not be read; the run went ahead unsteered."""
    out = _empty_review(
        "unreadable", None,
        "The desk's plan could not be read, so this run was not steered. "
        "Approving a new plan replaces it.")
    out["error"] = error
    return out
