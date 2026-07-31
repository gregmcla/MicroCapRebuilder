# Control Room Phase 4 — Cutover Audit

**Date:** 2026-07-31
**Disposition:** Operator-approved local cutover and repository handoff completed; no push or deployment performed.
**Workspace:** `/Users/gregmclaughlin/MicroCapRebuilder/.claude/worktrees/control-room-phase3`
**Preview:** `http://127.0.0.1:5174/?ui=control#/fleet/manage`
**Isolated API/data:** `127.0.0.1:8002` with the worktree `data/` directory

## Outcome

Phase 4 capability parity is implemented in the Control Room. The static parity contract contains 39 approved capability rows: 38 retained capabilities are `live`, zero are `shell` or `planned`, and Ask GScott is the sole `excluded` capability.

The Stage 4.8 Portfolio Management surface now exposes:

- Update All, Scan All, and Analyze All with protected bulk-job confirmation and per-portfolio results;
- fresh mandate interview, editable pre-birth review, atomic creation, and incubation-first execution locking;
- portfolio fork with explicit inheritance of rails, learned weights, and journal lineage;
- promote, pause, resume, recapitalize, rename, and retire workflows;
- exact before/after state for lifecycle, rename, and capital changes;
- typed-name retirement confirmation with explicit persisted-record and no-supported-restore language;
- canonical registry refresh across Fleet, obligations, operations, journal, and portfolio state after successful mutations.

No final lifecycle, creation, manual-trade, settings, emergency, bulk, Analyze, Trade Review, or execution mutation was invoked during browser QA.

## Verification

### Automated

- Python: **1,891 passed, 5 skipped**.
- Targeted portfolio factory/registry/API contracts: **22 passed**.
- Frontend: **16 files, 81 tests passed**.
- ESLint: passed.
- TypeScript production typecheck: passed through `tsc -b`.
- Vite production build: passed.
- Python compile check for modified API/service modules: passed.
- `git diff --check`: passed.
- Capability test now fails if any retained row regresses to `shell` or `planned`.

The production build retains the existing warning that the primary minified JavaScript chunk is approximately 921 kB. This is a performance follow-up, not a correctness failure.

### Read-only route smoke

The following normal Control Room routes were loaded against the isolated API with no render error and no page-level horizontal overflow:

- Fleet;
- Fleet Briefing, Performance, Exposure, and Learning;
- Portfolio Positions, Watchlist, and History;
- Journal;
- Intelligence Snapshot, Learning, and Record;
- Operations Ledger;
- Observatory;
- Trade Review.

Classic was also loaded successfully through `?ui=classic`; the Overview rendered real portfolio data and had no page-level horizontal overflow. Classic source remains present and no deletion was performed.

### Desktop visual QA

Portfolio Management was checked at:

- 1087 × 733;
- 1280 × 733;
- 1400 × 733;
- 1440 × 900.

Every size reported zero page-level horizontal overflow. The compact breakpoint uncovered and then fixed an incorrect drawer-parent selector. At 1087 px, Portfolio Management now occupies the full workspace width. Newly opened lifecycle confirmations scroll fully into view, and reduced-motion preference changes that movement to an immediate state change.

Visual states inspected without final mutation:

- bulk operations landing;
- fresh portfolio mandate form;
- fork composition and pre-birth inheritance review;
- lifecycle registry;
- pause and promotion review;
- rename before/after diff;
- deposit amount and resulting-cash math;
- incubating execution lock;
- typed retirement gate.

Screenshots were captured in the Codex browser-QA session at the compact and wide desktop sizes; no binary screenshot artifacts were added to the worktree.

## Live-data safety audit

After the Codex app update, the preview server was briefly restarted without its worktree-specific `VITE_API_TARGET`. During that interval, browser QA issued **GET-only** requests through the default live API at `127.0.0.1:8001`. No final mutation control was pressed and no POST, PUT, or DELETE lifecycle/trading action was initiated.

The pre-market Fleet overview GET performs a live price read and persists price-failure freshness counters. As a result, the eight live portfolio `stale_prices.json` sidecars were refreshed. They are operational cache/freshness state, not holdings or transaction state. They were not rolled back because the values are current operational truth and the live maintenance process was active.

An audit of the same window found no modification to:

- `portfolios.json`;
- portfolio `config.json` files;
- `positions.csv` files;
- `transactions.csv` files;
- journal or journal-history files;
- decision records.

The preview has been corrected and is now explicitly running with `VITE_API_TARGET=http://127.0.0.1:8002`. The complete read-only route smoke was repeated successfully after that correction.

## Remaining review items

1. The user explicitly asked to ignore the unusual iPad extended-display setup for this pass, so the planned iPad viewport check was not performed.
2. The JavaScript bundle-size warning remains a later performance task.
3. Browser QA intentionally stopped before all final mutation buttons. Mutation behavior is covered by temporary-data backend tests; a real operator smoke would require separate authorization and a disposable fixture portfolio.
4. Strict wording that “no live file changed” is not met because the read-only live overview refreshed `stale_prices.json` cache sidecars. Trading state and durable portfolio records remained untouched.
5. No push, deployment, or classic deletion has been made. The operator approved the local default-UI switch and repository handoff on 2026-07-31; Classic remains available through `?ui=classic`.

## Operator boundary

The operator reviewed and approved the local Control Room, explicitly authorized making it the default UI, and authorized committing and fast-forwarding the Control Room branch into `main`. The next boundary is any push or deployment, which requires a separate instruction. Classic remains intact as the explicit fallback during burn-in.
