import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def _isolate_data_dir(tmp_path, monkeypatch):
    """Autouse, whole-directory data isolation for every test under
    scripts/tests/.

    A 2026-07-23 incident (full writeup: .superpowers/sdd/task-10-report.md)
    overwrote the real ~30MB `data/yf_cache/stock_info_cache.pkl` with an
    empty dict during test development, and separately left a stray empty
    `data/portfolios/test_desk_warm/` directory behind — because
    `MCR_DATA_DIR` alone does not isolate everything the scan path touches.
    The fix (`tests/integration/test_store_scan.py`'s `_isolate_store`
    fixture) was applied to ONE test file; this hoists the same isolation
    here so it's structural for the whole directory instead of opt-in per
    file — a review found other tests (e.g.
    `test_score_first_watchlist.py::test_score_all_uses_portfolio_config_weights`)
    still mutating the real tree (`data/portfolios/test-port/.scan_health.json`).

      1. `MCR_DATA_DIR` -> tmp_path. `market_store.py`, `scan_health.py`, and
         `ingest_daily.py` all resolve their data dir from this env var
         per-call, so the env var alone isolates them.
      2. The shared `.info` disk cache. This USED to be
         `StockDiscovery._INFO_DISK_CACHE_DIR` / `._INFO_DISK_CACHE_FILE`,
         class attributes fixed at IMPORT time from a hardcoded `DATA_DIR` and
         therefore not `MCR_DATA_DIR`-aware — the seam behind the incident
         above. `scripts/metadata_cache.py` now owns the file and resolves its
         path per call from `MCR_DATA_DIR`, so (1) covers it. We deliberately
         do NOT pin `metadata_cache._PATH_OVERRIDE` here: that would freeze
         the path and defeat any test that re-points `MCR_DATA_DIR` later,
         contradicting the per-call contract. The override is for focused unit
         tests; the backstop is metadata_cache's refusal to open the real
         production cache anywhere inside a pytest process, collection
         included. `_disk_cache_loaded` / `_disk_cache_source` /
         `_disk_cache_signature` / `_disk_info_cache` remain class-level
         state that persists across instances within a process, so they're
         still reset here.
      3. `score_store.ScoreStore.__init__` creates
         `<DEFAULT_DATA_DIR>/portfolios/{id}/` unconditionally (`mkdir` runs
         in the constructor, before `save_scores` is ever called) from a
         hardcoded module-level `DEFAULT_DATA_DIR` — also not
         `MCR_DATA_DIR`-aware.

    Every test in this directory gets this for free; no individual test
    needs to remember to isolate these two extra seams itself.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    from stock_discovery import StockDiscovery
    import score_store

    monkeypatch.setattr(StockDiscovery, "_disk_cache_loaded", False)
    monkeypatch.setattr(StockDiscovery, "_disk_info_cache", {})
    monkeypatch.setattr(StockDiscovery, "_disk_cache_source", None)
    monkeypatch.setattr(StockDiscovery, "_disk_cache_signature", None)
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")

    return tmp_path


@pytest.fixture(autouse=True)
def _isolate_journal_dispatch(monkeypatch):
    """No detached process may escape pytest's patched roots/provider clients.

    Dispatch contract tests patch subprocess.Popen directly and call the saved
    real scheduler; reconciliation tests exercise the worker synchronously.
    """
    import journal_finalizer
    monkeypatch.setattr(journal_finalizer, "schedule_pending", lambda _pid: None)
