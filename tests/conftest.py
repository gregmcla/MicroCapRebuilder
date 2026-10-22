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
      4. The runtime-only roots still bound at import (analysis slots,
         decision traces, risk-adjustment stop shadows, Telegram pending
         approvals, the yf bar cache) — same patches, and same reasons, as
         scripts/tests/conftest.py.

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
    real data/ file touched by these tests' own logic.

    CLOSED 2026-07-28 (Stage-4 path-isolation prerequisite). The exception this
    comment used to carve out — `portfolio_registry.REGISTRY_FILE`, a hardcoded
    non-MCR_DATA_DIR-aware constant that portfolio_factory-adjacent tests
    touched and restored to identical content — is fixed rather than tolerated.
    Adding mtime to the verification manifest showed the "harmless" touch was
    rewriting the live, git-TRACKED desk registry on every single run; only its
    byte-identity kept it out of `git status`. Two sibling leaks of the same
    class went with it:

      * `portfolio_registry` — `REGISTRY_FILE`/`PORTFOLIOS_DIR` are GONE,
        replaced by per-call `registry_file()` / `portfolios_dir()`.
      * `macro_context._NEWS_CACHE_DIR` -> per-call `news_cache_dir()`. The
        suite had been writing real headlines into `data/news_cache/`, and
        refetching over the network whenever an entry's TTL lapsed.
      * `social_sentiment` DATA_DIR/SOCIAL_CACHE_DIR + its import-time mkdir ->
        per-call `data_dir()` / `social_cache_dir()`.

    All three now resolve from `MCR_DATA_DIR` per call and create directories
    only on write, so (1) above covers them and no test needs to patch a
    constant to be isolated. If you find another module reading a repo-root path
    bound at import, it belongs on this list, not in an exception clause.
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
