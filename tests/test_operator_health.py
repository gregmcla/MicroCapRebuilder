"""Truthful, read-only operator-health API surface."""
import json
from types import SimpleNamespace


def test_pipeline_health_separates_maintenance_from_portfolios(tmp_path, monkeypatch):
    import api.routes.system as system

    status_dir = tmp_path / "pipeline_status"
    status_dir.mkdir()
    (status_dir / "desk.json").write_text(json.dumps({
        "portfolio_id": "desk", "ai_mode": "claude",
        "proposed": {"buys": 0}, "executed": {"buys": 0},
    }))
    maintenance = {"status": "healthy", "tasks": [{"name": "backup"}], "results": []}
    (status_dir / "maintenance_catchup.json").write_text(json.dumps(maintenance))
    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", status_dir)

    result = system.pipeline_health()

    assert [row["portfolio_id"] for row in result["portfolios"]] == ["desk"]
    assert result["maintenance"] == maintenance


def test_operator_health_surfaces_pending_journals_without_retrying(tmp_path, monkeypatch):
    import api.routes.system as system
    import journal_finalizer
    import portfolio_registry

    status_dir = tmp_path / "pipeline_status"
    status_dir.mkdir()
    (status_dir / "maintenance_catchup.json").write_text(json.dumps({
        "status": "degraded", "started_at": "2026-07-29T10:00:00-04:00",
        "finished_at": "2026-07-29T10:01:00-04:00", "tasks": [],
        "results": [{"name": "scan", "returncode": 1, "detail": "exit 1"}],
    }))
    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", status_dir)
    monkeypatch.setattr(portfolio_registry, "list_portfolios", lambda active_only=True: [SimpleNamespace(id="max")])
    monkeypatch.setattr(journal_finalizer, "pending_health", lambda _pid: {
        "pending": 2, "degraded": 1, "oldest_created_at": "2026-07-28T12:00:00",
    })

    result = system.operator_health()

    assert result["needs_attention"] is True
    assert result["maintenance"]["status"] == "degraded"
    assert result["journal_finalizations"]["pending"] == 2
    assert result["journal_finalizations"]["desks"][0]["portfolio_id"] == "max"


def test_missing_catchup_status_is_not_reported_healthy(tmp_path, monkeypatch):
    import api.routes.system as system
    import journal_finalizer
    import portfolio_registry

    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", tmp_path / "missing")
    monkeypatch.setattr(portfolio_registry, "list_portfolios", lambda active_only=True: [])
    monkeypatch.setattr(journal_finalizer, "pending_health", lambda _pid: {})

    result = system.operator_health()

    assert result["maintenance"]["status"] == "missing"
    assert result["needs_attention"] is True


def test_operator_health_includes_additive_market_data_status(tmp_path, monkeypatch):
    import api.routes.system as system
    import journal_finalizer
    import portfolio_registry
    import market_data_health

    status_dir = tmp_path / "pipeline_status"
    status_dir.mkdir()
    (status_dir / "maintenance_catchup.json").write_text(json.dumps({
        "status": "healthy", "tasks": [], "results": [],
    }))
    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", status_dir)
    monkeypatch.setattr(portfolio_registry, "list_portfolios", lambda active_only=True: [])
    monkeypatch.setattr(journal_finalizer, "pending_health", lambda _pid: {})
    monkeypatch.setattr(market_data_health, "assess_market_data", lambda root=None: {
        "status": "stale", "reason": "latest full ingest is old",
        "needs_attention": True,
    })

    result = system.operator_health()

    assert result["market_data"]["status"] == "stale"
    assert result["needs_attention"] is True


def test_fleet_health_surfaces_nonblocking_scan_warnings(monkeypatch):
    import api.routes.system as system
    import portfolio_registry
    import scan_health

    monkeypatch.setattr(
        portfolio_registry, "list_portfolios",
        lambda active_only=True: [SimpleNamespace(id="max")])
    monkeypatch.setattr(scan_health, "read", lambda _pid: {
        "status": "healthy", "degraded": False,
        "bars_coverage_pct": 0.999, "bars_covered": 2998,
        "universe": 3000, "board_after": 500, "reasons": [],
        "warnings": ["549 tail names excluded"],
    })
    monkeypatch.setattr(scan_health, "is_stalled", lambda _health: False)

    result = system.fleet_health()

    assert result["all_healthy"] is True
    assert result["desks"][0]["warnings"] == ["549 tail names excluded"]


