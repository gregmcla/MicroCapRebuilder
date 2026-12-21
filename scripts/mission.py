#!/usr/bin/env python3
"""Mission tracker: a desk that runs in return-target sprints.

Opt-in per desk with a ``mission`` block in its config (off when absent):

    "mission": {"enabled": true, "target_pct": 15.0, "floor_pct": 10.0,
                "on_target": "rearm", "on_floor": "stop"}

Each sprint has a start equity, a target (start x 1.15) and a floor (start x 0.90).

- Target hit: the sprint is won. The desk sells every position and buys nothing.
  Once the book is flat, the next Analyze starts the next sprint at current equity
  (``on_target: "rearm"``; ``"stop"`` waits for the operator instead).
- Floor hit: the mission has failed. The desk sells everything and buys nothing more
  until the operator restarts it from the dashboard, which starts a new sprint at
  current equity.
- Sprint 1 is seeded from ``starting_capital`` and the desk's ``created_at``.

The ledger is ``data/portfolios/<id>/mission.json``. Only two writers exist, both
under ``portfolio_lock`` and both atomic: ``observe_at_analyze`` (the Analyze run
that observes a transition writes it) and ``restart`` (the operator action). Every
GET is a pure read (``read_view``). A hit is found from the live equity at Analyze
and from the desk's daily ``total_equity`` rows for sessions that closed since the
sprint began, so a crossing between Analyzes is not missed. Unknown or degraded
live equity makes no transition. Money deposited or withdrawn during a sprint is
taken out of the comparison, so a deposit can never win a sprint.

A corrupt or unreadable ledger never raises out of here: the view says the mission
is unavailable, nothing is written, and new buys are refused for that run (the
desk cannot know whether its sprint was won or failed).

Consumers of the mission state (keep this list whole when adding one):
  - unified_analysis.run_unified_analysis: observe_at_analyze, once per Analyze.
  - ai_allocator.run_ai_allocation: prompt_block (MISSION block in the PM brief),
    buy_halt_reason (hard buy block in _validate_allocation) and close_out_sells
    (a full sell for every holding while won or failed).
  - api/routes/portfolios.py: GET /api/{id}/mission (read_view) and
    POST /api/{id}/mission/restart (restart).
  - dashboard: the classic desk page and the Liquid Metal desk page.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Optional

import pandas as pd

from logging_setup import get_logger

logger = get_logger(__name__)

MISSION_KEY = "mission"
LEDGER_FILE = "mission.json"
LEDGER_VERSION = 1

RUNNING = "running"
WON = "won"
FAILED = "failed"
SPRINT_STATUSES = (RUNNING, WON, FAILED)

ON_TARGET_CHOICES = ("rearm", "stop")
ON_FLOOR_CHOICES = ("stop",)
DEFAULT_TARGET_PCT = 15.0
DEFAULT_FLOOR_PCT = 10.0
_MAX_TARGET_PCT = 1000.0

_BLOCK_KEYS = {"enabled", "target_pct", "floor_pct", "on_target", "on_floor"}
_DEPOSIT = {"DEPOSIT"}
_WITHDRAW = {"WITHDRAW"}


# ─── Settings ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class MissionSettings:
    target_pct: float
    floor_pct: float
    on_target: str
    on_floor: str


def _is_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def validate_mission_block(block: Any) -> None:
    """Raise ValueError when a desk's ``mission`` block is malformed.

    Called by portfolio_config. Absent is fine (off); present must be an object
    with a real boolean ``enabled`` and numbers and choices in range.
    """
    if not isinstance(block, dict):
        raise ValueError("mission must be an object")
    unknown = sorted(set(block) - _BLOCK_KEYS)
    if unknown:
        raise ValueError("mission has unknown keys: " + ", ".join(unknown))
    if "enabled" not in block or not isinstance(block["enabled"], bool):
        raise ValueError("mission.enabled must be true or false")
    if "target_pct" in block:
        value = block["target_pct"]
        if not _is_number(value) or not 0 < float(value) <= _MAX_TARGET_PCT:
            raise ValueError(f"mission.target_pct must be a number above 0 and at most {_MAX_TARGET_PCT:g}")
    if "floor_pct" in block:
        value = block["floor_pct"]
        if not _is_number(value) or not 0 < float(value) < 100:
            raise ValueError("mission.floor_pct must be a number above 0 and below 100")
    if "on_target" in block and block["on_target"] not in ON_TARGET_CHOICES:
        raise ValueError("mission.on_target must be one of: " + ", ".join(ON_TARGET_CHOICES))
    if "on_floor" in block and block["on_floor"] not in ON_FLOOR_CHOICES:
        raise ValueError("mission.on_floor must be one of: " + ", ".join(ON_FLOOR_CHOICES))


def settings_from_config(config: Optional[dict]) -> Optional[MissionSettings]:
    """The desk's mission settings, or None when the switch is off or absent."""
    block = (config or {}).get(MISSION_KEY)
    if not isinstance(block, dict) or block.get("enabled") is not True:
        return None
    return MissionSettings(
        target_pct=float(block.get("target_pct", DEFAULT_TARGET_PCT)),
        floor_pct=float(block.get("floor_pct", DEFAULT_FLOOR_PCT)),
        on_target=str(block.get("on_target", "rearm")),
        on_floor=str(block.get("on_floor", "stop")),
    )


