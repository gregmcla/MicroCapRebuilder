# Full-system remediation — 2026-07-29

## Outcome

MCR remains a manual, simulated multi-portfolio system: a person starts analysis,
chooses which proposed trades to approve in the dashboard, and no broker receives
an order. The remediation did not change that operating model. It changed whether
the system can prove that its decisions, executions, journals, and later learning
are grounded in the same facts.

The central repair was to replace loosely connected narrative and configuration
conventions with an evidence chain:

```mermaid
flowchart LR
    A["Current market and ledger facts"] --> B["Scored board"]
    B --> C["Deterministic candidate gates"]
    C --> D["PM proposal with typed evidence"]
    D --> E["Deterministic risk validation"]
    E --> F["Human selects exact proposal IDs"]
    F --> G["Atomic simulated execution"]
    G --> H["Journal finalized from actual fills"]
    G --> I["Hash-chained evaluation ledger"]
    I --> J["Future outcome grading"]
    J --> K["Shadow learning hypothesis"]
    K --> L["Independent validation"]
    L --> M["Human-approved promotion evidence"]
    M --> N["Eligible PM context"]
```

No model output is treated as execution truth, risk authority, or permission to
teach future portfolio managers merely because the prose sounds confident.

## What the audit found

The newly created portfolio exposed system-wide seams rather than portfolio-only
problems:

- Lifecycle state was split across old paper/live concepts and registry status.
- The model could propose trades from stale or incomplete evidence and use prose
  to claim mandate fit.
- Generic allocation language could pressure a desk to deploy cash even when its
  DNA did not call for it.
- Several limits were prompt instructions rather than deterministic constraints.
- Proposal approval was not anchored tightly enough to immutable proposal IDs.
- Journals could describe intended trades before execution, creating phantom
  history when a proposal was rejected or failed.
- Learning could overreact to tiny samples and historically had paths capable of
  influencing configuration without independent evidence.
- Outcomes, counterfactuals, and operator decisions were not captured as one
  verifiable lifecycle, so the system could not reliably distinguish PM skill,
  gate effects, execution effects, and market movement.
- Cron jobs simply missed their work when the laptop slept.
- Several dashboard counters and status labels looked authoritative without
  matching backend truth.

## Repairs

### 1. One lifecycle and one ledger per desk

Each desk now has one canonical simulated ledger. `data/portfolios.json` is the
only lifecycle authority:

| Status | Analyze | Execute | Fleet aggregates |
|---|---:|---:|---:|
| `active` | yes | yes, after human approval | yes |
| `incubating` | yes | no | no |
| `paused` | no | no | no |
| `retired` | no | no | no |

The retired paper/live toggle and paper-mode data were removed. “Live” in this
project means an active simulated desk; it does not mean broker connectivity.

### 2. Configuration became a validated contract

All registered desk configs were migrated to the canonical schema. Lifecycle is
not duplicated into those configs. Risk and allocation fields are parsed and
validated before use, so a misspelled or structurally invalid field fails visibly
instead of becoming decorative prose.

### 3. Proposals became immutable objects

Proposal IDs are minted by MCR immediately after model output is parsed, before
validation. Rejected and malformed proposals keep their identities. The dashboard
approves exact proposal IDs, so execution cannot silently substitute a revised
ticker, side, quantity, or rationale behind an earlier approval.

```mermaid
sequenceDiagram
    participant PM as PM model
    participant MCR as MCR parser/validator
    participant U as Human operator
    participant X as Simulated execution
    PM->>MCR: Raw proposals
    MCR->>MCR: Mint immutable IDs
    MCR->>MCR: Validate evidence and constraints
    MCR->>U: Accepted proposals plus rejected audit trail
    U->>MCR: Selected proposal IDs
    MCR->>MCR: Revalidate under execution lock
    MCR->>X: Execute selected, still-valid proposals
    X-->>MCR: Actual fills or truthful failure
```

### 4. Risk limits became deterministic

The same constraint engine runs during analysis and again immediately before
execution. It evaluates sells before buys and reasons cumulatively across the
selected batch. It enforces configured limits such as position count and size,
cash, invested exposure, loss budget, sector exposure, top-three concentration,
and correlation. Existing over-limit positions may be held or reduced; the engine
does not force a destructive cleanup merely because a tighter policy is introduced.

This separates responsibilities cleanly:

- The model decides what it prefers.
- Deterministic code decides what is allowed.
- The human decides which allowed proposals to execute.

### 5. Mandate fit now requires typed evidence

The model receives compact, current evidence catalogs for candidates and held
positions. A claim that an idea fits a desk must cite admissible facts using typed
references. MCR validates the reference, freshness, symbol, field, and value. Model
confidence is descriptive only; it cannot replace evidence or bypass a constraint.

Seed tickers remain a portfolio-creation aid. They do not become permanent
watchlist privileges or a gate bypass.

### 6. Journals now describe reality after execution

The journal keeps incubating research as working memory, clearly marked
`RESEARCH — EXECUTION DISABLED` where appropriate. Transactional prose is finalized
only after the cycle resolves. The finalizer reads actual fills and records one of
the truthful outcomes, including intentional hold, validation rejection, operator
rejection, partial fill, execution drop, or system fallback.

