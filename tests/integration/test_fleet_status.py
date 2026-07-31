"""
Fleet status vector + obligations (Control Room Stage 1, tasks 1.1/1.2).

scripts/fleet_status.py aggregates per-desk operational truth (pending slots,
analyze progress, scan health, frozen quotes, position caps, AI fallback) into
the status vector and obligations feed the Control Room fleet view consumes.
Read-only over the same files the engine already writes; hermetic here via the
isolated MCR_DATA_DIR registry + portfolio dirs from seed_portfolio.
"""
import json
from datetime import datetime, timedelta

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


# ── slot/sidecar builders ────────────────────────────────────────────────────


def _slot_action(ticker: str, proposal_id: str, action: str = "BUY",
                 shares: int = 10, price: float = 100.0) -> dict:
    return {
        "original": {
            "action_type": action, "ticker": ticker, "shares": shares,
            "price": price, "stop_loss": 90.0, "take_profit": 120.0,
            "quant_score": 70, "factor_scores": {}, "regime": "BULL",
            "reason": "test", "proposal_id": proposal_id,
        },
        "decision": "APPROVE", "confidence": 0.9, "ai_reasoning": "test",
    }


def _write_slot(sp, *, trace_id: str, approved=(), modified=(), vetoed=(),
                age_s: float = 0.0, mode: str = "full") -> None:
    import analysis_service
    slot = analysis_service.slot_path(sp.portfolio_id, mode)
    ts = (datetime.now() - timedelta(seconds=age_s)).isoformat()
    slot.write_text(json.dumps({
        "trace_id": trace_id,
        "approved": list(approved),
        "modified": list(modified),
        "vetoed": list(vetoed),
        "summary": {
            "total_proposed": len(approved) + len(modified) + len(vetoed),
            "approved": len(approved), "modified": len(modified),
            "vetoed": len(vetoed), "can_execute": bool(approved or modified),
        },
        "ai_mode": "claude",
        "mode": mode,
        "timestamp": ts,
    }))


def _desk(vector: dict, portfolio_id: str) -> dict:
    matches = [d for d in vector["desks"] if d["portfolio_id"] == portfolio_id]
    assert len(matches) == 1, f"{portfolio_id} not uniquely in vector: {vector}"
    return matches[0]


def _codes(desk: dict) -> list:
    return [e["code"] for e in desk["exceptions"]]


def _exception(desk: dict, code: str) -> dict:
    matches = [e for e in desk["exceptions"] if e["code"] == code]
    assert matches, f"no {code} exception on {desk['portfolio_id']}: {desk['exceptions']}"
    return matches[0]


# ── the two-desk scenario from the plan ──────────────────────────────────────


def test_status_vector_leds_exceptions_and_pulse(seed_portfolio):
    from fleet_status import fleet_status_vector

    # Desk A: pending batch (300s old) + frozen quote.
    desk_a = seed_portfolio(starting_capital=50_000.0)
    _write_slot(
        desk_a, trace_id="trace-a", age_s=300.0,
        approved=[_slot_action("AAPL", "p-buy-aapl", "BUY"),
                  _slot_action("MSFT", "p-sell-msft", "SELL")],
        vetoed=[{"original": {"ticker": "BAD", "proposal_id": "p-bad"},
                 "decision": "REJECT"}],
    )
    (desk_a.portfolio_dir / "stale_prices.json").write_text(
        json.dumps({"AAA": 3, "BBB": 1}))

    # Desk B: degraded scan.
    desk_b = seed_portfolio(starting_capital=50_000.0)
    (desk_b.portfolio_dir / ".scan_health.json").write_text(json.dumps({
        "status": "degraded", "degraded": True, "reasons": ["coverage 24%"],
        "board_after": 220, "watchlist_active": 220, "universe": 495,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }))

    vector = fleet_status_vector()
    assert vector["generated_at"]

    a = _desk(vector, desk_a.portfolio_id)
    assert a["status"] == "active"
    assert a["pending"] == 2
    assert a["pending_age_s"] is not None and 250 < a["pending_age_s"] < 600
    assert a["analyzing"] is False
    frozen = _exception(a, "FROZEN_QUOTES")
    assert frozen["text"] == "1 POSITION USING STALE PRICES"
    assert frozen["info"] is False
    assert a["led"] == "warn"

    b = _desk(vector, desk_b.portfolio_id)
    degraded = _exception(b, "SCAN_DEGRADED")
    assert degraded["text"] == "⚠ SCAN DEGRADED · 220/495"
    assert degraded["info"] is False
    assert b["led"] == "warn"
    assert b["pending"] == 0 and b["pending_age_s"] is None

    # Pulse: desk A holds the only pending batch → exactly one pulse fleet-wide.
    assert a["pulse"] is True
    assert sum(1 for d in vector["desks"] if d["pulse"]) == 1


