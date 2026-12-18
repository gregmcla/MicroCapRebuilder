"""Talk First chat context (Task 3.2): read-only, labelled, ordered."""
import json
import re
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

import decision_trace
import portfolio_journal
import talk_context

PID = "talkdesk"


def _state(**config):
    positions = pd.DataFrame([
        {"ticker": "IBEX", "shares": 300, "avg_cost_basis": 10.0, "current_price": 12.5,
         "market_value": 3750.0, "unrealized_pnl_pct": 25.0, "stop_loss": 11.0,
         "take_profit": 16.0, "entry_date": "", "sector": "Technology"},
    ])
    cfg = {"strategy_dna": "Buy growing small companies. Cut losers fast.", "max_positions": 10,
           "max_position_pct": 12.0, "memory_enabled": True, "journal_enabled": True}
    cfg.update(config)
    return SimpleNamespace(positions=positions, transactions=pd.DataFrame(), snapshots=pd.DataFrame(),
                           cash=96_250.0, total_equity=100_000.0, num_positions=1, config=cfg,
                           portfolio_id=PID, timestamp=datetime(2026, 12, 17, 16, 5), stale_alerts={})


PROMPT = ("HEADER\nMARKET REGIME: sideways tape, breadth thin\nMACRO: oil at $103\n"
          "CANDIDATES:\n  ABCD $21.00 score 81\n  EFGH $7.50 score 74\nFOOTER")


def _seed_trace(root, *, spans=True, mode="full", trace_id="t1", steered=False):
    d = root / "portfolios" / PID / "decisions"
    d.mkdir(parents=True, exist_ok=True)
    regime = "MARKET REGIME: sideways tape, breadth thin"
    macro = "MACRO: oil at $103"
    cands = "CANDIDATES:\n  ABCD $21.00 score 81\n  EFGH $7.50 score 74"
    step = {"step_name": "ai_allocator_prompt", "prompt_text": PROMPT,
            "presented_prices": {"ABCD": 21.0, "EFGH": 7.5, "IBEX": 12.4}}
    if spans:
        step["section_spans"] = {k: [PROMPT.index(t), PROMPT.index(t) + len(t)]
                                 for k, t in (("regime", regime), ("macro", macro), ("candidates", cands))}
    steps = [{"step_name": "watchlist_scoring", "candidates": [{"ticker": "ABCD", "score": 81.0},
                                                               {"ticker": "EFGH", "score": 74.0}]},
             step,
             {"step_name": "ai_allocator_call", "raw_response": json.dumps({"portfolio_thesis": "Stay patient."})},
             {"step_name": "ai_allocator_validate", "validations": [{"accepted": True, "action_type": "BUY"}]}]
    (d / f"{trace_id}.json").write_text(json.dumps({"trace_id": trace_id, "steps": steps}))
    with (d / ".index.jsonl").open("a") as f:
        f.write(json.dumps({"trace_id": trace_id, "timestamp": "2026-12-17T15:40:00", "mode": mode,
                            "steered": steered}) + "\n")


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    d = tmp_path / "portfolios" / PID
    d.mkdir(parents=True)
    (d / "journal.md").write_text("I think IBEX is worth $40 and I hold 900 shares.")
    _seed_trace(tmp_path)
    return tmp_path


def _build(state=None):
    s = state or _state()
    return talk_context.build_context(PID, now=datetime(2026, 12, 18, 9, 30), load_state=lambda _pid: s)


def test_context_orders_and_labels_sections(desk):
    ctx = _build()
    assert ctx.system_text.startswith("You are the portfolio manager of the desk described below")
    order = [n for n in talk_context.SECTION_ORDER if n in ctx.sections]
    assert list(ctx.sections) == order
    assert {"strategy_dna", "books", "recent_runs", "journal", "market", "candidates"} <= set(ctx.sections)
    text = ctx.system_text
    heads = ["STRATEGY DNA:", "BOOKS AS SAVED (as of ", "RECENT ANALYZE RUNS", "PM JOURNAL (",
             "MARKET, FROM THE LAST ANALYZE (as of 2026-12-17 15:40)",
             "CANDIDATES THE PM WAS SHOWN AT THE LAST ANALYZE (as of 2026-12-17 15:40; prices are from then)"]
    positions = [text.index(h) for h in heads]
    assert positions == sorted(positions)
    assert "Buy growing small companies" in text
    assert "IBEX" in text and "CURRENT POSITIONS" in text
    assert "1 buys, 0 sells passed validation; thesis: \u201cStay patient.\u201d" in text
    assert ctx.as_of == "2026-12-18T09:30:00"


def test_journal_labelled_as_notes_not_facts(desk):
    text = _build().system_text
    i = text.index("PM JOURNAL (the PM's own notes. They are not facts: where they disagree with the books above, the books are right.)")
    assert text.index("I hold 900 shares", i) > i
    assert text.index("BOOKS AS SAVED") < i


def test_memory_off_hides_trades_vetoes_observations_and_journal(desk):
    ctx = _build(_state(memory_enabled=False))
    assert not {"trade_history", "vetoes", "observations", "journal"} & set(ctx.sections)
    assert "900 shares" not in ctx.system_text
    assert "books" in ctx.sections and "candidates" in ctx.sections


def test_candidates_quoted_from_last_run_span(desk):
    text = _build().system_text
    assert "CANDIDATES:\n  ABCD $21.00 score 81\n  EFGH $7.50 score 74" in text
    assert "MARKET REGIME: sideways tape, breadth thin\nMACRO: oil at $103" in text
    assert "HEADER" not in text and "FOOTER" not in text


def test_old_trace_without_spans_uses_compact_list(desk):
    _seed_trace(desk, spans=False, trace_id="t2")
    text = _build().system_text
    assert "Only the top scores were recorded for this run:\n- ABCD: score 81.0\n- EFGH: score 74.0" in text
    assert "MARKET, FROM THE LAST ANALYZE" not in text


def test_recent_calls_skip_other_modes_and_mark_steered(desk):
    _seed_trace(desk, trace_id="t3", mode="buys_only")
    _seed_trace(desk, trace_id="t4", steered=True)
    calls = decision_trace.recent_calls(PID, 3)
    assert [c["trace_id"] for c in calls] == ["t4", "t1"]
    assert calls[0]["steered"] is True and calls[1]["steered"] is False
    assert decision_trace.latest_call(PID)["trace_id"] == "t4"
    assert "; steered by a plan" in _build().system_text


def test_no_scan_or_health_text(desk):
    text = _build().system_text
    assert not re.search(r"\b(scan|health|degraded|stale|pipeline|coverage)\b", text, re.I)


def _tree(root):
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


def test_build_context_writes_nothing(desk):
    before = _tree(desk)
    dirs = sorted(str(p) for p in desk.rglob("*") if p.is_dir())
    _build()
    assert _tree(desk) == before
    assert sorted(str(p) for p in desk.rglob("*") if p.is_dir()) == dirs


def test_facts_merge_books_over_candidates(desk):
    facts = _build().facts
    assert facts["IBEX"] == {"held_shares": 300.0, "price": 12.5, "stop": 11.0, "source": "books"}
    assert facts["ABCD"] == {"held_shares": 0.0, "price": 21.0, "stop": None, "source": "chat"}


def test_no_trace_no_market_or_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", tmp_path)
    ctx = _build()
    assert "market" not in ctx.sections and "candidates" not in ctx.sections and "recent_runs" not in ctx.sections
    assert set(ctx.facts) == {"IBEX"}
    assert decision_trace.last_prompt_sections(PID) == {}
