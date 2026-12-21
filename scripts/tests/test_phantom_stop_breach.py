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
  2. A sell claiming a stop breach on a non-breached position is KEPT but
     carries a warning the operator reads in Trade Review (2026-12-21: it used
     to be dropped, which blocked 23 of 37 PM sells with no clear true positive
     and could sink a buy that needed its slot).
  3. The invariant: current_price > stop_loss can NEVER produce an UNWARNED
     stop-driven sale, for any position, ever.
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


@pytest.fixture(autouse=True)
def _no_macro_context(monkeypatch):
    """The prompt's macro block is fetched live from Yahoo; these tests read position lines."""
    monkeypatch.setattr("ai_allocator.get_macro_context", lambda tickers: "")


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


@pytest.mark.parametrize("text", [
    "A single bad session could trigger the stop.",
    "Holding over the weekend invites a gap-down stop-out on Monday.",
    "Locking in the loss now is preferable to a likely stop-triggered sale at worse prices.",
    "Down 6.3% with price only 1.8% above its stop; exiting before it breaks.",
    "Full exit: price is 1.8% above its volatility stop. Holding over a weekend "
    "invites a gap-down stop-out on Monday; selling now is preferable to a likely "
    "stop-triggered sale at a worse price.",
])
def test_prospective_stop_risk_is_not_a_breach_claim(text):
    """Future stop risk can justify an exit without claiming a past breach."""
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
def test_phantom_stop_breach_sell_is_kept_with_a_warning(pos):
    """The APPF trade that lost $23,564.86 reaches the operator WITH a warning."""
    sells = _validate_sell(
        pos,
        f"STOP BREACH: cleanly through my hard stop of ${pos['stop_loss']:.2f}. "
        f"Honoring the stop — cut losers fast.",
    )
    assert len(sells) == 1, f"{pos['ticker']} sell must reach the operator"
    (warning,) = sells[0]["warnings"]
    pct = (pos["current_price"] - pos["stop_loss"]) / pos["stop_loss"] * 100
    assert warning == (
        "The PM’s reason mentions a stop breach, but the risk layer did not flag one. "
        f"The price now is ${pos['current_price']:,.2f}, {pct:.1f}% above the "
        f"${pos['stop_loss']:,.2f} stop."
    )


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_non_stop_rationale_still_allowed_on_same_position(pos):
    """The guard must block the false premise, not discretionary selling."""
    sells = _validate_sell(pos, "Thesis broken — guidance cut, rotating out.")
    assert len(sells) == 1
    assert sells[0]["ticker"] == pos["ticker"]
    assert "warnings" not in sells[0]


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_risk_layer_flagged_stop_breach_is_allowed(pos):
    """When the risk layer confirms the breach, the sell goes through."""
    sells = _validate_sell(pos, "Stop breached — honoring it.",
                           triggered={pos["ticker"]})
    assert len(sells) == 1
    assert "warnings" not in sells[0]


def test_genuine_breach_below_stop_is_allowed():
    """current < stop: a stop-breach rationale is true and must execute."""
    breached = {**APPF, "current_price": 155.00}
    sells = _validate_sell(breached, "Stop breach — price through $161.58.")
    assert len(sells) == 1
    assert "warnings" not in sells[0]


