"""Portfolio state endpoints."""

import logging
from hosted_runtime import tracked_thread
import time
from datetime import date

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from api.deps import serialize, validate_portfolio_id

from portfolio_state import load_portfolio_state, invalidate_regime_cache
from session_figures import last_session_date, now_status, session_figures

# In-memory cache for ticker company info (name + description) — 24hr TTL
from cache_layer import get_logger as _cl_get_logger
_ticker_info_log = _cl_get_logger("ticker_info")

_ticker_info_cache: dict[str, tuple[dict, float]] = {}
_TICKER_INFO_TTL = 86400

router = APIRouter(prefix="/api/{portfolio_id}")


def _compute_benchmark_comparison(snapshots, total_return_pct: float) -> dict:
    """Compute since-inception returns for SPX, NDX, RUT and alpha vs portfolio."""
    try:
        import pandas as pd
        from price_layer import daily_bars
    except ImportError:
        return {}

    if snapshots is None or (hasattr(snapshots, 'empty') and snapshots.empty):
        return {}
    if "date" not in snapshots.columns or len(snapshots) < 1:
        return {}

    inception_date = str(snapshots.iloc[0]["date"])[:10]  # YYYY-MM-DD

    benchmarks = [("spx", "^GSPC"), ("ndx", "^NDX"), ("rut", "^RUT")]

    import concurrent.futures

    def _fetch_one(label_symbol):
        label, symbol = label_symbol
        r = {f"{label}_return_pct": None, f"{label}_alpha": None}
        try:
            df = daily_bars(symbol, start=inception_date, progress=False, auto_adjust=True)
            if df.empty:
                return r
            if isinstance(df.columns, pd.MultiIndex):
                if ("Close", symbol) in df.columns:
                    closes = df[("Close", symbol)]
                elif "Close" in df.columns.get_level_values(0):
                    closes = df["Close"].iloc[:, 0]
                else:
                    return r
            else:
                if "Close" not in df.columns:
                    return r
                closes = df["Close"]
            closes = closes.dropna()
            if len(closes) < 2:
                return r
            inception_price = float(closes.iloc[0])
            current_price = float(closes.iloc[-1])
            if inception_price <= 0:
                return r
            bm_return = (current_price - inception_price) / inception_price * 100
            r[f"{label}_return_pct"] = round(bm_return, 2)
            r[f"{label}_alpha"] = round(total_return_pct - bm_return, 2)
        except Exception:
            pass
        return r

    result = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        future_map = {executor.submit(_fetch_one, b): b for b in benchmarks}
        try:
            for future in concurrent.futures.as_completed(future_map, timeout=8):
                try:
                    result.update(future.result())
                except Exception:
                    label = future_map[future][0]
                    result[f"{label}_return_pct"] = None
                    result[f"{label}_alpha"] = None
        except concurrent.futures.TimeoutError:
            for future, b in future_map.items():
                label = b[0]
                if f"{label}_return_pct" not in result:
                    result[f"{label}_return_pct"] = None
                    result[f"{label}_alpha"] = None

    return result


