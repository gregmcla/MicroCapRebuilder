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

Prices the store can't give directly:
- a split after the date: the store's close is split-adjusted only if the bar was
  fetched after Yahoo applied the split, which can be before the split's date (MNST's
  2026-08-11 split was already in bars fetched on 08-10). So the close is taken as stored
  or times the split factor, whichever the desk's nearest fill of that ticker confirms;
- a short gap before the desk sold the whole position: the last stored close is carried
  when the sale came within a few sessions at nearly that price.

A row is never restated on a guess. It is refused (left as saved, with the reason) when a
holding has no usable close, or when a fill sits far from that day's close (a corporate
action nothing recorded). A restated row next to a refused one is held back too when the
two would sit on bases further apart than a normal day, so the curve shows no swing that
never happened. A refused or held-back row's day P&L is measured from the previous row as
it now stands, so day P&L still adds up to the change in equity.

There is no row for a weekend or a market holiday (a weekday on which almost no ticker
in the store has a bar); a weekday the store only partly covers is refused, not removed.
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
import statistics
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
# A fill this far from that day's close means the close is not on the ledger's share basis
# (a split or other corporate action nothing recorded).
_FILL_RATIO_LIMITS = (0.7, 1.4)  # a 3-for-2 split is 1.5; MNST 2026-07 was 95.42 against 48.62
# Carry the last stored close over at most this many sessions, to a sale this close to it.
_CARRY_SESSIONS = 3
_CARRY_TOLERANCE = 0.03
# Splits Yahoo records that the bar store does not (the ingest stored the adjusted history
# before the split's date, so no bar carries the split). Source: yfinance 1.8.0
# Ticker("MNST").splits, checked 2026-11-10: 2.0 on 2026-08-11.
_SPLITS_NOT_IN_STORE = {"MNST": [(date(2026, 8, 11), 2.0)]}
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