# ─── 4. The invariant ────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,stop", [
    (167.84, 161.58),   # APPF, the live incident
    (81.69, 77.72),     # ETSY, the near-miss
    (100.00, 99.99),    # razor-thin margin above
    (1000.0, 1.00),     # miles above
    (0.51, 0.50),       # sub-dollar
])
def test_invariant_price_above_stop_never_yields_unwarned_stop_driven_sale(now, stop):
    """current_price > stop_loss ⇒ no UNWARNED stop-justified sale, for any values.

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
        sells = _validate_sell(pos, phrasing)
        assert len(sells) == 1 and sells[0]["warnings"], f"no warning on: {phrasing!r}"


# ─── 5. The OPERATIVE stop is RiskLayer's, not positions.csv's ───────────────
# RiskLayer computes recommended_stop = max(fixed, trailing, volatility,
# regime) and that is what actually fires. positions.csv stores only the fixed
# stop — the LOOSEST of the four. Live MAX data on 2026-07-22: BRO stored
# $62.41, operative $64.54 (regime). Showing the fixed stop understated the
# risk on every position in every portfolio.

BRO = dict(ticker="BRO", shares=11523, avg_cost_basis=69.40, current_price=65.47,
           stop_loss=62.41, take_profit=82.55, unrealized_pnl_pct=-5.66,
           market_value=754_360.0, entry_date="2026-07-20", sector="Financials")
BRO_EFFECTIVE = 64.54


def test_prompt_shows_operative_stop_not_stored_stop():
    prompt, _ = _build_allocation_prompt(
        state=_FakeState([BRO]), layer1_sells=[], scored_candidates=[],
        sector_map={"BRO": "Financials"}, regime=MarketRegime.SIDEWAYS,
        strategy_dna="dna", available_cash=0.0,
        portfolio_id="test",
        effective_stop_map={"BRO": BRO_EFFECTIVE},
        effective_stop_types={"BRO": "regime"},
    )
    line = _line_for(prompt, "BRO")
    assert f"STOP ${BRO_EFFECTIVE:.2f} [regime]" in line
    # The looser stored stop must be disclosed, never silently swapped.
    assert "stored fixed stop $62.41 is LOOSER" in line
    # 1.4% of real buffer, not the 4.6% the fixed stop implied.
    assert "1.4% ABOVE stop" in line


def test_a_real_breach_of_the_operative_stop_carries_no_warning():
    """Price between the fixed and operative stop IS a genuine breach.

    The first version of this guard compared against the stored fixed stop and
    would have blocked this legitimate sell — 77% of live stop-claiming sells
    (185/239) exit above the fixed stop, overwhelmingly trailing-stop exits
    banking winners. Blocking those would have broken the strategy.
    """
    # 63.50: above the fixed stop 62.41, below the operative stop 64.54.
    sells = _validate_allocation(
        {"allocation_plan": [], "sells": [{
            "ticker": "BRO", "shares": 11523, "price": 63.50,
            "reasoning": "Trailing/regime stop triggered — honoring the stop.",
        }]},
        available_cash=0.0, total_equity=5_800_000.0, scored_candidates=[],
        held_tickers={"BRO"}, held_shares_map={"BRO": 11523},
        held_price_map={"BRO": 63.50},
        held_stop_map={"BRO": BRO_EFFECTIVE},   # operative stop governs
        triggered_stop_tickers=set(),
    )[1]
    assert len(sells) == 1, "a real operative-stop breach must not be blocked"
    assert "warnings" not in sells[0], "a real breach must not be warned"


def test_guard_still_warns_when_above_the_operative_stop():
    sells = _validate_allocation(
        {"allocation_plan": [], "sells": [{
            "ticker": "BRO", "shares": 11523, "price": 65.47,
            "reasoning": "Stop breach — cutting.",
        }]},
        available_cash=0.0, total_equity=5_800_000.0, scored_candidates=[],
        held_tickers={"BRO"}, held_shares_map={"BRO": 11523},
        held_price_map={"BRO": 65.47},
        held_stop_map={"BRO": BRO_EFFECTIVE},
        triggered_stop_tickers=set(),
    )[1]
    assert len(sells) == 1
    assert sells[0]["warnings"][0].endswith(
        f"The price now is $65.47, {(65.47 - BRO_EFFECTIVE) / BRO_EFFECTIVE * 100:.1f}% "
        f"above the ${BRO_EFFECTIVE:,.2f} stop."
    )


@pytest.mark.parametrize("text", [
    # Real rationales from the 611-sell audit that must NOT read as breach claims.
    "Underperforming energy position (-4.3%) approaching stop. Replacing with a better fit.",
    "NUVB is at -6.1% P&L, dangerously close to the $3.98 stop loss.",
])
def test_approaching_a_stop_is_not_a_breach_claim(text):
    """`\\b(?:under)\\w*` matched 'Underperforming' and flagged unrelated sells."""
    assert _claims_stop_breach(text) is False


@pytest.mark.parametrize("text", [
    # Verbatim live rationales blocked 2026-07-22..26 across max / max2 /
    # asymmetric-catalyst-hunters / quiet-strength. Every one DISCLAIMS a breach
    # — the model was obeying "the risk-layer label is the only authority" — and
    # the disclaimer itself tripped the guard. 11/11 blocks, 0 true positives.
    "NOT a stop breach (NOW is 4.8% above the governing regime stop) — exiting on "
    "thesis/event grounds exactly as my journal pre-planned.",
    "Decisive de-risk, NOT a stop-breach claim (label says NOT BREACHED, 1.9% above "
    "stop). Selling on broken-thesis grounds.",
    "Completing the exit I already flagged (session 17/18) that never executed. NOT a "
    "stop breach — NOW $66.19 sits 2.6% above stop. Selling on thesis grounds.",
    "NOT a stop breach — grinding 0.4% above its $51.52 stop, dead money at day 17.",
    # Full verbatim: disclaims TWICE, and the trailing "No stop-breach claim."
    # is a second, differently-negated mention that must also not arm the guard.
    "Dead-money laggard cull at day 19, -6.7% and sitting 0.3% above its stop (NOT a "
    "stop breach — proactive exit). This is my legitimate laggard-cull pattern, not "
    "churn: 19 days held with no thesis progress, consumer-cyclical name pinned at "
    "the stop line in a softening, momentum-inverted tape. It will almost certainly "
    "trigger mechanically next weak tick; taking it off proactively frees capital "
    "and cuts position count back toward my 4-6 mandate. No stop-breach claim.",
    "NOT a stop breach — PRSU is 1.6% above its $51.52 stop and I am not claiming "
    "otherwise. This is a deliberate day-19 laggard cull.",
    "NOT a stop breach — this is a negative-catalyst exit. Q3 print is imminent.",
    "NOT a stop breach (stop 5.6% below). Selling on my core DNA rule: popularity "
    "is the exit.",
    "Trimming ~half (not a stop breach — stop 1.3% below). Momentum-only PE99 "
    "heading into a binary 7/30 earnings print.",
    # 2026-12-21 Quiet Strength AMPH, verbatim: a causal denial longer than the
    # short negation window. Blocking it also cost the buy that needed the slot.
    "The risk layer flagged AMPH for quality deterioration (score 73 to 52) with a "
    "50% partial exit. I am exiting the full position because the thesis no longer "
    "fits the mandate, not because of a stop breach. The stop is not breached. It is "
    "no longer making fresh highs (20d -3.9%, RSI 42.5) and it is only 5.1% of the "
    "book.",
    "Exiting on thesis grounds, not due to a stop breach.",
    "Selling on thesis grounds rather than a stop breach.",
])
def test_disclaimed_breach_is_not_a_breach_claim(text):
    """A NEGATED mention ('NOT a stop breach') asserts the opposite of a breach.
    Blocking on it punished the model for stating the guard's own precondition."""
    assert _claims_stop_breach(text) is False


