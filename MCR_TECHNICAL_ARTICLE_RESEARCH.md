# MCR technical article research dossier

**Purpose.** This is a source-grounded research brief and article structure for a technical audience. It is deliberately not article prose. It does not use, quote, or take creative direction from any pre-existing case study. It records what the current repository and retained runtime artifacts support as of 2026-09-01, and labels every important claim by evidence status.

**Evidence key:** **READY** = source and/or retained artifact directly supports the claim; **PARTIAL** = the mechanism exists but the desired result or complete artifact is missing; **EXPERIMENTAL** = shadow-only or explicitly non-authoritative; **NOT SUPPORTED** = do not publish as a factual claim without new evidence; **LEGACY** = historical record, not necessarily current behavior.

**System boundary.** MCR is a multi-portfolio *simulation* system. It has a canonical simulated ledger and a human approval step; it does not place broker orders. Avoid words such as “live trading,” “autonomous trading,” or “execution at a broker.”

## 1. Executive technical description — READY

**Suggested title:** *MCR: A Persistent, Auditable Decision Harness Around an LLM Portfolio Manager*

MCR is best described as a persistent decision system in which deterministic software gathers market and portfolio evidence, an LLM produces a structured allocation proposal, deterministic policy revalidates it, and a human explicitly selects what may enter a simulated ledger. The LLM is not the system’s state store, constraint engine, price authority, or executor. The host owns all four.

Core claim that is supportable: *MCR uses an LLM as a bounded proposer inside a persistent decision-and-evaluation harness, rather than treating model prose as a trade instruction.* Source anchors: `scripts/unified_analysis.py::run_unified_analysis`, `scripts/ai_allocator.py::run_ai_allocation`, `scripts/portfolio_constraints.py`, `scripts/unified_analysis.py::execute_approved_actions`, `scripts/evaluation_ledger.py`.

## 2. Architecture — READY

```mermaid
flowchart LR
  A[CLI / dashboard] --> B[analysis_service]
  B --> C[unified_analysis]
  C --> D[Discovery + data freshness + deterministic scoring]
  D --> E[AI allocator prompt builder]
  E --> F[Provider-routed LLM call]
  F --> G[JSON parse + deterministic validation]
  G --> H[Human selects proposal IDs]
  H --> I[execute_approved_actions]
  I --> J[Fresh price / market-session / drift checks]
  J --> K[Atomic simulated-ledger write]
  K --> L[Journal finalization + evaluation ledger + future grading]
```

`api/routes/analysis.py` intentionally delegates business logic to `scripts/analysis_service.py`; it is not a second analysis implementation. The command surface is also available through `scripts/mcr.py` (19 top-level commands at inspection: analysis, approval/execution, portfolio lifecycle, verification, journal, factor and operational commands). `run_daily.sh` is a disabled legacy refusal, not an unattended execution pipeline.

The primary data/control paths are deliberately separate:

| Concern | Authority | Important non-authority |
|---|---|---|
| Portfolio positions, transactions, snapshots | `scripts/portfolio_state.py` | ad hoc CSV reads/writes |
| Candidate scores/evidence | discovery/scoring in `unified_analysis.py` and `stock_scorer.py` | LLM assertions |
| Proposal identity | application-minted UUID in `ai_allocator._stamp_proposal_ids` | model-supplied IDs |
| Constraints | `portfolio_constraints.py` and allocator/execution validators | model reasoning |
| Fill price | fresh execution quote path | decision/model price, daily-close fallback |
| Approval | dashboard/CLI operator decision | Telegram notification |
| Evaluation | append-only per-desk ledger | model journal prose |

## 3. Agent/runtime harness — READY

This is not a ReAct-style, model-directed tool-use agent. The host gathers context, makes one provider-routed allocator call, parses a JSON object, validates it, and routes it to a human-controlled execution path. The model has no direct filesystem, shell, data-provider, broker, or ledger tool capability in that allocation call.

`scripts/llm_provider.py` normalizes Anthropic and OpenAI responses onto a small contract (`content`, `model`, `usage`, `stop_reason`). Credentials are process-environment only; desk configuration chooses the provider/model but cannot persist keys. The OpenAI Responses path sets `store=False`. `ai_allocator.py` streams reasoning summaries and output progress for the dashboard, but those summaries are observability material—not executable authority.

