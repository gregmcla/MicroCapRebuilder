#!/usr/bin/env python3
"""Today's P&L: the change from the previous official close, share by share.

A share owned at the previous close is measured from that close. A share bought after
it, in the session or off-session (after hours, overnight, a weekend), is measured from
its fill: on 2026-11-09 MAX's ten Saturday buys were measured from Friday's close, which
put ADP 2,727 short and turned ROKU's zero round trip into a 1,166 loss.

The Today headline is each held position's move for the session. A position sold
since the previous close leaves that sum, which would take its loss or gain out of the
number, so this adds it back: sale price against the prior close for shares owned at
that close, and against the fill for shares bought after it.

The whole move to the sale counts here, including any part after the close.
"""

import logging
import math
from datetime import date, datetime, time, timedelta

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


_CLOSE = time(16, 0)
_EARLY_CLOSE = time(13, 0)
# The ingest withholds a session's bar until 17:00 ET, so only an ingest after that can
# show that a weekday has no bar.
_FINAL_BAR_AT = time(17, 0)
_SESSION_LOOKBACK_DAYS = 10
_LONG_AGO = datetime(1970, 1, 1)
# Store-confirmed previous sessions. A weekday fallback is never kept, so the next call
# looks again once the store has caught up.
_session_cache: dict = {}


def _thanksgiving(year: int) -> date:
    first = date(year, 11, 1)
    return first + timedelta(days=(3 - first.weekday()) % 7 + 21)


def close_time(day: date) -> time:
    """When ``day``'s regular session ends: 13:00 on NYSE's standing early closes (the day
    after Thanksgiving, and December 24 and July 3 when they fall Monday to Thursday),
    else 16:00."""
    if day == _thanksgiving(day.year) + timedelta(days=1):
        return _EARLY_CLOSE
    if (day.month, day.day) in ((12, 24), (7, 3)) and day.weekday() < 4:
        return _EARLY_CLOSE
    return _CLOSE


def _previous_weekday(session_date: date) -> date:
    day = session_date - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _stored_previous_session(session_date: date, tickers, weekday: date):
    """The newest session before ``session_date`` the bar store can vouch for, or None."""
    if not tickers:
        return None
    try:
        bars = market_store.read_bars(
            tickers=sorted(tickers), start=session_date - timedelta(days=_SESSION_LOOKBACK_DAYS),
            end=session_date - timedelta(days=1), columns=["ticker", "date", "ingested_at"],
        )
    except Exception as exc:
        logger.warning("previous session not read from the bar store: %s", exc)
        return None
    if bars is None or bars.empty:
        return None
    newest = max(pd.to_datetime(bars["date"]).dt.date)
    if newest >= weekday:
        return newest
    # No bar on the weekday before the session: a holiday if an ingest ran after that
    # weekday's final bar was due and still stored none, else the store is behind.
    if "ingested_at" not in bars.columns:
        return None
    ingested = pd.to_datetime(bars["ingested_at"], errors="coerce").max()
    if pd.notna(ingested) and ingested.to_pydatetime().replace(tzinfo=None) >= datetime.combine(weekday, _FINAL_BAR_AT):
        return newest
    return None


def previous_close_at(session_date: date, tickers=()) -> datetime:
    """When the session before ``session_date`` closed, naive Eastern like the ledger.

    The session is the newest bar date the bar store holds before ``session_date`` for
    ``tickers``, so a holiday is skipped (on Friday 2026-11-27 the previous close is
    Wednesday's, not Thanksgiving's). When the store has no bars for them, or is a session
    behind (no ingest since that weekday's bar was due), it is the previous weekday. The
    time is that day's close: 13:00 on an early close, else 16:00."""
    if session_date in _session_cache:
        day = _session_cache[session_date]
    else:
        weekday = _previous_weekday(session_date)
        stored = _stored_previous_session(session_date, tickers, weekday)
        if stored is not None:
            _session_cache[session_date] = stored
        day = stored or weekday
    return datetime.combine(day, close_time(day))


def fill_time(value) -> datetime:
    """When a ledger row happened. A date-only row (Close Every Position, ``mcr correct``)
    counts as inside that day's session; an unreadable one as long ago."""
    text = str(value).strip()
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return _LONG_AGO
    if len(text) <= 10:
        return datetime.combine(stamp.date(), time(12, 0))
    return stamp.replace(tzinfo=None)


