"""DNA version history: append, read, rollback payload (Talk First, Task 1.1)."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dna_history  # noqa: E402


def test_first_change_seeds_baseline_then_appends(tmp_path):
    cfg = tmp_path / "config.json"
    before = {"strategy_dna": "Old", "max_positions": 12, "strategy_dna_changed_at": "2026-11-01T09:00:00"}
    after = {**before, "strategy_dna": "New"}
    entry = dna_history.append_change(cfg, before, after, source="settings")
    rows = dna_history.read_history(cfg)
    assert [r["source"] for r in rows] == ["baseline", "settings"]
    assert rows[0]["dna"] == "Old" and rows[0]["changed_at"] == "2026-11-01T09:00:00"
    assert rows[1]["dna"] == "New" and rows[1]["version"] == 2 and entry["source"] == "settings"


def test_baseline_falls_back_to_created_at_then_none(tmp_path):
    cfg = tmp_path / "config.json"
    dna_history.append_change(cfg, {"strategy_dna": "A", "created_at": "2026-10-01T10:00:00"},
                              {"strategy_dna": "B"}, source="settings")
    assert dna_history.read_history(cfg)[0]["changed_at"] == "2026-10-01T10:00:00"
    other = tmp_path / "other" / "config.json"
    other.parent.mkdir()
    dna_history.append_change(other, {"strategy_dna": "A"}, {"strategy_dna": "B"}, source="settings")
    assert dna_history.read_history(other)[0]["changed_at"] is None


def test_unrelated_setting_change_appends_nothing(tmp_path):
    cfg = tmp_path / "config.json"
    before = {"strategy_dna": "Same", "max_positions": 12, "price_facts_prompt": False}
    after = {**before, "price_facts_prompt": True}
    assert dna_history.append_change(cfg, before, after, source="settings") is None
    assert not dna_history.history_path(cfg).exists()


def test_derivation_only_change_appends_nothing(tmp_path):
    cfg = tmp_path / "config.json"
    before = {"strategy_dna": "Same", "dna_derivation": {"dna_sha256": "a", "values": {}}}
    after = {**before, "dna_derivation": {"dna_sha256": "b", "values": {}}}
    assert dna_history.append_change(cfg, before, after, source="settings") is None


def test_whitespace_only_dna_edit_appends_nothing(tmp_path):
    cfg = tmp_path / "config.json"
    assert dna_history.append_change(cfg, {"strategy_dna": "Same"}, {"strategy_dna": "Same \n"},
                                     source="settings") is None


def test_settings_only_change_is_a_version(tmp_path):
    cfg = tmp_path / "config.json"
    before = {"strategy_dna": "Same", "max_positions": 12, "enforce_max_positions": True,
              "constraint_enforcement": {"max_positions": "hard"}}
    after = {**before, "max_positions": 10}
    entry = dna_history.append_change(cfg, before, after, source="settings")
    assert entry["source"] == "settings" and entry["settings"]["max_positions"] == 10
    rows = dna_history.read_history(cfg)
    assert [r["settings"]["max_positions"] for r in rows] == [12, 10]


def test_snapshot_records_nested_settings_and_missing_as_none():
    snap = dna_history.snapshot({
        "strategy_dna": "Text",
        "universe": {"filters": {"min_market_cap_m": 50}},
        "max_positions": 8,
        "constraint_enforcement": {"max_positions": "hard", "max_position_pct": "hard"},
        "dna_derivation": {"dna_sha256": "x", "values": {}},
    })
    assert snap["dna"] == "Text"
    assert snap["dna_sha256"] == dna_history.dna_change.dna_sha("Text")
    assert snap["settings"]["universe.filters.min_market_cap_m"] == 50
    assert snap["settings"]["universe.filters.max_market_cap_m"] is None
    assert snap["settings"]["constraint_enforcement.max_positions"] == "hard"
    assert set(snap["settings"]) == set(dna_history.DNA_SETTING_PATHS)
    assert snap["derivation"] == {"dna_sha256": "x", "values": {}}


def test_rollback_changes_carry_text_and_settings():
    entry = {"dna": "Old", "settings": {"universe.filters.min_market_cap_m": 50.0,
             "universe.filters.max_market_cap_m": None, "max_positions": 12,
             "max_position_pct": 10.0, "default_stop_loss_pct": 8.0,
             "enforce_max_positions": True, "constraint_enforcement.max_positions": "hard",
             "constraint_enforcement.max_position_pct": "hard"},
             "derivation": {"dna_sha256": "x", "values": {}}}
    ch = dna_history.rollback_changes(entry)
    assert ch["strategy_dna"] == "Old"
    assert ch["universe"]["filters"] == {"min_market_cap_m": 50.0, "max_market_cap_m": None}
    assert ch["constraint_enforcement"] == {"max_positions": "hard", "max_position_pct": "hard"}
    assert ch["dna_derivation"] == {"dna_sha256": "x", "values": {}}
    assert ch["max_positions"] == 12 and ch["enforce_max_positions"] is True


def test_rollback_changes_without_derivation_leave_it_out():
    ch = dna_history.rollback_changes({"dna": "Old", "settings": {}, "derivation": None})
    assert "dna_derivation" not in ch
    # every setting path travels, as None when the entry did not record it
    assert ch["max_positions"] is None
    assert ch["universe"]["filters"] == {"min_market_cap_m": None, "max_market_cap_m": None}
    # ...except the contract switches, which are derived from their numbers
    assert ch["enforce_max_positions"] is False
    assert ch["constraint_enforcement"] == {"max_positions": "disabled", "max_position_pct": "disabled"}


def test_rollback_changes_derive_missing_switches_from_numbers():
    ch = dna_history.rollback_changes({"dna": "Old", "settings": {"max_positions": 9, "max_position_pct": 12.0}})
    assert ch["enforce_max_positions"] is True
    assert ch["constraint_enforcement"] == {"max_positions": "hard", "max_position_pct": "hard"}


def test_corrupt_line_is_skipped_not_raised(tmp_path, caplog):
    cfg = tmp_path / "config.json"
    dna_history.append_change(cfg, {"strategy_dna": "A"}, {"strategy_dna": "B"}, source="settings")
    with dna_history.history_path(cfg).open("a") as f:
        f.write("{not json\n")
        f.write("[1, 2]\n")
    dna_history.append_change(cfg, {"strategy_dna": "B"}, {"strategy_dna": "C"}, source="settings")
    rows = dna_history.read_history(cfg)
    assert [r["dna"] for r in rows] == ["A", "B", "C"]
    # version is the line number, so a skipped line leaves a gap rather than renumbering
    assert [r["version"] for r in rows] == [1, 2, 5]
    assert "dna_history" in caplog.text


def test_chat_source_records_chat_id(tmp_path):
    cfg = tmp_path / "config.json"
    chat_id = "a" * 32
    entry = dna_history.append_change(cfg, {"strategy_dna": "A"}, {"strategy_dna": "B"},
                                      source="chat", chat_id=chat_id)
    assert entry["chat_id"] == chat_id
    assert dna_history.read_history(cfg)[-1]["chat_id"] == chat_id


def test_unknown_source_is_refused(tmp_path):
    with pytest.raises(ValueError):
        dna_history.append_change(tmp_path / "config.json", {"strategy_dna": "A"},
                                  {"strategy_dna": "B"}, source="bogus")
    with pytest.raises(ValueError):
        dna_history.record_birth(tmp_path / "config.json", {"strategy_dna": "A"}, source="settings")


def test_record_birth_writes_one_entry(tmp_path):
    cfg = tmp_path / "config.json"
    now = datetime(2026, 12, 18, 9, 30)
    entry = dna_history.record_birth(cfg, {"strategy_dna": "Born", "max_positions": 6},
                                     source="forked", parent_id="max", now=now)
    rows = dna_history.read_history(cfg)
    assert len(rows) == 1 and rows[0]["source"] == "forked" and rows[0]["parent_id"] == "max"
    assert rows[0]["changed_at"] == "2026-12-18T09:30:00" == entry["changed_at"]
    # a later edit does not seed a second baseline
    dna_history.append_change(cfg, {"strategy_dna": "Born"}, {"strategy_dna": "Grown"}, source="settings")
    assert [r["source"] for r in dna_history.read_history(cfg)] == ["forked", "settings"]


def test_entry_line_shape(tmp_path):
    cfg = tmp_path / "config.json"
    dna_history.append_change(cfg, {"strategy_dna": "A"}, {"strategy_dna": "B"}, source="rollback",
                              now=datetime(2026, 12, 18, 10, 0))
    line = json.loads(dna_history.history_path(cfg).read_text().splitlines()[-1])
    assert set(line) == {"dna", "dna_sha256", "settings", "derivation", "changed_at",
                         "source", "chat_id", "parent_id"}
    assert line["changed_at"] == "2026-12-18T10:00:00" and line["source"] == "rollback"


def test_read_history_missing_file_is_empty(tmp_path):
    assert dna_history.read_history(tmp_path / "config.json") == []
