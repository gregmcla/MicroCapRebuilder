#!/usr/bin/env python3
"""
Update current positions with live prices and append daily snapshot.

1. Loads portfolio state (fetches current prices)
2. Saves updated positions to positions.csv
3. Appends daily snapshot to daily_snapshots.csv

Usage: python scripts/update_positions.py
"""

from datetime import date

from logging_setup import get_logger as _get_diag_logger
from portfolio_state import (
    load_portfolio_state,
    save_positions,
    save_snapshot,
)

_diag = _get_diag_logger(__name__)


def _names(tickers: list) -> str:
    return ", ".join(tickers)


def describe_price_update(session: str, tickers: list, prices: dict,
                          failures: list, today_closes: dict) -> dict:
    """What an Update did to each holding's price, as one plain statement.

    ``kept`` are the holdings with no new price; they keep their last saved
    mark and are the only ones reported as exceptions. Outside the regular
    session ``failures`` also names holdings priced at a daily close for want
    of a fresh extended-hours trade, which is not a failure to the operator.
    """
    held = list(dict.fromkeys(str(t) for t in tickers))
    kept = [t for t in held if t not in prices]
    priced = [t for t in held if t in prices]
    failed = set(failures)
    at_today_close = bool(priced) and all(
        today_closes.get(t) is not None and today_closes[t] == prices[t] for t in priced)
    close_words = "Today's Close" if at_today_close else "The Last Close"

    if not held:
        message = "No Positions To Price."
    elif not priced:
        message = ""
    elif session == "OPEN":
        message = "Market Open. Prices Are Live."
    elif session in ("AFTER_HOURS", "PRE_MARKET"):
        label = "After Hours" if session == "AFTER_HOURS" else "Pre-Market"
        trade = "After-Hours" if session == "AFTER_HOURS" else "Pre-Market"
        extended = [t for t in priced if t not in failed]
        if session == "AFTER_HOURS":
            # A fresh after-hours trade can equal today's close; it is still today's close.
            extended = [t for t in extended if today_closes.get(t) != prices[t]]
        rest = "Today's Close" if session == "AFTER_HOURS" and all(
            t in today_closes for t in priced if t not in extended) else "The Last Close"
        if not extended:
            message = f"{label}. Prices Are {rest}."
        elif len(extended) == len(priced):
            message = f"{label}. Prices Are {trade} Trades."
        else:
            count = len(extended)
            article = "An" if trade[0] in "AEIOU" else "A"
            what = f"Price Is {article} {trade} Trade" if count == 1 else f"Prices Are {trade} Trades"
            message = f"{label}. {count} {what}, The Rest Are {rest}."
    else:
        message = f"Market Closed. Prices Are {close_words}."

    if kept:
        one = len(kept) == 1
        message = (message + " " if message else "") + (
            f"No New Price For {_names(kept)}. "
            f"{'It Keeps Its' if one else 'They Keep Their'} Last Saved Price.")
    return {"session": session, "message": message, "kept": kept}


def persist_operative_stops(state) -> int:
    """Compute RiskLayer's operative stop per position and write it onto
    state.positions (columns effective_stop / effective_stop_type).

    Returns the number of positions whose operative stop was updated. Only
    updates tickers RiskLayer produced a value for — the write-guard means a
    ticker RiskLayer couldn't evaluate keeps its previously-persisted stop
    rather than being nulled.
    """
    from pandas_compat import set_cell
    from risk_layer import RiskLayer
    import pandas as pd

    stops = RiskLayer(state.config).calculate_dynamic_stops(state)
    if "effective_stop" not in state.positions.columns:
        state.positions["effective_stop"] = pd.NA
    if "effective_stop_type" not in state.positions.columns:
        state.positions["effective_stop_type"] = pd.NA

    updated = 0
    for idx, pos in state.positions.iterrows():
        sl = stops.get(pos["ticker"])
        if sl is None:
            continue  # write-guard: leave the prior value intact
        rec = getattr(sl, "recommended_stop", None)
        if rec is None or float(rec) <= 0:
            continue
        set_cell(state.positions, idx, "effective_stop", round(float(rec), 2))
        set_cell(state.positions, idx, "effective_stop_type", str(sl.stop_type))
        updated += 1
    if updated:
        print(f"  Operative stops persisted for {updated}/{state.num_positions} positions")
    return updated


