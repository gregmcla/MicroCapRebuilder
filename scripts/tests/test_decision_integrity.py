import pytest
"""Regression tests for the system-wide decision-integrity contract."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from ai_allocator import (
    _build_claim_set,
    _convert_to_reviewed_actions,
    _held_position_evidence,
    _validate_allocation,
)
from market_regime import MarketRegime
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    evidence_fact_to_dict,
)
from unified_analysis import _candidate_evidence_facts, _refresh_ai_candidate_prices


def _candidate(ticker="AAA", price=100.0):
    now = datetime.now(timezone.utc)
    description = "Makes mission-critical industrial controls."
    return {
        "ticker": ticker,
        "current_price": price,
        "factor_scores": {"price_momentum": 80.0},
        "composite_score": 75.0,
        "evidence": {
            "business_summary": description,
            "revenue_growth": 0.20,
            "price_momentum": 80.0,
        },
        "evidence_facts": [evidence_fact_to_dict(EvidenceFact(
            field="business_summary",
            value=description,
            kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({EvidenceSemantic.BUSINESS_IDENTITY}),
            source="yfinance.info",
            as_of=now,
            age_days=0.0,
            status=EvidenceStatus.CURRENT,
        ))],
    }


def _buy(**overrides):
    out = {
        "ticker": "AAA",
        "shares": 100,
        "price": 100.0,
        "stop_loss": 90.0,
        "take_profit": 125.0,
        "reasoning": "grounded test buy",
        "mandate_fit": {
            "dna_quote": "mission-critical businesses",
            "citations": [{
                "field": "business_summary",
                "value": "Makes mission-critical industrial controls.",
                "kind": "RAW_VALUE",
                "semantic": "BUSINESS_IDENTITY",
            }],
            "reasoning": "The supplied description supports the fit.",
        },
    }
    out.update(overrides)
    return out


def test_open_session_refreshes_price_and_drops_unpriced_candidates():
    candidates = [_candidate("AAA", 90.0), _candidate("BBB", 80.0)]
    with patch("data_freshness.market_status", return_value="OPEN"), \
         patch("unified_analysis.fetch_prices_batch",
               return_value=({"AAA": 101.0}, ["BBB"], {}, {})), \
         patch("public_quotes.is_configured", return_value=False):
        out = _refresh_ai_candidate_prices(candidates)
    assert [c["ticker"] for c in out] == ["AAA"]
    assert out[0]["current_price"] == 101.0
    assert out[0]["scan_price"] == 90.0
    assert out[0]["decision_price_fresh"] is True


def test_closed_session_decides_on_the_print_execution_will_fill_at():
    """2026-10-22 JAKK: analyze decided at the $29.05 regular close, the
    off-session commit priced the $30.30 after-hours print, and the drift
    guard dropped a trade whose price never moved between the two."""
    candidates = [_candidate("JAKK", 29.05)]
    observed = ({"JAKK": 30.30}, [], {"JAKK": "2026-10-22T16:54:00-04:00"})
    with patch("data_freshness.market_status", return_value="CLOSED"), \
         patch("unified_analysis.fetch_last_observed_prices",
               return_value=observed) as last_observed:
        out = _refresh_ai_candidate_prices(candidates)
    last_observed.assert_called_once_with(["JAKK"], threads=True)
    assert out[0]["current_price"] == 30.30
    assert out[0]["scan_price"] == 29.05
    assert out[0]["decision_price_source"] == "yfinance_last_observed_1m"
    assert out[0]["decision_price_as_of"] == "2026-10-22T16:54:00-04:00"
    assert out[0]["decision_price_fresh"] is False


@pytest.mark.parametrize("status", ["PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND"])
def test_off_session_keeps_unprinted_candidates_at_their_last_regular_bar(status):
    """Sparse extended-hours trading must not erase the PM's buy board."""
    candidates = [_candidate("AAA", 90.0), _candidate("BBB", 80.0)]
    observed = ({"AAA": 91.0}, ["BBB"], {"AAA": "2026-10-22T19:58:00-04:00"})
    with patch("data_freshness.market_status", return_value=status), \
         patch("unified_analysis.fetch_last_observed_prices", return_value=observed), \
         patch("unified_analysis.fetch_extended_hours_prices") as extended_quotes, \
         patch("unified_analysis.fetch_prices_batch") as daily_quotes:
        out = _refresh_ai_candidate_prices(candidates)
    assert [c["ticker"] for c in out] == ["AAA", "BBB"]
    assert [c["current_price"] for c in out] == [91.0, 80.0]
    assert [c["decision_price_source"] for c in out] == [
        "yfinance_last_observed_1m", "last_regular_bar",
    ]
    assert out[1]["decision_price_as_of"] is None
    assert all(c["decision_price_fresh"] is False for c in out)
    extended_quotes.assert_not_called()
    daily_quotes.assert_not_called()


