"""
GET /{portfolio_id}/equity-curve — every recorded session, for the Home cards.

Law under test: the curve returns the whole snapshot history (not the last 30
that /state carries), oldest first, with day P&L for deposit-neutral chaining;
rows without a usable equity are dropped, a missing day P&L reads as null, and
a desk with no snapshots gets an empty curve rather than an error.
"""
import pandas as pd
from fastapi.testclient import TestClient


def _client():
    from api.main import app
    return TestClient(app)


def test_curve_returns_every_session_oldest_first(seed_portfolio, mock_yfinance, mock_public_com):
    from data_files import get_daily_snapshots_file

    sp = seed_portfolio(starting_capital=100_000.0)
    days = pd.bdate_range("2026-03-02", periods=45)
    rows = [{"date": d.date().isoformat(), "cash": 1.0, "positions_value": 0.0, "total_equity": 100_000.0 + i * 10,
             "day_pnl": 10.0 if i else None, "day_pnl_pct": 0.0, "benchmark_value": 1.0} for i, d in enumerate(days)]
    rows.insert(3, {**rows[3], "date": "2026-03-05", "total_equity": None})  # unusable row
    pd.DataFrame(rows).to_csv(get_daily_snapshots_file(sp.portfolio_id), index=False)

    r = _client().get(f"/api/{sp.portfolio_id}/equity-curve")
    assert r.status_code == 200
    points = r.json()["points"]
    assert len(points) == 45                                   # all of it, not the last 30
    assert points[0] == {"date": "2026-03-02", "total_equity": 100_000.0, "day_pnl": None}
    assert points[-1]["total_equity"] == 100_440.0 and points[-1]["day_pnl"] == 10.0
    assert [p["date"] for p in points] == sorted(p["date"] for p in points)


def test_curve_is_empty_without_snapshots(seed_portfolio, mock_yfinance, mock_public_com):
    from data_files import get_daily_snapshots_file

    sp = seed_portfolio(starting_capital=100_000.0)
    get_daily_snapshots_file(sp.portfolio_id).unlink(missing_ok=True)
    r = _client().get(f"/api/{sp.portfolio_id}/equity-curve")
    assert r.status_code == 200 and r.json() == {"points": []}
