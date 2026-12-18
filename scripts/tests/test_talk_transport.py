"""Talk First transport on the pinned SDK (anthropic==0.78.0), with all HTTP
mocked through httpx.MockTransport. No real model calls."""
import json

import anthropic
import httpx
import pytest

import talk_transport as tt


def _sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _stream_events(blocks, *, stop_reason="end_turn", stop_details=None, model=tt.TALK_MODEL,
                   iterations=None):
    """A minimal SSE stream: message_start, each block (start/deltas/stop), delta, stop."""
    usage = {"input_tokens": 1200, "output_tokens": 0, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 0}
    events = [{"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": usage}}]
    for i, block in enumerate(blocks):
        kind = block["type"]
        if kind == "text":
            events.append({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            events.append({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": block["text"]}})
        elif kind == "thinking":
            events.append({"type": "content_block_start", "index": i,
                           "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            events.append({"type": "content_block_delta", "index": i,
                           "delta": {"type": "thinking_delta", "thinking": block["thinking"]}})
            events.append({"type": "content_block_delta", "index": i,
                           "delta": {"type": "signature_delta", "signature": "sig"}})
        else:
            events.append({"type": "content_block_start", "index": i, "content_block": block})
        events.append({"type": "content_block_stop", "index": i})
    final_usage = {"output_tokens": 300}
    if iterations is not None:
        final_usage["iterations"] = iterations
    delta = {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
             "usage": final_usage}
    if stop_details is not None:
        delta["delta"]["stop_details"] = stop_details
    events += [delta, {"type": "message_stop"}]
    return events


class Capture:
    def __init__(self, events=None, count=4321):
        self.requests = []
        self.events = events or _stream_events([{"type": "text", "text": "ok"}])
        self.count = count

    def __call__(self, request: httpx.Request):
        self.requests.append(request)
        if request.url.path.endswith("/count_tokens"):
            return httpx.Response(200, json={"input_tokens": self.count})
        return httpx.Response(200, content=_sse(self.events), headers={"content-type": "text/event-stream"})


def _client(capture):
    return anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(capture)),
                               max_retries=0)


def _request(**kw):
    return tt.build_request(system_text="DESK CONTEXT", messages=[{"role": "user", "content": "hi"}], **kw)


def test_request_wire_shape():
    cap = Capture()
    tt.stream_message(_client(cap), _request())
    req = cap.requests[-1]
    body = json.loads(req.content)
    assert req.headers["anthropic-beta"] == tt.FALLBACK_BETA
    assert req.url.params.get("beta") == "true"
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 32_000 and body["stream"] is True
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["output_config"] == {"effort": "high"}
    assert body["fallbacks"] == "default"
    assert body["system"] == [{"type": "text", "text": "DESK CONTEXT", "cache_control": {"type": "ephemeral"}}]
    assert "betas" not in body and "cache_control" not in body


def test_output_format_goes_in_output_config():
    fmt = {"type": "json_schema", "schema": {"type": "object"}}
    assert _request(output_format=fmt)["output_config"] == {"effort": "high", "format": fmt}


def test_stream_with_fallback_block_roundtrips():
    fb = {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"},
          "trigger": "refusal"}
    its = [{"type": "message", "input_tokens": 100, "output_tokens": 0, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0},
           {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 100, "output_tokens": 300,
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}]
    cap = Capture(_stream_events([fb, {"type": "thinking", "thinking": "weighing it"},
                                  {"type": "text", "text": "Here is my view."}],
                                 model="claude-opus-4-8", iterations=its))
    seen = []
    out = tt.stream_message(_client(cap), _request(), on_thinking=seen.append)
    assert [b["type"] for b in out["content"]] == ["fallback", "thinking", "text"]
    assert out["content"][0]["from"] == {"model": "claude-opus-5-5"}
    assert out["content"][0]["to"] == {"model": "claude-opus-4-8"} and out["content"][0]["trigger"] == "refusal"
    assert seen == ["weighing it"]
    assert tt.text_of(out["content"]) == "Here is my view."
    assert tt.thinking_of(out["content"]) == "weighing it"
    assert tt.served_by(out, tt.TALK_MODEL) == {"model": "claude-opus-4-8", "fell_back": True}
    assert [a["model"] for a in tt.attempts(out, tt.TALK_MODEL)] == ["claude-opus-5-5", "claude-opus-4-8"]


def test_refusal_keeps_stop_details():
    cap = Capture(_stream_events([], stop_reason="refusal",
                                 stop_details={"type": "refusal", "category": "cyber", "explanation": None}))
    out = tt.stream_message(_client(cap), _request())
    assert out["stop_reason"] == "refusal"
    assert out["stop_details"]["category"] == "cyber"
    assert out["content"] == [] and tt.text_of(out["content"]) == ""
    assert tt.served_by(out, tt.TALK_MODEL) == {"model": tt.TALK_MODEL, "fell_back": False}


def test_echo_drops_thinking_before_last_fallback():
    blocks = [{"type": "thinking", "thinking": "a", "signature": "s1"},
              {"type": "text", "text": "partial"},
              {"type": "redacted_thinking", "data": "x"},
              {"type": "tool_use", "id": "t", "name": "n", "input": {}},
              {"type": "fallback", "from": {"model": "m1"}, "to": {"model": "m2"}},
              {"type": "thinking", "thinking": "b", "signature": "s2"},
              {"type": "text", "text": "answer"}]
    assert [b["type"] for b in tt.echo_content(blocks)] == ["text", "fallback", "thinking", "text"]
    plain = [{"type": "thinking", "thinking": "a", "signature": "s"}, {"type": "text", "text": "t"}]
    assert tt.echo_content(plain) == plain


def test_input_tokens_billed_sums_iterations():
    resp = {"model": "m", "usage": {"input_tokens": 5, "cache_read_input_tokens": 1, "iterations": [
        {"type": "message", "input_tokens": 100, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 10},
        {"type": "fallback_message", "input_tokens": 7, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 3}]}}
    assert tt.input_tokens_billed(resp) == 170
    assert tt.input_tokens_billed({"usage": {"input_tokens": 5, "cache_read_input_tokens": 1}}) == 6


def test_count_tokens_sends_no_beta():
    cap = Capture(count=777)
    assert tt.count_input_tokens(_client(cap), _request()) == 777
    req = cap.requests[-1]
    body = json.loads(req.content)
    assert req.url.path == "/v1/messages/count_tokens"
    assert "anthropic-beta" not in req.headers and "fallbacks" not in body and "max_tokens" not in body
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_stream_has_no_hidden_retries():
    calls = []

    def fail(request):
        calls.append(request)
        return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(fail)))
    with pytest.raises(anthropic.APIStatusError):
        tt.stream_message(client, _request())
    assert len(calls) == 1
