# MicroCapRebuilder — Project State

> **Current snapshot, not a session log.** Read this first; derive volatile facts
> from code/data rather than trusting remembered counts. Historical detail lives in
> `docs/state_archive/`. **Last verified: 2026-09-25.**

## Local OpenAI response repair — 2026-10-14 (not deployed)

Authoritative VPS remains v9; a pinned read-only check today confirmed the active
release, healthy API and approximately 50 GiB free. Earlier read-only receipts
show successful MAX/MAX2 scans and completed OpenAI PM calls alongside MAX's
October 9 missing-completion failure. Its initiating provider/transport reason
was discarded by the old adapter and cannot be recovered from those traces.

The local candidate preserves v9 and changes only four runtime modules:
llm_provider, ai_allocator, decision_trace and journal_finalizer. It admits the
SDK-parsed completed envelope immediately, closes without draining past that
terminal event, rejects incomplete/failed/refused output before proposal parsing,
and preserves bounded provider-failure receipts with unknown usage left unknown.
Optional receipt failures cannot discard completed plans. Journal diagnostics are
scoped by context, desk and trace; existing pending recovery behavior is retained.
Prompt, model, effort, token budget, scoring, trading and learning rules are unchanged.

Final offline local gate: 2410 passed, two accepted baseline configuration
failures, nine conditional skips, six subtests. Both failures reproduced on the
unchanged archived main baseline. Real-SDK synthetic SSE and real Analyze-service
tests verify two validated BUY proposals reach the approval slot without changing
synthetic positions/transactions, including post-completion read failure and
receipt-writing failure. In-process API health, immutable-code output-path checks
and dependency consistency passed. Independent GPT-6.1 Sol/High source review
accepted the final implementation; reviewer did not rerun tests. No provider call,
deployment, production state synchronization, Execute or Mac writer restart ran.

External QA: mcr-hosting-git-baseline/qa/response-contract-20261012. Candidate source
is still uncommitted in the release worktree, separately from protected main work.
Remaining gates: separately authorized isolated Linux validation, code-only v10
deployment with verified no-rotation backup and coherent bindings, then an explicitly
authorized paid manual Analyze. Offline tests do not prove provider reliability
or establish token exhaustion as the old failure's cause. Jobs/bot stay disabled.

## Hosted status and verified price repair — 2026-10-09

The private authoritative VPS runs approved v9 (`d091090761bb`), healthy, armed
and unfenced. Mac production writers remain disarmed. Exact approved artifactSHA256:
`d091090761bb2275b7f4cdae1476db99f4af54dfee609cb906c74499e54cbb53`.
It is basecommit`d68fedbd8d86c42fc3fc9ad06c383b485ecd9e60` plus four declared source
overlays: yf_session, portfolio_state, analytics and book_backup_broker. The repair
remains uncommitted locally; no Git push or artifact substitution was performed.
The three scoring runtime files and frontend are byte-identical to v8.

The repair shares uncached transport admission across position/benchmark callers,
bounds admission waits and coordinates completion/quarantine. Root book captures
validate the established idle-retired missing-ledger exception on protected copies
via the canonical state authority. Price freshness, cross-source, drift, scoring,
trading and learning rules are unchanged. No ledger was invented for the retired
screenshot desk.

Linux gate101passed with synthetic state, denied network/credentials, read-only
code and no production-path access. Local full gate2375passed,2previously accepted
configuration failures,9conditional skips,6subtests. Independent source/orchestration
review found no remaining blocker; requested GPT-6.1Sol/High routing was not independently
observable. Verified fresh no-rotation backup/detached restore reconciled15desks.
Coherent activation/observer/recovery bindings and actual final parity across3412
canonical files passed. Fresh quote-only checks retrieved SMCI/SIMO daily and observed
one-minute prices with quarantine clear/lock released; SIMO's16:00bar met the existing
bounded last-observed rule, not a relaxed freshness limit. Actual fleet book-copy
broker succeeded for15desks. Private HTTPS health passed; API remains loopback-bound.
Telegram and all automatic action units remain masked/inactive. No Scan, Analyze,
Execute, trade retry, paid MCR call, state sync or Mac writer restart ran.

