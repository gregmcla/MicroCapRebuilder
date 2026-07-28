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
      2/3. The two extra non-MCR_DATA_DIR-aware seams: the shared metadata
         cache and score_store.ScoreStore's constructor mkdir — same patches
         as scripts/tests/conftest.py.

    UPDATED (metadata-cache seam, Stage 0): the disk `.info` cache is no
    longer owned by StockDiscovery class attributes. `scripts/metadata_cache.py`
    owns it and resolves its path per call from MCR_DATA_DIR, so (1) above
    isolates it on its own — deliberately NOT via `_PATH_OVERRIDE`. Pinning
    the override here would freeze the path for the whole test and silently
    defeat any fixture that legitimately re-points MCR_DATA_DIR afterwards
    (tests/integration's `seed_portfolio` does exactly that), which
    contradicts the per-call contract the seam exists to enforce.
    `_PATH_OVERRIDE` is reserved for focused unit tests that want one fixed
    directory. The backstop is inside metadata_cache: it REFUSES to open the
    real production cache anywhere inside a pytest process, collection
    included — so a fixture regression fails loudly instead of emptying the
    33 MB file again.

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

    monkeypatch.setattr(StockDiscovery, "_disk_cache_loaded", False)
    monkeypatch.setattr(StockDiscovery, "_disk_info_cache", {})
    monkeypatch.setattr(StockDiscovery, "_disk_cache_source", None)
    monkeypatch.setattr(StockDiscovery, "_disk_cache_signature", None)
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")

    return tmp_path
