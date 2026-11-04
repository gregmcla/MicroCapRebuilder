"""The cases the execute characterization harness freezes (review phase 10).

Each scenario is one desk plus one set of market answers. ``must_show`` names
text the recorded document has to contain, so a scenario that stops reaching
the path it was written for fails instead of quietly freezing something else.

Stubbed prices are per fill path: ``yahoo`` and ``prev`` for the daily bars,
``public`` for Public.com, ``extended`` and ``observed`` for the one-minute paths.
"""
from __future__ import annotations

import json

from fixtures.execute_harness import Scenario

AI = {"ai_driven": True}


def holding(ticker, shares=100, cost=100.0, price=None, stop=80.0, target=150.0,
            sector="Technology"):
    price = cost if price is None else price
    return {
        "ticker": ticker, "shares": shares, "avg_cost_basis": cost, "current_price": price,
        "market_value": shares * price, "unrealized_pnl": shares * (price - cost),
        "unrealized_pnl_pct": round((price - cost) / cost * 100, 2),
        "stop_loss": stop, "take_profit": target, "entry_date": "2026-04-01",
        "day_change": 0.0, "day_change_pct": 0.0, "price_high": price, "sector": sector,
    }


def bought(ticker, shares=100, cost=100.0, tx=None, date="2026-04-01T10:00:00"):
    return {
        "transaction_id": tx or f"seed-{ticker.lower()}", "date": date, "ticker": ticker,
        "action": "BUY", "shares": shares, "price": cost, "decision_price": cost,
        "total_value": shares * cost, "stop_loss": 80.0, "take_profit": 150.0,
        "reason": "MIGRATION", "regime_at_entry": "BULL", "composite_score": 70.0,
        "factor_scores": "{}", "signal_rank": 1, "trade_rationale": "{}",
        "source_proposal_id": "", "source_trace_id": "",
    }


def buy(ticker, shares=100, price=100.0, *, stop=None, target=None, pid=True, decision="APPROVE",
        reasoning="fits the mandate", confidence=0.9, **fields):
    original = {
        "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
        "stop_loss": round(price * 0.9, 2) if stop is None else stop,
        "take_profit": round(price * 1.3, 2) if target is None else target,
        "quant_score": 71.5, "factor_scores": {"price_momentum": 80.25, "quality": 61.0,
                                               "value": 41.0, "volume": 55.5,
                                               "composite": 71.5},
        "regime": "BULL", "reason": "AI allocation", "mandate_fit": "fits",
        "proposal_id": f"p-buy-{ticker.lower()}" if pid is True else pid,
    }
    original.update(fields)
    return {"original": original, "decision": decision, "ai_reasoning": reasoning,
            "confidence": confidence, "ai_model": "model-x"}


def sell(ticker, shares=100, price=100.0, *, reason="AI allocation", pid=True, **top):
    action = {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": 0.0, "take_profit": 0.0, "quant_score": 0, "factor_scores": {},
            "regime": "BULL", "reason": reason,
            "proposal_id": f"p-sell-{ticker.lower()}" if pid is True else pid,
        },
        "decision": "APPROVE", "ai_reasoning": "exit", "confidence": None,
    }
    action.update(top)
    return action


def veto(ticker="ZZZ", action_type="BUY", **extra):
    return {"proposal_id": f"p-veto-{ticker.lower()}", "ticker": ticker, "action_type": action_type,
            "shares": 10, "price": 50.0, "decision_bucket": "new_buy", **extra}


def stops(**levels):
    return {"portfolio_context": {"sector_map": {}, "operative_stops": levels}}


def desk(*names, **kw):
    """Holdings and their seed BUY rows for tickers held at 100 shares, $100."""
    return {"holdings": [holding(n, **kw) for n in names],
            "transactions": [bought(n) for n in names]}


SCENARIOS: list[Scenario] = []


def add(name, must_show=(), **kw):
    kw.setdefault("config", AI)
    SCENARIOS.append(Scenario(name=name, must_show=tuple(must_show), **kw))


# ── Plain fills ──────────────────────────────────────────────────────────────
add("buy_public_agrees", ["1 via Public.com", '"disposition": "FILLED"'],
    approved=[buy("AAA")], yahoo={"AAA": 100.0}, public={"AAA": 100.05})
add("buy_refreshed_small_drift", ["refreshed BUY price"],
    approved=[buy("AAA", stop=91.0, target=131.0)], yahoo={"AAA": 101.5}, public={"AAA": 101.5})
add("buy_public_not_configured", ["0 via Public.com"],
    approved=[buy("AAA")], yahoo={"AAA": 100.0}, public={"AAA": 100.0}, public_configured=False)
add("buy_adds_to_holding", ["books.update_position"], **desk("AAA"),
    approved=[buy("AAA", shares=20, price=110.0)], yahoo={"AAA": 110.0}, prev={"AAA": 109.0})
add("sell_full_position", ["books.remove_position", "post_mortem.analyze"], **desk("AAA"),
    approved=[sell("AAA", price=120.0)], yahoo={"AAA": 120.0}, prev={"AAA": 119.0})
add("sell_partial_keeps_cost", ["40 shares"], **desk("AAA"),
    approved=[sell("AAA", shares=40, price=120.0)], yahoo={"AAA": 120.0}, prev={"AAA": 119.0})
