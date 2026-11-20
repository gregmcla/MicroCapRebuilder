"""Audience facts in the PM brief, behind the per-desk ``audience_facts_prompt`` switch.

Quiet Strength's mandate is "buy strength with no audience", but Reddit heat
reads COLD for almost every small cap it looks at. The switch adds two typed
facts MCR already has the data for, on every candidate and every holding:
``analyst_count`` (Yahoo ``numberOfAnalystOpinions``) and ``volume_surge``
(10-session over 63-session average volume, from the bar store).

Off (the default) must leave every other desk's prompt byte-identical. A
missing figure must show UNKNOWN, never 0, and must not support a buy. Only
local data is read: no Yahoo call, no socket.
"""

import socket
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

import audience_facts
from ai_allocator import (
    AUDIENCE_KEY_LINE,
    _apply_audience_facts,
    _build_allocation_prompt,
    _held_position_evidence,
    _validate_allocation,
)
from audience_facts import (
    VOLUME_BASE_SESSIONS,
    analyst_count,
    read_audience,
    volume_surge,
)
from market_regime import MarketRegime
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    evidence_fact_to_dict,
)

NOW = datetime(2026, 11, 20, 18, 0, tzinfo=timezone.utc)
PREWARM_AT = "2026-11-20T12:30:00-05:00"


def _fact(field, value, semantic=EvidenceSemantic.DERIVED_RANKING,
          kind=EvidenceKind.DERIVED_SCORE, source="stock_scorer"):
    return evidence_fact_to_dict(EvidenceFact(
        field=field, value=value, kind=kind, semantics=frozenset({semantic}),
        source=source, as_of=NOW, age_days=0.0, status=EvidenceStatus.CURRENT,
    ))


def _candidates():
    return [
        {"ticker": "QS1", "current_price": 21.40, "data_completeness": 6,
         "composite_score": 74.2, "fundamentals_as_of": PREWARM_AT,
         "fundamentals_age_days": 0.0,
         "evidence_facts": [_fact("composite_score", 74.2),
                            _fact("market_cap_m", 812.5, EvidenceSemantic.VALUATION,
                                  EvidenceKind.RAW_VALUE, "yfinance.info")]},
        {"ticker": "QS2", "current_price": 9.85, "data_completeness": 5,
         "composite_score": 69.0, "fundamentals_as_of": PREWARM_AT,
         "fundamentals_age_days": 0.0,
         "evidence_facts": [_fact("composite_score", 69.0)]},
    ]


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
        portfolio_id="_test_audience_facts", regime_analysis=None,
    )


def _volume_frame(volumes, end="2026-11-19"):
    idx = pd.bdate_range(end=end, periods=len(volumes))
    return pd.DataFrame({"Open": 10.0, "High": 10.5, "Low": 9.5, "Close": 10.0,
                         "Volume": volumes}, index=idx)


# QS1: 53 sessions at 1,000 then 10 at 2,500 -> 2,500 / (78,000 / 63) = 2.02.
SURGE_VOLUMES = [1_000] * 53 + [2_500] * 10
# HELD: flat volume -> 1.00.
FLAT_VOLUMES = [4_000] * 70

# This run's .info: QS1 is covered by 6 analysts. QS2 is a real company record
# with no count, which is how Yahoo says nobody covers it: 0.
INFO_CACHE = {"QS1": {"quoteType": "EQUITY", "marketCap": 812_500_000,
                      "numberOfAnalystOpinions": 6, "recommendationKey": "buy"},
              "QS2": {"quoteType": "EQUITY", "marketCap": 300_000_000,
                      "recommendationKey": "none"}}
# What a failed or partial fetch leaves behind (seen in the real cache).
PARTIAL_RECORDS = {
    "empty": {},
    "peg-only": {"trailingPegRatio": None},
    "delisted-shell": {"quoteType": "NONE", "symbol": "XYZ", "tradeable": False},
    "sector-only-view": {"sector": "Industrials"},
    "no-market-cap": {"quoteType": "EQUITY", "sector": "Industrials"},
    "zero-market-cap": {"quoteType": "EQUITY", "marketCap": 0},
    "etf": {"quoteType": "ETF", "marketCap": 500_000_000},
}


def _cache_record(count, age_days):
    return ({"numberOfAnalystOpinions": count}, NOW.timestamp() - age_days * 86400)


