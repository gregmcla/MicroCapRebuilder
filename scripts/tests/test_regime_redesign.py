#!/usr/bin/env python3
"""The 2026-11 regime redesign's switches: what the PM sees, the regime stop,
which lessons the PM sees, and the config contract.

Both switches are per desk and on (new behaviour) when absent:
``regime.pm_view`` trend_weather | classic, ``regime.stop_mode`` flat | by_label.
``regime.enabled: false`` still removes the regime stop and the market block.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import market_regime  # noqa: E402
import portfolio_config  # noqa: E402
from market_regime import MarketRegime, pm_view, regime_stop_pct, stop_mode  # noqa: E402
from market_trend import MarketView  # noqa: E402
from portfolio_config import (  # noqa: E402
    ConfigContractError, migrate_config_document, validate_config_document,
)
from reflection import (  # noqa: E402
    build_reflection_prompt, format_observations_block, regime_tag_matches,
)

LABELS = [MarketRegime.BULL, MarketRegime.SIDEWAYS, MarketRegime.BEAR, MarketRegime.UNKNOWN]
STANDARD = {"enhanced_trading": {"layer1": {"regime_stops": {"BULL": 8.0, "SIDEWAYS": 7.0, "BEAR": 6.0}}}}
MAX2 = {"enhanced_trading": {"layer1": {"regime_stops": {"BULL": 5.0, "SIDEWAYS": 5.0, "BEAR": 5.0}}}}


# ─── Switch defaults ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("config", [None, {}, {"regime": {}}, {"regime": {"enabled": True}}])
def test_new_behaviour_is_on_for_a_desk_that_never_set_the_switches(config):
    assert pm_view(config) == "trend_weather"
    assert stop_mode(config) == "flat"


def test_switches_read_their_stored_values():
    cfg = {"regime": {"pm_view": "classic", "stop_mode": "by_label"}}
    assert (pm_view(cfg), stop_mode(cfg)) == ("classic", "by_label")


def test_validator_values_mirror_the_reader():
    assert portfolio_config.REGIME_PM_VIEWS == market_regime.PM_VIEWS
    assert portfolio_config.REGIME_STOP_MODES == market_regime.STOP_MODES


@pytest.mark.parametrize("regime_cfg", [
    {"pm_view": "trend_weather"}, {"pm_view": "classic"},
    {"stop_mode": "flat"}, {"stop_mode": "by_label"},
    {"enabled": False, "pm_view": "classic", "stop_mode": "by_label"},
])
def test_validator_accepts_the_switch_values(regime_cfg):
    doc = migrate_config_document({"starting_capital": 1000.0})
    validate_config_document({**doc, "regime": regime_cfg})


@pytest.mark.parametrize("regime_cfg", [
    {"pm_view": "TREND"}, {"pm_view": True}, {"stop_mode": "flat7"}, {"stop_mode": None},
])
def test_validator_refuses_anything_else(regime_cfg):
    with pytest.raises(ConfigContractError) as exc:
        validate_config_document({"schema_version": 5, "starting_capital": 1000.0, "regime": regime_cfg})
    assert "regime." in str(exc.value)


# ─── The regime stop ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("regime", LABELS)
def test_flat_stop_is_seven_percent_on_a_standard_desk_whatever_the_label(regime):
    assert regime_stop_pct(STANDARD, regime) == 7.0
    assert regime_stop_pct({}, regime) == 7.0  # no regime_stops key at all


@pytest.mark.parametrize("regime", LABELS)
def test_max2_keeps_its_five_percent(regime):
    assert regime_stop_pct(MAX2, regime) == 5.0
    # by_label keeps the old lookup, where a label the desk doesn't list
    # (UNKNOWN) reads 8%; flat closes that gap.
    by_label = regime_stop_pct({**MAX2, "regime": {"stop_mode": "by_label"}}, regime)
    assert by_label == (8.0 if regime is MarketRegime.UNKNOWN else 5.0)


@pytest.mark.parametrize("regime,expected", [
    (MarketRegime.BULL, 8.0), (MarketRegime.SIDEWAYS, 7.0), (MarketRegime.BEAR, 6.0),
    (MarketRegime.UNKNOWN, 8.0),
])
def test_by_label_keeps_the_old_schedule(regime, expected):
    assert regime_stop_pct({**STANDARD, "regime": {"stop_mode": "by_label"}}, regime) == expected


def test_flat_changes_no_stop_while_every_label_reads_sideways():
    # When this shipped every benchmark read SIDEWAYS, so flat moved no live stop.
    for cfg in (STANDARD, MAX2, {}):
        by_label = {**cfg, "regime": {"stop_mode": "by_label"}}
        assert regime_stop_pct(cfg, MarketRegime.SIDEWAYS) == \
            regime_stop_pct(by_label, MarketRegime.SIDEWAYS)


def test_dead_regime_helpers_are_gone():
    # Nothing ever called the BEAR buy-block, and the size multiplier was 1.0
    # for every label; both read as if regime sizing or blocking existed.
    assert not hasattr(market_regime, "should_buy_new_positions")
    assert not hasattr(market_regime, "get_position_size_multiplier")


# ─── Which lessons the PM sees ───────────────────────────────────────────────

@pytest.mark.parametrize("tag,current,shown", [
    ("UP", "UP", True), ("DOWN", "UP", False), ("ALL", "UP", True),
    ("BULL", "UP", True), ("BEAR", "UP", False), ("SIDEWAYS", "UP", True),
    ("BULL", "DOWN", False), ("BEAR", "DOWN", True), ("SIDEWAYS", "DOWN", True),
    ("UP", "UNKNOWN", False), ("ALL", "UNKNOWN", True),
    ("BULL", "BULL", True), ("UP", "BULL", True), ("DOWN", "BULL", False), ("SIDEWAYS", "BULL", False),
    ("BEAR", None, True),
])
def test_lesson_tags_under_the_trend_view(tag, current, shown):
    assert regime_tag_matches(tag, current) is shown


def test_observations_block_filters_by_trend(monkeypatch):
    import reflection
    monkeypatch.setattr(reflection, "observation_is_live", lambda o, **kw: True)
    obs = [{"id": f"o-{t}", "regime": t, "sample_size": 5, "win_rate": .5, "claim": t}
           for t in ("UP", "DOWN", "BULL", "BEAR", "SIDEWAYS", "ALL")]
    block = format_observations_block(obs, regime="UP")
    shown = {o["id"] for o in obs if o["id"] in block}
    assert shown == {"o-UP", "o-BULL", "o-SIDEWAYS", "o-ALL"}
    assert "current trend UP" in block


def test_lesson_filter_follows_the_desks_view():
    from ai_allocator import _lesson_regime_filter
    state = SimpleNamespace(regime=MarketRegime.SIDEWAYS)
    up = MarketView(symbol="^GSPC", status="OK", trend="UP")
    unknown = MarketView(symbol="^GSPC", status="UNKNOWN", reason="x")
    assert _lesson_regime_filter(state, True, True, up) == "UP"
    assert _lesson_regime_filter(state, True, True, unknown) == "UNKNOWN"
    assert _lesson_regime_filter(state, True, True, None) == "UNKNOWN"
    assert _lesson_regime_filter(state, True, False, up) == "SIDEWAYS"
    assert _lesson_regime_filter(state, False, True, up) is None


def test_reflection_tags_new_lessons_with_the_trend():
    prompt = build_reflection_prompt("t", "DOWN", [], [], "", "")
    assert "Current market trend: DOWN" in prompt
    assert '"regime": "UP|DOWN|ALL"' in prompt
    assert "BULL|BEAR|SIDEWAYS" not in prompt
    classic = build_reflection_prompt("t", "BULL", [], [], "", "")
    assert '"regime": "BULL|BEAR|SIDEWAYS|ALL"' in classic


# ─── Analyze reads the view only when the PM uses it ─────────────────────────

@pytest.mark.parametrize("config,reads", [
    ({}, True),
    ({"regime": {"pm_view": "classic"}}, False),
    ({"regime": {"enabled": False}}, False),
])
def test_analyze_reads_the_market_view_only_for_the_trend_view(monkeypatch, config, reads):
    import portfolio_state
    import unified_analysis
    calls = []
    view = MarketView(symbol="^GSPC", status="OK", trend="UP")
    monkeypatch.setattr(portfolio_state, "get_cached_market_view",
                        lambda cfg=None: calls.append(cfg) or view)
    got = unified_analysis._market_view_for(config)
    assert (got is view) is reads and bool(calls) is reads


def test_market_view_failure_never_breaks_analyze(monkeypatch):
    import portfolio_state
    import unified_analysis

    def boom(cfg=None):
        raise RuntimeError("no network")

    monkeypatch.setattr(portfolio_state, "get_cached_market_view", boom)
    assert unified_analysis._market_view_for({}) is None


def test_only_a_known_view_is_cached(monkeypatch):
    import market_trend
    import portfolio_state
    monkeypatch.setattr(portfolio_state, "_market_view_cache", {})
    results = iter([MarketView(symbol="^X", status="UNKNOWN", reason="down"),
                    MarketView(symbol="^X", status="OK", trend="UP")])
    calls = []
    monkeypatch.setattr(market_trend, "fetch_market_view",
                        lambda symbol: calls.append(symbol) or next(results))
    cfg = {"benchmark_symbol": "^X"}
    assert portfolio_state.get_cached_market_view(cfg).status == "UNKNOWN"
    assert portfolio_state.get_cached_market_view(cfg).status == "OK"
    assert portfolio_state.get_cached_market_view(cfg).status == "OK"
    assert calls == ["^X", "^X"]


# ─── Decision-trace diff ─────────────────────────────────────────────────────

def test_trace_diff_compares_the_market_view_step_and_tolerates_older_traces():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from api.routes.decisions import _diff_traces

    def trace(view):
        steps = [{"step_type": "regime_detection", "regime": "SIDEWAYS", "sma_50": 1.0,
                  "sma_200": 1.0, "position_size_factor": 1.0}]
        if view is not None:
            steps.append({"step_type": "market_view", "market_view": view})
        return {"trace_id": "t", "started_at": "2026-11-17", "steps": steps}

    up = {"trend": "UP", "weather": "STORMY", "status": "OK"}
    down = {"trend": "DOWN", "weather": "STORMY", "status": "OK"}
    deltas = _diff_traces(trace(up), trace(down))["deltas"]
    assert deltas == [{"step_type": "market_view", "kind": "value_changed",
                       "field": "market_view.trend", "from": "UP", "to": "DOWN"}]
    older = _diff_traces(trace(None), trace(up))["deltas"]
    assert older == [{"step_type": "market_view", "kind": "added_in_b", "summary": "Step appeared in B"}]
