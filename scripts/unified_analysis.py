#!/usr/bin/env python3
"""
Unified Analysis Engine - The single source of truth for trading decisions.

This module combines:
1. Quantitative scoring (momentum, volatility, volume, relative strength)
2. Stop loss/take profit trigger checking
3. AI review and reasoning
4. Safety rails enforcement

Output is a unified set of recommendations that can be executed.

Usage:
    from unified_analysis import run_unified_analysis, execute_approved_actions

    result = run_unified_analysis()
    # result contains proposed_buys, proposed_sells, all with AI review

    execute_approved_actions(result)
"""

import json
import logging
import math
import os
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from schema import Action, Reason
from stock_scorer import StockScorer
from market_regime import MarketRegime, get_position_size_multiplier
from opportunity_layer import OpportunityLayer
from composition_layer import CompositionLayer
from capital_preservation import get_preservation_status
from enhanced_structures import ProposedAction
from analytics import PortfolioAnalytics
from ai_review import (
    ReviewedAction, ReviewDecision,
    review_proposed_actions, format_review_summary
)
from post_mortem import PostMortemAnalyzer, save_post_mortem
from factor_learning import FactorLearner  # kept for Intelligence Panel read-only use
from bayesian_weights import update_weights_for_portfolio as _apply_weight_adjustments
from contextlib import contextmanager
from data_files import (
    get_daily_snapshots_file,
    get_positions_file,
    get_transactions_file,
)
from portfolio_state import (
    load_portfolio_state,
    load_watchlist,
    save_transactions_batch,
    update_position,
    remove_position,
    save_positions,
    fetch_prices_batch,
    fetch_extended_hours_prices,
    fetch_last_observed_prices,
)
from public_quotes import fetch_live_quotes, is_configured as public_api_configured

from logging_setup import get_logger as _get_diag_logger
_diag = _get_diag_logger(__name__)
from risk_layer import RiskLayer
from stock_discovery import prewarm_info_for_tickers
from execution_sequencer import ExecutionSequencer
from data_files import get_watchlist_file
from trade_analyzer import TradeAnalyzer
from ai_allocator import run_ai_allocation
from reentry_guard import get_reentry_context
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    evidence_fact_to_dict,
)


# ─── Shared Helpers ───────────────────────────────────────────────────────────

_RAW_EVIDENCE_FIELDS = (
    ("industry", EvidenceSemantic.INDUSTRY_CLASSIFICATION),
    ("business_summary", EvidenceSemantic.BUSINESS_IDENTITY),
    ("revenue_growth", EvidenceSemantic.GROWTH),
    ("earnings_growth", EvidenceSemantic.GROWTH),
    ("gross_margin", EvidenceSemantic.PROFITABILITY),
    ("roe", EvidenceSemantic.PROFITABILITY),
    ("debt_to_equity", EvidenceSemantic.BALANCE_SHEET),
    ("forward_pe", EvidenceSemantic.VALUATION),
    ("trailing_pe", EvidenceSemantic.VALUATION),
    # Size in $M, so a mandate like "under $300M" can be checked, not guessed.
    ("market_cap_m", EvidenceSemantic.VALUATION),
)


