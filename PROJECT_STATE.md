# MicroCapRebuilder — Project State

> **Current snapshot, not a session log.** Read this first; derive volatile facts
> from code/data rather than trusting remembered counts. Historical detail lives in
> `docs/state_archive/`. **Last verified: 2026-08-31.**

## 1. What MCR is

MCR is a manual, simulated multi-portfolio decision system. A person starts an
analysis and selects proposals in the dashboard. The system records simulated fills
in its own ledgers; it has no broker execution path. “Active” therefore means active
inside MCR, not connected to a brokerage.

Each desk has one canonical ledger. There is no paper/live toggle or separate paper
book. Lifecycle exists only in `data/portfolios.json`:

| Status | Analyze | Execute | Fleet aggregates |
|---|---:|---:|---:|
| `active` | yes | yes, after human approval | yes |
| `incubating` | yes | no | no |
| `paused` | no | no | no |
| `retired` | no | no | no |

Current registry: **5 active** desks (`max`, `max2`,
`asymmetric-catalyst-hunters`, `unloved-microcap-cash-cows`,
`reality-override`) and **8 paused** desks (`quiet-strength`, `consensus-lag`,
`maxfork`, `reinvestment-engines`, `trump`, `wildness`, `gregmac`, `5years`).
All 13 tracked configs validate against schema version 5. Re-derive the roster
before quoting it; it is intentionally not duplicated into desk configs.

The removed `max-b`, `gov-infra`, and `manualbuy` desks and retired paper-mode data
are not part of the live tree. Dated backups/archive history remain the recovery
source where applicable.

## 2. Canonical operating path

```text
dashboard/CLI analyze
  -> analysis_service
  -> run_unified_analysis
  -> score board + deterministic gates
  -> top-tier PM model proposes trades with typed evidence
  -> deterministic validation/constraint engine
  -> dashboard selects exact proposal IDs
  -> execute_approved_actions revalidates under lock
  -> atomic simulated ledger write
  -> post-execution journal finalization
  -> append-only evaluation evidence
```

Approval happens in the dashboard/CLI, not Telegram. Telegram may report status but
is not the approval authority. Analyze and execute remain manual; no cron entry is
allowed to start a PM analysis or approve/execute a proposal.

The legacy manual Buy/Sell/Close-All controls are a deferred operator-only path.
They are not the canonical workflow and were deliberately not broadly refactored in
the 2026-07-29 remediation.

## 3. Decision and execution invariants

- Proposal IDs are created by MCR immediately after model output is parsed, before
  validation. Accepted, rejected, and malformed proposals retain identity.
- Dashboard execution accepts exact proposal IDs, not tickers or reconstructed
  action objects.
- Mandate fit requires current typed evidence. Model confidence is descriptive and
  cannot authorize a trade or bypass a deterministic rule.
- Seed tickers help create a portfolio; they do not receive a permanent gate bypass.
- The same deterministic constraint engine runs during analysis and immediately
  before execution. It processes sells before buys and evaluates the selected batch
  cumulatively.
- Configured position count/size, invested exposure, cash, loss budget, sector,
  top-three, and correlation constraints are code-enforced. Existing violations may
  be held or reduced; a new policy does not force an unrelated destructive cleanup.
- `execute_approved_actions` fetches current execution prices, cross-checks quote
  sources, and writes positions/transactions/snapshots atomically. Transactions are
  saved before positions are mutated.
- Off-session fills prefer an uncached one-minute quote no more than five minutes
  old. A missing name may use only the existing bounded last-observed one-minute
  path (seven calendar days); the ledger persists its source, timestamp, age, and
  quote session. Daily bars, portfolio caches, and proposal/model prices are never
  fill-price fallbacks.
- Temporary price misses, and dynamic BUY constraints caused by missing executable
  sells, leave the batch RETRYABLE. The slot retains only unfilled proposals and
  operator decisions; completed proposal IDs are guarded against ledger replay.
  Permanent constraint rejections remain terminal, and every retry re-runs the
  normal portfolio constraint engine with refreshed executable prices.
