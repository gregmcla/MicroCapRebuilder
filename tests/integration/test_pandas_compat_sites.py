"""Book and analytics code gives the same answer on pandas 2 and pandas 3.

Each test reaches a place where pandas 3 would raise or quietly change a number
without the matching rule from ``pandas_compat``. Expected values were recorded
on pandas 2.3.1. A book's money column reads as whole numbers when the CSV holds
whole numbers, and as blank floats when the CSV holds nothing.
"""
import datetime as dt
import io
import math
import types
from dataclasses import replace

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
    book = state.positions.assign(regular_session_change=0, regular_session_change_pct=0,
                                  extended_hours_change=0, extended_hours_change_pct=0)
    marked = _update_positions_with_prices(book, {"ABC": 15.25}, {"ABC": 15.0}, {"ABC": 15.13})
    row = marked.iloc[0]
    assert (row["current_price"], row["market_value"], row["unrealized_pnl"], row["price_high"]) == (15.25, 152.5, 2.5, 15.25)
    assert row["unrealized_pnl_pct"] == 1.67
    assert (row["regular_session_change"], row["extended_hours_change"], row["day_change"]) == (1.3, 1.2, 2.5)
    assert (row["regular_session_change_pct"], row["extended_hours_change_pct"]) == (0.87, 0.79)