def _frames(tickers, lookback_sessions):
    assert lookback_sessions == VOLUME_BASE_SESSIONS
    frames = {"QS1": _volume_frame(SURGE_VOLUMES), "HELD": _volume_frame(FLAT_VOLUMES),
              "QS2": _volume_frame([1_000] * 40)}  # too few bars
    return {"frames": {t: f for t, f in frames.items() if t in tickers}}


def _reader(cache=None, frames=_frames):
    """The real read_audience with local seams replaced by fixtures."""
    def read(candidates, held, *, info_cache=None):
        return read_audience(
            candidates, held, info_cache=info_cache, now=NOW,
            cache_loader=lambda: dict(cache if cache is not None
                                      else {"HELD": _cache_record(11, 2.0)}),
            frames_reader=frames,
        )
    return read


def _prompt(state, candidates, held, full_watchlist, key=None):
    with patch("ai_allocator.get_macro_context", return_value=""):
        return _build_allocation_prompt(
            state=state, layer1_sells=[], scored_candidates=candidates,
            sector_map={"QS1": "Industrials", "QS2": "Technology", "HELD": "Energy"},
            regime=MarketRegime.SIDEWAYS, strategy_dna="Test strategy",
            available_cash=45_000.0, info_cache={}, full_watchlist=full_watchlist,
            regime_analysis=None, prompt_extras=None, portfolio_id=state.portfolio_id,
            mode="full", held_evidence_map=held, audience_key=key,
        )


def _brief(config, full_watchlist, read):
    """What run_ai_allocation does: held facts, then the switch, then the prompt."""
    state = _state(config)
    held = _held_position_evidence(state, evaluated_at=NOW)
    candidates, held, key = _apply_audience_facts(
        state.config, _candidates(), held, info_cache=INFO_CACHE, read=read)
    return _prompt(state, candidates, held, full_watchlist, key)


def _no_read(*args, **kwargs):
    raise AssertionError("audience data must not be read with the switch off")


def _line_for(prompt, prefix, span):
    lines = prompt.splitlines()
    idx = next(i for i, ln in enumerate(lines) if ln.strip().startswith(prefix))
    return "\n".join(lines[idx: idx + span + 1])


# ── Switch off: nothing read, byte-identical prompt ──────────────────────────


@pytest.mark.parametrize("config", [{}, {"audience_facts_prompt": False}])
def test_switch_off_returns_the_same_objects_and_reads_nothing(config):
    candidates, held = _candidates(), {"HELD": []}
    out_c, out_h, key = _apply_audience_facts(config, candidates, held, read=_no_read)
    assert out_c is candidates and out_h is held and key is None


@pytest.mark.parametrize("full_watchlist", [True, False])
@pytest.mark.parametrize("config", [{}, {"audience_facts_prompt": False}])
def test_switch_off_prompt_is_byte_identical(full_watchlist, config):
    state = _state()
    held = _held_position_evidence(state, evaluated_at=NOW)
    before, before_blocks = _prompt(state, _candidates(), held, full_watchlist)
    after, after_blocks = _brief(config, full_watchlist, _no_read)
    assert after == before
    assert after_blocks == before_blocks
    for word in ("analyst_count", "volume_surge", "AUDIENCE", "ANALYST_COVERAGE"):
        assert word not in after


# ── Switch on: both facts for candidates and holdings ────────────────────────


@pytest.mark.parametrize("full_watchlist", [True, False])
def test_switch_on_shows_both_facts_for_candidates_and_holdings(full_watchlist):
    prompt, blocks = _brief({"audience_facts_prompt": True}, full_watchlist, _reader())
    span = 0 if full_watchlist else 5  # detailed mode puts facts below the ticker
    qs1 = _line_for(prompt, "QS1", span)
    assert '"analyst_count":6' in qs1 and '"volume_surge":2.02' in qs1
    qs2 = _line_for(prompt, "QS2", span)
    assert '"analyst_count":0' in qs2 and '"volume_surge":"UNKNOWN"' in qs2
    # The 0 carries the record's ordinary provenance, not UNKNOWN.
    assert "yfinance.info@2026-11-20T12:30:00-05:00|0.0d|CURRENT" in qs2
    holding = _line_for(prompt, "HELD:", 0)
    assert '"analyst_count":11' in holding and '"volume_surge":1.0' in holding
    # Provenance: the holding's count is from a 2-day-old cache record; its
    # volume is as of the last stored session's close.
    assert "yfinance.info@2026-11-18T18:00:00+00:00|2.0d|CURRENT" in holding
    assert "bar_store@2026-11-19T16:00:00-05:00|0.88d|CURRENT" in holding
    assert "analyst_count[RAW_VALUE/ANALYST_COVERAGE/yfinance.info]" in prompt
    assert "volume_surge[RAW_VALUE/MARKET_BEHAVIOR/bar_store]" in prompt
    assert prompt.count(AUDIENCE_KEY_LINE) == 1
    assert "audience" in blocks


