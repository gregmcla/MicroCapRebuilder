# MicroCapRebuilder — Project State

> **Snapshot, not a log.** This file describes the system as it is *now*.
> Read it at the start of every session; update it at the end.
> Everything before 2026-07-26 lives in `docs/state_archive/` — see §9.
>
> **Last verified:** 2026-07-26 (Sunday; last trading session 2026-07-24).

---

## 1. Fleet

**verified_at 2026-07-27.** Volatile — roster, model and gate config change per
session. Re-derive from `portfolio_registry.list_portfolios()` + each desk's
`config.json` at the start of every session; never trust the table below on sight.

**7 ACTIVE** (in rotation, counted in fleet aggregates), all `mode: live`, all `ai_driven`:

| desk | positions | model | candidate_gates | enforce_max_positions |
|---|---|---|---|---|
| `max` | 10 | opus-5 | `composite_min: 60`, `min_survivors: 10` | — |
| `max2` | 17 | opus-5 | none | — |
| `asymmetric-catalyst-hunters` | 8 | opus-5 | none | — |
| `unloved-microcap-cash-cows` | 15 | opus-5 | none | — |
| `quiet-strength` | 9 | opus-5 | none | true |
| `consensus-lag` | 6 | opus-5 | none | true |
| `maxfork` | 9 | opus-5 | none | true |

**No paused or retired desks remain registered.** `max-b`, `gov-infra`, and
`manualbuy` were deleted on 2026-07-27 with explicit approval. Their dated backup
copies and historical documentation remain available for recovery and audit.

- **`maxfork` was promoted** incubating → active (`eee906f0`) and now counts in
  fleet aggregates. It is no longer 409-gated and no longer shadow money.
- `max` and `max2` are a DNA pair that diverged 2026-07-10; treat them as one
  strategy in any consensus or aggregate reasoning.

## 2. Operating Mode

- Each desk has one canonical simulated ledger (`positions.csv`,
  `transactions.csv`, `daily_snapshots.csv`). The retired paper/live toggle,
  suffixed paper ledgers, and config mode fields were removed 2026-07-29.
- Lifecycle lives only in `data/portfolios.json`. On the canonical
  analyze/approve path, active desks analyze, execute, and aggregate;
  incubating desks analyze but cannot execute or aggregate; paused/retired
  desks are out of rotation and cannot execute. The unused legacy manual
  Buy/Sell/Close-All controls remain a deferred operator-only exception.
- **Analyze and execute are MANUAL**, initiated through the dashboard or the `mcr`
  CLI. `analyze.sh` is disabled and absent from crontab; `execute.sh` stays disabled
  deliberately. Approval happens via dashboard/CLI cherry-pick (`analysis_service`,
  `selected_tickers`), **not** Telegram.
- **No broker order path.** The recorded price *is* the simulated fill;
  slippage stays gated off. Public.com is a *quote cross-check* only, not an
  execution venue — see §6 for its unverified status.
- All active desks run the `ai_driven` path: `mcr analyze` → `analysis_service` →
  `run_unified_analysis` → early `return _run_ai_driven_analysis(...)` → approve →
  `execute_approved_actions()`. Mechanical Layers 2–4 are dead code on every live
  desk, which is why ~50 config keys read as declared-but-unenforced.
