"""The PM models a desk can run on: the choices offered at desk creation and in
desk Settings. Each entry pairs the exact API model id with its provider,
because an OpenAI model also needs `ai_provider: "openai"` (portfolio_config
refuses an OpenAI provider without a model, and the allocator routes on it).

IDs checked against the providers' model lists on 2026-11-02; Claude Fable 5.2
added 2026-12-18. It always thinks (adaptive or no `thinking` field; the PM call
sends adaptive) and costs $8/$40 per MTok against Opus 4.8's $5/$25.
"""

from __future__ import annotations

from schema import CLAUDE_MODEL

PM_MODELS: tuple[dict, ...] = (
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2", "provider": "anthropic"},
    {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "provider": "anthropic"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "provider": "anthropic"},
    {"id": "claude-opus-5", "label": "Claude Opus 5", "provider": "anthropic"},
    {"id": "claude-opus-4-8", "label": "Claude Opus 4.8", "provider": "anthropic"},
    {"id": "claude-opus-4-6", "label": "Claude Opus 4.6", "provider": "anthropic"},
    {"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol", "provider": "openai"},
    {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra", "provider": "openai"},
    {"id": "gpt-5.6-sol", "label": "GPT-5.6 Sol", "provider": "openai"},
)


def catalog() -> dict:
    """The choices and which one a desk without `ai_model` runs on."""
    return {"models": [dict(m) for m in PM_MODELS], "default": CLAUDE_MODEL}


def model_config(model_id: str) -> dict:
    """The config keys that select `model_id` as the desk's PM."""
    for model in PM_MODELS:
        if model["id"] == model_id:
            return {"ai_model": model["id"], "ai_provider": model["provider"]}
    raise ValueError(f"unknown PM model {model_id!r}")
