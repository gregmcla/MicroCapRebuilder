"""Averaging into a position keeps Net P&L equal to equity minus starting capital.

2026-11-28, v61 post-deploy check: MAX's Net P&L read $8.47 below equity minus
capital and Quiet Strength's $1.20 above. Averaging in stored ``round(new_cost, 2)``
as ``avg_cost_basis``; Net P&L adds the ledger's realized P&L to the positions
file's unrealized, so the gap was shares x the rounding error (ANT 5,370 x $93.66
stored against a $93.6584 ledger average). Cash matched the ledger exactly.

``scripts/repair_avg_cost.py`` restates positions already written that way.
"""
import csv

import pytest
from fastapi.testclient import TestClient

STARTING = 1_000_000.0
# 3,000 @ $93.50 then 2,370 @ $93.87: $502,971.90 for 5,370 shares, an average of
# $93.663296..., which cents would store as $93.66, $17.70 short of the ledger.
BUY = {"transaction_id": "b1", "date": "2026-11-20T10:00:00", "ticker": "ANT", "action": "BUY",
       "shares": 3000, "price": 93.50, "decision_price": 93.50, "total_value": 280_500.00,
       "stop_loss": 85.0, "take_profit": 110.0, "reason": "SIGNAL"}
ADD = {"transaction_id": "b2", "date": "2026-11-24T10:00:00", "ticker": "ANT", "action": "BUY",
       "shares": 2370, "price": 93.87, "decision_price": 93.87, "total_value": 222_471.90,
       "stop_loss": 86.0, "take_profit": 112.0, "reason": "SIGNAL"}
TRIM = {"transaction_id": "s1", "date": "2026-11-26T10:00:00", "ticker": "ANT", "action": "TRIM",
        "shares": 1000, "price": 96.25, "decision_price": 96.25, "total_value": 96_250.00,
        "stop_loss": 86.0, "take_profit": 112.0, "reason": "TAKE_PROFIT"}
LEDGER_COST = 502_971.90
PRICE = 95.13


@pytest.fixture
def client(mock_yfinance, mock_public_com, isolate_backups, monkeypatch):
    import data_freshness
    from api import deps as api_deps
    from api.main import app

    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: "CLOSED")
    mock_yfinance.prices = {"ANT": PRICE}
    mock_public_com.prices = {"ANT": PRICE}

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return api_deps.validate_portfolio_id(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    yield TestClient(app)
    app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)


def _net_pnl_matches_equity(client, portfolio_id):
    body = client.get(f"/api/{portfolio_id}/state").json()
    assert body["all_time_pnl"] == round(body["total_equity"] - STARTING, 2)
    row = next(p for p in client.get("/api/portfolios/overview").json()["portfolios"]
               if p["id"] == portfolio_id)
    assert row["all_time_pnl"] == round(row["equity"] - STARTING, 2)
    return body


def _price(body):
    return float(next(p for p in body["positions"] if p["ticker"] == "ANT")["current_price"])


def _build_by_trading(portfolio_id, trim=False):
    """The books as the trade path writes them: ledger first, then positions."""
    from portfolio_state import (load_portfolio_state, reduce_position, save_positions,
                                 save_transactions_batch, update_position)

    state = load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
    for tx in (BUY, ADD):
        state = save_transactions_batch(state, [tx])
        state = update_position(state, "ANT", tx["shares"], tx["price"],
                                tx["stop_loss"], tx["take_profit"], sector="Technology")
    if trim:
        state = save_transactions_batch(state, [TRIM])
        state = reduce_position(state, "ANT", TRIM["shares"])
    save_positions(state)
    return state


def test_averaging_in_stores_the_ledger_average_not_cents(seed_portfolio, client):
    desk = seed_portfolio(starting_capital=STARTING)
    state = _build_by_trading(desk.portfolio_id)

    stored = float(state.positions.iloc[0]["avg_cost_basis"])
    assert stored * 5370 == pytest.approx(LEDGER_COST, abs=1e-6)
    assert round(stored, 2) == 93.66 and stored != 93.66
    body = _net_pnl_matches_equity(client, desk.portfolio_id)
    price = _price(body)
    assert body["all_time_pnl"] == round(5370 * price - LEDGER_COST, 2)


def test_a_trim_after_averaging_in_keeps_net_pnl_on_equity(seed_portfolio, client):
    desk = seed_portfolio(starting_capital=STARTING)
    _build_by_trading(desk.portfolio_id, trim=True)

    body = _net_pnl_matches_equity(client, desk.portfolio_id)
    average = LEDGER_COST / 5370
    realized = 96_250.00 - 1000 * average
    unrealized = 4370 * _price(body) - 4370 * average
    assert body["all_time_pnl"] == round(realized + unrealized, 2)


