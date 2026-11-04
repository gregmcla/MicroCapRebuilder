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
- The canonical workflow is `mcr analyze` -> human approval -> execute. The
  dashboard/CLI is the only operator path (Telegram was removed in review
  phase 4). `run_daily.sh` is a hard refusal, not a pipeline.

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

## Hosted development boundary

- The private VPS is authoritative; the Mac MCR writers are disarmed. Read
  `deploy/private-hosted/DEVELOPMENT.md` before deployment or operational work.
- Local code changes, tests and Git pushes do not authorize deployment, production
  data synchronization, paid calls, job/bot activation or restarting Mac writers.
- Use isolated local fixtures for runtime inspection. The backend restart guidance
  below applies only to an explicitly authorized local development runtime; do not
  restart the preserved Mac production copy to verify a code change.
- Source artifacts exclude data/credentials. Git-tracked desk configs and journals
  are historical development inputs, not the VPS's authoritative runtime state.

## Run and verify

This section is the shared verification policy for Codex and Claude.

- Use `python3`; dependencies and pytest live in `.venv`.
- Documentation and instruction-only changes: inspect the diff, check referenced
  paths and commands, and run `git diff --check`. Run a skill validator for changed
  skills. Application tests and service restarts are unnecessary for prose changes.
- Backend code changes: run affected tests with `.venv/bin/python -m pytest`.
  Use the isolation contract below before running tests that touch data paths.
- Before changing `unified_analysis.py`, `yf_session.py`, `price_layer.py`, `screener_provider.py`,
  `stock_discovery.py`, or the `execute_approved_actions` write path, run
  `.venv/bin/python -m pytest tests/integration/ -v`; verify again afterward.
- Run `.venv/bin/python -m pytest tests/ scripts/tests/` for cross-cutting backend
  changes, shared test-fixture changes, or an explicitly requested full gate.
  This includes integration tests and can satisfy the post-change integration gate.
  Never run full and integration suites concurrently in this worktree.
- Dashboard code changes: run relevant `npm test -- <test-path>` tests,
  `npm run lint`, and `npm run build` from `dashboard/`. For visible or interaction changes,
  inspect the affected flow in the browser and check the console.
- After backend runtime changes, restart uvicorn on `127.0.0.1:8001` and verify the
  relevant health or API endpoint. Never bind the unauthenticated API to `0.0.0.0`.
  Run `scripts/verify_system.py` for operational changes or a requested system
  health audit; check dependency trees when changing dependencies.
- Run `git diff --check` for edits. Report checks actually performed and current
  counts; distinguish failures, skipped checks, and pre-existing problems. Repeat
  passing checks only after new relevant changes or unresolved concerns.

## Completion and autonomy

Complete the requested implementation, relevant verification, and applicable local
runtime inspection. Fix failures caused by the change and rerun affected checks
without asking for approval at each step. Stop when the requested outcome is
verified or a specific blocker requires user input. Unrelated failures do not
expand the task; report them. This permission does not authorize trading-rule,
portfolio-state, learning-promotion, or execution mutations outside the request.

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
- The repository-root `conftest.py` fails the session if a test run changes
  anything under `data/`, and fails any test that reaches Yahoo. Fix the leak in
  `_isolate_data_dir` or stub the provider; never weaken the guard.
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
- Market data goes through `price_layer.py`: bars, live prices, Public.com quotes
  and company info. Price sanity rules live in `price_sanity.py`, one named rule
  per purpose, deliberately different widths. A new direct Yahoo or Public.com
  path fails `scripts/tests/test_price_layer_boundary.py`.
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
