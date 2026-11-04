"""Book and analytics code gives the same answer on pandas 2 and pandas 3.

Each test reaches a place where pandas 3 would raise or quietly change a number
without the matching rule from ``pandas_compat``. Expected values were recorded
on pandas 2.3.1. A book's money column reads as whole numbers when the CSV holds
whole numbers, and as blank floats when the CSV holds nothing.
"""
import datetime as dt
import math
import types

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest


def _position(**overrides):
    row = {
        "ticker": "ABC", "shares": 10, "avg_cost_basis": 15, "current_price": 15, "market_value": 150,
        "unrealized_pnl": 0, "unrealized_pnl_pct": 0, "stop_loss": 12, "take_profit": 20,
        "entry_date": "2026-04-01", "day_change": 0, "day_change_pct": 0, "price_high": 15,
        "sector": "Energy", "effective_stop": "", "effective_stop_type": "",
    }
    row.update(overrides)
    return row


@pytest.fixture
def whole_number_desk(seed_portfolio):
    """A desk whose money columns all read as int64 (a hand-edited book, say)."""
    return seed_portfolio(positions=[_position()], transactions=[{
        "transaction_id": "seed0001", "date": "2026-04-01T10:00:00", "ticker": "ABC", "action": "BUY",
        "shares": 10, "price": 15, "total_value": 150, "reason": "SIGNAL",
    }])


def _load(desk):
    from portfolio_state import load_portfolio_state
    return load_portfolio_state(fetch_prices=False, portfolio_id=desk.portfolio_id)


def test_price_update_marks_a_whole_number_book(whole_number_desk):
    from portfolio_state import _update_positions_with_prices

    state = _load(whole_number_desk)
    assert state.positions["current_price"].dtype.kind == "i"
    marked = _update_positions_with_prices(state.positions, {"ABC": 15.25}, {"ABC": 15.0}, {"ABC": 15.25})
    row = marked.iloc[0]
    assert (row["current_price"], row["market_value"], row["unrealized_pnl"], row["price_high"]) == (15.25, 152.5, 2.5, 15.25)
    assert row["unrealized_pnl_pct"] == 1.67
    assert row["day_change"] == 2.5


def test_add_and_trim_a_whole_number_book(whole_number_desk):
    from portfolio_state import reduce_position, save_positions, update_position

    state = update_position(_load(whole_number_desk), "ABC", 5, 16.5, stop_loss=13.25, take_profit=21.5, sector="Energy")
    state = reduce_position(state, "ABC", 3)
    save_positions(state)
    assert whole_number_desk.positions_path().read_text().splitlines()[1] == (
        "ABC,12,15.5,16.5,198.0,12,6.45,13.25,21.5,2026-04-01,0,0,15,Energy,,"
    )


def test_operative_stops_fill_a_blank_text_column(whole_number_desk, monkeypatch):
    import risk_layer
    from update_positions import persist_operative_stops

    stops = {"ABC": types.SimpleNamespace(recommended_stop=13.456, stop_type="trailing")}
    monkeypatch.setattr(risk_layer, "RiskLayer", lambda config: types.SimpleNamespace(calculate_dynamic_stops=lambda state: stops))
    state = _load(whole_number_desk)
    assert state.positions["effective_stop_type"].isna().all()
    assert persist_operative_stops(state) == 1
    assert state.positions.at[0, "effective_stop"] == 13.46
    assert state.positions.at[0, "effective_stop_type"] == "trailing"


def test_trade_preview_marks_a_whole_number_book(whole_number_desk):
    from analysis_service import _preview_price_snapshot

    state = _load(whole_number_desk)
    equity = state.cash + 152.5
    context = {"positions": [{"ticker": "ABC", "shares": 10, "weight": 152.5 / equity * 100}],
               "cash": state.cash, "total_equity": equity}
    preview, source = _preview_price_snapshot(state, context)
    assert source != "persisted"
    assert math.isclose(preview.positions.at[0, "market_value"], 152.5)
    assert math.isclose(preview.positions.at[0, "current_price"], 15.25)


def test_correct_history_restates_whole_number_snapshots():
    import mcr

    snapshots = pd.DataFrame([
        {"date": "2026-10-01", "cash": 1000, "positions_value": 500, "total_equity": 1500, "day_pnl": 0, "day_pnl_pct": 0},
        {"date": "2026-10-02", "cash": 1000, "positions_value": 510, "total_equity": 1510, "day_pnl": 10, "day_pnl_pct": 1},
    ])
    out, changes = mcr.correct_history(snapshots, 10, 12.35, dt.datetime(2026, 10, 2, 11, 0), [("2026-10-02", 11.25)])
    assert out.iloc[1].tolist() == ["2026-10-02", 1123.5, 397.5, 1521.0, 21.0, 1.4]
    assert changes == [("2026-10-02", 1510.0, 1521.0, 21.0)]


def test_backfill_dna_finds_blank_cells_on_every_column_type():
    import backfill_dna_signals

    frame = pd.DataFrame({
        "action": ["BUY", "BUY", "SELL"], "ticker": ["A", "B", "C"],
        "heat_at_entry": [np.nan, "HOT", np.nan], "market_cap_at_entry_m": [np.nan, np.nan, np.nan],
    })
    _, _, needs_heat, needs_mcap = backfill_dna_signals._rows_needing_signals(frame)
    assert needs_heat.tolist() == [True, False, False]
    assert needs_mcap.tolist() == [True, True, False]


def test_returns_across_a_gap_carry_the_last_value():
    from analytics import PortfolioAnalytics

    curve = pd.Series([100.0, np.nan, 110.0, 121.0])
    returns = PortfolioAnalytics.calculate_returns(None, curve)
    assert returns.round(6).tolist() == [0.0, 0.1, 0.1]


def test_volatility_score_counts_every_day_across_a_gap():
    from stock_scorer import StockScorer

    closes = [100.0, np.nan, 110.0, 105.0, 112.0, 108.0, 115.0]
    score, real = StockScorer.score_volatility(StockScorer.__new__(StockScorer), pd.DataFrame({"Close": closes}))
    assert real is True
    assert round(score, 6) == round(StockScorer.score_volatility(
        StockScorer.__new__(StockScorer), pd.DataFrame({"Close": [100.0, 100.0, 110.0, 105.0, 112.0, 108.0, 115.0]})
    )[0], 6)


def _bars(ticker, day, stamp):
    return pd.DataFrame([{
        "ticker": ticker, "date": day, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "adj_close": 1.0,
        "volume": 100, "dividend": 0.0, "split_factor": 1.0, "source": "yfinance", "ingested_at": stamp,
    }])


def test_market_store_keeps_its_file_types_and_reads_an_older_nanosecond_file():
    import market_store as ms

    # A file from before the upgrade, with times finer than a microsecond.
    ms.write_bars(_bars("NEW", dt.date(2025, 1, 2), pd.Timestamp("2026-01-01 10:00:00.123456789")))
    # A new oldest partition, which a dataset takes its schema from.
    ms.write_bars(_bars("OLD", dt.date(2021, 3, 1), pd.Timestamp("2026-11-04 22:00:00.123456")))

    for path in ms._bars_dir().rglob("*.parquet"):
        schema = pq.read_schema(path)
        assert schema.field("ticker").type == pa.string()
        assert schema.field("source").type == pa.string()
        assert schema.field("ingested_at").type == pa.timestamp("ns")
    assert sorted(ms.read_bars()["ticker"]) == ["NEW", "OLD"]