The harness has explicit failure paths: missing client, prompt construction failure, provider failure, malformed output, and telemetry failure. Allocator failure falls back to the deterministic Layer-1 sell set where applicable; evaluation telemetry is deliberately fail-soft so a logging failure cannot alter the decision or ledger.

## 4. Context engineering — READY

`ai_allocator._build_allocation_prompt` assembles the model input from named blocks and returns the block manifest alongside the prompt. `DecisionTrace` records the exact prompt text, character count, candidate count, held count, and subsequent response/parse/validation steps. This makes prompt composition inspectable rather than inferred after the fact.

The prompt can include strategy DNA, cash/equity/positions, current stop evidence, deterministic candidate scores and supporting facts, sectors, regime/macro context, freshness warnings, risk alerts, factor efficacy, veto feedback, trade/cluster history, and governance-filtered observations. The builder makes the holding price semantics explicit and adds precomputed stop facts; that distinction was a direct repair after APPF (section 8).

Memory is not indiscriminate conversational history. Journal and memory flags can omit it entirely. `reflection.format_observations_block` limits prompt observations, prioritizes ledger-grounded material, labels unverified legacy observations, filters by regime/DNA rules, and treats observations as evidence rather than commands.

## 5. Probabilistic vs. deterministic separation — READY

| Probabilistic/model-owned | Deterministic/host-owned |
|---|---|
| Interpret evidence and strategy DNA | Collect and timestamp evidence |
| Propose buys/sells, reasoning, sizes, thesis | Mint proposal IDs; parse schema |
| Make qualitative trade-offs | Stops, cash, holdings, max positions, integer shares, sector/exposure limits |
| Draft a journal update/reflection candidate | Market-session, price-source, decision-drift, and cross-source checks |
| Suggest learning/reflection operations | Ledger append/hash chain, promotion eligibility, atomic state writes |

This is a defense-in-depth design rather than a claim that model output is reliable. The same constraint semantics are applied before presentation and again under the execution lock. Proposed sales are validated before their proceeds can fund proposed buys (`ai_allocator._validate_allocation`), preventing invalid sells from inflating buy capacity.

## 6. Structured outputs — READY

The allocator prompt requires a JSON allocation object (`allocation_plan` with buys/sells, thesis, cash-after-plan, and a journal draft). `ai_allocator._parse_json` removes fences/preamble, decodes the first complete object, and repairs only a narrow trailing-comma form. It does not “interpret” free-form prose as a trade.

After parsing, `_validate_ai_sells` links each sell to held facts and rejects a fabricated stop claim; `_validate_allocation` applies holdings/cash/caps/universe/side constraints and returns reviewed actions plus rejected claims. Application-minted proposal IDs preserve identity across model output, human selection, execution drops, evaluation events, and traces.

Publishable nuance: structured output makes invalid output *detectable and containable*; it does not make investment reasoning true.

## 7. Approval and autonomy boundary — READY

Analysis proposes. A human must approve or modify specific proposal IDs in the dashboard/CLI before the simulated ledger changes. Unchecked model-approved proposals become explicit audit drops (`user_unchecked`) so human vetoes do not disappear from later analysis. Telegram is a notification/status surface, not approval authority.

`execute_approved_actions` does not trust old analysis state: it rechecks market status, obtains current observed prices, applies price-source and drift controls, revalidates constraints under a lock, then writes positions, transactions, and daily snapshots atomically. The return label should be “simulated fill” or “ledger execution,” not “broker fill.”

## 8. APPF postmortem — READY (historical evidence, current repair verified)

The strongest incident narrative is actually **two related 2026-07-22 failures**, and they should never be collapsed into one:

1. **Context/interpretation fault.** MAX’s prompt rendered `APPF: 4982 shares @ $167.84 ... stop $161.58`. The model treated `$167.84` as an entry price and applied the stated P&L a second time, claiming an approximately `$156.76` price and a stop breach despite the actual price being above the stop. A 4,982-share APPF sell was proposed; the historical record describes a $23,564.86 simulated loss. `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md` records the exact prompt-state ambiguity, the erroneous inference, and the counterfactual outcome.
2. **Execution/temporal-correctness fault.** The same timeline included a pre-market simulated exit booked at $175.00 from a zero-volume print. The regular-session high was $167.85. `AUDIT_2026_07_22.md` calculates a $35,621.27 overstatement and identifies the former 5% cross-source tolerance: Public $175.00 vs. yfinance $167.84 differed by 4.27%, yet Public won.