def test_key_line_says_what_each_fact_is():
    assert AUDIENCE_KEY_LINE == (
        "AUDIENCE KEY: analyst_count = number of sell-side analysts covering the "
        "stock (Yahoo); 0 = Yahoo lists no analyst coverage. volume_surge = "
        "average daily volume over the last 10 sessions divided by the average "
        "over the last 63 sessions (1.00 = usual volume, above 1 = more trading "
        "than usual). UNKNOWN = no figure.")


def test_switch_on_does_not_mutate_the_callers_candidates():
    candidates = _candidates()
    snapshot = [dict(c, evidence_facts=list(c["evidence_facts"])) for c in candidates]
    _apply_audience_facts({"audience_facts_prompt": True}, candidates, {},
                          info_cache=INFO_CACHE, read=_reader())
    assert candidates == snapshot


# ── No coverage is 0; no figure is UNKNOWN ───────────────────────────────────


def _store_raises(tickers, lookback_sessions):
    raise OSError("parquet unreadable")


@pytest.mark.parametrize("frames", [
    lambda tickers, lookback_sessions: None,  # kill switch off or store behind
    lambda tickers, lookback_sessions: {"frames": {}},
    _store_raises,
], ids=["store-not-current", "no-frames", "store-raises"])
def test_no_bars_shows_volume_unknown(frames):
    prompt, _ = _brief({"audience_facts_prompt": True}, True, _reader(frames=frames))
    assert prompt.count('"volume_surge":"UNKNOWN"') == 3  # two candidates, one holding
    assert '"volume_surge":0' not in prompt


def test_no_cache_record_shows_analyst_unknown_not_zero():
    prompt, _ = _brief({"audience_facts_prompt": True}, True, _reader(cache={}))
    holding = _line_for(prompt, "HELD:", 0)
    assert '"analyst_count":"UNKNOWN"' in holding
    assert '"analyst_count":0' not in holding
    assert "yfinance.info@?|?d|UNKNOWN" in holding


def test_this_runs_info_wins_over_an_older_cached_count():
    """QS2's fresh .info lists no coverage: 0, not the cache's old 9."""
    loads = []

    def loader():
        loads.append(1)
        return {"QS2": _cache_record(9, 1.0), "QS3": _cache_record(4, 1.0)}

    cands = [*_candidates(), {"ticker": "QS3", "fundamentals_as_of": None,
                              "fundamentals_age_days": None}]
    reading = read_audience(cands, [], info_cache={**INFO_CACHE, "QS3": {}},
                            now=NOW, cache_loader=loader,
                            frames_reader=lambda t, lookback_sessions: None)
    assert reading.analysts["QS1"].value == 6
    assert reading.analysts["QS1"].status is EvidenceStatus.CURRENT
    assert reading.analysts["QS2"].value == 0
    assert reading.analysts["QS2"].status is EvidenceStatus.CURRENT
    assert reading.analysts["QS3"].value == 4  # no .info this run: cache record
    assert loads == [1]


def test_cache_is_not_loaded_when_this_run_covers_everything():
    reading = read_audience(_candidates()[:1], [], info_cache=INFO_CACHE, now=NOW,
                            cache_loader=_no_read,
                            frames_reader=lambda t, lookback_sessions: None)
    assert reading.analysts["QS1"].value == 6


def test_old_cache_record_is_shown_stale():
    reading = read_audience([], ["HELD"], now=NOW,
                            cache_loader=lambda: {"HELD": _cache_record(11, 45.0)},
                            frames_reader=lambda t, lookback_sessions: None)
    obs = reading.analysts["HELD"]
    assert obs.value == 11 and obs.age_days == 45.0
    assert obs.status is EvidenceStatus.STALE


