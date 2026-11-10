"""A session's saved row is that session's official close (session_rows).

2026-11-09: the 16:15 Update's after-hours trades and provisional closes stayed in the
daily rows, so day P&L, the equity curve and everything built from the rows were wrong on
most days since 2026-10-26 (MAX 2026-11-03 saved 24,879.49 below its official close).
Every test here runs against a real, isolated bar store.
"""
import json
from datetime import date

import pandas as pd
import pytest

import market_store
import session_pnl
import session_rows

START = 10_000.0
SESSIONS = ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09"]
AAA = {"2026-11-03": 10.0, "2026-11-04": 11.0, "2026-11-05": 12.0, "2026-11-06": 12.5, "2026-11-09": 13.0}


@pytest.fixture(autouse=True)
def _fresh_session_cache():
    session_pnl._session_cache.clear()
    yield
    session_pnl._session_cache.clear()


def put_bars(closes: dict, ticker: str, split: dict = None):
    split = split or {}
    market_store.write_bars(pd.DataFrame([
        {"ticker": ticker, "date": d, "open": c, "high": c, "low": c, "close": c, "adj_close": c,
         "volume": 1000, "dividend": 0.0, "split_factor": split.get(d, 1.0), "source": "test",
         "ingested_at": pd.Timestamp(d) + pd.Timedelta(hours=17, minutes=5)}
        for d, c in closes.items()
    ]))


def market(days=SESSIONS, aaa=None, **others):
    """Bars for a filler ticker on every session (the store's calendar) plus the given ones."""
    put_bars({d: 1.0 for d in days}, "ZZZ")
    put_bars(aaa if aaa is not None else {d: c for d, c in AAA.items() if d in days}, "AAA")
    for ticker, closes in others.items():
        put_bars(closes, ticker)


def txn(when, ticker, action, shares, price):
    return {"transaction_id": f"{ticker}-{when}", "date": when, "ticker": ticker, "action": action,
            "shares": shares, "price": price, "total_value": round(shares * price, 2)}


def deposit(when, amount):
    return {"transaction_id": f"dep-{when}", "date": when, "ticker": "CASH", "action": "DEPOSIT",
            "shares": 0, "price": 0, "total_value": amount}


def row(day, cash, value, day_pnl=0.0, pct=0.0, session=None):
    out = {"date": day, "cash": cash, "positions_value": value, "total_equity": round(cash + value, 2),
           "day_pnl": day_pnl, "day_pnl_pct": pct, "benchmark_value": 7000.0}
    if session is not None:
        out["regular_session_pnl"] = session
    return out


BUY_AAA = txn("2026-11-03T10:00:00", "AAA", "BUY", 100, 10.0)


def restate(rows, ledger):
    new, results = session_rows.restate(pd.DataFrame(rows), pd.DataFrame(ledger), START)
    return new.set_index("date"), {r.date: r for r in results}


def test_an_after_hours_mark_at_1615_never_reaches_the_session_row():
    market()
    # The 16:15 Update marked AAA at an after-hours 11.60; the official close is 11.00.
    rows = [row("2026-11-03", 9000.0, 1000.0), row("2026-11-04", 9000.0, 1160.0, 160.0, 1.6, 160.0)]

    new, results = restate(rows, [BUY_AAA])

    assert results["2026-11-04"].status == "changed"
    assert new.loc["2026-11-04", "positions_value"] == 1100.0
    assert new.loc["2026-11-04", "total_equity"] == 10_100.0
    assert new.loc["2026-11-04", "day_pnl"] == 100.0
    assert new.loc["2026-11-04", "day_pnl_pct"] == 1.0
    assert new.loc["2026-11-04", "regular_session_pnl"] == 100.0
    assert new.loc["2026-11-04", "benchmark_value"] == 7000.0  # left as saved


