# MicroCapRebuilder — Project State

> **Current snapshot, not a session log.** Read this first; derive volatile facts
> from code/data rather than trusting remembered counts. Historical detail lives in
> `docs/state_archive/`. **Last verified: 2026-09-25.**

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

The dashboard/CLI is the only operator approval path. The Telegram bot and notifier
were removed in review phase 4 (v35); before that the bot's APPROVE callback could
execute a whole batch without a proposal selection. Alerts that used to go only to
Telegram now show in the dashboard (`scripts/execution_alerts.py` read by
`fleet_status`: a protective sell blocked on price validation, a ledger divergence
after a fill; plus the AI-bypass dock obligation).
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
- Every PM sell and trim carries a required `exit_reason` from a fixed list
  (`scripts/exit_reasons.py`: stop_hit, thesis_broken, lock_gains, make_room,
  risk_flag, mandate_drift); a missing or unknown one is kept unchecked and read as
  "Reason not given". Only `stop_hit` is checked: when the risk layer did not flag
  the ticker and price vs stop does not confirm it, the sell is kept, not dropped,
  with a `warnings` line shown in Trade Review in both views, left out of accept-all
  and of `mcr approve --yes`, and it still funds buys only because execute re-checks
  cash and `max_positions` on the sells actually ticked. The old keyword detector on
  the free-text reasoning is gone. The reason travels in the pending slot, the
  decision trace and the sell's `trade_rationale` JSON (no new CSV column); sprint
  close-out and mechanical-fallback sells carry system reasons (`sprint_close_out`,
  `risk_layer`).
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

After-hours, closed and weekend PM analysis decides on each candidate's latest
observed one-minute print (`fetch_last_observed_prices`), the same price off-session
execution fills at; a candidate with no print keeps its labeled last regular-session
bar and stays on the board. Before 2026-10-23 analysis kept every candidate at the
regular close, so the forced off-session drift guard (2%) dropped any buy whose
after-hours print had moved, even with no move between analyze and commit (JAKK
2026-10-22: $29.05 close vs $30.30 print, zero fills, slot consumed).

**Market regime switch (`regime.enabled`, per desk, on when absent).** Off removes
the regime stop from the tightest-of-four operative stop and leaves the MARKET
REGIME block and the regime-stop wording out of the PM prompt; PM lessons stop being
filtered by label. The label is still calculated and recorded on trades and shown in
the dashboard, so desks can be compared. Off does not restore the PM's own stop: the
volatility stop (entry -8%, or -10% above 5% ATR) still applies. MAX2's 5/5/5 lives in
`regime_stops`, so off removes its 5% stop too.

