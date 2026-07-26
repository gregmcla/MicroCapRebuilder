# MicroCapRebuilder — Project State

> **Read this at the start of every session before doing anything else.**
> **Update it at the end of every session.**

---

## 2026-07-24 — Opus 5 fleet-wide + MAX journal doom-loop pruned

- **All 7 active desks switched to Claude Opus 5** (`ai_model: "claude-opus-5"` in each config; resolves at `ai_allocator.py:196`). Inactive desks (gov-infra, manualbuy, max-b) stay on 4.8. Started as a 3-desk A/B (maxfork/ach/consensus-lag) then went fleet-wide at Greg's call ("we already know it's not the model"). Reversible per-desk by removing the key. **No 4.8 baseline left among active desks** — the fleet is unmeasured vs 4.8.
- **MAX journal doom-loop pruned.** MAX had self-authored a blanket *"no buys until the S&P reclaims its 50-day"* rule and promoted it to "the single most reliable edge," overriding the factor signals and keeping ~$4.1M idle. Tested against **680 fleet closed trades**: buys below the 50-day had an **identical win rate (42%/42%)** and **+2.3% avg** — the rule was over-fit to a small recent streak of forced *momentum* buys, not real alpha. Retired via an operator note + de-looped journal; MAX then proposed **5 factor-qualified calm/value buys** (~$2.4M: PEN/AIZ/GWW/EPRT/CCK), keeping ~$1.7M reserve. Backup: `/tmp/max_journal_predeloop_*.md`.
- **early_warning regime-shift alert fix** (committed `e72bd915`): was judging the alert on the fleet-default ^RUT instead of the desk's benchmark — same portfolio-blind-singleton class as the capital-preservation halt. AST guard added (`scripts/tests/test_early_warning_benchmark.py`).
- **MAX DNA** restored to OG spirit (committed `df5ec59f`); **maxfork** reversed 7 accidental promoted-then-executed trades back to $1M birth state.
- **Model tiering confirmed:** everything you watch during analyze (plan/thesis/buys/sells + the journal rewrite) is the allocator = Opus (now 5). Sonnet 4.6 only does background work off the live path (reflection/observations, screener refinement, digests, one-time birth strategy_generator).

**Open / watch:**
- Opus-5 fleet has no active control desk — if you want a clean read later, park one desk on 4.8.
- Watch whether MAX re-derives the no-buy rule on its next journal rewrite. If it does, the re-seed is structural (observations/prompt), not the journal — chase that.

---

## 2026-07-23 — PHASE 3 SHIPPED: local Parquet bar store (branch `phase3-bar-store`, Tasks 0–10)

Ten tasks, one branch, **846 green** (838 baseline + 8 new — full breakdown below).
Full plan: `docs/superpowers/plans/2026-07-23-local-bar-store.md` (build plan, commit `444d9cbe`).
Not yet merged to `main` and **not yet cron-installed** — see "Open" below.

**What shipped:**
- `scripts/market_store.py` — a local Parquet bar store (`data/market_store/bars/year=YYYY/part-0.parquet`,
  hive-partitioned, zstd). API: `write_bars(df)` (atomic replace, upsert-last-wins on
  `(ticker,date)`), `read_bars(tickers, start, end, columns)`, `read_bars_dict(tickers,
  lookback_sessions)` (per-ticker WIDE frames, see basis contract below), `coverage()`,
  `holes(tickers, as_of)`, `sessions()` (data-derived trading calendar — no external
  calendar dependency), `staleness()`.
- `scripts/corporate_actions.py` — `detect_adjustment(stored, fresh)` classifies the
  overlap between yesterday's stored bars and today's freshly-fetched bars as
  `"adjustment"` (uniform multiplicative shift across ≥2 overlap bars, material —
  real split/dividend re-basing), `"error"` (a lone bad tick — quarantine, never
  rescale on unconfirmed evidence), or `"none"`. `adj_basis_id()` fingerprints a
  ticker's adjustment basis (cumulative split factor + latest ex-div date) so a run
  can prove the basis hasn't silently drifted.
- `scripts/ingest_daily.py` — the nightly single writer. Cold ticker → full `2y` fetch;
  warm ticker → incremental fetch anchored before its last stored date (guarantees
  overlap regardless of how stale the store is); `"adjustment"` → re-fetch the
  ticker's ENTIRE stored history (`period="max"`) and let it overwrite everything —
  a partial re-fetch would leave old-basis rows permanently stranded; `"error"` or a
  confirmed-zero-overlap gap → quarantine (skip this ticker this run, never blind-
  append a new-basis fetch onto old-basis history). Also runs `fundamentals_slice()`:
  an amortized `.info` refresh (`ceil(universe/30)` tickers/day, oldest-`as_of`-first),
  replacing the old scan-time shuffled-500-cap refresh that left ~83% of names stale.
  `fleet_universe()` unions every ACTIVE desk's scan universe + held tickers — the
  store never ingests a name the fleet doesn't actually need.
- `scripts/yf_session.py` — `cached_download(..., allow_store=True)`: **opt-in**
  single-ticker read-through to the store for the scan's 3mo/6mo/1y/2y windows.
  Default `False`. `MCR_STORE_READTHROUGH=0` is an instant global kill switch.
- `scripts/stock_discovery.py` — `_load_universe_from_store()`: a warm store lets
  `_score_all_universe` skip the network prewarm entirely (bulk `read_bars_dict` load,
  0 network calls, CPU-bound scan). Falls back to the existing network prewarm when
  the store is cold/stale/empty, OR (Task 10 fix) when it's warm GLOBALLY but covers
  less than `store_coverage_floor` (default 50%, `discovery.store_coverage_floor`
  override) of THIS desk's universe — a globally-warm store thin on one desk's names
  no longer silently starves that desk's `_price_cache`.
- `scripts/backfill_store.py` — resumable, throttle-aware one-time 2y history backfill
  (checkpoints progress every N tickers, not one final write).