def _compute_position_alphas(positions_df, config) -> dict:
    """Return {ticker: alpha_pct} where alpha = position_return - benchmark_return since entry."""
    if positions_df.empty:
        return {}
    if "entry_date" not in positions_df.columns or "unrealized_pnl_pct" not in positions_df.columns:
        return {}
    try:
        import pandas as pd
        from price_layer import daily_bars

        benchmark = str(config.get("benchmark_symbol", "^GSPC"))
        fallback = str(config.get("fallback_benchmark", "SPY"))

        dates = [str(d)[:10] for d in positions_df["entry_date"] if d and str(d)[:10] not in ("", "nan")]
        if not dates:
            return {}
        earliest = min(dates)

        df = daily_bars(benchmark, start=earliest, progress=False, auto_adjust=True)
        if df is None or (hasattr(df, "empty") and df.empty):
            df = daily_bars(fallback, start=earliest, progress=False, auto_adjust=True)
        if df is None or (hasattr(df, "empty") and df.empty):
            return {}

        if isinstance(df.columns, pd.MultiIndex):
            sym = benchmark if ("Close", benchmark) in df.columns else fallback
            if ("Close", sym) in df.columns:
                closes = df[("Close", sym)]
            elif "Close" in df.columns.get_level_values(0):
                closes = df["Close"].iloc[:, 0]
            else:
                return {}
        else:
            if "Close" not in df.columns:
                return {}
            closes = df["Close"]

        closes = closes.dropna()
        if closes.empty:
            return {}

        closes.index = pd.to_datetime(closes.index)
        current_bm = float(closes.iloc[-1])

        alphas: dict = {}
        for _, row in positions_df.iterrows():
            ticker = str(row.get("ticker", ""))
            entry_str = str(row.get("entry_date", ""))[:10]
            pos_return = float(row.get("unrealized_pnl_pct", 0) or 0)
            if not entry_str or entry_str == "nan":
                alphas[ticker] = 0.0
                continue
            try:
                entry_ts = pd.Timestamp(entry_str)
                avail = closes.index[closes.index >= entry_ts]
                entry_bm = float(closes.loc[avail[0]]) if len(avail) > 0 else float(closes.iloc[0])
                if entry_bm <= 0:
                    alphas[ticker] = 0.0
                    continue
                bm_return = (current_bm - entry_bm) / entry_bm * 100
                alphas[ticker] = round(pos_return - bm_return, 2)
            except Exception:
                alphas[ticker] = 0.0
        return alphas
    except Exception:
        return {}


def _pm_model(config: dict) -> str:
    from schema import CLAUDE_MODEL
    return str(config.get("ai_model") or CLAUDE_MODEL).strip()


def _session_block(state, fallback_status: str, fallback_today: date) -> dict:
    """The Today and after-hours figures, on the holiday-aware market clock."""
    try:
        status, today = now_status()
    except Exception as exc:
        logging.getLogger(__name__).warning("Market clock unavailable for session figures: %s", exc)
        status, today = fallback_status, fallback_today
    return session_figures(state.positions, state.total_equity, session_status=status,
                           last_session_date=last_session_date(state.snapshots), today=today)


