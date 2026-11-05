"""Anthropic PM transport and complete-proposal boundary. No trading authority."""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import math
import queue
import threading
import time
from datetime import datetime, timezone

from jsonschema import Draft202012Validator

PRIMARY_TOKENS = 48_000
RECOVERY_TOKENS = 64_000
INPUT_LIMIT = 64_000
INPUT_TARGET = 24_000
PRIMARY_SECONDS = 900
RECOVERY_SECONDS = 1200
SCHEMA_VERSION = "pm-plan-v1"


def obj(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def string(limit):
    return {"type": "string", "maxLength": limit}


CITATION = obj({"field": string(120), "value": {"type": ["string", "number", "boolean", "null"]},
                "kind": string(60), "semantic": string(60)})
ACTION = {"ticker": string(20), "shares": {"type": "integer", "minimum": 1},
          "price": {"type": "number", "exclusiveMinimum": 0}, "reasoning": string(1200)}
LOCAL_SCHEMA = obj({
    "allocation_plan": {"type": "array", "items": obj({**ACTION,
        "stop_loss": {"type": "number", "exclusiveMinimum": 0},
        "take_profit": {"type": "number", "exclusiveMinimum": 0},
        "mandate_fit": obj({"dna_quote": string(600),
            "citations": {"type": "array", "minItems": 1, "items": CITATION},
            "reasoning": string(1000)})})},
    "sells": {"type": "array", "items": obj(ACTION)},
    "portfolio_thesis": string(1400),
    "decision_notes": {"type": "array", "maxItems": 12, "items": obj({
        "subject": string(100), "hypothesis": string(500),
        "watch_condition": string(300), "invalidation": string(300)})},
})


def provider_schema(value):
    """Keep application constraints local; Anthropic supports a subset."""
    if isinstance(value, list):
        return [provider_schema(v) for v in value]
    if not isinstance(value, dict):
        return value
    return {k: provider_schema(v) for k, v in value.items()
            if k not in {"maxLength", "maxItems", "minimum", "exclusiveMinimum"}}


def parse_plan(text, cleanup_applied=None):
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
    raw_thesis = data.get("portfolio_thesis", missing)
    raw_notes = data.get("decision_notes", missing)
    data["portfolio_thesis"] = ""
    data["decision_notes"] = []
    Draft202012Validator(LOCAL_SCHEMA).validate(data)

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


def _report_text(on_text, text):
    """The live view reads the plan text; a failure there must not touch the call."""
    if on_text is None or not text:
        return
    try:
        on_text(text)
    except Exception as exc:
        logging.getLogger(__name__).warning("Plan text progress failed: %s", exc)


def call_plan(client, *, prompt, model, effort, on_thinking, on_output,
              on_attempt, recovery_allowed=lambda: True, sections=None, on_text=None, on_retry=None,
              input_limit=INPUT_LIMIT, section_limits=None):
    """At most two generation dispatches, only max_tokens permits recovery."""
    # with_options retains credentials without exposing them and disables hidden retries.
    client = client.with_options(max_retries=0)
    fmt = {"type": "json_schema", "schema": provider_schema(LOCAL_SCHEMA)}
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
    # The 64K whole-request ceiling is the primary cost and latency bound.
    # Section ceilings detect pathological prompt composition without rejecting
    # normal day-to-day variation in headlines, history, or candidate density.
    limits = {"book_risk": (4000, 10000), "candidates": (12000, 40000),
              "market": (2000, 16000), "memory": (2000, 16000)}
    if section_limits:
        limits.update(section_limits)
    manifest = {}
    for name, section in (sections or {}).items():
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
        if attempt > 1 and on_retry is not None:
            try:
                on_retry()  # the retry writes the plan again from the start
            except Exception as exc:
                logging.getLogger(__name__).warning("Plan text progress failed: %s", exc)
        started = time.monotonic()
        metadata = dict(attempt=attempt, max_tokens=ceiling, effort=effort or "off",
                        schema_version=SCHEMA_VERSION, prompt_sha256=digest,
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
                        _report_text(on_text, getattr(delta, "text", "") or "")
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
        parse_plan(text)
        return response
    raise AssertionError("unreachable")
