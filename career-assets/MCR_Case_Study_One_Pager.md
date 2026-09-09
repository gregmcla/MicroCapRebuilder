# MCR: A Persistent AI Decision System

**Greg McLaughlin** · Personal system · Simulation only · No broker, no live trades · Not a customer deployment

## Problem

Most agent demos answer a question once. The harder version is a recurring, high-stakes decision made against incomplete evidence from mixed-trust sources, where the facts change between runs and the last decision is still on the books. The failure mode there is rarely bad reasoning. It is good reasoning over stale or unauthorized inputs.

## What MCR is

MCR is a multi-desk simulated portfolio system I built to work that problem. Each desk carries persistent state: positions, cash, rules, watchlist, history, model routing. The model proposes; the host application owns canonical state, evidence assembly, deterministic validation, proposal identity, and the simulated ledger. Every proposal that survives validation requires my explicit accept or reject before anything is written.

## Architecture

`load canonical state → discover + score candidates → assemble context (block manifest) → structured proposals → deterministic validation → human accept/reject → revalidate under lock → atomic ledger write`

Validator-rejected proposals are recorded and never reach me. Approved ones are revalidated against fresh price and state, and can still end in a fill, a drop, or a retry.

## Controls that matter

- **Host-minted proposal IDs.** The application stamps a UUID on every parsed proposal *before* validation. The model proposes an action; it cannot mint the identity that authorizes it downstream.
- **Deterministic validators.** Sells must be actually held, buys must come from the eligible candidate set, and cash, sizing and exposure limits are enforced in code, not requested in a prompt.
- **Input trust boundary.** Execution prices retain their source, off-session quotes carry timestamp, age and session provenance, and local historical bars feed scanning but never become an execution price.
- **Observability.** The prompt builder returns the prompt *and* a manifest of which context blocks actually made it in, so traces show what the model received, not what I assumed.

## One failure, and what it changed

A July incident chain produced two faults. Compressed position state was semantically ambiguous, and the model concluded a stop had been breached when it had not. Separately, a zero-volume $175 pre-market print cleared a 5% cross-source band and reached the simulated execution path against a $167.85 regular-session high, overstating one position by $35,621.27.

The fix was not a warning in the prompt. Stop facts moved host-side, and a stop-driven sell is rejected when the held facts do not support it. Sessions became explicit, price-source checks tightened, and a default-on drift recheck runs before any approved trade is written.

## Open question

I added journals and persistent memory because sophisticated agents are supposed to have them. I now suspect that context is hurting some desks, and I cannot prove it. There is no controlled memory-on/off comparison, and my evaluation machinery is observational, not causal. The question shifted from how much memory to give an agent to how much I can remove before it degrades.

## Why this maps to Deployment Strategist work

- **Evidence assembly is the deployment.** Most of MCR is not the model call. It is deciding what the model may see, where each fact came from and how fresh it is.
- **Guardrails belong in software, and the approval step stays.** Host-owned identity plus deterministic validation is what lets anyone trust an agent with a consequential action. I built that boundary, then debugged it under real failure.
- **Evaluation is a design requirement, not phase two.** MCR retains traces, approvals and rejected proposals so human-model disagreement stays measurable. That is what turns a pilot into something a customer expands.

*Simulated personal research system. No brokerage connection, no live trades, no customer data, no production deployment. Figures come from retained system traces and a repository audit, not investment performance claims.*
