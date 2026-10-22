"""Keeping a desk's mechanics in step with its Strategy DNA (2026-10-22).

The asymmetric desk's DNA said "market caps under $300M" while its discovery
filter allowed any size, so every watchlist name was ineligible and the PM sat
in cash arguing with its own watchlist. Editing the DNA changed nothing else.
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dna_change as dc  # noqa: E402

INTERVIEW = {
    "refined_dna": "Sub-$300M names right after a fundamental inflection. 4-6 positions.",
    "screener": {"market_cap_min": 50_000_000, "market_cap_max": 300_000_000,
                 "why": "the mandate says under $300M"},
    "params": {
        "max_positions": {"value": 6, "why": "max 4-6 positions"},
        "max_position_pct": {"value": 25.0, "why": "sized to hurt if wrong"},
        "stop_loss_pct": {"value": 18.0, "why": "violent re-ratings need room"},
    },
}


def config(**over):
    base = {
        "strategy_dna": "old mandate",
        "max_positions": 12,
        "max_position_pct": 20.0,
        "default_stop_loss_pct": 15.0,
        "universe": {"filters": {"min_market_cap_m": 50, "max_market_cap_m": 900_000_000}},
    }
    base.update(over)
    return base


def test_proposal_lists_only_settings_that_change_with_reasons():
    p = dc.build_proposal(config(), INTERVIEW, "new mandate")
    by = {c["path"]: c for c in p["changes"]}
    assert set(by) == {"universe.filters.max_market_cap_m", "max_positions",
                       "max_position_pct", "default_stop_loss_pct"}
    assert by["universe.filters.max_market_cap_m"]["before"] == 900_000_000
    assert by["universe.filters.max_market_cap_m"]["after"] == 300.0
    assert by["universe.filters.max_market_cap_m"]["why"] == "the mandate says under $300M"
    assert by["max_positions"]["after"] == 6 and isinstance(by["max_positions"]["after"], int)
    assert p["dna_sha256"] == dc.dna_sha("new mandate")
    assert p["refined_dna"] == INTERVIEW["refined_dna"]
    assert p["derivation"]["values"]["universe.filters.max_market_cap_m"] == 300.0


@pytest.mark.parametrize("bad", [None, "lots", -5, 0, float("nan")])
def test_unusable_interview_values_are_skipped_not_written(bad):
    interview = json.loads(json.dumps(INTERVIEW))
    interview["params"]["max_positions"]["value"] = bad
    paths = {c["path"] for c in dc.build_proposal(config(), interview, "x")["changes"]}
    assert "max_positions" not in paths


def test_inverted_market_cap_range_is_refused():
    interview = json.loads(json.dumps(INTERVIEW))
    interview["screener"]["market_cap_min"] = 500_000_000
    paths = {c["path"] for c in dc.build_proposal(config(), interview, "x")["changes"]}
    assert not paths & {"universe.filters.min_market_cap_m", "universe.filters.max_market_cap_m"}


def test_alignment_flags_dna_edited_after_settings_were_derived():
    cfg = config(strategy_dna="edited again",
                 dna_derivation={"dna_sha256": dc.dna_sha("new mandate"), "values": {}})
    codes = {w["code"] for w in dc.alignment(cfg, [])["warnings"]}
    assert "DNA_CHANGED_SINCE_DERIVATION" in codes


def test_alignment_counts_watchlist_names_outside_the_derived_size_range():
    cfg = config(strategy_dna="new mandate", dna_derivation={
        "dna_sha256": dc.dna_sha("new mandate"),
        "values": {"universe.filters.min_market_cap_m": 50.0,
                   "universe.filters.max_market_cap_m": 300.0}})
    rows = [{"ticker": "A", "market_cap_m": 120.0}, {"ticker": "B", "market_cap_m": 2295.0},
            {"ticker": "C", "market_cap_m": None}, {"ticker": "D", "market_cap_m": 31.0}]
    report = dc.alignment(cfg, rows)
    out = next(w for w in report["warnings"] if w["code"] == "WATCHLIST_OUTSIDE_DNA_SIZE")
    assert out["count"] == 2 and out["of"] == 3 and out["examples"] == ["B", "D"]
    assert report["eligible_by_size"] == 1


def test_alignment_is_quiet_when_dna_and_watchlist_agree():
    cfg = config(strategy_dna="new mandate", dna_derivation={
        "dna_sha256": dc.dna_sha("new mandate"),
        "values": {"universe.filters.max_market_cap_m": 300.0}})
    assert dc.alignment(cfg, [{"ticker": "A", "market_cap_m": 120.0}])["warnings"] == []


def test_desk_without_a_derivation_gets_an_info_note_not_a_warning():
    report = dc.alignment(config(), [{"ticker": "A", "market_cap_m": 10_000.0}])
    assert report["warnings"] == []
    assert report["derived"] is False


def test_strategy_change_block_shows_until_the_pm_writes_a_new_journal(tmp_path):
    changed = datetime(2026, 10, 22, 13, 0)
    cfg = config(strategy_dna_changed_at=changed.isoformat(timespec="seconds"))
    history = tmp_path / "journal_history.jsonl"
    history.write_text(json.dumps({"ts": (changed - timedelta(days=1)).isoformat()}) + "\n")
    block = dc.strategy_change_block(cfg, history)
    assert "2026-10-22" in block and "previous strategy" in block
    with history.open("a") as f:
        f.write(json.dumps({"ts": (changed + timedelta(minutes=5)).isoformat()}) + "\n")
    assert dc.strategy_change_block(cfg, history) == ""


def test_strategy_change_block_states_facts_without_arguing_a_direction(tmp_path):
    cfg = config(strategy_dna_changed_at="2026-10-22T13:00:00")
    block = dc.strategy_change_block(cfg, tmp_path / "missing.jsonl").lower()
    assert block
    for steer in ("should", "deploy", "buy", "sell", "more aggressive", "cash"):
        assert steer not in block, steer


def test_no_block_when_the_dna_never_changed(tmp_path):
    assert dc.strategy_change_block(config(), tmp_path / "missing.jsonl") == ""
