#!/usr/bin/env python3
"""
Tests for ai_allocator._parse_json and _validate_allocation.

These are the trust boundary between model output and trade execution.
_parse_json: cleans raw LLM text → dict
_validate_allocation: enforces hard constraints before any trade is committed
"""
import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

from ai_allocator import _parse_json, _stamp_proposal_ids, _validate_allocation


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _candidates(*tickers_prices):
    """Build a minimal scored_candidates list from (ticker, price) pairs."""
    return [
        {"ticker": t, "current_price": p, "factor_scores": {}, "data_completeness": 6}
        for t, p in tickers_prices
    ]

def _buy(ticker, shares, price, stop=None, take=None, reasoning="AI"):
    """Build a minimal allocation_plan entry."""
    entry = {"ticker": ticker, "shares": shares, "price": price, "reasoning": reasoning}
    if stop is not None:
        entry["stop_loss"] = stop
    if take is not None:
        entry["take_profit"] = take
    return entry

def _sell(ticker, shares, price, reasoning="AI sell"):
    return {"ticker": ticker, "shares": shares, "price": price, "reasoning": reasoning}


# ═══════════════════════════════════════════════════════════════════════════════
# _parse_json
# ═══════════════════════════════════════════════════════════════════════════════

class TestParseJson:

    def test_plain_json_returns_dict(self):
        raw = '{"allocation_plan": [], "sells": [], "portfolio_thesis": "hold"}'
        result = _parse_json(raw)
        assert result["allocation_plan"] == []
        assert result["portfolio_thesis"] == "hold"

    def test_strips_markdown_json_fence(self):
        raw = '```json\n{"allocation_plan": [], "sells": []}\n```'
        result = _parse_json(raw)
        assert "allocation_plan" in result

    def test_strips_plain_code_fence(self):
        raw = '```\n{"allocation_plan": [], "sells": []}\n```'
        result = _parse_json(raw)
        assert "allocation_plan" in result

    def test_extracts_json_from_preamble(self):
        raw = 'Here is my allocation:\n{"allocation_plan": [], "sells": [], "portfolio_thesis": "cautious"}'
        result = _parse_json(raw)
        assert result["portfolio_thesis"] == "cautious"

    def test_fixes_trailing_commas(self):
        """LLMs commonly emit trailing commas — must be auto-fixed."""
        raw = '{"allocation_plan": [{"ticker": "AAPL",}], "sells": [],}'
        result = _parse_json(raw)
        assert result["allocation_plan"][0]["ticker"] == "AAPL"

    def test_raises_on_empty_string(self):
        with pytest.raises((ValueError, Exception)):
            _parse_json("")

    def test_raises_on_no_json_object(self):
        with pytest.raises((ValueError, Exception)):
            _parse_json("Sorry, I cannot provide an allocation at this time.")

    def test_raises_on_corrupt_json(self):
        with pytest.raises((ValueError, Exception)):
            _parse_json('{"allocation_plan": [{"ticker": "AAPL" BROKEN')

    def test_nested_structure_preserved(self):
        raw = '{"allocation_plan": [{"ticker": "MSFT", "shares": 10, "price": 400.0, "stop_loss": 380.0, "take_profit": 440.0, "reasoning": "strong"}], "sells": [], "portfolio_thesis": "tech"}'
        result = _parse_json(raw)
        buy = result["allocation_plan"][0]
        assert buy["ticker"] == "MSFT"
        assert buy["shares"] == 10
        assert buy["stop_loss"] == 380.0

    def test_whitespace_padded_response(self):
        raw = '   \n  {"allocation_plan": [], "sells": []}  \n  '
        result = _parse_json(raw)
        assert result["sells"] == []

    # ── trailing content after a complete object (live incident 2026-07-22) ──
    #
    # maxfork's analyze produced a full ~$690K allocation, then this parser
    # threw "Extra data: line 55 column 1 (char 3322)" and the whole plan was
    # discarded to mechanical_fallback — which, on a desk with no positions,
    # surfaced to the operator as a bare "0 proposed". Indistinguishable from
    # the PM deciding not to trade.
    #
    # Cause: the JSON-boundary trim ran ONLY when the response did not already
    # start with "{". Prose→JSON→prose was handled; JSON→anything was fatal.

    def test_trailing_prose_after_json_object(self):
        raw = '{"allocation_plan": [], "sells": []}\n\nNote: sized to conviction.'
        assert _parse_json(raw)["allocation_plan"] == []

    def test_trailing_second_object_after_json(self):
        raw = '{"allocation_plan": [{"ticker": "GPN"}], "sells": []}\n{"note": "extra"}'
        result = _parse_json(raw)
        assert result["allocation_plan"][0]["ticker"] == "GPN"

    def test_trailing_content_with_nested_braces_keeps_full_object(self):
        """rfind('}') would have over-trimmed; the first complete value wins."""
        raw = ('{"allocation_plan": [{"ticker": "NBIX", "shares": 742}], '
               '"portfolio_thesis": "deploy"}\nTrailing note with a } brace.')
        result = _parse_json(raw)
        assert result["allocation_plan"][0]["shares"] == 742
        assert result["portfolio_thesis"] == "deploy"

    def test_preamble_and_trailing_content_together(self):
        raw = ('Here is the plan:\n{"allocation_plan": [], "sells": []}\n'
               'Let me know if you want changes.')
        assert _parse_json(raw)["sells"] == []

    def test_still_raises_when_there_is_no_valid_object(self):
        """Tolerating trailing data must not turn corrupt input into silence."""
        with pytest.raises((ValueError, Exception)):
            _parse_json('{"allocation_plan": [{"ticker": "AAPL" BROKEN')


# ═══════════════════════════════════════════════════════════════════════════════
# _validate_allocation — buys
# ═══════════════════════════════════════════════════════════════════════════════

def test_proposal_ids_are_system_owned_unique_and_replace_model_values():
    parsed = {
        "allocation_plan": [
            {"ticker": "AAPL", "_proposal_id": "model-controlled"},
            {"ticker": "AAPL", "_proposal_id": "model-controlled"},
        ],
        "sells": [{"ticker": "MSFT", "_proposal_id": "model-controlled"}],
        "trims": [{"ticker": "NVDA"}],
    }

    _stamp_proposal_ids(parsed)

    ids = [
        item["_proposal_id"]
        for key in ("allocation_plan", "sells", "trims")
        for item in parsed[key]
    ]
    assert all(len(proposal_id) == 32 for proposal_id in ids)
    assert len(ids) == len(set(ids))
    assert "model-controlled" not in ids