Two failed maintenance attempts recovered to v8 while preserving newest DATA;
experimental Yahoo cold-cache initialization/failed-unit naming were corrected in
the isolated probe/orchestration before the final successful v9 pass. Synthetic
scratch was removed; old releases, all archives and private on-server diagnostics/
detached restores remain intact. Existing email latch is inactive. The remaining
functional gate is the owner's manual Analyze/approval/Execute; retained MAX2
proposals and MAX's prior analysis were preserved. See external hosting QA
`price-recovery-20261009/DEPLOYMENT-REPORT.md` for evidence and leftover paths.
Git desk configs/journals and the roster below remain historical development inputs.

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

Current registry: **4 active** desks (`max`, `max2`,
`asymmetric-catalyst-hunters`, `unloved-microcap-cash-cows`), **8 paused**
desks (`quiet-strength`, `consensus-lag`, `maxfork`,
`reinvestment-engines`, `trump`, `wildness`, `gregmac`,
`reality-override`), and **1
retired** desk (`5years`).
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

The dashboard/CLI is the primary operator approval path. A legacy Telegram
APPROVE callback in `scripts/telegram_bot.py` still posts to the execute endpoint
without a proposal selection; `analysis_service.execute_slot` treats omitted
selection as the whole eligible batch. Do not describe Telegram as send-only or
assume that all callers select individual IDs. This code path was inspected on
2026-09-05; bot availability and successful runtime execution were not tested.
Analyze and execute remain manual; no cron entry may start a PM analysis or
approve/execute a proposal.

The legacy manual Buy/Sell/Close-All controls are a deferred operator-only path.
They are not the canonical workflow and were deliberately not broadly refactored in
the 2026-07-29 remediation.

## 3. Decision and execution invariants

- Proposal IDs are created by MCR immediately after model output is parsed, before
  validation. Accepted, rejected, and malformed proposals retain identity.
- Dashboard execution accepts exact proposal IDs, not tickers or reconstructed
  action objects.
- Trade Review previews use the analysis price snapshot when holdings and cash
  still match, reconstructed from the slot's unrounded position weights and equity.
  Legacy slots and partial-fill retries use the persisted current book. Execution
  still re-prices independently. Blockers show actual constraint reasons and
  permitted shares; a sizing limit is not labeled as a rejected funding sell.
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

After-hours PM analysis retains each scored candidate's last regular-session bar
as its labeled decision price. It does not request sparse one-minute extended-hours
quotes for the entire buy board. These proposal prices are not fill prices;
execution obtains and validates its own price under the existing off-session rule.

## PM response contract (2026-09-07)

MAX2 routes PM allocation through OpenAI `gpt-5.6-sol` and its post-execution
journal finalizer through OpenAI `gpt-5.6-terra`.

MAX2 discovery uses specialized scans (`score_all_enabled: false`) with a
100-name ceiling. On 2026-09-26, the operator lowered its discovery liquidity
minimums to 20,000 average daily shares and $3,000,000 average daily dollar volume.
The configured signal scans and strict share-volume enforcement remain enabled.

Asymmetric discovery's operator-selected range is $50 million–$500 billion market
cap and $0.50–$5,000 per share as of 2026-09-26. The universe declarations and
upstream screener market-cap range match those discovery limits.

Anthropic PM allocation now requests a compact `pm-plan-v1` JSON schema: actions,
typed evidence, a 150-word thesis and at most 400 words of decision notes. A full
journal replacement is no longer requested. Narrative-only violations are
quarantined independently: the raw response and cleanup reason remain in the
decision trace while a complete, locally valid action plan continues to
deterministic validation. High effort remains the default;
48,000 output tokens are allowed initially and one 64,000-token fresh generation
is permitted only after explicit `max_tokens`, with unchanged book/config and
bounded evidence age. Refusals, transport failures and invalid schemas fail closed.
There is no partial-JSON recovery. Input admission is 64,000 counted tokens with
per-section gates; no evidence is silently dropped. Transport retries are disabled.
Generation deadlines are 15/20 minutes; late worker results cannot publish proposals.
Remote cancellation/billing cannot be guaranteed after a network interruption.

