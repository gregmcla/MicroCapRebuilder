# System Remediation Plan — MicroCapRebuilder

> **For agentic workers:** Use `superpowers:subagent-driven-development` (fresh subagent per task, review between) or `superpowers:executing-plans` to implement task-by-task. Steps use `- [ ]` checkboxes. Every task ends with a verification that PROVES that step of that process works — that is the acceptance criterion, not "code compiles."

**Goal:** Fix every finding in `SYSTEM_AUDIT_FULL_2026_07_22.md` and `AUDIT_2026_07_22.md`, and leave behind a per-process verification harness so "is the system working at this step?" is answerable by running a command, not by reading code.

**Architecture:** Remediation is organized by *process/pipeline stage*, not by severity. Each phase makes one stage provably correct and ends with a **VERIFICATION GATE** — a script or test that exercises that stage against the live books read-only and asserts correctness. The gates accumulate into `scripts/verify_system.py`, a single command that checks every stage.

**Owner workflow this is optimized for:** Greg runs `mcr analyze` manually and executes trades manually on his computer (not via cron, not via Telegram, ~99.9% of the time). Therefore the ordering front-loads the **manual decision-and-execute path**: the numbers on screen, the prompt the AI reasons over, the books written when he executes. Cron-only failures are fixed too (they corrupt the watchlist his manual analyze consumes and the backups his ungit-tracked books depend on), but they are not the top of the list.

**Tech Stack:** Python 3.12 (`.venv/bin/python`), FastAPI (port 8001), React/Vite/TS dashboard, pytest (`.venv/bin/python -m pytest`), pandas, yfinance/curl_cffi, Public.com SDK, python-telegram-bot.

## Global Constraints

- **python3 is `.venv/bin/python`** — deps are in the venv, never system python3.
- **Never** `git stash` / `reset --hard` / `checkout` a different ref — including inside debug one-liners. Use `git show HEAD:<path>` / `git diff` for pre-existing checks.
- **`data/portfolios/{id}/*.csv|*.jsonl` are gitignored with NO version history.** Back up before any task that writes them. Copy aside before editing runtime data; `git show` only recovers `config.json`.
- **Every write to positions/transactions/daily_snapshots stays inside `_atomic_state_writes(portfolio_id)`**, inside `portfolio_lock`. Never add a write to those files outside the `with` block.
- **Save transactions BEFORE mutating positions.**
- Column names come from `schema.py`; strategy params from `data/portfolios/{id}/config.json`; `except Exception as e:` never bare `except:`; TypeScript for all dashboard code; OHLCV via `yf_session.cached_download`, never `yf.download`.
- **Opt-in for behavior changes:** anything that changes what the system *does* (vs. what it shows/records) is gated behind a per-portfolio config flag, default on for new portfolios, off for existing — unless it's a pure correctness invariant (a phantom breach is never correct; a fill at a non-traded price is never correct).
- **After each phase, run the full suite** (`.venv/bin/python -m pytest tests/ scripts/tests/`) — currently 563 green — plus that phase's new verification gate. A phase is done when both pass.
- **Restart uvicorn after any backend change** (`.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8001` — note 127.0.0.1, see Phase 9). Never ask the user to restart.

---

## Phase 0 — Safety rails + the verification harness skeleton

**Process protected:** the remediation itself, and the ability to answer "does stage X work?"

### Task 0.1: Snapshot all books before any write-touching work
- [ ] Run `mcr backup` (or copy `data/portfolios/` → `data/backups/pre_remediation_2026_07_22/`). Confirm every active desk has a fresh dir.
- [ ] **Verify:** `ls data/backups/ | head` shows today's snapshot; each desk dir contains positions.csv + transactions.csv + daily_snapshots.csv non-empty.

### Task 0.2: Create the verification-harness skeleton
- [ ] Create `scripts/verify_system.py` with a `Check` registry: each phase appends a `def check_<name>(portfolio_id) -> (ok: bool, detail: str)`. `main()` runs all registered checks over all 8 desks and prints a pass/fail matrix, exit 1 on any fail. It is **read-only** (never calls a state-writing function; uses `load_portfolio_state(fetch_prices=...)` and pure recompute).
- [ ] Seed it with one check that wraps the existing `verify_ledger.py` (positions == derived-from-ledger) for all 8 desks.
- [ ] **Verify:** `.venv/bin/python scripts/verify_system.py` prints 8 green ledger rows, exit 0.
- [ ] **Commit:** `chore(verify): system verification harness skeleton + ledger check`

---

## Phase 1 — The books & data foundation (everything trusts this layer)

**Process protected:** price ingestion → book state → the stale-price alarm. If this layer lies, every downstream stage inherits it.

### Task 1.1: `fetch_prices_batch` must report every unpriced ticker as a failure (audit 0.2 / E1)
Root of a three-way cascade: on a total fetch failure the `failures` list comes back empty, so callers read "all fetched fine," the stale tracker clears on the cycle data goes dark, and the Layer-1 stop check falls back to stale price.
- [ ] **Failing test** `scripts/tests/test_fetch_failures.py`: mock `cached_download`/`yf.download` to raise on a batch and to return an empty frame; assert `failures == set(all_requested_tickers)` (or list containing all), `prices == {}`.
- [ ] Run it — FAIL (current code returns `failures == []`).
- [ ] Fix `portfolio_state.py:485`+ (`fetch_prices_batch`): initialize `failures` to the full requested set and *remove* a ticker only when it is successfully priced (currently it appends only inside `if not df.empty`). Timeout/empty-frame/exception paths now leave the ticker in `failures`.
- [ ] Run test — PASS. Run the 7 call sites' tests; confirm no caller breaks on a fuller `failures` list.
- [ ] Grep the load/stale/risk path (`portfolio_state.py:272`, `risk_layer.py:446`) and switch any "trust the failures list" logic to the correct idiom already used in `controls.py:221`: `if ticker in failures or ticker not in prices`.
- [ ] **Verify (harness check `price_failures_honest`):** with network mocked to total failure, `load_portfolio_state` leaves the stale tracker unchanged (does NOT clear it). Add `scripts/tests/test_stale_not_reset_on_outage.py` reproducing E1a: 3 days of failures build a tracker, one total-batch failure must not empty it.
- [ ] **Commit:** `fix(prices): report all unpriced tickers as failures — closes stale-reset + stale-stop cascade`

### Task 1.2: Layer-1 stop check must not test against a stale fallback price (audit E1b)
- [ ] **Failing test** in `scripts/tests/test_risk_layer_stale_guard.py`: a position whose live price is missing (in `failures`, not in `price_cache`) must NOT be evaluated as "not breached" using the stale CSV price — assert it is skipped/flagged as no-data, not silently passed.
- [ ] Fix `risk_layer.py:446` (`current_price = state.price_cache.get(ticker, pos["current_price"])`): when the ticker is a known failure, do not fall back to the CSV price for the breach test; emit a "no live price" note instead.
- [ ] **Verify:** test passes; harness check `stop_eval_needs_live_price`.
- [ ] **Commit:** `fix(risk): don't evaluate a stop against a stale fallback price`

### Task 1.3: Stop misclassifying fd-exhaustion as cache corruption (audit 0.3)
Self-amplifying: `OSError(Errno 24)` → "corrupt, removing" → deletes valid bars → more re-downloads → more fds.
- [ ] **Failing test** `scripts/tests/test_cache_no_evict_on_oserror.py`: patch `open` on a cache file to raise `OSError(24, "Too many open files")`; assert the cache file is NOT unlinked and the error propagates/logs-as-transient.
- [ ] Fix `yf_session.py:143-147`: catch `OSError` (fd/IO transient) separately from unpickling/content errors — do NOT `unlink` on `OSError`; only evict on actual corruption (unpickle failure, content mismatch).
- [ ] **Verify:** test passes.
- [ ] **Commit:** `fix(cache): OSError is not corruption — stop deleting valid bars on fd exhaustion`