def test_missing_ticker_proposal_remains_in_rejected_claim_set():
    from ai_allocator import _rejected_proposals

    parsed = {"allocation_plan": [{"shares": 2, "price": 10}], "sells": []}
    _stamp_proposal_ids(parsed)

    rejected = _rejected_proposals(parsed, [])

    assert len(rejected) == 1
    assert rejected[0]["proposal_id"] == parsed["allocation_plan"][0]["_proposal_id"]
    assert rejected[0]["ticker"] == ""


class TestValidateAllocationBuys:

    def test_valid_buy_accepted(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=138.0, take=180.0)], "sells": []}
        buys, sells = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 1
        assert buys[0]["ticker"] == "AAPL"
        assert buys[0]["shares"] == 10

    def test_missing_stop_loss_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_missing_take_profit_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=138.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_stop_at_price_skipped(self):
        """stop_loss == price would trigger immediately — must be rejected."""
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=150.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_stop_above_price_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=155.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_target_at_price_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=138.0, take=150.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_target_below_price_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=138.0, take=140.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_zero_price_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 0.0, stop=0.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 0.0)))
        assert len(buys) == 0

    def test_zero_shares_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", 0, 150.0, stop=138.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_invalid_shares_string_skipped(self):
        data = {"allocation_plan": [_buy("AAPL", "ten", 150.0, stop=138.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 0

    def test_equity_cap_enforced(self):
        """No position may exceed 25% of total equity."""
        # 1000 shares @ $50 = $50k; total equity $100k → cap at 25% = $25k → 500 shares
        data = {"allocation_plan": [_buy("XYZ", 1000, 50.0, stop=45.0, take=60.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 100_000, 100_000, _candidates(("XYZ", 50.0)),
            max_position_pct=25.0,
        )
        assert len(buys) == 1
        assert buys[0]["shares"] <= 500  # 25% of $100k / $50 = 500

    def test_no_equity_cap_when_limit_is_disabled(self):
        data = {"allocation_plan": [_buy("XYZ", 1000, 50.0, stop=45.0, take=60.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 100_000, 100_000, _candidates(("XYZ", 50.0)),
            max_position_pct=None,
        )
        assert buys[0]["shares"] == 1000

    def test_configured_cap_above_25_is_not_clamped(self):
        data = {"allocation_plan": [_buy("XYZ", 2000, 50.0, stop=45.0, take=60.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 100_000, 100_000, _candidates(("XYZ", 50.0)),
            max_position_pct=55.0,
        )
        assert buys[0]["shares"] == 1100

    def test_cash_constraint_reduces_shares(self):
        """When buy cost exceeds remaining cash, shares are reduced to fit."""
        # Asking for 100 shares @ $100 = $10k, but only $5k cash
        data = {"allocation_plan": [_buy("XYZ", 100, 100.0, stop=90.0, take=120.0)], "sells": []}
        buys, _ = _validate_allocation(data, 5_000, 50_000, _candidates(("XYZ", 100.0)))
        assert len(buys) == 1
        assert buys[0]["shares"] == 50  # $5k / $100 = 50

    def test_cash_reserve_is_removed_before_buy_budget_is_calculated(self):
        data = {"allocation_plan": [_buy("XYZ", 100, 100.0, stop=90.0, take=120.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 10_000, 100_000, _candidates(("XYZ", 100.0)), min_cash_pct=2.0,
        )
        assert buys[0]["shares"] == 80

    def test_validated_sale_proceeds_do_not_bypass_the_cash_reserve(self):
        data = {
            "allocation_plan": [_buy("XYZ", 50, 100.0, stop=90.0, take=120.0)],
            "sells": [_sell("HELD", 50, 100.0)],
        }
        buys, sells = _validate_allocation(
            data, 0, 100_000, _candidates(("XYZ", 100.0)),
            held_tickers={"HELD"},
            held_shares_map={"HELD": 50},
            held_price_map={"HELD": 100.0},
            min_cash_pct=2.0,
        )
        assert len(sells) == 1
        assert buys[0]["shares"] == 30  # $5k validated proceeds - $2k reserve

    def test_second_buy_skipped_when_cash_exhausted(self):
        """After first buy exhausts cash, second buy must be skipped."""
        data = {
            "allocation_plan": [
                _buy("AAA", 90, 100.0, stop=90.0, take=120.0),   # $9k
                _buy("BBB", 10, 100.0, stop=90.0, take=120.0),    # $1k — only $1k left
            ],
            "sells": [],
        }
        # $9k cash, first buy takes all of it (90 shares * $100)
        buys, _ = _validate_allocation(data, 9_000, 50_000, _candidates(("AAA", 100.0), ("BBB", 100.0)))
        assert len(buys) == 1
        assert buys[0]["ticker"] == "AAA"

    def test_price_drift_corrected(self):
        """If Claude's price is >5% off the scored price, use scored price."""
        # Claude says $100, scored price is $90 (>5% drift)
        data = {"allocation_plan": [_buy("XYZ", 100, 100.0, stop=90.0, take=120.0)], "sells": []}
        buys, _ = _validate_allocation(data, 100_000, 200_000, _candidates(("XYZ", 90.0)))
        assert len(buys) == 1
        assert buys[0]["price"] == 90.0

    def test_price_within_tolerance_kept(self):
        """Price within 5% of scored price should not be adjusted."""
        data = {"allocation_plan": [_buy("XYZ", 10, 101.0, stop=90.0, take=120.0)], "sells": []}
        buys, _ = _validate_allocation(data, 100_000, 200_000, _candidates(("XYZ", 100.0)))
        assert len(buys) == 1
        assert buys[0]["price"] == 101.0

    def test_empty_allocation_plan(self):
        data = {"allocation_plan": [], "sells": []}
        buys, sells = _validate_allocation(data, 10_000, 50_000, [])
        assert buys == []
        assert sells == []

    def test_factor_scores_passed_through(self):
        """factor_scores from the scored_candidates dict must be on the validated buy."""
        candidates = [{"ticker": "AAPL", "current_price": 150.0, "factor_scores": {"price_momentum": 80}, "data_completeness": 5}]
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=138.0, take=180.0)], "sells": []}
        buys, _ = _validate_allocation(data, 10_000, 50_000, candidates)
        assert buys[0]["factor_scores"] == {"price_momentum": 80}


# ═══════════════════════════════════════════════════════════════════════════════
# _validate_allocation — sells
# ═══════════════════════════════════════════════════════════════════════════════

class TestValidateAllocationSells:

    def test_valid_sell_accepted(self):
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 10, 160.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 1
        assert sells[0]["ticker"] == "AAPL"
        assert sells[0]["shares"] == 10

    def test_phantom_sell_blocked(self):
        """Selling a ticker not in held_tickers must be blocked."""
        data = {"allocation_plan": [], "sells": [_sell("MSFT", 10, 400.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 0

    def test_sell_capped_to_held_shares(self):
        """Claude asking to sell more than held shares must be capped."""
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 50, 160.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 1
        assert sells[0]["shares"] == 20  # capped to held

    def test_trim_sell_accepted_as_is(self):
        """Partial sell (trim) where shares < held must be accepted unchanged."""
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 5, 160.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 1
        assert sells[0]["shares"] == 5

    def test_sell_with_zero_shares_skipped(self):
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 0, 160.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 0

    def test_sell_with_zero_price_skipped(self):
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 10, 0.0)]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 0

    def test_empty_held_tickers_blocks_all_sells(self):
        """When nothing is held, all sells must be phantom-blocked."""
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 10, 160.0), _sell("MSFT", 5, 400.0)]}
        _, sells = _validate_allocation(data, 0, 50_000, [], held_tickers=set(), held_shares_map={})
        assert len(sells) == 0

    def test_multiple_sells_mixed_held_and_phantom(self):
        data = {
            "allocation_plan": [],
            "sells": [
                _sell("AAPL", 10, 160.0),   # held — OK
                _sell("MSFT", 5, 400.0),    # not held — phantom
                _sell("XYZ", 100, 50.0),    # not held — phantom
            ],
        }
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert len(sells) == 1
        assert sells[0]["ticker"] == "AAPL"

    def test_sell_reasoning_preserved(self):
        data = {"allocation_plan": [], "sells": [_sell("AAPL", 10, 160.0, reasoning="Thesis broken")]}
        _, sells = _validate_allocation(
            data, 0, 50_000, [],
            held_tickers={"AAPL"},
            held_shares_map={"AAPL": 20},
        )
        assert sells[0]["reasoning"] == "Thesis broken"


# ═══════════════════════════════════════════════════════════════════════════════
# _build_allocation_prompt — mode parameter
# ═══════════════════════════════════════════════════════════════════════════════

from types import SimpleNamespace
import pandas as pd

# Helper to call _build_allocation_prompt with minimum viable args
def _minimal_prompt(mode: str = "full", portfolio_id: str = "_test_prompt",
                    config_extra: dict | None = None) -> str:
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime

    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker", "shares", "avg_cost_basis",
                                        "current_price", "market_value",
                                        "unrealized_pnl_pct", "stop_loss",
                                        "take_profit", "entry_date"]),
        transactions=pd.DataFrame(),
        cash=100_000.0,
        total_equity=100_000.0,
        num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0, **(config_extra or {})},
        portfolio_id=portfolio_id,
        regime_analysis=None,
    )
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _blocks = _build_allocation_prompt(
            state=state,
            layer1_sells=[],
            scored_candidates=[],
            sector_map={},
            regime=MarketRegime.SIDEWAYS,
            strategy_dna="Test strategy",
            available_cash=100_000.0,
            info_cache={},
            full_watchlist=False,
            regime_analysis=None,
            prompt_extras=None,
            portfolio_id=portfolio_id,
            mode=mode,
        )
        return prompt


def test_build_prompt_full_mode_omits_directive():
    p = _minimal_prompt(mode="full")
    assert "CASH DEPLOYMENT MODE" not in p
    assert "RISK REVIEW MODE" not in p


@pytest.mark.parametrize(
    ("portfolio_id", "config_extra", "expected"),
    [
        # Switch on + Memory on (the default): everyone but MAX sees the block.
        ("max2", {"factor_efficacy_prompt": True}, True),
        ("max", {"factor_efficacy_prompt": True}, False),
        # Off by default: an absent key or an explicit false shows nothing.
        ("max2", {}, False),
        ("max2", {"factor_efficacy_prompt": False}, False),
        # Memory off wins over the switch.
        ("max2", {"factor_efficacy_prompt": True, "memory_enabled": False}, False),
    ],
)
def test_factor_efficacy_prompt_needs_the_switch_and_memory_and_skips_max(
    portfolio_id, config_extra, expected, tmp_path, monkeypatch
):
    """The block is opt-in per desk; the confirmed MAX ablation still excludes MAX."""
    from unittest.mock import patch

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    report = {
        "n_observations": 900,
        "lookback_days": 45,
        "benchmark": "SPY",
        "factors": {
            "momentum": {
                "ic_mean": -0.08,
                "n": 900,
                "verdict": "INVERTED",
                "top_decile_alpha": -5.5,
                "bottom_decile_alpha": -2.1,
            },
        },
    }
    with patch("factor_efficacy.load_efficacy", return_value=report) as load:
        prompt = _minimal_prompt(portfolio_id=portfolio_id, config_extra=config_extra)

    assert ("FACTOR EFFICACY" in prompt) is expected
    assert load.called is expected


def test_build_prompt_buys_only_includes_cash_deployment_directive():
    p = _minimal_prompt(mode="buys_only")
    assert "CASH DEPLOYMENT MODE" in p
    assert "do not propose any sells" in p.lower()
    # Directive must appear before HARD CONSTRAINTS so Claude reads it first
    assert p.index("CASH DEPLOYMENT MODE") < p.index("HARD CONSTRAINTS")


def test_build_prompt_sells_only_includes_risk_review_directive():
    p = _minimal_prompt(mode="sells_only")
    assert "RISK REVIEW MODE" in p
    assert "do not propose any new buys" in p.lower()
    assert p.index("RISK REVIEW MODE") < p.index("HARD CONSTRAINTS")


def test_validate_allocation_buys_only_drops_sells_even_if_claude_returns_them():
    from ai_allocator import _validate_allocation
    allocation_data = {
        "allocation_plan": [
            {"ticker": "AAPL", "shares": 10, "price": 150.0,
             "stop_loss": 138.0, "take_profit": 180.0, "reasoning": "buy"},
        ],
        "sells": [
            {"ticker": "MSFT", "shares": 5, "price": 200.0, "reasoning": "claude misbehaving"},
        ],
    }
    valid_buys, ai_sells = _validate_allocation(
        allocation_data,
        available_cash=100_000.0,
        total_equity=100_000.0,
        scored_candidates=[{"ticker": "AAPL", "composite_score": 70, "current_price": 150.0,
                            "factor_scores": {}, "data_completeness": 6}],
        held_tickers={"MSFT"},
        held_shares_map={"MSFT": 5},
        mode="buys_only",
    )
    assert len(valid_buys) == 1
    assert ai_sells == [], "buys_only mode must drop all sells"


def test_validate_allocation_sells_only_drops_buys_even_if_claude_returns_them():
    from ai_allocator import _validate_allocation
    allocation_data = {
        "allocation_plan": [
            {"ticker": "AAPL", "shares": 10, "price": 150.0,
             "stop_loss": 138.0, "take_profit": 180.0, "reasoning": "claude misbehaving"},
        ],
        "sells": [
            {"ticker": "MSFT", "shares": 5, "price": 200.0, "reasoning": "trim winner"},
        ],
    }
    valid_buys, ai_sells = _validate_allocation(
        allocation_data,
        available_cash=100_000.0,
        total_equity=100_000.0,
        scored_candidates=[],
        held_tickers={"MSFT"},
        held_shares_map={"MSFT": 5},
        mode="sells_only",
    )
    assert valid_buys == [], "sells_only mode must drop all buys"
    assert len(ai_sells) == 1


def test_validate_allocation_full_mode_keeps_both_sides_unchanged():
    from ai_allocator import _validate_allocation
    allocation_data = {
        "allocation_plan": [
            {"ticker": "AAPL", "shares": 10, "price": 150.0,
             "stop_loss": 138.0, "take_profit": 180.0, "reasoning": "buy"},
        ],
        "sells": [
            {"ticker": "MSFT", "shares": 5, "price": 200.0, "reasoning": "sell"},
        ],
    }
    valid_buys, ai_sells = _validate_allocation(
        allocation_data,
        available_cash=100_000.0,
        total_equity=100_000.0,
        scored_candidates=[{"ticker": "AAPL", "composite_score": 70, "current_price": 150.0,
                            "factor_scores": {}, "data_completeness": 6}],
        held_tickers={"MSFT"},
        held_shares_map={"MSFT": 5},
        mode="full",
    )
    assert len(valid_buys) == 1
    assert len(ai_sells) == 1


def test_run_ai_allocation_threads_mode_to_prompt_and_validate(monkeypatch):
    """Verify mode arg is passed through to both _build_allocation_prompt and _validate_allocation."""
    from ai_allocator import run_ai_allocation
    from market_regime import MarketRegime

    state = SimpleNamespace(
        positions=pd.DataFrame(),
        transactions=pd.DataFrame(),
        cash=100_000.0,
        total_equity=100_000.0,
        num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "ai_model": "claude-opus-4-7"},
        portfolio_id="_test_thread",
        regime_analysis=None,
    )

    captured = {"prompt_mode": None, "validate_mode": None}

    def _fake_build(*args, **kwargs):
        captured["prompt_mode"] = kwargs.get("mode")
        return "PROMPT_BODY", []

    def _fake_validate(*args, **kwargs):
        captured["validate_mode"] = kwargs.get("mode")
        return [], []

    monkeypatch.setattr("ai_allocator._build_allocation_prompt", _fake_build)
    monkeypatch.setattr("ai_allocator._validate_allocation", _fake_validate)
    monkeypatch.setattr("ai_allocator._parse_json", lambda _t: {"allocation_plan": [], "sells": []})

    class _FakeClient:
        class messages:
            @staticmethod
            def create(**_kw):
                resp = SimpleNamespace()
                resp.content = [SimpleNamespace(text='{"allocation_plan":[],"sells":[]}')]
                resp.model = "claude-opus-4-7"
                return resp
    monkeypatch.setattr("ai_allocator.get_ai_client", lambda: _FakeClient())
    monkeypatch.setattr("pm_contract.call_plan", lambda *a, **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text='{"allocation_plan":[],"sells":[],"portfolio_thesis":"Hold","decision_notes":[]}')],
        model="claude-opus-4-7", stop_reason="end_turn"))

    run_ai_allocation(
        state=state,
        layer1_sells=[],
        scored_candidates=[],
        sector_map={},
        regime=MarketRegime.SIDEWAYS,
        strategy_dna="test",
        info_cache={},
        regime_analysis=None,
        prompt_extras=None,
        mode="buys_only",
    )

    assert captured["prompt_mode"] == "buys_only"
    assert captured["validate_mode"] == "buys_only"


