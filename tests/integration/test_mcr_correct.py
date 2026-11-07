"""
mcr correct — record an approved sale that never executed (2026-10-26: a
MAX2 PBR-A sale approved Saturday was cut off by a deploy, and the stock fell
17% at Monday's open).

Law under test: the correction sells the whole position at the stated past
time and price through the same locked ledger path, says in the ledger that it
is a correction and why, keeps the books reconciled, and refuses anything that
would rewrite the future or predate the buy.
"""
from datetime import datetime, timedelta

import pandas as pd

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _run(argv):
    import mcr
    return mcr.main(argv)


def _bought(seed_portfolio, mock_yfinance, mock_public_com):
    mock_yfinance.prices = {"PBRA": 21.68}
    mock_public_com.prices = {"PBRA": 21.68}
    sp = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    assert _run(["trade", "buy", "PBRA", "--portfolio", sp.portfolio_id, "--shares", "1000", "--yes"]) == 0
    return sp


def test_correction_sells_at_the_stated_time_and_price(seed_portfolio, mock_yfinance, mock_public_com):
    sp = _bought(seed_portfolio, mock_yfinance, mock_public_com)
    held = int(pd.read_csv(sp.positions_path()).set_index("ticker").loc["PBRA", "shares"])
    bought = pd.read_csv(sp.transactions_path()).iloc[-1]
    cash_before = 100_000.0 - float(bought["total_value"])
    at = datetime.now().replace(microsecond=0)
    mock_yfinance.prices = {"PBRA": 18.00}  # the live price must not be used

    rc = _run(["correct", "sell", "PBRA", "--portfolio", sp.portfolio_id, "--price", "23.53",
               "--at", at.isoformat(), "--note", "approved sale cut off by a deploy", "--yes"])
    assert rc == 0

    txns = pd.read_csv(sp.transactions_path())
    sale = txns[(txns["ticker"] == "PBRA") & (txns["action"] == "SELL")].iloc[0]
    assert sale["price"] == 23.53 and int(sale["shares"]) == held
    assert str(sale["date"]).startswith(at.isoformat()[:16])
    assert sale["reason"] == "CORRECTION: approved sale cut off by a deploy"
    assert "PBRA" not in set(pd.read_csv(sp.positions_path())["ticker"])

    from portfolio_state import load_portfolio_state
    assert abs(load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id).cash
               - (cash_before + held * 23.53)) < 0.01
    from verify_ledger import verify_portfolio
    assert verify_portfolio(sp.portfolio_id) == []


def test_correction_refuses_the_future_and_the_time_before_the_buy(seed_portfolio, mock_yfinance, mock_public_com):
    sp = _bought(seed_portfolio, mock_yfinance, mock_public_com)
    before = pd.read_csv(sp.transactions_path())
    future = (datetime.now() + timedelta(days=1)).isoformat(timespec="seconds")
    too_early = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
    for at in (future, too_early, "not-a-time"):
        rc = _run(["correct", "sell", "PBRA", "--portfolio", sp.portfolio_id, "--price", "23.53",
                   "--at", at, "--note", "x", "--yes"])
        assert rc == 2, at
    pd.testing.assert_frame_equal(pd.read_csv(sp.transactions_path()), before)


# ── moving a booked sale, and restating the equity history ─────────────────
# 2026-10-27: MAX2's PENG sale was approved for the Oct 12 close but the
# commit failed offline; it was finally booked Oct 22 at $52.90. `--replaces`
# moves that booked full sale in place, and every correction restates the
# saved daily snapshots so the equity curve agrees with the ledger.

def _snaps(rows):
    return pd.DataFrame(rows, columns=["date", "cash", "positions_value", "total_equity",
                                       "day_pnl", "day_pnl_pct", "benchmark_value"])


