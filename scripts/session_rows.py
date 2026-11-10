#!/usr/bin/env python3
"""A session's saved row is that session's official close.

``daily_snapshots.csv`` holds one row per trading session. Until the session's official
closes are in the bar store, the row is whatever the latest Update wrote, at live marks.
Once they are (the 17:00 ET ingest), the row is restated from the ledger and the store:

- the book is the ledger as it stood at the session's close (an after-hours or overnight
  fill belongs to the next session's row), and every holding is valued at the stored
  ``close`` for that date, never an after-hours price or Yahoo's provisional 16:15 close;
- ``day_pnl`` is the change in equity from the previous row, less money deposited or
  withdrawn in between, and ``day_pnl_pct`` is that over the previous row's equity;
- ``regular_session_pnl`` is the change in equity between the previous session's official
  close and this one, less deposits. It is the rule in ``session_pnl``: shares owned at
  the previous close move from that close, shares bought after it from their fill, and
  shares sold to the sale price.

A row is never restated on a guess. It is left as saved, with the reason, when a holding
has no stored close for that date, when a holding split after the desk first bought it
(the store's closes are then split-adjusted and the ledger's shares are not), or when a
fill sits far from that day's stored close (an unrecorded corporate action). There is no
row for a weekend or a market holiday (a weekday on which no ticker in the store has a
bar); a weekday the store only partly covers is reported, not removed. The Update writes
no weekend row; holidays aren't modeled live, so a holiday row goes at the next true-up.
``benchmark_value`` is left as saved.

Where it runs: the row writer (``portfolio_state.save_snapshot``) writes the official row
whenever the store already has the session; the ingest's true-up restates the last
``TRUE_UP_SESSIONS`` sessions after every ingest (a later ingest can repair a close); and
``scripts/restate_snapshots.py`` restates a desk's whole history on request.

2026-11-09: the 16:15 Update's after-hours trades and provisional closes stayed in the
rows, so day P&L was wrong on most days since 2026-10-26 (MAX 2026-11-03 −24,879.49).
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd

import market_store
from session_pnl import close_time, fill_time

logger = logging.getLogger(__name__)

_BUYS = {"BUY", "ADD"}
_SELLS = {"SELL", "TRIM"}
_DEPOSITS = {"DEPOSIT"}
_WITHDRAWALS = {"WITHDRAW"}
_SHARE_EPSILON = 1e-6
_CENT = 0.005
# A date is a session when the store holds bars for at least half as many tickers as on a
# typical full day in the window: one early bar for tomorrow is not a session.
_SESSION_SHARE = 0.5
_CALENDAR_PAD_DAYS = 20
_HOLIDAY_SHARE = 0.05  # Labor Day 2026: 72 foreign and OTC listings of about 6,400 had a bar
# A fill this far from that day's stored close means the close is not on the ledger's
# share basis (a split or other corporate action the ledger never recorded).
_FILL_RATIO_LIMITS = (0.7, 1.4)  # a 3-for-2 split is 1.5; MNST 2026-07 was 95.42 against 48.62
TRUE_UP_SESSIONS = 5
_MONEY_COLUMNS = ("cash", "positions_value", "total_equity", "day_pnl", "regular_session_pnl")


def _calendar(start: date, end: date):
    """(sessions, holidays) between ``start`` and ``end``, read from the store.

    A holiday is a weekday before the newest session on which (almost) no ticker has a
    bar: a missed ingest leaves a hole that later ingests' multi-day downloads fill, a
    closed market leaves the day empty for everyone."""
    bars = market_store.read_bars(start=start - timedelta(days=_CALENDAR_PAD_DAYS), end=end,
                                  columns=["ticker", "date"])
    if bars.empty:
        return [], set()
    counts = {pd.Timestamp(d).date(): n for d, n in bars.groupby("date")["ticker"].nunique().items()}
    typical = float(pd.Series(list(counts.values())).quantile(0.9))
    sessions = sorted(d for d, n in counts.items() if n >= _SESSION_SHARE * typical and d >= start)
    holidays = set()
    if sessions:
        day = start
        while day < sessions[-1]:
            if day.weekday() < 5 and counts.get(day, 0) < _HOLIDAY_SHARE * typical:
                holidays.add(day)
            day += timedelta(days=1)
    return sessions, holidays


def session_calendar(start: date, end: date) -> list:
    """Trading sessions between ``start`` and ``end`` (inclusive), read from the store."""
    return _calendar(start, end)[0]


def _ledger(transactions: pd.DataFrame) -> pd.DataFrame:
    """The ledger in file order, which is the order things happened."""
    if transactions is None or transactions.empty or "action" not in transactions.columns:
        return pd.DataFrame(columns=["ticker", "action", "shares", "total_value", "price", "fill_at"])
    frame = transactions[["ticker", "action", "shares", "total_value", "price", "date"]].copy()
    frame["ticker"] = frame["ticker"].astype(str)
    frame["action"] = frame["action"].astype(str).str.upper()
    for column in ("shares", "total_value", "price"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
    frame["fill_at"] = [fill_time(v) for v in frame["date"]]
    return frame.drop(columns=["date"]).reset_index(drop=True)


def _cutoff(day: date) -> datetime:
    return datetime.combine(day, close_time(day))


def _book_at(ledger: pd.DataFrame, cutoff: datetime, starting_capital: float):
    """(cash, {ticker: shares}) from every ledger row filled by ``cutoff``."""
    rows = ledger[ledger["fill_at"] <= cutoff]
    action, value = rows["action"], rows["total_value"]
    cash = (starting_capital - value[action.isin(_BUYS)].sum() + value[action.isin(_SELLS)].sum()
            + value[action.isin(_DEPOSITS)].sum() - value[action.isin(_WITHDRAWALS)].sum())
    trades = rows[action.isin(_BUYS | _SELLS)]
    signed = trades["shares"].where(trades["action"].isin(_BUYS), -trades["shares"])
    held = signed.groupby(trades["ticker"]).sum()
    return float(cash), {t: float(n) for t, n in held.items() if n > _SHARE_EPSILON}


def _net_deposits(ledger: pd.DataFrame, after: Optional[datetime], through: datetime) -> float:
    when = ledger["fill_at"]
    rows = ledger[(when <= through) & ((when > after) if after is not None else True)]
    value = rows["total_value"]
    return float(value[rows["action"].isin(_DEPOSITS)].sum() - value[rows["action"].isin(_WITHDRAWALS)].sum())


@dataclass
class Prices:
    """Stored closes and the reasons a ticker's closes can't be used, for one desk."""
    closes: dict = field(default_factory=dict)          # (ticker, date) -> close
    not_comparable: dict = field(default_factory=dict)  # ticker -> reason

    @classmethod
    def load(cls, ledger: pd.DataFrame, start: date, end: date) -> "Prices":
        tickers = sorted(set(ledger.loc[ledger["action"].isin(_BUYS | _SELLS), "ticker"]))
        prices = cls()
        if not tickers:
            return prices
        bars = market_store.read_bars(tickers=tickers, start=start - timedelta(days=_CALENDAR_PAD_DAYS),
                                      end=end, columns=["ticker", "date", "close", "split_factor"])
        for ticker, day, close in zip(bars["ticker"], bars["date"], bars["close"]):
            close = float(close)
            if math.isfinite(close) and close > 0:
                prices.closes[(str(ticker), pd.Timestamp(day).date())] = close
        prices._flag_splits(ledger, tickers)
        prices._flag_far_fills(ledger)
        return prices

    def _flag_splits(self, ledger: pd.DataFrame, tickers: list) -> None:
        since = ledger["fill_at"].min().date()
        splits = market_store.read_bars(tickers=tickers, start=since, columns=["ticker", "date", "split_factor"])
        splits = splits[pd.to_numeric(splits["split_factor"], errors="coerce").fillna(1.0) != 1.0]
        if splits.empty:
            return
        buys = ledger[ledger["action"].isin(_BUYS)]
        first_buy = {t: g["fill_at"].min().date() for t, g in buys.groupby("ticker")}
        for ticker, day, factor in zip(splits["ticker"], splits["date"], splits["split_factor"]):
            day = pd.Timestamp(day).date()
            ticker = str(ticker)
            if ticker in first_buy and day > first_buy[ticker] and ticker not in self.not_comparable:
                self.not_comparable[ticker] = (
                    f"{ticker} split on {day} (factor {float(factor):g}) after the desk first bought it; "
                    "the stored closes are split-adjusted and the ledger's shares are not")

    def _flag_far_fills(self, ledger: pd.DataFrame) -> None:
        low, high = _FILL_RATIO_LIMITS
        for row in ledger[ledger["action"].isin(_BUYS | _SELLS)].itertuples():
            close = self.closes.get((row.ticker, row.fill_at.date()))
            fill = row.total_value / row.shares if row.shares > 0 and row.total_value > 0 else row.price
            if close and fill > 0 and not low <= fill / close <= high and row.ticker not in self.not_comparable:
                self.not_comparable[row.ticker] = (
                    f"{row.ticker} filled at {fill:.4f} on {row.fill_at.date()} against a stored close of "
                    f"{close:.4f}; the stored closes may not be on the ledger's share basis")


def _official_equity(ledger, starting_capital: float, day: date, prices: Prices):
    """(cash, positions_value, None) at ``day``'s official close, or (None, None, reason)."""
    cash, held = _book_at(ledger, _cutoff(day), starting_capital)
    missing = sorted(t for t in held if (t, day) not in prices.closes)
    if missing:
        return None, None, f"no stored close on {day} for {', '.join(missing)}"
    odd = [prices.not_comparable[t] for t in sorted(held) if t in prices.not_comparable]
    if odd:
        return None, None, odd[0]
    value = sum(shares * prices.closes[(t, day)] for t, shares in held.items())
    return cash, value, None


