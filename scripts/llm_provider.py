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
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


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
) -> NormalizedResponse:
    """Call the OpenAI Responses API and preserve MCR's streaming feedback."""

    effort = normalize_effort(effort, field="ai_effort")
    reasoning: dict[str, str] = {}
    if effort:
        reasoning["effort"] = effort
        # Request a summary only when MCR has somewhere to display it.
        if on_reasoning is not None:
            reasoning["summary"] = "auto"

    kwargs = {
        "model": model,
        "input": prompt,
        "max_output_tokens": max_output_tokens,
        "store": False,
        "timeout": timeout,
    }
    if reasoning:
        kwargs["reasoning"] = reasoning

    responses = getattr(client, "responses", None)
    stream_fn = getattr(responses, "stream", None)
    if callable(stream_fn):
        output_chars = 0
        with stream_fn(**kwargs) as stream:
            for event in stream:
                event_type = str(getattr(event, "type", "") or "")
                delta = str(getattr(event, "delta", "") or "")
                if event_type == "response.reasoning_summary_text.delta":
                    if on_reasoning is not None and delta:
                        on_reasoning(delta)
                elif event_type == "response.output_text.delta":
                    output_chars += len(delta)
                    if on_output is not None:
                        on_output(output_chars)
            response = stream.get_final_response()
    else:
        response = responses.create(**kwargs)

    text = str(getattr(response, "output_text", "") or "")
    return NormalizedResponse(
        content=[_TextBlock(type="text", text=text)] if text else [],
        model=str(getattr(response, "model", model) or model),
        usage=getattr(response, "usage", None),
        stop_reason=_openai_stop_reason(response),
        raw=response,
    )