def test_history_gives_back_the_held_value_then_the_proceeds_difference():
    import mcr
    shares, price = 100, 79.0
    closes = [("2026-10-09", 76.0), ("2026-10-12", 79.0), ("2026-10-14", 67.0), ("2026-10-22", 52.0)]
    snaps = _snaps([
        ["2026-10-09", 1000.0, 7600.0, 8600.0, 0.0, 0.0, 1.0],     # before the sale: untouched
        ["2026-10-12", 1000.0, 7900.0, 8900.0, 300.0, 3.49, 1.0],  # sold at the close: no change
        ["2026-10-14", 1000.0, 6700.0, 7700.0, -1200.0, -13.48, 1.0],
        ["2026-10-22", 6290.0, 0.0, 6290.0, -1410.0, -18.31, 1.0],  # the booked sale (@ 52.90)
        ["2026-10-23", 6290.0, 0.0, 6290.0, 0.0, 0.0, 1.0],
    ])
    out, changes = mcr.correct_history(snaps, shares, price, datetime(2026, 10, 12, 16), closes,
                                       old_date="2026-10-22", old_total=5290.0)
    eq = dict(zip(out["date"], out["total_equity"]))
    assert eq["2026-10-09"] == 8600.0 and eq["2026-10-12"] == 8900.0
    assert eq["2026-10-14"] == 8900.0                       # 7700 − 6700 held + 7900 proceeds
    assert eq["2026-10-22"] == eq["2026-10-23"] == 8900.0   # 6290 + (7900 − 5290)
    row = out.set_index("date").loc["2026-10-14"]
    assert (row["cash"], row["positions_value"], row["day_pnl"]) == (8900.0, 0.0, 0.0)
    assert out.set_index("date").loc["2026-10-23", "day_pnl"] == 0.0   # a flat shift moves no day
    assert out["benchmark_value"].tolist() == snaps["benchmark_value"].tolist()
    sold = out.set_index("date").loc["2026-10-12"]             # same equity, now held as cash
    assert (sold["cash"], sold["positions_value"], sold["day_pnl"]) == (8900.0, 0.0, 300.0)
    assert [c[0] for c in changes] == ["2026-10-12", "2026-10-14", "2026-10-22", "2026-10-23"]


def test_history_for_an_unbooked_sale_values_a_weekend_row_at_the_prior_close():
    import mcr
    snaps = _snaps([["2026-10-23", 0.0, 2353.0, 2353.0, 0.0, 0.0, 1.0],
                    ["2026-10-25", 0.0, 2353.0, 2353.0, 0.0, 0.0, 1.0]])
    out, _ = mcr.correct_history(snaps, 100, 23.50, datetime(2026, 10, 24, 18, 38), [("2026-10-23", 23.53)])
    row = out.set_index("date").loc["2026-10-25"]
    assert (row["cash"], row["positions_value"], row["total_equity"], row["day_pnl"]) == (2350.0, 0.0, 2350.0, -3.0)
    assert out.set_index("date").loc["2026-10-23", "total_equity"] == 2353.0


def test_history_refuses_to_guess_a_missing_close():
    import mcr, pytest
    snaps = _snaps([["2026-10-14", 0.0, 1.0, 1.0, 0.0, 0.0, 1.0]])
    with pytest.raises(ValueError, match="no close"):
        mcr.correct_history(snaps, 1, 1.0, datetime(2026, 10, 12, 16), [])


