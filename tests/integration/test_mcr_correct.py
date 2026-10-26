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
