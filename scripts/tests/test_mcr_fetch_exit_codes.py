"""`mcr fetch` must tell a completed-but-degraded scan from a failure.

2026-10-22: MAX2's scan completes every morning but is flagged degraded (it
overruns its wall-clock budget). `mcr fetch` returned 1 for that exactly as
for a crash, so cron/scan.sh exited non-zero and the hosted scan unit would
fail every day and trip the email observer's failed-unit check. A degraded
scan keeps the prior board and is reported through scan health; it is a
warning, not a job failure.
"""
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mcr  # noqa: E402


@pytest.fixture
def fleet(monkeypatch):
    """Stub the scan pipeline: each desk's outcome comes from `outcomes`."""
    outcomes = {}
    import data_freshness
    import scan_health
    monkeypatch.setattr(data_freshness, "watchlist_is_stale", lambda pid: False)
    monkeypatch.setattr(data_freshness, "watchlist_age_seconds", lambda pid: 0)
    monkeypatch.setattr(scan_health, "recovery_reason", lambda pid: None)
    monkeypatch.setattr(scan_health, "abort", lambda pid, reason: None)
    monkeypatch.setattr(scan_health, "read", lambda pid: outcomes[pid])

    def update_watchlist(run_discovery, portfolio_id, full_universe):
        if outcomes[portfolio_id] == "crash":
            raise RuntimeError("synthetic scan crash")

    monkeypatch.setitem(sys.modules, "watchlist_manager",
                        types.SimpleNamespace(update_watchlist=update_watchlist))
    monkeypatch.setitem(sys.modules, "update_positions",
                        types.SimpleNamespace(main=lambda portfolio_id: None))

    def run(**by_desk):
        outcomes.clear()
        outcomes.update(by_desk)
        monkeypatch.setattr(mcr, "_resolve_targets", lambda args: list(by_desk))
        args = SimpleNamespace(scan=True, scan_only=True, books_only=False, portfolio=None)
        return mcr.cmd_fetch(args)

    return run


HEALTHY = {"status": "healthy", "degraded": False, "reasons": []}
DEGRADED = {"status": "degraded", "degraded": True,
            "reasons": ["wall clock 429s over budget 240s"]}


def test_all_healthy_is_success(fleet):
    assert fleet(max=HEALTHY, stan=HEALTHY) == 0


def test_degraded_scan_gets_its_own_exit_code(fleet):
    assert fleet(max=HEALTHY, max2=DEGRADED) == mcr.EXIT_SCAN_DEGRADED
    assert mcr.EXIT_SCAN_DEGRADED not in (0, 1)


def test_a_real_failure_outranks_a_degraded_desk(fleet):
    assert fleet(max2=DEGRADED, stan="crash") == 1


@pytest.mark.parametrize("health", [{}, {"status": "aborted", "degraded": True},
                                    {"status": "running"}])
def test_unfinished_or_missing_health_is_a_failure(fleet, health):
    assert fleet(max=health) == 1