def _serialize_state(state):
    """Convert PortfolioState to a JSON-safe dict."""
    positions = state.positions
    transactions = state.transactions
    snapshots = state.snapshots

    # Session status drives how we surface today's P&L:
    #   "regular_hours" — between 9:30 and 16:00 ET on a weekday
    #   "after_hours"   — 16:00–20:00 ET on a weekday (or weekday pre-market 04:00–09:30)
    #   "closed"        — weekend/holiday/overnight (no recent session)
    today = date.today()
    session_status = "closed"
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime as _dt, time as _time
        _now_et = _dt.now(ZoneInfo("America/New_York"))
        _is_weekday = _now_et.weekday() < 5
        _t = _now_et.time()
        if _is_weekday and _time(9, 30) <= _t <= _time(16, 0):
            session_status = "regular_hours"
        elif _is_weekday and (_time(16, 0) < _t <= _time(20, 0)):
            session_status = "after_hours"
        elif _is_weekday and _time(4, 0) <= _t < _time(9, 30):
            session_status = "pre_market"
        else:
            session_status = "closed"
    except Exception:
        session_status = "regular_hours" if today.weekday() < 5 else "closed"

    # Day P&L preference order:
    #   1) Today's snapshot row (frozen regular-session P&L) — best after 16:00.
    #   2) Sum of position regular_session_change — works during session and if no snapshot yet.
    # `day_pnl` here means *regular-session* P&L; after-hours is reported separately.
    regular_session_pnl = 0.0
    regular_session_pnl_pct = 0.0

    # Audit 1.1: the day-P&L headline is the MARKET MOVE — the live sum of each
    # position's regular_session_change — NOT the snapshot's day_pnl. The
    # snapshot value is an equity-to-equity delta that a trade realizing a stale
    # mark sign-FLIPS (max headline +$33K while the live position moves summed to
    # −$33K). Prefer the live per-position sum; fall back to the snapshot delta
    # only when positions carry no live session data.
    _used_live_session = False
    if session_status != "closed" and not positions.empty and "regular_session_change" in positions.columns:
        _rs_sum = float(positions["regular_session_change"].fillna(0).sum())
        regular_session_pnl = round(_rs_sum, 2)
        prior_equity = state.total_equity - regular_session_pnl
        if prior_equity > 0:
            regular_session_pnl_pct = round((regular_session_pnl / prior_equity) * 100, 2)
        _used_live_session = True

    # Fallback: snapshot-derived figure only when no live per-position data exists
    # (e.g. a position file without the session-split columns).
    if not _used_live_session and session_status != "closed" and len(snapshots) >= 1:
        last = snapshots.iloc[-1]
        snapshot_date = str(last.get("date", ""))
        if snapshot_date.startswith(today.isoformat()):
            regular_session_pnl = float(last.get("day_pnl", 0) or 0)
            regular_session_pnl_pct = float(last.get("day_pnl_pct", 0) or 0)

    # Extended-hours P&L: sum of after-hours moves on still-held positions.
    # Only meaningful in after_hours / pre_market windows.
    extended_hours_pnl = 0.0
    extended_hours_pnl_pct = 0.0
    if (
        session_status in ("after_hours", "pre_market")
        and not positions.empty
        and "extended_hours_change" in positions.columns
    ):
        _ah_sum = float(positions["extended_hours_change"].fillna(0).sum())
        extended_hours_pnl = round(_ah_sum, 2)
        if extended_hours_pnl != 0:
            base_eq = state.total_equity - extended_hours_pnl
            if base_eq > 0:
                extended_hours_pnl_pct = round((extended_hours_pnl / base_eq) * 100, 2)

    # Backward-compat fields: day_pnl is the *regular session* number that the UI
    # has always rendered as today's headline. AH continues to be additive in
    # total_equity but is shown separately.
    day_pnl = regular_session_pnl
    day_pnl_pct = regular_session_pnl_pct

    # Total return + all-time P&L
    starting_capital = float(state.config.get("starting_capital", 50000))
    total_return_pct = 0.0
    all_time_pnl = 0.0
    if starting_capital > 0:
        total_return_pct = ((state.total_equity - starting_capital) / starting_capital) * 100
        all_time_pnl = state.total_equity - starting_capital

    # CAGR — annualized total return using snapshot history (252 trading days/yr)
    cagr_pct = 0.0
    snaps = state.snapshots
    if not snaps.empty and "total_equity" in snaps.columns and len(snaps) >= 2:
        _start_eq = float(snaps.iloc[0]["total_equity"])
        _end_eq = float(snaps.iloc[-1]["total_equity"])
        # Audit 11.2: annualize on ELAPSED calendar time, not snapshot row count
        # (len(snaps) < trading days on sparse-snapshot desks → CAGR overstated).
        _years = None
        if "date" in snaps.columns:
            try:
                _d0 = pd.to_datetime(snaps.iloc[0]["date"])
                _d1 = pd.to_datetime(snaps.iloc[-1]["date"])
                _cal = max(1, int((_d1 - _d0).days))
                _years = _cal / 365.0
            except Exception:
                _years = None
        if _years is None:
            _years = len(snaps) / 252
        if _start_eq > 0 and _years > 0:
            cagr_pct = round(((_end_eq / _start_eq) ** (1 / _years) - 1) * 100, 2)

    # Benchmark comparison — since-inception returns for SPX, NDX, RUT
    bm = _compute_benchmark_comparison(snapshots, total_return_pct)

    # Realized P&L: replay buy→sell pairs from transaction history.
    # Only counts trades where we have a complete BUY record — excludes
    # manual close-all remnants from before transaction tracking began.
    # Also builds per-trade P&L map for display in the activity feed.
    realized_pnl = 0.0
    trade_pnl: dict[str, tuple[float, float, float]] = {}  # transaction_id -> (pnl_dollar, pnl_pct, entry_price)
    txns = state.transactions
    if not txns.empty and "action" in txns.columns:
        _holdings: dict = {}  # ticker -> (shares, total_cost)
        for _, tx in txns.sort_values("date", kind="stable").iterrows():  # audit 1.10: stable keeps same-date ties in chronological file order (quicksort reordered them, skipping same-day BUY/SELL pairs — the $16.8K MAX drift)
            _tid = str(tx.get("transaction_id", ""))
            _ticker = str(tx.get("ticker", ""))
            _action = str(tx.get("action", ""))
            _shares = float(tx.get("shares", 0) or 0)
            _total = float(tx.get("total_value", 0) or 0)
            if _action == "BUY" and _shares > 0:
                _ps, _pc = _holdings.get(_ticker, (0.0, 0.0))
                _holdings[_ticker] = (_ps + _shares, _pc + _total)
            elif _action == "SELL" and _shares > 0:
                if _ticker in _holdings and _holdings[_ticker][0] > 0:
                    _hs, _hc = _holdings[_ticker]
                    _avg = _hc / _hs
                    _cost = _avg * _shares
                    _pnl = _total - _cost
                    _pnl_pct = (_pnl / _cost) * 100 if _cost > 0 else 0.0
                    realized_pnl += _pnl
                    _holdings[_ticker] = (max(0.0, _hs - _shares), max(0.0, _hc - _cost))
                    if _tid:
                        trade_pnl[_tid] = (round(_pnl, 2), round(_pnl_pct, 2), round(_avg, 2))
    realized_pnl = round(realized_pnl, 2)

    # Re-compute total return from actual P&L to exclude accounting artifacts
    # (equity-minus-starting-capital can be inflated by reconciliation entries).
    if starting_capital > 0:
        _unrealized = float(positions["unrealized_pnl"].sum()) if not positions.empty and "unrealized_pnl" in positions.columns else 0.0
        total_return_pct = round(((realized_pnl + _unrealized) / starting_capital) * 100, 2)
        all_time_pnl = round(realized_pnl + _unrealized, 2)

    # Build position_rationales: ticker -> parsed trade_rationale JSON for active positions.
    # Allows the UI to display "why was this trade opened" when clicking a position.
    import json as _json
    position_rationales: dict = {}
    if not positions.empty and not txns.empty and "trade_rationale" in txns.columns:
        held_tickers = positions["ticker"].tolist() if "ticker" in positions.columns else []
        for _ticker in held_tickers:
            _buy_txns = txns[
                (txns["ticker"] == _ticker) &
                (txns["action"] == "BUY") &
                (txns["trade_rationale"].notna()) &
                (txns["trade_rationale"] != "")
            ]
            if not _buy_txns.empty:
                _raw = str(_buy_txns.iloc[-1]["trade_rationale"])
                try:
                    position_rationales[_ticker] = _json.loads(_raw)
                except Exception:
                    pass

    # Annotate transactions with per-trade P&L before serializing
    transactions_out = transactions.tail(50).copy()
    if trade_pnl and "transaction_id" in transactions_out.columns:
        transactions_out["realized_pnl"] = transactions_out["transaction_id"].apply(
            lambda tid: trade_pnl.get(str(tid), (None, None, None))[0]
        )
        transactions_out["realized_pnl_pct"] = transactions_out["transaction_id"].apply(
            lambda tid: trade_pnl.get(str(tid), (None, None, None))[1]
        )
        transactions_out["entry_price"] = transactions_out["transaction_id"].apply(
            lambda tid: trade_pnl.get(str(tid), (None, None, None))[2]
        )

    # On weekends/holidays (session_status == "closed") the CSV's day_change is
    # stale (last trading session). Zero it out so the UI doesn't show yesterday's
    # gain as today's. During trading days — including the after-hours and
    # pre-market windows — we KEEP the values so today's session move stays
    # visible (which is the whole point of the session-split feature).
    if session_status == "closed" and not positions.empty:
        positions = positions.copy()
        for _col in (
            "day_change", "day_change_pct",
            "regular_session_change", "regular_session_change_pct",
            "extended_hours_change", "extended_hours_change_pct",
        ):
            if _col in positions.columns:
                positions[_col] = 0.0

    # Per-position alpha = position return minus benchmark return since entry_date
    if not positions.empty:
        _alphas = _compute_position_alphas(positions, state.config)
        if _alphas:
            positions = positions.copy()
            positions["alpha"] = positions["ticker"].map(_alphas).fillna(0.0)

    # Operative-stop distance (audit 0.7): % the current price sits ABOVE the
    # stop that actually fires (effective_stop). Negative = through the stop.
    # effective_stop / effective_stop_type ride along from positions.csv via
    # serialize(); this adds the precomputed distance so the UI doesn't have to.
    if not positions.empty and "effective_stop" in positions.columns:
        positions = positions.copy()

        def _stop_dist(row):
            try:
                es = float(row.get("effective_stop"))
                cp = float(row.get("current_price"))
            except (TypeError, ValueError):
                return None
            if not es or es <= 0 or not cp or cp <= 0:
                return None
            return round((cp - es) / es * 100, 2)

        positions["stop_distance_pct"] = positions.apply(_stop_dist, axis=1)

    return {
        "cash": state.cash,
        "positions": serialize(positions.tail(50)),
        "transactions": serialize(transactions_out),
        "snapshots": serialize(snapshots.tail(30)),
        "regime": serialize(state.regime),
        "regime_analysis": serialize(state.regime_analysis),
        "positions_value": state.positions_value,
        "total_equity": state.total_equity,
        "num_positions": state.num_positions,
        "config": state.config,
        "stale_alerts": state.stale_alerts,
        "ai_driven": bool(state.config.get("ai_driven", False)),
        # The model Analyze actually uses: the desk's ai_model, else the
        # allocator's default (a desk without the key is not modelless).
        "pm_model": _pm_model(state.config),
        "price_failures": state.price_failures,
        "day_pnl": day_pnl,
        "day_pnl_pct": day_pnl_pct,
        "session_status": session_status,
        "session": _session_block(state, session_status, today),
        "regular_session_pnl": regular_session_pnl,
        "regular_session_pnl_pct": regular_session_pnl_pct,
        "extended_hours_pnl": extended_hours_pnl,
        "extended_hours_pnl_pct": extended_hours_pnl_pct,
        "total_return_pct": total_return_pct,
        "all_time_pnl": round(all_time_pnl, 2),
        "realized_pnl": realized_pnl,
        "cagr_pct": cagr_pct,
        "spx_return_pct": bm.get("spx_return_pct"),
        "ndx_return_pct": bm.get("ndx_return_pct"),
        "rut_return_pct": bm.get("rut_return_pct"),
        "spx_alpha": bm.get("spx_alpha"),
        "ndx_alpha": bm.get("ndx_alpha"),
        "rut_alpha": bm.get("rut_alpha"),
        "starting_capital": starting_capital,
        "position_rationales": position_rationales,
        "timestamp": serialize(state.timestamp),
    }