def test_pulse_goes_to_the_oldest_pending_batch(seed_portfolio):
    from fleet_status import fleet_status_vector

    younger = seed_portfolio(starting_capital=10_000.0)
    _write_slot(younger, trace_id="t-young", age_s=300.0,
                approved=[_slot_action("AAPL", "p1")])
    older = seed_portfolio(starting_capital=10_000.0)
    _write_slot(older, trace_id="t-old", age_s=900.0,
                approved=[_slot_action("MSFT", "p2")])

    vector = fleet_status_vector()
    assert _desk(vector, older.portfolio_id)["pulse"] is True
    assert _desk(vector, younger.portfolio_id)["pulse"] is False
    assert sum(1 for d in vector["desks"] if d["pulse"]) == 1


def test_incubating_desk_reads_info_and_paused_reads_off(seed_portfolio):
    from fleet_status import fleet_status_vector
    from portfolio_registry import load_registry, save_registry

    incubating = seed_portfolio(starting_capital=10_000.0)
    paused = seed_portfolio(starting_capital=10_000.0)
    registry = load_registry()
    registry["portfolios"][incubating.portfolio_id]["status"] = "incubating"
    registry["portfolios"][paused.portfolio_id]["status"] = "paused"
    save_registry(registry)

    vector = fleet_status_vector()

    inc = _desk(vector, incubating.portfolio_id)
    assert inc["status"] == "incubating"
    assert inc["led"] == "info"
    exc = _exception(inc, "INCUBATING")
    assert exc["text"] == "INCUBATING — CANNOT EXECUTE"
    assert exc["info"] is True

    off = _desk(vector, paused.portfolio_id)
    assert off["status"] == "paused"
    assert off["led"] == "off"
    assert off["pending"] == 0 and off["exceptions"] == [] and off["pulse"] is False


def test_incubating_pending_slot_never_pulses(seed_portfolio):
    """An incubating desk cannot execute, so its analyze slot is research, not
    an authorization obligation — it must not claim the fleet pulse."""
    from fleet_status import fleet_status_vector, fleet_obligations
    from portfolio_registry import load_registry, save_registry

    inc = seed_portfolio(starting_capital=10_000.0)
    registry = load_registry()
    registry["portfolios"][inc.portfolio_id]["status"] = "incubating"
    save_registry(registry)
    _write_slot(inc, trace_id="t-inc", age_s=500.0,
                approved=[_slot_action("AAPL", "p-inc")])

    vector = fleet_status_vector()
    desk = _desk(vector, inc.portfolio_id)
    assert desk["pending"] == 0
    assert desk["pulse"] is False

    kinds = [(i["kind"], i["portfolio_id"]) for i in fleet_obligations()["items"]]
    assert ("pending_batch", inc.portfolio_id) not in kinds


