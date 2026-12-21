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

from stock_scorer import StockScorer
from market_regime import PM_VIEW_TREND_WEATHER, pm_view, regime_enabled
from enhanced_structures import ProposedAction
from analytics import PortfolioAnalytics
from ai_review import ReviewDecision
from pm_contract import ACTION as _PM_ACTION_SCHEMA
from post_mortem import PostMortemAnalyzer, save_post_mortem
from factor_learning import FactorLearner  # kept for Intelligence Panel read-only use
from bayesian_weights import update_weights_for_portfolio as _apply_weight_adjustments
from contextlib import contextmanager
from dataclasses import dataclass, field as dataclass_field
from data_files import (
    get_daily_snapshots_file,
    get_positions_file,
    get_transactions_file,
)
from portfolio_state import (
    load_portfolio_state,
    save_transactions_batch,
    update_position,
    remove_position,
    save_positions,
    protective_sells_on_crash_days,
)
from price_layer import (
    fetch_extended_hours_prices,
    fetch_last_observed_prices,
    fetch_prices_batch,
    live_quotes,
    live_quotes_available,
)
from price_sanity import (
    FILL_CROSS_SOURCE_TOLERANCE,
    crash_move_is_plausible,
    crash_quote_confirmed,
    fill_move_below_band,
    fill_move_out_of_band,
    fill_source_disagreement,
    fill_sources_agree,
)

# Importing public_quotes here used to load .env as a side effect; the layer
# imports it later, so keep the load at this point in the import order.
from dotenv import load_dotenv
load_dotenv()

from logging_setup import get_logger as _get_diag_logger
from pandas_compat import as_text, set_cell
_diag = _get_diag_logger(__name__)
# The PM contract's per-action reasoning limit: what is stored must be able to
# hold everything the contract lets the PM write (the old [:500] cut a thesis
# mid-sentence).
_PM_REASONING_MAX_CHARS = _PM_ACTION_SCHEMA["reasoning"]["maxLength"]
from risk_layer import RiskLayer
from stock_discovery import prewarm_info_for_tickers
from data_files import get_watchlist_file
from trade_analyzer import TradeAnalyzer
from ai_allocator import presented_candidates_for, run_ai_allocation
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