@pytest.mark.parametrize("text", [
    # A negation elsewhere in the rationale must NOT disarm a real breach claim.
    "Thesis is not intact. Stop $161.58 broken, now $156.76.",
    "No bounce, no catalyst, stop broken at $228.33.",
    "Not trimming — full exit. Cleanly through my hard stop by ~3%.",
    "Not because of earnings: stop breached at $41.20, now $40.10.",
])
def test_unrelated_negation_does_not_disarm_the_guard(text):
    assert _claims_stop_breach(text) is True


@pytest.mark.parametrize("pos", [APPF, ETSY], ids=["APPF", "ETSY"])
def test_disclaimed_breach_sell_executes_on_thesis_grounds(pos):
    """End-to-end: the BRO sell blocked 5x over 4 days survives, with no warning."""
    sells = _validate_sell(
        pos,
        "NOT a stop breach (NOW is 4.8% above the governing regime stop) — exiting "
        "ahead of Monday Q2 earnings on a negative-expectancy sector.",
    )
    assert [s["ticker"] for s in sells] == [pos["ticker"]]
    assert sells[0]["shares"] == pos["shares"]
    assert "warnings" not in sells[0]


# ─── 6. The guard must not FAIL OPEN on a missing stop (audit E9) ─────────────

def test_breach_claim_on_stopless_position_is_warned_as_unverifiable():
    """A sell claiming a stop breach on a position with NO stored stop, that the
    risk layer did not flag, is unverifiable — it is warned, never passed clean."""
    sells = _validate_allocation(
        {"allocation_plan": [], "sells": [{
            "ticker": "NOSTOP", "shares": 100, "price": 50.0,
            "reasoning": "Stop breach — cutting the loser.",
        }]},
        available_cash=1_000_000.0, total_equity=5_000_000.0, scored_candidates=[],
        held_tickers={"NOSTOP"}, held_shares_map={"NOSTOP": 100},
        held_price_map={"NOSTOP": 50.0},
        held_stop_map={"NOSTOP": 0.0},          # no stop on file
        triggered_stop_tickers=set(),           # risk layer did not flag it
    )[1]
    assert len(sells) == 1
    assert sells[0]["warnings"] == [
        "The PM’s reason mentions a stop breach, but the risk layer did not flag one. "
        "There is no stop or price on file to check it against."
    ]


