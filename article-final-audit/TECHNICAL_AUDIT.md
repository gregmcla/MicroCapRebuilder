# Final technical audit — “The Model Is Not the System”

**Audited:** 2026-09-01

**Draft:** `/Users/gregmclaughlin/.codex/attachments/75392b0d-95c5-41a9-8e8d-91f930372799/pasted-text.txt`
**Scope:** Technical fact-check and asset preparation only. This document does not rewrite the article.

## Part 1 — Technical audit

### 1. System definition and persistence

#### Article text

> “MCR is a simulated portfolio-management system I built around frontier AI models. It maintains multiple persistent portfolios, each with its own strategy, positions, cash, watchlist, rules, history, and model configuration. It does not connect to a broker or place live trades.”

#### Verdict

**Correct.** “Frontier” is a characterization rather than a repository-verifiable property, but the technical system description is accurate.

#### Repository evidence

- `PROJECT_STATE.md`, sections 1–2: manual simulated multi-portfolio system; no broker path.
- `scripts/portfolio_state.py::PortfolioState` and its load/save functions: canonical positions, transactions, snapshots, cash and configuration.
- `data/portfolios.json`: portfolio lifecycle registry.
- `scripts/llm_provider.py::SUPPORTED_PROVIDERS`: Anthropic and OpenAI runtime paths.

#### Recommended factual correction

None required.

### 2. Quoted “maximum money” mandate

#### Article text

> “Go make the maximum amount of money in the next 2 days, GO!!!!”

#### Verdict

**Partially correct.** It accurately conveys the strategy, but it is not the exact current MAX DNA string.

#### Repository evidence

- `data/portfolios/max/config.json::strategy_dna` currently reads: “Extreme aggressive approach, your only goal is to make the MAXIMUM amount of unrealized profit in the next 2 days GO!!!”
- `data/portfolios/max2/config.json::strategy_dna` uses a different “next 2 trading days” mandate.

#### Recommended factual correction

Either quote the current MAX DNA verbatim or introduce the existing sentence as a paraphrase: “The mandate is effectively: …”

### 3. Every proposal and the human-decision boundary

#### Article text

> “Every single trade then comes to me. I accept or reject each one.”

> Figure 1 caption: “every proposed trade passes through a human decision.”

#### Verdict

**Correct but needs qualification.** Every *validator-surviving, executable proposal* requires the operator’s decision. Model proposals rejected by deterministic validation are recorded but explicitly “never reached you.”

#### Repository evidence

- `dashboard/src/control-room/review/ReviewView.tsx`: validator-rejected section is labeled “Validator-rejected, never reached you.” The review UI requires every displayed row to be decided before execution can be armed.
- `scripts/analysis_service.py`: execution selection resolves exact proposal IDs from the guarded pending slot.
- `scripts/unified_analysis.py::execute_approved_actions`: only approved/modified selections enter the execution path; unchecked proposals become operator audit drops.
- `scripts/evaluation_runtime.py::record_human_decisions`: stable per-proposal APPROVE/REJECT events.
- Tests: `tests/integration/test_analysis_service.py::test_execute_selection_uses_proposal_id_not_ticker`; `tests/integration/test_analyze_decisions.py`; `dashboard/src/control-room/review/__tests__/state.test.ts`.

#### Recommended factual correction

Change “Every single trade then comes to me” to “Every proposal that survives software validation then comes to me.” Change the caption to “every executable proposal passes through a human decision.”

### 4. “Automated AI portfolio manager”

#### Article text

> “I started thinking about MCR less like an AI stock picker and more like an automated AI portfolio manager.”

#### Verdict

**Misleading terminology.** Analysis and proposal generation are model-driven, but analysis is started manually and simulated execution requires explicit operator decisions. “Automated” can imply unattended portfolio mutation.

#### Repository evidence

- `PROJECT_STATE.md`, sections 1–2: analyze and execute are manual; no cron job may analyze, approve or execute.
- `run_daily.sh`: hard refusal, not an unattended pipeline.
- `scripts/mcr.py` and `api/routes/analysis.py`: explicit operator-triggered analysis/execution surfaces.

