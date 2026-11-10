"""
Portfolio factory — hiring, lifecycle, and capital events.

Laws under test:
- birth is atomic (no half-born portfolios, registry stays clean on failure)
- every new book gets the current safety rails (ai_driven, enforce_max_positions)
- incubating desks cannot execute through the canonical analyze/approve path
- fork inherits the parent's LEARNED weights and journal wisdom
- deposits/withdrawals are ledger events and flow into cash correctly
"""
import json
import shutil
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)

import portfolio_factory as factory
from portfolio_registry import load_registry, save_registry

def _data_portfolios() -> Path:
    """Resolved per call, like production.

    Was `Path(factory.PORTFOLIOS_DIR)` — an import-time constant off the repo
    root, which is why this suite created and deleted real
    `data/portfolios/_test_pipeline_fact_*/` desks (and rewrote the live
    registry) on every run. Binding it once here would reintroduce exactly that,
    one layer up.
    """
    return factory.portfolios_dir()


def _interview(**over):
    base = {
        "refined_dna": "Hunt catalysts in unloved microcaps; cut losers fast.",
        "name": "Test Catalyst Desk",
        "universe": "microcap",
        "universe_why": "catalyst hunting lives in microcaps",
        "params": {
            "stop_loss_pct": {"value": 8.0, "why": "cut losers fast"},
            "risk_per_trade_pct": {"value": 1.5, "why": "small book, tight risk"},
            "max_position_pct": {"value": 15.0, "why": "avoid single-name blowups"},
            "max_positions": {"value": 10, "why": "two-week horizons need focus"},
        },
        "screener": {"sectors": ["Healthcare"], "industries": [],
                     "market_cap_min": 50_000_000, "market_cap_max": 2_000_000_000,
                     "why": "unloved microcap hunting ground"},
        "curated_tickers": [{"ticker": "ABCD", "sector": "Healthcare", "rationale": "seed"}],
        "mandate_original": "hunt catalysts in unloved microcaps",
    }
    base.update(over)
    return base


@pytest.fixture
def factory_pid():
    """Unique test id + guaranteed dir/registry cleanup."""
    created: list[str] = []

    def make() -> str:
        pid = f"_test_pipeline_fact_{uuid.uuid4().hex[:6]}"
        created.append(pid)
        return pid

    yield make
    registry = load_registry()
    changed = False
    for pid in created:
        shutil.rmtree(_data_portfolios() / pid, ignore_errors=True)
        if pid in registry.get("portfolios", {}):
            registry["portfolios"].pop(pid, None)
            changed = True
        if registry.get("default_portfolio") == pid:
            registry["default_portfolio"] = next(iter(registry.get("portfolios", {})), None)
            changed = True
    if changed:
        save_registry(registry)


def test_birth_writes_certificate_and_guards(factory_pid):
    pid = factory_pid()
    result = factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    assert result["status"] == "active"

    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    # birth certificate
    assert config["schema_version"] == factory.SCHEMA_VERSION
    assert config["created_at"]
    assert config["birth"]["mandate_original"].startswith("hunt catalysts")
    assert "stop_loss_pct" in config["birth"]["reasoning"]
    # every current rail ON — no mechanical corpses
    assert config["ai_driven"] is True
    assert config["enforce_max_positions"] is True
    assert "incubating" not in config and "status" not in config
    # interview-derived rails applied
    assert config["default_stop_loss_pct"] == 8.0
    assert config["risk_per_trade_basis"] == "target_allocation_pct"
    assert config["max_loss_at_stop_pct"] == pytest.approx(0.12)
    assert config["max_loss_at_stop_source"] == "derived_legacy_allocation_x_stop"
    assert config["max_positions"] == 10
    assert config["strategy_dna"].startswith("Hunt catalysts")
    assert "fundamentals_catchup" not in config, (
        "global fundamentals job flag must not be cloned into a desk"
    )

    # registry entry with status
    meta = load_registry()["portfolios"][pid]
    assert meta["status"] == "active" and "active" not in meta

    # journal entry #1: mandate received
    from portfolio_journal import read_journal
    journal = read_journal(pid) or ""
    assert "MANDATE RECEIVED" in journal and "Hunt catalysts" in journal