def test_cached_record_without_the_field_gives_zero_with_its_provenance():
    record = ({"quoteType": "EQUITY", "marketCap": 4.1e8, "recommendationKey": "none"},
              NOW.timestamp() - 3 * 86400)
    stale = ({"quoteType": "EQUITY", "marketCap": 4.1e8},
             NOW.timestamp() - 40 * 86400)
    reading = read_audience([], ["HELD", "OLD"], now=NOW,
                            cache_loader=lambda: {"HELD": record, "OLD": stale},
                            frames_reader=lambda t, lookback_sessions: None)
    held = reading.analysts["HELD"]
    assert held.value == 0 and held.age_days == 3.0
    assert held.status is EvidenceStatus.CURRENT
    old = reading.analysts["OLD"]
    assert old.value == 0 and old.status is EvidenceStatus.STALE


@pytest.mark.parametrize("record", list(PARTIAL_RECORDS.values()), ids=list(PARTIAL_RECORDS))
def test_empty_or_failed_record_gives_unknown(record):
    """In this run's .info (with no cache to fall back on) and in the cache."""
    cands = [{"ticker": "QS9", "fundamentals_as_of": PREWARM_AT,
              "fundamentals_age_days": 0.0}]
    reading = read_audience(cands, ["HELD"], info_cache={"QS9": record}, now=NOW,
                            cache_loader=lambda: {"HELD": (record, NOW.timestamp())},
                            frames_reader=lambda t, lookback_sessions: None)
    assert reading.analysts == {}


def test_partial_record_this_run_falls_back_to_the_cache():
    """A sector-only view of a stale record is not a fresh 'no coverage'."""
    cands = [{"ticker": "QS9", "fundamentals_as_of": PREWARM_AT,
              "fundamentals_age_days": 0.0}]
    reading = read_audience(
        cands, [], info_cache={"QS9": {"sector": "Industrials"}}, now=NOW,
        cache_loader=lambda: {"QS9": _cache_record(5, 40.0)},
        frames_reader=lambda t, lookback_sessions: None)
    obs = reading.analysts["QS9"]
    assert obs.value == 5 and obs.status is EvidenceStatus.STALE


@pytest.mark.parametrize("info,expected", [
    ({"numberOfAnalystOpinions": 6}, 6),
    ({"numberOfAnalystOpinions": 6.0}, 6),
    ({"numberOfAnalystOpinions": 0}, 0),  # an explicit 0 from Yahoo is a figure
    ({}, None),
    (None, None),
    ({"numberOfAnalystOpinions": None}, None),
    # A real company record without the field: Yahoo lists no coverage.
    ({"quoteType": "EQUITY", "marketCap": 2e8}, 0),
    ({"quoteType": "equity", "marketCap": 2e8, "recommendationKey": "none"}, 0),
    ({"quoteType": "EQUITY", "marketCap": 2e8, "numberOfAnalystOpinions": None}, 0),
    # ...unless it still carries a rating, which contradicts "no coverage".
    ({"quoteType": "EQUITY", "marketCap": 2e8, "recommendationKey": "hold"}, None),
    ({"quoteType": "EQUITY", "marketCap": float("nan")}, None),
    *[(record, None) for record in PARTIAL_RECORDS.values()],
    ({"numberOfAnalystOpinions": float("nan")}, None),
    ({"numberOfAnalystOpinions": -1}, None),
    ({"numberOfAnalystOpinions": 2.5}, None),
    ({"numberOfAnalystOpinions": "six"}, None),
    ({"numberOfAnalystOpinions": True}, None),
])
def test_analyst_count_parsing(info, expected):
    assert analyst_count(info) == expected


# ── The volume ratio ─────────────────────────────────────────────────────────


def test_volume_surge_is_10_over_63_sessions_rounded():
    assert volume_surge(_volume_frame(SURGE_VOLUMES)) == 2.02
    assert round(2_500 / (78_000 / 63), 2) == 2.02
    assert volume_surge(_volume_frame(FLAT_VOLUMES)) == 1.0


