# MCR article asset pack — editorial handoff

This folder is the **evidence package**, not a draft article. It is intended to be uploaded with `MCR_TECHNICAL_ARTICLE_RESEARCH.md` to the writing session. The editor should select, sequence, crop, caption, or omit assets according to the narrative.

## What is in this pack

| File | Use it for | Editorial caution |
|---|---|---|
| `architecture.mmd` | One-page system map | It depicts a simulated ledger, not a broker workflow. |
| `approval-and-lineage.mmd` | Human approval and proposal-ID lifecycle | The human makes the approval/rejection decision. |
| `appf-two-failures.mmd` | Historical APPF postmortem | It is two linked faults, not one. Do not call a lucky later outcome a good decision. |
| `learning-governance.mmd` | Shadow-learning boundary | This is governed evidence collection, not automatic self-improvement. |
| `code-excerpts.md` | Short, source-checked code candidates | Use only a few; explain each before and after it appears. |
| `real-trace-manifest.md` | Concrete prompt/trace example | It is a real zero-action analysis trace, not an end-to-end decision story. |
| `metrics-and-test-record.md` | Dated repository and test facts | Counts are a 2026-09-01 snapshot and must retain their scope. |
| `source-asset-index.md` | Where to retrieve/redact richer source material | Contains local paths, not publish-ready screenshots. |

## Non-negotiable factual boundary

MCR is a human-in-the-loop, multi-portfolio **simulation** system. A human approves, modifies, or denies the system’s proposals before `execute_approved_actions` writes a simulated transaction to the canonical ledger. The system does not place broker orders. “Human approval” is an actual workflow step; the absence of a currently retained linked evaluation event in one searched ledger is an artifact-retention finding, not evidence that the approval step does not occur.

## Screenshots and raw artifacts

No dashboard screenshots or raw full prompts were generated for this package. That is deliberate: no UI was launched against the user’s live state, and raw prompts/journals can contain portfolio-sensitive context. The source index identifies the dashboard components and trace schema to capture later. If screenshots are wanted, capture a purpose-built, redacted demo state and label it accordingly.

## Recommended editorial sequence

Start with `architecture.mmd` only after the reader has a concrete idea of the problem. Use either the proposal-ID excerpt or the phantom-stop excerpt as the first code moment—not both in quick succession. The APPF timeline is strongest after the authority boundary is understood. Use the real trace manifest as an observability example, not a trading-performance example. End learning with its governance limits.

## Provenance

Every excerpt and fact was checked against the current local checkout on 2026-09-01. Historical APPF numbers come from `AUDIT_2026_07_22.md` and `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md`. Do not use existing case studies as a source or editorial model.
