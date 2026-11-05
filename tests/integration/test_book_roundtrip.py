"""Reading and rewriting realistic books gives back the same bytes.

The text below is synthetic, shaped like what the desks write: blank columns,
whole numbers beside decimals, JSON with commas and quotes, a sell with no
levels, a capital move. Nothing here reads a real book.
"""
from schema import DAILY_SNAPSHOT_COLUMNS, POSITION_COLUMNS, TRANSACTION_COLUMNS

POSITIONS = (
    ",".join(POSITION_COLUMNS) + "\n"
    "ABC,120,14.37,15.42,1850.4,126.0,7.31,12.93,18.68,2026-09-14,-24.0,-1.28,15.88,Energy,13.25,trailing\n"
    "XYZW,7,212.5,198.05,1386.35,-101.15,-6.8,191.25,276.25,2026-10-01T10:31:07,0.0,0.0,214.0,,191.25,fixed\n"
    "NEWT,1500,0.87,0.91,1365.0,60.0,4.6,0.78,1.13,2026-11-03,,,0.91,Health Care,,\n"
)
TRANSACTIONS = (
    ",".join(TRANSACTION_COLUMNS) + "\n"
    'dep00001,2026-01-02T09:00:00,CASH,DEPOSIT,0,0.0,,250000.0,,,top up,,,,,,,,,\n'
    'a1b2c3d4,2026-09-14T10:02:11,ABC,BUY,120,14.37,14.35,1724.4,12.93,18.68,SIGNAL,BULL,71.5,'
    '"{""momentum"": 65, ""volatility"": 72.5}",1.0,'
    '"{""ai_decision"": ""BUY"", ""ai_reasoning"": ""fits, cleanly; \\""strong\\"" tape — ok"", ""regime"": ""BULL""}",'
    'f0e1d2c3b4a5968778695a4b3c2d1e0f,max_20260914_100000_ab12,HOT,412.75\n'
    'e5f6a7b8,2026-10-01T10:31:07,XYZW,BUY,7,212.5,212.5,1487.5,191.25,276.25,MANUAL,SIDEWAYS,,,,,,,,\n'
    'c9d0e1f2,2026-10-20T15:44:59,OLD,SELL,50,3.1,3.12,155.0,,,STOP_LOSS,BEAR,,,,,9a8b7c6d,max_20261020_150000_cd34,,\n'
    'wd000001,2026-10-31T12:00:00,CASH,WITHDRAW,0,0.0,,1000.5,,,RECAPITALIZE,,,,,,,,,\n'
)
SNAPSHOTS = (
    ",".join(DAILY_SNAPSHOT_COLUMNS) + "\n"
    "2026-10-30,246000.25,4100.0,250100.25,0.0,0.0,\n"
    "2026-11-02,245000.75,4601.75,249602.5,-497.75,-0.2,2901.37\n"
    "2026-11-03,244999.0,4601.75,249600.75,-1.75,-0.0,2899.5\n"
)


def _desk(seed_portfolio):
    desk = seed_portfolio()
    desk.positions_path().write_text(POSITIONS)
    desk.transactions_path().write_text(TRANSACTIONS)
    desk.daily_snapshots_path().write_text(SNAPSHOTS)
    return desk


def test_loading_and_writing_each_book_changes_no_byte(seed_portfolio):
    from portfolio_state import load_portfolio_state

    desk = _desk(seed_portfolio)
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    assert state.positions.to_csv(index=False) == POSITIONS
    assert state.transactions.to_csv(index=False) == TRANSACTIONS
    assert state.snapshots.to_csv(index=False) == SNAPSHOTS


def test_the_writers_leave_the_rows_they_do_not_touch_alone(seed_portfolio):
    from portfolio_state import load_portfolio_state, save_positions, save_transactions_batch

    desk = _desk(seed_portfolio)
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    save_positions(state)
    assert desk.positions_path().read_text() == POSITIONS

    save_transactions_batch(state, [{
        "transaction_id": "new00001", "date": "2026-11-04T10:00:00", "ticker": "ABC", "action": "SELL",
        "shares": 20, "price": 15.5, "decision_price": None, "total_value": 310.0, "reason": "SIGNAL",
    }])
    written = desk.transactions_path().read_text()
    assert written.startswith(TRANSACTIONS)
    assert written[len(TRANSACTIONS):].startswith("new00001,2026-11-04T10:00:00,ABC,SELL,20,15.5,,310.0,,,SIGNAL,")


def test_cash_from_the_ledger_is_exact_to_the_cent(seed_portfolio):
    from portfolio_state import load_portfolio_state

    desk = _desk(seed_portfolio)
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    # 1,000,000 + 250,000 deposit - 1,000.50 withdrawal - buys + the sell
    assert round(state.cash, 2) == round(1_000_000 + 250_000 - 1000.5 - 1724.4 - 1487.5 + 155.0, 2)


def test_a_long_decimal_in_a_book_is_kept_exactly(seed_portfolio):
    """pandas 3 reads every CSV number exactly. pandas 2 could nudge the last
    digits of a long decimal on each rewrite (11235.300000000001 to 11235.3)."""
    from portfolio_state import load_portfolio_state, save_transactions_batch

    desk = _desk(seed_portfolio)
    ledger = TRANSACTIONS.replace("1724.4", "1724.4000000000003")
    desk.transactions_path().write_text(ledger)
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    assert state.transactions.to_csv(index=False) == ledger

    save_transactions_batch(state, [{
        "transaction_id": "new00001", "date": "2026-11-04T10:00:00", "ticker": "ABC", "action": "SELL",
        "shares": 20, "price": 15.5, "total_value": 11235.300000000001, "reason": "SIGNAL",
    }])
    written = desk.transactions_path().read_text()
    assert written.startswith(ledger)
    reread = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    assert reread.transactions.to_csv(index=False) == written
    assert "11235.300000000001" in written