def test_off_session_prints_are_fetched_in_parallel_batches_of_fifty():
    """2026-10-24: one 497-ticker request hit the 20 s download bound, so no
    candidate got a print, and the stuck transport suppressed the macro
    downloads that followed. Batches mirror the scan's proven prewarm."""
    candidates = [_candidate(f"T{i:03d}", 10.0 + i) for i in range(120)]
    seen = []

    def fetch(tickers, **kwargs):
        seen.append((len(tickers), kwargs.get("threads")))
        return ({t: 1.0 for t in tickers}, [], {t: "2026-10-23T15:59:00-04:00" for t in tickers})

    with patch("data_freshness.market_status", return_value="WEEKEND"), \
         patch("unified_analysis.fetch_last_observed_prices", side_effect=fetch):
        out = _refresh_ai_candidate_prices(candidates)
    assert seen == [(50, True), (50, True), (20, True)]
    assert all(c["decision_price_source"] == "yfinance_last_observed_1m" for c in out)


def test_an_empty_print_batch_stops_further_requests():
    """An empty batch is a throttle or a stuck transport: stop rather than
    amplify it; already-fetched prints stand, the rest keep their last bar."""
    candidates = [_candidate(f"T{i:03d}", 10.0 + i) for i in range(120)]
    calls = []

    def fetch(tickers, **kwargs):
        calls.append(len(tickers))
        if len(calls) == 2:
            return ({}, list(tickers), {})
        return ({t: 1.0 for t in tickers}, [], {t: "2026-10-23T15:59:00-04:00" for t in tickers})

    with patch("data_freshness.market_status", return_value="CLOSED"), \
         patch("unified_analysis.fetch_last_observed_prices", side_effect=fetch):
        out = _refresh_ai_candidate_prices(candidates)
    assert calls == [50, 50]
    sources = [c["decision_price_source"] for c in out]
    assert sources[:50] == ["yfinance_last_observed_1m"] * 50
    assert sources[50:] == ["last_regular_bar"] * 70


def test_off_session_print_fetch_failure_keeps_the_board_at_last_regular_bar():
    candidates = [_candidate("AAA", 90.0), _candidate("BBB", 80.0)]
    with patch("data_freshness.market_status", return_value="CLOSED"), \
         patch("unified_analysis.fetch_last_observed_prices",
               side_effect=RuntimeError("yahoo unavailable")):
        out = _refresh_ai_candidate_prices(candidates)
    assert [c["current_price"] for c in out] == [90.0, 80.0]
    assert all(c["decision_price_source"] == "last_regular_bar" for c in out)
    assert all(c["decision_price_as_of"] is None for c in out)


def _premarket_board(n=477):
    return [_candidate(f"T{i:03d}", 10.0 + i) for i in range(n)]