@dataclass
class RowResult:
    date: str
    status: str  # unchanged | changed | refused | removed | pending
    reason: str = ""
    saved: dict = field(default_factory=dict)
    new: dict = field(default_factory=dict)


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _differs(old, new) -> bool:
    old, new = _number(old), _number(new)
    if old is None or new is None:
        return (old is None) != (new is None)
    return abs(old - new) >= _CENT


def restate(snapshots: pd.DataFrame, transactions: pd.DataFrame, starting_capital: float,
            since: Optional[date] = None, prices: Optional[Prices] = None,
            calendar: Optional[list] = None, holidays: Optional[set] = None,
            drop_non_sessions: bool = True):
    """Recompute saved rows from the ledger and the store. Pure: writes nothing.

    Returns (new snapshots frame, [RowResult]). Rows dated before ``since`` are left as
    saved and not reported. Refused and pending rows keep their saved values; a weekend
    or holiday row is dropped when ``drop_non_sessions``."""
    out = snapshots.copy().reset_index(drop=True)
    if "regular_session_pnl" not in out.columns:
        out["regular_session_pnl"] = float("nan")
    if out.empty:
        return out, []
    days = [pd.Timestamp(str(d)[:10]).date() for d in out["date"]]
    ledger = _ledger(transactions)
    first, last = (since or min(days)), max(days)
    if calendar is None:
        calendar, holidays = _calendar(first - timedelta(days=_CALENDAR_PAD_DAYS), last)
    holidays = holidays or set()
    if prices is None:
        prices = Prices.load(ledger, first - timedelta(days=_CALENDAR_PAD_DAYS), last)
    sessions = set(calendar)
    newest = max(calendar) if calendar else None
    results, keep = [], []
    prev_day, prev_equity = None, None
    for i, day in enumerate(days):
        row = out.loc[i]
        saved = {c: _number(row.get(c)) for c in (*_MONEY_COLUMNS, "day_pnl_pct")}
        report = since is None or day >= since
        if day.weekday() >= 5 or day in holidays:
            # No session, so never a previous row either.
            drop = drop_non_sessions and report
            if drop:
                why = "weekend" if day.weekday() >= 5 else "market holiday: almost no ticker in the store has a bar that day"
                results.append(RowResult(str(day), "removed", f"not a trading session ({why})", saved))
            keep.append(not drop)
            continue
        keep.append(True)
        status, reason, new = None, "", {}
        if not report:
            status = "skip"
        elif newest is None or day > newest:
            status, reason = "pending", "the session's official closes are not in the store yet"
        elif day < calendar[0]:
            status, reason = "refused", "before the bar store's coverage"
        elif day not in sessions:
            status, reason = "refused", "the store has no session on this weekday (a holiday, or an ingest that never ran)"
        else:
            cash, value, why = _official_equity(ledger, starting_capital, day, prices)
            if why:
                status, reason = "refused", why
            else:
                equity = round(cash + value, 2)
                cash, value = round(cash, 2), round(value, 2)
                if prev_equity is None:
                    day_pnl, pct = 0.0, 0.0
                else:
                    moved = _net_deposits(ledger, _cutoff(prev_day), _cutoff(day))
                    day_pnl = round(equity - prev_equity - moved, 2)
                    pct = round(day_pnl / prev_equity * 100, 2) if prev_equity > 0 else 0.0
                session_pnl, note = _regular_session_pnl(ledger, starting_capital, day, equity, calendar, prices)
                new = {"cash": cash, "positions_value": value, "total_equity": equity,
                       "day_pnl": day_pnl, "day_pnl_pct": pct, "regular_session_pnl": session_pnl}
                changed = any(_differs(saved[c], new[c]) for c in new)
                status, reason = ("changed" if changed else "unchanged"), note
                for column, cell in new.items():
                    out.at[i, column] = float("nan") if cell is None else cell
        if status in {"refused", "pending"} and prev_equity is not None and saved["total_equity"]:
            # Its own figures stay as saved, but its day P&L is measured from the previous
            # row as it now stands, so day P&L still adds up to the change in equity.
            moved = _net_deposits(ledger, _cutoff(prev_day), _cutoff(day))
            day_pnl = round(saved["total_equity"] - prev_equity - moved, 2)
            if _differs(saved["day_pnl"], day_pnl):
                pct = round(day_pnl / prev_equity * 100, 2) if prev_equity > 0 else 0.0
                new = {"day_pnl": day_pnl, "day_pnl_pct": pct}
                out.at[i, "day_pnl"], out.at[i, "day_pnl_pct"] = day_pnl, pct
        if status != "skip":
            results.append(RowResult(str(day), status, reason, saved, new))
        prev_day = day
        prev_equity = _number(out.loc[i, "total_equity"])
    return out[keep].reset_index(drop=True), results


