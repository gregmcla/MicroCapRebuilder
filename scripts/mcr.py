#!/usr/bin/env python3
"""
mcr — the one command surface for MicroCapRebuilder (P1, 2026-07-05 roadmap).

Manual-first: every subcommand is idempotent, freshness-aware, and safe to
run whenever the laptop happens to be open. Cron and the dashboard
call the same service functions — this CLI is just the terminal door into
the shared path (scripts/analysis_service.py + execute_approved_actions).

    mcr fetch   [--portfolio ID] [--scan]     refresh prices+snapshot; scan if stale
    mcr analyze [--portfolio ID | --all] [--mode M] [--force] [--no-refresh]
    mcr approve [--portfolio ID] [--mode M] [--tickers A,B] [--yes]
    mcr trade   buy|sell TICKER --portfolio ID (--dollars N | --shares N | --all-shares) [--yes]
    mcr status  [--portfolio ID]
    mcr verify  [--portfolio ID]
    mcr backup  [--portfolio ID]
    mcr config ignored [--desk ID]            settings nothing reads
    mcr config prune --desk ID | --all [--apply]   remove them (dry run unless --apply)
    mcr plan show|set|withdraw|reactivate ID [--file plan.json]   Talk First run plan
    mcr mandate judge DESK [--yes]            mandate gate full pass: estimate, then (--yes) paid run
    mcr mandate status DESK                   verdict counts, last pass, today's spend

Authorization model: `mcr approve` is the same human gate as approving in the
dashboard (explicit confirmation of AI proposals). `mcr trade` needs no
approval step — typing the order IS the authorization. Both execute through
the fully guarded money path (portfolio lock, live-price cross-check,
pre-trade backup, post-write ledger verification).
"""
import argparse
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

DATA_DIR = SCRIPTS_DIR.parent / "data"


def _active_portfolio_ids() -> list:
    from portfolio_registry import list_portfolios
    return [p.id for p in list_portfolios(active_only=True)]


def _resolve_targets(args) -> list:
    """--portfolio X, or --all, or (for read-only cmds) default to all."""
    if getattr(args, "portfolio", None):
        return [args.portfolio]
    return _active_portfolio_ids()


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


# ── fetch ─────────────────────────────────────────────────────────────────────

# A scan that ran to completion but was flagged degraded (scan health records
# why; some gates keep the prior board, others only flag it). Distinct from 1 so cron/scan.sh
# can log it as a warning instead of failing the scheduled job (2026-10-22:
# MAX2's daily wall-clock overrun would otherwise fail the hosted scan unit).
EXIT_SCAN_DEGRADED = 3


def cmd_fetch(args) -> int:
    """Refresh the books with live prices + snapshot; scan watchlist if stale.

    --books-only / --scan-only narrow the scope (cron uses them so the noon
    books-update slot doesn't trigger surprise midday scans, and the 6:30
    scan slot doesn't write a pre-open snapshot).
    """
    from data_freshness import watchlist_is_stale, watchlist_age_seconds
    import update_positions

    rc = 0
    degraded = False
    for pid in _resolve_targets(args):
        print(f"\n━━ fetch {pid} ━━")
        if not args.scan_only:
            try:
                update_positions.main(portfolio_id=pid)
            except Exception as e:
                print(f"  ✗ position update failed: {e}")
                rc = 1

        if args.books_only:
            continue
        stale = watchlist_is_stale(pid)
        if args.scan or stale:
            age = watchlist_age_seconds(pid)
            why = "--scan" if args.scan else (
                "missing" if age is None else f"stale ({age / 3600:.1f}h)")
            print(f"  watchlist {why} — scanning…")
            try:
                from watchlist_manager import update_watchlist
                import scan_health
                recovery = scan_health.recovery_reason(pid)
                if recovery:
                    print(f"  recovery scan — full universe ({recovery})")
                update_watchlist(run_discovery=True, portfolio_id=pid,
                                 full_universe=bool(recovery))
                health = scan_health.read(pid) or {}
                status = health.get("status") or (
                    "degraded" if health.get("degraded") else "unknown")
                reasons = '; '.join(health.get('reasons') or [])
                if status == "degraded":
                    print(f"  ⚠ scan completed degraded: {reasons}")
                    degraded = True
                elif status != "healthy" or health.get("degraded"):
                    print(f"  ✗ scan {status}: {reasons}")
                    rc = 1
                else:
                    print("  ✓ watchlist refreshed — scan healthy")
            except Exception as e:
                print(f"  ✗ scan failed: {e}")
                try:
                    import scan_health
                    scan_health.abort(pid, str(e))
                except Exception:
                    pass
                rc = 1
        else:
            age = watchlist_age_seconds(pid)
            print(f"  watchlist fresh ({age / 3600:.1f}h old) — no scan needed")
    if rc == 0 and degraded:
        return EXIT_SCAN_DEGRADED
    return rc


# ── analyze ───────────────────────────────────────────────────────────────────


def cmd_analyze(args) -> int:
    import analysis_service

    targets = [args.portfolio] if args.portfolio else (
        _active_portfolio_ids() if args.all else None)
    if targets is None:
        print("analyze needs --portfolio ID or --all")
        return 2

    rc = 0
    for pid in targets:
        print(f"\n━━ analyze {pid} ({args.mode}) ━━")
        try:
            result = analysis_service.analyze(
                pid, mode=args.mode, force=args.force,
                refresh_watchlist=not args.no_refresh,
            )
        except analysis_service.AnalyzeInProgress as e:
            print(f"  ⏳ {e} — skipping")
            continue
        except Exception as e:
            print(f"  ✗ analyze failed: {e}")
            rc = 1
            continue

        buys, sells = _count_proposals(result)
        print(f"  ✓ ai_mode={result.get('ai_mode')} — {buys} buy(s), {sells} sell(s) proposed")
        if buys or sells:
            print(f"    review + execute:  mcr approve --portfolio {pid}"
                  + (f" --mode {args.mode}" if args.mode != "full" else ""))
    return rc


def _count_proposals(result: dict):
    buys = sells = 0
    for bucket in ("approved", "modified"):
        for a in result.get(bucket, []) or []:
            at = ((a.get("original") or {}).get("action_type") or "").upper()
            if at == "BUY":
                buys += 1
            elif at == "SELL":
                sells += 1
    return buys, sells


# ── approve ───────────────────────────────────────────────────────────────────