def test_breach_claim_with_no_live_price_is_warned_as_unverifiable():
    """No current price to check against → unverifiable → warned."""
    sells = _validate_allocation(
        {"allocation_plan": [], "sells": [{
            "ticker": "NOPX", "shares": 100, "price": 50.0,
            "reasoning": "Fixed stop broken — firing the stop.",
        }]},
        available_cash=1_000_000.0, total_equity=5_000_000.0, scored_candidates=[],
        held_tickers={"NOPX"}, held_shares_map={"NOPX": 100},
        held_price_map={"NOPX": 0.0},           # no live price
        held_stop_map={"NOPX": 45.0},
        triggered_stop_tickers=set(),
    )[1]
    assert len(sells) == 1 and "no stop or price on file" in sells[0]["warnings"][0]


def test_invariant_holds_under_capital_preservation_tightening():
    """Preservation tightens stops to current*(1-pct), always BELOW current.

    So current > stored_stop implies current > every adjusted stop — the guard
    cannot false-positive on a legitimately tightened breach.
    """
    now, stored = APPF["current_price"], APPF["stop_loss"]
    for tighten_pct in (1.0, 5.0, 10.0, 25.0):
        tightened = now * (1 - tighten_pct / 100)
        adjusted = max(stored, tightened)
        assert now > adjusted, (
            f"preservation at {tighten_pct}% produced adjusted stop {adjusted:.2f} "
            f">= current {now:.2f} — guard assumption violated"
        )


# ─── 7. Buy budget uses VALIDATED sell proceeds, not raw (audit 3.5) ──────────

def test_warned_sell_still_funds_a_buy_at_analyze_time():
    """A warned sell is a real proposal, so its proceeds fund the buy it was
    meant to fund (dropping it used to sink buys that needed its cash or slot).
    Whether the buy survives the operator UNTICKING it is decided at execute by
    the constraint engine: see test_unticked_warned_sell_cannot_overspend_or_overfill.
    """
    buys, sells = _validate_allocation(
        {
            "allocation_plan": [{
                "ticker": "NEWBUY", "shares": 13718, "price": 100.0,
                "stop_loss": 90.0, "take_profit": 130.0, "reasoning": "deploy",
            }],
            "sells": [{
                "ticker": "APPF", "shares": 4982, "price": 175.0,
                "reasoning": "STOP BREACH — cleanly through my hard stop.",
            }],
        },
        available_cash=500_000.0, total_equity=5_800_000.0,
        scored_candidates=[{"ticker": "NEWBUY", "current_price": 100.0,
                            "factor_scores": {}, "composite_score": 70.0}],
        held_tickers={"APPF"}, held_shares_map={"APPF": 4982},
        held_price_map={"APPF": 167.84, "NEWBUY": 100.0},
        held_stop_map={"APPF": 161.58},   # NOW 167.84 > stop → doubted
        triggered_stop_tickers=set(),
    )
    assert len(sells) == 1 and sells[0]["warnings"]
    # Budget = $500K cash + 4982 x $175 (within 5% of the held price, so kept).
    proceeds = 4982 * 175.0
    total_buy_cost = sum(b["shares"] * b["price"] for b in buys)
    assert 500_000.0 < total_buy_cost <= 500_000.0 + proceeds + 1