add("sell_refreshed_small_drift", ["refreshed SELL price"], **desk("AAA"),
    approved=[sell("AAA", price=120.0)], yahoo={"AAA": 121.0}, prev={"AAA": 120.0})
add("sell_after_two_buys_uses_average_cost", ["avg_cost"],
    holdings=[holding("AAA", shares=200, cost=110.0)],
    transactions=[bought("AAA", cost=100.0, tx="seed-1"),
                  bought("AAA", cost=120.0, tx="seed-2", date="2026-05-01T10:00:00")],
    approved=[sell("AAA", shares=200, price=130.0)], yahoo={"AAA": 130.0}, prev={"AAA": 129.0})
add("batch_sells_run_first_and_fund_buys", ["books.save_transactions"], **desk("SSS"),
    starting_capital=10_000.0,
    approved=[buy("AAA", shares=50, price=100.0), sell("SSS", price=100.0)],
    yahoo={"AAA": 100.0, "SSS": 100.0})
add("modified_list_applies_new_size_and_levels", ["(MODIFIED)"],
    modified=[{**buy("AAA", shares=100), "decision": "MODIFY", "modified_shares": 60,
               "modified_stop": 85.5, "modified_target": 140.25}],
    yahoo={"AAA": 100.0}, public={"AAA": 100.0})
add("long_reasoning_and_no_confidence", ["model-x"],
    approved=[buy("AAA", reasoning="why " * 200, confidence=None)], yahoo={"AAA": 100.0})
add("sell_reason_labels", ["STOP_LOSS", "TAKE_PROFIT", "MANUAL", "INTELLIGENCE"],
    **desk("AAA", "BBB", "CCC", "DDD", "EEE"),
    approved=[sell("AAA", reason="STOP LOSS hit"), sell("BBB", reason="TAKE PROFIT hit"),
              sell("CCC", reason="QUALITY DEGRADATION"), sell("DDD", reason="MANUAL exit"),
              sell("EEE", reason="thesis changed")],
    yahoo={t: 100.0 for t in ("AAA", "BBB", "CCC", "DDD", "EEE")})
add("slippage_moves_booked_price", ['"total_value"'], **desk("SSS"),
    config={**AI, "slippage_bps": 25},
    approved=[buy("AAA"), sell("SSS", price=100.0)], yahoo={"AAA": 100.0, "SSS": 100.0})
add("buy_facts_fill_blank_sector_and_columns", ["Materials", "SPIKING"],
    approved=[buy("AAA", shares=20), buy("BBB", shares=20), buy("CCC", shares=20)],
    yahoo={"AAA": 100.0, "BBB": 100.0, "CCC": 100.0},
    info={"AAA": {"sector": "Materials", "marketCap": 1_500_000_000},
          "BBB": {"quoteType": "ETF", "marketCap": 0},
          "CCC": {"sector": "Energy", "marketCap": 9_000_000}},
    heat={"AAA": {"rank": 1}, "BBB": {"rank": 90}},
    analysis={"portfolio_context": {"sector_map": {"AAA": "Unknown", "CCC": "Utilities"}}})
add("no_proposal_id_rejected_by_engine", ["MISSING_PROPOSAL_ID"],
    approved=[buy("AAA", pid=None)], yahoo={"AAA": 100.0})
add("no_proposal_id_pass_through", ["books.update_position"], constraints_pass_through=True,
    approved=[buy("AAA", pid=None)], yahoo={"AAA": 100.0})

# ── The constraint engine at execution ───────────────────────────────────────
add("engine_resizes_to_position_cap", ["Capping shares", "MAX_POSITION_PCT"],
    approved=[buy("AAA", shares=500)], yahoo={"AAA": 100.0})
add("engine_rejects_without_cash", ["INSUFFICIENT_CASH", "EXECUTION_DROPPED"],
    starting_capital=100.0, approved=[buy("AAA", shares=10)], yahoo={"AAA": 100.0})
add("engine_caps_sell_to_holding", ["SELL_CAPPED_TO_HOLDING"], **desk("AAA"),
    approved=[sell("AAA", shares=150)], yahoo={"AAA": 100.0})
add("engine_rejects_unheld_sell", ["POSITION_NOT_HELD"], evaluation_seed=False,
    approved=[sell("AAA")], yahoo={"AAA": 100.0})
add("engine_max_positions", ["MAX_POSITIONS"], **desk("HHH"),
    config={**AI, "max_positions": 1, "enforce_max_positions": True,
            "constraint_enforcement": {"max_positions": "hard"}},
    approved=[buy("AAA", shares=10)], yahoo={"AAA": 100.0, "HHH": 100.0})

# ── Backstops behind the engine, reachable only if the engine lets one through ──
add("backstop_cash_cap", ["(cash constraint)"], constraints_pass_through=True,
    starting_capital=5_000.0, approved=[buy("AAA", shares=100)], yahoo={"AAA": 100.0})
add("backstop_insufficient_cash", ["insufficient cash"], constraints_pass_through=True,
    starting_capital=50.0, approved=[buy("AAA", shares=10)], yahoo={"AAA": 100.0})
add("backstop_insufficient_cash_waits_on_unpriced_sell",
    ["DEPENDENT_ON_RETRYABLE_SELLS", "Retaining"], constraints_pass_through=True,
    **desk("SSS"), starting_capital=10_050.0,
    approved=[sell("SSS"), buy("AAA", shares=10)], yahoo={"AAA": 100.0})