def _fill_price(row) -> float:
    return row.total_value / row.shares if row.shares > 0 and row.total_value > 0 else row.price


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
    """A desk's usable closes: stored, split-corrected or carried, with the reason when not."""
    stored: dict = field(default_factory=dict)          # (ticker, date) -> stored close
    splits: dict = field(default_factory=dict)          # ticker -> [(date, factor)]
    fills: dict = field(default_factory=dict)           # ticker -> [(date, fill price)]
    exits: dict = field(default_factory=dict)           # ticker -> [(date, price)] sales to zero
    calendar: list = field(default_factory=list)
    not_comparable: dict = field(default_factory=dict)  # ticker -> reason

    @classmethod
    def load(cls, ledger: pd.DataFrame, start: date, end: date, calendar=()) -> "Prices":
        prices = cls(calendar=sorted(calendar))
        trades = ledger[ledger["action"].isin(_BUYS | _SELLS)]
        tickers = sorted(set(trades["ticker"]))
        if not tickers:
            return prices
        bars = market_store.read_bars(tickers=tickers, start=start - timedelta(days=_CALENDAR_PAD_DAYS),
                                      end=end, columns=["ticker", "date", "close"])
        for ticker, day, close in zip(bars["ticker"], bars["date"], bars["close"]):
            close = float(close)
            if math.isfinite(close) and close > 0:
                prices.stored[(str(ticker), pd.Timestamp(day).date())] = close
        since = trades["fill_at"].min().date()
        splits = market_store.read_bars(tickers=tickers, start=since, columns=["ticker", "date", "split_factor"])
        splits = splits[pd.to_numeric(splits["split_factor"], errors="coerce").fillna(1.0) != 1.0]
        for ticker, day, factor in zip(splits["ticker"], splits["date"], splits["split_factor"]):
            prices.splits.setdefault(str(ticker), []).append((pd.Timestamp(day).date(), float(factor)))
        for ticker, known in _SPLITS_NOT_IN_STORE.items():
            for day, factor in known:
                if ticker in tickers and day not in {d for d, _f in prices.splits.get(ticker, [])}:
                    prices.splits.setdefault(ticker, []).append((day, factor))
        held = {}
        for row in trades.itertuples():
            fill = _fill_price(row)
            prices.fills.setdefault(row.ticker, []).append((row.fill_at.date(), fill))
            sign = 1 if row.action in _BUYS else -1
            held[row.ticker] = held.get(row.ticker, 0.0) + sign * row.shares
            if sign < 0 and held[row.ticker] <= _SHARE_EPSILON:
                prices.exits.setdefault(row.ticker, []).append((row.fill_at.date(), fill))
        prices._flag_far_fills(trades)
        return prices

    def price(self, ticker: str, day: date):
        """(close on the ledger's share basis, note) or (None, reason)."""
        close, note = self.stored.get((ticker, day)), ""
        if close is None:
            carried = self._carry(ticker, day)
            if carried is None:
                return None, f"no stored close on {day} for {ticker}"
            close, note = carried
        later = [(d, f) for d, f in self.splits.get(ticker, []) if d > day]
        factor = math.prod(f for _d, f in later)
        if factor == 1.0:
            return close, note
        fill = self._nearest_fill(ticker, day)
        low, high = _FILL_RATIO_LIMITS
        fits = [c for c in (close, close * factor) if fill and low <= fill / c <= high]
        split_text = ", ".join(f"{f:g} on {d}" for d, f in later)
        if len(fits) != 1:
            return None, (f"{ticker} split after {day} ({split_text}) and the desk's fills don't show "
                          "whether the stored close is adjusted")
        if fits[0] != close:
            note = "; ".join(x for x in (note, f"{ticker} at the stored close × {factor:g} (split {split_text})") if x)
        return fits[0], note

    def _nearest_fill(self, ticker: str, day: date) -> Optional[float]:
        fills = self.fills.get(ticker, [])
        return min(fills, key=lambda f: abs((f[0] - day).days))[1] if fills else None

    def _carry(self, ticker: str, day: date):
        before = [d for t, d in self.stored if t == ticker and d < day]
        if not before:
            return None
        last = max(before)
        gap = [d for d in self.calendar if last < d <= day]
        if not gap or len(gap) > _CARRY_SESSIONS:
            return None
        close = self.stored[(ticker, last)]
        # The calendar may end before the sale (it stops at the last saved row): count weekdays.
        latest = pd.Timestamp(day) + pd.offsets.BDay(_CARRY_SESSIONS)
        for sold_on, price in self.exits.get(ticker, []):
            if day <= sold_on <= latest.date() and abs(price / close - 1) <= _CARRY_TOLERANCE:
                return close, f"{ticker} carried at its {last} close {close:.2f} (sold {sold_on} at {price:.2f})"
        return None

    def _flag_far_fills(self, trades: pd.DataFrame) -> None:
        low, high = _FILL_RATIO_LIMITS
        for row in trades.itertuples():
            if (row.ticker, row.fill_at.date()) not in self.stored or row.ticker in self.not_comparable:
                continue
            close, _note = self.price(row.ticker, row.fill_at.date())
            fill = _fill_price(row)
            if close and fill > 0 and not low <= fill / close <= high:
                self.not_comparable[row.ticker] = (
                    f"{row.ticker} filled at {fill:.4f} on {row.fill_at.date()} against a close of "
                    f"{close:.4f}; the stored closes may not be on the ledger's share basis")


def _official_book(ledger, starting_capital: float, day: date, prices: Prices):
    """(cash, {ticker: value}, notes, None) at ``day``'s official close, or (..., reason)."""
    cash, held = _book_at(ledger, _cutoff(day), starting_capital)
    values, notes, missing = {}, [], []
    for ticker in sorted(held):
        if ticker in prices.not_comparable:
            return cash, {}, [], prices.not_comparable[ticker]
        close, text = prices.price(ticker, day)
        if close is None:
            missing.append(text)
            continue
        values[ticker] = held[ticker] * close
        if text:
            notes.append(text)
    if missing:
        return cash, {}, [], "; ".join(missing)
    return cash, values, notes, None


