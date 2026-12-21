"""Mission tracker: return-target sprints behind the per-desk ``mission`` switch.

A sprint is won at start x 1.15 and failed at start x 0.90. Won: sell
everything, buy nothing, re-arm once flat. Failed: sell everything, buy nothing
until the operator restarts. Only Analyze and the operator restart write the
ledger; a GET never does. Unknown equity and a corrupt ledger make no
transition, and a corrupt ledger never raises.
"""
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

import mission
from ai_allocator import _build_allocation_prompt, _validate_allocation
from market_regime import MarketRegime

PID = "_test_mission"
NOW = datetime(2026, 12, 10, 10, 30)
ON = {"mission": {"enabled": True, "target_pct": 15.0, "floor_pct": 10.0,
                  "on_target": "rearm", "on_floor": "stop"}}
BASE_CONFIG = {"starting_capital": 100_000.0, "created_at": "2026-11-28T09:22:24", **ON}


def _positions(rows=(("AAA", 100, 500.0),)):
    if not rows:
        return pd.DataFrame(columns=["ticker", "shares", "current_price", "market_value"])
    return pd.DataFrame([{"ticker": t, "shares": n, "current_price": px, "market_value": n * px,
                          "avg_cost_basis": px, "unrealized_pnl_pct": 0.0, "stop_loss": px * 0.9,
                          "take_profit": px * 1.3, "entry_date": "2026-12-01"}
                         for t, n, px in rows])


def _snapshots(rows):
    return pd.DataFrame([{"date": d, "cash": 0.0, "positions_value": e, "total_equity": e,
                          "day_pnl": 0.0, "day_pnl_pct": 0.0} for d, e in rows])


def _state(*, equity=105_000.0, positions=None, snapshots=(), transactions=None,
           priced=True, config=None):
    positions = _positions() if positions is None else positions
    tickers = positions["ticker"].tolist() if not positions.empty else []
    return SimpleNamespace(
        portfolio_id=PID, config={**BASE_CONFIG, **(config or {})}, total_equity=equity,
        cash=equity - float(positions["market_value"].sum()) if not positions.empty else equity,
        positions=positions, num_positions=len(positions),
        price_cache={t: 1.0 for t in tickers} if priced else {},
        snapshots=_snapshots(snapshots),
        transactions=transactions if transactions is not None else pd.DataFrame(
            columns=["date", "action", "ticker", "shares", "price", "total_value"]),
    )


def _ledger_file():
    return mission.ledger_path(PID)


def _write(doc):
    path = _ledger_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))


def _running(n=1, start=100_000.0, started="2026-11-28T09:22:24", history=()):
    settings = mission.settings_from_config(ON)
    sprint = mission.new_sprint(n, datetime.fromisoformat(started), start, settings)
    return {"version": 1, "portfolio_id": PID, "sprints": [*history, sprint]}


# ── Config contract ──────────────────────────────────────────────────────────


def test_config_block_validates_and_is_off_when_absent():
    from config_keys import strip_ignored_keys
    from portfolio_config import migrate_config_document

    base = {"starting_capital": 50_000.0, "ai_driven": True}
    assert "mission" not in migrate_config_document(base)
    assert mission.settings_from_config(base) is None
    assert mission.settings_from_config({"mission": {"enabled": False}}) is None
    doc = migrate_config_document({**base, **ON})
    assert doc["mission"] == ON["mission"]
    assert mission.settings_from_config(doc) == mission.MissionSettings(15.0, 10.0, "rearm", "stop")
    # Defaults fill the rest when only the switch is given.
    assert mission.settings_from_config({"mission": {"enabled": True}}) == mission.MissionSettings(
        15.0, 10.0, "rearm", "stop")
    assert strip_ignored_keys(ON) == ON