def test_market_view_reports_each_benchmark_once_with_its_input_health(monkeypatch):
    import api.routes.system as system
    import data_files
    import portfolio_registry
    import portfolio_state
    from market_trend import MarketView

    monkeypatch.setattr(
        portfolio_registry, "list_portfolios",
        lambda active_only=True: [SimpleNamespace(id="sp1"), SimpleNamespace(id="sp2"),
                                  SimpleNamespace(id="rut1")])
    configs = {
        "sp1": {"benchmark_symbol": "^GSPC"},
        "sp2": {"benchmark_symbol": "^GSPC", "regime": {"pm_view": "classic"}},
        "rut1": {"benchmark_symbol": "^RUT"},
    }
    monkeypatch.setattr(data_files, "load_config", lambda pid: configs[pid])
    asked = []

    def view(config):
        asked.append(config["benchmark_symbol"])
        if config["benchmark_symbol"] == "^RUT":
            return MarketView(symbol="^RUT", status="UNKNOWN",
                              reason="last bar 2026-11-10 is 4 sessions old",
                              bars_used=480, last_bar_date="2026-11-10")
        return MarketView(symbol="^GSPC", status="OK", trend="UP", weather="STORMY",
                          bars_used=502, last_bar_date="2026-11-16")

    monkeypatch.setattr(portfolio_state, "get_cached_market_view", view)

    result = system.market_view()

    assert sorted(asked) == ["^GSPC", "^RUT"]
    by_symbol = {v["symbol"]: v for v in result["views"]}
    assert by_symbol["^GSPC"]["desks"] == ["sp1", "sp2"]
    assert by_symbol["^GSPC"]["pm_desks"] == ["sp1"]
    assert by_symbol["^GSPC"]["trend"] == "UP"
    assert by_symbol["^RUT"]["status"] == "UNKNOWN"
    assert by_symbol["^RUT"]["reason"].endswith("4 sessions old")
    assert result["unknown_count"] == 1


def test_operator_health_does_not_count_journal_off_desks(tmp_path, monkeypatch):
    """A desk with its journal off can never drain what it has left, so those
    records are reported apart and do not drive the Working memory card."""
    import api.routes.system as system
    import journal_finalizer
    import portfolio_registry

    status_dir = tmp_path / "pipeline_status"
    status_dir.mkdir()
    (status_dir / "maintenance_catchup.json").write_text(json.dumps({
        "status": "healthy", "tasks": [], "results": [],
    }))
    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", status_dir)
    monkeypatch.setattr(portfolio_registry, "list_portfolios", lambda active_only=True: [
        SimpleNamespace(id="live"), SimpleNamespace(id="off"),
    ])
    health = {
        "live": {"pending": 3, "degraded": 1, "oldest_created_at": "2026-12-01T10:00:00",
                 "journal_enabled": True},
        "off": {"pending": 2, "degraded": 2, "oldest_created_at": "2026-10-22T10:00:00",
                "journal_enabled": False},
    }
    monkeypatch.setattr(journal_finalizer, "pending_health", lambda pid: health[pid])
    import market_data_health
    monkeypatch.setattr(market_data_health, "assess_market_data",
                        lambda root=None: {"status": "ok", "needs_attention": False})

    jf = system.operator_health()["journal_finalizations"]

    assert jf["pending"] == 3 and jf["degraded"] == 1
    assert [d["portfolio_id"] for d in jf["desks"]] == ["live"]
    assert [d["portfolio_id"] for d in jf["journal_off"]] == ["off"]
    assert jf["journal_off"][0]["pending"] == 2


def test_only_journal_off_leftovers_do_not_demand_attention(tmp_path, monkeypatch):
    import api.routes.system as system
    import journal_finalizer
    import portfolio_registry
    import market_data_health

    status_dir = tmp_path / "pipeline_status"
    status_dir.mkdir()
    (status_dir / "maintenance_catchup.json").write_text(json.dumps({
        "status": "healthy", "tasks": [], "results": [],
    }))
    monkeypatch.setattr(system, "PIPELINE_STATUS_DIR", status_dir)
    monkeypatch.setattr(portfolio_registry, "list_portfolios",
                        lambda active_only=True: [SimpleNamespace(id="off")])
    monkeypatch.setattr(journal_finalizer, "pending_health", lambda _pid: {
        "pending": 2, "degraded": 2, "journal_enabled": False,
    })
    monkeypatch.setattr(market_data_health, "assess_market_data",
                        lambda root=None: {"status": "ok", "needs_attention": False})

    result = system.operator_health()

    assert result["journal_finalizations"]["pending"] == 0
    assert result["journal_finalizations"]["journal_off"][0]["portfolio_id"] == "off"
    assert result["needs_attention"] is False
