#!/usr/bin/env python3
"""Today's P&L on shares sold today.

The Today headline is each held position's move for the session. A position sold
today leaves that sum, which would take its loss or gain out of the number for the
rest of the day, so this adds it back: sale price against the prior close for shares
owned at that close, and against the fill for shares bought today.

The whole move to the fill counts here, including any part after the close.
"""

import logging
import math
from datetime import date, timedelta

import pandas as pd

import market_store

logger = logging.getLogger(__name__)

_BUYS = {"BUY", "ADD"}
_SELLS = {"SELL", "TRIM"}
# Long enough for a weekend plus a holiday, short enough to refuse a stranded bar.
_CLOSE_LOOKBACK_DAYS = 5
# Prior closes don't change once the session has started. Misses are never kept.
_close_cache: dict = {}


def prior_closes(tickers, session_date: date) -> dict:
    """Last stored close before session_date, per ticker, for those that have one."""
    found = {t: _close_cache[(t, session_date)] for t in tickers if (t, session_date) in _close_cache}
    missing = [t for t in tickers if t not in found]
    if not missing:
        return found
    bars = market_store.read_bars(
        tickers=missing, start=session_date - timedelta(days=_CLOSE_LOOKBACK_DAYS),
        end=session_date - timedelta(days=1), columns=["ticker", "date", "adj_close"],
    )
    if bars.empty:
        return found
    latest = bars.assign(date=pd.to_datetime(bars["date"])).sort_values("date").groupby("ticker").tail(1)
    for ticker, close in zip(latest["ticker"], latest["adj_close"]):
        close = float(close)
        if math.isfinite(close) and close > 0:
            _close_cache[(ticker, session_date)] = close
            found[ticker] = close
    return found


def _sold_lots(transactions: pd.DataFrame, session_date: date):
    """Per sale today: (ticker, price, shares owned at the prior close, [(shares, fill) bought today])."""
    day = session_date.isoformat()
    frame = transactions[transactions["action"].isin(_BUYS | _SELLS)].copy()
    frame["_day"] = frame["date"].astype(str).str[:10]
    frame["shares"] = pd.to_numeric(frame["shares"], errors="coerce")
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    frame = frame.dropna(subset=["shares", "price"])
    sold_today = frame[(frame["_day"] == day) & frame["action"].isin(_SELLS)]
    lots = []
    for ticker in sold_today["ticker"].unique():
        rows = frame[frame["ticker"] == ticker]
        earlier = rows[rows["_day"] < day]
        held = (earlier.loc[earlier["action"].isin(_BUYS), "shares"].sum()
                - earlier.loc[earlier["action"].isin(_SELLS), "shares"].sum())
        bought = []
        # Ledger order, which is the order things happened. Sorting by the date text would
        # put Close Every Position's date-only rows ahead of that day's timestamped buys.
        for row in rows[rows["_day"] == day].itertuples():
            if row.action in _BUYS:
                bought.append([float(row.shares), float(row.price)])
                continue
            left = float(row.shares)
            old = min(left, max(float(held), 0.0))
            held -= old
            left -= old
            new = []
            while left > 0 and bought:
                take = min(left, bought[0][0])
                new.append((take, bought[0][1]))
                bought[0][0] -= take
                left -= take
                if bought[0][0] <= 0:
                    bought.pop(0)
            # Shares the ledger can't place were owned before it began.
            lots.append((ticker, float(row.price), old + left, new))
    return lots


def sold_today_pnl(transactions: pd.DataFrame, session_date: date, closes=None) -> float:
    """P&L on shares sold on session_date. A failure here must never break the page."""
    closes = closes or prior_closes
    try:
        if transactions is None or transactions.empty or "action" not in transactions.columns:
            return 0.0
        lots = _sold_lots(transactions, session_date)
        needed = sorted({ticker for ticker, _price, old, _new in lots if old > 0})
        known = closes(needed, session_date) if needed else {}
        total = 0.0
        unpriced = set()
        for ticker, price, old, new in lots:
            total += sum(shares * (price - fill) for shares, fill in new)
            if old > 0:
                if ticker in known:
                    total += old * (price - known[ticker])
                else:
                    unpriced.add(ticker)
        if unpriced:
            logger.warning("Today leaves out shares sold with no prior close: %s", sorted(unpriced))
        return round(total, 2)
    except Exception as exc:
        logger.warning("Today could not include shares sold today: %s", exc)
        return 0.0


def session_total(positions, transactions, session_date: date, closes=None):
    """The regular session's P&L: each held position's move plus the shares sold today.

    None when the positions carry no session moves, so a caller never saves a guess."""
    has_rows = positions is not None and not positions.empty
    if has_rows and "regular_session_change" not in positions.columns:
        return None
    held = float(pd.to_numeric(positions["regular_session_change"], errors="coerce").fillna(0).sum()) if has_rows else 0.0
    return round(held + sold_today_pnl(transactions, session_date, closes), 2)