@pytest.mark.parametrize("failure", [
    {"return_value": ({}, [], {})},
    {"side_effect": TimeoutError("yf.download timed out after 20s")},
])
def test_premarket_keeps_the_whole_board_when_the_print_fetch_fails(failure, capsys):
    """2026-12-01 MAX: one 477-ticker pre-market request timed out and the
    refresh dropped every candidate, so two Analyze runs proposed nothing.
    A failed fetch now leaves each candidate at its last regular bar."""
    candidates = _premarket_board()
    with patch("data_freshness.market_status", return_value="PRE_MARKET"), \
         patch("unified_analysis.fetch_last_observed_prices", **failure) as fetch, \
         patch("unified_analysis.fetch_extended_hours_prices") as extended_quotes:
        out = _refresh_ai_candidate_prices(candidates)
    assert len(out) == 477
    assert [c["current_price"] for c in out] == [10.0 + i for i in range(477)]
    assert all(c["decision_price_source"] == "last_regular_bar" for c in out)
    assert all(c["decision_price_as_of"] is None for c in out)
    assert all(c["decision_price_fresh"] is False for c in out)
    fetch.assert_called_once()
    assert len(fetch.call_args.args[0]) == 50
    extended_quotes.assert_not_called()
    assert ("Decision-price refresh (PRE_MARKET): 0/477 candidates at their last "
            "observed print (0 from this pre-market session), the rest at their "
            "last regular bar") in capsys.readouterr().out


_ET = ZoneInfo("America/New_York")
_PREMARKET_NOW = datetime(2026, 12, 1, 6, 23, tzinfo=_ET)


class _FrozenPremarketClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return _PREMARKET_NOW.astimezone(tz) if tz else _PREMARKET_NOW.replace(tzinfo=None)


def test_premarket_candidates_with_a_print_get_it(capsys):
    """This morning's pre-market trade, or else the prior session's last
    print, is the decision price; the summary says how many are from this
    pre-market session. Names with no print keep their last regular bar."""
    import data_freshness

    real_status = data_freshness.market_status
    this_morning = datetime(2026, 12, 1, 6, 20, tzinfo=_ET).isoformat()
    last_evening = datetime(2026, 11, 30, 18, 5, tzinfo=_ET).isoformat()
    calls = []

    def fetch(tickers, **kwargs):
        calls.append(len(tickers))
        prices, times = {}, {}
        for t in tickers:
            i = int(t[1:])
            if i % 3 == 0:
                prices[t], times[t] = 1000.0 + i, this_morning
            elif i % 3 == 1:
                prices[t], times[t] = 2000.0 + i, last_evening
        return prices, [t for t in tickers if t not in prices], times

    with patch("unified_analysis.datetime", _FrozenPremarketClock), \
         patch("data_freshness.market_status",
               side_effect=lambda now=None: real_status(now or _PREMARKET_NOW)), \
         patch("unified_analysis.fetch_last_observed_prices", side_effect=fetch), \
         patch("unified_analysis.fetch_extended_hours_prices") as extended_quotes:
        out = _refresh_ai_candidate_prices(_premarket_board(120))

    extended_quotes.assert_not_called()
    assert calls == [50, 50, 20]
    assert len(out) == 120
    for c in out:
        i = int(c["ticker"][1:])
        assert c["decision_price_fresh"] is False
        if i % 3 == 0:
            assert c["current_price"] == 1000.0 + i
            assert c["scan_price"] == 10.0 + i
            assert c["decision_price_source"] == "yfinance_last_observed_1m"
            assert c["decision_price_as_of"] == this_morning
        elif i % 3 == 1:
            assert c["current_price"] == 2000.0 + i
            assert c["decision_price_source"] == "yfinance_last_observed_1m"
            assert c["decision_price_as_of"] == last_evening
        else:
            assert c["current_price"] == 10.0 + i
            assert c["decision_price_source"] == "last_regular_bar"
            assert c["decision_price_as_of"] is None
    assert ("Decision-price refresh (PRE_MARKET): 80/120 candidates at their last "
            "observed print (40 from this pre-market session), the rest at their "
            "last regular bar") in capsys.readouterr().out