# ─── Ledger file ─────────────────────────────────────────────────────────────

class LedgerUnreadable(Exception):
    """mission.json exists but cannot be trusted. The message is for the operator."""


class MissionRefused(Exception):
    """An operator action the mission's current state does not allow."""


def ledger_path(portfolio_id: str) -> Path:
    # Same directory as the desk's books (data_files is the path authority).
    from data_files import get_daily_snapshots_file
    return get_daily_snapshots_file(portfolio_id).parent / LEDGER_FILE


def _parse_time(value: Any, what: str) -> datetime:
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except (TypeError, ValueError) as e:
        raise LedgerUnreadable(f"{what} is not a time: {value!r}") from e


def _check_ledger(doc: Any) -> dict:
    """Return ``doc`` if it is a usable ledger, else raise LedgerUnreadable."""
    if not isinstance(doc, dict):
        raise LedgerUnreadable("the ledger is not an object")
    sprints = doc.get("sprints")
    if not isinstance(sprints, list) or not sprints:
        raise LedgerUnreadable("the ledger has no sprints")
    for i, sprint in enumerate(sprints):
        if not isinstance(sprint, dict):
            raise LedgerUnreadable(f"sprint {i + 1} is not an object")
        if sprint.get("n") != i + 1:
            raise LedgerUnreadable(f"sprint {i + 1} is numbered {sprint.get('n')!r}")
        if sprint.get("status") not in SPRINT_STATUSES:
            raise LedgerUnreadable(f"sprint {i + 1} has status {sprint.get('status')!r}")
        for key in ("start_equity", "target_equity", "floor_equity"):
            if not _is_number(sprint.get(key)) or float(sprint[key]) <= 0:
                raise LedgerUnreadable(f"sprint {i + 1} {key} is {sprint.get(key)!r}")
        _parse_time(sprint.get("started_at"), f"sprint {i + 1} started_at")
        if sprint["status"] != RUNNING:
            _parse_time(sprint.get("hit_at"), f"sprint {i + 1} hit_at")
            if not _is_number(sprint.get("hit_equity")):
                raise LedgerUnreadable(f"sprint {i + 1} hit_equity is {sprint.get('hit_equity')!r}")
        if i < len(sprints) - 1:
            if sprint["status"] == RUNNING:
                raise LedgerUnreadable(f"sprint {i + 1} is running but is not the last")
            _parse_time(sprint.get("closed_at"), f"sprint {i + 1} closed_at")
    return doc


def read_ledger(portfolio_id: str) -> Optional[dict]:
    """The desk's mission ledger, None when there is none yet.

    Raises LedgerUnreadable for a file that exists but cannot be trusted.
    """
    path = ledger_path(portfolio_id)
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise LedgerUnreadable(f"{path.name} could not be read: {e}") from e
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
        raise LedgerUnreadable(f"{path.name} is not valid JSON: {e}") from e
    return _check_ledger(doc)


