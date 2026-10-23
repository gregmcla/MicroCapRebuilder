"""Execution books only current regular- or extended-session prices (audit 0.1).

execute_approved_actions had no market-status gate: outside 9:30-16:00 ET it
booked fills at historical daily closes or stale quotes. Explicit opt-in now
permits fresh pre/post-market quotes; it cannot override CLOSED or WEEKEND.
"""

import json
from unittest.mock import patch

import pandas as pd
import pytest


def _proposed_buy(ticker, shares, price, stop, target):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": stop, "take_profit": target, "quant_score": 70,
            "factor_scores": {}, "regime": "BULL", "reason": "AI allocation",
            "proposal_id": f"proposal-buy-{ticker}",
        },
        "decision": "APPROVE", "ai_reasoning": "test", "confidence": 0.9,
    }


def _analysis(approved):
    return {"approved": approved, "modified": [], "ai_mode": "claude"}


@pytest.mark.parametrize("status", ["PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND"])
def test_execute_blocked_when_market_not_open(seed_portfolio, mock_yfinance,
                                              mock_public_com, status):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0,
                        config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])
    analysis["trace_id"] = f"trace-blocked-{status.lower()}"

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: status):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert result.get("blocked") is True
    assert result["executed"] == 0
    assert result["market_status"] == status
    txns = (pd.read_csv(sp.transactions_path())
            if sp.transactions_path().exists() else pd.DataFrame())
    assert txns.empty or "AAPL" not in set(txns.get("ticker", []))
    from evaluation_ledger import ledger_path
    assert not ledger_path(sp.portfolio_id).exists()


def test_failed_execution_does_not_persist_human_choice(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """A restored pending slot may be retried with a different selection."""
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_yfinance.prev_closes = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0,
                        config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])
    analysis["trace_id"] = "trace-execute-exception"

    from unified_analysis import execute_approved_actions
    with patch("unified_analysis.load_portfolio_state",
               side_effect=RuntimeError("synthetic pre-write failure")):
        with pytest.raises(RuntimeError, match="synthetic pre-write failure"):
            execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    from evaluation_ledger import ledger_path
    assert not ledger_path(sp.portfolio_id).exists()


def test_execute_allowed_when_open(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "OPEN"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert not result.get("blocked")


def test_allow_closed_override_bypasses_the_gate(seed_portfolio, mock_yfinance,
                                                 mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    extended = ({"AAPL": 175.0}, [], {"AAPL": "2026-07-29T08:29:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id,
                                          allow_closed=True)
    assert not result.get("blocked")


def test_premarket_execution_is_available_before_seven_with_human_override(
    seed_portfolio, mock_yfinance, mock_public_com,
):
    """Explicit human approval is available throughout pre-market."""
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_yfinance.prev_closes = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    extended = ({"AAPL": 175.0}, [], {"AAPL": "2026-07-29T06:30:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        result = execute_approved_actions(
            analysis, portfolio_id=sp.portfolio_id, allow_closed=True,
        )

    assert not result.get("blocked")
    assert result["executed"] == 1
    txns = (
        pd.read_csv(sp.transactions_path())
        if sp.transactions_path().exists()
        else pd.DataFrame()
    )
    assert not txns.empty


@pytest.mark.parametrize("status", ["CLOSED", "WEEKEND"])
def test_no_session_uses_last_observed_quote_with_override(
    seed_portfolio, mock_yfinance, mock_public_com, status,
):
    """A human can book a simulated fill at the last actual market print."""
    mock_yfinance.prices = {"AAPL": 151.25}
    mock_yfinance.prev_closes = {"AAPL": 151.25}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    observed = ({"AAPL": 151.25}, [], {"AAPL": "2026-07-31T19:59:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: status), \
         patch("unified_analysis.fetch_last_observed_prices", return_value=observed):
        result = execute_approved_actions(
            analysis, portfolio_id=sp.portfolio_id, allow_closed=True,
        )
    assert not result.get("blocked")
    assert result["executed"] == 1
    row = pd.read_csv(sp.transactions_path()).iloc[-1]
    assert float(row["price"]) == 151.25
    assert f"OFF-SESSION {status}" in str(row["reason"])
    rationale = json.loads(row["trade_rationale"])
    assert rationale["fill_price_source"] == "yfinance_last_observed_1m"
    assert rationale["fill_quote_at"] == "2026-07-31T19:59:00-04:00"


def _read_fill_price(sp, ticker):
    import pandas as pd
    df = pd.read_csv(sp.transactions_path())
    rows = df[df["ticker"] == ticker]
    return float(rows.iloc[-1]["price"]) if not rows.empty else None


def test_cross_source_disagreement_prefers_yfinance(seed_portfolio, mock_yfinance,
                                                    mock_public_com):
    """Public $175 vs yfinance $167.84 = 4.27% > 2% band → book at yfinance."""
    mock_yfinance.prices = {"AAPL": 167.84}
    mock_yfinance.prev_closes = {"AAPL": 167.84}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 167.84, 150.0, 200.0)])

    from unified_analysis import execute_approved_actions
    result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert not result.get("blocked")
    fill = _read_fill_price(sp, "AAPL")
    assert fill is not None and abs(fill - 167.84) < 0.01, f"expected yfinance 167.84, got {fill}"


def test_lone_public_quote_is_not_trusted(seed_portfolio, mock_public_com):
    """A Public.com quote with no yfinance cross-check must not book a fill."""
    from unittest.mock import patch
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 167.84, 150.0, 200.0)])

    # yfinance returns nothing for AAPL → lone Public quote.
    def _empty(tickers):
        return {}, list(tickers), {}, {}
    from unified_analysis import execute_approved_actions
    with patch("unified_analysis.fetch_prices_batch", side_effect=_empty):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    import pandas as pd
    txns = pd.read_csv(sp.transactions_path()) if sp.transactions_path().exists() else pd.DataFrame()
    assert txns.empty or "AAPL" not in set(txns.get("ticker", [])), "lone Public quote should not fill"


