"""
What an Update writes to the day's saved row, through POST /state/fetch.

2026-11-09: the 16:15 Update's after-hours trades and provisional closes stayed in the
saved rows, and a later Update never refreshed the regular-session figure (MAX's 11-09
row kept 36,555.52 after a 22:45 Update; the right figure was 40,513.18).

  * once the session's closes are in the bar store, the row is the official close, while
    the live books keep the after-hours mark;
  * before that the row is the live one, and the ingest's true-up restates it;
  * a late Update refreshes a stale regular-session figure;
  * a weekend Update writes no row.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fastapi.testclient import TestClient

ET = ZoneInfo("America/New_York")
START = 10_000.0
CLOSES = {"2026-11-05": 12.0, "2026-11-06": 12.5, "2026-11-09": 13.0}
HOLDING = [{"ticker": "AAA", "shares": 100, "avg_cost_basis": 10.0, "current_price": 12.5,
            "market_value": 1250.0, "unrealized_pnl": 250.0, "unrealized_pnl_pct": 25.0,
            "stop_loss": 8.0, "take_profit": 20.0, "entry_date": "2026-11-03",
            "day_change": 0.0, "day_change_pct": 0.0, "price_high": 12.5, "sector": "Industrials"}]
LEDGER = [{"transaction_id": "b1", "date": "2026-11-03T10:00:00", "ticker": "AAA", "action": "BUY",
           "shares": 100, "price": 10.0, "total_value": 1000.0, "reason": "SIGNAL"}]
ROWS = [
    {"date": "2026-11-05", "cash": 9000.0, "positions_value": 1200.0, "total_equity": 10_200.0,
     "day_pnl": 100.0, "day_pnl_pct": 0.99, "benchmark_value": 7000.0, "regular_session_pnl": 100.0},
    {"date": "2026-11-06", "cash": 9000.0, "positions_value": 1250.0, "total_equity": 10_250.0,
     "day_pnl": 50.0, "day_pnl_pct": 0.49, "benchmark_value": 7000.0, "regular_session_pnl": 50.0},
]


def put_bars(days):
    import market_store
    frames = []
    for ticker in ("AAA", "ZZZ"):
        for day in days:
            close = CLOSES[day] if ticker == "AAA" else 1.0
            frames.append({"ticker": ticker, "date": day, "open": close, "high": close, "low": close,
                           "close": close, "adj_close": close, "volume": 1000, "dividend": 0.0,
                           "split_factor": 1.0, "source": "test",
                           "ingested_at": pd.Timestamp(day) + pd.Timedelta(hours=17, minutes=5)})
    market_store.write_bars(pd.DataFrame(frames))


@pytest.fixture
def desk(seed_portfolio, isolate_backups, monkeypatch):
    import session_pnl
    from api import deps as api_deps
    from api.main import app

    session_pnl._session_cache.clear()

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    sp = seed_portfolio(starting_capital=START, positions=HOLDING, transactions=LEDGER)
    pd.DataFrame(ROWS).to_csv(sp.portfolio_dir / "daily_snapshots.csv", index=False)
    yield sp, TestClient(app)
    app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)
    session_pnl._session_cache.clear()


def at(monkeypatch, status, when: datetime, mark: float):
    """The clock, the session label and what the price fetch returns."""
    import data_freshness
    import portfolio_state

    class Today(date):
        @classmethod
        def today(cls):
            return when.date()

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return when.astimezone(tz) if tz else when.replace(tzinfo=None)

    monkeypatch.setattr(portfolio_state, "date", Today)
    monkeypatch.setattr(portfolio_state, "datetime", Now)
    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: status)
    monkeypatch.setattr(
        portfolio_state, "_fetch_current_prices",
        lambda tickers, portfolio_id, **kw: ({"AAA": mark}, [], {"AAA": 12.5}, {"AAA": 13.0}),
    )


def saved(sp):
    return pd.read_csv(sp.portfolio_dir / "daily_snapshots.csv").set_index("date")


def mark(sp):
    return float(pd.read_csv(sp.portfolio_dir / "positions.csv")["current_price"].iloc[0])


def test_after_the_ingest_the_row_is_the_official_close(desk, monkeypatch):
    sp, client = desk
    put_bars(["2026-11-05", "2026-11-06", "2026-11-09"])
    at(monkeypatch, "AFTER_HOURS", datetime(2026, 11, 9, 18, 0, tzinfo=ET), mark=13.40)

    client.post(f"/api/{sp.portfolio_id}/state/fetch").raise_for_status()

    row = saved(sp).loc["2026-11-09"]
    assert row["positions_value"] == 1300.0
    assert row["total_equity"] == 10_300.0
    assert row["day_pnl"] == 50.0
    assert row["regular_session_pnl"] == 50.0
    assert mark(sp) == 13.40  # the live books keep the after-hours trade


def test_the_1615_after_hours_mark_is_replaced_once_the_ingest_runs(desk, monkeypatch):
    import session_rows
    sp, client = desk
    put_bars(["2026-11-05", "2026-11-06"])
    at(monkeypatch, "AFTER_HOURS", datetime(2026, 11, 9, 16, 15, tzinfo=ET), mark=13.40)

    client.post(f"/api/{sp.portfolio_id}/state/fetch").raise_for_status()
    assert saved(sp).loc["2026-11-09", "positions_value"] == 1340.0  # live until the closes are in

    put_bars(["2026-11-09"])
    session_rows.true_up(sp.portfolio_id)

    row = saved(sp).loc["2026-11-09"]
    assert row["positions_value"] == 1300.0
    assert row["day_pnl"] == 50.0
    assert row["regular_session_pnl"] == 50.0


def test_a_late_update_refreshes_a_stale_session_figure(desk, monkeypatch):
    sp, client = desk
    put_bars(["2026-11-05", "2026-11-06", "2026-11-09"])
    stale = ROWS + [{"date": "2026-11-09", "cash": 9000.0, "positions_value": 1340.0,
                     "total_equity": 10_340.0, "day_pnl": 90.0, "day_pnl_pct": 0.88,
                     "benchmark_value": 7000.0, "regular_session_pnl": 999.0}]
    pd.DataFrame(stale).to_csv(sp.portfolio_dir / "daily_snapshots.csv", index=False)
    at(monkeypatch, "CLOSED", datetime(2026, 11, 9, 22, 45, tzinfo=ET), mark=13.0)

    client.post(f"/api/{sp.portfolio_id}/state/fetch").raise_for_status()

    row = saved(sp).loc["2026-11-09"]
    assert row["regular_session_pnl"] == 50.0
    assert row["total_equity"] == 10_300.0


def test_a_late_update_before_the_ingest_still_refreshes_the_session_figure(desk, monkeypatch):
    sp, client = desk
    put_bars(["2026-11-05", "2026-11-06"])
    stale = ROWS + [{"date": "2026-11-09", "cash": 9000.0, "positions_value": 1300.0,
                     "total_equity": 10_300.0, "day_pnl": 50.0, "day_pnl_pct": 0.49,
                     "benchmark_value": 7000.0, "regular_session_pnl": 999.0}]
    pd.DataFrame(stale).to_csv(sp.portfolio_dir / "daily_snapshots.csv", index=False)
    at(monkeypatch, "CLOSED", datetime(2026, 11, 9, 20, 43, tzinfo=ET), mark=13.0)

    client.post(f"/api/{sp.portfolio_id}/state/fetch").raise_for_status()

    assert saved(sp).loc["2026-11-09", "regular_session_pnl"] == 50.0


def test_a_weekend_update_writes_no_row(desk, monkeypatch):
    sp, client = desk
    put_bars(["2026-11-05", "2026-11-06"])
    before = (sp.portfolio_dir / "daily_snapshots.csv").read_bytes()
    at(monkeypatch, "WEEKEND", datetime(2026, 11, 7, 11, 0, tzinfo=ET), mark=12.9)

    client.post(f"/api/{sp.portfolio_id}/state/fetch").raise_for_status()

    assert (sp.portfolio_dir / "daily_snapshots.csv").read_bytes() == before
    assert mark(sp) == 12.9  # the books still update