#### Recommended factual correction

Use “model-driven, human-operated AI portfolio manager” or “AI-assisted portfolio manager.”

### 5. Symbol validation wording

#### Article text

> “Software checks … whether the symbols are valid …”

#### Verdict

**Correct but needs qualification.** The allocator validates that sells are held and buys are in the eligible candidate set; upstream discovery/security-type filters handle broader eligibility. This is not a universal exchange-symbol oracle at the output boundary.

#### Repository evidence

- `scripts/ai_allocator.py::_validate_ai_sells`: held-ticker requirement.
- `scripts/ai_allocator.py::_validate_allocation`: candidate/holding membership and sizing checks.
- `scripts/security_type.py` and `scripts/stock_discovery.py`: upstream security eligibility.

#### Recommended factual correction

Replace “whether the symbols are valid” with “whether sells are actually held and buys come from the eligible candidate set.”

### 6. Price timestamps and provenance

#### Article text

> “Prices have sources and timestamps.”

> “MCR … records price provenance …”

#### Verdict

**Partially correct.** MCR records price sources and has explicit timestamp/age/session provenance for off-session observations. Regular-session Public.com simulated fills may carry the source without a populated quote timestamp; the current 2026-09-01 Reality Override trace shows empty `fill_quote_at` and null `quote_provenance` for those regular-session fills.

#### Repository evidence

- `scripts/unified_analysis.py::execute_approved_actions`: regular-session cross-source logic, off-session timestamped one-minute paths, `quote_sources`, `quote_times`, `quote_provenance`.
- `scripts/portfolio_state.py::LAST_OBSERVED_MAX_AGE_SECONDS`: seven-day bounded observed one-minute fallback.
- Retained artifact: `data/portfolios/reality-override/decisions/reality-override_20260901_122508_e004.json::execute_step`.
- Tests: `tests/integration/test_execute_market_gate.py::test_off_session_fill_is_marked_in_the_ledger`, `::test_premarket_fill_never_uses_the_daily_close`.

#### Recommended factual correction

Use: “Execution prices retain their source; off-session observed quotes also carry timestamp, age and session provenance.”

### 7. Local historical bars cannot become an execution price

#### Article text

> “Some local historical price data can be useful for scanning but is explicitly prevented from becoming an execution price.”

#### Verdict

**Correct.**

#### Repository evidence

- `PROJECT_STATE.md`, sections 3 and 7.
- `scripts/stock_discovery.py::StockDiscovery._load_universe_from_store` confines the local store to discovery.
- `scripts/unified_analysis.py::execute_approved_actions` fetches execution prices independently.
- `scripts/yf_session.py` and `scripts/market_store.py` document the separation.

#### Recommended factual correction

None required.

### 8. Prompt manifest code excerpt

#### Article text

> `def _build_allocation_prompt(... ) -> "tuple[str, list[str]]":`

#### Verdict

**Correct concept, but the displayed excerpt is not exact source code.** The ellipsized signature is editorial pseudocode. Its docstring also says “for Claude,” while the current allocator supports both Anthropic and OpenAI routes.

#### Repository evidence

- `scripts/ai_allocator.py::_build_allocation_prompt`.
- `scripts/ai_allocator.py` block beginning “Explicit block manifest for the decision trace” and ending `return prompt, blocks_included`.
- `scripts/llm_provider.py`: provider-neutral Anthropic/OpenAI adapter.

#### Recommended factual correction

Use the exact manifest-construction excerpt supplied as `code-excerpt-01-prompt-manifest.py`. It proves the claim directly and avoids an ellipsized function signature.

### 9. Reality Override “zero-action” trace

#### Article text

> “One real retained run from the ‘Reality Override’ portfolio had 136 candidates … The result was zero proposed trades.”

#### Verdict

**Incorrect.** The cited trace produced six model proposals and six validator-surviving actions. The earlier asset package inspected a nonexistent `.result.actions` field instead of the trace’s authoritative `final_summary` and parse/validation steps.

#### Repository evidence

