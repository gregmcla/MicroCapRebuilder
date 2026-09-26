from api.routes import discovery
import scan_health


def test_completed_scan_counts_survive_api_restart(monkeypatch):
    monkeypatch.setattr(discovery, "_scan_jobs", {})
    monkeypatch.setattr(discovery, "_watchlist_last_scanned", lambda _pid: "2026-09-26T14:22:00")
    monkeypatch.setattr(scan_health, "read", lambda _pid: {
        "finished_at": "2026-09-26T14:22:00", "scored": 4044, "candidates": 3835,
        "universe": 5551, "watchlist_active": 150, "degraded": False,
        "warnings": ["Missing fundamentals"],
    })
    status = discovery.get_scan_status("fixture")
    assert status["result"] == {
        "evaluated": 4044, "discovered": 3835, "total_active": 150,
        "universe": 5551, "degraded_scan": False, "warnings": ["Missing fundamentals"],
    }


def test_unfinished_or_missing_scan_does_not_invent_completed_counts(monkeypatch):
    monkeypatch.setattr(discovery, "_scan_jobs", {})
    monkeypatch.setattr(discovery, "_watchlist_last_scanned", lambda _pid: None)
    for health in (None, {"status": "running", "scored": 100}):
        monkeypatch.setattr(scan_health, "read", lambda _pid: health)
        assert discovery.get_scan_status("fixture") == {"status": "idle", "last_scanned": None}


def test_aborted_durable_scan_still_surfaces_failure(monkeypatch):
    monkeypatch.setattr(discovery, "_scan_jobs", {})
    monkeypatch.setattr(discovery, "_watchlist_last_scanned", lambda _pid: None)
    monkeypatch.setattr(scan_health, "read", lambda _pid: {
        "status": "aborted", "finished_at": "2026-09-26T14:22:00",
        "degraded": True, "reasons": ["aborted: missing price coverage"],
    })
    status = discovery.get_scan_status("fixture")
    assert status["status"] == "error"
    assert status["error"] == "aborted: missing price coverage"