def test_oversized_decision_notes_do_not_trigger_mechanical_fallback(monkeypatch):
    """Optional journal prose cannot replace a complete PM plan with Layer 1."""
    from ai_allocator import run_ai_allocation
    from market_regime import MarketRegime

    state = SimpleNamespace(
        positions=pd.DataFrame(), transactions=pd.DataFrame(), cash=100_000.0,
        total_equity=100_000.0, num_positions=0, regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "ai_model": "claude-opus-4-6"},
        portfolio_id="_test_note_boundary", regime_analysis=None,
    )
    body = {
        "allocation_plan": [], "sells": [], "portfolio_thesis": "Hold.",
        "decision_notes": [{
            "subject": "X", "hypothesis": "x " * 50,
            "watch_condition": "y " * 5, "invalidation": "z " * 5,
        }] * 7,
    }
    monkeypatch.setattr("ai_allocator._build_allocation_prompt", lambda *a, **k: ("PROMPT", []))
    monkeypatch.setattr("ai_allocator._validate_allocation", lambda *a, **k: ([], []))
    monkeypatch.setattr("ai_allocator.get_ai_client", lambda: object())
    monkeypatch.setattr("portfolio_config.constraint_policy_from_config", lambda _config: object())
    monkeypatch.setattr("portfolio_constraint_bridge.apply_constraints", lambda **_kwargs: SimpleNamespace(
        actions=[], report=SimpleNamespace(decisions=[]), drops=[]))
    monkeypatch.setattr("pm_contract.call_plan", lambda *a, **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(body))],
        model="claude-opus-4-6", stop_reason="end_turn", usage=SimpleNamespace(output_tokens=100),
    ))
    layer1 = [SimpleNamespace(reason="protective sell")]

    out = run_ai_allocation(
        state=state, layer1_sells=layer1, scored_candidates=[], sector_map={},
        regime=MarketRegime.SIDEWAYS,
        strategy_dna="test", info_cache={}, regime_analysis=None,
    )

    assert out.ai_mode == "claude"
    assert out.actions == []
    assert json.loads(out.journal_draft)["decision_notes"] == []