def test_unticked_warned_sell_cannot_overspend_or_overfill():
    """The operator unticks the warned sell: the buys it funded must shrink or
    drop at execute. Same engine execute_approved_actions re-runs under the lock
    (execution_recheck=True) on exactly the proposals he ticked."""
    from portfolio_constraints import (
        Action, BookSnapshot, ConstraintOutcome, ConstraintPolicy, Position,
        Proposal, ReasonCode, evaluate,
    )
    book = BookSnapshot(
        total_equity=1_000_000.0,
        cash=100_000.0,
        positions=(
            Position(ticker="APPF", shares=1000, price=100.0, operative_stop=90.0),
            Position(ticker="B", shares=1000, price=100.0, operative_stop=90.0),
        ),
    )
    policy = ConstraintPolicy(max_positions=2)   # full: a new name needs a slot
    warned_sell = Proposal(proposal_id="s1", ticker="APPF", action=Action.SELL,
                           shares=1000, price=100.0)
    buy = Proposal(proposal_id="b1", ticker="NEW", action=Action.BUY,
                   shares=900, price=100.0, stop_price=90.0)

    with_sell = evaluate(policy, book, [warned_sell, buy])
    assert with_sell.decisions[1].outcome is not ConstraintOutcome.REJECT
    assert with_sell.decisions[1].authorized_shares == 900     # $90K funded by $100K sale + $100K cash

    without_sell = evaluate(policy, book, [buy])
    d = without_sell.decisions[0]
    assert d.authorized_shares == 0 and d.outcome is ConstraintOutcome.REJECT
    assert ReasonCode.MAX_POSITIONS in d.reason_codes          # no slot without the sale
    assert without_sell.final_book.cash == 100_000.0           # nothing spent

    # Slot is free (3 slots) but cash is not: the buy is cut to what cash allows.
    roomy = ConstraintPolicy(max_positions=3)
    big_buy = Proposal(proposal_id="b2", ticker="NEW", action=Action.BUY,
                       shares=1500, price=100.0, stop_price=90.0)
    cut = evaluate(roomy, book, [big_buy]).decisions[0]
    assert cut.authorized_shares == 1000                       # $100K cash / $100
    assert evaluate(roomy, book, [big_buy]).final_book.cash >= 0.0


def test_validated_sell_proceeds_do_fund_a_buy():
    """A legitimate sell's proceeds correctly extend the buy budget."""
    buys, sells = _validate_allocation(
        {
            "allocation_plan": [{
                "ticker": "NEWBUY", "shares": 8000, "price": 100.0,
                "stop_loss": 90.0, "take_profit": 130.0, "reasoning": "deploy",
            }],
            "sells": [{
                "ticker": "OLDPOS", "shares": 3000, "price": 100.0,
                "reasoning": "Thesis broken — rotating out.",
            }],
        },
        available_cash=500_000.0, total_equity=5_800_000.0,
        scored_candidates=[{"ticker": "NEWBUY", "current_price": 100.0,
                            "factor_scores": {}, "composite_score": 70.0}],
        held_tickers={"OLDPOS"}, held_shares_map={"OLDPOS": 3000},
        held_price_map={"OLDPOS": 100.0, "NEWBUY": 100.0},
        held_stop_map={"OLDPOS": 90.0},
        triggered_stop_tickers=set(),
    )
    assert len(sells) == 1  # legitimate sell survives
    # Budget = 500K + 300K proceeds = 800K → the full 8000-share ($800K) buy fits.
    assert sum(b["shares"] for b in buys) == 8000


# ─── 8. The warning travels, and the rejection label stays honest ─────────────

def test_warning_is_carried_onto_the_reviewed_action():
    from ai_allocator import _convert_to_reviewed_actions

    sells = _validate_sell(APPF, "STOP BREACH — cut it.")
    (action,) = _convert_to_reviewed_actions([], sells, MarketRegime.SIDEWAYS)
    assert action.warnings == sells[0]["warnings"] and action.warnings
    assert action.decision == "APPROVE"

    (clean,) = _convert_to_reviewed_actions(
        [], _validate_sell(APPF, "Thesis broken — rotating out."), MarketRegime.SIDEWAYS)
    assert clean.warnings == []


def test_kept_sell_is_not_reported_as_dropped_and_labels_stay_accurate():
    from ai_allocator import _convert_to_reviewed_actions, _rejected_proposals

    kept = {"ticker": "APPF", "shares": 10, "price": 167.84,
            "reasoning": "STOP BREACH", "_proposal_id": "kept"}
    gone = {"ticker": "NOPE", "shares": 10, "price": 5.0,
            "reasoning": "x", "_proposal_id": "gone"}
    sells = _validate_allocation(
        {"allocation_plan": [], "sells": [kept, gone]},
        available_cash=0.0, total_equity=1_000_000.0, scored_candidates=[],
        held_tickers={"APPF"}, held_shares_map={"APPF": 10},
        held_price_map={"APPF": 167.84}, held_stop_map={"APPF": 161.58},
        triggered_stop_tickers=set(),
    )[1]
    actions = _convert_to_reviewed_actions([], sells, MarketRegime.SIDEWAYS)
    rejected = _rejected_proposals(
        {"allocation_plan": [], "sells": [kept, gone]}, actions)
    assert [r["proposal_id"] for r in rejected] == ["gone"]
    status = rejected[0]["validation_status"]
    assert status == "dropped in validation (not-held / share-cap / bad numbers)"
    assert "phantom" not in status