The repair was architectural, not merely a rewritten prompt: clearer position/stop facts; a deterministic phantom-stop guard (`current > stop => no stop-driven sale`); focused tests in `scripts/tests/test_phantom_stop_breach.py` and `tests/integration/test_execute_pipeline.py`; regular-session cross-source tolerance tightened to 2%; lone Public quotes rejected; explicit market-session policy; bounded one-minute observed off-session prices; decision-vs-execution drift deferral; and execution-time price provenance. Relevant commits include `f3f40d7b`, `c53d3b75`, `e6bcfa1e`, `2defb30a`, and `b9639f65`.

Do not claim the bad decision was vindicated because APPF later fell. The archive reports a then-positive $69,021.65 versus holding; that is outcome luck, not validation of the process.

## 9. State, history, memory, reflection, evaluation — READY

MCR has five distinct persistence concepts:

| Layer | Durable artifact | Role |
|---|---|---|
| Book state | per-desk positions, transactions, daily snapshots | canonical simulated ledger |
| Decision trace | `data/portfolios/{id}/decisions/{trace}.json` | prompt-to-result forensic record |
| Journal | per-desk `journal.md` and pending finalization data | operator/model narrative context, reconciled after execution |
| Evaluation ledger | `evaluation/ledger.jsonl` | append-only lifecycle evidence with hash chain |
| Learning state | observations and weight candidates | shadow/validated evidence, separately governed |

`journal_finalizer.py` rejects the tempting pattern of treating an analyze-time draft as a trade record. It finalizes after known execution or zero-fill outcome, detects/reconciles stale claims, and preserves legacy material as unverified. Reflection emits curation candidates; it cannot make a live rule simply by writing a persuasive explanation.

## 10. Specialized desks — READY

The architecture is a multi-desk system, not a collaborating swarm of agents. Desks share code and some research infrastructure but have distinct IDs, configs, strategy DNA, portfolios, journals, traces, and ledgers. There is no demonstrated inter-agent negotiation or autonomous capital allocation across desks.

At inspection, five desks were active: MAX, Asymmetric Catalyst Hunters, Unloved Microcap Cash Cows, MAX2, and Reality Override. Eight were paused: Quiet Strength, Consensus Lag, MAX Fork, Reinvestment Engines, Trump Signal Desk, Manual Discretion, Five Bets/No Sells, and 2-Day Explosion Ape. Their strategy DNA ranges from catalyst/microcap and cash-flow mandates to aggressive short-horizon experiments and a manual-discretion profile.

Most named current models are Claude Opus variants; Reinvestment Engines is configured for `gpt-5.6-sol`; Reality Override uses `claude-opus-4-6` with high reasoning effort and explicitly disables memory/journal. Missing provider config means the application default is Anthropic, not proof of a special provider route. The article should use 3–5 representative desk cards, not imply every DNA prompt is an independently proven strategy.

## 11. Data pipeline and feature generation — READY

The data path combines exchange/curated/screener universes, metadata/fundamentals, price history, technical and score features, regime/macro context, and per-desk constraints. `StockDiscovery` owns universe construction; `StockScorer` produces deterministic scores/evidence before a candidate reaches the allocator. `data_freshness.py` attaches age, session, scan health, and warnings so unavailable data does not masquerade as current.

MCR uses yfinance and Public.com on distinct price paths, plus local metadata/cache and an opt-in Parquet bar store. The local store is explicitly scan-only (`StockDiscovery._load_universe_from_store`); it may not feed execution, stops/targets, portfolio valuation, benchmark, or macro decisions. That separation is worth an article diagram because it is a concrete anti-stale-data rule.

## 12. Temporal correctness — READY

Freshness is a decision input and a fill invariant, not decorative metadata. `data_freshness.build_freshness_context` represents as-of time, age, market status and degraded/stale warnings. A silent full price-fetch failure was repaired so `fetch_prices_batch()` partitions requested tickers into prices and failures; the corresponding focused regression suite is `scripts/tests/test_fetch_failures.py`.

At execution, regular hours require a cross-validated current quote path. Outside regular hours, execution is blocked unless a human/caller or desk policy explicitly allows it, and then only a timestamped one-minute observation is eligible. Daily closes and stale display caches cannot become a fill. A default-on decision-drift guard defers a materially changed proposal for re-review.

## 13. Evaluation — READY for machinery; PARTIAL for performance conclusions

