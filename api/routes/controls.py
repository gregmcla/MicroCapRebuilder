"""Manual emergency-action endpoints."""

import math
import uuid
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from datetime import date, datetime
import logging

from api.deps import validate_portfolio_id
from data_files import load_config
from entry_signals import entry_columns, fetch_buy_facts
from portfolio_state import (
    load_portfolio_state,
    save_transactions_batch,
    remove_position,
    reduce_position,
    save_positions,
    update_position,
)
from post_mortem import save_post_mortem, PostMortemAnalyzer
from unified_analysis import post_mortem_entry_for_sale
from portfolio_lock import portfolio_lock


class SellRequest(BaseModel):
    shares: Optional[int] = None  # None = sell all
    # The owner's price per share, for a held name with no live quote (delisted,
    # bought out). Accepted only when a live quote check fails; see sell_position.
    price: Optional[float] = None


class BuyRequest(BaseModel):
    ticker: str
    shares: int
    stop_loss_pct: Optional[float] = None
    take_profit_pct: Optional[float] = None

router = APIRouter(prefix="/api/{portfolio_id}")
_log = logging.getLogger(__name__)

# A person is waiting on a manual buy, so its heat / market-cap lookup gets less
# time than an execute run's.
_ENTRY_LOOKUP_DEADLINE_S = 4.0


