#!/usr/bin/env python3
"""Stage 2 — refresh debt, bounded catch-up, and the request-burst ceiling.

The properties that make this safe to run unattended on a laptop that sleeps:
selection is deterministic, a missed run is recovered rather than lost, and no
configuration can produce a burst above the hard ceiling.

Note what is deliberately NOT here: any notion of quarantining a ticker that
fails to fetch. A timeout, a throttle or a provider outage is indistinguishable
from "this symbol is dead", so durable failure state would evict legitimate
names during exactly the outages when the schedule matters most. The ~20 truly
delisted symbols keep consuming a slot per cycle; that waste is accepted and
visible in the logs.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import fundamentals_debt as fd

DAY = 86400
FLEET = 5502          # `requested` from the real 2026-07-27 ingest_log record
NOW = 1_800_000_000.0


def cache_of(n, age_days=1.0, now=NOW, prefix="T"):
    return {f"{prefix}{i:05d}": ({"sector": "Tech"}, now - age_days * DAY)
            for i in range(n)}


def universe_of(n, prefix="T"):
    return [f"{prefix}{i:05d}" for i in range(n)]


# ── the batch formula ──────────────────────────────────────────────────────

def test_batch_is_max_not_sum():
    """`due` and `stale` OVERLAP — summing double-counts the most overdue.

    This is the correction the previous plan got wrong. 200 stale records and
    184 newly-accrued must yield 200, never 384.
    """
    uni = universe_of(300)
    cache = cache_of(300, age_days=1.0)
    for t in uni[:200]:                       # 200 already past TTL
        cache[t] = ({"sector": "Tech"}, NOW - 45 * DAY)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 1 * DAY,
                           now=NOW, configured_batch=400)
    assert debt.stale_in_universe == 200
    assert debt.due == 10                     # ceil(300/30 * 1)
    assert debt.batch == 200, "must be max(due, stale), not due + stale"


@pytest.mark.parametrize("elapsed_days,expected_due", [
    (0, 0), (1, 184), (2, 367), (3, 551), (4, 734), (7, 1284), (14, 2568),
])
def test_due_tracks_elapsed_calendar_time(elapsed_days, expected_due):
    """Normal weekday, weekend gap, missed runs, long outage — all one formula."""
    uni = universe_of(FLEET)
    cache = cache_of(FLEET, age_days=1.0)
    debt = fd.compute_debt(uni, cache=cache,
                           last_success_ts=NOW - elapsed_days * DAY, now=NOW,
                           configured_batch=fd.HARD_MAX_BATCH)
    assert debt.due == expected_due


def test_zero_backlog_still_schedules_accrued_work():
    uni = universe_of(FLEET)
    cache = cache_of(FLEET, age_days=1.0)          # everything fresh
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 1 * DAY,
                           now=NOW, configured_batch=400)
    assert debt.stale_in_universe == 0
    assert debt.batch == debt.due == 184


def test_zero_elapsed_still_drains_backlog():
    """Two runs on the same day: no accrued work, but the backlog is real."""
    uni = universe_of(500)
    cache = cache_of(500, age_days=45.0)           # all stale
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW, now=NOW,
                           configured_batch=400)
    assert debt.due == 0
    assert debt.stale_in_universe == 500
    assert debt.batch == 400                        # clamped by configured batch


def test_partial_backlog_takes_the_larger_term():
    uni = universe_of(FLEET)
    cache = cache_of(FLEET, age_days=1.0)
    for t in uni[:50]:
        cache[t] = ({"sector": "Tech"}, NOW - 90 * DAY)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 3 * DAY,
                           now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert debt.stale_in_universe == 50
    assert debt.due == 551
    assert debt.batch == 551, "due dominates when the backlog is small"


def test_real_backlog_scenario_matches_the_audit():
    """The measured production state: 5,502 universe, 1,903 stale."""
    uni = universe_of(FLEET)
    cache = cache_of(FLEET, age_days=4.0)
    for t in uni[:1903]:
        cache[t] = ({"sector": "Tech"}, NOW - 120 * DAY)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 1 * DAY,
                           now=NOW, configured_batch=fd.DEFAULT_BATCH)
    assert debt.stale_in_universe == 1903
    assert debt.batch == 400, "clamped to the operational batch, not the backlog"


# ── the burst ceiling ──────────────────────────────────────────────────────

def test_no_configuration_can_exceed_the_hard_ceiling():
    for attempted in (601, 5000, 10**9):
        assert fd.resolve_configured_batch(attempted) == fd.HARD_MAX_BATCH


def test_batch_never_exceeds_hard_ceiling_under_any_scenario():
    """Exhaustive over elapsed time AND backlog size — the burst guarantee."""
    uni = universe_of(2000)
    for elapsed in (0, 1, 3, 7, 30, 365, 10_000):
        for stale_n in (0, 500, 2000):
            cache = cache_of(2000, age_days=1.0)
            for t in uni[:stale_n]:
                cache[t] = ({"sector": "T"}, NOW - 200 * DAY)
            debt = fd.compute_debt(uni, cache=cache,
                                   last_success_ts=NOW - elapsed * DAY, now=NOW,
                                   configured_batch=10**6)
            assert debt.batch <= fd.HARD_MAX_BATCH, (elapsed, stale_n)
            assert len(fd.select_targets(uni, debt.batch, cache=cache)) <= fd.HARD_MAX_BATCH


def test_elapsed_is_clamped_to_one_ttl():
    """A Mac off for a year must not compute a year of debt."""
    uni = universe_of(FLEET)
    cache = cache_of(FLEET, age_days=1.0)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW - 365 * DAY,
                           now=NOW, configured_batch=fd.HARD_MAX_BATCH)
    assert debt.elapsed_days == 30.0
    assert debt.due == FLEET


def test_clock_going_backwards_yields_zero_due():
    uni = universe_of(100)
    debt = fd.compute_debt(uni, cache=cache_of(100), last_success_ts=NOW + 5 * DAY,
                           now=NOW, configured_batch=400)
    assert debt.elapsed_days == 0.0 and debt.due == 0


def test_missing_last_success_claims_no_accrued_work():
    """A missing timestamp must not be able to invent a large `due`."""
    uni = universe_of(FLEET)
    debt = fd.compute_debt(uni, cache=cache_of(FLEET, age_days=1.0),
                           last_success_ts=None, now=NOW, configured_batch=400)
    assert debt.elapsed_days == 0.0 and debt.due == 0


@pytest.mark.parametrize("bad", [None, True, False, "abc", -5, 0, [], {}])
def test_bad_configured_batch_falls_back_to_default(bad):
    assert fd.resolve_configured_batch(bad) == fd.DEFAULT_BATCH


# ── determinism ────────────────────────────────────────────────────────────

def test_selection_is_deterministic_and_order_independent():
    uni = universe_of(400)
    cache = cache_of(400, age_days=1.0)
    for i, t in enumerate(uni[:100]):
        cache[t] = ({"sector": "T"}, NOW - (200 + i) * DAY)
    first = fd.select_targets(uni, 50, cache=cache, now=NOW)
    for _ in range(25):
        assert fd.select_targets(list(reversed(uni)), 50, cache=cache, now=NOW) == first
        assert fd.select_targets(sorted(uni, key=lambda x: x[::-1]), 50,
                                 cache=cache, now=NOW) == first


def test_ties_are_broken_by_ticker_not_dict_order():
    """1,835 live records share one write date — timestamp alone is not a sort."""
    same = NOW - 50 * DAY
    cache = {t: ({"sector": "T"}, same) for t in ("ZZZ", "AAA", "MMM", "BBB")}
    picked = fd.select_targets(["ZZZ", "AAA", "MMM", "BBB"], 2, cache=cache, now=NOW)
    assert picked == ["AAA", "BBB"]


def test_unseen_tickers_sort_oldest_of_all():
    cache = {"OLD": ({"sector": "T"}, NOW - 300 * DAY)}
    assert fd.select_targets(["OLD", "NEW"], 1, cache=cache, now=NOW) == ["NEW"]


# ── catch-up coverage ──────────────────────────────────────────────────────

def test_missed_runs_are_recovered_within_one_ttl():
    """Simulate a month of runs where HALF the scheduled days are missed.

    Every ticker must still be refreshed at least once inside its TTL — that
    is the whole promise catch-up makes.
    """
    n = 900
    uni = universe_of(n)
    cache = cache_of(n, age_days=29.0)
    last_success = NOW - 1 * DAY
    now = NOW
    seen = set()
    for day in range(30):
        now += DAY
        if day % 2:                                  # asleep every other day
            continue
        debt = fd.compute_debt(uni, cache=cache, last_success_ts=last_success,
                               now=now, configured_batch=fd.HARD_MAX_BATCH)
        targets = fd.select_targets(uni, debt.batch, cache=cache, now=now)
        for t in targets:
            cache[t] = ({"sector": "T"}, now)
        seen.update(targets)
        last_success = now
    assert seen == set(uni), f"{len(set(uni) - seen)} tickers never refreshed"






def test_records_about_to_expire_are_scheduled_before_they_lapse():
    uni = universe_of(100)
    cache = cache_of(100, age_days=5.0)
    for t in uni[:30]:                                   # lapse in 3 days
        cache[t] = ({"sector": "Tech"}, NOW - 27 * DAY)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW,
                           now=NOW, configured_batch=400)
    assert debt.stale_in_universe == 0
    assert debt.expiring_soon == 30
    assert debt.batch == 30
    assert set(fd.select_targets(uni, debt.batch, cache=cache, now=NOW)) == set(uni[:30])


def test_records_beyond_the_lookahead_are_not_pulled_forward():
    uni = universe_of(100)
    cache = cache_of(100, age_days=20.0)
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW,
                           now=NOW, configured_batch=400)
    assert debt.expiring_soon == 0 and debt.batch == 0


def test_stale_and_expiring_are_disjoint():
    uni = universe_of(3)
    cache = {uni[0]: ({"s": 1}, NOW - 40 * DAY),         # stale
             uni[1]: ({"s": 1}, NOW - 28 * DAY),         # expiring
             uni[2]: ({"s": 1}, NOW - 1 * DAY)}          # fresh
    debt = fd.compute_debt(uni, cache=cache, last_success_ts=NOW,
                           now=NOW, configured_batch=400)
    assert (debt.stale_in_universe, debt.expiring_soon, debt.batch) == (1, 1, 2)


def test_a_same_day_burst_never_lapses():
    """The 2026-10-29 incident: 1,635 records written on one day expired on
    one day. With the look-ahead and the catch-up drain (bounded batches until
    nothing is due), no record in the universe is ever stale, every day for
    two TTLs, even when the burst is larger than one batch."""
    burst, spread = 1600, 3000
    uni = universe_of(burst + spread)
    cache = {}
    for i, t in enumerate(uni):
        age = 24.0 if i < burst else (i - burst) * 24.0 / spread
        cache[t] = ({"sector": "Tech"}, NOW - age * DAY)
    now, last_success = NOW, NOW
    for _ in range(60):
        now += DAY
        for _tick in range(50):                          # nightly run + drain ticks
            debt = fd.compute_debt(uni, cache=cache, last_success_ts=last_success,
                                   now=now, configured_batch=400)
            if debt.stale_in_universe + debt.expiring_soon == 0:
                break
            for t in fd.select_targets(uni, debt.batch, cache=cache, now=now):
                cache[t] = ({"sector": "Tech"}, now)
            last_success = now
        lapsed = [t for t in uni if now - cache[t][1] >= fd.TTL_DAYS * DAY]
        assert not lapsed, f"{len(lapsed)} records lapsed"


def test_out_of_universe_records_are_never_debt():
    """Debt is computed over the universe, not the cache."""
    cache = cache_of(500, age_days=200.0)               # 500 ancient records
    debt = fd.compute_debt(universe_of(10), cache=cache,
                           last_success_ts=NOW - 1 * DAY, now=NOW,
                           configured_batch=400)
    assert debt.universe_size == 10
    assert debt.stale_in_universe <= 10


def test_empty_universe_is_a_no_op():
    debt = fd.compute_debt([], cache={}, last_success_ts=NOW - DAY, now=NOW)
    assert debt.batch == 0 and debt.due == 0
    assert fd.select_targets([], 100, cache={}) == []


# ── flag ───────────────────────────────────────────────────────────────────

def test_catchup_defaults_off_and_coerces_strictly(monkeypatch):
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    assert fd.catchup_enabled(None) is False
    assert fd.catchup_enabled({}) is False
    assert fd.catchup_enabled({fd.CATCHUP_CONFIG_KEY: "false"}) is False
    assert fd.catchup_enabled({fd.CATCHUP_CONFIG_KEY: True}) is True
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    assert fd.catchup_enabled({}) is True


def test_production_global_config_enables_catchup_at_validated_bounds(monkeypatch):
    """Stage 2 is intentionally ACTIVE in production — assert the REAL fleet
    config carries exactly the activation that was canaried on 2026-07-28.

    Narrow on purpose. It pins the three things the canary actually validated:

      * the flag is ON, and ON *from the config* — the env var is cleared
        first, so a stray `MCR_FUNDAMENTALS_CATCHUP` in the runner's
        environment cannot make this pass while the persisted config is off;
      * the operational batch resolves to 400, i.e. no `fundamentals_batch`
        override was added alongside the flag (the canary measured 400
        attempted / 400 refreshed / 0 failed at exactly this size);
      * the hard ceiling is still 600, so any future override stays clamped.

    This test deliberately PINS production catch-up ON. That is a statement of
    policy, not just of fact: an accidental disabling — a bad merge, a reverted
    config, a hand-edit — must fail the suite rather than pass quietly and let
    the refresh schedule silently fall back to the under-rate legacy slice.

    The corollary is that a DELIBERATE rollback is expected to fail this test,
    and the fix is to update this assertion as part of that decision, not to
    work around it. Turning Stage 2 off is a production-policy change and this
    is where that policy is written down.
    """
    monkeypatch.delenv(fd.CATCHUP_ENV, raising=False)
    repo = Path(__file__).resolve().parent.parent.parent
    path = repo / "data" / "config.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    assert fd.catchup_enabled(cfg) is True, "stage 2 activation missing from config"
    assert fd.resolve_configured_batch(cfg.get("fundamentals_batch")) == 400
    assert fd.HARD_MAX_BATCH == 600
    # An override, were one ever added, must still be clamped by the ceiling.
    assert fd.resolve_configured_batch(fd.HARD_MAX_BATCH + 1) == 600


def test_failed_fetches_are_counted_and_logged_never_persisted(tmp_path, monkeypatch):
    """Dead symbols stay in the schedule; their failures surface as telemetry.

    The replaced design wrote a quarantine sidecar. This asserts the mechanism
    is genuinely gone: repeated failures produce counts and log lines, and no
    new state file appears anywhere under the data root.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily

    universe = [f"T{i:04d}" for i in range(20)]
    dead = set(universe[:5])

    def fetch(ticker, timeout=5.0):
        return {} if ticker in dead else {"sector": "Tech"}

    for _ in range(3):                      # three consecutive runs
        ingest_daily.fundamentals_slice(universe, fetch_info=fetch)

    debt = ingest_daily._LAST_FUNDAMENTALS_DEBT
    assert debt["failed"] == 5
    assert set(debt["failed_tickers"]) == dead
    assert not list(tmp_path.rglob("*quarantine*")), \
        "no persistent quarantine state may be created"