def test_premarket_never_sends_more_than_fifty_tickers_per_request():
    seen = []

    def fetch(tickers, **kwargs):
        seen.append((len(tickers), kwargs.get("threads")))
        return ({t: 1.0 for t in tickers}, [], {t: "2026-11-30T15:59:00-05:00" for t in tickers})

    with patch("data_freshness.market_status", return_value="PRE_MARKET"), \
         patch("unified_analysis.fetch_last_observed_prices", side_effect=fetch):
        out = _refresh_ai_candidate_prices(_premarket_board())
    assert seen == [(50, True)] * 9 + [(27, True)]
    assert len(out) == 477


def test_premarket_stops_at_the_first_empty_batch():
    calls = []

    def fetch(tickers, **kwargs):
        calls.append(len(tickers))
        if len(calls) == 3:
            return ({}, list(tickers), {})
        return ({t: 1.0 for t in tickers}, [], {t: "2026-11-30T15:59:00-05:00" for t in tickers})

    with patch("data_freshness.market_status", return_value="PRE_MARKET"), \
         patch("unified_analysis.fetch_last_observed_prices", side_effect=fetch):
        out = _refresh_ai_candidate_prices(_premarket_board())
    assert calls == [50, 50, 50]
    sources = [c["decision_price_source"] for c in out]
    assert sources[:100] == ["yfinance_last_observed_1m"] * 100
    assert sources[100:] == ["last_regular_bar"] * 377


def test_configured_max_position_is_the_actual_resulting_cap():
    data = {"allocation_plan": [_buy(shares=500)], "sells": []}
    buys, _ = _validate_allocation(
        data, 100_000, 100_000, [_candidate()], max_position_pct=12.0,
    )
    assert buys[0]["shares"] == 120


def test_exact_current_typed_citation_is_allowed_but_not_called_proof():
    dna = "Own mission-critical businesses with long reinvestment runways."
    data = {"allocation_plan": [_buy()], "sells": []}
    buys, _ = _validate_allocation(
        data, 100_000, 100_000, [_candidate()], strategy_dna=dna,
        require_mandate_evidence=True,
    )
    assert len(buys) == 1
    validation = buys[0]["mandate_fit"]["validation"]
    assert validation["status"] == "CITED_NOT_PROVEN"
    assert validation["reason_codes"] == ["TRUSTED_REQUIREMENT_MISSING"]


def test_mandate_fit_rejects_quote_or_typed_citation_contradictions():
    dna = "Own mission-critical businesses with long reinvestment runways."

    bad = _buy(mandate_fit={
        "dna_quote": "a phrase the mandate never said",
        "citations": [{
            "field": "business_summary",
            "value": "A different company description.",
            "kind": "DERIVED_SCORE",
            "semantic": "GROWTH",
        }],
        "reasoning": "invented",
    })
    rejected, _ = _validate_allocation(
        {"allocation_plan": [bad], "sells": []}, 100_000, 100_000,
        [_candidate()], strategy_dna=dna, require_mandate_evidence=True,
    )
    assert rejected == []
    validation = bad["mandate_fit"]["validation"]
    assert validation["status"] == "REJECTED"
    assert "DNA_QUOTE_NOT_FOUND" in validation["reason_codes"]
    assert validation["citations"][0]["status"] == "REJECTED"


def test_legacy_evidence_fields_contract_fails_closed():
    legacy = _buy(mandate_fit={
        "dna_quote": "mission-critical businesses",
        "evidence_fields": ["business_summary"],
        "reasoning": "legacy shape",
    })
    buys, _ = _validate_allocation(
        {"allocation_plan": [legacy], "sells": []}, 100_000, 100_000,
        [_candidate()], strategy_dna="Own mission-critical businesses.",
        require_mandate_evidence=True,
    )
    assert buys == []
    assert legacy["mandate_fit"]["validation"]["reason_codes"] == [
        "SUBMISSION_MALFORMED"
    ]


