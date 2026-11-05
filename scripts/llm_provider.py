#!/usr/bin/env python3
"""Provider-neutral helpers for MCR's money-critical model calls.

The existing Anthropic paths keep their native SDK request/response handling.
This module adds the OpenAI Responses API path and normalizes its response into
the small surface MCR already consumes: text content, model, usage, and a
truncation-compatible stop reason.

API keys are read only from the process environment (normally populated from
the repo-local, gitignored ``.env``).  Desk configuration selects providers and
models but must never contain credentials.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
import logging
from typing import Callable, Optional

import httpx


SUPPORTED_PROVIDERS = frozenset({"anthropic", "openai"})
SUPPORTED_REASONING_EFFORTS = frozenset(
    {"", "none", "low", "medium", "high", "xhigh", "max"}
)


@dataclass(frozen=True)
class _TextBlock:
    type: str
    text: str


@dataclass(frozen=True)
class NormalizedResponse:
    """Minimal response contract shared with the existing Anthropic path."""

    content: list[_TextBlock]
    model: str
    usage: object | None
    stop_reason: str
    raw: object
    receipt: OpenAIResponseReceipt | None = None


@dataclass(frozen=True)
class OpenAIResponseReceipt:
    terminal_status: str
    terminal_reason: str | None
    terminal_error: str | None
    response_id: str | None
    request_id: str | None
    usage: dict | None
    output_chars: int
    last_event: str | None
    elapsed_ms: int
    requested_model: str | None = None
    response_model: str | None = None
    effort: str | None = None
    max_output_tokens: int | None = None


class OpenAIResponseError(RuntimeError):
    """A response that cannot be admitted as a complete model decision."""

    def __init__(self, receipt: OpenAIResponseReceipt):
        self.receipt = receipt
        details = receipt.terminal_reason or receipt.terminal_error or receipt.last_event
        super().__init__(f"OpenAI response {receipt.terminal_status}: {details or 'no completed response'}")


def normalize_provider(value: object, *, field: str = "ai_provider") -> str:
    provider = str(value or "anthropic").strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        allowed = ", ".join(sorted(SUPPORTED_PROVIDERS))
        raise ValueError(f"{field} must be one of: {allowed}")
    return provider


def normalize_effort(value: object, *, field: str) -> str:
    effort = str(value or "").strip().lower()
    if effort not in SUPPORTED_REASONING_EFFORTS:
        allowed = ", ".join(sorted(SUPPORTED_REASONING_EFFORTS - {""}))
        raise ValueError(f"{field} must be empty or one of: {allowed}")
    return effort


def _load_repo_env_if_needed() -> None:
    """Load the local secret file only when the process lacks the key.

    An explicitly supplied process environment remains authoritative.  This is
    intentionally narrower than importing the application's config machinery:
    the provider adapter needs one credential and no portfolio state.
    """

    if os.getenv("OPENAI_API_KEY"):
        return
    try:
        from dotenv import load_dotenv

        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path, override=False)
    except ImportError:
        pass


def get_openai_client():
    """Return an OpenAI client, or ``None`` when credentials/SDK are absent."""

    _load_repo_env_if_needed()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        from openai import OpenAI

        return OpenAI(api_key=api_key, timeout=120.0)
    except ImportError:
        return None


def _openai_stop_reason(response: object) -> str:
    status = str(getattr(response, "status", "") or "")
    if status != "incomplete":
        return status
    details = getattr(response, "incomplete_details", None)
    reason = str(getattr(details, "reason", "") or "")
    if reason in {"max_output_tokens", "max_tokens"}:
        # MCR's existing fail-closed truncation checks use the Anthropic name.
        return "max_tokens"
    return reason or status


def _terminal_reason(response: object) -> str | None:
    details = getattr(response, "incomplete_details", None)
    return str(getattr(details, "reason", "") or "") or None


def _response_error(response: object) -> str | None:
    error = getattr(response, "error", None)
    if error is None:
        return None
    code = getattr(error, "code", None)
    message = getattr(error, "message", None)
    return ": ".join(str(part) for part in (code, message) if part)[:500] or str(error)[:500]


def _response_refused(response: object) -> bool:
    for item in getattr(response, "output", None) or []:
        for part in getattr(item, "content", None) or []:
            if getattr(part, "type", None) == "refusal":
                return True
    return False


def _usage_snapshot(response: object) -> dict | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    try:
        if hasattr(usage, "model_dump"):
            return usage.model_dump(mode="json", exclude_none=True)
        return {
            key: getattr(usage, key, None)
            for key in ("input_tokens", "output_tokens", "total_tokens")
        }
    except Exception:
        # Diagnostics are never a condition for admitting a complete response.
        return None


def _request_id(response: object, stream: object | None) -> str | None:
    try:
        value = getattr(response, "_request_id", None)
        if value:
            return str(value)[:256]
        # ResponseStream 1.99.1 does not expose the HTTP receipt publicly.
        headers = getattr(getattr(stream, "_response", None), "headers", None)
        return str(headers.get("x-request-id"))[:256] if headers and headers.get("x-request-id") else None
    except Exception:
        return None


def call_openai_response(
    client,
    *,
    prompt: str,
    model: str,
    effort: str,
    max_output_tokens: int,
    timeout: float,
    on_reasoning: Optional[Callable[[str], None]] = None,
    on_output: Optional[Callable[[int], None]] = None,
    on_text: Optional[Callable[[str], None]] = None,
) -> NormalizedResponse:
    """Call the OpenAI Responses API and preserve MCR's streaming feedback."""

    effort = normalize_effort(effort, field="ai_effort")
    reasoning: dict[str, str] = {}
    if effort:
        reasoning["effort"] = effort
        # Request a summary only when MCR has somewhere to display it.
        # "detailed", not "auto": under "auto" gpt-6.1-terra returns no summary
        # at all (checked 2026-11-02), and the Analyze view showed nothing.
        if on_reasoning is not None:
            reasoning["summary"] = "detailed"

    kwargs = {
        "model": model,
        "input": prompt,
        "max_output_tokens": max_output_tokens,
        "store": False,
        "timeout": timeout,
    }
    if reasoning:
        kwargs["reasoning"] = reasoning

    started = time.monotonic()
    responses = getattr(client, "responses", None)
    stream_fn = getattr(responses, "stream", None)
    output_chars = 0
    last_event = None
    stream = None
    terminal = None
    created_id = None
    latest = None
    response = None

    def receipt(status: str, *, reason: str | None = None,
                error: str | None = None) -> OpenAIResponseReceipt:
        source = terminal or response or latest
        source_text = str(getattr(source, "output_text", "") or "")
        return OpenAIResponseReceipt(
            terminal_status=status,
            terminal_reason=reason,
            terminal_error=error or _response_error(source),
            response_id=str(getattr(source, "id", "") or "") or None,
            request_id=_request_id(source, stream),
            usage=_usage_snapshot(source),
            output_chars=max(output_chars, len(source_text)),
            last_event=last_event,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            requested_model=model,
            response_model=str(getattr(source, "model", "") or "") or None,
            effort=effort,
            max_output_tokens=max_output_tokens,
        )

    if callable(stream_fn):
        try:
            with stream_fn(**kwargs) as stream:
                for event in stream:
                    event_type = str(getattr(event, "type", "") or "")
                    last_event = event_type
                    envelope = getattr(event, "response", None)
                    if envelope is not None:
                        latest = envelope
                    if event_type == "response.created":
                        created_id = str(getattr(envelope, "id", "") or "") or None
                    if event_type in {"response.completed", "response.incomplete", "response.failed"}:
                        terminal = envelope
                        if event_type != "response.completed":
                            raise OpenAIResponseError(receipt(
                                event_type.removeprefix("response."),
                                reason=_terminal_reason(envelope),
                            ))
                        if envelope is None or str(getattr(envelope, "status", "") or "") != "completed":
                            raise OpenAIResponseError(receipt(
                                "invalid_completion", reason="completed event has no completed response envelope",
                            ))
                        event_id = str(getattr(envelope, "id", "") or "")
                        if not created_id or event_id != created_id:
                            raise OpenAIResponseError(receipt(
                                "invalid_completion", reason="created and completed response IDs missing or differ",
                            ))
                        # The SDK has already parsed the authoritative terminal
                        # envelope. Do not keep draining the socket or invoke
                        # get_final_response(), which drains it again: a transport
                        # error after completion must not discard a complete plan.
                        response = envelope
                        break
                    elif event_type in {"error", "response.error"}:
                        error = getattr(event, "message", None) or getattr(event, "error", None)
                        code = getattr(event, "code", None)
                        detail = ": ".join(str(part) for part in (code, error) if part)
                        raise OpenAIResponseError(receipt("stream_error", error=(detail or event_type)[:500]))
                    delta = str(getattr(event, "delta", "") or "")
                    if event_type == "response.reasoning_summary_text.delta":
                        if on_reasoning is not None and delta:
                            on_reasoning(delta)
                    elif event_type == "response.output_text.delta":
                        output_chars += len(delta)
                        if on_output is not None:
                            on_output(output_chars)
                        if on_text is not None and delta:
                            try:
                                on_text(delta)
                            except Exception as exc:  # the live view must not touch the call
                                logging.getLogger(__name__).warning("Plan text progress failed: %s", exc)
                if response is None:
                    raise OpenAIResponseError(receipt("eof"))
        except OpenAIResponseError:
            raise
        except Exception as exc:
            status = ("interrupted" if isinstance(
                exc, (InterruptedError, httpx.TransportError, httpx.TimeoutException)
            ) else "stream_error")
            raise OpenAIResponseError(receipt(status, error=f"{type(exc).__name__}: {exc}"[:500])) from exc
    else:
        try:
            response = responses.create(**kwargs)
        except Exception as exc:
            raise OpenAIResponseError(receipt("request_error", error=f"{type(exc).__name__}: {exc}"[:500])) from exc
        last_event = "response.create"

    if str(getattr(response, "status", "") or "") != "completed":
        raise OpenAIResponseError(receipt(
            str(getattr(response, "status", "") or "unknown"),
            reason=_terminal_reason(response),
        ))
    if _response_error(response) or _terminal_reason(response):
        raise OpenAIResponseError(receipt(
            "invalid_completion", reason="completed response contains failure metadata",
        ))
    if _response_refused(response):
        raise OpenAIResponseError(receipt("refused", reason="completed response contained a refusal"))
    text = str(getattr(response, "output_text", "") or "")
    output_chars = max(output_chars, len(text))
    return NormalizedResponse(
        content=[_TextBlock(type="text", text=text)] if text else [],
        model=str(getattr(response, "model", model) or model),
        usage=getattr(response, "usage", None),
        stop_reason=_openai_stop_reason(response),
        raw=response,
        receipt=receipt("completed"),
    )