def test_birth_writes_empty_books_before_the_first_fill(factory_pid):
    """2026-10-29: an unfilled new desk had no transactions.csv, so
    hosted_startup refused it and the v29 deploy and v28 rollback both failed."""
    from portfolio_state import load_portfolio_state
    from schema import POSITION_COLUMNS, TRANSACTION_COLUMNS

    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    base = _data_portfolios() / pid
    assert (base / "transactions.csv").read_text() == ",".join(TRANSACTION_COLUMNS) + "\n"
    assert (base / "positions.csv").read_text() == ",".join(POSITION_COLUMNS) + "\n"
    state = load_portfolio_state(fetch_prices=False, portfolio_id=pid)
    assert state.transactions.empty and state.positions.empty
    assert state.cash == pytest.approx(50_000.0)


def test_birth_is_atomic_on_failure(factory_pid, monkeypatch):
    pid = factory_pid()

    def _boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(factory, "_save_config", _boom)
    with pytest.raises(RuntimeError):
        factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    assert not (_data_portfolios() / pid).exists(), "half-born directory left behind"
    assert pid not in load_registry().get("portfolios", {}), "registry not cleaned"


def test_birth_refuses_collision_and_bad_input(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    with pytest.raises(factory.FactoryError, match="already exists"):
        factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    with pytest.raises(factory.FactoryError):
        factory.birth("../evil", 50_000.0, interview=_interview(), run_day_zero=False)
    with pytest.raises(factory.FactoryError):
        factory.birth(factory_pid(), -5.0, interview=_interview(), run_day_zero=False)


def test_incubating_desk_cannot_execute_until_promoted(factory_pid):
    import analysis_service

    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), incubate=True, run_day_zero=False)
    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    assert "incubating" not in config and "status" not in config
    assert load_registry()["portfolios"][pid]["status"] == "incubating"
    # Incubating desks stay in the analysis rotation via derived lifecycle.
    from portfolio_registry import get_portfolio_meta
    assert get_portfolio_meta(pid).in_rotation is True

    # a pending slot exists, but execute is refused through the shared path
    analysis_service.slot_path(pid).write_text(json.dumps({"approved": [], "modified": []}))
    with pytest.raises(analysis_service.ExecuteConflict, match="incubating"):
        analysis_service.execute_slot(pid)

    # shadow money isn't part of the fund until promotion
    assert get_portfolio_meta(pid).exclude_from_aggregates is True
    assert load_registry()["portfolios"][pid]["exclude_from_aggregates"] is False
    with pytest.raises(factory.FactoryError, match="only an active"):
        factory.pause(pid)

    # promote lifts the gate (next failure is 'nothing to execute' semantics,
    # not the incubation refusal — the slot was already consumed-checked)
    factory.promote(pid)
    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    assert "incubating" not in config and "status" not in config
    meta = load_registry()["portfolios"][pid]
    assert meta["status"] == "active"
    assert meta["exclude_from_aggregates"] is False, "promoted capital must enter aggregates"


def test_day_zero_reports_seed_survival_instead_of_promising_all_seeds(factory_pid):
    pid = factory_pid()
    pdir = _data_portfolios() / pid
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "curated_universe.json").write_text(json.dumps({
        "Technology": {"tier_1_core": ["AAA", "BBB"], "tier_2_extended": []},
    }))
    (pdir / "watchlist.jsonl").write_text(
        json.dumps({"ticker": "AAA", "status": "ACTIVE"}) + "\n"
    )
    with patch("watchlist_manager.update_watchlist",
               return_value={"discovered": 20, "total_active": 1}), \
         patch("analysis_service.analyze") as analyze:
        result = factory.day_zero(pid)
    analyze.assert_not_called()
    assert "analyze" not in result
    assert result["scan"]["creation_seeds"] == 2
    assert result["scan"]["creation_seeds_survived"] == 1
    assert result["scan"]["surviving_seed_tickers"] == ["AAA"]