def main(portfolio_id: str = None):
    print("\n─── Updating Positions ───\n")

    # Resolve the id BEFORE locking — portfolio_lock(None) is a no-op, which
    # would silently skip the cross-process guard when run without --portfolio.
    if portfolio_id is None:
        from portfolio_registry import get_default_portfolio_id
        portfolio_id = get_default_portfolio_id()

    # Manual-first daily backup (P0) — no-op if a snapshot <24h old exists.
    try:
        from backup_books import ensure_daily_backup
        ensure_daily_backup()
    except Exception as bk_exc:
        _diag.warning("update %s: daily book backup failed: %s", portfolio_id, bk_exc)

    # Hold the portfolio lock across the FULL load→save cycle. This cron runs
    # while the API is live; an unlocked load→save here overwrote positions
    # with a stale frame whenever a trade executed in between (2026-07-05
    # audit C2). The lock is held during the price fetch (bounded by
    # fetch_prices_batch's 60s timeout) — correctness over cron latency.
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        # Load complete state with current prices
        print("Step 1: Loading portfolio state and fetching prices...")
        state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)

        tickers = state.positions["ticker"].dropna().astype(str).tolist() if state.num_positions else []
        from data_freshness import market_status
        summary = describe_price_update(market_status(), tickers, state.price_cache,
                                        state.price_failures, state.today_closes)
        for ticker in summary["kept"]:
            print(f"    [warn] No new price for {ticker}; it keeps its last saved price")
        if summary["message"]:
            print(f"  {summary['message']}")

        if state.num_positions == 0:
            print("  No positions to update")
        else:
            total_pnl = float(state.positions["unrealized_pnl"].sum())
            print(f"  ✅ {state.num_positions} positions updated: ${state.positions_value:,.2f} (P&L: ${total_pnl:+,.2f})")
        print()

        # Compute + persist the OPERATIVE stop (audit 0.7). RiskLayer's
        # recommended_stop = max(fixed, trailing, volatility, regime) is the
        # stop that actually fires; positions.csv's stop_loss is only the
        # fixed component. The display layer must show the operative one.
        # Write-guard: only set a ticker's value when RiskLayer produced one —
        # a throttled/failed compute must leave the prior value intact
        # (has_value guard, per the day_change write-guard pattern).
        if state.num_positions > 0:
            try:
                persist_operative_stops(state)
            except Exception as stop_exc:
                # Write-guard: the stored operative stops are kept as they were.
                _diag.warning("update %s: operative stops not recomputed, keeping the "
                              "stored ones: %s", portfolio_id, stop_exc)

        # Save updated positions
        print("Step 2: Saving positions...")
        save_positions(state)
        print(f"  Cash: ${state.cash:,.2f}")
        print()

        # Record daily snapshot
        print("Step 3: Recording daily snapshot...")
        total_equity, day_pnl = save_snapshot(state)
        print()

    # Summary
    print("─" * 40)
    print(f"✅ TOTAL for {date.today().isoformat()}")
    print(f"   Positions: ${state.positions_value:,.2f}")
    print(f"   Cash:      ${state.cash:,.2f}")
    print(f"   Equity:    ${total_equity:,.2f}")
    print(f"   Day P&L:   ${day_pnl:+,.2f}")
    print("─" * 40)
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Update positions with live prices")
    parser.add_argument("--portfolio", default=None, help="Portfolio ID (default: registry default)")
    args = parser.parse_args()

    main(portfolio_id=args.portfolio)
