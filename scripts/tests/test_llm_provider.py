"""Provider adapter contract: exact OpenAI route and MCR-normalized response."""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm_provider import call_openai_response  # noqa: E402


class _Stream:
    def __init__(self, events, response):
        self.events = events
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_response(self):
        return self.response


class _Responses:
    def __init__(self, response, events=()):
        self.response = response
        self.events = list(events)
        self.calls = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return _Stream(self.events, self.response)


def test_openai_call_preserves_model_effort_privacy_and_progress():
    raw = SimpleNamespace(
        output_text='{"allocation_plan": [], "sells": []}',
        model="gpt-5.6-sol-2026-08-01",
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(output_tokens=42),
    )
    responses = _Responses(raw, events=[
        SimpleNamespace(
            type="response.reasoning_summary_text.delta", delta="checking"
        ),
        SimpleNamespace(type="response.output_text.delta", delta="abc"),
        SimpleNamespace(type="response.output_text.delta", delta="de"),
    ])
    reasoning, output_counts = [], []

    result = call_openai_response(
        SimpleNamespace(responses=responses),
        prompt="PROMPT",
        model="gpt-5.6-sol",
        effort="high",
        max_output_tokens=32000,
        timeout=600.0,
        on_reasoning=reasoning.append,
        on_output=output_counts.append,
    )

    assert responses.calls == [{
        "model": "gpt-5.6-sol",
        "input": "PROMPT",
        "max_output_tokens": 32000,
        "store": False,
        "timeout": 600.0,
        "reasoning": {"effort": "high", "summary": "auto"},
    }]
    assert reasoning == ["checking"]
    assert output_counts == [3, 5]
    assert result.content[0].text == raw.output_text
    assert result.model == raw.model
    assert result.usage.output_tokens == 42
    assert result.stop_reason == "completed"


def test_openai_max_output_is_normalized_to_fail_closed_stop_reason():
    raw = SimpleNamespace(
        output_text="partial",
        model="gpt-5.6-terra",
        status="incomplete",
        incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        usage=SimpleNamespace(output_tokens=8000),
    )
    result = call_openai_response(
        SimpleNamespace(responses=_Responses(raw)),
        prompt="PROMPT",
        model="gpt-5.6-terra",
        effort="medium",
        max_output_tokens=8000,
        timeout=300.0,
    )
    assert result.stop_reason == "max_tokens"