@pytest.mark.parametrize("block, message", [
    ("on", "mission must be an object"),
    ({}, "mission.enabled must be true or false"),
    ({"enabled": "true"}, "mission.enabled must be true or false"),
    ({"enabled": True, "target_pct": True}, "mission.target_pct"),
    ({"enabled": True, "target_pct": "15"}, "mission.target_pct"),
    ({"enabled": True, "target_pct": 0}, "mission.target_pct"),
    ({"enabled": True, "target_pct": float("nan")}, "mission.target_pct"),
    ({"enabled": True, "floor_pct": 100}, "mission.floor_pct"),
    ({"enabled": True, "floor_pct": -5}, "mission.floor_pct"),
    ({"enabled": True, "on_target": "hold"}, "mission.on_target"),
    ({"enabled": True, "on_floor": "rearm"}, "mission.on_floor"),
    ({"enabled": True, "taget_pct": 15}, "unknown keys: taget_pct"),
])
def test_config_block_rejects_bad_values(block, message):
    from portfolio_config import ConfigContractError, migrate_config_document
    with pytest.raises(ConfigContractError, match=message):
        migrate_config_document({"starting_capital": 50_000.0, "mission": block})


# ── Seed ─────────────────────────────────────────────────────────────────────


def test_first_analyze_seeds_sprint_one_from_starting_capital_and_created_at():
    assert not _ledger_file().exists()
    view = mission.observe_at_analyze(_state(), now=NOW)
    doc = json.loads(_ledger_file().read_text())
    [s1] = doc["sprints"]
    assert (s1["n"], s1["started_at"], s1["status"]) == (1, "2026-11-28T09:22:24", "running")
    assert (s1["start_equity"], s1["target_equity"], s1["floor_equity"]) == (100_000.0, 115_000.0, 90_000.0)
    assert view["status"] == "running" and view["current"]["progress_pct"] == 33.3


def test_switch_off_reads_and_writes_nothing():
    state = _state(config={"mission": {"enabled": False}})
    assert mission.observe_at_analyze(state, now=NOW) == {"enabled": False, "status": "off"}
    assert not _ledger_file().exists()
    assert mission.prompt_block({"enabled": False, "status": "off"}) == ""
    assert mission.buy_halt_reason({"enabled": False, "status": "off"}) is None


# ── Transitions ──────────────────────────────────────────────────────────────


def test_target_hit_from_a_daily_close_between_analyzes_is_not_missed():
    _write(_running())
    # Equity is back under the target now, but Dec 4 closed above it.
    state = _state(equity=112_000.0, snapshots=[("2026-12-03", 108_000.0),
                                                ("2026-12-04", 115_400.0),
                                                ("2026-12-05", 111_000.0)])
    view = mission.observe_at_analyze(state, now=NOW)
    s1 = json.loads(_ledger_file().read_text())["sprints"][0]
    assert (s1["status"], s1["hit_at"], s1["hit_equity"], s1["hit_source"]) == (
        "won", "2026-12-04T16:00:00", 115_400.0, "daily_close")
    assert view["status"] == "won" and view["current"]["sessions"] == 2
    assert mission.buy_halt_reason(view)


def test_target_hit_from_live_equity():
    _write(_running())
    view = mission.observe_at_analyze(_state(equity=115_000.0), now=NOW)
    s1 = json.loads(_ledger_file().read_text())["sprints"][0]
    assert (s1["status"], s1["hit_at"], s1["hit_source"]) == ("won", "2026-12-10T10:30:00", "live")
    assert view["status"] == "won"


def test_floor_hit_fails_the_mission_and_stays_failed():
    _write(_running())
    view = mission.observe_at_analyze(_state(equity=89_900.0), now=NOW)
    assert view["status"] == "failed" and view["can_restart"] is True
    # Recovering later does not un-fail it, and a flat book does not re-arm it.
    later = mission.observe_at_analyze(_state(equity=120_000.0, positions=_positions(())),
                                       now=datetime(2026, 12, 11, 10, 0))
    doc = json.loads(_ledger_file().read_text())
    assert later["status"] == "failed" and len(doc["sprints"]) == 1


def test_first_crossing_wins_when_both_appear():
    _write(_running())
    state = _state(equity=116_000.0, snapshots=[("2026-12-02", 89_000.0)])
    assert mission.observe_at_analyze(state, now=NOW)["status"] == "failed"