def cmd_approve(args) -> int:
    """Human gate for AI proposals — same authorization semantics as the dashboard approval."""
    import analysis_service
    from exit_reasons import exit_reason_label

    if not args.portfolio:
        print("approve needs --portfolio ID")
        return 2
    pid = args.portfolio

    pending = analysis_service.pending_proposals(pid, args.mode)
    if pending is None:
        print(f"No pending analysis for {pid} (mode={args.mode}). Run: mcr analyze --portfolio {pid}")
        return 1

    rows = []
    warnings_by_id: dict[str, list] = {}
    reason_by_id: dict[str, str] = {}
    for bucket in ("approved", "modified"):
        for a in pending.get(bucket, []) or []:
            o = a.get("original") or {}
            rows.append(o)
            if o.get("action_type") == "SELL":
                reason_by_id[str(o.get("proposal_id"))] = exit_reason_label(a.get("exit_reason"))
            if a.get("warnings"):
                warnings_by_id[str(o.get("proposal_id"))] = list(a["warnings"])
    if not rows:
        print("Analysis exists but proposes no actions.")
        return 0

    age_min = None
    slot = analysis_service.slot_path(pid, args.mode)
    if slot.exists():
        age_min = (datetime.now().timestamp() - slot.stat().st_mtime) / 60

    print(f"\nPending proposals for {pid} (mode={args.mode}"
          + (f", analyzed {age_min:.0f}m ago" if age_min is not None else "") + "):")
    for o in rows:
        side = o.get("action_type")
        extra = ""
        if side == "BUY":
            extra = f"  stop ${o.get('stop_loss')} / target ${o.get('take_profit')}"
        print(f"  {side:<4} {o.get('ticker'):<6} {o.get('shares')} sh @ ${o.get('price')}{extra}")
        if str(o.get("proposal_id")) in reason_by_id:
            print(f"       Reason: {reason_by_id[str(o.get('proposal_id'))]}")
        for line in warnings_by_id.get(str(o.get("proposal_id")), []):
            print(f"       Warning: {line}")

    selected_ids = None
    selected_labels = None
    if args.proposal_ids:
        selected_ids = [p.strip() for p in args.proposal_ids.split(",") if p.strip()]
        selected_labels = selected_ids
    elif args.tickers:
        selected_tickers = {
            t.strip().upper() for t in args.tickers.split(",") if t.strip()
        }
        known_tickers = {str(o.get("ticker") or "").upper() for o in rows}
        unknown_tickers = selected_tickers - known_tickers
        if unknown_tickers:
            print(f"Unknown pending ticker(s): {', '.join(sorted(unknown_tickers))}")
            return 2
        selected_ids = [
            str(o.get("proposal_id"))
            for o in rows
            if str(o.get("ticker") or "").upper() in selected_tickers
            and o.get("proposal_id")
        ]
        selected_labels = sorted(selected_tickers)
    if selected_labels is not None:
        print(f"  (cherry-pick: only {', '.join(selected_labels)})")
    if args.yes and warnings_by_id and selected_ids is None:
        # --yes skips the question, so a warned trade must be named on purpose.
        print("Some proposals carry a warning (above). With --yes, name the trades "
              "you accept using --tickers or --proposal-ids.")
        return 2

    if not _confirm(f"Execute {len(selected_ids) if selected_ids is not None else len(rows)} action(s) on {pid}?", args.yes):
        print("Aborted — analysis left pending.")
        return 1

    try:
        result = analysis_service.execute_slot(
            pid, mode=args.mode, selected_proposal_ids=selected_ids,
            allow_closed=bool(getattr(args, 'allow_closed', False)))
    except analysis_service.ExecuteConflict as e:
        print(f"✗ {e}")
        return 1
    print(f"✓ executed {result.get('executed', 0)} action(s). {result.get('message', '')}")
    return 0


# ── trade ─────────────────────────────────────────────────────────────────────


def cmd_trade(args) -> int:
    """First-class manual trading through the SAME guarded path as the AI."""
    from portfolio_state import load_portfolio_state
    from price_layer import fetch_prices_batch
    from unified_analysis import execute_approved_actions

    pid = args.portfolio
    if not pid:
        print("trade needs --portfolio ID")
        return 2
    ticker = args.ticker.upper()

    state = load_portfolio_state(fetch_prices=False, portfolio_id=pid)
    cfg = state.config

    prices, failures, _prev, _tc = fetch_prices_batch([ticker])
    price = prices.get(ticker)
    if not price or price <= 0:
        print(f"✗ no live price for {ticker} ({failures}) — refusing to size a blind order")
        return 1

    if args.side == "buy":
        if args.dollars:
            shares = int(args.dollars / price)
        elif args.shares:
            shares = int(args.shares)
        else:
            print("buy needs --dollars N or --shares N")
            return 2
        if shares < 1:
            print(f"✗ ${args.dollars} buys 0 shares at ${price:.2f}")
            return 1
        stop_pct = float(cfg.get("default_stop_loss_pct", 8.0)) / 100
        target_pct = float(cfg.get("default_take_profit_pct", 20.0)) / 100
        stop = args.stop if args.stop else round(price * (1 - stop_pct), 2)
        target = args.target if args.target else round(price * (1 + target_pct), 2)
        cost = shares * price
        if cost > state.cash:
            print(f"✗ insufficient cash: need ${cost:,.0f}, have ${state.cash:,.0f}")
            return 1
        print(f"\nBUY  {ticker}  {shares} sh @ ~${price:.2f}  (${cost:,.0f})")
        print(f"     stop ${stop}  target ${target}   [{pid}: cash ${state.cash:,.0f}]")
        action = {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": float(price), "stop_loss": float(stop), "take_profit": float(target),
            "quant_score": 0.0, "factor_scores": {}, "regime": "",
            # Manual orders bypass the AI proposal stage, so the application
            # mints the same immutable identity at this system boundary.
            "reason": "MANUAL BUY via mcr", "proposal_id": uuid.uuid4().hex,
        }
    else:  # sell
        held = 0
        if not state.positions.empty and ticker in set(state.positions["ticker"]):
            held = int(state.positions[state.positions["ticker"] == ticker]["shares"].iloc[0])
        if held == 0:
            print(f"✗ {ticker} not held in {pid}")
            return 1
        shares = held if args.all_shares else int(args.shares or 0)
        if shares < 1:
            print("sell needs --shares N or --all-shares")
            return 2
        shares = min(shares, held)
        print(f"\nSELL {ticker}  {shares}/{held} sh @ ~${price:.2f}  (${shares * price:,.0f})  [{pid}]")
        action = {
            "action_type": "SELL", "ticker": ticker, "shares": shares,
            "price": float(price), "stop_loss": 0.0, "take_profit": 0.0,
            "quant_score": 0.0, "factor_scores": {}, "regime": "",
            "reason": "MANUAL SELL via mcr", "proposal_id": uuid.uuid4().hex,
        }

    if not _confirm("Execute this order?", args.yes):
        print("Aborted.")
        return 1

    analysis_result = {
        "approved": [{
            "original": action, "decision": "APPROVE", "confidence": 1.0,
            "ai_reasoning": "Manual trade via mcr CLI (operator-authorized)",
        }],
        "modified": [],
        "ai_mode": "manual",
    }
    result = execute_approved_actions(analysis_result, portfolio_id=pid)
    executed = result.get("executed", 0)
    if executed:
        print(f"✓ filled — {result.get('message', 'done')}")
        return 0
    print(f"✗ not filled: {result.get('message', 'dropped by validation — see output above')}")
    return 1