def test_over_cap_exception(seed_portfolio):
    from fleet_status import fleet_status_vector

    positions = [
        {
            "ticker": t, "shares": 10, "avg_cost_basis": 10.0,
            "current_price": 10.0, "market_value": 100.0,
            "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
            "stop_loss": 9.0, "take_profit": 12.0,
            "entry_date": "2026-07-01", "day_change": 0.0,
            "day_change_pct": 0.0, "price_high": 10.0,
        }
        for t in ("AAA", "BBB", "CCC")
    ]
    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={
            "ai_driven": True,
            "max_positions": 2,
            "enforce_max_positions": True,
        },
        positions=positions,
    )

    vector = fleet_status_vector()
    desk = _desk(vector, sp.portfolio_id)
    exc = _exception(desk, "OVER_CAP")
    assert exc["text"] == "⚠ OVER CAP 3>2 · REDUCE-ONLY"
    assert desk["led"] == "warn"


def test_fallback_exception_reads_fault(seed_portfolio):
    from fleet_status import fleet_status_vector

    sp = seed_portfolio(starting_capital=10_000.0)
    ddir = sp.portfolio_dir / "decisions"
    ddir.mkdir(parents=True, exist_ok=True)
    trace_id = f"{sp.portfolio_id}_20260730_090000_abcd"
    (ddir / f"{trace_id}.json").write_text(json.dumps({
        "trace_id": trace_id, "portfolio_id": sp.portfolio_id,
        "portfolio_name": sp.portfolio_id, "analyze_mode": "full",
        "branch": "ai_driven", "started_at": "2026-07-30T09:00:00",
        "completed_at": "2026-07-30T09:01:00", "duration_ms": 60000,
        "final_summary": {}, "config_snapshot": {},
        "steps": [{"step_type": "ai_allocator_fallback",
                   "step_name": "ai_allocator_fallback",
                   "started_at": "2026-07-30T09:00:30", "duration_ms": 5,
                   "error": None, "reason": "client unavailable",
                   "mechanical_sells": 0}],
        "execute_step": None,
    }))
    with (ddir / ".index.jsonl").open("a") as f:
        f.write(json.dumps({
            "trace_id": trace_id, "timestamp": "2026-07-30T09:00:00",
            "mode": "full", "branch": "ai_driven", "approved": 0,
            "modified": 0, "vetoed": 0, "tickers": [], "proposal_ids": [],
        }) + "\n")

    vector = fleet_status_vector()
    desk = _desk(vector, sp.portfolio_id)
    exc = _exception(desk, "FALLBACK")
    assert exc["text"] == "⚠ AI BYPASSED — MECHANICAL FALLBACK"
    assert desk["led"] == "fault"


def test_analyzing_flag_from_progress_doc(seed_portfolio):
    from fleet_status import fleet_status_vector, fleet_obligations

    sp = seed_portfolio(starting_capital=10_000.0)
    (sp.portfolio_dir / ".analyze_progress.json").write_text(json.dumps({
        "portfolio_id": sp.portfolio_id, "mode": "full", "status": "running",
        "started_at": (datetime.now() - timedelta(seconds=30)).isoformat(timespec="seconds"),
        "stages": [{"name": "scan_started", "at_ms": 10, "payload": {}}],
        "thinking": "", "counters": {},
    }))

    desk = _desk(fleet_status_vector(), sp.portfolio_id)
    assert desk["analyzing"] is True

    running = [i for i in fleet_obligations()["items"]
               if i["kind"] == "analysis_running"
               and i["portfolio_id"] == sp.portfolio_id]
    assert len(running) == 1
    assert running[0]["age_s"] is not None and running[0]["age_s"] > 0


# ── obligations ──────────────────────────────────────────────────────────────