def test_rearm_only_once_the_book_is_flat():
    _write(_running())
    mission.observe_at_analyze(_state(equity=116_000.0), now=NOW)
    # Still holding: stays won, no new sprint.
    held = mission.observe_at_analyze(_state(equity=117_000.0), now=datetime(2026, 12, 11, 10))
    assert held["status"] == "won" and len(json.loads(_ledger_file().read_text())["sprints"]) == 1
    # Flat: the next sprint starts at current equity.
    flat = mission.observe_at_analyze(_state(equity=116_500.0, positions=_positions(())),
                                      now=datetime(2026, 12, 12, 10))
    s1, s2 = json.loads(_ledger_file().read_text())["sprints"]
    assert s1["status"] == "won" and s1["closed_at"] == "2026-12-12T10:00:00"
    assert (s2["n"], s2["status"], s2["start_equity"]) == (2, "running", 116_500.0)
    assert (s2["target_equity"], s2["floor_equity"]) == (133_975.0, 104_850.0)
    assert flat["status"] == "running" and mission.buy_halt_reason(flat) is None
    assert flat["history"][0]["n"] == 1


def test_on_target_stop_waits_for_the_operator():
    _write(_running())
    config = {"mission": {**ON["mission"], "on_target": "stop"}}
    mission.observe_at_analyze(_state(equity=116_000.0, config=config), now=NOW)
    view = mission.observe_at_analyze(_state(equity=116_000.0, positions=_positions(()), config=config),
                                      now=datetime(2026, 12, 11, 10))
    assert view["status"] == "won" and view["can_restart"] and not view["awaiting_rearm"]


@pytest.mark.parametrize("state_kwargs", [
    {"equity": 120_000.0, "priced": False},          # a holding has no live price
    {"equity": float("nan")},
    {"equity": 0.0},
])
def test_unknown_or_degraded_equity_makes_no_transition(state_kwargs):
    _write(_running())
    before = _ledger_file().read_bytes()
    state = _state(snapshots=[("2026-12-04", 120_000.0)], **state_kwargs)
    view = mission.observe_at_analyze(state, now=NOW)
    assert _ledger_file().read_bytes() == before
    assert view["status"] == "running"


def test_a_deposit_never_wins_a_sprint():
    _write(_running())
    deposit = pd.DataFrame([{"date": "2026-12-01T10:00:00", "action": "DEPOSIT", "ticker": "CASH",
                             "shares": 0, "price": 0, "total_value": 50_000.0}])
    view = mission.observe_at_analyze(
        _state(equity=152_000.0, transactions=deposit, snapshots=[("2026-12-02", 151_000.0)]), now=NOW)
    assert view["status"] == "running"
    assert view["current"]["capital_moved"] == 50_000.0
    assert view["current"]["progress_pct"] == 13.3
    assert "$50,000 was deposited" in mission.prompt_block(view)


def test_a_close_before_the_sprint_started_does_not_count():
    # Re-armed after the Dec 4 close: that day's row is the old sprint's book.
    _write(_running(start=100_000.0, started="2026-12-04T19:00:00"))
    view = mission.observe_at_analyze(_state(equity=101_000.0, snapshots=[("2026-12-04", 130_000.0)]),
                                      now=NOW)
    assert view["status"] == "running" and view["current"]["sessions"] == 0


@pytest.mark.parametrize("content", [
    "{not json", "[]", json.dumps({"sprints": []}),
    json.dumps({"sprints": [{"n": 1, "status": "winning"}]}),
])
def test_corrupt_ledger_is_unavailable_never_raises_and_is_left_alone(content):
    path = _ledger_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    view = mission.observe_at_analyze(_state(equity=200_000.0), now=NOW)
    assert path.read_text() == content
    assert view["status"] == "unavailable" and view["error"]
    assert mission.buy_halt_reason(view) == "mission status could not be read this run"
    assert "could not be read" in mission.prompt_block(view)
    read = mission.read_view(PID, load_state=lambda pid: _state(), now=NOW)
    assert read["status"] == "unavailable"