`evaluation_ledger.py` defines lifecycle events (cycle, board/gates, menu, model proposal, validation, human decision, execution/fill, counterfactual, hypothesis/promotion, close), validates semantics, hashes events, serializes under a file lock, and supports idempotency. `evaluation_runtime.py` writes those events from the analysis/execution path. `counterfactual_grader.py` grades regular-session horizons with explicit missing outcomes; `shadow_bench.py` compares selections/omissions against benchmark framing.

This supports claims about instrumentation and future learnability. It does **not** currently support a headline claim of alpha, calibrated probability, or statistically established model superiority. Any article metric must state the desk, date range, denominator, benchmark, horizon, missing-data handling, and whether it came from an immutable ledger prefix.

## 14. Counterfactual and shadow testing — EXPERIMENTAL

The repository contains a real counterfactual grader and shadow benchmark machinery. It can record hypothetical outcomes for recommended/bypassed candidates at stated horizons, but it is not a substitute for a randomized experiment and does not prove a strategy’s causal edge. Data availability, selection policy, market regime, and shared candidate-set bias remain confounders.

Best article framing: “MCR has a counterfactual observation layer designed to prevent unexecuted recommendations from vanishing,” not “MCR has proven counterfactual alpha.”

## 15. Flight recorder / observability — READY

`scripts/decision_trace.py::DecisionTrace` stores ordered typed steps, including prompt composition, model call metadata, parse/validation, results, and execution continuation. The retained state currently contains 238 decision-trace files and 13 per-desk evaluation ledgers. `analysis_progress.py` supports live progress/theater presentation, while the ledger supplies durable evidence.

The flight recorder asset set should include one redacted trace timeline, the evaluator event chain, one execution quote-provenance record, and a trace-to-proposal-ID lineage diagram. Never publish credentials, raw private portfolio balances, or every full prompt by default.

## 16. One complete real trace — PARTIAL / NOT SUPPORTED for publication today

The retained repository has a good **analysis** trace but no currently discoverable single lifecycle trace containing both `HUMAN_DECISION` and `FILL_RECORDED` events. A direct search of all current per-desk ledgers found neither event type. Therefore a complete “candidate → prompt → reasoning → proposal → validators → human decision → execution → outcome → evaluation” narrative cannot honestly be reconstructed from the checked-in/current retained artifacts alone.

Closest concrete artifact: `data/portfolios/reality-override/decisions/reality-override_20260831_133541_99a7.json`. It records regime/risk/scoring, a 136-candidate prompt, zero held positions, a `claude-opus-4-6` call lasting 237,451 ms, parse and validation, and a zero-action result. It proves the analysis harness and trace schema, not end-to-end human/execution/outcome lineage.

**Publication gate:** select a non-sensitive trace whose ledger has the matching trace/proposal IDs, explicit human decision, execution/fill record, and a completed counterfactual/realized horizon. If no such trace exists, build a labeled synthetic/replay walkthrough and call it synthetic—never present it as a real decision.

## 17. Invariant and failure-containment table — READY

| Invariant | Enforcement point | Failure behavior |
|---|---|---|
| Model cannot mint authoritative identity | `_stamp_proposal_ids` | host ID replaces model identity |
| Stop claim must match held facts | `_validate_ai_sells` | reject phantom sell |
| Invalid sell cannot fund buy | `_validate_allocation` | validate sells first |
| No automatic off-session fill | `execute_approved_actions` | block unless explicit policy/override |
| Daily close never becomes off-session fill | execution quote selection | defer/drop when only invalid data exists |
| Material decision-price drift changes trade | default-on drift guard | defer for re-review |
| Operator veto is durable | execution audit drop + evaluation | capture unchecked proposal |
| Multi-file book update is all-or-nothing | `_atomic_state_writes` | atomic/locked write path |
| Evaluation cannot trade | fail-soft telemetry boundary | log error, decision continues |
| Learning cannot silently mutate config | `learning_state`, promotion evidence | shadow then human-gated review |

## 18. Incident evolution — READY where cited; avoid invented history

Use a compact timeline with primary artifacts:

1. **APPF false stop + invalid pre-market fill (2026-07-22):** section 8.
2. **Silent price-fetch failure:** price/failure partition and failure-aware behavior; test `test_fetch_failures.py`.
3. **Stale/thin scan presented as healthy:** `data_freshness.py` and `scripts/tests/test_scan_health.py` introduce content-aware scan health and degraded coverage signaling.
4. **Journaling ahead of actual outcome:** `journal_finalizer.py` and `tests/integration/test_journal_roundtrip.py` make journal update post-execution/reconciliation, not an analyze-time assertion.
5. **Malformed model response / fallback ambiguity:** `_parse_json` extracts the first complete JSON object; allocator failure is explicitly classified as mechanical fallback and logged rather than quietly described as a model decision.