- `cron/ingest.sh` — nightly singleton wrapper (own lock dir, distinct from scan.sh's).
  **Crontab line documented, NOT installed** (Greg's call):
  `0 17 * * 1-5 /Users/gregmclaughlin/MicroCapRebuilder/cron/ingest.sh` (17:00 ET
  weekdays — after the close settles, before scan.sh's 06:30 pre-market run).

**The store's role — read-only cache for the SCAN, never the live path.** The store
exists to make discovery scans cheap (~seconds, 0 network) and correct (corp-action-
healed) — it is not, and must never become, an input to any live decision. `risk_layer`,
`market_regime`, `execute_approved_actions`, benchmark refresh, and macro_context all
call `cached_download` WITHOUT `allow_store=True` and always will — see the CLAUDE.md
load-bearing rule added this session.

**The `close`/`adj_close` basis contract (the one bug class this store exists to avoid).**
Stored `close` = split-adjusted, dividend-UNADJUSTED; `adj_close` = split+dividend
adjusted (yfinance's `Adj Close`). `read_bars_dict()` returns Open/High/Low scaled by
the per-row `adj_close/close` ratio and `Close = adj_close` — reproducing exactly what
`auto_adjust=True` (every scan consumer's basis) would have returned for the same bars.
Get this wrong and a reverse split reads as a momentum breakout on the exact universe
(sub-$5 microcaps) where reverse splits are common.

**Task 10 (this session) — the verification pass**, `tests/integration/test_store_scan.py` (8 new tests):
- **Score-neutrality (PRIMARY acceptance test) — PASSED within 1e-6.** Built raw bars
  (store basis) for 6 synthetic tickers incl. 2 dividend-paying cases (adj_close != close),
  wrote them through the real `write_bars`/`read_bars_dict` round trip, and separately
  built the auto_adjust=True-equivalent frame directly off the same raw bars. Every one
  of the 6 `StockScore` fields (all 6 factors + composite + price + ATR) matched exactly
  (0.0 divergence, well inside 1e-6) for every ticker — the Parquet round-trip and the
  dividend-basis scaling are both lossless through to the scorer's output.
- **Zero-network + latency.** `yf.download` and `stock_discovery.cached_download` both
  patched to RAISE; a 300-ticker warm-store load via `_load_universe_from_store()`
  populated `_price_cache` for all 300 and raised nothing. Measured: **~0.07s** wall-clock
  for 300 tickers (no threshold assertion — reported, not gated).
- **Degraded mode.** Store cold + network patched to raise: `_score_all_universe` did not
  crash (0 survivors, empty candidate list), `.scan_health.json` recorded `bars_covered: 0`
  honestly, and `scan_health.finish()` actually tripped the G1 coverage gate
  (`degraded: true`, reason names "coverage ... below absolute floor").
- **D1 — per-desk coverage floor (shipped this session, `stock_discovery.py` only file
  touched among Phase-3 modules).** A store covering only 10% of a 30-ticker desk
  universe now returns `None` (falls through to the network prewarm) instead of
  silently returning a thin partial hit; a companion test re-confirms 100%-coverage
  behavior is unchanged.
- **D2 — bars_covered regression.** A full store-warm real `_score_all_universe` run
  (40 tickers, 0 network) reflects `bars_covered == 40` in `.scan_health.json` end-to-end
  — this figure has a documented history of silent bugs (the 2026-07-23 max incident:
  24% coverage read `degraded:false`).
- **D3 — fundamentals info-cache regressions.** `fundamentals_slice()` merges into the
  existing on-disk cache (50 unrelated seeded entries survive a refresh of 2 unrelated
  tickers, byte-for-byte); a cross-reader round-trip proves its write is in the EXACT
  schema `StockDiscovery._load_disk_info_cache()` expects.
- **Incident during development (self-caught, disclosed in full in `task-10-report.md`):**
  an early, incompletely-isolated test run wrote an empty dict over the real
  ~30 MB production `data/yf_cache/stock_info_cache.pkl` (StockDiscovery's disk `.info`
  cache path is a class attribute fixed at import time, NOT MCR_DATA_DIR-aware —
  `market_store`/`scan_health`/`ingest_daily` all are). Recovered ~4,952 tickers from a
  stale (2026-04-12) worktree copy — fresher data from mid-April to today is
  unrecoverable (gitignored, no version history, per the standing "no version history on
  runtime data" risk). The test file's autouse fixture now patches
  `StockDiscovery._INFO_DISK_CACHE_DIR/_FILE` and `score_store.DEFAULT_DATA_DIR`
  (also not MCR_DATA_DIR-aware — its constructor mkdir's a real portfolio dir before
  any patched method runs) to an isolated tmp_path for every test in the file, verified
  by a before/after `data/` diff across the whole integration suite (empty) and a
  before/after checksum of the real cache file (unchanged).

**Verification: full suite `.venv/bin/python -m pytest tests/ scripts/tests/` → 846 passed,
0 failed (838 baseline + 8). `scripts/verify_system.py` → 9/10 desks all-green;
`maxfork` `ledger_reconciles: FAIL` is known pre-existing noise (0-trade incubating desk),
not a regression.**

**Open / Greg's call:**
- Branch `phase3-bar-store` is not yet merged to `main`.
- The ingest cron line is documented but NOT installed — the store stays empty/cold
  in production until either the cron line is added or `python3 scripts/ingest_daily.py`
  / `scripts/backfill_store.py` is run manually.
- `_STORE_MIN_BARS=40` in `yf_session.py` is period-agnostic (a 2y request needs only
  40 stored rows to short-circuit network, far short of the 504 a 2y window implies) —
  fine for today's 3mo/6mo scan callers, flagged for whoever wires a long-window
  consumer through the read-through next.
- Negative caching for delisted tickers (needs the restored 429/404 signal first) was
  deliberately scoped OUT of Phase 3 (see the Task 10 brief's self-review).

---

## 2026-07-23 — WHY MAX FELL OFF ITS PEAK: momentum inverted, and a gate we added made it worse

Greg: *"it feels like MAX was killing it up until a month ago… now it's only
picking losers and is afraid to make buys."* Both halves are true, and the
cause is not what we assumed. Plan: `docs/superpowers/plans/2026-07-23-factor-inversion-detection.md`

**The date.** MAX peaked **2026-06-30 at $6,431,940**; it is now $5,721,579
(**−11.0%**) while the S&P fell 1.4%. But the *decisions* broke earlier — bucketing
closed trades by BUY date, the break is the **week of 2026-06-22**: 42% win rate
over 278 trades before, **10% over 21 trades after** (−$418K).

**It is fleet-wide, not MAX.** Every desk broke the same week — ACH 65%→0%,
max2 61%→25%, max 42%→10%, unloved 41%→23%, gov-infra 47%→33%. That rules out
any per-desk DNA/config/journal explanation.

**Most of it is a real factor regime change, NOT our code.** MTUM went +36.6%
(03-10..06-19) to −9.0% (06-22..07-23). Controlling for it, per-trade alpha over
each trade's exact holding window went **+0.5% → −2.3% vs MTUM** fleet-wide;
much of that residual is these desks holding concentrated *small-cap* momentum,
which fell far harder than large-cap MTUM. **The June "smarter" work (scan
overhaul, Decision Trace, Opus 4.8, reasoning) did not cause this** — the
scorer's bar window did not change (`period="3mo"` before and after 75961417),
and the break predates most of those commits.

**What WAS ours.** Momentum has inverted, measurably: on max's own scored
universe the top price_momentum decile returned **−5.5% alpha at 10d** vs −2.1%
for the bottom, IC −0.075. And nothing in the system could see it —
`regime_weights` are dead code, `min_score_threshold` only stamps the trace, and
FACTOR INTELLIGENCE ranked factors by a statistic monotone in their average
score. Worse, on **2026-07-10 we added `candidate_gates: price_momentum ≥ 70`
to max** (and only max) to fix the CEF-chaff problem — hard-wiring the desk into
the failing factor at the worst possible moment.

Measured (max's universe, 06-23..07-23, top-20 by composite, 10d alpha vs SPY):

| rule | alpha | win | median survivors |
|---|---|---|---|
| no gates | −0.53% | 47% | 176 |
| volume≥40 | −0.76% | 45% | 132 |
| price_momentum≥70 | −1.14% | 43% | 58 |
| **LIVE (both)** | **−1.49%** | **40%** | **37** |
| composite≥60 | −0.53% | 47% | 73 |

Gate survivors fell from 32–40% of the board in late June to **5.6–12.8%** in
late July. **The "afraid to buy" was mechanical, not judgement.**

**The bitter irony:** the Bayesian learner figured this out on its own
(price_momentum 0.232→0.171, value_timing 0.153→0.234) — but gates filter on
raw factor scores *before* composite ranking, so learned weights could not route
around them. **The system learned the right lesson and was structurally
prevented from acting on it.**

### Shipped

- **`scripts/factor_efficacy.py`** — measures each factor's realized IC against
  **benchmark-relative** forward returns (raw returns make every factor look
  inverted in a down tape). Cached/batched bars only, chunked like the scan
  prewarm. Merge-forward + coverage recorded, so a throttled run reads DEGRADED
  instead of confident. `INVERTED` needs a negative IC **and** decile
  confirmation **and** ≥150 obs — a verdict can disarm a live gate.
- **`candidate_gates`** takes an optional efficacy report and **suspends** the
  floor on any INVERTED factor, saying so in the note the PM reads. Only that
  factor drops; `composite_min` and the fail-open floor stay. Absent/None/
  malformed efficacy leaves every gate **armed**.
- **Allocator prompt** gained a `FACTOR EFFICACY` block (registered in
  `blocks_included`), labelled as a property of the tape, not the desk's skill.
- **Surfaces:** `mcr factors [--refresh]`, `GET /api/{id}/factor-efficacy`.
- **max's config:** `price_momentum:70` + `volume:40` → **`composite_min: 60`**
  — selection-neutral (identical alpha/win to no gates) but still trims the
  board 176→73, preserving the gate's original anti-chaff purpose without
  betting on a factor. Removed rather than left to auto-suspend, because an
  UNKNOWN verdict leaves gates ARMED — a stale report would silently re-arm it.

**Verified end-to-end on the 07-23 board (733 scored):** old gates → 48
candidates; old gates + efficacy auto-suspend → 220; new live config → **165**.
Suite **698 green** (664 + 34). `verify_system.py` green on 9/10 desks (maxfork
`ledger_reconciles FAIL` is the known 0-trade false positive). API restarted.

**Fleet verdicts at first run:** momentum INVERTED on max (−0.075), ACH
(−0.033), unloved (−0.181, plus volume −0.103); max2 NEUTRAL (−0.024, degraded
sample); volatility (calmness) **PREDICTIVE on every desk with data**.
quiet-strength / consensus-lag / maxfork have too little history → UNKNOWN.

### benchmark_value was never the benchmark — FIXED + history repaired

`fetch_benchmark_value` called raw `yf.download`, bypassing `cached_download`'s
mismatched-ticker guard. yfinance returns a previously-downloaded frame often
enough that **position prices were written into the benchmark column** — exact
matches on max: HCI@179.28, UNF@263.94, TS@53.80, KOP@43.09, CMPR@97.62. It also
silently fell back to `fallback_benchmark`, an ETF an order of magnitude below
the index (^GSPC 7407 vs SPY 738), into the same unlabelled numeric column.

**21–50% of rows were corrupt on EVERY desk** (164 cells total). Every
"vs benchmark" figure was computed on a series mixing index levels, ETF levels
and random stock prices.

**Forward fix** (`portfolio_state.py`): primary symbol only, through
`cached_download`, with a plausibility floor + a move band against the last
trusted level on file. Failure writes a blank cell — blank is honest and
chartable, a wrong number is neither. `market_regime` still uses the fallback
ETF, where a same-shape proxy is fine; it is only unusable as a *level* here.

**Repair** (`scripts/repair_benchmark_history.py`, backs up before writing —
these files are gitignored with no version history). **Two bugs in my own first
pass, both now tested:** (a) a scale floor alone misses another INDEX at similar
magnitude (^RUT 2931 in a ^GSPC series, ^GSPC 7483 in ^MID) — the real test
compares each cell to the configured symbol's actual close for that date; (b)
**NaN defeats every threshold** — `nan < 1000` is False and NaN is *truthy*, so
blank cells passed both guards and `save_snapshot` would have written them. That
is the documented CLAUDE.md footgun, and it bit here.

Verified independently: **0 corrupt cells remain**, max day-over-day move ≤3.5%
on every desk. MAX on a real benchmark: **+14.46% vs ^GSPC +9.16%** since
inception; **−11.03% vs −1.29%** since the 06-30 peak. Suite **716 green**.

Note: `/api/portfolios/overview` exposes no benchmark fields at all — the
comparison lives in the chart/digest/dashboard paths.

### OPERATOR VETOES now reach the model (`scripts/veto_feedback.py`)

A claim was put to me that unchecked proposals are invisible to the model.
**Verified true, and worse than stated.** Across all 163 traces: 18 vetoes,
**15 of them the same SPCX sell**, on max / gov-infra / manualbuy, 06-23 →
07-10. max re-proposed it **eight times** — eight Opus calls re-asking one
question the operator had already answered, with the operator's reasoning never
entering the conversation. SPCX went $153 (first veto) → $120.55 (max's actual
07-20 exit); on 4,188 shares that window is ~$137K, or ~$211K anchored at the
06-30 veto. gov-infra adds $20–36K. So the "~$175K" figure is the right order of
magnitude — it just depends entirely on which veto you anchor to.

Two parts of that claim did NOT hold up, and are corrected here:
- **The journal part is outdated.** "It writes the sale into its journal as
  completed either way" was fixed 2026-07-22 (`4d06a530`) — every journal write
  now carries a system-generated ledger stamp ("Proposals are NOT fills").
  This is therefore *not* the root cause of the phantom-execution class.
- **"A dozen lines" understated it.** The audit record discarded
  `shares`/`price`/`action_type` (kept only the ticker), so all 18 records read
  $0 notional and the cost was unquantifiable. That had to be fixed first.
- **The Telegram framing is wrong.** Greg never approves via Telegram; these
  vetoes came through the dashboard/CLI cherry-pick path
  (`analysis_service.py:304`, `selected_tickers`). Removing Telegram would not
  have closed this gap.

The block **states facts and stops** — a veto is the operator's call on the
operator's book, not an error and not a standing prohibition. It asks only that
a repeat proposal say what has CHANGED. Tests assert it contains no
"do not propose"/"you should" language, because the last block that argued for a
direction was visibly obeyed on the next run.

Suite **728 green**. API restarted.

### SCAN REMEDIATION — Phase 0 + Phase 1 shipped (2026-07-23)

From the expert-team audit (`scratchpad` a1–a19 + 5 expert briefs). Sequenced
program; provider migration deliberately LAST. Suite 664 → **753 green**.

**Phase 0 — stop the scan killing itself (4 hotfixes, `16ead6f9`):**
- `api_watchdog.sh` no longer assassinates a busy scan. Root cause of the
  2026-07-23 dead scan: `/api/health` is sync, missed the 5s deadline under a
  heavy scan, and the watchdog `pkill`'d uvicorn at 12:45:01. Now: 15s deadline;
  a GONE process restarts immediately, a LIVE-but-slow one is spared for 3
  consecutive checks (~45 min). Today's 10-min scan would have survived.
- Restored the throttle signal (`scripts/yf_throttle.py`) — the yfinance logger
  was silenced to CRITICAL, the only channel carrying 429/delisted. Now
  classified into counters and swallowed. (Consuming them = Phase 2.)
- Bounded the download leak (`_DOWNLOAD_LOCK` in yf_session) — caps MCR to one
  download's worth of Yahoo load at a time. (Full transport rewrite = Phase 2.)
- Atomic info-cache write — a kill -9 mid-write no longer truncates the 33MB
  fundamentals pickle.

**Phase 1 — the Scan Contract (`scripts/scan_health.py`, `a0ecc37e`/`b29c55d9`/`459e49ad`):**
- Single-writer `.scan_health.json` + append-only `.scan_health_history.jsonl`.
  Written at START (status:running + deadline + pid + board_before) so a
  hung/killed scan is a visible unfinished record — the `/scan/status` "idle"
  fallback no longer reads a dead scan as fine.
- Carries the REAL bars coverage the scan computed and used to DISCARD (the
  number whose absence let a 24%-coverage scan report `degraded:false`).
- Gates G1 coverage (abs floor 0.30 + relative-to-this-desk's-median, the
  primary signal), G2 scored, G3 board-delta, G4 wall-clock budget, G6
  thread-leak; G5 `is_stalled` liveness. Calibrated to MCR's chronic ~50%
  throttled reality — this morning's 24%/495→220 reads DEGRADED, a normal
  54%/431→397 reads HEALTHY. Trailing medians use HEALTHY history only.
- **Board preserved on partial coverage:** the fossil guard now trips on G1
  (not just the old <10% heuristic), so a throttled scan keeps the prior board
  instead of dropping names it never fetched. This is the fix for the 495→220
  collapse.
- Operator surfaces: `mcr doctor` (fleet health, non-zero exit on any
  degraded/stalled desk) and `GET /api/system/fleet-health`. Verified live on
  quiet-strength: record went running → degraded, real coverage recorded,
  history appended.

**Deferred:** dashboard health banner (data seam ready at /fleet-health);
`min_healthy_universe` default 150 mis-flags small desks (quiet-strength 89).

**Phase 2 — transport correctness (`72804a46`), the amplification loop is dead:**
- The 1y fallback is gated on `throttle == 0`. Low coverage from throttling no
  longer triggers a whole-universe refetch (the exact move that turned the
  07-23 scan into a 10-min spiral). Throttled → report reduced coverage.
- Circuit breaker in `_prewarm_cache`: after 3 consecutive throttled chunks
  (empty frame or a real 429 via the yf_throttle counter) the prewarm STOPS;
  partial data is cached first. Exponential backoff (5→10→20…cap 60s).
- Chunk size 200 → 50 (`YF_CHUNK_SIZE`) — a 200-chunk under the 60s timeout was
  a coin flip since yf.download is 1 request/ticker over an 8-thread pool.
- All thresholds env-overridable. Suite 757 green.

**Next:** ~~Phase 3~~ **SHIPPED 2026-07-23** on branch `phase3-bar-store` (see the
dated section at the top of this file) — not yet merged to `main`, cron not yet
installed. Phase 4 (universe/turnover economics — the top-20%-by-turnover
finding), Phase 5 (provider migration — gated on 10-session shadow; the $58/mo
spend and any live-desk change are Greg's call).

### PHASE 3 (local bar store) — **MERGED, SEEDED, AND LIVE** (2026-07-23 evening)

**It is on.** Merged to main (`9ddaacb8`), store seeded, cron installed.

- **Store:** 5,498 tickers x ~501 bars (2y), 42MB, `data/market_store/`. Backfill took 24 min,
  5,413 seeded + 85 already covered, 104 failed (~1.9%, thin/delisted), **zero throttling**.
- **Per-desk coverage:** max 99.1%, max2 99.0%, unloved 95.5%, quiet-strength 91% — all far
  above the 50% floor, so scans now read the store.
- **First live store-backed scan (max2):** 99.0% coverage (2,969/3,000), `status: healthy`,
  2,012 survivors, 105s, and **zero network prewarm** ("loaded 2969/3000 from the local store").
  Compare the same desk that morning: 54% coverage, 1,643 survivors, 238s.
  NOTE: the plan's "2-6s scan" estimate was wrong — bars are free now, but scoring ~2,969
  tickers plus `.info` fetches still costs ~105s. Real gain: 2.3x faster at 1.8x the coverage.
- **Cron installed:** `0 17 * * 1-5 cron/ingest.sh` (17:00 ET weekdays, after close). Its FIRST
  real run is 2026-07-24 17:00 — watch that log. Crontab backup at `/tmp/mcr_crontab.bak`.
- **Kill switch:** `MCR_STORE_READTHROUGH=0` reverts every desk to the network path instantly.
  Removing the cron line: `crontab -e`, delete the ingest.sh row.
- **Open:** `ingest_daily.ingest()` has no batch checkpointing (unlike backfill's 200-ticker
  batches) — the nightly run is incremental (~28k rows) so it's light, but a cold re-run would
  not be. Watch the first cron run.

### (superseded) Phase 3 pre-merge notes — branch `phase3-bar-store`

21 commits, suite **852 green**, integration 120. Final whole-branch review: **MERGE APPROVED**
(after 4 blockers fixed). Score neutrality **0.0 divergence at 1e-6**. `main` untouched.

**Merging is inert.** Store is empty, `cron/ingest.sh` is NOT in crontab, and no production
caller passes `allow_store` — so on merge the system behaves bit-identically to today
(network path), verified end-to-end by the reviewer.

**⚠️ SEEDING ORDER MATTERS — do NOT install the cron line first.** `ingest_daily.ingest()`
has no write checkpointing (unlike `backfill_store.py`'s 200-ticker batches), so a
cron-first cold start holds the whole fleet's 2y history in memory before a single
terminal `write_bars`, and night one would be 3,000 cold fetches overlapping the 06:30 scan.
Correct order:
1. `python3 scripts/backfill_store.py --dry-run` — size the request budget
2. `python3 scripts/backfill_store.py --limit N` — seed in bounded batches until `coverage()` is good
3. confirm a warm scan reports `bars_covered ≈ universe` in `.scan_health.json`
4. only THEN add `0 17 * * 1-5 /Users/gregmclaughlin/MicroCapRebuilder/cron/ingest.sh`

Rollback at any time: `MCR_STORE_READTHROUGH=0` (now honored on the live scan path too).

**INCIDENT (2026-07-23, Phase 3.10 dev):** a test with incomplete isolation overwrote the real
30MB `data/yf_cache/stock_info_cache.pkl` with an empty dict. Recovered 4,952 tickers from an
April copy; all are >30d stale so they refetch naturally — public data, cache-only, **no
permanent loss, books verified intact** (verify_system 9/10, maxfork known noise). Root cause:
`StockDiscovery._INFO_DISK_CACHE_DIR/_FILE` (class attrs, import-time) and
`score_store.DEFAULT_DATA_DIR` are NOT `MCR_DATA_DIR`-aware. Fixed structurally via autouse
conftest fixtures in `tests/` and `scripts/tests/`. **Open follow-up:** a session-scoped guard
that fails the run on any `data/` delta — the fixture blocks the *known* seams, nothing yet
detects a *new* one, which is exactly how this happened.

### Cron: NOT paused, and shouldn't be (2026-07-23)

Greg asked whether cron should be paused since he doesn't use it. **No** — cron
runs no analyze and no execute. `analyze.sh` and `execute.sh` are both absent
from crontab. What is scheduled is the data layer his MANUAL workflow depends on:
`scan.sh` 06:30 + 09:35 (watchlist refresh), `update.sh` 09:32 + 12:00 + 16:15
(`mcr fetch --books-only` → live prices **and the daily_snapshots row**, plus
shadow_bench), `api_watchdog.sh` every 15min. Pausing it would freeze the equity
curve and benchmark comparison, leave stale watchlists (forcing a slow inline
self-heal scan on every manual analyze), and stop the heartbeat. The only piece
tied to unused Telegram is `api_watchdog.sh` respawning `telegram_bot.py`.

### Open / Greg's call

- **MAX's DNA is untouched.** The edge was real; the factor it rides is out of
  season. Whether to wait it out or adapt the mandate is a strategy decision.
- **Re-arming momentum gating** when momentum recovers is now safe to try — the
  suspension machinery exists — but is deliberately not done.
- **Other desks have no gates**, so their efficacy reports are informational
  only. Whether unloved should gate on its INVERTED volume factor is unanswered.
- **`benchmark_value` in `daily_snapshots.csv` is corrupted** in ~15 of 87 rows
  for max (07-23 wrote `32.74` against a real ^GSPC ~7391). The dashboard's
  vs-benchmark number is therefore unreliable — the instrument you would use to
  notice this class of problem is itself broken. Tracked as Phase 11.7.
- Efficacy is recomputed **only on demand** (`--refresh`). It should run nightly
  in `cron/update.sh` after the scan, when bars are warm — not wired yet.

---

## REMEDIATION IN PROGRESS 2026-07-22 → plan `REMEDIATION_PLAN_2026_07_22.md`

Executing the full-system-audit remediation. ~30 fix commits this session,
suite 563 → 614, `scripts/verify_system.py` ALL GREEN across 9 desks (the new
standing "is it working" check — run it any time).

**DONE (Phases 0–11 core):** data foundation (fetch_prices failures cascade,
stale-stop guard, cache-deletion spiral + fd limit, per-desk backups); operative
stop persisted→API→dashboard (the stop that fires now shows); execute guards
(market-status gate, 2% cross-source band, phantom-guard no-fail-open,
validated-proceeds budget, API manual-trade lock, decision-price+drift,
gated slippage); prompt truthfulness (preservation ENFORCED, warning severity,
FACTOR INTELLIGENCE replaced with real learned weights, observations survive
regime, one denominator, unknown-sector, stale alerts, macro honesty, D/E,
recently-sold order); validation (resulting-position cap, trace records
rejections, honest threshold); discovery (screener pagination 96%-loss fix,
fossil guard on silent-degraded scan, RSI sign, universe rotation, etf .info
timeout); scoring (deterioration bands reachable, weight cap opt-in); display
(day-P&L market-move + correctly signed, $16.8K stable-sort, stale-alerts
badges, ErrorBoundary, freshness, WCAG, chart caching); security (localhost bind,
Telegram sender auth); ops (heartbeat populated, run_daily disabled); financial
(post-mortem avg-cost, CAGR on elapsed time). CLAUDE.md's false claims corrected.

**CARRY-FORWARD (tracked in .superpowers/sdd/progress.md):** Phase 5 sector-cap
enforcement (opt-in design); Phase 7.1 legacy entry-score backfill + add-on
composite=0, 7.4 dead-config-key cleanup; Phase 9.2/9.4/9.5 (dep bumps, shared
secret, prompt-injection — deferred, low threat: local/no real money); Phase 10.1
deadman switch (needs cron alerting), 10.3/10.5; Phase 11.3 Jensen alpha, 11.4
corporate actions, 11.6 signal_rank/heat at entry, 11.7 benchmark_value; Phase 12
test gaps; Phase 13 dead-code removal + node_modules untrack; Phase 14 efficacy tile.

**Note:** Greg runs analyze + executes MANUALLY on his computer (~99.9%), not
Telegram. No real broker — the recorded price IS the (simulated) fill; slippage
stays gated off. Fixes were ordered for that manual path.

---

## FLEET CLEANUP 2026-07-22 (evening) — gov-infra + manualbuy RETIRED

Ran `scripts/verify_system.py` first: **9 desks green on all 4 checks.** Then the
one open action from the efficacy work — subtraction.

**Retired via `portfolio_factory.retire()`:** `gov-infra` (−19.1 alpha) and
`manualbuy` (−1.8 alpha). Both were already paused, so this is a **labeling /
record change with zero behavioral difference** — registry `status: retired`,
`active: false`, config synced, journal stamped. Their books are frozen for the
record; **11 open positions each remain open and unmanaged** (see below).

**`unloved` NOT retired — deliberately deferred (Greg, 2026-07-22).** It is still
ACTIVE and in cron rotation with 15 open positions. Reason for the deferral is
load-bearing: **`retire()` is a status flip only — it does NOT liquidate**
(`portfolio_factory.py:504`). Retiring a desk that holds positions freezes them
with no analyze, no stop management and no exit path, while they still count in
fleet aggregates (`exclude_from_aggregates` is set for `incubating` only, never
for `retired`). So retiring unloved is a real money decision, not a relabel —
it needs a liquidate-then-retire pass, or a conscious choice to freeze. Parked.

**Two things the earlier session docs don't mention:**
- **`maxfork`** — a desk born 2026-07-22 17:05 (`MAX Fork`, incubating, $1M,
  `exclude_from_aggregates: true`). Day-zero analyze ran 17:06, proposed 0 actions,
  0 trades. **Confirmed deliberate — keep it.** Untracked in git.
- **`consensus-lag`** — born 14:12, active, already has 6 transactions.

**KNOWN NOISE (deliberately not fixed):** `verify_system.py` reports
`ledger_reconciles FAIL` for **`maxfork`**. It is a **false positive, not book
corruption** — `birth()` never writes empty `positions.csv`/`transactions.csv`
(those appear on first execute), and `verify_ledger.py:47` treats a missing
`transactions.csv` as a divergence. So **every newly-born desk reads FAIL until
its first trade.** maxfork has 0 trades, 0 positions, $1M cash — nothing to
reconcile. Greg's call was to leave it. If it's ever fixed, the guard must be
"clean only when `positions.csv` is also absent/empty" — missing ledger *with*
live positions is a genuine divergence.

**AGGREGATES NOW FOLLOW STATUS (`portfolio_registry.list_portfolios`)** — but
read the correction below before believing this fixed a bug. Greg: "any portfolio
that is not active should not be included in the aggregate stats."
`exclude_from_aggregates` was written by `set_status` for `incubating` **only** —
pause/retire left it alone, so paused/retired desks carried a stale `False`.
Fix: the flag is **derived** at the single registry seam —
`exclude = stored_flag OR status != "active"` — so overview, digest,
model-experiment A/B and the dashboard all inherit it at once. Legacy desks with
no `status` key but `active: true` still resolve to active and keep counting; the
stored flag survives as an explicit opt-out for a live desk that shouldn't
aggregate. **Rotation membership is untouched** — `active_only` still filters on
the `active` bool, so incubating desks keep scanning/analyzing. 4 tests in
`tests/test_task1_registry.py`.

**CORRECTED — my commit message for `442dc3f6` overstates this. There was no
leak, and the change is behavior-neutral.** I claimed paused/retired desks
"contributed their equity/P&L to fleet totals on every `all=true` surface." They
did not. Greg caught it: the stats didn't move after the fix, because nothing
was wrong. Verified:
- `/overview` (`portfolios.py:386`) — the ONLY endpoint that computes fleet money
  — calls `list_portfolios(active_only=True)` at `:413`, hardcoded, no `all`
  param. `active: false` desks were never in it.
- The dashboard's return %/equity/up-down counts read `overview?.portfolios`
  (`OverviewPage.tsx:1393`) — that same endpoint.
- `digest_service:285` and `system.py:295` are also `active_only=True`.
- `?all=true` has exactly one caller — `HiringDesk.tsx:402`, the Manage view —
  which only LISTS desks for the lifecycle buttons. It does no money math.

So the `active` bool was already filtering everywhere it mattered, and the
`exclude_from_aggregates` check inside `/overview` only ever bit on **incubating**
desks (`active: true`, shadow money) and paper mode. **The change is
defense-in-depth, not a fix:** the invariant now holds by construction rather
than by the accident that every aggregate caller happens to pass
`active_only=True`. Keep it on those grounds. The lesson: a stale flag plus a
plausible-looking code path is not a bug until you confirm the path executes.

**WORKING TREE RECONCILED — and one near-miss worth remembering.** The tree had
carried uncommitted changes since 07-21. Asked to discard them as superseded WIP,
I discarded and re-ran the suite: **7 new failures.** `test_phase0_truth.py`'s
merge-forward / cold-cache / unbought tests were committed by remediation commit
`8e6d1072` **while their implementation (`scripts/shadow_bench.py`) was left
uncommitted** — main had been red-by-omission. Restored from a pre-discard patch
and committed properly (`3646a332`). The data files were likewise not old work:
the `config.json` diffs are the bayesian learner's live weights **plus the
remediation's own `regime_weights` removal**, and the `journal.md` diffs were the
PMs' entries from today (max tracked at "session 6 / 07-09", actual "session 14 /
07-22") — discarding would have reverted remediation output and given five desks
two weeks of amnesia in every future prompt. **Lesson: before discarding
uncommitted work, run the suite without it — HEAD's tests may depend on it, and
`data/portfolios/**` churn is live state, not work.**

Also: `consensus-lag` + `maxfork` `config.json`/`journal.md` are now tracked
(`bdc5b349`) — the two newest desks were the only ones with no version history.
Suite **620 green** (`5b47524b` unstuck the telegram send test, stale since
`915e92ac`'s PYTEST_CURRENT_TEST guard, and added a direct test of the guard).

**Minor gap:** `manualbuy` got no journal entry for the retirement. `set_status`
falls back to `previous = "retired"` when a desk has no `status` key and
`active: false`, so `previous != status` was False and the journal write was
skipped. gov-infra (previous `paused`) was stamped correctly.

---

## SESSION 2026-07-22 (evening) — 19 commits, suite 563→**664 green**

Started as "retire the desks with no edge", became a chain of *declared-but-
unreachable* defects. Every one was found by running the thing and reading the
output, not by reading code. Full detail per section below.

**Fleet:** gov-infra + manualbuy RETIRED. Aggregates now follow status
(behavior-neutral — see the correction; there was no leak). consensus-lag +
maxfork configs/journals now git-tracked.

**Live-money bugs fixed (in order found):**
1. **Capital preservation was portfolio-blind** — judged the DEFAULT desk (max,
   −11.6%) and applied it fleet-wide. **No desk could buy.** Also tightened every
   desk's trailing stops (trigger ×0.8, distance ×0.7). Fixed per-desk, then the
   rule was DISABLED fleet-wide at Greg's call. Measured stop damage: ~$121, i.e.
   noise — my "three winners half-sold" claim was overstated and is corrected.
2. **`_parse_json` discarded a valid $690K plan** over a trailing line after the
   JSON (`Extra data: line 55`). Surfaced to the operator as a bare "0 proposed",
   indistinguishable from the PM declining. Now `raw_decode`.
3. **Recording an AI-bypass destroyed the trace** — `_alert_ai_bypass` added a bare
   `BaseStep`, absent from `STEP_REGISTRY`, so `save_trace` raised. The forensic
   record died on exactly the runs that failed. Registered step + both directions
   degrade instead of raising.
4. **`vol=` was VOLUME, `vlty=` was volatility**, and the volatility scale is
   inverted (higher = calmer). The PM built a "low volatility" template and picked
   the MOST volatile names. Now `volm=` + an explicit FACTOR KEY.
5. **A fork inherits its parent's situational conclusions.** maxfork (0 trades ever)
   refused to deploy $1M citing "my proven edge (PANW/ATEN)" — max's trades. Born
   holding max's mid-drawdown thinking ("Drawdown −11.1%", "formalize a
   reserve-heavy until BULL rule") and executing it on a book with no drawdown.
   Fixed with a mechanical NO TRACK RECORD block keyed on closed trades.
6. **The journal asserted executions that never happened.** Written at
   `ai_allocator.py:320` right after parse — before validation, approval or
   execution — so maxfork journaled "EXECUTED … Deployed ~90% ($899k)" with zero
   trades, read it back, and re-proposed BIGGER (75%→90%). Now every write carries
   an unspoofable ledger stamp; incubating desks are told they cannot fill.
7. **Off-session execution was impossible.** `allow_closed` was declared and passed
   by NOTHING while the error message told you to pass it. Now desk policy
   (`execution.allow_closed_market`, on for all 10) + wired through API/CLI, with
   Public.com skipped off-session and fills marked `[OFF-SESSION]`.

**Two claims of mine that were WRONG and are corrected in place:** the aggregate
"leak" (never existed — `/overview` was always `active_only=True`) and the
preservation stop damage (~$121, not three ruined winners). Greg caught the first.

**Design decision (Greg):** desks are SEPARATE ENTITIES. Aggregate *reporting*
across them, yes; cross-desk *decision coupling*, no. Two desks landing on the
same name is confirmation, not concentration error. My "household risk" framing
was wrong and is withdrawn.

**Process note to my successor:** I twice put a thumb on the scale while removing
someone else's — the NO TRACK RECORD block first ended with "weight [your mandate]
accordingly" and the next run visibly obeyed it (63%→70% deployment on no new
evidence). Removing a false claim is the job; arguing for a direction is not.

**Open / not done:** maxfork's queued 8-name $899K batch was built on the phantom
journal — re-run before promoting rather than executing it. maxfork is still
incubating (409-gated). unloved retire deferred (holds 15 positions; `retire()`
does NOT liquidate). Fork *weight* inheritance untouched — maxfork selects on
max's learned `value_timing: 0.238`, giving a value-tilted book on a momentum
mandate.

---

## CAPITAL PRESERVATION — was halting the WHOLE FLEET; fixed + disabled (`69c683ef`)

Greg ran analyze on `maxfork` and its journal said *"Fresh $1M book, ZERO
positions. CAPITAL PRESERVATION HALT still active — every buy gets rejected."*
The PM was telling the truth. Two bugs:

**1. Preservation was portfolio-BLIND.** `CapitalPreservationManager` took no
`portfolio_id` and called `get_risk_scoreboard()` with **no argument**, so
`load_portfolio_state` fell through to the **default portfolio (max)**. Every
desk was handed max's verdict. max is 11.6% off its peak (>10% threshold), so a
desk opened that day at **0.0% drawdown** had every buy rejected — as did all 8
desks under the line. **No desk in the fleet could open a position.** The config
was blind too: `load_config()` read global `data/config.json` while every desk
carries its own `risk_management.capital_preservation` (max/max2 differ) that was
never read.

**This became harmful only with the remediation.** Task 4.1 fixed audit 1.1 (a
run printed "CAPITAL PRESERVATION ACTIVE — No new buys" then bought $690K of
QLYS) by making the halt enforce. Correct — but the verdict it now enforces was
computed on the wrong book. A cosmetic lie became a live fleet-wide buy halt.
**Lesson: making a control enforce is only half the fix — verify WHAT it
enforces is computed on the right subject.**

Fixed by threading `portfolio_id` through every seam: the manager, the 3
module-level helpers, and all 4 live call sites (`ai_allocator`,
`unified_analysis`, `risk_layer` ×2). `risk_scoreboard` already accepted the
param — nobody passed it.

**2. Then the rule itself was DISABLED fleet-wide** (Greg: "remove that rule bc
it's stupid") — `enabled: false` on all 10 desks + global. It fired 3 actions at
once (halt buys, tighten stops 5%, halve position size); a drawdown trigger
fights a trend-follower exactly when its edge requires trading through the
drawdown, and max — the one proven edge — was the desk tripping it. Stops + PM
judgment do the risk work now. Config-only and per-desk: **one key to re-arm.**

Both fixes stand alone — the plumbing must be right whether or not the rule is
armed, so the tests **vendor their own configs**; reading live ones would have
gone green→red the instant the flag flipped (the known fixture-coupled-to-live-
data class). 6 tests, suite **626 green**, all 10 desks verified
`active=False halt=False size×1.0`.

---

## Current Phase

**Operational — 6 ACTIVE live-mode desks (max, asymmetric-catalyst-hunters, unloved-microcap-cash-cows, max2, quiet-strength, consensus-lag) + 1 INCUBATING (maxfork, born 2026-07-22) + 1 PAUSED (max-b since 2026-07-09) + 2 RETIRED (gov-infra, manualbuy — both 2026-07-22, books frozen with positions still open). quiet-strength (Wallflower desk, born 2026-07-06 incubating) was PROMOTED TO LIVE 2026-07-08 12:02. All `ai_driven=True`. Cron hardened; 9:32 market-open book update INSTALLED; analyze.sh DISABLED 2026-07-09 (analyze is manual-only, watchlists still refresh via 9:35 scan.sh). Portfolio lifecycle system live (portfolio_factory).**

---

## FULL SYSTEM AUDIT 2026-07-22 → see `SYSTEM_AUDIT_FULL_2026_07_22.md`

Sixteen parallel read-only audits: the 6 decision-chain seams (in `AUDIT_2026_07_22.md`)
PLUS 8 cross-cutting dimensions (security, concurrency, error-handling, financial-math,
testing, frontend, ops, code-health) PLUS strategy efficacy. TIER-0 (live money, fires on
its own schedule): no market-status gate on execute ($16M off-session), `fetch_prices_batch`
empty-failures cascade (resets the stale alarm + suppresses stop breaches), cache-deletion
death-spiral (Errno-24 misread as corruption), fossil guard wipes boards on silent-degraded
scans (max2 500→5), screener pagination 96% universe loss, backup starvation (active desks
2 days unprotected), 22 positions through their operative stop. Security: API on 0.0.0.0 with
zero auth; Telegram bot no sender check. Efficacy: only 2 of 8 desks beat their benchmark.
Books themselves reconcile to the penny. Corrected 4 of my own earlier claims incl. the APPF
"+$69K" (rested on a fictional $175 fill). Full ranked list + fix order in the audit file.

---

## WHOLE-SYSTEM AUDIT 2026-07-22 (wave 1) → see `AUDIT_2026_07_22.md`

Six parallel read-only audits, one per seam of the decision chain. ~45 instances of one
class confirmed system-wide: **the system computes the correct number, then acts on /
displays / stores a different one.** Three variants: computed-then-dropped,
declared-then-unenforced, and announced-then-ignored (the audit trail records enforcement
that never happened).

TIER 0 — live money, today, nothing shipped yet:
- $16.0M / 108 txns booked at zero-volume off-hours quotes; `execute_approved_actions` has
  no market-status gate. APPF exit overstated $35,621.
- Capital preservation is ACTIVE (halt_new_buys=True, size×0.5) and unreachable on every
  ai_driven desk. The 09:11 run printed "No new buys" and bought $690K of QLYS.
- Screener pagination breaks on the post-filter count — ACH's universe is 473 of ~2900 (96% loss).
- Fossil guard wiped max2's live board 500 → 5 today.
- 22 positions through their operative stop; UI shows up to +48% cushion (AAT).

NOTE: the incident diagnosis below is partly superseded — `reflection.py:97` regime-gates
observations and every observation on all 8 desks is tagged BULL, so since the tape turned
SIDEWAYS on 07-20 the model could NOT SEE the rules it was said to have overridden.

---

## INCIDENT 2026-07-22 — phantom stop breach (FIXED)

MAX's analyze sold APPF on a stop breach that never happened. The prompt
rendered positions as `APPF: 4982 shares @ $167.84, ... stop $161.58`; `N shares
@ $X` reads as a fill price, so Claude took the CURRENT price as ENTRY, applied
the -6.6% P&L a second time, got a phantom $156.76, and called it a breach. Real
state: $167.84 vs $161.58 stop — 3.9% ABOVE, not breached. Sold 4982 sh @
$175.00. **Realized loss $23,564.86.** ETSY was the same misread, held by luck.

The error size equals the P&L%, so it only ever fabricates breaches on the
biggest losers. It only fires when `risk_manager.check_stop_losses` is silent —
flagged tickers come with an explicit trigger and read correctly.

Fixed (all in `scripts/ai_allocator.py`):
- Position line is now `entry $A → NOW $B (P&L x%) | STOP $C → NOT BREACHED (NOW
  is n% ABOVE stop)` — both prices labelled, stop verdict precomputed.
- Layer-1 block declares the negative explicitly when nothing is flagged
  (silence previously left room to invent a breach). Same `@ $X` ambiguity fixed
  in the flagged-positions and candidate lines.
- `_validate_allocation` mechanically REJECTS any sell whose rationale claims a
  stop breach when the risk layer didn't flag it and live price > stop
  (`_claims_stop_breach`). Always-on, not config-gated. Blocks the whole action,
  not just the claim — a sell resting on a false premise isn't trustworthy.
- 33 tests in `scripts/tests/test_phantom_stop_breach.py`, incl. the verbatim
  APPF/ETSY payloads and the invariant `current > stop ⇒ no stop-driven sale`.
  Full suite 558 green.

**Outcome note (report honestly):** APPF has since fallen to $159.90, now truly
below its stop. The bad-process trade is +$69,021.65 ahead of holding, to date.
Bad process, lucky outcome — the fix stands on the process.

**Open, not addressed by the fix:** in the same reasoning pass the model
overrode three of its own rules — the learned ≤6d churn rule (0% win rate), the
regime rule ("deploy only on confirmed strength"), and stop discipline for ETSY
(held *because* it was the largest position — disposition effect). Prompt and
guard fixes don't touch self-override. Worth a separate look.

---

## NEXT UP (queued 2026-07-10 for the next session)

**1. Morning health check (~15 min, do first):**
- Fleet boards post-filter — the 6:30 scan applies the fund filter + fossil guard to ALL desks; verify each board is fund-free and fit (the board-fitness parse from the audit works per desk).
- `mcr bench` — first multi-day readings; watch the unbought-vs-menu alpha per desk (but see the 0.1 correction below — `unbought` ≈ `menu` by construction, it is not a discipline signal).
- **max's first analyze on the clean board** — the real test of the whole intervention stack (new DNA + gates + accountability + fund-free board). Does it buy? What does it say? This is the single most informative event pending.

**2. Phase 1 — ENTRY QUALITY (approved, unbuilt; the measured P&L lever):**
- Finalist enrichment in the prompt: earnings date, dollar-ADV vs intended position size, 5-day price path for top candidates.
- **Cross-desk trade awareness**: "max-b stopped out of FSS -9.4% yesterday" injected when another desk proposes the same name (July cost: FSS bought twice, KLIC held by two desks into the same break).
- Legacy-book drawdown attribution in the digest (July's real bleeder was the legacy book, not the freeze).

**3. Checkpoints & decisions parked with Greg:**
- **2026-07-22: `mcr bench` July-cohort checkpoint (10d horizon)** — pre-registered test of "was July buying losing"; gates the cadence decision (cron-analyze-with-Telegram vs manual).
- max2: still on the ORIGINAL 2-day DNA with no gates — keep as contrast desk or align with max?
- max-b / gov-infra paused — resume?
- Phase 2 (gated on ~1-2 weeks of bench data): static DNA weights, delete the weight learner, collapse the watchlist abstraction (~2,300 LOC).

**4. Small known holes (fit in cracks):** SPAC verdicts not sticky (CCAQ rides prewarm luck like the CEFs did — same blocklist pattern); global `universe_cache.json` cross-desk clobber; `refresh_frequency_days` dead config; dormant staleness functions in watchlist_manager (dead code — delete); PM thinking never persisted to decision traces; cross-book exposure view (same ticker in 3 books is invisible as household risk).

---

## Recently Completed (2026-07-10, session 8c) — First-Principles Drill + PHASE 0 "TRUTH" SHIPPED (commits 464369f6, 27e6aa77)

**Drill first (3 adversarial agents vs the remediation plan):** the plan's premise COLLAPSED on ledger evidence — all 43 July buys fleet-wide: **-$192K (-2.71%) vs SPY +0.5%** at 2-8d marks; max2 ("the healthy twin") lost MORE than frozen max (-6.87% vs -6.68%); refused CEFs moved +0.09% (PM's "cannot move" exactly right); stops ≈ wash except KLIC sold into a gap-down open. Caveat pre-registered: 28/43 buys still open and max's edge pays at 14d+ — **CHECKPOINT 2026-07-22: mark the July buy cohort at 10d horizon** (`mcr bench` covers it). Drill also corrected the audit itself: factor_learning cron line was a read-only demo (ONE weight writer, not two), and re-rank experiment showed weight drift caused ~HALF the board collapse (9→18 fit names under old weights), tape/universe the rest. Verdict: objective is NOT "resume buying" — it's measurable, better-selected decisions. Plan rebuilt: measure → entry quality → small machine (data-gated).

**Phase 0 shipped (Greg-approved):**
- **0.1 Shadow bench** (`scripts/shadow_bench.py`): grades menu/proposed/**unbought** cohorts vs SPY at 5/10/20d from the exact prompt candidate lines in decision traces; cached bars only + prompt-vs-close sanity band (first run caught IESC shown at $2.41 vs real ~$600 — stale-quote artifact). Surfaces: `mcr bench`, `GET /api/{id}/shadow-bench`, nightly in `cron/update.sh`. First reading (max, 20d): menu -1.0%/unbought -0.9% alpha at 5d; proposals +3.7% alpha at 10d (n=2). **CORRECTED 2026-07-22 (was "refusals … refusing the CEF board was RIGHT"): that reading is NOT supported.** The cohort was renamed `refused` → `unbought` because the decision trace has no structured list of names the PM considered and declined — an unbought ticker was usually never mentioned at all. So the cohort is "board minus the few bought," which is ≈ `menu` by construction (note the two numbers: −1.0 vs −0.9). **Do not read a positive `unbought` alpha as "refusing paid off."** A genuine discipline cohort needs the allocator to emit declined tickers.
- **0.2 Fund filter** (`scripts/security_type.py::is_fund_like` + 3 chokepoints + cache-version bumps): name stage removed 337 tickers from the NASDAQ file (5,916→5,579); info stage catches Trust-named CEFs via longBusinessSummary "closed-ended…mutual fund" (GGT/BHK/GUT/GAB live-verified — they report quoteType=EQUITY, no fundFamily). Per-desk `universe.allow_funds` escape hatch.
- **0.3 Truth fixes**: real composite persisted at entry (was hardcoded 0 all AI era; risk_layer deterioration branch revives for NEW buys only, legacy zeros skipped, PM-advisory); bayesian no longer writes regime_weights to config (scorer never read them; history logging kept); factor_learning cron loop removed; CLAUDE.md corrected; quiet-strength 07-06 benchmark_value repaired 133.86→3009.54 (^RUT, was faking +2118% benchmark); max-b re-marked (MSM was frozen at cost, actually +$1.7K).
- **0.4 Open-gap guard** (`execution.open_gap_guard`, default on): SELLs within 15min of the open into >3% gaps are deferred (the KLIC-into-the-gap incident class).
- **Live verification found two escape routes, both fixed same session** (commits 7889ef95 + test fix): (a) **fossil guard** — ScoreStore's ≤7-day score memory resurrected all 14 CEFs onto the rebuilt watchlist from the morning's pre-filter scores; healthy-scan rebuilds now drop candidates absent from this cycle's discovery output (460 fossils purged), degraded scans keep the old board. (b) **sticky fund blocklist** (`data/fund_blocklist.json`) — the .info prewarm is capped/shuffled so Trust-named CEFs passed by luck of the window; fund verdicts now persist on first catch; seeded with 17 live-verified CEFs. **max board after: 423 active, ZERO funds** — top-12 = LEVI/EGP/THG/KRYS/AXP/OPRA/ABNB/MFC/MTCH/GL/O. Known leftover: CCAQ (SPAC) rides the same prewarm-luck hole in the SPAC name filter; extend the sticky pattern to SPACs later.
- Suite **519 green** (+19 tests total). API restarted; bench endpoint live. Process note: the fossil-guard commit initially went in with 1 failing test (non-hermetic vs the seeded blocklist, sloppy shell chaining on my side) — fixed and pushed one commit later.

**Next (approved plan, not started): Phase 1 entry quality** — finalist enrichment (earnings date, ADV vs size, 5d tape) + cross-desk trade awareness (max-b stopped out of FSS -9.4% on 07-09; max2 bought it 07-08 blind) + legacy-book drawdown attribution. **Phase 2 (data-gated by bench): static DNA weights, delete learner+watchlist abstraction.**

---

## Recently Completed (2026-07-10, session 8b) — FULL-SYSTEM DEEP AUDIT (read-only; no code changed)

Greg asked for an end-to-end truth-seeking audit of the fleet-wide no-buy behavior + watchlist construction, plus a visual. 136 decision traces mined; 3 subsystem maps (universe / watchlist+scoring / execution+learning) with file:line evidence. **Visual: https://claude.ai/code/artifact/f1f425ad-d0fa-484e-b5ff-b28b0e0f17cf** (companion prompt-anatomy artifact: 79e1c3ca…).

**The freeze, measured:** fleet buys-proposed cliff on 07-08 (max 0-for-4 cycles; ach 0-for-2) after healthy 07-05/06. max board fitness (top-50 with pmom≥70) 35→9, pmom≥85 15→0, while max2 (identical DNA/board universe) kept 18-33 fit names and kept buying. max cash 7%→77% in 3 sessions; max2 flat ~12%. Journal ACQUITTED (amplifier, not cause — every zero-buy thesis blames the board; max2/qs bought with journals live). This week's integrity fixes ACQUITTED (shipped after the cliff).

**Root causes (all verified in code):**
1. ~~DUAL WEIGHT LEARNERS~~ **CORRECTED same day by the first-principles drill:** the `factor_learning.py` cron line (`update.sh:25`) runs a read-only CLI demo — it never calls `apply_weight_adjustments`. **One writer: `bayesian_weights.py`.** The deeper finding replacing it: `composite_score` is stored as **0.0 on 100% of AI-era buys** (`ai_allocator.py:1227` hardcodes `quant_score=0`) → risk_layer's score-deterioration sells are structurally dead and post-mortem entry composites are blank; and the learned weights only perturb an ADVISORY top-50 menu the PM overrides — high blast radius, no proven decision value.
2. **Weight doom-loop** — desk's own weights rank its board; momentum stop-outs drove max default_weights pmom 0.232→0.153 / value_timing→0.247 (lines cross 07-05/06, the day boards flipped). No exploration term, no recency decay; weights freeze when a desk stops closing trades; reentry guard removes stopped-out names from future evidence. Bistable: max2 span the same loop upward (pmom 0.268).
3. **CEF contamination** — NO security-type filter anywhere. CEFs enter via NASDAQ exchange-listings file (filters ETFs, NOT CEFs; cache 5,916 tickers, refreshed 07-08 06:30) AND yfscreen (type "equity"). Prescreen permissive on missing data; CEF ~100% gross margin scores quality=85; value_timing (=near-SMA+RSI, max's top weight) + low-vol volatility factor are mathematically the CEF profile.
4. **Rotation retirement 07-06** made the full ~3,100-ticker universe (CEFs included) scan daily — locked the flood in.
5. **Watchlist hygiene dormant** — `mark_stale_tickers`/`remove_stale_tickers`/`_remove_zero_score_tickers` NEVER called; STALE_SCORE_DAYS=7 inert under daily scans; CORE empty on all desks; cap is 500 (config), 480 active is under cap; sector-balancing evicts lowest-composite = keeps CEFs. CEF cohort persists indefinitely.
6. **regime_weights are DEAD** — scorer reads only `default_weights` (`stock_scorer.py:129-137`); bayesian writes regime_weights nobody reads; CLAUDE.md "6 regime-weighted factors" is stale.
7. **Analyze frequency collapsed** — cron disabled 07-09; 12-26 cycles/day → 2-3 manual.
8. Smaller: global `universe_cache.json` clobbered per-desk; `refresh_frequency_days` dead config; `verify_ledger` detect-only; PM thinking streamed but never persisted to traces.

**NO FIXES APPLIED — decisions awaiting Greg:** kill one weight learner (recommend: remove factor_learning from cron); add quoteType/fund filter (exchange provider + screener + prescreen); learner exploration/decay; wire or delete regime_weights; revive watchlist staleness; persist thinking to trace; re-enable analyze cron or accept manual cadence.

---

## Recently Completed (2026-07-10, session 8) — MAX No-Buy Diagnosis + Candidate Gates (commit 5cdb3fc6)

**Greg noticed desks (esp. MAX) stopped buying; suspected the journal.** Diagnosis: NOT the journal feature — max2 (identical DNA, same board, journaled) bought 11 last week vs MAX's 2. MAX's ledger-verified observations correctly say its momentum entries closed ≤7d win 11% (1/8) while ≥14d holds win 73% (n=15, +39% avg) — the "MAXIMUM money in 2 trading days" DNA forced exactly the trades its post-mortems condemn; not buying was rational. Second factor: composite ranking serves muni/CEF boards to a momentum desk (7 of 50 top candidates fit pmom≥70+vol≥40 on 2026-07-10). Greg approved both fixes:

- **MAX `strategy_dna` rewritten** — aggressive character kept, 2-day flip constraint dropped, multi-week compounding blessed. NOTE: this diverges the MAX/MAX2 DNA-replica experiment as of 2026-07-10 — max2 still carries the old 2-day DNA.
- **`scripts/candidate_gates.py`** — per-desk config `candidate_gates` (factor minimums + `composite_min` + `min_survivors` fail-open floor, default 10), applied in `unified_analysis` to the FULL scored list before the top-50 prompt cut; filtered boards carry an explicit NOTE in the candidates header. Malformed config / too-few survivors = fail-open with note. **Only MAX gated so far** (pmom≥70, vol≥40); other desks opt in with one config key. Verified live: 480 scored → 30 fit survivors.
- Suite **498 green** (+9 tests). API restarted.
- MAX book at diagnosis: 4 positions, 53% cash ($3.2M/$6.06M), 4 sells executed 07-10, zero buys in 5 sessions.

---

## Recently Completed (2026-07-09, session 7) — Integrity Audit + Fixes (commits 8cb010cc, e728cd11)

**Read-only system integrity audit first** (convergence real vs self-agreement; journals shaping vs annotating), then Greg approved the fixes. Full findings delivered in-session; the load-bearing ones:

- **Convergence was fully orphaned AND a tautology** — `/convergent-signals` had zero consumers (no dashboard UI ever existed, `get_best_score` had zero callers, shared-cache `factor_scores` hardcoded `{}`). Signal-wise: all desks source the same `curated_universe.json` → scan overlap 94-99%; of 1,928 "convergent" tickers (48h), 92% owed their count to the max-family (max/max2 have byte-identical DNA). **Deleted**: both shared-cache writes in `stock_discovery.py`, the route, `scripts/shared_universe.py` + tests. `data/shared_scan_cache/` left on disk (safe to rm).
- **Observation stats are now ledger-grounded** (`reflection.py::ledger_stats`): sample_size/win_rate were stored as model-asserted — Claude quoting Claude. Now recomputed from `post_mortems.csv` over cited `evidence_tickers`; ungroundable adds rejected, ungroundable updates keep prior stats, grounded ones stamped `stats_source=ledger`, legacy asserted stats render as **UNVERIFIED** in the allocator prompt. Live check: max obs-070c53 asserted n=24/29% win; its own cited evidence computes 12/58%.
- **Journal accountability loop**: allocator prompt now shows the journal from ~3 sessions back next to a mechanical scorecard of closes since (`portfolio_journal.journal_lookback` + `recent_trades.closed_trades_since`) with "grade that thesis" instruction. Confident theses are no longer free.
- **Decision-trace `blocks_included` was lying** — 3 of 8 substring markers never matched real headers (e.g. `"RECENT TRADES"` vs `"YOUR RECENT TRADE DECISIONS"`), so traces underreported the model's inputs. `_build_allocation_prompt` now returns an explicit manifest (breaking-ish: returns `(prompt, blocks)` tuple; block names expanded — journal/freshness/performance/alerts/factor_intelligence/recent_trades/clustered_history/observations/regime/macro/layer1_sells/reentry_guard/candidates/sector_overlap).
- Suite **491 green** (was 483: −4 shared_universe tests, +12 new). API restarted + verified (health OK, `/convergent-signals` 404, journal route 200, real max prompt renders the accountability block).

**Audit findings NOT yet acted on:** max-family should count as one strategy in any future aggregate/consensus math; no cross-book exposure aggregation exists (APA in 3 books); pre-grounding legacy observations keep their asserted stats until the curator re-grounds them (they show UNVERIFIED meanwhile).

---

## Recently Completed (2026-07-06, session 6) — Observatory, Hiring Desk, Scan Health (commits cd432a8c…483-green)

- **Analysis Theater → THE OBSERVATORY**: full-bleed polar score-space canvas — every star a real ticker (angle = alphabetical scan order, radius = real composite score), radar arm driven by the live scored-X/Y counter, sector hues, holdings orbit, ghost rings (prev run's cast carried forward by the emitter), PM-mention gold flares w/ energy beads, decision comets, score rings + rim alphabet, nebula/glow/twinkle. Scan act: stale-watchlist scans emit real stages (scan_started/universe/bars/prefiltered/live counter/scored) + THE DEBRIEF: runs with decisions HOLD until dismissed — full funnel, trade tickets w/ reasons, thesis, deliberation stats; REVIEW & EXECUTE navigates to Actions tab. Pending-slot rehydration (`GET /analyze/pending`) — proposals survive reloads. Escape always exits.
- **Two regressions I caused, both fixed**: (1) P0's read-only /state/refresh removed the implicit daily-snapshot writer → $0 day P&L all morning; fixed with `POST /state/fetch` (UPDATE button now persists through the guarded mcr-fetch pipeline; GET pinned read-only by test). (2) Debrief footer off-screen (animation transform clobbered inline centering — never combine them).
- **THE HIRING DESK (`scripts/portfolio_factory.py`)** replaces the 692-line wizard: Opus interview (mandate → config WITH per-param reasoning), atomic birth (failure leaves nothing), birth-certificate config (schema_version, lineage, all rails ON, always ai_driven), journal entry #1, day-zero full-universe scan + dry analyze. Fork (inherits LEARNED weights + journal wisdom, defaults incubating), incubation (execute 409-gated at analysis_service + Telegram send; excluded from aggregates until promote), promote/pause/resume/retire, recapitalize (DEPOSIT/WITHDRAW as ledger Action types; return denominator = starting + deposits; replay honors ADD/TRIM). UI: HiringDesk.tsx (HIRE + MANAGE tabs); CLI: mcr create/fork/promote/pause/resume/retire/deposit/withdraw. **Fixed the double-execute flake for real** (slot-missing + claim-present = 409, was 400 — the "flake" was a TOCTOU semantics hole).
- **Scan health (quiet-strength incident)**: day-zero during Yahoo outage → 38-ticker universe → 13-name watchlist reading "fresh". Fix: scans write `.scan_health.json` (universe/survivors/candidates + degraded verdict); `watchlist_staleness_reason()` — thin (<30) or degraded forfeits freshness after 30min damping; day-zero + recovery scans bypass rotation (full universe); PM briefing + theater show THIN/DEGRADED honestly. **3-day rotation retired for new desks** (`scan_frequency: daily` at birth — fossil of the 720s-scan era; existing desks keep config per opt-in rule).
- Suite 465 → **483 green** (flake gone). Journals now git-versioned.

**Open/flagged:**
- **manualbuy registry `active` flipped true→false today WITHOUT a status field** — not the lifecycle system (it writes `status`), author unknown (possibly Greg via an old surface). Current state matches long-standing out-of-rotation intent; committed as truth, but worth confirming who/what flipped it.
- 9:32 AM cron line for update.sh not yet installed (permission-gated): `32 9 * * 1-5 /Users/gregmclaughlin/MicroCapRebuilder/cron/update.sh`
- MAX all-time P&L drift $16.8K — **ROOT-CAUSED 2026-07-22: non-stable quicksort, NOT untracked shares.** `txns.sort_values("date")` (default `kind="quicksort"`) reorders same-day BUY/SELL ties on the 104 date-only-stamped rows, placing 6 sells before their buys → replay skips them. `kind="stable"` → 0 skipped, reconciles to the penny. Correct all-time P&L is $716,180.93 (14.31%), not the $732,984.54 (14.65%) shown by `/state`/`/overview`/`/digest`. Fix: `kind="stable"` at `state.py:278`, `portfolios.py:456`, `digest_service.py:207`. The prior "272 sells vs 255 buys / untracked shares" note was wrong. ROIC metric definition still misleading (lifetime P&L ÷ current position value) — fix offered, not requested.
- Existing 6 desks still on rotating_3day (flip to daily = one config key each, awaiting Greg).
- Journal has no dashboard tab yet (read via file / CLI).

---

## Recently Completed (2026-07-05, session 5) — Journal + Analysis Theater (commits 637cb3d8, 699c341e + backend)

- **Portfolio journal (P2)**: `journal.md` per portfolio — Claude reads it after the DNA in every allocator prompt and rewrites it via `journal_update` (full replacement ≤8K chars; empty/omitted = keep, NEVER erase; failure path never touches it; `journal_history.jsonl` audit). The amnesia fix. First real entries already written.
- **Analysis Theater (T1+T2+T3)**: honest loading experience. `scripts/analysis_progress.py` — contextvar emitter, atomic per-(pid,mode) progress file, stages with real payloads (books/stops/scored/pm_reading/pm_decided), typical-duration p25-p90 from the portfolio's own traces. **Allocator now STREAMS** (`messages.stream` + `get_final_message`, create() fallback; thinking `display:"summarized"` — billing unchanged) piping live reasoning summaries + output progress to the channel. GET `/api/{pid}/analyze/progress`. Dashboard `AnalysisTheater.tsx`: 3 acts (desk feed w/ tick sounds → deliberation window w/ elapsed-vs-typical band + live thinking stream → thesis + counts), React-Compiler clean, reduced-motion respected, mounted inside ErrorBoundary. MockAnthropicClient grew a real `stream()` so the whole suite exercises the streaming path. Verified with a REAL max-b Opus run — 3,135 chars of live thinking captured ("my 19% win rate comes from chasing momentum without proper volume confirmation…" — the PM reading its own journal). Suite 465.

---

## Recently Completed (2026-07-05, session 4) — P1 Complete + Stale-Price Incident (commits through 1b42f23e+)

**P1 (manual-first reshape) shipped:** `scripts/analysis_service.py` is the ONE analyze/execute path (API route now a thin shim; CLI/cron/Telegram share it) — real per-(portfolio,mode) analyze lock with stale takeover (M2 TOCTOU dead: burst of 3 concurrent analyzes = exactly 1 Opus call, tested with real threads), 60s cooldown inside the lock, stale-watchlist (>2h) self-heal promoted from analyze.sh shell into the service, DATA FRESHNESS block (market status, watchlist age, warnings) stamped into every allocator prompt (`scripts/data_freshness.py`). **`./mcr` CLI**: fetch (--books-only/--scan-only/--scan) / analyze (--all/--notify/--force/--no-refresh) / approve (human gate, cherry-pick, y/N) / trade buy|sell (first-class manual trading through the full guarded money path — sizing --dollars/--shares, config-default stops, refuses blind orders) / status / verify / backup. Cron scripts shrunk to mcr one-liners (analyze.sh no longer needs the API up). serialize moved to scripts/serialization.py. 20 new tests; suite 451.

**Second live incident, caught and fixed same evening:** ~20:05 a dashboard /state/refresh sweep wrote stale Public.com quotes into 27 positions across 6 books (ATLC -42%, GNRC at May prices; fake -$124.8K day on ACH). Greg spotted it in the UI. Root cause: Public.com serves weeks-old quotes on closed markets + `_fetch_current_prices` blind-accepted uncrossed pub quotes + GET /state/refresh persisted unvalidated prices. Fixes: Public.com skipped whenever market_status() != OPEN; uncrossed pub quotes dropped as failures; **/state/refresh is now read-only** (books written only by update pipeline under the lock). Recovery: corrupt state archived (backups/2026-07-05_201009), books refetched clean, all 27 positions externally verified vs real closes. The 17:47 P0 backup was the diagnostic baseline — backups paid for themselves in 3 hours. 3 regression tests.

**Known flake:** test_execute_double_call_race fails ~1/15 suite runs (passes isolated 5/5) — pre-existing, tracked, benign semantics (assert [200,409]).

---

## Recently Completed (2026-07-05, session 3) — P0 Roadmap Complete (commit d3a31d92)

All six P0 safety items from the true-north roadmap, plus H3 pulled forward:
book backups (`scripts/backup_books.py`, manual-first, 30d retention, pre-execute snapshots — first snapshot taken; the ledgers were previously unversioned); verify_ledger runs post-execute with Telegram alert on divergence (`telegram_notifier.send_alert`); AI-bypass fallback alerts + traces (H2); stop_reason=max_tokens is failure everywhere — allocator refuses truncated plans, ai_review FAILS CLOSED (VETO) on client-None/exception/truncation/unreviewed actions (H6); sells require live price + 30% sanity band, blocked protective sells alert (H4); universe-membership guard on AI buys (H3); API bound to 127.0.0.1 (C1; token middleware is the upgrade path for remote access). 20 new tests; suite 428 green ×10; integration conftest isolates backups to tmp. NEXT: P1 — the `mcr` CLI (manual-first command surface incl. `mcr trade` and `mcr approve`).

---

## Recently Completed (2026-07-05, session 2) — Ledger Incident Repair + True-North Roadmap

- **Discovered + repaired a live book error via ledger-replay test** (commit 3d79302a): the C2 race fired in production 2026-06-29 — execute #1 (13:12) sold 6 positions in unloved-microcap-cash-cows, its positions.csv update was clobbered, a fresh 13:56 analyze re-sold the same six → $143,378.66 phantom proceeds, cash overstated 56% for 6 days, 06-29 snapshot showed a fake +13% day, 6 duplicate post-mortems fed factor learning. Repair: removed 6 phantom SELLs (TXO sell + INVA/SD buys at same ts legit, kept), corrected 7 snapshot rows (06-29 day_pnl +139,389.59 → -3,989.07), deduped post-mortems. Cash now $255,478.42. All 7 portfolios reconcile.
- **New guard:** `scripts/verify_ledger.py` (replay ledger → diff positions; exit 1 on divergence, cron-friendly) + reconciliation assertion in execute tests.
- **Git-tracking correction:** `data/portfolios/*/*.csv` are gitignored, NOT tracked (CLAUDE.md corrected) — the books have no version history; backups are a P0 item.
- **Roadmap:** `docs/plans/2026-07-05-true-north-roadmap.md` — first-principles rebuild plan, manual-first constraint (laptop not always on; every op an idempotent on-demand `mcr` command, cron is just another caller). P0 = backups, verify-in-loop, localhost bind, AI-bypass alert, stop_reason, SELL price guard. P1 = `mcr` CLI. P2 = event-sourced positions, per-portfolio journal, data store, delete dead quant layer.

---

## Recently Completed (2026-07-05) — Full-Codebase Audit + Critical Fixes (commits 5b75e55f, 8d22caa4, 76c6a7db)

Six-agent parallel audit of the whole codebase (execution/data-integrity, AI integration, API+observability, performance/yfinance, dashboard, testing/security). Full report delivered in-session: 3 CRITICAL, 10 HIGH, 13 MEDIUM, 8 quick wins. Three items fixed same-session, suite 405→413 green (was 391 passing / 14 flaky-failing):

- **Suite restored green (H1+L1)** — root cause chain: `556c835f` retired the `microcap` portfolio; the integration fixture templated configs from that live dir with an `if exists else {}` fallback → whole suite silently ran on empty configs; `stock_scorer.py` bracket-accessed `config["benchmark_symbol"]` (lone outlier — everything else uses `.get`) → KeyError broke 13 tests. Also `test_execute_atomic_last_analysis` predated the 60s analyze cooldown → now passes `force=true`. Fixture now reads vendored `tests/integration/fixtures/baseline_config.json`, fails loudly if missing.
- **Empty-cache poisoning guards (C3+L8)** — refinement cache saved `[]` happily and honored it on read: one malformed Claude response = empty scan universe for the 7-day TTL (empty-screener-cache incident class, 7× blast radius). Now: empty filtered result returns originals + never cached; empty/fully-invalidated cache read = miss (defense vs poisoned files on disk). Same guard in `macro_context` headlines (only cache when `raw_news` non-empty).
- **Ledger lost-update race killed (C2, critical)** — `portfolio_lock` only wrapped the *write*; writers rebuilt files from state loaded before acquisition → concurrent executes (per-mode claim files!) or cron `update_positions` erased each other's transactions, last-writer-wins. Fixed: reentrant `portfolio_lock`; `save_transactions_batch` appends to the ON-DISK ledger under the lock (protects every caller); `execute_approved_actions` holds the lock across load→validate→saves (cash TOCTOU dead; fill-price fetches stay outside the lock); `_atomic_state_writes` snapshots/restores under the lock via tmp+replace; `update_positions.py` + legacy `execute_sells.py` wrapped. New `tests/integration/test_concurrent_writes.py` — real parallel executes + deterministic stale-state repro, all red pre-fix.

**Audit backlog (not yet fixed, by priority):** C1 unauthenticated API on 0.0.0.0 (restart.sh; run_dashboard.sh binds localhost — currently running 0.0.0.0); H2 silent AI-bypass fallback (allocator failure → sells-only mode, no alert, not traced); H3 off-universe BUY validation gap; H4 SELLs execute at stale prices (sanity band is BUY-only); H5 threadpool starvation (sync 60-90s anthropic calls + /overview yfinance fan-out drain Starlette's 40 threads → "API unresponsive during scans"); H6 ai_review fails open (truncation → auto-APPROVE; stop_reason unchecked in allocator too); H7 OOM root cause (`_disk_info_cache` class-level, unbounded, sweep skips its pickle); H8 duplicated FIFO P&L in state.py+portfolios.py routes; H9 dashboard money-panel fabricates $0 on fetch error + stale-response race on position clicks; H10 zero tests on risk_layer/opportunity_layer/composition_layer/execution_sequencer/capital_preservation/factor_learning/post_mortem. MEDIUMs: trace_id path traversal (decisions.py), cooldown TOCTOU, _trigger_scan bypasses scan semaphore, PUT /config unvalidated dict merge, ~20 except-pass fake-value sites, str(e) leaked to clients, single-ticker cache validation gap (yf_session), sweep vs YF_CACHE_TTL_SECONDS override, score_watchlist ignores prewarmed bars, tests writing real data/ dir, `Record<string,unknown>` API boundaries + NaN formatters. Quick wins remaining: dead dashboard components ×9 + unused react-resizable-panels, SONNET_MODEL constant dedupe + dead MODEL_EXPERIMENT, SCAN_CONCURRENCY int() import crash, state.py 15s .info timeout, repo bloat (graphify-out 22MB), refresh_prices broken 4-tuple unpack.

---

## Recently Completed (2026-07-01) — Dashboard UX Overhaul + Build Health (PR #12, branch `dashboard-ux-feedback-flash-a11y`)

Frontend-only UX/quality pass on the dashboard + portfolio views, from a UX audit. **Open PR #12 (not yet merged); no CI on the repo, so "green" = local `npm run build` exit 0.** tsc 0 errors throughout; each step verified via tsc-diff + eslint + `vite build` + dev-server transform (no browser automation available — behavior of new UI not runtime-QA'd).

- **Feedback/toast layer** — new zero-dep `lib/toastStore`+`lib/toast`+`ui/Toaster` (dedupe, reduced-motion-safe). Global `QueryCache`/`MutationCache` `onError` toast every failed query/mutation; `api.ts` now surfaces FastAPI `detail`. **Execute confirms fills** + success toasts on all money paths. De-silenced swallowed catches; IB tabs (main brief, Dna/Lineage/Decisions) no longer stick on "Loading…" (inline error + Retry).
- **Live value flash** — `useValueFlash`+`ui/FlashValue`: P&L flashes green/red on change (TopBar, MatrixGrid cells, overview cards).
- **Win-milestone celebration** — `lib/milestones`+`useMilestoneCross`+`ui/MilestoneBadge`: gold chip on books ≥25% all-time; pops + synthesized `milestone` fanfare (`sounds.ts`) on a fresh cross (seeded on mount, no page-load spam).
- **a11y/motion** — global `:focus-visible` ring; app-wide `prefers-reduced-motion` gate; `aria-label`s on 8 icon-only buttons.
- **MatrixGrid** — selection ring on click; real empty state; removed invisible chromatic-aberration layer.
- **Intelligence Brief polish** — tablist/tab + roving-tabindex + arrow-key nav; neutral (was red/danger) close-button hover; expandable warning rail.
- **Label clarity** — tooltips on Health / vs-SPY / vs-Bench / Trend / regime / Deployed / posture.
- **Build health** — cleared all **25 pre-existing `tsc` errors** (`npm run build` was red before this) — added `ai_driven` to `PortfolioState`, `take_profit_pct`/`max_positions`/`screener`/`ai_refinement` to `AiConfig`; deleted dead `CenterPane.tsx`; removed unused code; `fontVariantNumeric`→`tabular-nums` class; misc type fixes.
- **eslint debt** — 64 → 31 problems. Fixed all classic issues (`no-explicit-any` ×12, `no-unused-expressions` ×8, `no-unused-vars` via `_`-ignore config) + `static-components` ×11 (hoisted `Stat`/`SecondaryChip` to module scope). **Remaining 31 (21 err + 10 warn) are aggressive React-Compiler rules** (`set-state-in-effect`, `purity`/Date.now-in-render, `refs`, `exhaustive-deps`, `preserve-manual-memoization`) on working code — **deferred**: need in-browser QA to fix safely (e.g. useQuery migration for the fetch effects), not blind refactors in a live app.

**Deferred / follow-ups:** MatrixGrid micro-cell size-floor (restructures the squarified treemap — needs visual QA); the 31 remaining React-Compiler lint items; merge PR #12 after review.

---

## Recently Completed (2026-06-26, session 2) — Cron Hardening, Overview Fix, Model Tiers, day_change Fix

### Cron Hardening
- **`cron/scan.sh`** — atomic `mkdir` overlap guard (POSIX, no `flock` needed on macOS), 180s per-portfolio timeout, weekend DOW check, `caffeinate -i` to prevent Mac sleep mid-run.
- **`cron/analyze.sh`** — same atomic `mkdir` lock + `caffeinate -i` added.
- **`cron/api_watchdog.sh`** — 500KB log rotation; redirected restarted API stdout to `/tmp/mcr_api.log` (was leaking all uvicorn output into the watchdog log → 5.5MB bloat).
- **Mac wake schedule**: user ran `sudo pmset repeat wakeorpoweron MTWRF 06:25:00` — Mac wakes at 6:25 AM weekdays so cron jobs run before market open. Note: cron doesn't catch up missed jobs after wake; `caffeinate` prevents sleep mid-job.

### Overview Endpoint Parallelization
- **`api/routes/portfolios.py`** — overview endpoint was timing out (25-30s) because it loaded all portfolios serially via `load_portfolio_state(fetch_prices=True)`. Refactored to `ThreadPoolExecutor(max_workers=min(N,8))` with `as_completed`. Result: 7.7s first call, 93ms warm.

### Last-Scanned Timestamp
- **`api/routes/discovery.py`** — `_watchlist_last_scanned()` reads `watchlist.jsonl` mtime; returned as `last_scanned` ISO string in `/scan/status`.
- **`dashboard/src/components/CommandBar.tsx`** — SCAN button shows `"Xm ago"` timestamp below it.
- **`dashboard/src/components/ActionsTab.tsx`** — watchlist header uses `last_scanned` as fallback.

### Model Tier Architecture
- **Opus 4.8** (`CLAUDE_MODEL` in `schema.py`): money-critical paths only — `ai_allocator` + `ai_review`.
- **Sonnet 4.6**: analysis/content — `screener_provider`, `reflection`, `strategy_generator`, `intelligence.py`, `system.py`. Each module uses a local `_XYZ_MODEL` constant so global CLAUDE_MODEL bumps don't accidentally hit them.
- **Haiku 4.5**: ephemeral generation — `trade_reviews` re-analyze (unchanged).
- Updated `schema.py` CLAUDE_MODEL to `claude-opus-4-8`.

### day_change Zeroing Bug Fix
- **Root cause**: when yfinance is rate-limited, `prev_close` returns `None` → old code wrote `0.0` to `day_change_pct`, clobbering correct prior values.
- **Fix**: `has_day_change` flag in `portfolio_state._update_positions_with_prices` — day-change columns only written when `prev_close` is actually available.

### Other
- **`restart.sh`** — new script: kills old API/bot/Vite and restarts all three.
- **`run_dashboard.sh`** — now launches Telegram bot as third process.
- **Branch merged**: `scan-perf-overhaul` → `main` with `--no-ff`, pushed.

---

## Recently Completed (2026-06-26) — Scan Performance Overhaul (Phases 0 + 1)

**Problem:** scans had been timing out (>12 min) for a long time. Deep audit (5 module agents + a live timed run) found the cause empirically, not by guesswork.

**Root causes (measured):** `score_stock` re-downloaded `3mo` bars **per ticker, serially, throttled ~10s each** (`stock_scorer.py:743`), discarding the batch-prewarmed DataFrame already in hand — scoring alone was **375s for 136 tickers**. Compounded by: an unstable batch cache key (universe reshuffled 3×/scan → ~0% cache reuse → 18,452 files / **6.3 GB** of write-only bloat), a 1y prewarm whose data is unused in score-all, an unconditional `sleep(5)`/chunk, a Public.com call with no timeout (**~2.5 min hang**), and a 4h `.info` TTL re-scraping quarterly fundamentals (~44s/scan).

**Result: scans timeout (>720s) → ~12s warm.** Branch `scan-perf-overhaul`, 3 commits, 57/57 integration+cache tests green.
- **Phase 0** (`75961417`): pass prewarmed `df` into `score_stock` (eliminates the 375s leg; falls back to fetch when missing); `_prewarm_cache` fetches 3mo-only on the score-all path with a 1y safety-net when 3mo is throttled; adaptive inter-chunk sleep; `public_quotes` hard timeout (`_call_with_timeout`); `yf_session.sweep_stale_cache()` bounds the cache dir.
- **Phase 1a** (`512e26ed`): `.info` disk TTL 4h → `TTL.FUNDAMENTALS_QUARTERLY` (30d) — `.info` prewarm 44s→0.7s; `_passes_filters` skips (not fails) the market-cap check on empty `.info` (was silently dropping good tickers); scoring loop parallelized (ThreadPoolExecutor, benchmark warmed once); deterministic day-seeded extended rotation (`slot = day_of_year % 3`) replacing 3 per-scan random shuffles → stable cache keys + 3-day coverage 70%→100%.
- **Phase 1b** (`daaa8a56`): process-wide scan semaphore (`SCAN_CONCURRENCY`, default 1) so portfolios don't stampede Yahoo; removed the illusory nested-executor timeout; duplicate-scan guard (thread-liveness); per-portfolio once-a-day watchlist backups (was cross-portfolio clobber + ~6 copies/scan); parallel sector backfill (160s→~8s worst case); discovery exception logged + surfaced in `stats["discovery_error"]` instead of a silent "0 discovered".

**Measured (microcap, 434 tickers):** total 376s → 12.2s; `.info` 44s→0.7s; scoring 375s→~1.4s; warm prewarm 0.1s.

**Deferred** (low value now / higher risk): per-ticker cache keys+persistence (P1.1/P1.2, cold-scan consistency), single-load/save watchlist refactor + fully-async social, per-chunk hard-cancel deadline.

**Remaining — Phase 2 (warm-store redesign):** install `yfscreen` (also fixes the 0-ticker portfolios), consume bulk fundamentals (`screener_provider.py:214` discards them), incremental `ScoreStore` gating, nightly prefetch cron, vectorized panel scoring. Plan: `~/.claude/plans/tender-hatching-abelson.md`.

**Gotcha:** repeated test scans rate-limit yfinance; a cold benchmark/bar fetch then hits the 60s download timeout, so a single scan can read ~60-80s even though warm prewarm is 0.1s. Same ~60s signature appears in `test_analyze_stop_loss_triggered` when bars cache is cold (pre-existing test-hermeticity gap, reproduces with the scan changes reverted).

---

## Recently Completed (2026-06-22) — Decision Trace (#9) + AH P&L Split

### Decision Trace (Feature #9 from the roadmap)
Every `/analyze` cycle now emits a structured JSON tree of decisions to `data/portfolios/{id}/decisions/{trace_id}.json` (gitignored), indexed by `.index.jsonl`. The trace captures 8 typed steps: regime_detection → layer1_risk → watchlist_scoring → ai_allocator_prompt → ai_allocator_call → ai_allocator_parse → ai_allocator_validate → result_assemble; an ExecuteStep is appended when execute runs.

**Linkage spine:** every ProposedAction now gets a stable `proposal_id = uuid.uuid4()[:8]` minted at analyze time. Persisted into `.last_analysis.json` and into `transactions.csv` (new `source_proposal_id` + `source_trace_id` columns — additive, `_load_csv` preserves extras). This is what enables click-from-trade → see-the-decision deep-linking.

**API (`api/routes/decisions.py`):** `/recent`, `/{trace_id}`, `/by_proposal/{id}`, `/by_ticker/{ticker}`, `/diff?a=&b=`. Diff highlights regime flips, ≥5pt score changes, prompt-block additions, validation set deltas, count changes.

**UI:** new "DECISIONS" tab in IntelligenceBrief (`dashboard/src/components/IntelligenceBrief/DecisionsTab.tsx`). Recent-cycle rail on the left, typed renderers per step type, prompt + raw Claude response show/hide, diff view picker. Deep-link TRACE buttons added to ActionsTab (every proposed action) and ActivityFeed (every executed transaction in expanded detail). Uses extended `useBriefStore` with `briefInitialProposalId` + `briefInitialTraceId`.

**Verified live on MAX:** analyze produced `max_20260622_185543_f20c.json`, 98KB, 8 expected steps, 8 proposals with unique proposal_ids; `/decisions/by_proposal/5792394c` resolves correctly.

**Tests:** 12 new unit tests in `scripts/tests/test_decision_trace.py`. Full backend suite 338/339 (1 flake in `test_cron_scripts` unrelated, passes alone). TypeScript clean.

**Deferred (per plan):** Telegram deep-links (needs URL state plumbing + auth), mechanical-path instrumentation (dead code), trace replay simulation (#1 territory), decision-quality ML model (needs months of accumulated traces).

**Plan doc:** `docs/superpowers/plans/2026-06-22-decision-trace.md`

### After-Hours P&L Split (same commit)
Fixed the post-4pm "daily stats reset to zero" bug. Root cause: `state.py` was explicitly zeroing `day_change` outside 9:30–16:00 ET; `portfolio_state.fetch_prices_batch` was also suppressing `prev_closes` when yfinance's last bar wasn't today (which lags in the 4:00–6:00pm window).

**Backend:** `fetch_prices_batch` now returns a 4-tuple including `today_closes` (yfinance daily-bar close = frozen 4pm close after market close). `_update_positions_with_prices` emits `regular_session_change(_pct)` + `extended_hours_change(_pct)` per position; `day_change` preserved as their sum. `prev_closes` gate loosened to "trading-day weekday past 9:30 ET". `api/routes/state.py` emits `session_status` (regular_hours/after_hours/pre_market/closed) + `regular_session_pnl(_pct)` + `extended_hours_pnl(_pct)`. Same split added to `/api/portfolios/overview` and `/api/digest`.

**Frontend:** all live-data surfaces — TopBar, PositionsPanel, PositionDetail, OverviewPage card + AggregateBar, MatrixGrid PortfolioStrip/BottomPanel, Digest BookHero + PortfolioCompare — render regular-session as primary, append `(+$Y AH)` muted in parens during after-hours/pre-market.

**Snapshot history** (MatrixGrid history table, Snapshot type) and tiny visual indicators (ConstellationMap tick, mover lists) left as-is per plan — historical snapshots are regular-session by construction.

---

## Recently Completed (2026-06-05) — AI-Driven Path Fundamental Scoring Fix

**Bug (since AI-driven mode was born, commit `1d23f14e`):** `run_ai_driven_analysis` pre-warmed yfinance `.info` fundamentals into `info_cache` but never passed it to `scorer.score_watchlist()` (`unified_analysis.py:154`). Result: every AI-driven portfolio scored `earnings_growth=50.0` and `quality=50.0` (the "data unavailable" defaults) on every watchlist candidate — 30% of composite weight dead, and `factor_learning` had zero variance on those two factors (learning on 4 of 6 factors). The AI allocator DID receive info_cache for its prompt, which masked the bug (Claude's reasoning cited real fundamentals while quant scores read 50/50).

**Fix:** one kwarg — `score_watchlist(candidates, info_cache=info_cache)`. Plus corrected the symptom-normalizing comment in `ai_allocator.py:331` ("always 50 in AI-driven"). Regression test `test_ai_driven_factor_scores_use_fundamentals` proven to fail on unfixed code. Two test stubs updated to tolerant signatures. Full suite **327 green**. Real-data verified: MAX watchlist tickers now score eg 75–82.5 / quality 70–81.7.

**Deliberately untouched:** `unified_analysis.py:513` (fallback path) never prewarms fundamentals at all — fixing it adds a prewarm latency hit; no active portfolio uses that branch. Backlog.

---

## Recently Completed (2026-06-01) — Daily Digest Home (new default landing)

Replaced the Overview grid as the default landing (`portfolioId === "overview"`) with an observational **Daily Digest**. Branch: `feature/daily-digest-home` (26 commits). Spec: `docs/superpowers/specs/2026-05-29-daily-digest-home-design.md`. Plan: `docs/superpowers/plans/2026-05-29-daily-digest-home.md`. Built subagent-driven (15 tasks, TDD, per-task two-stage review).

**Four stacked regions** (`dashboard/src/components/Digest/`): BookHero (whole-book equity + you-vs-SPY curve, range toggle), GScottRead (full-width narrative), PortfolioCompare (ranked table, per-portfolio configured benchmark), SinceYesterdayStrip (timeline footer). A sticky **action bar** (DigestActions) restores Update All / Scan All / Analyze All / + New with a live status strip (progress + completion summary). Old 35-card **Grid** preserved via a toggle (reuses OverviewPage); **Map/Chart** views retired from the landing (components kept, unlinked).

**Backend:** `scripts/digest_service.py` (`build_digest`, capital-flow-neutral `build_book_curve`, `build_recap`, posture, structured narrative + disk cache) → `GET /api/digest` and `GET /api/digest/narrative` (`api/routes/digest.py`). 18 digest tests; full suite 317 green.

**Key decisions / fixes:**
- Scope = **active AND live** portfolios (paper-mode excluded entirely; `exclude_from_aggregates` respected). Only 6 are active live (docs saying 16/35 were stale).
- **Book curve is capital-flow-neutral** — compounds daily market P&L over equity base, so deposits/seeding don't fake returns (killed a bogus +244% vs SPY).
- **Benchmark fetch bug fixed** — `cached_download` defaults `period`, so passing `start`/`end` raised in yfinance and returned empty SPY; now fetch by period + slice (`_fetch_bench_series`).
- **GScott's Read** caches server-side (`data/digest_narrative.json`) — NO Claude call per page load; manual ↻ refresh + "Updated" timestamp. Uses **Sonnet 4.6** (synthesis task; Opus was overkill).
- Range toggle now drives a live **You/SPY/α** readout + window-return delta bubble.
- a11y: reduced-motion gating, focus rings, keyboard nav, row click-through to portfolio.

**Status:** feature-complete and verified in-browser (scroll, range toggle, actions all confirmed working). Pending: merge/PR decision.

---

## Recently Completed (2026-05-27) — GScott Adaptive Learning Overhaul

Three-task overhaul replacing GScott's weak factor-learning loop. Commit: `7ad79f33`.

**Task 1 (prior session):** Per-trade detail in Claude's analyze prompt. `scripts/recent_trades.py` joins `transactions.csv` + `post_mortems.csv` via `buy_transaction_id` (not ticker-only), surfaces last 15 closed trades with entry reasoning, factor scores at entry, exit summary, and pattern tags. Replaces aggregate-stats block.

**Task 2 (this session):** Regime-conditional Bayesian weight learner (`scripts/bayesian_weights.py`) replaces the broken ±5% adjuster. Beta(10,10) prior, top-30%/bottom-30% bucket predictive power, iterative clamp+renormalize that actually enforces the cap. Fixes the normalization leak that was letting MAX's price_momentum drift to 0.4955. Per-portfolio `weight_cap` / `weight_floor` in `learning.*` config; MAX + MAX2 get cap=0.55. Initial recalibration run on 4 active portfolios. 11 unit tests.

**Task 3 (this session):** Self-curating Opus observation memory (`scripts/reflection.py`). After every execute with trades, Opus reviews per-trade + clustered history and emits retire/update/add/add_shared curation operations to `data/portfolios/{id}/observations.json` and `data/shared_observations.json`. Observations are tagged by regime; analyze prompt only injects regime-matching + ALL observations. Cross-portfolio factor-level signal pool in `shared_observations.json`. Pattern-clustered trade history (group by dominant entry factor, W/L/avg P&L) also injected into analyze prompt. 13 unit tests.

**Test count:** 185 total (was 36 integration + 149 scripts), all green.

**Key files:** `scripts/bayesian_weights.py`, `scripts/reflection.py`, `scripts/recent_trades.py` (cluster fns added), `scripts/unified_analysis.py` (swapped weight learner + wired reflection), `scripts/ai_allocator.py` (clustered + observations blocks), `tests/integration/conftest.py` (reflection mock).

**asymmetric-catalyst-hunters** — returned False on recalibration (fewer than 10 closed trades). Will recalibrate automatically once it accumulates enough trades.

**UI: Learning tab in FACTORS panel (also 2026-05-27):**
- `api/routes/intelligence.py` — `intelligence-brief` now returns `observations` field (from `reflection.read_observations`)
- `dashboard/src/lib/types.ts` — added `PortfolioObservation` type + `observations?` to `IntelligenceBriefData`
- `dashboard/src/components/IntelligenceBrief/FactorIntelligence.tsx` — two new sections:
  - **Bayesian Weights by Regime**: compact 3-column table (BULL/BEAR/SIDEWAYS) × 6 factors; dominant factor per regime highlighted; active regime column lit in regime color
  - **Opus Observations**: cards with regime badge, n=sample_size, win%, claim text; sorted by sample_size

---

## Recently Completed (2026-05-19) — Buys-Only / Sells-Only Analyze Modes

Two new dashboard buttons (`ANALYZE BUYS`, `ANALYZE SELLS`) reachable from TopBar. Each runs the same `/analyze` pipeline with a `mode` flag that:
- Adds a stance directive to the AI allocator prompt (`CASH DEPLOYMENT MODE` / `RISK REVIEW MODE`) before HARD CONSTRAINTS
- Skips watchlist scoring entirely in `sells_only` (30-60s perf win)
- Passes empty `layer1_sells` to the allocator in `buys_only` so Claude only emits buys
- Filters output by allowed action_type at multiple defense-in-depth layers (`_validate_allocation`, `_assemble_analysis_result`, and the AI-driven path's own return block)
- Drops same-run reentry veto in non-full modes (it requires both sides)
- For enhanced-layers path: `sells_only` short-circuits before Layer 2/3; `buys_only` drops rotation pairs (cash math)

**Endpoints:** `POST /api/{pid}/analyze?mode=full|buys_only|sells_only` and `POST /api/{pid}/execute?mode=...`. Default `full` mode is bit-for-bit identical to today — cron (`cron/analyze.sh` calls without mode) and Telegram untouched.

**Persistence:** three slot files per portfolio — `.last_analysis.json` (full), `.last_analysis.buys.json`, `.last_analysis.sells.json`. Each has its own `.executing.{mode}.json` atomic-rename concurrency guard so the three modes can be executed independently without blocking each other.

**Dashboard:** `dashboard/src/lib/store.ts` was refactored — `portfolioAnalyses[pid]` is now a nested record with three slots (`full`, `buys_only`, `sells_only`), and a new `activeMode` UI state determines which slot the top-level `result`/`isAnalyzing`/etc. mirror. `ActionsTab.tsx` has a `FULL | BUYS ONLY | SELLS ONLY` segmented switcher; EXECUTE button is mode-aware (calls `runExecute(activeMode)` with the matching label).

**Testing:** Full backend suite green at 79 tests (43 ai_allocator unit + 36 integration). Each task shipped with TDD red-green-commit; existing 17 integration regression tests stayed green throughout. TypeScript `--noEmit` clean (no new errors).

**Spec:** `docs/superpowers/specs/2026-05-19-buys-only-sells-only-analyze-design.md`
**Plan:** `docs/superpowers/plans/2026-05-19-buys-only-sells-only-analyze.md`
**Commits:** `9630b00a` (T1) → `d6b9759a` (T1 fix) → `76e27dc5` (T2) → `e20470e1` (T3) → `f1a54417` (T4) → `7ba880c7` (T5) → `7fe25668` (T6) → `0545fcc5` (T7) → `4403f58b` (T8) → `d0ac5657` (T9) → `5beb9e94` (T10) → `107368a9` (T11) → `740686d1` (T12) → `76557ecd` (T13) → `280b10e1` (T14)

**Hotfix `75c6563e`** — dashboard went black on portfolio click after T12. Root cause: `useAnalysisStore(...)` was called inside `{!isOverviewOrLogs && (...)}` in `TopBar.tsx`, violating React's rules of hooks. When switching overview→portfolio, the hook count changed → React threw → TopBar crashed outside the ErrorBoundary → entire page blank. Fix: hoisted `isBuysOnlyRunning` / `isSellsOnlyRunning` to unconditional top-level variables. Also fixed `OverviewPage` `setPortfolioAnalysis` calls (missing `"full"` mode arg) and `ReviewQueuePanel` prop type (now correctly accesses `.full` slot from `AnalysisSlots`).

**Bonus work absorbed in T1:** new `scripts/tests/test_ai_allocator.py` with 36 tests for `_parse_json` and `_validate_allocation` (closes the gap documented in this file's "Open Bugs / Known Issues" section).

---

## Recently Completed (2026-04-27, evening) — Audit Remediation Phases 1-3

Driven by an Opus-4.7 codebase audit that surfaced 18 issues across architecture, reliability, and security. 12 fixes shipped + 1 regression caught and fixed mid-session. Plan file: `~/.claude/plans/stateful-drifting-pinwheel.md`.

**Phase 1 — Stop financial bleeding:**
- `077653d7` Fix 1: atomic write for `.last_analysis.json`
- `1e7f0abf` Fix 2: concurrency guard on `/execute` via atomic rename (race-tested with 5 parallel curls — 1 winner, 4 4xx, no double-execution)
- `c054725c` Fix 4: `threading.Lock` around `_scan_jobs` (race-tested with 2 parallel scans)
- `c99d455b` Fix 5: explicit 180s per-call timeout on `ai_allocator.messages.create()`

**Phase 2 — Reliability hardening:**
- `e468010a` Fix 6: async `httpx.AsyncClient` in `telegram_bot.py` (replaces sync `requests`, frees event loop during execute)
- `f4583aea` Fix 8: schema validation in `_load_csv` (warns + reindexes on column drift; preserves extras)
- `601a1701` Fix 9: per-portfolio file lock via `fcntl.flock` (`scripts/portfolio_lock.py` — blocks cron+API write races on positions/transactions/snapshots/watchlist)
- `3999f9e4` Fix 7 (subagent-driven): `validate_portfolio_id` Depends on every portfolio-scoped route (~24 routes); `field_validator` on `CreatePortfolioRequest.id` rejects path traversal

**Phase 3 — Cleanups:**
- `293741f3` Fix 10+11: replace manual `.env` parsing with `os.environ.get`; use `CLAUDE_MODEL` in `screener_provider.py` (was hardcoded to `claude-sonnet-4-6`, missed in 4.6→4.7 migration)
- `7676dde9` Fix 12: `useEffect` cleanup in `CommandBar` (clears scan polling interval on unmount)
- `71c025c3` Fix 13: replace daemon-thread leak in `stock_discovery` info fetchers (`prewarm_info_for_tickers` + `_get_stock_info`) — `ThreadPoolExecutor` ownership instead of zombie threads

**Regression caught + fixed mid-session:**
- `089bc780` `POSITION_COLUMNS` was stale (missing `day_change`, `day_change_pct`, `price_high`). Fix 8's reindex was DROPPING those columns from positions.csv on load. Result: dashboard "Today" sort showed 0.0 for every position, didn't sort. Fix: add the three real columns to `POSITION_COLUMNS`; change `_load_csv` to PRESERVE extras instead of dropping them. 21/21 MAX positions now show correct day_change values.

**Phase 4 (deferred — needs separate brainstorming sessions):**
- ~~Fix 3: atomic transactions+positions rollback~~ ✅ **shipped 2026-05-06** — `_atomic_state_writes()` context manager in `unified_analysis.py` snapshots positions.csv + transactions.csv + daily_snapshots.csv before any write; restores on exception. Wraps the entire save block. Test 17 flipped from xfail to pass.
- ~~Fix 14: integration test for analyze→execute pipeline~~ ✅ **shipped 2026-05-06** — see below
- ~~Fix 15: structured logging across `scripts/`~~ ✅ **shipped 2026-05-06** — new `scripts/logging_setup.py` (configure_logging + get_logger). Wired into `api/main.py` startup. Migrated key warning sites in `yf_session.py`, `portfolio_state.py`, `unified_analysis.py` from `print(f"Warning: ...")` to `log.warning(...)`. Pattern documented in module docstring; remaining `print()` calls in other modules can migrate as they're touched (no need to convert in one go — they're not breaking anything, just inconsistent).
- ~~Fix 16: split `unified_analysis.py` god functions~~ ✅ **shipped 2026-05-06** — `run_unified_analysis` cut from 612 → 308 lines via 5 extractions: `_run_layer1_risk()`, `_run_enhanced_layers_step2()`, `_run_fallback_scoring_step2()`, `_build_portfolio_context()`, `_assemble_analysis_result()`. The parent function now reads as orchestration: load state → Layer 1 → branch (AI / enhanced / fallback) → context → review → assemble. All 242 tests green, Fix 14 integration suite still 17/17. `execute_approved_actions` (354 lines) left untouched — it already has the cleanest natural seams (price refresh, validate-and-size, atomic writes block, post-mortems) and Fix 3's `_atomic_state_writes` extracted the most critical chunk.
- ~~Fix 17: async-by-default for FastAPI long-running routes~~ ✅ **closed as won't-fix 2026-05-06** — investigation showed the original concern was based on a misconception. FastAPI runs sync `def` route handlers in a Starlette threadpool (40 threads by default), so a long-running `/scan` does NOT block other routes from serving. Converting to `async def` and awaiting sync work via `run_in_threadpool` would be strictly worse (more code, same threading model, easier to introduce event-loop-blocking bugs). The dashboard "hang during scan" symptom that motivated this fix is already handled — `discovery.start_scan` uses background threads and returns immediately. Real concurrency improvements would target threadpool sizing or BackgroundTasks adoption (already partial), not async route conversion.
- Fix 18: **partial 2026-05-06** — extracted 4 small purely-presentational components from `OverviewPage.tsx` (EquitySparkline, SideHeader, LoadingPane, SkeletonBlock → `Overview/presentational.tsx`) and WatchlistPanel from `MatrixGrid.tsx` → `MatrixGrid/WatchlistPanel.tsx`. Moved `HEAT_COLOR` constant to `MatrixGrid/constants.ts`. OverviewPage 1515 → 1440 lines, MatrixGrid 1316 → 1257 lines. TypeScript build check (`npx tsc --noEmit`) clean. The bigger panels in MatrixGrid (ActivityPanel, LogsPanel, HistoryPanel) and the orchestration components in OverviewPage (AggregateBar, PortfolioCard, ReviewQueuePanel, ControlsBar, AttentionPanel, MoversPanel) have helper-function and store dependencies that need careful threading per extraction — best done in a dev-server-running session where each split can be visually verified. The pattern (extract → tsc → commit) is now established.
- ~~Fix 19: cache infrastructure refactor~~ ✅ **shipped 2026-05-06** — see below.

**Fix 19a (HOTFIX shipped 2026-05-06)**: content validation in `scripts/yf_session.py:cached_download`. Discovered live during cluster-ignition analyze: yfinance disk cache for `HUT|3mo` contained MNDY (Monday.com) data, last close $74.18. AI allocator scored HUT using MNDY's price tape and proposed BUY HUT @ $74.18 when actual was $107+. Would have recorded wrong cost basis on execute. Patch: `_content_matches_tickers()` checks MultiIndex ticker level against requested ticker on every cache read AND every download write; mismatch → delete file, return empty, log warning. Verified: corrupt HUT file rejected on first read, refetched fresh $108.43 close. Root cause of poisoning still unknown (not a hash collision — keys are distinct; suspected yfinance race or stray write). Patch is defensive: even if root cause recurs, the bad data can never reach the scorer.

**Fix 19 (shipped 2026-05-06)**: Cache infrastructure refactor (full b+c+d+e bundle). New `scripts/cache_layer.py` with `cache_key()` (canonical-JSON SHA256 16-hex), `CacheLogger` (structured logging.getLogger("cache") with hit/miss/write/evict + extra fields), `TTL` constants tiered by data volatility, `is_market_hours()`/`bars_ttl()` helpers. 15 unit tests in `tests/test_cache_layer.py`. **19b** (hash-keyed invalidation) refactored `screener_provider.py` so cache files are now `screener_cache.{hash}.json` and `refinement_cache.{hash}.json` keyed on filter inputs (sectors/industries/cap/region) and (refinement_prompt + upstream-result hash). Editing `industries` now produces a different hash → guaranteed cache miss. Verified: `industries=[Banks - Regional, Credit Services]` hashes to `59192c70a096ce43`, adding `Capital Markets` → `bbeeea30505ba789`. Old hash files swept >7 days. **19c** (tiered TTLs) `yf_session.cached_download` now uses `BARS_INTRADAY=1h` during 9:30-16:00 ET, `BARS_OVERNIGHT=12h` otherwise. `social_sentiment.CACHE_TTL` tightened 2h→1h. `YF_CACHE_TTL_SECONDS` env var preserved as global override. **19d** (observability) every cache hit/miss/write across 11 modules now emits structured `logging.getLogger("cache")` events with cache name, key prefix (12 char), age_s, reason, size — visible in /tmp/uvicorn.log. **19e** (cache-bust endpoint) new `POST /api/{portfolio_id}/cache/invalidate?scope=screener|refinement|all` in `api/routes/cache.py`. Verified live: deleted legacy screener_cache.json on cluster-ignition. Full suite 241 passed + 1 xfail (no regressions).

**Fix 14 (shipped 2026-05-06)**: `tests/integration/` integration suite for `run_unified_analysis()` + `execute_approved_actions()`. 17 tests, all green (1 xfail expected for Fix 3). Coverage on `unified_analysis.py`: 74% (target 80%; gaps documented in `tests/integration/README.md`). Full project test count: 226 passing + 1 xfail. Hermetic: real fixture portfolios in tmp `_test_pipeline_<hex>` dirs, all externals mocked (Anthropic, yfinance, Public.com, social, news). Files: `conftest.py` (fixtures), `fixtures/seed_portfolio.py` (factory), `fixtures/mock_responses.py` (canned Claude payloads), `test_analyze_pipeline.py` (5 tests: 3 branches + no-candidates + stop-loss), `test_execute_pipeline.py` (10 tests: writes happy path, phantom-sell, double-execute race, atomic .last_analysis, cash double-count, stale-price filter, factor_scores, ai_mode field, micro-position floor, insufficient cash), `test_pipeline_e2e.py` (2 tests: full round-trip + xfailed failure-recovery for Fix 3). Suite runtime: ~4s without coverage, ~6.5s with. Plan: `~/.claude/plans/nifty-painting-ullman.md`.

**Verification through every fix:** 111/111 tests pass. API + bot both healthy through every restart. Phase 4 should land *after* Fix 14 (test harness) so refactors have a safety net.

---

## Recently Completed (2026-04-27, afternoon) — Telegram Bot Notifications ✅

Merged to main. Bot running from `scripts/telegram_bot.py`, logging to `cron/logs/telegram_bot.log`.

**New files:**
- `scripts/telegram_notifier.py` — send-only notifier (scan summary, analysis proposals with APPROVE/REJECT buttons, position snapshots). 18 tests passing.
- `scripts/telegram_bot.py` — long-running async PTB 22.7 bot. APPROVE taps call `/api/{portfolio_id}/execute`. REJECT = silent cleanup. 60-min expiry loop. Watchdog-monitored.
- `cron/analyze.sh` — new cron: calls `/analyze` API per portfolio, then sends Telegram proposals. No auto-execute.

**Modified files:**
- `cron/scan.sh` — tracks OK/FAILED per portfolio, sends consolidated scan summary
- `cron/update.sh` — tracks OK/FAILED per portfolio, sends portfolio snapshot
- `cron/api_watchdog.sh` — restructured (removed early `exit 0`), added bot watchdog block
- `api/routes/discovery.py` — dashboard SCAN button sends single-portfolio Telegram notification
- `.gitignore` — `data/telegram/` added
- `crontab` — `analyze.sh` entry added (paused, ready to uncomment)

**Smoke test results:**
- Proposal message delivered with correct APPROVE/REJECT inline buttons ✅
- REJECT flow: button tap → answerCallbackQuery → editMessageText "❌ Rejected" → pending file deleted → no trades fired ✅
- APPROVE flow: not tested live (user declined to trade), but path verified (same code, hits `/execute` instead)

**One remaining step:** When cron re-enabled, uncomment `analyze.sh` line in crontab (it's already there, just commented out).

**Creds in `.env`:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID=6399477170`, `TELEGRAM_APPROVAL_TIMEOUT_MINUTES=60`

**Spec:** `docs/superpowers/specs/2026-04-27-telegram-notifications-design.md`
**Plan:** `docs/superpowers/plans/2026-04-27-telegram-notifications.md`

---

## Recently Completed (2026-04-22 → 2026-04-26) — Model Experiment + MAX2 + Bug Fixes

### Model swap: 4.6 → 4.7
- `scripts/schema.py` — `CLAUDE_MODEL` bumped from `claude-opus-4-6` → `claude-opus-4-7`
- New `MODEL_EXPERIMENT` config (baseline/challenger/switch_date/end_date)
- All AI surfaces use 4.7 by default: ai_review, ai_allocator, strategy_generator
- `ai_model` field added to `ReviewedAction` dataclass; populated from `response.model` in both ai_review.py and ai_allocator.py
- Tag preserved in `trade_rationale` JSON on every transaction going forward
- **Bug fixed:** `_normalize_reviewed_action()` in unified_analysis.py was dropping `ai_model` when reconstructing dict→namespace (round-trip via /analyze .last_analysis.json → /execute). Added `ai_model=r.get("ai_model")` to SimpleNamespace.

### LOGS page: Model Experiment panel
- New `GET /api/system/model-comparison?attribution=sell|buy` endpoint
- Two cohort panels (baseline 4.6 vs challenger 4.7) with countdown to end of experiment
- Metrics per cohort: buys, closed/open lots, win rate, avg per-trade return, realized/unrealized/total P&L, total P&L % vs starting capital
- Per-portfolio breakdown table below cohort panels
- Toggle between SELL-cohort attribution (default — credits realized P&L to exit decision) and BUY-cohort (legacy — origin attribution)
- Cohort attribution: explicit `ai_model` tag preferred, falls back to date-based (pre/post 2026-04-23 switch)
- **Counting bug fixed:** original FIFO loop incremented `closed`/`wins`/`losses` per match-event, not per lot. Lot fully sold over 3 partial SELLs counted as 3 closes. Refactored to per-lot aggregation pass; closed count + win rate now lot-level (228 buys = 170 closed + 58 open, matches positions.csv reality).

### MAX2 — DNA replica side experiment
- New portfolio cloned from MAX's exact config (same DNA, allcap universe, $5M starting capital)
- Empty positions/transactions/snapshots — fresh start
- `exclude_from_aggregates: true` flag in portfolios.json — keeps MAX2 out of overview totals AND model-comparison cohort (no 4.6 baseline for it)
- Visible as its own card; not pinned to a model (drifts with global default)
- Added `exclude_from_aggregates` field to `PortfolioMeta` dataclass + registry loader

### Overview: Analyze All button + shared analysis store
- "Analyze All" button on Overview header (mirrors Scan All pattern); iterates active portfolios sequentially
- New ReviewQueuePanel below aggregate bar — per-portfolio sections with action lists, click-to-navigate, per-portfolio Execute button
- **Major refactor:** moved per-portfolio analysis state from OverviewPage local useState into shared `useAnalysisStore` keyed by portfolio_id. Top-level `result`/`isAnalyzing`/etc. auto-sync to active portfolio via subscription on `usePortfolioStore`. Solves the "navigate away → results disappear" problem; ActionsTab now sees pre-analyzed results when navigating from Overview.

### Stale-price bug — Public.com cross-source check
- **Root cause:** Public.com returned $80.07 for INTC on 2026-04-23 when actual close was $66.78. Caused MAX2 to record an immediate $122k phantom loss (-2.4%). Old execute logic explicitly bypassed the sanity check for Public.com prices ("trusted, real-time").
- **Fix in `unified_analysis.py:execute_approved_actions`:** always fetch BOTH Public.com AND yfinance, cross-check at 5% tolerance, prefer yfinance on disagreement (verifiable via prev_close). Sanity-check ratio tightened from 2.0× / 0.5× → 1.30× / 0.70×, applied to ALL sources regardless of provider.
- **Data fix:** MAX2's INTC transaction repaired (cost basis $80.07 → $66.78), $122k refunded to cash, stop/target rescaled. Backup at `data/portfolios/max2/.backup-intc-fix/`.

### Other UI / data fixes
- PositionPulse clock: replaced wall-clock time with countdown to market close (4pm ET); fonts bumped (zone widened 130→170px)
- Reverted XNDU + 9 other morning trades in MAX (10 total)
- Backfilled 4/16 + 4/17 history rows across all portfolios (computed from yfinance closes against current positions)
- EXAS/GLDD acquisition cleanup — both delisted; positions closed at fixed acquisition prices ($105 EXAS, $17 GLDD) across all affected portfolios
- Asymmetric-catalyst-hunters scaled 100x ($10k → $1M starting capital + all transaction/position/snapshot rows)
- ActionsTab redesigned: compact rows + click-to-expand details + collapsible Vetoed section

### Diagnosed but NOT fixed (deferred)
- **`day_pnl` zeroed post-market** in `state.py:178-181` — explicitly forces `day_pnl=0` outside 9:30–16:00 ET, even when snapshot has a real value
- **Momentum-fade exit fires on 1-day-held positions** — `_check_momentum_fade` in `risk_layer.py` reads stock's 3-month price tape, ignores entry date. Buying a "bounce" candidate that's already 3 days below 5d SMA → immediate sell signal next analyze. Possible fix: skip if `days_held < 3` AND if fade was already present at entry.
- **Cron still paused** since 2026-04-03 (no daily scans without manual trigger; watchlist scores age out)

---

## Recently Completed (2026-04-11) — Post-Trade Review Feature

New TRADES tab in the Intelligence Brief modal with aggregate stats, filterable closed-trade list, and per-trade detail panel (entry thesis, factor scores, exit analysis, Re-analyze with Claude button). Second entry point from MatrixGrid History tab via deep-link.

### Backend
- **`GET /api/{portfolio_id}/trade-reviews`** — `api/routes/trade_reviews.py`. Joins `transactions.csv` + `post_mortems.csv` into enriched closed-trade objects. FIFO matching for multi-round-trip tickers. Handles missing post-mortem, malformed `trade_rationale` JSON, and None prices gracefully. Parses `what_worked`/`what_failed` JSON arrays into readable joined strings via `_parse_json_list`.
- **`POST /api/{portfolio_id}/trade-reviews/{trade_id}/analyze`** — ephemeral Claude Haiku synthesis. Builds prompt from entry thesis + factor scores + exit reasoning + post-mortem. 60s timeout, error handling returns 503 on failure, safe content extraction over blocks.
- **8 tests** in `tests/test_trade_reviews.py` (TDD): no transactions, open position excluded, basic round-trip, missing post-mortem graceful, multi-ticker FIFO, JSON array parsing, prompt builder content, None-price regression.
- **Router registered** in `api/main.py:46`.

### Frontend
- **`useBriefStore`** in `dashboard/src/lib/store.ts` — Zustand store controlling Intelligence Brief open state globally. `openBrief(tab, tradeId)` / `closeBrief()`. Lets any component deep-link.
- **TopBar.tsx** refactored from local `showBrief` useState to `useBriefStore` selectors (5-call pattern to avoid unrelated re-renders).
- **`TradesTab.tsx`** (~500 lines) — split-panel: 40% left (AggregatePanel with win rate / avg P&L / avg hold / total + BY EXIT and BY REGIME breakdowns, TradeList with filter bar and sortable columns), 60% right (TradeDetail with header, Entry Thesis, FactorBar rows, Exit Analysis with WORKED/FAILED/RECOMMENDATION cards, Re-analyze button). TanStack Query `["trade-reviews", portfolioId]`, 2min staleTime. Keyboard-accessible (role=button, tabIndex, onKeyDown). Sort has deterministic trade_id tiebreaker. Ephemeral re-analyzed state resets on trade change via prevTradeId pattern.
- **IntelligenceBrief/index.tsx** — added 5th "TRADES" tab, `initialTab` + `initialTradeId` props for deep-linking.
- **MatrixGrid HistoryPanel** — clickable CLOSED TRADES section below snapshots (max 50 rows). Calls `openBrief("trades", trade_id)` on click. Keyboard-accessible.

### Architecture
- **Spec:** `docs/superpowers/specs/2026-04-11-post-trade-review-design.md`
- **Plan:** `docs/superpowers/plans/2026-04-11-post-trade-review.md`
- Executed via subagent-driven development with two-stage review (spec + code quality) per task.

### Smoke-tested against real portfolios
- microcap: 47 closed trades
- max: 90 closed trades
- defense-tech: 23 closed trades
- Analyze endpoint: returns ~900-char Claude narrative synthesizing thesis vs outcome

---

## Recently Completed (2026-04-09) — Manual Buy/Sell + Watchlist Cap + Tailscale

### Manual Sell (partial + full)
- `POST /api/{portfolio_id}/sell/{ticker}` now accepts optional `{ "shares": N }` body for partial sells
- New `reduce_position()` function in `portfolio_state.py` handles share reduction
- `SellModal` component (`dashboard/src/components/SellModal.tsx`) — share count input, 25%/50%/75%/ALL presets, live trade preview, confirmation
- SELL button added to MatrixGrid `BottomPanel` inline with STOP/TARGET blocks
- Old inline `SellButton` in `PositionDetail.tsx` replaced with modal trigger

### Manual Buy
- `GET /api/{portfolio_id}/quote/{ticker}` — live price + company info + risk config defaults + auto-suggested share count
- `POST /api/{portfolio_id}/buy` — manual buy at market price, validates cash, records transaction as `MANUAL`
- `BuyModal` component (`dashboard/src/components/BuyModal.tsx`) — ticker input → quote fetch → shares/stop/target editing → trade preview → confirm
- "+ BUY" button added to TopBar (green, between SCAN and ANALYZE)
- `getQuote` and `buyPosition` added to `api.ts`

### Watchlist Cap
- MAX portfolio `max_tickers` bumped from 250 → 500 (matches `total_watchlist_slots`)
- Original 250 cap reasons mostly outdated: score-all architecture, 4hr disk cache, Public.com API, rotating 3-day extended tier all mitigate old constraints

### CLAUDE.md Updates
- Updated sell endpoint docs to reflect partial sell support
- Updated scan timeout notes to reflect current mitigations
- Corrected scan time estimates

### Tailscale Access
- `vite.config.ts` — added `host: true` to server config for LAN/Tailscale access
- Dashboard accessible at `http://100.91.78.110:5173` from phone

---

## Recently Completed (2026-04-08) — AI Allocator Prompt Improvements

- **TRIM authority** added to AI allocator (`scripts/ai_allocator.py`) — Claude can now emit partial sells (`shares < held_quantity`) to lock gains on winners or reduce oversized positions instead of binary exit/hold.
- **Sector overlap data annotations** on every candidate line: `OVERLAP: N held in <sector> (X% of book — HEAVY/MODERATE/LIGHT/none)`. Pure data; concentration *policy* is left to strategy DNA per first-principles drill (data goes in scaffolding, policy in DNA).
- **Reentry guard guidance** + top-level `RECENTLY SOLD FROM THIS PORTFOLIO` block aggregates names sold in last 7d so Claude doesn't immediately re-buy yesterday's stop-outs.
- **MACRO CONTEXT block** — new `scripts/macro_context.py` module fetches 7 macro indicators (WTI, Brent, Gold, DXY, VIX, US 10Y, SPY) + per-position headlines (last 48h, top 2 per ticker) and injects between regime_block and l1_block in the analyze prompt. Caches headlines to `data/news_cache/` (60min TTL), reuses 4hr `yf_session` cache for indicator prices. Failure-mode silent — if news fetch fails, block is omitted; analyze never breaks. Built TDD with 16 unit tests (all passing). Plan: `docs/plans/2026-04-08-macro-context-block.md`.
- Handles current yfinance news schema (`{id, content: {title, provider.displayName, pubDate}}`) with legacy fallback.
- Lesson driving the change: 2026-04-07 MAX rotated 4-deep into energy on the day of a binary Hormuz deadline event with zero macro-headline awareness — block fixes that gap.

---

## Recently Completed (2026-04-06 → 2026-04-07) — Portfolio Creation UX Redesign

Full rewrite of `dashboard/src/components/CreatePortfolioModal.tsx` (354 → ~600 lines).

### Backend
- `api/routes/portfolios.py` — added `POST /portfolios/random-dna` endpoint that calls Claude (haiku) to generate a random structured-brief strategy DNA. ~30s timeout, returns `{"dna": "..."}`.
- `dashboard/src/lib/api.ts` — added `randomDna()` function.

### Screen 1 (Strategy Input)
- Capital input with `$` prefix and live comma formatting
- 🎲 Random button — calls `POST /portfolios/random-dna` for fresh creative strategy each click
- 🔧 Builder toggle — expandable panel with chip selectors for Style/Aggression/Cap/Hold/Concentration/Sectors. "Build DNA" button assembles into structured brief format and fills textarea
- Better loading state on Generate Config: "GScott is analyzing your strategy..."

### Screen 2 (Review & Configure)
- Editable name + universe pill badge
- Universe Filters card showing screener sectors + industries as removable tag badges
- Claude Universe Refinement toggle switch + editable prompt textarea
- Risk & Sizing in 2x3 grid (all 6 fields editable inline: stop loss, take profit, risk/trade, max position, max positions, capital)
- Collapsible Strategy DNA preview
- Removed: ETF badges (dead UI), curated tickers preview

### Light mode (partial)
- Added `data-theme="light"` CSS variable overrides in `dashboard/src/index.css` for both `:root` raw vars and `@theme` Tailwind vars
- Added theme toggle button (☀/☾) in TopBar
- `useUIStore.theme` state with localStorage persistence
- Inline `<script>` in `index.html` sets `data-theme` on first paint to avoid flash
- KNOWN INCOMPLETE: Many MatrixGrid components have hardcoded hex colors (e.g., `#0a0a0b`, `rgba(255,255,255,0.04)`) that don't respond to CSS variable swap. Overview page works in light mode; portfolio detail views look mostly dark even in light mode.

### MatrixGrid status bar relocation
- Moved Waveform + MATRIX::v3.0 + clock from bottom status bar to right side of CONTROLS bar (next to portfolio filter chips) using `marginLeft: auto`

---

## Recently Completed (2026-04-02) — Pipeline Visibility Features

Implemented in 6 task subagent flow with two-stage review per task. All 8 tests passing.

1. **`ai_mode` flag** in every analysis result — `"claude" | "mechanical" | "mechanical_fallback"`. Tracked via module-level `_last_ai_mode` in `ai_allocator.py`, set in 3 paths (success, no-client fallback, exception fallback). Read by `_run_ai_driven_analysis` and added to return dict.

2. **Execution summary** in `execute_approved_actions` return — `{proposed: {buys, sells}, executed: {buys, sells}, dropped: [{ticker, reason}], ai_mode}`. All 6 silent-drop paths now track to `dropped_actions` list with specific reasons.

3. **Post-mortem trade history in Claude prompt** — `get_portfolio_trade_summary(portfolio_id, max_trades=20)` in `post_mortem.py` returns `{total_trades, win_rate_pct, avg_win_pct, avg_loss_pct, avg_hold_days, top_patterns, recent_streak}`. Injected into `_build_allocation_prompt` as `_trade_history_block`. Only shows when ≥5 trades exist.

4. **`data_completeness` (0-6)** in StockScore — each factor function (`score_price_momentum`, `score_earnings_growth`, `score_quality`, `score_volume`, `score_volatility`, `score_value_timing`) now returns `(score, has_real_data)` tuple. `score_stock` sums the booleans. Passed to Claude in candidate prompt as `data={n}/6`.

5. **Dashboard updates** — `dashboard/src/lib/types.ts` got `ai_mode` field on `AnalysisResult` + new `ExecutionSummary` interface. `ActionsTab.tsx` shows AI MODE/FALLBACK badge in summary bar. `MatrixGrid.tsx` shows critical/high warnings strip when active.

6. **Pipeline health endpoint** — `execute_approved_actions` writes `data/pipeline_status/{portfolio_id}.json` after each run. New `GET /api/system/pipeline-health` endpoint reads all status files, returns `{portfolios, anomalies}`. Anomalies detected: mechanical_fallback active, all-buys-dropped.

### Sell Validation Hardening (same session)
- `_validate_allocation` in `ai_allocator.py` now checks `held_tickers` and caps shares to `held_shares_map` for AI sells (prevents phantom sells from Claude hallucinations)
- `execute_approved_actions` filters phantom sells before saving transactions (defense in depth) with `[Guard] Blocked phantom sells` log

### Stop-Loss Architecture Change
- Changed from "Layer 1 auto-executes mechanical sells" to "Layer 1 flags at-risk positions; Claude makes ALL final sell decisions"
- `_build_allocation_prompt`: changed from "LAYER 1 MECHANICAL SELLS (executing regardless)" to "POSITIONS FLAGGED BY RISK ANALYSIS — you decide whether to sell"
- Mechanical fallback only when AI client unavailable

### Post-Mortem Per-Portfolio Fix
- `post_mortem.py:save_post_mortem` now accepts `portfolio_id` and writes to `data/portfolios/{id}/post_mortems.csv`
- Backfilled 202 historical records to correct portfolios via `buy_transaction_id` matching, dropped 159 from deleted portfolios
- `controls.py` sell/close-all paths now build PostMortem objects properly (was passing ticker string)
- `load_post_mortems` and `get_recent_post_mortems` accept `portfolio_id`

### Factor Scores Recording Fix
- `ai_allocator._convert_to_reviewed_actions` was hardcoding `factor_scores={}`. Now passes through `factor_scores_map` from scored candidates so future buys record real factor breakdowns. Existing historical data still has `{}`.

### PTEN Phantom Cash Bug Fix
- Found double-sell bug: both Layer 1 and Claude AI sold the same position simultaneously, crediting cash twice. Fixed by adding dedup filter in `_validate_allocation` (later superseded by stop-loss architecture change). Removed phantom $6,883.88 from MAX portfolio cash.

---

## Recently Completed (2026-04-02) — Screener-Based Universe Migration

Migrated all 25 non-`gov-infra` portfolios from broken `etf_holdings` (top-10-per-ETF) to `yfscreen`-based screener universe.

- All portfolios: `etf_holdings.enabled` → `false`, `screener` block added with appropriate `market_cap_min`, `region: us`
- 6 thematic portfolios get sector/industry filters + `ai_refinement` prompt:
  - `adjacent-supporters-of-ai` — Industrials/Utilities/Energy/Technology sectors, AI infra physical layer prompt
  - `ai-pickaxe-infrastructure` — Industrials/Utilities/Technology/Real Estate, AI infra picks & shovels prompt
  - `boomers` — Healthcare/Real Estate/Consumer Defensive, aging boomer profit prompt
  - `cash-cow-compounders` — Industrials/Financial Services/Consumer Defensive/Utilities, wide-moat cash generators prompt
  - `defense-tech` — Industrials/Technology, autonomous defense systems prompt
  - `tariff-moat-industrials` — Industrials/Basic Materials/Consumer Cyclical, domestic tariff beneficiary prompt
- `diversified-healthcare` — Healthcare sector filter, no ai_refinement
- All remaining portfolios — market cap + region only (broad/all-sector strategies)
- `scripts/migrate_to_screener.py` — migration script (kept for reference)
- 26 files committed: `feat: migrate all portfolios to screener-based universe`

---

## Recently Completed (2026-04-01) — Portfolio Isolation Fixes

### Cross-portfolio watchlist contamination removed
- `scripts/watchlist_manager.py` — removed "Step 5: Supplement with shared universe" block from `update_watchlist()`. Each portfolio's watchlist is now built exclusively from its own universe. `/api/convergent-signals` remains for cross-portfolio visibility.

### Portfolio-specific scoring weights active during discovery
- `scripts/stock_discovery.py` — `StockScorer(config=self.config)` now passed in `_score_all_universe()`. Each portfolio's learned factor weights (from `factor_learning.py`) now apply during discovery scoring, not just at buy-proposal time.

### Tests added (25 total)
- `test_update_watchlist_does_not_inject_cross_portfolio_candidates` — regression guard for isolation
- `test_score_all_uses_portfolio_config_weights` — regression guard for per-portfolio scoring

---

## Recently Completed (2026-04-01) — Score-First Watchlist Architecture

Replaced the 5-gate scan → 60-day decay watchlist with: score every ticker daily → delta-ranked rebuild.

### ScoreStore (new)
- `scripts/score_store.py` — append-only JSONL per portfolio (`data/portfolios/{id}/daily_scores.jsonl`). Records composite + 6 factor scores per ticker per day. Methods: `save_scores()`, `get_latest_scores()`, `get_all_deltas()`, `get_top_by_blended(n, delta_weight=0.3)`, `cleanup(keep_days=30)`.

### stock_discovery.py changes
- `_score_all_universe()` Phase 4 loop now collects `all_scores_for_store` (ALL scored tickers, not just candidates above threshold) and writes to ScoreStore after the loop.
- `run_all_scans()` — removed 500-ticker threshold. Score-all always runs for ALL universe sizes. The 5 scan gate types (momentum_breakouts, oversold_bounces, etc.) are bypassed entirely.

### watchlist_manager.py changes
- `WatchlistEntry` — added `score_delta: float = 0.0` field (backward compatible with old JSONL files).
- `update_watchlist()` rewritten as score-first daily rebuild: (1) remove poor performers → (2) run discovery (score-all) → (3) read ScoreStore top-N by blended rank → (4) rebuild: CORE always + top-N fill → (5) shared universe supplement → (6) sector backfill → (7) balance/enforce → (8) social enrichment. Removed: `mark_stale_tickers()`, `remove_stale_tickers()`, `_remove_zero_score_tickers()` — no more staleness decay.
- First-run safe: falls back to `discovered_stocks` directly if ScoreStore is empty.

### API change
- `api/routes/discovery.py` `get_watchlist()` — adds `score_delta` and `blended` (= score + 0.3*delta) to each candidate. Sorts by `blended` descending.

### Migration (one-time, run complete)
- `scripts/migrate_watchlists.py` (new) — extracted CORE tickers to `core_watchlist.jsonl`, cleared all `watchlist.jsonl` files.
- Result: microcap 41 CORE tickers preserved; 2,003 total entries cleared across 24 portfolios.

### E2E verification
- microcap scan post-migration: score-all mode triggered (338 tickers → 299 survivors → 221 candidates in 67s), ScoreStore saved 222 scores, watchlist rebuilt to 200 entries (41 CORE + 159 SCORE_ALL), `score_delta=0.0` (first run), `blended` fields present in API response.

---

## Recently Completed (2026-04-01) — Universe & Discovery Pipeline Rebuild

### Bug Fixes (post-rebuild, same session)
- `scripts/strategy_generator.py` — Anthropic timeout raised 60s → 300s; `max_tokens` raised 4096 → 8192. 150 tickers with rationale exceeded both limits, causing timeouts and truncated JSON.
- `scripts/stock_discovery.py` — `StockScorer()` takes no `portfolio_id` arg. `_score_all_universe()` was passing it, causing score-all to silently return 0 candidates for every new portfolio.

### Portfolio Genesis (AI-Curated Universe at Creation)
- `scripts/strategy_generator.py` — `suggest_config_for_dna()` now returns `curated_tickers` (50-150 tickers with sector + rationale). `max_tokens` 8192, timeout 300s.
- `scripts/portfolio_registry.py` — `_save_curated_universe()` saves AI-curated tickers to `data/portfolios/{id}/curated_universe.json` at creation time when `ai_config.curated_tickers` is provided.
- `scripts/universe_provider.py` — `_load_curated()` checks portfolio-level `curated_universe.json` first (replaces global curated file for AI-driven portfolios). Extracted `_ingest_curated_dict()` helper.
- `api/routes/portfolios.py` — `ai_config: dict | None` passes `curated_tickers` through to `create_portfolio()` automatically.

### Score-All Mode (Cold-Start Fix for Small Universes)
- `scripts/stock_discovery.py` — `_score_all_universe()` method added: when universe < 500 tickers, bypasses all 5 scan type gates and scores every ticker with the full 6-factor model. Applies `_passes_filters()` (sector/cap/fundamental), populates `market_cap_m` from info dict, logs per-ticker errors.
- Bypass check in `run_all_scans()`: `if len(self.scan_universe) < 500: return self._score_all_universe()`.
- Fixes: new portfolios with ETF-only universes (200-400 tickers) were getting 0-1 candidates because scan gates rejected everything.

### Shared Universe Cache
- `scripts/shared_universe.py` (new) — `SharedScanResult` dataclass + `SharedUniverse` class. Per-portfolio JSON files under `data/shared_scan_cache/` (gitignored). Atomic write (write-to-tmp + rename). Methods: `write_results`, `read_results`, `get_convergent_tickers`, `get_best_score`, `cleanup`.
- `scripts/stock_discovery.py` — `run_all_scans()` and `_score_all_universe()` write results to shared cache after each scan (non-fatal).
- `scripts/watchlist_manager.py` — `update_watchlist()` reads shared cache after local discovery, adds candidates from OTHER portfolios with score >= 35 that aren't already in watchlist. Counts toward `stats["added"]`.

### Cross-Portfolio Convergence API
- `api/routes/discovery.py` — new `GET /api/convergent-signals` endpoint (`min_portfolios: int = Query(default=2, ge=1)`). Returns tickers found independently by N+ portfolios, sorted by portfolio_count desc + best_score desc. NaN-safe via `serialize()`.
- `api/main.py` — registers new `global_router` for non-portfolio-scoped routes.

### Test Coverage
- `scripts/tests/test_strategy_generator.py` — 2 tests
- `scripts/tests/test_portfolio_genesis.py` — 2 tests
- `scripts/tests/test_genesis_integration.py` — 1 API-layer test (TestClient, POST /api/portfolios)
- `scripts/tests/test_score_all.py` — 3 tests
- `scripts/tests/test_shared_universe.py` — 4 tests
- Total: 12 tests, all passing.

---

## Recently Completed (~2026-03-30) — Intelligence Brief + Portfolio Rename + Bug Fixes

### Intelligence Brief (major feature)
- **`api/routes/intelligence.py`** (464 lines) — new route group registered under `/api/{portfolio_id}`. Endpoints: aggregate data (`/intelligence/data`), AI audit brief (`/intelligence/audit`, 10-min cache), portfolio chat (`/intelligence/chat`).
- **`dashboard/src/components/IntelligenceBrief/`** — 8-component modal (2,510 lines total):
  - `index.tsx` — main modal shell (854 lines)
  - `AuditChat.tsx` — AI audit + live chat (453 lines)
  - `FactorIntelligence.tsx` — factor weights, deltas, suggestions (387 lines)
  - `RiskPulse.tsx` — risk scoreboard + warnings (314 lines)
  - `TradeIntelligence.tsx` — trade stats, hold time, most-traded (215 lines)
  - `CompositionPanel.tsx` — sector breakdown, concentration (137 lines)
  - `DnaCard.tsx` — strategy DNA card (147 lines)
  - `HeroRow.tsx` — summary hero row
- TopBar button opens Intelligence Brief for any active portfolio.
- `strategy_health.py` bug fix: `StrategyHealthCalculator` was always loading the default portfolio (missing `portfolio_id` in 3 internal calls). Now correctly scoped per portfolio.
- `get_risk_scoreboard()` now takes `portfolio_id` param (used by intelligence route).

### Portfolio Rename
- `rename_portfolio(portfolio_id, new_name)` in `portfolio_registry.py`
- `PUT /api/portfolios/{portfolio_id}/rename` endpoint
- `CreatePortfolioModal.tsx` — name is now editable before confirming creation (previews slug ID live)

### MatrixGrid — HISTORY Tab
- New `history` tab in MatrixGrid secondary tabs (sky-blue color).
- Accepts `snapshots` + `startingCapital` props, renders equity history.
- Tab badge shows snapshot count.

### ActionsTab — Dedup Fix
- Actions deduplicated by `ticker:action_type` key — richest AI reasoning wins.
- Tab badge count now reflects deduplicated count.

### Universe Provider Fix
- If no core tickers exist after classification, extended tickers are promoted to core (up to `core_max`).
- Fixes ETF-only portfolios that were stuck on `rotating_3day` until 3 scans completed.

### API / Backend
- FD limit raised in `api/main.py` (`RLIMIT_NOFILE → min(4096, hard)`) — prevents "too many open files" during cold scans.
- CORS changed to `allow_origins=["*"]`, `allow_credentials=False` (dev convenience).
- `unified_analysis.py`: `pd.to_datetime(..., format="mixed")` — fixes parse warning on mixed-format date columns.
- `stock_discovery.py`: yfinance logger suppressed to `CRITICAL` — removes duplicate 401/429 noise in API output.

---

## Recently Completed (2026-03-29) — Dashboard UI + New Portfolios

### Dashboard Bug Fixes
- **React hooks violation (OverviewPage)** — `const sorted = useMemo(...)` was declared AFTER `if (isLoading) return`. Caused "Rendered more hooks than during the previous render" crash on every load. Fixed by moving `sorted` above the loading guard.
- **ConstellationMap hover flash** — `portIds` new array every render → `rebuildLayout` invalidated → `canvas.width` cleared canvas. Fixed with `useMemo` on `portIds`.
- **"Overview" ghost tooltip** — Native browser `title="Overview"` on logo button appearing mid-screen. Removed.
- **Matrix cell toggle-close** — Clicking a selected cell again now closes the bottom panel.

### Dashboard UI Improvements
- **GScottLogo** — "Terminal" font 38→62px. Viewbox widened.
- **PositionPulse wired in** — 36px kinetic strip renders in MatrixGrid. Glyphs show `perf%` not `day%` (zeros when market closed).
- **Large treemap cells** (≥150×110px) — show current price, value, shares@avgcost, full-width sparkline, held + SL distance.

### ETF Holdings — New ETFs Added to DEFAULT_ETFS
`VTI`, `IWC`, `PAVE`, `GRID`, `IFRA`, `IGF`, `SOXX`, `SMH`, `XME`, `ITA`, `RSPT`

**Root cause of empty universes on new portfolios**: ETFs specified in portfolio config but absent from DEFAULT_ETFS were silently ignored, leaving 28-ticker universes.

### New Portfolios
| ID | Capital | Strategy |
|----|---------|----------|
| `tariff-moat-industrials` | $100K | Domestic manufacturers with tariff moat |
| `pre-earnings-momentum` | $1M | Pre-earnings momentum, all caps |
| `ai-pickaxe-infrastructure` | $2M | AI infrastructure picks & shovels |

All three: `extended scan_frequency: daily`, `min_score_threshold: {BULL:35, SIDEWAYS:40, BEAR:50}`, `volume_anomalies: true`.

### Capital Adjustment
- `asymmetric-microcap-compounder` — $1,000 → $10,000 (positions were < $250 minimum, getting skipped at execute)

---

## Recently Completed (2026-03-27) — AI-Generated Sell Reasoning + Discovery/Exit Upgrade

- Layer 1 mechanical sells get AI-generated reasoning (not static labels)
- Fixed O(n×m) RSI bug in discovery scanner
- Fixed 52wk high using 3mo data instead of 1y
- Enabled `scan_volume_anomalies` by default
- New `scan_relative_volume_surge` (4x+ volume vs 30d baseline)
- Ported stagnation + liquidity drop exits to active pipeline
- New momentum fade exit (3 closes below 5d SMA)
- Regime weights removed from scoring — flat default_weights + flat threshold

---

## Previously Completed (2026-03-26)

- Cron automation (scan 6:30AM / execute 9:35AM / update 12PM+4:15PM / watchdog)
- Reentry Guard (`scripts/reentry_guard.py`)
- System Logs Page (`/logs` route)
- VCX same-run reentry veto + min_stop_loss_pct floor
- yf.download() 60s timeout
- Public.com cross-validation (>15% divergence → use yfinance)
- ETF holdings global cache (`data/etf_holdings_cache.json`)
- 5 new prompt context blocks sent to Claude at execute time

---

## Open Bugs / Known Issues

- `ALE`, `JBT` delisted — fail price fetch consistently (ignore)
- Stocktwits 403s broadly — social heat won't populate (DISABLE_SOCIAL workaround)
- ~~No tests for `_validate_allocation()` / `_parse_json()` in `ai_allocator.py`~~ ✅ closed 2026-05-19 (T1 added 36 tests)
- `tariff-moat-industrials` finding few candidates — tariff selloff killed momentum signals. Will populate when tape turns.
- `ai-pickaxe-infrastructure` — semis/AI infra crushed in selloff. Same situation.
- `pre-earnings-momentum` — no actual earnings-date awareness in scanner; relies on momentum building pre-earnings. Q1 earnings season starts mid-April.
- **`yfscreen` not installed** → bulk screener path dead; screener-only portfolios (e.g. `gov-infra`) currently scan **0 tickers**, and all fundamentals fall back to per-ticker `.info`. Fixed by Phase 2 P2.1 (install + consume bulk fundamentals). Until then, affected portfolios rely on cached screener results / curated + ETF-fallback universes.

---

## Active Portfolios (16)

| ID | Notes |
|----|-------|
| `microcap` | Small-cap momentum, ^RUT benchmark |
| `adjacent-supporters-of-ai` | AI infra, allcap, AI-driven |
| `boomers` | General momentum allcap |
| `max` | AI-driven allcap, rotating_3day |
| `defense-tech` | Defense tech, AI-driven |
| `cash-cow-compounders` | Cash-printing businesses |
| `asymmetric-catalyst-hunters` | <$300M mktcap violent re-ratings |
| `catalyst-momentum-scalper` | Intraday momentum on catalysts |
| `momentum-scalper` | Technical breakout scalper |
| `asymmetric-microcap-compounder` | $10K capital, max 2 positions |
| `vcx-ai-concentration` | min_stop_loss_pct=-0.35 |
| `microcap-momentum-compounder` | Focused microcap momentum |
| `yolo-degen-momentum` | 2 positions @ 50% each |
| `tariff-moat-industrials` | $100K, daily scan |
| `pre-earnings-momentum` | $1M, daily scan, allcap |
| `ai-pickaxe-infrastructure` | $2M, daily scan, allcap |

---

## Architecture Decisions

- **DISABLE_SOCIAL=true** — always set
- **Scan timing**: 6:30 AM ET
- **ETF holdings cache** global: `data/etf_holdings_cache.json`
- **Regime weights removed** — flat defaults only
- **yf.download() 60s timeout** — thread-based in `yf_session.py`
- **New portfolios** must use `extended scan_frequency: daily` (rotating_3day causes near-empty universes until 3 scans run)
- **ETF DEFAULT_ETFS** — any ETF in portfolio config must also be in DEFAULT_ETFS or holdings silently ignored
- Dashboard API on port 8001

---

## Key Constraints

- Python 3 only
- Paper mode — no real broker
- Never pass `session=` to yfinance
- `react-resizable-panels` v4: `Group`, `Panel`, `Separator`
- Build check: `npx tsc --noEmit 2>&1 | grep -v 'CreatePortfolioModal\|OverviewPage\|PortfolioSettingsModal\|TopBar'`

---

## Pending Features (backlog)

1. Post-trade review — user requested, not yet designed
2. Earnings date awareness — pre-earnings-momentum has no explicit earnings-date filter in scanner
