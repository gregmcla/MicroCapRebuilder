# Article-grade code excerpts

All excerpts below are copied from the current checkout on 2026-09-01. Line numbers can drift; retain the function name in any caption. Keep each excerpt short in the final article and explain the invariant it protects.

## 1. Host-minted proposal identity

**Source:** `scripts/ai_allocator.py::_stamp_proposal_ids`

```python
def _stamp_proposal_ids(allocation_data: dict) -> None:
    """Assign immutable IDs to every parsed proposal, BEFORE validation."""
    for key in ("allocation_plan", "sells", "trims"):
        for item in (allocation_data.get(key) or []):
            if isinstance(item, dict):
                # Never trust or preserve an identity emitted by the model.
                # Proposal IDs authorize individual trades downstream, so the
                # application—not untrusted model output—must mint them.
                item["_proposal_id"] = _uuid.uuid4().hex
```

**What it proves:** model output does not supply an authoritative trade identity. The ID is created before validation so rejected proposals can still be audited.

## 2. Prompt composition is itself traced

**Source:** `scripts/ai_allocator.py::_build_allocation_prompt`

```python
def _build_allocation_prompt(... ) -> "tuple[str, list[str]]":
    """Build the full allocation prompt for Claude.

    Returns (prompt, blocks_included) — the manifest of optional blocks that
    actually made it into the prompt, built from the same variables that
    assemble the text so it can never drift from the real headers.
    """

    memory_enabled = bool(state.config.get("memory_enabled", True))
    journal_enabled = bool(state.config.get("journal_enabled", True))
```

**What it proves:** MCR can say which optional context blocks were actually present; it does not prove that a model understood them correctly.

## 3. APPF-style phantom stop containment

**Source:** `scripts/ai_allocator.py::_validate_ai_sells`

```python
if _claims_stop_breach(reasoning) and ticker not in triggered_stop_tickers:
    stop_px = held_stop_map.get(ticker) or 0
    now_px = held_price_map.get(ticker) or 0
    try:
        stop_px, now_px = float(stop_px), float(now_px)
    except (TypeError, ValueError):
        stop_px, now_px = 0.0, 0.0
    # now>stop → phantom (block); now<=stop → genuine (allow);
    # no data → unverifiable (block, audit E9 — no fail-open).
    if stop_px > 0 and now_px > 0 and now_px <= stop_px:
        pass
    else:
        ...
        continue
```

**What it proves:** a model’s natural-language stop claim is checked against host-held position facts, and uncertainty blocks rather than silently permits a sell.

## 4. Human decisions are first-class events

**Source:** `scripts/evaluation_runtime.py::record_human_decisions`

```python
approved = pid in selected
drafts.append(EventDraft(
    portfolio_id=portfolio_id,
    trace_id=trace_id,
    proposal_id=pid,
    event_type=EventType.HUMAN_DECISION,
    occurred_at=occurred_at,
    source="evaluation_runtime",
    event_id=stable_id(trace_id, "human", pid),
    payload={
        "decision": "APPROVE" if approved else "REJECT",
        "operator_surface": source,
    },
))
```

**What it proves:** approve/reject is an explicit operator decision in the modelled lifecycle, not an implied button click.

## 5. Learning proposals start shadow-only

**Source:** `scripts/learning_state.py::record_weight_candidate`

```python
def record_weight_candidate(... ) -> dict[str, Any]:
    """Append/dedupe a SHADOW candidate without touching live config."""
    ...
    candidate = {
        "id": "wgt-" + uuid.uuid4().hex,
        "artifact_type": "weight_candidate",
        "state": LearningState.SHADOW.value,
        ...
        "state_history": [{
            "from": None,
            "to": LearningState.SHADOW.value,
            "actor": algorithm,
            "reason": "candidate generated; no live mutation",
        }],
    }
```

**What it proves:** a candidate is evidence for later review, not a self-executing configuration change.

## Reserve excerpt: parser failure containment

**Source:** `scripts/ai_allocator.py::_parse_json`

```python
decoder = json.JSONDecoder()
try:
    return decoder.raw_decode(clean)[0]
except json.JSONDecodeError as e:
    fixed = re.sub(r",(\s*[}\]])", r"\1", clean)
    try:
        return decoder.raw_decode(fixed)[0]
    except json.JSONDecodeError:
        raise ValueError(
            f"Could not parse JSON from AI response: {str(e)[:100]}"
        )
```

**What it proves:** output formatting defects have a narrow recovery path. It does not authorize the host to reinterpret arbitrary prose as a proposal.