For each incident, publish: trigger, incorrect assumption, detector, user/system impact, specific code/test repair, and residual risk. Do not summarize them as “the system learned”; in most cases engineers added a deterministic invariant.

## 19. AI-assisted engineering metrics — NOT SUPPORTED

The repository proves active, iterative engineering but does not provide a clean attribution dataset for “AI-built percentage,” hours saved, defect rate versus non-AI work, or deployment velocity attributable to a model. It contains 1,033 commits from the first commit on 2025-08-07 through 2026-08-27, 123 top-level Python scripts, 19 API-route modules, 89 dashboard TS/TSX files, and 2,021 collected tests. Those are scope/activity figures, not AI-productivity causal metrics.

If Greg can supply dated engineering logs or a carefully scoped work-sample analysis, label it as self-reported methodology and separate it from repository-measured facts.

## 20. Operating system around the agent — READY

The human operating system is: select a desk; run analysis; inspect candidates/proposals and evidence; approve/modify/reject exact proposal IDs; execute simulated actions; review ledger/journal/trace; let later evaluation and governed reflection produce evidence for future review. The dashboard and CLI are both first-class interfaces. Local API/Vite/Telegram processes are started through scripts, bound to `127.0.0.1`; the public-facing API is not an internet service.

This is an operator-in-the-loop control room, not a black-box automation. The strongest human-computer-interaction angle is the deliberate preservation of dissent: a rejected proposal is data, not a missing event.

## 21. Testing — READY

The exact test collection on 2026-09-01 is **2,021 tests** (`.venv/bin/python -m pytest --collect-only -q tests/ scripts/tests/`). Focused high-risk regression run: **102 passed** in 12.84 seconds across `test_execute_pipeline.py`, `test_execute_market_gate.py`, `test_phantom_stop_breach.py`, and `test_fetch_failures.py`.

Useful test groups:

- `scripts/tests/test_phantom_stop_breach.py`: fake stop logic and APPF-style held facts.
- `tests/integration/test_execute_market_gate.py`: closed/pre-market policy, no daily-close fill, drift deferral.
- `tests/integration/test_execute_pipeline.py`: atomic execution and double-call race.
- `scripts/tests/test_decision_trace.py`, `test_evaluation_ledger*.py`: trace durability and lifecycle semantics.
- `tests/integration/test_journal_roundtrip.py`, `scripts/tests/test_journal_finalizer.py`: no premature journal claims; reconciled memory.
- `scripts/tests/test_reflection.py`, `test_promotion_evidence.py`, `test_learning_state.py`: shadow-only learning and no auto-promotion.

Test caveat: this verifies code paths and fixtures, not market performance, actual broker behavior, or provider reliability under production load.

## 22. Adaptive / Bayesian / learning approaches — READY for governance, EXPERIMENTAL for efficacy

MCR contains adaptive evidence infrastructure: factor-efficacy calculations, observations, reflection, weight candidates, and promotion evidence based on post-freeze outcomes and moving-block bootstrap intervals. `promotion_evidence.py` refuses to auto-promote; it checks future-only observations, provenance overlap, coverage, and independent blocks. `docs/learning-governance.md` requires a human approval gate and current config stays protected from shadow candidates.

This is governed, evidence-seeking adaptation—not an online self-tuning system with demonstrated Bayesian convergence. Avoid calling it Bayesian unless the article is discussing the bootstrap/evidence mechanics precisely; the prominent mechanism is shadow candidate evaluation with human-gated promotion.

## 23. What did not work — READY

- Ambiguous compressed position text caused a model to manufacture a stop breach.
- A permissive price-source comparison and no session boundary allowed an impossible simulated price.
- A decision-time journal draft could become false history before a fill was known.
- A price pipeline can fail “successfully” by returning no prices unless every requested symbol has an accounted outcome.
- Reflection/model output is insufficient authority to alter live scoring configuration.
- Historical outcome can reward an invalid decision by chance; outcome alone is not process validation.

This section should be written as engineering lessons and residual safeguards, not a victory lap.

## 24. Unsolved / weakly evidenced areas — READY