Legacy journal prose is left untouched for auditability but is not trusted as
transaction fact. The execution record comes from the ledger. Recovery records
are atomic and keyed per trace so one failed finalization cannot overwrite another.

### 7. Learning became an experiment, not a config writer

Adaptive output is quarantined behind a lifecycle:

```mermaid
stateDiagram-v2
    [*] --> QUARANTINED
    QUARANTINED --> SHADOW
    SHADOW --> VALIDATING
    VALIDATING --> PROMOTED
    PROMOTED --> RETIRED
    RETIRED --> SHADOW: explicit retest
    PROMOTED --> SHADOW: evidence no longer verifies
```

The scorer continues to use the config’s frozen baseline weights. Learners may
write shadow candidates and hypotheses but may not mutate config. Promotion
requires evidence rebuilt from the source desk’s semantically verified evaluation
ledger, sufficient future observations and validation blocks, adequate outcome
coverage, matching strategy DNA, and a named non-model approval recorded as an
immutable ledger event. The system re-verifies those facts every time promoted
context is read. A hand-edited `PROMOTED` label has no authority.

### 8. Evaluation became independent and append-only

MCR now records the whole decision funnel, not only executed winners:

```mermaid
flowchart TD
    U["Full scored universe"] --> G["Gate survivors"]
    G --> P["Model proposals"]
    P --> V["Validator survivors"]
    V --> O["Human-approved proposals"]
    O --> F["Actual fills"]
    F --> R["Future returns and outcomes"]
    U -. counterfactual cohorts .-> R
    G -. counterfactual cohorts .-> R
    P -. counterfactual cohorts .-> R
    V -. counterfactual cohorts .-> R
```

The hash-chained ledger preserves malformed/rejected proposals, exact cohorts,
fallback origin, human decisions, execution dispositions, and later outcome
revisions. BUY outcomes use positive direction; SELL/TRIM outcomes use negative
direction. Coverage is measured by decision weight as well as count, and an outcome
that was initially unavailable can be superseded when it matures. Ledger readers
and writers lock consistently, batches are atomic, and retries reuse stable IDs for
the same facts while rejecting ID reuse for different facts.

This creates the basis for answering questions that narrative alone cannot:

- Did the PM add value relative to the board it saw?
- Did a gate remove good ideas or bad ones?
- Did validation improve the proposal set?
- Did the operator’s selections help?
- Did execution or missing data change the result?
- Does a learning hypothesis survive independent future samples?

### 9. Laptop sleep no longer silently skips maintenance

Installed cron remains useful when the Mac is awake, but startup catch-up detects
missed maintenance after sleep. It can back up books, ingest missing market-store
sessions, refresh stale watchlists, and repair missing snapshots. Catch-up does not
start an analysis, approve a trade, or execute one.

The final restart exposed one more failure mode: the old bare `mkdir` overlap lock
could survive a killed scan forever, while each catch-up skipped with exit 0 and
reported the skipped work as healthy. Scan/ingest locks now record their owner PID,
recover dead or old ownerless locks safely, defer live overlap with a distinct
nonzero code, and surface that deferral as degraded operator health.

### 10. Operator surfaces became truthful

The dashboard now derives counts and states from backend facts, removed fake or
hard-coded status fallbacks, and passes lint/build checks. The unused Overview/Daily
Digest “GScott’s Read” narrative was removed. Portfolio journals, decision traces,
the Intelligence Brief, and operational logs remain because they serve different
purposes.

The final fleet scan also retired the generic `universe < 150` degradation reason.
It treated an intentionally narrow strategy (quiet-strength: 89 names, 92% bar
coverage) as a data outage. Health now relies on the Scan Contract's absolute
coverage catastrophe floor plus each desk's own trailing coverage/scoring norms;
real discovery errors, board preservation, thin active boards, stalls, and coverage
collapses remain visible.

## Deliberate non-goals

The following were explicitly left out of this remediation:

- API authentication, LAN exposure, and other local-protection work.
- A broad rewrite of the unused manual Buy/Sell/Close-All controls.
- Python dependency vulnerability auditing.
- Broker execution; MCR remains simulated.

These exclusions do not weaken the canonical dashboard analyze/approve path fixed
here. They prevent unrelated work from obscuring the system-of-record repairs.

## The resulting trust model

| Question | Authority |
|---|---|
| Is the desk allowed to participate? | `data/portfolios.json` lifecycle |
| What strategy and limits apply? | Validated desk config |
| What facts did the model see? | Typed evidence catalogs + evaluation ledger |
| What did the model propose? | Server-ID-stamped proposal events |
| Was the proposal allowed? | Deterministic validator/constraint events |
| What did the human approve? | Exact selected proposal IDs |
| What actually happened? | Canonical simulated transactions/positions ledger |
| What may the journal call a trade? | Post-resolution finalizer using actual fills |
| What may influence future PMs? | Currently verified, ledger-backed promotion |

The practical result is not that the model can never be wrong. It is that MCR can
now preserve what was known, what was proposed, what was rejected, what a person
approved, what executed, and what happened later—without allowing one layer’s prose
to impersonate another layer’s facts.
