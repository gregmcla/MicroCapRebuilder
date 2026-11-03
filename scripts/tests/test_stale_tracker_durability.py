#!/usr/bin/env python3
"""Regression tests for stale-price-tracker durability (incident 2026-08-26).

`data/portfolios/quiet-strength/stale_prices.json` was found holding 121 bytes
of a 120-byte JSON document — one stray trailing `}`. Two defects combined:

  1. `_save_stale_tracker` used a bare `open(path, "w")`. That truncates in
     place, so two concurrent writers could interleave: the writer finishing
     with the SHORTER payload left the longer one's tail bytes behind.
  2. `_load_stale_tracker` called `json.load` bare. It runs at the top of
     `load_portfolio_state`, before cash or positions are touched, so the
     JSONDecodeError propagated out of every code path for that desk.
     `GET /api/quiet-strength/state` returned 500 and the whole desk blanked.

The same unlocked read-modify-write also lost resets: the desk accumulated
phantom counters (MLI 25, APAM 17, CBZ 15) while every live fetch succeeded,
and its journal flagged "stale-quote flags fired again yet live fetch
succeeded" for four consecutive cycles.

Invariants pinned here:
  - a corrupt or wrong-shaped tracker degrades to {} and never raises
  - a save is atomic: no reader ever observes a spliced hybrid
  - the lock spans load → mutate → save, so concurrent updates cannot lose
    each other's writes (verified with real processes, not a happy path)
"""

import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio_state as ps  # noqa: E402


PID = "durability-desk"