def test_read_view_never_writes():
    view = mission.read_view(PID, load_state=lambda pid: _state(), now=NOW)
    assert view["status"] == "no_ledger" and not _ledger_file().exists()
    assert view["current"]["target_equity"] == 115_000.0
    _write(_running())
    before = _ledger_file().read_bytes()
    assert mission.read_view(PID, load_state=lambda pid: _state(equity=200_000.0), now=NOW)["status"] == "running"
    assert _ledger_file().read_bytes() == before


def test_read_view_survives_unreadable_books():
    def broken(pid):
        raise OSError("disk")
    assert mission.read_view(PID, load_state=broken)["status"] == "unavailable"


# ── Operator restart ─────────────────────────────────────────────────────────


def _loader(state):
    return lambda pid, fetch: state


def test_restart_refused_unless_failed_or_won_and_flat():
    with pytest.raises(mission.MissionRefused, match="not started"):
        mission.restart(PID, load_state=_loader(_state()), now=NOW)
    _write(_running())
    with pytest.raises(mission.MissionRefused, match="still running"):
        mission.restart(PID, load_state=_loader(_state()), now=NOW)
    mission.observe_at_analyze(_state(equity=116_000.0), now=NOW)
    with pytest.raises(mission.MissionRefused, match="sell every position"):
        mission.restart(PID, load_state=_loader(_state(equity=116_000.0)), now=NOW)
    view = mission.restart(PID, load_state=_loader(_state(equity=116_000.0, positions=_positions(()))),
                           now=datetime(2026, 12, 11, 9))
    assert view["status"] == "running" and view["current"]["n"] == 2


def test_restart_after_failure_starts_a_new_sprint_at_current_equity():
    _write(_running())
    mission.observe_at_analyze(_state(equity=89_000.0), now=NOW)
    with pytest.raises(mission.MissionRefused, match="not known"):
        mission.restart(PID, load_state=_loader(_state(equity=89_000.0, priced=False)), now=NOW)
    view = mission.restart(PID, load_state=_loader(_state(equity=88_500.0, positions=_positions(()))),
                           now=datetime(2026, 12, 11, 9))
    s1, s2 = json.loads(_ledger_file().read_text())["sprints"]
    assert s1["status"] == "failed" and s1["closed_by"] == "operator"
    assert (s2["start_equity"], s2["target_equity"], s2["floor_equity"]) == (88_500.0, 101_775.0, 79_650.0)
    assert view["history"][0]["status"] == "failed"


def test_restart_refuses_when_the_mission_is_off():
    with pytest.raises(mission.MissionRefused, match="does not run a mission"):
        mission.restart(PID, load_state=_loader(_state(config={"mission": {"enabled": False}})), now=NOW)


# ── PM brief ─────────────────────────────────────────────────────────────────


def _won_view():
    history = [{**mission.new_sprint(1, datetime(2026, 11, 28, 9), 100_000.0,
                                     mission.settings_from_config(ON)),
                "status": "won", "hit_at": "2026-12-04T16:00:00", "hit_equity": 115_400.0,
                "hit_source": "daily_close", "closed_at": "2026-12-05T10:00:00"}]
    doc = _running(n=2, start=115_400.0, started="2026-12-05T10:00:00", history=history)
    doc["sprints"][-1].update(status="won", hit_at="2026-12-09T16:00:00", hit_equity=133_000.0,
                              hit_source="daily_close")
    snaps = _snapshots([("2026-12-01", 104_000), ("2026-12-02", 109_000), ("2026-12-03", 112_000),
                        ("2026-12-04", 115_400), ("2026-12-05", 118_000), ("2026-12-08", 125_000),
                        ("2026-12-09", 133_000)])
    return mission.build_view(BASE_CONFIG, doc, equity=mission.Equity(132_000.0, True),
                              snapshots=snaps, num_positions=1, now=NOW)