def _blank_fundamental_factors(score) -> list[str]:
    """Factor-score names whose whole category had no data (50 is a placeholder)."""
    return [name for name, real in (
        ("earnings_growth_score", getattr(score, "earnings_real", True)),
        ("quality_score", getattr(score, "quality_real", True))) if not real]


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
    """Build a ticker→sector dict from positions CSV, watchlist, then the cache.

    Real-sector wins over blank/Unknown regardless of source. Previously,
    positions.csv always won — meaning a position stamped with `""` or
    `"Unknown"` at buy time could never be healed even if a later scan
    populated the watchlist with the correct sector. Now the watchlist
    fills in any gap left by the positions file.

    A held name still without a real sector after both is looked up in the
    local metadata cache (read-only: no network, no write to positions.csv). A
    post-IPO buy can be stamped blank because Yahoo had not classified it yet,
    and once it leaves the watchlist nothing else would ever name its sector:
    MAX's 2026-12-01 brief showed ANT, 10.4% of the book, as "Unknown" and
    understated Technology exposure.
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

    if not state.positions.empty and "ticker" in state.positions.columns:
        unresolved = sorted({
            str(t).strip().upper() for t in state.positions["ticker"]
            if not _is_real(sector_map.get(t, ""))
        })
        if unresolved:
            try:
                import metadata_cache
                resolved = metadata_cache.resolve(unresolved).resolved
                for t in state.positions["ticker"]:
                    sector = resolved.get(str(t).strip().upper())
                    if sector and not _is_real(sector_map.get(t, "")):
                        sector_map[t] = sector
            except Exception as e:
                _diag.warning("failed to fill held-name sectors from the "
                              "metadata cache: %s", e)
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
        _diag.warning("scoring bars: store read failed for %d tickers, scoring "
                      "from network: %s", len(tickers), e)
        return {}
    if got is None:
        return {}
    frames = {t: frame.tail(sessions) for t, frame in got["frames"].items()}
    print(f"  Store bars: {len(frames)}/{len(tickers)} candidates from the local store "
          f"({len(tickers) - len(frames)} fetched from network)")
    return frames


_DECISION_PRINT_BATCH = 50


def _count_prints_from_this_premarket(quote_times) -> int:
    """How many observed-print timestamps fall in today's pre-market session.

    Before the open the latest observed print can be this morning's trade or
    the prior session's last print (an after-hours trade or the closing
    minute); the summary says which, so 'last observed print' is not read as
    'pre-market quote'.
    """
    from data_freshness import market_status

    today = datetime.now(tz=ZoneInfo("America/New_York")).date()
    count = 0
    for raw in quote_times:
        try:
            quote_at = datetime.fromisoformat(str(raw))
        except (TypeError, ValueError):
            continue
        if quote_at.tzinfo is None:
            quote_at = quote_at.replace(tzinfo=ZoneInfo("America/New_York"))
        quote_at = quote_at.astimezone(ZoneInfo("America/New_York"))
        if quote_at.date() == today and market_status(quote_at) == "PRE_MARKET":
            count += 1
    return count


def _refresh_ai_candidate_prices(scored_candidates: list) -> list:
    """Put a session-appropriate decision price in every AI candidate.

    Scan scores can remain useful for hours, but the price used to size a
    proposed trade cannot. During the regular session, candidates without a
    trustworthy current quote are removed rather than shown with an old price.
    Pre-market, after-hours, closed, and weekend analyses decide on the latest
    observed one-minute print, the price off-session execution falls back to
    when it has no fresh extended-hours quote, so the decision-drift guard only
    fires on a real move between analyze and commit. A candidate with no print
    keeps the last regular bar from scoring, labeled honestly: sparse
    extended-hours trading must not erase the PM's buy board.
    """
    if not scored_candidates:
        return scored_candidates

    from data_freshness import market_status

    status = market_status()
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    tickers = [str(c.get("ticker") or "").upper() for c in scored_candidates]

    if status in {"PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND"}:
        # 2026-10-22 JAKK: deciding at the $29.05 regular close while the
        # commit priced the $30.30 after-hours print made the drift guard drop
        # a trade whose price never moved between analyze and commit.
        # Parallel batches of 50, like the scan's prewarm. One 497-ticker
        # request (2026-10-24) hit the 20 s download bound: no candidate got a
        # print, and the stuck transport suppressed the macro downloads after
        # it. An empty batch is a throttle or a stuck transport, so stop rather
        # than amplify it; the rest keep their last regular bar.
        # 2026-12-01 MAX: PRE_MARKET still sent all 477 candidates in one
        # extended-hours request, which hit the same bound, and then dropped
        # every candidate for lacking a quote from the last five minutes. The
        # PM got an empty board twice. Before the open, the latest observed
        # print is this morning's pre-market trade when there is one, else the
        # prior session's last print: the price execution falls back to.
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
        this_session = ""
        if status == "PRE_MARKET":
            premarket = _count_prints_from_this_premarket(observed_at.values())
            this_session = f" ({premarket} from this pre-market session)"
        print(
            f"  Decision-price refresh ({status}): {repriced}/"
            f"{len(scored_candidates)} candidates at their last observed print"
            f"{this_session}, the rest at their last regular bar"
        )
        return scored_candidates

    trusted: dict[str, float] = {}
    source: dict[str, str] = {}
    quote_at: dict[str, str] = {}

    # OPEN: the regular session. The Yahoo batch and the Public.com
    # cross-check are independent network calls; run them together rather
    # than one after the other.
    from concurrent.futures import ThreadPoolExecutor
    pub_prices: dict[str, float] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        yf_future = pool.submit(fetch_prices_batch, tickers)
        pub_future = (
            pool.submit(live_quotes, tickers, session_status=status)
            if live_quotes_available(status) else None
        )
        yf_prices, _, _, _ = yf_future.result()
        if pub_future is not None:
            pub_prices, _ = pub_future.result()
    for ticker in tickers:
        yf_price = yf_prices.get(ticker)
        pub_price = pub_prices.get(ticker)
        if yf_price and yf_price > 0:
            if pub_price and pub_price > 0:
                if fill_sources_agree(pub_price, yf_price):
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

def _market_view_for(config: dict):
    """The desk's Trend and Risk-weather view, or None when the PM doesn't use it.

    Read only for a desk with the regime on and ``regime.pm_view`` at its
    default ``trend_weather``. An UNKNOWN view is returned as is (the prompt
    then leaves the market block out; the trace records why). Never raises.
    """
    if not regime_enabled(config) or pm_view(config) != PM_VIEW_TREND_WEATHER:
        return None
    try:
        from portfolio_state import get_cached_market_view
        return get_cached_market_view(config)
    except Exception as e:
        _diag.warning("market view for %s unavailable: %s",
                      config.get("benchmark_symbol"), e)
        return None


def _run_ai_driven_analysis(
    state,
    regime,
    stale_positions: dict,
    layer1_sell_actions: list,
    mode: str = "full",
    trace=None,
    effective_stops: dict | None = None,
    market_view=None,
    mission_view: dict | None = None,
    held_scores: dict | None = None,
    operator_plan: dict | None = None,
    operator_plan_error: str | None = None,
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
    # Real five-close moves from scoring, for the Analyze view only. Kept apart
    # from the candidate dicts so nothing here reaches the PM prompt.
    _candidate_moves: dict[str, float] = {}
    # Measured price trajectory per ticker (StockScore.price_facts): this
    # run's candidate scores, then the risk layer's re-score of the holdings.
    # Reaches the PM only through the desk's price_facts_prompt switch.
    _price_trajectories: dict[str, dict] = {}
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
            _diag.error("analyze %s: watchlist could not be loaded, so this run "
                        "scores no candidates: %s", state.portfolio_id, e)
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
                _diag.warning("analyze %s: fundamentals pre-warm failed: %s",
                              state.portfolio_id, e)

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
                    # Fundamentals blank (whole category, not one missing stat):
                    # the 50 in these scores is a placeholder. Carried so the
                    # PM prompt can say so; absent when real, like old rows.
                    _blank = _blank_fundamental_factors(s)
                    if _blank:
                        candidate["no_data_factors"] = _blank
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
                    _candidate_moves[s.ticker] = s.momentum_5d
                    if s.price_facts:
                        _price_trajectories[s.ticker] = s.price_facts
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
        from analysis_progress import cast_rows as _cast_rows, emit_stage as _emit
        _top = sorted(scored_candidates, key=lambda c: c.get("composite_score", 0), reverse=True)[:3]
        # Full cast for the Observatory sky: every candidate the PM will see,
        # with its real composite score and sector (when known).
        try:
            _smap = _build_sector_map(state)
        except Exception as _smap_exc:
            _diag.warning("analyze %s: progress sector map failed: %s",
                          state.portfolio_id, _smap_exc)
            _smap = {}
        # Count and cast what the PM will be shown (top 50, plus the tail or
        # the whole board when the desk opts in), not the whole scored board.
        _shown = presented_candidates_for(config, scored_candidates)
        _emit("scored",
              candidates=len(_shown),
              scored=len(scored_candidates),
              top=[{"ticker": c.get("ticker"), "score": round(float(c.get("composite_score", 0)), 1)}
                   for c in _top],
              cast=_cast_rows(_shown, _smap, _candidate_moves))
    except Exception as _emit_exc:
        _diag.warning("analyze %s: board progress update failed: %s",
                      state.portfolio_id, _emit_exc)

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
        _diag.warning("analyze %s: trade stats unavailable to the PM: %s", _portfolio_id, e)

    try:
        prompt_extras["portfolio_metrics"] = PortfolioAnalytics(portfolio_id=_portfolio_id).calculate_all_metrics()
    except Exception as e:
        _diag.warning("analyze %s: portfolio metrics unavailable to the PM: %s",
                      _portfolio_id, e)

    try:
        import pandas as _pd
        if not state.transactions.empty:
            buys = state.transactions[state.transactions["action"] == "BUY"]
            if not buys.empty:
                last_buy_date = _pd.to_datetime(buys["date"], format="mixed").max().date()
                prompt_extras["days_since_last_buy"] = (date.today() - last_buy_date).days
    except Exception as e:
        _diag.warning("analyze %s: days since last buy unavailable to the PM: %s",
                      _portfolio_id, e)

    try:
        summary = FactorLearner(portfolio_id=_portfolio_id).get_factor_summary()
        if summary.get("status") == "ok":
            prompt_extras["factor_summary"] = summary
    except Exception as e:
        _diag.warning("analyze %s: factor summary unavailable to the PM: %s", _portfolio_id, e)

    # DATA FRESHNESS (P1 manual-first): analyze can run at any hour on
    # any-age data — tell Claude exactly how old its inputs are.
    try:
        from data_freshness import build_freshness_context
        prompt_extras["data_freshness"] = build_freshness_context(_portfolio_id)
    except Exception as e:
        _diag.warning("analyze %s: data-freshness context unavailable to the PM: %s",
                      _portfolio_id, e)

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
    except Exception as _emit_exc:
        _diag.warning("analyze %s: stops progress update failed: %s",
                      _portfolio_id, _emit_exc)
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
        market_view=market_view,
        mission_view=mission_view,
        operator_plan=operator_plan,
        price_trajectories={
            **{
                str(ticker): score.price_facts
                for ticker, score in (held_scores or {}).items()
                if getattr(score, "price_facts", None)
            },
            **_price_trajectories,
        },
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
        # Read by execution to tell a protective sell (price at or below this
        # stop) from an ordinary one; see _is_protective_sell.
        "operative_stops": _operative_stops(state, effective_stops),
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

    # Counts the validator and constraint engine really produced: `modified` is accepted
    # proposals cut to a smaller size, `vetoed` is proposals dropped. `approved` is the
    # accepted proposals that went through as asked, so approved + modified is every
    # executable action. The executable list stays whole in `approved`.
    _modified_ids = set(getattr(_alloc, "modified_ids", ()) or ())
    _modified_n = sum(1 for r in approved if r.original.proposal_id in _modified_ids)
    _vetoed_n = sum(
        n for kind, n in (getattr(_alloc, "vetoed_by_type", {}) or {}).items()
        if mode == "full" or (mode == "buys_only") == (kind == "BUY")
    )
    result = {
        "proposed_actions": proposed_actions,
        "reviewed_actions": reviewed_actions,
        "approved": approved,
        "modified": [],
        "vetoed": [],
        "summary": {
            "total_proposed": len(proposed_actions),
            "approved": len(approved) - _modified_n,
            "modified": _modified_n,
            "vetoed": _vetoed_n,
            "can_execute": len(approved) > 0,
            # Marks counts the validator really produced. Cycles before 2026-12-20 wrote a fixed 0 for
            # modified and vetoed, which a reader cannot tell from a real 0.
            "counts_recorded": True,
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

    # Talk First. Without a plan (and without an unreadable plan file) none of
    # these keys is written, so the slot is what it was before plans existed.
    _plan_consumed = bool(operator_plan and _alloc.plan_consumed)
    if operator_plan or operator_plan_error:
        import talk_plan as _talk_plan
        result["steered"] = _plan_consumed
        if _plan_consumed:
            result["operator_plan"] = _talk_plan.plan_review(
                operator_plan, response=_alloc.plan_response,
                problem=_alloc.plan_response_problem,
                system_deps=_alloc.plan_system_departures,
                actions=[{"original": {"proposal_id": r.original.proposal_id,
                                       "ticker": r.original.ticker,
                                       "action_type": r.original.action_type}}
                         for r in approved])
            if "pending_journal" in result:
                result["pending_journal"]["steered"] = True
                result["pending_journal"]["operator_plan_id"] = operator_plan["plan_id"]
            if trace is not None:
                trace.steered = True
                trace.operator_plan_id = operator_plan["plan_id"]
        elif operator_plan:
            result["operator_plan"] = _talk_plan.not_used_review(
                operator_plan,
                _alloc.plan_response_problem
                if _alloc.ai_mode != "mechanical_fallback" and _alloc.plan_response_problem
                else "The PM call did not complete, so the plan was not used. "
                     "It is still waiting for the next Analyze.")
        else:
            result["operator_plan"] = _talk_plan.unreadable_review(operator_plan_error)

    if trace is not None:
        from decision_trace import ResultAssembleStep as _RAStep, save_trace as _save_trace
        trace.add_step(_RAStep(
            step_name="result_assemble",
            started_at=_dt.now().isoformat(),
            duration_ms=0,
            mode_filter=mode,
            approved_count=len(approved) - _modified_n,
            modified_count=_modified_n,
            vetoed_count=_vetoed_n,
            micro_position_dropped=[],
        ))
        trace.final_summary = result["summary"]
        try:
            _save_trace(trace)
            result["trace_id"] = trace.trace_id
        except Exception as _trace_err:
            # The result then carries no trace_id: execute's replay guard,
            # journal finalization and evaluation cannot link to this cycle.
            _diag.error("analyze %s: decision trace %s could not be saved; the "
                        "result has no trace_id: %s", state.portfolio_id,
                        trace.trace_id, _trace_err)
            # Execute refuses this result (Greg, 2026-11-03): without the
            # record it cannot guard against filling a proposal twice.
            result["decision_record_error"] = (
                f"{type(_trace_err).__name__}: {str(_trace_err)[:200]}")

    if _plan_consumed:
        # The plan has done its one run. Compare-and-swap: a plan approved while
        # this run was going stays active for the next one.
        import talk_plan as _talk_plan
        try:
            if not _talk_plan.retire(state.portfolio_id, operator_plan["plan_id"],
                                     trace_id=getattr(trace, "trace_id", None)):
                _diag.warning("analyze %s: plan %s was not retired: a newer plan was "
                              "approved during this run and stays active",
                              state.portfolio_id, operator_plan["plan_id"])
        except Exception as _retire_exc:
            _diag.error("analyze %s: plan %s steered this run but could not be retired, "
                        "so it is still active: %s", state.portfolio_id,
                        operator_plan["plan_id"], _retire_exc)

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


def run_unified_analysis(dry_run: bool = True, portfolio_id: str = None, mode: str = "full") -> dict:
    """
    Run the unified analysis pipeline for one AI-driven desk.

    Steps:
    1. Layer 1 risk management surfaces stop / take-profit sells (mechanical safety)
    2. The PM model allocates buys and sells in a single call
    3. The constraint engine validates the proposals

    MCR only runs AI-driven desks. A desk without ``ai_driven: true`` raises.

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
        _diag.warning("analyze %s: daily book backup failed: %s", portfolio_id, _bk_exc)

    # Single state load replaces 5 separate loads
    state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)
    try:
        from analysis_progress import emit_stage as _emit
        _emit("books_loaded",
              positions=state.num_positions,
              equity=round(state.total_equity, 2),
              cash=round(state.cash, 2),
              price_failures=len(state.price_failures or []),
              held=sorted(as_text(state.positions["ticker"]).tolist())[:60]
              if state.num_positions else [])
    except Exception as _emit_exc:
        _diag.warning("analyze %s: books progress update failed: %s",
                      portfolio_id, _emit_exc)
    config = state.config
    if not config.get("ai_driven"):
        raise ValueError(
            f"Portfolio {state.portfolio_id!r} is not ai_driven; MCR only runs "
            "AI-driven desks (the rule-based trading layers were removed)."
        )
    regime = state.regime
    market_view = _market_view_for(config)
    # Mission tracker (opt-in): this run writes any sprint transition it
    # observes, before the PM is asked. Off: {"enabled": False}, nothing read.
    from mission import observe_at_analyze
    mission_view = observe_at_analyze(state)

    print(f"Portfolio: ${state.total_equity:,.0f} | Cash: ${state.cash:,.0f} | Positions: {state.num_positions}")
    _view_line = ""
    if market_view is not None:
        _view_line = (f" | Trend: {market_view.trend} | Risk weather: {market_view.weather or 'UNKNOWN'}"
                      if market_view.ok else f" | Market view UNKNOWN ({market_view.reason})")
    print(f"Market Regime: {regime.value}{_view_line}")
    print()

    # Initialise decision trace. Every desk is AI-driven and gets full instrumentation.
    from decision_trace import (
        MarketViewStep as _MVStep, RegimeDetectionStep as _RDStep, new_trace as _new_trace,
    )
    trace = _new_trace(
        portfolio_id=state.portfolio_id,
        portfolio_name=str(config.get("strategy", {}).get("name", state.portfolio_id)),
        mode=mode,
        branch="ai_driven",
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
        position_size_factor=1.0,  # deprecated, kept for v56 trace compatibility
        cache_hit=True,  # _get_cached_regime_analysis path; cold-fetch is rare
    ))
    if market_view is not None:
        trace.add_step(_MVStep(
            step_name="market_view",
            started_at=trace.started_at,
            duration_ms=0,
            market_view=market_view.to_dict(),
        ))

    # Step 1: Layer 1 risk management (mechanical sell triggers).
    proposed_actions, layer1_output = _run_layer1_risk(config, state, regime, trace=trace)

    # The PM model allocates buys and sells in a single call. Layer 1 always
    # runs first as mechanical safety.
    print("=" * 60)
    print("AI-DRIVEN MODE — Claude allocates")
    print("=" * 60)
    # Talk First: the desk's active plan, if any, steers this run. Unreadable:
    # the run goes ahead unsteered and Trade Review says so first.
    operator_plan, operator_plan_error = None, None
    try:
        import talk_plan as _talk_plan
        operator_plan = _talk_plan.read_active(state.portfolio_id)
    except Exception as _plan_exc:
        operator_plan_error = str(_plan_exc)
        _diag.error("analyze %s: the active plan could not be read, so this run is "
                    "not steered: %s", state.portfolio_id, _plan_exc)
    return _run_ai_driven_analysis(
        operator_plan=operator_plan,
        operator_plan_error=operator_plan_error,
        state=state,
        regime=regime,
        stale_positions=state.stale_alerts,
        mission_view=mission_view,
        layer1_sell_actions=proposed_actions,  # contains Layer 1 sells only at this point
        mode=mode,
        trace=trace,
        market_view=market_view,
        # RiskLayer computes recommended_stop = max(fixed, trailing,
        # volatility, regime) per position, then this was historically
        # dropped on the floor. The model was shown positions.csv's FIXED
        # stop — the LOOSEST of the four — while the system enforces the
        # tightest. Every stop-related decision was made against a stop
        # that would never fire. Thread it through so the prompt and the
        # phantom-breach guard both use the operative stop.
        effective_stops=layer1_output.get("updated_stops") or {},
        # The risk layer's re-score of the holdings, for the opt-in price
        # facts on held positions (no extra fetch).
        held_scores=layer1_output.get("held_score_map") or {},
    )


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
            warnings=list(r.get("warnings") or []),
            exit_reason=r.get("exit_reason"),
        )
    return r  # already a ReviewedAction dataclass


