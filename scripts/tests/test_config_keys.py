"""The list of ignored desk-config keys (scripts/config_keys.py).

The list is a measured claim: nothing reads these keys. The guard below keeps
that true, so a setting that starts being read must leave the list instead of
being reported as ignored while it does something.
"""
import ast
import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config_keys  # noqa: E402
from config_keys import (  # noqa: E402
    IGNORED_KEYS, find_ignored_keys, note_ignored_keys, strip_ignored_keys,
)
from portfolio_config import migrate_config_document  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

# Last path segments too common to search for by name; the unique parent block
# of each is covered by its own entry or by the readers' review in the PR.
GENERIC_NAMES = {"enabled", "days", "file", "thresholds", "scan_frequency"}

# Literals that legitimately exist for another purpose, with the reason.
ALLOWED_LITERALS = {
    "data_provider": "decision_trace redacts a leftover provider key from a config snapshot",
    "regime_bear_auto_enable": "capital_preservation's unread built-in default",
    "max_correlated_positions": "portfolio_config still accepts the switch so files that carry it validate",
}


def _production_files():
    files = list((REPO / "scripts").glob("*.py")) + list((REPO / "api").rglob("*.py"))
    skip = {"config_keys.py", "config_prune.py"}
    return [f for f in files if f.name not in skip]


def _string_literals():
    found = {}
    for path in _production_files():
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.setdefault(node.value, set()).add(path.name)
    return found


def test_no_ignored_key_is_read_by_name():
    literals = _string_literals()
    read = {}
    for pattern, _why in IGNORED_KEYS:
        name = pattern.split(".")[-1]
        if name in GENERIC_NAMES or name == "*":
            continue
        files = literals.get(name, set())
        if files and name not in ALLOWED_LITERALS:
            read[pattern] = sorted(files)
    assert not read, (
        "these keys are listed as ignored but a production file names them; "
        f"if they are read now, remove them from config_keys.IGNORED_KEYS: {read}"
    )


def test_every_entry_is_well_formed_and_unique():
    paths = [p for p, _ in IGNORED_KEYS]
    assert len(paths) == len(set(paths))
    for path in paths:
        assert path and all(path.split(".")), path


def test_kept_keys_are_never_listed():
    kept_prefixes = (
        "birth", "strategy", "dna_derivation", "created_at", "risk_per_trade_basis",
        "max_loss_at_stop_source", "learning.cross_dna_transfer",
        "constraint_enforcement.evidence_mode", "constraint_enforcement.sector_limit_pct",
        "constraint_enforcement.top3_limit_pct",
        "enhanced_trading.layer3.sector_limit_pct", "enhanced_trading.layer3.top3_limit_pct",
        "execution",
    )
    for path, _ in IGNORED_KEYS:
        assert not path.startswith(kept_prefixes), path


def _template():
    return json.loads((REPO / "data" / "config.json").read_text())


def test_template_reports_and_strips_cleanly():
    template = _template()
    found = find_ignored_keys(template)
    assert found, "the tracked template still carries ignored settings"
    stripped = strip_ignored_keys(template)
    assert find_ignored_keys(stripped) == []
    # Strip is idempotent and never touches the input.
    assert strip_ignored_keys(stripped) == stripped
    assert find_ignored_keys(template) == found


def test_strip_removes_only_listed_keys():
    template = _template()
    stripped = strip_ignored_keys(template)

    def leaves(node, prefix=()):
        if isinstance(node, dict) and node:
            for key, value in node.items():
                yield from leaves(value, prefix + (key,))
        else:
            yield prefix, node

    before = dict(leaves(template))
    after = dict(leaves(stripped))
    assert set(after) <= set(before)
    assert all(after[path] == before[path] for path in after)
    removed = set(before) - set(after)
    assert removed, "nothing was removed"
    reported = {
        tuple(item["path"].split(".")) for item in find_ignored_keys(template)
    }
    assert all(
        any(path[:len(r)] == r for r in reported) for path in removed
    ), "a key outside the reported blocks was removed"


def test_sector_and_top3_limits_survive_strip():
    stripped = strip_ignored_keys(_template())
    layer3 = stripped["enhanced_trading"]["layer3"]
    assert layer3 == {"sector_limit_pct": 40.0, "top3_limit_pct": 45.0}
    enforcement = stripped["constraint_enforcement"]
    assert enforcement["sector_limit_pct"] == "disabled"
    assert enforcement["top3_limit_pct"] == "disabled"
    assert "max_correlated_positions" not in enforcement