def _regular_session_pnl(ledger, starting_capital, day, equity, calendar, prices):
    earlier = [d for d in calendar if d < day]
    if not earlier:
        return None, "regular-session P&L left blank: no earlier session in the store"
    previous = earlier[-1]
    cash, value, why = _official_equity(ledger, starting_capital, previous, prices)
    if why:
        return None, f"regular-session P&L left blank: {why}"
    moved = _net_deposits(ledger, _cutoff(previous), _cutoff(day))
    return round(equity - round(cash + value, 2) - moved, 2), ""


def official_row(snapshots: pd.DataFrame, transactions: pd.DataFrame, starting_capital: float,
                 day: date) -> Optional[dict]:
    """``day``'s row at official closes, or None when the store can't vouch for it yet.

    ``snapshots`` is the file without ``day``'s row; day P&L is measured from its last session row."""
    dates = snapshots["date"].astype(str).str[:10] if not snapshots.empty else pd.Series(dtype=str)
    weekday = pd.to_datetime(dates).dt.weekday < 5 if not dates.empty else dates.astype(bool)
    earlier = snapshots[(dates < day.isoformat()) & weekday] if not snapshots.empty else snapshots
    frame = pd.concat([earlier.tail(5), pd.DataFrame([{"date": day.isoformat()}])], ignore_index=True)
    _out, results = restate(frame, transactions, starting_capital, since=day)
    result = next((r for r in results if r.date == day.isoformat()), None)
    if result is None or result.status not in {"changed", "unchanged"}:
        if result is not None and result.status == "refused":
            logger.warning("%s row left at live marks: %s", day, result.reason)
        return None
    return result.new


