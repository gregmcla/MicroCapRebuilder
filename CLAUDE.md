# CLAUDE.md — MicroCapRebuilder (GScott)

Adaptive multi-portfolio trading system. Python backend (`scripts/`) + FastAPI (`api/`) + React/Vite dashboard (`dashboard/`). **LIVE mode** (`mode` key in config.json; `paper_trading.enabled` is a legacy field — ignore it). General working defaults live in `~/.claude/CLAUDE.md`; this file is authoritative for MicroCapRebuilder-specific safety, verification, and operational rules. **Read `PROJECT_STATE.md` first and update it after meaningful work.**

## Run it
- **python3, not python.** API port **8001** (8000 conflicts with another project). Tests: run via `.venv/bin/python -m pytest` (deps live in `.venv`, not the system python3).
- Dashboard: `./run_dashboard.sh` (API 8001 + Vite 5173). Daily pipeline: `./run_daily.sh`.
- Health: `curl -s http://localhost:8001/api/health`
- After any backend change, restart uvicorn automatically — never ask the user to do it.

## Verify (run before claiming done)
- Full suite: `.venv/bin/python -m pytest tests/ scripts/tests/` — must be fully green before claiming done. The suite grows every phase; take the count from the run you just did, never from a number written in a doc. NOTE (2026-07-22 audit, not yet re-run post-Phase-3): the suite covers the *write* seam well and the *decide/display* seam barely — 0 of the audit's 5 Tier-0 findings would be caught; `capital_preservation`, `risk_layer`, `strategy_health`, `factor_learning`, screener pagination, and the fossil-guard degraded path have no real coverage.
- **Touching `unified_analysis.py`, `yf_session.py`, `screener_provider.py`, `stock_discovery.py`, or the `execute_approved_actions` write path? Run `python3 -m pytest tests/integration/ -v` FIRST.** The full integration suite guards known production regressions (phantom sells, double-execute race, cash double-count, stale-price filter, atomic rollback, score-neutrality/zero-network/degraded-mode for the local bar store — `tests/integration/test_store_scan.py`). Hermetic, ~15-18s, all externals mocked — **no real network calls and no real ingest in any test.**
- **Testing anything that touches `StockDiscovery`'s disk `.info` cache or `ScoreStore`?** Both have paths/state that are NOT `MCR_DATA_DIR`-aware (`StockDiscovery._INFO_DISK_CACHE_DIR/_FILE` are class attributes fixed at import time; `score_store.DEFAULT_DATA_DIR` is a module-level constant, and `ScoreStore.__init__` `mkdir`s a real portfolio dir before any method runs). An incompletely-isolated test run overwrote the real ~30MB `data/yf_cache/stock_info_cache.pkl` with an empty dict during Phase 3.10 development — see `tests/integration/test_store_scan.py`'s `_isolate_store` fixture for the pattern (patch the class attrs / module constant directly; setting `MCR_DATA_DIR` alone is not enough for these two).

