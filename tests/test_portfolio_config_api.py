"""Config API validates the complete merge before its atomic replacement."""

import json
import sys
from pathlib import Path

import pytest
from fastapi import BackgroundTasks, HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.routes import portfolios as routes  # noqa: E402
from portfolio_config import migrate_config_document  # noqa: E402


def _config():
    return migrate_config_document({
        "starting_capital": 100_000.0,
        "default_stop_loss_pct": 8.0,
        "risk_per_trade_pct": 10.0,
        "max_position_pct": 15.0,
        "max_positions": 10,
        "enforce_max_positions": True,
    })


def test_settings_universe_bounds_reach_discovery_and_screener(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    config = _config()
    config["discovery"] = {"filters": {"min_price": 2, "strict_min_avg_volume": True}}
    config["universe"] = {"sources": {"screener": {"enabled": True, "market_cap_min": 50e6}}}
    path.write_text(json.dumps(config))
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    bounds = {"min_market_cap_m": 5, "max_market_cap_m": 9999999999,
              "min_price": .5, "max_price": 50000, "min_avg_volume": 1000}
    routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"universe": {"filters": bounds}}),
                                   BackgroundTasks(), portfolio_id="desk")
    saved = json.loads(path.read_text())
    assert saved["universe"]["filters"] == bounds
    assert saved["discovery"]["filters"] == {**bounds, "strict_min_avg_volume": True}
    assert saved["universe"]["sources"]["screener"]["market_cap_min"] == 5e6
    assert saved["universe"]["sources"]["screener"]["market_cap_max"] == 9999999999e6


def test_conflicting_filter_edits_leave_config_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()
    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={
            "universe": {"filters": {"min_price": .5}},
            "discovery": {"filters": {"min_price": 2}},
        }), tasks, portfolio_id="desk")
    assert exc.value.status_code == 400
    assert path.read_bytes() == before
    assert not tasks.tasks


def test_conflicting_screener_bound_is_not_silently_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"universe": {
            "filters": {"min_market_cap_m": 5},
            "sources": {"screener": {"enabled": True, "market_cap_min": 50e6}},
        }}), BackgroundTasks(), portfolio_id="desk")
    assert exc.value.status_code == 400
    assert path.read_bytes() == before


def test_invalid_update_does_not_touch_existing_file(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()

    with pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(
            routes.UpdateConfigRequest(changes={"max_position_pct": 101.0}),
            tasks, portfolio_id="desk",
        )
    assert exc.value.status_code == 400
    assert path.read_bytes() == before
    assert tasks.tasks == []


def test_valid_update_is_persisted_as_valid_v3(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()

    result = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={"max_position_pct": 12.0}),
        tasks, portfolio_id="desk",
    )
    assert result["success"] is True
    assert json.loads(path.read_text())["max_position_pct"] == 12.0
    assert len(tasks.tasks) == 1


def test_position_limit_can_be_disabled(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)

    result = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={
            "max_position_pct": None,
            "constraint_enforcement": {"max_position_pct": "disabled"},
        }),
        BackgroundTasks(), portfolio_id="desk",
    )

    saved = json.loads(path.read_text())
    assert result["success"] is True
    assert saved["max_position_pct"] is None
    assert saved["constraint_enforcement"]["max_position_pct"] == "disabled"


def test_api_recomputes_a_derived_loss_limit_when_its_input_changes(
    tmp_path, monkeypatch,
):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config(), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)

    routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes={"default_stop_loss_pct": 6.0}),
        BackgroundTasks(), portfolio_id="desk",
    )
    saved = json.loads(path.read_text())
    assert saved["max_loss_at_stop_pct"] == 0.6
    assert saved["max_loss_at_stop_source"] == "derived_legacy_allocation_x_stop"


# ── Prompt-only settings take effect at the next Analyze, with no rescan ─────


