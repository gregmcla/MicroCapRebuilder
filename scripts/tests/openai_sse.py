"""Offline HTTP/SSE fixtures parsed by the installed OpenAI SDK."""

import json

import httpx
from openai import OpenAI


VALID_PLAN = '{"allocation_plan":[],"sells":[],"portfolio_thesis":"Hold."}'
_DEFAULT_USAGE = object()


def response(*, status="in_progress", text="", reason=None, error=None,
             refusal=False, mixed_refusal=False, response_id="resp_synthetic",
             usage=_DEFAULT_USAGE):
    content = ([{"type": "refusal", "refusal": "I cannot help."}]
               if refusal else [{"type": "output_text", "text": text, "annotations": []}])
    if mixed_refusal:
        content.append({"type": "refusal", "refusal": "I cannot help."})
    return {
        "id": response_id, "object": "response", "created_at": 1,
        "model": "gpt-test", "status": status,
        "output": [{"id": "msg_synthetic", "type": "message",
                    "status": "completed" if status == "completed" else "in_progress",
                    "role": "assistant", "content": content}],
        "parallel_tool_calls": False, "store": False,
        "temperature": 1, "top_p": 1, "tools": [], "tool_choice": "auto",
        "truncation": "disabled",
        "incomplete_details": {"reason": reason} if reason else None,
        "error": error,
        "usage": (usage if usage is not _DEFAULT_USAGE else None
                  if status == "in_progress" else {
            "input_tokens": 10, "output_tokens": 8, "total_tokens": 18,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        }),
    }


def event(kind, sequence_number, **payload):
    data = {"type": kind, "sequence_number": sequence_number, **payload}
    return f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode()


def stream_events(*, terminal="completed", text=VALID_PLAN, reason=None,
                  error=None, refusal=False, mixed_refusal=False,
                  terminal_status=None, terminal_id="resp_synthetic", usage=_DEFAULT_USAGE,
                  reasoning=""):
    parts = [event("response.created", 0, response=response(text=""))]
    if reasoning:
        parts.append(event(
            "response.reasoning_summary_text.delta", 1,
            item_id="reason_synthetic", output_index=0, summary_index=0,
            delta=reasoning,
        ))
    if text and not refusal:
        parts.append(event(
            "response.output_text.delta", 1, item_id="msg_synthetic",
            output_index=0, content_index=0, delta=text, logprobs=[],
        ))
    if terminal in {"completed", "incomplete", "failed"}:
        parts.append(event(f"response.{terminal}", 2, response=response(
            status=terminal_status or terminal, text=text, reason=reason, error=error,
            refusal=refusal, mixed_refusal=mixed_refusal,
            response_id=terminal_id, usage=usage,
        )))
    elif terminal == "error":
        parts.append(event("error", 2, code="synthetic_error", message="synthetic stream error"))
    return parts


class _Bytes(httpx.SyncByteStream):
    def __init__(self, chunks, interrupt=False):
        self.chunks = chunks
        self.interrupt = interrupt

    def __iter__(self):
        yield from self.chunks
        if self.interrupt:
            if self.interrupt == "read_error":
                raise httpx.ReadError("synthetic read error")
            raise InterruptedError("synthetic stream interrupted")


def client_for_events(chunks, *, interrupt=False, requests=None):
    """Use actual OpenAI 1.99.1 stream parsing with zero provider/network calls."""
    def handler(request):
        request_body = json.loads(request.content)
        if requests is not None:
            requests.append({
                "url": str(request.url), "method": request.method,
                "json": request_body,
            })
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream", "x-request-id": "req_synthetic"},
            stream=_Bytes(chunks(request_body) if callable(chunks) else chunks,
                          interrupt=interrupt),
        )
    return OpenAI(api_key="synthetic-test-key", http_client=httpx.Client(
        transport=httpx.MockTransport(handler),
    ))