def test_off_session_fills_belong_to_the_next_session_and_move_from_the_fill():
    market(BBB={"2026-11-06": 19.5, "2026-11-09": 22.0})
    ledger = [BUY_AAA,
              txn("2026-11-06T18:30:00", "BBB", "BUY", 10, 20.0),   # Friday evening
              txn("2026-11-07T11:00:00", "BBB", "BUY", 10, 21.0)]   # Saturday
    rows = [row("2026-11-06", 8590.0, 1250.0 + 195.0), row("2026-11-09", 8590.0, 1300.0 + 440.0)]

    new, results = restate(rows, ledger)

    # Friday's row is the book at Friday's close: the 18:30 buy is not in it.
    assert new.loc["2026-11-06", "cash"] == 9000.0
    assert new.loc["2026-11-06", "total_equity"] == 10_250.0
    # Monday: AAA 100 × (13 − 12.5) plus BBB 10 × (22 − 20) and 10 × (22 − 21).
    assert new.loc["2026-11-09", "total_equity"] == 10_330.0
    assert new.loc["2026-11-09", "regular_session_pnl"] == 80.0
    assert new.loc["2026-11-09", "day_pnl"] == 80.0
    # The same figure session_pnl gives a held position, share by share.
    lots = session_pnl.held_lots(pd.DataFrame(ledger), date(2026, 11, 9))
    held = (session_pnl.held_session_change(13.0, 12.5, 13.0, 100, lots["AAA"], date(2026, 11, 9))[0]
            + session_pnl.held_session_change(22.0, 19.5, 22.0, 20, lots["BBB"], date(2026, 11, 9))[0])
    assert round(held, 2) == 80.0


def test_a_holding_with_no_stored_close_leaves_the_row_as_saved():
    market(aaa={d: c for d, c in AAA.items() if d != "2026-11-05"})
    rows = [row("2026-11-04", 9000.0, 1100.0), row("2026-11-05", 9000.0, 1230.0, 130.0, 1.29),
            row("2026-11-06", 9000.0, 1260.0, 30.0, 0.29)]

    new, results = restate(rows, [BUY_AAA])

    assert results["2026-11-05"].status == "refused"
    assert "no stored close on 2026-11-05 for AAA" in results["2026-11-05"].reason
    assert new.loc["2026-11-05", "total_equity"] == 10_230.0
    # The next row is measured from the row as it stands.
    assert new.loc["2026-11-06", "day_pnl"] == 20.0
    # Its session figure needs the refused day's closes, so it is left blank.
    assert pd.isna(new.loc["2026-11-06", "regular_session_pnl"])


def test_a_split_after_the_first_buy_refuses_every_row_holding_it():
    put_bars({d: 1.0 for d in SESSIONS}, "ZZZ")
    put_bars(AAA, "AAA", split={"2026-11-05": 0.5})
    rows = [row("2026-11-04", 9000.0, 1100.0), row("2026-11-05", 9000.0, 1200.0, 100.0, 0.99)]

    _new, results = restate(rows, [BUY_AAA])

    assert {results[d].status for d in results} == {"refused"}
    assert "AAA split on 2026-11-05" in results["2026-11-04"].reason


def test_a_fill_far_from_the_stored_close_refuses_the_rows_holding_it():
    market(CCC={d: 20.0 for d in SESSIONS})
    ledger = [BUY_AAA, txn("2026-11-04T11:00:00", "CCC", "BUY", 10, 50.0)]
    rows = [row("2026-11-03", 9000.0, 1000.0), row("2026-11-04", 8500.0, 1600.0, 100.0, 1.0)]

    _new, results = restate(rows, ledger)

    assert results["2026-11-03"].status == "unchanged"
    assert results["2026-11-04"].status == "refused"
    assert "CCC filled at 50.0000 on 2026-11-04 against a stored close of 20.0000" in results["2026-11-04"].reason


