"""DNA history through the config route: every change versioned, rollback restores
text and settings (Talk First, Task 1.2)."""

import json
import sys
from pathlib import Path

import pytest
from fastapi import BackgroundTasks
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.routes import portfolios as routes  # noqa: E402
from portfolio_config import migrate_config_document  # noqa: E402
import dna_history  # noqa: E402


def _config(**over):
    raw = {
        "starting_capital": 100_000.0,
        "strategy_dna": "A",
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "max_positions": 12,
        "enforce_max_positions": True,
        "universe": {"filters": {"min_market_cap_m": 50, "max_market_cap_m": 2000}},
        "created_at": "2026-10-01T09:00:00",
    }
    raw.update(over)
    return migrate_config_document(raw)


@pytest.fixture
def desk(tmp_path, monkeypatch):
    path = tmp_path / "desk" / "config.json"
    path.parent.mkdir()
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    return path


def _put(changes, **meta):
    return routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes=changes, **meta), BackgroundTasks(), portfolio_id="desk")


def _history():
    return routes.dna_history_route(portfolio_id="desk")["entries"]


def test_settings_dna_edit_appends_baseline_and_version(desk):
    result = _put({"strategy_dna": "New"})
    assert result["success"] is True and "dna_history_error" not in result
    entries = _history()  # newest first
    assert [e["source"] for e in entries] == ["settings", "baseline"]
    assert entries[0]["dna"] == "New" and entries[1]["dna"] == "A"
    assert entries[1]["changed_at"] == "2026-10-01T09:00:00"
    assert entries[0]["version"] == 2 and entries[1]["version"] == 1
    assert entries[0]["rollback_changes"]["strategy_dna"] == "New"


def test_unrelated_edit_records_no_version(desk):
    _put({"price_facts_prompt": True})
    assert _history() == []
    assert not dna_history.history_path(desk).exists()


def test_settings_only_edit_records_a_version(desk):
    _put({"max_positions": 10})
    entries = _history()
    assert [e["source"] for e in entries] == ["settings", "baseline"]
    assert entries[0]["settings"]["max_positions"] == 10


def test_rollback_restores_text_and_settings_through_config_route(desk):
    derivation_a = {"dna_sha256": dna_history.dna_change.dna_sha("A"), "values": {"max_positions": 12}}
    _put({"dna_derivation": derivation_a})  # derivation alone is not a version
    assert _history() == []
    # Edit to DNA "B" with no position limit and a different cap range.
    _put({"strategy_dna": "B", "max_positions": None, "enforce_max_positions": False,
          "constraint_enforcement": {"max_positions": "disabled"},
          "universe": {"filters": {"min_market_cap_m": 300, "max_market_cap_m": 9000}},
          "dna_derivation": {"dna_sha256": "b" * 64, "values": {}}})
    saved = json.loads(desk.read_text())
    assert saved["max_positions"] is None and saved["discovery"]["filters"]["min_market_cap_m"] == 300

    oldest = _history()[-1]
    assert oldest["source"] == "baseline" and oldest["dna"] == "A"
    result = _put(oldest["rollback_changes"], source="rollback")
    assert result["success"] is True and result["rescan_queued"] is True

    saved = json.loads(desk.read_text())
    assert saved["strategy_dna"] == "A" and saved["max_positions"] == 12
    assert saved["enforce_max_positions"] is True
    assert saved["constraint_enforcement"]["max_positions"] == "hard"
    assert saved["universe"]["filters"]["min_market_cap_m"] == 50
    assert saved["universe"]["filters"]["max_market_cap_m"] == 2000
    # the discovery bounds the scan reads follow, as with any Settings edit
    assert saved["discovery"]["filters"]["min_market_cap_m"] == 50
    assert saved["dna_derivation"] == derivation_a
    assert saved["strategy_dna_changed_at"]

    history = _history()
    assert history[0]["source"] == "rollback"  # newest first
    assert [e["source"] for e in history] == ["rollback", "settings", "baseline"]


def test_rollback_restores_an_unbounded_position_size(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    cfg = _config()
    cfg["max_position_pct"] = None
    cfg["constraint_enforcement"]["max_position_pct"] = "disabled"
    path.write_text(json.dumps(cfg, indent=2))
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    _put({"strategy_dna": "B", "max_position_pct": 20.0,
          "constraint_enforcement": {"max_position_pct": "hard"}})
    _put(_history()[-1]["rollback_changes"], source="rollback")
    saved = json.loads(path.read_text())
    assert saved["max_position_pct"] is None
    assert saved["constraint_enforcement"]["max_position_pct"] == "disabled"


def test_chat_source_records_chat_id(desk):
    _put({"strategy_dna": "From chat"}, source="chat", chat_id="c" * 32)
    entry = _history()[0]
    assert entry["source"] == "chat" and entry["chat_id"] == "c" * 32


def test_chat_id_without_chat_source_is_rejected():
    with pytest.raises(ValidationError):
        routes.UpdateConfigRequest(changes={}, chat_id="c" * 32)
    with pytest.raises(ValidationError):
        routes.UpdateConfigRequest(changes={}, source="rollback", chat_id="c" * 32)
    with pytest.raises(ValidationError):
        routes.UpdateConfigRequest(changes={}, source="chat", chat_id="../../etc")
    with pytest.raises(ValidationError):
        routes.UpdateConfigRequest(changes={}, source="baseline")


def test_chat_id_without_chat_source_is_422_over_http(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    from api.deps import validate_portfolio_id
    app.dependency_overrides[validate_portfolio_id] = lambda: "desk"
    try:
        r = TestClient(app).put("/api/portfolios/desk/config",
                                json={"changes": {"strategy_dna": "X"}, "chat_id": "c" * 32})
    finally:
        app.dependency_overrides.pop(validate_portfolio_id, None)
    assert r.status_code == 422


def test_history_failure_does_not_undo_the_save(desk, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(dna_history, "append_change", boom)
    result = _put({"strategy_dna": "Saved anyway"})
    assert result["success"] is True
    assert "disk full" in result["dna_history_error"]
    assert json.loads(desk.read_text())["strategy_dna"] == "Saved anyway"


def test_invalid_update_records_nothing(desk):
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        _put({"strategy_dna": "Bad", "max_position_pct": 101.0})
    assert _history() == []


def test_history_route_empty_and_missing_desk(desk, monkeypatch):
    from fastapi import HTTPException
    assert routes.dna_history_route(portfolio_id="desk") == {"entries": []}
    monkeypatch.setattr(routes, "_config_path", lambda _pid: desk.parent / "nope" / "config.json")
    with pytest.raises(HTTPException) as exc:
        routes.dna_history_route(portfolio_id="desk")
    assert exc.value.status_code == 404