def test_decision_drift_guard_is_on_by_default(seed_portfolio,
                                                mock_yfinance, mock_public_com):
    """A >2% drift defers even when the desk never added an opt-in flag."""
    import pandas as pd
    # Decided at 150, fills at 160 → 6.7% drift.
    mock_yfinance.prices = {"AAPL": 160.0}
    mock_yfinance.prev_closes = {"AAPL": 160.0}
    mock_public_com.prices = {"AAPL": 160.0}
    sp = seed_portfolio(starting_capital=1_000_000.0,
                        config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])
    from unified_analysis import execute_approved_actions
    result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    txns = pd.read_csv(sp.transactions_path()) if sp.transactions_path().exists() else pd.DataFrame()
    assert txns.empty or "AAPL" not in set(txns.get("ticker", [])), "drifted trade should defer"


def test_decision_price_recorded_when_not_guarded(seed_portfolio,
                                                  mock_yfinance, mock_public_com):
    """Without the guard, the trade fills but records the decision price for audit."""
    import pandas as pd
    mock_yfinance.prices = {"AAPL": 152.0}   # 1.3% drift, under 2%
    mock_yfinance.prev_closes = {"AAPL": 152.0}
    mock_public_com.prices = {"AAPL": 152.0}
    sp = seed_portfolio(starting_capital=1_000_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])
    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    txns = pd.read_csv(sp.transactions_path())
    row = txns[txns["ticker"] == "AAPL"].iloc[-1]
    assert abs(float(row["decision_price"]) - 150.0) < 0.01, f"decision_price={row['decision_price']}"


def test_slippage_books_buy_above_quote_when_enabled(seed_portfolio,
                                                     mock_yfinance, mock_public_com):
    import pandas as pd
    mock_yfinance.prices = {"AAPL": 100.0}
    mock_yfinance.prev_closes = {"AAPL": 100.0}
    mock_public_com.prices = {"AAPL": 100.0}
    sp = seed_portfolio(starting_capital=1_000_000.0,
                        config_overrides={"ai_driven": True, "slippage_bps": 10})
    analysis = _analysis([_proposed_buy("AAPL", 10, 100.0, 90.0, 130.0)])
    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    row = pd.read_csv(sp.transactions_path())
    r = row[row["ticker"] == "AAPL"].iloc[-1]
    assert float(r["price"]) > 100.0, f"10bps slippage should book above quote, got {r['price']}"
    assert abs(float(r["price"]) - 100.10) < 0.02