Trace receipts include per-attempt input/cache/output usage, prompt hash, schema,
limits and stop reason. Thinking-token usage is not independently available and
is not fabricated. Trade Review receives the durable validated slot before journal
prose work. New-contract terminal cycles enqueue idempotent recovery records for
an independent, per-desk serialized worker; legacy slots retain reconciliation.
The journal finalizer refuses truncated output. No effort-quality replay has been
run; the new ceilings are operating defaults, not empirically optimal settings.
Anthropic PM desks admit up to 64,000 counted input tokens. Section targets remain
book 4K, candidates 12K, market 2K, and memory 2K; hard section ceilings are 10K,
40K, 16K, and 16K respectively. MAX2's ranked short-horizon board counted at 43,827
and MAX counted at 33,215 on 2026-09-08, so the former 32,000 fleet ceiling rejected
both before provider dispatch. A subsequent MAX prompt exposed an overly tight 4K
market-section ceiling at 4,314 tokens; the rebalanced ceilings treat the 64K total
as the primary cost bound while still catching pathological section growth. Inputs
remain fail-closed above the new bounds. The ceiling was raised to 64K on
2026-09-08 after Reality Override measured 52,540 tokens under the prior 48K gate;
section ceilings remain in force and no evidence is silently dropped. Verification:
204 integration tests pass; full backend gate: 2,041 pass and four unrelated
failures (two rollout-flag expectations, two date-sensitive lineage fixtures).
After narrative-isolation hardening, 98 focused allocator/contract tests pass.
The saved 2026-09-08 Asymmetric response replays as its original zero-buy,
zero-sell PM plan with only the over-budget notes omitted.
On 2026-09-25, MAX again fell back before provider generation: current headlines
raised its market section to 9,508 tokens against the former 8K gate, although
the entire saved request counted only 38,142 tokens. The market ceiling is now
16K; the 64K whole-request gate and all other section ceilings still apply.
The affected PM tests pass (105), and a synthetic high-effort Opus structured
output call returned a complete, locally valid plan. The full backend suite
passed 2,059 tests with four pre-existing configuration/date-sensitive failures;
a new live MAX analysis was not started for verification.
Asymmetric's allocator prompt labels configured factor weights as active score
construction, explicitly defers current factor-health judgment to the efficacy
report, and excludes unvalidated shadow weight candidates from PM context. Other
desks retain their existing factor-weight prompt wording.
It also gives Asymmetric an explicit objective to maintain at least one holding
while preserving evidence, deterministic validation, and human approval gates.
Dashboard: 20 affected tests, lint and build pass. Local API health is OK.
System audit flags existing operative-stop persistence for reinvestment-engines
and 5years. No paid PM replay or trading execution was performed.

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
`pure-score-chaser` (Top Score Candidates) now uses these same three disabled
context/learning switches and OpenAI `gpt-5.6-sol` for PM allocation (2026-09-26).
Its scan uses the full supported US exchange-listing feed every run: curated/ETF
sources are off, extended-tier and discovery scan limits are explicitly null, and
deterministic fundamentals resolution replaces random-500 sampling. Operator-set
price/liquidity/cap filters still apply; the ranked watchlist retains its 150 slots.
Its watchlist sector cap is explicitly disabled (`max_sector_pct: null`). That
operator choice is honored before either balancer branch, independently of the
metadata/lifecycle rollout flag; omitted settings retain the legacy default and
explicit numeric call-site overrides still apply. Execution sector constraints
were already disabled. Verified with 112 focused tests, the live config/balancer,
API health after restart, and all four desk system-verifier checks (2026-09-26).
The scoring architecture audit and proposed mandate-specific selection design
are in `docs/research/2026-09-26-scoring-architecture.md`; this is research only,
with no factor/weight rollout. Refreshed efficacy evidence is kept with that
report rather than published to live gate inputs.
Omitted scan limits preserve the other desks' existing sampling behavior.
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

On 2026-09-25, the local bar-store audit traced a broad quarantine surge to
catch-up ingests that saved an intraday daily candle. When Yahoo later returned
that session's final close, the overlap detector treated the one-bar change as
a data error. The ingest now withholds today's candle before 17:00 ET and
excludes only provenance-confirmed intraday candles from basis comparison;
completed overlap bars still guard splits and bad ticks. Score-all discovery
checks each ticker's last stored session and fetches stale names from the
network. The market-data health endpoint reports a completed ingest below 80%
coverage as degraded. Same-day score-all rescans now replace changed score
rows in `daily_scores.jsonl`, so a repaired bar can change today's watchlist
rank instead of leaving the first scan's stale score in place.

Live repair verification at 11:56 ET on 2026-09-25: the full ingest covered
5,548/5,721 tickers (97.0%), quarantined 108, healed 3, filled 16,935
historical gaps, and reported zero throttling. The four active score-all desks
then completed scan-only refreshes with healthy scan verdicts. Their current
boards had a 2026-09-24 local bar for 498/500 (`max`), 150/150
(`asymmetric-catalyst-hunters`), 131/131 (`unloved-microcap-cash-cows`), and
133/134 (`reality-override`) names. The scan path fetched the remaining stale
or absent universe names from the network; no trading-book refresh or execution
was part of these scans. The separate specialized `max2` scan then recovered
through the normal 12:00 ET maintenance catch-up and finished healthy. Recheck
the current store and scan health for any later operational claim.