## Architecture — the load-bearing rules
- **Single source of truth: `portfolio_state.py`.** `load_portfolio_state(fetch_prices=True, portfolio_id=...)` → `PortfolioState`. No direct CSV reads/writes for trading data — everything goes through it.
- **AI makes the calls.** For ai_driven portfolios, `ai_allocator.py` replaces mechanical Layers 2-4 (calls Claude, validates stop/take_profit, returns ReviewedAction). All active portfolios are ai_driven — the mechanical path is effectively dead code.
- **Live path (all desks ai_driven):** `mcr analyze` → `analysis_service` → `run_unified_analysis` → `_run_ai_driven_analysis` → Telegram approve → `execute_approved_actions()`. `run_unified_analysis` **returns early** at its `return _run_ai_driven_analysis(...)` call — grep for that, the line number moves. The old "`load_portfolio_state` → `execute_sells` → `pick_from_watchlist` → `update_positions`" chain is the **retired `run_daily.sh` legacy path** — NOT in cron, not run on any live desk (verified 2026-07-22 audit). Everything downstream of that early return (Layers 2-4, `OpportunityLayer`, `CompositionLayer`, `RiskManager`, `ExecutionSequencer`) is dead for ai_driven desks — which is why ~50 config keys read as "declared but unenforced."
- API is a **thin REST layer — no business logic.** One file per route group in `api/routes/`.
- **Local Parquet bar store (`market_store.py`, Phase 3) is a read-only cache for the SCAN, and must NEVER serve the live/execute path.** The nightly single-writer ingest (`ingest_daily.py`) is the only thing that writes it; corporate-action detection (`corporate_actions.detect_adjustment`) heals splits/dividends by re-fetching a ticker's entire stored history rather than blind-appending onto a stale basis.
  - **The `close`/`adj_close` basis contract:** stored `close` is split-adjusted, dividend-UNADJUSTED; `adj_close` is split+dividend adjusted (yfinance's `Adj Close`). `market_store.read_bars_dict()` returns Open/High/Low scaled by the per-row `adj_close/close` ratio and `Close = adj_close` — this reproduces `auto_adjust=True` (every scan consumer's basis) exactly. Get the two columns backwards and a reverse split reads as a momentum breakout on sub-$5 microcaps, exactly where reverse splits are common.
  - **`yf_session.cached_download(..., allow_store=True)` is opt-in, single-ticker only, default `False`.** `risk_layer`'s sell-signal checks, `market_regime`, `execute_approved_actions`, benchmark refresh, and `macro_context` all call `cached_download` WITHOUT `allow_store` — and must always keep doing so. Never add `allow_store=True` to any shared helper `risk_layer` also calls through (it shares `StockScorer`/`_fetch_price_data` with the scan) — that would leak the store into a live decision through a seam nobody's watching. `MCR_STORE_READTHROUGH=0` is a global kill switch back to pure network/disk-cache.
  - **The scan itself never uses the `allow_store` flag at all.** `stock_discovery.StockDiscovery._load_universe_from_store()` bulk-loads via `market_store.read_bars_dict()` directly, as a standalone step before the existing network prewarm — a separate seam, deliberately not threaded through `cached_download`/`_prewarm_cache`/`_fetch_price_data` (those are shared with `risk_layer`). Falls through to the network prewarm when the store is cold/stale/empty, or (per-desk coverage floor, added 2026-07-23) warm globally but covering less than `discovery.store_coverage_floor` (default 50%) of THIS desk's universe.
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
- `fetch_prices_batch()` returns a **4-tuple** `(prices, failures, prev_closes, today_closes)`, period `5d`. (Corrected 2026-07-22: doc said 3-tuple; signature is `tuple[dict,list,dict,dict]`, all 7 call sites unpack 4.) **Footgun:** on a *total* fetch failure (429/timeout/empty frame) `failures` comes back **empty**, not full — callers must test `ticker not in prices`, never rely on the `failures` list alone (see `controls.py` for the correct idiom).
- NaN floats are **truthy** — `float(NaN) or 0` returns NaN. Use `math.isnan()`; cross-portfolio float fields go through the overview `_f()` helper.
- AI JSON responses need cleaning: strip markdown fences, find JSON boundaries, drop trailing commas.

## Execution invariants (breaking these corrupts trade data)
- `execute_approved_actions` writes are **atomic** — the whole save block is wrapped in `_atomic_state_writes(portfolio_id)` (snapshots positions/transactions/daily_snapshots, restores all 3 on any exception). Never add a write to those files outside the `with` block.
- **Save transactions BEFORE mutating positions.**
- `execute_approved_actions` fetches **live prices** at execute time (corrects stale yfinance cache); stop/target % distances are rescaled, not lost. Cross-source check (Public.com vs yfinance, 5% tolerance) is mandatory — guards the INTC stale-price incident.
- `max_positions` enforcement is **opt-in** per portfolio (`enforce_max_positions: true`). Without it, Claude's BUY list passes unfiltered. New portfolios get the flag; old ones were never migrated.
- `OpportunityLayer` must filter held tickers before scoring, and needs `price_map` from scorer results (`state.price_cache` only has held positions).
- `save_snapshot` must drop today's existing row before computing day P&L (else repeat updates zero it out).
- `stale_alerts` must load from the tracker file even when `fetch_prices=False`.

