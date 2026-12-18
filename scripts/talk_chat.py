"""Talk First chats: store, spend ceiling, turns and the plan draft.

A chat is ``<data>/portfolios/{pid}/talk/{chat_id}.jsonl``, append-only. Its
first record freezes the desk context (talk_context) for the whole chat, so
the cached prefix stays stable and history only grows. Nothing here writes
books, config, journal, mission ledger or ScoreStore: only files under
``talk/`` change.

Spend: each assistant record stores ``cost_usd``, worked out from the
response's per-attempt usage at the serving model's prices. Before every
model call the next call is estimated and admitted against
TALK_COST_CEILING_USD; ordinary turns must leave room for one Make a plan
call (Review Focus 4).
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import talk_plan
import talk_transport as tt

log = logging.getLogger(__name__)

TALK_COST_CEILING_USD = 3.00
ESTIMATE_OUTPUT_TOKENS = 8_000
PROGRESS_EVERY_S = 0.5

# USD per million tokens: (uncached input, 5-minute cache write, cache read, output).
# Keyed by the model that ran the attempt, so a fallback is priced as itself.
PRICES = {
    "claude-opus-5-5": (4.00, 5.00, 0.20, 20.00),
    "claude-opus-5": (5.00, 6.25, 0.50, 25.00),
    "claude-opus-4-8": (5.00, 6.25, 0.50, 25.00),
}
# An unknown serving model is priced at the most expensive known rates.
_UNKNOWN_PRICE = tuple(max(p[i] for p in PRICES.values()) for i in range(4))

MAKE_PLAN_TEXT = (
    "Make the plan for the next Analyze from this conversation. Limits are things the run must or "
    "must not do; goals are things to attempt. Name tickers where an item is about specific stocks."
)


def _plan_draft_schema() -> dict:
    from pm_contract import obj, string
    item = obj({"text": string(talk_plan.MAX_ITEM_CHARS),
                "tickers": {"type": "array", "items": string(10)}})
    return obj({"limits": {"type": "array", "items": item},
                "goals": {"type": "array", "items": item},
                "notes": string(talk_plan.MAX_NOTES_CHARS)})


PLAN_DRAFT_SCHEMA = _plan_draft_schema()


class ChatNotFound(LookupError):
    pass


class TalkBusy(RuntimeError):
    pass


class CeilingReached(RuntimeError):
    def __init__(self, spent_usd: float, ceiling_usd: float, message: str):
        super().__init__(message)
        self.spent_usd = spent_usd
        self.ceiling_usd = ceiling_usd


class NoClient(RuntimeError):
    pass


class PlanDraftInvalid(ValueError):
    pass


# ─── Store ───────────────────────────────────────────────────────────────────

def _check_chat_id(chat_id: str) -> str:
    chat_id = str(chat_id or "")
    if len(chat_id) != 32 or any(c not in "0123456789abcdef" for c in chat_id):
        raise ChatNotFound(f"not a chat id: {chat_id!r}")
    return chat_id


def chat_path(pid: str, chat_id: str) -> Path:
    return talk_plan.talk_dir(pid) / f"{_check_chat_id(chat_id)}.jsonl"


def progress_path(pid: str, chat_id: str) -> Path:
    return talk_plan.talk_dir(pid) / f"{_check_chat_id(chat_id)}.progress.json"


def _lock_path(pid: str, chat_id: str) -> Path:
    return talk_plan.talk_dir(pid) / f"{_check_chat_id(chat_id)}.lock"


@contextmanager
def _chat_lock(pid: str, chat_id: str):
    path = _lock_path(pid, chat_id)
    with path.open("a") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TalkBusy("The PM is still answering the last message.") from None
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _is_busy(pid: str, chat_id: str) -> bool:
    path = _lock_path(pid, chat_id)
    if not path.exists():
        return False
    with path.open("a") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False


def _append(pid: str, chat_id: str, record: dict) -> None:
    with chat_path(pid, chat_id).open("a") as fh:
        fh.write(json.dumps(record, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _records(pid: str, chat_id: str) -> list[dict]:
    path = chat_path(pid, chat_id)
    if not path.exists():
        raise ChatNotFound(f"no chat {chat_id} on {pid}")
    out = []
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            log.error("talk chat %s/%s line %d unreadable, skipped: %s", pid, chat_id, n, exc)
    if not out or out[0].get("type") != "context":
        raise ChatNotFound(f"chat {chat_id} on {pid} has no context record")
    return out


def _write_progress(pid: str, chat_id: str, doc: dict) -> None:
    path = progress_path(pid, chat_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc))
    os.replace(tmp, path)


def read_progress(pid: str, chat_id: str) -> dict:
    path = progress_path(pid, chat_id)
    if not path.exists():
        return {"status": "idle"}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        log.error("talk progress %s/%s unreadable: %s", pid, chat_id, exc)
        return {"status": "idle"}


def _now(now: Optional[datetime] = None) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


# ─── Cost ────────────────────────────────────────────────────────────────────

def _price(model: Optional[str]) -> tuple:
    return PRICES.get(str(model or ""), _UNKNOWN_PRICE)


def call_cost_usd(usage: Optional[dict], model: str) -> float:
    """One call's cost: every attempt in ``usage.iterations`` (else the
    top-level usage) at the prices of the model that ran it."""
    usage = usage or {}
    attempts = tt.attempts({"usage": usage, "model": model}, model)
    total = 0.0
    for a in attempts:
        p_in, p_write, p_read, p_out = _price(a.get("model"))
        total += (int(a.get("input_tokens") or 0) * p_in
                  + int(a.get("cache_creation_input_tokens") or 0) * p_write
                  + int(a.get("cache_read_input_tokens") or 0) * p_read
                  + int(a.get("output_tokens") or 0) * p_out) / 1_000_000
    return round(total, 6)


def spent_usd(records: list[dict]) -> float:
    return round(sum(float(r.get("cost_usd") or 0) for r in records if r.get("type") == "assistant"), 6)


def estimate_turn_usd(counted_input: int, cached_prefix: int) -> float:
    """A conservative estimate of the next call at the chat model's prices: the
    new tokens written to the cache, the prefix read from it, and 8,000 output
    tokens (thinking included)."""
    p_in, p_write, p_read, p_out = _price(tt.TALK_MODEL)
    cached = max(0, min(int(cached_prefix), int(counted_input)))
    fresh = max(0, int(counted_input) - cached)
    return (fresh * p_write + cached * p_read + ESTIMATE_OUTPUT_TOKENS * p_out) / 1_000_000


def admit(spent: float, estimate: float, *, kind: str) -> None:
    """Refuse a call that could take the chat over its ceiling. Ordinary turns
    must leave room for one Make a plan call after them."""
    need = estimate if kind == "make_plan" else 2 * estimate
    if spent + need <= TALK_COST_CEILING_USD:
        return
    if kind == "make_plan":
        msg = (f"This chat has cost ${spent:.2f} of its ${TALK_COST_CEILING_USD:.2f} limit, "
               "and making the plan could go over it. Start a new chat to continue.")
    else:
        msg = (f"This chat has cost ${spent:.2f} of its ${TALK_COST_CEILING_USD:.2f} limit. "
               "The rest is kept for Make a plan; start a new chat to keep talking.")
    raise CeilingReached(spent, TALK_COST_CEILING_USD, msg)


def _cached_prefix(records: list[dict]) -> int:
    """Input tokens of the last call: on the next turn they are a cache read."""
    for r in reversed(records):
        if r.get("type") == "assistant":
            attempts = tt.attempts({"usage": r.get("usage") or {}}, tt.TALK_MODEL)
            last = attempts[-1] if attempts else {}
            return sum(int(last.get(k) or 0) for k in
                       ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return 0


# ─── Messages ────────────────────────────────────────────────────────────────

def _user_text(record: dict) -> str:
    return str(record.get("text") or "")


def build_messages(records: list[dict], next_user_text: str) -> list[dict]:
    """The history as the API takes it, then the new user turn with a cache
    breakpoint. A user record whose answer has no content (a refusal before any
    output, or a failed call) is dropped with its answer so roles alternate."""
    msgs: list[dict] = []
    pending: Optional[dict] = None
    for r in records:
        kind = r.get("type")
        if kind == "user":
            pending = r
        elif kind == "assistant" and pending is not None:
            content = tt.echo_content(list(r.get("content") or []))
            if content:
                msgs.append({"role": "user", "content": [{"type": "text", "text": _user_text(pending)}]})
                msgs.append({"role": "assistant", "content": content})
            pending = None
    msgs.append({"role": "user", "content": [
        {"type": "text", "text": next_user_text, "cache_control": {"type": "ephemeral"}}]})
    return msgs


# ─── Chats ───────────────────────────────────────────────────────────────────

def start_chat(pid: str, *, now: Optional[datetime] = None,
               load_state: Optional[Callable] = None) -> dict:
    """Open a chat on a desk in rotation, freezing its context."""
    talk_plan._require_in_rotation(pid)
    import talk_context
    ctx = talk_context.build_context(pid, now=now, load_state=load_state)
    chat_id = uuid.uuid4().hex
    talk_plan.talk_dir(pid).mkdir(parents=True, exist_ok=True)
    _append(pid, chat_id, {"type": "context", "as_of": ctx.as_of, "system_text": ctx.system_text,
                           "facts": ctx.facts, "sections": list(ctx.sections),
                           "model": tt.TALK_MODEL, "at": _now(now)})
    return {"chat_id": chat_id, "as_of": ctx.as_of, "ceiling_usd": TALK_COST_CEILING_USD, "spent_usd": 0.0}


def read_chat(pid: str, chat_id: str) -> dict:
    records = _records(pid, chat_id)
    ctx = records[0]
    shown = [{k: v for k, v in r.items() if k not in ("system_text", "facts")} for r in records]
    return {"chat_id": chat_id, "as_of": ctx.get("as_of"), "sections": ctx.get("sections") or [],
            "records": shown, "spent_usd": spent_usd(records),
            "ceiling_usd": TALK_COST_CEILING_USD, "busy": _is_busy(pid, chat_id)}


def _client(client):
    if client is not None:
        return client
    from ai_review import get_ai_client
    found = get_ai_client()
    if found is None:
        raise NoClient("No Anthropic key is set on this server.")
    return found


def _turn(pid: str, chat_id: str, text: str, *, kind: str, client,
          output_format: Optional[dict] = None, now: Optional[datetime] = None) -> dict:
    """One model call under the chat's lock. Returns the assistant record."""
    if not chat_path(pid, chat_id).exists():
        raise ChatNotFound(f"no chat {chat_id} on {pid}")
    with _chat_lock(pid, chat_id):
        records = _records(pid, chat_id)
        client = _client(client)
        request = tt.build_request(system_text=records[0]["system_text"],
                                   messages=build_messages(records, text), output_format=output_format)
        counted = tt.count_input_tokens(client, request)
        admit(spent_usd(records), estimate_turn_usd(counted, _cached_prefix(records)), kind=kind)
        _append(pid, chat_id, {"type": "user", "kind": kind, "text": text, "at": _now(now)})
        started = _now(now)
        state = {"status": "running", "thinking": "", "started_at": started}
        last_write = [0.0]
        _write_progress(pid, chat_id, state)

        def on_thinking(chunk: str) -> None:
            state["thinking"] += chunk
            if time.monotonic() - last_write[0] >= PROGRESS_EVERY_S:
                last_write[0] = time.monotonic()
                try:
                    _write_progress(pid, chat_id, state)
                except OSError as exc:
                    log.warning("talk progress %s/%s not written: %s", pid, chat_id, exc)

        try:
            response = tt.stream_message(client, request, on_thinking=on_thinking)
        except Exception as exc:
            log.error("talk turn %s/%s failed: %s", pid, chat_id, exc)
            _append(pid, chat_id, {"type": "error", "kind": kind, "text": str(exc), "at": _now()})
            raise
        finally:
            _write_progress(pid, chat_id, {"status": "idle", "thinking": "", "started_at": started})
        content = list(response.get("content") or [])
        served = tt.served_by(response, tt.TALK_MODEL)
        usage = response.get("usage") or {}
        record = {"type": "assistant", "kind": kind, "content": content,
                  "text": tt.text_of(content), "thinking_summary": tt.thinking_of(content),
                  "stop_reason": response.get("stop_reason"), "stop_details": response.get("stop_details"),
                  "model": served["model"], "fell_back": served["fell_back"], "usage": usage,
                  "cost_usd": call_cost_usd(usage, tt.TALK_MODEL), "at": _now()}
        _append(pid, chat_id, record)
        return record