def test_reinvestment_engine_openai_pm_route_uses_sol_high(monkeypatch):
    """Provider, model, and effort are selected per desk—not globally."""
    from ai_allocator import run_ai_allocation
    from market_regime import MarketRegime

    config_path = Path(__file__).resolve().parents[2] / "data" / "portfolios" / \
        "reinvestment-engines" / "config.json"
    config = json.loads(config_path.read_text())
    state = SimpleNamespace(
        positions=pd.DataFrame(),
        transactions=pd.DataFrame(),
        cash=100_000.0,
        total_equity=100_000.0,
        num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config=config,
        portfolio_id="_test_reinvestment-engines",
        regime_analysis=None,
    )
    captured = {}
    sentinel_client = object()

    monkeypatch.setattr(
        "ai_allocator._build_allocation_prompt", lambda *a, **k: ("PROMPT_BODY", [])
    )
    monkeypatch.setattr(
        "ai_allocator._validate_allocation", lambda *a, **k: ([], [])
    )
    monkeypatch.setattr(
        "ai_allocator._parse_json",
        lambda _t: {"allocation_plan": [], "sells": []},
    )
    monkeypatch.setattr("ai_allocator.get_openai_client", lambda: sentinel_client)
    monkeypatch.setattr(
        "ai_allocator.get_ai_client",
        lambda: pytest.fail("Anthropic client must not be used for this desk"),
    )

    def _call(client, **kwargs):
        captured["client"] = client
        captured.update(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text='{"allocation_plan":[],"sells":[]}')],
            model="gpt-5.6-sol",
            usage=SimpleNamespace(output_tokens=12),
            stop_reason="completed",
        )

    monkeypatch.setattr("ai_allocator.call_openai_response", _call)

    out = run_ai_allocation(
        state=state,
        layer1_sells=[],
        scored_candidates=[],
        sector_map={},
        regime=MarketRegime.SIDEWAYS,
        strategy_dna="test",
        info_cache={},
        regime_analysis=None,
        prompt_extras=None,
    )

    assert out.ai_mode == "openai"
    assert captured["client"] is sentinel_client
    assert captured["model"] == "gpt-5.6-sol"
    assert captured["effort"] == "high"
    assert captured["max_output_tokens"] == 32000
    assert captured["timeout"] == 600.0