@pytest.fixture
def tracker_file(tmp_path):
    """The desk's real tracker path under the isolated MCR_DATA_DIR.

    The autouse `_isolate_data_dir` fixture already points MCR_DATA_DIR at
    tmp_path, and both `_get_stale_tracker_file` and `portfolio_lock` resolve
    from it per call — so this exercises the genuine path, lock included,
    without touching the live tree.
    """
    path = ps._get_stale_tracker_file(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# ─── Fail-soft loading ──────────────────────────────────────────────────────

def test_trailing_brace_corruption_degrades_instead_of_raising(tracker_file):
    """The exact live byte sequence that took quiet-strength down."""
    tracker_file.write_text(
        '{\n  "MLI": 25,\n  "APAM": 17,\n  "CARG": 1\n}}'
    )
    # Confirm the fixture really is the corruption we saw, not a benign file.
    with pytest.raises(json.JSONDecodeError):
        json.loads(tracker_file.read_text())

    assert ps._load_stale_tracker(PID) == {}


def test_state_load_survives_a_corrupt_tracker(tracker_file, tmp_path, monkeypatch):
    """The load must reach cash/positions, not die at the tracker read.

    This is the invariant that actually matters: the tracker is telemetry,
    and telemetry must never be able to 500 the desk. Pre-fix this raised
    JSONDecodeError out of `load_portfolio_state` and every route with it.

    `data_files.PORTFOLIOS_DIR` is an import-time constant and NOT
    MCR_DATA_DIR-aware, so it is repointed explicitly here — without this the
    desk's config/CSV reads would resolve against the live data tree.
    """
    import data_files

    desk_dir = tmp_path / "portfolios" / PID
    desk_dir.mkdir(parents=True, exist_ok=True)
    (desk_dir / "config.json").write_text(json.dumps({"starting_capital": 50000.0}))
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")

    # Regime detection is unrelated to the tracker and would fetch benchmark
    # bars from Yahoo once the global config resolves to the isolated tree.
    import market_regime
    stub = market_regime.RegimeAnalysis(
        regime=market_regime.MarketRegime.UNKNOWN, benchmark_symbol="N/A",
        current_price=0, sma_50=0, sma_200=0, above_50=False, above_200=False,
        regime_strength="unknown",
    )
    monkeypatch.setattr(ps, "_get_cached_regime_analysis", lambda config=None: stub)

    tracker_file.write_text('{"AAA": 3}}')
    monkeypatch.setattr(ps, "_get_stale_tracker_file", lambda portfolio_id="": tracker_file)

    state = ps.load_portfolio_state(fetch_prices=False, portfolio_id=PID)

    assert state.stale_alerts == {}
    assert state.cash == 50000.0


@pytest.mark.parametrize("payload", ['[1, 2, 3]', '"not a dict"', 'null', '42'])
def test_non_dict_top_level_degrades(tracker_file, payload):
    """Valid JSON of the wrong shape parses, then explodes on .items().

    Validating the top-level type at the read seam keeps that one frame
    later from becoming the same outage.
    """
    tracker_file.write_text(payload)
    assert ps._load_stale_tracker(PID) == {}


def test_corrupt_tracker_is_rewritten_clean_by_the_next_update(tracker_file):
    """Degrading to {} must not be sticky — one good cycle heals the file."""
    tracker_file.write_text('{"AAA": 9}}')

    ps.update_stale_tracker(
        ["AAA"], [], active_tickers=["AAA"], portfolio_id=PID,
    )

    assert json.loads(tracker_file.read_text()) == {"AAA": 1}


def test_unreadable_tracker_logs_loudly(tracker_file, caplog):
    """Fail-soft must never be fail-silent."""
    tracker_file.write_text("{oh no")
    with caplog.at_level("ERROR"):
        assert ps._load_stale_tracker(PID) == {}
    assert any("stale tracker" in r.message.lower() for r in caplog.records), caplog.text


# ─── Atomic writes ──────────────────────────────────────────────────────────

def test_short_write_over_a_long_file_leaves_no_tail_bytes(tracker_file):
    """The corruption signature: a shorter payload over a longer file.

    With truncate-in-place this is exactly how the stray `}` survived. With
    tmp+rename the file is replaced wholesale, so no tail can remain.
    """
    long_tracker = {f"TICKER{i}": i for i in range(40)}
    ps._save_stale_tracker(long_tracker, PID)
    long_size = tracker_file.stat().st_size

    ps._save_stale_tracker({"A": 1}, PID)

    assert tracker_file.stat().st_size < long_size
    assert json.loads(tracker_file.read_text()) == {"A": 1}


def test_save_leaves_no_temp_files_behind(tracker_file):
    ps._save_stale_tracker({"A": 1}, PID)
    leftovers = [p.name for p in tracker_file.parent.iterdir()
                 if p.name.endswith(".tmp")]
    assert leftovers == [], leftovers


def test_readers_never_observe_a_partial_file(tracker_file):
    """Every intermediate state on disk must be parseable.

    os.replace is atomic within a directory, so a reader interleaved with any
    number of writes sees either the whole old file or the whole new one.
    """
    for size in (50, 1, 30, 2, 60):
        ps._save_stale_tracker({f"T{i}": i for i in range(size)}, PID)
        # A reader arriving at this instant must always succeed.
        assert isinstance(json.loads(tracker_file.read_text()), dict)


# ─── Unchanged content is not rewritten ─────────────────────────────────────

def _identity(path):
    st = path.stat()
    return st.st_ino, st.st_mtime_ns


def test_identical_tracker_is_not_rewritten(tracker_file):
    """2026-10-23: every dashboard poll rewrote four desks' stale_prices.json
    with the same bytes. The new mtimes tripped the v14 deploy's
    post-activation state-parity check and forced a rollback."""
    ps._save_stale_tracker({"A": 1}, PID)
    before = _identity(tracker_file)

    ps._save_stale_tracker({"A": 1}, PID)

    assert _identity(tracker_file) == before


def test_changed_tracker_is_still_written(tracker_file):
    ps._save_stale_tracker({"A": 1}, PID)
    before = _identity(tracker_file)

    ps._save_stale_tracker({"A": 2}, PID)

    assert _identity(tracker_file) != before
    assert json.loads(tracker_file.read_text()) == {"A": 2}


def test_all_success_refresh_leaves_an_empty_tracker_untouched(tracker_file):
    """The common GET /state case: every held ticker priced, nothing to record."""
    ps.update_stale_tracker([], ["AAA"], active_tickers=["AAA"], portfolio_id=PID)
    before = _identity(tracker_file)

    ps.update_stale_tracker([], ["AAA"], active_tickers=["AAA"], portfolio_id=PID)

    assert _identity(tracker_file) == before
    assert json.loads(tracker_file.read_text()) == {}


# ─── Locked read-modify-write ───────────────────────────────────────────────

def test_lock_spans_the_whole_cycle_not_just_the_save(tracker_file, monkeypatch):
    """A lock around the save alone still permits last-writer-wins erasure.

    Pin the ordering explicitly: acquire must precede the load, and release
    must follow the save.
    """
    events = []

    import contextlib
    import portfolio_lock as pl

    @contextlib.contextmanager
    def spy_lock(portfolio_id):
        events.append(("acquire", portfolio_id))
        try:
            yield
        finally:
            events.append(("release", portfolio_id))

    real_load = ps._load_stale_tracker
    real_save = ps._save_stale_tracker
    monkeypatch.setattr(pl, "portfolio_lock", spy_lock)
    monkeypatch.setattr(ps, "_load_stale_tracker",
                        lambda pid="": (events.append(("load", pid)), real_load(pid))[1])
    monkeypatch.setattr(ps, "_save_stale_tracker",
                        lambda t, pid="": (events.append(("save", pid)), real_save(t, pid))[1])

    ps.update_stale_tracker(["AAA"], [], active_tickers=["AAA"], portfolio_id=PID)

    names = [e[0] for e in events]
    assert names.index("acquire") < names.index("load"), events
    assert names.index("save") < names.index("release"), events


def _child_increment(data_dir: str, ticker: str, tickers: list) -> None:
    """Run one full update_stale_tracker cycle in a fresh process."""
    os.environ["MCR_DATA_DIR"] = data_dir
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import portfolio_state as child_ps
    child_ps.update_stale_tracker(
        [ticker], [], active_tickers=tickers, portfolio_id=PID,
    )


def test_concurrent_processes_do_not_lose_updates(tracker_file, tmp_path):
    """Real cross-process contention, not a sequential happy path.

    flock is what makes this hold: without it each process reads the same
    basis and the last writer erases the rest. Eight processes each
    increment a distinct ticker; all eight increments must survive, and the
    file must still parse.
    """
    tickers = [f"T{i}" for i in range(8)]
    ps._save_stale_tracker({}, PID)

    ctx = mp.get_context("spawn")
    procs = [
        ctx.Process(target=_child_increment, args=(str(tmp_path), t, tickers))
        for t in tickers
    ]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)

    assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]

    final = json.loads(tracker_file.read_text())
    assert final == {t: 1 for t in tickers}, final


