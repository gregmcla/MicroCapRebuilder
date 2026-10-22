#!/usr/bin/env python3
"""The fundamentals-only maintenance mode — what it does, and what it must never do.

Draining the metadata backlog through the full `ingest()` costs a 4,895-ticker
bar re-download for work that touches a different cache entirely. This mode
lifts out the fundamentals phase. The risk it introduces is not that it fails
loudly — it is that it quietly grows a second copy of behaviour that already
exists (its own slice arithmetic, its own writer, its own lock), which then
drifts from the one `ingest()` uses.

So these tests are mostly negative: they assert the bar path is unreachable,
that no portfolio file is opened for writing, and that the shared pieces are
genuinely the shared pieces rather than lookalikes. Every test is hermetic —
MCR_DATA_DIR is redirected to tmp_path and every fetch is injected, so nothing
here touches the production cache or the network.

Scope note, so the written-file assertions below are not read as a stronger
claim than they make: every test passes an explicit `tickers` list, which
skips `fleet_universe()` entirely. A DEFAULT-scope run additionally refreshes
`data/universe_cache.json`, the gitignored ticker-list cache that
`universe_provider` rewrites whenever today's scan universe is resolved — the
same write the nightly `ingest()` and every scan already perform through the
same call. It carries only ticker lists and counts. These tests deliberately
do not cover it: it is pre-existing shared behaviour of the scope builder, not
of this mode.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import fundamentals_debt as fd

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "ingest_daily.py"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Redirect every shared path at once: data root, ingest lock, catch-up."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MCR_INGEST_LOCKDIR", str(tmp_path / "ingest.lock"))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily
    return ingest_daily, tmp_path


# ── it refreshes, and reuses the shared machinery ──────────────────────────

def test_refreshes_metadata_and_records_the_debt_block(isolated):
    ingest_daily, tmp_path = isolated
    universe = [f"T{i:04d}" for i in range(50)]
    calls = []

    log = ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (calls.append(t) or {"sector": "Tech"}))

    assert log["mode"] == "fundamentals_only"
    assert log["requested"] == 50
    assert log["fundamentals_refreshed"] == 50 == len(calls)
    assert log["cache_persisted"] is True
    debt = log["fundamentals_debt"]
    assert debt["attempted"] == 50 and debt["failed"] == 0
    assert debt["stale_in_universe"] == 50      # all absent before the run
    assert debt["remaining_stale"] == 0


def test_uses_the_shared_debt_bounds_not_a_private_copy(isolated):
    """The 400/600 bounds must come from fundamentals_debt, not be re-declared."""
    ingest_daily, _ = isolated
    universe = [f"T{i:05d}" for i in range(1200)]   # backlog far above the cap
    calls = []

    log = ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (calls.append(t) or {"sector": "T"}))

    assert len(calls) == fd.DEFAULT_BATCH == 400, "operational batch not honoured"
    assert len(calls) <= fd.HARD_MAX_BATCH == 600
    assert log["fundamentals_debt"]["batch"] == 400
    assert log["fundamentals_debt"]["configured_batch"] == 400


def test_targets_are_deterministic_and_oldest_first(isolated):
    """Two runs over the same cold cache must pick the same names, in order."""
    ingest_daily, _ = isolated
    universe = [f"T{i:04d}" for i in range(900)]

    first = []
    ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (first.append(t) or {}))   # {} => no write

    second = []
    ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (second.append(t) or {}))

    assert first == second, "selection is not reproducible"
    assert first == sorted(universe)[:400], "not deterministic oldest-first"


def test_successive_batches_advance_through_the_backlog(isolated):
    """Refreshed names stop being selected, so batch 2 gets fresh work."""
    ingest_daily, _ = isolated
    universe = [f"T{i:04d}" for i in range(900)]

    b1 = []
    ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (b1.append(t) or {"sector": "T"}))
    b2 = []
    log2 = ingest_daily.fundamentals_only(
        tickers=universe,
        fetch_info=lambda t, timeout=5.0: (b2.append(t) or {"sector": "T"}))

    assert not set(b1) & set(b2), "batch 2 re-fetched batch 1's names"
    assert log2["fundamentals_debt"]["stale_in_universe"] == 500   # 900 - 400
    assert log2["fundamentals_debt"]["remaining_stale"] == 100


# ── it must never touch bars or portfolio state ────────────────────────────

def test_never_invokes_the_bar_download_path(isolated, monkeypatch):
    """cached_download / market_store writes / corp-action heal are unreachable."""
    ingest_daily, _ = isolated
    import market_store as ms

    def explode(*a, **kw):
        raise AssertionError("bar path reached from fundamentals-only mode")

    monkeypatch.setattr(ingest_daily, "cached_download", explode)
    monkeypatch.setattr(ingest_daily, "detect_adjustment", explode)
    monkeypatch.setattr(ms, "write_bars", explode, raising=False)
    monkeypatch.setattr(ms, "read_bars", explode, raising=False)
    monkeypatch.setattr(ingest_daily, "ingest", explode)

    log = ingest_daily.fundamentals_only(
        tickers=[f"T{i:03d}" for i in range(20)],
        fetch_info=lambda t, timeout=5.0: {"sector": "Tech"})
    assert log["fundamentals_refreshed"] == 20


def test_record_omits_bar_fields_rather_than_reporting_them_as_zero(isolated):
    ingest_daily, _ = isolated
    log = ingest_daily.fundamentals_only(
        tickers=["AAA", "BBB"], fetch_info=lambda t, timeout=5.0: {"sector": "T"})
    for key in ("covered", "healed", "quarantined", "holes_filled", "throttled"):
        assert key not in log, f"{key} would read as a failed bar ingest"


def test_writes_no_bar_store_and_no_portfolio_file(isolated):
    ingest_daily, tmp_path = isolated
    ingest_daily.fundamentals_only(
        tickers=[f"T{i:03d}" for i in range(10)],
        fetch_info=lambda t, timeout=5.0: {"sector": "Tech"})

    assert not list(tmp_path.rglob("*.parquet")), "bar data written"
    assert not (tmp_path / "portfolios").exists(), "portfolio dir created"
    for pattern in ("positions.csv", "transactions.csv", "watchlist.jsonl",
                    "journal.md", "daily_snapshots.csv"):
        assert not list(tmp_path.rglob(pattern)), f"{pattern} written"
    # Exactly the intended surfaces, and nothing else. Scoped to the
    # EXPLICIT-tickers path: `fleet_universe()` is not called here, so
    # `universe_cache.json` is legitimately absent from this set. A
    # default-scope run would also refresh it (see the module docstring).
    written = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    assert written <= {"stock_info_cache.pkl", "stock_info_cache.pkl.lock",
                       "ingest_log.jsonl"}, f"unexpected writes: {written}"


def test_does_not_import_portfolio_state():
    """The module that fetches prices and writes stale trackers stays out."""
    out = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r);"
         "import ingest_daily;"
         "print('portfolio_state' in sys.modules)" % str(REPO / "scripts")],
        capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().endswith("False"), out.stdout + out.stderr


# ── failure modes fail closed ──────────────────────────────────────────────

def test_lock_contention_refuses_to_run(isolated):
    ingest_daily, tmp_path = isolated
    with ingest_daily.ingest_lock():
        with pytest.raises(ingest_daily.IngestLockBusy):
            with ingest_daily.ingest_lock():
                pass


def test_lock_is_released_even_when_the_body_raises(isolated):
    ingest_daily, tmp_path = isolated
    lockdir = ingest_daily._ingest_lock_dir()
    with pytest.raises(ValueError):
        with ingest_daily.ingest_lock():
            raise ValueError("boom")
    assert not lockdir.exists(), "lock leaked after an exception"
    with ingest_daily.ingest_lock():          # re-acquirable
        pass


def test_cache_write_failure_is_surfaced_not_swallowed(isolated, monkeypatch):
    """A failed persist must NOT report as a clean refresh."""
    ingest_daily, _ = isolated
    import metadata_cache
    monkeypatch.setattr(metadata_cache, "save_info_cache", lambda *a, **kw: False)

    log = ingest_daily.fundamentals_only(
        tickers=["AAA", "BBB"], fetch_info=lambda t, timeout=5.0: {"sector": "T"})

    assert log["cache_persisted"] is False
    assert log["fundamentals_debt"]["persisted"] is False
    assert log["fundamentals_debt"]["remaining_stale"] == 2


def test_provider_failures_are_counted_and_do_not_persist_junk(isolated):
    ingest_daily, _ = isolated
    universe = [f"T{i:03d}" for i in range(10)]
    log = ingest_daily.fundamentals_only(
        tickers=universe, fetch_info=lambda t, timeout=5.0: {})   # everything fails

    assert log["fundamentals_refreshed"] == 0
    assert log["fundamentals_debt"]["failed"] == 10
    assert log["fundamentals_debt"]["remaining_stale"] == 10
    assert "cache_persisted" not in log, "nothing was dirty; nothing to persist"


# ── the default path is untouched ──────────────────────────────────────────

def test_default_cli_path_still_runs_the_full_ingest(isolated, monkeypatch):
    """No args => ingest() + its record, exactly as before the flag existed."""
    ingest_daily, _ = isolated
    seen = []
    monkeypatch.setattr(ingest_daily, "ingest",
                        lambda: seen.append("ingest") or {"requested": 0})
    monkeypatch.setattr(ingest_daily, "_append_ingest_log",
                        lambda record: seen.append("record"))
    monkeypatch.setattr(ingest_daily, "run_post_ingest_grading",
                        lambda: seen.append("grade") or {})
    monkeypatch.setattr(ingest_daily, "fundamentals_only",
                        lambda *a, **k: pytest.fail("default path ran the metadata mode"))
    assert ingest_daily.main([]) == 0
    assert seen[:2] == ["ingest", "record"]


def test_cli_help_advertises_the_mode():
    out = subprocess.run([sys.executable, str(SCRIPT), "--help"],
                         capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr
    assert "--fundamentals-only" in out.stdout


def test_cli_exits_75_when_the_lock_is_held(tmp_path, monkeypatch):
    """End-to-end: the real CLI, real lock, no network (universe is empty)."""
    lockdir = tmp_path / "ingest.lock"
    lockdir.mkdir()
    env = dict(os.environ,
               MCR_DATA_DIR=str(tmp_path),
               MCR_INGEST_LOCKDIR=str(lockdir),
               MCR_FUNDAMENTALS_CATCHUP="1")
    env.pop("PYTEST_CURRENT_TEST", None)
    out = subprocess.run([sys.executable, str(SCRIPT), "--fundamentals-only"],
                         capture_output=True, text=True, env=env, timeout=300)
    assert out.returncode == 75, (out.returncode, out.stdout, out.stderr)
    assert "lock_busy" in out.stdout


def test_maintenance_record_is_distinguishable_in_the_log(isolated):
    """A reader must tell a metadata run from a bar run without guessing."""
    ingest_daily, tmp_path = isolated
    log = ingest_daily.fundamentals_only(
        tickers=["AAA"], fetch_info=lambda t, timeout=5.0: {"sector": "T"})
    ingest_daily._append_ingest_log(log)

    line = json.loads(
        (tmp_path / "market_store" / "meta" / "ingest_log.jsonl")
        .read_text().splitlines()[-1])
    assert line["mode"] == "fundamentals_only"
    assert "ts" in line, "debt accrual reads this timestamp"
    assert "covered" not in line