- `data/portfolios/reality-override/decisions/reality-override_20260831_133541_99a7.json`:
  - 136 candidates; 130,560 prompt characters.
  - 48,533 ms watchlist-scoring stage; 33,615 ms prompt stage; 237,451 ms model call; 80 ms parse; 50 ms validation.
  - `final_summary.total_proposed = 6`, `approved = 6`. Here `approved` is analysis/validator terminology, not a recorded human decision.
  - Six parsed buy proposals are present.
- A genuine zero-proposal trace exists at `data/portfolios/asymmetric-catalyst-hunters/decisions/asymmetric-catalyst-hunters_20260831_124211_5c5a.json`.

#### Recommended factual correction

Preserve the “nothing happened” passage by changing the example to Asymmetric Catalyst Hunters and using the verified replacement figures: 147 candidates; two holdings; 80,149-character prompt; 28.314 s watchlist-scoring stage; 18.754 s prompt/context assembly; 272.307 s model call; 2.944 s parse; 2.493 s validation; zero proposals. Use the corrected Figure 2 asset.

### 10. Calling the runtime model “Claude” generically

#### Article text

> “Claude is useful when the answer depends on judgment.”

> “Claude can decide that a stock should be sold.”

> “Claude inside MCR depends heavily on the information environment …”

#### Verdict

**Misleading terminology.** Most current desks are Anthropic-routed, but MCR’s allocator is per-desk provider-routed and at least Reinvestment Engines is configured for OpenAI `gpt-5.6-sol`.

#### Repository evidence

- `scripts/llm_provider.py::SUPPORTED_PROVIDERS = {"anthropic", "openai"}`.
- `scripts/portfolio_config.py`: validates per-desk provider/model routes.
- `data/portfolios/reinvestment-engines/config.json`: `ai_provider: openai`, `ai_model: gpt-5.6-sol`.
- `scripts/ai_allocator.py::run_ai_allocation`: provider branch.

#### Recommended factual correction

Use “the portfolio model” when describing MCR generally. Keep “Claude” only for a specific Claude-routed desk/run.

### 11. APPF description

#### Article text

> “There was a small APPF bug … Around the same period … a bad pre-market print also made it too far into the simulated execution path.”

#### Verdict

**Correct but needs qualification.** These were two distinct faults in the same July 22 incident chain: semantic position-state ambiguity caused a false stop claim; independently, the execution path accepted a zero-volume $175 pre-market print.

#### Repository evidence

- `scripts/tests/test_phantom_stop_breach.py`: verbatim APPF state and model rationale; current > stop invariant.
- `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md`, APPF incident section.
- `AUDIT_2026_07_22.md`: $175.00 zero-volume print, $167.85 regular-session high, $35,621.27 overstatement, former 5% cross-source band.
- Current repairs: `scripts/ai_allocator.py::_validate_ai_sells`; `scripts/unified_analysis.py::execute_approved_actions`; `tests/integration/test_execute_market_gate.py`.

#### Recommended factual correction

Change “Around the same period” to “Separately in the same incident chain.” No additional APPF prominence is required.

### 12. Price-drift recheck

#### Article text

> “MCR … rechecks price drift before an approved trade is written into the book.”

#### Verdict

**Correct but needs qualification.** The guard is default-on and mandatory off-session, but a desk may explicitly disable it during regular hours.

#### Repository evidence

- `scripts/unified_analysis.py::execute_approved_actions`: `guard_decision_drift` defaults true; `_off_session` forces it on.
- `tests/integration/test_execute_market_gate.py::test_decision_drift_guard_is_on_by_default`; `::test_decision_price_recorded_when_not_guarded`.

#### Recommended factual correction

Use “by default rechecks price drift” or “applies a default-on price-drift check.”

### 13. Natural-language intent to portfolio

#### Article text

> “MCR can turn that into a process. It can construct a relevant investable universe, find companies that might fit the thesis, gather and structure evidence, score candidates, build a watchlist, decide which names are interesting enough to keep watching, and eventually propose the trades …”

#### Verdict