def test_volume_surge_uses_only_the_last_63_sessions():
    # 100 old sessions at 50,000 must not move the ratio at all.
    assert volume_surge(_volume_frame([50_000] * 100 + SURGE_VOLUMES)) == 2.02


def test_volume_surge_quiet_tape_reads_below_one():
    vols = [2_000] * 53 + [500] * 10  # 500 / (111,000 / 63)
    assert volume_surge(_volume_frame(vols)) == round(500 / (111_000 / 63), 2) == 0.28


@pytest.mark.parametrize("volumes", [
    [1_000] * 62,                         # one bar short
    [1_000] * 62 + [float("nan")],        # a missing volume in the window
    [0] * 63,                             # zero average
    [1_000] * 62 + [-5],                  # nonsense
], ids=["too-few-bars", "nan", "zero-average", "negative"])
def test_volume_surge_unknown_when_bars_cannot_say(volumes):
    assert volume_surge(_volume_frame(volumes)) is None


def test_volume_surge_handles_empty_and_missing_column():
    assert volume_surge(None) is None
    assert volume_surge(pd.DataFrame()) is None
    assert volume_surge(_volume_frame(FLAT_VOLUMES).drop(columns="Volume")) is None


# ── Local data only: the real store and cache, with the network cut ──────────


def test_default_reader_uses_the_store_and_cache_with_no_network(monkeypatch):
    """The real readers against an isolated store and .info cache; any socket
    connect, Yahoo .info or download call fails the test."""
    import market_store
    import metadata_cache
    import price_layer
    import yfinance as yf

    def _cut(*args, **kwargs):
        raise AssertionError("audience facts must not touch the network")

    monkeypatch.setattr(socket.socket, "connect", _cut)
    monkeypatch.setattr(price_layer, "company_info", _cut)
    monkeypatch.setattr(yf, "Ticker", _cut)
    monkeypatch.setattr(yf, "download", _cut)

    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=70)
    rows = []
    for ticker, vols in (("QS1", [1_000] * 60 + [2_500] * 10), ("HELD", [4_000] * 70)):
        rows.append(pd.DataFrame({
            "ticker": ticker, "date": [d.date() for d in idx],
            "open": 10.0, "high": 10.5, "low": 9.5, "close": 10.0, "adj_close": 10.0,
            "volume": [float(v) for v in vols], "dividend": 0.0, "split_factor": 1.0,
            "source": "yf", "ingested_at": pd.Timestamp.today(),
        }))
    market_store.write_bars(pd.concat(rows, ignore_index=True))
    assert metadata_cache.save_info_cache(
        {"HELD": ({"numberOfAnalystOpinions": 3}, time.time() - 3600)})

    state = _state({"audience_facts_prompt": True})
    held = _held_position_evidence(state, evaluated_at=datetime.now(timezone.utc))
    candidates, held, key = _apply_audience_facts(
        state.config, _candidates(), held, info_cache=INFO_CACHE)

    def values(facts):
        return {f["field"]: f["value"] for f in facts}

    qs1 = values(candidates[0]["evidence_facts"])
    assert qs1["analyst_count"] == 6
    # Last 63 of 70: 53 at 1,000 and 10 at 2,500.
    assert qs1["volume_surge"] == 2.02
    assert values(candidates[1]["evidence_facts"])["volume_surge"] == "UNKNOWN"
    held_values = values(held["HELD"])
    assert held_values["analyst_count"] == 3 and held_values["volume_surge"] == 1.0
    assert key == AUDIENCE_KEY_LINE


# ── The facts are citable; UNKNOWN cannot support a buy ──────────────────────


def _buy(field, value, semantic, ticker="QS1"):
    price = {"QS1": 21.40, "QS2": 9.85}[ticker]
    return {
        "ticker": ticker, "shares": 100, "price": price,
        "stop_loss": round(price * 0.9, 2), "take_profit": round(price * 1.25, 2),
        "reasoning": "strength nobody follows yet",
        "mandate_fit": {
            "dna_quote": "buy strength with no audience",
            "citations": [{"field": field, "value": value,
                           "kind": "RAW_VALUE", "semantic": semantic}],
            "reasoning": "Few analysts follow it.",
        },
    }