def _read_book(portfolio_id: str):
    from data_files import get_daily_snapshots_file, get_transactions_file, load_config
    path = get_daily_snapshots_file(portfolio_id)
    snapshots = pd.read_csv(path) if path.exists() else pd.DataFrame()
    ledger_path = get_transactions_file(portfolio_id)
    transactions = pd.read_csv(ledger_path) if ledger_path.exists() else pd.DataFrame()
    starting = float(load_config(portfolio_id).get("starting_capital", 0) or 0)
    return path, snapshots, transactions, starting


def _write_atomic(frame: pd.DataFrame, path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        frame.to_csv(tmp, index=False)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def true_up(portfolio_id: str, sessions: int = TRUE_UP_SESSIONS) -> list:
    """Restate the desk's rows for the last ``sessions`` stored sessions, under the desk
    lock. Idempotent: writes only when a figure changes. Returns the changed rows."""
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        path, snapshots, transactions, starting = _read_book(portfolio_id)
        if snapshots.empty or "date" not in snapshots.columns:
            return []
        last = pd.Timestamp(str(snapshots["date"].iloc[-1])[:10]).date()
        calendar, holidays = _calendar(last - timedelta(days=sessions * 2 + 10), last)
        if not calendar:
            return []
        since = calendar[-sessions] if len(calendar) >= sessions else calendar[0]
        new, results = restate(snapshots, transactions, starting, since=since,
                               calendar=calendar, holidays=holidays)
        for result in results:
            if result.status in {"refused", "removed"}:
                logger.warning("%s %s row %s: %s", portfolio_id, result.date,
                               "left as saved" if result.status == "refused" else "removed", result.reason)
        changed = [r for r in results if r.status in {"changed", "removed"} or (r.status in {"refused", "pending"} and r.new)]
        if changed:
            _write_atomic(new[snapshots.columns.union(new.columns, sort=False)], path)
        return changed


def true_up_fleet() -> dict:
    """True up every desk in rotation after the ingest. A desk's failure never stops the
    others or the ingest."""
    from portfolio_registry import list_portfolios
    summary = {}
    for desk in list_portfolios(active_only=True):
        try:
            summary[desk.id] = [r.date for r in true_up(desk.id)]
        except Exception as exc:
            logger.exception("session rows for %s not trued up: %s", desk.id, exc)
            summary[desk.id] = "error"
    return summary