def test_openai_desk_missing_client_fails_to_mechanical_fallback(monkeypatch):
    from ai_allocator import run_ai_allocation
    from market_regime import MarketRegime

    config_path = Path(__file__).resolve().parents[2] / "data" / "portfolios" / \
        "reinvestment-engines" / "config.json"
    state = SimpleNamespace(
        positions=pd.DataFrame(),
        transactions=pd.DataFrame(),
        cash=100_000.0,
        total_equity=100_000.0,
        num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config=json.loads(config_path.read_text()),
        portfolio_id="_test_reinvestment-engines",
        regime_analysis=None,
    )
    monkeypatch.setattr("ai_allocator.get_openai_client", lambda: None)
    monkeypatch.setattr(
        "ai_allocator.get_ai_client",
        lambda: pytest.fail("OpenAI outage must not spill over to Anthropic"),
    )

    out = run_ai_allocation(
        state=state,
        layer1_sells=[],
        scored_candidates=[],
        sector_map={},
        regime=MarketRegime.SIDEWAYS,
        strategy_dna="test",
        info_cache={},
    )
    assert out.ai_mode == "mechanical_fallback"
    assert out.actions == []


@pytest.mark.parametrize("terminal,reason", [
    ("incomplete", "max_output_tokens"),
    ("incomplete", "content_filter"),
    ("failed", None),
    ("error", None),
    ("eof", None),
])
def test_openai_unfinished_sse_never_reaches_proposals(
    tmp_path, monkeypatch, terminal, reason,
):
    """A syntactically valid plan is not a decision without response.completed."""
    from types import SimpleNamespace
    from ai_allocator import run_ai_allocation
    from market_regime import MarketRegime
    from openai_sse import client_for_events, stream_events
    import score_store

    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")
    monkeypatch.setattr("capital_preservation.get_preservation_status", lambda _pid: None)
    monkeypatch.setattr("ai_allocator._build_allocation_prompt", lambda *a, **k: ("PROMPT", []))
    monkeypatch.setattr("ai_allocator._parse_json", lambda _text: pytest.fail("partial plan parsed"))
    monkeypatch.setattr("ai_allocator.get_openai_client", lambda: client_for_events(
        stream_events(terminal=terminal, reason=reason),
    ))
    monkeypatch.setattr("evaluation_runtime.record_menu", lambda **_k: False)
    monkeypatch.setattr("evaluation_runtime.record_mechanical_fallback", lambda **_k: None)
    state = SimpleNamespace(
        positions=pd.DataFrame(), transactions=pd.DataFrame(), cash=100_000.0,
        total_equity=100_000.0, num_positions=0, regime=MarketRegime.SIDEWAYS,
        config={"ai_provider": "openai", "ai_model": "gpt-test", "ai_effort": "high"},
        portfolio_id="_test_openai_terminal", regime_analysis=None,
    )
    steps = []
    trace = SimpleNamespace(trace_id="test-trace", add_step=steps.append)
    out = run_ai_allocation(
        state=state, layer1_sells=[], scored_candidates=[], sector_map={},
        regime=MarketRegime.SIDEWAYS,
        strategy_dna="test", info_cache={}, trace=trace,
    )
    assert out.ai_mode == "mechanical_fallback"
    assert out.actions == []
    assert out.claim_set == []
    call_steps = [s for s in steps if s.step_name == "ai_allocator_call"]
    assert len(call_steps) == 1
    assert call_steps[0].raw_response == ""
    assert call_steps[0].terminal_status == (
        terminal if terminal != "error" else "stream_error"
    )
    assert call_steps[0].response_id == "resp_synthetic"
    assert call_steps[0].request_id == "req_synthetic"


