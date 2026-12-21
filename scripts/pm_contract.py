"""Anthropic PM transport and complete-proposal boundary. No trading authority."""
from __future__ import annotations

import contextvars
import copy
import hashlib
import json
import math
import queue
import threading
import time
from datetime import datetime, timezone

from jsonschema import Draft202012Validator

from exit_reasons import PM_EXIT_REASONS

PRIMARY_TOKENS = 48_000
RECOVERY_TOKENS = 64_000
# INPUT_LIMIT and the section ceilings in call_plan are admission gates, not a
# cost control. Breaching one fails the whole PM run into mechanical fallback
# (sells only, no buys), so they must sit well above the largest real brief.
# 2026-12-01 server measurement, 30 days: largest whole prompt 46.9K tokens and
# largest candidates section 28.7K (quiet-strength), before the opt-in
# price_facts_prompt and candidate_tail_prompt (up to 250 compact lines) add
# to them. An extra 20K input tokens costs about $0.10 a call, so roominess
# here is cheap; a failed run is not. Output budgets are unchanged.
#
# 2026-12-04 miss: the Dec 1 change raised INPUT_LIMIT and the candidates
# ceiling but left book_risk at 10,000 tokens, and price facts also land in the
# book (typed_facts + fact_provenance on every held line, about 580 chars).
# MAX, 38 holdings, measured 13,242 tokens (about 348 per holding including
# its share of the sector, Layer-1 sell, stale and freshness blocks), so its
# Analyze fell to mechanical fallback with no PM ("book_risk 13242 > 10000").
# book_risk is now 32,000: that is 92 holdings at the measured 348, or 74 at
# 435 (a line 25% fatter), against MAX at 38 and every finite max_positions
# in the desk configs at 14 or fewer. Desks with max_positions null (MAX,
# MAX2, MAX Fork) are unbounded by config; 32,000 is about 2.4x MAX's book
# today. Price facts and the candidate tail render into the candidates
# section only (the PRICE KEY line, the tail lines), so market and memory,
# which hold regime/macro text and journal/history text, are unchanged.
# INPUT_LIMIT was also raised 96K -> 128K: the worst plausible brief with both
# opt-ins on is about 80 holdings (~28K) + top 50 and the 250-line tail
# (~59K) + market (9.5K recorded) + memory (8.6K recorded) + rules and DNA
# (~8K), roughly 114K, which the old 96K would have rejected. 128K plus the
# 64K recovery output budget is 192K, inside a 200K context window.
INPUT_LIMIT = 128_000
INPUT_TARGET = 24_000
PRIMARY_SECONDS = 900
RECOVERY_SECONDS = 1200
SCHEMA_VERSION = "pm-plan-v1"
# Recorded instead of SCHEMA_VERSION for runs that were given an OPERATOR PLAN
# (Talk First): the same core contract plus a required plan_response.
PLAN_SCHEMA_VERSION = "pm-plan-v1+operator-plan-v1"


