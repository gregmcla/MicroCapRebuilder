"""OpenAI terminal admission through the installed SDK's SSE parser."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from llm_provider import OpenAIResponseError, call_openai_response  # noqa: E402
from openai_sse import VALID_PLAN, client_for_events, event, stream_events  # noqa: E402


def _call(chunks, **options):
    requests = options.pop("requests", None)
    return call_openai_response(
        client_for_events(chunks, interrupt=options.pop("interrupt", False),
                          requests=requests),
        prompt="PROMPT", model="gpt-test", effort="high",
        max_output_tokens=32000, timeout=600.0, **options,
    )


def test_completed_response_preserves_route_progress_and_receipt():
    progress = []
    reasoning = []
    requests = []
    result = _call(stream_events(reasoning="checking"), on_output=progress.append,
                   on_reasoning=reasoning.append, requests=requests)
    assert result.content[0].text == VALID_PLAN
    assert result.stop_reason == "completed"
    assert result.usage.output_tokens == 8
    assert progress == [len(VALID_PLAN)]
    assert reasoning == ["checking"]
    assert requests == [{
        "url": "https://api.openai.com/v1/responses", "method": "POST",
        "json": {
            "model": "gpt-test", "input": "PROMPT", "max_output_tokens": 32000,
            "store": False, "stream": True,
            "reasoning": {"effort": "high", "summary": "detailed"},
        },
    }]
    assert result.receipt.terminal_status == "completed"
    assert result.receipt.response_id == "resp_synthetic"
    assert result.receipt.request_id == "req_synthetic"
    assert result.receipt.usage["total_tokens"] == 18
    assert result.receipt.output_chars == len(VALID_PLAN)
    assert result.receipt.last_event == "response.completed"
    assert result.receipt.elapsed_ms >= 0
    assert result.receipt.requested_model == "gpt-test"
    assert result.receipt.response_model == "gpt-test"
    assert result.receipt.effort == "high"
    assert result.receipt.max_output_tokens == 32000


@pytest.mark.parametrize("terminal,reason,error,expected_status", [
    ("incomplete", "max_output_tokens", None, "incomplete"),
    ("incomplete", "content_filter", None, "incomplete"),
    ("failed", None, {"code": "server_error", "message": "failed upstream"}, "failed"),
    ("error", None, None, "stream_error"),
    ("eof", None, None, "eof"),
])
def test_valid_looking_json_is_never_admitted_without_completion(
    terminal, reason, error, expected_status,
):
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(terminal=terminal, reason=reason, error=error))
    receipt = raised.value.receipt
    assert receipt.terminal_status == expected_status
    assert receipt.request_id == "req_synthetic"
    assert receipt.output_chars == len(VALID_PLAN)
    assert receipt.last_event == (f"response.{terminal}" if terminal in
                                  {"incomplete", "failed"} else
                                  "error" if terminal == "error" else
                                  "response.output_text.delta")
    assert receipt.terminal_reason == reason
    if terminal == "failed":
        assert "server_error" in receipt.terminal_error
    if terminal == "error":
        assert "synthetic_error" in receipt.terminal_error


def test_interrupted_read_cannot_admit_valid_looking_json():
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(terminal="eof"), interrupt=True)
    assert raised.value.receipt.terminal_status == "interrupted"
    assert raised.value.receipt.last_event == "response.output_text.delta"


def test_httpx_read_error_cannot_admit_valid_looking_json():
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(terminal="eof"), interrupt="read_error")
    assert raised.value.receipt.terminal_status == "interrupted"
    assert "ReadError" in raised.value.receipt.terminal_error
    assert raised.value.receipt.response_id == "resp_synthetic"


def test_usage_retains_nested_token_details():
    usage = {
        "input_tokens": 10, "output_tokens": 8, "total_tokens": 18,
        "input_tokens_details": {"cached_tokens": 4},
        "output_tokens_details": {"reasoning_tokens": 3},
    }
    result = _call(stream_events(usage=usage))
    assert result.receipt.usage["input_tokens_details"]["cached_tokens"] == 4
    assert result.receipt.usage["output_tokens_details"]["reasoning_tokens"] == 3


@pytest.mark.parametrize("chunks", [
    lambda: [*stream_events(terminal="eof"), event("response.completed", 2)],
    lambda: stream_events(terminal_status="in_progress"),
])
def test_malformed_completion_does_not_admit_valid_json(chunks):
    with pytest.raises(OpenAIResponseError):
        _call(chunks())


def test_completed_refusal_is_not_admitted():
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(refusal=True, text=""))
    assert raised.value.receipt.terminal_status == "refused"
    assert raised.value.receipt.last_event == "response.completed"


def test_completed_mixed_refusal_and_valid_json_is_not_admitted():
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(mixed_refusal=True))
    assert raised.value.receipt.terminal_status == "refused"


def test_connection_failure_after_completed_response_does_not_discard_plan():
    result = _call(stream_events(), interrupt="read_error")
    assert result.stop_reason == "completed"
    assert result.content[0].text == VALID_PLAN
    assert result.receipt.terminal_status == "completed"


def test_completion_closes_without_consuming_any_trailing_events():
    chunks = [*stream_events(), event("error", 3, message="must never be consumed")]
    result = _call(chunks)
    assert result.content[0].text == VALID_PLAN
    assert result.receipt.last_event == "response.completed"


def test_created_completed_response_identity_mismatch_is_rejected():
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(terminal_id="resp_other"))
    assert raised.value.receipt.terminal_status == "invalid_completion"


@pytest.mark.parametrize("options", [
    {"error": {"code": "server_error", "message": "inconsistent completion"}},
    {"reason": "max_output_tokens"},
])
def test_completion_with_failure_metadata_is_rejected(options):
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(**options))
    assert raised.value.receipt.terminal_status == "invalid_completion"


@pytest.mark.parametrize("terminal", ["eof", "incomplete", "failed"])
def test_unknown_usage_stays_unknown(terminal):
    with pytest.raises(OpenAIResponseError) as raised:
        _call(stream_events(terminal=terminal, usage=None))
    assert raised.value.receipt.usage is None


def test_broken_optional_usage_metadata_cannot_discard_a_complete_response():
    from types import SimpleNamespace
    class BrokenUsage:
        def model_dump(self, **_kwargs):
            raise RuntimeError("synthetic diagnostic failure")
    raw = SimpleNamespace(status="completed", output_text=VALID_PLAN,
                          model="gpt-test", output=[], usage=BrokenUsage())
    result = call_openai_response(
        SimpleNamespace(responses=SimpleNamespace(create=lambda **_: raw)),
        prompt="PROMPT", model="gpt-test", effort="high",
        max_output_tokens=32000, timeout=600.0,
    )
    assert result.stop_reason == "completed"
    assert result.content[0].text == VALID_PLAN
    assert result.receipt.usage is None


def test_non_stream_create_fallback_requires_completed_non_refusal():
    from types import SimpleNamespace
    from openai_sse import response
    from openai.types.responses import Response

    for status, refusal, admitted in (
        ("completed", False, True),
        ("incomplete", False, False),
        ("completed", True, False),
    ):
        raw = Response.model_validate(response(status=status, text=VALID_PLAN,
                                               refusal=refusal))
        client = SimpleNamespace(responses=SimpleNamespace(create=lambda **_: raw))
        if admitted:
            assert call_openai_response(
                client, prompt="PROMPT", model="gpt-test", effort="high",
                max_output_tokens=32000, timeout=600.0,
            ).content[0].text == VALID_PLAN
        else:
            with pytest.raises(OpenAIResponseError):
                call_openai_response(
                    client, prompt="PROMPT", model="gpt-test", effort="high",
                    max_output_tokens=32000, timeout=600.0,
                )
