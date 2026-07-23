"""Execute refuses to book fills when no US session is open (audit 0.1).

execute_approved_actions had no market-status gate: outside 9:30-16:00 ET it
booked fills at the last close / a zero-volume quote (the 2026-07-22 APPF exit
filled at a $175.00 pre-market quote vs a $167.85 session high; $16M of notional
booked off-session). The gate blocks unless the caller overrides deliberately.
"""

from unittest.mock import patch

import pandas as pd
import pytest


def _proposed_buy(ticker, shares, price, stop, target):
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares, "price": price,
            "stop_loss": stop, "take_profit": target, "quant_score": 70,
            "factor_scores": {}, "regime": "BULL", "reason": "AI allocation",
        },
        "decision": "APPROVE", "ai_reasoning": "test", "confidence": 0.9,
    }


def _analysis(approved):
    return {"approved": approved, "modified": [], "ai_mode": "claude"}


@pytest.mark.parametrize("status", ["CLOSED", "WEEKEND"])
def test_execute_blocked_when_market_not_open(seed_portfolio, mock_yfinance,
                                              mock_public_com, status):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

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


def test_execute_allowed_when_open(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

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
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id,
                                          allow_closed=True)
    assert not result.get("blocked")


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


def test_decision_price_recorded_and_drift_defers_when_guarded(seed_portfolio,
                                                               mock_yfinance, mock_public_com):
    """decision_price is recorded; with guard_decision_drift on, a >2% drift defers."""
    import pandas as pd
    # Decided at 150, fills at 160 → 6.7% drift.
    mock_yfinance.prices = {"AAPL": 160.0}
    mock_yfinance.prev_closes = {"AAPL": 160.0}
    mock_public_com.prices = {"AAPL": 160.0}
    sp = seed_portfolio(starting_capital=1_000_000.0,
                        config_overrides={"ai_driven": True, "guard_decision_drift": True})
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


# ─── Off-session execution as a deliberate policy (2026-07-22) ───────────────
#
# The gate was correct about the danger but unusable in practice: `allow_closed`
# was defined at unified_analysis.py:1374 and passed by NOTHING — not the API
# route, not analysis_service.execute_slot, not `mcr approve`, not the dashboard
# — while the error message told the operator to "pass allow_closed=True". A
# lock with no key. Greg executes manually, often after the close, and there is
# no real broker: the recorded price IS the simulated fill.
#
# Policy now: off-session execution is allowed per-desk, but the fill must still
# be a price that ACTUALLY TRADED. Off-session that means yfinance's last close
# — and Public.com must be skipped entirely, because it serves weeks-old quotes
# on a closed market (2026-07-05: 27 positions corrupted across 6 books, ATLC
# -42%, GNRC at May prices). That skip existed only in portfolio_state.py:117,
# the DISPLAY path; execute called fetch_live_quotes with no such guard and was
# protected only by the blanket block.

def test_config_allows_off_session_execution(seed_portfolio, mock_yfinance,
                                             mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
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
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
        result = execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert result.get("blocked") is True


def test_public_com_is_skipped_off_session(seed_portfolio, mock_yfinance,
                                           mock_public_com):
    """Off-session the fill must come from yfinance's last close, never Public.

    Public is given a stale price only 1% from yfinance — inside the 2%
    cross-source band, so it WOULD be preferred if it were consulted at all.
    """
    mock_yfinance.prices = {"AAPL": 100.00}
    mock_yfinance.prev_closes = {"AAPL": 100.00}
    mock_public_com.prices = {"AAPL": 101.00}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 99.0, 90.0, 120.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    assert _read_fill_price(sp, "AAPL") == 100.00, "off-session fill used Public.com"


def test_off_session_fill_is_marked_in_the_ledger(seed_portfolio, mock_yfinance,
                                                  mock_public_com):
    """The books must say a fill was booked outside the session."""
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={
        "ai_driven": True, "execution": {"allow_closed_market": True}})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "CLOSED"):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    df = pd.read_csv(sp.transactions_path())
    reason = str(df[df["ticker"] == "AAPL"].iloc[-1]["reason"])
    assert "OFF-SESSION" in reason.upper(), f"fill not marked off-session: {reason!r}"


def test_in_session_fill_is_not_marked(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"AAPL": 175.0}
    mock_public_com.prices = {"AAPL": 175.0}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    analysis = _analysis([_proposed_buy("AAPL", 10, 150.0, 138.0, 180.0)])

    import data_freshness
    from unified_analysis import execute_approved_actions
    with patch.object(data_freshness, "market_status", lambda *a, **k: "OPEN"):
        execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)
    df = pd.read_csv(sp.transactions_path())
    reason = str(df[df["ticker"] == "AAPL"].iloc[-1]["reason"])
    assert "OFF-SESSION" not in reason.upper()