def test_obligations_pending_batches_oldest_first_with_batch_detail(seed_portfolio):
    from fleet_status import fleet_obligations

    younger = seed_portfolio(starting_capital=10_000.0)
    _write_slot(
        younger, trace_id="trace-young", age_s=120.0,
        approved=[_slot_action("AAPL", "p-b1", "BUY"),
                  _slot_action("MSFT", "p-s1", "SELL")],
        vetoed=[{"original": {"ticker": "BAD", "proposal_id": "p-v1"},
                 "decision": "REJECT"}],
    )
    older = seed_portfolio(starting_capital=10_000.0)
    _write_slot(older, trace_id="trace-old", age_s=600.0,
                approved=[_slot_action("OGN", "p-b2", "BUY")])
    # Non-pending obligation rides along: degraded scan on the younger desk.
    (younger.portfolio_dir / ".scan_health.json").write_text(json.dumps({
        "status": "degraded", "degraded": True, "reasons": ["coverage"],
        "board_after": 10, "universe": 100,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }))

    obligations = fleet_obligations()
    assert obligations["generated_at"]
    items = obligations["items"]
    pending = [i for i in items if i["kind"] == "pending_batch"]
    assert [i["portfolio_id"] for i in pending] == [
        older.portfolio_id, younger.portfolio_id,
    ], "pending batches must sort oldest first"

    batch = pending[1]["batch"]
    assert batch["counts"] == {"BUY": 1, "SELL": 1}
    assert batch["validator_rejected"] == 1
    assert batch["mode"] == "full"
    assert batch["trace_id"] == "trace-young"
    assert batch["sells_fund_buys"] == {"sells": 1, "buys": 1}
    # Terminology contract: "proposed trades — undecided", portfolio noun only.
    assert pending[1]["headline"] == (
        f"{younger.portfolio_id.upper()} · 2 proposed trades — undecided"
    )
    assert pending[1]["detail"] == "1 sells fund 1 buys · 1 validator-rejected"
    for item in pending:
        assert "desk" not in item["headline"].lower()
        assert "open decisions" not in item["headline"].lower()
        assert item["detail"]
        assert item["age_s"] is not None and item["age_s"] > 0

    assert any(i["kind"] == "degraded_scan"
               and i["portfolio_id"] == younger.portfolio_id for i in items)


def test_obligations_frozen_quotes_and_over_cap_kinds(seed_portfolio):
    from fleet_status import fleet_obligations

    sp = seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"max_positions": 1, "enforce_max_positions": True},
        positions=[
            {
                "ticker": t, "shares": 10, "avg_cost_basis": 10.0,
                "current_price": 10.0, "market_value": 100.0,
                "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
                "stop_loss": 9.0, "take_profit": 12.0,
                "entry_date": "2026-07-01", "day_change": 0.0,
                "day_change_pct": 0.0, "price_high": 10.0,
            }
            for t in ("AAA", "BBB")
        ],
    )
    (sp.portfolio_dir / "stale_prices.json").write_text(
        json.dumps({"AAA": 2, "BBB": 4}))

    kinds = {i["kind"] for i in fleet_obligations()["items"]
             if i["portfolio_id"] == sp.portfolio_id}
    assert "frozen_quotes" in kinds
    assert "over_cap" in kinds


# ── API routes (task 1.2) ────────────────────────────────────────────────────


def test_api_fleet_status_vector_and_obligations(seed_portfolio):
    from fastapi.testclient import TestClient
    from api.main import app

    sp = seed_portfolio(starting_capital=10_000.0)
    _write_slot(sp, trace_id="trace-api", age_s=60.0,
                approved=[_slot_action("AAPL", "p-api")])

    client = TestClient(app)

    r = client.get("/api/fleet/status-vector")
    assert r.status_code == 200
    body = r.json()
    assert "generated_at" in body
    desk = [d for d in body["desks"] if d["portfolio_id"] == sp.portfolio_id]
    assert desk and desk[0]["pending"] == 1

    r = client.get("/api/fleet/obligations")
    assert r.status_code == 200
    body = r.json()
    assert any(i["kind"] == "pending_batch"
               and i["portfolio_id"] == sp.portfolio_id
               for i in body["items"])
