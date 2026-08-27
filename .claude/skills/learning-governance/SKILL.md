---
name: learning-governance
description: Promotion and evidence rules for MicroCapRebuilder's shadow learning pipeline. Load before promoting a shadow weight candidate, transitioning an observation state, reading or writing evaluation/ledger.jsonl, running migrate_learning_state.py, or changing bayesian_weights / factor_learning / evaluation_runtime.
---

# Learning governance

Learning is **shadow-only.** `bayesian_weights.update_weights_for_portfolio` and
the legacy `factor_learning.apply_weight_adjustments` may capture an immutable
baseline and write `learning/weight_candidates.json` — they **must never mutate
`config.json`.**

## Observation states

`QUARANTINED -> SHADOW -> VALIDATING -> PROMOTED -> RETIRED`

Only a promotion **rebuilt from the desk's semantically verified
evaluation-ledger prefix** and matched to an immutable `PROMOTION_EVIDENCE`
approval event may enter a PM prompt.

## What is not authority

- A `PROMOTED` string is not authority.
- Mutable authorization JSON is not authority.
- **A green hash chain without valid lifecycle semantics is insufficient.**

The named approver must be **non-model**. Config thresholds and same-DNA are
rechecked at **every read**, not once at promotion time. Promotion never mutates
config. Cross-DNA transfer is off.

Reflection can propose shadow hypotheses, revisions, and retirements — it
**cannot** transition or delete them.

## Evaluation ledger

Evaluation is append-only evidence, not trading authority. `evaluation_runtime.py`
observes facts only after their owning lifecycle step; failures must log loudly
but never change analysis, approval, execution, journal, or ingest semantics.

Never hand-edit `evaluation/ledger.jsonl`, reuse a stable event ID for different
facts, fabricate historical cycles, or let telemetry run before a book write is
durable.

Future-outcome grading runs after local-store ingest and may supersede an earlier
missing outcome when its horizon matures.

## Before migrating

Run `scripts/migrate_learning_state.py` **read-only first**, then `--write`.
Full detail: `docs/learning-governance.md`.
