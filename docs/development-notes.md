# MCR development reference

Read the relevant section when working on that subsystem. Shared safety and
verification requirements live in [AGENTS.md](../AGENTS.md). Timing estimates
and historical examples below are context, not current measurements.

## Architecture — the load-bearing rules
- **Single source of truth: `portfolio_state.py`.** `load_portfolio_state(fetch_prices=True, portfolio_id=...)` → `PortfolioState`. No direct CSV reads/writes for trading data — everything goes through it.
- **AI makes the calls.** `ai_allocator.py` makes the buy/sell calls (calls the configured LLM, validates stop/take_profit, returns ReviewedAction). The provider is **per-desk** — `ai_provider` in the desk config, resolved through `llm_provider.py`; `anthropic` (the default when unset) or `openai`. Don't assume Claude: `reinvestment-engines` runs on openai. Every desk is ai_driven; MCR never runs a non-AI desk, and `run_unified_analysis` raises for one. The old rule-based layers (Layers 2-4, rotation) were removed in review phase 4.
- **Lifecycle has one source of truth:** `data/portfolios.json` via `portfolio_registry.py`. On the canonical analyze/approve path, `active` executes and aggregates; `incubating` analyzes without executing or aggregating; `paused` and `retired` are out of rotation and cannot execute. The legacy manual Buy/Sell/Close-All controls are an explicitly deferred operator-only exception. Never add lifecycle keys to desk configs.
- **Canonical AI path (all rotation-member desks):** `mcr analyze` → `analysis_service` → `run_unified_analysis` → `_run_ai_driven_analysis` → dashboard/CLI approval → `execute_approved_actions()`. `run_unified_analysis` runs Layer 1 (`risk_layer`) and hands off to `_run_ai_driven_analysis`. The old Layers 2-4 code is gone, which is why ~50 `enhanced_trading.*` / rotation config keys still in the files read as "declared but unenforced" (removing those keys is review phase 5).
- API is a **thin REST layer — no business logic.** One file per route group in `api/routes/`.
- **Local Parquet bar store (`market_store.py`) is a read-only cache for the SCAN, and must NEVER serve the live/execute path.** The nightly single-writer ingest (`ingest_daily.py`) is the only thing that writes it; corporate-action detection (`corporate_actions.detect_adjustment`) heals splits/dividends by re-fetching a ticker's entire stored history rather than blind-appending onto a stale basis.
  - **The `close`/`adj_close` basis contract:** stored `close` is split-adjusted, dividend-UNADJUSTED; `adj_close` is split+dividend adjusted (yfinance's `Adj Close`). `market_store.read_bars_dict()` returns Open/High/Low scaled by the per-row `adj_close/close` ratio and `Close = adj_close` — this reproduces `auto_adjust=True` (every scan consumer's basis) exactly. Get the two columns backwards and a reverse split reads as a momentum breakout on sub-$5 microcaps, exactly where reverse splits are common.
  - **`yf_session.cached_download(..., allow_store=True)` is opt-in, single-ticker only, default `False`, and `price_layer` refuses it outright.** `risk_layer`'s sell-signal checks, `market_regime`, `execute_approved_actions`, benchmark refresh, and `macro_context` all call `cached_download` WITHOUT `allow_store` — and must always keep doing so. Never add `allow_store=True` to any shared helper `risk_layer` also calls through (it shares `StockScorer`/`_fetch_price_data` with the scan) — that would leak the store into a live decision through a seam nobody's watching. `MCR_STORE_READTHROUGH=0` is a global kill switch back to pure network/disk-cache.
  - **The scan itself never uses the `allow_store` flag at all.** `stock_discovery.StockDiscovery._load_universe_from_store()` bulk-loads via `market_store.read_bars_dict()` directly, as a standalone step before the network prewarm — a separate seam, **deliberately** not threaded through `cached_download`/`_prewarm_cache`/`_fetch_price_data` (those are shared with `risk_layer`). Falls through to the network prewarm when the store is cold/stale/empty, or warm globally but covering less than `discovery.store_coverage_floor` (default 50%) of THIS desk's universe.
- Everything else (every script, the full route table, dashboard component map, data schemas, directory tree) is discoverable in code — read it rather than trusting a stale list here. Live portfolio list: `python3 -c "import json; print(list(json.load(open('data/portfolios.json'))['portfolios']))"`.