## 8. Dashboard and services

API: `127.0.0.1:8001`. Vite: `127.0.0.1:5173`, proxying `/api`.
Control Room is default; `?ui=classic` preserves the legacy fallback.
Counts, progress and failures must reflect backend facts.
Settings review validates only explicit edits to visible fields. Missing optional
keys (including a new desk's model override) and null controls do not create phantom
changes or block valid edits; explicitly cleared or invalid inputs still block save.
Universe filter edits in Settings also update the scanner's matching discovery
bounds and an enabled screener's market-cap bounds; conflicting explicit edits fail.
Completed scan counts are recovered from durable health records when the API has
no in-memory job, including after restart or a CLI scan; failed records stay visible.

The Observatory (2026-09-26) fits the animation to its stage, adapts name density,
expands securities/event details on demand, and offers full-window Focus view.
Escape closes evidence or exits focus. Receipt-driven light paths follow named
output; decorative motion pauses and respects reduced motion. Completion stays
visible until explicit, mode-matched Trade Review. Failed PM calls remain distinct
from hold decisions. Review retains proposal-ID selection, deterministic preview,
Arm → Commit, and retryable partial fills.

[UI contracts, replay semantics and verification](docs/state_archive/2026-09-26-observatory-layout.md).
After backend changes, restart the API; verify health/proxy and Telegram.
Stale logs do not prove health.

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

## Private hosting and development (2026-10-09)

The private OVH VPS is authoritative on the approved immutable v7 release.
Mac MCR writers remain disarmed; do not restart them for development checks.
Migration verified exact source/state, detached whole-state restore and all15-desk
cash/holdings/evaluation semantics, graceful drain, ordinary reboot, private UI,
permissions and email delivery/exact human ACK. No paid setup calls or MCR actions.
Telegram and scan/update/ingest/catch-up remain masked. Native backups, health/email
support and guarded approved-host startup are enabled. Retention32GiB/26hours,
only NEW managed archives eligible; legacy history protected.
The retired screenshot desk remains untouched; its absent transactions ledger
blocks supplementary full-fleet book capture, while native whole-state and
individual active-desk backups pass. Three existing stop-field diagnostic failures
on two paused/one retired desk were reproduced against unchanged original state.

Hosting support is integrated on committed main without the unfinished shadow
scoring source/research overlays. Those remain privately recoverable, not adopted.
Deployed v7 still includes the earlier overlays; no Git housekeeping deploy occurs.
Read `deploy/private-hosted/DEVELOPMENT.md` before coding/releasing. Future source
builds derive actual Git commit/packaged overlays and support exact expected-commit
checking; historical migration provenance remains explicitly historical.
The current VPS data is authoritative; Git configs/journals and old Mac copies
must never overwrite it. Local tests use disposable state. Git push does not deploy.

Local output-path repair prepared on 2026-10-09: the deployed v7 Scan failure
comes from its unmapped release-root backup/ directory. Watchlist daily safety
copies now target data/backups/watchlist/; CLI report output targets data/reports/.
These source changes are not deployed. The VPS remains on v7 and its Scan failure
remains unresolved until an independently approved release. See
deploy/private-hosted/SCAN-PATH-REPAIR.md for verification, scope and release gates.

## 10. Verification and maintenance

The shared verification and completion policy is in [AGENTS.md](AGENTS.md).
Claude's entry point delegates to it; the isolation skill provides the detailed
fixture contract. Use the checks appropriate to the change rather than running
backend, frontend, and operational gates for every edit.

Instruction guidance consolidated on 2026-09-05. This was a documentation change;
application behavior and runtime health were not revalidated by that cleanup.
Historical test results are retained in
[the verification archive](docs/state_archive/2026-09-05-verification-history.md).

This file is a snapshot with a 20 KB hard ceiling and ~15 KB target. Update sections
in place. Put durable incident/audit detail in `docs/state_archive/`, not here. Roster,
test totals, service PIDs, positions, coverage, and scan ages must be re-derived on
the day they are quoted.

Historical authority:

- `docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md` — full prior log.
- `docs/state_archive/2026-07-29-full-system-remediation.md` — remediation rationale.
