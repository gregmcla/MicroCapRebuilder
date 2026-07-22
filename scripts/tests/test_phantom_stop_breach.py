#!/usr/bin/env python3
"""Regression tests for the 2026-07-22 phantom stop-breach incident (MAX).

What happened
-------------
The allocation prompt rendered held positions as:

    APPF: 4982 shares @ $167.84, P&L -6.6%, ..., stop $161.58

"N shares @ $X" is trade-confirmation syntax, so Claude parsed the CURRENT
price ($167.84) as the ENTRY price, then applied the -6.6% P&L a SECOND time to
derive a phantom "current" price of $156.76 — which sits below the $161.58
stop. It reported a stop breach, sold 4982 shares of a position that was
3.9% ABOVE its stop, and realized a $23,564.86 loss.

The error magnitude equals the P&L%, so phantom breaches only ever materialize
on the biggest losers — precisely where they trigger a sell. The bias is
one-directional.

The same misread nearly took out ETSY (real $81.69 vs stop $77.72 — 5.1% of
buffer left; the model computed a "marginal breach" at $77.28).

These tests lock down three things:
  1. The prompt labels entry vs NOW distinctly and precomputes the stop verdict.
  2. A sell claiming a stop breach on a non-breached position is rejected.
  3. The invariant: current_price > stop_loss can NEVER produce a stop-driven
     sale, for any position, ever.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_allocator import (  # noqa: E402
    _build_allocation_prompt,
    _claims_stop_breach,
    _validate_allocation,
)
from market_regime import MarketRegime  # noqa: E402


# ─── Live incident data (from data/portfolios/max/transactions.csv) ───────────
# Vendored as literals, not read from data/ — see the "fixture templated from
# live data" bug class: fixtures that read live dirs silently degrade.
APPF = dict(ticker="APPF", shares=4982, avg_cost_basis=179.73, current_price=167.84,
            stop_loss=161.58, take_profit=215.77, unrealized_pnl_pct=-6.62,
            market_value=836_058.88, entry_date="2026-07-20", sector="Technology")
ETSY = dict(ticker="ETSY", shares=11574, avg_cost_basis=86.39, current_price=81.69,
            stop_loss=77.72, take_profit=102.81, unrealized_pnl_pct=-5.44,
            market_value=945_479.06, entry_date="2026-07-20", sector="Consumer Cyclical")


class _FakeState:
    def __init__(self, rows, cash=1_310_000.0):
        self.positions = pd.DataFrame(rows)
        self.total_equity = 5_800_000.0
        self.cash = cash
        self.portfolio_id = "test"
        self.config = {}
        self.price_cache = {}
        self.num_positions = len(self.positions)
        self.regime = MarketRegime.SIDEWAYS


def _prompt_for(rows, layer1_sells=None):
    prompt, _ = _build_allocation_prompt(
        state=_FakeState(rows),
        layer1_sells=layer1_sells or [],
        scored_candidates=[],
        sector_map={r["ticker"]: r["sector"] for r in rows},
        regime=MarketRegime.SIDEWAYS,
        warning_severity="none",
        strategy_dna="test dna",
        available_cash=1_310_000.0,
        portfolio_id="test",
    )
    return prompt


def _line_for(prompt, ticker):
    for line in prompt.splitlines():
        if line.strip().startswith(f"{ticker}:"):
            return line
    raise AssertionError(f"no position line for {ticker} in prompt")


# ─── 1. Prompt is unambiguous ────────────────────────────────────────────────

@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_prompt_labels_entry_and_now_distinctly(pos):
    """Both prices must appear, each explicitly labelled."""
    line = _line_for(_prompt_for([pos]), pos["ticker"])
    assert f"entry ${pos['avg_cost_basis']:.2f}" in line
    assert f"NOW ${pos['current_price']:.2f}" in line


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_prompt_never_uses_shares_at_price_syntax(pos):
    """`N shares @ $X` is the exact syntax that caused the misread."""
    line = _line_for(_prompt_for([pos]), pos["ticker"])
    assert "shares @ $" not in line


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_prompt_precomputes_not_breached_verdict(pos):
    """The model must not have to do the arithmetic that produced the phantom."""
    line = _line_for(_prompt_for([pos]), pos["ticker"])
    assert "NOT BREACHED" in line
    assert "→ BREACHED" not in line


def test_prompt_marks_a_genuine_breach_as_breached():
    """Guard against the fix inverting: real breaches must still read BREACHED."""
    breached = {**APPF, "current_price": 155.00, "unrealized_pnl_pct": -13.75}
    line = _line_for(_prompt_for([breached]), "APPF")
    assert "→ BREACHED" in line
    assert "NOT BREACHED" not in line


def test_prompt_states_zero_breaches_when_risk_layer_flags_nothing():
    """Silence let the model invent a breach; the negative must be explicit."""
    prompt = _prompt_for([APPF, ETSY])
    assert "POSITIONS FLAGGED BY RISK ANALYSIS: NONE" in prompt
    assert "ZERO stop" in prompt


# ─── 2. Stop-claim detection ─────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    # The verbatim APPF rationale that executed the bad trade:
    "STOP BREACH: entry $167.84, stop $161.58, now trading ~$156.76 (-6.6% in 2d) "
    "— cleanly through my hard stop by ~3%. Honoring the stop, not churning.",
    "Fixed stop $228.33 broken, price $221.64, P&L -9.6%. Firing the stop.",
    "Regime stop $346.49 broken, P&L -8.9%.",
    "Trailing preservation stop triggered — price far below the tightened stop.",
    "stopped out",
    "price broke below my stop",
    "hit the stop loss",
])
def test_claims_stop_breach_detects(text):
    assert _claims_stop_breach(text) is True


@pytest.mark.parametrize("text", [
    "Momentum fade — 3 closes below 5d SMA, no catalyst.",
    "Trimming to reduce a 16.5% concentration in a single name.",
    "Thesis broken: revenue guidance cut, gross margin compressing.",
    "Rotating into a better template fit.",
    "",
])
def test_claims_stop_breach_ignores_non_stop_rationales(text):
    assert _claims_stop_breach(text) is False


# ─── 3. Mechanical rejection ─────────────────────────────────────────────────

def _validate_sell(pos, reasoning, triggered=None):
    return _validate_allocation(
        {"allocation_plan": [], "sells": [{
            "ticker": pos["ticker"], "shares": pos["shares"],
            "price": pos["current_price"], "reasoning": reasoning,
        }]},
        available_cash=1_310_000.0,
        total_equity=5_800_000.0,
        scored_candidates=[],
        held_tickers={pos["ticker"]},
        held_shares_map={pos["ticker"]: pos["shares"]},
        held_price_map={pos["ticker"]: pos["current_price"]},
        held_stop_map={pos["ticker"]: pos["stop_loss"]},
        triggered_stop_tickers=triggered or set(),
    )[1]


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_phantom_stop_breach_sell_is_rejected(pos):
    """The APPF trade that lost $23,564.86 must not survive validation."""
    sells = _validate_sell(
        pos,
        f"STOP BREACH: cleanly through my hard stop of ${pos['stop_loss']:.2f}. "
        f"Honoring the stop — cut losers fast.",
    )
    assert sells == [], f"{pos['ticker']} phantom breach was not blocked"


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_non_stop_rationale_still_allowed_on_same_position(pos):
    """The guard must block the false premise, not discretionary selling."""
    sells = _validate_sell(pos, "Thesis broken — guidance cut, rotating out.")
    assert len(sells) == 1
    assert sells[0]["ticker"] == pos["ticker"]


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_risk_layer_flagged_stop_breach_is_allowed(pos):
    """When the risk layer confirms the breach, the sell goes through."""
    sells = _validate_sell(pos, "Stop breached — honoring it.",
                           triggered={pos["ticker"]})
    assert len(sells) == 1


def test_genuine_breach_below_stop_is_allowed():
    """current < stop: a stop-breach rationale is true and must execute."""
    breached = {**APPF, "current_price": 155.00}
    sells = _validate_sell(breached, "Stop breach — price through $161.58.")
    assert len(sells) == 1


# ─── 4. The invariant ────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,stop", [
    (167.84, 161.58),   # APPF, the live incident
    (81.69, 77.72),     # ETSY, the near-miss
    (100.00, 99.99),    # razor-thin margin above
    (1000.0, 1.00),     # miles above
    (0.51, 0.50),       # sub-dollar
])
def test_invariant_price_above_stop_never_yields_stop_driven_sale(now, stop):
    """current_price > stop_loss ⇒ no stop-justified sale, for any values.

    Swept across a range of stop-breach phrasings so the guard can't be
    defeated by rewording the rationale.
    """
    pos = {"ticker": "TEST", "shares": 100, "current_price": now, "stop_loss": stop}
    for phrasing in (
        "STOP BREACH — cut it.",
        "stop loss triggered",
        "price broke through my hard stop",
        "stopped out, honoring the stop",
        "Fixed stop broken. Firing the stop, no exceptions.",
    ):
        assert _validate_sell(pos, phrasing) == [], f"leaked on: {phrasing!r}"


def test_invariant_holds_under_capital_preservation_tightening():
    """Preservation tightens stops to current*(1-pct), always BELOW current.

    So current > stored_stop implies current > every adjusted stop — the guard
    cannot false-positive on a legitimately tightened breach.
    """
    from risk_manager import RiskManager

    now, stored = APPF["current_price"], APPF["stop_loss"]
    for tighten_pct in (1.0, 5.0, 10.0, 25.0):
        tightened = now * (1 - tighten_pct / 100)
        adjusted = max(stored, tightened)
        assert now > adjusted, (
            f"preservation at {tighten_pct}% produced adjusted stop {adjusted:.2f} "
            f">= current {now:.2f} — guard assumption violated"
        )
    assert hasattr(RiskManager, "get_adjusted_stop_loss")