1. No current retained, complete end-to-end trace is available for publication (section 16).
2. No broker integration exists, so execution realism, liquidity, spread, impact, and order routing are not validated as live execution.
3. Counterfactual evaluation is not randomized and cannot establish causal alpha on its own.
4. There is no current performance-efficacy report sufficient for a strategy-return claim across desks.
5. Provider behavior, long-context failure rates, and calibration are not measured in a publishable experiment here.
6. Public/third-party market data can still be missing, delayed, or malformed; containment reduces, not eliminates, uncertainty.
7. Prompt traces can be large and contain portfolio-sensitive context; publication needs a redaction protocol.

## 25. Self-evolving harness readiness — PARTIAL

Ready components: typed decision traces, append-only evaluation events, post-freeze outcome grading, shadow observations/weights, promotion evidence, and explicit human authorization. These make proposed changes inspectable and potentially replayable.

Missing components for a true self-evolving harness: automated generation of harness/code changes, a sandboxed replay simulator with frozen datasets, regression/golden-trace gates for proposed changes, change-impact evaluation across desks, rollback/approval workflow for code/prompt changes, and an experiment registry that can distinguish discovery from validation. Present this as a credible roadmap, not a feature already delivered.

## 26. Strongest publishable claims — READY

1. An LLM can be used as a bounded proposer while deterministic software retains authority over state, constraints, prices, execution, and audit records.
2. The hard part is temporal and semantic correctness at the handoff points, not merely getting a model to emit JSON.
3. Persistent traces plus lifecycle evaluation make postmortems more concrete than prompt-only demos.
4. Human rejection should be captured as evidence, not treated as an absence of data.
5. Learning systems require provenance, future-only evidence, and explicit promotion gates to avoid narrative-driven self-modification.

## 27. Claims the article must not make — READY

- “Autonomous live trading system” or “broker execution.”
- “Proven alpha,” “outperforms,” “beats the market,” or any return claim without a frozen, complete metric specification.
- “The model decided safely” without naming the deterministic guard that constrained it.
- “Self-improving” as shorthand for automatic production changes.
- “Complete audit trail” until a real trace with human/fill/outcome links is selected and verified.
- “Multi-agent collaboration” when the evidence shows independently configured desks, not agent-to-agent coordination.
- “APPF was a successful decision” because a later price moved in its favor.

## 28. Technology stack and codebase shape — READY

Python/FastAPI/Pydantic backend; React 19, TypeScript, Vite, TanStack Query, Zustand, and Tailwind dashboard; pandas/numpy/PyArrow data tooling; yfinance and Public.com price integrations; Anthropic and OpenAI SDK paths; local files/JSONL/CSV/Parquet persistence; pytest. The current codebase has 149,176 lines across the inspected source/test roots, 1,033 commits, and the test count above. State these counts with their measurement scope and date.

Agent legibility comes from explicit architecture documents (`PROJECT_STATE.md`, `AGENTS.md`), typed boundaries, named invariants, tests, provider abstraction, traces, and a clear data-authority module. Caveat: source comments and historical docs can be stale; current source and tests are the authority when they conflict.

## 29. Article-grade code excerpt candidates — READY

Use short, annotated excerpts—not file dumps:

| Excerpt | Why it earns space | Source |
|---|---|---|
| Host-minted proposal ID | authority does not come from the model | `ai_allocator._stamp_proposal_ids` |
| Prompt builder returns a block manifest | inspectable context engineering | `ai_allocator._build_allocation_prompt` |
| First-complete-object parser | structured-output containment | `ai_allocator._parse_json` |
| Phantom-stop rejection | APPF lesson becomes invariant | `ai_allocator._validate_ai_sells` |
| Explicit off-session policy / no daily-close promotion | temporal correctness | `unified_analysis.execute_approved_actions` |
| Atomic book-write context manager | ledger integrity | `unified_analysis._atomic_state_writes` |
| Immutable event schema/hash chain | evaluation evidence | `evaluation_ledger.EventType` and append path |
| Future-only promotion evidence | no narrative-only learning | `promotion_evidence.assess_promotion` |

Target 12–30 lines per excerpt, with a one-sentence “what can still go wrong” annotation. Do not include keys, full DNA prompts, raw long model responses, or private balances.

## 30. Visual assets and diagrams — READY as a production plan