def _market_cap_m(info: dict):
    """yfinance marketCap in $ millions; None when missing or not positive."""
    try:
        cap = float((info or {}).get("marketCap"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(cap) or cap <= 0:
        return None
    return round(cap / 1_000_000, 1)


def _evidence_scalar(value):
    """Normalize numpy-ish values to exact JSON scalars; omit NaN/inf."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return number if math.isfinite(number) else None


def _candidate_evidence_facts(score, *, info: dict, as_of: str | None,
                              age_days: float | None,
                              built_at: datetime) -> list[dict]:
    """Build the one typed fact catalog that the prompt and validator share."""
    raw_values = {
        "industry": info.get("industry"),
        # One restrained value in every prompt mode; never ship a full company
        # description across an entire watchlist.
        "business_summary": (score.company_description or "")[:140] or None,
        "revenue_growth": score.revenue_growth,
        "earnings_growth": score.earnings_growth_pct,
        "gross_margin": score.gross_margins,
        "roe": score.roe,
        # yfinance debtToEquity is percentage-scaled (50 means a 0.5 ratio).
        "debt_to_equity": (score.debt_to_equity / 100.0
                           if isinstance(score.debt_to_equity, (int, float))
                           else score.debt_to_equity),
        "forward_pe": score.forward_pe,
        "trailing_pe": score.trailing_pe,
        "market_cap_m": _market_cap_m(info),
    }
    try:
        parsed_as_of = datetime.fromisoformat(as_of) if as_of else None
        if parsed_as_of is not None and parsed_as_of.tzinfo is None:
            parsed_as_of = None
    except (TypeError, ValueError):
        parsed_as_of = None
    if parsed_as_of is None or age_days is None:
        raw_status = EvidenceStatus.UNKNOWN
    else:
        import metadata_cache as _metadata_cache
        raw_status = (EvidenceStatus.CURRENT
                      if float(age_days) * 86400 < _metadata_cache.FUNDAMENTALS_TTL_SECONDS
                      else EvidenceStatus.STALE)

    facts: list[EvidenceFact] = []
    for field, semantic in _RAW_EVIDENCE_FIELDS:
        value = _evidence_scalar(raw_values[field])
        if value is None or value == "":
            continue
        facts.append(EvidenceFact(
            field=field, value=value, kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({semantic}), source="yfinance.info",
            as_of=parsed_as_of, age_days=age_days, status=raw_status,
        ))

    derived = {
        "composite_score": score.composite_score,
        "price_momentum": score.price_momentum_score,
        "earnings_growth_score": score.earnings_growth_score,
        "quality_score": score.quality_score,
        "value_timing": score.value_timing_score,
        "volume_score": score.volume_score,
        "volatility_score": score.volatility_score,
    }
    for field, value in derived.items():
        facts.append(EvidenceFact(
            field=field, value=_evidence_scalar(value),
            kind=EvidenceKind.DERIVED_SCORE,
            semantics=frozenset({EvidenceSemantic.DERIVED_RANKING}),
            source="stock_scorer", as_of=built_at, age_days=0.0,
            status=EvidenceStatus.CURRENT,
        ))
    return [evidence_fact_to_dict(fact) for fact in facts]


def _upsert_sector_evidence(candidate: dict, sector: str | None) -> None:
    """Make the typed sector fact exactly match the sector shown in the prompt."""
    facts = [fact for fact in (candidate.get("evidence_facts") or [])
             if fact.get("field") != "sector"]
    value = str(sector or "Unknown")
    facts.append(evidence_fact_to_dict(EvidenceFact(
        field="sector", value=value, kind=EvidenceKind.RAW_VALUE,
        semantics=frozenset({EvidenceSemantic.SECTOR_CLASSIFICATION}),
        source="portfolio_sector_map", as_of=None, age_days=None,
        status=EvidenceStatus.UNKNOWN,
    )))
    candidate["evidence_facts"] = facts

def _build_sector_map(state) -> dict:
    """Build a ticker→sector dict from positions CSV then watchlist.

    Real-sector wins over blank/Unknown regardless of source. Previously,
    positions.csv always won — meaning a position stamped with `""` or
    `"Unknown"` at buy time could never be healed even if a later scan
    populated the watchlist with the correct sector. Now the watchlist
    fills in any gap left by the positions file.
    """
    _BLANK = {"", "nan", "None", "Unknown"}

    def _is_real(s: str) -> bool:
        return bool(s) and s.strip() not in _BLANK

    sector_map: dict = {}
    if not state.positions.empty and "sector" in state.positions.columns:
        for _, pos in state.positions.iterrows():
            s = str(pos.get("sector", "")).strip()
            if _is_real(s):
                sector_map[pos["ticker"]] = s
    try:
        watchlist_file = get_watchlist_file(state.portfolio_id)
        if watchlist_file.exists():
            with open(watchlist_file) as f:
                for line in f:
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    t = entry.get("ticker")
                    s = str(entry.get("sector") or "").strip()
                    # Fill in any ticker we don't yet have a real sector for
                    if _is_real(s) and t and not _is_real(sector_map.get(t, "")):
                        sector_map[t] = s
    except Exception as e:
        _diag.warning("failed to build sector map from watchlist: %s", e)
    return sector_map


def _store_scoring_bars(tickers: list) -> dict:
    """Current 3mo bars from the local store for Analyze's candidate scoring.

    StockScorer stays store-unaware (risk_layer shares it for live sell
    signals), so Analyze hands it frames the way the scan does, under the
    scan's rules (market_store.current_frames). A candidate without a current
    store frame is fetched by the scorer exactly as before; any store problem
    falls back to fetching everything. 2026-10-23: MAX spent 462 s fetching
    500 candidates one by one while 461 were current in the store.
    """
    if not tickers:
        return {}
    try:
        from market_store import current_frames, period_to_sessions
        sessions = period_to_sessions("3mo")
        got = current_frames(tickers, lookback_sessions=sessions)
    except Exception as e:
        print(f"  Store bars skipped, scoring from network ({e})")
        return {}
    if got is None:
        return {}
    frames = {t: frame.tail(sessions) for t, frame in got["frames"].items()}
    print(f"  Store bars: {len(frames)}/{len(tickers)} candidates from the local store "
          f"({len(tickers) - len(frames)} fetched from network)")
    return frames


_DECISION_PRINT_BATCH = 50


def _refresh_ai_candidate_prices(scored_candidates: list) -> list:
    """Put a session-appropriate decision price in every AI candidate.

    Scan scores can remain useful for hours, but the price used to size a
    proposed trade cannot. During regular and pre-market sessions, candidates
    without a trustworthy current quote are removed rather than shown with an
    old price.
    After-hours, closed, and weekend analyses decide on the latest observed
    one-minute print, the same price off-session execution fills at, so the
    decision-drift guard only fires on a real move between analyze and
    commit. A candidate with no print keeps the last regular bar from scoring,
    labeled honestly: sparse extended-hours trading must not erase the PM's
    buy board.
    """
    if not scored_candidates:
        return scored_candidates

    from data_freshness import market_status

    status = market_status()
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    tickers = [str(c.get("ticker") or "").upper() for c in scored_candidates]

    if status in {"AFTER_HOURS", "CLOSED", "WEEKEND"}:
        # 2026-10-22 JAKK: deciding at the $29.05 regular close while the
        # commit priced the $30.30 after-hours print made the drift guard drop
        # a trade whose price never moved between analyze and commit.
        # Parallel batches of 50, like the scan's prewarm. One 497-ticker
        # request (2026-10-24) hit the 20 s download bound: no candidate got a
        # print, and the stuck transport suppressed the macro downloads after
        # it. An empty batch is a throttle or a stuck transport, so stop rather
        # than amplify it; the rest keep their last regular bar.
        observed, observed_at = {}, {}
        for start in range(0, len(tickers), _DECISION_PRINT_BATCH):
            batch = tickers[start:start + _DECISION_PRINT_BATCH]
            try:
                got, _, got_at = fetch_last_observed_prices(batch, threads=True)
            except Exception as exc:
                _diag.warning(
                    "decision-price refresh (%s): observed-print fetch failed; "
                    "keeping last regular bars: %s", status, exc,
                )
                break
            if not got:
                _diag.warning(
                    "decision-price refresh (%s): batch %d returned no prints; "
                    "stopping, %d candidate(s) keep their last regular bar",
                    status, start // _DECISION_PRINT_BATCH + 1, len(tickers) - start,
                )
                break
            observed.update(got)
            observed_at.update(got_at)
        repriced = 0
        for candidate in scored_candidates:
            ticker = str(candidate.get("ticker") or "").upper()
            price = observed.get(ticker)
            if price and price > 0:
                candidate["scan_price"] = candidate.get("current_price")
                candidate["current_price"] = round(float(price), 4)
                candidate["decision_price_source"] = "yfinance_last_observed_1m"
                candidate["decision_price_as_of"] = observed_at.get(ticker)
                repriced += 1
            else:
                candidate["decision_price_source"] = "last_regular_bar"
                candidate["decision_price_as_of"] = None
            candidate["decision_price_fresh"] = False
        print(
            f"  Decision-price refresh ({status}): {repriced}/"
            f"{len(scored_candidates)} candidates at their last observed print, "
            f"the rest at their last regular bar"
        )
        return scored_candidates

    trusted: dict[str, float] = {}
    source: dict[str, str] = {}
    quote_at: dict[str, str] = {}

    if status in {"PRE_MARKET", "AFTER_HOURS"}:
        trusted, _, quote_at = fetch_extended_hours_prices(
            tickers, session_status=status,
        )
        source = {ticker: "yfinance_extended_1m" for ticker in trusted}
    else:
        # The Yahoo batch and the Public.com cross-check are independent
        # network calls; run them together rather than one after the other.
        from concurrent.futures import ThreadPoolExecutor
        pub_prices: dict[str, float] = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            yf_future = pool.submit(fetch_prices_batch, tickers)
            pub_future = (
                pool.submit(fetch_live_quotes, tickers) if public_api_configured() else None
            )
            yf_prices, _, _, _ = yf_future.result()
            if pub_future is not None:
                pub_prices, _ = pub_future.result()
        for ticker in tickers:
            yf_price = yf_prices.get(ticker)
            pub_price = pub_prices.get(ticker)
            if yf_price and yf_price > 0:
                if pub_price and pub_price > 0:
                    disagreement = abs(pub_price - yf_price) / yf_price
                    if disagreement <= 0.02:
                        trusted[ticker] = pub_price
                        source[ticker] = "public.com+yfinance"
                    else:
                        trusted[ticker] = yf_price
                        source[ticker] = "yfinance_crosscheck_won"
                else:
                    trusted[ticker] = yf_price
                    source[ticker] = "yfinance"
                quote_at[ticker] = now_iso

    refreshed = []
    for candidate in scored_candidates:
        ticker = str(candidate.get("ticker") or "").upper()
        price = trusted.get(ticker)
        if not price or price <= 0:
            continue
        candidate["scan_price"] = candidate.get("current_price")
        candidate["current_price"] = round(float(price), 4)
        candidate["decision_price_source"] = source.get(ticker, "current_quote")
        candidate["decision_price_as_of"] = quote_at.get(ticker, now_iso)
        candidate["decision_price_fresh"] = True
        refreshed.append(candidate)

    print(
        f"  Decision-price refresh ({status}): {len(refreshed)}/"
        f"{len(scored_candidates)} candidates have trusted current quotes"
    )
    return refreshed


# ─── AI-Driven Analysis Helper ────────────────────────────────────────────────

def _run_ai_driven_analysis(
    state,
    regime,
    stale_positions: dict,
    layer1_sell_actions: list,
    mode: str = "full",
    trace=None,
    effective_stops: dict | None = None,
) -> dict:
    """
    AI-driven path: Layer 1 mechanicals + Claude as full portfolio manager.

    Replaces Layers 2-4 and AI review. Returns result dict in the same shape
    as the mechanical path so execute_approved_actions() works unchanged.

    Adds steps to the decision trace if one is provided (no-op if None).
    """
    import time as _time
    from datetime import datetime as _dt
    config = state.config
    strategy_dna = config.get("strategy_dna") or config.get("strategy", {}).get("strategy_dna", "")

    rg_config = config.get("enhanced_trading", {}).get("reentry_guard", {})
    rg_enabled = bool(rg_config.get("enabled", True))
    rg_lookback = int(rg_config.get("lookback_days", 30))
    rg_threshold = float(rg_config.get("meaningful_change_threshold_pts", 10))
    tx_file = get_transactions_file(state.portfolio_id)

    _ws_start = _time.time()
    _ws_started_at = _dt.now().isoformat()
    _gate_note = ""
    _board_input_tickers: list[str] = []
    _full_scored_candidates: list[dict] = []
    _gate_outcomes: list[dict] = []
    _gate_survivors: list[dict] = []
    if mode == "sells_only":
        # Skip the watchlist scoring entirely — no buys will be emitted.
        scored_candidates = []
        info_cache = {}
    else:
        # Load watchlist and filter already-held tickers
        try:
            from watchlist_manager import WatchlistManager
            wm = WatchlistManager(portfolio_id=state.portfolio_id)
            wl_entries = wm._load_watchlist()
            wl_tickers = [e.ticker for e in wl_entries if e.status == "ACTIVE"]
        except Exception as e:
            print(f"  [AI-Driven] Watchlist load failed: {e}")
            wl_tickers = []

        current_tickers = set(state.positions["ticker"].tolist()) if not state.positions.empty else set()
        candidates = [t for t in wl_tickers if t not in current_tickers]
        _board_input_tickers = list(candidates)

        # Pre-warm info cache for fundamentals
        info_cache = {}
        _fundamentals_as_of: dict[str, str | None] = {}
        _fundamentals_age_days: dict[str, float | None] = {}
        if candidates:
            try:
                _prewarm_at = datetime.now().astimezone()
                info_cache = prewarm_info_for_tickers(candidates,
                                                      config=state.config)
                # Network-mode records were fetched in this call. Local-only
                # mode preserves the cache record's true timestamp instead of
                # presenting an older quarterly snapshot as "current".
                import metadata_cache as _mc
                if _mc.hydrate_all_enabled(state.config):
                    _cache = _mc.load_info_cache()
                    for _ticker in candidates:
                        _ts = _mc.record_ts(_cache.get(_ticker))
                        if _ts >= 0:
                            _dt = datetime.fromtimestamp(_ts).astimezone()
                            _fundamentals_as_of[_ticker] = _dt.isoformat(timespec="seconds")
                            _fundamentals_age_days[_ticker] = round(
                                max(0.0, (_prewarm_at.timestamp() - _ts) / 86400), 2)
                        else:
                            _fundamentals_as_of[_ticker] = None
                            _fundamentals_age_days[_ticker] = None
                else:
                    for _ticker, _info in info_cache.items():
                        if _info:
                            _fundamentals_as_of[_ticker] = _prewarm_at.isoformat(timespec="seconds")
                            _fundamentals_age_days[_ticker] = 0.0
            except Exception as e:
                print(f"  [AI-Driven] Info pre-warm failed (non-fatal): {e}")

        # Score candidates (quant data as advisory input for Claude)
        scored_candidates = []
        if candidates:
            print(f"  Scoring {len(candidates)} watchlist candidate(s) for AI input...")
            _scored_at = datetime.now().astimezone()
            scorer = StockScorer(config=state.config)
            scored_results = scorer.score_watchlist(
                candidates, info_cache=info_cache, bars=_store_scoring_bars(candidates),
            )
            for s in scored_results:
                if s:
                    current_scores = {
                        "price_momentum": s.price_momentum_score,
                        "earnings_growth": s.earnings_growth_score,
                        "quality": s.quality_score,
                        "value_timing": s.value_timing_score,
                        "volume": s.volume_score,
                        "volatility": s.volatility_score,
                    }
                    candidate = {
                        "ticker": s.ticker,
                        "composite_score": s.composite_score,
                        "current_price": s.current_price,
                        "factor_scores": current_scores,
                        "data_completeness": s.data_completeness,
                        "fundamentals_as_of": _fundamentals_as_of.get(s.ticker),
                        "fundamentals_age_days": _fundamentals_age_days.get(s.ticker),
                        "evidence": {
                            "sector": (info_cache.get(s.ticker) or {}).get("sector"),
                            "industry": (info_cache.get(s.ticker) or {}).get("industry"),
                            "business_summary": s.company_description or None,
                            "revenue_growth": s.revenue_growth,
                            "earnings_growth": s.earnings_growth_pct,
                            "gross_margin": s.gross_margins,
                            "roe": s.roe,
                            "debt_to_equity": s.debt_to_equity,
                            "forward_pe": s.forward_pe,
                            "trailing_pe": s.trailing_pe,
                            "market_cap_m": _market_cap_m(info_cache.get(s.ticker) or {}),
                            "composite_score": s.composite_score,
                            "price_momentum": s.price_momentum_score,
                            "value_timing": s.value_timing_score,
                            "volume_score": s.volume_score,
                            "volatility_score": s.volatility_score,
                        },
                        "evidence_facts": _candidate_evidence_facts(
                            s,
                            info=(info_cache.get(s.ticker) or {}),
                            as_of=_fundamentals_as_of.get(s.ticker),
                            age_days=_fundamentals_age_days.get(s.ticker),
                            built_at=_scored_at,
                        ),
                        "reentry_context": None,
                    }
                    if rg_enabled:
                        try:
                            candidate["reentry_context"] = get_reentry_context(
                                ticker=s.ticker,
                                transactions_path=tx_file,
                                current_scores=current_scores,
                                lookback_days=rg_lookback,
                                meaningful_change_threshold_pts=rg_threshold,
                            )
                        except Exception as e:
                            logging.warning("reentry_guard: AI path failed for %s: %s", s.ticker, e)
                    scored_candidates.append(candidate)
            scored_candidates.sort(key=lambda x: x["composite_score"], reverse=True)
            print(f"  Scored {len(scored_candidates)} candidate(s) for AI review")

            # Attribution starts before any gate. Keep the entire scorer output,
            # while `_board_input_tickers` above also preserves names the scorer
            # could not return so they remain explicit SCORING_MISSING members.
            _full_scored_candidates = list(scored_candidates)

            # DNA-aware gates (config `candidate_gates`, fail-open): cut
            # board chaff that can never fit this desk's mandate before it
            # eats 40% of the prompt. The note reaches the PM via the
            # candidates block header — the board is never silently filtered.
            try:
                from candidate_gates import evaluate_candidate_gates
                # A floor on a factor that has stopped predicting is a bet
                # against the desk. Let the gates see the measured verdicts;
                # a missing report leaves every gate armed (fail-open to ARMED).
                # Efficacy is learned from the desk's own graded trades, so the
                # desk Memory switch withholds it too: gates apply as configured.
                _eff = None
                if config.get("memory_enabled", True):
                    try:
                        from factor_efficacy import load_efficacy
                        _eff = load_efficacy(state.portfolio_id)
                    except Exception as e:
                        logging.warning("factor_efficacy load failed (gates stay armed): %s", e)
                scored_candidates, _gate_note, _gate_outcomes = evaluate_candidate_gates(
                    scored_candidates, config, efficacy=_eff
                )
                if _gate_note:
                    print(f"  {_gate_note}")
            except Exception as e:
                logging.warning("candidate_gates failed (fail-open, full board): %s", e)
                scored_candidates = list(_full_scored_candidates)
                _gate_outcomes = [
                    {
                        "ticker": str(candidate.get("ticker") or "").upper(),
                        "passed": True,
                        "reason_codes": ["GATE_EVALUATION_ERROR_FAIL_OPEN"],
                    }
                    for candidate in scored_candidates
                ]

            _gate_survivors = list(scored_candidates)
            if trace is not None:
                try:
                    from evaluation_runtime import record_board_and_gates
                    record_board_and_gates(
                        portfolio_id=state.portfolio_id,
                        trace_id=trace.trace_id,
                        occurred_at=_ws_started_at,
                        input_tickers=_board_input_tickers,
                        scored_candidates=_full_scored_candidates,
                        gate_outcomes=_gate_outcomes,
                        survivors=_gate_survivors,
                    )
                except Exception as _evaluation_exc:
                    logging.exception(
                        "EVALUATION TELEMETRY FAILURE while recording board/gates; "
                        "analysis continues: %s", _evaluation_exc,
                    )

            # Refresh the price the PM actually decides on. During an active
            # session an unpriced name is not eligible for a BUY.
            scored_candidates = _refresh_ai_candidate_prices(scored_candidates)

    if trace is not None and not _board_input_tickers:
        try:
            from evaluation_runtime import record_board_and_gates
            record_board_and_gates(
                portfolio_id=state.portfolio_id,
                trace_id=trace.trace_id,
                occurred_at=_ws_started_at,
                input_tickers=[],
                scored_candidates=[],
                gate_outcomes=[],
                survivors=[],
            )
        except Exception as _evaluation_exc:
            logging.exception(
                "EVALUATION TELEMETRY FAILURE while recording empty board; "
                "analysis continues: %s", _evaluation_exc,
            )

    if trace is not None:
        from decision_trace import WatchlistScoringStep as _WSStep
        # Light per-candidate payload; full factor scores already captured
        # downstream in the prompt + Claude's response.
        # min_score_threshold may be a flat float (e.g. max's 35.0) OR a
        # regime-conditional dict (e.g. gov-infra's {BULL:40, SIDEWAYS:50, BEAR:60}).
        # Resolve to a float using the active regime so the trace records what
        # was actually applied this cycle.
        _raw_threshold = config.get("scoring", {}).get("min_score_threshold", 35.0)
        if isinstance(_raw_threshold, dict):
            threshold = float(_raw_threshold.get(regime.value, 35.0) or 35.0)
        else:
            threshold = float(_raw_threshold)
        cand_summary = [
            {"ticker": c["ticker"], "score": c.get("composite_score", 0.0),
             "data_completeness": c.get("data_completeness")}
            for c in scored_candidates
        ]
        trace.add_step(_WSStep(
            step_name="watchlist_scoring",
            started_at=_ws_started_at,
            duration_ms=int((_time.time() - _ws_start) * 1000),
            total_scored=len(scored_candidates),
            threshold_applied=threshold,
            top_n_selected=len(scored_candidates),
            threshold_enforced=False,  # audit 5.3: advisory on the ai_driven path
            candidates=cand_summary,
        ))

    try:
        from analysis_progress import emit_stage as _emit
        _top = sorted(scored_candidates, key=lambda c: c.get("composite_score", 0), reverse=True)[:3]
        # Full cast for the Observatory sky: every candidate the PM will see,
        # with its real composite score and sector (when known).
        try:
            _smap = _build_sector_map(state)
        except Exception:
            _smap = {}
        _emit("scored",
              candidates=len(scored_candidates),
              top=[{"ticker": c.get("ticker"), "score": round(float(c.get("composite_score", 0)), 1)}
                   for c in _top],
              cast=[{"t": c.get("ticker"),
                     "s": round(float(c.get("composite_score", 0)), 1),
                     "sec": _smap.get(c.get("ticker"), "")}
                    for c in scored_candidates][:300])
    except Exception:
        pass

    # ─── Gather rich context for AI prompt ─────────────────────────────────────
    prompt_extras: dict = {
        "trade_stats": None,
        "portfolio_metrics": None,
        "days_since_last_buy": None,
        "factor_summary": None,
        "candidate_gate_note": _gate_note or None,
    }
    _portfolio_id = state.portfolio_id

    try:
        trade_stats = TradeAnalyzer(portfolio_id=_portfolio_id).calculate_trade_stats()
        prompt_extras["trade_stats"] = trade_stats
    except Exception as e:
        print(f"  [AI-Driven] TradeAnalyzer failed (non-fatal): {e}")

    try:
        prompt_extras["portfolio_metrics"] = PortfolioAnalytics(portfolio_id=_portfolio_id).calculate_all_metrics()
    except Exception as e:
        print(f"  [AI-Driven] PortfolioAnalytics failed (non-fatal): {e}")

    try:
        import pandas as _pd
        if not state.transactions.empty:
            buys = state.transactions[state.transactions["action"] == "BUY"]
            if not buys.empty:
                last_buy_date = _pd.to_datetime(buys["date"], format="mixed").max().date()
                prompt_extras["days_since_last_buy"] = (date.today() - last_buy_date).days
    except Exception as e:
        print(f"  [AI-Driven] Cash idle time failed (non-fatal): {e}")

    try:
        summary = FactorLearner(portfolio_id=_portfolio_id).get_factor_summary()
        if summary.get("status") == "ok":
            prompt_extras["factor_summary"] = summary
    except Exception as e:
        print(f"  [AI-Driven] FactorLearner failed (non-fatal): {e}")

    # DATA FRESHNESS (P1 manual-first): analyze can run at any hour on
    # any-age data — tell Claude exactly how old its inputs are.
    try:
        from data_freshness import build_freshness_context
        prompt_extras["data_freshness"] = build_freshness_context(_portfolio_id)
    except Exception as e:
        print(f"  [AI-Driven] Freshness context failed (non-fatal): {e}")

    # Build sector map from positions + watchlist
    sector_map = _build_sector_map(state)
    for _candidate in scored_candidates:
        _ticker = str(_candidate.get("ticker") or "")
        _upsert_sector_evidence(
            _candidate,
            sector_map.get(_ticker, _candidate.get("sector", "Unknown")),
        )

    # Run AI allocation
    print("\n  🤖 AI-DRIVEN MODE — Claude is the portfolio manager")
    effective_layer1_sells = [] if mode == "buys_only" else layer1_sell_actions
    try:
        from analysis_progress import emit_stage as _emit
        _emit("stops_checked",
              flagged=len(effective_layer1_sells),
              tickers=[a.ticker for a in effective_layer1_sells][:6])
    except Exception:
        pass
    _alloc = run_ai_allocation(
        state=state,
        layer1_sells=effective_layer1_sells,
        scored_candidates=scored_candidates,
        sector_map=sector_map,
        regime=regime,
        strategy_dna=strategy_dna,
        info_cache=info_cache,
        regime_analysis=state.regime_analysis,
        prompt_extras=prompt_extras,
        mode=mode,
        trace=trace,
        effective_stops=effective_stops,
    )
    # Explicit hand-off (contract 2). Was a module global, which is unsafe when
    # the fleet analyzes several desks in one process.
    reviewed_actions = _alloc.actions
    ai_mode = _alloc.ai_mode
    _journal_draft = _alloc.journal_draft
    _claim_set = _alloc.claim_set

    # Split by decision (all will be APPROVE in AI-driven mode)
    approved = [r for r in reviewed_actions if r.decision == ReviewDecision.APPROVE]
    proposed_actions = [r.original for r in reviewed_actions]

    # Portfolio context (required by execute_approved_actions for sector tagging)
    portfolio_context = {
        "total_equity": state.total_equity,
        "cash": state.cash,
        "num_positions": state.num_positions,
        "regime": regime.value,
        "win_rate": 0.5,
        "positions": [
            {
                "ticker": pos["ticker"],
                "sector": sector_map.get(pos["ticker"], "Unknown"),
                "shares": pos["shares"],
                "pnl_pct": pos.get("unrealized_pnl_pct", 0),
                "weight": (pos["market_value"] / state.total_equity * 100) if state.total_equity > 0 else 0,
            }
            for _, pos in state.positions.iterrows()
        ] if not state.positions.empty else [],
        "sector_map": sector_map,
        "stale_positions_note": "",
    }

    if mode == "buys_only":
        reviewed_actions = [r for r in reviewed_actions if r.original.action_type == "BUY"]
        approved = [r for r in approved if r.original.action_type == "BUY"]
        proposed_actions = [a for a in proposed_actions if a.action_type == "BUY"]
    elif mode == "sells_only":
        reviewed_actions = [r for r in reviewed_actions if r.original.action_type == "SELL"]
        approved = [r for r in approved if r.original.action_type == "SELL"]
        proposed_actions = [a for a in proposed_actions if a.action_type == "SELL"]

    result = {
        "proposed_actions": proposed_actions,
        "reviewed_actions": reviewed_actions,
        "approved": approved,
        "modified": [],
        "vetoed": [],
        "summary": {
            "total_proposed": len(proposed_actions),
            "approved": len(approved),
            "modified": 0,
            "vetoed": 0,
            "can_execute": len(approved) > 0,
        },
        "portfolio_context": portfolio_context,
        "regime": regime.value,
        "timestamp": datetime.now().isoformat(),
        "stale_positions": stale_positions,
        "ai_mode": ai_mode,
        "mode": mode,
    }

    # The pre-trade thesis rides the pending slot across the analyze -> execute
    # process boundary. It is UNVERIFIED INTENT until reconciled; nothing here
    # touches journal.md. Mode filtering above may drop actions from `approved`,
    # but the claim set stays whole — reconciliation must still be able to say
    # "you proposed this and it did not execute".
    if state.config.get("journal_enabled", True) and (_journal_draft or _claim_set):
        result["pending_journal"] = {
            "portfolio_id": state.portfolio_id,
            "draft": _journal_draft,
            "contract": getattr(_alloc, "journal_contract", None),
            "claim_set": _claim_set,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "committed": False,
        }

    if trace is not None:
        from decision_trace import ResultAssembleStep as _RAStep, save_trace as _save_trace
        trace.add_step(_RAStep(
            step_name="result_assemble",
            started_at=_dt.now().isoformat(),
            duration_ms=0,
            mode_filter=mode,
            approved_count=len(approved),
            modified_count=0,
            vetoed_count=0,
            micro_position_dropped=[],
        ))
        trace.final_summary = result["summary"]
        try:
            _save_trace(trace)
            result["trace_id"] = trace.trace_id
        except Exception as _trace_err:
            print(f"  [Trace] Failed to save decision trace (non-fatal): {_trace_err}")

    # A cycle with no executable proposal is normally resolved at analyze time;
    # there is no human/execute step to wait for. Incubating desks are the one
    # exception: analysis_service owns their INCUBATING_RESEARCH finalization
    # after it has durably written the slot and reconciled the journal. Closing
    # one here as HOLD/VALIDATION_REJECTED would reuse the stable close ID for a
    # different disposition moments later.
    try:
        from portfolio_registry import get_portfolio_status
        _incubating_evaluation_cycle = (
            get_portfolio_status(state.portfolio_id) == "incubating"
        )
    except Exception:
        # Lifecycle validation happens before the canonical service path calls
        # us. A direct/legacy caller that cannot resolve status keeps the prior
        # close-at-analysis behavior rather than leaving an ordinary cycle open.
        _incubating_evaluation_cycle = False
    if trace is not None and not approved and not _incubating_evaluation_cycle:
        try:
            from evaluation_runtime import record_cycle_closed
            _fallback_without_actions = (
                _alloc.ai_mode == "mechanical_fallback" and not _claim_set
            )
            record_cycle_closed(
                portfolio_id=state.portfolio_id,
                trace_id=trace.trace_id,
                occurred_at=str(result["timestamp"]),
                disposition=(
                    "SYSTEM_FALLBACK_NO_ACTIONS" if _fallback_without_actions else
                    "VALIDATION_REJECTED" if _claim_set else
                    "INTENTIONAL_HOLD"
                ),
                decision_origin=(
                    "system_fallback"
                    if _alloc.ai_mode == "mechanical_fallback"
                    else "ai_model"
                ),
            )
        except Exception as _evaluation_exc:
            logging.exception(
                "EVALUATION TELEMETRY FAILURE while closing resolved cycle; "
                "analysis result remains valid: %s", _evaluation_exc,
            )

    return result


# ─── Unified Analysis ─────────────────────────────────────────────────────────

def _run_enhanced_layers_step2(
    state,
    layer1_output: dict,
    regime,
    preservation_active: bool,
    config: dict,
    portfolio_id: str | None,
    proposed_actions: list,
    info_cache: dict,
    mode: str = "full",
) -> tuple[list, dict]:
    """
    Step 2 (enhanced path): Layer 2 Opportunity Management + Layer 3 Composition.

    Pre-warms info + social signals from the watchlist, runs OpportunityLayer to
    score candidates and propose buys, then CompositionLayer to filter for sector
    overlap and add rebalancing/rotation sells. Returns the updated
    `proposed_actions` list (BUYs are replaced with the Layer 3 filtered set;
    SELLs from rebalance/rotation are appended) and the info_cache.

    Capital preservation mode (Bug #8): rotation BUYs are blocked when
    preservation_active is True so we don't open new high-risk legs while in
    drawdown protection — but the rotation SELL side still executes.
    """
    # sells_only: skip Layers 2/3 entirely; Layer 1 sells in proposed_actions are
    # sufficient and the assemble step will filter anything else.
    if mode == "sells_only":
        return proposed_actions, info_cache

    print("\nRunning Layer 2: Opportunity Management...")
    layer2 = OpportunityLayer(config)

    social_signals: dict = {}
    try:
        from watchlist_manager import WatchlistManager
        _wm = WatchlistManager(portfolio_id=portfolio_id)
        _wl_entries = _wm._load_watchlist()
        _wl_tickers = [e.ticker for e in _wl_entries if e.status == "ACTIVE"]
        if _wl_tickers:
            try:
                # Dead on the live path (all desks are ai_driven and return at
                # the _run_ai_driven_analysis early return), but kept in step
                # with the live call site so the two can't drift.
                info_cache = prewarm_info_for_tickers(_wl_tickers, config=config)
            except Exception as e:
                _diag.warning("Info pre-warm failed (non-fatal): %s", e)
            if not os.environ.get("DISABLE_SOCIAL"):
                try:
                    from social_sentiment import SocialSentimentProvider
                    provider = SocialSentimentProvider(portfolio_id=portfolio_id)
                    social_signals = provider.get_signals(_wl_tickers)
                except Exception as e:
                    _diag.warning("Social sentiment fetch failed (non-fatal): %s", e)
    except Exception as e:
        _diag.warning("Watchlist pre-warm failed (non-fatal): %s", e)

    layer2_output = layer2.process(state, layer1_output, social_signals=social_signals, info_cache=info_cache)

    stop_loss_pct = config.get("default_stop_loss_pct", 8.0)
    take_profit_pct = config.get("default_take_profit_pct", 20.0)

    for buy_proposal in layer2_output["buy_proposals"]:
        conviction = buy_proposal.conviction_score
        proposed_actions.append(ProposedAction(
            action_type="BUY",
            ticker=buy_proposal.ticker,
            shares=buy_proposal.shares,
            price=buy_proposal.price,
            stop_loss=buy_proposal.price * (1 - stop_loss_pct / 100),
            take_profit=buy_proposal.price * (1 + take_profit_pct / 100),
            quant_score=conviction.composite_score,
            factor_scores=conviction.factors,
            regime=regime.value,
            reason=buy_proposal.rationale,
            reentry_context=buy_proposal.reentry_context,
        ))
        patterns_str = ", ".join([p.pattern_type.value for p in conviction.patterns_detected]) if conviction.patterns_detected else "none"
        print(f"  💡 {buy_proposal.ticker}: Conviction {conviction.final_conviction:.1f} ({conviction.conviction_level.value}), {buy_proposal.shares} shares @ ${buy_proposal.price:.2f} = ${buy_proposal.total_value:.2f} ({buy_proposal.position_size_pct:.1f}% of portfolio) - patterns: {patterns_str}")

    if mode == "buys_only":
        # Drop rotation pairs — rotation buys assume cash from rotation sells,
        # which we're not executing. Pure buy_proposals only.
        layer2_output["rotation_sells"] = []
        layer2_output["rotation_buys"] = []

    if layer2_output.get("rotation_sells"):
        print(f"\n  🔄 Portfolio Rotation: {len(layer2_output['rotation_sells'])} swap(s) proposed")
        for sell, buy in zip(layer2_output["rotation_sells"], layer2_output["rotation_buys"]):
            print(f"     SELL {sell.ticker} → BUY {buy.ticker} ({sell.reason})")

    rotation_buy_tickers = {b.ticker for b in layer2_output.get("rotation_buys", [])}
    all_buys = layer2_output["buy_proposals"] + layer2_output.get("rotation_buys", [])
    layer2_for_l3 = {**layer2_output, "buy_proposals": all_buys}

    l3_sector_map = _build_sector_map(state)
    print("\nRunning Layer 3: Portfolio Composition...")
    layer3 = CompositionLayer(config)
    layer3_output = layer3.process(state, layer1_output, layer2_for_l3, sector_map=l3_sector_map)

    # Replace BUYs with Layer-3-filtered set
    proposed_actions = [a for a in proposed_actions if a.action_type != "BUY"]
    for buy_proposal in layer3_output["filtered_buys"]:
        is_rotation_buy = buy_proposal.ticker in rotation_buy_tickers
        if preservation_active and is_rotation_buy:
            print(f"  🛡️  Blocked rotation BUY {buy_proposal.ticker}: capital preservation mode active (rotation SELL side still executes)")
            continue
        conviction = buy_proposal.conviction_score
        proposed_actions.append(ProposedAction(
            action_type="BUY",
            ticker=buy_proposal.ticker,
            shares=buy_proposal.shares,
            price=buy_proposal.price,
            stop_loss=buy_proposal.price * (1 - stop_loss_pct / 100),
            take_profit=buy_proposal.price * (1 + take_profit_pct / 100),
            quant_score=conviction.composite_score,
            factor_scores=conviction.factors,
            regime=regime.value,
            reason=buy_proposal.rationale,
            reentry_context=buy_proposal.reentry_context,
        ))

    for rebalance_sell in layer3_output["rebalance_sells"]:
        proposed_actions.append(ProposedAction(
            action_type="SELL",
            ticker=rebalance_sell.ticker,
            shares=rebalance_sell.shares,
            price=rebalance_sell.current_price,
            reason=rebalance_sell.reason,
            stop_loss=0.0,
            take_profit=0.0,
            quant_score=0,
            factor_scores={},
            regime=regime.value,
        ))

    for sell_proposal in layer2_output.get("rotation_sells", []):
        proposed_actions.append(ProposedAction(
            action_type="SELL",
            ticker=sell_proposal.ticker,
            shares=sell_proposal.shares,
            price=sell_proposal.current_price,
            stop_loss=sell_proposal.stop_loss,
            take_profit=sell_proposal.take_profit,
            quant_score=0,
            factor_scores={},
            regime=regime.value,
            reason=sell_proposal.reason,
            source_proposal=sell_proposal,
        ))

    for warning in layer3_output["warnings"]:
        print(f"  ⚠️  {warning}")
    for blocked in layer3_output["blocked_buys"]:
        violation = next((v for v in layer3_output["violations"] if v.ticker == blocked.ticker), None)
        if violation:
            print(f"  🚫 Blocked {blocked.ticker}: {violation.description}")

    num_buys = len([a for a in proposed_actions if a.action_type == "BUY"])
    print(f"  Found {num_buys} buy candidate(s)")
    print()
    return proposed_actions, info_cache


def _run_fallback_scoring_step2(
    state,
    regime,
    preservation_active: bool,
    config: dict,
    position_multiplier: float,
    proposed_actions: list,
    mode: str = "full",
) -> list:
    """
    Step 2 (fallback path): basic StockScorer scoring when enhanced layers are
    disabled. Skips buying entirely under BEAR regime, preservation mode, or at
    max positions. Otherwise scores the watchlist (filtered to non-held tickers),
    takes top candidates with composite >= 60, sizes by risk_per_trade_pct *
    position_multiplier, caps to remaining cash.
    """
    # sells_only: don't score the watchlist at all. Layer 1 sells already
    # in proposed_actions stay; assemble step will filter buys (none added here).
    if mode == "sells_only":
        return proposed_actions

    print("Scoring watchlist candidates...")

    if regime == MarketRegime.BEAR:
        print("  ⚠️  Bear market - skipping new buys")
        return proposed_actions
    if preservation_active:
        print("  ⚠️  Preservation mode - skipping new buys")
        return proposed_actions
    if state.num_positions >= config.get("max_positions", 15):
        print(f"  ⚠️  At max positions ({state.num_positions}) - skipping new buys")
        return proposed_actions

    watchlist = load_watchlist(portfolio_id=state.portfolio_id)
    current_tickers = set(state.positions["ticker"].tolist()) if not state.positions.empty else set()
    candidates = [t for t in watchlist if t not in current_tickers]
    if not candidates:
        return proposed_actions

    scorer = StockScorer(config=config)
    scored_results = scorer.score_watchlist(candidates, bars=_store_scoring_bars(candidates))
    scored = []
    for s in scored_results:
        if s:
            scored.append({
                "ticker": s.ticker,
                "composite_score": s.composite_score,
                "current_price": s.current_price,
                "factor_scores": {
                    "price_momentum": s.price_momentum_score,
                    "earnings_growth": s.earnings_growth_score,
                    "quality": s.quality_score,
                    "value_timing": s.value_timing_score,
                    "volume": s.volume_score,
                    "volatility": s.volatility_score,
                },
                "data_completeness": s.data_completeness,
            })

    top_candidates = [s for s in scored if s.get("composite_score", 0) >= 60]
    top_candidates = sorted(top_candidates, key=lambda x: x.get("composite_score", 0), reverse=True)

    risk_per_trade = config.get("risk_per_trade_pct", 10.0) / 100
    max_position_value = state.total_equity * risk_per_trade * position_multiplier
    stop_loss_pct = config.get("default_stop_loss_pct", 8.0) / 100
    take_profit_pct = config.get("default_take_profit_pct", 20.0) / 100

    slots_available = config.get("max_positions", 15) - state.num_positions
    remaining_cash = state.cash

    for i, candidate in enumerate(top_candidates[:slots_available]):
        ticker = candidate["ticker"]
        price = candidate.get("current_price", 0)
        score = candidate.get("composite_score", 0)
        factor_scores = candidate.get("factor_scores", {})
        if price <= 0:
            continue
        position_value = min(max_position_value, remaining_cash)
        shares = int(position_value / price)
        if shares < 1:
            print(f"  ⏸️ Skipping {ticker} - insufficient cash (${remaining_cash:.0f} remaining)")
            continue
        actual_cost = shares * price
        if actual_cost > remaining_cash:
            shares = int(remaining_cash / price)
            if shares < 1:
                continue
            actual_cost = shares * price
        stop_loss = round(price * (1 - stop_loss_pct), 2)
        take_profit = round(price * (1 + take_profit_pct), 2)
        proposed_actions.append(ProposedAction(
            action_type="BUY",
            ticker=ticker,
            shares=shares,
            price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            quant_score=score,
            factor_scores=factor_scores,
            regime=regime.value,
            reason=f"Quant score {score:.0f}/100 - Rank #{i+1}",
        ))
        remaining_cash -= actual_cost
        print(f"  📈 {ticker}: Score {score:.0f}, {shares} shares @ ${price:.2f} (${actual_cost:.0f}, ${remaining_cash:.0f} remaining)")

    return proposed_actions


def _run_layer1_risk(config: dict, state, regime, trace=None) -> tuple[list, dict]:
    """
    Step 1 of the analysis pipeline: run RiskLayer to surface stop/target
    triggers, deterioration alerts, and dynamic stops. Returns
    (proposed_sell_actions, layer1_output) so the caller can both feed the
    proposed_actions list and pass layer1_output to downstream layers.

    Pure side-effect-free except for the ergonomic console prints (urgency
    emojis, deterioration warnings, updated stops). No state mutations.

    Records a Layer1RiskStep on the decision trace if one is provided (no-op
    when trace is None — preserves callers that don't yet thread a trace).
    """
    import time as _time
    from datetime import datetime as _dt
    _t_start = _time.time()
    _t_started_at = _dt.now().isoformat()

    print("Running Layer 1: Risk Management...")
    layer1 = RiskLayer(config)
    layer1_output = layer1.process(state)

    proposed: list = []
    flagged_for_trace: list = []
    for sell_proposal in layer1_output["sell_proposals"]:
        # Full uuid4 — proposal_id is the reconciliation key that ties a
        # proposal to the transaction it produced; an 8-hex truncation is a
        # needless collision surface on a money path.
        proposal_id = uuid.uuid4().hex
        proposed.append(ProposedAction(
            action_type="SELL",
            ticker=sell_proposal.ticker,
            shares=sell_proposal.shares,
            price=sell_proposal.current_price,
            stop_loss=sell_proposal.stop_loss,
            take_profit=sell_proposal.take_profit,
            quant_score=0,
            factor_scores={},
            regime=regime.value,
            reason=sell_proposal.reason,
            proposal_id=proposal_id,
        ))
        flagged_for_trace.append({
            "proposal_id": proposal_id,
            "ticker": sell_proposal.ticker,
            "reason": sell_proposal.reason,
            "urgency": sell_proposal.urgency_score,
        })
        emoji = "🚨" if sell_proposal.urgency_score >= 90 else \
                "🔴" if sell_proposal.urgency_score >= 70 else \
                "🟡" if sell_proposal.urgency_score >= 50 else "🟢"
        print(f"  {emoji} {sell_proposal.ticker}: {sell_proposal.reason} (urgency={sell_proposal.urgency_score})")

    if layer1_output["deterioration_alerts"]:
        print(f"\n  ⚠️  {len(layer1_output['deterioration_alerts'])} position(s) deteriorating:")
        for alert in layer1_output["deterioration_alerts"]:
            print(f"     {alert.ticker}: Score dropped {alert.score_drop:.0f} points ({alert.entry_score:.0f} → {alert.current_score:.0f})")

    if layer1_output["updated_stops"]:
        print(f"\n  📊 Dynamic stops calculated for {len(layer1_output['updated_stops'])} position(s)")
        for ticker, stops in layer1_output["updated_stops"].items():
            if stops.stop_type != "fixed":
                print(f"     {ticker}: ${stops.recommended_stop:.2f} ({stops.stop_type} stop)")

    num_sells = len([a for a in proposed if a.action_type == "SELL"])
    print(f"\n  Found {num_sells} sell trigger(s)")
    print()

    if trace is not None:
        from decision_trace import Layer1RiskStep as _L1Step
        not_flagged: list[str] = []
        if not state.positions.empty:
            flagged_tickers = {f["ticker"] for f in flagged_for_trace}
            not_flagged = [
                str(t) for t in state.positions["ticker"].tolist()
                if str(t) not in flagged_tickers
            ]
        trace.add_step(_L1Step(
            step_name="layer1_risk",
            started_at=_t_started_at,
            duration_ms=int((_time.time() - _t_start) * 1000),
            positions_reviewed=len(state.positions) if not state.positions.empty else 0,
            flagged=flagged_for_trace,
            not_flagged=not_flagged,
        ))

    return proposed, layer1_output


def _assemble_analysis_result(
    proposed_actions: list,
    reviewed_actions: list,
    portfolio_context: dict,
    stale_positions: dict,
    regime,
    mode: str = "full",
) -> dict:
    """
    Build the final result dict for run_unified_analysis (mechanical paths
    only — the AI-driven path constructs its result inside _run_ai_driven_analysis).

    Includes the modified-BUY micro-position floor filter so the AI can't
    accidentally cap a buy down to 1 share @ $12 and have execute later quietly
    drop it. We surface the drop here at review time.
    """
    # Mode enforcement — final guard. Drop the off-side from every list
    # before computing approved/modified/vetoed splits.
    if mode == "buys_only":
        proposed_actions = [a for a in proposed_actions if a.action_type == "BUY"]
        reviewed_actions = [r for r in reviewed_actions if r.original.action_type == "BUY"]
    elif mode == "sells_only":
        proposed_actions = [a for a in proposed_actions if a.action_type == "SELL"]
        reviewed_actions = [r for r in reviewed_actions if r.original.action_type == "SELL"]

    approved = [r for r in reviewed_actions if r.decision == ReviewDecision.APPROVE]
    modified = [r for r in reviewed_actions if r.decision == ReviewDecision.MODIFY]
    vetoed = [r for r in reviewed_actions if r.decision == ReviewDecision.VETO]

    def _above_min_notional(r: ReviewedAction) -> bool:
        if r.original.action_type != "BUY":
            return True
        shares = r.modified_shares or r.original.shares
        price = r.original.price
        min_notional = max(price * 5, 250.0)
        return shares * price >= min_notional

    modified = [r for r in modified if _above_min_notional(r)]

    return {
        "proposed_actions": proposed_actions,
        "reviewed_actions": reviewed_actions,
        "approved": approved,
        "modified": modified,
        "vetoed": vetoed,
        "summary": {
            "total_proposed": len(proposed_actions),
            "approved": len(approved),
            "modified": len(modified),
            "vetoed": len(vetoed),
            "can_execute": len(approved) + len(modified) > 0,
        },
        "portfolio_context": portfolio_context,
        "regime": regime.value,
        "timestamp": datetime.now().isoformat(),
        "stale_positions": stale_positions,
        "ai_mode": "mechanical",
        "mode": mode,
    }


def _build_portfolio_context(
    state,
    proposed_actions: list,
    regime,
) -> tuple[dict, dict]:
    """
    Build the portfolio_context dict that goes to AI review, plus the
    stale_positions dict surfaced separately on the result.

    Pure data transform: takes already-loaded state + proposed_actions and
    returns the structured context Claude needs (positions, projected sector
    allocation, win rate, stale-price note). Early warnings are operator
    telemetry and are not part of it (2026-10-23). Extracted from the
    middle of `run_unified_analysis` (was ~90 lines inline) so the parent
    function reads as orchestration rather than data plumbing (Fix 16).
    """
    sector_map = _build_sector_map(state)

    # Compute projected sector breakdown after proposed buys
    projected_sectors: dict = {}
    projected_equity = state.total_equity
    if not state.positions.empty:
        for _, pos in state.positions.iterrows():
            ticker = pos["ticker"]
            pos_sector = str(pos.get("sector", "")).strip() if "sector" in pos.index else ""
            sec = pos_sector if pos_sector and pos_sector not in ("nan", "Unknown", "") \
                else sector_map.get(ticker, "Unknown")
            projected_sectors[sec] = projected_sectors.get(sec, 0.0) + pos["market_value"]
    buy_proposals = [a for a in proposed_actions if a.action_type == "BUY"]
    for action in buy_proposals:
        sec = sector_map.get(action.ticker, "Unknown")
        projected_sectors[sec] = projected_sectors.get(sec, 0.0) + (action.shares * action.price)
        projected_equity += action.shares * action.price
    projected_sector_pct = {
        sec: round(val / projected_equity * 100, 1)
        for sec, val in projected_sectors.items()
    } if projected_equity > 0 else {}

    stale_positions = state.stale_alerts
    if stale_positions:
        print(f"\n  ⚠️  {len(stale_positions)} position(s) have repeated quote failures (2+ consecutive refreshes):")
        for ticker, failures in stale_positions.items():
            print(f"     {ticker}: {failures} consecutive failed price refresh(es)")

    stale_note = (
        f"Note: the following positions have stale prices and may not reflect current market "
        f"values (consecutive failed refreshes): "
        + ", ".join(f"{t} ({n}x)" for t, n in stale_positions.items())
    ) if stale_positions else ""

    try:
        _trade_analyzer = TradeAnalyzer()
        _trade_stats = _trade_analyzer.calculate_trade_stats()
        _min_trades_for_win_rate = 5
        if _trade_stats is not None and _trade_stats.total_trades >= _min_trades_for_win_rate:
            win_rate = _trade_stats.win_rate_pct / 100.0
        else:
            win_rate = 0.5
    except Exception as e:
        _diag.warning("Win rate calculation failed: %s", e)
        win_rate = 0.5

    portfolio_context = {
        "total_equity": state.total_equity,
        "cash": state.cash,
        "num_positions": state.num_positions,
        "regime": regime.value,
        "win_rate": win_rate,
        "positions": [
            {
                "ticker": pos["ticker"],
                "sector": sector_map.get(pos["ticker"], "Unknown"),
                "shares": pos["shares"],
                "pnl_pct": pos.get("unrealized_pnl_pct", 0),
                "weight": (pos["market_value"] / state.total_equity * 100) if state.total_equity > 0 else 0,
            }
            for _, pos in state.positions.iterrows()
        ] if not state.positions.empty else [],
        "projected_sector_allocation": projected_sector_pct,
        "sector_map": sector_map,
        "stale_positions_note": stale_note,
    }
    return portfolio_context, stale_positions


def run_unified_analysis(dry_run: bool = True, portfolio_id: str = None, mode: str = "full") -> dict:
    """
    Run the complete unified analysis pipeline.

    Steps:
    1. Check stop loss / take profit triggers (sells)
    2. Score watchlist candidates (potential buys)
    3. AI reviews all proposed actions
    4. Return unified recommendations

    Args:
        dry_run: If True, don't execute - just return recommendations

    Returns:
        dict with keys:
            - proposed_sells: List of sell recommendations (stop/target triggers)
            - proposed_buys: List of buy recommendations (scored candidates)
            - reviewed_actions: All actions after AI review
            - summary: Human-readable summary
            - can_execute: Whether there are actions to execute
    """
    print(f"\n{'='*60}")
    print("UNIFIED ANALYSIS")
    print(f"{'='*60}\n")

    # Manual-first daily backup (P0): snapshots the books whenever the system
    # is actually used — no scheduler dependency. No-op if <24h old.
    try:
        from backup_books import ensure_daily_backup as _ensure_daily_backup
        _ensure_daily_backup()
    except Exception as _bk_exc:
        print(f"[backup] daily snapshot failed: {_bk_exc}")

    # Single state load replaces 5 separate loads
    state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)
    try:
        from analysis_progress import emit_stage as _emit
        _emit("books_loaded",
              positions=state.num_positions,
              equity=round(state.total_equity, 2),
              cash=round(state.cash, 2),
              price_failures=len(state.price_failures or []),
              held=sorted(state.positions["ticker"].astype(str).tolist())[:60]
              if state.num_positions else [])
    except Exception:
        pass
    config = state.config
    regime = state.regime
    position_multiplier = get_position_size_multiplier(regime)

    print(f"Portfolio: ${state.total_equity:,.0f} | Cash: ${state.cash:,.0f} | Positions: {state.num_positions}")
    print(f"Market Regime: {regime.value} | Position Multiplier: {position_multiplier:.0%}")
    print()

    # Initialise decision trace. All AI-driven portfolios get full instrumentation;
    # the (currently dead) mechanical branch still creates a trace but populates
    # only regime + layer1 + assemble steps.
    from decision_trace import new_trace as _new_trace, RegimeDetectionStep as _RDStep
    trace = _new_trace(
        portfolio_id=state.portfolio_id,
        portfolio_name=str(config.get("strategy", {}).get("name", state.portfolio_id)),
        mode=mode,
        branch="ai_driven" if config.get("ai_driven") else "mechanical",
        config=config,
    )
    try:
        from evaluation_runtime import record_cycle_open
        record_cycle_open(state, trace, mode)
    except Exception as _evaluation_exc:
        _diag.exception(
            "EVALUATION TELEMETRY FAILURE while opening cycle; analysis continues: %s",
            _evaluation_exc,
        )
    _ra = state.regime_analysis
    trace.add_step(_RDStep(
        step_name="regime_detection",
        started_at=trace.started_at,
        duration_ms=0,
        benchmark_symbol=str(getattr(_ra, "benchmark_symbol", config.get("benchmark_symbol", ""))),
        regime=regime.value,
        sma_50=float(getattr(_ra, "sma_50", 0.0) or 0.0),
        sma_200=float(getattr(_ra, "sma_200", 0.0) or 0.0),
        position_size_factor=float(position_multiplier),
        cache_hit=True,  # _get_cached_regime_analysis path; cold-fetch is rare
    ))

    # Check preservation mode
    try:
        preservation = get_preservation_status(state.portfolio_id)
        preservation_active = preservation.active
        if preservation_active:
            print("⚠️  CAPITAL PRESERVATION MODE ACTIVE - No new buys")
    except Exception as e:
        print(f"  [WARN] Capital preservation check failed: {e}")
        print(f"  [WARN] Defaulting to preservation_active=True (safe default)")
        preservation_active = True  # Fail safe: halt buys on error

    info_cache: dict = {}  # Pre-warmed fundamental data for scoring and AI review

    # Step 1: Layer 1 risk management (mechanical sell triggers).
    proposed_actions, layer1_output = _run_layer1_risk(config, state, regime, trace=trace)

    # ─── AI-Driven Mode Branch ────────────────────────────────────────────────
    # For AI-driven portfolios, Layers 2-4 and AI review are replaced by a
    # single Claude allocation call. Layer 1 always runs as mechanical safety.
    if config.get("ai_driven"):
        print("=" * 60)
        print("AI-DRIVEN MODE — Claude replaces Layers 2-4")
        print("=" * 60)
        return _run_ai_driven_analysis(
            state=state,
            regime=regime,
            stale_positions=state.stale_alerts,
            layer1_sell_actions=proposed_actions,  # contains Layer 1 sells only at this point
            mode=mode,
            trace=trace,
            # RiskLayer computes recommended_stop = max(fixed, trailing,
            # volatility, regime) per position, then this was historically
            # dropped on the floor. The model was shown positions.csv's FIXED
            # stop — the LOOSEST of the four — while the system enforces the
            # tightest. Every stop-related decision was made against a stop
            # that would never fire. Thread it through so the prompt and the
            # phantom-breach guard both use the operative stop.
            effective_stops=layer1_output.get("updated_stops") or {},
        )

    # ─── Step 2: Score Watchlist Candidates ───────────────────────────────────
    # Two paths: enhanced layers (Opportunity + Composition) when configured,
    # otherwise the basic StockScorer fallback. Both extracted to helpers (Fix 16).
    if config.get("enhanced_trading", {}).get("enable_layers", False):
        proposed_actions, info_cache = _run_enhanced_layers_step2(
            state=state,
            layer1_output=layer1_output,
            regime=regime,
            preservation_active=preservation_active,
            config=config,
            portfolio_id=portfolio_id,
            proposed_actions=proposed_actions,
            info_cache=info_cache,
            mode=mode,
        )
    else:
        proposed_actions = _run_fallback_scoring_step2(
            state=state,
            regime=regime,
            preservation_active=preservation_active,
            config=config,
            position_multiplier=position_multiplier,
            proposed_actions=proposed_actions,
            mode=mode,
        )
        num_buys = len([a for a in proposed_actions if a.action_type == "BUY"])
        print(f"  Found {num_buys} buy candidate(s)")
        print()

    # ─── Run Layer 4: Execution Sequencer (if layers enabled) ────────────────
    if config.get("enhanced_trading", {}).get("enable_layers", False):
        print("\nRunning Layer 4: Execution Sequencer...")
        sequencer = ExecutionSequencer(config)
        execution_plan = sequencer.process(state, proposed_actions)

        # Display execution plan
        if execution_plan.sequenced_actions:
            print(f"\n  📋 Execution Plan ({len(execution_plan.sequenced_actions)} actions):")
            for paction in execution_plan.sequenced_actions:
                action = paction.action
                priority_badge = f"[{paction.priority}]"
                action_str = f"{action.action_type} {action.ticker}"
                print(f"  {paction.execution_order}. {priority_badge} {action_str} - {paction.priority_reason}")

        # Display skipped actions
        if execution_plan.skipped_actions:
            print(f"\n  ⏭️  Skipped {len(execution_plan.skipped_actions)} action(s):")
            for skipped in execution_plan.skipped_actions:
                action = skipped["action"]
                print(f"  - {action.action_type} {action.ticker}: {skipped['reason']}")

        # Update proposed_actions to only include sequenced actions
        proposed_actions = [pa.action for pa in execution_plan.sequenced_actions]

    # ─── Price refresh: fetch live prices for all proposed BUY tickers ────────
    # Scoring uses a 4hr disk cache, so proposed prices can be stale. Refresh
    # just the handful of proposed tickers so the Actions tab and AI review
    # both see current market prices. Uses the same rescaling logic as execute time.
    buy_tickers = [a.ticker for a in proposed_actions if a.action_type == "BUY"]
    if buy_tickers:
        try:
            from data_freshness import market_status as _proposal_market_status
            _proposal_session = _proposal_market_status()
            if _proposal_session in {"PRE_MARKET", "AFTER_HOURS"}:
                live_prices, _, _ = fetch_extended_hours_prices(
                    buy_tickers, session_status=_proposal_session,
                )
            else:
                live_prices, _, _, _ = fetch_prices_batch(buy_tickers)
            for action in proposed_actions:
                if action.action_type != "BUY":
                    continue
                fresh = live_prices.get(action.ticker)
                if not fresh or fresh <= 0:
                    continue
                old_price = action.price
                if abs(fresh - old_price) / max(old_price, 0.01) < 0.001:
                    continue
                stop_pct = (old_price - action.stop_loss) / old_price if old_price > 0 else 0.08
                target_pct = (action.take_profit - old_price) / old_price if old_price > 0 else 0.20
                old_dollar_value = action.shares * old_price
                action.price = round(fresh, 4)
                action.shares = max(1, int(old_dollar_value / fresh))
                action.stop_loss = round(fresh * (1 - stop_pct), 2)
                action.take_profit = round(fresh * (1 + target_pct), 2)
                print(f"  🔄 {action.ticker}: refreshed price ${old_price:.2f} → ${fresh:.2f}")
        except Exception as e:
            print(f"  ⚠️  Price refresh failed (using scorer prices): {e}")

    # ─── Same-run reentry veto ────────────────────────────────────────────────
    # If a ticker appears as both SELL and BUY in the same run, veto the BUY
    # when buy_price >= avg_cost_basis of the position being sold. Buying at or
    # above cost basis in the same run is a no-op trade cycle. Buying below cost
    # basis (lowering avg cost on a dip) is legitimate and allowed.
    # Only applies in full mode — single-sided modes have only one side present.
    if mode == "full" and not state.positions.empty:
        sell_cost_basis = {}
        for action in proposed_actions:
            if action.action_type == "SELL":
                matching = state.positions[state.positions["ticker"] == action.ticker]
                if not matching.empty:
                    sell_cost_basis[action.ticker] = float(matching.iloc[0]["avg_cost_basis"])
        if sell_cost_basis:
            vetoed, kept = [], []
            for action in proposed_actions:
                if (action.action_type == "BUY"
                        and action.ticker in sell_cost_basis
                        and action.price >= sell_cost_basis[action.ticker]):
                    logging.info(
                        "Same-run reentry veto: %s buy@%.2f >= avg_cost_basis %.2f",
                        action.ticker, action.price, sell_cost_basis[action.ticker],
                    )
                    vetoed.append(action.ticker)
                else:
                    kept.append(action)
            if vetoed:
                print(f"  🚫 Same-run reentry vetoed for {vetoed}: buy price >= avg cost basis")
            proposed_actions = kept

    # ─── Step 3: AI Review ────────────────────────────────────────────────────
    print("AI reviewing proposed actions...")

    portfolio_context, stale_positions = _build_portfolio_context(
        state, proposed_actions, regime,
    )

    reviewed_actions = review_proposed_actions(proposed_actions, portfolio_context, info_cache=info_cache)
    print(format_review_summary(reviewed_actions))

    result = _assemble_analysis_result(
        proposed_actions=proposed_actions,
        reviewed_actions=reviewed_actions,
        portfolio_context=portfolio_context,
        stale_positions=stale_positions,
        regime=regime,
        mode=mode,
    )

    # Save trace (mechanical branch — minimal instrumentation: just regime + layer1).
    # All 7 active portfolios are AI-driven so this branch is dead in production,
    # but if it ever runs we still record the basic shape.
    try:
        from decision_trace import save_trace as _save_trace
        trace.final_summary = result.get("summary", {})
        _save_trace(trace)
        result["trace_id"] = trace.trace_id
    except Exception as _trace_err:
        print(f"  [Trace] Failed to save decision trace (non-fatal): {_trace_err}")

    return result


def _normalize_reviewed_action(r):
    """
    Normalize a ReviewedAction to a consistent object regardless of whether
    it came from an in-memory analysis (Python dataclass) or was round-tripped
    through JSON (plain dict). Returns a SimpleNamespace with .original,
    .decision, .modified_shares, .modified_stop, .modified_target.
    """
    from types import SimpleNamespace

    if isinstance(r, dict):
        orig_dict = r.get("original", {}) or {}
        if isinstance(orig_dict, dict):
            original = SimpleNamespace(
                action_type=orig_dict.get("action_type", ""),
                ticker=orig_dict.get("ticker", ""),
                shares=orig_dict.get("shares", 0),
                price=orig_dict.get("price", 0.0),
                stop_loss=orig_dict.get("stop_loss", 0.0),
                take_profit=orig_dict.get("take_profit", 0.0),
                quant_score=orig_dict.get("quant_score", 0.0),
                factor_scores=orig_dict.get("factor_scores", {}),
                regime=orig_dict.get("regime", ""),
                reason=orig_dict.get("reason", ""),
                proposal_id=orig_dict.get("proposal_id"),
                mandate_fit=orig_dict.get("mandate_fit"),
            )
        else:
            original = orig_dict  # already an object
        return SimpleNamespace(
            original=original,
            decision=r.get("decision", "APPROVE"),
            ai_reasoning=r.get("ai_reasoning", ""),
            confidence=r.get("confidence"),
            modified_shares=r.get("modified_shares"),
            modified_stop=r.get("modified_stop"),
            modified_target=r.get("modified_target"),
            ai_model=r.get("ai_model"),
        )
    return r  # already a ReviewedAction dataclass


_SECTOR_LOOKUP_DEADLINE_S = 10.0


def _sector_is_blank(sector) -> bool:
    return not sector or str(sector) in ("Unknown", "nan", "None")


def _lookup_blank_sectors(tickers: list[str], deadline_s: float = _SECTOR_LOOKUP_DEADLINE_S) -> dict[str, str]:
    """Resolve sectors for buys the analysis didn't know, before the book write.

    Manual buys and presses of held winners can be absent from the candidate
    sector_map; without a lookup the position stays sectorless forever. Each
    ticker gets one yfinance `.info` call on a daemon thread, all sharing one
    deadline. Python cannot cancel a running call, so a slow one is abandoned
    rather than waited on. Daemon threads never hold the process open, and the
    trade never waits past the deadline. A failed or late ticker is simply
    absent from the result.
    """
    import threading

    resolved: dict[str, str] = {}

    def lookup(ticker: str) -> None:
        try:
            import yfinance as _yf
            info = _yf.Ticker(ticker).info or {}
            sector = (info.get("sector") or "").strip()
            if sector:
                resolved[ticker] = sector
            elif (info.get("quoteType") or "").upper() == "ETF":
                # ETFs/SPACs don't carry a GICS sector — stamp explicitly so
                # the field isn't empty.
                resolved[ticker] = "ETF"
        except Exception as exc:
            _diag.warning("sector lookup failed for %s: %s", ticker, exc)

    threads = [threading.Thread(target=lookup, args=(t,), daemon=True, name=f"sector-{t}")
               for t in tickers]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + deadline_s
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    late = [thread.name.removeprefix("sector-") for thread in threads if thread.is_alive()]
    if late:
        _diag.warning("sector lookup timed out after %.0fs for %s; recorded blank",
                      deadline_s, ", ".join(late))
    return {ticker: resolved[ticker] for ticker in tickers if ticker in resolved and ticker not in late}


@contextmanager
def _atomic_state_writes(portfolio_id: str | None):
    """
    Snapshot transactions + positions + snapshots files at entry; restore on
    exception. Without this guard a partial save (e.g. save_transactions_batch
    succeeds but save_positions then raises) would leave the books in a
    half-finished state — the SELL is logged but the position still shows held,
    or the BUY is logged but the position isn't tracked. Fix 14's test 17
    codifies this as a required invariant.

    This is not the same as a transactional fs commit — a power loss between
    the restoration writes still produces the same state divergence — but it
    handles the dominant failure mode (in-process exception during save).
    """
    pos_path = get_positions_file(portfolio_id)
    txn_path = get_transactions_file(portfolio_id)
    snap_path = get_daily_snapshots_file(portfolio_id)
    paths = (pos_path, txn_path, snap_path)
    # Capture backups and restore UNDER the portfolio lock (reentrant — free
    # when the caller already holds it, as execute does). Pre-lock capture
    # could snapshot another writer's in-flight state and roll back THEIR
    # committed write on our exception (2026-07-05 audit M3).
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        backups: dict[Path, bytes | None] = {
            p: p.read_bytes() if p.exists() else None for p in paths
        }
        try:
            yield
        except Exception:
            for p, content in backups.items():
                try:
                    if content is None:
                        p.unlink(missing_ok=True)
                    else:
                        # tmp + replace: a bare write_bytes exposes a torn
                        # file to concurrent readers mid-restore.
                        tmp = p.with_name(p.name + ".rollback.tmp")
                        tmp.write_bytes(content)
                        tmp.replace(p)
                except OSError as restore_exc:
                    print(f"  [atomic-rollback] Could not restore {p}: {restore_exc}")
            raise


def _open_gap_defer(ratio: float, ogg_cfg: dict, now_et=None) -> bool:
    """True when a SELL should be deferred by the open-gap guard.

    Phase 0.4 (2026-07-10): the 07-08 09:30:13 execute sold KLIC directly
    into a -15% gap-down open that snapped back +7.8% in two days. A SELL
    filled in the first minutes of the session, into a large gap vs
    prev_close, trades at the day's most panicked print. Defer it — the
    action is skipped this run, not dropped forever; re-analyze/approve
    after the open settles. Config: execution.open_gap_guard
    {enabled: true, window_minutes: 15, gap_pct: 3.0}.
    """
    if not (ogg_cfg or {}).get("enabled", True):
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = now_et or datetime.now(ZoneInfo("America/New_York"))
    if now.weekday() >= 5:
        return False
    mins = now.hour * 60 + now.minute
    window = int(ogg_cfg.get("window_minutes", 15))
    gap = float(ogg_cfg.get("gap_pct", 3.0)) / 100.0
    open_min = 9 * 60 + 30
    return (open_min <= mins < open_min + window) and abs(ratio - 1.0) > gap


def finalize_cycle_journal(analysis_result: dict, portfolio_id: str,
                           *, transactions: list, drops: list,
                           incubating: bool = False) -> bool:
    """Reconcile this cycle's journal draft against what actually executed.

    No-ops when the slot carries no `pending_journal` — manual `mcr trade` and
    any pre-contract-2 slot (including the one currently parked on `max`) go
    through here untouched.

    Never raises: the ledger is already written by the time this runs, and no
    journal problem may surface as an execution failure.
    """
    pending = (analysis_result or {}).get("pending_journal") or {}
    if not pending or not portfolio_id:
        return False
    trace_id = str((analysis_result or {}).get("trace_id") or "").strip()
    if not trace_id:
        print("  [journal] cycle has no trace_id — cannot finalize idempotently")
        return False

    recovery = None
    jf = pj = None
    try:
        import journal_finalizer as jf
        import portfolio_journal as pj

        if pj.already_committed(portfolio_id, trace_id):
            return True

        claim_set = list(pending.get("claim_set") or [])
        reconciliation = jf.build_reconciliation(claim_set, transactions, drops)
        outcome = jf.classify_outcome(claim_set, reconciliation,
                                      incubating=incubating)
        ledger = pj._ledger_facts(portfolio_id)  # post-trade, read after writes
        draft = str(pending.get("draft") or "").strip()

        # Build the recovery payload BEFORE attempting anything that can fail.
        # Everything in it is already derived from the ledger, so it stays
        # valid no matter how the attempt below goes wrong — including an
        # exception raised from inside commit_journal.
        recovery = {
            "trace_id": trace_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "outcome": outcome,
            "draft": draft,
            "reconciliation": reconciliation,
            "ledger": ledger,
            "incubating": incubating,
            "attempts": 1,
            "last_error": "finalization failed at execute time",
        }

        # New PM notes are durably queued before a separate process does prose.
        # Legacy slots keep their original reconciliation behavior.
        if pending.get("contract") == "pm-plan-v1":
            recovery.update(attempts=0, last_error=None)
            recovery["created_at"] = str(pending.get("created_at") or recovery["created_at"])
            if not jf.enqueue_pending(portfolio_id, recovery):
                return False
            jf.schedule_pending(portfolio_id)
            return False  # queued is not committed

        if not draft:
            # No prose to reconcile, but the cycle still happened — commit a
            # machine-composed entry so the EXECUTION RECORD is on the books.
            text = jf.compose_deterministic_journal(
                pj.read_journal(portfolio_id) or "", reconciliation, outcome,
                prior_is_legacy=pj.is_legacy_journal(portfolio_id))
            ok = pj.commit_journal(portfolio_id, text, outcome,
                                   trace_id=trace_id,
                                   reconciliation=reconciliation,
                                   incubating=incubating)
        else:
            ok = jf.finalize(
                portfolio_id, trace_id=trace_id, draft=draft,
                reconciliation=reconciliation, outcome=outcome, ledger=ledger,
                incubating=incubating, config=jf._read_config(portfolio_id),
            )
        if ok:
            return True
        _persist_recovery(jf, portfolio_id, recovery)
        return False
    except Exception as e:
        # An exception here used to lose the cycle silently: the journal kept
        # its prior content (correct) but nothing recorded that a reconciled
        # write-up was still owed, so the fills were never narrated and the
        # PM's next prompt showed no UNRECONCILED CYCLES block.
        print(f"  [journal] finalization error (non-fatal, trades unaffected): {e}")
        if recovery is not None:
            recovery["last_error"] = f"{type(e).__name__}: {str(e)[:200]}"
            _persist_recovery(jf, portfolio_id, recovery)
        else:
            print("  [journal] ⚠️  could not build a recovery record — this "
                  "cycle's write-up is lost (the ledger is unaffected)")
        return False


def _persist_recovery(jf, portfolio_id: str, recovery: dict) -> None:
    """Write the recovery record, and say so loudly if even that fails."""
    try:
        if jf is None:
            import journal_finalizer as jf  # noqa: F811
        if jf.write_pending(portfolio_id, recovery):
            print(f"  [journal] finalization deferred → "
                  f"journal_pending/{recovery['trace_id']}.json "
                  f"(trades are safe; journal keeps its prior content)")
        else:
            print("  [journal] ⚠️  recovery record could not be written")
    except Exception as e:
        print(f"  [journal] ⚠️  recovery record could not be written: {e}")


_ET = ZoneInfo("America/New_York")

# A missing sell can temporarily change only book-dependent BUY constraints.
# Input validity, stop integrity, prior-authorization ceilings, and position
# size/loss caps remain terminal for the accepted batch and are never relabeled
# as pricing retries.
_SELL_DEPENDENT_CONSTRAINTS = frozenset({
    "INSUFFICIENT_CASH",
    "MAX_POSITIONS",
    "OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION",
    "MAX_INVESTED_PCT",
    "MAX_SECTOR_PCT",
    "MAX_TOP3_PCT",
    "MIN_CASH_PCT",
    "MAX_CORRELATED_POSITIONS",
})


def _quote_provenance(
    *,
    source: str,
    quote_at: str,
    execution_session: str,
    observed_at: datetime | None = None,
) -> dict:
    """Describe one accepted one-minute observation without calling it live.

    ``is_live`` is deliberately narrow: only a <=5-minute bar from the active
    extended session qualifies. A regular-session bar used after hours remains
    an honest ``last_observed`` price with its actual age and session.
    """
    now_et = (observed_at or datetime.now(tz=_ET)).astimezone(_ET)
    try:
        parsed = datetime.fromisoformat(str(quote_at)).astimezone(_ET)
        age_seconds = max(0, int((now_et - parsed).total_seconds()))
        from data_freshness import market_status
        quote_session = market_status(parsed)
    except (TypeError, ValueError):
        age_seconds = None
        quote_session = "UNKNOWN"
    is_live = bool(
        source == "yfinance_extended_1m"
        and age_seconds is not None
        and age_seconds <= 300
        and quote_session == execution_session
    )
    return {
        "source": source,
        "quote_at": str(quote_at),
        "age_seconds": age_seconds,
        "quote_session": quote_session,
        "execution_session": execution_session,
        "is_live": is_live,
        "policy": "fresh_extended_1m" if is_live else "bounded_last_observed_1m",
    }


def _dedupe_records(records: list[dict], *keys: str) -> list[dict]:
    """Order-preserving merge for retry progress and recovered ledger rows."""
    out: list[dict] = []
    seen: set[tuple] = set()
    for record in records:
        marker = tuple(str(record.get(key) or "") for key in keys)
        if marker in seen:
            continue
        seen.add(marker)
        out.append(record)
    return out


def execute_approved_actions(
    analysis_result: dict,
    portfolio_id: str = None,
    user_rejected_proposals: list = None,
    allow_closed: bool = False,
) -> dict:
    """
    Execute the approved and modified actions from unified analysis.

    Args:
        analysis_result: result from run_unified_analysis (must contain
            approved / modified lists).
        portfolio_id: target portfolio.
        user_rejected_proposals: proposals that Claude approved but the user
            unchecked in the dashboard before clicking EXECUTE. Recorded as
            audit drops with dropped_at="user_unchecked" so position lineage
            and the decision trace surface the human override (otherwise the
            unchecked actions are invisible in every downstream system).

    Returns:
        dict with execution results
    """
    approved = [_normalize_reviewed_action(r) for r in analysis_result.get("approved", [])]
    modified = [_normalize_reviewed_action(r) for r in analysis_result.get("modified", [])]

    actions_to_execute = approved + modified
    user_rejected_proposals = user_rejected_proposals or []
    _trace_id = str(analysis_result.get("trace_id") or "")
    _prior_progress = analysis_result.get("_execution_progress") or {}
    if not isinstance(_prior_progress, dict):
        _prior_progress = {}
    # Immutable evaluation view of what the operator authorized. The execution
    # path mutates prices/shares while applying fresh quotes and hard caps, so
    # capture the approved ceiling before those legitimate transformations.
    _current_approved = [
        {
            "proposal_id": reviewed.original.proposal_id,
            "ticker": reviewed.original.ticker,
            "action_type": reviewed.original.action_type,
            "shares": reviewed.modified_shares or reviewed.original.shares,
            "price": reviewed.original.price,
        }
        for reviewed in actions_to_execute
        if reviewed.original.proposal_id
    ]
    _evaluation_approved = list(
        _prior_progress.get("approved_proposals") or _current_approved
    )
    _evaluation_rejected = list(
        _prior_progress.get("user_rejected_proposals") or user_rejected_proposals
    )
    _prior_transactions = list(_prior_progress.get("completed_transactions") or [])
    _prior_terminal_drops = list(_prior_progress.get("terminal_drops") or [])

    # No actions to execute AND no rejections to record → genuine no-op.
    if not actions_to_execute and not user_rejected_proposals:
        # A cycle with nothing executable is already resolved, so its journal
        # can be finalized (zero-fill). Idempotent on trace_id, so this is safe
        # even when analysis_service already committed it at analyze time.
        finalize_cycle_journal(analysis_result, portfolio_id,
                               transactions=[], drops=[])
        return {"executed": 0, "message": "No actions to execute"}

    # ── Market-status gate (audit 0.1, hardened after CBZ 2026-07-29) ────────
    # Regular hours use the cross-validated Public/yfinance path below.
    # Off-session execution requires an explicit human/policy opt-in. Active
    # PRE_MARKET / AFTER_HOURS sessions prefer a fresh one-minute quote. Names
    # without one then use the same bounded, actually-observed one-minute path
    # as CLOSED / WEEKEND. Every accepted observation persists its timestamp,
    # age, session, and source. A daily close is never silently promoted to a
    # fill. CBZ proved that policy necessary when an 08:29 sale booked $46.70
    # (prior close) while the current extended quote was $54.50.
    _market_status = "OPEN"
    _off_session = False
    if actions_to_execute:
        try:
            from data_files import load_config as _mg_load
            _mg_cfg = _mg_load(portfolio_id) or {}
        except Exception:
            _mg_cfg = {}
        _cfg_allows_closed = bool(
            (_mg_cfg.get("execution") or {}).get("allow_closed_market", False))
        try:
            from data_freshness import execution_window, market_status
            _market_status = market_status()
            _execution_window = execution_window(status=_market_status)
        except Exception as _ms_exc:
            _market_status = "CLOSED"  # fail closed: can't confirm open → don't fill
            _execution_window = {"allowed": False}
            print(f"  [execute] market_status check failed, failing closed: {_ms_exc}")
        _off_session = _market_status != "OPEN"
    if actions_to_execute and _off_session:
        _status = _market_status
        _off_session_allowed = bool(allow_closed or _cfg_allows_closed)
        if not _off_session_allowed:
            msg = (
                f"Execution BLOCKED: market is {_status}, not OPEN. Re-run during "
                f"the regular session, or enable execution.allow_closed_market / "
                f"pass allow_closed to permit an explicitly sourced off-session fill."
            )
            print(f"  ⛔ {msg}")
            return {"executed": 0, "blocked": True, "market_status": _status, "message": msg}
        if _status in {"PRE_MARKET", "AFTER_HOURS"}:
            _quote_rule = (
                "an uncached one-minute quote no more than 5 minutes old, then "
                "a bounded timestamped one-minute observation"
            )
        else:
            _quote_rule = "the latest actual one-minute market print (timestamp recorded)"
        print(
            f"  🌙 Market is {_status} — off-session execution allowed by "
            f"{'caller override' if allow_closed else 'desk policy'}; requires {_quote_rule}."
        )

    # Pre-trade snapshot (P0, 2026-07-05): the book CSVs are gitignored — this
    # backup is the only pre-state we'll have if this execute goes wrong.
    # backup_books never raises; a failed backup must not block a trade.
    try:
        from backup_books import backup_books as _backup_books
        _backup_books(portfolio_id)
    except Exception as _bk_exc:
        print(f"  [backup] pre-execute snapshot failed: {_bk_exc}")

    proposed_buys = len([r for r in actions_to_execute if r.original.action_type == "BUY"])
    proposed_sells = len([r for r in actions_to_execute if r.original.action_type == "SELL"])
    # dropped_actions: each entry MAY include proposal_id + dropped_at when
    # available — keeps the execute trace step decisive about where in the
    # pipeline each drop happened. Legacy ticker+reason still supported.
    dropped_actions: list[dict] = []

    # Record user rejections up front — they need to land in the trace even
    # if execute_approved_actions short-circuits later (e.g. no live prices).
    for rej in user_rejected_proposals:
        _drop_record = {
            "ticker": rej.get("ticker"),
            "reason": f"user_unchecked ({rej.get('action_type') or 'action'})",
            "proposal_id": rej.get("proposal_id"),
            "dropped_at": "user_unchecked",
            "decision_bucket": rej.get("decision_bucket"),
            # Size was being discarded here (fixed 2026-07-23). analysis_service
            # captures shares/price/action_type from the original proposal, but
            # this record kept only the ticker — so all 18 live veto records read
            # $0 notional and what the operator declined could not be quantified,
            # in the trace, the lineage UI, or the veto feedback block.
            "action_type": rej.get("action_type"),
            "shares": rej.get("shares"),
            "price": rej.get("price"),
        }
        # Control Room task 1.6: the operator's stated reason rides the drop
        # record. ADDITIVE ONLY — the dropped_at="user_unchecked" sentinel is
        # load-bearing (veto_feedback scans for it) and never changes.
        for _reason_key in ("reason_code", "note"):
            if rej.get(_reason_key):
                _drop_record[_reason_key] = rej[_reason_key]
        dropped_actions.append(_drop_record)
    if user_rejected_proposals:
        print(f"  ❎  {len(user_rejected_proposals)} user-unchecked proposal(s) recorded as audit drops")

    # Decision trace continuity: link execute drops/writes back to the analyze trace.
    _exec_start = time.time()
    _exec_started_at = datetime.now().isoformat()

    transactions = []

    # Fetch execution prices for ALL tickers (buys and sells) so the ledger
    # records an observed market price, never the model/decision price. During
    # extended sessions a <=5-minute quote is preferred; a missing name then
    # uses the bounded last-observed one-minute mechanism. Daily bars and
    # portfolio caches never enter ``live_prices``.
    confirmed_price_ids: set[str] = set()
    bad_data_tickers: set[str] = set()
    temporary_price_ids: set[str] = set()
    retryable_proposal_ids: set[str] = set()
    quote_times: dict[str, str] = {}
    quote_sources: dict[str, str] = {}
    quote_provenance: dict[str, dict] = {}
    public_tickers: set[str] = set()
    decision_prices: dict = {}
    _slippage_bps = 0.0
    all_tickers = [r.original.ticker for r in actions_to_execute]
    if all_tickers:
        # During the regular session, fetch yfinance prices for cross-checking
        # even when Public.com is available. Public.com has had stale incidents
        # (e.g., 2026-04-23 INTC quoted at $80 when real price was $67), and
        # trusting a single source with no sanity baseline risked bad fills.
        # Public.com is SKIPPED off-session. On a closed market it serves
        # weeks-old quotes (2026-07-05: 27 positions across 6 books corrupted,
        # ATLC -42%, GNRC at May prices). That skip previously existed only in
        # portfolio_state.py:117 — the DISPLAY path — while execute called
        # fetch_live_quotes unguarded and was protected only by the blanket
        # market block. Now that off-session fills are permitted, the guard has
        # to exist here too, or opening the gate re-opens that incident.
        live_prices: dict = {}
        if _off_session:
            # The daily bars are a sanity baseline only. Never promote them to
            # live_prices: before the open they are yesterday's close, which is
            # exactly how the CBZ fill was misbooked.
            regular_closes, _, _, _ = fetch_prices_batch(all_tickers)
            prev_closes = regular_closes
            if _market_status in {"PRE_MARKET", "AFTER_HOURS"}:
                live_prices, missing, quote_times = fetch_extended_hours_prices(
                    all_tickers, session_status=_market_status,
                )
                quote_sources.update({
                    ticker: "yfinance_extended_1m" for ticker in live_prices
                })
                if missing:
                    observed, _, observed_times = fetch_last_observed_prices(missing)
                    live_prices.update(observed)
                    quote_times.update(observed_times)
                    quote_sources.update({
                        ticker: "yfinance_last_observed_1m" for ticker in observed
                    })
                _price_label = "Extended-hours observed prices"
            else:
                live_prices, _, quote_times = fetch_last_observed_prices(all_tickers)
                quote_sources.update({
                    ticker: "yfinance_last_observed_1m" for ticker in live_prices
                })
                _price_label = "Last observed one-minute prices"
            for ticker, quote_at in quote_times.items():
                quote_provenance[ticker] = _quote_provenance(
                    source=quote_sources[ticker],
                    quote_at=quote_at,
                    execution_session=_market_status,
                )
            print(
                f"  🌙 {_price_label}: {len(live_prices)} of {len(all_tickers)} "
                f"requested (Public.com and daily-close fallback disabled)"
            )
            for ticker, quote_at in quote_times.items():
                provenance = quote_provenance[ticker]
                age = provenance.get("age_seconds")
                age_label = "unknown age" if age is None else f"{age}s old"
                print(
                    f"     {ticker}: ${live_prices[ticker]:.2f} @ {quote_at} "
                    f"({provenance['quote_session']}, {age_label}, "
                    f"{provenance['source']})"
                )
        else:
            pub_prices: dict = {}
            if public_api_configured():
                pub_prices, _ = fetch_live_quotes(all_tickers)
            yf_prices, _, prev_closes, _ = fetch_prices_batch(all_tickers)

            # Build live_prices: prefer Public.com when it agrees with
            # yfinance, otherwise trust yfinance (verifiable via prev_close).
            CROSS_SOURCE_TOLERANCE = 0.02
            for ticker in all_tickers:
                pub = pub_prices.get(ticker)
                yf = yf_prices.get(ticker)
                if pub and yf and pub > 0 and yf > 0:
                    disagreement = abs(pub - yf) / yf
                    if disagreement > CROSS_SOURCE_TOLERANCE:
                        print(f"  ⚠ {ticker}: Public.com ${pub:.2f} vs yfinance ${yf:.2f} disagree by {disagreement*100:.1f}% — using yfinance")
                        live_prices[ticker] = yf
                    else:
                        live_prices[ticker] = pub
                        public_tickers.add(ticker)
                elif pub and pub > 0 and not (yf and yf > 0):
                    print(f"  ⛔ {ticker}: lone Public.com quote ${pub:.2f}, no yfinance cross-check — not trusted for a fill")
                elif yf and yf > 0:
                    live_prices[ticker] = yf
            src_summary = f"{len(public_tickers)} via Public.com, {len(live_prices) - len(public_tickers)} via yfinance"
            print(f"  📡 Live prices: {src_summary} (of {len(all_tickers)} requested)")

        # Decision-vs-execution drift guard (audit 3.3). decision_prices records
        # the price the AI decided on, per action, so the ledger can later show
        # how far the fill drifted. When guard_decision_drift is enabled, an
        # action whose fill has moved more than decision_drift_pct from the
        # decision price is DEFERRED for re-review rather than silently rescaled
        # (APPF was decided at $167.84 and executed at $175 — 4.3% — and the
        # decision premise was even more stale by fill time).
        try:
            from data_files import load_config as _dd_load
            _exec_cfg = _dd_load(portfolio_id) or {}
        except Exception:
            _exec_cfg = {}
        _drift_pct = float(_exec_cfg.get("decision_drift_pct", 0.02) or 0.02)
        # Extended-hours decisions always get the guard. A model may have seen
        # a quote minutes earlier; silently filling after a >2% move changes the
        # trade it approved. Regular-hours behaviour remains configurable.
        # Default ON. A >2% move means the price/size premise the PM approved
        # has changed; silently rescaling it is a different trade. Desks may
        # explicitly opt out, but absence is no longer an unsafe opt-out.
        _drift_guard_on = bool(_exec_cfg.get("guard_decision_drift", True)) or _off_session
        # Slippage model (audit 3.7). Default 0 = OFF: the recorded fill equals
        # the fetched quote, unchanged. Set slippage_bps (per side) to book BUYs
        # above / SELLs below the quote — makes recorded P&L reflect real market
        # impact on ~$202M of gross trading. Gated off because whether the
        # system's price IS the real broker fill or an estimate is the owner's
        # call; commissions stay $0 (Public.com is commission-free).
        _slippage_bps = float(_exec_cfg.get("slippage_bps", 0) or 0)

        price_rejection_reason: dict[str, str] = {}
        for reviewed in actions_to_execute:
            action = reviewed.original
            proposal_id = str(action.proposal_id or "")
            fresh = live_prices.get(action.ticker)
            if not fresh or fresh <= 0:
                # H4 (2026-07-05 audit): applies to SELLS too now. A sell with
                # no live price used to fall through and fill at the stale
                # analyze-time price — recording fiction in the ledger. Both
                # sides are dropped by the confirmed-price sweep below.
                reason = (
                    "no trustworthy observed one-minute price within the bounded "
                    "fallback window"
                )
                print(
                    f"  ⏸ {action.ticker}: {reason} — "
                    f"{action.action_type.lower()} retained for retry"
                )
                price_rejection_reason[proposal_id] = reason
                temporary_price_ids.add(proposal_id)
                continue
            # Sanity-check vs prev_close — applied to ALL sources and BOTH
            # action types (H4: the 30% band was BUY-only; a mis-fetched sell
            # price mis-states realized proceeds and corrupts cash the same way).
            prev = prev_closes.get(action.ticker)
            if prev and prev > 0:
                ratio = fresh / prev
                if ratio > 1.30 or ratio < 0.70:
                    print(f"  ⛔ {action.ticker}: live price ${fresh:.2f} is {ratio:.2f}× prev_close ${prev:.2f} — bad data, {action.action_type.lower()} skipped")
                    bad_data_tickers.add(action.ticker)
                    # Also tracked below in the "no confirmed live price" sweep,
                    # but mark the proposal_id explicitly so the trace shows the
                    # real reason (price sanity) not a generic "no live price".
                    continue

                # Open-gap guard (Phase 0.4, 2026-07-10): the 07-08 09:30:13
                # execute sold KLIC directly into a -15% gap-down open that
                # snapped back +7.8% in two days. A SELL approved in the first
                # minutes of the session, into a large gap, fills at the
                # session's most panicked print. Skip it (not drop-forever —
                # re-analyze/approve after the open settles). Config:
                # execution.open_gap_guard {enabled, window_minutes, gap_pct}.
                if action.action_type == "SELL":
                    try:
                        from data_files import load_config as _ogg_load
                        _ogg_cfg = _ogg_load(portfolio_id) or {}
                    except Exception:
                        _ogg_cfg = {}
                    _ogg = (_ogg_cfg.get("execution", {}) or {}).get("open_gap_guard", {})
                    if _open_gap_defer(ratio, _ogg):
                        print(f"  ⏸ {action.ticker}: SELL into a {100*(ratio-1):+.1f}% opening gap "
                              f"— deferred (open_gap_guard); re-run execute after the open settles")
                        bad_data_tickers.add(action.ticker)
                        price_rejection_reason[proposal_id] = "opening gap guard"
                        temporary_price_ids.add(proposal_id)
                        continue
            old_price = action.price
            _drift = abs(fresh - old_price) / old_price if old_price > 0 else 0.0
            decision_prices[action.proposal_id or action.ticker] = old_price
            # Decision-drift guard (audit 3.3): warn always; defer when enabled.
            if _drift > _drift_pct:
                print(f"  ⚠ {action.ticker}: price drifted {_drift*100:.1f}% since decision "
                      f"(${old_price:.2f} → ${fresh:.2f})")
                if _drift_guard_on:
                    print(f"  ⏸ {action.ticker}: deferred — decision drift {_drift*100:.1f}% "
                          f"exceeds {_drift_pct*100:.0f}% (guard_decision_drift). Re-analyze/approve.")
                    bad_data_tickers.add(action.ticker)
                    dropped_actions.append({
                        "ticker": action.ticker,
                        "reason": f"decision drift {_drift*100:.1f}%",
                        "proposal_id": action.proposal_id,
                        "dropped_at": "decision_drift",
                        "retryable": False,
                    })
                    price_rejection_reason[proposal_id] = (
                        f"decision drift {_drift*100:.1f}%"
                    )
                    continue  # not confirmed → dropped below
            confirmed_price_ids.add(proposal_id)
            if _drift < 0.001:
                continue  # price hasn't moved meaningfully, skip rescale
            if action.action_type == "BUY":
                # Preserve stop/target as % distances from the old price, then rescale
                stop_pct = (old_price - action.stop_loss) / old_price if old_price > 0 else 0.08
                target_pct = (action.take_profit - old_price) / old_price if old_price > 0 else 0.20
                old_dollar_value = action.shares * old_price
                action.price = round(fresh, 4)
                action.shares = max(1, int(old_dollar_value / fresh))
                action.stop_loss = round(fresh * (1 - stop_pct), 2)
                action.take_profit = round(fresh * (1 + target_pct), 2)
                print(f"  🔄 {action.ticker}: refreshed BUY price ${old_price:.2f} → ${fresh:.2f} "
                      f"({action.shares} shares, stop ${action.stop_loss:.2f}, target ${action.take_profit:.2f})")
            else:
                # For sells, just update the price — no stop/target to rescale
                action.price = round(fresh, 4)
                print(f"  🔄 {action.ticker}: refreshed SELL price ${old_price:.2f} → ${fresh:.2f}")

    # Drop ANY action (H4: sells included) that didn't get a confirmed live
    # price. A blocked protective sell is alerted so a human can act — filling
    # it at a stale price wouldn't protect anything, it would just record a
    # fictional price in the ledger.
    before = len(actions_to_execute)
    blocked_sells = []
    for r in actions_to_execute:
        if str(r.original.proposal_id or "") not in confirmed_price_ids:
            proposal_id = str(r.original.proposal_id or "")
            reason = price_rejection_reason.get(proposal_id) or (
                "bad price data"
                if r.original.ticker in bad_data_tickers
                else "no trustworthy observed one-minute price"
            )
            retryable = proposal_id in temporary_price_ids
            # Decision drift already has its own terminal record with a more
            # precise stage; avoid emitting a second generic price drop.
            if not any(
                str(drop.get("proposal_id") or "") == proposal_id
                and drop.get("dropped_at") == "decision_drift"
                for drop in dropped_actions
            ):
                dropped_actions.append({
                    "ticker": r.original.ticker,
                    "action_type": r.original.action_type,
                    "shares": r.original.shares,
                    "reason": reason,
                    "proposal_id": r.original.proposal_id,
                    "dropped_at": "price_validation",
                    "retryable": retryable,
                    "retry_reason": (
                        "TEMPORARY_PRICE_UNAVAILABLE" if retryable else None
                    ),
                })
            if retryable:
                retryable_proposal_ids.add(proposal_id)
            if r.original.action_type == "SELL":
                blocked_sells.append(f"{r.original.ticker} ({reason}; {r.original.reason})")
    actions_to_execute = [
        r for r in actions_to_execute
        if str(r.original.proposal_id or "") in confirmed_price_ids
    ]
    skipped = before - len(actions_to_execute)
    if skipped:
        print(f"  ⛔ Dropped {skipped} action(s) with no confirmed live price")
    if blocked_sells:
        try:
            from telegram_notifier import send_alert
            send_alert(
                f"[{portfolio_id}] SELL(s) BLOCKED on price validation — handle manually if protective:\n"
                + "\n".join(blocked_sells)
            )
        except Exception as _alert_exc:
            print(f"  [alert] delivery failed: {_alert_exc}")

    # ── Critical section: the FULL read-modify-write cycle runs under the
    # portfolio lock. Loading state before the lock and saving after it was
    # the 2026-07-05 lost-update bug: concurrent executes (or cron) rebuilt
    # positions.csv from stale state, last-writer-wins. Live fill-price
    # fetches above stay OUTSIDE the lock — but the state load (which also
    # batch-refreshes held-position prices) must happen inside it so cash
    # and held-share validation run against the true current books.
    #
    # A buy whose sector the analysis didn't know gets one Yahoo lookup. It
    # runs here, before the lock, with a deadline: it used to run inside the
    # book write, between the ledger row and positions.csv, with no timeout.
    _buy_sector_map = (analysis_result.get("portfolio_context", {}) or {}).get("sector_map", {}) or {}
    _prefetched_sectors = _lookup_blank_sectors(sorted({
        r.original.ticker for r in actions_to_execute
        if r.original.action_type == "BUY"
        and _sector_is_blank(_buy_sector_map.get(r.original.ticker, ""))
    }))
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)

        # Retry/idempotency guard: a proposal already linked to this trace in
        # the durable transaction ledger is complete, even if a process died
        # before it could shrink/consume the pending slot. Never replay it.
        existing_filled_ids: set[str] = set()
        if _trace_id and not state.transactions.empty:
            trace_rows = state.transactions
            if "source_trace_id" in trace_rows.columns:
                trace_rows = trace_rows[
                    trace_rows["source_trace_id"].astype(str) == _trace_id
                ]
            else:
                trace_rows = trace_rows.iloc[0:0]
            if "source_proposal_id" in trace_rows.columns:
                existing_filled_ids = {
                    str(value).strip()
                    for value in trace_rows["source_proposal_id"].tolist()
                    if str(value).strip()
                }
            if existing_filled_ids:
                from serialization import serialize as _serialize
                recovered = [_serialize(row) for row in trace_rows.to_dict("records")]
                _prior_transactions = _dedupe_records(
                    _prior_transactions + recovered, "transaction_id"
                )
                # A stale claimed payload can reach price validation before the
                # durable-ledger guard runs. Once the ledger proves a proposal
                # filled, discard any provisional price/constraint drop for it:
                # the final trace and journal must never call one proposal both
                # filled and dropped.
                dropped_actions = [
                    drop for drop in dropped_actions
                    if str(drop.get("proposal_id") or "") not in existing_filled_ids
                ]
                actions_to_execute = [
                    reviewed for reviewed in actions_to_execute
                    if str(reviewed.original.proposal_id or "")
                    not in existing_filled_ids
                ]
                print(
                    f"  ↪️  Retry guard: {len(existing_filled_ids)} proposal(s) "
                    "already filled for this trace; not replayed"
                )

        print(f"\n{'='*60}")
        print("EXECUTING APPROVED ACTIONS")
        print(f"{'='*60}\n")

        # Re-run the exact analyze-time portfolio engine against the locked,
        # current book and fresh execution prices.  The approved share count is
        # an immutable ceiling: a changed book may shrink/reject, never enlarge.
        from data_files import load_config as _limit_load
        from portfolio_config import constraint_policy_from_config
        from portfolio_constraint_bridge import apply_constraints
        _limit_cfg = _limit_load(portfolio_id) or {}
        _constraint_result = apply_constraints(
            policy=constraint_policy_from_config(_limit_cfg),
            state=state,
            actions=actions_to_execute,
            sector_map=(analysis_result.get("portfolio_context", {}) or {}).get(
                "sector_map", {}
            ),
            execution_recheck=True,
        )
        temporarily_unpriced_sells = [
            reviewed for reviewed in (approved + modified)
            if str(reviewed.original.proposal_id or "") in temporary_price_ids
            and reviewed.original.action_type == "SELL"
        ]
        for _drop in _constraint_result.drops:
            _reason = ", ".join(_drop.reason_codes) or "CONSTRAINT_REJECTED"
            _dependent_retry = bool(
                _drop.action_type == "BUY"
                and temporarily_unpriced_sells
                and set(_drop.reason_codes).intersection(_SELL_DEPENDENT_CONSTRAINTS)
            )
            if _dependent_retry:
                retryable_proposal_ids.add(_drop.proposal_id)
                print(
                    f"  ⏸️  Retaining {_drop.action_type} {_drop.ticker}: {_reason} "
                    "depends on temporarily unpriced sell(s)"
                )
            else:
                print(f"  ⏭️  Skipping {_drop.action_type} {_drop.ticker}: {_reason}")
            dropped_actions.append({
                "ticker": _drop.ticker,
                "action_type": _drop.action_type,
                "shares": _drop.requested_shares,
                "reason": f"constraint engine: {_reason}",
                "proposal_id": _drop.proposal_id,
                "dropped_at": "portfolio_constraints",
                "reason_codes": list(_drop.reason_codes),
                "retryable": _dependent_retry,
                "retry_reason": (
                    "DEPENDENT_ON_RETRYABLE_SELLS" if _dependent_retry else None
                ),
            })
        for _decision in _constraint_result.report.decisions:
            if (_decision.outcome.value == "RESIZE"
                    and _decision.authorized_shares != _decision.requested_shares):
                print(
                    f"  ⚠️  {_decision.proposal.ticker}: Capping shares "
                    f"{_decision.requested_shares} → {_decision.authorized_shares} "
                    f"({', '.join(r.value for r in _decision.reason_codes)})"
                )
        actions_to_execute = list(_constraint_result.actions)

        # Sort: sells first so freed cash is available for transaction writes.
        actions_to_execute.sort(key=lambda r: 0 if r.original.action_type == "SELL" else 1)

        # Build transactions with running cash validation — one clean pass
        available_cash = state.cash
        validated = []  # list of (reviewed, tx) pairs that passed cash check

        for reviewed in actions_to_execute:
            action = reviewed.original
            shares = reviewed.modified_shares or action.shares
            stop_loss = reviewed.modified_stop or action.stop_loss
            take_profit = reviewed.modified_target or action.take_profit

            if action.action_type == "SELL":
                # Cap to the holding BEFORE the ledger row exists. The engine
                # above already caps; this backstop used to run after the row
                # was written, so the ledger could book (and credit cash for)
                # more shares than the position lost. Unheld names are left to
                # the phantom-sell guard below.
                _held = state.positions.loc[state.positions["ticker"] == action.ticker, "shares"] \
                    if not state.positions.empty else ()
                if len(_held) and 0 < int(_held.iloc[0]) < shares:
                    print(f"  ⚠️  {action.ticker}: capping sell {shares} → {int(_held.iloc[0])} (held)")
                    shares = int(_held.iloc[0])
                available_cash += shares * action.price
            else:
                # BUY: reject micro-positions (AI may modify shares to tiny numbers)
                min_notional = max(action.price * 5, 250.0)  # at least 5 shares or $250
                if shares * action.price < min_notional:
                    print(f"  ⏭️  Skipping BUY {action.ticker}: position too small ({shares} shares = ${shares * action.price:.0f} < ${min_notional:.0f} minimum)")
                    dropped_actions.append({"ticker": action.ticker, "reason": "position too small",
                                             "proposal_id": action.proposal_id, "dropped_at": "size_floor",
                                             "retryable": False})
                    continue
                # BUY: cap to what cash can afford
                if action.price > 0:
                    max_affordable = int(available_cash / action.price)
                else:
                    max_affordable = 0
                if max_affordable < 1:
                    _cash_retry = bool(temporarily_unpriced_sells)
                    print(
                        f"  {'⏸️  Retaining' if _cash_retry else '⏭️  Skipping'} "
                        f"BUY {action.ticker}: insufficient cash (need "
                        f"${shares * action.price:,.0f}, have ${available_cash:,.0f})"
                    )
                    dropped_actions.append({"ticker": action.ticker, "reason": "insufficient cash",
                                             "proposal_id": action.proposal_id, "dropped_at": "cash",
                                             "retryable": _cash_retry,
                                             "retry_reason": (
                                                 "DEPENDENT_ON_RETRYABLE_SELLS"
                                                 if _cash_retry else None
                                             )})
                    if _cash_retry:
                        retryable_proposal_ids.add(str(action.proposal_id or ""))
                    continue
                if shares > max_affordable:
                    print(f"  ⚠️  {action.ticker}: Capping shares {shares} → {max_affordable} (cash constraint)")
                    shares = max_affordable
                available_cash -= shares * action.price

            # Apply the (default-off) slippage model to the booked fill price.
            _booked_price = action.price
            if _slippage_bps:
                _adj = _slippage_bps / 10000.0
                _booked_price = action.price * (1 + _adj) if action.action_type == "BUY" \
                    else action.price * (1 - _adj)

            # Build trade rationale JSON so the UI can display "why was this trade made"
            _fs = action.factor_scores or {}
            _top_factors = sorted(
                [{"name": k, "score": round(float(v), 1)} for k, v in _fs.items() if k != "composite"],
                key=lambda x: x["score"], reverse=True
            )[:3]
            _ai_decision = reviewed.decision.value if hasattr(reviewed.decision, "value") else str(reviewed.decision)
            _trade_rationale = json.dumps({
                "ai_decision": _ai_decision,
                "ai_confidence": (
                    round(float(reviewed.confidence), 3)
                    if reviewed.confidence is not None else None
                ),
                "ai_reasoning": (reviewed.ai_reasoning or "")[:500],
                "mandate_fit": action.mandate_fit,
                "ai_model": getattr(reviewed, "ai_model", None) or "",
                "quant_reason": action.reason or "",
                "regime": action.regime or "",
                "top_factors": _top_factors,
                "fill_price_source": (
                    quote_sources.get(action.ticker, "") if _off_session else
                    "public.com" if action.ticker in public_tickers else
                    "yfinance"
                ),
                "fill_quote_at": (
                    quote_times.get(action.ticker, "") if _off_session else ""
                ),
                "fill_quote_age_seconds": (
                    (quote_provenance.get(action.ticker) or {}).get("age_seconds")
                    if _off_session else None
                ),
                "fill_quote_session": (
                    (quote_provenance.get(action.ticker) or {}).get("quote_session")
                    if _off_session else "OPEN"
                ),
                "fill_quote_is_live": (
                    (quote_provenance.get(action.ticker) or {}).get("is_live")
                    if _off_session else True
                ),
                "fill_quote_policy": (
                    (quote_provenance.get(action.ticker) or {}).get("policy")
                    if _off_session else "live_cross_checked"
                ),
            })

            tx = {
                "transaction_id": str(uuid.uuid4())[:8],
                "date": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                "ticker": action.ticker,
                "action": action.action_type,
                "shares": shares,
                "price": round(_booked_price, 2),
                "decision_price": round(decision_prices.get(action.proposal_id or action.ticker, action.price), 2),
                "total_value": round(shares * _booked_price, 2),
                "stop_loss": round(stop_loss, 2) if action.action_type == "BUY" else "",
                "take_profit": round(take_profit, 2) if action.action_type == "BUY" else "",
                # OFF-SESSION plus the rationale source/timestamp distinguish
                # a fresh extended quote from a closed-market last observation.
                # Daily bars are forbidden as fills on both paths.
                "reason": ("SIGNAL" if action.action_type == "BUY" else (
                    "STOP_LOSS" if "STOP LOSS" in action.reason else
                    "TAKE_PROFIT" if "TAKE PROFIT" in action.reason else
                    "STOP_LOSS" if "QUALITY DEGRADATION" in action.reason else
                    "MANUAL" if "MANUAL" in action.reason else "INTELLIGENCE"
                )) + (f" [OFF-SESSION {_market_status}]" if _off_session else ""),
                "regime_at_entry": action.regime if action.action_type == "BUY" else "",
                "composite_score": action.quant_score if action.action_type == "BUY" else "",
                "factor_scores": json.dumps(action.factor_scores) if action.action_type == "BUY" else "",
                "signal_rank": "",
                "trade_rationale": _trade_rationale,
                # Decision Trace linkage — preserved on every transaction so the UI
                # can deep-link from a transaction back to its decision tree.
                "source_proposal_id": action.proposal_id or "",
                "source_trace_id": _trace_id,
            }
            validated.append((reviewed, tx))

        # Filter out sells for tickers not actually held (prevents phantom cash)
        held_tickers = set(state.positions["ticker"].tolist()) if not state.positions.empty else set()
        phantom_sells = [tx["ticker"] for r, tx in validated
                         if r.original.action_type == "SELL" and tx["ticker"] not in held_tickers]
        if phantom_sells:
            print(f"  ⚠️  [Guard] Blocked phantom sells for unheld tickers: {phantom_sells}")
            # Lookup proposal_ids for phantom-sold tickers from the validated list
            _phantom_proposal_lookup = {tx["ticker"]: r.original.proposal_id for r, tx in validated}
            for ticker in phantom_sells:
                dropped_actions.append({"ticker": ticker, "reason": "not held (phantom sell blocked)",
                                         "proposal_id": _phantom_proposal_lookup.get(ticker),
                                         "dropped_at": "phantom_sell_guard"})
        validated = [
            (r, tx) for r, tx in validated
            if r.original.action_type != "SELL" or tx["ticker"] in held_tickers
        ]
        transactions = [tx for _, tx in validated]

        # Save sells first so cash is updated before buy validation runs
        sell_pairs = [(r, tx) for r, tx in validated if r.original.action_type == "SELL"]
        buy_pairs  = [(r, tx) for r, tx in validated if r.original.action_type == "BUY"]

        # All writes from here through save_positions are wrapped in a single
        # rollback guard (Fix 3). If any write raises mid-flight, we restore the
        # original CSV files to their pre-execute state. Without this, a failure
        # between save_transactions_batch and save_positions would leave the books
        # divergent — transactions logged but positions not updated.
        with _atomic_state_writes(portfolio_id):
            if sell_pairs:
                state = save_transactions_batch(state, [tx for _, tx in sell_pairs])
            if buy_pairs:
                state = save_transactions_batch(state, [tx for _, tx in buy_pairs])

            # Now update positions and print results
            for reviewed, tx in validated:
                action = reviewed.original
                shares = tx["shares"]

                if action.action_type == "BUY":
                    ticker_sector = _buy_sector_map.get(action.ticker, "")
                    # Blank sectors were resolved before the lock (see
                    # _lookup_blank_sectors); a failed or slow lookup keeps the
                    # blank, exactly as the old inline fallback did.
                    if _sector_is_blank(ticker_sector):
                        ticker_sector = _prefetched_sectors.get(action.ticker, ticker_sector)
                    state = update_position(state, action.ticker, shares, action.price,
                                            tx["stop_loss"], tx["take_profit"],
                                            sector=ticker_sector)
                elif action.action_type == "SELL":
                    pos_row = state.positions[state.positions["ticker"] == action.ticker]
                    if pos_row.empty:
                        print(f"  ⚠️  Skipping sell {action.ticker}: not in positions")
                        dropped_actions.append({"ticker": action.ticker, "reason": "not in positions",
                                                 "proposal_id": action.proposal_id,
                                                 "dropped_at": "position_lookup"})
                        continue
                    held_shares = int(pos_row["shares"].iloc[0])
                    if shares > held_shares:
                        print(f"  ⚠️  {action.ticker}: capping sell {shares} → {held_shares} (held)")
                        shares = held_shares
                    if shares < held_shares:
                        # Partial sell: reduce shares, keep avg_cost_basis unchanged
                        df = state.positions.copy()
                        idx = df[df["ticker"] == action.ticker].index[0]
                        remaining = held_shares - shares
                        cost = df.at[idx, "avg_cost_basis"]
                        df.at[idx, "shares"] = remaining
                        df.at[idx, "market_value"] = round(remaining * action.price, 2)
                        df.at[idx, "current_price"] = action.price
                        df.at[idx, "unrealized_pnl"] = round(remaining * (action.price - cost), 2)
                        df.at[idx, "unrealized_pnl_pct"] = round((action.price - cost) / cost * 100 if cost > 0 else 0, 2)
                        positions_value = float(df["market_value"].sum())
                        from dataclasses import replace as _replace
                        state = _replace(state, positions=df, positions_value=positions_value,
                                         total_equity=positions_value + state.cash,
                                         num_positions=len(df))
                    else:
                        state = remove_position(state, action.ticker)

                mod_note = " (MODIFIED)" if reviewed.decision == ReviewDecision.MODIFY else ""
                print(f"  ✅ {action.action_type} {action.ticker}: {shares} shares @ ${action.price:.2f}{mod_note}")
                print(f"     AI: {reviewed.ai_reasoning}")

            save_positions(state)

        # The canonical CSV persists these facts inside ``trade_rationale``.
        # Add the parsed object to the API/trace result only after the DataFrame
        # write so no ad-hoc ledger column is created.
        if _off_session:
            for tx in transactions:
                tx["quote_provenance"] = quote_provenance.get(tx.get("ticker"))

    # Ledger↔positions reconciliation immediately after the writes (P0): the
    # 2026-06-29 double-execute sat invisible for 6 days. Divergence here means
    # the books just corrupted — alert loudly, don't fail the response (the
    # trades DID happen; the operator needs to reconcile, not retry).
    try:
        from verify_ledger import verify_portfolio as _verify_portfolio
        _problems = _verify_portfolio(portfolio_id) if portfolio_id else []
        if _problems:
            print(f"  🚨 LEDGER DIVERGENCE after execute: {_problems}")
            try:
                from telegram_notifier import send_alert
                send_alert(
                    f"[{portfolio_id}] LEDGER DIVERGENCE detected right after execute — "
                    f"books need manual reconciliation:\n" + "\n".join(_problems[:10])
                )
            except Exception as _alert_exc:
                print(f"  [alert] delivery failed: {_alert_exc}")
    except Exception as _verify_exc:
        print(f"  [verify] post-execute reconciliation failed to run: {_verify_exc}")

    # Generate post-mortems for sells
    sell_data = sell_pairs
    if sell_data:
        print("\n  Generating post-mortems...")
        try:
            analyzer = PostMortemAnalyzer()
            for reviewed, sell_tx in sell_data:
                ticker = sell_tx["ticker"]
                buy_txns = state.transactions[
                    (state.transactions["ticker"] == ticker) &
                    (state.transactions["action"] == "BUY")
                ]
                if not buy_txns.empty:
                    buy_txn = buy_txns.iloc[-1].to_dict()
                    # Weighted-average cost across all buys (audit 11.5) — not the
                    # last buy's price, which mis-attributes P&L on multi-buy names.
                    try:
                        _sh = buy_txns["shares"].astype(float)
                        _px = buy_txns["price"].astype(float)
                        _avg_cost = float((_sh * _px).sum() / _sh.sum()) if _sh.sum() > 0 else None
                    except Exception:
                        _avg_cost = None
                    pm = analyzer.analyze_trade(sell_tx, buy_txn,
                                                analysis_result.get("regime", "UNKNOWN"),
                                                avg_cost=_avg_cost)
                    save_post_mortem(pm, portfolio_id=portfolio_id)
                    print(f"    📝 {ticker}: {pm.summary}")
        except Exception as e:
            print(f"    [warn] Post-mortem generation failed: {e}")

    completed_transactions = _dedupe_records(
        _prior_transactions + transactions, "transaction_id"
    )
    completed_proposal_ids = {
        str(tx.get("source_proposal_id") or "") for tx in completed_transactions
        if tx.get("source_proposal_id")
    }
    retryable_proposal_ids.difference_update(completed_proposal_ids)
    terminal_drops = _dedupe_records(
        _prior_terminal_drops
        + [drop for drop in dropped_actions if not drop.get("retryable")],
        "proposal_id", "dropped_at", "reason",
    )
    retryable = bool(retryable_proposal_ids)
    _execution_progress = {
        "approved_proposals": _evaluation_approved,
        "user_rejected_proposals": _evaluation_rejected,
        "completed_transactions": completed_transactions,
        "terminal_drops": terminal_drops,
        "attempts": int(_prior_progress.get("attempts") or 0) + 1,
    }

    if retryable:
        print(
            f"\n⏸ Executed {len(transactions)} action(s) this attempt; "
            f"{len(retryable_proposal_ids)} proposal(s) remain available to retry"
        )
    elif transactions:
        print(f"\n✅ Executed {len(transactions)} action(s)")
    else:
        print("\n⚠️  Zero actions executed")

    # ─── Periodic Factor Weight Learning ─────────────────────────────────────
    # Apply learned weight adjustments to config after executing trades.
    # Only triggers when there are enough completed trades (threshold enforced
    # inside apply_weight_adjustments → suggest_weight_adjustments → min_trades).
    try:
        if (state.config.get("memory_enabled", True)
                and (state.config.get("learning", {}) or {}).get("enabled", True)
                and sell_pairs):
            # New sells create new post-mortems — good time to re-evaluate weights
            _apply_weight_adjustments(portfolio_id=portfolio_id)
    except Exception as e:
        print(f"  [factor_learning] Weight adjustment skipped: {e}")

    # ─── Post-Execute Opus Reflection (self-curating observation memory) ──────
    try:
        if portfolio_id and state.config.get("memory_enabled", True) and transactions:
            from reflection import run_reflection
            from recent_trades import get_recent_trade_details
            _refl_regime = ""
            for _t in transactions:
                _refl_regime = _t.get("regime_at_entry") or ""
                if _refl_regime:
                    break
            _recent = get_recent_trade_details(portfolio_id, limit=15)
            if _recent:
                run_reflection(portfolio_id, _refl_regime or "UNKNOWN", _recent)
    except Exception as e:
        print(f"  [reflection] Skipped (non-fatal): {e}")

    executed_buys = len([t for t in transactions if t["action"] == "BUY"])
    executed_sells = len([t for t in transactions if t["action"] == "SELL"])

    # Write pipeline status for watchdog/health monitoring
    try:
        status_dir = Path(
            os.environ.get("MCR_DATA_DIR")
            or (Path(__file__).parent.parent / "data")
        ) / "pipeline_status"
        status_dir.mkdir(exist_ok=True)
        status_file = status_dir / f"{portfolio_id or 'default'}.json"
        import json as _json
        status = {
            "timestamp": datetime.now().isoformat(),
            "portfolio_id": portfolio_id or "default",
            "ai_mode": analysis_result.get("ai_mode", "unknown"),
            "proposed": {"buys": proposed_buys, "sells": proposed_sells},
            "executed": {"buys": executed_buys, "sells": executed_sells},
            "dropped": dropped_actions,
            "lifecycle": "RETRYABLE" if retryable else "TERMINAL",
            "retryable_proposal_ids": sorted(retryable_proposal_ids),
        }
        status_file.write_text(_json.dumps(status, indent=2))
    except Exception as e:
        print(f"  [pipeline_status] Write failed (non-fatal): {e}")

    # Decision Trace continuity: attach the ExecuteStep to the originating
    # analyze trace. Non-fatal if the trace file is missing (e.g. legacy
    # .last_analysis.json predates tracing) — execute proceeds normally.
    if _trace_id and portfolio_id:
        try:
            from decision_trace import (
                attach_execute_step as _attach_exec,
                ExecuteStep as _ExecStep,
            )
            _txns_written = [
                {
                    "proposal_id": tx.get("source_proposal_id") or "",
                    "transaction_id": tx.get("transaction_id"),
                    "ticker": tx.get("ticker"),
                    "action": tx.get("action"),
                    "shares": tx.get("shares"),
                    "price": tx.get("price"),
                    "decision_price": tx.get("decision_price"),
                    "fill_price_source": (
                        quote_sources.get(tx.get("ticker"), "") if _off_session else
                        "public.com" if tx.get("ticker") in public_tickers else
                        "yfinance"
                    ),
                    "fill_quote_at": (
                        quote_times.get(tx.get("ticker"), "") if _off_session else ""
                    ),
                    "quote_provenance": tx.get("quote_provenance"),
                }
                for tx in transactions
            ]
            _proposal_ids = [
                proposal["proposal_id"] for proposal in _current_approved
                if proposal.get("proposal_id")
            ]
            _attach_exec(
                portfolio_id=portfolio_id,
                trace_id=_trace_id,
                step=_ExecStep(
                    step_name="execute",
                    started_at=_exec_started_at,
                    duration_ms=int((time.time() - _exec_start) * 1000),
                    proposal_ids_processed=_proposal_ids,
                    transactions_written=_txns_written,
                    # While a retry is pending, top-level drops describe the
                    # current attempt. At terminal resolution they become the
                    # cumulative permanent drops; historical temporary misses
                    # remain available in ``attempts`` only.
                    drops=dropped_actions if retryable else terminal_drops,
                ),
            )
        except Exception as _trace_err:
            print(f"  [Trace] Failed to attach execute step (non-fatal): {_trace_err}")

    # Evaluation execution facts and cycle closure are terminal-only. A partial
    # retry cannot emit a DROP now and a FILL later under the same stable event
    # identity, nor may its post-execution cohort freeze an intermediate book.
    # The retry slot carries cumulative durable fills until the cycle resolves.
    if _trace_id and portfolio_id and not retryable:
        try:
            from evaluation_runtime import (
                record_cycle_closed,
                record_execution,
                record_human_decisions,
            )
            _evaluation_at = datetime.now().astimezone().isoformat(timespec="seconds")
            _human_proposals = list(_evaluation_approved) + [
                {
                    "proposal_id": rejected.get("proposal_id"),
                    "ticker": rejected.get("ticker"),
                    "action_type": rejected.get("action_type"),
                }
                for rejected in _evaluation_rejected
            ]
            record_human_decisions(
                portfolio_id=portfolio_id,
                trace_id=_trace_id,
                occurred_at=_evaluation_at,
                proposals=_human_proposals,
                selected_proposal_ids=[
                    str(proposal["proposal_id"]) for proposal in _evaluation_approved
                ],
                source="execute_approved_actions",
            )
            record_execution(
                portfolio_id=portfolio_id,
                trace_id=_trace_id,
                occurred_at=_evaluation_at,
                approved_proposals=_evaluation_approved,
                drops=terminal_drops,
                transactions=completed_transactions,
                post_state=state,
            )
            filled_proposal_ids = {
                str(tx.get("source_proposal_id") or "")
                for tx in completed_transactions
                if tx.get("source_proposal_id")
            }
            approved_proposal_ids = {
                str(proposal.get("proposal_id") or "")
                for proposal in _evaluation_approved
                if proposal.get("proposal_id")
            }
            if approved_proposal_ids and filled_proposal_ids == approved_proposal_ids:
                _evaluation_disposition = "FILLED"
            elif completed_transactions:
                _evaluation_disposition = "PARTIALLY_FILLED"
            elif _evaluation_rejected and not _evaluation_approved:
                _evaluation_disposition = "OPERATOR_REJECTED"
            else:
                _evaluation_disposition = "EXECUTION_DROPPED"
            record_cycle_closed(
                portfolio_id=portfolio_id,
                trace_id=_trace_id,
                occurred_at=_evaluation_at,
                disposition=_evaluation_disposition,
                decision_origin=(
                    "system_fallback"
                    if analysis_result.get("ai_mode") == "mechanical_fallback"
                    else "ai_model"
                ),
            )
        except Exception as _evaluation_exc:
            logging.exception(
                "EVALUATION TELEMETRY FAILURE after durable execution; trades remain "
                "committed: %s", _evaluation_exc,
            )

    # ─── Journal finalization (contract 2) ───────────────────────────────────
    # Runs AFTER and OUTSIDE the atomic book writes: trades are already durable
    # in transactions.csv, and a journal failure must never roll one back. On
    # failure the cycle's facts land in journal_pending/<trace_id>.json and
    # journal.md keeps its prior content.
    # OPERATOR_REJECTION: the human unchecked everything and nothing filled.
    # That veto is recorded in the trace and stays there — it must not replace
    # canonical working memory with a plan that never executed.
    if not state.config.get("journal_enabled", True):
        print("  [journal] disabled for this desk — no journal state written")
    elif retryable:
        print(
            "  [journal] cycle remains open — retryable proposals retained; "
            "journal finalization deferred"
        )
    elif _evaluation_rejected and not _evaluation_approved:
        print("  [journal] operator vetoed every action — journal left unchanged "
              "(veto recorded in the decision trace)")
    else:
        finalize_cycle_journal(analysis_result, portfolio_id,
                               transactions=completed_transactions,
                               drops=terminal_drops)

    message = (
        f"{len(transactions)} trade(s) executed this attempt; "
        f"{len(retryable_proposal_ids)} proposal(s) remain available to retry."
        if retryable else
        f"{len(transactions)} trade(s) executed; batch reached a terminal outcome."
    )
    result = {
        "executed": len(transactions),
        "completed": len(completed_transactions),
        "transactions": transactions,
        "trace_id": _trace_id or None,
        "retryable": retryable,
        "terminal": not retryable,
        "retryable_proposal_ids": sorted(retryable_proposal_ids),
        "message": message,
        "execution_summary": {
            "proposed": {"buys": proposed_buys, "sells": proposed_sells},
            "executed": {"buys": executed_buys, "sells": executed_sells},
            "completed": {
                "buys": len([t for t in completed_transactions if t.get("action") == "BUY"]),
                "sells": len([t for t in completed_transactions if t.get("action") == "SELL"]),
            },
            "dropped": dropped_actions,
            "ai_mode": analysis_result.get("ai_mode", "unknown"),
        },
    }
    if retryable:
        # Internal handoff to analysis_service; it is removed before the API
        # response and persisted only inside the retained pending slot.
        result["_execution_progress"] = _execution_progress
    return result


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Unified Analysis Engine")
    parser.add_argument("--execute", action="store_true", help="Execute approved actions")
    parser.add_argument("--dry-run", action="store_true", help="Show recommendations without executing")
    parser.add_argument("--portfolio", default=None, help="Portfolio ID (default: registry default)")
    args = parser.parse_args()

    result = run_unified_analysis(dry_run=not args.execute, portfolio_id=args.portfolio)

    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")
    print(f"Total Proposed: {result['summary']['total_proposed']}")
    print(f"Approved: {result['summary']['approved']}")
    print(f"Modified: {result['summary']['modified']}")
    print(f"Vetoed: {result['summary']['vetoed']}")
    print(f"Can Execute: {result['summary']['can_execute']}")

    if args.execute and result['summary']['can_execute']:
        execute_approved_actions(result, portfolio_id=args.portfolio)