# ═══════════════════════════════════════════════════════════════════════════════
# _validate_allocation — held-position price correction (regression 2026-06-01)
# ═══════════════════════════════════════════════════════════════════════════════
#
# Bug: Claude's allocation only had its price cross-checked against the
# scored-candidate price map. Held positions being pressed (and ALL sells) are
# not in that map, so Claude's hallucinated round-number prices (e.g. NBIS @
# $374 when real was $272) passed through to the Actions tab unaltered. Fix:
# pin held buys/sells to held_price_map and rescale stop/target + shares.

class TestValidateAllocationHeldPriceCorrection:

    def test_held_press_buy_repriced_to_real_with_stops_rescaled(self):
        # Claude: NBIS 400 @ $374, stop $320 (~14.4% below), target $450 (~20.3% above).
        # Held position's real price is $272.15 and NBIS is not a scored candidate.
        data = {"allocation_plan": [_buy("NBIS", 400, 374.0, stop=320.0, take=450.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 5_000_000, 6_000_000, _candidates(),  # NBIS absent from candidates
            held_tickers={"NBIS"}, held_shares_map={"NBIS": 1579},
            held_price_map={"NBIS": 272.15},
        )
        assert len(buys) == 1
        b = buys[0]
        assert abs(b["price"] - 272.15) < 0.01                       # re-anchored to real price
        assert b["stop_loss"] < b["price"] < b["take_profit"]        # straddle preserved
        assert abs(b["stop_loss"] / 272.15 - 320 / 374) < 0.01       # stop % preserved
        assert abs(b["take_profit"] / 272.15 - 450 / 374) < 0.01     # target % preserved
        assert abs(b["shares"] * b["price"] - 400 * 374) < b["price"]  # dollar allocation preserved

    def test_scored_candidate_price_unchanged_within_tolerance(self):
        # Candidate price within 5% of Claude's — must NOT be altered, and the
        # candidate map takes priority over any held map.
        data = {"allocation_plan": [_buy("RPRX", 8000, 54.53, stop=49.0, take=62.0)], "sells": []}
        buys, _ = _validate_allocation(
            data, 5_000_000, 6_000_000, _candidates(("RPRX", 54.54)),
            held_tickers=set(), held_shares_map={}, held_price_map={},
        )
        assert buys[0]["price"] == 54.53 and buys[0]["shares"] == 8000

    def test_held_sell_price_pinned_to_real_price(self):
        # Claude: SELL SEDG @ $89; real held price $74.85.
        data = {"allocation_plan": [], "sells": [_sell("SEDG", 3617, 89.0)]}
        _, sells = _validate_allocation(
            data, 0, 6_000_000, [],
            held_tickers={"SEDG"}, held_shares_map={"SEDG": 3617},
            held_price_map={"SEDG": 74.85},
        )
        assert len(sells) == 1
        assert abs(sells[0]["price"] - 74.85) < 0.01

    def test_no_held_price_falls_back_to_claude_price(self):
        # If we have no trusted price at all, behavior is unchanged (Claude's price).
        data = {"allocation_plan": [], "sells": [_sell("ZZZ", 100, 12.34)]}
        _, sells = _validate_allocation(
            data, 0, 6_000_000, [],
            held_tickers={"ZZZ"}, held_shares_map={"ZZZ": 100}, held_price_map={},
        )
        assert sells[0]["price"] == 12.34


# ═══════════════════════════════════════════════════════════════════════════════
# H3 (2026-07-05 audit): universe membership — Claude may only buy tickers it
# was shown (scored candidates) or already holds. Off-universe/hallucinated
# picks must be rejected even when every other numeric check passes.
# ═══════════════════════════════════════════════════════════════════════════════

class TestUniverseMembership:
    def test_off_universe_buy_rejected(self):
        """A real-looking ticker never shown to Claude must not pass validation."""
        data = {"allocation_plan": [_buy("NVDA", 10, 100.0, stop=90.0, take=120.0)]}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert buys == [], "off-universe BUY passed validation"

    def test_candidate_buy_still_accepted(self):
        data = {"allocation_plan": [_buy("AAPL", 10, 150.0, stop=140.0, take=170.0)]}
        buys, _ = _validate_allocation(data, 10_000, 50_000, _candidates(("AAPL", 150.0)))
        assert len(buys) == 1

    def test_held_ticker_buy_accepted_even_if_not_candidate(self):
        """Press-a-winner: buying more of a held position not in the candidate list."""
        data = {"allocation_plan": [_buy("MSFT", 5, 300.0, stop=280.0, take=340.0)]}
        buys, _ = _validate_allocation(
            data, 10_000, 50_000, _candidates(("AAPL", 150.0)),
            held_tickers={"MSFT"}, held_price_map={"MSFT": 300.0},
        )
        assert len(buys) == 1


def test_build_prompt_blocks_manifest_matches_prompt_content(tmp_path, monkeypatch):
    """blocks_included is an explicit manifest — it must agree with the text.

    Regression for the 2026-07-09 audit finding: the old substring markers
    ("RECENT TRADES" vs the real "YOUR RECENT TRADE DECISIONS" header, etc.)
    never matched, so decision traces claimed the model didn't see blocks it
    demonstrably received.
    """
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime

    # Hermetic: don't let real repo observations/journals leak into the prompt
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker", "shares", "avg_cost_basis",
                                        "current_price", "market_value",
                                        "unrealized_pnl_pct", "stop_loss",
                                        "take_profit", "entry_date"]),
        transactions=pd.DataFrame(),
        cash=100_000.0,
        total_equity=100_000.0,
        num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0},
        portfolio_id="_test_prompt",
        regime_analysis=None,
    )
    captured_observation_policy = {}

    def _capture_observation_policy(*args, **kwargs):
        captured_observation_policy.update(kwargs)
        return ""

    with (
        patch("ai_allocator.get_macro_context", return_value=""),
        patch("reflection.format_observations_block", side_effect=_capture_observation_policy),
    ):
        prompt, blocks = _build_allocation_prompt(
            state=state,
            layer1_sells=[],
            scored_candidates=[],
            sector_map={},
            regime=MarketRegime.SIDEWAYS,
            strategy_dna="Test strategy",
            available_cash=100_000.0,
            info_cache={},
            full_watchlist=False,
            regime_analysis=None,
            prompt_extras=None,
            portfolio_id="_test_prompt",
            mode="full",
        )
    assert isinstance(blocks, list)
    # Manifest ↔ text agreement for the blocks with stable headers
    assert ("journal" in blocks) == ("PORTFOLIO JOURNAL" in prompt)
    assert ("recent_trades" in blocks) == ("YOUR RECENT TRADE DECISIONS" in prompt)
    assert ("observations" in blocks) == (
        "OBSERVATIONS FROM YOUR OWN HISTORY" in prompt
        or "CROSS-PORTFOLIO OBSERVATIONS" in prompt
    )
    assert ("macro" in blocks) == ("MACRO CONTEXT" in prompt)
    # macro was patched to "" — it must NOT be reported as included
    assert "macro" not in blocks
    from learning_state import dna_fingerprint
    assert captured_observation_policy["target_dna_id"] == dna_fingerprint(state.config)
    assert captured_observation_policy["allow_cross_dna"] is False