1. **Architecture flow:** section-2 flowchart; redraw in publication style.
2. **Authority boundary graphic:** model proposer versus deterministic host versus human operator.
3. **APPF two-failure timeline:** prompt ambiguity → false stop proposal; independently, zero-volume pre-market print → invalid fill; repair layers beneath each.
4. **Trace waterfall:** real Reality Override analysis trace with durations (48.533s scoring, 33.615s prompt assembly, 237.451s model call, 80ms parse, 50ms validation), visibly labeled “zero-action analysis trace.”
5. **Lifecycle/event diagram:** proposal UUID joins trace, human decision, fill/drop, journal finalization, and counterfactual events.
6. **Learning governance state machine:** discovery → SHADOW → VALIDATING → human-approved promotion or retirement; no direct config mutation.
7. **Data provenance map:** scan-only local bars versus decision data versus execution quote sources.

Source assets to capture/redact: `decision_trace.py` JSON schema, `evaluation_ledger.py` event schema, dashboard `JournalPane.tsx` / `OperationsLedger.tsx`, APPF historical audit text, and targeted test names. No existing case-study visuals are inputs.

## 31. Final article fill-in outline

| Section | Article job | Evidence status | Required asset / gate |
|---|---|---|---|
| Thesis | Define bounded LLM decision harness | READY | authority-boundary diagram |
| System walkthrough | Walk input to simulated ledger | READY | architecture flow |
| Context and structured decision | Show why prompt is inspected, not trusted | READY | prompt manifest + parser excerpt |
| APPF | Demonstrate semantic and temporal failure modes | READY | two-failure timeline + repair excerpts |
| Human control | Explain proposal-level approval/veto | READY | lifecycle diagram |
| Persistent state/evaluation | Show trace, journal, ledger separation | READY | annotated artifacts |
| Specialized desks | Explain configuration isolation | READY | 3–5 desk cards, no performance claims |
| Learning | Explain shadow and promotion governance | PARTIAL | state machine; label efficacy unproven |
| Real trace | Make the abstract system concrete | NOT SUPPORTED today | verified trace with human/fill/outcome linkage |
| Limits/roadmap | State simulation and evidence gaps plainly | READY | short limitation box |

Recommended narrative order: thesis → system boundary → one decision lifecycle → APPF → engineering invariants → observability/evaluation → learning governance → limits and next-harness roadmap. The real-trace section is a publication blocker, not a place to improvise.

## 32. Questions only Greg can answer (maximum 12)

1. Who is the primary article audience: AI-systems engineers, discretionary investors, operators, prospective employers, or a mixed technical audience?
2. Which non-sensitive real decision, if any, may be used as the complete trace once its human/fill/outcome lineage is verified?
3. May the article name desk IDs and strategy DNA verbatim, or should they be anonymized/abstracted?
4. What simulated-capital disclosure language do you want at the top and near every execution-related visual?
5. Which model/provider cost, latency, and usage data may be published, if any?
6. Is there a frozen performance report you are willing to stand behind, with date range, benchmark, and denominator? If not, the article should make no performance claim.
7. Which changes were materially AI-assisted, and what contemporaneous evidence supports any quantified productivity claim?
8. May the APPF dollar figures and ticker be published, or should the incident be anonymized while retaining the mechanism?
9. What is the intended disposition of the article—public post, technical portfolio artifact, interview material, or internal design document?
10. Which screenshots/artifacts can be shared after redaction, and who approves the redaction?
11. Do you want the strongest framing to be “AI decision systems,” “human-in-the-loop simulation,” or “engineering reliable LLM harnesses”?
12. What future milestone would make the self-evolving-harness section a committed roadmap rather than a research direction?

## Research provenance and verification record

- Repository state was read-only; existing dirty worktree and portfolio runtime data were not modified.
- Architectural orientation used the existing Graphify graph, but all publishable claims above were checked against current source, tests, configs, runtime artifacts, or historical audit records.
- Test collection: `MCR_DATA_DIR=<temporary isolated dir> PYTHONPATH=scripts .venv/bin/python -m pytest --collect-only -q tests/ scripts/tests/` → 2,021 collected.
- Focused regression run: `tests/integration/test_execute_pipeline.py`, `tests/integration/test_execute_market_gate.py`, `scripts/tests/test_phantom_stop_breach.py`, and `scripts/tests/test_fetch_failures.py` → 102 passed, 60 warnings, 12.84s.
- Counts and retained-artifact observations are a 2026-09-01 snapshot, not a claim about future repository state.
