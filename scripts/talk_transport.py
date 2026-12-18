"""Talk First transport: the chat model call on the pinned anthropic SDK.

Verified against ``anthropic==0.78.0`` (scripts/tests/test_talk_transport.py):
``client.beta.messages.stream`` takes ``betas``, ``thinking``, ``output_config``
and ``extra_body``, and sends them as given. The SDK has no ``fallbacks``
parameter, no ``fallback`` content block and no ``stop_details``, but keeps all
three: an unknown block is constructed with its raw fields and
``message.to_dict()`` returns them. Everything here therefore works on
``to_dict()`` output, and never reads ``.text`` from a block whose ``type`` is
not ``"text"``. Top-level ``cache_control`` is not a parameter on this SDK, so
caching uses block-level ``cache_control``.

Server-side fallbacks (beta ``server-side-fallback-2026-07-01``,
``fallbacks: "default"``): a declined request is re-run on another model in
the same call. The served-by signal is a ``fallback_message`` entry in
``usage.iterations``; a ``fallback`` content block marks each switch point.
"""

from __future__ import annotations

import warnings
from typing import Callable, Optional

from pm_contract import bounded_call

TALK_MODEL = "claude-opus-5-5"
TALK_EFFORT = "high"
TALK_MAX_TOKENS = 32_000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
TURN_DEADLINE_S = 600

# Blocks that are dropped from an echoed assistant turn when they appear
# before the last ``fallback`` block (the API's continuation rule). Anything
# that is not text, a fallback block or a paired server-tool block counts as
# model-internal.
_KEEP_BEFORE_FALLBACK = {"text", "fallback", "server_tool_use", "web_search_tool_result",
                         "web_fetch_tool_result", "code_execution_tool_result"}


def build_request(*, system_text: str, messages: list[dict],
                  output_format: Optional[dict] = None) -> dict:
    """Keyword arguments for ``client.beta.messages.stream``."""
    output_config: dict = {"effort": TALK_EFFORT}
    if output_format is not None:
        output_config["format"] = output_format
    return {
        "model": TALK_MODEL,
        "max_tokens": TALK_MAX_TOKENS,
        "system": [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": output_config,
        "betas": [FALLBACK_BETA],
        "extra_body": {"fallbacks": "default"},
    }


def stream_message(client, request: dict, *,
                   on_thinking: Optional[Callable[[str], None]] = None) -> dict:
    """Run one streamed call and return the final message as a plain dict.

    Bounded by TURN_DEADLINE_S; no hidden retries (an interrupted request may
    still be billed, so it is never repeated here)."""
    client = client.with_options(max_retries=0)

    def run(cancelled):
        stop_details = None
        with warnings.catch_warnings():
            # Unknown block types and fields serialize with a pydantic warning;
            # the raw fields are what we want, so the warning is expected here only.
            warnings.filterwarnings("ignore", message=".*serializ.*", category=UserWarning)
            with client.beta.messages.stream(**request, timeout=TURN_DEADLINE_S) as stream:
                for event in stream:
                    if cancelled.is_set():
                        stream.close()
                        raise TimeoutError("Talk turn cancelled at its deadline")
                    if getattr(event, "type", "") == "message_delta":
                        # The 0.78.0 stream accumulator copies stop_reason but
                        # drops stop_details; keep it from the raw event.
                        stop_details = event.delta.to_dict().get("stop_details", stop_details)
                        continue
                    delta = getattr(event, "delta", None)
                    if on_thinking is not None and getattr(delta, "type", "") == "thinking_delta":
                        on_thinking(getattr(delta, "thinking", "") or "")
                message = stream.get_final_message()
            out = message.to_dict()
        out.setdefault("stop_details", stop_details)
        if out["stop_details"] is None:
            out["stop_details"] = stop_details
        return out

    return bounded_call(run, TURN_DEADLINE_S)


def count_input_tokens(client, request: dict) -> int:
    """Input tokens of ``request`` (no betas or extra body: the counting
    endpoint does not take the fallback beta)."""
    out = client.messages.count_tokens(
        model=request["model"], system=request["system"], messages=request["messages"],
        thinking=request["thinking"], output_config=request["output_config"])
    return int(out.input_tokens)


def echo_content(blocks: list[dict]) -> list[dict]:
    """An assistant turn's content as it must be sent back on the next turn.

    Before the last ``fallback`` block, model-internal blocks (thinking,
    redacted thinking, client tool use and unrecognized types) are dropped;
    the fallback block stays where it was; everything after it is kept."""
    last = max((i for i, b in enumerate(blocks) if b.get("type") == "fallback"), default=-1)
    out = []
    for i, block in enumerate(blocks):
        if i < last and block.get("type") not in _KEEP_BEFORE_FALLBACK:
            continue
        out.append(block)
    return out


def _iterations(response: dict) -> list[dict]:
    usage = response.get("usage") or {}
    return [it for it in (usage.get("iterations") or []) if isinstance(it, dict)]


def served_by(response: dict, requested: str) -> dict:
    """Which model answered, and whether a fallback model ran."""
    return {"model": response.get("model") or requested,
            "fell_back": any(it.get("type") == "fallback_message" for it in _iterations(response))}


def attempts(response: dict, requested: str) -> list[dict]:
    """Per-attempt usage with the model that ran it (top-level usage when the
    response has no iterations)."""
    its = _iterations(response)
    if not its:
        usage = response.get("usage") or {}
        return [{**usage, "model": response.get("model") or requested}]
    return [{**it, "model": it.get("model") or requested} for it in its]


def input_tokens_billed(response: dict) -> int:
    """Every input token across attempts: uncached, cache writes and cache reads."""
    total = 0
    for it in attempts(response, TALK_MODEL):
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            total += int(it.get(key) or 0)
    return total


def text_of(content: list[dict]) -> str:
    """The visible answer: text blocks only."""
    return "".join(b.get("text") or "" for b in content if b.get("type") == "text")


def thinking_of(content: list[dict]) -> str:
    """The summarized thinking, for the transcript."""
    return "\n\n".join(b.get("thinking") or "" for b in content
                       if b.get("type") == "thinking" and b.get("thinking"))