add("backstop_size_floor", ["position too small"], constraints_pass_through=True,
    approved=[buy("AAA", shares=1, price=50.0)], yahoo={"AAA": 50.0})
add("backstop_sell_cap_before_ledger_row", ["capping sell 150"], constraints_pass_through=True,
    **desk("AAA"), approved=[sell("AAA", shares=150)], yahoo={"AAA": 100.0})
add("backstop_phantom_sell", ["phantom sell blocked"], constraints_pass_through=True,
    evaluation_seed=False,
    approved=[sell("AAA"), buy("BBB", shares=10)], yahoo={"AAA": 100.0, "BBB": 100.0})
add("backstop_second_sell_finds_no_position", ["not in positions"],
    constraints_pass_through=True, **desk("AAA"),
    approved=[sell("AAA"), sell("AAA", pid="p-sell-aaa-2")], yahoo={"AAA": 100.0})
add("backstop_second_sell_capped_after_ledger_row", ["capping sell 60"],
    constraints_pass_through=True, **desk("AAA"),
    approved=[sell("AAA", shares=60), sell("AAA", shares=60, pid="p-sell-aaa-2")],
    yahoo={"AAA": 100.0})

# ── Price guards ─────────────────────────────────────────────────────────────
add("drift_guard_drops_buy", ["decision_drift", "exceeds 2%"],
    approved=[buy("AAA")], yahoo={"AAA": 103.0}, public={"AAA": 103.0})
add("drift_guard_drops_sell", ["decision_drift"], **desk("AAA"),
    approved=[sell("AAA")], yahoo={"AAA": 103.0})
add("drift_guard_custom_tolerance_allows", ["refreshed BUY price"],
    config={**AI, "decision_drift_pct": 0.05},
    approved=[buy("AAA")], yahoo={"AAA": 103.0})
add("drift_guard_zero_tolerance_reads_as_default", ["refreshed BUY price"],
    config={**AI, "decision_drift_pct": 0},
    approved=[buy("AAA")], yahoo={"AAA": 101.0})
add("drift_guard_off_warns_and_fills", ["price drifted", "refreshed BUY price"],
    config={**AI, "guard_decision_drift": False},
    approved=[buy("AAA")], yahoo={"AAA": 103.0})