- No narrative is execution truth. The simulated transaction ledger is authoritative.

The old generic “deploy the cash” pressure has been removed from authority. The PM
may hold cash when the desk DNA and evidence support it; deterministic minimum or
maximum exposure comes only from validated config.

## 4. Journals

`journal.md` remains the desk’s working memory, including incubating research. It is
not written as if a proposed trade occurred. Transactional text is finalized only
after a cycle resolves from actual fills and terminal dispositions. A zero-fill or
partial retryable execution attempt leaves the journal draft and evaluation cycle
open; terminal finalization uses cumulative completed fills and permanent drops.

A desk may explicitly disable historical allocator context with
`memory_enabled: false` and all journal creation/finalization with
`journal_enabled: false`. `reality-override` uses both switches and also disables
shadow learning; its allocator still receives the live book, current candidates,
market context, and system safety facts, but no journal, trade/veto history,
performance memory, factor-efficacy history, or reflection observations.
Single-name caps are desk-specific, with no MCR-wide 25% ceiling; `max`, `max2`,
`reality-override`, `asymmetric-catalyst-hunters`, and
`unloved-microcap-cash-cows` currently use 55%.

Durable outcomes distinguish intentional hold, validation rejection, operator
rejection, filled/partially filled, execution dropped, system fallback, superseded,
and incubating research. Recovery files are atomic and keyed by trace ID. A failed
journal finalization cannot roll back a trade and cannot overwrite another cycle’s
recovery record.

Legacy journals were preserved, but pre-cutover transactional prose is not assumed
true. The finalizer does not carry legacy trade claims forward as facts. The
machine-generated execution record and canonical ledger are authoritative.

## 5. Evaluation ledger

Every new canonical cycle records a hash-chained evidence lifecycle under
`data/portfolios/{id}/evaluation/ledger.jsonl`:

```text
cycle opened -> full board -> gates -> presented menu -> raw model proposals
-> validator decisions -> human decisions -> execution/fills -> cycle closed
-> future counterfactual outcomes
```

The ledger preserves rejected and malformed proposals, fallback origin, exact
cohorts, and terminal disposition. Readers and writers use shared/exclusive locks;
batch writes are atomic; retries reuse stable IDs only for the same facts.

Post-ingest grading uses the local market store. BUY is positive direction;
SELL/TRIM is avoided-long-exposure direction. It grades the board and decision
funnel, not only winners that executed. Missing outcomes may be superseded when
enough future sessions exist. Count and decision-weight coverage are both retained.

Evaluation is fail-soft with respect to trading: telemetry failure is loud but may
not change an analysis, approval, fill, ingest result, or book write. Invalid or
incomplete evidence fails closed for learning promotion.

## 6. Learning governance

Config `scoring.default_weights` remains the scorer’s only active weight vector.
Each registered desk now has an immutable cutover baseline in
`learning/baseline_weights.json`. Learning code may create shadow candidates but may
not mutate config.

Lifecycle:

```text
QUARANTINED -> SHADOW -> VALIDATING -> PROMOTED -> RETIRED
```

Promotion is never automatic. It requires evidence rebuilt from the source desk’s
semantically verified evaluation-ledger prefix, enough independently graded future
observations and validation blocks, adequate coverage, matching strategy DNA, and a
named non-model approval stored as immutable `PROMOTION_EVIDENCE`. These facts are
rechecked every time promoted context is read; a hand-edited state label or copied
authorization blob has no authority. Promotion never edits config, and cross-DNA
transfer is off.

Cutover result on 2026-07-29: **44 QUARANTINED, 15 SHADOW, 0 VALIDATING,
0 PROMOTED, 0 RETIRED** across legacy observation files. All 8 baselines exist. A
second read-only migration reports `requires_write: false`.

See `docs/learning-governance.md` and
`docs/state_archive/2026-07-29-full-system-remediation.md`.