def _closes_by_day(ticker: str, since) -> list:
    """(date, close) for ``ticker`` from the bar store, oldest first, starting a
    week before ``since`` so a weekend snapshot finds the prior session."""
    import market_store
    from datetime import timedelta
    bars = market_store.read_bars([ticker], start=since - timedelta(days=10), columns=["date", "close"])
    if bars.empty:
        return []
    bars = bars.sort_values("date")
    return [(str(d)[:10], float(c)) for d, c in zip(bars["date"], bars["close"])]


def correct_history(snapshots, shares: int, price: float, when: datetime, closes: list,
                    old_date: str | None = None, old_total: float | None = None):
    """Restate saved daily snapshots as if ``shares`` had been sold at ``price``
    on ``when``. Pure: returns (new_snapshots, changes) and writes nothing.

    A row dated from the sale date up to the day the sale was actually booked
    (``old_date``; never, for a sale that was never booked) still counted the
    position at that day's close: it gives the position's value back as cash.
    A row from the booked day on already holds the booked proceeds: it gets
    only the difference in proceeds. Rows before the sale are untouched, and
    day P&L moves by exactly the change in the two rows it spans.
    """
    from pandas_compat import set_cell
    proceeds = round(shares * price, 2)
    sale_day = when.date().isoformat()
    out = snapshots.copy()
    deltas = []
    for i, row in out.iterrows():
        day = str(row["date"])[:10]
        if day < sale_day:
            deltas.append((0.0, 0.0, 0.0))
        elif old_date is not None and day >= old_date:
            diff = round(proceeds - old_total, 2)
            deltas.append((diff, 0.0, diff))
        else:
            prior = [c for d, c in closes if d <= day]
            if not prior:
                raise ValueError(f"no close on or before {day} to restate that day's snapshot")
            held = round(shares * prior[-1], 2)
            deltas.append((proceeds, -held, round(proceeds - held, 2)))
    changes = []
    prev_delta, prev_equity = 0.0, None
    for (i, row), (d_cash, d_pos, d_eq) in zip(out.iterrows(), deltas):
        new_equity = round(float(row["total_equity"]) + d_eq, 2)
        if d_eq or d_cash or prev_delta:
            set_cell(out, i, "cash", round(float(row["cash"]) + d_cash, 2))
            set_cell(out, i, "positions_value", round(float(row["positions_value"]) + d_pos, 2))
            set_cell(out, i, "total_equity", new_equity)
            # The saved session number predates the restatement; blank means fall back to day_pnl.
            if "regular_session_pnl" in out.columns:
                set_cell(out, i, "regular_session_pnl", float("nan"))
            day_pnl = round(float(row["day_pnl"]) + d_eq - prev_delta, 2)
            set_cell(out, i, "day_pnl", day_pnl)
            if prev_equity:
                set_cell(out, i, "day_pnl_pct", round(day_pnl / prev_equity * 100, 2))
            changes.append((str(row["date"])[:10], float(row["total_equity"]), new_equity, day_pnl))
        prev_delta, prev_equity = d_eq, new_equity
    return out, changes