- **Capital preservation is DISABLED on every active desk** (`enabled: false`,
  Greg's call). Stops plus PM judgement do the risk work. One config key re-arms it.

## 3. Schedule

**verified_at 2026-07-26** against the installed crontab. Stable between sessions,
but re-check with `crontab -l` after any cron edit — a line added or dropped here is
invisible until something stops running. Weekdays only; no analyze, no execute:

```
30 6  * * 1-5  cron/scan.sh          # pre-market watchlist refresh
35 9  * * 1-5  cron/scan.sh
32 9  * * 1-5  cron/update.sh        # market-open book update
0  12 * * 1-5  cron/update.sh
15 16 * * 1-5  cron/update.sh        # prices + daily_snapshots row + shadow_bench
0  17 * * 1-5  cron/ingest.sh        # nightly single-writer bar-store ingest
*/15 * * * *   cron/api_watchdog.sh
0  0  * * 0    log rotation (find -mtime +30 -delete)
```

**Do not pause cron.** It runs no analyze and no execute — it is the data layer the
manual workflow depends on. Pausing freezes the equity curve and benchmark series,
staleness-locks the watchlists (forcing a slow inline self-heal scan on every manual
analyze), and stops the heartbeat.

## 4. Health

**verified_at 2026-07-26.** Highly volatile — every figure below expires the moment
code or books change. Re-run both checks rather than quoting these numbers.

**`scripts/verify_system.py` — 10 desks × 4 checks: 39 ok, 1 FAIL.**
This is the standing "is it working" check; it is read-only, run it any time.

- The single failure is `max2 / operative_stop_persisted` — detailed in §6.
- `maxfork`'s historic `ledger_reconciles FAIL` (the 0-trade false positive) is
  **gone** — it now has trades and reconciles.
- API is up and answering on **port 8001** (`{"status":"ok"}`), bound to 127.0.0.1.
  Never bind 0.0.0.0: portfolio state-changing routes are unauthenticated.

**Test suite — 868 passed, 0 failed (2026-07-26).** Two caveats that matter more than
the count:

- **That run is what exposed the test-isolation leak in §6.** It wrote a synthetic
  `true/` tree into the repo root. A green suite did not mean a clean suite.
- **The suite was NOT re-run after the `true/` cleanup.** So 868/0 describes the run
  that produced the mess, not the tree as it stands now. Re-run before relying on it.

## 5. Scan Freshness & Data Store

**verified_at 2026-07-26** (last trading session 2026-07-24). The most perishable
section in this file — coverage and verdicts change on every scan, and the store ages
daily. Re-read `.scan_health.json` and `market_store.staleness()` before acting on any
of it; `age_sessions > 1` means the ingest cron has missed a run.

**Local Parquet bar store is live and healthy.** `data/market_store/`, 45 MB,
**5,854 tickers**, last session **2026-07-24**, `age_sessions: 0` — current as of the
last trading day. The 17:00 ingest cron is installed and keeping up.

Per-desk scan health (`.scan_health.json`), last run:

| desk | last scan | bars coverage | verdict |
|---|---|---|---|
| `max2` | 07-26 16:37 | 96.1% | healthy |
| `max` | 07-26 15:48 | 96.1% | healthy |
| `asymmetric-catalyst-hunters` | 07-24 15:06 | 98.0% | healthy |
| `maxfork` | 07-24 15:10 | 95.5% | healthy |
| `consensus-lag` | 07-24 09:42 | 95.5% | degraded — *board swung 42% (106→150)* |
| `unloved-microcap-cash-cows` | 07-24 09:38 | 92.6% | degraded — *board swung 60% (88→141)* |
| `quiet-strength` | 07-24 09:40 | 91.0% | degraded — *universe 89 < 150* |

**Read the three "degraded" verdicts correctly — none is a coverage failure.**
Coverage is 91–98% fleet-wide. Two are G3 board-delta trips where the board grew
(the gate is symmetric and fires on upward swings too), and quiet-strength trips the
known `min_healthy_universe: 150` default that mis-flags genuinely small desks.
No desk is data-starved. These are gate-calibration artifacts, tracked in §6.

**Store contract (load-bearing):** the store is a read-only cache for the SCAN and
must never serve the live/execute path. `risk_layer`, `market_regime`,
`execute_approved_actions`, benchmark refresh and `macro_context` all call
`cached_download` WITHOUT `allow_store` and must keep doing so. The scan reads the
store via `StockDiscovery._load_universe_from_store()` — a separate seam, deliberately
not threaded through `cached_download`. Kill switch: `MCR_STORE_READTHROUGH=0`.

## 6. Unresolved Issues

Open, unfixed, and not to be treated as done.

1. **`max2` — 4 of 17 positions carry no operative stop.** `verify_system.py`'s
   `operative_stop_persisted` FAILS for max2 only. `TDY`, `SNA`, `ACT`, `TEL` — all
   four with `entry_date: 2026-07-26` — have **`effective_stop` AND
   `effective_stop_type` both NaN**, while the other 13 max2 positions and all 57
   positions across the other six desks are fully populated. Each of the four does
   carry a `stop_loss` (610.00 / 378.00 / 43.50 / 189.00), so a stop value exists;
   what is missing is the *operative* stop — the one the system reports as firing.
   Not diagnosed. Do not assume it self-heals on the next weekday `update.sh`;
   confirm it.
2. **Test-isolation leak — four tests patch `os.environ.get` process-wide.** Found by
   the 2026-07-26 suite run (§4). These four sites:

   - `scripts/tests/test_score_first_watchlist.py:119`
   - `scripts/tests/test_phase0_truth.py:281`, `:315`, `:374`

   each do `patch("os.environ.get", return_value="true")` to stub one flag
   (`DISABLE_SOCIAL`). Because the patch is on `os.environ.get` itself and not scoped
   to a key, **every** environment lookup inside the `with` block returns `"true"` —
   including `MCR_DATA_DIR`. The data dir therefore resolves to the relative
   `Path("true")`, and the run writes a synthetic `true/portfolios/...` tree into the
   repo root instead of tmp. The autouse `MCR_DATA_DIR` isolation in
   `tests/conftest.py` / `scripts/tests/conftest.py` cannot help: the patch overrides
   the *getter*, so the correct env value is set and then never read.

   **The generated `true/` directory has been moved to Trash** and is absent from the
   working tree. No real `data/` file was touched — the leak creates a parallel tree
   rather than overwriting the live one.

   **Remediation direction (not applied — test code deliberately untouched):** patch
   the specific key, not the function — e.g. `monkeypatch.setenv("DISABLE_SOCIAL",
   "true")`, or a `side_effect` that defers to the real `os.environ.get` for every key
   but the one under test. **Do not** simply re-point the patch at a tmp path; that
   hides the same class of bug.

   **The wider gap is unchanged:** `portfolio_registry.REGISTRY_FILE` is still a
   hardcoded, non-`MCR_DATA_DIR`-aware module constant, and **there is still no
   session-scoped guard that fails a run on any repo-root or `data/` delta.** Nothing
   detects a *new* unpatched seam — which is how an incompletely-isolated run
   destroyed the real 30 MB `stock_info_cache.pkl` during Phase 3.10, and how this
   leak survived unnoticed. Fix the four process-wide patch sites directly. Add a
   session-scoped repo-root/data delta guard as defense-in-depth to detect future
   isolation leaks; the guard detects damage but does not prevent or repair it.
   Before testing anything touching `StockDiscovery`'s disk `.info`
   cache or `ScoreStore`, read `tests/integration/test_store_scan.py`'s
   `_isolate_store` fixture; setting `MCR_DATA_DIR` alone is not enough.
3. **Broker/quote connectivity is UNVERIFIED.** `PUBLIC_API_KEY` is present in `.env`
   and `scripts/public_quotes.py` exists, but **no live call was made this session**
   and reachability is not confirmed. Two reasons not to infer it: the market is
   closed (Sunday), and Public.com is known to serve weeks-old quotes on closed
   markets — a successful response would not prove usable data. Treat as unknown
   until checked during market hours.
4. **`benchmark_value` history is repaired but the metric is still fragile.** The
   corruption (position prices written into the benchmark column) was fixed and
   0 corrupt cells remained at repair time. `/api/portfolios/overview` still exposes
   no benchmark fields at all — the comparison lives only in chart/digest/dashboard.
5. **Factor efficacy is 3 days stale and recomputes on demand only.** Cached reports
   are all from 2026-07-23; nothing runs them nightly. Since a verdict can *disarm a
   live gate*, staleness matters — fail-open is to ARMED, so a stale report never
   silently disarms, but it can leave a gate armed on a factor that has recovered.
6. **Scan-health gate calibration.** `min_healthy_universe: 150` mis-flags small
   desks (quiet-strength, universe 89); the G3 board-delta gate fires on upward
   swings. Both produce degraded verdicts on healthy scans (§5) — noise that trains
   the operator to ignore the signal.
7. **`_STORE_MIN_BARS = 40` in `yf_session.py` is period-agnostic** — a 2y request
   short-circuits to the store on 40 rows, far short of the ~504 a 2y window implies.
   Harmless for today's 3mo/6mo callers; a trap for whoever wires a long-window
   consumer through the read-through.
8. **`ingest_daily.ingest()` has no batch checkpointing** (unlike `backfill_store.py`).
   The nightly incremental run is light; a cold re-run would not be.
9. **Carry-forward backlog — UNVERIFIED historical carry-forward.** Sector-cap
   enforcement, legacy entry-score backfill, dep bumps, deadman switch, Jensen alpha,
   corporate-action handling, dead-code removal. These were copied forward from older
   session notes and **none has been re-checked against the current codebase.** Some
   may already be done, obsolete, or wrong. **Verify an item before promoting it to
   an active task** — do not schedule work off this list as written. Detail in §9.

## 7. Decisions

Settled calls. Do not relitigate without new evidence.

- **Desks are separate entities.** Aggregate *reporting* across them, yes;
  cross-desk *decision coupling*, no. The same ticker in three books is confirmation,
  not a concentration error.
- **MAX's DNA is protected.** It is the one proven edge; its adaptive hold time is a
  feature. Never propose changing its DNA or config unprompted.
- **Momentum gating stays off (compressed rationale).** Momentum inverted fleet-wide
  the week of 2026-06-22. A `price_momentum ≥ 70` gate added to max on 2026-07-10
  hard-wired the desk into the failing factor and cut gate survivors from 32–40% of
  the board to 5.6–12.8% — the "afraid to buy" was mechanical, not judgement. The
  gate was replaced with a selection-neutral `composite_min: 60`, which preserves the
  anti-chaff purpose without betting on a factor. The learner had already adapted;
  gates filter on raw factor scores *before* composite ranking, so it could not route
  around them. Re-arming is now safe to try (the auto-suspend machinery exists) but
  is deliberately not done. **Full analysis is in the archive — do not re-derive it.**
  Current cached verdicts (2026-07-23): momentum INVERTED on max / ACH / unloved,
  NEUTRAL on max2; volatility (calmness) PREDICTIVE on every desk with data.
- **Capital preservation stays disabled.** A drawdown trigger fights a trend-follower
  exactly when its edge requires trading through the drawdown.
- **Cron stays on** (§3). **`execute.sh` stays disabled.**
- **Prompt blocks state facts and stop.** They never argue for a direction — the last
  block that did was visibly obeyed on the next run. Operator vetoes are reported to
  the model as facts, not as standing prohibitions.
- **New behaviour is opt-in per desk.** Existing portfolios keep old behaviour; new
  ones get the flag at creation.

## 8. In-Flight Work

- **Nothing is mid-implementation.** The working tree carries three uncommitted
  files, all of them *live state*, not work-in-progress:
  `data/portfolios/max/config.json` (Bayesian learner's current weights),
  `data/portfolios/max/journal.md` and `data/portfolios/max2/journal.md` (the PMs'
  own entries). **Do not discard these to get a clean tree** — that reverts live
  state and gives desks amnesia in every future prompt.
- **Watch item:** whether MAX re-derives the retired "no buys until the S&P reclaims
  its 50-day" rule on its next journal rewrite. Tested against 680 fleet closed
  trades, buys below the 50-day had an identical 42% win rate and +2.3% average — the
  rule was over-fit. If it comes back, the re-seed is structural (observations or
  prompt), not the journal — chase it there.
- **Next candidates, none started:** wire efficacy into nightly cron; resolve the
  frozen positions on the two retired desks; scan-health gate recalibration.

## 9. Archive History & Maintenance Rules

**Archive.** The complete prior `PROJECT_STATE.md` — every dated session entry from
2026-03-26 through 2026-07-24, including the full momentum-inversion analysis, the
Phase 0–3 scan-remediation program, all audit write-ups and every incident report —
is preserved byte-for-byte at:

```
docs/state_archive/2026-07-26-PROJECT_STATE-full-history.md
```

`sha256 51c57825b7aa32db5dbe0b8dfe2c500ac38c105e683d990645aae33fb72eed18`
(147,431 bytes; verified identical to the source by SHA-256 and `cmp` before this
file was rewritten). **It is the authority for anything historical.** Nothing was
summarized away — if this snapshot is thin on a topic, the archive has it in full.

**Other history sources:**
- `.superpowers/sdd/progress.md` — **stale history only** (last written 2026-07-23).
  Do not treat it as a live task list or a statement of current state.
- `SYSTEM_AUDIT_FULL_2026_07_22.md`, `AUDIT_2026_07_22.md`,
  `REMEDIATION_PLAN_2026_07_22.md`, `docs/superpowers/plans/` — point-in-time
  documents. Read them for reasoning, never for current state.

**Maintenance rules for this file:**
1. **This is a snapshot.** Update sections in place; do not append dated session
   entries. That habit is what grew the last one to 147 KB.
2. **Hard ceiling 20 KB, target ~15 KB.** If it exceeds that, archive and rewrite
   rather than trim ad hoc.
3. **Derive, never recall.** Roster, test counts, coverage, gate config and health
   come from `portfolio_registry`, the configs, and a run you just did — not from
   what this file said last time. Every stale number here has been wrong before.
4. **When a session produces durable analysis** (an audit, an incident write-up, a
   measured finding), put the full text in `docs/state_archive/` or a plan doc and
   leave one compressed paragraph here.
5. **Corrections replace, they do not accumulate.** If something in this file turns
   out to be wrong, fix the sentence — don't add a "CORRECTED:" note beneath it.
6. **Unresolved means unresolved.** Do not move an item out of §6 because a fix was
   proposed, only because it was verified.