def _write_ledger(portfolio_id: str, ledger: dict) -> None:
    """Atomic replace. The caller holds portfolio_lock."""
    _check_ledger(ledger)
    path = ledger_path(portfolio_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(ledger, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


# ─── Pure sprint arithmetic ──────────────────────────────────────────────────

def _stamp(moment: datetime) -> str:
    return moment.replace(tzinfo=None, microsecond=0).isoformat()


def new_sprint(n: int, started_at: datetime, start_equity: float,
               settings: MissionSettings) -> dict:
    start = round(float(start_equity), 2)
    return {
        "n": n,
        "started_at": _stamp(started_at),
        "start_equity": start,
        "target_equity": round(start * (1 + settings.target_pct / 100.0), 2),
        "floor_equity": round(start * (1 - settings.floor_pct / 100.0), 2),
        "status": RUNNING,
        "hit_at": None,
        "hit_equity": None,
        "hit_source": None,
        "closed_at": None,
    }


def seed_sprint(config: dict, settings: MissionSettings, now: datetime) -> dict:
    """Sprint 1: the desk's starting capital, from the day it was created."""
    try:
        born = datetime.fromisoformat(str(config.get("created_at"))).replace(tzinfo=None)
    except (TypeError, ValueError):
        born = now
    return new_sprint(1, born, float(config["starting_capital"]), settings)


def new_ledger(portfolio_id: str, first_sprint: dict) -> dict:
    return {"version": LEDGER_VERSION, "portfolio_id": portfolio_id, "sprints": [first_sprint]}


@dataclass(frozen=True)
class Equity:
    """Live equity for a mission decision. ``ok`` False means: make no transition."""
    value: Optional[float]
    ok: bool
    reason: str = ""


def live_equity(state) -> Equity:
    """The desk's equity at this Analyze, trusted only when every holding is priced."""
    try:
        value = float(state.total_equity)
    except (TypeError, ValueError):
        return Equity(None, False, "equity is not a number")
    if not math.isfinite(value) or value <= 0:
        return Equity(None, False, f"equity is {value}")
    positions = state.positions
    if positions is not None and not positions.empty:
        priced = set((state.price_cache or {}).keys())
        missing = sorted(str(t) for t in positions["ticker"].tolist() if t not in priced)
        if missing:
            return Equity(value, False, "no live price for " + ", ".join(missing[:5]))
    return Equity(value, True)


def stored_equity(state) -> Equity:
    """Equity at the desk's last saved marks (no price fetch). For display only."""
    try:
        value = float(state.total_equity)
    except (TypeError, ValueError):
        return Equity(None, False, "equity is not a number")
    if not math.isfinite(value) or value <= 0:
        return Equity(None, False, f"equity is {value}")
    return Equity(value, True)


def _session_close(day: date) -> datetime:
    from session_pnl import close_time
    return datetime.combine(day, close_time(day))


def _snapshot_rows(snapshots: Optional[pd.DataFrame]) -> list[tuple[date, float]]:
    """(session date, total_equity) per readable row, oldest first."""
    if snapshots is None or snapshots.empty or "date" not in snapshots.columns:
        return []
    rows: dict[date, float] = {}
    for raw_day, raw_equity in zip(snapshots["date"], snapshots.get("total_equity", [])):
        try:
            day = datetime.fromisoformat(str(raw_day).strip()[:10]).date()
            equity = float(raw_equity)
        except (TypeError, ValueError):
            continue
        if math.isfinite(equity) and equity > 0:
            rows[day] = equity
    return sorted(rows.items())


def _capital_moves(transactions: Optional[pd.DataFrame], after: datetime,
                   upto: datetime) -> float:
    """Net money deposited (minus withdrawn) in (after, upto]."""
    if transactions is None or transactions.empty or "action" not in transactions.columns:
        return 0.0
    from session_pnl import fill_time
    net = 0.0
    for action, when, total in zip(transactions["action"], transactions["date"],
                                   transactions["total_value"]):
        kind = str(action).strip().upper()
        if kind not in _DEPOSIT and kind not in _WITHDRAW:
            continue
        moment = fill_time(when)
        if not (after < moment <= upto):
            continue
        try:
            amount = abs(float(total))
        except (TypeError, ValueError):
            continue
        net += amount if kind in _DEPOSIT else -amount
    return net


def sessions_in(snapshots, started_at: datetime, end: datetime) -> int:
    """Trading sessions (one daily row each) that closed after the start, up to ``end``'s day."""
    return sum(
        1 for day, _ in _snapshot_rows(snapshots)
        if _session_close(day) > started_at and day <= end.date()
    )


def find_hit(sprint: dict, *, live: Equity, snapshots, transactions,
             now: datetime) -> Optional[dict]:
    """The first target or floor crossing of a running sprint, or None.

    Rows of sessions that closed after the sprint began and before today are checked
    oldest first; then the live equity. Money moved in or out since the start is
    taken off before comparing.
    """
    started = _parse_time(sprint["started_at"], "started_at")
    target = float(sprint["target_equity"])
    floor = float(sprint["floor_equity"])
    for day, equity in _snapshot_rows(snapshots):
        closed = _session_close(day)
        if closed <= started or day >= now.date():
            continue
        adjusted = equity - _capital_moves(transactions, started, closed)
        status = WON if adjusted >= target else FAILED if adjusted <= floor else None
        if status:
            return {"status": status, "hit_at": _stamp(closed),
                    "hit_equity": round(equity, 2), "hit_source": "daily_close"}
    if live.ok and live.value is not None:
        adjusted = live.value - _capital_moves(transactions, started, now)
        status = WON if adjusted >= target else FAILED if adjusted <= floor else None
        if status:
            return {"status": status, "hit_at": _stamp(now),
                    "hit_equity": round(live.value, 2), "hit_source": "live"}
    return None


@dataclass
class Evaluation:
    ledger: dict
    transitions: list


def evaluate(ledger: dict, *, settings: MissionSettings, live: Equity, snapshots,
             transactions, num_positions: int, now: datetime) -> Evaluation:
    """What this Analyze changes. Pure: returns a new ledger, writes nothing.

    No transition at all when live equity is unknown or degraded.
    """
    doc = json.loads(json.dumps(ledger))
    transitions: list[str] = []
    if not live.ok or live.value is None:
        return Evaluation(doc, transitions)
    current = doc["sprints"][-1]
    if current["status"] == RUNNING:
        hit = find_hit(current, live=live, snapshots=snapshots,
                       transactions=transactions, now=now)
        if hit:
            current.update(hit)
            transitions.append(f"sprint {current['n']} {hit['status']}")
    if (current["status"] == WON and settings.on_target == "rearm"
            and int(num_positions) == 0):
        current["closed_at"] = _stamp(now)
        doc["sprints"].append(new_sprint(current["n"] + 1, now, live.value, settings))
        transitions.append(f"sprint {current['n'] + 1} started")
    return Evaluation(doc, transitions)


# ─── View (what the API, the PM brief and validation read) ────────────────────

def _pct_of_way(start: float, target: float, equity: float) -> float:
    span = target - start
    return round((equity - start) / span * 100.0, 1) if span else 0.0


def _sprint_row(sprint: dict, snapshots, *, now: datetime) -> dict:
    started = _parse_time(sprint["started_at"], "started_at")
    end = (_parse_time(sprint["hit_at"], "hit_at") if sprint.get("hit_at") else now)
    row = dict(sprint)
    row["sessions"] = sessions_in(snapshots, started, end)
    row["days"] = max(0, (end.date() - started.date()).days)
    return row


def build_view(config: Optional[dict], ledger: Optional[dict], *, equity: Equity,
               snapshots=None, transactions=None, num_positions: int = 0,
               now: Optional[datetime] = None, error: Optional[str] = None) -> dict:
    """The mission as one JSON-ready dict. Pure.

    status: off | no_ledger | running | won | failed | unavailable
    """
    now = now or datetime.now()
    settings = settings_from_config(config)
    if settings is None:
        return {"enabled": False, "status": "off"}
    base = {
        "enabled": True,
        "settings": {"target_pct": settings.target_pct, "floor_pct": settings.floor_pct,
                     "on_target": settings.on_target, "on_floor": settings.on_floor},
        "equity": round(equity.value, 2) if equity.value is not None else None,
        "positions": int(num_positions),
        "can_restart": False,
        "awaiting_rearm": False,
    }
    if error is not None:
        return {**base, "status": "unavailable", "error": error, "current": None, "history": []}
    try:
        if ledger is None:
            preview = seed_sprint(config or {}, settings, now)
            return {**base, "status": "no_ledger", "current": _sprint_row(preview, snapshots, now=now),
                    "history": []}
        sprints = [_sprint_row(s, snapshots, now=now) for s in ledger["sprints"]]
    except (LedgerUnreadable, KeyError, TypeError, ValueError) as e:
        return {**base, "status": "unavailable", "error": str(e), "current": None, "history": []}
    current = sprints[-1]
    if equity.value is not None:
        moved = _capital_moves(transactions, _parse_time(current["started_at"], "started_at"), now)
        current["capital_moved"] = round(moved, 2)
        current["progress_pct"] = _pct_of_way(current["start_equity"], current["target_equity"],
                                              equity.value - moved)
    else:
        current["capital_moved"] = 0.0
        current["progress_pct"] = None
    status = current["status"]
    flat = int(num_positions) == 0
    return {
        **base,
        "status": status,
        "current": current,
        "history": sprints[:-1],
        "can_restart": status == FAILED or (status == WON and flat),
        "awaiting_rearm": status == WON and flat and settings.on_target == "rearm",
    }


def read_view(portfolio_id: str, *, load_state: Optional[Callable] = None,
              now: Optional[datetime] = None) -> dict:
    """GET: the mission view from the books as saved. Never writes, never raises."""
    if load_state is None:
        from portfolio_state import load_portfolio_state
        load_state = lambda pid: load_portfolio_state(fetch_prices=False, portfolio_id=pid)  # noqa: E731
    try:
        state = load_state(portfolio_id)
    except Exception as e:
        logger.error("mission %s: desk state unreadable, mission unavailable: %s", portfolio_id, e)
        return {"enabled": True, "status": "unavailable", "error": "the desk's books could not be read",
                "current": None, "history": [], "can_restart": False, "awaiting_rearm": False,
                "equity": None, "positions": 0}
    if settings_from_config(state.config) is None:
        return build_view(state.config, None, equity=Equity(None, False))
    error = None
    ledger = None
    try:
        ledger = read_ledger(portfolio_id)
    except LedgerUnreadable as e:
        logger.error("mission %s: %s", portfolio_id, e)
        error = str(e)
    return build_view(state.config, ledger, equity=stored_equity(state),
                      snapshots=state.snapshots, transactions=state.transactions,
                      num_positions=state.num_positions, now=now, error=error)


# ─── Writers ─────────────────────────────────────────────────────────────────

def observe_at_analyze(state, *, now: Optional[datetime] = None) -> dict:
    """Seed, detect and re-arm for this Analyze; write what it observed. Returns the view.

    Never raises: a corrupt ledger or a failed write returns an unavailable view.
    """
    settings = settings_from_config(state.config)
    if settings is None:
        return {"enabled": False, "status": "off"}
    now = now or datetime.now()
    pid = state.portfolio_id
    live = live_equity(state)
    if not live.ok:
        logger.warning("mission %s: live equity untrusted (%s), no transition this run",
                       pid, live.reason)
    view_kwargs = dict(equity=live, snapshots=state.snapshots, transactions=state.transactions,
                       num_positions=state.num_positions, now=now)
    try:
        from portfolio_lock import portfolio_lock
        with portfolio_lock(pid):
            try:
                ledger = read_ledger(pid)
            except LedgerUnreadable as e:
                logger.error("mission %s: %s; no transition, new buys refused this run", pid, e)
                return build_view(state.config, None, error=str(e), **view_kwargs)
            transitions = []
            if ledger is None:
                ledger = new_ledger(pid, seed_sprint(state.config, settings, now))
                transitions.append("sprint 1 seeded")
            result = evaluate(ledger, settings=settings, live=live, snapshots=state.snapshots,
                              transactions=state.transactions,
                              num_positions=state.num_positions, now=now)
            transitions += result.transitions
            if transitions:
                _write_ledger(pid, result.ledger)
                logger.info("mission %s: %s", pid, "; ".join(transitions))
                print(f"  [mission] {'; '.join(transitions)}")
            ledger = result.ledger
    except Exception as e:
        logger.error("mission %s: ledger not updated, mission unavailable this run: %s", pid, e)
        return build_view(state.config, None, error=f"the mission ledger could not be updated: {e}",
                          **view_kwargs)
    return build_view(state.config, ledger, **view_kwargs)


def restart(portfolio_id: str, *, load_state: Optional[Callable] = None,
            now: Optional[datetime] = None) -> dict:
    """Operator restart: a new sprint at current equity. Returns the new view.

    Allowed from a failed sprint, or from a won sprint once the book is flat (a
    manual re-arm). Raises MissionRefused otherwise.
    """
    from portfolio_lock import portfolio_lock
    if load_state is None:
        from portfolio_state import load_portfolio_state
        load_state = lambda pid, fetch: load_portfolio_state(fetch_prices=fetch, portfolio_id=pid)  # noqa: E731
    # Prices are fetched before the lock; the book is re-checked under it.
    state = load_state(portfolio_id, True)
    settings = settings_from_config(state.config)
    if settings is None:
        raise MissionRefused("This desk does not run a mission.")
    live = live_equity(state)
    if not live.ok or live.value is None:
        raise MissionRefused(f"Current equity is not known ({live.reason}). Try again after an Update.")
    now = now or datetime.now()
    with portfolio_lock(portfolio_id):
        try:
            ledger = read_ledger(portfolio_id)
        except LedgerUnreadable as e:
            raise MissionRefused(f"The mission ledger is unreadable: {e}") from e
        if ledger is None:
            raise MissionRefused("The mission has not started yet. Sprint 1 starts at the next Analyze.")
        current = ledger["sprints"][-1]
        if current["status"] == RUNNING:
            raise MissionRefused(f"Sprint {current['n']} is still running.")
        if current["status"] == WON and state.num_positions:
            raise MissionRefused(f"Sprint {current['n']} was won; sell every position before the next sprint.")
        fresh = load_state(portfolio_id, False)
        if (fresh.num_positions != state.num_positions
                or len(fresh.transactions) != len(state.transactions)):
            raise MissionRefused("The book changed while restarting. Try again.")
        doc = json.loads(json.dumps(ledger))
        doc["sprints"][-1]["closed_at"] = _stamp(now)
        doc["sprints"][-1]["closed_by"] = "operator"
        doc["sprints"].append(new_sprint(current["n"] + 1, now, live.value, settings))
        _write_ledger(portfolio_id, doc)
    logger.info("mission %s: operator restarted, sprint %d started at %.2f",
                portfolio_id, current["n"] + 1, live.value)
    return build_view(state.config, doc, equity=live, snapshots=state.snapshots,
                      transactions=state.transactions, num_positions=state.num_positions, now=now)


# ─── PM brief and validation ─────────────────────────────────────────────────

def _money(value) -> str:
    return f"${float(value):,.0f}"


def _day(stamp) -> str:
    return str(stamp or "")[:10]


def _history_line(history: list) -> str:
    parts = []
    for s in history:
        word = "won" if s["status"] == WON else "failed"
        sessions = s.get("sessions", 0)
        parts.append(f"{s['n']} {word} in {sessions} session{'s' if sessions != 1 else ''}")
    return "; ".join(parts)


def buy_halt_reason(view: Optional[dict]) -> Optional[str]:
    """Why validation must refuse every buy this run, or None when buys are allowed."""
    if not view or not view.get("enabled"):
        return None
    status = view.get("status")
    current = view.get("current") or {}
    if status == WON:
        return f"mission sprint {current.get('n')} won; the desk sells everything and buys nothing"
    if status == FAILED:
        return f"mission sprint {current.get('n')} failed at its floor; no buys until the operator restarts it"
    if status == "unavailable":
        return "mission status could not be read this run"
    return None


def prompt_block(view: Optional[dict]) -> str:
    """The MISSION block for the PM brief; empty when the switch is off."""
    if not view or not view.get("enabled"):
        return ""
    status = view.get("status")
    if status == "unavailable" or not view.get("current"):
        return ("\nMISSION:\n- The mission status could not be read this run. New buys are "
                "rejected by validation this run. You may still sell.\n")
    s = view["current"]
    settings = view.get("settings") or {}
    sessions = s.get("sessions", 0)
    lines = [
        "\nMISSION (system-tracked; this desk runs in return-target sprints):",
        f"- Sprint {s['n']}, started {_day(s['started_at'])} "
        f"({sessions} session{'s' if sessions != 1 else ''} elapsed).",
        f"- Start equity {_money(s['start_equity'])}, target {_money(s['target_equity'])} "
        f"(+{settings.get('target_pct', DEFAULT_TARGET_PCT):g}%), floor {_money(s['floor_equity'])} "
        f"(-{settings.get('floor_pct', DEFAULT_FLOOR_PCT):g}%).",
    ]
    if view.get("equity") is not None and s.get("progress_pct") is not None:
        lines.append(f"- Equity now {_money(view['equity'])}: {s['progress_pct']:g}% of the way "
                     f"from start to target.")
    if s.get("capital_moved"):
        lines.append(f"- {_money(abs(s['capital_moved']))} was "
                     f"{'deposited' if s['capital_moved'] > 0 else 'withdrawn'} during this sprint "
                     f"and does not count toward the target or floor.")
    history = view.get("history") or []
    lines.append(f"- Past sprints: {_history_line(history)}." if history else "- Past sprints: none.")
    if status == WON:
        after = ("The next sprint starts automatically at the first Analyze after the book is flat."
                 if settings.get("on_target") == "rearm"
                 else "The mission then waits for the operator to restart it.")
        lines += [
            f"- Sprint {s['n']} WON on {_day(s['hit_at'])} at {_money(s['hit_equity'])}.",
            "MISSION DIRECTIVE: The sprint target is reached. Sell every position in full "
            "(shares = the full held quantity) and propose no buys: return an empty "
            f"allocation_plan []. Validation rejects every buy. {after}",
        ]
    elif status == FAILED:
        lines += [
            f"- Sprint {s['n']} FAILED on {_day(s['hit_at'])} at {_money(s['hit_equity'])}; "
            "the mission is stopped.",
            "MISSION DIRECTIVE: Sell every position in full (shares = the full held quantity) "
            "and propose no buys: return an empty allocation_plan []. Validation rejects every "
            "buy until the operator restarts the mission.",
        ]
    return "\n".join(lines) + "\n"


def close_out_sells(view: Optional[dict], sells: Optional[list], positions) -> list:
    """While a sprint is won or failed, every holding gets a full sell.

    The PM's own full sells are kept as they are. A holding the PM left alone, or
    only trimmed, gets one full sell in place of the trim. Added rows get fresh
    proposal IDs and are validated like any PM sell.
    """
    sells = list(sells or [])
    if not view or view.get("status") not in (WON, FAILED):
        return sells
    if positions is None or positions.empty:
        return sells
    n = (view.get("current") or {}).get("n")
    why = ("target reached" if view["status"] == WON else "floor reached, mission stopped")
    by_ticker: dict[str, int] = {}
    for sell in sells:
        if isinstance(sell, dict):
            ticker = str(sell.get("ticker", "")).strip().upper()
            try:
                by_ticker[ticker] = by_ticker.get(ticker, 0) + int(float(sell.get("shares", 0)))
            except (TypeError, ValueError):
                continue
    out = list(sells)
    for _, pos in positions.iterrows():
        ticker = str(pos["ticker"]).strip().upper()
        try:
            held = int(float(pos["shares"]))
            price = float(pos.get("current_price") or 0)
        except (TypeError, ValueError):
            logger.error("mission close-out: %s has unreadable shares or price", ticker)
            continue
        if held < 1 or by_ticker.get(ticker, 0) >= held:
            continue
        out = [s for s in out if not (isinstance(s, dict)
                                      and str(s.get("ticker", "")).strip().upper() == ticker)]
        out.append({
            "ticker": ticker,
            "shares": held,
            "price": price,
            "reasoning": f"Mission close-out: sprint {n} {why}. Selling the full position.",
            # A sell the system adds, not the PM's: labelled as such in Trade Review.
            "exit_reason": "sprint_close_out",
            "_proposal_id": uuid.uuid4().hex,
            "_mission_close_out": True,
        })
        logger.info("mission close-out sell added for %s (%d shares)", ticker, held)
    return out