def _live_reader():
    """Provenance relative to the real clock, which the validator checks."""
    now = datetime.now(timezone.utc)

    def read(candidates, held, *, info_cache=None):
        fresh = [{**c, "fundamentals_as_of": now.isoformat(),
                  "fundamentals_age_days": 0.0} for c in candidates]
        return read_audience(fresh, held, info_cache=info_cache, now=now,
                             cache_loader=dict,
                             frames_reader=lambda t, lookback_sessions: None)
    return read


@pytest.mark.parametrize("field,value,semantic,ticker,accepted", [
    ("analyst_count", 6, "ANALYST_COVERAGE", "QS1", True),
    ("analyst_count", 0, "ANALYST_COVERAGE", "QS2", True),  # no coverage, cited
    ("analyst_count", 6, "MARKET_BEHAVIOR", "QS1", False),  # wrong semantic
    ("volume_surge", "UNKNOWN", "MARKET_BEHAVIOR", "QS1", False),  # no bars
], ids=["count-verifies", "zero-verifies", "coverage-is-not-market-behavior",
        "unknown-cannot-support"])
def test_audience_citation_flows_into_mandate_validation(field, value, semantic, ticker,
                                                         accepted):
    dna = "Buy strength with no audience: few analysts, no crowd."
    candidates, held, _ = _apply_audience_facts(
        {"audience_facts_prompt": True}, _candidates(), {},
        info_cache=INFO_CACHE, read=_live_reader())
    buy = _buy(field, value, semantic, ticker)
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 45_000, 50_000, candidates,
        strategy_dna=dna, require_mandate_evidence=True, held_evidence_map=held,
    )
    assert (len(buys) == 1) is accepted
    citation = buy["mandate_fit"]["validation"]["citations"][0]
    assert (citation["status"] == "VERIFIED") is accepted


def test_old_bars_are_never_labelled_current():
    """Even a reader that skips current_frames' rule cannot pass old bars as CURRENT."""
    frame = _volume_frame(SURGE_VOLUMES, end="2026-10-08")
    reading = read_audience(
        [{"ticker": "QS1"}], [], now=NOW, cache_loader=dict,
        frames_reader=lambda t, lookback_sessions: {"frames": {"QS1": frame}})
    obs = reading.volume["QS1"]
    assert obs.value == 2.02 and obs.status is EvidenceStatus.STALE


def test_volume_fact_age_matches_the_validators_clock():
    """A stored-session as-of must survive the validator's age check."""
    now = datetime.now(timezone.utc)
    last = (now - timedelta(days=1)).date()
    frame = _volume_frame(SURGE_VOLUMES, end=str(last))
    reading = read_audience(
        [{"ticker": "QS1"}], [], now=now, cache_loader=dict,
        frames_reader=lambda t, lookback_sessions: {"frames": {"QS1": frame}})
    obs = reading.volume["QS1"]
    assert obs.status is EvidenceStatus.CURRENT
    assert abs(obs.age_days - (now - obs.as_of).total_seconds() / 86400) < 0.01


# ── Config contract ──────────────────────────────────────────────────────────


def test_config_switch_must_be_a_boolean_and_survives_prune():
    from config_keys import strip_ignored_keys
    from portfolio_config import ConfigContractError, migrate_config_document

    base = {"starting_capital": 50_000.0, "ai_driven": True}
    doc = migrate_config_document({**base, "audience_facts_prompt": True})
    assert doc["audience_facts_prompt"] is True
    assert "audience_facts_prompt" not in migrate_config_document(base)
    with pytest.raises(ConfigContractError, match="audience_facts_prompt must be true or false"):
        migrate_config_document({**base, "audience_facts_prompt": "true"})
    assert strip_ignored_keys({"audience_facts_prompt": True}) == {"audience_facts_prompt": True}


def test_scoring_gates_and_sizing_do_not_read_the_facts():
    """Only the PM brief and its validator see these fields.

    Whole-word match: stock_discovery's dead ``relative_volume_surge`` scan
    type is a different thing.
    """
    import re
    from pathlib import Path
    scripts = Path(audience_facts.__file__).parent
    names = re.compile(r"\b(audience_facts|audience_facts_prompt|analyst_count|volume_surge)\b")
    readers = sorted(p.name for p in scripts.glob("*.py") if names.search(p.read_text()))
    assert readers == ["ai_allocator.py", "audience_facts.py", "portfolio_config.py"]