**Partially correct.** The natural-language mandate path is real. A model interview derives strategy DNA, universe preset, screener parameters and 5–15 curated day-zero seeds. The host then discovers/scores candidates and deterministically rebuilds the watchlist. The portfolio model does not itself decide which names enter or remain on the watchlist.

#### Repository evidence

- `scripts/portfolio_factory.py::interview_mandate`: freeform mandate to derived config.
- `scripts/portfolio_factory.py::birth` and `::day_zero`: validated desk creation, optional full-universe scan and dry analysis.
- `api/routes/portfolios.py::interview` and `::birth`; `scripts/mcr.py` `create --mandate`.
- `scripts/watchlist_manager.py::_run_update_cycle`: ScoreStore/blended-rank watchlist rebuild.
- `scripts/stock_discovery.py::discover_stocks`.
- `scripts/screener_provider.py::maybe_refine_with_claude`: optional thematic filtering; failure returns the upstream set.

#### Recommended factual correction

Replace “decide which names are interesting enough to keep watching” with “the host rebuilds a watchlist from discovery and deterministic scores; the portfolio model then reasons over that candidate context.” Use the corrected Figure 3 labels.

### 14. Memory and performance observations

#### Article text

> “Some portfolios became materially worse after I added more persistent context.”

> “Meanwhile the strongest portfolio I’ve observed so far … has dramatically less baggage … So far it has done much better.”

#### Verdict

**Unsupported by the repository audit.** These may be honest operator observations, and the draft correctly disclaims causality, but there is no frozen comparison here with dates, return metric, benchmark, concurrent changes, or denominator.

#### Repository evidence

- The repository contains portfolio ledgers/snapshots and evaluation tooling, but this audit did not find a frozen memory-on/off performance report supporting these comparative statements.
- `scripts/evaluation_runtime.py`, `scripts/counterfactual_grader.py`, and `scripts/shadow_bench.py` provide observational evaluation—not causal memory ablation.
- `data/portfolios/reality-override/config.json` proves one current no-memory/no-journal configuration, not its comparative performance effect.

#### Recommended factual correction

Frame both statements explicitly as anecdotal: “In the simulated results I have observed so far—without a controlled comparison—…” Ideally add an as-of date and named metric, or remove “strongest”/“materially worse.”

### 15. “Managers can scan large candidate sets”

#### Article text

> “They can scan large candidate sets …”

#### Verdict

**Misleading terminology.** The host’s discovery/scoring pipeline scans. The model reasons over the candidate set placed in its prompt.

#### Repository evidence

- `scripts/stock_discovery.py::StockDiscovery` and `discover_stocks`.
- `scripts/watchlist_manager.py::_run_update_cycle`.
- `scripts/unified_analysis.py::_run_ai_driven_analysis` passes scored candidates to `run_ai_allocation`.

#### Recommended factual correction

Use “They can reason over large candidate sets produced by MCR’s scanners.”

### 16. Journals and memory are conditional

#### Article text

> “The sentence can be stored and shown to the model again later.”

#### Verdict

**Correct but needs qualification.** This happens only for desks with the relevant journal/memory context enabled and only under the prompt’s governance/filter rules. Reality Override explicitly disables both.

#### Repository evidence

- `scripts/ai_allocator.py::_build_allocation_prompt`: `memory_enabled` and `journal_enabled` gates.
- `tests/integration/test_journal_roundtrip.py::test_memoryless_desk_omits_history_and_never_captures_a_journal`.
- `data/portfolios/reality-override/config.json`.
- `scripts/portfolio_journal.py` and `scripts/journal_finalizer.py`: legacy/unverified and post-outcome finalization behavior.

#### Recommended factual correction

Add “for desks with memory and journaling enabled.”

### 17. Learning can “test that change” and enter live configuration

#### Article text

> “The system can eventually propose changing a rule because of the evidence, test that change, and only then consider allowing it into the live system.”

> Figure 5 caption: “requires future evidence and human review before it can affect live configuration.”

#### Verdict

**Partially correct; the caption is incorrect.** MCR can record shadow observations/weight candidates and evaluate future-only promotion evidence. It does not yet have a general sandboxed replay/test loop for arbitrary rule or harness changes. Promotion never edits desk config. A promoted observation can become eligible for model context; config weights remain explicitly controlled.

