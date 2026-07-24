import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import pytest


@pytest.fixture(autouse=True)
def _isolate_data_dir(tmp_path, monkeypatch):
    """Autouse, whole-suite data isolation (H5, phase3-bar-store final
    review). Mirrors scripts/tests/conftest.py's fixture of the same name —
    see that file's docstring for the full incident writeup
    (.superpowers/sdd/task-10-report.md). Every test under tests/
    (top-level + integration/) gets, for free:

      1. MCR_DATA_DIR -> tmp_path. Everything that resolves its data dir
         from this env var per-call (market_store.py, scan_health.py,
         ingest_daily.py, and most of the app) is isolated by this alone.
         Individual test files/fixtures that already set their own more
         specific MCR_DATA_DIR (e.g. tests/integration's `seed_portfolio`)
         simply overwrite this value — no conflict, monkeypatch composes.
      2/3. The two extra non-MCR_DATA_DIR-aware seams StockDiscovery's disk
         info cache and score_store.ScoreStore's constructor mkdir — same
         patches as scripts/tests/conftest.py.

    Verified empirically before landing: every test under tests/ passed
    unchanged with this fixture active (261/261), and a before/after
    `find data/ -newer <marker>` diff across the full tests/ run showed no
    real data/ file touched by these tests' own logic. (One pre-existing,
    unrelated site-effect was found and left alone — see task-10-report.md:
    portfolio_registry.py's REGISTRY_FILE is a hardcoded, non-MCR_DATA_DIR-
    aware module constant that some portfolio_factory-adjacent integration
    tests touch-and-restore-to-identical-content; confirmed via a baseline
    run WITHOUT this fixture that the touch is pre-existing, not something
    this fixture causes, and out of this task's named scope.)
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    from stock_discovery import StockDiscovery
    import score_store

    cache_dir = tmp_path / "yf_cache"
    monkeypatch.setattr(StockDiscovery, "_INFO_DISK_CACHE_DIR", cache_dir)
    monkeypatch.setattr(StockDiscovery, "_INFO_DISK_CACHE_FILE", cache_dir / "stock_info_cache.pkl")
    monkeypatch.setattr(StockDiscovery, "_disk_cache_loaded", False)
    monkeypatch.setattr(StockDiscovery, "_disk_info_cache", {})
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")

    return tmp_path