def test_stale_typed_evidence_rejects_the_buy():
    candidate = _candidate()
    stale_at = datetime.now(timezone.utc) - timedelta(days=40)
    candidate["evidence_facts"][0].update({
        "as_of": stale_at.isoformat(), "age_days": 40.0, "status": "STALE",
    })
    buy = _buy()
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 100_000, 100_000,
        [candidate], strategy_dna="Own mission-critical businesses.",
        require_mandate_evidence=True,
    )
    assert buys == []
    assert "EVIDENCE_STALE" in buy["mandate_fit"]["validation"]["reason_codes"]


def test_unknown_only_citation_does_not_authorize_a_buy():
    candidate = _candidate()
    candidate["evidence_facts"] = [evidence_fact_to_dict(EvidenceFact(
        field="sector", value="Unknown", kind=EvidenceKind.RAW_VALUE,
        semantics=frozenset({EvidenceSemantic.SECTOR_CLASSIFICATION}),
        source="portfolio_sector_map", as_of=None, age_days=None,
        status=EvidenceStatus.UNKNOWN,
    ))]
    buy = _buy(mandate_fit={
        "dna_quote": "mission-critical businesses",
        "citations": [{"field": "sector", "value": "Unknown",
                       "kind": "RAW_VALUE", "semantic": "SECTOR_CLASSIFICATION"}],
        "reasoning": "Unknown cannot establish anything.",
    })
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 100_000, 100_000,
        [candidate], strategy_dna="Own mission-critical businesses.",
        require_mandate_evidence=True,
    )
    assert buys == []
    assert "CURRENT_PROVENANCED_CITATION_MISSING" in (
        buy["mandate_fit"]["validation"]["reason_codes"]
    )


def test_held_position_press_uses_prompt_visible_current_facts_without_bypass():
    state = SimpleNamespace(
        positions=pd.DataFrame([{
            "ticker": "AAA", "shares": 40, "unrealized_pnl_pct": 7.26,
            "market_value": 4_000.0,
        }]),
        total_equity=20_000.0,
    )
    held_facts = _held_position_evidence(
        state, evaluated_at=datetime.now(timezone.utc)
    )
    buy = _buy(shares=5, mandate_fit={
        "dna_quote": "let winners run",
        "citations": [{"field": "held_unrealized_pnl_pct", "value": 7.3,
                       "kind": "RAW_VALUE", "semantic": "MARKET_BEHAVIOR"}],
        "reasoning": "This is a current ledger fact, not proof of mandate fit.",
    })
    buys, _ = _validate_allocation(
        {"allocation_plan": [buy], "sells": []}, 20_000, 20_000, [],
        held_tickers={"AAA"}, held_shares_map={"AAA": 40},
        held_price_map={"AAA": 100.0}, strategy_dna="Cut losers; let winners run.",
        require_mandate_evidence=True, held_evidence_map=held_facts,
    )
    assert len(buys) == 1
    assert buys[0]["mandate_fit"]["validation"]["status"] == "CITED_NOT_PROVEN"


def test_candidate_fact_builder_normalizes_yfinance_debt_to_equity_once():
    score = SimpleNamespace(
        company_description="x" * 300,
        revenue_growth=None, earnings_growth_pct=None, gross_margins=None,
        roe=None, debt_to_equity=50.0, forward_pe=None, trailing_pe=None,
        composite_score=70.0, price_momentum_score=60.0,
        earnings_growth_score=50.0, quality_score=55.0,
        value_timing_score=65.0, volume_score=45.0, volatility_score=75.0,
    )
    now = datetime.now(timezone.utc)
    facts = _candidate_evidence_facts(
        score, info={"industry": "Industrial"}, as_of=now.isoformat(),
        age_days=0.0, built_at=now,
    )
    by_field = {fact["field"]: fact for fact in facts}
    assert by_field["debt_to_equity"]["value"] == 0.5
    assert by_field["debt_to_equity"]["kind"] == "RAW_VALUE"
    assert len(by_field["business_summary"]["value"]) == 140