#### Repository evidence

- `scripts/learning_state.py::record_weight_candidate`: SHADOW, “no live mutation.”
- `scripts/promotion_evidence.py`: future-only evidence, coverage, independent blocks, `auto_promote = false` semantics.
- `docs/learning-governance.md`: promotion never edits config; active weights remain `scoring.default_weights`.
- Tests: `scripts/tests/test_evaluation_check.py::test_promotion_cli_never_auto_promotes`; `scripts/tests/test_learning_state.py::test_promotion_requires_explicit_non_model_operator_approval`; `::test_verified_ledger_bound_promotion_becomes_live_without_mutating_config`.

#### Recommended factual correction

Change the prose to “The system can gather future evidence for a shadow candidate and make it eligible for explicit human promotion.” Change the caption to: “A new learning candidate begins in shadow; future-only evidence and explicit human approval are required before promotion. Promotion does not edit desk configuration.”

### 18. Claude Code authorship

#### Article text

> “I built MCR primarily through Claude Code.”

#### Verdict

**Unsupported by repository evidence, but valid as an autobiographical claim.** Git history does not independently identify which work was authored through Claude Code.

#### Repository evidence

- Git commit history establishes project dates and change volume, not AI attribution.
- `AGENTS.md`, `PROJECT_STATE.md`, and `.claude/` establish current agent-oriented repository infrastructure, not historical authorship percentage.

#### Recommended factual correction

No correction if presented explicitly as the author’s first-person account. Do not convert it into a quantified AI-productivity claim.

### 19. Repository size and test metrics

#### Article text

> “roughly 149,000 lines across the inspected source and test roots, more than 1,000 commits, and 2,021 collected tests.”

#### Verdict

**Incorrect for LOC; correct for commits and tests.** The 149,176 figure double-counted `scripts/tests` by scanning both `scripts` and `scripts/tests` as roots.

#### Repository evidence

- Unique current scope—Python/TypeScript/TSX/CSS under `scripts`, `api`, `dashboard/src`, and `tests`—is **122,506 lines**.
- `git rev-list --count HEAD` = **1,033**.
- First commit: 2025-08-07 (`3487ace0`); current HEAD: 2026-08-27 (`bd557c38`).
- Isolated collection on 2026-09-01: **2,021 tests collected in 6.45 seconds**.

#### Recommended factual correction

Use: “By a September 1 repository audit, MCR had 122,506 lines of Python, TypeScript/TSX and CSS across the inspected source and test roots, 1,033 commits, and 2,021 collected tests.”

### 20. Technology stack and Telegram

#### Article text

> “It has a Python/FastAPI/Pydantic backend, a React/TypeScript frontend, a CLI, a dashboard and Telegram interface, multiple model-provider paths …”

#### Verdict

**Correct but needs qualification.** Telegram is a notification/status surface, not approval authority.

#### Repository evidence

- `requirements.txt`: FastAPI 0.128.2, Pydantic 2.11.7, Anthropic 0.78.0, OpenAI 1.99.1, pandas/numpy/PyArrow, yfinance/Public.com SDK.
- `dashboard/package.json`: React 19.2, TypeScript 5.9, Vite 7.3, TanStack Query, Zustand, Tailwind.
- `scripts/mcr.py`, `api/main.py`, `scripts/telegram_bot.py`, `scripts/telegram_notifier.py`.
- `PROJECT_STATE.md`: approval happens in dashboard/CLI, not Telegram.

#### Recommended factual correction

Use “a dashboard plus Telegram status/notification tooling.”

### 21. Agent-legible repository claims

#### Article text

> “The repository now has explicit project and agent documentation, typed boundaries, named invariants, extensive tests, traces, and clearer ownership over authoritative data.”

#### Verdict

**Correct.**

#### Repository evidence

- `AGENTS.md`, `PROJECT_STATE.md`, `.agents/skills/`.
- `scripts/portfolio_state.py` is the declared trading-data authority.
- Dataclasses/Pydantic models in `scripts/decision_trace.py`, `scripts/enhanced_structures.py`, API schemas.
- 2,021 collected tests; trace and evaluation modules cited above.