def test_fresh_buy_persists_nonzero_composite(seed_portfolio, mock_yfinance, mock_public_com):
    """Tier-0 guard (audit 7.1/12.1): a fresh BUY must record a real composite_score,
    not 0. Composite=0 blanks post-mortem entry scores and kills the risk layer's
    deterioration branch (89% of the book was dead this way pre-2026-07-10)."""
    import pandas as pd
    mock_yfinance.prices = {"AAPL": 150.0}
    mock_yfinance.prev_closes = {"AAPL": 150.0}
    mock_public_com.prices = {"AAPL": 150.0}
    sp = seed_portfolio(starting_capital=1_000_000.0, config_overrides={"ai_driven": True})
    buy = _proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)
    buy["original"]["quant_score"] = 72.5  # the composite the scorer produced
    analysis = _analysis([buy])
    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    txns = pd.read_csv(sp.transactions_path())
    row = txns[(txns["ticker"] == "AAPL") & (txns["action"] == "BUY")].iloc[-1]
    cs = float(row["composite_score"])
    assert cs > 0, f"fresh BUY recorded composite_score={cs} (the dead-deterioration regression)"
    assert abs(cs - 72.5) < 0.01


# ─── Extended-hours execution as a deliberate policy ─────────────────────────
#
# The gate was correct about the danger but unusable in practice: `allow_closed`
# was defined at unified_analysis.py:1374 and passed by NOTHING — not the API
# route, not analysis_service.execute_slot, not `mcr approve`, not the dashboard
# — while the error message told the operator to "pass allow_closed=True". A
# lock with no key. Greg executes manually, often after the close, and there is
# no real broker: the recorded price IS the simulated fill.
#
# Policy now: explicit opt-in allows execution at any hour. PRE_MARKET /
# AFTER_HOURS require a fresh uncached one-minute quote; CLOSED / WEEKEND use
# the latest actual one-minute print and persist its timestamp. Public.com and
# daily last-close fallback are forbidden on every off-session fill path.