# ═══════════════════════════════════════════════════════════════════════════════
# Factor legend — the volatility/volume misread (live incident 2026-07-22)
# ═══════════════════════════════════════════════════════════════════════════════
#
# maxfork built its entire selection template on "momentum + quality + LOW
# volatility" and then got the factor backwards twice over:
#
#   "ABBV at vol27 is described as ultra-low-vol, while GPN sits at vol46...
#    So lower volatility factor means calmer, more stable price action,
#    which is what I want."
#
# 1. `vol=` in the compact candidate line is VOLUME, not volatility. Volatility
#    was `vlty=`. The abbreviation reads as the wrong factor.
# 2. Direction is inverted. stock_scorer.score_volatility does
#    `score = 100 - (volatility * 20)` — HIGHER score = CALMER stock. The PM
#    assumed higher = more volatile, so it systematically picked the MOST
#    volatile names while believing it picked the calmest.
#
# Nothing in the prompt stated either fact. Same class as the "N shares @ $X"
# entry-price misread: an unlabeled number read with the wrong meaning.

def _candidate_prompt(full_watchlist: bool) -> str:
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime

    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker", "shares", "avg_cost_basis",
                                        "current_price", "market_value",
                                        "unrealized_pnl_pct", "stop_loss",
                                        "take_profit", "entry_date"]),
        transactions=pd.DataFrame(),
        cash=100_000.0, total_equity=100_000.0, num_positions=0,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0},
        portfolio_id="_test_prompt", regime_analysis=None,
    )
    candidates = [{
        "ticker": "GPN", "composite_score": 71.4, "current_price": 78.97,
        "data_completeness": 6,
        "factor_scores": {"price_momentum": 86.4, "earnings_growth": 70.0,
                          "quality": 67.0, "volume": 46.0,
                          "volatility": 59.0, "value_timing": 66.0},
        "evidence_facts": [
            {"field": "volume_score", "value": 46.0,
             "kind": "DERIVED_SCORE", "semantics": ["DERIVED_RANKING"],
             "source": "stock_scorer", "as_of": "2026-07-29T12:00:00+00:00",
             "age_days": 0.0, "status": "CURRENT"},
            {"field": "volatility_score", "value": 59.0,
             "kind": "DERIVED_SCORE", "semantics": ["DERIVED_RANKING"],
             "source": "stock_scorer", "as_of": "2026-07-29T12:00:00+00:00",
             "age_days": 0.0, "status": "CURRENT"},
        ],
    }]
    with patch("ai_allocator.get_macro_context", return_value=""):
        prompt, _ = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=candidates,
            sector_map={"GPN": "Industrials"}, regime=MarketRegime.SIDEWAYS,
            strategy_dna="Test strategy",
            available_cash=100_000.0, info_cache={},
            full_watchlist=full_watchlist, regime_analysis=None,
            prompt_extras=None, portfolio_id="_test_prompt", mode="full",
        )
    return prompt


@pytest.mark.parametrize("full_watchlist", [True, False])
def test_factor_legend_states_volatility_direction(full_watchlist):
    """The prompt must say a HIGHER volatility score means CALMER."""
    prompt = _candidate_prompt(full_watchlist).lower()
    assert "calm" in prompt, "no statement that higher volatility score = calmer"
    assert "higher" in prompt


@pytest.mark.parametrize("full_watchlist", [True, False])
def test_factor_legend_present(full_watchlist):
    prompt = _candidate_prompt(full_watchlist)
    assert "FACTOR KEY" in prompt


def test_compact_line_does_not_abbreviate_volume_as_vol():
    """`vol=` reads as volatility. Volume must not claim that abbreviation."""
    prompt = _candidate_prompt(full_watchlist=True)
    line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("GPN |"))
    assert "vol=" not in line, f"ambiguous 'vol=' still in candidate line: {line}"
    assert '\"volume_score\":46.0' in line
    assert '\"volatility_score\":59.0' in line
    assert "TYPED FACT SCHEMA:" in prompt
    assert "volume_score[DERIVED_SCORE/DERIVED_RANKING/stock_scorer]" in prompt


