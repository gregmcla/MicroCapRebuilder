"""The five book writers that combine tables keep their column types and bytes.

Each scenario reaches the case pandas 2 warned about: a number column combined
with an empty or blank one. Without ``concat_rows``, pandas 2 warns and the
column turns text-typed on pandas 3, though its CSV text can still match, so the
writers that keep no frame are checked on the frame they hand to ``to_csv``. The
expected text was recorded on pandas 2.3.1.
"""
from datetime import date

import pandas as pd
import pytest

pytestmark = pytest.mark.filterwarnings("error::FutureWarning")


@pytest.fixture
def written(monkeypatch):
    """Every frame written to CSV during the test, for its column types."""
    frames = []
    real = pd.DataFrame.to_csv

    def spy(self, *args, **kwargs):
        frames.append(self.copy())
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_csv", spy)
    return frames


def _txn(transaction_id, **overrides):
    row = {
        "transaction_id": transaction_id, "date": "2026-11-02T10:00:00", "ticker": "ABC",
        "action": "BUY", "shares": 10, "price": 12.5, "decision_price": 12.5,
        "total_value": 125.0, "stop_loss": 11.0, "take_profit": 15.0, "reason": "SIGNAL",
    }
    row.update(overrides)
    return row


def test_save_transactions_batch_blank_new_cell_keeps_float_column(seed_portfolio):
    from portfolio_state import load_portfolio_state, save_transactions_batch

    desk = seed_portfolio(transactions=[_txn("disk0001")])
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    updated = save_transactions_batch(state, [_txn("new00001", decision_price=None, price=9.5, total_value=95.0)])

    assert updated.transactions["decision_price"].dtype.kind == "f"
    assert updated.cash == desk.starting_capital - 220.0
    lines = desk.transactions_path().read_text().splitlines()
    assert lines[1].startswith("disk0001,2026-11-02T10:00:00,ABC,BUY,10,12.5,12.5,125.0,11.0,15.0,SIGNAL,")
    assert lines[2].startswith("new00001,2026-11-02T10:00:00,ABC,BUY,10,9.5,,95.0,11.0,15.0,SIGNAL,")


def test_save_transactions_batch_first_trade_on_a_header_only_ledger(seed_portfolio):
    from portfolio_state import load_portfolio_state, save_transactions_batch

    desk = seed_portfolio()
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    updated = save_transactions_batch(state, [_txn("new00001")])

    for column in ("price", "decision_price", "total_value", "stop_loss", "take_profit"):
        assert updated.transactions[column].dtype.kind == "f", column
    assert updated.cash == desk.starting_capital - 125.0
    lines = desk.transactions_path().read_text().splitlines()
    assert lines[1].startswith("new00001,2026-11-02T10:00:00,ABC,BUY,10,12.5,12.5,125.0,11.0,15.0,SIGNAL")


def test_update_position_first_buy_keeps_number_columns(seed_portfolio):
    from portfolio_state import load_portfolio_state, save_positions, update_position

    desk = seed_portfolio()
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    state = update_position(state, "ABC", 10, 12.5, stop_loss=11.0, take_profit=15.0, sector="Energy")

    for column in ("avg_cost_basis", "current_price", "market_value", "stop_loss", "take_profit"):
        assert state.positions[column].dtype.kind == "f", column
    assert state.positions_value == 125.0
    save_positions(state)
    assert desk.positions_path().read_text().splitlines() == [
        "ticker,shares,avg_cost_basis,current_price,market_value,unrealized_pnl,unrealized_pnl_pct,"
        "stop_loss,take_profit,entry_date,day_change,day_change_pct,price_high,sector,effective_stop,"
        "effective_stop_type",
        f"ABC,10,12.5,12.5,125.0,0.0,0.0,11.0,15.0,{date.today().isoformat()},,,12.5,Energy,,",
    ]


def test_save_snapshot_first_row_of_the_day_replaces_cleanly(seed_portfolio):
    from portfolio_state import load_portfolio_state, save_snapshot

    today = date.today().isoformat()
    desk = seed_portfolio(snapshots=[{
        "date": today, "cash": 1.0, "positions_value": 2.0, "total_equity": 3.0,
        "day_pnl": 0.0, "day_pnl_pct": 0.0, "benchmark_value": 2900.5,
    }])
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    save_snapshot(state, benchmark_value=2901.25)

    assert desk.daily_snapshots_path().read_text().splitlines() == [
        "date,cash,positions_value,total_equity,day_pnl,day_pnl_pct,benchmark_value",
        f"{today},1000000.0,0.0,1000000.0,0.0,0.0,2901.25",
    ]


def test_save_snapshot_first_ever_row_on_a_header_only_file(seed_portfolio, written):
    from portfolio_state import load_portfolio_state, save_snapshot

    desk = seed_portfolio()
    state = load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)
    save_snapshot(state, benchmark_value=2901.25)

    for column in ("cash", "positions_value", "total_equity", "day_pnl", "day_pnl_pct", "benchmark_value"):
        assert written[-1][column].dtype.kind == "f", column

    assert desk.daily_snapshots_path().read_text().splitlines()[1] == (
        f"{date.today().isoformat()},1000000.0,0.0,1000000.0,0.0,0.0,2901.25"
    )


def test_recapitalize_on_a_header_only_ledger(seed_portfolio, written):
    import portfolio_factory

    desk = seed_portfolio()
    portfolio_factory.recapitalize(desk.portfolio_id, 2500.5, note="top up")

    assert written[-1]["total_value"].dtype.kind == "f"
    frame = pd.read_csv(desk.transactions_path())
    assert frame["total_value"].tolist() == [2500.5]
    line = desk.transactions_path().read_text().splitlines()[1]
    assert line.split(",")[2:8] == ["CASH", "DEPOSIT", "0", "0", "", "2500.5"]
    assert line.split(",")[8:11] == ["", "", "top up"]


def test_save_post_mortem_blank_score_beside_a_float_score(tmp_path, monkeypatch, written):
    import post_mortem as module

    target = tmp_path / "post_mortems.csv"
    monkeypatch.setattr(module, "POST_MORTEMS_FILE", target)

    def mortem(transaction_id, score):
        return module.PostMortem(
            transaction_id=transaction_id, buy_transaction_id="b", ticker="ABC", close_date="2026-11-02",
            entry_price=10.0, exit_price=11.0, pnl=1.0, pnl_pct=10.0, exit_reason="SIGNAL", holding_days=3,
            regime_at_entry="BULL", regime_at_exit="BULL", composite_score_at_entry=score,
            signal_rank_at_entry=1, summary="s",
        )

    module.save_post_mortem(mortem("t1", 61.5))
    module.save_post_mortem(mortem("t2", None))

    assert written[-1]["composite_score_at_entry"].dtype.kind == "f"
    rows = target.read_text().splitlines()
    assert rows[1].split(",")[:13] == ["t1", "b", "ABC", "2026-11-02", "10.0", "11.0", "1.0", "10.0", "SIGNAL",
                                       "3", "BULL", "BULL", "61.5"]
    assert rows[2].split(",")[:13] == ["t2", "b", "ABC", "2026-11-02", "10.0", "11.0", "1.0", "10.0", "SIGNAL",
                                       "3", "BULL", "BULL", ""]