def _prompt(view):
    state = _state()
    with patch("ai_allocator.get_macro_context", return_value=""):
        return _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=[], sector_map={},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=55_000.0, info_cache={}, regime_analysis=None,
            prompt_extras=None, portfolio_id=PID, mode="full",
            mission_block=mission.prompt_block(view),
        )


def test_prompt_block_running():
    view = mission.build_view(BASE_CONFIG, _running(), equity=mission.Equity(105_000.0, True),
                              snapshots=_snapshots([("2026-12-01", 101_000), ("2026-12-02", 103_000)]),
                              num_positions=1, now=NOW)
    block = mission.prompt_block(view)
    assert block == (
        "\nMISSION (system-tracked; this desk runs in return-target sprints):\n"
        "- Sprint 1, started 2026-11-28 (2 sessions elapsed).\n"
        "- Start equity $100,000, target $115,000 (+15%), floor $90,000 (-10%).\n"
        "- Equity now $105,000: 33.3% of the way from start to target.\n"
        "- Past sprints: none.\n"
    )
    prompt, blocks = _prompt(view)
    assert block in prompt and "mission" in blocks
    assert "MISSION DIRECTIVE" not in prompt


def test_prompt_block_won_directs_a_full_sell_and_no_buys():
    view = _won_view()
    block = mission.prompt_block(view)
    assert "- Sprint 2, started 2026-12-05 (3 sessions elapsed)." in block
    assert "- Past sprints: 1 won in 4 sessions." in block
    assert "- Sprint 2 WON on 2026-12-09 at $133,000." in block
    assert "Sell every position in full" in block and "propose no buys" in block
    assert "starts automatically" in block


def test_prompt_block_failed():
    doc = _running()
    doc["sprints"][0].update(status="failed", hit_at="2026-12-08T16:00:00", hit_equity=89_500.0,
                             hit_source="daily_close")
    view = mission.build_view(BASE_CONFIG, doc, equity=mission.Equity(89_000.0, True), now=NOW,
                              num_positions=2)
    block = mission.prompt_block(view)
    assert "- Sprint 1 FAILED on 2026-12-08 at $89,500; the mission is stopped." in block
    assert "until the operator restarts the mission" in block


def test_prompt_without_mission_is_unchanged():
    with patch("ai_allocator.get_macro_context", return_value=""):
        kwargs = dict(state=_state(), layer1_sells=[], scored_candidates=[], sector_map={},
                      regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
                      available_cash=55_000.0, info_cache={}, regime_analysis=None,
                      prompt_extras=None, portfolio_id=PID, mode="full")
        before = _build_allocation_prompt(**kwargs)
        after = _build_allocation_prompt(**kwargs, mission_block="")
    assert before == after and "mission" not in before[1] and "MISSION" not in before[0]


# ── Hard buy block and close-out sells ───────────────────────────────────────


def _buy():
    return {"ticker": "NEWB", "shares": 10, "price": 50.0, "stop_loss": 45.0,
            "take_profit": 65.0, "reasoning": "buy it"}


def test_validation_rejects_every_buy_while_won_and_keeps_sells():
    data = {"allocation_plan": [_buy()],
            "sells": [{"ticker": "AAA", "shares": 100, "price": 500.0, "reasoning": "Sprint won."}]}
    candidates = [{"ticker": "NEWB", "current_price": 50.0}]
    buys, sells = _validate_allocation(
        data, 10_000.0, 60_000.0, candidates, held_tickers={"AAA"},
        held_shares_map={"AAA": 100}, held_price_map={"AAA": 500.0},
        mission_halt_reason=mission.buy_halt_reason(_won_view()),
    )
    assert buys == [] and [s["ticker"] for s in sells] == ["AAA"]
    assert data["allocation_plan"][0]["_validation_status"].startswith("mission: mission sprint 2 won")