add("drift_bad_config_raises_before_any_write", ["ValueError"],
    config={**AI, "decision_drift_pct": "abc"},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("slippage_bad_config_raises_before_any_write", ["ValueError"],
    config={**AI, "slippage_bps": "abc"},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("cross_source_disagree_uses_yahoo", ["disagree by", "1 via yfinance"],
    approved=[buy("AAA", price=110.0)], yahoo={"AAA": 110.0}, prev={"AAA": 109.0},
    public={"AAA": 100.0})
add("cross_source_just_inside_tolerance_uses_public", ["1 via Public.com"],
    approved=[buy("AAA", price=100.0)], yahoo={"AAA": 100.0}, public={"AAA": 101.5})
add("cross_source_just_outside_tolerance_uses_yahoo", ["disagree by", "1 via yfinance"],
    approved=[buy("AAA", price=100.0)], yahoo={"AAA": 100.0}, public={"AAA": 102.5})
add("lone_public_not_trusted", ["lone Public.com quote", "TEMPORARY_PRICE_UNAVAILABLE"],
    approved=[buy("AAA")], public={"AAA": 100.0})
add("no_price_retained_for_retry", ["TEMPORARY_PRICE_UNAVAILABLE", "cycle remains open"],
    **desk("SSS"), approved=[buy("AAA"), sell("SSS")], yahoo={})
add("fill_band_blocks_buy_up", ["bad data"],
    approved=[buy("AAA", price=135.0)], yahoo={"AAA": 135.0}, prev={"AAA": 100.0})
add("fill_band_blocks_sell_down", ["bad data", "BLOCKED on price validation"], **desk("AAA"),
    approved=[sell("AAA", price=65.0)], yahoo={"AAA": 65.0}, prev={"AAA": 100.0})
add("no_prior_close_skips_band", ["books.update_position"],
    approved=[buy("AAA", price=135.0)], yahoo={"AAA": 135.0}, prev={"AAA": 0.0})
add("open_gap_defers_sell", ["opening gap guard"], session="OPEN_FIRST_MINUTES", **desk("AAA"),
    approved=[sell("AAA", price=94.0)], yahoo={"AAA": 94.0}, prev={"AAA": 100.0})
add("open_gap_small_gap_fills", ["books.remove_position"], session="OPEN_FIRST_MINUTES",
    **desk("AAA"), approved=[sell("AAA", price=98.0)], yahoo={"AAA": 98.0}, prev={"AAA": 100.0})
add("open_gap_disabled_fills", ["books.remove_position"], session="OPEN_FIRST_MINUTES",
    config={**AI, "execution": {"open_gap_guard": {"enabled": False}}}, **desk("AAA"),
    approved=[sell("AAA", price=94.0)], yahoo={"AAA": 94.0}, prev={"AAA": 100.0})
add("open_gap_ignores_buys", ["books.update_position"], session="OPEN_FIRST_MINUTES",
    approved=[buy("AAA", price=94.0)], yahoo={"AAA": 94.0}, prev={"AAA": 100.0})
add("open_gap_config_unreadable_stays_on", ["guard stays on", "opening gap guard"],
    session="OPEN_FIRST_MINUTES", **desk("AAA"), faults={"config.read": (OSError("disk"), 3)},
    approved=[sell("AAA", price=94.0)], yahoo={"AAA": 94.0}, prev={"AAA": 100.0})
add("open_gap_after_the_window_fills", ["books.remove_position"], **desk("AAA"),
    approved=[sell("AAA", price=94.0)], yahoo={"AAA": 94.0}, prev={"AAA": 100.0})

# ── Stop sales and the opt-in switches ───────────────────────────────────────
CRASH_ON = {**AI, "execution": {"protective_sells_on_crash_days": True}}
DRIFT_EXEMPT_ON = {**AI, "execution": {"protective_sells_skip_drift_guard": True}}
add("crash_off_stop_sale_blocked_by_band", ["bad data"], **desk("AAA"),
    analysis=stops(AAA=80.0), approved=[sell("AAA", price=65.0, reason="STOP LOSS")],
    yahoo={"AAA": 65.0}, prev={"AAA": 100.0}, public={"AAA": 65.0})
add("crash_on_confirmed_stop_sale_fills", ["confirmed by two sources"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0),
    approved=[sell("AAA", price=65.0, reason="STOP LOSS")],
    yahoo={"AAA": 65.0}, prev={"AAA": 100.0}, public={"AAA": 65.0})
add("crash_on_unconfirmed_stop_sale_retries", ["awaiting a confirmed quote"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0),
    approved=[sell("AAA", price=65.0, reason="STOP LOSS")],
    yahoo={"AAA": 65.0}, prev={"AAA": 100.0}, public={"AAA": 60.0})
add("crash_on_deep_fall_back_from_the_filter", ["confirmed by two sources"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0), daily_filter=True,
    approved=[sell("AAA", price=40.0, reason="STOP LOSS")],
    yahoo={"AAA": 40.0}, prev={"AAA": 100.0}, public={"AAA": 40.0})
add("crash_on_deep_fall_no_public_stays_missing", ["TEMPORARY_PRICE_UNAVAILABLE"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0), daily_filter=True,
    approved=[sell("AAA", price=40.0, reason="STOP LOSS")],
    yahoo={"AAA": 40.0}, prev={"AAA": 100.0})
add("crash_on_implausible_fall_retries", ["awaiting a confirmed quote"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0),
    approved=[sell("AAA", price=3.0, reason="STOP LOSS")],
    yahoo={"AAA": 3.0}, prev={"AAA": 100.0}, public={"AAA": 3.0})
add("crash_on_buy_keeps_the_band", ["bad data"], config=CRASH_ON,
    approved=[buy("AAA", price=65.0)], yahoo={"AAA": 65.0}, prev={"AAA": 100.0},
    public={"AAA": 65.0})
add("crash_on_sale_above_stop_keeps_the_band", ["bad data"], config=CRASH_ON, **desk("AAA"),
    analysis=stops(AAA=50.0), approved=[sell("AAA", price=65.0)],
    yahoo={"AAA": 65.0}, prev={"AAA": 100.0}, public={"AAA": 65.0})
add("crash_on_rise_keeps_the_band", ["bad data"], config=CRASH_ON, **desk("AAA"),
    analysis=stops(AAA=80.0), approved=[sell("AAA", price=135.0)],
    yahoo={"AAA": 135.0}, prev={"AAA": 100.0}, public={"AAA": 135.0})
add("crash_on_without_public_config", ["awaiting a confirmed quote"], config=CRASH_ON,
    **desk("AAA"), analysis=stops(AAA=80.0), public_configured=False,
    approved=[sell("AAA", price=65.0, reason="STOP LOSS")],
    yahoo={"AAA": 65.0}, prev={"AAA": 100.0})
add("drift_exempt_off_stop_sale_dropped", ["decision_drift"], **desk("AAA"),
    analysis=stops(AAA=90.0), approved=[sell("AAA", price=100.0, reason="STOP LOSS")],
    yahoo={"AAA": 88.0}, prev={"AAA": 88.5})
add("drift_exempt_on_stop_sale_fills", ["exempt from the drift guard"], config=DRIFT_EXEMPT_ON,
    **desk("AAA"), analysis=stops(AAA=90.0),
    approved=[sell("AAA", price=100.0, reason="STOP LOSS")],
    yahoo={"AAA": 88.0}, prev={"AAA": 88.5})
add("drift_exempt_on_sale_above_stop_dropped", ["decision_drift"], config=DRIFT_EXEMPT_ON,
    **desk("AAA"), analysis=stops(AAA=50.0), approved=[sell("AAA", price=100.0)],
    yahoo={"AAA": 88.0}, prev={"AAA": 88.5})
add("drift_exempt_on_buy_dropped", ["decision_drift"], config=DRIFT_EXEMPT_ON,
    analysis=stops(AAA=50.0), approved=[buy("AAA")], yahoo={"AAA": 88.0}, prev={"AAA": 88.5})
add("drift_exempt_on_unusable_stop_dropped", ["decision_drift"], config=DRIFT_EXEMPT_ON,
    **desk("AAA"), analysis=stops(AAA="not a number"), approved=[sell("AAA", price=100.0)],
    yahoo={"AAA": 88.0}, prev={"AAA": 88.5})
add("drift_exempt_on_with_guard_off", ["price drifted"],
    config={**AI, "guard_decision_drift": False,
            "execution": {"protective_sells_skip_drift_guard": True}},
    **desk("AAA"), analysis=stops(AAA=90.0), approved=[sell("AAA", price=100.0)],
    yahoo={"AAA": 88.0}, prev={"AAA": 88.5})

# ── Sessions ─────────────────────────────────────────────────────────────────
for _session in ("PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND"):
    add(f"session_{_session.lower()}_blocked_without_opt_in", ["Execution BLOCKED"],
        session=_session, approved=[buy("AAA")], yahoo={"AAA": 100.0})

add("session_pre_market_extended_quote", ["yfinance_extended_1m", "OFF-SESSION PRE_MARKET"],
    session="PRE_MARKET", allow_closed=True, **desk("SSS"),
    approved=[buy("AAA"), sell("SSS")], yahoo={"AAA": 99.0, "SSS": 99.0},
    extended={"AAA": (100.5, "2026-10-28T07:58:00-04:00"),
              "SSS": (100.5, "2026-10-28T07:58:00-04:00")})
add("session_pre_market_falls_back_to_observed", ["yfinance_last_observed_1m", "caller override"],
    session="PRE_MARKET", allow_closed=True, approved=[buy("AAA", shares=20), buy("BBB", shares=20)],
    yahoo={"AAA": 99.0, "BBB": 99.0},
    extended={"AAA": (100.0, "2026-10-28T07:58:00-04:00")},
    observed={"BBB": (100.0, "2026-10-27T15:59:00-04:00")})
add("session_pre_market_nothing_observed_retries", ["TEMPORARY_PRICE_UNAVAILABLE"],
    session="PRE_MARKET", allow_closed=True, approved=[buy("AAA")], yahoo={"AAA": 99.0})
add("session_after_hours_desk_policy", ["desk policy", "OFF-SESSION AFTER_HOURS"],
    session="AFTER_HOURS", config={**AI, "execution": {"allow_closed_market": True}},
    approved=[buy("AAA")], yahoo={"AAA": 99.0},
    extended={"AAA": (100.0, "2026-10-28T16:58:00-04:00")})
add("session_after_hours_stale_extended_time", ["bounded_last_observed_1m"],
    session="AFTER_HOURS", allow_closed=True,
    approved=[buy("AAA")], yahoo={"AAA": 99.0},
    extended={"AAA": (100.0, "2026-10-28T15:59:00-04:00")})
add("session_closed_last_observed", ["yfinance_last_observed_1m", "OFF-SESSION CLOSED"],
    session="CLOSED", allow_closed=True, **desk("SSS"),
    approved=[buy("AAA"), sell("SSS")], yahoo={"AAA": 99.0, "SSS": 99.0},
    observed={"AAA": (100.0, "2026-10-28T19:59:00-04:00"),
              "SSS": (100.0, "2026-10-28T19:59:00-04:00")})
add("session_closed_unparseable_quote_time", ["UNKNOWN", "unknown age"],
    session="CLOSED", allow_closed=True, approved=[buy("AAA")], yahoo={"AAA": 99.0},
    observed={"AAA": (100.0, "not a time")})
add("session_weekend_last_observed", ["OFF-SESSION WEEKEND"],
    session="WEEKEND", allow_closed=True, approved=[buy("AAA")], yahoo={"AAA": 99.0},
    observed={"AAA": (100.0, "2026-10-30T15:59:00-04:00")})
add("session_off_session_ignores_public", ["Public.com and daily-close fallback disabled"],
    session="CLOSED", allow_closed=True, approved=[buy("AAA")], yahoo={"AAA": 99.0},
    public={"AAA": 50.0}, observed={"AAA": (100.0, "2026-10-28T19:59:00-04:00")})
add("session_off_session_forces_drift_guard", ["decision_drift"],
    session="CLOSED", allow_closed=True, config={**AI, "guard_decision_drift": False},
    approved=[buy("AAA")], yahoo={"AAA": 99.0},
    observed={"AAA": (105.0, "2026-10-28T19:59:00-04:00")})
add("session_off_session_band_uses_daily_close", ["bad data"],
    session="CLOSED", allow_closed=True, approved=[buy("AAA", price=140.0)],
    yahoo={"AAA": 100.0}, observed={"AAA": (140.0, "2026-10-28T19:59:00-04:00")})
add("market_status_failure_fails_closed", ["failing closed", "market is CLOSED"],
    faults={"market_status": (RuntimeError("clock"), None)},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("market_gate_config_unreadable_blocks", ["off-session fills stay blocked", "Execution BLOCKED"],
    session="CLOSED", config={**AI, "execution": {"allow_closed_market": True}},
    faults={"config.read": (OSError("disk"), 1)},
    approved=[buy("AAA")], observed={"AAA": (100.0, "2026-10-28T19:59:00-04:00")})
add("execution_guard_config_unreadable_uses_defaults", ["using their defaults"],
    config={**AI, "guard_decision_drift": False},
    faults={"config.read": (OSError("disk"), 2)},
    approved=[buy("AAA")], yahoo={"AAA": 103.0})
add("constraint_config_unreadable_raises_under_lock", ["OSError: disk"],
    faults={"config.read": (OSError("disk"), 3)},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})

# ── Records, refusals and the duplicate-fill guard ───────────────────────────
add("no_actions_is_a_no_op", ["No actions to execute", "journal.finalize"])
add("decision_record_missing_refuses", ["DECISION RECORD MISSING"],
    analysis={"decision_record_error": "trace write failed"},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("decision_record_missing_with_nothing_to_do", ["No actions to execute"],
    analysis={"decision_record_error": "trace write failed"})
add("operator_vetoes_everything", ["OPERATOR_REJECTED", "journal left unchanged"], **desk("YYY"),
    rejected=[veto(reason_code="thesis", note="not now"), veto("YYY", "SELL")])
add("operator_vetoes_some", ["user_unchecked", '"disposition": "FILLED"'],
    approved=[buy("AAA")], yahoo={"AAA": 100.0}, rejected=[veto()])
add("duplicate_fill_refused_on_replay", ["already filled for this trace", "post_mortem"],
    **desk("SSS"), approved=[buy("AAA"), sell("SSS")], yahoo={"AAA": 100.0, "SSS": 100.0},
    then={})
add("duplicate_guard_clears_stale_price_drop", ["already filled for this trace"],
    approved=[buy("AAA", shares=10), buy("BBB", shares=10)],
    yahoo={"AAA": 100.0, "BBB": 100.0},
    then={"yahoo": {"BBB": 100.0}})
add("retry_then_complete", ["remain available to retry", "batch reached a terminal outcome"],
    **desk("SSS"), starting_capital=10_050.0,
    approved=[sell("SSS"), buy("AAA", shares=50)], yahoo={"AAA": 100.0},
    then={"yahoo": {"AAA": 100.0, "SSS": 100.0}})
add("retry_dependent_buy_keeps_cash_reason", ["depends on temporarily unpriced sell"],
    **desk("SSS"), starting_capital=10_050.0,
    approved=[sell("SSS"), buy("AAA", shares=50)], yahoo={"AAA": 100.0})
add("retry_other_constraint_on_a_buy_stays_terminal", ["INVALID_STOP"],
    **desk("SSS"), approved=[sell("SSS"), buy("AAA", shares=10, stop=120.0)],
    yahoo={"AAA": 100.0})
add("retry_keeps_earlier_terminal_drops", ['"terminal_drops"', '"attempts": 2'],
    **desk("SSS"), approved=[sell("SSS"), buy("AAA", shares=10), buy("BBB", shares=10)],
    yahoo={"BBB": 110.0, "AAA": 100.0}, prev={"BBB": 110.0},
    then={"approved": [sell("SSS")], "yahoo": {},
          "then": {"approved": [sell("SSS")], "yahoo": {"SSS": 100.0}}})
add("malformed_retry_progress_is_ignored", ['"attempts": 1'],
    analysis={"_execution_progress": "garbage"}, **desk("SSS"),
    approved=[sell("SSS")], yahoo={})
add("no_trace_id", ['"trace_id": null'], trace_id=None,
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("trace_file_missing", ["trace.attach_execute_step"], trace_file=False,
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("default_desk_when_no_id_given", ["default"], portfolio_id_argument=False,
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("evaluation_partially_filled", ["PARTIALLY_FILLED"], **desk("SSS"),
    approved=[buy("AAA", shares=10), buy("BBB", shares=10, price=100.0)],
    yahoo={"AAA": 100.0, "BBB": 110.0}, prev={"BBB": 109.0})
add("mechanical_fallback_origin", ["system_fallback"], analysis={"ai_mode": "mechanical_fallback"},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})


# ── Failures: each one must keep its exact behaviour ─────────────────────────
def _boom(text="boom"):
    return RuntimeError(text)


_BOTH_SIDES = dict(**desk("SSS"), approved=[sell("SSS"), buy("AAA", shares=10)],
                   yahoo={"AAA": 100.0, "SSS": 100.0})
for _seam, _shows in [
    ("backup_books", ["continuing without it"]),
    ("books.save_transactions", ["RuntimeError: boom"]),
    ("books.save_positions", ["RuntimeError: boom"]),
    ("books.update_position", ["RuntimeError: boom"]),
    ("books.remove_position", ["RuntimeError: boom"]),
    ("lock.wait", ["RuntimeError: boom"]),
    ("state.load", ["RuntimeError: boom"]),
    ("constraints.apply", ["RuntimeError: boom"]),
    ("yahoo.daily_bars[fill]", ["RuntimeError: boom"]),
    ("public.quotes", ["RuntimeError: boom"]),
    ("entry_signals.fetch_buy_facts", ["RuntimeError: boom"]),
    ("verify_ledger", ["could not run"]),
    ("post_mortem.analyze", ["post-mortem generation failed"]),
    ("post_mortem.save", ["post-mortem generation failed"]),
    ("learning.apply_weights", ["factor learning"]),
    ("reflection.llm", ["reflection for"]),
    ("recent_trades", ["reflection for"]),
    ("trace.attach_execute_step", ["missing its execute step"]),
    ("evaluation.human_decisions", ["EVALUATION TELEMETRY FAILURE"]),
    ("evaluation.execution", ["EVALUATION TELEMETRY FAILURE"]),
    ("evaluation.cycle_closed", ["EVALUATION TELEMETRY FAILURE"]),
    ("journal.finalize", ["RuntimeError: boom"]),
]:
    _slug = _seam.replace(".", "_").replace("[", "_").replace("]", "")
    add(f"fault_{_slug}", _shows, faults={_seam: (_boom(), None)}, **_BOTH_SIDES)

add("fault_alert_write_before_lock", ["RuntimeError: boom"],
    faults={"alerts.set": (_boom(), 1)}, **_BOTH_SIDES)
add("fault_alert_write_after_books", ["could not run"],
    faults={"alerts.set": (_boom(), 2)}, **_BOTH_SIDES)
add("fault_extended_quote", ["RuntimeError: boom"], session="PRE_MARKET", allow_closed=True,
    faults={"yahoo.extended_1m": (_boom(), None)}, approved=[buy("AAA")], yahoo={"AAA": 99.0})
add("fault_observed_quote", ["RuntimeError: boom"], session="CLOSED", allow_closed=True,
    faults={"yahoo.last_observed_1m": (_boom(), None)}, approved=[buy("AAA")], yahoo={"AAA": 99.0})
add("fault_rollback_also_fails_raises_and_alerts", ["rollback could not restore"],
    faults={"books.save_positions": (_boom(), None)},
    prepare=lambda sp: _block_rollback(sp), **_BOTH_SIDES)


def _block_rollback(sp):
    # A directory where the rollback's temp file goes makes the restore fail.
    (sp.portfolio_dir / "positions.csv.rollback.tmp").mkdir()


def _divergent_book(sp):
    # A position with no ledger row behind it: the real verifier reports it.
    path = sp.positions_path()
    path.write_text(path.read_text() + "QQQ,5,10.0,10.0,50.0,0.0,0.0,8.0,20.0,2026-04-01,0.0,0.0,10.0\n")


def _pipeline_status_blocked(sp):
    # A file where the status directory should be: mkdir raises, execute carries on.
    (sp.portfolio_dir.parent.parent / "pipeline_status").write_text("in the way")


add("ledger_divergence_alerts", ["LEDGER DIVERGENCE"], prepare=_divergent_book,
    **desk("SSS"), approved=[buy("AAA", shares=10)], yahoo={"AAA": 100.0, "SSS": 100.0})
add("pipeline_status_unwritable", ["pipeline status for"], prepare=_pipeline_status_blocked,
    approved=[buy("AAA")], yahoo={"AAA": 100.0})

# ── Journal, memory and learning settings ────────────────────────────────────
add("journal_disabled", ["disabled for this desk"], config={**AI, "journal_enabled": False},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("journal_pending_no_draft_commits", ["journal.md"],
    analysis={"pending_journal": {"claim_set": [], "draft": ""}},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("journal_pending_pm_plan_queues", ["journal.schedule_background"],
    analysis={"pending_journal": {"contract": "pm-plan-v1", "claim_set": [], "draft": "plan",
                                  "created_at": "2026-10-28T10:00:00"}},
    approved=[buy("AAA")], yahoo={"AAA": 100.0})
add("journal_retry_defers", ["cycle remains open"],
    analysis={"pending_journal": {"contract": "pm-plan-v1", "claim_set": [], "draft": "plan"}},
    **desk("SSS"), approved=[sell("SSS")], yahoo={})
add("memory_disabled_skips_learning_and_reflection", ["books.remove_position"],
    config={**AI, "memory_enabled": False}, **desk("SSS"),
    approved=[sell("SSS")], yahoo={"SSS": 100.0})
add("learning_disabled_skips_weights", ["reflection.llm"],
    config={**AI, "learning": {"enabled": False}}, **desk("SSS"),
    approved=[sell("SSS")], yahoo={"SSS": 100.0})


def _unusable_cost_rows(sp):
    # Shares no number can be read from: the average cost falls back to none.
    rows = json.loads(json.dumps(bought("AAA")))
    rows["shares"] = "many"
    import pandas as pd
    from schema import TRANSACTION_COLUMNS
    pd.DataFrame([rows], columns=TRANSACTION_COLUMNS).to_csv(sp.transactions_path(), index=False)


add("post_mortem_unusable_buy_shares", ["average cost unavailable"], prepare=_unusable_cost_rows,
    holdings=[holding("AAA")], approved=[sell("AAA")], yahoo={"AAA": 100.0})



def _ledger_without_trace_column(sp):
    # Older ledgers lack the linkage columns; the duplicate guard has nothing to match.
    import pandas as pd
    frame = pd.read_csv(sp.transactions_path())
    frame.drop(columns=["source_trace_id"], errors="ignore").to_csv(sp.transactions_path(), index=False)


def _ledger_without_proposal_column(sp):
    import pandas as pd
    frame = pd.read_csv(sp.transactions_path())
    frame["source_trace_id"] = "trace-golden"
    frame.drop(columns=["source_proposal_id"], errors="ignore").to_csv(sp.transactions_path(), index=False)


def _dataclass_actions():
    from ai_review import ReviewDecision, ReviewedAction
    from enhanced_structures import ProposedAction
    original = ProposedAction(
        action_type="BUY", ticker="AAA", shares=50, price=100.0, stop_loss=90.0,
        take_profit=130.0, quant_score=70.0, factor_scores={"quality": 60.0}, regime="BULL",
        reason="AI allocation", proposal_id="p-buy-aaa",
    )
    return ReviewedAction(original=original, decision=ReviewDecision.APPROVE,
                          ai_reasoning="object form", confidence=0.8)


# ── Corners the first coverage pass showed were unfrozen ─────────────────────
add("ledger_without_trace_column", ["books.update_position"], **desk("SSS"),
    prepare=_ledger_without_trace_column, approved=[buy("AAA", shares=10)],
    yahoo={"AAA": 100.0, "SSS": 100.0})
add("ledger_without_proposal_column", ["books.update_position"], **desk("SSS"),
    prepare=_ledger_without_proposal_column, approved=[buy("AAA", shares=10)],
    yahoo={"AAA": 100.0, "SSS": 100.0})
add("action_neither_buy_nor_sell_rejected_by_engine", ["INVALID_ACTION"], evaluation_seed=False,
    approved=[buy("AAA", action_type="TRIM")], yahoo={"AAA": 100.0})
add("action_neither_buy_nor_sell_pass_through", ["TRIM AAA"], evaluation_seed=False,
    constraints_pass_through=True,
    approved=[buy("AAA", action_type="TRIM")], yahoo={"AAA": 100.0})
add("sell_with_no_buy_in_the_ledger", ["books.remove_position"], holdings=[holding("AAA")],
    approved=[sell("AAA")], yahoo={"AAA": 100.0})
add("sell_partial_zero_cost", ["books.save_positions"],
    holdings=[{**holding("AAA"), "avg_cost_basis": 0.0}],
    transactions=[bought("AAA")],
    approved=[sell("AAA", shares=40)], yahoo={"AAA": 100.0})
add("sell_partial_then_buy_same_batch", ["books.update_position"], **desk("AAA"),
    approved=[buy("BBB", shares=10), sell("AAA", shares=40)],
    yahoo={"AAA": 100.0, "BBB": 100.0}, marks={"AAA": 104.0})
add("two_sells_one_name_through_the_engine", ["p-sell-aaa-2"], **desk("AAA"),
    approved=[sell("AAA", shares=60), sell("AAA", shares=60, pid="p-sell-aaa-2")],
    yahoo={"AAA": 100.0})
add("buy_zero_price_rejected_by_engine", ["INVALID_PRICE"],
    approved=[buy("AAA", price=0.0, stop=0.0, target=0.0)], yahoo={"AAA": 100.0}, evaluation_seed=False)
add("buy_zero_price_pass_through_hits_size_floor", ["position too small"],
    constraints_pass_through=True, evaluation_seed=False,
    approved=[buy("AAA", price=0.0, stop=0.0, target=0.0)], yahoo={"AAA": 100.0})
add("action_objects_not_dicts", ["object form"], evaluation_seed=False, trace_file=False,
    analysis={"approved": [_dataclass_actions()]}, yahoo={"AAA": 102.0}, prev={"AAA": 101.0})
add("fault_second_ledger_batch_rolls_back_the_first", ["RuntimeError: boom"],
    faults={"books.save_transactions": (_boom(), 2)}, **_BOTH_SIDES)
add("fault_book_marks_under_the_lock", ["yahoo.daily_bars[book marks]"],
    faults={"yahoo.daily_bars[book marks]": (_boom(), None)}, **_BOTH_SIDES)
add("sub_dollar_fill_rounds_ledger_price", ["books.update_position"],
    approved=[buy("AAA", shares=1000, price=1.2345, stop=1.1, target=1.6)],
    yahoo={"AAA": 1.2467}, prev={"AAA": 1.24})

# ── The two differences the independent review found in the first draft ──────
add("entry_signals_broken_fails_before_any_lock_sell_only", ["ImportError"], **desk("SSS"),
    missing_entry_columns=True, approved=[sell("SSS")], yahoo={"SSS": 100.0})
add("entry_signals_broken_fails_before_any_lock_with_buy", ["ImportError"], **desk("SSS"),
    missing_entry_columns=True, approved=[sell("SSS"), buy("AAA", shares=10)],
    yahoo={"AAA": 100.0, "SSS": 100.0})
add("sector_map_not_a_map_and_config_unreadable_raises_the_config_error", ["OSError: disk"],
    **desk("SSS"), faults={"config.read": (OSError("disk"), 4)},
    analysis={"portfolio_context": {"sector_map": [["AAA", "Tech"]]}},
    approved=[sell("SSS")], yahoo={"SSS": 100.0})
add("sector_map_not_a_map_alone_raises_type_error", ["TypeError"], **desk("SSS"),
    analysis={"portfolio_context": {"sector_map": [["AAA", "Tech"]]}},
    approved=[sell("SSS")], yahoo={"SSS": 100.0})

add("duplicate_guard_with_no_trace_column_in_the_state", ["books.update_position"], **desk("SSS"),
    state_lacks_columns=("source_trace_id",), approved=[buy("AAA", shares=10)],
    yahoo={"AAA": 100.0, "SSS": 100.0})
add("duplicate_guard_with_no_proposal_column_in_the_state", ["books.update_position"], **desk("SSS"),
    state_lacks_columns=("source_proposal_id",), approved=[buy("AAA", shares=10)],
    yahoo={"AAA": 100.0, "SSS": 100.0})

BY_NAME = {s.name: s for s in SCENARIOS}
assert len(BY_NAME) == len(SCENARIOS), "duplicate scenario name"