def test_dead_tickers_keep_being_retried_every_run(tmp_path, monkeypatch):
    """A failing ticker must NOT be dropped from future schedules."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily

    universe = [f"T{i:04d}" for i in range(10)]
    attempts = []

    def fetch(ticker, timeout=5.0):
        attempts.append(ticker)
        return {}                            # everything fails

    for _ in range(3):
        ingest_daily.fundamentals_slice(universe, fetch_info=fetch)
    assert attempts.count("T0000") == 3, "a failing ticker must stay in the schedule"


def test_remaining_due_counts_failed_fetches_as_tried(tmp_path, monkeypatch):
    """Dead symbols stay stale, but the batch that just tried them must not
    tell the catch-up to try again in 15 minutes."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(fd.CATCHUP_ENV, "1")
    import ingest_daily

    universe = [f"T{i:04d}" for i in range(10)]
    dead = set(universe[:3])

    def fetch(ticker, timeout=5.0):
        return {} if ticker in dead else {"sector": "Tech"}

    ingest_daily.fundamentals_slice(universe, fetch_info=fetch)
    debt = ingest_daily._LAST_FUNDAMENTALS_DEBT
    assert debt["remaining_stale"] == 3
    assert debt["remaining_due"] == 0


def test_select_targets_has_no_quarantine_parameter():
    """Mechanism removal is structural, not just unused."""
    import inspect
    assert "quarantine" not in inspect.signature(fd.select_targets).parameters
    assert "quarantine" not in inspect.signature(fd.compute_debt).parameters
    assert not hasattr(fd, "is_quarantined")
    assert not hasattr(fd, "record_outcome")
    assert not hasattr(fd, "QUARANTINE_AFTER_FAILURES")
