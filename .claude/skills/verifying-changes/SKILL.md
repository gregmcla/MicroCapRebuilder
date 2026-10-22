---
name: verifying-changes
description: Test isolation contract for MicroCapRebuilder. Load before writing, fixing, or running any test that touches the shared .info cache, sector_mapping.json, ScoreStore, or data/ paths — MCR_DATA_DIR alone is NOT sufficient for ScoreStore. Also covers current suite coverage gaps and what to do when a test run has corrupted real data.
---

# Verifying changes — the isolation contract

An incompletely-isolated test run has already overwritten the real ~30MB
`data/yf_cache/stock_info_cache.pkl` with an empty dict (Phase 3.10; writeup in
`task-10-report.md`). These are the rules that close that hole.

**The failure mode is knowing half of it.** "Isolate with `MCR_DATA_DIR`" is
true for the `.info` cache and the sector map, and false for `ScoreStore`. Half
the rule reads as the whole rule and the fixture looks correct.

`tests/integration/test_store_scan.py`'s `_isolate_store` fixture is the
verified reference implementation. Copy it rather than reinventing it, and read
its docstring — it records why each line is there.

## The `.info` cache and sector map — `MCR_DATA_DIR` is canonical

Both are owned **solely** by `scripts/metadata_cache.py`, which resolves its
paths **per call** from `MCR_DATA_DIR`. `market_store.py`, `scan_health.py`, and
`ingest_daily.py` resolve the same way. So the env var alone isolates them.

`StockDiscovery._INFO_DISK_CACHE_DIR` / `_INFO_DISK_CACHE_FILE` **no longer
exist.** They were class attributes fixed at import time from a hardcoded
`DATA_DIR` — exactly what let an incompletely-isolated run clobber the
production cache.

**Do NOT pin `metadata_cache._PATH_OVERRIDE` as a belt-and-braces measure.** The
seam exists, but pinning it **freezes the path and defeats the per-call
contract** — the verified fixture deliberately does not set it. `MCR_DATA_DIR`
is canonical. (`_PATH_OVERRIDE` is for the narrow case of redirecting the cache
independently of `MCR_DATA_DIR`; if you reach for it, know why.)

### The process-wide guard

`metadata_cache` **refuses to open the production cache anywhere inside a pytest
process, collection included.** The check is:

```python
bool(os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in sys.modules
```

`PYTEST_CURRENT_TEST` alone is **not** enough — pytest sets it per test, so it
is unset during collection and in module-level code. `"pytest" in sys.modules`
covers the whole process lifetime. Escape hatch: `MCR_ALLOW_REAL_CACHE=1`, set
deliberately and never in a fixture. The point is that a fixture regression
fails loudly instead of silently.

### Class-level state still persists

`StockDiscovery._disk_info_cache`, `_disk_cache_loaded`, `_disk_cache_source`,
and `_disk_cache_signature` are class-level and survive across instances within
a process. Reset all four in the fixture, or one test's cache leaks into the
next.

## `ScoreStore` — `MCR_DATA_DIR` is NOT sufficient

`score_store.DEFAULT_DATA_DIR` is a **module-level constant**, and
`ScoreStore.__init__` `mkdir`s `<DEFAULT_DATA_DIR>/portfolios/{id}/`
**unconditionally, in the constructor, before `save_scores` is ever called**.
Setting the env var does not reach it, and a bare `patch(...save_scores...)`
does **not** stop the directory being created for real.

**Patch `score_store.DEFAULT_DATA_DIR` directly, before any `ScoreStore` is
constructed.** Do it once at module scope for every test in the file — never
rely on an individual test remembering to.

## Never bypass the seam

Never open `stock_info_cache.pkl` or `sector_mapping.json` directly, in tests or
anywhere else. Writes through `metadata_cache` take an interprocess `flock` and
re-merge on-disk contents first, so the nightly `ingest_daily` slice and a
maintenance backfill can't drop each other's entries. A direct `pickle.dump`
re-introduces the lost-update bug the seam exists to close.

## Legacy runtime roots and the backstops

Several modules still bind a repo-relative `data/` root at import
(deploy/private-hosted/SCAN-PATH-REPAIR.md: tests redirect, production keeps).
Both directory conftests' `_isolate_data_dir` point the runtime-only ones at
`tmp_path`: `analysis_service` slots, `decision_trace`, `risk_adjustments`,
`yf_session._CACHE_DIR`, and the Telegram pending dirs once a test has imported
those modules. A module-level fixture named `_isolate_data_dir` must request the
conftest one (`def _isolate_data_dir(_isolate_data_dir, ...)`); shadowing it
silently drops all of the above.

The repository-root `conftest.py` makes a leak fail loudly: the session fails if
anything under `data/` was added, removed or modified (directory mtimes
included, so create-then-delete shows), and a test that reached Yahoo fails at
teardown even if the code swallowed the error. Fix the leak — redirect the root
in `_isolate_data_dir`, or stub the provider seam (`ai_allocator.get_macro_context`,
`yf.download`, `yf.Ticker`) — never weaken the guard. Integration tests run with
Yahoo offline by default (`_yahoo_offline`); seed data with `mock_bars` and
friends. A cleanup fixture that `rmtree`s a path in the real tree is a leak
being hidden, not isolation.

## Which suite to run

Follow the shared verification policy in repository-root `AGENTS.md` (section
"Run and verify"). Keep the isolation fixtures above regardless of suite size.
Do not infer network isolation from a historical timing or a passed data-path check.

## Known coverage gaps

From the 2026-07-22 audit, not re-run since Phase 3 — treat as a starting point
and re-measure rather than cite. The suite covered the **write** seam well and
the **decide/display** seam barely: `capital_preservation`, `risk_layer`,
`strategy_health`, `factor_learning`, screener pagination, and the fossil-guard
degraded path had no real coverage. Adding a test here is high-value.
