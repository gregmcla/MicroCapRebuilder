# Source asset index and redaction checklist

These are source locations for a future visual capture or deeper editorial verification. They are not all publication-ready assets.

| Needed asset | Source / method | Redaction and caption rules |
|---|---|---|
| Analysis UI / progress | `dashboard/src/control-room/` and `scripts/analysis_progress.py` | Use a purpose-built demo state; remove balances, ticker-specific sensitive context, and API/session information. |
| Journal UI | `dashboard/src/control-room/desk/JournalPane.tsx` | Journal prose is context, not an enforceable trade contract. Redact portfolio history. |
| Operations/evaluation UI | `dashboard/src/control-room/operations/OperationsLedger.tsx` | Show event lineage, not investment performance. |
| Trace JSON schema | `scripts/decision_trace.py` | Use the manifest in this pack before exposing full prompt text. |
| Lifecycle events | `scripts/evaluation_ledger.py::EventType`; `scripts/evaluation_runtime.py` | Explain event records as audit/evaluation telemetry. |
| Human approval | `scripts/evaluation_runtime.py::record_human_decisions`; `scripts/unified_analysis.py::execute_approved_actions` | Human approves/modifies/denies proposals before simulated ledger execution. |
| APPF evidence | `AUDIT_2026_07_22.md`; `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md` | Label historical; distinguish model semantic fault from invalid pre-market pricing fault. |
| Prompt block metadata | `ai_allocator._build_allocation_prompt`; trace manifest | Do not assume all optional blocks exist in every run. |
| Learning governance | `docs/learning-governance.md`; `learning_state.py`; `promotion_evidence.py` | Never call shadow candidates automatic production learning. |
| Regression proof | files named in `metrics-and-test-record.md` | State exact test name and date; do not claim a test proves market alpha. |

## Suggested captions

- “The LLM proposes; the host owns identity, constraints, price checks, and the simulated ledger.”
- “Human approval is captured at the individual proposal level before execution-time revalidation.”
- “The APPF postmortem produced two independent defenses: semantic claim validation and time/price provenance controls.”
- “Shadow learning records a candidate; it does not rewrite a desk’s live configuration.”