## Caching (Fix 19 — all through `scripts/cache_layer.py`)
- **Never add a disk cache without `cache_layer.cache_key()` + `CacheLogger`.** Ad-hoc caches caused multiple silent-staleness bugs.
- Three caches: yfinance bars (pickle, tiered TTL 4h market / 12h overnight via `bars_ttl()`; `sweep_stale_cache()` bounds the dir, content-validates ticker labels), screener (`screener_cache.{hash}.json`, 24h), refinement (`refinement_cache.{hash}.json`, 7d, auto-invalidates with screener). Hash includes inputs → edit inputs = guaranteed miss.
- Manual bust: `POST /api/{portfolio_id}/cache/invalidate?scope=screener|refinement|all`.
- **yfinance footguns:** never pass `session=` to `yf.download()` (curl_cffi, yfinance ≥0.2.50); always read OHLCV via `from yf_session import cached_download` (never `yf.download` directly); `.info` needs a 5s per-ticker timeout or scans hang.
- A fourth store sits alongside the three above: the **local Parquet bar store** (`market_store.py`, see the Architecture section) — opt-in via `cached_download(..., allow_store=True)`, never the live path. Its own info-adjacent cache (`ingest_daily.fundamentals_slice`, amortized `.info` refresh) writes the SAME `data/yf_cache/stock_info_cache.pkl` file `StockDiscovery._load_disk_info_cache` reads at scan time — merges into it, never clobbers.

## Scans & perf
- `SCAN` → `watchlist_manager.update_watchlist(run_discovery=True)`. **Corrected 2026-07-22:** `run_all_scans` unconditionally `return self._score_all_universe()` at `stock_discovery.py:1319`; the "5 scan types" block below it is dead code. The system runs **score-all mode only** — the 5 scan types never execute. Warm scan ~12s since the 2026-06-26 overhaul (prewarmed 3mo bars passed into `score_stock` — no per-ticker re-download; scoring parallelized; `.info` cached 30d).
- Remaining slowness is yfinance throttling on cold fetches. `SCAN_CONCURRENCY` (default 1) is a process-wide semaphore so portfolios don't stampede Yahoo.
- API can be OOM-killed during heavy scans — restart: `uvicorn api.main:app --host 127.0.0.1 --port 8001`. **Bind 127.0.0.1, never 0.0.0.0** (audit 9.1): the API has no auth and every money route is unauthenticated, so `0.0.0.0` exposes them to the LAN. localhost-only is the correct bind; the dashboard proxies to it locally.

## Worktrees (you now run parallel Claudes)
- **Removing a worktree does NOT stop its uvicorn.** A stale API process from a deleted worktree keeps answering with stale/missing data. `kill` it explicitly (`lsof -p <pid> | grep cwd` to find it) before/after `wt rm`.
- **Git safety:** never `git stash`/`reset --hard`/`checkout` a different ref here — **including inside debug one-liners** (2026-07-05: a `git stash -q` in a lint-triage one-liner silently reverted live configs + ate uncommitted wiring; `-q` on state-changing git is how violations become invisible). For "is this pre-existing?" checks use `git show HEAD:<path>` or `git diff`. NOTE (corrected 2026-07-05): `data/portfolios/{id}/*.csv`/`*.jsonl` are **gitignored, NOT tracked** (`.gitignore:23-25`) — only each portfolio's `config.json` is in git. That's worse, not better: the books have **no version history at all**, so any destructive operation on them is unrecoverable. Copy files aside before editing runtime data; `git show <sha>:<path>` only works for config.json.