def test_add_and_trim_a_whole_number_book(whole_number_desk):
    from portfolio_state import reduce_position, save_positions, update_position

    state = update_position(_load(whole_number_desk), "ABC", 5, 16.55, stop_loss=13.25, take_profit=21.5, sector="Energy")
    state = reduce_position(state, "ABC", 3)
    save_positions(state)
    # The average is kept unrounded (2026-11-28), so the trim's unrealized is
    # 12 x (16.55 - 15.5167) = 12.40, not the 12.36 a cents-rounded cost gave.
    assert whole_number_desk.positions_path().read_text().splitlines()[1] == (
        "ABC,12,15.516666666666667,16.55,198.6,12.4,6.66,13.25,21.5,2026-04-01,0,0,15,Energy,,"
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


def test_operative_stops_write_a_fractional_level_into_a_whole_number_column(seed_portfolio, monkeypatch):
    import risk_layer
    from update_positions import persist_operative_stops

    desk = seed_portfolio(positions=[_position(effective_stop=10, effective_stop_type="fixed")])
    stops = {"ABC": types.SimpleNamespace(recommended_stop=13.456, stop_type="trailing")}
    monkeypatch.setattr(risk_layer, "RiskLayer", lambda config: types.SimpleNamespace(calculate_dynamic_stops=lambda state: stops))
    state = _load(desk)
    assert state.positions["effective_stop"].dtype.kind == "i"
    assert persist_operative_stops(state) == 1
    assert state.positions.at[0, "effective_stop"] == 13.46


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
    out, changes = mcr.correct_history(snapshots, 10, 12.37, dt.datetime(2026, 10, 2, 11, 0), [("2026-10-02", 11.25)])
    assert out.iloc[1].tolist() == ["2026-10-02", 1123.7, 397.5, 1521.2, 21.2, 1.41]
    assert changes == [("2026-10-02", 1510.0, 1521.2, 21.2)]


def test_backfill_dna_finds_blank_cells_on_every_column_type():
    import backfill_dna_signals

    frame = pd.DataFrame({
        "action": ["BUY", "BUY", "SELL"], "ticker": ["A", "B", "C"],
        "heat_at_entry": [np.nan, "HOT", np.nan], "market_cap_at_entry_m": [np.nan, np.nan, np.nan],
    })
    _, _, needs_heat, needs_mcap = backfill_dna_signals._rows_needing_signals(frame)
    assert needs_heat.tolist() == [True, False, False]
    assert needs_mcap.tolist() == [True, True, False]


def test_backfill_dna_stamps_values_into_all_blank_columns(monkeypatch):
    import backfill_dna_signals
    import data_files

    ledger = data_files.get_transactions_file("desk")
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("transaction_id,ticker,action,shares,heat_at_entry,market_cap_at_entry_m\nt1,AAA,BUY,10,,\n")
    monkeypatch.setattr(backfill_dna_signals, "get_transactions_file", lambda pid: ledger)
    monkeypatch.setattr(backfill_dna_signals, "_load_social_cache", lambda pid: {"AAA": "HOT"})
    monkeypatch.setattr(backfill_dna_signals, "_fetch_market_cap_m", lambda ticker: 412.75)
    backfill_dna_signals.backfill_portfolio("desk")
    assert ledger.read_text().splitlines()[1] == "t1,AAA,BUY,10,HOT,412.75"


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


def test_trim_directly_on_a_whole_number_book(whole_number_desk):
    from portfolio_state import reduce_position, save_positions

    state = _load(whole_number_desk)
    frame = state.positions.astype({"current_price": "float64"})
    frame.at[0, "current_price"] = 15.25  # marked at a fractional price; value and P&L columns still whole
    assert frame["market_value"].dtype.kind == "i" and frame["unrealized_pnl"].dtype.kind == "i"
    trimmed = reduce_position(replace(state, positions=frame), "ABC", 3)
    assert trimmed.positions.at[0, "market_value"] == 106.75
    assert trimmed.positions.at[0, "unrealized_pnl"] == 1.75
    save_positions(trimmed)
    assert whole_number_desk.positions_path().read_text().splitlines()[1] == (
        "ABC,7,15,15.25,106.75,1.75,0,12,20,2026-04-01,0,0,15,Energy,,"
    )


def test_partial_sell_on_a_whole_number_book(whole_number_desk):
    from unified_analysis import _apply_sell_to_positions

    state = _load(whole_number_desk)
    action = types.SimpleNamespace(ticker="ABC", price=15.25, proposal_id="p1")
    updated, shares = _apply_sell_to_positions(state, action, 3, [])
    assert shares == 3
    row = updated.positions.iloc[0]
    assert (row["shares"], row["market_value"], row["current_price"], row["unrealized_pnl"]) == (7, 106.75, 15.25, 1.75)
    assert row["unrealized_pnl_pct"] == 1.67


def test_correct_replaces_a_booked_sale_in_a_whole_number_ledger(seed_portfolio, mock_yfinance, mock_public_com, monkeypatch):
    import mcr
    from data_files import get_daily_snapshots_file

    mock_yfinance.prices = mock_public_com.prices = {"PBRA": 21.0}
    desk = seed_portfolio(starting_capital=100_000.0, config_overrides={"ai_driven": True})
    assert mcr.main(["trade", "buy", "PBRA", "--portfolio", desk.portfolio_id, "--shares", "100", "--yes"]) == 0
    mock_yfinance.prices = mock_public_com.prices = {"PBRA": 15.0}
    held = int(pd.read_csv(desk.positions_path()).set_index("ticker").loc["PBRA", "shares"])
    assert mcr.main(["trade", "sell", "PBRA", "--portfolio", desk.portfolio_id, "--shares", str(held), "--yes"]) == 0

    ledger = pd.read_csv(desk.transactions_path())
    ledger["date"] = ["2026-10-07T12:57:27", "2026-10-22T13:15:20"]
    for column in ("price", "total_value"):
        ledger[column] = ledger[column].astype("int64")
    ledger.to_csv(desk.transactions_path(), index=False)
    assert pd.read_csv(desk.transactions_path())["price"].dtype.kind == "i"
    sale_id = str(ledger.loc[1, "transaction_id"])
    pd.DataFrame(columns=["date", "cash", "positions_value", "total_equity", "day_pnl", "day_pnl_pct", "benchmark_value"]).to_csv(
        get_daily_snapshots_file(desk.portfolio_id), index=False)
    monkeypatch.setattr(mcr, "_closes_by_day", lambda ticker, since: [])

    assert mcr.main(["correct", "sell", "PBRA", "--portfolio", desk.portfolio_id, "--price", "23.53",
                     "--at", "2026-10-20T10:00:00", "--note", "fix", "--replaces", sale_id, "--yes"]) == 0
    after = pd.read_csv(desk.transactions_path()).iloc[1]
    assert after["price"] == 23.53
    assert after["total_value"] == round(held * 23.53, 2)
    assert str(after["date"]).startswith("2026-10-20T10:00")
    assert str(after["reason"]).startswith("CORRECTION (was 2026-10-22T13:15:20 @ 15.00): fix")


def test_books_loaded_progress_survives_a_ticker_read_as_missing(monkeypatch):
    """A ticker such as NA reads from CSV as missing. The progress line still lists it."""
    import analysis_progress
    import backup_books
    import unified_analysis

    seen = {}
    monkeypatch.setattr(backup_books, "ensure_daily_backup", lambda: None)
    monkeypatch.setattr(analysis_progress, "emit_stage", lambda stage, **fields: seen.update({stage: fields}))
    state = types.SimpleNamespace(
        num_positions=2, total_equity=1.0, cash=1.0, price_failures=[],
        positions=pd.read_csv(io.StringIO("ticker\nABC\nNA\n")),
    )
    monkeypatch.setattr(unified_analysis, "load_portfolio_state", lambda **kwargs: state)
    # The bare state has no config, which ends the run right after the progress line.
    with pytest.raises(AttributeError, match="config"):
        unified_analysis.run_unified_analysis(portfolio_id="desk")
    assert seen["books_loaded"]["held"] == ["ABC", "nan"]


def test_recap_keeps_a_trade_row_with_a_blank_date():
    import digest_service

    ledger = pd.DataFrame({
        "date": ["2026-11-03T10:00:00", np.nan, "2026-10-01T10:00:00"], "ticker": ["AAA", "BBB", "CCC"],
        "action": ["BUY", "BUY", "BUY"], "total_value": [100.0, 50.0, 25.0], "reason": ["SIGNAL"] * 3,
    })
    recap = digest_service.build_recap({"desk": ledger}, since="2026-11-01", movers=[], regime={})
    assert [item["ticker"] for item in recap["buys"]["items"]] == ["AAA", "BBB"]
    assert recap["buys"]["deployed"] == 150.0


def test_catalyst_measure_keeps_a_buy_with_a_blank_date(seed_portfolio):
    import dna_genome

    desk = seed_portfolio()
    recent = dt.date.today().isoformat()
    desk.transactions_path().write_text(
        "transaction_id,date,ticker,action,heat_at_entry\n"
        f"t1,{recent},AAA,BUY,HOT\n"
        "t2,,BBB,BUY,\n"
    )
    assert dna_genome._measured_catalyst_hunting(desk.portfolio_id, 30) == (50.0, 0.25)


def test_benchmark_returns_across_a_gap_carry_the_last_value(monkeypatch):
    import price_layer
    from analytics import PortfolioAnalytics

    bars = pd.DataFrame({"Close": [100.0, np.nan, 110.0, 121.0]})
    monkeypatch.setattr(price_layer, "live_bars", lambda *a, **k: bars)
    analytics = PortfolioAnalytics.__new__(PortfolioAnalytics)
    analytics.config = {"benchmark_symbol": "^RUT"}
    assert analytics.fetch_benchmark_data("2026-01-01", "2026-02-01").round(6).tolist() == [0.0, 0.1, 0.1]


def test_scoreboard_volatility_across_a_gap_matches_the_filled_curve():
    from risk_scoreboard import RiskScoreboardCalculator

    gapped = [100.0, np.nan, 110.0, 105.0, 112.0, 108.0, 115.0]
    filled = [100.0, 100.0, 110.0, 105.0, 112.0, 108.0, 115.0]
    calculator = RiskScoreboardCalculator.__new__(RiskScoreboardCalculator)
    assert (calculator._calc_volatility(pd.DataFrame({"total_equity": gapped})).value
            == calculator._calc_volatility(pd.DataFrame({"total_equity": filled})).value)