def _official_equity(ledger, starting_capital: float, day: date, prices: Prices):
    cash, values, notes, why = _official_book(ledger, starting_capital, day, prices)
    return (None, None, why, []) if why else (cash, sum(values.values()), None, notes)


@dataclass
class RowResult:
    date: str
    status: str  # unchanged | changed | refused | held | removed | pending
    reason: str = ""
    saved: dict = field(default_factory=dict)
    new: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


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


def _restate_once(out, days, ledger, starting_capital, since, prices, calendar, holidays,
                  drop_non_sessions, hold):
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
        status, reason, new, notes = None, "", {}, []
        if not report:
            status = "skip"
        elif newest is None or day > newest:
            status, reason = "pending", "the session's official closes are not in the store yet"
        elif day < calendar[0]:
            status, reason = "refused", "before the bar store's coverage"
        elif day not in sessions:
            status, reason = "refused", "the store has no session on this weekday (a holiday, or an ingest that never ran)"
        else:
            cash, value, why, notes = _official_equity(ledger, starting_capital, day, prices)
            if why:
                status, reason = "refused", why
            elif day in hold:
                status, reason = "held", hold[day]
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
        if status in {"refused", "held", "pending"} and prev_equity is not None and saved["total_equity"]:
            # Its own figures stay as saved, but its day P&L is measured from the previous
            # row as it now stands, so day P&L still adds up to the change in equity.
            moved = _net_deposits(ledger, _cutoff(prev_day), _cutoff(day))
            day_pnl = round(saved["total_equity"] - prev_equity - moved, 2)
            if _differs(saved["day_pnl"], day_pnl):
                pct = round(day_pnl / prev_equity * 100, 2) if prev_equity > 0 else 0.0
                new = {"day_pnl": day_pnl, "day_pnl_pct": pct}
                out.at[i, "day_pnl"], out.at[i, "day_pnl_pct"] = day_pnl, pct
        if status != "skip":
            results.append(RowResult(str(day), status, reason, saved, new, notes))
        prev_day = day
        prev_equity = _number(out.loc[i, "total_equity"])
    return out[keep].reset_index(drop=True), results


def _normal_day(results) -> float:
    """The desk's median absolute session P&L across the rows it can restate."""
    moves = [abs(r.new["regular_session_pnl"]) for r in results
             if r.status in {"changed", "unchanged"} and r.new.get("regular_session_pnl") is not None]
    return statistics.median(moves) if moves else math.inf


def _hold_backs(results, normal: float, hold: dict) -> dict:
    """Restated rows that would sit next to a row kept on its saved basis, with the two bases
    further apart than a normal day. Holding one back moves the boundary, so the caller
    repeats until nothing new is held."""
    rows = [r for r in results if r.status != "removed"]
    extra = {}
    for i, r in enumerate(rows):
        if r.status not in {"refused", "held"}:
            continue
        for j in (i - 1, i + 1):
            if not 0 <= j < len(rows) or rows[j].status != "changed":
                continue
            other = rows[j]
            moved = (other.new.get("total_equity") or 0.0) - (other.saved.get("total_equity") or 0.0)
            day = pd.Timestamp(other.date).date()
            if abs(moved) > normal and day not in hold:
                extra[day] = (f"held back next to {r.date}, which keeps its saved figures: restating would "
                              f"move equity by {moved:+,.2f} against a normal day of {normal:,.2f}")
    return extra