def obj(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def string(limit):
    return {"type": "string", "maxLength": limit}


CITATION = obj({"field": string(120), "value": {"type": ["string", "number", "boolean", "null"]},
                "kind": string(60), "semantic": string(60)})
ACTION = {"ticker": string(20), "shares": {"type": "integer", "minimum": 1},
          "price": {"type": "number", "exclusiveMinimum": 0}, "reasoning": string(1200)}
# A sell or trim also says why, from a fixed list (exit_reasons.py). The schema
# the provider sees requires it; parse_plan below accepts a sell without one, so
# a model that ignores the schema costs the operator a label, not the plan.
SELL_ACTION = {"ticker": ACTION["ticker"], "shares": ACTION["shares"],
               "price": ACTION["price"],
               "exit_reason": {"enum": list(PM_EXIT_REASONS)},
               "reasoning": ACTION["reasoning"]}
LOCAL_SCHEMA = obj({
    "allocation_plan": {"type": "array", "items": obj({**ACTION,
        "stop_loss": {"type": "number", "exclusiveMinimum": 0},
        "take_profit": {"type": "number", "exclusiveMinimum": 0},
        "mandate_fit": obj({"dna_quote": string(600),
            "citations": {"type": "array", "minItems": 1, "items": CITATION},
            "reasoning": string(1000)})})},
    "sells": {"type": "array", "items": obj(SELL_ACTION)},
    "portfolio_thesis": string(1400),
    "decision_notes": {"type": "array", "maxItems": 12, "items": obj({
        "subject": string(100), "hypothesis": string(500),
        "watch_condition": string(300), "invalidation": string(300)})},
})


def _core_schema():
    """LOCAL_SCHEMA with `exit_reason` optional and unchecked on sells.

    Anthropic's structured output enforces the reason, but the plan must still
    parse when it is missing or off the list (an older run, a model that ignored
    the schema): the sell is kept and the reason is recorded as absent by
    ai_allocator._validate_ai_sells.
    """
    schema = copy.deepcopy(LOCAL_SCHEMA)
    sells = schema["properties"]["sells"]["items"]
    sells["properties"]["exit_reason"] = {}
    sells["required"] = [k for k in sells["required"] if k != "exit_reason"]
    return schema


CORE_SCHEMA = _core_schema()


# The PM's answer to an OPERATOR PLAN (Talk First). Items are the plan's
# limits (L1, L2...) and goals (G1, G2...) by number. Prose only: it never
# authorizes or blocks a trade. Missing or invalid, it is dropped and recorded,
# like portfolio_thesis, and the action plan is kept.
PLAN_RESPONSE = obj({
    "limits": {"type": "array", "items": obj({
        "item": {"type": "integer", "minimum": 1},
        "status": {"enum": ["followed", "not_followed"]},
        "why": string(600)})},
    "goals": {"type": "array", "items": obj({
        "item": {"type": "integer", "minimum": 1},
        "status": {"enum": ["done", "partly_done", "not_done", "not_done_mode"]},
        "why": string(600)})},
    "departures": {"type": "array", "items": obj({
        "plan_said": string(400), "proposed": string(400), "because": string(600)})},
})


def schema_for(plan_given: bool) -> dict:
    """The local contract: today's, or today's plus a required plan_response."""
    if not plan_given:
        return LOCAL_SCHEMA
    return obj({**LOCAL_SCHEMA["properties"], "plan_response": PLAN_RESPONSE})


def provider_schema(value):
    """Keep application constraints local; Anthropic supports a subset."""
    if isinstance(value, list):
        return [provider_schema(v) for v in value]
    if not isinstance(value, dict):
        return value
    return {k: provider_schema(v) for k, v in value.items()
            if k not in {"maxLength", "maxItems", "minimum", "exclusiveMinimum"}}


def parse_plan(text, cleanup_applied=None, plan_given=False):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    def invalid(value):
        raise ValueError(f"Non-finite JSON value: {value}")
    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            invalid(value)
        return number
    data = json.loads(text, object_pairs_hook=pairs, parse_constant=invalid, parse_float=finite_float)

    # Thesis and decision notes are non-authoritative prose. A formatting or
    # size violation there must not discard an otherwise complete action plan
    # and replace it with mechanical fallback. Validate the executable core
    # against safe empty narrative values, then admit each narrative field only
    # when it satisfies its own local contract. The provider's structured-output
    # subset cannot enforce maxLength/maxItems, so these checks remain local.
    missing = object()
    # Only a run that was given an OPERATOR PLAN may carry plan_response. It is
    # taken out before the core validation and admitted on its own, so a bad
    # one never costs the trades. Without a plan the key is an unknown field
    # and fails the core schema exactly as before.
    raw_plan_response = data.pop("plan_response", missing) if plan_given else missing
    raw_thesis = data.get("portfolio_thesis", missing)
    raw_notes = data.get("decision_notes", missing)
    data["portfolio_thesis"] = ""
    data["decision_notes"] = []
    Draft202012Validator(CORE_SCHEMA).validate(data)

    def drop(field, reason):
        if cleanup_applied is not None:
            cleanup_applied.append(f"dropped_{field}: {reason}")

    def schema_reason(field, error):
        path = ".".join(str(part) for part in error.absolute_path) or field
        return f"schema {error.validator} violation at {path}"

    thesis_schema = LOCAL_SCHEMA["properties"]["portfolio_thesis"]
    if raw_thesis is missing:
        drop("portfolio_thesis", "missing")
    else:
        thesis_errors = list(Draft202012Validator(thesis_schema).iter_errors(raw_thesis))
        if thesis_errors:
            field = "portfolio_thesis"
            drop(field, schema_reason(field, thesis_errors[0]))
        elif len(raw_thesis.split()) > 150:
            drop("portfolio_thesis", "exceeds 150 words")
        else:
            data["portfolio_thesis"] = raw_thesis

    notes_schema = LOCAL_SCHEMA["properties"]["decision_notes"]
    if raw_notes is missing:
        drop("decision_notes", "missing")
    else:
        note_errors = list(Draft202012Validator(notes_schema).iter_errors(raw_notes))
        if note_errors:
            field = "decision_notes"
            drop(field, schema_reason(field, note_errors[0]))
        elif sum(len(v.split()) for note in raw_notes for v in note.values()) > 400:
            drop("decision_notes", "exceeds 400 words")
        else:
            data["decision_notes"] = raw_notes

    if plan_given:
        data["plan_response"] = None
        if raw_plan_response is missing:
            drop("plan_response", "missing")
        else:
            response_errors = list(Draft202012Validator(PLAN_RESPONSE).iter_errors(raw_plan_response))
            if response_errors:
                drop("plan_response", schema_reason("plan_response", response_errors[0]))
            else:
                data["plan_response"] = raw_plan_response

    seen = set()
    for action in data["allocation_plan"] + data["sells"]:
        ticker = action["ticker"].strip().upper()
        if not ticker or ticker in seen:
            raise ValueError(f"Empty, duplicate or contradictory action: {ticker}")
        seen.add(ticker)
    return data


def bounded_call(fn, seconds):
    """Return by the deadline even if a transport is stuck. Late results are discarded.

    The worker has no proposal/ledger authority. Cancellation gates all progress.
    An interrupted request may still be billed remotely; never retry it here.
    """
    result = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    context = contextvars.copy_context()
    def work():
        try:
            result.put((True, context.run(fn, cancelled)))
        except BaseException as exc:
            result.put((False, exc))
    threading.Thread(target=work, daemon=True, name="pm-provider").start()
    try:
        ok, value = result.get(timeout=seconds)
    except queue.Empty:
        cancelled.set()
        raise TimeoutError("PM wall-clock deadline exceeded; remote usage unknown") from None
    if not ok:
        raise value
    return value


def call_plan(client, *, prompt, model, effort, on_thinking, on_output,
              on_attempt, recovery_allowed=lambda: True, sections=None,
              input_limit=INPUT_LIMIT, section_limits=None, plan_given=False):
    """At most two generation dispatches, only max_tokens permits recovery."""
    # with_options retains credentials without exposing them and disables hidden retries.
    client = client.with_options(max_retries=0)
    fmt = {"type": "json_schema", "schema": provider_schema(schema_for(plan_given))}
    request = {"model": model, "messages": [{"role": "user", "content": prompt}],
               "output_config": {"format": fmt}}
    if effort:
        request["thinking"] = {"type": "adaptive", "display": "summarized"}
        request["output_config"]["effort"] = effort
    count = bounded_call(lambda _: client.messages.count_tokens(
        **request, timeout=30), 35).input_tokens
    if not isinstance(input_limit, int) or input_limit < 1:
        raise ValueError("PM input token ceiling must be a positive integer")
    if not isinstance(count, int) or count < 1 or count > input_limit:
        raise ValueError(f"PM input admission failed: {count} tokens; ceiling {input_limit}")
    # Section limits are admission gates, never silent candidate/book truncation.
    # Like INPUT_LIMIT (see its comment) they are not a cost bound: breaching
    # one sends the run to mechanical fallback. They detect pathological prompt
    # composition without rejecting normal day-to-day variation in headlines,
    # history, or candidate density, including the opt-in candidate tail.
    limits = {"book_risk": (12800, 32000), "candidates": (12000, 64000),
              "market": (2000, 16000), "memory": (2000, 16000),
              # Talk First: 12 limits + 12 goals at 400 chars, 2000 chars of
              # notes and a baseline line per ticker stay far below 8,000.
              "operator_plan": (1000, 8000)}
    if section_limits:
        limits.update(section_limits)
    manifest = {}
    for name, section in (sections or {}).items():
        if name.startswith("_"):
            continue  # recorded for the trace, not an admission section
        target, limit = limits[name]
        section_count = bounded_call(lambda _, text=section: client.messages.count_tokens(
            model=model, messages=[{"role": "user", "content": text or "(empty)"}], timeout=30), 35).input_tokens
        manifest[name] = {"input_tokens": section_count, "target": target,
                          "ceiling": limit, "omitted": False, "truncated": False}
        if not isinstance(section_count, int) or section_count > limit:
            raise ValueError(f"PM section admission failed: {name} {section_count} > {limit}; no evidence omitted")
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    for attempt, ceiling, seconds in ((1, PRIMARY_TOKENS, PRIMARY_SECONDS),
                                      (2, RECOVERY_TOKENS, RECOVERY_SECONDS)):
        started = time.monotonic()
        metadata = dict(attempt=attempt, max_tokens=ceiling, effort=effort or "off",
                        schema_version=PLAN_SCHEMA_VERSION if plan_given else SCHEMA_VERSION,
                        prompt_sha256=digest,
                        counted_input_tokens=count, input_token_ceiling=input_limit,
                        section_budgets=manifest, started_at=datetime.now(timezone.utc).isoformat())
        def generate(cancelled):
            chars = 0
            with client.messages.stream(**request, max_tokens=ceiling, timeout=seconds) as stream:
                for event in stream:
                    if cancelled.is_set():
                        stream.close()
                        raise TimeoutError("Cancelled PM stream")
                    delta = getattr(event, "delta", None)
                    if getattr(delta, "type", "") == "thinking_delta":
                        on_thinking(getattr(delta, "thinking", "") or "")
                    elif getattr(delta, "type", "") == "text_delta":
                        chars += len(getattr(delta, "text", "") or "")
                        on_output(chars)
                return stream.get_final_message()
        try:
            response = bounded_call(generate, seconds)
        except Exception as exc:
            on_attempt({**metadata, "duration_ms": int((time.monotonic()-started)*1000),
                        "error": str(exc), "finish_reason": "transport_failure",
                        "raw_response": "", "response_char_count": 0,
                        "response_token_count": None, "usage": None})
            raise
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        usage = getattr(response, "usage", None)
        usage = usage.model_dump() if hasattr(usage, "model_dump") else vars(usage) if usage else {}
        on_attempt({**metadata, "duration_ms": int((time.monotonic()-started)*1000),
                    "finish_reason": response.stop_reason, "raw_response": text,
                    "response_char_count": len(text), "response_token_count": usage.get("output_tokens"),
                    "usage": usage, "request_id": getattr(response, "_request_id", None)})
        if response.stop_reason == "max_tokens":
            if attempt == 1 and recovery_allowed():
                continue
            raise ValueError("AI allocation truncated (stop_reason=max_tokens); no complete proposal")
        if response.stop_reason != "end_turn":
            raise ValueError(f"PM did not complete: {response.stop_reason}")
        parse_plan(text, plan_given=plan_given)
        return response
    raise AssertionError("unreachable")
