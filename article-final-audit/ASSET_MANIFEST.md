# Publication asset manifest

All assets were verified against the current checkout on 2026-09-01. SVG is the preferred publication asset, PNG is the rendered fallback, and Mermaid or CSV is the editable semantic source.

## Figure 1

- **Final title:** What Happens During an MCR Run
- **Final caption:** MCR is a persistent simulation system. The portfolio model proposes; the host owns state, identity, validation and the simulated ledger. Every proposal that survives deterministic validation requires a human decision before execution-time revalidation.
- **Rendered assets:** `figure-01-mcr-run-architecture.svg`; `figure-01-mcr-run-architecture.png`
- **Editable source:** `figure-01-mcr-run-architecture.mmd`
- **Alt text:** Flow diagram from operator-triggered analysis through state loading, discovery and scoring, model proposals, host validation, human approval, execution revalidation and atomic simulated-ledger writes.
- **Disclosure:** Simulation only; no broker order path. Validator-rejected proposals are recorded but never reach the operator.
- **Primary sources:** `PROJECT_STATE.md`; `scripts/analysis_service.py`; `scripts/unified_analysis.py`; `scripts/ai_allocator.py`; `scripts/portfolio_state.py`.

## Code excerpt 1

- **Title:** The Prompt Builder Returns Its Own Manifest
- **File/function attribution:** `scripts/ai_allocator.py::_build_allocation_prompt`
- **Asset:** `code-excerpt-01-prompt-manifest.py`
- **Status versus prior pack:** Replaced. The prior excerpt used an ellipsized signature and a provider-specific docstring. This is exact contiguous code.

## Figure 2

- **Final title:** A Real Zero-Proposal Analysis Trace
- **Final caption:** A retained Asymmetric Catalyst Hunters analysis trace. The model received 147 candidates and proposed no trades; the trace is shown to illustrate observability, not performance.
- **Rendered assets:** `figure-02-real-zero-proposal-trace.svg`; `figure-02-real-zero-proposal-trace.png`
- **Editable source:** `figure-02-real-zero-proposal-trace.csv`
- **Alt text:** Horizontal timing waterfall showing a 28.314-second watchlist-scoring stage, 18.754-second context assembly, 272.307-second Claude Opus 4.6 call, 2.944-second parse and 2.493-second validation, ending in zero proposals.
- **Disclosure:** The previously cited Reality Override trace was not zero-action. This replacement is `asymmetric-catalyst-hunters_20260831_124211_5c5a` and has no human decision or simulated execution because there were no proposals.
- **Primary source:** `data/portfolios/asymmetric-catalyst-hunters/decisions/asymmetric-catalyst-hunters_20260831_124211_5c5a.json`.

## Figure 3

- **Final title:** From Natural-Language Mandate to Human-Approved Proposal
- **Final caption:** A model interview converts a freeform mandate into proposed desk parameters and seed candidates. Host-owned discovery, scoring and watchlist construction then produce the evidence context for portfolio-model reasoning; any executable proposal still requires human approval.
- **Rendered assets:** `figure-03-intent-to-portfolio.svg`; `figure-03-intent-to-portfolio.png`
- **Editable source:** `figure-03-intent-to-portfolio.mmd`
- **Alt text:** Flow from a natural-language mandate through model-assisted configuration, validated desk creation, host discovery and scoring, deterministic watchlist construction, portfolio-model reasoning, validation and human approval.
- **Disclosure:** Curated creation seeds do not bypass listing, liquidity, price, metadata, mandate or scoring filters. Day-zero scan/analyze is optional.
- **Primary sources:** `scripts/portfolio_factory.py`; `scripts/strategy_generator.py`; `scripts/watchlist_manager.py`; `scripts/stock_discovery.py`; `scripts/screener_provider.py`.

## Figure 4

- **Final title:** Proposal Identity, Human Approval and Execution Lineage
- **Final caption:** MCR mints proposal identity before validation. Validator-rejected proposals remain on record but never reach the operator; every surviving proposal must be explicitly approved or rejected before execution-time revalidation can produce a simulated fill, drop or retry.
- **Rendered assets:** `figure-04-proposal-approval-lineage.svg`; `figure-04-proposal-approval-lineage.png`
- **Editable source:** `figure-04-proposal-approval-lineage.mmd`
- **Alt text:** Branched proposal lifecycle showing host-minted ID, deterministic validation, recorded validator rejection, human accept or reject, execution revalidation, and simulated fill, terminal drop or retryable outcome.
- **Disclosure:** Human decision is required for validator-surviving proposals; the evaluation `HUMAN_DECISION` event is finalized with the terminal cycle while UI decisions have their own persisted pending state.
- **Primary sources:** `scripts/ai_allocator.py::_stamp_proposal_ids`; `dashboard/src/control-room/review/ReviewView.tsx`; `scripts/unified_analysis.py::execute_approved_actions`; `scripts/evaluation_runtime.py`.

## Code excerpt 2

- **Title:** Proposal Identity Is Host-Owned
- **File/function attribution:** `scripts/ai_allocator.py::_stamp_proposal_ids`
- **Asset:** `code-excerpt-02-host-minted-proposal-ids.py`
- **Status versus prior pack:** Core code unchanged; this export restores the exact contiguous comments and body.

## Figure 5

- **Final title:** Learning Governance: Evidence Before Authority
- **Final caption:** New learning candidates begin in SHADOW. Promotion requires provenance-bound, future-only evidence and explicit non-model approval. Promotion does not edit desk configuration.
- **Rendered assets:** `figure-05-learning-governance.svg`; `figure-05-learning-governance.png`
- **Editable source:** `figure-05-learning-governance.mmd`
- **Alt text:** State machine with legacy quarantined evidence and new shadow candidates flowing through validation, evidence review and explicit human promotion or retirement, with no automatic configuration mutation.
- **Disclosure:** This is governance infrastructure, not proof that a candidate improves returns and not a general self-modifying code loop.
- **Primary sources:** `docs/learning-governance.md`; `scripts/learning_state.py`; `scripts/promotion_evidence.py`.