def send_turn(pid: str, chat_id: str, text: str, *, client=None) -> dict:
    """Greg's message and the PM's answer. A refusal is recorded, not raised."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("an empty message")
    return _turn(pid, chat_id, text, kind="message", client=client)


def draft_plan(pid: str, chat_id: str, *, client=None) -> dict:
    """Ask the PM for the plan as structured output, validate it and record it."""
    from pm_contract import provider_schema
    fmt = {"type": "json_schema", "schema": provider_schema(PLAN_DRAFT_SCHEMA)}
    record = _turn(pid, chat_id, MAKE_PLAN_TEXT, kind="make_plan", client=client, output_format=fmt)
    if record["stop_reason"] == "refusal":
        raise PlanDraftInvalid("The PM declined to write the plan.")
    if record["stop_reason"] != "end_turn":
        raise PlanDraftInvalid(f"The plan was cut off ({record['stop_reason']}).")
    try:
        draft = talk_plan.validate_items(json.loads(record["text"]))
    except (ValueError, TypeError) as exc:
        raise PlanDraftInvalid(f"The PM's plan could not be used: {exc}") from exc
    out = {"type": "plan_draft", "draft_id": uuid.uuid4().hex, "draft": draft,
           "model": record["model"], "at": _now()}
    _append(pid, chat_id, out)
    return out


def approval_context(pid: str, chat_id: str, draft_id: Optional[str], items: dict) -> dict:
    """``talk_plan.approve`` keyword arguments for a plan approved from a chat:
    the chat's as-of time and facts, the drafting model, and whether Greg
    edited the draft."""
    records = _records(pid, chat_id)
    ctx = records[0]
    kwargs = {"chat_id": chat_id, "as_of": ctx.get("as_of"), "chat_facts": ctx.get("facts") or {},
              "model": None, "edited_from_draft": False}
    if draft_id:
        draft = next((r for r in records if r.get("type") == "plan_draft" and r.get("draft_id") == draft_id), None)
        if draft is None:
            raise ChatNotFound(f"no plan draft {draft_id} in chat {chat_id}")
        kwargs["model"] = draft.get("model")
        kwargs["edited_from_draft"] = talk_plan.validate_items(items) != draft.get("draft")
    return kwargs