@pytest.mark.parametrize("changes", [
    {"price_facts_prompt": True},
    {"candidate_tail_prompt": True, "candidate_tail_size": 150},
    {"social_heat_prompt": False, "audience_facts_prompt": True},
    {"factor_efficacy_prompt": True},
    {"ai_effort": "xhigh"},
    {"ai_model": "claude-fable-5-2", "ai_provider": "anthropic"},
])
def test_prompt_only_change_saves_without_queueing_a_rescan(tmp_path, monkeypatch, changes):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()
    out = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes=changes), tasks, portfolio_id="desk")
    saved = json.loads(path.read_text())
    assert {key: saved[key] for key in changes} == changes
    assert not tasks.tasks
    assert out["rescan_queued"] is False
    assert out["message"] == "Config updated. No rescan needed: takes effect at the next Analyze."


@pytest.mark.parametrize("changes", [
    {"price_facts_prompt": True, "max_position_pct": 12.0},  # mixed: one key needs it
    {"max_position_pct": 12.0},
    {"strategy_dna": "New mandate."},
])
def test_any_other_key_still_queues_the_rescan(tmp_path, monkeypatch, changes):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_config()))
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    tasks = BackgroundTasks()
    out = routes.update_portfolio_config(
        routes.UpdateConfigRequest(changes=changes), tasks, portfolio_id="desk")
    assert [task.func for task in tasks.tasks] == [routes._trigger_scan]
    assert out["rescan_queued"] is True
    assert out["message"] == "Config updated. Rescanning watchlist in background."


def test_scan_discovery_and_watchlist_code_read_no_prompt_only_key():
    """The no-rescan allowlist is safe only while the scan path never reads it.

    Whole-word match over every non-test module: a new reader of any of these
    keys must be reviewed here (and dropped from the allowlist if it is on the
    scan, discovery or watchlist path).
    """
    import re
    root = Path(__file__).resolve().parent.parent
    names = re.compile(r"\b(" + "|".join(sorted(routes.PROMPT_ONLY_CONFIG_KEYS)) + r")\b")
    readers = sorted(
        str(p.relative_to(root))
        for folder in ("scripts", "api")
        for p in (root / folder).rglob("*.py")
        if "tests" not in p.parts and names.search(p.read_text())
    )
    assert readers == [
        "api/routes/portfolios.py",     # this allowlist
        "api/routes/state.py",          # shows which model the desk uses
        "api/routes/system.py",         # reads the model tag on a recorded decision
        "scripts/ai_allocator.py",      # the PM brief and call
        "scripts/ai_review.py",         # the reviewed action records its model
        "scripts/audience_facts.py",    # docstring naming its switch
        "scripts/evaluation_ledger.py", # proposal_origin value "ai_model", not the config key
        "scripts/evaluation_runtime.py",  # same proposal_origin value
        "scripts/journal_finalizer.py", # the journal's model
        "scripts/llm_provider.py",      # effort normalisation label for the PM call
        "scripts/pm_contract.py",       # comment on the input ceilings
        "scripts/pm_models.py",         # the model catalog
        "scripts/portfolio_config.py",  # config validation
        "scripts/portfolio_factory.py", # desk birth writes the chosen model
        "scripts/schema.py",            # DEFAULT_AI_EFFORT comment
        "scripts/unified_analysis.py",  # records which model made each decision
    ]
    for scan_module in ("watchlist_manager.py", "stock_discovery.py", "screener_provider.py",
                        "candidate_gates.py", "market_store.py", "scan_health.py"):
        assert not names.search((root / "scripts" / scan_module).read_text())


def test_dashboard_prompt_only_list_matches_the_server():
    """The settings review says "no rescan" from its own copy of the list."""
    import re
    root = Path(__file__).resolve().parent.parent
    source = (root / "dashboard/src/control-room/settings/settingsDraft.ts").read_text()
    block = re.search(r"PROMPT_ONLY_KEYS[^=]*= new Set\(\[(.*?)\]\)", source, re.S).group(1)
    assert set(re.findall(r'"([a-z_]+)"', block)) == set(routes.PROMPT_ONLY_CONFIG_KEYS)


# ── mandate gate hook ────────────────────────────────────────────────────────

