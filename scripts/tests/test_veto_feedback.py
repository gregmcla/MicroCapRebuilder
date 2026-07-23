#!/usr/bin/env python3
"""The operator's vetoes must reach the next prompt.

Found 2026-07-23: 18 proposals were unchecked before EXECUTE and recorded as
audit drops — 15 of them the SAME SPCX sell, across max/gov-infra/manualbuy,
from 06-23 to 07-10. Nothing carried that back to the model, so it re-proposed
the identical sale eight times on max alone. The drop record also discarded
`shares` and `price`, so the size of what was declined was invisible everywhere.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import veto_feedback as vf


def _trace(tmp, pid, trace_id, started, drops):
    d = tmp / "portfolios" / pid / "decisions"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{trace_id}.json").write_text(json.dumps({
        "trace_id": trace_id,
        "started_at": started,
        "steps": [],
        "execute_step": {"step_name": "execute", "started_at": started, "drops": drops},
    }))


def _veto(ticker, action="SELL", shares=4188, price=153.23):
    return {"ticker": ticker, "reason": f"user_unchecked ({action})",
            "dropped_at": "user_unchecked", "action_type": action,
            "shares": shares, "price": price, "proposal_id": f"p-{ticker}"}


# ── collection ────────────────────────────────────────────────────────────────

def test_collects_user_vetoes_only(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _trace(tmp_path, "max", "t1", "2026-07-10T10:00:00", [
        _veto("SPCX"),
        {"ticker": "FELE", "dropped_at": "cash", "reason": "cash"},   # not a veto
    ])
    out = vf.recent_vetoes("max", lookback_days=3650)
    assert [v["ticker"] for v in out] == ["SPCX"]


def test_aggregates_repeat_vetoes_of_the_same_proposal(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    for i, day in enumerate(["2026-07-02", "2026-07-05", "2026-07-08"]):
        _trace(tmp_path, "max", f"t{i}", f"{day}T10:00:00", [_veto("SPCX")])
    out = vf.recent_vetoes("max", lookback_days=3650)
    assert len(out) == 1
    assert out[0]["times"] == 3
    assert out[0]["last_date"] == "2026-07-08"
    assert out[0]["action"] == "SELL"


def test_respects_the_lookback_window(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _trace(tmp_path, "max", "old", "2020-01-01T10:00:00", [_veto("OLD")])
    assert vf.recent_vetoes("max", lookback_days=30) == []


def test_no_decisions_dir_is_empty_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    assert vf.recent_vetoes("ghost-desk") == []


def test_unreadable_trace_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    d = tmp_path / "portfolios" / "max" / "decisions"
    d.mkdir(parents=True)
    (d / "broken.json").write_text("{not json")
    _trace(tmp_path, "max", "ok", "2026-07-10T10:00:00", [_veto("SPCX")])
    assert [v["ticker"] for v in vf.recent_vetoes("max", lookback_days=3650)] == ["SPCX"]


def test_missing_size_still_records_the_veto(tmp_path, monkeypatch):
    # Legacy records (pre-2026-07-23) dropped shares/price. The veto still counts.
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _trace(tmp_path, "max", "t", "2026-07-10T10:00:00",
           [{"ticker": "SPCX", "dropped_at": "user_unchecked",
             "reason": "user_unchecked (SELL)"}])
    out = vf.recent_vetoes("max", lookback_days=3650)
    assert out[0]["ticker"] == "SPCX"
    assert out[0]["shares"] is None
    assert out[0]["action"] == "SELL"      # recovered from the reason string


# ── the prompt block ──────────────────────────────────────────────────────────

def test_block_is_empty_with_no_vetoes():
    assert vf.format_veto_block([]) == ""
    assert vf.format_veto_block(None) == ""


def test_block_names_ticker_action_and_count():
    block = vf.format_veto_block([
        {"ticker": "SPCX", "action": "SELL", "times": 8, "last_date": "2026-07-10",
         "shares": 4188, "price": 145.30},
    ])
    assert "SPCX" in block and "SELL" in block
    assert "8" in block
    assert "2026-07-10" in block
    assert "OPERATOR" in block.upper()


def test_block_marks_a_still_held_ticker():
    block = vf.format_veto_block(
        [{"ticker": "SPCX", "action": "SELL", "times": 8, "last_date": "2026-07-10",
          "shares": 4188, "price": 145.30}],
        held_tickers={"SPCX"},
    )
    assert "still held" in block.lower()


def test_block_states_facts_without_arguing_a_direction():
    """A prompt block's job is to remove a false belief, not to install a new
    one. It must not tell the desk what to conclude."""
    block = vf.format_veto_block([
        {"ticker": "SPCX", "action": "SELL", "times": 8, "last_date": "2026-07-10",
         "shares": 4188, "price": 145.30},
    ]).lower()
    for banned in ("do not propose", "stop proposing", "you should", "never propose"):
        assert banned not in block


def test_block_asks_for_reasoning_on_a_repeat():
    block = vf.format_veto_block([
        {"ticker": "SPCX", "action": "SELL", "times": 8, "last_date": "2026-07-10",
         "shares": 4188, "price": 145.30},
    ]).lower()
    assert "changed" in block


# ── the record now keeps size ─────────────────────────────────────────────────

def test_drop_record_captures_shares_and_price():
    """unified_analysis discarded shares/price when writing the audit drop, so
    all 18 live records read $0 notional and the cost was unquantifiable."""
    import ast
    src = (Path(__file__).resolve().parent.parent / "unified_analysis.py").read_text()
    i = src.index("for rej in user_rejected_proposals:")
    block = src[i:i + 900]
    for field in ('"shares"', '"price"', '"action_type"'):
        assert field in block, f"{field} missing from the audit drop record"