def test_config_allows_off_session_execution(seed_portfolio, mock_yfinance,
                                             mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    extended = ({"AAPL": 175.0}, [], {"AAPL": "2026-07-29T08:29:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert not result.get("blocked"), "config opt-in did not permit off-session execute"
    assert result["executed"] == 1


def test_config_false_still_blocks(seed_portfolio, mock_yfinance, mock_public_com):
    """The protection must remain available to any desk that wants it."""
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": False}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert result.get("blocked") is True


def test_public_com_is_skipped_off_session(seed_portfolio, mock_yfinance,
                                           mock_public_com):
    """Extended-hours fill comes from the minute quote, never Public or close.

    Public is given a stale price only 1% away and the daily bar is $99; neither
    may displace the fresh $100 extended-hours quote.
    """
    mock_yfinance.prices = {"AAPL": 99.00}
    mock_yfinance.prev_closes = {"AAPL": 99.00}
    mock_public_com.prices = {"AAPL": 101.00}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 99.0, 90.0, 120.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    extended = ({"AAPL": 100.0}, [], {"AAPL": "2026-07-29T08:29:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert _read_fill_price(sp, "AAPL") == 100.00


def test_off_session_fill_is_marked_in_the_ledger(seed_portfolio, mock_yfinance,
                                                  mock_public_com):
    """The books must say a fill was booked outside the session."""
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 175.0, 160.0, 200.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    extended = ({"AAPL": 175.0}, [], {"AAPL": "2026-07-29T08:29:00-04:00"})
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    df = pd.read_csv(sp.transactions_path())
    reason = str(df[df["ticker"] == "AAPL"].iloc[-1]["reason"])
    assert "OFF-SESSION" in reason.upper(), f"fill not marked off-session: {reason!r}"


def test_premarket_fill_never_uses_the_daily_close(seed_portfolio, mock_yfinance,
                                                   mock_public_com):
    """CBZ regression: daily close $46.70, current 08:29 quote $54.50."""
    mock_yfinance.prices = {"CBZ": 46.70}
    mock_yfinance.prev_closes = {"CBZ": 46.70}
    mock_public_com.prices = {"CBZ": 46.70}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("CBZ", 10, 54.00, 49.0, 65.0)])
    extended = ({"CBZ": 54.50}, [], {"CBZ": "2026-07-29T08:29:00-04:00"})

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert result["executed"] == 1
    assert _read_fill_price(sp, "CBZ") == 54.50
    row = pd.read_csv(sp.transactions_path()).iloc[-1]
    assert float(row["decision_price"]) == 54.00
    rationale = json.loads(row["trade_rationale"])
    assert rationale["fill_price_source"] == "yfinance_extended_1m"
    assert rationale["fill_quote_at"] == "2026-07-29T08:29:00-04:00"


def test_premarket_large_drift_defers_even_without_desk_flag(seed_portfolio,
                                                             mock_yfinance,
                                                             mock_public_com):
    """The original CBZ conditions must prompt reapproval, not auto-fill."""
    mock_yfinance.prices = {"CBZ": 46.70}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("CBZ", 10, 46.70, 42.0, 60.0)])
    extended = ({"CBZ": 54.50}, [], {"CBZ": "2026-07-29T08:29:00-04:00"})

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices", return_value=extended):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert result["executed"] == 0
    assert _read_fill_price(sp, "CBZ") is None
    assert any(d["dropped_at"] == "decision_drift"
               for d in result["execution_summary"]["dropped"])


@pytest.mark.parametrize("status", ["AFTER_HOURS", "CLOSED", "WEEKEND"])
def test_off_session_analyze_and_commit_agree_on_the_same_print(seed_portfolio,
                                                                mock_yfinance,
                                                                mock_public_com,
                                                                status):
    """2026-10-22 JAKK: analyze decided at the $29.05 regular close, commit
    priced the $30.30 after-hours print, and the drift guard dropped a trade
    whose price never moved between analyze and commit. Both now read the
    same observed print, so the guard only fires on a real move."""
    mock_yfinance.prices = {"JAKK": 29.05}
    mock_yfinance.prev_closes = {"JAKK": 29.05}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    observed = ({"JAKK": 30.30}, [], {"JAKK": "2026-10-22T16:54:00-04:00"})

    import data_freshness
    from unified_analysis import _refresh_ai_candidate_prices, execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: status), \
         patch("unified_analysis.fetch_last_observed_prices", return_value=observed), \
         patch("unified_analysis.fetch_extended_hours_prices",
               return_value=({}, ["JAKK"], {})):
        [candidate] = _refresh_ai_candidate_prices(
            [{"ticker": "JAKK", "current_price": 29.05}]
        )
        price = candidate["current_price"]
        analysis = _analysis([_proposed_buy(
            "JAKK", 100, price, round(price * 0.9, 2), round(price * 1.3, 2),
        )])
        result = execute_approved_actions(
            analysis, portfolio_id=sp.portfolio_id, allow_closed=True,
        )

    dropped = (result.get("execution_summary") or {}).get("dropped") or []
    assert not any(d["dropped_at"] == "decision_drift" for d in dropped)
    assert result["executed"] == 1
    assert _read_fill_price(sp, "JAKK") == 30.30


def test_missing_extended_and_observed_quotes_never_use_daily_or_model_price(
    seed_portfolio,
    mock_yfinance,
    mock_public_com,
):
    mock_yfinance.prices = {"AAPL": 100.0}  # daily close must not become fill
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 100.0, 90.0, 120.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "PRE_MARKET"), \
         patch("unified_analysis.fetch_extended_hours_prices",
               return_value=({}, ["AAPL"], {})), \
         patch("unified_analysis.fetch_last_observed_prices",
               return_value=({}, ["AAPL"], {})):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert result["executed"] == 0
    assert result["retryable"] is True
    assert _read_fill_price(sp, "AAPL") is None


def test_in_session_fill_is_not_marked(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True, "guard_decision_drift": False},
    )
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "OPEN"):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    df = pd.read_csv(sp.transactions_path())
    reason = str(df[df["ticker"] == "AAPL"].iloc[-1]["reason"])
    assert "OFF-SESSION" not in reason.upper()
