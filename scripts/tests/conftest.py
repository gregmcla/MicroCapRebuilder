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
      4. Runtime-only roots still bound at import from the repo's `data/`
         (deploy/private-hosted/SCAN-PATH-REPAIR.md: tests redirect them,
         production keeps them). The 2026-10-22 full gate left
         `test_telegram_generation.py`'s analysis slot and Telegram pending
         approval, `test_position_lineage.py`'s `decisions/` directory, and
         live Yahoo bars in the real tree through exactly these; the
         integration execute tests also wrote `risk_adjustments`'
         `.last_known_stops.json` into real `_test_pipeline_*` desks that
         `cleanup_orphans` swept away, so only a directory mtime showed. The
         Telegram modules are redirected only once some test has imported
         them: importing them here would run their `.env` load (and
         telegram_bot's `logging.basicConfig`) for every test. The root
         conftest's session guard catches a lazy import that slips past.

    Every test in this directory gets this for free; no individual test
    needs to remember to isolate these extra seams itself.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    from stock_discovery import StockDiscovery
    import analysis_service
    import decision_trace
    import risk_adjustments
    import score_store
    import yf_session

    monkeypatch.setattr(StockDiscovery, "_disk_cache_loaded", False)
    monkeypatch.setattr(StockDiscovery, "_disk_info_cache", {})
    monkeypatch.setattr(StockDiscovery, "_disk_cache_source", None)
    monkeypatch.setattr(StockDiscovery, "_disk_cache_signature", None)
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")

    # data_files is the canonical path authority (positions, transactions,
    # post-mortems, configs). Left unbridged, tests that seed books under
    # tmp_path were read back from the real tree: test_position_lineage saw
    # live SPCX history and test_dna_genome read no post-mortems at all
    # (mis-diagnosed as expired fixture dates). Same bridge as
    # tests/integration/conftest.py and the hosted runner.
    import data_files
    monkeypatch.setattr(data_files, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(data_files, "CONFIG_FILE", tmp_path / "config.json")

    monkeypatch.setattr(analysis_service, "DATA_DIR", tmp_path)
    monkeypatch.setattr(analysis_service, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(decision_trace, "_DATA_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(risk_adjustments, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(yf_session, "_CACHE_DIR", tmp_path / "yf_cache")
    if "telegram_notifier" in sys.modules:
        monkeypatch.setattr(sys.modules["telegram_notifier"], "_PENDING_DIR", tmp_path / "telegram" / "pending")
        monkeypatch.setattr(sys.modules["telegram_notifier"], "_PORTFOLIOS_DIR", tmp_path / "portfolios")
    if "telegram_bot" in sys.modules:
        monkeypatch.setattr(sys.modules["telegram_bot"], "_PENDING_DIR", tmp_path / "telegram" / "pending")

    return tmp_path


@pytest.fixture(autouse=True)
def _isolate_journal_dispatch(monkeypatch):
    """No detached process may escape pytest's patched roots/provider clients.

    Dispatch contract tests patch subprocess.Popen directly and call the saved
    real scheduler; reconciliation tests exercise the worker synchronously.
    """
    import journal_finalizer
    monkeypatch.setattr(journal_finalizer, "schedule_pending", lambda _pid: None)
