"""`mcr config prune`: remove ignored settings from one desk, safely."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config_prune  # noqa: E402
import mcr  # noqa: E402
from config_keys import find_ignored_keys  # noqa: E402
from config_prune import PruneRefused, prune_all, prune_desk  # noqa: E402
from portfolio_config import (  # noqa: E402
    constraint_policy_from_config, migrate_config_document, validate_config_document,
)

REPO = Path(__file__).resolve().parents[2]


def _desk_config() -> dict:
    template = json.loads((REPO / "data" / "config.json").read_text())
    template["ai_driven"] = True
    template["max_positions"] = 12
    template["enforce_max_positions"] = True
    template["constraint_enforcement"]["max_positions"] = "hard"
    template["strategy_dna"] = "test mandate"
    return migrate_config_document(template)


def _write(tmp_path, desk="alpha", config=None) -> Path:
    path = tmp_path / "portfolios" / desk / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(config or _desk_config(), indent=2) + "\n")
    return path


def test_dry_run_lists_and_writes_nothing(tmp_path):
    path = _write(tmp_path)
    before = path.read_bytes()
    plan, backup = prune_desk("alpha", path, apply=False)
    assert backup is None
    assert plan.removed and plan.settings > 50
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["config.json"]


def test_max_is_pruned_like_any_other_desk(tmp_path):
    path = _write(tmp_path, desk="max")
    plan, backup = prune_desk("max", path, apply=True)
    assert plan.removed and backup.exists()
    assert find_ignored_keys(json.loads(path.read_text())) == []


def test_apply_removes_only_ignored_keys_and_keeps_a_backup(tmp_path):
    path = _write(tmp_path)
    original_text = path.read_text()
    original = json.loads(original_text)
    plan, backup = prune_desk("alpha", path, apply=True)

    assert backup.read_text() == original_text
    written = json.loads(path.read_text())
    assert find_ignored_keys(written) == []
    assert validate_config_document(written) == written
    assert path.read_text() == json.dumps(written, indent=2) + "\n"
    # Everything that is read is unchanged.
    assert constraint_policy_from_config(written) == constraint_policy_from_config(original)
    for key in ("max_position_pct", "max_positions", "max_loss_at_stop_pct",
                "default_stop_loss_pct", "risk_per_trade_pct", "strategy_dna"):
        assert written[key] == original[key]
    assert written["scoring"]["default_weights"] == original["scoring"]["default_weights"]
    assert written["enhanced_trading"]["layer1"]["regime_stops"] == \
        original["enhanced_trading"]["layer1"]["regime_stops"]
    assert written["enhanced_trading"]["layer3"] == {"sector_limit_pct": 40.0, "top3_limit_pct": 45.0}
    assert written["constraint_enforcement"]["sector_limit_pct"] == "disabled"
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".config.json")]


def test_second_apply_has_nothing_to_do(tmp_path):
    path = _write(tmp_path)
    prune_desk("alpha", path, apply=True)
    after_first = path.read_bytes()
    plan, backup = prune_desk("alpha", path, apply=True)
    assert plan.removed == [] and backup is None
    assert path.read_bytes() == after_first
    assert len(list(path.parent.glob("config.json.pre-prune-*"))) == 1


def test_a_config_that_does_not_validate_is_left_alone(tmp_path):
    config = _desk_config()
    config["max_loss_at_stop_pct"] = 99.0
    path = _write(tmp_path, config=config)
    before = path.read_bytes()
    with pytest.raises(PruneRefused, match="does not validate"):
        prune_desk("alpha", path, apply=True)
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == [".write.lock", "config.json"]


def test_a_failed_post_write_check_restores_the_original(tmp_path, monkeypatch):
    path = _write(tmp_path)
    before = path.read_bytes()
    real_write = config_prune.atomic_write_config

    def corrupting_write(target, config, **kwargs):
        tampered = dict(config, max_position_pct=1.0)
        return real_write(target, tampered, **kwargs)

    monkeypatch.setattr(config_prune, "atomic_write_config", corrupting_write)
    with pytest.raises(PruneRefused, match="differs"):
        prune_desk("alpha", path, apply=True)
    assert path.read_bytes() == before


def test_a_missing_config_is_refused(tmp_path):
    with pytest.raises(PruneRefused, match="no config"):
        prune_desk("alpha", tmp_path / "nope" / "config.json", apply=True)
    assert not (tmp_path / "nope").exists()


def test_from_file_cannot_be_combined_with_apply(tmp_path, capsys):
    path = _write(tmp_path)
    rc = mcr.main(["config", "prune", "--desk", "alpha", "--from-file", str(path), "--apply"])
    assert rc == 2
    assert "dry run for one" in capsys.readouterr().out


def test_cli_dry_run_and_apply_use_the_desk_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    path = _write(tmp_path)
    before = path.read_bytes()
    assert mcr.main(["config", "prune", "--desk", "alpha"]) == 0
    out = capsys.readouterr().out
    assert "would remove" in out and "nothing was written" in out
    assert path.read_bytes() == before
    assert mcr.main(["config", "prune", "--desk", "alpha", "--apply"]) == 0
    assert "backup copy" in capsys.readouterr().out
    assert path.read_bytes() != before
    assert os.environ["MCR_DATA_DIR"] == str(tmp_path)


def test_prune_all_writes_nothing_if_any_desk_is_refused(tmp_path):
    good = _write(tmp_path, desk="alpha")
    bad_config = _desk_config()
    bad_config["max_loss_at_stop_pct"] = 99.0
    bad = _write(tmp_path, desk="beta", config=bad_config)
    before = (good.read_bytes(), bad.read_bytes())
    with pytest.raises(PruneRefused, match="beta"):
        prune_all({"alpha": good, "beta": bad}, apply=True)
    assert (good.read_bytes(), bad.read_bytes()) == before
    assert not list(tmp_path.rglob("config.json.pre-prune-*"))


def test_prune_all_dry_run_then_apply_each_with_its_own_backup(tmp_path):
    paths = {d: _write(tmp_path, desk=d) for d in ("alpha", "max", "gamma")}
    originals = {d: p.read_bytes() for d, p in paths.items()}
    results = prune_all(paths, apply=False)
    assert [d for d, _, _ in results] == ["alpha", "max", "gamma"]
    assert {d: p.read_bytes() for d, p in paths.items()} == originals
    results = prune_all(paths, apply=True)
    for desk, plan, backup in results:
        assert plan.removed and backup.read_bytes() == originals[desk]
        assert find_ignored_keys(json.loads(paths[desk].read_text())) == []
    assert len(list(tmp_path.rglob("config.json.pre-prune-*"))) == 3


def test_cli_all_covers_every_registered_desk(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    paths = {d: _write(tmp_path, desk=d) for d in ("alpha", "max")}
    registry = {"portfolios": {d: {"id": d, "name": d, "status": "active",
                                   "universe": "microcap", "created": "2026-01-01T00:00:00",
                                   "starting_capital": 1000.0} for d in paths}}
    (tmp_path / "portfolios.json").write_text(json.dumps(registry))
    assert mcr.main(["config", "prune", "--all"]) == 0
    out = capsys.readouterr().out
    assert "alpha: would remove" in out and "max: would remove" in out and "nothing was written" in out
    assert mcr.main(["config", "prune", "--all", "--apply"]) == 0
    assert all(find_ignored_keys(json.loads(p.read_text())) == [] for p in paths.values())
    assert mcr.main(["config", "prune", "--all", "--desk", "alpha"]) == 2
    assert mcr.main(["config", "prune"]) == 2