def test_fork_inherits_learned_weights_and_journal(factory_pid):
    parent = factory_pid()
    factory.birth(parent, 50_000.0, interview=_interview(), run_day_zero=False)

    # simulate a parent that LEARNED: weights drifted from defaults + wisdom
    cfg_path = _data_portfolios() / parent / "config.json"
    config = json.loads(cfg_path.read_text())
    learned = {"price_momentum": 0.31, "earnings_growth": 0.09, "quality": 0.18,
               "volume": 0.12, "volatility": 0.10, "value_timing": 0.20}
    config.setdefault("scoring", {})["default_weights"] = learned
    cfg_path.write_text(json.dumps(config))
    from portfolio_journal import write_journal, read_journal
    write_journal(parent, "My 19% win rate came from chasing momentum without "
                          "volume confirmation. Never again.", source="test")

    child = factory_pid()
    result = factory.fork(parent, child, 25_000.0, mandate_tweak="midcaps instead",
                          run_day_zero=False)
    assert result["lineage"] == parent
    child_cfg = json.loads((_data_portfolios() / child / "config.json").read_text())
    assert child_cfg["scoring"]["default_weights"] == learned, "learned weights not inherited"
    assert child_cfg["birth"]["lineage"] == parent
    assert "incubating" not in child_cfg and "status" not in child_cfg
    assert load_registry()["portfolios"][child]["status"] == "incubating"
    child_journal = read_journal(child) or ""
    assert "Wisdom inherited" in child_journal and "19% win rate" in child_journal
    # fork carries the amendment into the mandate
    assert "midcaps instead" in child_cfg["birth"]["mandate_original"]


def test_lifecycle_pause_excludes_from_rotation(factory_pid):
    from portfolio_registry import list_portfolios

    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    assert pid in [p.id for p in list_portfolios(active_only=True)]

    from portfolio_journal import commit_journal, read_journal, OUTCOME_FULL
    commit_journal(
        pid, "## Thesis\nreconciled lifecycle test", OUTCOME_FULL,
        trace_id=f"{pid}-trace", reconciliation={
            "executed": [{
                "proposal_id": "p1", "ticker": "ABCD", "action": "BUY",
                "shares": 5, "price": 10.0, "transaction_id": "tx1",
            }],
            "not_executed": [],
        },
    )

    factory.pause(pid)
    assert pid not in [p.id for p in list_portfolios(active_only=True)]
    assert load_registry()["portfolios"][pid]["status"] == "paused"
    assert "EXECUTED · BUY 5 ABCD" in (read_journal(pid) or "")

    factory.resume(pid)
    assert pid in [p.id for p in list_portfolios(active_only=True)]
    journal = read_journal(pid) or ""
    assert "DESK PAUSED" in journal
    assert "DESK RESUMED" in journal
    assert "PROMOTED TO ACTIVE" not in journal
    assert journal.count("<!--MCR:BEGIN EXECUTION RECORD-->") == 1

    factory.retire(pid)
    active = [p.id for p in list_portfolios(active_only=True)]
    assert pid not in active
    all_ids = [p.id for p in list_portfolios(active_only=False)]
    assert pid in all_ids, "retired books must remain on the record"
    with pytest.raises(factory.FactoryError, match="only a paused"):
        factory.resume(pid)
    with pytest.raises(factory.FactoryError, match="only an incubating"):
        factory.promote(pid)