def test_weekend_and_holiday_rows_are_removed_and_skipped_as_the_previous_row():
    days = [d for d in SESSIONS if d != "2026-11-05"]  # nothing traded on Thursday
    market(days=days)
    rows = [row("2026-11-04", 9000.0, 1100.0), row("2026-11-05", 9000.0, 1100.0),
            row("2026-11-06", 9000.0, 1250.0, 150.0, 1.49), row("2026-11-07", 9000.0, 1260.0, 10.0, 0.1),
            row("2026-11-09", 9000.0, 1300.0, 40.0, 0.39)]

    new, results = restate(rows, [BUY_AAA])

    assert results["2026-11-05"].status == "removed"
    assert "market holiday" in results["2026-11-05"].reason
    assert results["2026-11-07"].status == "removed"
    assert list(new.index) == ["2026-11-04", "2026-11-06", "2026-11-09"]
    assert new.loc["2026-11-06", "day_pnl"] == 150.0
    assert new.loc["2026-11-06", "regular_session_pnl"] == 150.0  # from Wednesday's close
    assert new.loc["2026-11-09", "day_pnl"] == 50.0


def test_a_session_not_yet_in_the_store_is_left_pending():
    market(days=SESSIONS[:-1])
    rows = [row("2026-11-06", 9000.0, 1250.0), row("2026-11-09", 9000.0, 1333.0, 83.0, 0.81, 83.0)]

    new, results = restate(rows, [BUY_AAA])

    assert results["2026-11-09"].status == "pending"
    assert new.loc["2026-11-09", "total_equity"] == 10_333.0


def test_a_deposit_is_not_counted_as_profit():
    market()
    ledger = [BUY_AAA, deposit("2026-11-05T09:00:00", 1000.0)]
    rows = [row("2026-11-04", 9000.0, 1100.0), row("2026-11-05", 10_000.0, 1200.0, 1100.0, 10.89)]

    new, _results = restate(rows, ledger)

    assert new.loc["2026-11-05", "total_equity"] == 11_200.0
    assert new.loc["2026-11-05", "day_pnl"] == 100.0
    assert new.loc["2026-11-05", "regular_session_pnl"] == 100.0


def test_restating_restated_rows_changes_nothing():
    market(BBB={"2026-11-06": 19.5, "2026-11-09": 22.0})
    ledger = [BUY_AAA, txn("2026-11-06T18:30:00", "BBB", "BUY", 10, 20.0)]
    rows = [row(d, 9000.0, 999.0) for d in SESSIONS]
    first, _ = session_rows.restate(pd.DataFrame(rows), pd.DataFrame(ledger), START)

    _again, results = session_rows.restate(first, pd.DataFrame(ledger), START)

    assert {r.status for r in results} == {"unchanged"}


# ─── Writing: the ingest's true-up and the restatement tool ──────────────────


@pytest.fixture
def desk(_isolate_data_dir):
    pid = "rows-desk"
    folder = _isolate_data_dir / "portfolios" / pid
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"starting_capital": START}))
    pd.DataFrame([BUY_AAA]).to_csv(folder / "transactions.csv", index=False)
    pd.DataFrame([
        row("2026-11-03", 9000.0, 1000.0),
        row("2026-11-04", 9000.0, 1160.0, 160.0, 1.6),                 # after-hours mark, outside the window
        row("2026-11-05", 9000.0, 1200.0, 40.0, 0.39),
        row("2026-11-06", 9000.0, 1290.0, 90.0, 0.88, 90.0),           # provisional close
        row("2026-11-07", 9000.0, 1290.0),                               # a Saturday Update
        row("2026-11-09", 9000.0, 1300.0, 10.0, 0.1, 10.0),
    ]).to_csv(folder / "daily_snapshots.csv", index=False)
    market()
    return pid, folder