_BUY_LOOKUP_DEADLINE_S = 10.0


def _sector_is_blank(sector) -> bool:
    return not sector or str(sector) in ("Unknown", "nan", "None")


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
            unrestored: list[str] = []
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
                    _diag.error(
                        "execute %s: rollback could not restore %s; the books may "
                        "hold a partial write: %s", portfolio_id, p, restore_exc,
                    )
                    unrestored.append(f"rollback could not restore {p.name}: {restore_exc}")
            if unrestored:
                # The post-execute ledger check never runs after a raise, so
                # this is the only place a torn book can be reported.
                _ledger_alert(portfolio_id, unrestored)
            raise


def _ledger_alert(portfolio_id: str | None, lines: list) -> None:
    """Show ``lines`` as the desk's ledger-divergence alert. Never raises."""
    try:
        from execution_alerts import set_alert, LEDGER_DIVERGENCE
        set_alert(portfolio_id, LEDGER_DIVERGENCE, lines)
    except Exception as exc:
        _diag.error("ledger alert for %s not recorded: %s", portfolio_id, exc)


def protective_sells_skip_drift_guard(config: dict | None) -> bool:
    """The desk's drift-guard exemption switch for protective sells; missing means off."""
    return ((config or {}).get("execution") or {}).get("protective_sells_skip_drift_guard") is True


def _is_protective_sell(action, fresh: float | None, operative_stops: dict) -> bool:
    """A SELL of a holding whose execution price is at or below its operative stop.

    The operative stop is the one the risk layer judged at analysis (recorded in
    ``portfolio_context.operative_stops``). Deciding this from prices rather
    than from the PM's wording means a sale only counts as protective while the
    stop is actually breached. A slot without recorded stops has no protective
    sells, so it keeps the ordinary rules.
    """
    if getattr(action, "action_type", None) != "SELL" or not fresh or fresh <= 0:
        return False
    try:
        stop = float(operative_stops.get(action.ticker))
    except (TypeError, ValueError):
        return False
    return math.isfinite(stop) and stop > 0 and fresh <= stop


def _operative_stops(state, effective_stops: dict | None) -> dict:
    """Ticker -> the stop the risk layer enforces: its recommended stop, else the stored stop."""
    stops: dict = {}
    if not state.positions.empty and "stop_loss" in state.positions.columns:
        for ticker, stop in zip(state.positions["ticker"], state.positions["stop_loss"]):
            try:
                value = float(stop)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and value > 0:
                stops[str(ticker)] = value
    for ticker, levels in (effective_stops or {}).items():
        recommended = getattr(levels, "recommended_stop", None)
        if recommended is None and isinstance(levels, dict):
            recommended = levels.get("recommended_stop")
        try:
            value = float(recommended)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            stops[str(ticker)] = value
    return stops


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
        _diag.warning("journal finalization failed for %s (trades unaffected): %s",
                      portfolio_id, e)
        if recovery is not None:
            recovery["last_error"] = f"{type(e).__name__}: {str(e)[:200]}"
            _persist_recovery(jf, portfolio_id, recovery)
        else:
            _diag.error("journal finalization for %s: no recovery record could be "
                        "built, so this cycle's write-up is lost (the ledger is "
                        "unaffected)", portfolio_id)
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
        _diag.warning("journal recovery record for %s could not be written: %s",
                      portfolio_id, e)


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