def test_journal_disabled_lifecycle_does_not_create_journal(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    config = factory._load_config(pid)
    config["memory_enabled"] = False
    config["journal_enabled"] = False
    factory._save_config(pid, config)
    journal = _data_portfolios() / pid / "journal.md"
    journal.unlink()

    factory.pause(pid)

    assert not journal.exists()


def test_paused_or_retired_desk_cannot_be_recapitalized(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    factory.pause(pid)
    with pytest.raises(factory.FactoryError, match="cannot recapitalize a paused"):
        factory.recapitalize(pid, 1_000.0)
    factory.retire(pid)
    with pytest.raises(factory.FactoryError, match="cannot recapitalize a retired"):
        factory.recapitalize(pid, 1_000.0)


def test_recapitalize_is_a_ledger_event(factory_pid, seed_portfolio):
    """Deposits/withdrawals append DEPOSIT/WITHDRAW rows and flow into cash."""
    sp = seed_portfolio(starting_capital=50_000.0)

    from portfolio_journal import commit_journal, OUTCOME_FULL
    commit_journal(
        sp.portfolio_id, "## Thesis\nreconciled before recapitalization",
        OUTCOME_FULL, trace_id=f"{sp.portfolio_id}-recap-trace",
        reconciliation={"executed": [], "not_executed": []},
    )

    result = factory.recapitalize(sp.portfolio_id, 25_000.0, note="topping up the winner")
    assert result["action"] == "DEPOSIT"
    assert result["cash"] == pytest.approx(75_000.0)

    result = factory.recapitalize(sp.portfolio_id, -10_000.0)
    assert result["action"] == "WITHDRAW"
    assert result["cash"] == pytest.approx(65_000.0)

    import pandas as pd
    txns = pd.read_csv(sp.portfolio_dir / "transactions.csv")
    actions = txns["action"].tolist()
    assert "DEPOSIT" in actions and "WITHDRAW" in actions
    dep = txns[txns["action"] == "DEPOSIT"].iloc[-1]
    assert dep["ticker"] == "CASH" and float(dep["total_value"]) == 25_000.0

    with pytest.raises(factory.FactoryError, match="cannot withdraw"):
        factory.recapitalize(sp.portfolio_id, -1_000_000.0)

    from portfolio_journal import read_journal
    journal = read_journal(sp.portfolio_id) or ""
    assert "DEPOSIT $25,000.00" in journal and "topping up the winner" in journal
    assert journal.count("<!--MCR:BEGIN EXECUTION RECORD-->") == 1


def test_delete_removes_a_paused_desk_completely(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    factory.pause(pid)
    status_file = factory.data_dir() / "pipeline_status" / f"{pid}.json"
    status_file.parent.mkdir(parents=True, exist_ok=True)
    status_file.write_text("{}")
    result = factory.delete(pid)
    assert not status_file.exists()
    assert result == {"id": pid, "name": result["name"], "previous": "paused", "deleted": True}
    assert not (_data_portfolios() / pid).exists()
    assert not list(_data_portfolios().glob(f".deleted-{pid}-*"))
    registry = load_registry()
    assert pid not in registry["portfolios"]
    assert registry.get("default_portfolio") != pid


def test_delete_refuses_a_live_desk_and_a_run_in_flight(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    with pytest.raises(factory.FactoryError, match="pause it first"):
        factory.delete(pid)
    factory.pause(pid)
    (_data_portfolios() / pid / ".executing.json").write_text("{}")
    with pytest.raises(factory.FactoryError, match="in flight"):
        factory.delete(pid)
    assert (_data_portfolios() / pid / "config.json").exists()
    assert pid in load_registry()["portfolios"]


def test_birth_records_a_chosen_pm_model_with_its_provider(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False, ai_model="gpt-6.1-sol")
    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    assert config["ai_model"] == "gpt-6.1-sol" and config["ai_provider"] == "openai"


def test_birth_without_a_model_keeps_the_default_and_refuses_unknown_ones(factory_pid):
    pid = factory_pid()
    factory.birth(pid, 50_000.0, interview=_interview(), run_day_zero=False)
    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    assert "ai_model" not in config or config["ai_model"] == json.loads(
        (Path(factory.__file__).parent.parent / "data" / "config.json").read_text()
    ).get("ai_model")
    other = factory_pid()
    with pytest.raises(factory.FactoryError, match="unknown PM model"):
        factory.birth(other, 50_000.0, interview=_interview(), run_day_zero=False, ai_model="gpt-9")
    assert not (_data_portfolios() / other).exists()


def test_pm_model_list_names_each_provider_and_the_default():
    from fastapi.testclient import TestClient
    from api.main import app
    from schema import CLAUDE_MODEL

    body = TestClient(app).get("/api/portfolios/pm-models").json()
    ids = {m["id"]: m["provider"] for m in body["models"]}
    assert ids["claude-opus-5-5"] == "anthropic"
    assert ids["gpt-6.1-sol"] == "openai" and ids["gpt-6.1-terra"] == "openai"
    assert body["default"] == CLAUDE_MODEL


# ── screener names: Yahoo's list in the prompt, names resolved after ─────────

class _FakeAnthropic:
    """Captures the system prompt and returns a canned interview."""

    seen: dict = {}

    def __init__(self, reply: dict):
        self._reply = reply
        self.messages = self

    def create(self, **kwargs):
        _FakeAnthropic.seen = kwargs

        class _Block:
            text = json.dumps(self._reply)

        class _Response:
            stop_reason = "end_turn"
            content = [_Block()]

        return _Response()


def _run_interview(monkeypatch, reply):
    import anthropic
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_k: _FakeAnthropic(reply))
    return factory.interview_mandate("own the plumbing of American freight", 100_000.0)


def test_interview_prompt_holds_yahoos_real_list(monkeypatch):
    import yahoo_taxonomy
    _run_interview(monkeypatch, _interview())
    system = _FakeAnthropic.seen["system"]
    assert "YAHOO SECTORS AND THEIR INDUSTRIES" in system
    assert yahoo_taxonomy.prompt_list() in system
    assert "- Industrials: " in system and "Integrated Freight & Logistics" in system
    assert "curated_tickers instead" in system
    assert "GICS" not in system


def test_interview_names_are_stored_as_yahoos_and_misses_reported(monkeypatch):
    reply = _interview(screener={
        "sectors": ["Industrials", "Financials"],
        "industries": ["Logistics", "Payroll & HR Services", "Trucking"],
        "market_cap_min": 50_000_000, "market_cap_max": 2_000_000_000, "why": "freight"})
    data = _run_interview(monkeypatch, reply)
    assert data["screener"]["sectors"] == ["Industrials", "Financial Services"]
    assert data["screener"]["industries"] == ["Integrated Freight & Logistics",
                                              "Payroll & HR Services", "Trucking"]
    assert data["screener_names"]["unmatched"] == [{"kind": "industry", "given": "Payroll & HR Services"}]
    assert {t["given"] for t in data["screener_names"]["translated"]} == {"Financials", "Logistics"}


def test_birth_stores_yahoos_names_and_reports_misses(factory_pid):
    pid = factory_pid()
    interview = _interview(screener={
        "sectors": ["Health Care"],
        "industries": ["Drug Manufacturers—Specialty & Generic", "Power Infrastructure"],
        "market_cap_min": 50_000_000, "market_cap_max": 2_000_000_000, "why": "pharma"})
    result = factory.birth(pid, 50_000.0, interview=interview, run_day_zero=False)

    assert result["screener_names"]["unmatched"] == [{"kind": "industry", "given": "Power Infrastructure"}]
    config = json.loads((_data_portfolios() / pid / "config.json").read_text())
    screener = config["universe"]["sources"]["screener"]
    assert screener["sectors"] == ["Healthcare"]
    assert screener["industries"] == ["Drug Manufacturers - Specialty & Generic", "Power Infrastructure"]
    assert config["birth"]["screener_names"] == result["screener_names"]



def test_interview_family_names_are_stored_as_every_member(monkeypatch):
    reply = _interview(screener={
        "sectors": ["Tech"], "industries": ["Software", "Semiconductor"],
        "market_cap_min": 50_000_000, "market_cap_max": 2_000_000_000, "why": "chips and code"})
    data = _run_interview(monkeypatch, reply)
    assert data["screener"]["sectors"] == ["Technology"]
    assert data["screener"]["industries"] == ["Software - Application", "Software - Infrastructure",
                                              "Semiconductors"]
    assert data["screener_names"]["unmatched"] == []
    assert data["screener_names"]["sector_added"] == []