def test_true_up_restates_recent_sessions_once(desk):
    pid, folder = desk

    changed = session_rows.true_up(pid, sessions=2)

    assert [r.date for r in changed] == ["2026-11-06", "2026-11-07", "2026-11-09"]
    saved = pd.read_csv(folder / "daily_snapshots.csv").set_index("date")
    assert saved.loc["2026-11-04", "positions_value"] == 1160.0       # older than the window
    assert saved.loc["2026-11-06", "total_equity"] == 10_250.0
    assert saved.loc["2026-11-06", "regular_session_pnl"] == 50.0
    assert "2026-11-07" not in saved.index
    assert saved.loc["2026-11-09", "day_pnl"] == 50.0
    before = (folder / "daily_snapshots.csv").read_bytes()

    assert session_rows.true_up(pid, sessions=2) == []
    assert (folder / "daily_snapshots.csv").read_bytes() == before


def test_restatement_dry_run_writes_nothing(desk, capsys):
    import restate_snapshots
    pid, folder = desk
    before = {p.name: p.read_bytes() for p in folder.iterdir()}

    restate_snapshots.main(["--portfolio", pid])

    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "2026-11-04  equity 10,160.00 → 10,100.00 (-60.00)" in out
    assert "2026-11-07  REMOVED: not a trading session (weekend)" in out
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_restatement_apply_keeps_the_original_and_touches_only_the_rows(desk):
    import restate_snapshots
    pid, folder = desk
    before = {p.name: p.read_bytes() for p in folder.iterdir()}

    restate_snapshots.main(["--portfolio", pid, "--apply"])

    after = {p.name: p.read_bytes() for p in folder.iterdir() if not p.name.startswith(".")}
    [backup] = [n for n in after if n.endswith(".prerestate.csv")]
    assert after[backup] == before["daily_snapshots.csv"]
    assert {n for n in after if after[n] != before.get(n)} == {"daily_snapshots.csv", backup}
    saved = pd.read_csv(folder / "daily_snapshots.csv").set_index("date")
    assert list(saved.index) == ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-09"]
    assert saved.loc["2026-11-04", "total_equity"] == 10_100.0
    assert saved.loc["2026-11-09", "regular_session_pnl"] == 50.0


def test_the_ingest_survives_a_true_up_failure(monkeypatch):
    import ingest_daily

    def boom():
        raise RuntimeError("books unreadable")

    monkeypatch.setattr(session_rows, "true_up_fleet", boom)
    assert ingest_daily.run_post_ingest_trueup() == {"error": "books unreadable"}


def test_a_refused_row_after_a_restated_one_is_measured_from_it():
    """Day P&L must still add up to the change in equity, or the curve drifts for good
    (MAX 2026-04-07 restated +247,852 with 04-08 refused for a CHSN split)."""
    market(aaa={d: c for d, c in AAA.items() if d != "2026-11-05"})
    rows = [row("2026-11-03", 9000.0, 1000.0), row("2026-11-04", 9000.0, 1160.0, 160.0, 1.6),
            row("2026-11-05", 9000.0, 1230.0, 70.0, 0.69)]

    new, results = restate(rows, [BUY_AAA])

    assert results["2026-11-05"].status == "refused"
    assert new.loc["2026-11-05", "total_equity"] == 10_230.0
    assert new.loc["2026-11-05", "day_pnl"] == 130.0
    assert new.loc["2026-11-05", "day_pnl_pct"] == 1.29
    assert new["day_pnl"].sum() == new["total_equity"].iloc[-1] - new["total_equity"].iloc[0]


def test_a_two_for_one_fill_is_not_comparable():
    """MAX2 bought MNST at 95.42 on 2026-07-22; the store's closes are about 48.6 with no
    split recorded."""
    market(MNST={d: 48.62 for d in SESSIONS})
    ledger = [BUY_AAA, txn("2026-11-04T13:21:00", "MNST", "BUY", 10, 95.42)]
    rows = [row("2026-11-04", 8045.8, 1100.0 + 954.2)]

    _new, results = restate(rows, ledger)

    assert results["2026-11-04"].status == "refused"
    assert "MNST filled at 95.4200" in results["2026-11-04"].reason