def _gated_config(mode, dna="Invest only in AI companies."):
    config = _config()
    config["strategy_dna"] = dna
    if mode is not None:
        config["mandate_gate"] = {"mode": mode}
    return config


def _save_with(tmp_path, monkeypatch, before, changes):
    from unittest.mock import patch
    path = tmp_path / "config.json"
    path.write_text(json.dumps(before, indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    with patch("api.routes.mandate.start_pass", return_value="started") as starter:
        result = routes.update_portfolio_config(
            routes.UpdateConfigRequest(changes=changes), BackgroundTasks(), portfolio_id="desk")
    return path, result, starter


def test_turning_gate_on_starts_pass(tmp_path, monkeypatch):
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config(None),
                                    {"mandate_gate": {"mode": "enforce"}})
    starter.assert_called_once_with("desk")
    assert result["mandate_pass"] == "started"
    assert result["message"].endswith("A full pass of the mandate gate is judging companies in the background.")


def test_dna_edit_on_gated_desk_starts_pass(tmp_path, monkeypatch):
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config("enforce"),
                                    {"strategy_dna": "A different mandate."})
    starter.assert_called_once_with("desk")
    assert result["mandate_pass"] == "started"


def test_dna_rewrap_on_gated_desk_starts_no_pass(tmp_path, monkeypatch):
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config("enforce"),
                                    {"strategy_dna": "Invest  only in\nAI companies."})
    starter.assert_not_called()
    assert result["mandate_pass"] is None


def test_gate_off_save_starts_no_pass(tmp_path, monkeypatch):
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config("off"),
                                    {"strategy_dna": "A different mandate.", "max_position_pct": 12.0})
    starter.assert_not_called()
    assert result["mandate_pass"] is None
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config(None), {"max_position_pct": 12.0})
    starter.assert_not_called()


def test_turning_gate_off_starts_no_pass(tmp_path, monkeypatch):
    _, result, starter = _save_with(tmp_path, monkeypatch, _gated_config("enforce"),
                                    {"mandate_gate": {"mode": "off"}})
    starter.assert_not_called()


def test_shadow_to_enforce_refused_without_pass(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    before = _gated_config("shadow")
    path.write_text(json.dumps(before, indent=2) + "\n")
    bytes_before = path.read_bytes()
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    from unittest.mock import patch
    with patch("api.routes.mandate.start_pass") as starter, pytest.raises(HTTPException) as exc:
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"mandate_gate": {"mode": "enforce"}}),
                                       BackgroundTasks(), portfolio_id="desk")
    assert exc.value.status_code == 400
    assert exc.value.detail == "Run a full pass before switching from shadow to enforce."
    assert path.read_bytes() == bytes_before
    starter.assert_not_called()


def test_shadow_to_enforce_allowed_after_a_full_pass(tmp_path, monkeypatch):
    from unittest.mock import patch
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_gated_config("shadow"), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    import mandate_gate
    with patch.object(mandate_gate, "full_pass_exists", return_value=True), \
         patch("api.routes.mandate.start_pass", return_value="started"):
        routes.update_portfolio_config(routes.UpdateConfigRequest(changes={"mandate_gate": {"mode": "enforce"}}),
                                       BackgroundTasks(), portfolio_id="desk")
    assert json.loads(path.read_text())["mandate_gate"]["mode"] == "enforce"


def test_a_pass_that_fails_to_start_never_undoes_the_save(tmp_path, monkeypatch):
    from unittest.mock import patch
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_gated_config(None), indent=2) + "\n")
    monkeypatch.setattr(routes, "_config_path", lambda _pid: path)
    with patch("api.routes.mandate.start_pass", side_effect=RuntimeError("no threads")):
        result = routes.update_portfolio_config(
            routes.UpdateConfigRequest(changes={"mandate_gate": {"mode": "enforce"}}),
            BackgroundTasks(), portfolio_id="desk")
    assert result["success"] is True and result["mandate_pass"] is None
    assert json.loads(path.read_text())["mandate_gate"]["mode"] == "enforce"