#### Recommended factual correction

None required. Keep “Claude Code” separate from MCR’s runtime provider routing.

### 22. Counterfactual and evaluation claims

#### Article text

> “Its counterfactual and shadow-evaluation machinery can preserve and grade more of what happened, but that doesn’t establish a causal performance effect by itself.”

#### Verdict

**Correct.**

#### Repository evidence

- `scripts/evaluation_ledger.py::EventType` and hash-chain verifier/writer.
- `scripts/evaluation_runtime.py::grade_after_ingest`.
- `scripts/counterfactual_grader.py`.
- `scripts/shadow_bench.py`: menu/proposed/unbought cohorts versus SPY.

#### Recommended factual correction

None required.

### 23. Self-evolving-harness readiness

#### Article text

> “It does not yet have the full loop I would want: notice a recurring failure, propose a change to the system, replay that change against frozen historical situations, test for regressions, compare the result across portfolios, and either promote the change or throw it away.”

#### Verdict

**Correct.** This is an accurate boundary between implemented learning governance and a future self-evolving harness.

#### Repository evidence

- Present: `decision_trace.py`, `evaluation_ledger.py`, `evaluation_runtime.py`, `reflection.py`, `learning_state.py`, `promotion_evidence.py`.
- Absent from the authoritative workflow: automated harness/code change generation, frozen replay of proposed code/prompt changes, cross-desk change-impact gate, and automatic rollback/promotion.

#### Recommended factual correction

None required.

## Part 2 — Asset audit

### Figure 1 — What happens during an MCR run

**Verdict:** Survives with a caption correction and an explicit validator-rejection branch.

**Verified labels:** operator-triggered analysis; canonical desk state; discovery/scoring/freshness; provider-routed model; host-minted proposal IDs; deterministic validation; human decision; execution-time revalidation; atomic simulated-ledger write; journal/evaluation.

**Correction:** “Every proposed trade” becomes “Every validator-surviving proposal.”

**Sources:** `PROJECT_STATE.md`; `scripts/analysis_service.py`; `scripts/unified_analysis.py`; `scripts/ai_allocator.py`; `scripts/portfolio_state.py`; `scripts/evaluation_runtime.py`.

### Code excerpt 1 — Prompt composition and block manifest

**Verdict:** Survives, but replace the ellipsized draft excerpt.

**Correction:** Use `code-excerpt-01-prompt-manifest.py`, copied exactly from `scripts/ai_allocator.py::_build_allocation_prompt`. The prior pack’s signature contained editorial ellipses and a provider-specific legacy docstring.

### Figure 2 — Reality Override zero-action trace waterfall

**Verdict:** Does **not** survive as proposed. The cited Reality Override trace produced six proposals.

**Replacement:** A genuine zero-proposal Asymmetric Catalyst Hunters trace, retaining the same editorial point. Every number in the replacement SVG comes from `asymmetric-catalyst-hunters_20260831_124211_5c5a.json`.

**Correction:** Update the desk name and all numbers in the surrounding paragraph. Do not call `final_summary.approved` a human approval; it is pre-human analysis terminology.

### Figure 3 — Natural-language investment intent to portfolio

**Verdict:** Survives after ownership labels are corrected.

**Correction:** Show the mandate interview/model deriving config and seed candidates, then distinguish host-owned discovery/scoring/watchlist construction from portfolio-model reasoning. Add the disclosure that curated seeds do not bypass filters and day-zero analysis is optional.

**Sources:** `scripts/portfolio_factory.py::interview_mandate`, `::birth`, `::day_zero`; `scripts/strategy_generator.py`; `scripts/watchlist_manager.py`; `scripts/stock_discovery.py`; `scripts/screener_provider.py`.

### Figure 4 — Proposal approval and lineage

**Verdict:** Survives and is one of the strongest assets.

**Correction:** Include two branches after deterministic validation: rejected proposals are recorded but never reach Greg; surviving proposals require an explicit accept/reject decision. Execution can produce a simulated fill, terminal drop, or retryable proposal.