# ═══════════════════════════════════════════════════════════════════════════════
# Inherited-vs-earned experience (maxfork incident 2026-07-22)
# ═══════════════════════════════════════════════════════════════════════════════
#
# maxfork has NO transactions.csv — zero trades, ever. It refused to deploy $1M
# citing "my own hard-won lesson" and "my proven edge (PANW/ATEN)". Those are
# max's trades. birth() seeds a fork's journal with the parent's tail, and the
# prompt then introduced it as "your own notes ... written by you, for you" —
# so the next rewrite turned "Wisdom inherited from max" into "Lessons (about
# ME)" and the provenance was gone for good.
#
# The fix corrects a false statement rather than curating the desk's memory.

def _prompt_for_desk(pid: str, monkeypatch, closes: int, trades: int) -> str:
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    import recent_trades

    monkeypatch.setattr(recent_trades, "track_record",
                        lambda p: {"trades": trades, "closes": closes,
                                   "has_own_evidence": closes > 0})
    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker","shares","avg_cost_basis","current_price",
                                        "market_value","unrealized_pnl_pct","stop_loss",
                                        "take_profit","entry_date"]),
        transactions=pd.DataFrame(), cash=1_000_000.0, total_equity=1_000_000.0,
        num_positions=0, regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0},
        portfolio_id=pid, regime_analysis=None,
    )
    with patch("ai_allocator.get_macro_context", return_value=""), \
         patch("portfolio_journal.read_journal", return_value="## Lessons (about ME)\nMy winners (PANW/ATEN) ran in BULL."):
        prompt, blocks = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS,
            strategy_dna="GO! size with conviction", available_cash=1_000_000.0,
            info_cache={}, full_watchlist=False, regime_analysis=None,
            prompt_extras=None, portfolio_id=pid, mode="full",
        )
    return prompt


def test_zero_close_desk_is_told_it_has_no_track_record(monkeypatch):
    p = _prompt_for_desk("maxfork", monkeypatch, closes=0, trades=0)
    assert "NO TRACK RECORD" in p
    assert "0 position" in p or "closed 0" in p
    # the lessons must be named as someone else's
    assert "inherited" in p.lower()


def test_zero_close_desk_journal_is_not_called_its_own_notes(monkeypatch):
    """The false claim that created the problem must not be made."""
    p = _prompt_for_desk("maxfork", monkeypatch, closes=0, trades=0)
    assert "written by you, for you" not in p


def test_desk_with_buys_but_no_closes_still_flagged(monkeypatch):
    """consensus-lag: bought, but closed nothing — has learned nothing yet."""
    p = _prompt_for_desk("consensus-lag", monkeypatch, closes=0, trades=6)
    assert "NO TRACK RECORD" in p


def test_experienced_desk_keeps_ownership_language_and_no_disclaimer(monkeypatch):
    p = _prompt_for_desk("max", monkeypatch, closes=303, trades=549)
    assert "NO TRACK RECORD" not in p
    assert "written by you, for you" in p


def test_no_track_record_block_does_not_argue_for_a_direction(monkeypatch):
    """The block retracts a false claim; it must not lobby for deployment.

    An earlier wording closed with "Your mandate above is the thing that IS
    yours — weight it accordingly", and maxfork's next run obeyed it in plain
    sight: "The preamble is basically calling out my caution, so maybe I should
    be thinking bigger here — closer to 70% deployment", raising deployment
    63%→70% on no new evidence about any candidate. Replacing inherited caution
    with prompt-induced aggression is the same defect pointed the other way.
    """
    p = _prompt_for_desk("maxfork", monkeypatch, closes=0, trades=0)
    i = p.find("NO TRACK RECORD")
    block = p[i:p.find("PORTFOLIO JOURNAL", i)]
    assert "NO TRACK RECORD" in block
    # states the facts
    assert "no results of your own" in block
    assert "PRIOR, not as evidence" in block
    # ...and stops short of telling it what to do about them
    for lobbying in ("weight it accordingly", "deploy", "aggressive", "idle cash",
                     "misalignment", "bigger"):
        assert lobbying not in block.lower(), f"block lobbies for a direction: {lobbying!r}"


def test_incubating_desk_is_told_execute_is_disabled(monkeypatch):
    """An incubating desk plans deployments it cannot perform.

    Execution is 409-gated at analysis_service.py:274 for incubating desks, but
    grep -c "incubat" scripts/ai_allocator.py was 0 — nothing in the prompt said
    so. maxfork wrote "EXECUTED the entry I kept describing. Deployed ~90%" for
    a desk whose executes are refused outright.
    """
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker","shares","avg_cost_basis","current_price",
            "market_value","unrealized_pnl_pct","stop_loss","take_profit","entry_date"]),
        transactions=pd.DataFrame(), cash=1_000_000.0, total_equity=1_000_000.0,
        num_positions=0, regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0},
        portfolio_id="maxfork", regime_analysis=None)
    with patch("ai_allocator.get_macro_context", return_value=""), \
         patch("portfolio_registry.get_portfolio_status", return_value="incubating"):
        prompt, _ = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS,
            strategy_dna="GO!", available_cash=1_000_000.0, info_cache={},
            full_watchlist=False, regime_analysis=None, prompt_extras=None,
            portfolio_id="maxfork", mode="full")
    assert "INCUBATING" in prompt
    assert "cannot execute" in prompt.lower() or "not be executed" in prompt.lower()


def test_live_desk_gets_no_incubation_notice(monkeypatch):
    from unittest.mock import patch
    from ai_allocator import _build_allocation_prompt
    from market_regime import MarketRegime
    state = SimpleNamespace(
        positions=pd.DataFrame(columns=["ticker","shares","avg_cost_basis","current_price",
            "market_value","unrealized_pnl_pct","stop_loss","take_profit","entry_date"]),
        transactions=pd.DataFrame(), cash=100.0, total_equity=100.0,
        num_positions=0, regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0},
        portfolio_id="max", regime_analysis=None)
    with patch("ai_allocator.get_macro_context", return_value=""), \
         patch("portfolio_registry.get_portfolio_status", return_value="active"):
        prompt, _ = _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS,
            strategy_dna="GO!", available_cash=100.0, info_cache={},
            full_watchlist=False, regime_analysis=None, prompt_extras=None,
            portfolio_id="max", mode="full")
    assert "INCUBATING" not in prompt