def restate(snapshots: pd.DataFrame, transactions: pd.DataFrame, starting_capital: float,
            since: Optional[date] = None, prices: Optional[Prices] = None,
            calendar: Optional[list] = None, holidays: Optional[set] = None,
            drop_non_sessions: bool = True):
    """Recompute saved rows from the ledger and the store. Pure: writes nothing.

    Returns (new snapshots frame, [RowResult]). Rows dated before ``since`` are left as
    saved and not reported. Refused, held-back and pending rows keep their saved figures;
    a weekend or holiday row is dropped when ``drop_non_sessions``."""
    base = snapshots.copy().reset_index(drop=True)
    if "regular_session_pnl" not in base.columns:
        base["regular_session_pnl"] = float("nan")
    if base.empty:
        return base, []
    days = [pd.Timestamp(str(d)[:10]).date() for d in base["date"]]
    ledger = _ledger(transactions)
    first, last = (since or min(days)), max(days)
    if calendar is None:
        calendar, holidays = _calendar(first - timedelta(days=_CALENDAR_PAD_DAYS), last)
    holidays = holidays or set()
    if prices is None:
        prices = Prices.load(ledger, first - timedelta(days=_CALENDAR_PAD_DAYS), last, calendar)
    hold, normal = {}, None
    while True:
        out, results = _restate_once(base.copy(), days, ledger, starting_capital, since, prices,
                                     calendar, holidays, drop_non_sessions, hold)
        if normal is None:
            normal = _normal_day(results)
        extra = _hold_backs(results, normal, hold)
        if not extra:
            return out, results
        hold.update(extra)


def _regular_session_pnl(ledger, starting_capital, day, equity, calendar, prices):
    earlier = [d for d in calendar if d < day]
    if not earlier:
        return None, "regular-session P&L left blank: no earlier session in the store"
    previous = earlier[-1]
    cash, value, why, _notes = _official_equity(ledger, starting_capital, previous, prices)
    if why:
        return None, f"regular-session P&L left blank: {why}"
    moved = _net_deposits(ledger, _cutoff(previous), _cutoff(day))
    return round(equity - round(cash + value, 2) - moved, 2), ""


def drivers(transactions: pd.DataFrame, starting_capital: float, before: date, day: date,
            prices: Prices):
    """Each ticker's part of the equity change from ``before``'s close to ``day``'s at
    official closes, largest first, or (None, reason)."""
    ledger = _ledger(transactions)
    _c0, start, _n0, why0 = _official_book(ledger, starting_capital, before, prices)
    _c1, end, _n1, why1 = _official_book(ledger, starting_capital, day, prices)
    if why0 or why1:
        return None, why0 or why1
    window = ledger[(ledger["fill_at"] > _cutoff(before)) & (ledger["fill_at"] <= _cutoff(day))
                    & ledger["action"].isin(_BUYS | _SELLS)]
    flow = {}
    for row in window.itertuples():
        flow[row.ticker] = flow.get(row.ticker, 0.0) + (row.total_value if row.action in _SELLS else -row.total_value)
    parts = {t: end.get(t, 0.0) - start.get(t, 0.0) + flow.get(t, 0.0) for t in set(start) | set(end) | set(flow)}
    return sorted(parts.items(), key=lambda kv: -abs(kv[1])), None


def official_row(snapshots: pd.DataFrame, transactions: pd.DataFrame, starting_capital: float,
                 day: date) -> Optional[dict]:
    """``day``'s row at official closes, or None when the store can't vouch for it yet.

    ``snapshots`` is the file without ``day``'s row; day P&L is measured from its last session row."""
    dates = snapshots["date"].astype(str).str[:10] if not snapshots.empty else pd.Series(dtype=str)
    weekday = pd.to_datetime(dates).dt.day_of_week < 5 if not dates.empty else dates.astype(bool)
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


def writes(results) -> list:
    """The results that change the file: restated or removed rows, and kept rows whose day
    P&L was re-based."""
    return [r for r in results if r.status in {"changed", "removed"}
            or (r.status in {"refused", "held", "pending"} and r.new)]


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
            if result.status in {"refused", "held", "removed"}:
                logger.warning("%s %s row %s: %s", portfolio_id, result.date,
                               "removed" if result.status == "removed" else "left as saved", result.reason)
        changed = writes(results)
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