def _refuse_without_decision_record(analysis_result: dict, actions_to_execute: list,
                                    portfolio_id: str | None) -> dict | None:
    """The refusal to return when there is no saved decision record, else None."""
    # ── Decision-record gate (review phase 8, Greg 2026-11-03) ──────────────
    # An analysis whose decision trace failed to save carries no trace_id, so
    # the replay guard below (filled proposal IDs for this trace) cannot run.
    # Refuse rather than fill without it; nothing is written.
    _record_error = analysis_result.get("decision_record_error")
    if actions_to_execute and _record_error:
        msg = (
            "Execution BLOCKED: this analysis has no saved decision record, so the "
            "guard against filling the same proposal twice cannot run. Nothing was "
            f"written. Re-run Analyze, then approve again. ({_record_error})"
        )
        _diag.error("execute %s: refused, the decision record is missing: %s",
                    portfolio_id, _record_error)
        return {"executed": 0, "blocked": True, "blocked_reason": "DECISION RECORD MISSING",
                "message": msg}
    return None


def _market_gate(actions_to_execute: list, portfolio_id: str | None,
                 allow_closed: bool) -> tuple[str, bool, dict | None]:
    """The session to price in, whether it is off-session, and any refusal to return."""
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
        except Exception as _mg_exc:
            _diag.warning("execute %s: desk config unreadable for the market gate; "
                          "off-session fills stay blocked: %s", portfolio_id, _mg_exc)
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
            _diag.warning("execute %s: market_status check failed, failing closed: %s",
                          portfolio_id, _ms_exc)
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
            return _market_status, _off_session, {
                "executed": 0, "blocked": True, "market_status": _status, "message": msg,
            }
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
    return _market_status, _off_session, None


def _backup_books_before_execute(portfolio_id: str | None) -> None:
    """Snapshot the books; a failure is logged and never blocks the trade."""
    # Pre-trade snapshot (P0, 2026-07-05): the book CSVs are gitignored — this
    # backup is the only pre-state we'll have if this execute goes wrong.
    # backup_books never raises; a failed backup must not block a trade.
    try:
        from backup_books import backup_books as _backup_books
        _backup_books(portfolio_id)
    except Exception as _bk_exc:
        _diag.warning("execute %s: pre-execute book backup failed; continuing "
                      "without it: %s", portfolio_id, _bk_exc)


def _decline_sentinel(rej: dict) -> str:
    """`dropped_at` for a proposal the operator turned down. A Pass gets its own
    sentinel (the PM is not told); a reject keeps the veto one."""
    from veto_feedback import OPERATOR_PASS_MARKER, USER_VETO_MARKER
    return OPERATOR_PASS_MARKER if rej.get("operator_pass") else USER_VETO_MARKER