## Learning pipeline
- Factor scores stored on each BUY; post-mortems on each SELL (`post_mortems.csv`). **Corrected 2026-07-22 audit:** the live weight writer is `bayesian_weights.update_weights_for_portfolio` (imported into `unified_analysis.py:45` under the misleading alias `_apply_weight_adjustments`), NOT `factor_learning`. It honors `min_trades_for_adjustment: 10` and `weight_floor: 0.05` — but has **no ±5%/cycle cap** (that key is read only by the dead `factor_learning.suggest_weight_adjustments`; observed single-cycle moves up to 9.83pp), there is **no "fast learning at 5"** anywhere in code, and the 40% ceiling is a per-desk `weight_cap` that **max/max2 override to 0.55**. `factor_learning.py`'s FACTOR INTELLIGENCE block that reaches the prompt ranks factors by a statistic anti-correlated with actual predictive power — treat it as unreliable.

## Factor efficacy — does a factor still work? (`scripts/factor_efficacy.py`, 2026-07-23)
- **A factor floor is a standing bet that the factor predicts.** Momentum inverted the week of 2026-06-22 (max's top price_momentum decile: −5.5% alpha at 10d, IC −0.075) and max's `price_momentum ≥ 70` gate hard-wired the desk into it — gated top-20 −1.83% alpha vs −0.53% ungated, survivors 32-40% → 5.6-12.8% of the board. That was the "afraid to buy."
- `compute_efficacy(portfolio_id)` measures each factor's IC vs **benchmark-relative** forward returns. **Never use raw returns** — in a down tape every factor looks inverted. Cached/**batched** bars only (per-ticker `cached_download` MISSES scan-universe names: the scan prewarms with a batch call, so 600 tickers = 600 round-trips).
- `apply_candidate_gates(candidates, config, efficacy=None)` **suspends** the floor on an `INVERTED` factor. Fail-open is to **ARMED** — absent/None/malformed efficacy enforces every gate, so a stale report never silently disarms one. `UNKNOWN` also keeps gates armed.
- **Two factor namespaces.** Gate config and a candidate's `factor_scores` use the scorer's public names (`price_momentum`, `earnings_growth`); `daily_scores.jsonl`/ScoreStore use `momentum`, `earnings`. Mapped in exactly one place: `GATE_FACTOR_ALIASES`.
- Surfaces: `mcr factors [--refresh]`, `GET /api/{id}/factor-efficacy`, and the `FACTOR EFFICACY` allocator prompt block. Recompute is **on demand only** — not yet in cron.
- A verdict describes **the tape, not the desk's skill**, and is not permanent — a factor can come back.

## Scoring (constraints only — full model in `stock_scorer.py`)
- 6 factors weighted by `scoring.default_weights` ONLY — `regime_weights` are NOT read by the scorer (no live regime-switch; corrected 2026-07-10; the learner logs per-regime weights to `weight_history.jsonl` for analytics only). Min score threshold: config declares BULL 40 / SIDEWAYS 50 / BEAR 60, **but that is NOT enforced (corrected 2026-07-22):** `get_min_score_threshold()` collapses the dict to `min()`=40 always, and on the live ai_driven path the threshold only stamps the decision trace (`threshold_applied=`) and filters zero candidates. The real candidate gate is `candidate_gates.composite_min`; derive which desks currently set it from their configs rather than this file. Fundamental pre-screen rejects negative gross margins, >15% revenue decline, SPACs, and fund vehicles (`security_type.is_fund_like`; per-desk escape hatch `universe.allow_funds`); missing data = permissive.

## Dashboard invariants
- **Never remove the `ErrorBoundary` in `App.tsx`** — it catches render crashes instead of blanking the page.
- Duplicate tickers across portfolios are real (e.g. APA in 3) — node/position identity is **`ticker:portfolioId`**, never ticker alone.
- `react-resizable-panels` v4 uses `Group`/`Panel`/`Separator` (not `PanelGroup`/`PanelResizeHandle`).
