"""Price facts and the candidate tail in the PM brief, both per-desk opt-in.

``price_facts_prompt`` adds the price trajectory the scorer already computes
(return_5d/20d/60d, rsi_14, atr_pct) as typed RAW_VALUE/MARKET_BEHAVIOR facts
on every candidate and holding. ``candidate_tail_prompt`` keeps the detailed
top 50 exactly as before and adds the next ``candidate_tail_size`` names as one
compact, citable line each.

Off (the default) must leave every desk's prompt byte-identical. On, a tail
name must be buyable on a citation of a value its line shows, and the menu
record, the trace and the progress stream must count what the PM was shown.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from ai_allocator import (
    DEFAULT_CANDIDATE_TAIL_SIZE,
    MAX_CANDIDATE_TAIL_SIZE,
    PRICE_KEY_LINE,
    _apply_price_facts,
    _build_allocation_prompt,
    _held_position_evidence,
    _presented_candidates,
    _price_facts_for,
    _validate_allocation,
    candidate_tail_size,
    presented_candidates_for,
)
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    evidence_fact_to_dict,
)
from market_regime import MarketRegime
from stock_scorer import StockScorer

DNA = "Buy names already moving hard on fresh demand."
QUOTE = "already moving hard"


def _now():
    return datetime.now(timezone.utc)


def _fact(field, value, semantic, kind, source, *, as_of=None, age=0.0,
          status=EvidenceStatus.CURRENT):
    return evidence_fact_to_dict(EvidenceFact(
        field=field, value=value, kind=kind, semantics=frozenset({semantic}),
        source=source, as_of=as_of or _now(), age_days=age, status=status,
    ))


def _candidate(rank: int, *, stale_fundamentals: bool = False) -> dict:
    ticker = f"T{rank:03d}"
    price = 10.0 + rank / 10
    as_of = _now() - (timedelta(days=200) if stale_fundamentals else timedelta(0))
    raw_age = 200.0 if stale_fundamentals else 0.0
    raw_status = EvidenceStatus.STALE if stale_fundamentals else EvidenceStatus.CURRENT
    raw = lambda field, value, semantic: _fact(  # noqa: E731
        field, value, semantic, EvidenceKind.RAW_VALUE, "yfinance.info",
        as_of=as_of, age=raw_age, status=raw_status)
    return {
        "ticker": ticker, "current_price": price, "data_completeness": 6,
        "composite_score": round(90 - rank * 0.3, 1),
        "evidence_facts": [
            raw("industry", "Widgets", EvidenceSemantic.INDUSTRY_CLASSIFICATION),
            raw("revenue_growth", round(0.10 + rank / 1000, 3), EvidenceSemantic.GROWTH),
            raw("earnings_growth", 0.25, EvidenceSemantic.GROWTH),
            raw("gross_margin", 0.4, EvidenceSemantic.PROFITABILITY),
            raw("forward_pe", 14.5, EvidenceSemantic.VALUATION),
            raw("market_cap_m", 400.0 + rank, EvidenceSemantic.VALUATION),
            _fact("composite_score", round(90 - rank * 0.3, 1),
                  EvidenceSemantic.DERIVED_RANKING, EvidenceKind.DERIVED_SCORE,
                  "stock_scorer"),
        ],
    }


def _board(n: int = 60) -> list:
    return [_candidate(i) for i in range(1, n + 1)]


def _trajectory(ticker: str, *, session=None) -> dict:
    seed = int(ticker[1:]) if ticker[1:].isdigit() else 7
    return {"return_5d": round(1.0 + seed / 10, 1), "return_20d": round(4.0 + seed / 5, 1),
            "return_60d": -3.2, "rsi_14": 61.4, "atr_pct": 4.75,
            "session": session or _now().date().isoformat()}


def _state(config=None):
    positions = pd.DataFrame([{
        "ticker": "HELD", "shares": 400, "avg_cost_basis": 11.00,
        "current_price": 12.50, "market_value": 5_000.0,
        "unrealized_pnl_pct": 13.6, "stop_loss": 10.10, "take_profit": 15.00,
        "entry_date": "2026-11-12",
    }])
    return SimpleNamespace(
        positions=positions, transactions=pd.DataFrame(),
        cash=45_000.0, total_equity=50_000.0, num_positions=1,
        regime=MarketRegime.SIDEWAYS,
        config={"max_positions": 10, "default_stop_loss_pct": 8.0, **(config or {})},
        portfolio_id="_test_price_tail", regime_analysis=None,
    )


def _prompt(state, candidates, held, *, full_watchlist=False, price_key=None,
            tail_size=0):
    sectors = {c["ticker"]: "Industrials" for c in candidates}
    sectors["HELD"] = "Energy"
    with patch("ai_allocator.get_macro_context", return_value=""):
        return _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=candidates,
            sector_map=sectors, regime=MarketRegime.SIDEWAYS, strategy_dna=DNA,
            available_cash=45_000.0, info_cache={}, full_watchlist=full_watchlist,
            regime_analysis=None, prompt_extras=None, portfolio_id=state.portfolio_id,
            mode="full", held_evidence_map=held, price_key=price_key,
            candidate_tail_size=tail_size,
        )


def _brief(config, *, n=60, full_watchlist=False):
    """What run_ai_allocation does: held facts, the switches, then the prompt."""
    state = _state(config)
    now = _now()
    held = _held_position_evidence(state, evaluated_at=now)
    board = _board(n)
    trajectories = {c["ticker"]: _trajectory(c["ticker"]) for c in board}
    trajectories["HELD"] = _trajectory("HELD")
    candidates, held, key = _apply_price_facts(
        state.config, board, held, trajectories=trajectories, now=now)
    tail = candidate_tail_size({**state.config, "full_watchlist_prompt": full_watchlist})
    prompt, blocks = _prompt(state, candidates, held, full_watchlist=full_watchlist,
                             price_key=key, tail_size=tail)
    return prompt, blocks, candidates, held


def _baseline(*, n=60, full_watchlist=False):
    state = _state()
    held = _held_position_evidence(state, evaluated_at=_now())
    return _prompt(state, _board(n), held, full_watchlist=full_watchlist)


def _mask_times(text: str) -> str:
    """Provenance timestamps differ between two builds a few ms apart."""
    import re
    return re.sub(r"\d{4}-\d{2}-\d{2}T[0-9:.+\-]+", "<ts>", text)


# ── Off: byte-identical ──────────────────────────────────────────────────────


OFF_CONFIGS = [
    {},
    {"price_facts_prompt": False, "candidate_tail_prompt": False},
    {"candidate_tail_prompt": False, "candidate_tail_size": 200},
]


@pytest.mark.parametrize("full_watchlist", [True, False])
@pytest.mark.parametrize("config", OFF_CONFIGS)
def test_switches_off_prompt_is_byte_identical(config, full_watchlist):
    state = _state()
    now = _now()
    board = _board(60)
    held = _held_position_evidence(state, evaluated_at=now)
    before, before_blocks = _prompt(state, board, held, full_watchlist=full_watchlist)
    candidates, held_after, key = _apply_price_facts(
        config, board, held, trajectories={"T001": _trajectory("T001")}, now=now)
    assert candidates is board and held_after is held and key is None
    after, after_blocks = _prompt(
        state, candidates, held_after, full_watchlist=full_watchlist,
        tail_size=candidate_tail_size({**config, "full_watchlist_prompt": full_watchlist}))
    assert after == before
    assert after_blocks == before_blocks
    for word in ("return_5d", "rsi_14", "atr_pct", "PRICE KEY", "MORE CANDIDATES"):
        assert word not in after


def test_off_menu_is_the_top_50():
    board = _board(60)
    assert presented_candidates_for({}, board) == board[:50]
    assert presented_candidates_for({"full_watchlist_prompt": True}, board) == board


# ── Price facts ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("full_watchlist", [True, False])
def test_price_facts_on_reach_candidates_holdings_and_the_key(full_watchlist):
    prompt, blocks, _, _ = _brief({"price_facts_prompt": True},
                                  full_watchlist=full_watchlist)
    held_line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("HELD:"))
    assert '"return_5d":1.7' in held_line and '"atr_pct":4.75' in held_line
    assert '"return_20d":4.2,"return_60d":-3.2,"rsi_14":61.4' in prompt  # T001
    assert prompt.count(PRICE_KEY_LINE) == 1
    assert "return_20d[RAW_VALUE/MARKET_BEHAVIOR/stock_scorer]" in prompt
    assert "price_facts" in blocks and "candidate_tail" not in blocks


def test_price_facts_off_tail_lines_carry_no_price_fields():
    prompt, _, _, _ = _brief({"candidate_tail_prompt": True})
    assert "MORE CANDIDATES" in prompt and "return_5d" not in prompt


def test_price_facts_do_not_mutate_the_callers_candidates():
    board = _board(3)
    snapshot = json.dumps(board, sort_keys=True)
    _apply_price_facts({"price_facts_prompt": True}, board, {},
                       trajectories={"T001": _trajectory("T001")}, now=_now())
    assert json.dumps(board, sort_keys=True) == snapshot


def test_a_name_without_a_trajectory_gets_no_price_fields():
    board = _board(2)
    out, _, _ = _apply_price_facts({"price_facts_prompt": True}, board, {},
                                   trajectories={"T001": _trajectory("T001")}, now=_now())
    assert {f["field"] for f in out[1]["evidence_facts"]}.isdisjoint(
        {"return_5d", "return_20d", "return_60d", "rsi_14", "atr_pct"})


def test_old_bars_are_stale_and_an_intraday_bar_is_never_from_the_future():
    now = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)  # 10:00 ET, market open
    old = _price_facts_for({"return_5d": 2.0, "session": "2026-11-20"}, now=now)[0]
    assert old["status"] == "STALE"
    today = _price_facts_for({"return_5d": 2.0, "session": "2026-12-01"}, now=now)[0]
    assert today["status"] == "CURRENT" and today["age_days"] == 0.0
    assert datetime.fromisoformat(today["as_of"]) <= now
    friday = _price_facts_for({"return_5d": 2.0, "session": "2026-11-28"}, now=now)[0]
    assert friday["status"] == "CURRENT"  # a weekend away is still current
    undated = _price_facts_for({"return_5d": 2.0}, now=now)[0]
    assert undated["status"] == "UNKNOWN" and undated["as_of"] is None


def _bars(n: int) -> pd.DataFrame:
    idx = pd.bdate_range(end="2026-11-30", periods=n)
    close = pd.Series(np.linspace(10.0, 13.0, n), index=idx)
    return pd.DataFrame({"Open": close, "High": close * 1.02, "Low": close * 0.98,
                         "Close": close, "Volume": 100_000.0}, index=idx)


def test_scorer_price_facts_are_measured_values_only(monkeypatch):
    # Relative strength reads the benchmark's bars; keep the test offline.
    monkeypatch.setattr(StockScorer, "score_relative_strength", lambda self, df: 50.0)
    scorer = StockScorer(config={})
    full = scorer.score_stock("FULL", df=_bars(63))
    assert set(full.price_facts) == {"return_5d", "return_20d", "return_60d",
                                     "rsi_14", "atr_pct", "session"}
    assert full.price_facts["session"] == "2026-11-30"
    assert full.price_facts["return_20d"] == round(full.momentum_20d, 1)
    assert full.price_facts["atr_pct"] == full.atr_pct
    short = scorer.score_stock("SHORT", df=_bars(12))
    # 12 bars: a 5-close return is real; 20/60-close returns, RSI-14 and ATR-14
    # are the scorer's neutral fallbacks, so they are not facts.
    assert set(short.price_facts) == {"return_5d", "session"}
    assert short.atr_pct == 3.0  # the sizing fallback is unchanged


# ── Candidate tail ───────────────────────────────────────────────────────────


def test_tail_size_rules():
    assert candidate_tail_size({}) == 0
    assert candidate_tail_size({"candidate_tail_prompt": True}) == DEFAULT_CANDIDATE_TAIL_SIZE == 150
    assert candidate_tail_size({"candidate_tail_prompt": True, "candidate_tail_size": 20}) == 20
    assert candidate_tail_size({"candidate_tail_prompt": True,
                                "candidate_tail_size": 10_000}) == MAX_CANDIDATE_TAIL_SIZE
    assert candidate_tail_size({"candidate_tail_prompt": True,
                                "candidate_tail_size": "9"}) == DEFAULT_CANDIDATE_TAIL_SIZE
    assert candidate_tail_size({"candidate_tail_prompt": True,
                                "full_watchlist_prompt": True}) == 0


def test_tail_keeps_the_top_50_exactly_and_adds_compact_lines():
    off, off_blocks = _baseline(n=60)
    on, on_blocks, _, _ = _brief({"candidate_tail_prompt": True, "candidate_tail_size": 5})
    start = on.index("\n\nMORE CANDIDATES")
    end = on.index("\n", on.index("T055 |"))
    assert _mask_times(on[:start] + on[end:]) == _mask_times(off)
    tail = on[start:end]
    assert "ranks 51-55 of 60 scored" in tail
    assert [ln.split(" |")[0].strip() for ln in tail.splitlines()[3:]] == [
        "T051", "T052", "T053", "T054", "T055"]
    line = next(ln for ln in tail.splitlines() if ln.strip().startswith("T053 |"))
    assert line == ('  T053 | $15.30 | Industrials | typed_facts={"composite_score":74.1,'
                    '"market_cap_m":453.0,"revenue_growth":0.153,"earnings_growth":0.25,'
                    '"forward_pe":14.5}')
    assert "T056" not in on
    assert "candidate_tail" in on_blocks
    assert [b for b in on_blocks if b != "candidate_tail"] == off_blocks


def test_tail_lines_carry_price_facts_when_both_switches_are_on():
    prompt, _, _, _ = _brief({"candidate_tail_prompt": True, "price_facts_prompt": True})
    line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T055 |"))
    assert '"forward_pe":14.5,"return_5d":6.5,"return_20d":15.0' in line
    assert '"rsi_14":61.4,"atr_pct":4.75}' in line


def test_tail_marks_stale_fundamentals():
    state = _state()
    board = _board(51) + [_candidate(52, stale_fundamentals=True)]
    prompt, _ = _prompt(state, board, {}, tail_size=5)
    line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T052 |"))
    assert line.endswith("| not_current=market_cap_m,revenue_growth,earnings_growth,forward_pe")
    plain = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T051 |"))
    assert "not_current" not in plain


def test_tail_shows_a_recent_exit():
    state = _state()
    board = _board(52)
    board[51] = {**board[51], "reentry_context": {
        "days_since_exit": 3, "exit_reason": "STOP_LOSS", "meaningful_change": False}}
    prompt, blocks = _prompt(state, board, {}, tail_size=5)
    line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T052 |"))
    assert line.endswith("| RECENTLY SOLD 3d ago")
    assert "T052: sold 3d ago (reason: STOP_LOSS)" in prompt
    assert "reentry_guard" in blocks


def test_board_within_the_top_50_has_no_tail_block():
    prompt, blocks, _, _ = _brief({"candidate_tail_prompt": True}, n=40)
    assert "MORE CANDIDATES" not in prompt and "candidate_tail" not in blocks


def test_full_watchlist_ignores_the_tail_switch():
    on, _, _, _ = _brief({"candidate_tail_prompt": True}, full_watchlist=True)
    off, _ = _baseline(full_watchlist=True)
    assert _mask_times(on) == _mask_times(off)


def test_presented_menu_includes_the_tail():
    board = _board(300)
    config = {"candidate_tail_prompt": True}
    assert presented_candidates_for(config, board) == board[:200]
    assert _presented_candidates(board, False, 150) == board[:200]
    assert len(presented_candidates_for({**config, "candidate_tail_size": 250}, board)) == 300


# ── Citations from the tail and from price facts are accepted ────────────────


def _buy(ticker, citations, price):
    return {
        "ticker": ticker, "shares": 100, "price": price,
        "stop_loss": round(price * 0.9, 2), "take_profit": round(price * 1.3, 2),
        "reasoning": "moving hard on demand",
        "mandate_fit": {"dna_quote": QUOTE, "citations": citations,
                        "reasoning": "the move is in the facts"},
    }


def _cite(field, value, kind, semantic):
    return {"field": field, "value": value, "kind": kind, "semantic": semantic}


@pytest.mark.parametrize("citation,accepted", [
    (_cite("revenue_growth", 0.153, "RAW_VALUE", "GROWTH"), True),
    (_cite("return_20d", 14.6, "RAW_VALUE", "MARKET_BEHAVIOR"), True),
    (_cite("atr_pct", 4.75, "RAW_VALUE", "MARKET_BEHAVIOR"), True),
    (_cite("return_20d", 15.0, "RAW_VALUE", "MARKET_BEHAVIOR"), False),  # wrong value
    (_cite("return_20d", 14.6, "RAW_VALUE", "GROWTH"), False),           # wrong semantic
], ids=["tail-fundamental", "tail-return", "tail-atr", "wrong-value", "wrong-semantic"])
def test_a_tail_name_can_be_bought_on_a_citation_it_shows(citation, accepted):
    prompt, _, candidates, held = _brief(
        {"candidate_tail_prompt": True, "price_facts_prompt": True})
    line = next(ln for ln in prompt.splitlines() if ln.strip().startswith("T053 |"))
    assert '"revenue_growth":0.153' in line and '"return_20d":14.6' in line
    buy = _buy("T053", [citation], 15.30)
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 45_000, 50_000, candidates,
        strategy_dna=DNA, require_mandate_evidence=True, held_evidence_map=held,
    )
    assert (len(buys) == 1) is accepted
    status = buy["mandate_fit"]["validation"]["citations"][0]["status"]
    assert (status == "VERIFIED") is accepted


def test_a_holding_can_be_pressed_on_its_price_fact():
    _, _, candidates, held = _brief({"price_facts_prompt": True})
    buy = _buy("HELD", [_cite("return_5d", 1.7, "RAW_VALUE", "MARKET_BEHAVIOR")], 12.50)
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 45_000, 50_000, candidates,
        held_tickers={"HELD"}, held_shares_map={"HELD": 400},
        held_price_map={"HELD": 12.50}, strategy_dna=DNA,
        require_mandate_evidence=True, held_evidence_map=held,
    )
    assert len(buys) == 1
    assert buy["mandate_fit"]["validation"]["citations"][0]["status"] == "VERIFIED"


# ── The menu record, trace and progress stream count what the PM saw ─────────


@pytest.mark.parametrize("config,expected", [
    ({}, 50),
    ({"candidate_tail_prompt": True, "candidate_tail_size": 30}, 80),
    ({"candidate_tail_prompt": True}, 120),
])
def test_menu_trace_and_progress_count_the_presented_menu(monkeypatch, config, expected):
    from ai_allocator import run_ai_allocation

    state = _state({"ai_model": "claude-opus-4-8", **config})
    board = _board(120)
    seen = {}
    monkeypatch.setattr("capital_preservation.get_preservation_status", lambda _pid: None)
    monkeypatch.setattr("ai_allocator.get_ai_client", lambda: object())
    monkeypatch.setattr("ai_allocator.get_macro_context", lambda *a, **k: "")
    monkeypatch.setattr("ai_allocator._validate_allocation", lambda *a, **k: ([], []))
    monkeypatch.setattr("portfolio_config.constraint_policy_from_config", lambda _c: object())
    monkeypatch.setattr("portfolio_constraint_bridge.apply_constraints", lambda **_k: SimpleNamespace(
        actions=[], report=SimpleNamespace(decisions=[]), drops=[]))
    monkeypatch.setattr("evaluation_runtime.record_menu",
                        lambda **k: seen.setdefault("menu", k["candidates"]) is not None)
    monkeypatch.setattr("evaluation_runtime.record_model_proposals", lambda **_k: None)
    monkeypatch.setattr("evaluation_runtime.record_validator_decisions", lambda **_k: None)
    monkeypatch.setattr("analysis_progress.emit_stage",
                        lambda name, **p: seen.setdefault(name, p))

    def _call_plan(client, *, prompt, **_k):
        seen["prompt"] = prompt
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps({
                "allocation_plan": [], "sells": [], "portfolio_thesis": "Hold.",
                "decision_notes": []}))],
            model="claude-opus-4-8", stop_reason="end_turn",
            usage=SimpleNamespace(output_tokens=10))
    monkeypatch.setattr("pm_contract.call_plan", _call_plan)
    steps = []
    trace = SimpleNamespace(trace_id="t-menu", add_step=steps.append)

    out = run_ai_allocation(
        state=state, layer1_sells=[], scored_candidates=board,
        sector_map={c["ticker"]: "Industrials" for c in board},
        regime=MarketRegime.SIDEWAYS, strategy_dna=DNA, info_cache={}, trace=trace,
    )

    assert out.ai_mode == "claude"
    assert [c["ticker"] for c in seen["menu"]] == [c["ticker"] for c in board[:expected]]
    assert seen["pm_reading"]["candidates"] == expected
    assert seen["pm_reading"]["scored"] == 120
    prompt_step = next(s for s in steps if s.step_name == "ai_allocator_prompt")
    assert prompt_step.candidate_count == expected
    last_shown = board[expected - 1]["ticker"]
    assert f"\n  {last_shown}" in seen["prompt"]
    if expected < 120:
        assert board[expected]["ticker"] not in seen["prompt"]


# ── Config contract ──────────────────────────────────────────────────────────


def test_config_switches_validate_and_survive_prune():
    from config_keys import strip_ignored_keys
    from portfolio_config import ConfigContractError, migrate_config_document

    base = {"starting_capital": 50_000.0, "ai_driven": True}
    on = {"price_facts_prompt": True, "candidate_tail_prompt": True,
          "candidate_tail_size": 150}
    doc = migrate_config_document({**base, **on})
    assert {k: doc[k] for k in on} == on
    for key in on:
        assert key not in migrate_config_document(base)
    assert strip_ignored_keys(on) == on
    with pytest.raises(ConfigContractError, match="price_facts_prompt must be true or false"):
        migrate_config_document({**base, "price_facts_prompt": "true"})
    with pytest.raises(ConfigContractError, match="candidate_tail_prompt must be true or false"):
        migrate_config_document({**base, "candidate_tail_prompt": 1})
    assert "factor_efficacy_prompt" not in migrate_config_document(base)
    assert migrate_config_document({**base, "factor_efficacy_prompt": True})["factor_efficacy_prompt"] is True
    with pytest.raises(ConfigContractError, match="factor_efficacy_prompt must be true or false"):
        migrate_config_document({**base, "factor_efficacy_prompt": "true"})
    for bad in (0, 251, 12.5, True, "150"):
        with pytest.raises(ConfigContractError, match="candidate_tail_size must be"):
            migrate_config_document({**base, "candidate_tail_size": bad})
    assert MAX_CANDIDATE_TAIL_SIZE == 250  # same bound as the config validator