def _bare_score():
    return SimpleNamespace(
        company_description="identity", revenue_growth=None,
        earnings_growth_pct=None, gross_margins=None, roe=None,
        debt_to_equity=None, forward_pe=None, trailing_pe=None,
        composite_score=70.0, price_momentum_score=60.0,
        earnings_growth_score=50.0, quality_score=55.0,
        value_timing_score=65.0, volume_score=45.0, volatility_score=75.0,
    )


def test_candidate_facts_carry_market_cap_in_millions():
    """2026-10-22: a sub-$300M mandate PM had to guess size from share price
    because market cap never reached its facts, and refused every name."""
    now = datetime.now(timezone.utc)
    facts = _candidate_evidence_facts(
        _bare_score(), info={"marketCap": 245_600_000}, as_of=now.isoformat(),
        age_days=0.0, built_at=now,
    )
    cap = {f["field"]: f for f in facts}["market_cap_m"]
    assert cap["value"] == 245.6
    assert cap["kind"] == "RAW_VALUE" and cap["status"] == "CURRENT"
    assert cap["source"] == "yfinance.info"


@pytest.mark.parametrize("raw", [None, 0, -5, "n/a", float("nan")])
def test_missing_or_invalid_market_cap_is_omitted_not_invented(raw):
    now = datetime.now(timezone.utc)
    facts = _candidate_evidence_facts(
        _bare_score(), info={"marketCap": raw}, as_of=now.isoformat(),
        age_days=0.0, built_at=now,
    )
    assert "market_cap_m" not in {f["field"] for f in facts}


def test_candidate_fact_builder_treats_bad_timestamp_as_unknown():
    """Malformed cache provenance must not crash analysis or become current."""
    score = SimpleNamespace(
        company_description="identity", revenue_growth=0.2,
        earnings_growth_pct=None, gross_margins=None, roe=None,
        debt_to_equity=None, forward_pe=None, trailing_pe=None,
        composite_score=70.0, price_momentum_score=60.0,
        earnings_growth_score=50.0, quality_score=55.0,
        value_timing_score=65.0, volume_score=45.0, volatility_score=75.0,
    )
    facts = _candidate_evidence_facts(
        score, info={"industry": "Software"}, as_of="not-a-timestamp",
        age_days=0.0, built_at=datetime.now(timezone.utc),
    )
    raw = [fact for fact in facts if fact["kind"] == "RAW_VALUE"]
    assert raw
    assert all(fact["status"] == "UNKNOWN" and fact["as_of"] is None
               for fact in raw)


def test_claim_set_persists_mandate_status_and_reason_codes():
    buy = _buy()
    buy["_proposal_id"] = "proposal-1"
    allocation = {"allocation_plan": [buy], "sells": []}
    valid, sells = _validate_allocation(
        allocation, 100_000, 100_000, [_candidate()],
        strategy_dna="Own mission-critical businesses.",
        require_mandate_evidence=True,
    )
    actions = _convert_to_reviewed_actions(valid, sells, MarketRegime.SIDEWAYS)
    claim = _build_claim_set(allocation, actions)[0]
    assert claim["mandate_evidence"]["status"] == "CITED_NOT_PROVEN"
    assert claim["mandate_evidence"]["reason_codes"] == [
        "TRUSTED_REQUIREMENT_MISSING"
    ]


def test_ai_allocator_does_not_fabricate_a_confidence_probability():
    reviewed = _convert_to_reviewed_actions(
        [{
            "ticker": "AAA", "shares": 10, "price": 100.0,
            "stop_loss": 90.0, "take_profit": 125.0,
            "reasoning": "test", "factor_scores": {},
            "composite_score": 75.0, "mandate_fit": _buy()["mandate_fit"],
        }],
        [], MarketRegime.SIDEWAYS,
    )
    assert reviewed[0].confidence is None