**Market regime redesign (2026-11, `docs/review/2026-11-regime-proposal.md`).** Two more
per-desk switches, both on when absent, used only while `regime.enabled` is on:
- `regime.pm_view` (`trend_weather` | `classic`). The PM's market block states the
  benchmark's **Trend** (UP/DOWN against the 200-day with a 2% buffer, ~2-3 flips a
  year), where it sits against the 50-day, and **Risk weather** (CALM/NORMAL/STORMY
  from VIX and the index's 20-day swings against their 1-year median), from
  `market_trend.py`. Completed daily bars only (today's bar only from 17:00 ET; the
  download refuses cache entries older than the 17:00 cutoff), no fallback symbol. Too
  few bars, a stale last bar or a failed download is UNKNOWN: the block is left out of
  the prompt with no caveat, logged, recorded in the decision trace
  (a `market_view` step, which v56 reads as an unknown step) and shown in Operations (`GET /api/system/market-view`,
  Market View in both views). Self-written lessons are filtered by Trend; old tags read
  BULL as UP, BEAR as DOWN and SIDEWAYS as either. `classic` restores the 3-way label.
- `regime.stop_mode` (`flat` | `by_label`). Flat: the regime stop sits one distance
  below entry whatever the label, the desk's `regime_stops.SIDEWAYS` (7%; MAX2 5%).
  Every label read SIDEWAYS when this was written; by the v57 deploy (2026-11-17)
  Asymmetric's `^RUT` read BEAR, so flat widens its regime stops from 6% to 7%. It stops a BEAR
  flip tightening to 6% and a BULL flip loosening to 8%. The regime stop still overrules
  a wider PM stop (Greg, 2026-11-03). `by_label` restores 8/7/6.
The 3-way label is still worked out, recorded on trades (`regime_at_entry`) and shown.
`should_buy_new_positions` (never called) and the all-1.0 position-size multiplier are
gone; `strategy_health` and the digest read each desk's own benchmark.

**Lesson approval (2026-11-06).** The Learning view lets the operator approve or demote each lesson. An approved lesson reaches that desk's PM while Memory is on, labelled as approved by the operator, and lapses if its wording or the desk's DNA changes. Ledger-bound promotion is unchanged and has never fired. See `docs/learning-governance.md`. Both views show "Based On N Trades" per lesson (the closed-trade count `ledger_stats` took from `post_mortems.csv` for the cited tickers; "Model Says N Trades" when unchecked; nothing when no count) and show records with identical wording and regime as one row. Display only: Approve and Demote still act on that row's one record (`lessons.ts` `mergeLessons`).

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
There is no partial-JSON recovery. Input admission is 96,000 counted tokens with
per-section gates (64,000 before 2026-12-01); no evidence is silently dropped. Transport retries are disabled.
Generation deadlines are 15/20 minutes; late worker results cannot publish proposals.
Remote cancellation/billing cannot be guaranteed after a network interruption.

Social heat in the brief (2026-11-20, on a branch for v59, enabled on no desk): a desk with
`social_heat_prompt: true` gets a typed `social_heat` fact (COLD/WARM/HOT/SPIKING, source
`apewisdom`) on every candidate and every holding, plus one `SOCIAL HEAT KEY` line, from one
ApeWisdom read per Analyze (`social_sentiment.read_heat`, 10 s deadline on a daemon thread). A failed,
empty, late or `DISABLE_SOCIAL` read shows `UNKNOWN` with status UNKNOWN, never COLD, so it cannot
support a buy. Off or absent leaves the prompt byte-identical. Scoring, gates and sizing do not read it.

Audience facts in the brief (2026-11-20, on a branch for v60, enabled on no desk): a desk with
`audience_facts_prompt: true` gets two typed facts on every candidate and every holding, plus one
`AUDIENCE KEY` line. `analyst_count` (RAW_VALUE/ANALYST_COVERAGE/yfinance.info) is Yahoo's
`numberOfAnalystOpinions` from the `.info` this Analyze scored the candidate with, else the shared
`.info` cache record (holdings). `volume_surge` (RAW_VALUE/MARKET_BEHAVIOR/bar_store) is mean volume
over the last 10 sessions / last 63, 2 dp, from one `market_store.current_frames` read
(`scripts/audience_facts.py`). Local data only, no network. Yahoo omits the analyst field for
uncovered names, so a real company record (`quoteType` EQUITY with a positive `marketCap`) without it
and without a rating reads `0` ("Yahoo lists no analyst coverage"), with the record's own provenance; a
cited 0 can support a buy (Greg's call, 2026-11-20). No record, a failed or partial fetch, an ETF, fewer
than 63 bars or a store that is not current shows `UNKNOWN` (status UNKNOWN), which cannot support a buy.
Off or absent leaves the prompt byte-identical. Scoring, gates and sizing do not read them.

Price facts and the candidate tail in the brief (2026-12-01, on main for v63, enabled on no desk;
Greg approved turning both on fleet-wide after v63): a desk with `price_facts_prompt: true` gets typed
`return_5d`, `return_20d`, `return_60d`, `rsi_14` and `atr_pct` (RAW_VALUE/MARKET_BEHAVIOR/
stock_scorer) on every candidate and every holding, plus one `PRICE KEY` line. They come from
`StockScore.price_facts`, which keeps only values measured from real bars (the scorer's neutral
fallbacks for short history are left out); candidates from Analyze's scoring, holdings from the risk
layer's re-score (`held_score_map`). No new fetch. `as_of` is the last bar's 16:00 ET close (never later
than now); bars older than 5 days read STALE. A desk with `candidate_tail_prompt: true` keeps the
detailed top 50 unchanged and adds the next `candidate_tail_size` names (default 150, 1-250; none on a
full-watchlist desk) as one line each: ticker, decision price, sector, and typed facts
composite_score, market_cap_m, revenue_growth, earnings_growth, forward_pe (the most-cited raw facts),
plus the price facts when that switch is on; non-CURRENT fields are named in `not_current`. Tail names
are buyable and citable like detailed rows. `record_menu`, the trace's `candidate_count`, the
`pm_reading` stage and the dashboard's "Candidates Go To The PM" count and cast now count the
presented menu (top 50 + tail, or the whole board on a full-watchlist desk), not the scored board,
on every desk. Off or absent leaves the prompt byte-identical. Both switches are in Settings > PM brief
in both views. `PUT /config` skips the watchlist rescan when every changed key is prompt-only
(`price_facts_prompt`, `candidate_tail_prompt`, `candidate_tail_size`, `social_heat_prompt`,
`audience_facts_prompt`, `ai_effort`; scan, discovery and watchlist code read none, pinned by
`tests/test_portfolio_config_api.py`) and says so in its message and `rescan_queued`.

Factor efficacy refresh and PM switch (2026-12-21, code on a branch, not yet released): the last step of
`cron/ingest.sh` runs `scripts/factor_efficacy.py --refresh-all` for every active desk after a completed
full ingest (skipped when the ingest failed, in `--fundamentals-only` runs, or with
`MCR_INGEST_SKIP_EFFICACY=1`). It has its own hard deadline, `MCR_EFFICACY_TIMEOUT_SECONDS` (default 1500 s,
never past the job budget), no new desk starts in the last fifth of it, and each desk is abandoned after 300 s,
so one hung desk costs one desk. A desk's failure is logged and never stops the others or changes the ingest's
exit code; a desk with no `daily_scores.jsonl` is skipped (no empty report). `merge_forward` still keeps a
good report when a run measures nothing, now marked `stale` with `generated_at` left at the time it was
measured (`last_attempt_at` records the failed try). New per-desk switch `factor_efficacy_prompt` (top-level
boolean, off when absent, in Settings > PM brief as "Factor track record" in both views, prompt-only so no
rescan): the FACTOR EFFICACY block reaches the PM only when this is true AND Memory is on; MAX is still
excluded. Candidate gates read the report as before (Memory on), unaffected by the switch.

Mission tracker (2026-11-28, on main for v61, enabled on no desk; built for `sprint-15`): a desk with
`"mission": {"enabled": true, "target_pct": 15.0, "floor_pct": 10.0, "on_target": "rearm",
"on_floor": "stop"}` runs in return-target sprints (`scripts/mission.py`, ledger
`data/portfolios/<id>/mission.json`, atomic under `portfolio_lock`). Sprint 1 seeds from
`starting_capital` and `created_at`. A sprint is won at start × 1.15 and failed at start × 0.90, found
from the live equity at Analyze and from the daily `total_equity` rows of sessions that closed after
the sprint began (so a crossing between Analyzes counts); money deposited or withdrawn during a sprint
is left out. Only Analyze (`observe_at_analyze`, the run that sees it) and the operator restart write
the ledger; untrusted live equity (a holding without a live price) makes no transition. Won or failed:
a `MISSION` block in the PM brief directs a full sell and no buys, `_validate_allocation` rejects every
buy, and any holding the PM did not fully sell gets a full close-out sell (validated like a PM sell).
Won re-arms at the first Analyze that finds the book flat; failed waits for
`POST /api/{id}/mission/restart`. An unreadable ledger never raises: the desk shows "Mission
unavailable", nothing is written, and buys are refused that run. `GET /api/{id}/mission` is a pure
read. Both desk views show it (Classic strip under the status line; new view Book tab and one line in
the left summary); the phone view does not yet.

Trace receipts include per-attempt input/cache/output usage, prompt hash, schema,
limits and stop reason. Thinking-token usage is not independently available and
is not fabricated. Trade Review receives the durable validated slot before journal
prose work. New-contract terminal cycles enqueue idempotent recovery records for
an independent, per-desk serialized worker; legacy slots retain reconciliation.
The journal finalizer refuses truncated output. No effort-quality replay has been
run; the new ceilings are operating defaults, not empirically optimal settings.
Anthropic PM desks admit up to 96,000 counted input tokens (64,000 until 2026-12-01).
Section targets remain book 4K, candidates 12K, market 2K, and memory 2K; hard section
ceilings are 10K, 64K (40K until 2026-12-01), 16K, and 16K respectively. The 2026-12-01
raise made room for the opt-in candidate tail: the ceilings are admission gates whose
breach sends the run to mechanical fallback, not a cost control (about $0.10 per extra
20K input tokens). Largest measured brief before it: 46.9K whole, 28.7K candidates. MAX2's ranked short-horizon board counted at 43,827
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

**Clear Memory (Desk Settings, Memory section; live in v46; the all-lessons change below is on main for the next release).**
The Memory switch withholds memory; this resets it, per desk, only when someone
confirms it. `scripts/memory_clear.py`, `POST /api/portfolios/{id}/memory/clear` with
any of three options. `notes`: `journal.md`, `journal_history.jsonl`,
`journal_pending/*.json`, and the draft on waiting proposals (claims stay, so a later
execute still records what filled). `lessons`: all of `observations.json`, including
VALIDATING and PROMOTED records (Greg, 2026-11-06, to reset MAX). The ledger keeps any
approval event, nothing recreates a record from it, and nothing reads the archive, so a
promoted lesson returns only if a person moves the file back. `history`: writes `memory_cutoff.json`, which hides closed trades,
rejections and re-entry notes dated before the clear day from the PM and from post-trade
reflection, and hides performance and learned-weights notes for as long as the file
exists. Factor efficacy, a measure of the market, stays. Never touched: the books,
post-mortems, `evaluation/ledger.jsonl`, `learning/`, `decisions/`, `config.json`, shared
observations. Files move to `memory_archive/<stamp>/` (with `manifest.json`) and each
clear appends to `memory_clears.jsonl`; all three are in the book backups. There is no
login identity, so the record says `dashboard`. Refused with a 409 while Analyze, execute
or a journal write-up runs. Any failure puts every change back. Undo is by hand with the
API stopped: move files back per the manifest, and move `memory_cutoff.json` aside.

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

What-if grading was off from v44 (2026-11-05) to this change, and is on by default again in
`cron/ingest.sh` (`MCR_INGEST_RUN_GRADING=0` turns it off; catch-up's `MCR_INGEST_SKIP_GRADING=1`
still wins). It was off because all 222,861 outcomes written were `MISSING_BENCHMARK_BARS` with no
return, and at about 77 minutes and 3.5 GB a night it was OOM-killed on 2026-11-05 at 18:38 ET.
Both causes are fixed. The nightly ingest now always stores SPY and every active desk's
`benchmark_symbol` and `fallback_benchmark` (`ingest_daily.benchmark_symbols()`; bars only, no
`.info`), because nothing in a scan universe or a book ingests an index: `^GSPC` never had a bar, and
SPY and QQQ stopped on 2026-10-23 (cause not traced). `scripts/backfill_benchmarks.py` seeds their history (dry run by
default, `--apply` to write). Grading reads each desk's ledger once, copies out what it needs and
frees the parsed events, reads each symbol's bars once, and appends outcomes in 25,000-event
batches; the ledger reader shares equal short strings across events. A graded outcome is never
re-derived (terminal); an earlier missing outcome is superseded by an appended revision with a new
event ID, and the earlier line is never touched. Outcomes are evidence only: nothing in grading
approves, promotes or changes a lesson, and no production code path calls
`transition_observation`.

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

**After-close Update (2026-11-09, PR 20, merged as `50941d2be`, live in v55).**
After about 20:00 ET Yahoo's five-day daily series leaves today's close blank
while its one-day series still carries it (all 47 holdings at 20:43-20:58 ET on
11-09). `fetch_prices_batch` now asks the one-day series for just those names and
takes a close only for the same session, after its 09:30 open, inside the bad-tick
band; anything else still fails and keeps its mark (the v49 rule stands). The stale
tracker counts only holdings left unpriced: in the after-hours and pre-market
branches the failures also name holdings priced at a daily close for want of a
five-minute-old extended trade, and the Home poll (every ~70 s from 16:00 to 20:00)
counted those, so one evening Update tipped the whole fleet to "Using Stale
Prices". An Update now returns `price_update` (one plain statement such as
"Market Closed. Prices Are Today's Close.") and `price_failures` lists only the
holdings that kept their old mark. An evening Update now moves an after-hours mark
back to the official close, as the closed-market path did before v49.

**Net P&L and Today money fixes (2026-11-09, PR 20, live in v55).** Net P&L on the
desk page, Home and the digest replays the ledger in file order through `scripts/ledger_pnl.py`;
a date sort had put Close Every Position's date-only sells ahead of their timestamped buys, so
MAX read $73.86 high. In file order realized plus unrealized equals equity minus contributed
capital on all six desks (checked read-only on the server). Today now measures every share
bought after the previous weekday's 16:00 ET close from its fill (ledger cash over shares),
and counts every sale since that close; before, only `entry_date == today` counted as new, so
MAX's Saturday buys were measured from Friday's close (Today 36,555.52 against a true 40,513.17)
and ROKU's zero round trip read -1,165.84. Saved 2026-11-09 rows were left as they are: MAX's
`regular_session_pnl` says 36,555.52 (true 40,513.17), Asymmetric Catalyst's says 46,288.11
(true 45,018.31: BUKS's stored 11-06 close was 4.92 until the 17:06 ingest corrected it to 4.96).
Restating them is Greg's call. The previous session is the newest bar-store date before the
session for the desk's names, so holidays are skipped. A weekday with no bar is treated as a holiday only
if an ingest ran after 17:00 that day; otherwise, or with an empty store, the previous weekday is used.
Early closes (13:00) follow NYSE's standing rules in `session_pnl.close_time`.

**Average cost kept at full precision (2026-11-28, on main for v62).** Averaging into a
position stored `round(new_cost, 2)` as `avg_cost_basis`, so Net P&L (ledger-realized plus
the positions file's unrealized) drifted from equity minus capital by shares × the rounding
error: the v61 check found MAX −$8.47 (ANT) and Quiet Strength +$1.20 (HAYW), with cash
matching the ledger exactly. `portfolio_state.update_position` now stores the unrounded
average; every reader formats it for display. `scripts/repair_avg_cost.py` restates open
positions from the same file-order replay (`ledger_pnl.open_holdings`): dry run by default,
`--apply` under the desk lock with a `positions.*.prerepair.csv` backup, and a desk whose
ledger shares disagree with its positions file is refused. Not yet run on the server.

**Pre-market decision prices batched, board kept (2026-12-01, on main for v62).** MAX's two
pre-market Analyze runs on 12-01 proposed nothing: the decision-price refresh sent all 477
candidates in one extended-hours request, which hit the 20 s download bound, and PRE_MARKET
dropped every candidate without a quote from the last five minutes. PRE_MARKET now takes the
after-hours path in `unified_analysis._refresh_ai_candidate_prices`: `fetch_last_observed_prices`
in batches of 50, stop at the first empty batch, a candidate with no print keeps its last regular
bar (`decision_price_source="last_regular_bar"`). Before the open the latest observed print is
this morning's trade or the prior session's last print, the price pre-market execution falls back
to; the summary line counts how many are from this pre-market session. Only OPEN still removes
candidates; PM prompt constraint 4 says so. Execution's fill rules are unchanged.

**Held names with a blank sector (2026-12-01, on main; ships in v63).** A post-IPO buy can be
stamped with a blank `sector` (Yahoo had not classified it), and once the name leaves the watchlist
nothing named its sector: MAX's 12-01 brief showed ANT (10.4% of the book) as "Unknown" and
understated Technology. `unified_analysis._build_sector_map` now fills a held name still blank
after positions.csv and the watchlist from `metadata_cache.resolve()` (local, read-only; positions.csv
is not written during Analyze). ANT and SPCX in MAX's positions.csv were stamped by hand on the
server 2026-12-01. Not covered: the dashboard's own sector breakdowns, `api/routes/intelligence.py`
`_compute_sector_breakdown` and `portfolio_state` buy-time stamping still read the raw column.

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

Phone layout "The Strip" (2026-10-29, live in v28): at ≤760px
`useIsPhone()` swaps the top bar, desk tabs and bottom tab bar for one bottom bar
(place label → Go to, fleet-wide Trade Review count, ⋯ actions), sideways swipes
between Fleet and the desks (same roster as Home), and sheets for Go to, actions
and Status. Home and the desk page have phone components; Trade Review, Journal and
Intelligence have phone branches; other screens are phone CSS only. Desktop markup
is unchanged (structural guard at 1280px). Plan:
`docs/superpowers/plans/2026-10-29-phone-strip.md`.
After backend changes, restart the API; verify health/proxy.
Stale logs do not prove health.

Talk First, Phase 1: DNA history and rollback (2026-12-18, on main, not released;
release boundary A). Every change to a desk's Strategy DNA or its derived settings
(the two market-cap bounds, maximum positions, maximum position %, default stop %,
plus the enforcement switches the contract ties to them) appends a dated version to
`data/portfolios/{id}/dna_history.jsonl` (`scripts/dna_history.py`). `PUT /config`
records it after a successful save with `source` `settings`, `chat` (with a 32-hex
`chat_id`) or `rollback`; a history failure is returned as `dna_history_error` and
never undoes the save. The first write on an existing desk seeds a `baseline`
version from the config before the change; `portfolio_factory.birth` records
`created` / `forked` (the legacy `POST /api/portfolios` create path does not; its
first edit seeds a baseline). `GET /api/portfolios/{id}/dna/history` serves versions
newest first, each with the `PUT /config` changes that restore its text and settings.
Settings (Classic and Liquid Metal) lists the versions under the Strategy DNA, marks
the current one, and restores another after an inline confirm; restore is disabled
while Settings has unsaved edits. Decision traces now load when written by a newer
build (unknown fields are ignored on read), so a later Phase 2 release can roll back.
Plan: `docs/superpowers/plans/2026-12-18-talk-first-desk-chat.md`.

Talk First, Phases 2–4: run plans and the desk chat (2026-12-18, on main, not
released; release boundary C, shipped once with Phase 1). A desk can hold one
approved run plan in `data/portfolios/{id}/talk/active_plan.json`
(`scripts/talk_plan.py`): up to 12 limits (followed strictly) and 12 goals
(attempted), each `{text, tickers}` (at most 10 tickers, 400 characters), plus notes.
Every event goes to `talk/plan_history.jsonl`. The desk's next Analyze reads the plan
just before the AI step, adds an OPERATOR PLAN block (with a book baseline for each
named ticker) to the PM brief and a `plan_response` field to the schema, and records the
plan and the PM's answer on the decision trace. It retires the plan after the trace is
saved, compare-and-swap, so a plan approved mid-run survives. **With no plan, the
prompt, schema and behaviour are byte-for-byte unchanged** (golden-prompt and
integration tests). An unreadable plan runs the Analyze unsteered and says so. Plans
never touch config, books, stops, sizing, the risk layer, validation, the constraint
engine or approval. Trade Review (both views and the phone) shows the plan, the PM's
response, system departures, and rows that touch a limited name. The desk page shows
"A plan is waiting…" with Withdraw, or "Use it again" after it is used or withdrawn.
Routes: `GET /api/{id}/talk/plan`, `POST …/plan/approve|withdraw|reactivate`.
By hand: `./mcr plan show <id>`, `./mcr plan set <id> --file plan.json` with
`{"limits":[{"text":"…","tickers":["FRO"]}],"goals":[…],"notes":"…"}` (needs at
least one item; replaces any waiting plan), `./mcr plan withdraw <id>`, and
`./mcr plan reactivate <id>`.
The chat (`scripts/talk_chat.py`, `talk_context.py`, `talk_transport.py`) runs on
`claude-opus-5-5` with server-side fallbacks (beta `server-side-fallback-2026-07-01`). It
works from a frozen context: DNA, mission, books (last saved prices, stored stops),
recent trades, vetoes, observations, the last three Analyze calls, the journal, market
and candidates, as of one stamp shown to the operator. Chats are stored in `talk/{chat_id}.jsonl`, one turn at a time (a flock;
a second turn gets 409). Each chat has a $3.00 spend limit, priced per attempt, and an
ordinary turn is refused unless the room for one Make a plan is left. "Make a plan"
asks for a structured draft; the operator edits it and approves it, optionally with
"Approve and Analyze". Routes: `POST /api/{id}/talk`, `GET …/talk/{chat}` and
`…/progress`, and `POST …/turn` and `…/plan-draft`. The UI is a "Talk first" drawer in
Classic and a "Talk First" window in Liquid Metal (`#/portfolio/{id}/talk`). It has no
phone entry: the phone shows the desk. A missing Anthropic key gives a 503 with words.
The preview harness fakes every state with `?talk=1|refusal|fallback|ceiling|busy|nokey`.
Not yet run against the real model (paid checks pending): a steered Analyze from
`mcr plan set`, a two-turn cache/fallback call, and a real chat → steered Analyze
after release.

Manual Sell with no live quote (2026-12-18, on main, not released). `POST /api/{pid}/sell/{ticker}`
accepts an optional `price` for a held name that has been delisted or bought out. It is refused
(400) unless finite and at least $0.01, refused (409) when `fetch_prices_batch` can price the
name, and refused (503) when that check itself errors. The price is rounded to the cent and
used for the ledger row, cash and position; `reason` stays `MANUAL` (the ledger has no
price-source column, so an INFO log line `operator-priced manual sell` is the record). The
response carries `price_source` (`operator` or `market`). Buy still needs a live quote. Manual
Sell in Classic and Liquid Metal (and the phone, which uses Classic) shows a price field
prefilled with the position's last price when the quote request returns 404.

Mandate gate (2026-12-18, live since v70; enforcing on aifrontier, agenteconomy and paperworkarbitrage). Clear fits take board slots first and borderline names fill the rest, also under the sector cap; the collapse check compares only scans under the same DNA and borderline setting (v71). A per-desk gate that judges
every company in the desk's scored pool once against its Strategy DNA (in, out or borderline, with a
one-line reason; `claude-sonnet-5-5`, structured output, batches of 40) and builds the watchlist only
from eligible names plus Greg's pins. It is the third write gate in `watchlist_manager._run_update_cycle`
(Step 4.5, after the fossil guard and live-discovery merge). It is off by default for every existing desk
(`mandate_gate.mode` missing or `"off"` runs the scan byte-for-byte as before; a regression test pins that)
and `"enforce"` for every desk born after the release (`portfolio_factory.birth`, forks included; `day_zero`
scans, runs the full pass, then builds the board from the verdicts). `"shadow"` writes what the gate would
do to `.mandate_shadow.json` and changes nothing. Files: `scripts/mandate_gate.py` (judging, deciding,
full pass, CLI, panel summary), `mandate_model.py` (the one model call), `mandate_store.py` (per-desk
append-only `mandate_verdicts.jsonl` keyed by DNA hash and ticker, `mandate_overrides.jsonl`,
`mandate_spend.jsonl`, `mandate_pass.json`, flock locks), `api/routes/mandate.py` (summary, full pass,
overrides, judge-one, core pins), and the Mandate panel on the Watchlist in both views (Classic
`MandatePanel`, Liquid Metal `MandateSection`) with a Settings switch. Rules that decide a scan: the gate
keeps the previous board (and says why in scan health's `mandate` block) when fewer than 95% of the pool
has a verdict, fewer than min(20, healthy board) non-core names are eligible, the count collapses below
half the recent median, the verdict file is unreadable, or the board was built under an older DNA. Editing
the DNA starts a new full pass (the API route starts it; `mcr mandate judge DESK [--yes]` does it from the
shell, estimate first). Costs: about $2 per 1,000 names for a full pass, a daily cap of $5 per desk
(`max_usd_per_day`), judge-on-scan limited to 80 names and 45 s. The pass runs inside the API process as a
`mandate-pass-<desk>` thread, so no new systemd unit or job timer is needed, and the email observer's
disabled scan/update/ingest/catch-up timers are untouched. The gate is on the server's API key path: no key
means passes and judge-one fail in words ("No Anthropic key is set on this server.") and bill nothing.
Operator steps after release (each needs Greg's go; the first passes are paid, about $3.20 together):
set `mandate_gate.mode` to `"enforce"` on `aifrontier`, `agenteconomy` and `paperworkarbitrage` (saving the
Settings switch starts the pass at once; or edit the config, then `mcr mandate judge <desk>` and `--yes`);
read each desk's Excluded list after its first gated scan and override what is wrong (if more than about 1
in 10 of the top 100 verdicts is wrong, fix the prompt and bump `PROMPT_VERSION`); watch cost, waiting
counts, board swings and whether ANT, NVDA, MSFT, TSM and AMD reach AI Frontier's board for a week. The
preview harness fakes the panel with `?mandate=full|off|offrows|running|interrupted|failed|preserved|names|empty|shadow`.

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

Today counts shares sold today (`scripts/session_pnl.py`, 2026-11-05, live in v44): the held-position sum from
audit 1.1 plus sale price against the prior close from the bar store, or against the fill for shares bought today. It's added from the
open on, not before it. A name with no stored close is left out and logged. Replayed on 2026-11-05's real books, MAX2 goes from -$12,600
to -$93,136 and the fleet from -$77,769 to -$167,293, against an equity change of -$169,052. The Holdings total still covers held names only.

## Private hosting and development (verified 2026-10-23)

The private OVH VPS is authoritative on the approved immutable v57 release `v57-4416eb9eefd5`,
deployed 2026-11-17 17:30:31-17:36:44 ET from main `7434bfdd6` (PR 22, the market-regime redesign: Trend and Risk
weather for the PM, flat regime stop, `scripts/market_trend.py`, `GET /api/system/market-view`), at Greg's go, given
in the orchestrating session. The deploy waiter (`mcr-deploy-v57-r1`) was launched at 15:01 ET from the orchestrating
session; the build, server tests, checks and this record from a side session. Requirements are unchanged, so it uses
v52's venv. Harness 1194 passed, 2 skipped, 4 deselected, one warning (pytest's own); the upload-time preflight was
ready on the first try. After the switch, API state is identical for every desk, `mcr verify` reconciles on all six
desks checked (MAX2 included), the only non-200 routes are the three known `factor-efficacy` 404s, the API log has
no errors (only yfinance's INFO lines about its unwritable TzCache folder), the API worker loads pandas from the
v52-yfinance venv, `market_trend` imports cleanly in the read-only sandbox, health is green and all seven timers are
active. The market view reads both benchmarks OK (501 bars to 2026-11-17, VIX 25.46): `^GSPC` Trend UP since
2026-04-09, weather STORMY, pulling back; `^RUT` Trend DOWN since 2026-10-14, weather STORMY. No desk sets
`regime.pm_view` or `regime.stop_mode`, so all use `trend_weather` and `flat`; the regime is on for Asymmetric
Catalyst (`^RUT`), Paperwork Arbitrage and Durable Value (`^GSPC`), and off for MAX and Agent Economy. No live stop
moved at the deploy (every `positions.csv` was last written by the 16:15 ET Update, under v56), and recent decision
traces load on every desk. Paperwork and Durable Value read SIDEWAYS, so their regime stops already sit 7% below
entry. Asymmetric's `^RUT` label read BEAR, so its three regime stops (JAKK, PHR, TWFG) sit 6% below entry and
flat widens them to 7% at the next Update (2026-11-18 09:32 ET) unless the desk is set to `by_label`. Net P&L
equals equity minus starting capital (no deposits) to the cent on all five: MAX 267,543.07, Asymmetric Catalyst
179,264.43, Agent Economy -11,642.15, Paperwork Arbitrage 2,276.65, Durable Value 9,255.05. That day's 17:00 ET
ingest ran on v56 (17:00:00-17:23:15, rc 0, 5,031 of 5,230 tickers covered, 147 quarantined). Rollback to v56:
`systemd-run --unit=mcr-rollback-v57 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-v57-input/deploy-v57.py rollback`.
Materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v57-20261117/` (`v57-gen.py` rolls v56's
files forward, adds the two PR 22 test files and the market fixture to the harness, and the import and market-view
checks to `v57-live.sh`); the next release is v58. Free disk is 26.7 GiB.

Before v57, v56 was the release: `v56-918a86489208`,
deployed 2026-11-10 17:30:34-17:36:53 ET from main `d6fcd6b3e` (PR 21, merged as `0badd99a2`, plus the one-line
`.dt.day_of_week` fix for a pandas deprecation warning), at Greg's go, given in the orchestrating session. The
deploy waiter was launched at 15:01 ET from the orchestrating session; the build, server tests, checks and this
record from a side session. A first build from `0badd99a2` (`v56-884042096958`) was superseded before launch to
take the warning fix; its server copies are kept beside the new ones with the suffix `.superseded-884042096958`.
It is PR 21: `scripts/session_rows.py` makes a session's saved row its official close (the book at the close,
every holding at the stored `close`); the 17:00 ingest trues up the last five sessions, an Update after the
ingest writes the official row, a late Update refreshes `regular_session_pnl`, and there is no weekend or
holiday row. `scripts/restate_snapshots.py` restates history (dry run by default; `--apply` under the desk lock,
keeping `daily_snapshots.<stamp>.prerestate.csv`). The main session applied it at 17:38 ET on all seven desks
(originals `daily_snapshots.20261110_1738xx.prerestate.csv`); a second dry run changes nothing. Left as saved: MAX 6
and Unloved 11 rows (delisted names with no stored close) and Unloved's 11-10 row (names outside the ingest universe
while paused). Paused desks are skipped by the ingest true-up. Requirements are unchanged, so it uses v52's venv. Harness 1108 passed, 2 skipped, 4
deselected, one warning (pytest's own, as in v55). The upload-time preflight at 14:43 ET failed
`quiescent_no_unknown_writers` while the dashboard was in use; the waiter's own preflight passed before the
switch. After the switch, API state is identical for every desk, `mcr verify` reconciles on all six desks checked
(MAX2 included), the only non-200 routes are the three known `factor-efficacy` 404s, the API log has no errors
or warnings, the API worker loads pandas from the v52-yfinance venv, both new modules import cleanly in the
read-only sandbox, health is green and all seven timers are active. The active roster is five desks: MAX2 was
paused from the dashboard at 13:57 ET that day, before the deploy (Unloved Microcap Cash Cows is also paused).
Net P&L equals equity minus starting capital (no deposits) to the cent on all five: MAX 318,495.47, Asymmetric
Catalyst 190,342.52, Agent Economy -2,946.92, Paperwork Arbitrage 3,288.81, Durable Value 13,187.51. That
day's 17:00 ET ingest ran on v55 (17:00:00-17:22:48, rc 0, 5,041 of 5,238 tickers covered, 145 quarantined), so
no ingest true-up has run on the server yet; the first is 2026-11-11 at 17:00 ET. The saved 2026-11-10 rows are
the 16:15 Update's, written under v55. Rollback to v55:
`systemd-run --unit=mcr-rollback-v56 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-v56-input/deploy-v56.py rollback`.
Materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v56-20261110/` (`v56-gen.py` rolls v55's
files forward, adds the two PR 21 test files and the new-module import check to `v56-live.sh`); the next release
is v57. Native backups are 8 of 14, books 15 of 100, and free disk is 27.5 GiB.

Before v56, v55 was the release: `v55-59dca1283f8b`,
deployed 2026-11-09 22:15-22:22 ET from main `50941d2be` (PR 20), at Greg's go ("Yes, v55 tonight"). The merge and
the deploy waiter were run from the orchestrating session; the build, server tests, checks and this record from a
side session. It is PR 20 (section 7): an after-close Update recovers today's close from Yahoo's one-day series and
says "Market Closed. Prices Are Today's Close." instead of counting holdings as stale; Net P&L replays the ledger in
file order (`scripts/ledger_pnl.py`); Today measures shares bought after the previous close from their fill, with
the previous session taken from the bar store. Requirements are unchanged, so it uses v52's venv. Harness 1081
passed, 2 skipped, 4 deselected; preflight ready. After the switch, API state is identical for every desk, `mcr
verify` reconciles on all 6 desks, the only non-200 routes are the three known `factor-efficacy` 404s, health is
green, no units failed, all seven timers are active, the API log has no errors or warnings, and the 22:30 ET
catch-up and health runs succeeded. `v55-live.sh` now checks Net P&L: on all six desks `all_time_pnl` equals equity
minus starting capital (no desk has deposits) to the cent, so MAX no longer reads $73.86 high (MAX 308,396.76,
MAX2 323,677.28, Asymmetric Catalyst 177,415.94, Agent Economy -10,021.79, Paperwork Arbitrage 2,878.16, Durable
Value 10,322.65). The saved 2026-11-09 rows were not restated: MAX's `regular_session_pnl` still says 36,555.52 and
Asymmetric Catalyst's 46,288.11 (restating them is Greg's call). At 22:24 ET, with no Update since the 16:15 ET
one, the overview's Today read MAX 37,721.37 and Asymmetric Catalyst 45,248.11, not section 7's true 40,513.17 and
45,018.31; not explained, and possibly the marks still carrying after-hours prices. Not yet seen on the real server:
a real after-close Update on v55 (Greg's to press; none had run by 22:30 ET), the "Market Closed. Prices Are
Today's Close." line, or Today for a session with an off-session buy measured from its fill.
**Seen 2026-11-09 about 22:45 ET:** Greg pressed Update All on v55. No failed fetches, no holding at the stale
threshold, no warnings. Today then read MAX 40,513.18, Asymmetric Catalyst 45,018.31, MAX2 46,856.72, Agentic
Economy 9,035.01, Paperwork 100.80, Durable Value 8,061.56 and fleet 149,585.58, equal to the independent
ledger-and-official-close audit to the cent, and Net P&L equals equity minus starting capital on all six desks.
The earlier 37,721.37 and 45,248.11 were the positions' regular-session figures saved by the 16:15 update under
the old code; the Update recomputed them. It also rewrote the day's saved rows, so MAX's 2026-11-09 row is now
right. Asymmetric Catalyst's saved equity change for the day still reads 46,058.31, because its saved 2026-11-06
equity is 1,040.00 below its value at that day's official closes (BUKS).
**Saved rows corrected 2026-11-09 23:05 ET, at Greg's request,** under the desk locks, originals in
`/var/tmp/mcr-snapshot-fix-20261109/` on the server: Asymmetric Catalyst 2026-11-06 (positions 889,557.04, equity
1,132,167.83, day and regular session 3,890.92, 0.34%) and 2026-11-09 (day and regular session 45,018.31, 3.98%);
`regular_session_pnl` for 2026-11-09 on MAX (36,555.52 to 40,513.18) and Agentic Economy (9,108.58 to 9,035.01),
which an Update does not refresh once saved. Books reconcile on all six desks afterwards.
**Still wrong, older history:** a day's saved row is whatever the last update of that day wrote, usually the 16:15
one, which carries after-hours trades and provisional closes. Against equity at official closes (ledger replay,
bar store), saved equity is off on about one day in three since 2026-10-26, by up to 24,879 (MAX 11-03 -24,879,
10-28 +3,165, 11-05 -2,522; MAX2 10-28 -4,788, 10-30 -8,897, 11-03 -10,770, 11-05 -2,878; Asymmetric 10-30
-4,408, 11-03 +3,740; Agentic Economy 10-28 -17,942, 11-03 +2,781; Durable Value 11-03 +6,221). Each error
reverses the next day, so equity now and Net P&L are right, but daily figures and the curve are not. Not yet
fixed on the server. **Fixed in v56 (PR 21, merged as `0badd99a2`):** `scripts/session_rows.py` makes a
session's saved row its official close (the book at the close, every holding at the stored `close`); the 17:00 ingest
trues up the last five sessions, an Update after the ingest writes the official row, a late Update refreshes
`regular_session_pnl`, and there is no weekend or holiday row. `scripts/restate_snapshots.py` restates history (dry
run by default; `--apply` under the desk lock, keeping `daily_snapshots.<stamp>.prerestate.csv`). Its dry run against
the server's books is in the shared notes (`snapshot-restatement-dryrun-2026-11-09.md`); applying it is after a
release, from the main session (done 2026-11-10 17:38 ET, see v56). Rollback to v54:
`systemd-run --unit=mcr-rollback-v55 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-v55-input/deploy-v55.py rollback`.
Materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v55-20261109/` (`v55-gen.py` rolls v54's
files forward and adds the Net P&L check to `v55-live.sh`). Native backups were 11 of 14.

Before v55, v54 was the release: `v54-83b1a5a2b302`,
deployed 2026-11-09 19:45-19:52 ET from main `0ee62a7cf` (PR 19), at Greg's go ("Yes, v54 tonight"). The deploy
waiter was run from the orchestrating session; the merge, build, server tests, checks and the record from a side
session. It translates screener sector and industry names to Yahoo's (`scripts/yahoo_taxonomy.py`, described
below), shows unmatched names on the Watchlist and Hiring Desk in both views, and gives the creation interview
Yahoo's real list. Requirements are unchanged, so it uses v52's venv. Harness 1031 passed, 2 skipped, 4 deselected;
preflight ready. After the switch, API state is identical for every desk, `mcr verify` reconciles on all 6 desks,
the only non-200 routes are the three known `factor-efficacy` 404s, health is green, no units failed, all seven
timers are active, the API log has no errors or warnings, and the 20:00 ET catch-up and health runs succeeded.
Read-only against the server's real desk configs, `resolve_names` changes nothing for Paperwork Arbitrage, Agent
Economy and Durable Value, and translates Unloved Microcap Cash Cows' long-dash "Drug Manufacturers—Specialty &
Generic" to Yahoo's "Drug Manufacturers - Specialty & Generic"; MAX, MAX2 and Asymmetric Catalyst name no sectors or
industries. Not yet seen on the real server: a scan with the translation in its health file (the first is the
6:30 ET scan on 2026-11-10), the unmatched-names line on the Watchlist or Hiring Desk, or a desk created from
Yahoo's list. The yfinance "Failed to create TzCache/CookieCache" INFO lines in the API log (no write access to
`/var/lib/mcr/.cache`) have appeared since v52, not v54. Rollback to v53:
`systemd-run --unit=mcr-rollback-v54 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-v54-input/deploy-v54.py rollback`.
Its materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v54-20261109/` (`v54-gen.py` rolls
v53's files forward; `v54-names-check.py` is the read-only name check). Native backups were 10 of 14.

Before v54, v53 was the release: `v53-dc01d2efe25c`,
deployed 2026-11-09 18:46-18:52 ET from main `1bc5024a8` (PR 18), at Greg's go. It is the four small desk fixes:
a new desk gets its first scan and no Analyze; Trade Review has Pass (not executed, PM never told,
`dropped_at="operator_passed"`) and Discard Run (`POST /api/{pid}/analyze/discard`, batch kept in `discarded_runs/`)
in both views; three false PM prompt lines are corrected; and the screener matches industries with " - " in the
name by screening the sector and filtering on each company's own industry, on for every desk. It uses v52's venv.
Harness 921 passed. After the switch, API state is identical for every desk, `mcr verify` reconciles on all 6 desks,
health is green and no units failed. Not yet seen on the real server: a Pass, a Discard Run, a desk creation, or
the new-view motion (Greg said not to check the motion). Rollback to v52:
`systemd-run --unit=mcr-rollback-v53 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-v53-input/deploy-v53.py rollback`.
Its materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v53-20261109/` (`v53-gen.py` takes
deploy and preflight from v51's shared-venv form, harness and setup from v52's). Native backups were 9 of 14.

**Desk screener names corrected on the server, 2026-11-09 about 19:00 ET, at Greg's request,** through
`PUT /api/portfolios/{id}/config`. The creation interview is never shown Yahoo's sector and industry list, so it
invents names, and a name Yahoo does not know returns nothing with no warning. Originals are in
`/var/tmp/mcr-name-fix-20261109/` on the server.
- Paperwork Arbitrage: sector "Financials" to "Financial Services". Industries were Insurance Brokers, Payroll & HR
  Services, Business Services, Industrial Distribution, Multi-location Services, Electrical Equipment, Power
  Infrastructure (five are not Yahoo industries). Now the industries its own named companies sit in: Insurance
  Brokers, Industrial Distribution, Specialty Business Services, Waste Management, Electrical Equipment & Parts,
  Specialty Industrial Machinery, Engineering & Construction. "Software - Application", where Yahoo files ADP and
  Paychex, was left out on purpose: it would add about 100 unrelated software names, and both are already named.
  Screen went from 15 names to 127.
- Agent Economy: sectors "Consumer Discretionary" and "Consumer Staples" to "Consumer Cyclical" and "Consumer
  Defensive"; industry "Logistics" to "Integrated Freight & Logistics". With v53's dashed-industry fix its screen
  went from 53 names to 353 (234 of them software).
- Not changed: Unloved Microcap Cash Cows (out of rotation) has "Drug Manufacturers—Specialty & Generic" with a
  long dash, which matches nothing.
Merged to main as `0ee62a7cf` (PR 19, branch `claude/screener-name-translation-3adbe3`) and live in v54:
`scripts/yahoo_taxonomy.py` reads Yahoo's 11 sectors and 145 industries from yfscreen's `industry.csv`.
Names are compared ignoring case, dashes, "&"/"and", punctuation and plural endings ("Semiconductor" is
"Semiconductors"). Sectors: exact, same key or alias (GICS names, "Tech"), then a unique word match ("Financial";
"Consumer" fits two, so a miss). Industries: exact, same key or alias, then a family ("Software", "Banks",
"Insurance", "REIT", "Utilities", "Real Estate", "Beverages", "Drug Manufacturers" expand to every "X - ..."
industry), then a unique word-subset match ("Logistics"). Anything else is unmatched. `run_screen` translates
before the query (cache key from the translated names, so exact, consistent configs keep their cache), leaves
unmatched names out, and returns nothing (uncached) when every name misses or when every named industry misses.
Yahoo ANDs sectors with industries, so a matched industry whose sector the desk did not list now adds that sector
to the query and says so; this also applies on the v53 dashed path. Translations, misses and added sectors are
recorded as `screener_names` on the running scan's `.scan_health.json`; `/scan/status` and `PUT /config` return
them, and the Watchlist and Hiring Desk in both views show one line naming the misses (added sectors are logged
and reported, not shown). Both interview prompts carry Yahoo's list and the interview's names are stored as
Yahoo's. Since v54, a desk with a near-miss name (Unloved Microcap Cash Cows' long-dash industry) matches
companies, so its candidate list changes the next time it scans; no live desk has an industry outside its listed sectors today.
Names that describe what a company does ("multi-location service operators") have no Yahoo label; finding those
needs the fit check in `docs/review/2026-11-07-redesign-proposal.md`.

Before v53, v52 was the release: `v52-482860d2137a`,
deployed 2026-11-09 17:30-17:37 ET from main `ed11fa230`, at Greg's go, after the day's 17:00 ET ingest had finished.
It is review phase 11's yfinance step: yfinance 1.8.0, `curl_cffi` 0.17.0, `cffi` 2.1.1 and `certifi` 2026.10.23 in a
new venv, `/opt/mcr/venvs/v52-yfinance-1.8.0`, still on pandas 3.1.1. No screen or behaviour changes; the only code
change is a comment in `scripts/macro_context.py`. Headlines work again on this version and stay off
(`MCR_NEWS_HEADLINES` unset) until Greg turns them on. Harness 867 passed. After the switch, API state is identical
for every desk, the running API has the new venv's libraries loaded, `mcr verify` reconciles on all 6 desks, health
is green, no failed units, and there are no warnings in the API log. Not yet seen on 1.8.0: a scan, an update, an
ingest, or an off-session Analyze; the first are the 6:30 ET scan and 9:32 ET update on 2026-11-10. Watch the
`throttle` count in scan health (a throttled download now logs 2 lines, not 1) and the ingest log size (should fall
by about 11 MB a day). Rollback to v51 and its venv:
`systemd-run --unit=mcr-rollback-v52 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v42-pandas-3.1.1/bin/python -B /var/tmp/mcr-v52-input/deploy-v52.py rollback`.
Its materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v52-20261109/`.
`v52-deploy-after-ingest.sh` there is the waiter that held the deploy until the ingest had succeeded, jobs were idle
and no dashboard was polling. Native backups are 8 of 14 and free disk is 30 GiB. The old pandas 2 venv,
`/opt/mcr/releases/v3-8e522aebbf60/.venv` (574 MB), is still on the server; removing it is Greg's to run.

Before v52, v51 was the release: `v51-3b08455983e2`,
deployed 2026-11-06 about 23:30-23:36 ET from main `c25644026`, at Greg's go. v50 was uploaded and replaced before deploying, so that number is skipped.
It saves each day's regular-session P&L in the optional snapshot column `regular_session_pnl`, which Home uses with the market closed, so after-hours prices no longer leak in (Friday reads -$52,868; older rows fall back to `day_pnl`; `mcr correct` blanks rows it restates; an Update before the open, after 8 PM or on a weekend keeps the day's number). The Analyze cast sends each candidate's five-close move, and the new view arranges its dots by it on runs after this release. Classic shows failed actions as toasts through `chrome/Toasts.tsx`; read failures stay out on purpose. In the new view, the top desk orb clears the top bar on short windows. It uses v42's venv and
pandas 3.1.1. Harness 841 passed, 2 skipped, 3 deselected. After the switch, API state is identical for every desk, `mcr verify`
reconciles on all 6 listed desks, health is green, and MAX's waiting batch of 11 buys is intact. Checked in Chrome on the live site, looking only: Classic Home, Trade Review with MAX's batch, new-view Home, no console errors. Not yet seen on the real server: real Analyze moves, or a toast from a real failed action. Rollback to v49:
`systemd-run --unit=mcr-rollback-v51 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/venvs/v42-pandas-3.1.1/bin/python -B /var/tmp/mcr-v51-input/deploy-v51.py rollback`.
Its materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v51-20261107/`. To clear backup headroom before the 3:00 ET rotation, `systemctl start mcr-backup.service` runs the same job by hand: about 4 minutes, API down about 3 (13 to 7 on 2026-11-06, memory peak 5.0 GB against 1.5 GB the night before, not explained).

**Left from the 2026-11-06 Today trace.** True Friday fleet P&L was -$52,868. An Update at 21:03 ET, before v49, marked PHR, FLYW, AII, DDI and ABBV at Thursday's close, so live equity, Net P&L and Today read wrong until the next weekday 9:32 update re-marks them. Friday's snapshot rows were corrected at Greg's request (MAX2 +$4,121.32, Asymmetric Catalyst -$1,129.00, Durable Value +$721.45), with `regular_session_pnl` set on all six desks; originals are in `/var/tmp/mcr-friday-fix-20261106/` on the server.

Before v51, v49 was the release: `v49-64d76ab11361`, deployed 2026-11-06 22:06-22:13 ET from main `fc09e9147`. A blank newest Yahoo bar became a failed fetch, so a holding keeps its last saved mark, Analyze drops that candidate and a fill is refused until Yahoo has a price. Today on shares sold reads the ledger in order, and Clear Memory with the PM's notes works on the server (not yet run for real).

Before v49, v48 was the release: `v48-58cc34a72556`, deployed 2026-11-06 20:47-20:53 ET from main `64d7dd15f`, with the Liquid Metal view off by default behind a New View button. Classic also runs the Trade Review, Analyze and Settings logic moved into shared files. In the new view, autosave, Analyze launch and Update have since been used by Greg; first real commit, Manual Trade and New Desk haven't.

Before v48, v47 was the release: `v47-1f2bb7dae400`, deployed 2026-11-06 18:45-18:52 ET from main `1d33beec2`, with Approve and Demote for lessons and Clear Memory clearing approved lessons.

Before v47, v46 was the release: `v46-e77f5281722f`, deployed 2026-11-06 16:30-16:36 ET from main `b133ae56f`, with Clear Memory and the scan thread alarm fix. Its first attempt rolled back by itself when the API's health reads refreshed 26 `yf_cache` files after the close; the deploy script now leaves `data/yf_cache/` out of the parity checks made once the API is up. Roll that forward.

Before v46, v45 was the release: `v45-b59c90707bc1`, deployed 2026-11-06 15:16-15:22 ET from main `7d98f0739`, with the per-desk Market Regime switch.

Free disk is 36 GiB since 2026-11-05 19:44 ET: the deploy copies v8 to v40 (43 folders, 26.7 GB) are compressed to 4.8 GB in
`/var/lib/mcr-old-deploys-20261105/` (`CONTENTS.txt`, `SHA256SUMS`, unpack with `zstd -d --long=27`), each batch compared to its originals first.
Copies v41 to v49 and v51 to v57 stay in place for rollback. Deploys add about 0.7 GB each and never rotate. The server has a 2 GB swap file (`/swapfile`, in fstab, `vm.swappiness=10`), added 2026-11-05.

Before v44, v42 was the release: `v42-4f7bd5654dc6`,
deployed 2026-11-04 19:15-19:22 ET from main `4fd3d3780`. v43 (`v43-9a3c897c9796`, all three parts of the dashboard rebuild
together) was live 2026-11-05 12:00-13:17 ET and rolled back at Greg's request. Portfolio state wasn't rolled back: the MAX and
MAX2 trades made on v43 stand, every desk reconciles on v42, and health is green. The rebuild is reverted on main, and its
commits remain on main's history and on local branch `worktree-dashboard-rebuild`. Greg will decide what he wants from it later.
Materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v43-20261105/`. It is review phase 11: pandas 2.3.1 to 3.1.1, and the first
release with its own venv, `/opt/mcr/venvs/v42-pandas-3.1.1`. v41 and earlier keep the shared venv under
`/opt/mcr/releases/v3-8e522aebbf60/.venv`; keep it until v42 has been through a full ingest, scan, analyze and trade.
Harness 707 passed, 2 skipped, 3 deselected, run with the new venv. Before the switch, read-only on the real data with
both versions: all 21 book files rewrite byte-identical, bar store rows and checksums match, 401 sampled cache pickles
load, and the startup state check passes. After it, the API returned identical state for every desk, `mcr verify`
reconciles on all 6 listed desks, and health is green. As of 19:31 ET no scan, update, ingest or trade had run on
pandas 3 (the 19:30 catch-up found nothing to do). Rollback:
`systemd-run --unit=mcr-rollback-v42 -p RuntimeMaxSec=15min --wait --collect /opt/mcr/releases/v3-8e522aebbf60/.venv/bin/python -B /var/tmp/mcr-v42-input/deploy-v42.py rollback`,
then clear `yf_cache` if pandas 3 has written to it (those pickles don't load on pandas 2; each is evicted and refetched).
Run the deploy process from the old venv's real path, never through `/opt/mcr/current/.venv`: the swap repoints that
path, and later imports would mix the two pandas versions. Materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v42-20261104/`.

Before v42, v41 was the release: `v41-3e2e23958258`,
deployed 2026-11-04 10:47-10:53 ET from main `2eb1f934a`, during market hours (Greg's call, after about an hour of
v40's first session). It is review phase 10: only `scripts/unified_analysis.py` changed. Harness 637 passed, 2 skipped,
3 deselected. Health green, all timers active, all desks load. The phase 10 characterization tests are not in the
harness: their frozen clock covers modules under `<tests' parent>/scripts`, and the harness keeps the code in
`release/scripts`, so 140 failed there on layout alone. CI runs them on Linux and they passed on the merge commit.

Before v41, v40 was the release: `v40-d757f5fda84b`,
deployed 2026-11-03 20:05-20:11 ET from main `bf6b0f8da`. It is review phase 9 (one price-fetch layer,
behaviour-neutral) plus one deliberate change: scans ask Public.com in the regular session only. The harness now also
runs phase 9's pins and the scan guard (637 passed, 2 skipped, 3 deselected). Health green, all timers active, all desks
load.

Before v40, v39 was the release: `v39-49bf18c118ca`,
deployed 2026-11-03 19:15-19:21 ET (r2) from main `c7b10fd4d`. It is review phase 8 (swallowed errors, the whole-repo
lint, a fail-safe duplicate-fill guard, and a dashboard alert for an unreadable capital-preservation status). Harness 503,
health green, all timers active, and all desks load.

The first attempt, r1 at 18:48, failed. Its pre-deploy snapshot was the 14th native snapshot, the sealed cap. Deploy
backups never rotate, and the day had six deploys plus three v35 retries, so health saw `count_cap_reached`, and the
rollback to v38 failed health for the same reason. With Greg's approval, the store's own journaled rotation pruned to
policy at about 19:10 ET: 7 native and 9 book snapshots expired, leaving the newest per day. The server was then recovered,
the alert latch acknowledged after health went green, and r2 run. The release preflight now refuses a deploy without
room for one more native and one more book snapshot (`backup_count_headroom`).

Before v39, v38 was the release: `v38-f364e36f7024`,
deployed 2026-11-03 15:33-15:40 ET (11 min clear before the 15:45 tick) from main `3b9cf8267`. Harness 503, health
green, all timers active. v38 is review phase 7: new BUY rows record `heat_at_entry` (ApeWisdom rank bucket) and
`market_cap_at_entry_m`, fetched before the desk lock under a deadline and left blank when unknown. It also adds
`mcr ledger normalize`. At 15:40 ET agenteconomy's ledger was normalized: 2 columns added to 13 rows, all 234
existing cells identical, verify reconciles, and the schema-drift warning is gone. Backups are
`transactions.csv.pre-normalize-20261103T204040Z` and `/var/lib/mcr-normalize-20261103/`. Older rows'
heat and market-cap values came from a one-off backfill using later-dated data, so they are look-ahead.

Before v38, v37 was the release: `v37-79e77cdbb9c7`,
deployed 2026-11-03 14:48-14:54 ET from main `f46beba94`. It started mid-window with 11m43s clear before the 15:00
tick; the rule is 8+ clear minutes before the next tick, not "wait for a tick". Harness 503, health green, all
timers active, all 7 desks load. v37 is review phase 6: three opt-in per-desk Risk controls (sector and top-3
limits, crash-day stop sales, stop sales past the 2% drift check), all OFF on every desk, plus removal of a dead
PM-output position-count check. Rollback caution: v36 refuses a config with the sector or top-3 limit on.
CI now fetches the last 50 commits instead of the 2.2 GB full history, so a backend run takes about 2 minutes.

Before v37, v36 was the release: `v36-2390e26312bd`,
deployed 2026-11-03 13:32-13:38 ET (right after the 13:30 tick) from main `64b0f3152`. Materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v36-20261103/`; harness 503, health green, every
timer active. v36 is review phase 5: the config loader reports ignored keys, new desks are born without
them, and there is `mcr config ignored` / `mcr config prune [--desk X|--all] [--apply]`. At 13:39 ET the
prune was applied to all 7 desks, MAX included (Greg pre-approved; MAX's protection was lifted). It removed
87-96 settings per desk, and every value that is read was verified unchanged. Every desk loads through the
API and health is green. Backups: `config.json.pre-prune-20261103T183930Z` in each desk folder, plus copies in
`/var/lib/mcr-prune-20261103/`. To run mcr CLI commands on the server, use systemd-run as User=mcr with
runtime.env, and `hostctl.py run cli ...`.

Before v36, v35 was the release: `v35-59ef74d2aeaf`,
deployed 2026-11-03 12:15-12:21 ET (run r3, started right after the quarter-hour tick) from main
`9a7172fe2`. Materials are in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v35-20261103/`;
harness 503, health green, every timer active including mcr-email. v35 is review phase 4: about 9,400
lines of dead code removed, Telegram removed (the masked mcr-bot unit, hostctl's bot job, the activation
entry and the email allowlist are still there to retire later, together), the old rule layers gone (a
non-ai_driven desk now errors), and three former Telegram-only alerts now on the dashboard
(`scripts/execution_alerts.py`). Two attempts failed first. r1 refused because requirements.txt differed:
the venv is shared, so python-telegram-bot stays listed until a venv rebuild. r2 started mid-window, the
12:00 mcr-update tick fired inside it, the state-parity check failed and the server was left fenced; it
was recovered at 12:08 by stopping services, moving the fence aside, re-running mcr-startup and
restarting mcr-email.timer. Always start a deploy right after a quarter-hour tick.

Before v35, v34 was the release: `v34-240729ec15fb`, deployed 2026-11-03 10:45-10:51 ET (market hours, no tick wait) from main
`72788868c`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v34-20261103/`; harness 504, health green,
all 7 job timers active. v34 is the first release from the codebase review
(`docs/review/`): phase 3 money-path fixes that change no trading. In detail: the unknown-sector
lookup for a new buy runs before the book write, outside the lock, with a 10s deadline; a sale is
capped to the shares held before its ledger row is written; a blank stop or price reads as missing,
not "ok"; `backfill_dna_signals.py` and `repair_benchmark_history.py` take the desk lock; the
evaluation ledger repairs a lost final newline before appending (logged); `verify_ledger` replays
TRIM/ADD rows. §7b, off-session stops, was closed as intended: Greg's rule is to use the
pre-market/after-hours price when one exists, else the last close. v34 also carries OpenAI reasoning
summaries requested as "detailed" (gpt-6.1-terra sends none under "auto"), the desk view on the
left of Trade Review, the PM's thesis at the top of the review dock (from `/decisions/latest-call`,
only when its trace matches the batch), and a one-line session notice with the fill rules collapsed.
CI (GitHub Actions) has run on every push to main since 2026-11-02. Review status: Stage 4
phases 1-4 are done on main (CI, tests, neutral fixes, dead code: unused modules and dashboard
files, the old rule layers, the retired rule-based CLI scripts and Telegram), live in v35
(deployed 2026-11-03). `run_unified_analysis` now raises for a
desk that is not `ai_driven`. The three alerts that went only to Telegram are on the dashboard
(`scripts/execution_alerts.py`). Phase 5, dead settings, is live in v36: the list of
ignored keys is `scripts/config_keys.py`; loading a desk config logs them once (never refuses);
new desks are born without them (stripped in `create_portfolio`, because on the server the template
is a separate file in `/var/lib/mcr/data`); `mcr config ignored` lists them and
`mcr config prune --desk X [--apply]` removes them from one desk (dry run by default, locked,
backed up; `--all` plans every desk first and writes nothing unless all pass; MAX is treated like any desk since Greg lifted its protection). The prune was applied to all 7 desks on 2026-11-03. Phase 6, the
opt-in trading fixes, is on main (not deployed; for v37). Three per-desk switches, all off on every
desk, each in desk Settings under "Risk controls": the sector and top-3 limits
(`constraint_enforcement.sector_limit_pct` / `top3_limit_pct` = `"hard"`, values from
`enhanced_trading.layer3`; an unknown sector is not blocked and counts toward no sector), stop sales
on crash days (`execution.protective_sells_on_crash_days`: a stop sale gets past the 0.5x price filter
and the 30% band when Yahoo and Public.com agree within 5%, else it stays retryable) and stop sales
past the drift guard (`execution.protective_sells_skip_drift_guard`). A "protective sell" is a SELL
whose execution price is at or below the analysis-time stop (`portfolio_context.operative_stops`).
§7f needed no switch: the miscounting PM-output count cap had no live caller since 2026-07-29 and
was removed; the constraint engine already counts only new names. Rollback caution: v36 code refuses
a desk config with a limit switch at `"hard"`, so switch it off before rolling back. The order and
Greg's calls are in `docs/review/2026-11-stage2-decisions.md`. Phase 7, the ledger columns (§9), is on main
(not deployed; for v38). A BUY row now records `heat_at_entry` (ApeWisdom rank at the buy: SPIKING <=10,
HOT <=50, WARM <=100, else COLD) and `market_cap_at_entry_m` (Yahoo `marketCap` / 1e6), both fetched in
`scripts/entry_signals.py` before the desk lock on daemon threads sharing a 10 s deadline (manual buy from
the dashboard: 4 s); anything not known is written blank, never guessed, and the trade never waits on it.
SELL rows get neither column. `DISABLE_SOCIAL` leaves heat blank. `mcr ledger normalize --desk X [--apply]` /
`--all` (dry run only) adds the declared columns a ledger lacks at the END of the header with blank cells
(locked, backup `transactions.csv.pre-normalize-<stamp>`, atomic, then `verify_ledger`; refuses any file it
could not rewrite cell-for-cell). Only `agenteconomy` lacks them; the other four with a different column
order are left alone. Not backfilled: old rows stay blank (a correct backfill needs point-in-time market cap
and ApeWisdom rank, which Yahoo and ApeWisdom do not serve for past dates).
Phase 8, swallowed errors and the lint backlog (§11), is on main (not deployed; for v39). In the money
paths (execute, book/ledger writes and backups, pricing, the PM call, risk/stops/preservation, constraints,
and the analyze/execute/update routes) every catch-all or silent catch was reviewed: survived failures now
log a warning or error with the desk and ticker on the module logger (stderr, `journalctl -u mcr-api`), and
the API routes log the traceback before returning a 500. Three cases now raise a desk alert instead of
leaving the desk looking clean: a post-execute ledger check that cannot run, a rollback that cannot restore a
book file, and an alert file that cannot be read (all as `ledger_divergence`/its own kind in
`execution_alerts`). No other trading outcome changed. Greg's calls on the two fail-open cases (2026-11-03):
an analysis whose decision trace could not be saved (no `trace_id`, so the replay guard cannot run) is
marked `decision_record_error` and execute refuses it (blocked, "DECISION RECORD MISSING", nothing
written, slot kept; re-run Analyze); an unreadable capital-preservation status stays fail-open (no buy
halt, size cut or stop tightening that run) but raises a `preservation_unreadable` desk alert that the next
clean read clears. The Python lint backlog (ruff `F`/`E9`) is clear and CI checks the
whole repository against `ruff.toml`; `mcr verify` now prints each failed check's reason.
Phase 9, one way to fetch prices (§8), is merged to main (PR 13, `ffd07989b`, 2026-11-03; live in v40).
`scripts/price_layer.py` is now the one way to ask for bars, live prices, Public.com
quotes and company info, and `scripts/price_sanity.py` holds the "price looks wrong" rules, named for purpose
with their thresholds unchanged. Behaviour-neutral: pin tests stub Yahoo itself and pass unchanged on the
pre-phase-9 code. `scripts/tests/test_price_layer_boundary.py` fails on any new direct path. Still outside the
layer: the bar store (scan only), `Ticker.news`, ETF `funds_data` and `scripts/archive/`. A follow-up, Greg's
call and the one deliberate behaviour change (live in v40): the scan now asks Public.com in the regular session only
(`_refresh_live_prices`), so off-session scans use the last close, which changes MAX2's off-session scan inputs. The
empty news fetch is recorded as a finding only.
Phase 10, splitting `execute_approved_actions` (§3), is merged to main (PR 14, `2eb1f934a`, 2026-11-04; live in
v41). Pure extraction into named private steps, frozen by a byte-for-byte
harness (`tests/integration/test_execute_characterization.py`). No guard, threshold, ordering or lock scope changed.
Phase 11, pandas 2.3.1 to 3.1.1 (§12), is merged to main (PR 15, `4fd3d3780`, 2026-11-04; live in v42), after the
17:00 ET ingest ran clean on the v40 price layer. `scripts/pandas_compat.py` holds the three rules that keep the books
the same on both versions; use `concat_rows` and `set_cell` when combining book tables or writing a book cell.
Phase 11, yfinance 0.2.65 to 1.8.0 (§12), merged as PR 17 (`ed11fa230`) and went live in v52 on 2026-11-09. It also moves `curl_cffi`, `cffi` and `certifi`. Prices and MCR's own price functions match the old
version live; `Ticker.news` works again, and the headline switch stays off until Greg turns it on. Intraday bars
now arrive in New York time; every reader already converts. The checks and deploy notes are in §12 of
`docs/review/2026-11-stage2-decisions.md`.

Before v34, v33 (`v33-d0c0e1b18fef`) was deployed 2026-11-02 15:48-15:53 ET from main `9a1365f90`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v33-20261102/`; harness 504, health green.
v33 adds the PM model dropdown at desk creation and in desk Settings (list in
`scripts/pm_models.py`, served by `GET /api/portfolios/pm-models`; Opus 5.5, Sonnet 5.5, Opus 5,
Opus 4.8 default, Opus 4.6, GPT-6.1 Sol, GPT-6.1 Terra, GPT-5.6 Sol; saving writes ai_model and
ai_provider together), one-click Update all with no confirmation, and Scan / Analyze / Update
buttons beside Holdings on the desk page. It was deployed without waiting for the quarter-hour
tick (Greg's call): the deploy stops the job timers itself and still refused unless jobs were
idle and the dashboard was closed.

Before v33, v32 (`v32-78ec81460c54`) was deployed 2026-11-02 14:30-14:35 ET from main `661ec20e3`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v32-20261102/`; harness 504, health green.
v32 reworks the desk page: Fleet in the top bar is a menu of the desks (the right-hand desk rail
is gone); the header holds equity, All-time / Open P&L / Today, Portfolio DNA and an equity
chart with 1D-All ranges (session ranges chain day P&L; 1D comes from the new read-only
`/{pid}/equity-intraday`, current holdings priced through the latest session in 5-minute bars);
Closest to stop heads the side panel; Cash sits beside Holdings; the 30-session benchmark chart
and the header status dots are gone; the Ledger colours gains and losses; and `/state` reports
`pm_model` (ai_model, else `schema.CLAUDE_MODEL`), so desks without ai_model show Opus 4.8.

Before v32, v31 (`v31-08bd400db30a`) was deployed 2026-10-31 21:30-21:37 ET from main `83147384c`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v31-20261031/`; harness 504, health green.
v31 replaces the Registry's Retire with permanent Delete (`factory.delete`: paused or retired
desks only, registry entry first, then the folder and its pipeline_status / shared_scan_cache
files). v30 (`v30-e78125ea87ef`, 2026-10-31 21:00-21:07 ET, from `4547effe2`) made evaluation
ledger checks incremental within a process (six records on MAX's 213 MB ledger: 321 s to 49 s),
fetched decision quotes from Yahoo and Public.com in parallel, and made desk birth write
header-only positions and transactions.

Fleet cleanup, 2026-10-31 21:38-21:50 ET (Greg's request): the registry now holds six desks:
the five live ones (MAX, MAX2, Asymmetric Catalyst, Agentic Economy, Paperwork Arbitrage) and
paused Unloved Microcap Cash Cows. Thirteen desks were permanently deleted through
`factory.delete`: 5years, ai-picks-and-shovels, consensus-lag, gregmac, maxfork,
pure-score-chaser, quiet-strength, reality-override, reinvestment-engines, stan, stranger,
trump, wildness. The unregistered test folders repro, test-fossil, test-fossil2,
test-fossil-degraded and test-port were removed. Reinvestment Engines' orphaned-lock
acknowledgement was dropped from `/etc/mcr/activation.json` (a copy of the prior file is in
`/var/lib/mcr-deploy-v31-r1/`). That made health fail until `mcr-startup` re-ran with the API and
timers stopped, because health compares `/run/mcr/armed`'s acknowledgements to the approval.
`shared_observations.json` still names some deleted desks as historical sources.

Before v30, v29 (`v29-66939f2fc866`) was deployed 2026-10-30 00:15-00:22 ET from main `b369d7341`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v29-20261029/`; the harness passed 504
and health is green. v29 adds the phone Watch link for a running Analyze, takes a citation's
kind from the system when the PM writes a non-kind (`29e573a34`), and reads bare entry dates
as that local day. The first attempt (2026-10-29 23:31 ET) failed: Paperwork Arbitrage, active
with no fills, had no `transactions.csv`, and `hosted_startup` refuses that for any non-retired
desk, so the v28 rollback could not start either and the server was down until 23:45 ET. It was
recovered with an approved header-only ledger written under the desk lock, and the deploy
re-ran as `-r2` (the unused first stage was renamed `v29-66939f2fc866-unused-first-stage`).
Open: desk creation still writes no ledger, so a new desk with no fills blocks the next restart.
v28 (`v28-aea6b7dc03c6`, from `bbfb9679e`) shipped the phone layout "The Strip" (above),
with fixes for swipe misfires and Trade Review decisions surviving a phone rotation.
Before it, v27 (`v27-08b6fc060ae5`, from `8d4f8aa11`) gave desk Settings what desk creation sets:
- a Desk group with the name (saved through rename), plus read-only universe and starting capital;
- Maximum positions, where blank means no limit. It saves the count together with
  `enforce_max_positions` and `constraint_enforcement.max_positions`.
- Maximum loss at stop, saved with `max_loss_at_stop_source=explicit`.

v26 (`v26-df0cf01ca2f1`) is the rollback release. Prior release: v26 `v26-df0cf01ca2f1`. It was
deployed 2026-10-29 13:30-13:36 ET from main `350d27d4c`; materials are in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v26-20261029/`; the harness passed 504
and health is green.

v26 makes three scan and Analyze fixes and one header change:
- **Fundamentals refresh ahead of expiry.** `fundamentals_debt.LOOKAHEAD_DAYS` = 4, and the
  catch-up drains on `remaining_due`. On 2026-10-29, 1,635 `.info` records expired together and
  scans excluded about 200 names per desk.
- **MAX2 is no longer rescanned every ~45 minutes.** A small board that a healthy scan produced
  is no longer called stale.
- **Yahoo headline fetching is off for every desk.** `MCR_NEWS_HEADLINES=1` turns it back on.
  yfinance `Ticker.news` has returned [] since about 2026-10-01, so no PM has seen headlines
  since then, and Analyze spent about 100 s per desk asking.
- **Header:** the main nav sits on the right of the top bar, with an Update all button that runs
  Manage's bulk update.

v25 (`v25-b0f0a7fa8e59`) is the rollback release. Prior release: v25 `v25-b0f0a7fa8e59`
(dashboard-only, deployed 2026-10-28 09:15-09:21 ET from main `57fd28e07`;
materials in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v25-20261028/`; harness
498 passed, health green). v25 restores each desk's controls (inside a desk the top bar's
Manage opens that desk's command panel; the desk row links Settings directly), shows the desk
row's second line on phones again (a v23 desktop rule had clipped it), and puts every screen
outside Analyze on one control language: soft-filled pills without outlines or tracks, no
coloured left edges or edge washes anywhere, no letter-spaced labels. v24 (`v24-1b0e094a88a0`)
is the rollback release. The local preview harness (`dashboard/test-harness/home-preview.*`,
snapshot gitignored) is now kept in the repo. Prior release: v24 `v24-1b0e094a88a0`
(dashboard-only, deployed 2026-10-28 08:31-08:37 ET from main `3a70600b2`;
materials in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v24-20261027/`; harness
498 passed, health green). v24 brightens Home to the desk pages' full-strength greens/reds
and livelier desk hues, drops the hero's labels, and shows the headline pill as "YTD" (in
MCR's first year the all-time return; from Jan 1 of a later year, day P&L since Jan 1 over
the equity the year started with). Its commit message also mentions the tile layout; that
shipped in v23. A midnight attempt stopped itself on dashboard polling (an open tab), as
designed. v23 (`v23-9a0210893d4f`) is the rollback release. Prior release: v23
`v23-9a0210893d4f` (deployed 2026-10-27 20:15-20:21 ET from main `7fe881ece`; materials in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v23-20261027/`; Linux harness 498
passed, health green). v23 redesigns Home and the chrome: net P&L leads the hero (session
and cash beside it), a small blinking alert pill, every desk in one sliding row sized to the
window, all-time desk curves from the new read-only `GET /api/{desk}/equity-curve`
(chained day P&L, deposits excluded), tiles with overall return large and today's move in
the corner, near-stop risk amber and only within 3% of a stop (`HOT_STOP_PCT`, app-wide),
muted matched desk hues; an MCR mark, Fleet/Manage/Operations/Trade Review in the top bar,
market state + benchmarks + a Status button in the bottom bar; Briefing removed (old links
land on Home); Manage, Operations, Trade Review and the desk drawers restyled
(`surfaces.css`), sub-11px type raised in `control-room.css` outside Analyze, and the
Journal pane no longer overflows the window. Greg judged the drawer restyle poor (coloured
accent edges, fat/split pills, tracked tags) and deferred it; the desk Positions header and
holding cards still have the old layout. v22 (`v22-54a90b8d1dc7`) is the rollback release.
Pre-existing local test failures (unrelated; all 13 fail identically on v22's commit, and
the release harness subset passes): `test_dna_genome` (3, date-bound: fixtures dated
2026-05-01 have aged out of the measurement window), plus `test_position_lineage` (8),
`test_flag_off_equivalence` (1) and `test_resolution_audit` (1), causes not yet examined.
Prior release: v22 `v22-54a90b8d1dc7` (dashboard-only, deployed 2026-10-27 16:30-16:36 ET
from main `c85b30781`; materials in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v22-20261027/`): Home desk
cards show positions as equal tiles (overall return large, today small, weight bar, red edge
near stop), the day P&L under equity, open the desk from anywhere, drop the benchmark line,
and fit five across. v21 (`v21-e0d93ad6e8db`) was its rollback release. Known, deferred by Greg:
the Home Book chart's start label is synthesized from weekday counts (reads Apr 3; data starts
Mar 10), YTD shows the same series as All, and the chained time-weighted line (+19.8%) reads
far better than the dollar result (+10.6%); 3M is behind the S&P. Prior release: v21
`v21-e0d93ad6e8db` (deployed 2026-10-27 15:48-15:54 ET from main `807367d76`; only
`scripts/mcr.py` changed: `mcr correct --replaces` and equity-history restatement;
materials in `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v21-20261027/`).
v20 (`v20-b85d207f1a4d`) is the rollback release. After v21, MAX2's PENG sale (txn
`94cbbefb`, booked 2026-10-22 @ $52.90 after an offline commit failure) was moved to the
approved Oct 12 close at $79.16 (realized +$81,418.19; +$386,625.98 equity from Oct 22 on;
7 saved days restated; backups `*.20261027_155510.precorrection.csv`; `mcr verify`
reconciles). The journal, decision traces and the evaluation ledger keep the Oct 22 sale
as history by design. Prior release: v20 `v20-b85d207f1a4d` (deployed 2026-10-27
15:31-15:36 ET from main `13d37bc0b`, no overlays; receipts in
`/var/lib/mcr-deploy-v20-r1/`; materials in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v20-20261027/`). v20 ships the
phone layout and the failed-book-capture fix (a broker's own failed stage moves to
`failed/`, outside `books/`). v19 (`v19-bcbc15b72a9a`) is the rollback release. The
Linux release harness runs in a 256 MB tmpfs with `/run/mcr` denied: tests must not
depend on host free disk or the real control dir. Prior release: v19
`v19-bcbc15b72a9a` (deployed 2026-10-26 15:15-15:20 ET from main `ab4349374`, no
overlays; artifact `bcbc15b7...`, manifest `5c95c34b...`; receipts in
`/var/lib/mcr-deploy-v19-r1/`; materials in
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-v19-20261026/`, timer scripts in
`release-v12-20261022/`). v19 ships the Home lanes, the lit-glass desk view, the Analyze
company card, `/decisions/latest-call` and `mcr correct`. v18 (`v18-ca39245ae7aa`) is the
rollback release. Before v19: a commit-time book backup (agenteconomy, 2026-10-25 11:44 ET)
raced its own writes and left `books/.incomplete-bc4604dd...`, which failed health/catch-up
from 11:45 ET Sunday and the 03:00 backup; it was moved (preserved) to
`/var/lib/mcr-manual-20261026/` and a manual backup cleared it. Fixed on branch
`claude/loving-kapitsa-8b3993` (not released): a failed broker capture moves its own stage
to root-only `<store>/failed/` with a sealed failure record, and status lists it as
`failed_book_captures` without gating health. After 3 preserved failures, book capture stops for
operator review. The all-desk capture came from `ensure_daily_backup()`: it captures every desk
when any one desk's newest backup is >24h old, and holds no per-desk locks. After v19,
`mcr correct` recorded MAX2's approved-but-unexecuted PBR-A exit (txn `0577af09ffb9`,
54,885 @ $23.50 dated 2026-10-24T18:38:28; `mcr verify` reconciles). All job timers
are live; only the Telegram bot stays masked. The email alert latch (03:00 backup abort
and a manual-backup/health overlap) was acknowledged 2026-10-23 10:22 ET after a manual
backup on v14 and a green health check. Release lineage: v7 -> v8 (2026-10-09,
scan output path, commit `d68fedbd8` on `codex/release-v8-path-fix`) -> v9
(2026-10-09, price recovery) -> v10 (2026-10-14, OpenAI response contract) -> v11
(2026-10-22, ingest/scan/observer fixes, MAX2 store path) -> v12 (2026-10-22,
catch-up deferral fix, DNA-aligned settings and PM market-cap facts) -> v13
(2026-10-22, hostctl passes each job's exit code through: the first automatic
catch-up failed on v12 because `hostctl run cli` turned `mcr fetch`'s degraded exit 3,
and any lock deferral 75, into 1) -> v14 (2026-10-23, the nightly capture re-checks
a job that starts in the same instant for 15 s and no longer counts zombie processes
as unmanaged writers; the 2026-10-23 03:00 backup aborted on an unreaped API child) ->
v15 (2026-10-23, off-session analysis decides on the print execution fills at) -> v16
(2026-10-23: Analyze scores candidates from the bar store; scan health, thin-list and
early-warning content removed from PM prompts and early warnings no longer cut sizes;
unchanged stale-price trackers are not rewritten). With v16, MAX's config was aligned to
its "no constraints" DNA through the config endpoint (old copy in
`/var/lib/mcr-manual-20261023/`): PM `claude-sonnet-5-5` on Anthropic (journal stays on
OpenAI), max_loss_at_stop_pct 2.75 explicit so the 55% position cap is reachable, no
market-cap or share-price ceilings -> v17 (2026-10-24: per-desk Memory switch in desk
Settings writes `memory_enabled` + `journal_enabled`; off, Analyze reads and writes no
journal, lessons, trade history, re-entry history, vetoes, performance notes or learned
factor efficacy; the briefing states the real off-session policy; the off-session
decision-price refresh fetches parallel batches of 50). MAX's holds since 2026-10-05
trace to a rule it wrote into its own journal (a catalyst under 48 hours old required
before any entry), which no prompt could satisfy -> v18 (2026-10-24: the Analyze
screen gives the PM a permanent column showing its written decision, parsed from the
trace's stored response, instead of the provider's short thinking summary; one stage
timeline replaces the stage tabs, narrative bar, securities strip and event log; the
Memory switch renders as the console pill). nginx serves the SPA shell
(`location = /index.html`) with `Cache-Control: no-store`, `etag off` and
`if_modified_since off`, applied live with its recovery copy and recorded hash
(backups in `/var/lib/mcr-manual-20261024/`); release files carry mtime 0, so the old
size-only ETag let browsers keep a stale shell. A browser holding a shell cached before
that rule needs one normal reload. The
first v14 attempt (r2) rolled back cleanly: an open dashboard rewrote
`stale_prices.json` (same bytes, new mtime) as the API came up and tripped the
post-activation state-parity check. Close every dashboard tab before a deploy. A
manual `mcr-backup.service` run should start clear of both the catch-up and the
health ticks (both fire at :00/:15/:30/:45). The v9
and v10 source overlays are on main (`b495cb7b8` v9, `2a1c03461` v10, cherry-picked
from `codex/release-v10-response-contract`); their runtime files hash-match the v10
artifact review, except `yf_session.py`, which also carries the 2026-10-22 ingest
cache cutoff. The v7 scoring overlays (`d68fedbd8`: scoring_architecture,
security_type, stock_scorer) stay off main by choice, so a v11 built from main
differs from v10 in those three inert files; review that delta at release.

Mac MCR writers remain disarmed; do not restart them for development checks.
Enabled on the VPS: mcr-api, book-backup socket/service, backup/health/email timers,
and the scan/update/ingest/catch-up job timers. Masked: mcr-bot.
Roster on the VPS: active = max, max2, asymmetric-catalyst-hunters, stan;
unloved-microcap-cash-cows paused. The Git-tracked `data/portfolios.json` and Mac
copies are not authoritative and must never overwrite server state. Git push does
not deploy. Read `deploy/private-hosted/DEVELOPMENT.md` before coding/releasing.

Owner-approved recovery run 2026-10-22 (VPS, manual transient units): ingest wrote
bars through 2026-10-21 but was killed by its 5400 s watchdog in the post-write
grading pass, so no ingest_log record exists; 536 tickers stay stranded at
2026-09-25 (fix on branch `claude/determined-roentgen-7067c1`). Scans: MAX, asymmetric
and stan healthy; MAX2 degraded because its specialized scan never reads the bar
store. One paid MAX Analyze verified the v10 provider fix (completed, no fallback),
and the first approve/execute cycle sold HPE and SNX in full and half of RGA and
STNG off-session. Still pending: asymmetric journal finalization (since 2026-10-11).

Job timers: stage 1 (scan 06:30/09:35, update 09:32/12:00/16:15 ET weekdays) live
since 2026-10-22 19:36 ET on v11, carried through the v12 deploy; stage 2 (ingest
17:00 ET weekdays, catch-up every 15 min) live since 19:58 ET on v12. Receipts in
`/var/lib/mcr-timers-v11-stage1-r1/` and `/var/lib/mcr-timers-v12-stage2-r1/`.
`activate-timers-v12.py rollback <stage>` undoes a stage (waits for a running job
rather than killing it). Catch-up keeps a lock deferral visible as a degraded status
record but exits 0, so the evening ingest no longer fails its unit. Grading after the
ingest took 77.7 of 89 budgeted minutes on 2026-10-22; watch that headroom.
Deployment evidence lives outside Git under
`~/.codex/worktrees/mcr-hosting-git-baseline/qa/`.

## 10. Verification and maintenance

The shared verification and completion policy is in [AGENTS.md](AGENTS.md).
Claude's entry point delegates to it; the isolation skill provides the detailed
fixture contract. Use the checks appropriate to the change rather than running
backend, frontend, and operational gates for every edit.

Since 2026-10-22 the repository-root `conftest.py` fails a test run that changes
anything under `data/` or reaches Yahoo, and `_isolate_data_dir` also redirects
analysis slots, decision traces, risk-adjustment shadows and the yf cache;
details in the `verifying-changes` skill.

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
