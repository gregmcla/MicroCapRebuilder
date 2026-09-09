# Repository metrics and verification record

All figures below were measured in the current checkout on **2026-09-01**.

| Metric | Value | Measurement scope / command |
|---|---:|---|
| Git commits | 1,033 | First commit 2025-08-07 through current `HEAD` dated 2026-08-27. |
| Collected tests | 2,021 | `MCR_DATA_DIR=<temporary isolated dir> PYTHONPATH=scripts .venv/bin/python -m pytest --collect-only -q tests/ scripts/tests/` |
| Focused safety regression run | 102 passed | Pipeline, market-gate, phantom-stop, and fetch-failure test files; 12.84 seconds, 60 warnings. |
| Inspected source/test lines | 149,176 | `scripts`, `api`, `dashboard/src`, `tests`, `scripts/tests`; source/test file scope only. |
| Top-level Python scripts | 123 | `scripts/*.py` scope. |
| API route modules | 19 | Python files under `api/routes`. |
| Dashboard TS/TSX files | 89 | `dashboard/src`. |
| Retained decision traces | 238 | `data/portfolios/*/decisions/*.json` at inspection. |
| Per-desk evaluation ledgers | 13 | `data/portfolios/*/evaluation/ledger.jsonl` at inspection. |

## Important interpretation limits

- A test count is not a coverage percentage, performance metric, or production-reliability guarantee.
- Line/module/commit counts are codebase-shape signals, not measured AI-engineering productivity.
- Runtime artifact counts are a snapshot and may change; no claim should imply all traces are complete trade lifecycles.
- The focused tests were run with an isolated temporary `MCR_DATA_DIR`; they did not modify live portfolio state.
