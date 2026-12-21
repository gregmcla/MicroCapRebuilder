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

Promotion accepts only `LedgerBoundPromotionEvidence` rebuilt from the source
desk's actual `evaluation/ledger.jsonl`. The artifact binds the hypothesis and
artifact IDs, frozen discovery facts, future validation event IDs, calculation
settings, and the exact ledger-prefix sequence/hash. Stage 3 reproduces that
artifact from the verified hash chain, then independently rechecks the desk's
configured floors: at least 30 graded future observations, at least three
independent validation blocks, at least 95% outcome coverage, same-DNA
provenance, and a named non-model operator approval. A caller-authored dict or
an unbound or tampered dataclass cannot authorize promotion.

Approval appends a stable-ID `PROMOTION_EVIDENCE` event to that same ledger with
`decision=APPROVE`, the approver, source DNA, observation fingerprint, artifact
ID, bound prefix, and all evidence event IDs. The observation stores the event
ID/hash as a convenience, not as authority. Every prompt assembly re-reads the
real source config and semantically verified ledger, rebuilds the artifact,
rechecks current thresholds and DNA, and requires that immutable approval event
to match exactly. A hand-edited `PROMOTED` string or mutable authorization blob
remains inert. Promotion never changes `config.json`, never happens
automatically, and model/reflection actors cannot approve or transition records.

Weight candidates retain their own ledger-input provenance and do not need an
observation `stats_source` field. All other promoted observations must carry
`stats_source=ledger` and name their source desk.

## Operator approval

Separately from promotion, the desk's operator can approve a lesson for that desk's
PM, and demote it again, from the Learning view (Greg, 2026-11-06; no lesson had ever
been promoted). It is a person's judgment rather than evidence: it never changes a
lesson's state, never touches the evaluation ledger, and is labelled in the PM's brief.
It reaches the PM only while Memory is on. It lapses if the lesson's wording or the
desk's strategy DNA changes, and a retired lesson can't use it. Reflection cannot
grant it, and its revisions arrive as new unapproved records. Decisions are appended
to `lesson_decisions.jsonl` in the desk (`scripts/lesson_decisions.py`).

The Learning view shows each lesson's trade count (`sample_size`: the closed trades in the
desk's `post_mortems.csv` for the tickers the lesson cites, when `stats_source` is `ledger`;
labelled as the model's own number otherwise; nothing when absent). Records on the same desk
with identical wording (ignoring case, spacing and end punctuation) and the same regime show
as one row, led by the first record in the API's order. That is display only: every record
stays stored, and Approve or Demote changes exactly the row's one record, never its copies.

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
`QUARANTINED`. The `learning/` and `evaluation/` directories plus
`observations.json` are included in book backups, preserving mutable lifecycle
state and immutable promotion authority.