### Task 1.4: Raise the fd soft limit for cron + scan processes (audit 0.3, ops F2)
- [ ] In `scripts/logging_setup.py` (imported everywhere) or a new `scripts/runtime_limits.py` imported at scan entry, call `resource.setrlimit(RLIMIT_NOFILE, (min(hard, 8192), hard))` guarded by try/except (log if it can't raise).
- [ ] Add the same to `cron/scan.sh` / `cron/update.sh` via `ulimit -n 8192` after venv activation.
- [ ] **Verify:** `.venv/bin/python -c "import scripts.runtime_limits, resource; print(resource.getrlimit(resource.RLIMIT_NOFILE))"` shows the raised soft limit.
- [ ] **Commit:** `fix(ops): raise fd soft limit so cron scans don't hit Errno 24`

### Task 1.5: Backup starvation — active desks must always have a fresh backup (audit 0.6)
`ensure_daily_backup` measures freshness across *all* desks, so one desk executing resets the clock.
- [ ] **Failing test** `scripts/tests/test_backup_per_desk.py`: given desk A backed up today and desk B last backed up 2 days ago, `ensure_daily_backup()` must produce a fresh backup for B.
- [ ] Fix `backup_books.py:87-102`: compute freshness **per portfolio** (newest backup dir *for that pid*), not the global max across all desks.
- [ ] Add `observations.json` to `BOOK_FILES` (audit 3.1 — currently excluded, gitignored, unrecoverable).
- [ ] **Verify:** harness check `backup_fresh_all_active` — every active desk has a backup dir dated today; run it, then confirm max2 & quiet-strength are current.
- [ ] **Commit:** `fix(backup): per-desk freshness + include observations.json`

### Task 1.6: `market_status()` fail-open in `_fetch_current_prices` (audit E8)
- [ ] Fix `portfolio_state.py:113-120`: if `market_status()` raises, default to `use_public=False` (fail *closed* — skip Public on unknown status), matching the documented stale-quote defense.
- [ ] **Verify:** unit test patches `market_status` to raise; assert Public.com is not used.
- [ ] **Commit:** `fix(prices): fail closed on market_status error`

**PHASE 1 GATE:** `.venv/bin/python scripts/verify_system.py` shows green for: ledger reconciles (8), price-failures honest, stale-tracker survives outage, no-evict-on-OSError, backups fresh per active desk. Full suite green.

---

## Phase 2 — The operative stop as single source of truth (what you see and act on)

**Process protected:** every stop number the AI reasons over, the API serves, and you look at on your chart before manually executing. Today the fixed stop (loosest of four) is shown while the regime/trailing stop fires. Model side was fixed in `b4eb60b5`; the human side and the API were not.

### Task 2.1: Persist the operative stop on every RiskLayer run (audit follow-up)
- [ ] Add `effective_stop` + `effective_stop_type` columns to `positions.csv` and `schema.POSITION_COLUMNS` (verify against the real 18-column file first — `POSITION_COLUMNS` is currently 14, see Phase 12).
- [ ] Write them wherever RiskLayer runs (every analyze; the 9:32 book update), inside the atomic block, through `portfolio_state`. **Write-guard:** never write when RiskLayer produced nothing for that ticker (has_value guard) — a throttled run must leave the prior value intact.
- [ ] Single accessor `portfolio_state.operative_stop(ticker) -> (price, type, is_fallback)` falling back to fixed stop only when no effective stop was ever computed, and saying so.
- [ ] **Failing test:** load a desk, assert every held position carries an effective stop matching a live `RiskLayer.calculate_dynamic_stops` call; assert a no-data run does not null an existing value.
- [ ] **Verify:** harness check `operative_stop_persisted`.
- [ ] **Commit:** `feat(risk): persist operative stop (recommended_stop) to positions`

### Task 2.2: API serves the operative stop (audit 0.7 / display F2)
- [ ] Add `effective_stop`, `effective_stop_type`, `stop_distance_pct` to the positions payload in `api/routes/state.py` and `portfolios.py`. **Keep** `stop_loss` in the response (do not silently repurpose the key).
- [ ] **Verify:** `curl -s localhost:8001/api/max/state | jq '.positions[0]'` shows the new fields; harness check `api_serves_operative_stop`.
- [ ] **Commit:** `feat(api): expose operative stop + distance on positions`

### Task 2.3: Dashboard renders the operative stop everywhere (audit 0.7 / display F2)
- [ ] Point all six UI call sites at the operative stop, disclosing the looser fixed stop rather than swapping silently: `CandlestickChart.tsx:115` (the red Stop price line), `MatrixGrid/BottomPanel.tsx:263-269`, `DetailCard.tsx:295-303`, `PositionPulse.tsx:105-107`, `MatrixGrid.tsx:644`, `constants.ts:114`.
- [ ] Update `lib/types.ts` Position type.
- [ ] **Verify:** tsc-diff + eslint + vite build + dev-server transform, then load in browser and confirm AAT (unloved) shows the operative stop (~$24.45) with the fixed stop noted, not "+48% cushion."
- [ ] **Commit:** `fix(dashboard): show the stop that actually fires`

### Task 2.4: Telegram approval shows the operative stop on every line (audit 1.14)
- [ ] In `telegram_notifier.py` proposal builder, add operative stop + distance to BUY and SELL lines.
- [ ] **Verify:** render from a real `.last_analysis.json` (read-only, no send); assert stop present per line.
- [ ] **Commit:** `fix(telegram): show operative stop on proposal lines`

### Task 2.5: `_positions_near_stop` uses the operative stop (audit 1.12 / display F3)
- [ ] Fix `api/routes/intelligence.py:108-120`, `risk_scoreboard.py:374`, `early_warning.py:322` to read the operative stop, not `row["stop_loss"]`.
- [ ] **Verify:** `curl -s localhost:8001/api/unloved-microcap-cash-cows/intelligence-brief | jq .positions_near_stop` is non-empty (AAT, RIGL, etc.); harness check `near_stop_uses_operative`.
- [ ] **Commit:** `fix(intel): near-stop warning uses the operative stop`

**PHASE 2 GATE:** harness shows operative stop persisted, served, and rendered; the 22 through-stop positions now surface in `positions_near_stop` and on the chart. Full suite green.

---

## Phase 3 — Execution & the money-write path (when you hit execute)

**Process protected:** the price the system books when *you* manually execute, and the guards on that write.

### Task 3.1: Market-status gate on `execute_approved_actions` (audit 0.1)
Correctness invariant, not opt-in: a fill at a non-traded price is never correct.
- [ ] **Failing test** in `tests/integration/test_execute_market_gate.py`: patch `market_status()` → `"CLOSED"`/`"WEEKEND"`; assert `execute_approved_actions` defers/blocks the fill (records nothing, alerts) rather than booking a quote.
- [ ] Add the gate at `unified_analysis.py:1446` (before the Public/yfinance fetch): if `market_status() != "OPEN"`, block execution with a clear message and Telegram alert; require an explicit `--allow-closed` override flag for the rare intentional case.
- [ ] **Verify:** test passes; harness check `execute_market_gate`.
- [ ] **Commit:** `fix(execute): no fills when no US session is open`

### Task 3.2: Tighten cross-source tolerance + reject lone Public quotes (audit 0.1 / exec 2)
- [ ] Lower `CROSS_SOURCE_TOLERANCE` (`unified_analysis.py:1454`) to a value below the observed error band (e.g. 0.02) and, on a lone Public.com quote with no yfinance cross-check, **reject** rather than accept (match `portfolio_state.py:141-147`).
- [ ] Apply the prev-close sanity band even when yfinance is absent (currently skipped when `prev_closes` empty).
- [ ] **Verify:** replay the APPF payload (Public $175 vs yf $167.84) → yfinance chosen or action blocked; test in `test_execute_market_gate.py`.
- [ ] **Commit:** `fix(execute): tighter cross-source band, reject uncrossed Public quotes`

### Task 3.3: Record decision-time price + guard decision-vs-execution drift (audit exec 3 / F3)
- [ ] Add `decision_price` to `TRANSACTION_COLUMNS` (`schema.py`); write it at execute from the AI's decision price.
- [ ] Add a staleness guard (config-gated `guard_decision_drift`, default on new desks): if execute-time price differs from decision-time by > `decision_drift_pct` (default 2%), hold the action for re-review instead of rescaling silently. Distinct from the 5%/now-2% source-disagreement band.
- [ ] **Failing test:** decision $167.84, execute $175 → held; decision $167.84, execute $168 → fills.
- [ ] **Verify:** harness check `decision_price_recorded` (new BUYs carry it).
- [ ] **Commit:** `feat(execute): record decision price + drift guard`

### Task 3.4: Phantom-breach guard must not fail open on a missing stop (audit E9)
- [ ] Fix `ai_allocator.py:1358-1364`: when a sell's rationale claims a stop breach but the position has no stored/operative stop (coerces to 0), do NOT skip the guard — treat "claims breach with no stop on file" as unverifiable and reject or require the risk-layer flag.
- [ ] **Verify:** extend `test_phantom_stop_breach.py` with a stop-less position + breach rationale → rejected.
- [ ] **Commit:** `fix(validate): phantom-breach guard no longer fails open on missing stop`

### Task 3.5: Compute buy budget from validated sells, not raw (audit 1.8 / alloc 4)
- [ ] Fix `ai_allocator.py:325-329`: validate `ai_sells` first, then compute `claude_sell_proceeds` from the validated (post-phantom-guard, post-held-check) list. A rejected funding-sell must not fund a buy.
- [ ] **Failing test:** phantom-breach sell blocked → its proceeds do not appear in `effective_cash` → the dependent buy is share-capped/dropped, and the drop is traced.
- [ ] **Verify:** reproduce the $500K-real / $1.37M-approved case from the audit → now bounded.
- [ ] **Commit:** `fix(alloc): buy budget uses validated sell proceeds only`

### Task 3.6: API manual buy/sell/close-all must hold the lock across the RMW (audit 1.16)
- [ ] Wrap the load→mutate→save sequence in `controls.py` (sell `:61-108`, close-all `:142-186`, buy `:276-305`) in `portfolio_lock(portfolio_id)` + `_atomic_state_writes`, matching the CLI path. Load state *inside* the lock.
- [ ] Give API manual transactions uuid ids (audit 2.3) instead of `SELL_{ticker}_{date}` to avoid same-day collisions.
- [ ] **Failing test** (real threads, Barrier): concurrent API-sell + execute → no lost update, `verify_ledger` clean.
- [ ] **Verify:** harness re-runs `verify_ledger` after a simulated concurrent write.
- [ ] **Commit:** `fix(api): hold portfolio_lock across manual-trade RMW + uuid ids`

### Task 3.7: Model slippage on fills (audit 1.11 / F3)
- [ ] Add a `slippage_bps` config (default e.g. 5 bps/side) applied at execute: BUYs fill `price*(1+bps)`, SELLs `price*(1-bps)`, recorded in `total_value`. Commissions stay $0 (Public.com). Gate behind config so existing books' methodology is a deliberate choice.
- [ ] **Verify:** test asserts a BUY books above and a SELL below the quote by the configured bps; document the ~$100-500K historical understatement in the report, don't retro-edit the ledger.
- [ ] **Commit:** `feat(execute): model per-side slippage on fills`

**PHASE 3 GATE:** harness green for market gate, decision price recorded, drift guard, phantom-guard-no-fail-open, validated-budget, API-lock. Full suite + `tests/integration/` green.

---

## Phase 4 — The allocation prompt (everything the AI reasons over when you analyze)

**Process protected:** the single most consequential artifact in the manual path — the text the model sees when you hit analyze. Today it contains an ignored preservation halt, a factor block anti-correlated with reality, regime-filtered-away rules, two conflicting weight denominators, and unknown-sector-as-diversification claims.

### Task 4.1: Wire capital preservation into the AI path or stop announcing it (audit 1.1)
- [ ] Thread `preservation_active` + actions into `_run_ai_driven_analysis` (past the `:1065` return) → into the prompt (a hard "PRESERVATION ACTIVE: halt new buys / size ×0.5" block) AND into `_validate_allocation` (reject/scale buys when `halt_new_buys`). Make `get_preservation_status(portfolio_id)` per-desk, not global.
- [ ] **Failing test:** ai_driven analyze with preservation active → buys dropped/halved; the printed banner matches enforced behavior.
- [ ] **Verify:** harness check `preservation_enforced_on_ai_path`.
- [ ] **Commit:** `fix(alloc): capital preservation is enforced on the AI path, not just printed`

### Task 4.2: Wire early-warning severity in, and fail closed (audit 1.2 / E2)
- [ ] Surface `warning_severity` in the prompt and apply the size reduction in `_validate_allocation`. Fix the fail-open at `unified_analysis.py:1051`: on error default to the *most* restrictive severity, matching the preservation fail-safe.
- [ ] **Verify:** test — DANGER severity halves sizing; an exception in the warning path does not silently return NORMAL.
- [ ] **Commit:** `fix(alloc): early-warning severity enforced + fails closed`

### Task 4.3: Fix or remove the FACTOR INTELLIGENCE block (audit 1.7 / learning F1)
The block ranks factors by `total_contribution` (monotone in average factor score), giving all-identical win rates and a ranking anti-correlated (−0.71) with the Bayesian learner.
- [ ] Replace the ranking with the Bayesian learner's actual per-factor signal (the thing that sets the weights), or remove the block. If kept: per-factor win rate must be computed on trades where that factor was *decisive*, not all trades; fix the header trade count; drop the permanent `trend: stable` (its data file has no writer).
- [ ] **Failing test:** for a known trade set, the block's "strongest" factor equals the learner's top factor (positive rank correlation), not its inverse.
- [ ] **Verify:** harness check `factor_intelligence_agrees_with_learner`.
- [ ] **Commit:** `fix(learn): factor-intelligence block reflects real predictive power`

### Task 4.4: Regime-gated observations must not vanish when the tape turns (audit 1.8 / F2)
Every observation is tagged BULL; SIDEWAYS filters them all out.
- [ ] Fix `reflection.py:97`: show observations tagged with the current regime **plus** regime-agnostic ones; and when a desk has ledger-grounded observations, surface them regardless of regime with a regime note, rather than silently dropping. Alternatively re-tag observations as `ALL` when they are regime-independent rules.
- [ ] **Failing test:** a BULL-tagged ledger-grounded observation is present in a SIDEWAYS-regime prompt.
- [ ] **Verify:** rebuild max's prompt read-only in SIDEWAYS → its `obs-2026-07-10-*` rules appear; harness check `observations_survive_regime`.
- [ ] **Commit:** `fix(reflect): learned rules survive a regime change`

### Task 4.5: One denominator for "% of portfolio" (audit 1.9 / alloc 6)
- [ ] Make position weight, the ACTIVE ALERTS concentration %, and the enforced cap all use `total_equity` (incl. cash). Fix `early_warning.py:255-260` to match `ai_allocator.py:523`.
- [ ] **Verify:** rebuild max's prompt → ETSY shows one consistent weight, not 16.5% and 21.5%.
- [ ] **Commit:** `fix(alloc): single portfolio-weight denominator`

### Task 4.6: `OVERLAP` must say "sector unknown", not "new sector" (audit 1.10 / alloc 7)
- [ ] Fix `ai_allocator.py:672-678`: a `"Unknown"` sector renders `OVERLAP: sector unknown (verify)`, never the affirmative `none (new sector)`. Also populate the candidate `sector` so 26.8% of names aren't Unknown (fix the dead `c.get("sector")` fallback at the source, `unified_analysis.py:191-198`).
- [ ] **Verify:** rebuild the prompt → QLYS (Technology, in a 22.6%-tech book) is not tagged "new sector."
- [ ] **Commit:** `fix(alloc): unknown sector is not a diversification claim`

### Task 4.7: Disclose that the regime stop overrides the PM's stop (audit 1.4 / alloc 3)
- [ ] The buy instruction demands a stop that RiskLayer discards. Either (a) tell the model its stop is a starting point that RiskLayer tightens to the regime stop, showing the resulting operative stop, or (b) let the PM's stop stand when tighter. Pick (a) for consistency with the operative-stop-is-truth principle; state it in the prompt.
- [ ] **Verify:** prompt contains the disclosure; no behavior regression in `_validate_allocation`.
- [ ] **Commit:** `fix(alloc): disclose regime-stop override of the PM stop`

### Task 4.8: Macro indicators must not be stamped "fetched now" when stale (audit 2.4)
- [ ] Fix `macro_context.py:248`: label the indicator block with the actual close date of the underlying daily bars, not `datetime.now()`.
- [ ] **Verify:** two prompt builds minutes apart show the real bar date, not a moving "fetched" time.
- [ ] **Commit:** `fix(macro): honest freshness label on indicators`

### Task 4.9: Surface stale-price alerts in the prompt (audit 1.12 / alloc 2.13)
- [ ] Stop hardcoding `stale_positions_note = ""` (`unified_analysis.py:379`); render `state.stale_alerts` (the dict) into the prompt.
- [ ] **Verify:** max's prompt lists its 11 stale tickers; harness check `stale_alerts_in_prompt`.
- [ ] **Commit:** `fix(alloc): stale-price alerts reach the prompt`

### Task 4.10: Prompt hygiene batch (audit 2.26/2.27/2.29, alloc 17-19, 22)
- [ ] `D/E` divided by 100 before rendering (`ai_allocator.py:757`); RECENTLY SOLD sorts today's exits first not last (`:789`, `days_since_exit==0` should sort first); candidate-gate note count matches the 50 actually shown (`:730`); drop `quality=N/A` when 50.0 is a real computed value; reentry block prints the configured threshold not a hardcoded 10 (`reentry_guard.py:109`); remove `cash_after_plan`/`trims` schema fields with no consumer.
- [ ] **Verify:** rebuild prompt, eyeball each; add assertions to a `test_prompt_hygiene.py`.
- [ ] **Commit:** `fix(alloc): prompt hygiene — D/E, recently-sold order, gate count, thresholds`

**PHASE 4 GATE:** rebuild every desk's prompt read-only via the harness; assert preservation block present when active, factor block agrees with learner, observations survive SIDEWAYS, one weight denominator, no false "new sector", stale alerts present. Full suite green.

---

## Phase 5 — Validation & trace fidelity (the guard on your approved trades)

**Process protected:** `_validate_allocation` (the one gate) and the decision trace (your only record of why a trade happened).

### Task 5.1: Enforce the caps that are currently decorative (audit 1.13, 2.2, 2.3, alloc 11-12)
- [ ] Sector cap: enforce `max_sector_pct` in `_validate_allocation` for ai_driven desks (the only enforcement today is in unreachable `CompositionLayer`). Read the *config* key name; reconcile the `sector_limit_pct`(40) vs `max_sector_pct`(25) split to one key.
- [ ] Position cap: apply the 25% cap (and `max_position_pct`) to the **resulting** position, not just the incremental buy (`ai_allocator.py:1294-1299`); surface `max_position_pct` to the prompt.
- [ ] Fix the SIZING TARGETS block so a desk's "standard" size can't exceed its "ceiling" (manualbuy 35% vs 25%).
- [ ] **Failing tests** for each cap.
- [ ] **Verify:** harness check `caps_enforced` — no proposed or held position exceeds config caps post-validation.
- [ ] **Commit:** `fix(validate): enforce sector + position caps on the AI path`

### Task 5.2: Decision trace records rejections, not `accepted:True` for all (audit 2.5 / alloc 15)
- [ ] Fix `ai_allocator.py:356-368`: record every validation drop (off-universe buy, phantom-breach sell, cash trim, cap truncation) with `accepted:False` + reason, instead of iterating only accepted actions.
- [ ] Surface `max_positions` in the prompt (three desks enforce it silently).
- [ ] **Verify:** a run that drops an action produces a trace with the rejection; harness check `trace_records_rejections`.
- [ ] **Commit:** `fix(trace): record validation rejections faithfully`

### Task 5.3: min_score / regime thresholds — enforce or delete the claim (audit 1.3, 2.1, alloc)
- [ ] Decide: either enforce `min_score_threshold` as a real candidate filter on the AI path, or remove the `threshold_applied` trace stamp that claims a gate that never ran. Recommend enforcing via `candidate_gates.composite_min` (already real) and setting it per desk. Fix `get_min_score_threshold()` collapsing to `min()`.
- [ ] **Verify:** either candidates below threshold are absent, or the trace no longer claims a threshold was applied; harness check `threshold_truthful`.
- [ ] **Commit:** `fix(score): min-score threshold is enforced or not claimed`

**PHASE 5 GATE:** harness green for caps enforced, trace records rejections, threshold truthful. Full suite green.

---

## Phase 6 — Discovery & watchlist (the menu your manual analyze consumes)

**Process protected:** the universe → scan → board that feeds every analyze. A thin board silently narrows what you can buy.

### Task 6.1: Screener pagination on the pre-filter count (audit 0.5)
- [ ] **Failing test** `scripts/tests/test_screener_pagination.py`: mock a multi-page response where page 1 has one fund filtered out; assert the loop does NOT terminate early and collects all pages.
- [ ] Fix `screener_provider.py:222-239`: compare the **raw page row count** (pre-fund-filter) against the page size for the exhaustion check, not the post-filter `page_tickers` length.
- [ ] Also handle the mid-pagination error-path truncation (audit E5): on a fetch error at page N≥1, mark the result partial and do NOT cache it as complete.
- [ ] **Verify:** harness check `screener_universe_size` — ACH's universe is ~2500+, not ~470.
- [ ] **Commit:** `fix(screener): paginate on pre-filter count; don't cache partial universes`

### Task 6.2: Fossil guard preserves the board on a silent-degraded scan (audit 0.4)
- [ ] **Failing test** `scripts/tests/test_fossil_guard_degraded.py`: `discover_stocks` returns `[]` (or 5 names) WITHOUT raising; assert the prior 500-name board survives (this is the axis the existing test misses — it only covers the raise path).
- [ ] Fix `watchlist_manager.py:554-562`: compute the degraded verdict (universe/survivor/candidate thinness) BEFORE the destructive rebuild, and treat a silently-thin scan as degraded → keep the old board. Persist `covered` (actual priced count, `stock_discovery.py:1114`) into `.scan_health.json` instead of the intended `len(scan_universe)`.
- [ ] **Verify:** harness check `board_survives_degraded_scan`; confirm no active board is < min_healthy.
- [ ] **Commit:** `fix(scan): fossil guard keeps the board when a scan silently degrades`

### Task 6.3: Sticky fund blocklist — lock + reload before write (audit 1.15 / 2.1)
- [ ] Fix `security_type.py:72-101`: `record_fund` must acquire a cross-process file lock, re-read the on-disk blocklist, union, and write via a unique temp path (not the shared `fund_blocklist.tmp`). Reconcile the seeded 17 CEFs.
- [ ] **Failing test:** 8 threads recording distinct funds → all persist; two processes don't clobber.
- [ ] **Verify:** blocklist retains all recorded verdicts; harness check `blocklist_durable`.
- [ ] **Commit:** `fix(security): durable fund blocklist under concurrency`

### Task 6.4: RSI sign inversion (audit 1.17 / scoring S3)
- [ ] **Failing test** `scripts/tests/test_rsi_sign.py`: a monotonic uptrend (no down day) scores RSI ≈ 100 (overbought), not 0.
- [ ] Fix `stock_scorer.py:270`: `avg_loss==0` must yield RSI 100, not 0 (the `.replace(0, np.inf)` sends `rs→0`). Use the standard convention (all gains → RSI 100).
- [ ] **Verify:** test passes; spot-check a real flat-print microcap no longer scores as a screaming buy.
- [ ] **Commit:** `fix(score): correct RSI sign for zero-loss series`

### Task 6.5: MAX_UNIVERSE cap after a stable shuffle, not alphabetical (audit 2.21 / discovery 5)
- [ ] Fix `stock_discovery.py:1299-1311`: apply the week-seeded shuffle (as `universe_provider.py:316` does) before the `[:MAX_UNIVERSE]` cap, so max/max2 don't have a deterministic W–Z blind spot.
- [ ] **Verify:** two consecutive weeks cap different tails; log what was dropped.
- [ ] **Commit:** `fix(discovery): rotate the universe cap instead of truncating alphabetically`

### Task 6.6: `.info` timeout on the etf-holdings path (audit E7)
- [ ] Add the thread+join(timeout) wrapper to `etf_holdings_provider.py:228,323,364` (active on quiet-strength, unloved). 
- [ ] **Verify:** a hung `.info` mock times out rather than stalling the scan.
- [ ] **Commit:** `fix(scan): timeout .info on the etf-holdings path`

### Task 6.7: Fund allowlist honored at all three chokepoints (audit 2.24 / scoring S6)
- [ ] Pass the per-desk `universe.allow_funds` allowlist into `is_fund_like` at `screener_provider.py:229` and `exchange_universe_provider.py:105,123`, not just `stock_discovery.py:474`. (Latent — no desk sets it — but it silently no-ops today.)
- [ ] **Verify:** an allowlisted fund survives all three stages in a test.
- [ ] **Commit:** `fix(universe): allow_funds honored at every fund chokepoint`

**PHASE 6 GATE:** harness green for screener size, board-survives-degraded, blocklist durable, RSI sign. Full suite green.

---

## Phase 7 — Scoring correctness & dead config (audit scoring wave)

**Process protected:** the composite score that ranks every candidate you see.

### Task 7.1: Deterioration exit works for the whole book (audit 1.5 / learning F3)
89% of positions can't fire a quality-deterioration exit because `entry_score<=0` legacy zeros are skipped.
- [ ] Backfill entry composite for held positions where recoverable (from decision traces / score store); where unrecoverable, mark them so the branch uses a defined baseline rather than silently skipping. Fix the add-on-buy `composite_score=0` at write time (audit 2.25 / alloc 13): press-a-winner buys must record the real composite (fetch it into `composite_map` for held tickers).
- [ ] **Failing test:** a held position with a real entry score and a dropped current score fires the deterioration exit.
- [ ] **Verify:** harness check `deterioration_coverage` — % of live positions with a usable entry score (target: rising toward 100%).
- [ ] **Commit:** `fix(risk): quality-deterioration exit covers the whole book`

### Task 7.2: Deterioration alert tier ordering (audit 1.6)
- [ ] Fix the elif chain (`risk_layer.py:492/516/542`): order thresholds so `alert` (20) isn't shadowed by `partial` (15). Reorder to sell(30) → alert(20) → partial(15), or correct the threshold values.
- [ ] **Verify:** simulate drops 0–40 → the alert branch fires in [20,30); test asserts it.
- [ ] **Commit:** `fix(risk): deterioration alert tier is reachable`

### Task 7.3: Weight-change cap actually enforced (audit 1.9 / scoring S2)
- [ ] Add a per-cycle change clamp to the live writer `bayesian_weights.update_weights_for_portfolio` (currently only `factor_learning.suggest_weight_adjustments`, which is dead, reads `max_weight_change_pct`). Or explicitly decide the cap is retired and update the config/docs. Rename the misleading alias `_apply_weight_adjustments` (audit naming).
- [ ] **Verify:** a cycle that would move a weight >5pp is clamped; test asserts it.
- [ ] **Commit:** `fix(learn): enforce (or retire) the weight-change cap on the real writer`

### Task 7.4: Remove or wire the dead scoring/config keys (audit 2.30, S7, discovery 10)
- [ ] For each proven-dead key (`acceleration_bonus` vs hardcoded 15; `rsi.thresholds` vs hardcoded 72/78/85; `rsi.enabled`; `timeframes.*.days`; `scan_types`/`scan_thresholds`; `remove_poor_performers` toggle; `stop_loss_cooldown_days`; the fast-learning/conviction/stop-optimization/auto-tuning blocks; `total_watchlist_slots`; `refresh_frequency_days`; `core_tickers_file`; `top3_limit_pct`; etc.): either wire it to the code that should read it, or delete it from configs AND the schema/registry that writes it, so config reflects reality. Prefer wiring for anything that's a real control (cooldown, thresholds); delete pure cruft.
- [ ] **Verify:** a `test_config_keys_live.py` mutation test — every remaining scoring/discovery config key changes an observable output when mutated (the technique that found them dead).
- [ ] **Commit:** `chore(config): every config key is live or removed`

### Task 7.5: `_migrate_weight_keys` landmine + `strategy_pivot` (audit S11, code A1)
- [ ] Since `strategy_pivot.py` (the only producer of mixed old+new weight keys) has zero callers, delete it (Phase 13) — which also removes the `_migrate_weight_keys` zeroing landmine. Add a guard test that mixed keys don't silently zero `value_timing`.
- [ ] **Commit:** covered in Phase 13 dead-code removal.

**PHASE 7 GATE:** harness green for deterioration coverage + alert tier; config-keys-live test passes. Full suite green.

---

## Phase 8 — Display / dashboard (what you look at to decide)

**Process protected:** every number on your screen during manual analyze.

### Task 8.1: Day P&L is the market move, not a snapshot delta (audit 1.1 / display F1)
Live: max headline +$33,078 vs true −$33,532 (sign flipped).
- [ ] Fix `state.py:201-216` and `portfolios.py:429-435`: `day_pnl` = sum of live `regular_session_change` when live prices are available; label the snapshot-delta as what it is. Remove the `if regular_session_pnl == 0` gate that freezes the stale value after the 9:32 cron.
- [ ] **Failing/contract test:** headline day P&L sign matches the sum of position day moves.
- [ ] **Verify:** harness check `day_pnl_matches_positions` — headline == Σ position day change within rounding, all active desks.
- [ ] **Commit:** `fix(api): day P&L is the market move, correctly signed`

### Task 8.2: `stale_alerts` type mismatch (audit 1.12 / frontend H1)
- [ ] Fix `lib/types.ts:360` to `Record<string, number>`; update the 3 consumers (`TopBar.tsx:429`, `PortfolioSummary.tsx:244`, `ActionsTab.tsx:347`) to iterate `Object.entries`. Add a zod (or hand) validator at the API boundary (`api.ts:84`) so a shape change fails loudly, not silently.
- [ ] **Verify:** tsc clean; the ⚠ stale badge renders for max (11 stale); browser check.
- [ ] **Commit:** `fix(dashboard): stale-alerts is a dict — badges render again`

### Task 8.3: One total-return definition (audit 1.10, F2, 2.15, F6, F7)
- [ ] Put the correct total-return and day-P&L formulas in one helper used by `/state`, `/overview`, `intelligence-brief`, `digest`, and Telegram. Use `(equity − starting_capital − deposits)/(starting_capital + deposits)`. Recompute benchmark alpha *after* the corrected return (fix `state.py:267` computing alpha against a return it then replaces).
- [ ] Fix the `kind="stable"` sort at the three replay sites (`state.py:278`, `portfolios.py:456`, `digest_service.py:207`) — this is the $16.8K MAX drift (audit 1.10).
- [ ] **Failing test:** all four surfaces return the same total-return for max; alpha == return − benchmark.
- [ ] **Verify:** harness check `single_total_return` — max shows 14.31% everywhere, all-time P&L $716,180.93.
- [ ] **Commit:** `fix(metrics): one total-return + day-P&L definition, stable sort`

### Task 8.4: ErrorBoundary covers the whole app; API-down shows an error not $0 (audit frontend H2, H3, E6)
- [ ] Move `<TopBar>`, ActivityFeed, Toaster inside `<ErrorBoundary>` (`App.tsx:114-167`). Add `isError`/`isLoading` handling to `PortfolioSummary` and the top-level panels so an outage renders a retry state, not a flat $0 book.
- [ ] **Verify:** stop the API, confirm the dashboard shows an error state (dev-server transform + browser); tsc clean.
- [ ] **Commit:** `fix(dashboard): full-app error boundary + honest API-down state`

### Task 8.5: Freshness indicator reflects data age, not a browser clock (audit 2.19 / frontend M)
- [ ] Fix `lib/store.ts` + `FreshnessIndicator.tsx`: key freshness per-portfolio; drive it from the positions.csv mtime / API `as_of` timestamp, and have the 30s poll update it — not only the manual UPDATE button.
- [ ] **Verify:** on load with fresh cron data, indicator is green not "Updated Never"; switching desks shows that desk's age.
- [ ] **Commit:** `fix(dashboard): freshness = data age, per portfolio`

### Task 8.6: Dashboard status-panel truth batch (audit 2.10-2.13, display, frontend)
- [ ] `strategy_health` factor-alignment grade stops reading the deleted `regime_weights` key (`strategy_health.py:376`) — grade on real learning freshness. `FactorIntelligence.tsx` stops showing calibrated desks as `PENDING`. `intelligence.py:198` reads `get_factor_summary()` as the dict it is (not `hasattr(.factors)`). `factor_deltas` computed, not hardcoded 0. Sector % in the AI-audit prompt uses `total_equity` and is labelled correctly (audit F11). ROIC metric relabeled/defined.
- [ ] **Verify:** each panel shows a true value for max (calibrated, real factor summary); harness spot-checks.
- [ ] **Commit:** `fix(intel): status panels reflect real learning state`

### Task 8.7: WCAG contrast + a11y (audit frontend #5, #6)
- [ ] Fix light-theme `--green/--amber/--red` and `--text-0` to pass AA contrast. Give the two destructive confirms (Close-All, Mode) `role=dialog`/aria/ESC/focus-return; add focus-trap to modals.
- [ ] **Verify:** computed contrast ≥ 4.5 (large ≥3.0) for semantic tokens; keyboard-close works.
- [ ] **Commit:** `fix(dashboard): WCAG AA contrast + modal a11y`

### Task 8.8: Kill the write-on-GET and stale-vs-live-candle mismatch (audit 2.20, F17)
- [ ] `api/routes/market.py:78` uses `yf.download` directly — route it through `yf_session.cached_download` (CLAUDE.md violation). Move `/digest/narrative` and `/shadow-bench?refresh=true` writes off the GET path (or make them explicit POSTs). Ensure the candlestick panel's stat/overlay prices come from the same source as its candles.
- [ ] **Verify:** GET routes are read-only (md5 of any written file unchanged across a GET); chart price matches its candles.
- [ ] **Commit:** `fix(api): cached_download on charts; no writes on GET`

**PHASE 8 GATE:** harness green for day-P&L sign, single-total-return, stale-alerts-render; browser walk-through of max + unloved confirms operative stops, real day P&L, stale badges, error states. Full suite + tsc + vite build green.

---

## Phase 9 — Security

**Process protected:** the trust boundary around a money-moving API on your LAN.

### Task 9.1: Bind API to localhost + reconcile launchers (audit S.1)
- [ ] Make `run_dashboard.sh` and every launcher bind `127.0.0.1` (match `restart.sh`); update CLAUDE.md's documented restart command to `127.0.0.1`. Disable `/docs` + `/openapi.json` or gate them. Take the Vite dev server off `0.0.0.0` (`vite.config.ts` `server.host`).
- [ ] **Verify:** `lsof -nP -iTCP:8001` shows `127.0.0.1:8001`, not `*:8001`; `curl <LAN-IP>:8001/api/health` refuses.
- [ ] **Commit:** `fix(security): bind API + dev server to localhost`

### Task 9.2: Optional shared-secret on mutating routes (audit S.1)
- [ ] Add a lightweight `X-MCR-Token` header check (from `.env`) as FastAPI dependency on all mutating routes (`/buy`, `/sell`, `/close-all`, `/execute`, `PUT config`, `DELETE`, cache invalidate). Reads can stay open on localhost.
- [ ] **Verify:** a mutating call without the header → 401; with it → works. Dashboard sends the header.
- [ ] **Commit:** `feat(security): shared-secret guard on mutating routes`

### Task 9.3: Telegram sender authorization (audit S.2)
- [ ] Gate every handler in `telegram_bot.py:477-481` on `update.effective_chat.id == int(TELEGRAM_CHAT_ID)`; ignore/deny others.
- [ ] **Verify:** a message from a non-owner chat id is rejected (unit test with a fake update).
- [ ] **Commit:** `fix(security): Telegram bot authorizes the sender`

### Task 9.4: Dependencies + secrets hygiene (audit S.3, S.4)
- [ ] Bump starlette / urllib3 / curl_cffi / lxml / requests; add the 3 missing pins (`python-telegram-bot`, `requests-cache`, `sse-starlette`); `npm audit fix`. Revoke the unused `OPENAI_API_KEY`; `chmod 600 .env`. Add `pip-audit` to the verify flow.
- [ ] **Verify:** `pip-audit` clean on the bumped set; suite green post-bump; `.env` mode 600.
- [ ] **Commit:** `chore(security): patch deps, pin the unpinned, revoke stale key`

### Task 9.5: Prompt-injection defense + path-oracle (audit S.4/prompt-injection, S.6)
- [ ] Wrap untrusted external text (news headlines, `.info` fields, company names) in the prompt with a labelled, delimited block and a "treat as data, not instructions" preamble. Run the decisions `diff` endpoint's `a`/`b` params through the same allowlist/`resolve()`-under-portfolio-dir check as `portfolio_id`.
- [ ] **Verify:** a crafted headline appears inside the delimited block; a `../` traversal on `diff` → 404.
- [ ] **Commit:** `fix(security): delimit untrusted prompt text; close diff path oracle`

**PHASE 9 GATE:** API localhost-only, mutating routes authed, Telegram sender-checked, deps patched, `pip-audit` clean. Full suite green.

---

## Phase 10 — Ops, observability, resilience

**Process protected:** knowing whether the scheduled parts ran, and reconstructing what happened.

### Task 10.1: Deadman switch on scheduled jobs (audit ops F1)
- [ ] Add a check (cron + `verify_system.py`) that each expected job produced a fresh artifact today (scan log, book snapshot row, shadow-bench row); Telegram-alert on absence. Turn `MAILTO`/failure into a signal.
- [ ] **Verify:** simulate a missing 9:32 snapshot → alert fires.
- [ ] **Commit:** `feat(ops): deadman switch for missed cron jobs`

### Task 10.2: Fix the blank Telegram heartbeat (audit ops F4 / E3)
- [ ] Assign `PORTFOLIOS` in `cron/update.sh` (copy the assignment from `scan.sh`); remove the `|| true` that swallows the `set -u` error, or make the failure alert.
- [ ] **Verify:** `bash cron/update.sh` (dry-run mode) sends a snapshot listing the active desks, not "0 portfolios."
- [ ] **Commit:** `fix(ops): update.sh sends a populated heartbeat`

### Task 10.3: `_alert_ai_bypass` needs a second channel (audit E4)
- [ ] When Telegram delivery of the AI-bypass alert fails, also write a durable, human-visible marker (a `PIPELINE_ALERT` file the dashboard surfaces, or a distinct log the deadman check reads). Don't swallow the delivery failure.
- [ ] **Verify:** with Telegram mocked to 403, the marker is written and surfaced.
- [ ] **Commit:** `fix(ops): AI-bypass alert has a fallback channel`

### Task 10.4: Delete or neuter `run_daily.sh` (audit ops, code A4)
- [ ] `run_daily.sh` is not in cron, calls retired scripts, and its `--execute` branch runs outside every safety guard. Delete it (or replace its body with a hard `exit 1` + message pointing at `mcr analyze`).
- [ ] **Verify:** file gone or refuses to run; no cron/doc references remain.
- [ ] **Commit:** `chore(ops): remove the unguarded legacy run_daily.sh`

### Task 10.5: Logging + disk hygiene (audit ops F5-domain, #4, #6)
- [ ] Rotate `telegram_bot.log` and the API stdout log; persist API stdout somewhere durable (not `/tmp`). Clean the stranded `api_watchdog.log.1`. Add decision-trace retention (prune > N months) with a `log()` of what's dropped. Remove `data/shared_scan_cache/` (dead).
- [ ] **Verify:** logs rotate; trace dir bounded; disk check in harness.
- [ ] **Commit:** `chore(ops): log rotation + trace retention`

**PHASE 10 GATE:** deadman check green; heartbeat populated; no unguarded launcher. Full suite green.

---

## Phase 11 — Financial-math correctness (the derived metrics layer)

**Process protected:** every performance number, which you read to judge whether a desk is working.

### Task 11.1: Stable sort (audit 1.10) — folded into Task 8.3. Confirm all realized-P&L replays use `kind="stable"` and reconcile to equity−starting_capital.

### Task 11.2: CAGR off elapsed time, not row count (audit F4)
- [ ] Fix `analytics.py:210-231` and `state.py:246`: `years = elapsed_trading_or_calendar_days / 252` between first and last snapshot, not `len(df)/252`.
- [ ] **Verify:** max CAGR ≈ 42% (not 48.7%); test with a known sparse-snapshot series.
- [ ] **Commit:** `fix(metrics): CAGR annualizes on elapsed time`

### Task 11.3: Jensen's alpha + benchmark parity (audit F6)
- [ ] Use a period-consistent risk-free rate (not annual vs cumulative) in `analytics.py:335`; make the portfolio-vs-index comparison apples-to-apples (both dividend-adjusted or both not; account for ~90% initial deployment). 
- [ ] **Verify:** alpha formula unit-tested on known inputs.
- [ ] **Commit:** `fix(metrics): consistent risk-free + dividend basis in alpha`

### Task 11.4: Corporate actions — splits & dividends (audit F7)
- [ ] Add split detection (yfinance `.splits`) that adjusts `shares` + `avg_cost_basis`, and stop the `>2x/<0.5x` price guard from rejecting a real split bar as bad data. Add a `DIVIDEND` cash credit path (optional, config-gated). Backfill/verify none of the 78 held tickers is currently split-mispriced (audit confirmed CRWD is a phantom).
- [ ] **Verify:** a simulated split adjusts shares by the ratio and leaves market_value continuous.
- [ ] **Commit:** `feat(books): corporate-action (split/dividend) handling`

### Task 11.5: Post-mortem P&L uses avg cost, not last buy (audit 2.6 / F5-domain)
- [ ] Fix `post_mortem.py:122`: `entry_price = avg_cost_basis` (from `state.positions`), not `buy_txn["price"]` of the last buy. Fixes the $197K mis-attribution feeding factor_learning/bayesian/reflection.
- [ ] **Verify:** a multi-buy exit's post-mortem P&L matches the true weighted-average-cost P&L.
- [ ] **Commit:** `fix(learn): post-mortem P&L uses average cost basis`

### Task 11.6: signal_rank / heat / market_cap recorded at entry (audit 2.7, 2.8)
- [ ] Write `signal_rank` (real, from the ranked candidate list) and `heat_at_entry`/`market_cap_at_entry_m` at execute time from the actual entry-time values; stop the backfill stamping *today's* values into `*_at_entry*`. Revives the dead `top_pick_loser`/`low_rank_winner`/pattern post-mortem branches (audit 2.17).
- [ ] **Verify:** a new BUY records a non-blank signal_rank and entry-time heat/mcap.
- [ ] **Commit:** `fix(books): record true entry-time rank/heat/mcap`

### Task 11.7: benchmark_value column clobber (audit F5)
- [ ] Fix the per-desk benchmark fetch so it writes that desk's own benchmark (not a cross-desk clobbered value), or drop the dead column entirely (nothing reads it; consumers re-fetch live). Recommend dropping it.
- [ ] **Verify:** column removed or per-desk-correct.
- [ ] **Commit:** `fix(metrics): benchmark_value per-desk or removed`

**PHASE 11 GATE:** harness `single_total_return` + CAGR + post-mortem-attribution checks green. Full suite green.

---

## Phase 12 — Test suite gaps (make 563 mean something on the decide seam)

**Process protected:** the safety net itself. Today 0 of 5 Tier-0 findings would be caught.

### Task 12.1: The six missing Tier-0 tests (audit testing item 7)
- [ ] Add tests that would have caught each: (1) preservation-active on an ai_driven desk → no buys/halved size; (2) screener pagination doesn't stop on a filtered page; (3) fossil guard preserves the board on a silent near-empty scan; (4) `RiskLayer.recommended_stop == max(fixed,trailing,vol,regime)` + API renders it; (5) execute defers when `market_status() != OPEN`; (6) a fresh BUY persists a non-zero `composite_score`. (Several are already written in earlier phases — ensure each exists and is in the suite.)
- [ ] **Verify:** each new test FAILS on the pre-fix code (prove it via git stash-free reasoning or a temporary local revert in a scratch copy — never touch tracked source) and PASSES after.
- [ ] **Commit:** `test: cover the six Tier-0 regressions`

### Task 12.2: Vendor a real 18-column fixture (audit testing item 5)
- [ ] Replace `seed_portfolio.py:125`'s `POSITION_COLUMNS`-derived positions with a vendored static 18-column sample copied from a real book (with values scrubbed); same for transactions/snapshots. Let a missing sample raise (the fixed pattern from `_baseline_config`).
- [ ] **Verify:** integration tests run against 18-column positions; a schema drift now fails a test.
- [ ] **Commit:** `test(fixtures): vendor real 18-column book samples`

### Task 12.3: Fix test isolation leak + de-flake double-execute (audit testing item 6)
- [ ] Redirect `.scan_health.json` in fossil/watchlist tests to `tmp_path` so they stop writing `test-fossil*`/`test-port` into live `data/portfolios/`. De-flake `test_execute_double_call_race` (mock the Public.com init network touch; make the timing deterministic).
- [ ] **Verify:** run the suite twice; no `test-*` dirs appear in `data/portfolios/`; the race test passes 20/20.
- [ ] **Commit:** `test: isolate scan-health writes; de-flake double-execute`

### Task 12.4: Add test files for the untested money-adjacent modules
- [ ] Create `test_capital_preservation.py`, `test_risk_layer.py`, `test_strategy_health.py`, `test_factor_learning.py`, `test_screener_pagination.py` covering the behaviors the audit found broken.
- [ ] **Verify:** coverage on those modules rises from 14–64% meaningfully; suite green.
- [ ] **Commit:** `test: cover capital_preservation, risk_layer, strategy_health, factor_learning`

**PHASE 12 GATE:** suite is now green AND each Tier-0 finding has a guarding test that fails on reintroduction. Coverage on the decide seam materially up.

---

## Phase 13 — Code health, docs, hygiene

**Process protected:** the codebase's honesty about itself — what every future session (and you) trusts.

### Task 13.1: Untrack node_modules (audit code hygiene #1)
- [ ] `git rm -r --cached dashboard/node_modules` (keeps the files on disk, stops tracking). Confirm `.gitignore` covers it. This clears the 6,662 tracked files / 287 dirty entries.
- [ ] **Verify:** `git ls-files dashboard/node_modules | wc -l` → 0; `git status` clean of node_modules.
- [ ] **Commit:** `chore(git): untrack dashboard/node_modules`

### Task 13.2: Remove truly-orphaned dead code (audit code A1-A3, ~2,800 LOC)
- [ ] Delete the zero-caller modules (`strategy_pivot.py`, `overlay_stats.py`, `webapp_helpers.py`, done one-shot migrations/backfills, `avatar_*` if unused) and zero-reference functions/methods, verifying each has no importer via grep first. Remove the ~1,400 LOC dead dashboard components (incl. `CandlestickChart.tsx` → drop `lightweight-charts`; `react-resizable-panels`).
- [ ] **Verify:** suite + tsc + vite build green after each deletion batch; import-graph scan shows no dangling refs.
- [ ] **Commit (batched):** `chore: remove orphaned dead code (~2,800 LOC backend + ~1,400 frontend)`

### Task 13.3: Decide the fate of the mechanical/legacy path (audit code A4, ~3,555 LOC)
- [ ] The Layers-2-4 path is dead while all desks are ai_driven. Either (a) delete it and the `enable_layers` config, accepting ai_driven is the only mode, or (b) keep it but clearly mark it dormant and move the config keys it reads out of the active schema. Recommend (a) unless a non-ai_driven desk is planned. This is the structural fix that eliminates most "declared-but-unenforced" keys at the root.
- [ ] **Verify:** suite green; no live path regressed; config keys for the removed path are gone.
- [ ] **Commit:** `refactor: retire the dead mechanical Layers-2-4 path` (or `docs: mark mechanical path dormant`)

### Task 13.4: De-duplicate load_config + JSON cleaning (audit code duplication)
- [ ] Collapse the 14 `load_config()` definitions to one per-portfolio-aware loader (fix the global-vs-per-portfolio silent-fallback that contradicts CLAUDE.md L24). Share one AI-JSON cleaner (currently 4-5 copies).
- [ ] **Verify:** every module loads the correct per-portfolio config; a test asserts no module falls back to global `data/config.json` when a portfolio_id is available.
- [ ] **Commit:** `refactor: single config loader + JSON cleaner`

### Task 13.5: Finish CLAUDE.md truth-pass + rename lying names (audit code #2, #6)
- [ ] Complete the CLAUDE.md corrections started 2026-07-22 (verify every remaining factual line). Rename `_apply_weight_adjustments` (→ `apply_bayesian_weights`), clarify `hard_filter_above` (it's a soft nudge on the live path), `run_all_scans` (→ `run_score_all`), `RiskManager` vs `RiskLayer` (comment which is authoritative). Add the missing shebangs. Enforce schema-column imports where the 244 hardcoded literals live (at least the load-bearing ones).
- [ ] **Verify:** a doc-lint pass; grep for the renamed symbols shows consistent usage.
- [ ] **Commit:** `docs+refactor: CLAUDE.md truth-pass; rename misleading symbols`

### Task 13.6: Branch + worktree cleanup (audit code #7)
- [ ] With the user's OK, prune the 7 stale local branches and the stale worktrees (kill any orphan uvicorn first, per CLAUDE.md). Do NOT touch anything with uncommitted runtime data.
- [ ] **Verify:** `git branch` + `git worktree list` are clean; `lsof -i :8001` shows only the intended process.
- [ ] **Commit:** n/a (git housekeeping) — report what was removed.

**PHASE 13 GATE:** repo is honest — no tracked node_modules, dead code gone, CLAUDE.md true, names match behavior. Full suite + tsc + build green.

---

## Phase 14 — Strategy efficacy instrumentation (is the strategy actually working?)

**Process protected:** the top-level question all of this serves. Only 2 of 8 desks beat their benchmark; you should see that continuously, not discover it in an audit.

### Task 14.1: Per-desk alpha dashboard tile + verify-system check
- [ ] Add a persistent per-desk metric: lifetime return vs own-lifetime benchmark (alpha), expectancy, win rate, payoff ratio — surfaced on the dashboard and as a `verify_system` check that flags any desk with sustained negative alpha (gov-infra −19.1, unloved −8.0 today).
- [ ] **Verify:** the tile shows all 8 desks with correct alpha (matches the audit's hand-computed table); harness check `desk_alpha`.
- [ ] **Commit:** `feat(metrics): per-desk alpha vs benchmark, surfaced + checked`

**PHASE 14 GATE:** `verify_system.py` reports alpha per desk; underperformers are flagged, not hidden.

---

## Final gate: one command answers "is the system working?"

- [ ] `.venv/bin/python scripts/verify_system.py` runs every phase's check over all 8 desks and prints a full pass/fail matrix — ledger reconciles, prices honest, backups fresh, operative stop everywhere, market gate live, prompt truthful, caps enforced, day-P&L correctly signed, single total-return, deterioration covered, alpha surfaced. Exit 0 = every step of every process verified.
- [ ] Full suite `.venv/bin/python -m pytest tests/ scripts/tests/` green; `tests/integration/` green; dashboard tsc + eslint + vite build green.
- [ ] Update `PROJECT_STATE.md`: move each fixed finding out of open-backlog; note the verification harness as the new standing check.

---

## Coverage matrix — every audit finding → task

**Tier 0:** 0.1→3.1/3.2 · 0.2→1.1/1.2 · 0.3→1.3/1.4 · 0.4→6.2 · 0.5→6.1 · 0.6→1.5 · 0.7→2.1-2.5
**Security:** S.1→9.1/9.2 · S.2→9.3 · S.3→9.4 · S.4→9.4/9.5
**Tier 1:** 1.1→4.1 · 1.2→4.2 · 1.3→5.3 · 1.4→4.7 · 1.5→7.1 · 1.6→7.2 · 1.7→4.3 · 1.8→4.4 · 1.9→7.3 · 1.10→8.3/11.1 · 1.11→3.7 · 1.12→2.5/4.9/8.2 · 1.13→5.1 · 1.14→2.4 · 1.15→6.3 · 1.16→3.6 · 1.17→6.4 · 1.18→Phase 12
**Tier 2:** sizing caps→5.1 · macro staleness→4.8 · trace accepted:True→5.2 · post-mortem last-buy→11.5 · signal_rank/heat/mcap→11.6 · strategy_health key→8.6 · FACTORS PENDING→8.6 · get_factor_summary dict→8.6 · regime thresholds min()→5.3 · held_score_map dropped→(4.3 domain / optional prompt add) · freshness clock→8.5 · 30s-vs-live-candle→8.8 · MAX_UNIVERSE alpha→6.5 · ErrorBoundary→8.4 · WCAG→8.7 · allow_funds 1/3→6.7 · unpinned dep→9.4 · cross-process scan race→6.2/6.3 · benchmark_value→11.7 · dead scoring keys→7.4 · CAGR→11.2 · Jensen→11.3 · add-on composite=0→7.1 · D/E raw→4.10 · recently-sold sort→4.10 · gate-count note→4.10 · quality=N/A→4.10 · reentry threshold text→4.10 · 25% incremental→5.1 · txn_id collision→3.6 · observations backup→1.5 · sector_mapping torn write→(6.x, folded) · decision-vs-exec drift→3.3 · screener error truncation→6.1 · .info timeout etf→6.6 · warning fail-open→4.2 · _fetch_current_prices fail-open→1.6 · phantom-guard fail-open→3.4 · run_daily 2>/dev/null→10.4 · money panel $0→8.4
**Tier 3:** CLAUDE.md false claims→13.5 (+ started) · node_modules tracked→13.1 · dead code→13.2/13.3 · deadman→10.1 · PORTFOLIOS unbound→10.2 · load_config 14x→13.4 · JSON-clean dup→13.4 · get_adjusted_stop_loss dup→13.2 · shebangs→13.5 · branch clutter→13.6 · complexity hotspots→(addressed structurally by 13.3/13.4)
**Efficacy:** 6/8 underperform→Phase 14

Every finding in both audit files maps to a task. Nothing is dropped.