@router.post("/sell/{ticker}")
def sell_position(
    ticker: str,
    body: SellRequest = SellRequest(),
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Manually sell a position (full or partial) at market price.

    With ``price`` the owner closes a name that has no live quote (delisted or
    bought out) at a price they enter. A live quote always wins: if one can be
    fetched the request is refused (409), so an entered price can never override
    the market. If the check itself errors we cannot know, so that is refused too.
    """
    operator_price: Optional[float] = None
    if body.price is not None:
        if not math.isfinite(body.price) or body.price <= 0:
            raise HTTPException(status_code=400, detail="Price must be a number greater than zero")
        # The ledger stores prices to the cent and checks price x shares = total,
        # so the entered price is rounded to the cent here and used everywhere.
        operator_price = round(float(body.price), 2)
        if operator_price <= 0:
            raise HTTPException(status_code=400, detail="Price must be at least $0.01")
        from price_layer import fetch_prices_batch
        try:
            live, failures, _, _ = fetch_prices_batch([ticker])
        except Exception as exc:
            _log.warning("manual sell %s %s: live-quote check failed: %s", portfolio_id, ticker, exc)
            raise HTTPException(
                status_code=503,
                detail=f"Could not check whether {ticker} has a live quote; try again.",
            )
        if ticker in live and ticker not in failures:
            raise HTTPException(
                status_code=409,
                detail=f"A live quote is available for {ticker}; sell at market instead.",
            )

    # Audit 1.16: hold the lock across the full load→mutate→save. The load and
    # save_positions were previously unlocked, so a concurrent execute between
    # them silently clobbered holdings (the 2026-06-29 lost-update class).
    with portfolio_lock(portfolio_id):
        # An operator-priced sell has no quote to fetch (we just confirmed there
        # is none), so skip the second network round and leave every other
        # holding's stored price exactly as it was.
        state = load_portfolio_state(
            fetch_prices=operator_price is None, portfolio_id=portfolio_id,
        )

        if state.positions.empty:
            raise HTTPException(status_code=400, detail="No positions")

        pos_row = state.positions[state.positions["ticker"] == ticker]
        if pos_row.empty:
            raise HTTPException(status_code=404, detail=f"No position found for {ticker}")

        pos = pos_row.iloc[0]
        total_shares = int(pos["shares"])
        sell_shares = body.shares if body.shares is not None else total_shares
        is_partial = sell_shares < total_shares

        if sell_shares <= 0:
            raise HTTPException(status_code=400, detail="Shares must be positive")
        if sell_shares > total_shares:
            raise HTTPException(status_code=400, detail=f"Cannot sell {sell_shares} shares, only hold {total_shares}")

        price = operator_price if operator_price is not None else float(pos["current_price"])
        total_value = sell_shares * price
        avg_cost = float(pos["avg_cost_basis"])
        pnl = sell_shares * (price - avg_cost)
        pnl_pct = (price - avg_cost) / avg_cost * 100 if avg_cost > 0 else 0
        if operator_price is not None:
            # The ledger row can't carry the source (its reason stays "MANUAL" so
            # every consumer of exit reasons keeps working), so the log is the record.
            _log.info("operator-priced manual sell: desk=%s ticker=%s shares=%d price=%.2f "
                      "(no live quote; price entered by the owner)",
                      portfolio_id, ticker, sell_shares, operator_price)

        transaction = {
            "transaction_id": uuid.uuid4().hex[:12],  # audit 2.3: unique, not SELL_{tk}_{date}
            "date": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "ticker": ticker,
            "action": "SELL",
            "shares": sell_shares,
            "price": round(price, 2),
            "total_value": round(total_value, 2),
            "stop_loss": 0.0,
            "take_profit": 0.0,
            "reason": "MANUAL",
            "factor_scores": "{}",
            "regime_at_entry": "",
        }

        state = save_transactions_batch(state, [transaction])

        if is_partial:
            state = reduce_position(state, ticker, sell_shares)
        else:
            state = remove_position(state, ticker)

        save_positions(state)

        # Post-mortem (non-fatal, only on full exit)
        if not is_partial:
            try:
                buy_txns = state.transactions[
                    (state.transactions["ticker"] == ticker) &
                    (state.transactions["action"] == "BUY")
                ]
                entry = post_mortem_entry_for_sale(
                    state.transactions, ticker, transaction["transaction_id"])
                if entry is not None:  # this sale's own round trip, not every buy ever
                    buy_txn, avg_cost = entry
                elif not buy_txns.empty:
                    buy_txn = buy_txns.iloc[-1].to_dict()
                else:
                    buy_txn = None
                if buy_txn is not None:
                    analyzer = PostMortemAnalyzer()
                    pm = analyzer.analyze_trade(transaction, buy_txn,
                                                "UNKNOWN", avg_cost=avg_cost)  # audit 11.5
                    save_post_mortem(pm, portfolio_id=portfolio_id)
            except Exception as e:
                _log.warning("manual sell %s %s: post-mortem not generated: %s",
                             portfolio_id, ticker, e)

    label = f"Sold {sell_shares} of {total_shares} shares" if is_partial else f"Sold {sell_shares} shares"
    suffix = " (price entered by you; no live quote)" if operator_price is not None else ""
    return {
        "transaction_id": transaction["transaction_id"],
        "ticker": ticker,
        "shares": sell_shares,
        "total_shares": total_shares,
        "remaining_shares": total_shares - sell_shares if is_partial else 0,
        "price": round(price, 2),
        "total_value": round(total_value, 2),
        "unrealized_pnl": round(pnl, 2),
        "unrealized_pnl_pct": round(pnl_pct, 2),
        "partial": is_partial,
        "price_source": "operator" if operator_price is not None else "market",
        "message": f"{label} of {ticker} @ ${price:.2f} for ${total_value:,.2f}{suffix}",
    }


@router.post("/close-all")
def close_all(portfolio_id: str = Depends(validate_portfolio_id)):
    """Emergency close all positions at market price."""
    with portfolio_lock(portfolio_id):  # audit 1.16: atomic load→save
        state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)

        if state.positions.empty:
            raise HTTPException(status_code=400, detail="No positions to close")

        transactions = []
        closed_positions = []

        for _, pos in state.positions.iterrows():
            ticker = pos["ticker"]
            shares = int(pos["shares"])
            price = float(pos["current_price"])
            total_value = shares * price

            transaction = {
                "transaction_id": uuid.uuid4().hex[:12],  # audit 2.3
                "date": date.today().isoformat(),
                "ticker": ticker,
                "action": "SELL",
                "shares": shares,
                "price": round(price, 2),
                "total_value": round(total_value, 2),
                "stop_loss": 0.0,
                "take_profit": 0.0,
                "reason": "EMERGENCY_CLOSE",
                "factor_scores": "{}",
                "regime_at_entry": "",
            }
            transactions.append(transaction)

            closed_positions.append({
                "transaction_id": transaction["transaction_id"],
                "ticker": ticker,
                "shares": shares,
                "price": round(price, 2),
                "total_value": round(total_value, 2),
                "unrealized_pnl": round(float(pos["unrealized_pnl"]), 2),
                "unrealized_pnl_pct": round(float(pos["unrealized_pnl_pct"]), 2),
            })

        state = save_transactions_batch(state, transactions)

        for pos_info in closed_positions:
            state = remove_position(state, pos_info["ticker"])

        save_positions(state)

    analyzer = PostMortemAnalyzer()
    for pos_info, tx in zip(closed_positions, transactions):
        try:
            buy_txns = state.transactions[
                (state.transactions["ticker"] == pos_info["ticker"]) &
                (state.transactions["action"] == "BUY")
            ]
            entry = post_mortem_entry_for_sale(
                state.transactions, pos_info["ticker"], tx["transaction_id"])
            if entry is not None:  # this sale's own round trip, not every buy ever
                pm = analyzer.analyze_trade(tx, entry[0], "UNKNOWN", avg_cost=entry[1])
                save_post_mortem(pm, portfolio_id=portfolio_id)
            elif not buy_txns.empty:
                try:  # weighted-average cost, not last-buy price (audit 11.5)
                    _sh = buy_txns["shares"].astype(float)
                    _avg = float((_sh * buy_txns["price"].astype(float)).sum() / _sh.sum()) if _sh.sum() > 0 else None
                except Exception as avg_exc:
                    _log.warning("close-all %s %s: average cost unavailable for the "
                                 "post-mortem: %s", portfolio_id, pos_info["ticker"], avg_exc)
                    _avg = None
                pm = analyzer.analyze_trade(tx, buy_txns.iloc[-1].to_dict(), "UNKNOWN", avg_cost=_avg)
                save_post_mortem(pm, portfolio_id=portfolio_id)
        except Exception as e:
            _log.warning("close-all %s %s: post-mortem not generated: %s",
                         portfolio_id, pos_info["ticker"], e)

    total_value = sum(p["total_value"] for p in closed_positions)
    total_pnl = sum(p["unrealized_pnl"] for p in closed_positions)

    return {
        "closed": len(closed_positions),
        "positions": closed_positions,
        "total_value": round(total_value, 2),
        "total_pnl": round(total_pnl, 2),
        "message": f"Emergency close: sold {len(closed_positions)} positions for ${total_value:,.2f}"
    }


@router.get("/quote/{ticker}")
def get_quote(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    """Get live price + portfolio risk defaults for a ticker."""
    from price_layer import company_info, fetch_prices_batch
    from hosted_runtime import tracked_thread as Thread

    prices, failures, prev_closes, _ = fetch_prices_batch([ticker])
    if ticker in failures or ticker not in prices:
        raise HTTPException(status_code=404, detail=f"Could not fetch price for {ticker}")

    price = prices[ticker]
    prev_close = prev_closes.get(ticker)

    info_result = {}
    def fetch_info():
        try:
            data = company_info(ticker)
            info_result["name"] = data.get("shortName", data.get("longName", ticker))
            info_result["sector"] = data.get("sector", "")
        except Exception:
            pass

    t = Thread(target=fetch_info)
    t.start()
    t.join(timeout=5)

    config = load_config(portfolio_id)
    risk_pct = config.get("risk_per_trade_pct", 8.0)
    stop_pct = config.get("default_stop_loss_pct", 7.0)
    take_pct = config.get("default_take_profit_pct", 20.0)

    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    cash = state.cash
    suggested = math.floor(cash * risk_pct / 100 / price) if price > 0 else 0

    return {
        "ticker": ticker.upper(),
        "price": round(price, 2),
        "quoted_at": datetime.now().astimezone().isoformat(),
        "name": info_result.get("name", ticker),
        "sector": info_result.get("sector", ""),
        "prev_close": round(prev_close, 2) if prev_close else None,
        "available_cash": round(cash, 2),
        "risk_per_trade_pct": risk_pct,
        "default_stop_loss_pct": stop_pct,
        "default_take_profit_pct": take_pct,
        "suggested_shares": suggested,
    }


@router.post("/buy")
def buy_position(body: BuyRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    """Manually buy a position at market price."""
    from price_layer import fetch_prices_batch

    if body.shares <= 0:
        raise HTTPException(status_code=400, detail="Shares must be positive")

    prices, failures, _, _ = fetch_prices_batch([body.ticker])
    if body.ticker in failures or body.ticker not in prices:
        raise HTTPException(status_code=404, detail=f"Could not fetch price for {body.ticker}")

    price = prices[body.ticker]
    total_cost = body.shares * price
    config = load_config(portfolio_id)
    stop_pct = body.stop_loss_pct if body.stop_loss_pct is not None else config.get("default_stop_loss_pct", 7.0)
    take_pct = body.take_profit_pct if body.take_profit_pct is not None else config.get("default_take_profit_pct", 20.0)
    stop_loss = round(price * (1 - stop_pct / 100), 2)
    take_profit = round(price * (1 + take_pct / 100), 2)

    # Heat and market cap for the BUY row, fetched before the lock with a short
    # deadline: a blank is recorded rather than making the buy wait.
    facts = fetch_buy_facts([body.ticker], deadline_s=_ENTRY_LOOKUP_DEADLINE_S)

    # Audit 1.16: cash check + write under one lock, so a concurrent trade can't
    # invalidate the cash check between load and save.
    with portfolio_lock(portfolio_id):
        state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
        if total_cost > state.cash + 0.01:
            raise HTTPException(status_code=400, detail=f"Insufficient cash: need ${total_cost:,.2f}, have ${state.cash:,.2f}")

        transaction = {
            "transaction_id": uuid.uuid4().hex[:12],  # audit 2.3
            "date": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "ticker": body.ticker,
            "action": "BUY",
            "shares": body.shares,
            "price": round(price, 2),
            "total_value": round(total_cost, 2),
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "reason": "MANUAL",
            "factor_scores": "{}",
            "regime_at_entry": "",
            **entry_columns(body.ticker, facts),
        }

        state = save_transactions_batch(state, [transaction])
        state = update_position(state, body.ticker, body.shares, price, stop_loss, take_profit)
        save_positions(state)

    return {
        "transaction_id": transaction["transaction_id"],
        "ticker": body.ticker,
        "shares": body.shares,
        "price": round(price, 2),
        "total_value": round(total_cost, 2),
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "remaining_cash": round(state.cash, 2),
        "message": f"Bought {body.shares} shares of {body.ticker} @ ${price:.2f} for ${total_cost:,.2f}",
    }
