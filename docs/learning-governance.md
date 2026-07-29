# Learning governance

MCR learning is now an experiment pipeline, not a live config writer.

## What is live

`data/portfolios/{id}/config.json -> scoring.default_weights` remains the only
weight vector used by the scorer. At cutover, the exact vector is captured once
in `learning/baseline_weights.json`. That baseline is immutable and the learning
code never rewrites `config.json`.

Bayesian and legacy factor-learning results are written to
`learning/weight_candidates.json` as `SHADOW`. Re-running the same evidence is
deduplicated. The old `weight_history.jsonl` files are retained as historical
evidence but are not extended by the governed learner.

## Observation lifecycle

```text
QUARANTINED -> SHADOW -> VALIDATING -> PROMOTED -> RETIRED
                    ^                  |             |
                    +------------------+-------------+
                         explicit re-test only
```

- `QUARANTINED`: legacy/unverified evidence, or evidence from a paused,
  retired, or deleted desk.
- `SHADOW`: a ledger-grounded hypothesis that cannot influence a decision.
- `VALIDATING`: an operator explicitly started independent validation.
- `PROMOTED`: the only state eligible for the PM prompt.
- `RETIRED`: retained audit history with no live influence. A re-test returns it
  to `SHADOW`, never directly to `PROMOTED`.

Reflection is not a lifecycle authority. It can add a shadow hypothesis,
propose a revision as another shadow record, or attach a retirement request.
It cannot delete records or change their state. A promoted record is immutable
to reflection.

Promotion will accept only the typed `PromotionEvidence` produced by Stage 4. Its
status must be exactly `ELIGIBLE_FOR_HUMAN_REVIEW`; its hypothesis ID must match
the learning artifact; it must represent an independent post-freeze future
sample; `auto_promote` must be false; and the effect must be established. Stage
3 then independently rechecks the desk's configured floors: at least 30 graded
future observations, at least three independent validation blocks, at least 95%
outcome coverage, same-DNA provenance, and a named non-model human approval.
A dict of caller-asserted counts cannot impersonate this evidence. A typed
dataclass alone is still forgeable, however, because its discovery sets, event
IDs, and metric values are caller inputs. Stage 4 does not yet expose a verifier
that binds them to one verified evaluation-ledger path/hash chain. Therefore
`VALIDATING -> PROMOTED` currently fails closed even with otherwise eligible
typed evidence. Promotion remains inert until that ledger-bound verifier lands;
there is intentionally no second, weaker validator in Stage 3. The thresholds
remain explicit in every V5 config so the eventual binding cannot silently
weaken them.

## Cross-desk evidence

Cross-DNA transfer is disabled. Shared observations are retained as source-
specific shadow hypotheses. Even a promoted shared observation is hidden unless
the target supplies the same strategy-DNA fingerprint (or a future explicit
policy deliberately allows cross-DNA transfer).

## Migration and recovery

Read-only audit:

```bash
.venv/bin/python scripts/migrate_learning_state.py
```

Apply the reversible metadata migration and capture baselines:

```bash
.venv/bin/python scripts/migrate_learning_state.py --write
```

The migration never writes configs and never deletes an observation. Active or
incubating ledger-grounded legacy observations become `SHADOW`; unverified
observations and observations from absent/paused/retired desks become
`QUARANTINED`. The `learning/` directory and `observations.json` are included in
book backups.