def test_wildcard_matches_every_timeframe():
    config = {"scoring": {"momentum": {"timeframes": {
        "short": {"days": 5, "weight": 0.2}, "long": {"days": 60, "weight": 0.3}}}}}
    assert [item["path"] for item in find_ignored_keys(config)] == [
        "scoring.momentum.timeframes.short.days", "scoring.momentum.timeframes.long.days",
    ]
    assert strip_ignored_keys(config)["scoring"]["momentum"]["timeframes"] == {
        "short": {"weight": 0.2}, "long": {"weight": 0.3},
    }


def test_unknown_keys_are_never_reported():
    config = {"some_future_setting": 1, "discovery": {"max_candidates": 5}}
    assert find_ignored_keys(config) == []
    assert strip_ignored_keys(config) == config


def test_note_logs_once_and_never_raises(caplog):
    config_keys._NOTED.clear()
    config = {"chart_days": 30, "data_provider": {"primary": "yfinance"}}
    with caplog.at_level(logging.INFO, logger="config_keys"):
        first = note_ignored_keys("some-desk", config)
        note_ignored_keys("some-desk", config)
    assert [item["path"] for item in first] == ["chart_days", "data_provider"]
    messages = [r.getMessage() for r in caplog.records if "some-desk" in r.getMessage()]
    assert len(messages) == 1 and "ignored" in messages[0]
    # A value that cannot be inspected is logged, not raised.
    assert note_ignored_keys("bad", object()) == []  # type: ignore[arg-type]


def test_loading_a_config_with_ignored_keys_still_succeeds():
    migrated = migrate_config_document({
        "starting_capital": 1000.0, "ai_driven": True,
        "chart_days": 30, "learning": {"auto_tuning": {"enabled": True}},
        "enhanced_trading": {"layer2": {"min_conviction": 45}},
    })
    assert migrated["chart_days"] == 30
    assert migrated["learning"]["auto_tuning"] == {"enabled": True}
    assert "review_period_trades" not in migrated["learning"]


@pytest.mark.parametrize("desk", ["x"])
def test_data_files_load_config_reports_but_loads(tmp_path, monkeypatch, caplog, desk):
    import data_files
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path)
    monkeypatch.setattr(data_files, "DATA_DIR", tmp_path)
    (tmp_path / desk).mkdir()
    (tmp_path / desk / "config.json").write_text(json.dumps(
        migrate_config_document({"starting_capital": 1000.0, "chart_days": 30})))
    config_keys._NOTED.clear()
    with caplog.at_level(logging.INFO, logger="config_keys"):
        config = data_files.load_config(desk)
    assert config["chart_days"] == 30
    assert any("ignored" in r.getMessage() for r in caplog.records)


def test_a_new_desk_starts_without_ignored_keys(tmp_path):
    from unittest.mock import patch

    with patch("portfolio_registry.portfolios_dir", lambda: tmp_path), \
         patch("portfolio_registry.registry_file", lambda: tmp_path / "portfolios.json"), \
         patch("portfolio_registry.load_registry",
               return_value={"portfolios": {}, "default_portfolio": None}), \
         patch("portfolio_registry.save_registry"):
        from portfolio_registry import create_portfolio
        create_portfolio(
            portfolio_id="newborn", name="Newborn", universe="microcap",
            starting_capital=100000, ai_driven=True, strategy_dna="a test mandate",
            ai_config={"reentry_guard": {"lookback_days": 30}},
        )
    born = json.loads((tmp_path / "newborn" / "config.json").read_text())
    assert find_ignored_keys(born) == []
    # The factory re-saves through the migrating writer; that must not bring them back.
    assert find_ignored_keys(migrate_config_document(born)) == []
    assert born["enhanced_trading"]["layer3"] == {"sector_limit_pct": 40.0, "top3_limit_pct": 45.0}
    assert set(born["enhanced_trading"]["reentry_guard"]) == {
        "enabled", "lookback_days", "meaningful_change_threshold_pts",
    }
    assert born["constraint_enforcement"]["sector_limit_pct"] == "disabled"
    assert born["constraint_enforcement"]["top3_limit_pct"] == "disabled"
    # Review phase 6 protective-sell switches: written, and written off.
    assert born["execution"]["protective_sells_on_crash_days"] is False
    assert born["execution"]["protective_sells_skip_drift_guard"] is False


def test_phase6_switches_are_never_reported_as_ignored():
    config = migrate_config_document({
        "starting_capital": 1000.0, "ai_driven": True,
        "execution": {"protective_sells_on_crash_days": True,
                      "protective_sells_skip_drift_guard": True},
        "enhanced_trading": {"layer3": {"sector_limit_pct": 30.0, "top3_limit_pct": 50.0}},
    })
    config["constraint_enforcement"]["sector_limit_pct"] = "hard"
    config["constraint_enforcement"]["top3_limit_pct"] = "hard"
    config["constraint_enforcement"].pop("max_correlated_positions")  # ignored, as listed
    assert find_ignored_keys(config) == []
    assert strip_ignored_keys(config) == config
