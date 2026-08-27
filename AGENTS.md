# AGENTS.md — MicroCapRebuilder

These instructions apply to the whole repository. A nested `AGENTS.md` adds
directory-specific guidance. Read `PROJECT_STATE.md` before substantial work and
update it after meaningful repository changes.

## System boundary

- This is an adaptive multi-portfolio **simulation** system. Each desk has one
  canonical ledger. There is no paper/live toggle and no broker execution path.
- Portfolio lifecycle (`active`, `incubating`, `paused`, `retired`) lives only in
  `data/portfolios.json`, accessed through `portfolio_registry.py`. Do not add
  lifecycle keys to desk configs.
- The canonical workflow is `mcr analyze` -> human approval in Telegram or the
  dashboard -> execute. `run_daily.sh` is a hard refusal, not a pipeline.

## Protect the working tree and live state

- Start repository work with `git status --short --branch`. This checkout often
  contains user-owned journal, runtime-data, and career-artifact changes. Treat
  unrelated modifications and untracked files as protected work.
- Never use `git stash`, `git reset --hard`, `git clean`, or checkout a different
  ref in this worktree. Do not broadly stage files. Stage only exact paths the
  user has approved.
- `data/portfolios/{id}/*.csv` and `*.jsonl` are ignored runtime books with no Git
  recovery. Do not delete, overwrite, normalize, or use them for tests. When a
  requested change must touch runtime data, copy the exact file aside first.
- Do not alter trading rules, learning promotions, portfolio state, or execute
  actions unless the user explicitly puts that mutation in scope.

## Run and verify

- Use `python3`, not `python`. Python dependencies and pytest live in `.venv`.
- Full suite: `.venv/bin/python -m pytest tests/ scripts/tests/`.
- Before changing `unified_analysis.py`, `yf_session.py`,
  `screener_provider.py`, `stock_discovery.py`, or the
  `execute_approved_actions` write path, run
  `.venv/bin/python -m pytest tests/integration/ -v`; run it again afterward.
- Run `git diff --check` and focused tests before claiming completion. Report the
  test count from the run just performed rather than copying a historical count.
- After backend changes, restart uvicorn on `127.0.0.1:8001` and verify the
  relevant health or API endpoint. Never bind the unauthenticated API to
  `0.0.0.0`.

## Test isolation — resident safety rule

- `MCR_DATA_DIR` isolates the `.info` cache and `sector_mapping.json` because
  `metadata_cache` resolves them per call. Do **not** pin
  `metadata_cache._PATH_OVERRIDE`; that defeats the per-call contract.
- Reset all four process-wide `StockDiscovery` cache attributes in the isolation
  fixture: `_disk_info_cache`, `_disk_cache_loaded`, `_disk_cache_source`, and
  `_disk_cache_signature`.
- `MCR_DATA_DIR` does **not** isolate `ScoreStore`.
  `score_store.DEFAULT_DATA_DIR` is a module-level constant, and the constructor
  creates a real portfolio directory before any method runs. Patch that constant
  before constructing any `ScoreStore`.
- Before writing, changing, or running tests that touch the shared cache,
  `sector_mapping.json`, `ScoreStore`, or data paths, use the
  `$verifying-changes` skill and follow the verified fixture pattern.

## Load-bearing architecture

- `portfolio_state.py` is the only trading-data read/write authority. Do not read
  or write trading CSVs directly.
- For AI-driven desks, `ai_allocator.py` replaces mechanical Layers 2-4. The LLM
  provider is per desk through `ai_provider` and `llm_provider.py`; do not assume
  every desk uses Claude.
- The local Parquet bar store is a scan-only cache. It must never serve live
  execute, stop/target, risk, benchmark, or macro decision paths. Keep store
  access in `StockDiscovery._load_universe_from_store()` rather than threading it
  through shared download helpers.
- Never open `stock_info_cache.pkl` or `sector_mapping.json` directly. Use
  `metadata_cache`, which owns locking and merge-before-write behavior.
- `fetch_prices_batch()` returns
  `(prices, failures, prev_closes, today_closes)`. `prices` and `failures` must
  partition the requested tickers; do not restore piecemeal failure reporting.

## Execution and learning invariants

- `execute_approved_actions` state writes are atomic. Keep positions,
  transactions, and daily snapshots inside `_atomic_state_writes(portfolio_id)`,
  and save transactions before mutating positions.
- Execution must fetch current prices and preserve the existing cross-source
  price check. Never route the local historical store into execution.
- Evaluation is append-only evidence, not trading authority. Telemetry failures
  must not change analysis, approval, execution, journal, or ingest behavior.
- Learning is shadow-only and must never mutate desk `config.json`. Before
  changing promotion state, observation lifecycle, or `evaluation/ledger.jsonl`,
  use `$learning-governance`.
- Before adding, raising, removing, or relying on a factor gate, use
  `$factor-efficacy` and refresh the report; historical factor verdicts are not
  current readings.

## Read before assuming

- Source and current tests override documentation and memories when they differ.
- Read desk configs rather than inferring current portfolio settings from prose.
- For dashboard work, follow `dashboard/AGENTS.md` in addition to this file.
