#!/usr/bin/env python3
"""Mandate gate model call: one batch of companies in, validated verdicts out.

Sonnet 5.5 (mid tier: the gate shapes the PM's menu but makes no trade), held
in a local constant so a desk's PM model (possibly OpenAI) never changes what
a verdict means. Structured output, server-side fallbacks, no retries (an
interrupted request may still be billed), and a strict echo check: the answer
must hold exactly the tickers sent, each once. Any violation fails the WHOLE
batch and returns no verdicts, so a half-trusted answer is never saved.

`call_batch` never raises.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Optional

import talk_transport as tt
from mandate_store import BASES, VERDICTS
from pm_contract import bounded_call, obj, string

log = logging.getLogger(__name__)

MANDATE_MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
MAX_TOKENS = 16_000
BATCH_SIZE = 40
PROMPT_VERSION = 1

# USD per million tokens: (uncached input, 5-minute cache write, cache read, output),
# keyed by the model that ran the attempt so a fallback is priced as itself.
PRICES = {
    "claude-sonnet-5-5": (2.00, 2.50, 0.10, 10.00),
    "claude-sonnet-5": (2.00, 2.50, 0.20, 10.00),
}
UNKNOWN_PRICE = (5.00, 6.25, 0.50, 25.00)

# Fixed copy from the spec (PROMPT_VERSION = 1). Changing a word changes what a
# verdict means: bump PROMPT_VERSION so cached verdicts are judged again.
_SYSTEM = """Here is a desk's mandate. Judge whether each company's business falls inside the universe this mandate describes. Judge the business, not the stock: ignore valuation, price moves, timing and quality, which are judged later. Use the scope parts of the mandate (what kinds of companies), not its style parts (horizon, sizing, risk).

Verdicts:
- in: the company's core business is clearly inside the mandate's scope.
- out: clearly outside the scope, or a company that merely uses what the mandate is about rather than being in that business.
- borderline: a material but non-core part of the business is inside the scope, or the information given is not enough to tell.

When a company has no description, judge from its name and industry and what you know about it. Return exactly one verdict for every ticker you are given, and no others. Give each a reason of one sentence, at most 25 words.

MANDATE:
{dna}"""


def system_text(dna: str) -> str:
    return _SYSTEM.replace("{dna}", dna)


def response_schema() -> dict:
    return obj({"verdicts": {"type": "array", "items": obj({
        "ticker": string(16),
        "verdict": {"enum": list(VERDICTS)},
        "reason": string(240)})}})


def build_request(dna: str, companies: list) -> dict:
    """Keyword arguments for ``client.beta.messages.stream``."""
    return {
        "model": MANDATE_MODEL,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": system_text(dna), "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": json.dumps({"companies": companies})}],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": EFFORT,
                          "format": {"type": "json_schema", "schema": response_schema()}},
        "betas": [tt.FALLBACK_BETA],
        "extra_body": {"fallbacks": "default"},
    }


@dataclass
class BatchResult:
    ok: bool
    verdicts: dict = field(default_factory=dict)  # ticker -> {verdict, reason, basis}
    error: Optional[str] = None
    model: str = MANDATE_MODEL
    fell_back: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def _price(model: Optional[str]) -> tuple:
    return PRICES.get(str(model or ""), UNKNOWN_PRICE)


def cost_usd(response: dict) -> float:
    """One call's cost: every attempt at the prices of the model that ran it."""
    total = 0.0
    for a in tt.attempts(response, MANDATE_MODEL):
        p_in, p_write, p_read, p_out = _price(a.get("model"))
        total += (int(a.get("input_tokens") or 0) * p_in
                  + int(a.get("cache_creation_input_tokens") or 0) * p_write
                  + int(a.get("cache_read_input_tokens") or 0) * p_read
                  + int(a.get("output_tokens") or 0) * p_out) / 1_000_000
    return round(total, 6)


def estimate_request_usd(n_companies: int) -> float:
    """A conservative cost for one request: input 600 + 350 per company, output 150 per company."""
    p_in, _, _, p_out = _price(MANDATE_MODEL)
    n = max(0, int(n_companies))
    return round(((600 + 350 * n) * p_in + 150 * n * p_out) / 1_000_000, 6)


def _norm(ticker) -> str:
    return str(ticker).strip().upper()


def _validate(text: str, companies: list) -> dict:
    """Parse and check the answer; returns ticker -> {verdict, reason, basis} or raises ValueError."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"answer is not valid JSON: {exc}") from None
    items = doc.get("verdicts") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise ValueError("answer has no verdicts list")
    sent = {_norm(c["ticker"]): c for c in companies}
    got: dict = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("a verdict is not an object")
        t = _norm(item.get("ticker", ""))
        if t in got:
            raise ValueError(f"duplicate ticker {t}")
        if t not in sent:
            raise ValueError(f"unexpected ticker {t}")
        verdict, reason = item.get("verdict"), item.get("reason")
        if verdict not in VERDICTS:
            raise ValueError(f"{t}: verdict {verdict!r} not allowed")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{t}: empty reason")
        basis = BASES[0] if str(sent[t].get("summary") or "").strip() else BASES[1]
        got[t] = {"verdict": verdict, "reason": reason.strip(), "basis": basis}
    missing = sorted(set(sent) - set(got))
    if missing:
        raise ValueError(f"missing {len(missing)} ticker(s): {', '.join(missing[:5])}")
    return got


def call_batch(client, dna: str, companies: list, *, timeout_s: float) -> BatchResult:
    """One request for one batch. Never raises; any failure is `ok=False` with no verdicts."""
    if client is None:
        return BatchResult(ok=False, error="no client")
    request = build_request(dna, companies)

    def run(_cancelled):
        c = client.with_options(max_retries=0)
        with c.beta.messages.stream(**request, timeout=timeout_s) as stream:
            message = stream.get_final_message()
        return message.to_dict()

    try:
        import warnings
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*serializ.*", category=UserWarning)
            response = bounded_call(run, timeout_s + 5)
    except Exception as exc:  # transport, HTTP status, timeout: all the same to the caller
        log.warning("mandate batch of %d failed: %s", len(companies), exc)
        return BatchResult(ok=False, error=f"{type(exc).__name__}: {exc}")

    served = tt.served_by(response, MANDATE_MODEL)
    attempts = tt.attempts(response, MANDATE_MODEL)
    base = dict(model=served["model"], fell_back=served["fell_back"],
                input_tokens=tt.input_tokens_billed(response),
                output_tokens=sum(int(a.get("output_tokens") or 0) for a in attempts),
                cost_usd=cost_usd(response))
    stop = response.get("stop_reason")
    if stop != "end_turn":
        return BatchResult(ok=False, error=f"stopped early: {stop}", **base)
    try:
        verdicts = _validate(tt.text_of(response.get("content") or []), companies)
    except ValueError as exc:
        return BatchResult(ok=False, error=str(exc), **base)
    return BatchResult(ok=True, verdicts=verdicts, **base)


def get_client():
    """The shared Anthropic client, or None when no key is set."""
    from ai_review import get_ai_client
    return get_ai_client()