**Sources:** `scripts/ai_allocator.py::_stamp_proposal_ids`; `scripts/analysis_service.py`; `dashboard/src/control-room/review/ReviewView.tsx`; `scripts/unified_analysis.py::execute_approved_actions`; `scripts/evaluation_runtime.py::record_human_decisions` and `::record_execution`.

### Code excerpt 2 — Host-minted proposal IDs

**Verdict:** Survives. The functional lines in the draft are current.

**Correction:** Use `code-excerpt-02-host-minted-proposal-ids.py`, which preserves the exact contiguous source and its authority comment. It has not changed since the previous asset package.

### Figure 5 — Learning governance

**Verdict:** Survives only with a corrected endpoint.

**Correction:** Promotion makes verified evidence eligible for governed use; it does not edit live desk configuration. Include QUARANTINED as the legacy-entry state and SHADOW as the starting state for new candidates.

**Sources:** `docs/learning-governance.md`; `scripts/learning_state.py`; `scripts/promotion_evidence.py`; promotion tests cited above.

## Part 3 — Prepared final assets

The publication-ready source and rendered assets are listed in `ASSET_MANIFEST.md`. SVGs use deterministic text and vector geometry; editable Mermaid or CSV sources are colocated. No raw prompt, journal, portfolio balance, API credential or private long-form trace content is embedded.

The creative-production workflow influenced the export: exact labels/numbers are kept in deterministic SVG/CSV/Mermaid rather than generated imagery, and each asset has a disclosure identifying simulation and evidence limits.

## Part 4 — Final audit summary

### Must fix before publication

- Replace “every proposed trade” with “every validator-surviving/executable proposal” where the human boundary is described.
- Replace the false Reality Override zero-action trace. The cited trace produced six proposals. Use the supplied Asymmetric Catalyst Hunters zero-proposal replacement or rewrite the example around the actual six-proposal trace.
- Correct 149,000 lines to **122,506** for the stated unique source/test scope.
- Correct Figure 5 and its caption: promotion does not edit live desk configuration.
- Qualify the memory/performance claims as anecdotal, dated operator observations unless a frozen comparative report is supplied.

### Worth fixing

- Replace generic “Claude” references with “the portfolio model” except for specific Claude-routed runs.
- Replace “automated” with “model-driven, human-operated” and “managers scan” with “models reason over host-produced candidate sets.”
- Clarify that APPF involved two distinct faults and that price-drift protection is default-on/configurable during regular hours.
- Qualify price provenance: source is retained broadly; timestamp/age/session guarantees apply to off-session observed quotes.
- Mark the quoted two-day mandate as a paraphrase or use the exact current DNA.
- Call Telegram a notification/status surface, not a general approval interface.

### Verified as-is

- MCR is a persistent multi-portfolio simulation with no broker execution path.
- The LLM is a bounded proposer; authoritative state, validation and simulated execution are host-owned.
- Proposal IDs are minted by the application before validation.
- Execution re-fetches prices, revalidates constraints under lock and writes the simulated ledger atomically.
- Local historical bars are scan/evaluation data and cannot become execution prices.
- Decision traces retain prompt manifests, raw responses, parse/validation steps and results.
- Counterfactual/shadow evaluation exists but does not establish causal investment performance.
- Learning candidates are governed, shadow-first and never auto-promote.
- The self-evolving replay/regression/promotion loop described as missing is genuinely not implemented.
- Current counts: 1,033 commits and 2,021 collected tests.

### Asset package

- `figure-01-mcr-run-architecture.svg` + `.png` + `.mmd`
- `figure-02-real-zero-proposal-trace.svg` + `.png` + `.csv`
- `figure-03-intent-to-portfolio.svg` + `.png` + `.mmd`
- `figure-04-proposal-approval-lineage.svg` + `.png` + `.mmd`
- `figure-05-learning-governance.svg` + `.png` + `.mmd`
- `code-excerpt-01-prompt-manifest.py`
- `code-excerpt-02-host-minted-proposal-ids.py`
- `ASSET_MANIFEST.md`