def _user_rejection_drops(user_rejected_proposals: list) -> list[dict]:
    """The audit drop records for proposals the operator unchecked."""
    dropped_actions: list[dict] = []
    # Record user rejections up front — they need to land in the trace even
    # if execute_approved_actions short-circuits later (e.g. no live prices).
    for rej in user_rejected_proposals:
        _drop_record = {
            "ticker": rej.get("ticker"),
            "reason": f"{_decline_sentinel(rej)} ({rej.get('action_type') or 'action'})",
            "proposal_id": rej.get("proposal_id"),
            "dropped_at": _decline_sentinel(rej),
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
    return dropped_actions


@dataclass
class _FillQuotes:
    """What the price step found: the only prices a fill may use, and where each came from."""
    live_prices: dict = dataclass_field(default_factory=dict)
    prev_closes: dict = dataclass_field(default_factory=dict)
    quote_times: dict = dataclass_field(default_factory=dict)
    quote_sources: dict = dataclass_field(default_factory=dict)
    quote_provenance: dict = dataclass_field(default_factory=dict)
    public_tickers: set = dataclass_field(default_factory=set)
    crash_confirmed: set = dataclass_field(default_factory=set)


def _off_session_fill_quotes(all_tickers: list, _market_status: str) -> _FillQuotes:
    """Observed one-minute prices; Public.com and daily closes never price a fill here."""
    quote_sources: dict[str, str] = {}
    quote_provenance: dict[str, dict] = {}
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
    return _FillQuotes(live_prices=live_prices, prev_closes=prev_closes, quote_times=quote_times,
                       quote_sources=quote_sources, quote_provenance=quote_provenance)


def _regular_session_fill_quotes(all_tickers: list, actions_to_execute: list,
                                 _market_status: str, _crash_sells_on: bool) -> _FillQuotes:
    """Public.com when it agrees with Yahoo, otherwise Yahoo; a lone Public.com quote is refused."""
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
    # to exist here too (live_quotes), or opening the gate re-opens that incident.
    # SELL tickers whose Yahoo and Public.com quotes agree (crash rule).
    crash_confirmed: set[str] = set()
    live_prices: dict = {}
    public_tickers: set[str] = set()
    pub_prices: dict = {}
    if live_quotes_available(_market_status):
        pub_prices, _ = live_quotes(all_tickers, session_status=_market_status)
    if not _crash_sells_on:
        yf_prices, _, prev_closes, _ = fetch_prices_batch(all_tickers)
    else:
        _crash_sink: dict = {}
        yf_prices, _, prev_closes, _ = fetch_prices_batch(
            all_tickers, crash_sink=_crash_sink,
        )
        _sell_tickers = {
            r.original.ticker for r in actions_to_execute
            if r.original.action_type == "SELL"
        }
        # A fall the Yahoo filter threw out comes back only for a sale
        # and only when Public.com quotes the same price.
        for ticker, (crash_price, crash_prev) in _crash_sink.items():
            if ticker in _sell_tickers and crash_quote_confirmed(
                crash_price, pub_prices.get(ticker)
            ):
                yf_prices[ticker] = crash_price
                prev_closes[ticker] = crash_prev
        crash_confirmed = {
            ticker for ticker in _sell_tickers
            if crash_quote_confirmed(yf_prices.get(ticker), pub_prices.get(ticker))
        }

    # Build live_prices: prefer Public.com when it agrees with
    # yfinance, otherwise trust yfinance (verifiable via prev_close).
    for ticker in all_tickers:
        pub = pub_prices.get(ticker)
        yf = yf_prices.get(ticker)
        if pub and yf and pub > 0 and yf > 0:
            disagreement = fill_source_disagreement(pub, yf)
            if disagreement > FILL_CROSS_SOURCE_TOLERANCE:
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
    return _FillQuotes(live_prices=live_prices, prev_closes=prev_closes,
                       public_tickers=public_tickers, crash_confirmed=crash_confirmed)


def _execution_guard_config(portfolio_id: str | None) -> dict:
    """The desk config for the price guards; unreadable means their defaults."""
    try:
        from data_files import load_config as _dd_load
        _exec_cfg = _dd_load(portfolio_id) or {}
    except Exception as _dd_exc:
        # The constraint step re-reads the config unguarded, so a config
        # that stays unreadable still stops this execute before any write.
        _diag.warning("execute %s: desk config unreadable for the execution "
                      "guards; using their defaults: %s", portfolio_id, _dd_exc)
        _exec_cfg = {}
    return _exec_cfg


def _fill_guard_settings(_exec_cfg: dict, _off_session: bool) -> tuple[float, bool, float]:
    """The drift tolerance, whether the drift guard is on, and the slippage in bps."""
    # Decision-vs-execution drift guard (audit 3.3). decision_prices records
    # the price the AI decided on, per action, so the ledger can later show
    # how far the fill drifted. When guard_decision_drift is enabled, an
    # action whose fill has moved more than decision_drift_pct from the
    # decision price is DEFERRED for re-review rather than silently rescaled
    # (APPF was decided at $167.84 and executed at $175 — 4.3% — and the
    # decision premise was even more stale by fill time).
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
    return _drift_pct, _drift_guard_on, _slippage_bps


def _prior_close_guards_block(action, fresh: float, prev: float, proposal_id: str, *,
                              portfolio_id: str | None, _crash_sells_on: bool,
                              _stops_at_analysis: dict, crash_confirmed: set,
                              bad_data_tickers: set, temporary_price_ids: set,
                              price_rejection_reason: dict) -> bool:
    """True when the move from the prior close stops this fill: the band, or the open gap."""
    ratio = fresh / prev
    _crash_sale = (
        fill_move_below_band(ratio) and _crash_sells_on
        and _is_protective_sell(action, fresh, _stops_at_analysis)
    )
    if _crash_sale and action.ticker in crash_confirmed and crash_move_is_plausible(ratio):
        # Crash-day switch: a real crash, confirmed by two
        # sources, must not block the stop sale it triggered.
        print(f"  ⚠ {action.ticker}: live price ${fresh:.2f} is {ratio:.2f}× prev_close "
              f"${prev:.2f}, confirmed by two sources — protective sell allowed")
    elif _crash_sale:
        reason = (
            "crash-day protective sell awaiting a confirmed quote "
            f"({ratio:.2f}× prev_close; needs Yahoo and Public.com to agree)"
        )
        print(f"  ⏸ {action.ticker}: {reason} — sell retained for retry")
        bad_data_tickers.add(action.ticker)
        price_rejection_reason[proposal_id] = reason
        temporary_price_ids.add(proposal_id)
        return True
    elif fill_move_out_of_band(ratio):
        print(f"  ⛔ {action.ticker}: live price ${fresh:.2f} is {ratio:.2f}× prev_close ${prev:.2f} — bad data, {action.action_type.lower()} skipped")
        bad_data_tickers.add(action.ticker)
        # Also tracked below in the "no confirmed live price" sweep,
        # but mark the proposal_id explicitly so the trace shows the
        # real reason (price sanity) not a generic "no live price".
        return True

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
        except Exception as _ogg_exc:
            _diag.warning("execute %s: desk config unreadable for the "
                          "open-gap guard on %s; guard stays on at its "
                          "defaults: %s", portfolio_id, action.ticker, _ogg_exc)
            _ogg_cfg = {}
        _ogg = (_ogg_cfg.get("execution", {}) or {}).get("open_gap_guard", {})
        if _open_gap_defer(ratio, _ogg):
            print(f"  ⏸ {action.ticker}: SELL into a {100*(ratio-1):+.1f}% opening gap "
                  f"— deferred (open_gap_guard); re-run execute after the open settles")
            bad_data_tickers.add(action.ticker)
            price_rejection_reason[proposal_id] = "opening gap guard"
            temporary_price_ids.add(proposal_id)
            return True
    return False


def _decision_drift_blocks(action, fresh: float, old_price: float, _drift: float,
                           proposal_id: str, *, _drift_pct: float, _drift_guard_on: bool,
                           _drift_exempt_on: bool, _stops_at_analysis: dict,
                           bad_data_tickers: set, dropped_actions: list,
                           price_rejection_reason: dict) -> bool:
    """True when the move since the decision stops this fill; the drop it records is final."""
    # Decision-drift guard (audit 3.3): warn always; defer when enabled.
    if _drift > _drift_pct:
        print(f"  ⚠ {action.ticker}: price drifted {_drift*100:.1f}% since decision "
              f"(${old_price:.2f} → ${fresh:.2f})")
        if (_drift_guard_on and _drift_exempt_on
                and _is_protective_sell(action, fresh, _stops_at_analysis)):
            # Drift-guard switch: the stop is still breached at this
            # price, so the sale's premise holds; fill at the fresh price.
            print(f"  ↪ {action.ticker}: protective sell still at or below its stop "
                  f"— exempt from the drift guard")
        elif _drift_guard_on:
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
            return True  # not confirmed → dropped below
    return False


def _refresh_action_to_fresh_price(action, fresh: float, old_price: float) -> None:
    """Move an action onto the fresh price, in place; a BUY keeps its dollars and % levels."""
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


@dataclass
class _PriceChecks:
    """What the price guards decided. A proposal not in ``confirmed_price_ids`` does not fill."""
    confirmed_price_ids: set = dataclass_field(default_factory=set)
    bad_data_tickers: set = dataclass_field(default_factory=set)
    temporary_price_ids: set = dataclass_field(default_factory=set)
    decision_prices: dict = dataclass_field(default_factory=dict)
    price_rejection_reason: dict = dataclass_field(default_factory=dict)


def _apply_price_guards(actions_to_execute: list, quotes: _FillQuotes, *,
                        portfolio_id: str | None, dropped_actions: list, _drift_pct: float,
                        _drift_guard_on: bool, _drift_exempt_on: bool, _crash_sells_on: bool,
                        _stops_at_analysis: dict) -> _PriceChecks:
    """Decide each action against its fresh price and refresh the ones that pass, in place.

    Appends terminal decision-drift drops to ``dropped_actions``.
    """
    live_prices, prev_closes = quotes.live_prices, quotes.prev_closes
    crash_confirmed = quotes.crash_confirmed
    confirmed_price_ids: set[str] = set()
    bad_data_tickers: set[str] = set()
    temporary_price_ids: set[str] = set()
    decision_prices: dict = {}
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
        if prev and prev > 0 and _prior_close_guards_block(
            action, fresh, prev, proposal_id, portfolio_id=portfolio_id,
            _crash_sells_on=_crash_sells_on, _stops_at_analysis=_stops_at_analysis,
            crash_confirmed=crash_confirmed, bad_data_tickers=bad_data_tickers,
            temporary_price_ids=temporary_price_ids,
            price_rejection_reason=price_rejection_reason,
        ):
            continue
        old_price = action.price
        _drift = abs(fresh - old_price) / old_price if old_price > 0 else 0.0
        decision_prices[action.proposal_id or action.ticker] = old_price
        if _decision_drift_blocks(
            action, fresh, old_price, _drift, proposal_id, _drift_pct=_drift_pct,
            _drift_guard_on=_drift_guard_on, _drift_exempt_on=_drift_exempt_on,
            _stops_at_analysis=_stops_at_analysis, bad_data_tickers=bad_data_tickers,
            dropped_actions=dropped_actions, price_rejection_reason=price_rejection_reason,
        ):
            continue
        confirmed_price_ids.add(proposal_id)
        if _drift < 0.001:
            continue  # price hasn't moved meaningfully, skip rescale
        _refresh_action_to_fresh_price(action, fresh, old_price)
    return _PriceChecks(confirmed_price_ids=confirmed_price_ids, bad_data_tickers=bad_data_tickers,
                        temporary_price_ids=temporary_price_ids, decision_prices=decision_prices,
                        price_rejection_reason=price_rejection_reason)


def _drop_unconfirmed_actions(actions_to_execute: list, checks: _PriceChecks, *,
                              portfolio_id: str | None, dropped_actions: list,
                              retryable_proposal_ids: set) -> list:
    """The actions with a confirmed price; records a drop and any blocked-sell alert for the rest."""
    confirmed_price_ids, bad_data_tickers = checks.confirmed_price_ids, checks.bad_data_tickers
    temporary_price_ids = checks.temporary_price_ids
    price_rejection_reason = checks.price_rejection_reason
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
    # Surfaced on the desk's dashboard exception + dock; an execute with no
    # blocked sell clears it.
    from execution_alerts import set_alert as _set_alert, BLOCKED_SELL as _BLOCKED_SELL
    _set_alert(portfolio_id, _BLOCKED_SELL, blocked_sells)
    if blocked_sells:
        print(f"  ⚠ SELL(s) BLOCKED on price validation — handle manually if protective: {blocked_sells}")
    return actions_to_execute


def _prefetch_buy_facts(analysis_result: dict, actions_to_execute: list) -> tuple:
    """The sector map, the buy facts, the sectors filled in, and the row-column helper. Before the lock."""
    # Everything a buy needs from the network is fetched here, before the lock,
    # on daemon threads sharing one deadline (see entry_signals): the sector for
    # a buy the analysis didn't know (it used to be looked up inside the book
    # write, between the ledger row and positions.csv, with no timeout), and the
    # heat and market cap recorded on the BUY row. A failed or late answer is
    # blank; the trade neither waits for it nor fails on it.
    from entry_signals import entry_columns, fetch_buy_facts, sector_from_info
    _buy_sector_map = (analysis_result.get("portfolio_context", {}) or {}).get("sector_map", {}) or {}
    _buy_tickers = sorted({
        r.original.ticker for r in actions_to_execute if r.original.action_type == "BUY"
    })
    _buy_facts = fetch_buy_facts(_buy_tickers, _BUY_LOOKUP_DEADLINE_S)
    _prefetched_sectors = {
        ticker: sector
        for ticker in _buy_tickers
        if _sector_is_blank(_buy_sector_map.get(ticker, ""))
        and (sector := sector_from_info(_buy_facts.info.get(ticker.upper())))
    }
    return _buy_sector_map, _buy_facts, _prefetched_sectors, entry_columns


def _skip_already_filled(state, _trace_id: str, _prior_transactions: list,
                         dropped_actions: list, actions_to_execute: list) -> tuple[list, list, list]:
    """Never replay a filled proposal: returns the prior fills, drops and actions to carry on with."""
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
    return _prior_transactions, dropped_actions, actions_to_execute


def _recheck_constraints(state, actions_to_execute: list, approved: list, modified: list, *,
                         portfolio_id: str | None, _buy_sector_map: dict, _prefetched_sectors: dict,
                         temporary_price_ids: set, dropped_actions: list,
                         retryable_proposal_ids: set) -> tuple[list, list]:
    """The actions the constraint engine still allows, and the sells a dependent BUY may wait on."""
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
        # Sectors looked up just before the lock fill the analysis gaps, so
        # a switched-on sector limit judges the best evidence available.
        sector_map={**_buy_sector_map, **_prefetched_sectors},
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
    return actions_to_execute, temporarily_unpriced_sells


def _trade_rationale_json(reviewed, action, *, quotes: _FillQuotes, _off_session: bool) -> str:
    """The rationale JSON for a ledger row, so the UI can show why the trade was made."""
    quote_times, quote_sources = quotes.quote_times, quotes.quote_sources
    quote_provenance, public_tickers = quotes.quote_provenance, quotes.public_tickers
    # Build trade rationale JSON so the UI can display "why was this trade made"
    _fs = action.factor_scores or {}
    _top_factors = sorted(
        [{"name": k, "score": round(float(v), 1)} for k, v in _fs.items() if k != "composite"],
        key=lambda x: x["score"], reverse=True
    )[:3]
    _ai_decision = reviewed.decision.value if hasattr(reviewed.decision, "value") else str(reviewed.decision)
    _rationale = {
        "ai_decision": _ai_decision,
        "ai_confidence": (
            round(float(reviewed.confidence), 3)
            if reviewed.confidence is not None else None
        ),
        "ai_reasoning": (reviewed.ai_reasoning or "")[:_PM_REASONING_MAX_CHARS],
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
    }
    if action.action_type == "SELL":
        # Why the sell was proposed (exit_reasons.py). null when none was given.
        _rationale["exit_reason"] = getattr(reviewed, "exit_reason", None)
    _trade_rationale = json.dumps(_rationale)
    return _trade_rationale


def _ledger_row(action, shares: int, stop_loss, take_profit, _booked_price: float, *,
                decision_prices: dict, _trade_rationale: str, _buy_facts, entry_columns,
                _market_status: str, _off_session: bool, _trace_id: str) -> dict:
    """One transactions.csv row. The transaction ID and date are stamped here."""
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
    if action.action_type == "BUY":
        # Heat and market cap as fetched just before the lock; blank when
        # unknown. Sells keep today's shape (neither column).
        tx.update(entry_columns(action.ticker, _buy_facts))
    return tx


def _capped_to_holding(state, action, shares: int) -> int:
    """A sale's shares, capped to the holding. An unheld name is left to the phantom-sell guard."""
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
    return shares


def _buy_shares_that_fit(action, shares: int, available_cash: float, *,
                         temporarily_unpriced_sells: list, dropped_actions: list,
                         retryable_proposal_ids: set) -> int | None:
    """A buy's shares after the size floor and running cash; None means it was dropped."""
    # BUY: reject micro-positions (AI may modify shares to tiny numbers)
    min_notional = max(action.price * 5, 250.0)  # at least 5 shares or $250
    if shares * action.price < min_notional:
        print(f"  ⏭️  Skipping BUY {action.ticker}: position too small ({shares} shares = ${shares * action.price:.0f} < ${min_notional:.0f} minimum)")
        dropped_actions.append({"ticker": action.ticker, "reason": "position too small",
                                 "proposal_id": action.proposal_id, "dropped_at": "size_floor",
                                 "retryable": False})
        return None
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
        return None
    if shares > max_affordable:
        print(f"  ⚠️  {action.ticker}: Capping shares {shares} → {max_affordable} (cash constraint)")
        shares = max_affordable
    return shares


def _build_cash_checked_rows(state, actions_to_execute: list, *, quotes: _FillQuotes,
                             decision_prices: dict, temporarily_unpriced_sells: list,
                             dropped_actions: list, retryable_proposal_ids: set,
                             _buy_facts, entry_columns, _market_status: str, _off_session: bool,
                             _slippage_bps: float, _trace_id: str) -> list:
    """Sells first, then buys against running cash: a (reviewed, ledger row) pair for each that fits."""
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
            shares = _capped_to_holding(state, action, shares)
            available_cash += shares * action.price
        else:
            shares = _buy_shares_that_fit(
                action, shares, available_cash,
                temporarily_unpriced_sells=temporarily_unpriced_sells,
                dropped_actions=dropped_actions,
                retryable_proposal_ids=retryable_proposal_ids,
            )
            if shares is None:
                continue
            available_cash -= shares * action.price

        # Apply the (default-off) slippage model to the booked fill price.
        _booked_price = action.price
        if _slippage_bps:
            _adj = _slippage_bps / 10000.0
            _booked_price = action.price * (1 + _adj) if action.action_type == "BUY" \
                else action.price * (1 - _adj)

        _trade_rationale = _trade_rationale_json(
            reviewed, action, quotes=quotes, _off_session=_off_session,
        )

        tx = _ledger_row(
            action, shares, stop_loss, take_profit, _booked_price,
            decision_prices=decision_prices, _trade_rationale=_trade_rationale,
            _buy_facts=_buy_facts, entry_columns=entry_columns, _market_status=_market_status,
            _off_session=_off_session, _trace_id=_trace_id,
        )
        validated.append((reviewed, tx))
    return validated


def _drop_phantom_sells(state, validated: list, dropped_actions: list) -> list:
    """Remove sales of names the desk does not hold, recording each."""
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
    return validated


def _apply_sell_to_positions(state, action, shares: int, dropped_actions: list) -> tuple:
    """The state and the shares sold; shares is None when the position is already gone."""
    pos_row = state.positions[state.positions["ticker"] == action.ticker]
    if pos_row.empty:
        print(f"  ⚠️  Skipping sell {action.ticker}: not in positions")
        dropped_actions.append({"ticker": action.ticker, "reason": "not in positions",
                                 "proposal_id": action.proposal_id,
                                 "dropped_at": "position_lookup"})
        return state, None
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
        set_cell(df, idx, "shares", remaining)
        set_cell(df, idx, "market_value", round(remaining * action.price, 2))
        set_cell(df, idx, "current_price", action.price)
        set_cell(df, idx, "unrealized_pnl", round(remaining * (action.price - cost), 2))
        set_cell(df, idx, "unrealized_pnl_pct", round((action.price - cost) / cost * 100 if cost > 0 else 0, 2))
        positions_value = float(df["market_value"].sum())
        from dataclasses import replace as _replace
        state = _replace(state, positions=df, positions_value=positions_value,
                         total_equity=positions_value + state.cash,
                         num_positions=len(df))
    else:
        state = remove_position(state, action.ticker)
    return state, shares


def _write_ledger_and_positions(state, validated: list, sell_pairs: list, buy_pairs: list, *,
                                _buy_sector_map: dict, _prefetched_sectors: dict,
                                dropped_actions: list):
    """The book write. Transactions first, then positions. Runs inside the rollback guard."""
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
            # fetch_buy_facts); a failed or slow lookup keeps the
            # blank, exactly as the old inline fallback did.
            if _sector_is_blank(ticker_sector):
                ticker_sector = _prefetched_sectors.get(action.ticker, ticker_sector)
            state = update_position(state, action.ticker, shares, action.price,
                                    tx["stop_loss"], tx["take_profit"],
                                    sector=ticker_sector)
        elif action.action_type == "SELL":
            state, shares = _apply_sell_to_positions(state, action, shares, dropped_actions)
            if shares is None:
                continue

        mod_note = " (MODIFIED)" if reviewed.decision == ReviewDecision.MODIFY else ""
        print(f"  ✅ {action.action_type} {action.ticker}: {shares} shares @ ${action.price:.2f}{mod_note}")
        print(f"     AI: {reviewed.ai_reasoning}")

    save_positions(state)
    return state


def _check_ledger_after_execute(portfolio_id: str | None) -> None:
    """Compare the ledger with positions after the writes; a problem alerts and never raises."""
    # Ledger↔positions reconciliation immediately after the writes (P0): the
    # 2026-06-29 double-execute sat invisible for 6 days. Divergence here means
    # the books just corrupted — alert loudly, don't fail the response (the
    # trades DID happen; the operator needs to reconcile, not retry).
    try:
        from verify_ledger import verify_portfolio as _verify_portfolio
        _problems = _verify_portfolio(portfolio_id) if portfolio_id else []
        if _problems:
            print(f"  🚨 LEDGER DIVERGENCE after execute: {_problems}")
        # Surfaced on the desk's dashboard exception + dock until a later
        # execute verifies clean.
        from execution_alerts import set_alert as _set_alert, LEDGER_DIVERGENCE as _LEDGER_DIVERGENCE
        _set_alert(portfolio_id, _LEDGER_DIVERGENCE, _problems)
    except Exception as _verify_exc:
        # Unknown is not clean: the trades are written, so the desk shows the
        # check as owed rather than keeping a stale "no divergence".
        _diag.error("execute %s: post-execute ledger check failed to run: %s",
                    portfolio_id, _verify_exc)
        _ledger_alert(portfolio_id, [
            f"post-execute ledger check could not run: {type(_verify_exc).__name__}: "
            f"{str(_verify_exc)[:200]}",
        ])


_LEDGER_BUY_ACTIONS = frozenset({"BUY", "ADD"})
_LEDGER_SELL_ACTIONS = frozenset({"SELL", "TRIM"})


def sell_cost_bases(transactions) -> dict:
    """Cost basis of every sell in a ledger, keyed by the sell's transaction_id.

    Walks the rows in FILE ORDER (dates tie and the file is authoritative) and
    keeps, per ticker, a running average-cost position that resets when the
    shares return to zero. A sell's basis is the average cost of the shares held
    at that row, so buys from an earlier, already-closed round trip never leak
    into a re-entry. Partial sells leave the average cost unchanged. Each value:

      avg_cost      running average cost of the shares held just before the sell
      episode_start the date of the first buy of the open episode
      last_buy      the last buy row of the open episode (entry context)
      prior_closed  how many earlier episodes in this ticker closed flat
      oversold      the ledger sold more than it held (basis is then approximate)

    A sell with nothing held before it has no entry in the result.
    """
    open_episode: dict = {}   # ticker -> running state
    closed_count: dict = {}   # ticker -> episodes closed flat so far
    result: dict = {}
    for row in transactions.to_dict("records"):
        ticker = row.get("ticker")
        action = str(row.get("action") or "").upper()
        if action in _LEDGER_BUY_ACTIONS:
            shares, price = float(row["shares"]), float(row["price"])
            ep = open_episode.get(ticker)
            if ep is None:
                open_episode[ticker] = {"shares": shares, "cost": shares * price,
                                        "start": row.get("date"), "last_buy": row}
            else:
                ep["shares"] += shares
                ep["cost"] += shares * price
                ep["last_buy"] = row
        elif action in _LEDGER_SELL_ACTIONS:
            ep = open_episode.get(ticker)
            if ep is None or ep["shares"] <= 0:
                continue
            sold = float(row["shares"])
            avg_cost = ep["cost"] / ep["shares"]
            tx_id = row.get("transaction_id")
            if tx_id is not None and str(tx_id) != "nan":
                result[str(tx_id)] = {
                    "avg_cost": avg_cost,
                    "episode_start": ep["start"],
                    "last_buy": ep["last_buy"],
                    "prior_closed": closed_count.get(ticker, 0),
                    "oversold": sold > ep["shares"] + 1e-9,
                }
            ep["shares"] -= sold
            ep["cost"] = avg_cost * ep["shares"]
            if ep["shares"] <= 1e-9:
                del open_episode[ticker]
                closed_count[ticker] = closed_count.get(ticker, 0) + 1
    return result



def post_mortem_entry_for_sale(ledger, ticker, sell_tx_id):
    """(entry buy row, average cost) for one sale, over its own round trip only.

    The shared rule for every post-mortem writer (analyze/execute, the manual
    Sell and Close All routes, the mcr correction command): the cost is the
    running average of the open episode and the buy row is that episode's last
    buy, dated by its FIRST buy so days held covers the whole hold. None when
    the ledger shows nothing held before the sale; the caller keeps its old
    fallback then.
    """
    rows = ledger[ledger["ticker"] == ticker]
    basis = sell_cost_bases(rows).get(str(sell_tx_id))
    if basis is None:
        return None
    buy_txn = dict(basis["last_buy"])
    buy_txn["date"] = basis["episode_start"]
    return buy_txn, basis["avg_cost"]

def _write_post_mortems(state, sell_pairs: list, analysis_result: dict,
                        portfolio_id: str | None) -> None:
    """One post-mortem per sale. A failure is logged; the trades already happened."""
    # Generate post-mortems for sells
    sell_data = sell_pairs
    if sell_data:
        print("\n  Generating post-mortems...")
        try:
            analyzer = PostMortemAnalyzer()
            ledger = state.transactions
            for reviewed, sell_tx in sell_data:
                ticker = sell_tx["ticker"]
                ticker_rows = ledger[ledger["ticker"] == ticker]
                try:
                    basis = sell_cost_bases(ticker_rows).get(str(sell_tx.get("transaction_id")))
                    basis_failed = False
                except Exception as _basis_exc:
                    _diag.warning("post-mortem %s %s: average cost unavailable, "
                                  "using none: %s", portfolio_id, ticker, _basis_exc)
                    basis, basis_failed = None, True
                if basis is not None:
                    # Cost and days run over the CURRENT open episode only (the sale's
                    # own round trip), not every buy the ticker ever had. The entry
                    # context comes from the episode's last buy; its date is replaced
                    # by the episode's first buy so days held counts the whole hold.
                    buy_txn = dict(basis["last_buy"])
                    buy_txn["date"] = basis["episode_start"]
                    _avg_cost = basis["avg_cost"]
                else:
                    buy_txns = ticker_rows[ticker_rows["action"] == "BUY"]
                    if buy_txns.empty:
                        continue
                    buy_txn = buy_txns.iloc[-1].to_dict()
                    _avg_cost = None
                    if not basis_failed:
                        # The ledger shows nothing held before this sale (or the row is
                        # not in it): fall back to the all-buys average, and say so.
                        _diag.warning("post-mortem %s %s: no open position before sale %s "
                                      "in the ledger; using the all-buys average cost",
                                      portfolio_id, ticker, sell_tx.get("transaction_id"))
                        try:
                            _sh = buy_txns["shares"].astype(float)
                            _px = buy_txns["price"].astype(float)
                            _avg_cost = (float((_sh * _px).sum() / _sh.sum())
                                         if _sh.sum() > 0 else None)
                        except Exception as _avg_exc:
                            _diag.warning("post-mortem %s %s: average cost unavailable, "
                                          "using none: %s", portfolio_id, ticker, _avg_exc)
                pm = analyzer.analyze_trade(sell_tx, buy_txn,
                                            analysis_result.get("regime", "UNKNOWN"),
                                            avg_cost=_avg_cost)
                save_post_mortem(pm, portfolio_id=portfolio_id)
                print(f"    📝 {ticker}: {pm.summary}")
        except Exception as e:
            _diag.warning("post-mortem generation failed for %s: %s", portfolio_id, e)


def _learn_weights_after_execute(state, sell_pairs: list, portfolio_id: str | None) -> None:
    """Re-evaluate factor weights when there are new sales. A failure is logged."""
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
        _diag.warning("factor learning for %s skipped after execute: %s", portfolio_id, e)


def _reflect_after_execute(state, transactions: list, portfolio_id: str | None) -> None:
    """Refresh the desk's observation memory after trades. A failure is logged."""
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
                if not regime_enabled(state.config):
                    _tag = "ALL"
                elif pm_view(state.config) == PM_VIEW_TREND_WEATHER:
                    # New lessons are tagged with the current Trend (UP/DOWN).
                    _view = _market_view_for(state.config)
                    _tag = _view.trend if _view is not None and _view.ok else "UNKNOWN"
                else:
                    _tag = _refl_regime or "UNKNOWN"
                run_reflection(portfolio_id, _tag, _recent)
    except Exception as e:
        _diag.warning("reflection for %s skipped after execute: %s", portfolio_id, e)


def _write_pipeline_status(*, portfolio_id: str | None, analysis_result: dict, proposed_buys: int,
                           proposed_sells: int, executed_buys: int, executed_sells: int,
                           dropped_actions: list, retryable: bool,
                           retryable_proposal_ids: set) -> None:
    """The watchdog's status file. A failure is logged."""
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
        _diag.warning("pipeline status for %s not written: %s", portfolio_id, e)


def _attach_execute_trace(*, portfolio_id: str | None, _trace_id: str, transactions: list,
                          quotes: _FillQuotes, _off_session: bool, _current_approved: list,
                          _exec_started_at: str, _exec_start: float, dropped_actions: list,
                          terminal_drops: list, retryable: bool) -> None:
    """Add this attempt to the analyze trace. A failure is logged."""
    quote_times, quote_sources = quotes.quote_times, quotes.quote_sources
    public_tickers = quotes.public_tickers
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
            _diag.warning("execute %s: decision trace %s is missing its execute step: %s",
                          portfolio_id, _trace_id, _trace_err)


def _record_terminal_evaluation(state, *, analysis_result: dict, portfolio_id: str | None,
                                _trace_id: str, retryable: bool, _evaluation_approved: list,
                                _evaluation_rejected: list, terminal_drops: list,
                                completed_transactions: list) -> None:
    """Close the cycle in the evaluation ledger, once it is final. A failure is logged."""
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


def _finalize_journal_after_execute(state, *, analysis_result: dict, portfolio_id: str | None,
                                    retryable: bool, _evaluation_approved: list,
                                    _evaluation_rejected: list, completed_transactions: list,
                                    terminal_drops: list) -> None:
    """Write up the cycle when it is final, unless the desk or the operator says otherwise."""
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


def _settle_attempt(*, transactions: list, _prior_transactions: list, dropped_actions: list,
                    _prior_terminal_drops: list, retryable_proposal_ids: set,
                    _evaluation_approved: list, _evaluation_rejected: list,
                    _prior_progress: dict) -> tuple[list, list, bool, dict]:
    """Add this attempt to the batch's history: its fills, final drops, retry state and handoff."""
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
    return completed_transactions, terminal_drops, retryable, _execution_progress


def _execution_result(*, analysis_result: dict, transactions: list, completed_transactions: list,
                      dropped_actions: list, _trace_id: str, retryable: bool,
                      retryable_proposal_ids: set, proposed_buys: int, proposed_sells: int,
                      executed_buys: int, executed_sells: int, _execution_progress: dict) -> dict:
    """The dict execute_approved_actions returns."""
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

    _refusal = _refuse_without_decision_record(analysis_result, actions_to_execute, portfolio_id)
    if _refusal:
        return _refusal

    _market_status, _off_session, _refusal = _market_gate(
        actions_to_execute, portfolio_id, allow_closed,
    )
    if _refusal:
        return _refusal

    _backup_books_before_execute(portfolio_id)

    proposed_buys = len([r for r in actions_to_execute if r.original.action_type == "BUY"])
    proposed_sells = len([r for r in actions_to_execute if r.original.action_type == "SELL"])
    # dropped_actions: each entry MAY include proposal_id + dropped_at when
    # available — keeps the execute trace step decisive about where in the
    # pipeline each drop happened. Legacy ticker+reason still supported.
    dropped_actions: list[dict] = _user_rejection_drops(user_rejected_proposals)

    # Decision trace continuity: link execute drops/writes back to the analyze trace.
    _exec_start = time.time()
    _exec_started_at = datetime.now().isoformat()

    transactions = []

    # Fetch execution prices for ALL tickers (buys and sells) so the ledger
    # records an observed market price, never the model/decision price. During
    # extended sessions a <=5-minute quote is preferred; a missing name then
    # uses the bounded last-observed one-minute mechanism. Daily bars and
    # portfolio caches never enter ``live_prices``.
    checks = _PriceChecks()
    retryable_proposal_ids: set[str] = set()
    quotes = _FillQuotes()
    _slippage_bps = 0.0
    all_tickers = [r.original.ticker for r in actions_to_execute]
    if all_tickers:
        _exec_cfg = _execution_guard_config(portfolio_id)
        # Review phase 6 switches, both off by default. A protective sell is a
        # SELL whose execution price is at or below the analysis-time stop.
        _crash_sells_on = protective_sells_on_crash_days(_exec_cfg)
        _drift_exempt_on = protective_sells_skip_drift_guard(_exec_cfg)
        _stops_at_analysis = (
            (analysis_result.get("portfolio_context") or {}).get("operative_stops") or {}
        )
        if _off_session:
            quotes = _off_session_fill_quotes(all_tickers, _market_status)
        else:
            quotes = _regular_session_fill_quotes(
                all_tickers, actions_to_execute, _market_status, _crash_sells_on,
            )

        _drift_pct, _drift_guard_on, _slippage_bps = _fill_guard_settings(_exec_cfg, _off_session)

        checks = _apply_price_guards(
            actions_to_execute, quotes, portfolio_id=portfolio_id, dropped_actions=dropped_actions,
            _drift_pct=_drift_pct, _drift_guard_on=_drift_guard_on,
            _drift_exempt_on=_drift_exempt_on, _crash_sells_on=_crash_sells_on,
            _stops_at_analysis=_stops_at_analysis,
        )

    actions_to_execute = _drop_unconfirmed_actions(
        actions_to_execute, checks, portfolio_id=portfolio_id, dropped_actions=dropped_actions,
        retryable_proposal_ids=retryable_proposal_ids,
    )

    # ── Critical section: the FULL read-modify-write cycle runs under the
    # portfolio lock. Loading state before the lock and saving after it was
    # the 2026-07-05 lost-update bug: concurrent executes (or cron) rebuilt
    # positions.csv from stale state, last-writer-wins. Live fill-price
    # fetches above stay OUTSIDE the lock — but the state load (which also
    # batch-refreshes held-position prices) must happen inside it so cash
    # and held-share validation run against the true current books.
    _buy_sector_map, _buy_facts, _prefetched_sectors, entry_columns = _prefetch_buy_facts(
        analysis_result, actions_to_execute,
    )
    from portfolio_lock import portfolio_lock
    with portfolio_lock(portfolio_id):
        state = load_portfolio_state(fetch_prices=True, portfolio_id=portfolio_id)

        _prior_transactions, dropped_actions, actions_to_execute = _skip_already_filled(
            state, _trace_id, _prior_transactions, dropped_actions, actions_to_execute,
        )

        print(f"\n{'='*60}")
        print("EXECUTING APPROVED ACTIONS")
        print(f"{'='*60}\n")

        actions_to_execute, temporarily_unpriced_sells = _recheck_constraints(
            state, actions_to_execute, approved, modified, portfolio_id=portfolio_id,
            _buy_sector_map=_buy_sector_map, _prefetched_sectors=_prefetched_sectors,
            temporary_price_ids=checks.temporary_price_ids, dropped_actions=dropped_actions,
            retryable_proposal_ids=retryable_proposal_ids,
        )

        validated = _build_cash_checked_rows(
            state, actions_to_execute, quotes=quotes, decision_prices=checks.decision_prices,
            temporarily_unpriced_sells=temporarily_unpriced_sells,
            dropped_actions=dropped_actions, retryable_proposal_ids=retryable_proposal_ids,
            _buy_facts=_buy_facts, entry_columns=entry_columns, _market_status=_market_status,
            _off_session=_off_session, _slippage_bps=_slippage_bps, _trace_id=_trace_id,
        )

        validated = _drop_phantom_sells(state, validated, dropped_actions)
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
            state = _write_ledger_and_positions(
                state, validated, sell_pairs, buy_pairs, _buy_sector_map=_buy_sector_map,
                _prefetched_sectors=_prefetched_sectors, dropped_actions=dropped_actions,
            )

        # The canonical CSV persists these facts inside ``trade_rationale``.
        # Add the parsed object to the API/trace result only after the DataFrame
        # write so no ad-hoc ledger column is created.
        if _off_session:
            for tx in transactions:
                tx["quote_provenance"] = quotes.quote_provenance.get(tx.get("ticker"))

    _check_ledger_after_execute(portfolio_id)

    _write_post_mortems(state, sell_pairs, analysis_result, portfolio_id)

    completed_transactions, terminal_drops, retryable, _execution_progress = _settle_attempt(
        transactions=transactions, _prior_transactions=_prior_transactions,
        dropped_actions=dropped_actions, _prior_terminal_drops=_prior_terminal_drops,
        retryable_proposal_ids=retryable_proposal_ids, _evaluation_approved=_evaluation_approved,
        _evaluation_rejected=_evaluation_rejected, _prior_progress=_prior_progress,
    )

    _learn_weights_after_execute(state, sell_pairs, portfolio_id)

    _reflect_after_execute(state, transactions, portfolio_id)

    executed_buys = len([t for t in transactions if t["action"] == "BUY"])
    executed_sells = len([t for t in transactions if t["action"] == "SELL"])

    _write_pipeline_status(
        portfolio_id=portfolio_id, analysis_result=analysis_result, proposed_buys=proposed_buys,
        proposed_sells=proposed_sells, executed_buys=executed_buys, executed_sells=executed_sells,
        dropped_actions=dropped_actions, retryable=retryable,
        retryable_proposal_ids=retryable_proposal_ids,
    )

    _attach_execute_trace(
        portfolio_id=portfolio_id, _trace_id=_trace_id, transactions=transactions, quotes=quotes,
        _off_session=_off_session, _current_approved=_current_approved,
        _exec_started_at=_exec_started_at, _exec_start=_exec_start,
        dropped_actions=dropped_actions, terminal_drops=terminal_drops, retryable=retryable,
    )

    _record_terminal_evaluation(
        state, analysis_result=analysis_result, portfolio_id=portfolio_id, _trace_id=_trace_id,
        retryable=retryable, _evaluation_approved=_evaluation_approved,
        _evaluation_rejected=_evaluation_rejected, terminal_drops=terminal_drops,
        completed_transactions=completed_transactions,
    )

    _finalize_journal_after_execute(
        state, analysis_result=analysis_result, portfolio_id=portfolio_id, retryable=retryable,
        _evaluation_approved=_evaluation_approved, _evaluation_rejected=_evaluation_rejected,
        completed_transactions=completed_transactions, terminal_drops=terminal_drops,
    )

    return _execution_result(
        analysis_result=analysis_result, transactions=transactions,
        completed_transactions=completed_transactions, dropped_actions=dropped_actions,
        _trace_id=_trace_id, retryable=retryable, retryable_proposal_ids=retryable_proposal_ids,
        proposed_buys=proposed_buys, proposed_sells=proposed_sells, executed_buys=executed_buys,
        executed_sells=executed_sells, _execution_progress=_execution_progress,
    )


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
        # A warned proposal needs the operator's own decision in Trade Review
        # (or `mcr approve`); this one-shot path has no screen to show the
        # warning on, so it never executes one.
        _warned = [r for r in result.get("approved", []) if getattr(r, "warnings", None)]
        if _warned:
            for _r in _warned:
                print(f"  HELD BACK {_r.original.action_type} {_r.original.ticker}: "
                      + " ".join(_r.warnings))
            result = {**result, "approved": [r for r in result["approved"] if r not in _warned]}
        if result["approved"]:
            execute_approved_actions(result, portfolio_id=args.portfolio)