## 7. Market data, scans, and schedule

The local Parquet bar store is a read-only cache for discovery/scanning and the
post-ingest evaluator. It must not serve live risk or execution decisions. The
execution path obtains current quotes independently.

Installed weekday cron remains data maintenance only:

```text
06:30  scan
09:32  book update
09:35  scan
12:00  book update
16:15  book update
17:00  market-store ingest + future-outcome grading
every 15 minutes  API watchdog
Sunday midnight   old-log cleanup
```

The Mac often sleeps through early cron. Startup catch-up therefore checks for
missed backups, market-store sessions, stale watchlists, and missing snapshots. It
does not analyze, propose, approve, or execute trades. Cron should remain installed;
catch-up complements it rather than replacing it.

Scan and ingest wrappers use PID-owned, crash-recoverable lock directories. A live
owner defers with exit 75 and makes catch-up report degraded rather than healthy; a
dead owner is reclaimed, while a young ownerless lock is left alone for one hour to
avoid stealing the mkdir-before-PID race. Never replace this with a bare persistent
`mkdir` lock—the abandoned `/tmp/mcr_scan.lock` incident on 2026-07-29 silently
suppressed every catch-up scan until this guard was added.

Scan path: `watchlist_manager.update_watchlist(run_discovery=True)` -> score-all
discovery. The old five-scan block remains dead for registered desks. Warm scans use
the local store and cached fundamentals; cold Yahoo fetches remain the slow path.

## 8. Dashboard and services

- API: `127.0.0.1:8001`.
- Vite dashboard: `127.0.0.1:5173`, proxying `/api` to the API.
- Dashboard counts/status must come from backend facts; fake loading or fallback
  states are prohibited.
- The Direction B Control Room is the default operator surface. `?ui=control`
  selects it explicitly; `?ui=classic` opens and persists the preserved classic
  fallback through `localStorage["gscott-ui"]`.
  Its primary paths are Fleet, Portfolio Focus/Journal, Trade Review, and the
  Observatory Analyze experience. Observatory replays the real decision trace and
  PM transcript when stored; legacy traces are labeled when no transcript exists.
- Fleet performance is a capital-flow-neutral BOOK index overlaid with aligned SPY
  history. The Control Room renders the verified alpha gap and current endpoint;
  its SVG trace animation uses a normalized path length so wide viewports cannot
  turn the line into a partial dash or imply that history ends early.
- Control Room supervision contracts are thin, read-mostly routes:
  `/api/fleet/status-vector`, `/api/fleet/obligations`, and `/api/system/events`.
  Trade Review persists tri-state decisions beside the current slot, previews the
  approved subset through the existing constraint engine, and retains the existing
  Arm → Commit execution lock and slot-claim semantics.
- Trade Review labels temporary zero-fill attempts RETRYABLE rather than successful,
  lists proposal-level reasons, surfaces quote provenance on fills, and offers an
  explicit retry of the retained decisions. Completed partial fills are shown as
  durable and non-replayable.
- The unused Overview/Daily Digest “GScott’s Read” narrative is removed.
- Portfolio journals, decision traces, Intelligence Brief, Logs, and execution
  records remain.

After backend changes, restart the API automatically. Validate API health,
dashboard health/proxy, and the Telegram bot process. Do not infer health from a
stale PID or an old log line.

## 9. Deliberate exclusions and open edges

Explicitly out of scope for the 2026-07-29 remediation:

- API authentication/local-network protection work.
- A broad rewrite of the unused manual Buy/Sell/Close-All path.
- Python dependency vulnerability auditing.
- Broker execution.

Current operational edges:

- Evaluation ledgers begin with each desk’s next post-cutover analysis; historical
  cycles were not fabricated retroactively.
- No learning claim is promoted at cutover. Evidence must accumulate naturally.
- Catch-up needs the app/repo services to start after sleep; it cannot run while the
  laptop is powered off.