## Conventions
- `#!/usr/bin/env python3`; `pathlib.Path` for all paths; import column names from `schema.py` (don't hardcode).
- All strategy params from `data/portfolios/{id}/config.json` — never hardcode.
- `except Exception as e:` — never bare `except:`.
- TypeScript for all dashboard code.

## Data-model gotchas (non-obvious, will bite you)
- `StockScore` is a **dataclass** — `.price_momentum_score` etc., not dict keys. `StockScorer._migrate_weight_keys()` converts old config weight keys; safe on any config dict.
- `PreservationStatus` is a dataclass — `.active`, not `.get()`. `FactorLearner.get_factor_summary()` is a **method**, not a module-level function.
- `day_change` in positions.csv is **total position dollars**, not per-share (per-share = `day_change / shares`).
- `fetch_prices_batch()` returns a **4-tuple** `(prices, failures, prev_closes, today_closes)`, period `5d`. `failures` is **authoritative**: it is derived at the return as every requested ticker not in `prices`, so the two partition the request (disjoint, union = requested). It was not always so — appending only inside `if not df.empty` returned `failures=[]` on a total outage, which read downstream as "everything fetched fine" and cascaded into a cleared stale tracker and stop checks run on stale prices. **Never restore the piecemeal-append pattern**; `scripts/tests/test_fetch_failures.py` asserts the partition.
- NaN floats are **truthy** — `float(NaN) or 0` returns NaN. Use `math.isnan()`; cross-portfolio float fields go through the overview `_f()` helper.
- AI JSON responses need cleaning: strip markdown fences, find JSON boundaries, drop trailing commas.

## Execution invariants (breaking these corrupts trade data)
- `execute_approved_actions` writes are **atomic** — the whole save block is wrapped in `_atomic_state_writes(portfolio_id)` (snapshots positions/transactions/daily_snapshots, restores all 3 on any exception). Never add a write to those files outside the `with` block.
- **Save transactions BEFORE mutating positions.**
- **Network lookups for a BUY row happen before the lock.** `entry_signals.fetch_buy_facts` (Yahoo `.info` per ticker, ApeWisdom rank map) runs on daemon threads against one deadline, before `portfolio_lock`; its answers fill the sector fallback, `heat_at_entry` and `market_cap_at_entry_m`. A failed or late answer is blank, never a guess, and never delays or fails the trade. Never fetch inside the lock or `_atomic_state_writes`.
- `execute_approved_actions` fetches **live prices** at execute time (corrects stale yfinance cache); stop/target % distances are rescaled, not lost. Cross-source check (Public.com vs yfinance, 5% tolerance) is mandatory — guards the INTC stale-price incident.
- Position-count policy is explicit in the validated config contract: a finite `max_positions` requires `enforce_max_positions: true` and `constraint_enforcement.max_positions: hard`; an unbounded desk uses `max_positions: null` with the control disabled. Never infer a cap from prompt prose — the deterministic validator and execution-time constraint engine are the authority.
- **A survived failure is logged, never silent.** In the money paths an `except` that keeps going logs a warning (side path) or an error (books, a proposal or a stop could be wrong) with the desk and ticker on the module logger (`from logging_setup import get_logger`), not a `print`. Unknown is not clean: a check that could not run raises the desk alert (`unified_analysis._ledger_alert`), and alert helpers must never raise over the original error. Narrow a catch only when the narrower types are all the code can raise.
- **Evaluation is append-only evidence, not trading authority.** `evaluation_runtime.py` observes facts only after their owning lifecycle step; failures must log loudly but never change analysis, approval, execution, journal, or ingest semantics. Never hand-edit `evaluation/ledger.jsonl`, reuse a stable event ID for different facts, fabricate historical cycles, or let telemetry run before a book write is durable.
- `save_snapshot` must drop today's existing row before computing day P&L (else repeat updates zero it out).
- `stale_alerts` must load from the tracker file even when `fetch_prices=False`.

## Caching
- **Never add a disk cache without `cache_layer.cache_key()` + `CacheLogger`.** Ad-hoc caches caused multiple silent-staleness bugs.
- **yfinance footguns:** never pass `session=` to `yf.download()` (curl_cffi, yfinance ≥0.2.50); always read OHLCV via `price_layer` (`daily_bars`, `interval_bars`, `live_bars`; never `yf.download` directly); `.info` needs a 5s per-ticker timeout or scans hang.

## Market data (review phase 9)
- **`price_layer.py` is the one way to ask for market data;** `price_sanity.py` holds the "price looks wrong" rules. The layer owns no cache and adds no decision: it wraps `yf_session`'s cache and guards, Public.com's market-closed skip (`live_quotes`), the benchmark guards and the day-change write guard (`session_change`). `portfolio_state` re-exports the moved names, so old imports still work; new code imports from the layer.
- **The four bands are different on purpose.** 0.5-2x (Yahoo close vs own prior, drops the tick), 0.7-1.3x (fill vs prior close, blocks the fill), 0.85-1.15x (Public vs Yahoo for a mark), +/-2% (Public vs Yahoo for a fill or decision). Comparison forms matter too: NaN reads as in band under `outside` and out of band under `contains`.
- **Still outside the layer, deliberately:** the bar store (scan only), the scan's two Public.com calls (no market-closed guard; moving them changes MAX2's off-session scan, so it is Greg's call), `Ticker.news`, ETF `funds_data`, and `scripts/archive/`. The list is enforced by `scripts/tests/test_price_layer_boundary.py`.
- **`scripts/tests/test_price_layer_pins.py` stubs Yahoo itself and never imports the layer,** so it can be replayed on older code to prove a move changed nothing. Keep it that way.

## Scans & perf
- `SCAN` → `watchlist_manager.update_watchlist(run_discovery=True)`. `run_all_scans` unconditionally `return self._score_all_universe()` in `stock_discovery.py` — grep for it, the line number moves; the "5 scan types" block below it is dead code. The system runs **score-all mode only** — the 5 scan types never execute. Warm scan ~12s.
- Remaining slowness is yfinance throttling on cold fetches. `SCAN_CONCURRENCY` (default 1, set in `api/routes/discovery.py`) is a process-wide semaphore so portfolios don't stampede Yahoo.
- API can be OOM-killed during heavy scans — restart: `uvicorn api.main:app --host 127.0.0.1 --port 8001`. **Bind 127.0.0.1, never 0.0.0.0** (audit 9.1): the API has no auth and every money route is unauthenticated, so `0.0.0.0` exposes them to the LAN.
- **The Vite dev server must bind 127.0.0.1 too — set in `dashboard/vite.config.ts` (`server.host`), not by the absence of a `--host` flag.** A `server.host: true` there re-exposes every unauthenticated money route to the LAN through the `/api` proxy. Binding the API to 127.0.0.1 buys nothing if a wide-open proxy sits in front of it.

## Worktrees (you now run parallel Claudes)
- **Removing a worktree does NOT stop its uvicorn.** A stale API process from a deleted worktree keeps answering with stale/missing data. `kill` it explicitly (`lsof -p <pid> | grep cwd` to find it) before/after `wt rm`.
- **Git safety:** never `git stash`/`reset --hard`/`checkout` a different ref here — **including inside debug one-liners** (a `git stash -q` in a lint-triage one-liner silently reverted live configs + ate uncommitted wiring; `-q` on state-changing git is how violations become invisible). For "is this pre-existing?" checks use `git show HEAD:<path>` or `git diff`.
- `data/portfolios/{id}/*.csv`/`*.jsonl` are **gitignored, NOT tracked** — only each portfolio's `config.json` is in git. The books have **no version history at all**, so any destructive operation on them is unrecoverable. Copy files aside before editing runtime data; `git show <sha>:<path>` only works for config.json.

## Learning pipeline
- Factor scores are stored on each BUY; post-mortems on each SELL (`post_mortems.csv`). Learning is **shadow-only** — `bayesian_weights` / `factor_learning` may write `learning/weight_candidates.json` but **must never mutate `config.json`**. Cross-DNA transfer is off.
- **Promoting a shadow weight, transitioning an observation state, or touching `evaluation/ledger.jsonl`? Load the `learning-governance` skill first** — a `PROMOTED` string is not authority and a green hash chain without valid lifecycle semantics is insufficient.

## Scoring (constraints only — full model in `stock_scorer.py`)
- 6 factors weighted by `scoring.default_weights` ONLY — `regime_weights` are **NOT** read by the scorer (no live regime-switch; the learner logs per-regime weights to `weight_history.jsonl` for analytics only). Min score threshold: config declares BULL 40 / SIDEWAYS 50 / BEAR 60, **but that is NOT enforced** — `get_min_score_threshold()` collapses the dict to `min()`=40 always, and on the live ai_driven path the threshold only stamps the decision trace (`threshold_applied=`) and filters zero candidates. The real candidate gate is `candidate_gates.composite_min`; read the desk configs for who sets it.
- Fundamental pre-screen rejects negative gross margins, >15% revenue decline, SPACs, and fund vehicles (`security_type.is_fund_like`; per-desk escape hatch `universe.allow_funds`); missing data = permissive.
- **A factor floor is a standing bet that the factor predicts, and factors invert.** Momentum inverted fleet-wide in June 2026 and a hard `price_momentum ≥ 70` gate wired a desk into it. **Before adding, raising, or trusting a candidate gate, load the `factor-efficacy` skill.**
