"""
Execute preview (Control Room Stage 1, task 1.4).

analysis_service.preview_slot gives engine-truth feasibility for an
operator-selected subset of the pending batch WITHOUT claiming the slot,
without live prices, and without any writes — the same
portfolio_constraints.evaluate the execute path re-runs, so the console never
arms a batch the engine would shrink (spec §3).
"""
import json

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


@pytest.fixture
def no_network_state(monkeypatch):
    """Preview is a read-only, zero-network path: regime detection is stubbed
    and any price fetch is a hard failure."""
    import portfolio_state
    import market_regime

    stub = market_regime.RegimeAnalysis(
        regime=market_regime.MarketRegime.UNKNOWN, benchmark_symbol="N/A",
        current_price=0, sma_50=0, sma_200=0, above_50=False, above_200=False,
        regime_strength="unknown",
    )
    monkeypatch.setattr(portfolio_state, "_get_cached_regime_analysis",
                        lambda config=None: stub)

    def _no_fetch(*args, **kwargs):
        raise AssertionError("preview must never fetch prices")

    monkeypatch.setattr(portfolio_state, "fetch_prices_batch", _no_fetch)


def _sell(ticker: str, proposal_id: str, shares: int, price: float) -> dict:
    return {
        "original": {
            "action_type": "SELL", "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": 0.0, "take_profit": 0.0,
            "quant_score": 0, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _buy(ticker: str, proposal_id: str, shares: int, price: float,
         stop: float) -> dict:
    return {
        "original": {
            "action_type": "BUY", "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": stop, "take_profit": price * 1.5,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _seed_preview_desk(seed_portfolio):
    """CORT-style funding book: one held position whose sale funds the buys.

    cash = 100_000 - 99_500 = 500; CORT 2000 sh @ 50 = 100_000 market value.
    """
    sp = seed_portfolio(
        starting_capital=100_000.0,
        config_overrides={"ai_driven": True},
        positions=[{
            "ticker": "CORT", "shares": 2000, "avg_cost_basis": 49.75,
            "current_price": 50.0, "market_value": 100_000.0,
            "unrealized_pnl": 500.0, "unrealized_pnl_pct": 0.5,
            "stop_loss": 45.0, "take_profit": 60.0,
            "entry_date": "2026-07-01", "day_change": 0.0,
            "day_change_pct": 0.0, "price_high": 50.0,
        }],
        transactions=[{
            "transaction_id": "seed-cort", "date": "2026-07-01T09:30:00",
            "ticker": "CORT", "action": "BUY", "shares": 2000, "price": 49.75,
            "total_value": 99_500.0, "stop_loss": 45.0, "take_profit": 60.0,
            "reason": "SEED", "regime_at_entry": "BULL",
            "composite_score": 70.0, "factor_scores": "{}", "signal_rank": 1,
            "trade_rationale": "{}",
        }],
    )
    import analysis_service
    slot = {
        "trace_id": "trace-preview",
        "approved": [
            _sell("CORT", "p-sell-cort", 2000, 50.0),
            _buy("OGN", "p-buy-ogn", 300, 40.0, 39.0),
            _buy("LEGH", "p-buy-legh", 200, 20.0, 19.5),
        ],
        "modified": [
            {**_buy("MODX", "p-buy-modx", 10, 10.0, 9.5),
             "decision": "MODIFY", "modified_shares": 5},
        ],
        "vetoed": [],
        "summary": {"total_proposed": 4, "approved": 3, "modified": 1,
                    "vetoed": 0, "can_execute": True},
        "portfolio_context": {"sector_map": {}},
        "ai_mode": "claude",
        "mode": "full",
        "timestamp": "2026-07-30T09:00:00",
    }
    analysis_service.slot_path(sp.portfolio_id).write_text(json.dumps(slot))
    return sp


ALL_IDS = ["p-sell-cort", "p-buy-ogn", "p-buy-legh", "p-buy-modx"]


def test_full_batch_is_feasible(seed_portfolio, no_network_state):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    preview = analysis_service.preview_slot(sp.portfolio_id, ALL_IDS)

    assert preview["feasible"] is True
    assert preview["cash_now"] == pytest.approx(500.0)
    assert preview["proceeds"] == pytest.approx(100_000.0)
    assert preview["cost"] == pytest.approx(16_050.0)
    assert preview["cash_after"] == pytest.approx(84_450.0)
    assert preview["shortfall"] == 0.0
    assert preview["dependent_buys"] == []
    assert preview["constraint_source"] == "portfolio_constraints.evaluate"
    assert preview["trace_id"] == "trace-preview"
    assert preview["mode"] == "full"
    assert preview["prices"] == "decision_time"

    by_id = {d["proposal_id"]: d for d in preview["decisions"]}
    assert set(by_id) == set(ALL_IDS)
    for d in preview["decisions"]:
        assert d["outcome"] == "ACCEPT"
        assert d["authorized_shares"] == d["requested_shares"]
    # The MODIFY overlay is the requested amount, not the original 10.
    assert by_id["p-buy-modx"]["requested_shares"] == 5
    assert by_id["p-sell-cort"]["action_type"] == "SELL"


def test_rejecting_the_funding_sell_names_dependent_buys(
    seed_portfolio, no_network_state,
):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    accepted = ["p-buy-ogn", "p-buy-legh", "p-buy-modx"]
    preview = analysis_service.preview_slot(sp.portfolio_id, accepted)

    assert preview["feasible"] is False
    assert preview["proceeds"] == 0.0
    assert preview["cost"] == pytest.approx(16_050.0)
    assert preview["shortfall"] == pytest.approx(15_550.0)
    assert preview["cash_after"] == pytest.approx(0.0)
    assert preview["dependent_buys"] == ["OGN", "LEGH", "MODX"]

    by_id = {d["proposal_id"]: d for d in preview["decisions"]}
    assert set(by_id) == set(accepted)
    ogn = by_id["p-buy-ogn"]
    assert ogn["outcome"] == "RESIZE"
    assert ogn["authorized_shares"] < ogn["requested_shares"]
    assert "INSUFFICIENT_CASH" in ogn["reason_codes"]
    assert by_id["p-buy-modx"]["outcome"] == "REJECT"

    # Re-accepting the funding sell restores feasibility (the CORT case).
    again = analysis_service.preview_slot(sp.portfolio_id, ALL_IDS)
    assert again["feasible"] is True
    assert again["dependent_buys"] == []


def test_sells_only_subset(seed_portfolio, no_network_state):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    preview = analysis_service.preview_slot(sp.portfolio_id, ["p-sell-cort"])

    assert preview["feasible"] is True
    assert preview["proceeds"] == pytest.approx(100_000.0)
    assert preview["cost"] == 0.0
    assert preview["cash_after"] == pytest.approx(100_500.0)
    assert len(preview["decisions"]) == 1
    assert preview["decisions"][0]["outcome"] == "ACCEPT"


def test_empty_subset(seed_portfolio, no_network_state):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    preview = analysis_service.preview_slot(sp.portfolio_id, [])

    assert preview["feasible"] is True
    assert preview["decisions"] == []
    assert preview["proceeds"] == 0.0
    assert preview["cost"] == 0.0
    assert preview["cash_after"] == pytest.approx(preview["cash_now"])
    assert preview["shortfall"] == 0.0


def test_unknown_proposal_id_rejected(seed_portfolio, no_network_state):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    with pytest.raises(ValueError, match="not present"):
        analysis_service.preview_slot(sp.portfolio_id, ["p-not-here"])


def test_no_slot_raises_no_analysis(seed_portfolio, no_network_state):
    import analysis_service

    sp = seed_portfolio(starting_capital=10_000.0)
    with pytest.raises(analysis_service.NoAnalysisToExecute):
        analysis_service.preview_slot(sp.portfolio_id, [])


def test_preview_never_touches_the_slot(seed_portfolio, no_network_state):
    import analysis_service

    sp = _seed_preview_desk(seed_portfolio)
    slot = analysis_service.slot_path(sp.portfolio_id)
    before = slot.read_bytes()

    analysis_service.preview_slot(sp.portfolio_id, ALL_IDS)

    assert slot.read_bytes() == before, "preview mutated the pending slot"
    assert not analysis_service.executing_path(sp.portfolio_id).exists(), (
        "preview claimed the slot"
    )


def test_api_execute_preview(seed_portfolio, no_network_state):
    from fastapi.testclient import TestClient
    from api.main import app

    sp = _seed_preview_desk(seed_portfolio)
    client = TestClient(app)

    r = client.post(f"/api/{sp.portfolio_id}/execute/preview",
                    json={"accepted_proposal_ids": ALL_IDS})
    assert r.status_code == 200
    body = r.json()
    assert body["feasible"] is True
    assert body["constraint_source"] == "portfolio_constraints.evaluate"

    r = client.post(f"/api/{sp.portfolio_id}/execute/preview",
                    json={"accepted_proposal_ids": ["p-not-here"]})
    assert r.status_code == 400

    # No pending slot → 400, consistent with /execute.
    other = seed_portfolio(starting_capital=10_000.0)
    r = client.post(f"/api/{other.portfolio_id}/execute/preview",
                    json={"accepted_proposal_ids": []})
    assert r.status_code == 400


def _seed_snapshot_desk(seed_portfolio):
    import analysis_service
    sp = seed_portfolio(
        starting_capital=9200.0,
        config_overrides={"max_position_pct": 100.0, "max_invested_pct": 98.0,
                          "min_cash_pct": 0.0},
        positions=[{"ticker": "OLD", "shares": 100, "current_price": 90.0,
                    "market_value": 9000.0, "stop_loss": 80.0}],
        transactions=[{"transaction_id": "seed", "date": "2026-09-25",
                       "ticker": "OLD", "action": "BUY", "shares": 100,
                       "price": 90.0, "total_value": 9000.0}],
    )
    slot = {"trace_id": "snapshot", "approved": [
        _sell("OLD", "sell", 100, 100.0),
        _buy("NEW", "buy", 98, 100.0, 99.5),
    ], "modified": [], "portfolio_context": {
        "total_equity": 10200.0, "cash": 200.0,
        "positions": [{"ticker": "OLD", "shares": 100,
                       "weight": 10000 / 10200 * 100}],
    }}
    path = analysis_service.slot_path(sp.portfolio_id)
    path.write_text(json.dumps(slot))
    return sp, path, slot


def test_preview_reuses_analysis_marks_instead_of_older_saved_prices(
    seed_portfolio, no_network_state,
):
    import analysis_service
    sp, path, slot = _seed_snapshot_desk(seed_portfolio)
    before = path.read_bytes()
    positions_path = path.parent / "positions.csv"
    positions_before = positions_path.read_bytes()
    preview = analysis_service.preview_slot(sp.portfolio_id, ["sell", "buy"])
    assert preview["feasible"] is True
    assert preview["book_prices"] == "analysis_snapshot"
    assert preview["decisions"][1]["authorized_shares"] == 98
    assert path.read_bytes() == before
    assert positions_path.read_bytes() == positions_before

    # The old mixed-price path falsely reduced this same fully funded batch.
    slot["portfolio_context"] = {}
    path.write_text(json.dumps(slot))
    stale = analysis_service.preview_slot(sp.portfolio_id, ["sell", "buy"])
    assert stale["feasible"] is False
    assert "MAX_INVESTED_PCT" in stale["decisions"][1]["reason_codes"]


def test_partial_fill_retry_uses_remaining_book(seed_portfolio, no_network_state):
    import analysis_service
    sp, path, slot = _seed_snapshot_desk(seed_portfolio)
    slot["portfolio_context"]["cash"] = 0.0  # pre-execution cash is obsolete
    slot["retry_state"] = {"completed": 1, "remaining": 2}
    path.write_text(json.dumps(slot))
    result = analysis_service.preview_slot(sp.portfolio_id, ["sell", "buy"])
    assert result["book_prices"] == "persisted"
    assert result["cash_now"] == 200.0


@pytest.mark.parametrize("changed", ["cash", "shares", "ticker", "weight"])
def test_snapshot_does_not_hide_changed_books_or_invalid_values(
    seed_portfolio, no_network_state, changed,
):
    import analysis_service
    sp, path, slot = _seed_snapshot_desk(seed_portfolio)
    context = slot["portfolio_context"]
    if changed == "cash":
        context["cash"] += 100
    elif changed == "shares":
        context["positions"][0]["shares"] += 1
    elif changed == "ticker":
        context["positions"][0]["ticker"] = "OTHER"
    else:
        context["positions"][0]["weight"] = float("nan")
    path.write_text(json.dumps(slot))
    with pytest.raises(analysis_service.ExecuteConflict, match="Run Analyze again"):
        analysis_service.preview_slot(sp.portfolio_id, ["sell", "buy"])