@router.get("/position/{ticker}/info")
def get_ticker_info(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    """Company name and short description for a ticker."""
    now = time.time()
    cached = _ticker_info_cache.get(ticker)
    if cached:
        age = now - cached[1]
        if age < _TICKER_INFO_TTL:
            _ticker_info_log.hit(ticker, age)
            return cached[0]
        _ticker_info_log.miss(ticker, reason="ttl_expired", age_s=int(age))
    else:
        _ticker_info_log.miss(ticker, reason="absent")

    result: dict = {"ticker": ticker, "name": ticker, "description": None, "sector": None}

    def fetch():
        try:
            from price_layer import company_info
            import math
            info = company_info(ticker)

            def _safe(v, default=None):
                try:
                    if v is None:
                        return default
                    fv = float(v)
                    return default if math.isnan(fv) or math.isinf(fv) else fv
                except Exception:
                    return default

            result["name"] = info.get("longName") or info.get("shortName") or ticker
            result["sector"] = info.get("sector") or None
            result["industry"] = info.get("industry") or None
            result["website"] = info.get("website") or None
            result["employees"] = info.get("fullTimeEmployees") or None
            result["market_cap"] = _safe(info.get("marketCap"))
            result["trailing_pe"] = _safe(info.get("trailingPE"))
            result["forward_pe"] = _safe(info.get("forwardPE"))
            result["week_52_high"] = _safe(info.get("fiftyTwoWeekHigh"))
            result["week_52_low"] = _safe(info.get("fiftyTwoWeekLow"))
            result["analyst_target"] = _safe(info.get("targetMeanPrice"))
            result["analyst_rating"] = info.get("recommendationKey") or None
            result["analyst_count"] = info.get("numberOfAnalystOpinions") or None
            result["dividend_yield"] = _safe(info.get("dividendYield"))
            result["beta"] = _safe(info.get("beta"))

            summary = info.get("longBusinessSummary") or ""
            if len(summary) > 300:
                truncated = summary[:300]
                last_period = truncated.rfind(". ")
                summary = truncated[: last_period + 1] if last_period > 80 else truncated.rstrip() + "…"
            result["description"] = summary or None
        except Exception:
            pass

    t = tracked_thread(target=fetch, daemon=True)
    t.start()
    t.join(timeout=15)

    # Only cache if we got real data — don't poison cache with empty defaults
    # (empty result happens when yfinance is rate-limited during concurrent scans)
    if result.get("name") != ticker or result.get("sector") is not None:
        _ticker_info_cache[ticker] = (result, now)
        _ticker_info_log.write(ticker)
    return result


@router.get("/position/{ticker}/rationale")
def get_position_rationale(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    """Trade rationale for a current position (from most recent BUY transaction)."""
    import json as _json
    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    txns = state.transactions
    if txns.empty or "trade_rationale" not in txns.columns:
        return {}
    buy_txns = txns[
        (txns["ticker"] == ticker) &
        (txns["action"] == "BUY") &
        (txns["trade_rationale"].notna()) &
        (txns["trade_rationale"] != "")
    ]
    if buy_txns.empty:
        return {}
    raw = str(buy_txns.iloc[-1]["trade_rationale"])
    try:
        return _json.loads(raw)
    except Exception:
        return {}


@router.get("/state")
def get_state(portfolio_id: str = Depends(validate_portfolio_id)):
    """Portfolio state without refreshing prices (fast)."""
    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    return _serialize_state(state)


@router.get("/equity-curve")
def get_equity_curve(portfolio_id: str = Depends(validate_portfolio_id)):
    """Every recorded session's equity and day P&L, oldest first. READ-ONLY.

    /state carries only the last 30 snapshots; the Home cards draw each desk
    from inception. Day P&L rides along so the client can chain daily returns
    and keep deposits out of the curve, the way the fleet Book curve does.
    """
    from data_files import get_daily_snapshots_file

    path = get_daily_snapshots_file(portfolio_id)
    if not path.exists():
        return {"points": []}
    df = pd.read_csv(path, usecols=lambda c: c in {"date", "total_equity", "day_pnl"})
    if df.empty or "total_equity" not in df.columns:
        return {"points": []}
    df["total_equity"] = pd.to_numeric(df["total_equity"], errors="coerce")
    df = df[df["total_equity"] > 0]
    day = pd.to_numeric(df["day_pnl"], errors="coerce") if "day_pnl" in df.columns else pd.Series(index=df.index, dtype=float)
    return {
        "points": [
            {
                "date": str(d)[:10],
                "total_equity": round(float(eq), 2),
                "day_pnl": None if pd.isna(pnl) else round(float(pnl), 2),
            }
            for d, eq, pnl in zip(df["date"], df["total_equity"], day)
        ]
    }


def _close_series(df: pd.DataFrame, symbol: str) -> pd.Series | None:
    """The Close column of a cached_download frame, single- or multi-index."""
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        if ("Close", symbol) in df.columns:
            closes = df[("Close", symbol)]
        elif "Close" in df.columns.get_level_values(0):
            closes = df["Close"].iloc[:, 0]
        else:
            return None
    elif "Close" in df.columns:
        closes = df["Close"]
    else:
        return None
    closes = pd.to_numeric(closes, errors="coerce").dropna()
    return closes if len(closes) else None


@router.get("/equity-intraday")
def get_equity_intraday(portfolio_id: str = Depends(validate_portfolio_id)):
    """The latest session's equity in 5-minute steps. READ-ONLY.

    An approximation for the desk chart's 1D view: the current holdings are
    priced through the whole session plus today's cash, so a trade made
    during the day shows from the open. Holdings with no intraday bars keep
    their stored price and are listed in `missing`.
    """
    from price_layer import interval_bars

    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    positions = state.positions
    if positions is None or positions.empty:
        return {"points": [], "session": None, "missing": []}
    shares = {str(t): float(n) for t, n in zip(positions["ticker"], positions["shares"])}
    stored = {str(t): float(p) for t, p in zip(positions["ticker"], positions["current_price"])}
    closes: dict[str, pd.Series] = {}
    for ticker in shares:
        try:
            series = _close_series(
                interval_bars(ticker, period="1d", interval="5m", progress=False), ticker
            )
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "equity-intraday: %s bars unavailable for %s: %s", ticker, portfolio_id, exc
            )
            series = None
        if series is not None:
            closes[ticker] = series
    if not closes:
        return {"points": [], "session": None, "missing": sorted(shares)}
    frame = pd.DataFrame(closes).sort_index().ffill().bfill()
    missing = sorted(t for t in shares if t not in closes)
    fixed = float(state.cash) + sum(shares[t] * stored.get(t, 0.0) for t in missing)
    equity = fixed + sum(frame[t] * shares[t] for t in closes)
    return {
        "points": [
            {"t": ts.isoformat(), "equity": round(float(value), 2)}
            for ts, value in equity.items()
            if pd.notna(value)
        ],
        "session": str(frame.index[0])[:10],
        "missing": missing,
    }


@router.get("/state/refresh")
def get_state_refresh(portfolio_id: str = Depends(validate_portfolio_id)):
    """Portfolio state with fresh prices (slower). READ-ONLY.

    2026-07-05 incident: this GET used to save_positions + save_snapshot with
    whatever prices came back — a dashboard refresh sweep wrote stale weekend
    Public.com quotes into 27 positions across 6 books. Display refresh must
    never persist; the books are written only by the update pipeline
    (update_positions / mcr fetch), which runs under the portfolio lock.
    """
    invalidate_regime_cache()
    state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)
    return _serialize_state(state)


@router.post("/state/fetch")
def post_state_fetch(portfolio_id: str = Depends(validate_portfolio_id)):
    """Persist a books update through the guarded pipeline (the mcr-fetch path).

    The write-capable counterpart to the read-only GET above: an explicit
    user POST (the dashboard UPDATE button), not a display side-effect.
    update_positions.main holds the portfolio lock across the full
    load→save cycle, uses validated live prices, saves positions, and
    records the daily snapshot — so day P&L is real without waiting for
    the noon cron.
    """
    import update_positions
    invalidate_regime_cache()
    try:
        update_positions.main(portfolio_id=portfolio_id)
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        logging.getLogger(__name__).exception("books update failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=f"books update failed: {e}")
    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    return _serialize_state(state)