def test_concurrent_reset_is_not_clobbered_by_a_concurrent_increment(tracker_file, tmp_path):
    """The phantom-counter mechanism, pinned.

    A successful fetch pops a ticker; a failing fetch for a DIFFERENT ticker
    increments. Unlocked, the increment's stale basis restores the popped
    entry — which is how counters climbed for weeks while fetches succeeded.
    """
    ps._save_stale_tracker({"WINNER": 5, "LOSER": 5}, PID)
    tickers = ["WINNER", "LOSER"]

    ctx = mp.get_context("spawn")
    reset = ctx.Process(target=_child_reset, args=(str(tmp_path), "WINNER", tickers))
    bump = ctx.Process(target=_child_increment, args=(str(tmp_path), "LOSER", tickers))
    reset.start()
    bump.start()
    reset.join(timeout=60)
    bump.join(timeout=60)

    assert reset.exitcode == 0 and bump.exitcode == 0

    final = json.loads(tracker_file.read_text())
    # WINNER fetched successfully, so it must be gone regardless of ordering.
    assert "WINNER" not in final, final
    assert final["LOSER"] == 6, final


def _child_reset(data_dir: str, ticker: str, tickers: list) -> None:
    os.environ["MCR_DATA_DIR"] = data_dir
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import portfolio_state as child_ps
    child_ps.update_stale_tracker(
        [], [ticker], active_tickers=tickers, portfolio_id=PID,
    )


def test_corrupt_counter_value_does_not_break_increment(tracker_file):
    """A non-int counter (another tearing artefact) must not raise."""
    ps._save_stale_tracker({"AAA": "garbage"}, PID)
    ps.update_stale_tracker(["AAA"], [], active_tickers=["AAA"], portfolio_id=PID)
    assert json.loads(tracker_file.read_text()) == {"AAA": 1}