def _ledger_rows(transactions: pd.DataFrame) -> pd.DataFrame:
    frame = transactions[transactions["action"].isin(_BUYS | _SELLS)].copy()
    frame["shares"] = pd.to_numeric(frame["shares"], errors="coerce")
    frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
    # What changed hands per share is the cash amount over the shares: the price column is
    # rounded (PHR 12.97 against 129,490.50 for 9,980, 2026-11-09).
    if "total_value" in frame.columns:
        paid = pd.to_numeric(frame["total_value"], errors="coerce") / frame["shares"]
        frame["price"] = paid.where((paid > 0) & (frame["shares"] > 0), frame["price"])
    frame = frame.dropna(subset=["shares", "price"])
    frame["fill_at"] = [fill_time(v) for v in frame["date"]]
    return frame


def _replay_since(rows: pd.DataFrame, cutoff: datetime, on_sale=None):
    """Replay one ticker's rows in ledger order, which is the order things happened (a sort
    by the date text puts date-only rows ahead of that day's timestamped ones).

    Returns (shares still held from before the cutoff, [[shares, fill, when]] bought after
    it and still held). A sale after the cutoff takes old shares first, then the earliest
    new ones; ``on_sale(price, old_shares, [(shares, fill)])`` sees each such sale."""
    before = rows[rows["fill_at"] <= cutoff]
    held = float(before.loc[before["action"].isin(_BUYS), "shares"].sum()
                 - before.loc[before["action"].isin(_SELLS), "shares"].sum())
    bought = []
    for row in rows[rows["fill_at"] > cutoff].itertuples():
        if row.action in _BUYS:
            bought.append([float(row.shares), float(row.price), row.fill_at])
            continue
        left = float(row.shares)
        old = min(left, max(held, 0.0))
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
        if on_sale is not None:
            # Shares the ledger can't place were owned before it began.
            on_sale(float(row.price), old + left, new)
    return max(held, 0.0), bought


def _sold_lots(transactions: pd.DataFrame, session_date: date):
    """Per sale since the previous close: (ticker, price, shares owned at that close,
    [(shares, fill) bought after it])."""
    frame = _ledger_rows(transactions)
    cutoff = previous_close_at(session_date, set(frame["ticker"].astype(str)))
    sold = frame[(frame["fill_at"] > cutoff) & frame["action"].isin(_SELLS)]
    lots = []
    for ticker in sold["ticker"].unique():
        _replay_since(frame[frame["ticker"] == ticker], cutoff,
                      lambda price, old, new, t=ticker: lots.append((t, price, old, new)))
    return lots


def held_lots(transactions: pd.DataFrame, session_date: date) -> dict:
    """{ticker: (shares held since before the previous close, [[shares, fill, when]] bought
    after it and still held)}, for every ticker the ledger has bought."""
    if transactions is None or transactions.empty or "action" not in transactions.columns:
        return {}
    frame = _ledger_rows(transactions)
    cutoff = previous_close_at(session_date, set(frame["ticker"].astype(str)))
    return {ticker: _replay_since(frame[frame["ticker"] == ticker], cutoff)
            for ticker in frame.loc[frame["action"].isin(_BUYS), "ticker"].unique()}


def held_session_change(current, prev_close, today_close, shares, lots, session_date: date):
    """``(regular, regular_pct, extended, extended_pct)`` for a held position, or None.

    ``lots`` is ``held_lots``' entry for the ticker. Shares from before the previous close
    move from it; shares bought after it move from their fill. The regular part runs to
    today's close and the extended part from there, except that a share bought after
    today's close has only an extended part. None when shares owned at the previous close
    have no prior close to measure from (never write the day change then)."""
    old_ledger, bought = lots
    new, room = [], float(shares)
    for count, fill, when in reversed(bought):  # the newest lots are the ones still held
        take = min(float(count), room)
        if take > 0:
            new.append((take, float(fill), when))
            room -= take
    old = room  # shares the ledger can't place after the cutoff were held before it
    if old > 0 and not (prev_close and prev_close > 0):
        return None
    ref = today_close if today_close and today_close > 0 else current
    closed_at = datetime.combine(session_date, close_time(session_date))
    reg = old * (ref - prev_close) if old > 0 else 0.0
    reg_base = old * prev_close if old > 0 else 0.0
    ext, ext_base = old * (current - ref), old * ref
    for count, fill, when in new:
        if when > closed_at:
            ext += count * (current - fill)
            ext_base += count * fill
        else:
            reg += count * (ref - fill)
            reg_base += count * fill
            ext += count * (current - ref)
            ext_base += count * ref
    return (
        reg,
        (reg / reg_base) * 100 if reg_base > 0 else 0.0,
        ext,
        (ext / ext_base) * 100 if ext_base > 0 else 0.0,
    )


def sold_today_pnl(transactions: pd.DataFrame, session_date: date, closes=None) -> float:
    """P&L on shares sold since the close before session_date. A failure here must never
    break the page."""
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