# ─── scripts/repair_avg_cost.py ──────────────────────────────────────────────

def _rounded_position(shares=5370, avg=93.66):
    """A position as the old averaging path left it: cost rounded to cents."""
    return {"ticker": "ANT", "shares": shares, "avg_cost_basis": avg, "current_price": PRICE,
            "market_value": round(shares * PRICE, 2),
            "unrealized_pnl": round(shares * (PRICE - avg), 2),
            "unrealized_pnl_pct": round((PRICE - avg) / avg * 100, 2),
            "stop_loss": 86.0, "take_profit": 112.0, "entry_date": "2026-11-20",
            "day_change": 0.0, "day_change_pct": 0.0, "price_high": PRICE, "sector": "Technology"}


def _rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_repair_dry_run_reports_and_writes_nothing(seed_portfolio, client, capsys):
    import repair_avg_cost

    desk = seed_portfolio(starting_capital=STARTING, positions=[_rounded_position()],
                          transactions=[BUY, ADD])
    before = desk.positions_path().read_bytes()
    body = client.get(f"/api/{desk.portfolio_id}/state").json()
    # The cost stored $17.70 low lifts unrealized, so Net P&L reads $17.70 high.
    assert body["all_time_pnl"] == round(body["total_equity"] - STARTING + 17.70, 2)

    assert repair_avg_cost.main(["--portfolio", desk.portfolio_id]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "ANT" in out and "Net P&L moves -17.70" in out
    assert desk.positions_path().read_bytes() == before
    assert not list(desk.positions_path().parent.glob("positions.*.prerepair.csv"))


def test_repair_apply_restates_only_the_cost_cells(seed_portfolio, client, capsys):
    import repair_avg_cost

    desk = seed_portfolio(starting_capital=STARTING, positions=[_rounded_position()],
                          transactions=[BUY, ADD])
    before_bytes = desk.positions_path().read_bytes()
    before = _rows(desk.positions_path())

    assert repair_avg_cost.main(["--portfolio", desk.portfolio_id, "--apply"]) == 0
    assert "RESTATED: 1 position(s)" in capsys.readouterr().out

    backups = list(desk.positions_path().parent.glob("positions.*.prerepair.csv"))
    assert len(backups) == 1 and backups[0].read_bytes() == before_bytes
    after = _rows(desk.positions_path())
    assert list(after[0]) == list(before[0])                     # same columns, same order
    changed = {k for k in before[0] if before[0][k] != after[0][k]}
    # The percentage rounds to 1.57 either way, so only the dollar cells move here.
    assert {"avg_cost_basis", "unrealized_pnl"} <= changed
    assert changed <= {"avg_cost_basis", "unrealized_pnl", "unrealized_pnl_pct"}
    assert float(after[0]["avg_cost_basis"]) * 5370 == pytest.approx(LEDGER_COST, abs=1e-6)
    assert float(after[0]["unrealized_pnl"]) == round(5370 * PRICE - LEDGER_COST, 2)

    _net_pnl_matches_equity(client, desk.portfolio_id)
    # A second pass finds nothing left to restate.
    assert repair_avg_cost.repair_desk(desk.portfolio_id)["changes"] == []


def test_repair_refuses_a_desk_whose_ledger_shares_disagree(seed_portfolio, capsys):
    import repair_avg_cost

    desk = seed_portfolio(starting_capital=STARTING, positions=[_rounded_position(shares=5000)],
                          transactions=[BUY, ADD])
    before = desk.positions_path().read_bytes()

    assert repair_avg_cost.main(["--portfolio", desk.portfolio_id, "--apply"]) == 1
    out = capsys.readouterr().out
    assert "REFUSED" in out and "ANT" in out and "ledger 5370" in out
    assert desk.positions_path().read_bytes() == before
    assert not list(desk.positions_path().parent.glob("positions.*.prerepair.csv"))


def test_repair_leaves_a_desk_that_already_matches(seed_portfolio, capsys):
    import repair_avg_cost

    first_buy_only = _rounded_position(shares=3000, avg=93.50)
    desk = seed_portfolio(starting_capital=STARTING, positions=[first_buy_only], transactions=[BUY])
    before = desk.positions_path().read_bytes()

    assert repair_avg_cost.main(["--portfolio", desk.portfolio_id, "--apply"]) == 0
    assert "every average cost matches the ledger" in capsys.readouterr().out
    assert desk.positions_path().read_bytes() == before