def test_replaces_moves_the_booked_sale_and_restates_history(seed_portfolio, mock_yfinance, mock_public_com, monkeypatch):
    import mcr
    sp = _bought(seed_portfolio, mock_yfinance, mock_public_com)
    held = int(pd.read_csv(sp.positions_path()).set_index("ticker").loc["PBRA", "shares"])
    mock_yfinance.prices = {"PBRA": 15.00}
    mock_public_com.prices = {"PBRA": 15.00}
    assert _run(["trade", "sell", "PBRA", "--portfolio", sp.portfolio_id, "--shares", str(held), "--yes"]) == 0
    txns = pd.read_csv(sp.transactions_path())
    buy_i = txns.index[(txns["ticker"] == "PBRA") & (txns["action"] == "BUY")][0]
    sell_i = txns.index[(txns["ticker"] == "PBRA") & (txns["action"] == "SELL")][0]
    txns.loc[buy_i, "date"], txns.loc[sell_i, "date"] = "2026-10-07T12:57:27", "2026-10-22T13:15:20"
    txns.to_csv(sp.transactions_path(), index=False)
    old_total, sale_id = float(txns.loc[sell_i, "total_value"]), str(txns.loc[sell_i, "transaction_id"])
    from data_files import get_daily_snapshots_file
    cash_after = 100_000.0 - float(txns.loc[buy_i, "total_value"]) + old_total
    _snaps([["2026-10-14", 1.0, held * 18.0, 1.0 + held * 18.0, 0.0, 0.0, 1.0],
            ["2026-10-23", cash_after, 0.0, cash_after, 0.0, 0.0, 1.0]]).assign(regular_session_pnl=-1.0).to_csv(
        get_daily_snapshots_file(sp.portfolio_id), index=False)
    monkeypatch.setattr(mcr, "_closes_by_day", lambda t, since: [("2026-10-12", 25.0), ("2026-10-14", 18.0)])

    rc = _run(["correct", "sell", "PBRA", "--portfolio", sp.portfolio_id, "--price", "25.00",
               "--at", "2026-10-12T16:00:00", "--replaces", sale_id, "--note", "approved, commit failed offline", "--yes"])
    assert rc == 0

    txns = pd.read_csv(sp.transactions_path())
    sales = txns[(txns["ticker"] == "PBRA") & (txns["action"] == "SELL")]
    assert len(sales) == 1                                   # moved, not duplicated
    sale = sales.iloc[0]
    assert str(sale["transaction_id"]) == sale_id and sale["date"] == "2026-10-12T16:00:00"
    assert sale["price"] == 25.0 and int(sale["shares"]) == held
    assert sale["reason"] == "CORRECTION (was 2026-10-22T13:15:20 @ 15.00): approved, commit failed offline"
    gain = held * 25.0 - old_total
    from portfolio_state import load_portfolio_state
    assert abs(load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id).cash - (cash_after + gain)) < 0.01
    snaps = pd.read_csv(get_daily_snapshots_file(sp.portfolio_id)).set_index("date")
    assert abs(snaps.loc["2026-10-14", "total_equity"] - (1.0 + held * 25.0)) < 0.01
    # A restated day's saved session number is out of date, so it goes blank (Home then uses day_pnl).
    assert snaps["regular_session_pnl"].isna().all()
    assert abs(snaps.loc["2026-10-23", "total_equity"] - (cash_after + gain)) < 0.01
    backups = list(get_daily_snapshots_file(sp.portfolio_id).parent.glob("*.precorrection.csv"))
    assert {b.name.split(".")[0] for b in backups} == {"transactions", "daily_snapshots"}
    from verify_ledger import verify_portfolio
    assert verify_portfolio(sp.portfolio_id) == []


def test_replaces_refuses_a_partial_sale_a_later_time_and_a_wrong_ticker(seed_portfolio, mock_yfinance, mock_public_com):
    sp = _bought(seed_portfolio, mock_yfinance, mock_public_com)
    held = int(pd.read_csv(sp.positions_path()).set_index("ticker").loc["PBRA", "shares"])
    assert _run(["trade", "sell", "PBRA", "--portfolio", sp.portfolio_id, "--shares", str(held // 2), "--yes"]) == 0
    txns = pd.read_csv(sp.transactions_path())
    sale_id = str(txns.iloc[-1]["transaction_id"])
    before = txns.copy()
    for argv, want in (
        (["PBRA", "--at", (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")], 1),   # still held
        (["XYZ", "--at", datetime.now().isoformat(timespec="seconds")], 1),                             # wrong ticker
        (["PBRA", "--replaces", "nope", "--at", datetime.now().isoformat(timespec="seconds")], 1),       # unknown id
    ):
        ticker, *rest = argv
        if "--replaces" not in rest:
            rest += ["--replaces", sale_id]
        rc = _run(["correct", "sell", ticker, "--portfolio", sp.portfolio_id, "--price", "1", "--note", "x", "--yes", *rest])
        assert rc == want, argv
    pd.testing.assert_frame_equal(pd.read_csv(sp.transactions_path()), before)