def test_validation_allows_buys_while_running():
    candidates = [{"ticker": "NEWB", "current_price": 50.0}]
    buys, _ = _validate_allocation({"allocation_plan": [_buy()], "sells": []}, 10_000.0, 60_000.0,
                                   candidates, mission_halt_reason=None)
    assert [b["ticker"] for b in buys] == ["NEWB"]


def test_close_out_sells_cover_every_holding():
    positions = _positions((("AAA", 100, 500.0), ("BBB", 40, 25.0), ("CCC", 10, 9.0)))
    pm = [{"ticker": "AAA", "shares": 100, "price": 500.0, "reasoning": "PM full sell", "_proposal_id": "p1"},
          {"ticker": "BBB", "shares": 10, "price": 25.0, "reasoning": "PM trim", "_proposal_id": "p2"}]
    out = mission.close_out_sells(_won_view(), pm, positions)
    by = {s["ticker"]: s for s in out}
    assert by["AAA"]["_proposal_id"] == "p1"                       # the PM's full sell stands
    assert by["BBB"]["shares"] == 40 and by["BBB"]["_mission_close_out"]  # trim becomes a full sell
    assert by["CCC"]["shares"] == 10 and by["CCC"]["price"] == 9.0
    assert len(out) == 3
    # The sells the system added are labelled as the system's, never as a stop hit,
    # so the stop check cannot touch them; the PM's own full sell keeps the PM's.
    assert by["BBB"]["exit_reason"] == by["CCC"]["exit_reason"] == "sprint_close_out"
    assert "exit_reason" not in by["AAA"]
    # Running: untouched.
    running = mission.build_view(BASE_CONFIG, _running(), equity=mission.Equity(1.0, True), now=NOW)
    assert mission.close_out_sells(running, pm, positions) == pm


def test_run_ai_allocation_threads_the_mission_into_prompt_close_out_and_validation(monkeypatch):
    from ai_allocator import run_ai_allocation
    captured = {}

    def fake_build(*args, **kwargs):
        captured["mission_block"] = kwargs.get("mission_block")
        return "PROMPT", []

    def fake_validate(data, *args, **kwargs):
        captured["sells"] = list(data.get("sells") or [])
        captured["halt"] = kwargs.get("mission_halt_reason")
        return [], []

    buy = {**_buy(), "mandate_fit": {"dna_quote": "test", "reasoning": "x", "citations": [
        {"field": "composite_score", "value": 70.0, "kind": "DERIVED_SCORE", "semantic": "DERIVED_RANKING"}]}}
    body = {"allocation_plan": [buy], "sells": [], "portfolio_thesis": "x", "decision_notes": []}
    monkeypatch.setattr("ai_allocator._build_allocation_prompt", fake_build)
    monkeypatch.setattr("ai_allocator._validate_allocation", fake_validate)
    monkeypatch.setattr("ai_allocator.get_ai_client", lambda: object())
    monkeypatch.setattr("portfolio_config.constraint_policy_from_config", lambda _c: object())
    monkeypatch.setattr("portfolio_constraint_bridge.apply_constraints", lambda **_k: SimpleNamespace(
        actions=[], report=SimpleNamespace(decisions=[]), drops=[]))
    monkeypatch.setattr("pm_contract.call_plan", lambda *a, **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(body))],
        model="claude-opus-5-5", stop_reason="end_turn", usage=SimpleNamespace(output_tokens=10)))
    monkeypatch.setattr("capital_preservation.get_preservation_status", lambda _pid: None)
    state = SimpleNamespace(**{**vars(_state()), "config": {**BASE_CONFIG, "ai_model": "claude-opus-5-5"},
                               "regime": MarketRegime.SIDEWAYS, "regime_analysis": None})
    run_ai_allocation(state=state, layer1_sells=[], scored_candidates=[], sector_map={},
                      regime=MarketRegime.SIDEWAYS, strategy_dna="test", info_cache={},
                      mission_view=_won_view())
    assert "Sprint 2 WON" in captured["mission_block"]
    assert captured["halt"].startswith("mission sprint 2 won")
    assert [(s["ticker"], s["shares"]) for s in captured["sells"]] == [("AAA", 100)]