def _write_atomic_csv(df, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        df.to_csv(tmp, index=False)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def cmd_correct(args) -> int:
    """Book a sale the operator approved that never executed, or move a booked
    sale to when it should have happened, at a stated past time and price.

    This is a bookkeeping correction, not an order: no quote is fetched and no
    validation gate runs. Without --replaces it sells the whole position
    through the same locked ledger path as a manual sale. With --replaces it
    restates that existing full sale in place (same transaction id). Either
    way the ledger row says it is a correction and why, so history never
    passes it off as a normal fill, and the saved daily snapshots from the
    sale date on are restated to match, so the equity curve agrees with the
    ledger instead of jumping on the day the correction is booked.
    """
    import shutil
    import pandas as pd
    from pandas_compat import set_cell
    from data_files import get_daily_snapshots_file, get_transactions_file
    from portfolio_lock import portfolio_lock
    from portfolio_state import (
        load_portfolio_state, remove_position, save_positions, save_transactions_batch,
    )
    from post_mortem import PostMortemAnalyzer, save_post_mortem
    from verify_ledger import verify_portfolio

    pid, ticker = args.portfolio, args.ticker.upper()
    try:
        when = datetime.fromisoformat(args.at)
    except ValueError:
        print(f"✗ --at must be an ISO time like 2026-10-24T18:38:28 (got {args.at!r})")
        return 2
    if when > datetime.now():
        print("✗ a correction records the past; --at is in the future")
        return 2
    if not args.price or args.price <= 0:
        print("✗ --price must be positive")
        return 2
    if not args.note.strip():
        print("✗ --note must say why the sale is being recorded")
        return 2
    at = when.isoformat(timespec="seconds")
    # The ledger keeps cents; round once so price × shares is exactly the
    # booked total and the restated history (e.g. a $79.155 close).
    price = round(args.price, 2)

    with portfolio_lock(pid):
        state = load_portfolio_state(fetch_prices=False, portfolio_id=pid)
        txns = state.transactions
        mine = txns[txns["ticker"] == ticker]
        buys = mine[mine["action"] == "BUY"]
        old = None
        if args.replaces:
            hit = txns.index[txns["transaction_id"].astype(str) == args.replaces]
            if len(hit) != 1:
                print(f"✗ no single transaction {args.replaces} in {pid}")
                return 1
            old = txns.loc[hit[0]]
            if old["ticker"] != ticker or old["action"] != "SELL":
                print(f"✗ {args.replaces} is a {old['action']} of {old['ticker']}, not a {ticker} sale")
                return 1
            if mine.index[-1] != hit[0]:
                print(f"✗ {ticker} traded after {args.replaces}; only the last sale can be moved")
                return 1
            if not state.positions.empty and (state.positions["ticker"] == ticker).any():
                print(f"✗ {ticker} is still held; --replaces moves a sale that closed the position")
                return 1
            buys = buys[buys.index < hit[0]]
            if at > str(old["date"])[:19]:
                print(f"✗ --at {at} is after the sale it replaces ({old['date']}); a correction moves it earlier")
                return 2
            shares = int(old["shares"])
            bought = buys["shares"].astype(int).sum() - mine[(mine.index < hit[0]) & (mine["action"] == "SELL")]["shares"].astype(int).sum()
            if shares != bought:
                print(f"✗ {args.replaces} sold {shares} of {bought} shares; only a full exit can be moved")
                return 1
            avg_cost = float((buys["total_value"].astype(float).sum()) / buys["shares"].astype(int).sum())
        else:
            rows = state.positions[state.positions["ticker"] == ticker] if not state.positions.empty else state.positions
            if rows.empty:
                print(f"✗ {ticker} is not held in {pid} (use --replaces to move a booked sale)")
                return 1
            shares = int(rows.iloc[0]["shares"])
            avg_cost = float(rows.iloc[0]["avg_cost_basis"])
        if not buys.empty and str(buys.iloc[-1]["date"])[:19] > at:
            print(f"✗ --at {when} is before the last {ticker} buy ({buys.iloc[-1]['date']})")
            return 2

        value = round(shares * price, 2)
        try:
            history, changes = correct_history(
                state.snapshots, shares, price, when, _closes_by_day(ticker, when.date()),
                old_date=str(old["date"])[:10] if old is not None else None,
                old_total=float(old["total_value"]) if old is not None else None)
        except ValueError as e:
            print(f"✗ cannot restate the equity history: {e}")
            return 1

        verb = f"MOVE {args.replaces}" if old is not None else "SELL"
        print(f"\nCORRECTION  {verb} {ticker}  {shares} sh @ ${price:.2f} = ${value:,.2f}  [{pid}]")
        if old is not None:
            print(f"            was {str(old['date'])[:19]} @ ${float(old['price']):.2f} = ${float(old['total_value']):,.2f} "
                  f"({'+' if value >= float(old['total_value']) else '−'}${abs(value - float(old['total_value'])):,.2f})")
        print(f"            dated {at} · realized "
              f"{'+' if price >= avg_cost else '−'}${abs(shares * (price - avg_cost)):,.2f} "
              f"vs cost ${avg_cost:.2f}")
        print(f"            note: {args.note}")
        print(f"\n  equity history restated ({len(changes)} saved days):")
        for day, before, after, day_pnl in changes:
            print(f"    {day}  ${before:>14,.2f} → ${after:>14,.2f}  ({after - before:+,.2f})  day P&L {day_pnl:+,.2f}")
        if not _confirm("\nRecord this correction?", args.yes):
            print("Aborted.")
            return 1

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        tx_file, snap_file = get_transactions_file(pid), get_daily_snapshots_file(pid)
        for f in (tx_file, snap_file):
            if f.exists():
                shutil.copy2(f, f.with_name(f"{f.stem}.{stamp}.precorrection.csv"))

        reason = f"CORRECTION: {args.note.strip()}"
        if old is not None:
            ledger = pd.read_csv(tx_file)
            [row] = ledger.index[ledger["transaction_id"].astype(str) == args.replaces]
            reason = f"CORRECTION (was {str(old['date'])[:19]} @ {float(old['price']):.2f}): {args.note.strip()}"
            for column, cell in (("date", at), ("price", round(price, 2)), ("total_value", value), ("reason", reason)):
                set_cell(ledger, row, column, cell)
            _write_atomic_csv(ledger, tx_file)
            transaction = ledger.loc[row].to_dict()
            cash = calculate_cash_for(pid)
        else:
            transaction = {
                "transaction_id": uuid.uuid4().hex[:12],
                "date": at,
                "ticker": ticker,
                "action": "SELL",
                "shares": shares,
                "price": round(price, 2),
                "total_value": value,
                "stop_loss": 0.0,
                "take_profit": 0.0,
                "reason": reason,
                "factor_scores": "{}",
                "regime_at_entry": "",
            }
            state = save_transactions_batch(state, [transaction])
            state = remove_position(state, ticker)
            save_positions(state)
            cash = state.cash
        _write_atomic_csv(history, snap_file)

        try:
            if not buys.empty:
                from data_files import get_post_mortems_file
                pm_file = get_post_mortems_file(pid)
                if old is not None and pm_file.exists():
                    pms = pd.read_csv(pm_file)
                    _write_atomic_csv(pms[pms["transaction_id"].astype(str) != args.replaces], pm_file)
                from unified_analysis import post_mortem_entry_for_sale
                entry = post_mortem_entry_for_sale(pd.read_csv(tx_file), ticker, transaction["transaction_id"])
                buy_txn, pm_cost = entry if entry is not None else (buys.iloc[-1].to_dict(), avg_cost)
                pm = PostMortemAnalyzer().analyze_trade(transaction, buy_txn, "UNKNOWN", avg_cost=pm_cost)
                save_post_mortem(pm, portfolio_id=pid)
        except Exception as e:  # the ledger is already correct; the write-up is optional
            print(f"  (post-mortem not written: {e})")
        problems = verify_portfolio(pid)

    print(f"✓ recorded {transaction['transaction_id']} · cash now ${cash:,.2f} · backups *.{stamp}.precorrection.csv")
    if problems:
        print("✗ verify found problems after the correction:\n  " + "\n  ".join(problems))
        return 1
    print(f"✓ {pid} reconciles")
    return 0


def calculate_cash_for(pid: str) -> float:
    from portfolio_state import load_portfolio_state
    return load_portfolio_state(fetch_prices=False, portfolio_id=pid).cash


# ── journal ───────────────────────────────────────────────────────────────────


def cmd_journal(args) -> int:
    """Recovery surface for journal finalizations that failed after execution.

    The trades are already on the books — only the write-up is outstanding.
    """
    from journal_finalizer import finalize_pending, pending_health

    if args.portfolio:
        pids = [args.portfolio]
    else:
        pids = _active_portfolio_ids()

    rc = 0
    for pid in pids:
        health = pending_health(pid)
        if not health["pending"]:
            if args.portfolio:
                print(f"{pid}: no pending finalizations")
            continue
        print(f"\n{pid}: {health['pending']} pending "
              f"({health['degraded']} degraded), oldest "
              f"{health['oldest_created_at']}")
        for tid in health["trace_ids"]:
            print(f"  · {tid}")
        if args.action == "pending":
            rc = 1
            continue
        summary = finalize_pending(pid, consolidate_only=args.consolidate)
        print(f"  → committed {summary['committed']}, "
              f"consolidated {summary['carried']}"
              + (f", blocked at {summary['blocked']}" if summary["blocked"] else ""))
        if summary["blocked"]:
            rc = 1
    return rc


# ── status ────────────────────────────────────────────────────────────────────


def cmd_status(args) -> int:
    from portfolio_state import load_portfolio_state
    from data_freshness import watchlist_age_seconds, market_status
    import analysis_service

    print(f"\nMCR status — market {market_status()} — {datetime.now():%Y-%m-%d %H:%M}")

    # Backup age
    bdir = DATA_DIR / "backups"
    if bdir.is_dir():
        newest = max((d.stat().st_mtime for d in bdir.iterdir() if d.is_dir()), default=None)
        if newest:
            print(f"Last book backup: {(datetime.now().timestamp() - newest) / 3600:.1f}h ago")
    else:
        print("Last book backup: NEVER")

    print(f"\n{'portfolio':<30} {'equity':>12} {'cash':>12} {'pos':>4} {'watchlist':>10} {'pending'}")
    for pid in _resolve_targets(args):
        try:
            st = load_portfolio_state(fetch_prices=False, portfolio_id=pid)
            age = watchlist_age_seconds(pid)
            age_s = "missing" if age is None else f"{age / 3600:.1f}h"
            pend = []
            for mode in analysis_service.VALID_MODES:
                p = analysis_service.pending_proposals(pid, mode)
                if p:
                    b, s = _count_proposals(p)
                    if b or s:
                        pend.append(f"{mode}:{b}B/{s}S")
            print(f"{pid:<30} {st.total_equity:>12,.0f} {st.cash:>12,.0f} "
                  f"{st.num_positions:>4} {age_s:>10} {' '.join(pend) or '—'}")
        except Exception as e:
            print(f"{pid:<30} ERROR: {e}")

    # Journal finalization health. Outstanding records mean trades executed but
    # were never written up — the ledger is fine, working memory is behind.
    try:
        from journal_finalizer import pending_health
        rows = []
        for pid in _resolve_targets(args):
            h = pending_health(pid)
            if h["pending"]:
                rows.append((pid, h))
        if rows:
            print("\n⚠️  Journal finalizations outstanding (trades are on the "
                  "books; write-ups are not):")
            for pid, h in rows:
                deg = f", {h['degraded']} degraded" if h["degraded"] else ""
                print(f"  {pid:<28} {h['pending']} pending{deg} "
                      f"(oldest {h['oldest_created_at']})")
            print("  → `mcr journal finalize` to retry, "
                  "`--consolidate` to force-resolve")
    except Exception as e:
        print(f"\n[journal] health check skipped (non-fatal): {e}")
    return 0


# ── verify / backup ───────────────────────────────────────────────────────────


def cmd_doctor(args) -> int:
    """Fleet scan-health at a glance. Exits non-zero if any desk is degraded,
    stalled, or aborted — safe to alias into a shell prompt. This is the
    operator surface for the Scan Contract: the number the dashboard used to
    hide (real coverage) and the verdict the health file used to lie about."""
    import scan_health
    from datetime import datetime as _dt
    print(f"\nMCR doctor — {_dt.now():%Y-%m-%d %H:%M}")
    bad = 0
    try:
        from market_data_health import assess_market_data
        market = assess_market_data()
        coverage = market.get("coverage_pct")
        coverage_s = f"{coverage:.1%}" if isinstance(coverage, (int, float)) else "—"
        print(f"market data — {market['status'].upper()} · {market['reason']} · "
              f"coverage {coverage_s}")
        if market.get("last_failure"):
            print(f"  last failure: {market['last_failure']}")
        if market.get("needs_attention"):
            bad += 1
    except Exception as e:
        print(f"market data — UNREADABLE · {e}")
        bad += 1
    print(f"\n{'desk':<30} {'status':<9} {'cover':>6} {'board':>6} {'age':>6}  reasons")
    print("-" * 88)
    for pid in _resolve_targets(args):
        h = scan_health.read(pid)
        if not h:
            print(f"{pid:<30} {'no-scan':<9} {'—':>6} {'—':>6} {'—':>6}")
            continue
        # Pre-contract records have no `status` key — derive from the legacy
        # degraded flag (they self-heal to the full schema on the next scan).
        status = h.get("status") or ("degraded" if h.get("degraded") else "healthy")
        stalled = scan_health.is_stalled(h)
        reasons = list(h.get("reasons") or [])
        if stalled:
            status = "STALLED"
            reasons = [stalled] + reasons
        cov = h.get("bars_coverage_pct")
        cov_s = f"{cov * 100:.0f}%" if isinstance(cov, (int, float)) else "—"
        board = h.get("watchlist_active") or h.get("board_after")
        board_s = str(board) if board is not None else "—"
        stamp = h.get("finished_at") or h.get("started_at")
        age_s = "—"
        try:
            age_h = (_dt.now() - _dt.fromisoformat(str(stamp))).total_seconds() / 3600
            age_s = f"{age_h:.1f}h"
        except (ValueError, TypeError):
            pass
        if status in ("degraded", "STALLED", "aborted") or h.get("degraded"):
            bad += 1
        print(f"{pid:<30} {status:<9} {cov_s:>6} {board_s:>6} {age_s:>6}  "
              f"{'; '.join(reasons)[:80]}")
    # Stage 0: fundamentals-cache health. Read-only, additive, and printed
    # even when every desk is green — a fleet whose boards look healthy while
    # a third of its `.info` cache is past TTL is exactly the failure this
    # surface exists to make visible. Never affects the exit code: cache
    # staleness is a maintenance signal, not a desk verdict.
    if not getattr(args, "no_cache_audit", False):
        try:
            import resolution_audit
            from universe_provider import get_todays_scan_universe
            names = set()
            for pid in _resolve_targets(args):
                try:
                    names.update(get_todays_scan_universe(pid) or [])
                except Exception:
                    continue
            if names:
                audit = resolution_audit.classify_many(sorted(names))
                print(f"fundamentals cache — {audit.total} tickers across "
                      f"the scanned universe(s)")
                print(resolution_audit.format_histogram(audit))
                print()
        except Exception as e:
            print(f"(cache audit unavailable: {e})\n")

    if bad:
        print(f"[!] {bad} market-data/fleet health problem(s).")
        return 1
    print("[ok] all desks healthy.")
    return 0


def cmd_verify(args) -> int:
    from verify_ledger import verify_portfolio
    problems_total = []
    for pid in _resolve_targets(args):
        problems = verify_portfolio(pid)
        print(f"{pid:<30} {'✅ reconciles' if not problems else '❌ ' + str(len(problems)) + ' divergence(s)'}")
        for p in problems:
            print(f"    {p}")
        problems_total.extend(problems)
    return 1 if problems_total else 0


def cmd_create(args) -> int:
    """Hire a PM: interview the mandate, show reasoning, birth on confirm."""
    import portfolio_factory as factory
    mandate = args.mandate
    if not mandate and args.mandate_file:
        mandate = open(args.mandate_file).read()
    if not mandate:
        print("✗ provide --mandate or --mandate-file — the mandate is the product")
        return 1
    print("── interviewing the mandate (one Opus call)…")
    interview = factory.interview_mandate(mandate, args.capital)
    print(f"\nRefined DNA:\n  {interview.get('refined_dna')}\n")
    print(f"Universe: {interview.get('universe')} — {interview.get('universe_why', '')}")
    for k, v in (interview.get("params") or {}).items():
        if isinstance(v, dict):
            print(f"  {k}: {v.get('value')} — {v.get('why', '')}")
    curated = interview.get("curated_tickers") or []
    if curated:
        print(f"  seed tickers: {', '.join(c.get('ticker', '?') for c in curated[:15])}")
    if not args.yes:
        answer = input(f"\nBirth '{args.id}' with ${args.capital:,.0f}"
                       f"{' (incubating)' if args.incubate else ''}? [y/N] ")
        if answer.strip().lower() != "y":
            print("aborted — nothing created")
            return 1
    result = factory.birth(
        portfolio_id=args.id, starting_capital=args.capital,
        mandate=mandate, interview=interview, name=args.name,
        incubate=args.incubate, run_day_zero=not args.no_day_zero,
    )
    print(f"\n✓ desk '{result['id']}' opened ({result['status']})")
    if result.get("day_zero"):
        print(f"  day zero: {result['day_zero']}")
    return 0


def cmd_fork(args) -> int:
    import portfolio_factory as factory
    result = factory.fork(
        parent_id=args.parent, portfolio_id=args.id,
        starting_capital=args.capital, mandate_tweak=args.tweak or "",
        incubate=not args.active, run_day_zero=not args.no_day_zero,
    )
    print(f"✓ forked '{args.parent}' → '{result['id']}' ({result['status']})")
    return 0


def cmd_lifecycle(args) -> int:
    import portfolio_factory as factory
    fn = {"promote": factory.promote, "pause": factory.pause,
          "resume": factory.resume, "retire": factory.retire}[args.cmd]
    result = fn(args.portfolio)
    print(f"✓ {args.portfolio}: {result['previous']} → {result['status']}")
    return 0


def cmd_recapitalize(args) -> int:
    import portfolio_factory as factory
    amount = args.amount if args.cmd == "deposit" else -args.amount
    result = factory.recapitalize(args.portfolio, amount, args.note or "")
    print(f"✓ {result['action']} ${result['amount']:,.2f} — cash now ${result['cash']:,.2f}")
    return 0


def cmd_backup(args) -> int:
    from backup_books import backup_books
    dest = backup_books(portfolio_id=args.portfolio)
    print(f"✓ backed up to {dest}" if dest else "✗ nothing backed up")
    return 0 if dest else 1


def cmd_config(args) -> int:
    """Settings that nothing reads: list them, or remove them from one desk."""
    from config_keys import find_ignored_keys
    from portfolio_registry import get_portfolio_dir

    if args.config_cmd == "ignored":
        desks = [args.desk] if args.desk else _active_portfolio_ids()
        for desk in desks:
            path = get_portfolio_dir(desk) / "config.json"
            if not path.is_file():
                print(f"{desk}: no config.json")
                continue
            found = find_ignored_keys(json.loads(path.read_text()))
            total = sum(item["settings"] for item in found)
            print(f"{desk}: {total} setting(s) in {len(found)} block(s) are ignored")
            for item in found:
                print(f"    {item['path']}  ({item['settings']})  {item['why']}")
        return 0

    from config_prune import PruneRefused, prune_all
    if bool(args.desk) == bool(args.all):
        print("✗ give exactly one of --desk ID or --all")
        return 2
    if args.from_file and (args.apply or args.all):
        print("✗ --from-file is a dry run for one --desk only; it cannot be combined with --apply or --all")
        return 2
    if args.all:
        from portfolio_registry import list_portfolios
        targets = {p.id: get_portfolio_dir(p.id) / "config.json"
                   for p in list_portfolios(active_only=False)}
        targets = {d: p for d, p in targets.items() if p.is_file()}
        if not targets:
            print("✗ no desk configs found")
            return 1
    else:
        targets = {args.desk: Path(args.from_file) if args.from_file
                   else get_portfolio_dir(args.desk) / "config.json"}
    try:
        results = prune_all(targets, apply=args.apply)
    except PruneRefused as exc:
        print(f"✗ {exc}")
        return 1
    verb = "removed" if args.apply else "would remove"
    for desk, plan, backup in results:
        if not plan.removed:
            print(f"{desk}: nothing to remove")
            continue
        print(f"{desk}: {verb} {plan.settings} setting(s) in {len(plan.removed)} block(s)")
        for item in plan.removed:
            print(f"    {item['path']}  ({item['settings']})")
        print("    values that are read: unchanged (checked)")
        if args.apply:
            print(f"✓ rewritten atomically; backup copy: {backup}")
    if not args.apply:
        print("dry run: nothing was written. Re-run with --apply to remove them.")
    return 0


def _print_plan(plan: dict) -> None:
    import talk_plan
    print(json.dumps({k: plan[k] for k in plan if k != "retired"}, indent=2))
    print()
    print("The next Analyze (full mode) will see:")
    print(talk_plan.operator_plan_block(plan, mode="full"))


def cmd_plan(args) -> int:
    """Talk First plans by hand: the desk's next Analyze is steered by the active plan."""
    import talk_plan
    pid = args.id
    try:
        if args.plan_cmd == "show":
            try:
                active = talk_plan.read_active(pid)
            except talk_plan.PlanUnreadable as exc:
                print(f"✗ the active plan cannot be read: {exc}")
                print("  `mcr plan set` replaces it.")
                return 1
            if active:
                print(f"{pid}: a plan is waiting for the next Analyze ({active['plan_id']})")
                _print_plan(active)
                return 0
            old = talk_plan.reusable(pid)
            if old:
                r = old.get("retired") or {}
                print(f"{pid}: no plan waiting. The last plan ({old['plan_id']}) was "
                      f"{r.get('event')} at {r.get('at')}; `mcr plan reactivate {pid}` uses it again.")
            else:
                print(f"{pid}: no plan waiting")
            return 0
        if args.plan_cmd == "set":
            if not args.file:
                print("✗ give --file plan.json ({\"limits\": [...], \"goals\": [...], \"notes\": \"...\"})")
                return 2
            items = json.loads(Path(args.file).read_text())
            plan = talk_plan.approve(pid, items)
            print(f"✓ {pid}: plan {plan['plan_id']} approved; it steers the next Analyze")
            _print_plan(plan)
            return 0
        if args.plan_cmd == "withdraw":
            active = talk_plan.read_active(pid)
            if not active:
                print(f"✗ {pid}: no plan is waiting")
                return 1
            if not talk_plan.withdraw(pid, active["plan_id"]):
                print(f"✗ {pid}: the plan changed while withdrawing; run `mcr plan show {pid}`")
                return 1
            print(f"✓ {pid}: plan {active['plan_id']} withdrawn")
            return 0
        if args.plan_cmd == "reactivate":
            old = talk_plan.reusable(pid)
            if not old:
                print(f"✗ {pid}: no used or withdrawn plan to use again (or a plan is waiting)")
                return 1
            plan = talk_plan.reactivate(pid, old["plan_id"])
            print(f"✓ {pid}: plan {old['plan_id']} is waiting again as {plan['plan_id']}")
            _print_plan(plan)
            return 0
    except (talk_plan.PlanInvalid, talk_plan.PlanConflict, talk_plan.PlanUnreadable,
            json.JSONDecodeError, OSError) as exc:
        print(f"✗ {exc}")
        return 1
    return 2


def cmd_ledger(args) -> int:
    """Add the declared columns a desk's transactions.csv lacks (dry run unless --apply)."""
    from ledger_normalize import NormalizeRefused, normalize_desk, plan_normalize
    from portfolio_registry import get_portfolio_dir
    from schema import TRANSACTION_COLUMNS

    if bool(args.desk) == bool(args.all):
        print("✗ give exactly one of --desk ID or --all")
        return 2
    if args.all and args.apply:
        print("✗ --all is a dry run only; apply one desk at a time with --desk ID --apply")
        return 2
    if args.all:
        from portfolio_registry import list_portfolios
        desks = [p.id for p in list_portfolios(active_only=False)]
    else:
        desks = [args.desk]

    refused = 0
    for desk in desks:
        # The same root as the desk lock (MCR_DATA_DIR, resolved per call).
        path = get_portfolio_dir(desk) / "transactions.csv"
        if not path.is_file():
            print(f"{desk}: no transactions.csv")
            continue
        try:
            plan, backup = (normalize_desk(desk, path, apply=True) if args.apply
                            else (plan_normalize(desk, path), None))
        except NormalizeRefused as exc:
            print(f"✗ {exc}")
            refused += 1
            continue
        if not plan.changes:
            order = ("" if [c for c in plan.columns_before if c in TRANSACTION_COLUMNS]
                     == [c for c in TRANSACTION_COLUMNS if c in plan.columns_before]
                     else "; column order differs from the declared order, which is harmless and left alone")
            print(f"{desk}: nothing to add — all {len(TRANSACTION_COLUMNS)} declared columns present "
                  f"({plan.rows} rows){order}")
            continue
        verb = "added" if args.apply else "would add"
        print(f"{desk}: {verb} {len(plan.columns_to_add)} column(s) to {plan.rows} row(s): "
              + ", ".join(plan.columns_to_add))
        for check in plan.checks:
            print(f"    ✓ {check}")
        if args.apply:
            print(f"    ✓ rewritten atomically under the desk lock; backup copy: {backup}")
    if not args.apply:
        print("dry run: nothing was written. Re-run with --desk ID --apply to make the change.")
    return 1 if refused else 0


def cmd_bench(args) -> int:
    """Shadow bench: grade menus, PM picks, and the unbought board vs SPY."""
    import json as _json
    from shadow_bench import run_bench, run_bench_all
    if args.portfolio:
        rep = run_bench(args.portfolio, lookback_days=args.days)
        print(_json.dumps(rep["summary"], indent=2))
    else:
        for pid, summary in run_bench_all(lookback_days=args.days).items():
            print(f"\n═══ {pid} ═══")
            print(_json.dumps(summary, indent=2))
    return 0


def cmd_factors(args) -> int:
    """Which factors still predict? Measured IC vs forward benchmark-relative
    returns. INVERTED means high scorers on that factor underperformed low ones,
    and any candidate gate on it is suspended until it recovers."""
    from factor_efficacy import compute_efficacy, load_efficacy

    if args.portfolio:
        ids = [args.portfolio]
    else:
        ids = _active_portfolio_ids()

    for pid in ids:
        print(f"\n═══ {pid} ═══")
        rep = compute_efficacy(pid, lookback_days=args.days) if args.refresh else load_efficacy(pid)
        if not rep:
            print("  no report yet — run with --refresh")
            continue
        cov = ""
        if rep.get("tickers_requested"):
            cov = f", {rep.get('tickers_priced', 0)}/{rep['tickers_requested']} tickers priced"
        flags = []
        if rep.get("stale"):
            flags.append("STALE")
        if rep.get("degraded"):
            flags.append("DEGRADED")
        print(f"  {rep.get('n_observations', 0):,} obs over {rep.get('lookback_days')}d "
              f"vs {rep.get('benchmark')}{cov}"
              + (f"  [{', '.join(flags)}]" if flags else ""))
        for name, f in sorted(rep.get("factors", {}).items(),
                              key=lambda kv: -(kv[1].get("ic_mean") if kv[1].get("ic_mean") is not None else -9)):
            ic = f.get("ic_mean")
            ic_s = f"{ic:+.3f}" if ic is not None else "  n/a"
            top, bot = f.get("top_decile_alpha"), f.get("bottom_decile_alpha")
            spread = f"  top {top:+.1f}% / bottom {bot:+.1f}%" if top is not None and bot is not None else ""
            print(f"  {name:<15} IC {ic_s}  {f.get('verdict', '?'):<11}{spread}")
    return 0


# ── mandate gate ──────────────────────────────────────────────────────────────

def cmd_mandate(args) -> int:
    import mandate_gate
    if args.mandate_cmd == "judge":
        return mandate_gate.cli_judge(args.desk, yes=args.yes)
    return mandate_gate.cli_status(args.desk)


# ── parser ────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mcr", description="MicroCapRebuilder command surface")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="refresh prices + snapshot; scan watchlist if stale")
    f.add_argument("--portfolio")
    f.add_argument("--scan", action="store_true", help="force a watchlist scan")
    f.add_argument("--books-only", action="store_true", help="prices+snapshot only, never scan")
    f.add_argument("--scan-only", action="store_true", help="watchlist scan only, don't touch books")
    f.set_defaults(fn=cmd_fetch)

    a = sub.add_parser("analyze", help="run AI analysis through the shared guarded path")
    a.add_argument("--portfolio")
    a.add_argument("--all", action="store_true")
    a.add_argument("--mode", default="full", choices=["full", "buys_only", "sells_only"])
    a.add_argument("--force", action="store_true", help="bypass the 60s result cache")
    a.add_argument("--no-refresh", action="store_true", help="skip stale-watchlist refresh")
    a.set_defaults(fn=cmd_analyze)

    ap = sub.add_parser("approve", help="review + execute pending AI proposals (human gate)")
    ap.add_argument("--portfolio")
    ap.add_argument("--mode", default="full", choices=["full", "buys_only", "sells_only"])
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument(
        "--proposal-ids",
        help="cherry-pick: comma-separated immutable proposal IDs to execute",
    )
    selection.add_argument(
        "--tickers",
        help="convenience filter: execute every pending proposal for these tickers",
    )
    ap.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    ap.add_argument("--allow-closed", dest="allow_closed", action="store_true",
                    help="permit off-session execution: fresh minute quotes in "
                         "pre/post-market, timestamped last observation when closed")
    ap.set_defaults(fn=cmd_approve)

    t = sub.add_parser("trade", help="manual buy/sell through the guarded money path")
    t.add_argument("side", choices=["buy", "sell"])
    t.add_argument("ticker")
    t.add_argument("--portfolio", required=True)
    t.add_argument("--dollars", type=float)
    t.add_argument("--shares", type=int)
    t.add_argument("--all-shares", action="store_true")
    t.add_argument("--stop", type=float, help="override default stop price")
    t.add_argument("--target", type=float, help="override default target price")
    t.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    t.set_defaults(fn=cmd_trade)

    co = sub.add_parser("correct", help="book an approved sale that never executed, or move a booked sale, at a past time and price")
    co.add_argument("side", choices=["sell"])
    co.add_argument("ticker")
    co.add_argument("--portfolio", required=True)
    co.add_argument("--price", type=float, required=True, help="the price the sale should have filled at")
    co.add_argument("--at", required=True, help="when it should have filled, ISO time (ET), e.g. 2026-10-24T18:38:28")
    co.add_argument("--note", required=True, help="why it is being recorded now")
    co.add_argument("--replaces", help="transaction id of a booked full sale to move to --at/--price instead")
    co.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    co.set_defaults(fn=cmd_correct)

    s = sub.add_parser("status", help="books, freshness, pending proposals, backup age")
    s.add_argument("--portfolio")
    s.set_defaults(fn=cmd_status)

    v = sub.add_parser("verify", help="ledger↔positions reconciliation")
    v.add_argument("--portfolio")
    v.set_defaults(fn=cmd_verify)

    dr = sub.add_parser("doctor", help="fleet scan-health; non-zero exit if any desk degraded/stalled")
    dr.add_argument("--portfolio", help="one desk (default: all active)")
    dr.add_argument("--no-cache-audit", action="store_true",
                    help="skip the fundamentals-cache histogram (Stage 0)")
    dr.set_defaults(fn=cmd_doctor)

    sb = sub.add_parser("bench", help="shadow bench: grade menus, PM picks, unbought board vs SPY")
    sb.add_argument("--portfolio", help="one desk (default: all active)")
    sb.add_argument("--days", type=int, default=30)
    sb.set_defaults(fn=cmd_bench)

    fx = sub.add_parser("factors", help="measured factor efficacy: which factors still predict")
    fx.add_argument("--portfolio", help="one desk (default: all active)")
    fx.add_argument("--days", type=int, default=45)
    fx.add_argument("--refresh", action="store_true", help="recompute instead of reading the last report")
    fx.set_defaults(fn=cmd_factors)

    jr = sub.add_parser("journal", help="journal finalization recovery")
    jr.add_argument("action", choices=["finalize", "pending"],
                    help="finalize: drain pending write-ups; pending: show them")
    jr.add_argument("--portfolio", "-p", help="desk id (default: all active)")
    jr.add_argument("--consolidate", action="store_true",
                    help="commit a machine-composed journal absorbing every "
                         "pending record (no model call) — the escape hatch "
                         "when narrative finalization keeps failing")
    jr.set_defaults(fn=cmd_journal)

    b = sub.add_parser("backup", help="snapshot the book files now")
    b.add_argument("--portfolio")
    b.set_defaults(fn=cmd_backup)

    cf = sub.add_parser("config", help="settings that nothing reads: list or prune")
    cfsub = cf.add_subparsers(dest="config_cmd", required=True)
    ci = cfsub.add_parser("ignored", help="list the ignored settings (default: all active desks)")
    ci.add_argument("--desk")
    ci.set_defaults(fn=cmd_config)
    cp = cfsub.add_parser("prune", help="remove a desk's ignored settings (dry run unless --apply)")
    cp.add_argument("--desk")
    cp.add_argument("--all", action="store_true",
                    help="every desk in the registry: all must pass the dry-run checks before any is written")
    cp.add_argument("--apply", action="store_true",
                    help="rewrite the config (locked, backed up, atomic); default is a dry run")
    cp.add_argument("--from-file", help="dry run against a copy of a config file instead of the desk's own")
    cp.set_defaults(fn=cmd_config)

    pl = sub.add_parser("plan", help="Talk First run plan for a desk's next Analyze")
    plsub = pl.add_subparsers(dest="plan_cmd", required=True)
    for verb, hlp in (("show", "the active plan and the block the PM will see"),
                      ("set", "approve a plan from a JSON file (replaces the active plan)"),
                      ("withdraw", "drop the active plan"),
                      ("reactivate", "use the last used or withdrawn plan again")):
        pv = plsub.add_parser(verb, help=hlp)
        pv.add_argument("id", help="portfolio id")
        if verb == "set":
            pv.add_argument("--file", help='{"limits": [{"text", "tickers"}], "goals": [...], "notes": "..."}')
        pv.set_defaults(fn=cmd_plan)

    lg = sub.add_parser("ledger", help="transactions.csv upkeep")
    lgsub = lg.add_subparsers(dest="ledger_cmd", required=True)
    ln = lgsub.add_parser("normalize", help="add the declared columns a ledger lacks (dry run unless --apply)")
    ln.add_argument("--desk")
    ln.add_argument("--all", action="store_true", help="dry-run every desk in the registry")
    ln.add_argument("--apply", action="store_true",
                    help="rewrite the ledger (locked, backed up, atomic, verified); needs --desk")
    ln.set_defaults(fn=cmd_ledger)

    md = sub.add_parser("mandate", help="mandate gate: judge a desk's companies against its DNA")
    mdsub = md.add_subparsers(dest="mandate_cmd", required=True)
    mj = mdsub.add_parser("judge", help="full pass: show the estimate; --yes starts it (paid)")
    mj.add_argument("desk")
    mj.add_argument("--yes", action="store_true", help="run the pass and spend the money")
    mj.set_defaults(fn=cmd_mandate)
    ms_ = mdsub.add_parser("status", help="verdict counts, last pass, today's spend")
    ms_.add_argument("desk")
    ms_.set_defaults(fn=cmd_mandate)

    c = sub.add_parser("create", help="hire a PM: mandate → interview → atomic birth")
    c.add_argument("id", help="portfolio id (kebab-case)")
    c.add_argument("--capital", type=float, required=True)
    c.add_argument("--mandate", help="the DNA, inline")
    c.add_argument("--mandate-file", help="read the DNA from a file")
    c.add_argument("--name", help="display name (default: interview suggests one)")
    c.add_argument("--incubate", action="store_true", help="analyze-only until promoted")
    c.add_argument("--no-day-zero", action="store_true", help="skip the first scan")
    c.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    c.set_defaults(fn=cmd_create)

    fk = sub.add_parser("fork", help="new desk from a parent (inherits learned weights)")
    fk.add_argument("parent", help="parent portfolio id")
    fk.add_argument("id", help="new portfolio id")
    fk.add_argument("--capital", type=float, required=True)
    fk.add_argument("--tweak", help="mandate amendment for the fork")
    fk.add_argument("--active", action="store_true", help="born active (default: incubating)")
    fk.add_argument("--no-day-zero", action="store_true")
    fk.set_defaults(fn=cmd_fork)

    for verb, hlp in (("promote", "incubating → active"), ("pause", "stop the desk"),
                      ("resume", "paused → active"), ("retire", "retire the desk")):
        lv = sub.add_parser(verb, help=hlp)
        lv.add_argument("--portfolio", required=True)
        lv.set_defaults(fn=cmd_lifecycle)

    for verb in ("deposit", "withdraw"):
        rc = sub.add_parser(verb, help=f"{verb} capital as a ledger event")
        rc.add_argument("--portfolio", required=True)
        rc.add_argument("--amount", type=float, required=True)
        rc.add_argument("--note")
        rc.set_defaults(fn=cmd_recapitalize)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
