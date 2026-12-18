"""A real Anthropic SDK client on httpx.MockTransport that answers mandate batches.

Shared by every mandate test. No network, no key: the transport answers each
request by parsing the user JSON and streaming back one text block holding a
verdict for every ticker sent.
"""
import json
from typing import Callable, Optional

import anthropic
import httpx

MODEL = "claude-sonnet-5-5"


def sse(events) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def stream_events(text: str, *, stop_reason="end_turn", model=MODEL, iterations=None,
                  input_tokens=1200, output_tokens=300):
    usage = {"input_tokens": input_tokens, "output_tokens": 0, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 0}
    events = [{"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": usage}}]
    if text is not None:
        events.append({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
        events.append({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}})
        events.append({"type": "content_block_stop", "index": 0})
    final_usage = {"output_tokens": output_tokens}
    if iterations is not None:
        final_usage["iterations"] = iterations
    events += [{"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": final_usage}, {"type": "message_stop"}]
    return events


class Capture:
    """Every request the transport saw, plus the tickers asked about."""

    def __init__(self):
        self.requests = []
        self.sent_batches = []

    @property
    def bodies(self):
        return [json.loads(r.content) for r in self.requests]

    @property
    def n(self):
        return len(self.requests)


def fake_client(verdict_for: Optional[Callable[[str], str]] = None, *, mutate=None, status=200,
                stop_reason="end_turn", iterations=None, model=MODEL, error: Optional[Exception] = None,
                raw_text: Optional[str] = None, input_tokens=1200, output_tokens=300):
    """Returns (anthropic.Anthropic, Capture).

    verdict_for(ticker) -> "in" | "out" | "borderline" (default "in").
    mutate(list_of_rows) -> list lets a test drop, duplicate or add rows.
    status=500 or error=httpx.ReadTimeout(...) simulates a failure.
    raw_text replaces the whole answer text (malformed JSON, etc.).
    """
    cap = Capture()
    pick = verdict_for or (lambda _t: "in")

    def handler(request: httpx.Request):
        cap.requests.append(request)
        if error is not None:
            raise error
        if status != 200:
            return httpx.Response(status, json={"type": "error", "error": {"type": "api_error", "message": "boom"}})
        body = json.loads(request.content)
        user = body["messages"][0]["content"]
        companies = json.loads(user)["companies"]
        cap.sent_batches.append([c["ticker"] for c in companies])
        rows = [{"ticker": c["ticker"], "verdict": pick(c["ticker"]), "reason": f"Judged {c['ticker']}."}
                for c in companies]
        if mutate is not None:
            rows = mutate(rows)
        text = raw_text if raw_text is not None else json.dumps({"verdicts": rows})
        events = stream_events(text, stop_reason=stop_reason, model=model, iterations=iterations,
                               input_tokens=input_tokens, output_tokens=output_tokens)
        return httpx.Response(200, content=sse(events), headers={"content-type": "text/event-stream"})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                                 max_retries=0)
    return client, cap


def companies(*tickers, summary="A company that makes things."):
    """Company dicts in the shape `call_batch` takes."""
    return [{"ticker": t, "name": f"{t} Inc", "sector": "Technology", "industry": "Software",
             "market_cap_usd": 1e9, "summary": summary} for t in tickers]


def mandate_config(dna="Invest only in AI companies.", **gate):
    """A valid V5 desk config with the mandate gate on (enforce unless `mode` is given)."""
    from portfolio_config import migrate_config_document
    legacy = {"starting_capital": 1_000_000.0, "ai_driven": True, "default_stop_loss_pct": 8.0,
              "risk_per_trade_pct": 10.0, "max_position_pct": 15.0, "max_positions": 10,
              "enforce_max_positions": True, "strategy_dna": dna,
              "mandate_gate": {"mode": "enforce", **gate},
              "enhanced_trading": {"layer3": {"enable_composition": True, "sector_limit_pct": 40.0,
                                              "correlation_threshold": 0.7, "max_correlated_positions": 3,
                                              "top3_limit_pct": 45.0, "correlation_lookback_days": 60}}}
    return migrate_config_document(legacy)