- Scan health is calibrated to each desk's coverage/scoring history. An intentionally
  narrow strategy universe is not itself degradation; the retired generic
  `min_healthy_universe: 150` check falsely flagged `quiet-strength` at 89 names.
- Pre-cutover journals may contain unverified transactional prose; consult the
  machine execution record and ledger.
- The two old `system-overhaul` and `ui-redesign` worktrees are quarantined legacy
  branches. Do not work inside them or trust their stale `CLAUDE.md` files. Decide
  separately whether to archive/remove them.

## 10. Verification and maintenance

Before claiming a change complete:

```bash
.venv/bin/python -m pytest tests/ scripts/tests/
.venv/bin/python scripts/verify_system.py
cd dashboard && npm run lint && npm run build && npm ls --depth=0
git diff --check
```

Final remediation gate on 2026-07-29: **1,859 backend tests passed**; dashboard
lint/build/dependency-tree checks passed; `verify_system.py` reported all 32 desk
checks green; all 8 configs validated; and the production-data fingerprint was
byte-identical before and after the full suite (6,931 non-backup files).

Direction B Phase 3 worktree gate on 2026-07-30: **1,891 backend tests passed,
5 skipped**; 39 Control Room frontend tests passed; dashboard lint, TypeScript,
and production build passed. The isolated worktree copy intentionally omitted
fresh backup material, so its verifier reported backup-freshness only; the
untouched main data tree passed all 32 operational checks.

Control Room final local-cutover gate on 2026-07-31: **1,891 backend tests
passed, 5 skipped**; **81 Control Room frontend tests passed**; dashboard lint,
TypeScript, production build, dependency-tree, and `git diff --check` passed.
The canonical main data tree passed all 32 operational checks and its portfolio
tree was byte-for-byte unchanged by the full gate.

Telemetry-durability gate on 2026-08-26: **2,013 backend tests passed** (202
integration). Three defects fixed after `quiet-strength` went blank in the
dashboard: (1) its `stale_prices.json` carried a stray trailing `}` from two
unlocked concurrent writers, and `_load_stale_tracker`'s bare `json.load` — read
at the top of `load_portfolio_state` — turned that into a hard 500 on every route
for the desk; loading is now fail-soft with top-level dict validation, saving is
atomic, and the portfolio lock spans the full read-modify-write (the unlocked
cycle had also been losing resets, giving the desk phantom stale counters that its
own journal flagged for four cycles while steering allocation). (2) `/performance`
had 500'd on **every** desk since 2026-03-25 — attribution parsed transaction
dates with no format against books holding both bare dates and ISO timestamps —
and loaded state portfolio-blind, so it served the default desk's numbers under
every desk's URL; both fixed, `portfolio_id` threaded through all call sites.
(3) `refresh_prices` unpacked 3 of a 4-tuple (latent; no live callers).
30 isolated regressions, verified failing against the pre-fix code.

After-hours retry lifecycle gate on 2026-08-04: **1,942 backend tests passed**;
**194 integration tests passed** when run first; **92 dashboard tests passed**;
dashboard lint, TypeScript/production build, dependency-tree, and `git diff --check`
passed. The exact Consensus Lag missing-sells/dependent-BKNG sequence, bounded
observed-price provenance, zero-fill decision retention, terminal retry, and partial
fill idempotency have isolated regressions.

Tests must leave production `data/` unchanged. Use `MCR_DATA_DIR` isolation and the
existing production-cache guards. Do not run the full and integration suites in
parallel from the same working tree; the full command already includes integration.

This file is a snapshot with a 20 KB hard ceiling and ~15 KB target. Update sections
in place. Put durable incident/audit detail in `docs/state_archive/`, not here. Roster,
test totals, service PIDs, positions, coverage, and scan ages must be re-derived on
the day they are quoted.

Historical authority:

- `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md` — full prior log.
- `docs/state_archive/2026-07-29-full-system-remediation.md` — this remediation’s
  rationale, architecture, and visual evidence flow.
