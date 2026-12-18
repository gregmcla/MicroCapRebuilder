"""Positions/sector rendering moved out of the brief builder, byte for byte (Task 2.3).

The golden file was generated from ``_build_allocation_prompt`` BEFORE the
extraction (commit 266aefb45), from the fixed inputs below. Any change in the
prompt bytes for a desk without a plan fails here.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "prompt_render_golden.txt"
MACRO = "MACRO CONTEXT (data only):\n  VIX: 15.2\n  10Y: 4.1%\n"


def _fact(field, value, semantic="GROWTH"):
    return {"field": field, "value": value, "kind": "RAW_VALUE", "semantics": [semantic],
            "source": "yfinance.info", "as_of": "2026-12-17", "age_days": 1, "status": "CURRENT"}


def golden_inputs():
    from market_regime import MarketRegime, RegimeAnalysis
    positions = pd.DataFrame([
        {"ticker": "IBEX", "shares": 300, "avg_cost_basis": 10.0, "current_price": 12.5,
         "market_value": 3750.0, "unrealized_pnl_pct": 25.0, "stop_loss": 11.0,
         "take_profit": 16.0, "entry_date": ""},
        {"ticker": "SPCX", "shares": 40, "avg_cost_basis": 32.0, "current_price": 26.0,
         "market_value": 1040.0, "unrealized_pnl_pct": -18.75, "stop_loss": 27.0,
         "take_profit": 0, "entry_date": None},
        {"ticker": "NOPX", "shares": 10, "avg_cost_basis": 5.0, "current_price": 0.0,
         "market_value": 0.0, "unrealized_pnl_pct": 0.0, "stop_loss": 4.0,
         "take_profit": 7.0, "entry_date": ""},
    ])
    ra = RegimeAnalysis(regime=MarketRegime.BULL, benchmark_symbol="^RUT", current_price=2200.0,
                        sma_50=2150.0, sma_200=2000.0, above_50=True, above_200=True,
                        regime_strength="strong", sma_200_gap_pct=10.0, recent_return_20d=3.2)
    state = SimpleNamespace(
        positions=positions, transactions=pd.DataFrame(), cash=95_210.0,
        total_equity=100_000.0, num_positions=3, regime=MarketRegime.BULL,
        config={"max_positions": 10, "max_position_pct": 12.0, "memory_enabled": False,
                "journal_enabled": False, "regime": {"pm_view": "classic"},
                "constraint_enforcement": {"max_positions": "hard", "max_position_pct": "hard"}},
        portfolio_id="_test_golden", regime_analysis=ra, stale_alerts={},
    )
    candidates = [
        {"ticker": "ABCD", "current_price": 21.0, "data_completeness": 6, "composite_score": 81.0,
         "decision_price_source": "scan_bar", "decision_price_as_of": "2026-12-17T16:00:00",
         "sector": "Energy", "evidence_facts": [_fact("revenue_growth", 0.31)]},
        {"ticker": "EFGH", "current_price": 7.5, "data_completeness": 5, "composite_score": 74.0,
         "sector": "Technology", "evidence_facts": [_fact("revenue_growth", 0.12)]},
    ]
    kwargs = dict(
        state=state, layer1_sells=[], scored_candidates=candidates,
        sector_map={"IBEX": "Technology", "SPCX": "Industrials", "ABCD": "Energy"},
        regime=MarketRegime.BULL, strategy_dna="Buy growing small companies. Cut losers fast.",
        available_cash=95_210.0, info_cache={}, full_watchlist=False, regime_analysis=ra,
        market_view=None, prompt_extras=None, portfolio_id="_test_golden", mode="full",
        effective_stop_map={"IBEX": 11.8}, effective_stop_types={"IBEX": "trailing"},
        held_evidence_map={"IBEX": [_fact("unrealized_pnl_pct", 25.0, "PERFORMANCE")]},
    )
    return kwargs


def build_golden_prompt(**extra):
    from ai_allocator import _build_allocation_prompt
    with patch("ai_allocator.get_macro_context", return_value=MACRO):
        return _build_allocation_prompt(**{**golden_inputs(), **extra})


def test_prompt_byte_identical_after_extraction():
    prompt, blocks = build_golden_prompt()
    assert prompt == GOLDEN.read_text()
    assert "operator_plan" not in blocks


def test_render_positions_block_with_stored_stops_only():
    from ai_allocator import render_positions_block
    state = golden_inputs()["state"]
    block = render_positions_block(state, sector_map={"IBEX": "Technology"})
    assert block.startswith("CURRENT POSITIONS (NOW = live market price;")
    assert "IBEX: 300 sh | entry $10.00 → NOW $12.50 (P&L +25.0%) | STOP $11.00 [fixed] → NOT BREACHED" in block
    assert "SPCX: 40 sh | entry $32.00 → NOW $26.00 (P&L -18.8%) | STOP $27.00 [fixed] → BREACHED" in block
    assert "NOPX: 10 sh | entry $5.00 → NOW $0.00" in block and "cannot evaluate (no current price)" in block
    assert "sector: Unknown" in block  # SPCX has no sector in this map
    empty = SimpleNamespace(positions=pd.DataFrame(), total_equity=0.0)
    assert render_positions_block(empty, sector_map={}) == "CURRENT POSITIONS: None (new portfolio — start fresh)"


def test_render_sector_block_matches_brief():
    from ai_allocator import render_sector_block
    state = golden_inputs()["state"]
    block, weights = render_sector_block(state, {"IBEX": "Technology", "SPCX": "Industrials"})
    assert block == ("CURRENT SECTOR ALLOCATION:\n  Technology: 3.8% (1 positions)\n"
                     "  Industrials: 1.0% (1 positions)\n  Unknown: 0.0% (1 positions)\n")
    assert weights["Technology"] == (1, 3.75)
    assert render_sector_block(SimpleNamespace(positions=pd.DataFrame(), total_equity=0.0), {}) == ("", {})


def test_section_spans_slice_the_prompt():
    from ai_allocator import section_spans
    sink = {}
    prompt, _ = build_golden_prompt(section_sink=sink)
    spans = section_spans(prompt, sink)
    s, e = spans["candidates"]
    assert prompt[s:e] == sink["_candidates_text"] and prompt[s:e].startswith("WATCHLIST CANDIDATES")
    s, e = spans["regime"]
    assert prompt[s:e] == sink["_regime"] and prompt[s:e].startswith("MARKET REGIME (^RUT)")
    s, e = spans["macro"]
    assert prompt[s:e] == MACRO
    assert spans["regime"][1] <= spans["macro"][0] <= spans["candidates"][0]


def test_section_spans_skip_empty_blocks():
    from ai_allocator import section_spans
    sink = {"_regime": "", "_macro": "", "_candidates_text": "WATCH"}
    assert section_spans("xx WATCH yy", sink) == {"candidates": [3, 8]}


def test_call_plan_ignores_underscore_sections():
    import pm_contract as pm
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    response = NS(content=[NS(type="text", text=json.dumps(
        {"allocation_plan": [], "sells": [], "portfolio_thesis": "Hold.", "decision_notes": []}))],
        stop_reason="end_turn", usage=NS(input_tokens=80, output_tokens=50), _request_id="r")
    client = Mock()
    client.with_options.return_value = client
    client.messages.count_tokens.return_value = NS(input_tokens=100)
    stream = Mock()
    stream.__enter__ = Mock(return_value=stream)
    stream.__exit__ = Mock(return_value=False)
    stream.__iter__ = Mock(return_value=iter(()))
    stream.get_final_message.return_value = response
    client.messages.stream.side_effect = [stream]
    receipts = []
    pm.call_plan(client, prompt="p", model="m", effort="high", on_thinking=lambda _: None,
                 on_output=lambda _: None, on_attempt=receipts.append,
                 sections={"candidates": "C", "_regime": "R", "_macro": "M", "_candidates_text": "C"})
    assert set(receipts[0]["section_budgets"]) == {"candidates"}
    # one count for the whole prompt, one for the single admitted section
    assert client.messages.count_tokens.call_count == 2
