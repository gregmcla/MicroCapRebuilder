#!/usr/bin/env python3
"""
AI Allocator — a configured frontier model as portfolio manager.

In AI-driven mode, the desk's configured provider/model replaces Layers 2-4.
It receives quant scores as
advisory inputs and makes all position sizing and stock selection decisions.

Layer 1 detects risk conditions (stop hits, momentum fades, etc.) and flags them
as advisory inputs. The PM model makes all final sell decisions. Mechanical fallback
only activates when the AI client is unavailable.
"""

import json
import logging
import math
import re
import uuid as _uuid
from dataclasses import dataclass, field
from typing import Optional
import pandas as pd
from datetime import date, datetime, timedelta, timezone

from enhanced_structures import ProposedAction
from ai_review import ReviewedAction, ReviewDecision, get_ai_client
from market_regime import (
    PM_VIEW_TREND_WEATHER, STOP_MODE_FLAT, MarketRegime, RegimeAnalysis,
    pm_view, regime_enabled, regime_stop_pct, stop_mode,
)
from market_trend import MarketView, format_pm_block
from schema import CLAUDE_MODEL, DEFAULT_AI_EFFORT
from llm_provider import (
    OpenAIResponseError,
    call_openai_response,
    get_openai_client,
    normalize_effort,
    normalize_provider,
)
from reentry_guard import _format_reentry_block
from macro_context import get_macro_context
from mandate_evidence import (
    EvidenceFact,
    EvidenceKind,
    EvidenceSemantic,
    EvidenceStatus,
    MandateEvidenceStatus,
    ReasonCode,
    evidence_fact_to_dict,
    evidence_fact_from_dict,
    evidence_submission_from_dict,
    mandate_evidence_result_to_dict,
    validate_mandate_evidence,
)


@dataclass(frozen=True)
class AllocationResult:
    """Everything one allocation run produced, returned explicitly.

    Replaces the module-global `_last_ai_mode` handoff (contract 2, 2026-07-27).
    A global is unsafe here: the fleet analyzes several desks in one process and
    `journal_draft` is OPTIONAL, so desk B omitting a draft would have inherited
    desk A's — the cross-desk contamination class that already produced a fork
    citing its parent's trades as its own.

    `claim_set` is the cycle's full set of proposals — accepted AND rejected —
    each carrying the immutable proposal_id stamped at parse time. It is what
    execution reconciles against.
    """
    portfolio_id: str
    actions: list = field(default_factory=list)      # list[ReviewedAction]
    ai_mode: str = "claude"
    journal_draft: Optional[str] = None
    claim_set: list = field(default_factory=list)    # list[dict]
    journal_contract: Optional[str] = None
    # Talk First. All empty/False when the run was given no operator plan.
    # plan_consumed: the PM call finished and its output parsed, and the run
    # did not end in mechanical fallback, so the plan has done its one run.
    operator_plan_id: Optional[str] = None
    plan_consumed: bool = False
    plan_response: Optional[dict] = None
    plan_response_problem: Optional[str] = None
    plan_system_departures: list = field(default_factory=list)
    # What validation and the constraint engine did to the PM's proposals, so
    # the summary counts are real: proposals that were dropped (by action type)
    # and accepted ones cut to a smaller size (by proposal id).
    modified_ids: tuple = ()
    vetoed_by_type: dict = field(default_factory=dict)


def _stamp_proposal_ids(allocation_data: dict) -> None:
    """Assign immutable IDs to every parsed proposal, BEFORE validation.

    Stamping after validation (the old behaviour) meant rejected proposals had
    no identity at all — the decision trace recorded `proposal_id: None` for
    every drop, so a rejected sell could not be reconciled or tracked across
    cycles. Full uuid4 hex, not truncated: these are the reconciliation keys
    for money movements and must not collide.
    """
    for key in ("allocation_plan", "sells", "trims"):
        for item in (allocation_data.get(key) or []):
            if isinstance(item, dict):
                # Never trust or preserve an identity emitted by the model.
                # Proposal IDs authorize individual trades downstream, so the
                # application—not untrusted model output—must mint them.
                item["_proposal_id"] = _uuid.uuid4().hex


DETAILED_CANDIDATES = 50
CANDIDATE_TAIL_SWITCH = "candidate_tail_prompt"
CANDIDATE_TAIL_SIZE_KEY = "candidate_tail_size"
DEFAULT_CANDIDATE_TAIL_SIZE = 150
# portfolio_config enforces the same range. 250 compact lines plus a full
# detailed top 50 stay well inside pm_contract's candidates ceiling.
MAX_CANDIDATE_TAIL_SIZE = 250


def candidate_tail_size(config: Optional[dict]) -> int:
    """How many names past the detailed top 50 the PM sees as compact lines.

    0 unless the desk sets ``candidate_tail_prompt: true``. A full-watchlist
    desk already sees every name, so it has no tail.
    """
    config = config or {}
    if not bool(config.get(CANDIDATE_TAIL_SWITCH, False)):
        return 0
    if bool(config.get("full_watchlist_prompt", False)):
        return 0
    size = config.get(CANDIDATE_TAIL_SIZE_KEY, DEFAULT_CANDIDATE_TAIL_SIZE)
    if isinstance(size, bool) or not isinstance(size, int):
        size = DEFAULT_CANDIDATE_TAIL_SIZE
    return max(0, min(MAX_CANDIDATE_TAIL_SIZE, size))


def _presented_candidates(scored_candidates: list, full_watchlist: bool,
                          tail_size: int = 0) -> list:
    """The exact candidate menu rendered into the allocator prompt."""
    if full_watchlist:
        return list(scored_candidates)
    return list(scored_candidates[:DETAILED_CANDIDATES + max(0, int(tail_size))])


def presented_candidates_for(config: Optional[dict], scored_candidates: list) -> list:
    """The menu the PM will see for this desk's config (prompt, menu record, dashboard)."""
    config = config or {}
    return _presented_candidates(
        scored_candidates,
        bool(config.get("full_watchlist_prompt", False)),
        candidate_tail_size(config),
    )


# ─── Main Entry Point ─────────────────────────────────────────────────────────

def run_ai_allocation(
    state,
    layer1_sells: list,
    scored_candidates: list,
    sector_map: dict,
    regime: MarketRegime,
    strategy_dna: str,
    info_cache: Optional[dict] = None,
    regime_analysis: Optional[RegimeAnalysis] = None,
    prompt_extras: Optional[dict] = None,
    mode: str = "full",
    trace=None,
    effective_stops: Optional[dict] = None,
    market_view: Optional[MarketView] = None,
    mission_view: Optional[dict] = None,
    price_trajectories: Optional[dict] = None,
    operator_plan: Optional[dict] = None,
) -> list:
    """
    Run full AI allocation for an AI-driven portfolio.

    Returns list of ReviewedAction objects (all APPROVE):
    - AI-directed buys
    - AI-decided sells (including any flagged positions Claude agrees with)

    Args:
        state: PortfolioState
        layer1_sells: ProposedAction objects from Layer 1 (SELL only)
        scored_candidates: list of score dicts sorted by composite_score desc
        sector_map: ticker -> sector string
        regime: current MarketRegime
        strategy_dna: free-text strategy mandate from portfolio config
        info_cache: yfinance .info dict per ticker (fundamentals)
        price_trajectories: {ticker: StockScore.price_facts} for candidates and
            holdings; read only when the desk's price_facts_prompt is on
        operator_plan: the desk's active Talk First plan (talk_plan), or None.
            None leaves the brief, the schema and every check exactly as before.
    """
    provider = normalize_provider(state.config.get("ai_provider", "anthropic"))
    client = get_openai_client() if provider == "openai" else get_ai_client()
    successful_ai_mode = "openai" if provider == "openai" else "claude"

    # Build held position data for sell validation
    held_tickers: set = set()
    held_shares_map: dict = {}
    held_price_map: dict = {}
    held_stop_map: dict = {}
    if not state.positions.empty:
        held_tickers = set(state.positions["ticker"].tolist())
        held_shares_map = dict(zip(state.positions["ticker"], state.positions["shares"].astype(int)))
        # Real current price per held position — used to override Claude's
        # (hallucinated) prices on buys that press existing winners and on sells,
        # neither of which appear in the scored-candidate price map.
        held_price_map = dict(zip(state.positions["ticker"], state.positions["current_price"].astype(float)))
        # Stops per held position + the risk layer's authoritative breach set.
        # Together these let _validate_allocation reject phantom stop breaches.
        if "stop_loss" in state.positions.columns:
            held_stop_map = dict(zip(
                state.positions["ticker"],
                pd.to_numeric(state.positions["stop_loss"], errors="coerce").fillna(0.0).astype(float),
            ))

    # Operative stop per ticker = RiskLayer's recommended_stop (tightest of
    # fixed/trailing/volatility/regime). Falls back to the stored fixed stop
    # only when RiskLayer produced nothing for that ticker.
    effective_stop_map: dict = {}
    for _tk, _sl in (effective_stops or {}).items():
        _rec = getattr(_sl, "recommended_stop", None)
        if _rec is None and isinstance(_sl, dict):
            _rec = _sl.get("recommended_stop")
        try:
            _rec = float(_rec)
        except (TypeError, ValueError):
            continue
        if not math.isnan(_rec) and _rec > 0:
            effective_stop_map[_tk] = _rec
    effective_stop_types: dict = {
        _tk: str(getattr(_sl, "stop_type", "") or (_sl.get("stop_type", "") if isinstance(_sl, dict) else ""))
        for _tk, _sl in (effective_stops or {}).items()
    }

    triggered_stop_tickers: set = {
        str(getattr(s, "ticker", "")).strip().upper()
        for s in (layer1_sells or [])
        if "stop" in str(getattr(s, "reason", "")).lower()
    }
    triggered_stop_tickers.discard("")

    # layer1_sells are FLAGS only — the configured PM model decides.
    # If the AI client is unavailable, fall back to executing Layer 1 sells mechanically.
    reviewed: list[ReviewedAction] = []
    ai_mode: str = successful_ai_mode
    journal_draft: Optional[str] = None
    claim_set: list = []
    modified_ids: tuple = ()
    vetoed_by_type: dict = {}

    # Talk First: the operator's plan for this run, as an OPERATOR PLAN block.
    # A plan that cannot be rendered is not used (it stays active) rather than
    # costing the run its PM.
    _plan_id: Optional[str] = (operator_plan or {}).get("plan_id") if operator_plan else None
    _plan_block: Optional[str] = None
    _plan_block_error: Optional[str] = None
    if operator_plan:
        try:
            import talk_plan as _talk_plan
            _plan_block = _talk_plan.operator_plan_block(operator_plan, mode=mode)
        except Exception as _plan_exc:
            logging.error("analyze %s: operator plan %s could not be put into the brief, "
                          "so this run is not steered: %s", state.portfolio_id, _plan_id, _plan_exc)
            _plan_block_error = f"The plan could not be put into the brief: {_plan_exc}"
            operator_plan = None
    _plan_given = bool(operator_plan)
    _pm_output_parsed = False
    _plan_response: Optional[dict] = None
    _plan_response_problem: Optional[str] = _plan_block_error
    _plan_system_departures: list = []

    if client is None:
        ai_mode = "mechanical_fallback"
        print("  [AI Allocator] No AI client available — falling back to Layer 1 mechanical sells")
        _alert_ai_bypass(state.portfolio_id, "no AI client (missing key / import failure)",
                         len(layer1_sells), trace)
        if trace is not None:
            try:
                from evaluation_runtime import record_mechanical_fallback
                record_mechanical_fallback(
                    portfolio_id=state.portfolio_id,
                    trace_id=trace.trace_id,
                    occurred_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    allocation_data={},
                    layer1_actions=layer1_sells,
                    menu_was_presented=False,
                )
            except Exception as _evaluation_exc:
                logging.exception(
                    "EVALUATION TELEMETRY FAILURE while recording missing-client "
                    "mechanical fallback; allocation continues: %s", _evaluation_exc,
                )
        for sell_action in layer1_sells:
            reviewed.append(ReviewedAction(
                original=sell_action,
                decision=ReviewDecision.APPROVE,
                ai_reasoning=sell_action.reason,
                confidence=None,
            ))
        # Structured return on EVERY exit — this outage branch returned a bare
        # list after the contract-2 refactor, which would have crashed the
        # caller (`_alloc.actions`) exactly when the API key is missing, i.e.
        # the moment the fallback exists to survive.
        return AllocationResult(
            portfolio_id=state.portfolio_id,
            actions=reviewed,
            ai_mode=ai_mode,
            journal_draft=None,
            claim_set=[],
            operator_plan_id=_plan_id,
            plan_response_problem=_plan_block_error,
        )

    available_cash = state.cash

    # Capital preservation (audit 4.1): ACTIVE preservation must be enforced on
    # the AI path, not merely printed. The old code computed preservation in
    # unified_analysis AFTER the ai_driven branch had already returned, so a run
    # printed "CAPITAL PRESERVATION ACTIVE — No new buys" and then bought $690K.
    allocation_data: dict = {}
    _validation_committed = False
    _evaluation_menu_recorded = False
    try:
        from capital_preservation import get_preservation_status as _get_pres
        # Per-desk: without the id this fell through to the DEFAULT portfolio
        # and halted the whole fleet on one desk's drawdown (2026-07-22).
        _pres = _get_pres(state.portfolio_id)
    except Exception as _pres_exc:
        logging.error(
            "analyze %s: capital-preservation status unavailable, so its buy halt "
            "and size cut are not applied this run: %s", state.portfolio_id, _pres_exc,
        )
        _pres = None
    _pres_active = bool(_pres and getattr(_pres, "active", False))
    _halt_buys = bool(_pres_active and getattr(_pres, "halt_new_buys", False))
    _size_mult = float(getattr(_pres, "position_size_multiplier", 1.0)) if _pres_active else 1.0
    if _pres_active:
        print(f"  [preservation] ACTIVE — halt_new_buys={_halt_buys}, size×{_size_mult} "
              f"(enforced on AI path)")

    full_watchlist = bool(state.config.get("full_watchlist_prompt", False))
    _tail_size = candidate_tail_size(state.config)

    # Mission tracker (opt-in). Off: no block, no halt, no close-out sells.
    import mission as _mission
    _mission_block = _mission.prompt_block(mission_view)
    _mission_halt = _mission.buy_halt_reason(mission_view)
    if _mission_halt:
        print(f"  [mission] new buys refused this run: {_mission_halt}")

    import time as _time
    from datetime import datetime as _dt
    _pb_start = _time.time()
    _pb_started_at = _dt.now().isoformat()
    _evidence_at = datetime.now(timezone.utc)
    _held_evidence = _held_position_evidence(state, evaluated_at=_evidence_at)
    # Rebinds scored_candidates so the prompt, the menu record and the buy
    # validator all see the same heat facts. Off: the same objects, untouched.
    scored_candidates, _held_evidence, _social_heat_key_line = _apply_social_heat(
        state.config, scored_candidates, _held_evidence,
    )
    # Same contract for the audience facts (analyst coverage, volume surge).
    scored_candidates, _held_evidence, _audience_key_line = _apply_audience_facts(
        state.config, scored_candidates, _held_evidence, info_cache=info_cache,
    )
    # And the price-trajectory facts the scorer already computed.
    scored_candidates, _held_evidence, _price_key_line = _apply_price_facts(
        state.config, scored_candidates, _held_evidence,
        trajectories=price_trajectories, now=_evidence_at,
    )
    # And the mandate gate's ruling on each candidate, on enforcing desks.
    scored_candidates, _mandate_key_line = _apply_mandate_facts(
        state.config, scored_candidates, portfolio_id=state.portfolio_id, now=_evidence_at,
    )
    # What the PM is actually shown: the menu record, the trace and the
    # progress stream all count this, not the whole scored board.
    _presented = _presented_candidates(scored_candidates, full_watchlist, _tail_size)
    _prompt_sections = {}
    try:
        prompt, _blocks_included = _build_allocation_prompt(
            state=state,
            layer1_sells=layer1_sells,
            effective_stop_map=effective_stop_map,
            effective_stop_types=effective_stop_types,
            preservation=_pres,
            held_evidence_map=_held_evidence,
            section_sink=_prompt_sections,
            scored_candidates=scored_candidates,
            sector_map=sector_map,
            regime=regime,
            strategy_dna=strategy_dna,
            available_cash=available_cash,
            info_cache=info_cache,
            full_watchlist=full_watchlist,
            regime_analysis=regime_analysis,
            market_view=market_view,
            prompt_extras=prompt_extras,
            portfolio_id=state.portfolio_id,
            mode=mode,
            social_heat_key=_social_heat_key_line,
            audience_key=_audience_key_line,
            mission_block=_mission_block,
            price_key=_price_key_line,
            mandate_key=_mandate_key_line,
            candidate_tail_size=_tail_size,
            operator_plan_block=_plan_block,
        )
    except Exception as e:
        ai_mode = "mechanical_fallback"
        print(f"  [AI Allocator] Prompt construction failed: {e}")
        print("  [AI Allocator] Falling back to Layer 1 mechanical sells")
        _alert_ai_bypass(
            state.portfolio_id,
            f"prompt {type(e).__name__}: {str(e)[:200]}",
            len(layer1_sells),
            trace,
        )
        if trace is not None:
            try:
                from evaluation_runtime import record_mechanical_fallback
                record_mechanical_fallback(
                    portfolio_id=state.portfolio_id,
                    trace_id=trace.trace_id,
                    occurred_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    allocation_data={},
                    layer1_actions=layer1_sells,
                    menu_was_presented=False,
                )
            except Exception as _evaluation_exc:
                logging.exception(
                    "EVALUATION TELEMETRY FAILURE while recording pre-menu "
                    "mechanical fallback; allocation continues: %s", _evaluation_exc,
                )
        reviewed = [
            ReviewedAction(
                original=sell_action,
                decision=ReviewDecision.APPROVE,
                ai_reasoning=sell_action.reason,
                confidence=None,
            )
            for sell_action in layer1_sells
        ]
        return AllocationResult(
            portfolio_id=state.portfolio_id,
            actions=reviewed,
            ai_mode=ai_mode,
            journal_draft=None,
            claim_set=[],
            operator_plan_id=_plan_id,
            plan_response_problem=_plan_block_error,
        )

    if trace is not None:
        try:
            from evaluation_runtime import record_menu
            _evaluation_menu_recorded = record_menu(
                portfolio_id=state.portfolio_id,
                trace_id=trace.trace_id,
                occurred_at=_pb_started_at,
                candidates=_presented,
            )
        except Exception as _evaluation_exc:
            logging.exception(
                "EVALUATION TELEMETRY FAILURE while recording allocator menu; "
                "allocation continues: %s", _evaluation_exc,
            )

    if trace is not None:
        from decision_trace import AiAllocatorPromptStep as _APStep
        # blocks_included comes straight from the prompt builder — an explicit
        # manifest, not substring sniffing (which drifted and misreported).
        trace.add_step(_APStep(
            step_name="ai_allocator_prompt",
            started_at=_pb_started_at,
            duration_ms=int((_time.time() - _pb_start) * 1000),
            blocks_included=_blocks_included,
            prompt_char_count=len(prompt),
            prompt_text=prompt,
            candidate_count=len(_presented),
            held_count=len(held_tickers),
            section_spans=section_spans(prompt, _prompt_sections),
            presented_prices={
                str(c.get("ticker")): c.get("current_price")
                for c in _presented if c.get("ticker")
            },
        ))

    model = str(state.config.get("ai_model") or CLAUDE_MODEL).strip()
    if provider == "openai" and not state.config.get("ai_model"):
        raise ValueError("OpenAI PM route requires an explicit ai_model")

    # Reasoning effort for this money-critical path. ON by default
    # (DEFAULT_AI_EFFORT in schema.py); a portfolio opts out by setting
    # `ai_effort: ""` in its config. Opus 4.x controls thinking via adaptive
    # mode + output_config.effort (a level, not a token budget). Valid levels:
    # low | medium | high | xhigh | max.
    effort = normalize_effort(
        state.config.get("ai_effort", DEFAULT_AI_EFFORT), field="ai_effort"
    )
    try:
        _call_start = _time.time()
        _call_started_at = _dt.now().isoformat()

        # Progress: the PM starts reading. Real payload only.
        try:
            from analysis_progress import emit_stage as _emit_stage, \
                emit_thinking as _emit_thinking, emit_output_progress as _emit_out
            _emit_stage("pm_reading",
                        prompt_chars=len(prompt),
                        candidates=len(_presented),
                        scored=len(scored_candidates),
                        model=model,
                        effort=effort or "off")
        except Exception as _emit_exc:
            logging.warning("analyze %s: PM progress stream unavailable: %s",
                            state.portfolio_id, _emit_exc)
            def _emit_thinking(_): pass
            def _emit_out(_): pass

        if provider == "openai":
            try:
                response = call_openai_response(
                    client,
                    prompt=prompt,
                    model=model,
                    effort=effort,
                    max_output_tokens=(32000 if effort else 16000),
                    timeout=(600.0 if effort else 180.0),
                    on_reasoning=_emit_thinking,
                    on_output=_emit_out,
                )
            except OpenAIResponseError as exc:
                if trace is not None:
                    try:
                        from decision_trace import AiAllocatorCallStep as _ACStep
                        receipt = exc.receipt
                        trace.add_step(_ACStep(
                            step_name="ai_allocator_call",
                            started_at=_call_started_at,
                            duration_ms=receipt.elapsed_ms,
                            model=receipt.response_model or model,
                            response_char_count=receipt.output_chars,
                            response_token_count=(receipt.usage or {}).get("output_tokens"),
                            finish_reason=receipt.terminal_status,
                            raw_response="",
                            usage=receipt.usage,
                            request_id=receipt.request_id,
                            response_id=receipt.response_id,
                            terminal_status=receipt.terminal_status,
                            terminal_reason=receipt.terminal_reason,
                            terminal_error=receipt.terminal_error,
                            last_event=receipt.last_event,
                            max_tokens=receipt.max_output_tokens,
                            effort=receipt.effort,
                            requested_model=receipt.requested_model,
                            error=str(exc),
                        ))
                    except Exception:
                        logging.exception("Could not record failed OpenAI call receipt")
                raise
        else:
            from pm_contract import call_plan
            import hashlib
            _config_digest = hashlib.sha256(json.dumps(state.config, sort_keys=True, default=str).encode()).hexdigest()
            _evidence_started = _time.monotonic()
            def _recovery_allowed():
                # A fresh generation must belong to the same book/config snapshot.
                # Execution still independently fetches prices and revalidates.
                from portfolio_state import load_portfolio_state
                fresh = load_portfolio_state(fetch_prices=False, portfolio_id=state.portfolio_id)
                return (
                    _time.monotonic() - _evidence_started <= 15 * 60
                    and hashlib.sha256(json.dumps(fresh.config, sort_keys=True, default=str).encode()).hexdigest() == _config_digest
                    and fresh.transactions.equals(state.transactions)
                    and fresh.positions.reindex(columns=["ticker", "shares", "stop_loss", "take_profit"]).equals(state.positions.reindex(columns=["ticker", "shares", "stop_loss", "take_profit"]))
                    and fresh.cash == state.cash
                )
            def _record_attempt(receipt):
                if trace is not None:
                    from decision_trace import AiAllocatorCallStep
                    trace.add_step(AiAllocatorCallStep(
                        step_name="ai_allocator_call", model=model, **receipt))
            response = call_plan(
                client, prompt=prompt, model=model, effort=effort,
                on_thinking=_emit_thinking, on_output=_emit_out,
                on_attempt=_record_attempt, recovery_allowed=_recovery_allowed,
                sections=_prompt_sections, plan_given=_plan_given,
            )
        # Adaptive thinking may prepend thinking block(s) — grab the text block,
        # not content[0] (which would be a ThinkingBlock when it reasoned).
        response_text = ""
        for _b in (response.content or []):
            if getattr(_b, "type", None) == "text":
                response_text = _b.text
                break
        if not response_text and response.content:
            response_text = getattr(response.content[0], "text", "") or ""

        if trace is not None and provider == "openai":
            try:
                from decision_trace import AiAllocatorCallStep as _ACStep
                _usage = getattr(response, "usage", None)
                _tok = getattr(_usage, "output_tokens", None) if _usage else None
                _receipt = getattr(response, "receipt", None)
                trace.add_step(_ACStep(
                    step_name="ai_allocator_call",
                    started_at=_call_started_at,
                    duration_ms=int((_time.time() - _call_start) * 1000),
                    model=getattr(response, "model", model),
                    response_char_count=len(response_text),
                    response_token_count=_tok,
                    finish_reason=str(getattr(response, "stop_reason", "") or ""),
                    raw_response=response_text,
                    usage=_receipt.usage if _receipt else None,
                    request_id=_receipt.request_id if _receipt else None,
                    response_id=_receipt.response_id if _receipt else None,
                    terminal_status=_receipt.terminal_status if _receipt else None,
                    terminal_reason=_receipt.terminal_reason if _receipt else None,
                    terminal_error=_receipt.terminal_error if _receipt else None,
                    last_event=_receipt.last_event if _receipt else None,
                    max_tokens=_receipt.max_output_tokens if _receipt else None,
                    effort=_receipt.effort if _receipt else None,
                    requested_model=_receipt.requested_model if _receipt else None,
                ))
            except Exception:
                logging.exception("Could not record completed OpenAI call receipt")

        if not response_text or not response_text.strip():
            raise ValueError("Empty response from AI allocator")

        # H6 (2026-07-05 audit): a truncated response can parse as valid JSON
        # with a PARTIAL allocation plan (e.g. thinking consumed the budget and
        # the buys array got cut). Never act on a partial plan — raise so the
        # fallback path (which alerts) takes over.
        _stop_reason = str(getattr(response, "stop_reason", "") or "")
        if provider == "openai" and _stop_reason != "completed":
            raise ValueError(
                f"OpenAI allocation was not completed (stop_reason={_stop_reason or 'missing'})"
            )
        if _stop_reason == "max_tokens":
            raise ValueError(
                f"AI allocation truncated (stop_reason=max_tokens, "
                f"{len(response_text)} chars) — refusing to parse a partial plan"
            )

        _parse_start = _time.time()
        _parse_started_at = _dt.now().isoformat()
        _parse_cleanup: list[str] = []
        if provider == "anthropic":
            from pm_contract import parse_plan
            allocation_data = parse_plan(response_text, cleanup_applied=_parse_cleanup,
                                         plan_given=_plan_given)
            for _cleanup in _parse_cleanup:
                logging.warning(
                    "PM non-authoritative narrative omitted; action plan retained: %s",
                    _cleanup,
                )
        else:
            allocation_data = _parse_json(response_text)
        if _plan_given:
            # The plan response is prose about the plan, never a trade: take it
            # out of the proposal data and check it against the plan's items.
            import talk_plan as _talk_plan
            _raw_response = allocation_data.pop("plan_response", None)
            _dropped = next((c.split(": ", 1)[1] for c in _parse_cleanup
                             if c.startswith("dropped_plan_response: ")), None)
            if _raw_response is None and _dropped and _dropped != "missing":
                _plan_response_problem = f"The plan response did not match its format ({_dropped})."
            else:
                _plan_response, _plan_response_problem = _talk_plan.parse_plan_response(
                    _raw_response, operator_plan)
            if _plan_response_problem:
                logging.warning("analyze %s: plan %s response not used; trades kept: %s",
                                state.portfolio_id, _plan_id, _plan_response_problem)
        _pm_output_parsed = True
        # Keep the persisted handoff backwards-compatible: draft is a bounded
        # serialization of decision notes, never a proposed replacement journal.
        if "decision_notes" in allocation_data and state.config.get("journal_enabled", True):
            allocation_data["journal_update"] = json.dumps({
                "status": "UNVERIFIED_INTENT",
                "portfolio_thesis": allocation_data.get("portfolio_thesis", ""),
                "decision_notes": allocation_data["decision_notes"],
            }, ensure_ascii=False)
        _journal_enabled = bool(state.config.get("journal_enabled", True))
        # Identity before judgement: every proposal gets an immutable ID here,
        # so the ones validation rejects are still traceable end-to-end.
        _stamp_proposal_ids(allocation_data)
        if trace is not None:
            try:
                from evaluation_runtime import record_model_proposals
                record_model_proposals(
                    portfolio_id=state.portfolio_id,
                    trace_id=trace.trace_id,
                    occurred_at=_parse_started_at,
                    allocation_data=allocation_data,
                )
            except Exception as _evaluation_exc:
                logging.exception(
                    "EVALUATION TELEMETRY FAILURE while recording model proposals; "
                    "validation continues: %s", _evaluation_exc,
                )
        if trace is not None:
            from decision_trace import AiAllocatorParseStep as _APaStep
            trace.add_step(_APaStep(
                step_name="ai_allocator_parse",
                started_at=_parse_started_at,
                duration_ms=int((_time.time() - _parse_start) * 1000),
                cleanup_applied=_parse_cleanup,
                parsed_buys=list(allocation_data.get("allocation_plan") or []),
                parsed_sells=list(allocation_data.get("sells") or []),
                parsed_trims=list(allocation_data.get("trims") or []),
                journal_draft=(allocation_data.get("journal_update")
                               if _journal_enabled
                               and isinstance(allocation_data.get("journal_update"), str)
                               else None),
            ))

        # Journal DRAFT only (contract 2). This used to write journal.md right
        # here — before validation, before approval, before execution — which is
        # how "SOLD BRO in full" reached permanent memory on a cycle where the
        # sell was rejected and the book never changed. The draft now rides the
        # pending analysis slot and reaches journal.md only via
        # journal_finalizer, reconciled against real fills.
        _jd = allocation_data.get("journal_update")
        if _journal_enabled and _jd and isinstance(_jd, str) and _jd.strip():
            journal_draft = _jd
            print(f"  📓 Journal draft captured ({len(_jd.strip())} chars) — "
                  f"not committed until execution is reconciled")

        # Progress: decisions parsed — thesis + raw counts (pre-validation)
        try:
            from analysis_progress import emit_stage as _emit_stage2
            _emit_stage2("pm_decided",
                         raw_buys=len(allocation_data.get("allocation_plan") or []),
                         raw_sells=len(allocation_data.get("sells") or []),
                         buy_tickers=[str(b.get("ticker") or "") for b in
                                      (allocation_data.get("allocation_plan") or [])][:12],
                         sell_tickers=[str(s.get("ticker") or "") for s in
                                       (allocation_data.get("sells") or [])][:12],
                         thesis=str(allocation_data.get("portfolio_thesis") or "")[:400],
                         output_tokens=getattr(getattr(response, "usage", None), "output_tokens", None))
        except Exception as _emit_exc:
            logging.warning("analyze %s: PM-decided progress update failed: %s",
                            state.portfolio_id, _emit_exc)

        # Pass REAL cash — _validate_allocation now validates sells first and
        # adds only the VALIDATED proceeds to the buy budget (audit 3.5). The old
        # code added raw proceeds here, so a sell that validation later rejected
        # (e.g. a not-held one) still funded buys that then got silently
        # share-capped at execute time.

        # A won or failed sprint sells every holding: the PM's full sells stand,
        # anything it left (or only trimmed) gets a full sell, validated below.
        if (mission_view or {}).get("status") in (_mission.WON, _mission.FAILED):
            allocation_data["sells"] = _mission.close_out_sells(
                mission_view, allocation_data.get("sells"), state.positions,
            )

        _val_start = _time.time()
        _val_started_at = _dt.now().isoformat()
        valid_buys, ai_sells = _validate_allocation(
            allocation_data, available_cash, state.total_equity, scored_candidates,
            held_tickers=held_tickers,
            held_shares_map=held_shares_map,
            held_price_map=held_price_map,
            held_stop_map={**held_stop_map, **effective_stop_map},
            triggered_stop_tickers=triggered_stop_tickers,
            # Position-count and all other portfolio math is owned by the
            # canonical engine immediately below.
            max_position_pct=state.config.get("max_position_pct"),
            min_cash_pct=state.config.get("min_cash_pct", 0.0),
            strategy_dna=strategy_dna,
            require_mandate_evidence=True,
            mode=mode,
            halt_new_buys=_halt_buys,
            size_multiplier=_size_mult,
            held_evidence_map=_held_evidence,
            mission_halt_reason=_mission_halt,
        )

        response_model = getattr(response, "model", model)
        ai_actions = _convert_to_reviewed_actions(valid_buys, ai_sells, regime, ai_model=response_model)

        # One deterministic portfolio-math engine is called here and again
        # under the execution lock.  Analyze-time output is what the operator
        # actually sees and approves; execution may only retain or reduce it.
        from portfolio_config import constraint_policy_from_config
        from portfolio_constraint_bridge import apply_constraints
        _constraint_result = apply_constraints(
            policy=constraint_policy_from_config(state.config),
            state=state,
            actions=ai_actions,
            sector_map=sector_map,
            operative_stops={**held_stop_map, **effective_stop_map},
            execution_recheck=False,
        )
        ai_actions = list(_constraint_result.actions)
        _constraint_decisions = {
            decision.proposal_id: decision
            for decision in _constraint_result.report.decisions
        }
        for _drop in _constraint_result.drops:
            _reason = ", ".join(_drop.reason_codes) or "CONSTRAINT_REJECTED"
            print(f"  [Constraints] REJECTED {_drop.action_type} {_drop.ticker}: {_reason}")
            for _key in ("allocation_plan", "sells", "trims"):
                for _item in (allocation_data.get(_key) or []):
                    if isinstance(_item, dict) and _item.get("_proposal_id") == _drop.proposal_id:
                        _item["_validation_status"] = f"constraint engine: {_reason}"
                        break
        reviewed.extend(ai_actions)
        # Counted on the final accepted set, so a fallback never reports vetoes it did not make.
        # Modified: an accepted proposal whose size is not what the PM asked for, whether the
        # validator capped it (position cap, budget, held shares) or the constraint engine did.
        _asked: dict = {}
        for _key in ("allocation_plan", "sells", "trims"):
            for _item in (allocation_data.get(_key) or []):
                if isinstance(_item, dict) and _item.get("_proposal_id"):
                    try:
                        _asked[_item["_proposal_id"]] = int(float(_item.get("shares")))
                    except (TypeError, ValueError):
                        continue
        modified_ids = tuple(
            _r.original.proposal_id for _r in ai_actions
            if _asked.get(_r.original.proposal_id) is not None
            and int(_r.original.shares) != _asked[_r.original.proposal_id]
        )
        vetoed_by_type = {}
        for _v in _rejected_proposals(allocation_data, ai_actions):
            vetoed_by_type[_v["action_type"]] = vetoed_by_type.get(_v["action_type"], 0) + 1
        if _plan_given:
            # Safety checks run after the PM answered, so it cannot report a
            # trade they removed: a drop on a name the plan mentions is listed
            # as a departure by the system itself.
            import talk_plan as _talk_plan
            _plan_system_departures = _talk_plan.system_departures(
                operator_plan, _rejected_proposals(allocation_data, ai_actions))

        if trace is not None:
            try:
                from evaluation_runtime import record_validator_decisions
                record_validator_decisions(
                    portfolio_id=state.portfolio_id,
                    trace_id=trace.trace_id,
                    occurred_at=_val_started_at,
                    allocation_data=allocation_data,
                    accepted_actions=ai_actions,
                )
            except Exception as _evaluation_exc:
                logging.exception(
                    "EVALUATION TELEMETRY FAILURE while recording validator decisions; "
                    "allocation continues: %s", _evaluation_exc,
                )

        # Once canonical validation has completed, a later trace/formatting
        # error must not replace valid AI decisions with mechanical fallback.
        # It is observability failure, not allocator failure.
        claim_set = _build_claim_set(allocation_data, ai_actions)
        _validation_committed = True

        if trace is not None:
            from decision_trace import AiAllocatorValidateStep as _AVStep
            _validations: list[dict] = []
            for r in ai_actions:
                _decision = _constraint_decisions.get(r.original.proposal_id)
                _mods: list[str] = []
                if (_decision is not None
                        and _decision.authorized_shares != _decision.requested_shares):
                    _mods.append(
                        f"shares {_decision.requested_shares}→{_decision.authorized_shares}"
                    )
                if _decision is not None:
                    _mods.extend(reason.value for reason in _decision.reason_codes)
                _mf_validation = ((r.original.mandate_fit or {}).get("validation")
                                  if isinstance(r.original.mandate_fit, dict) else None)
                _validations.append({
                    "proposal_id": r.original.proposal_id,
                    "ticker": r.original.ticker,
                    "action_type": r.original.action_type,
                    "shares": r.original.shares,
                    "price": r.original.price,
                    "stop_loss": r.original.stop_loss,
                    "take_profit": r.original.take_profit,
                    "accepted": True,
                    "modifications": _mods,
                    "rejection_reason": None,
                    "mandate_evidence": _mf_validation,
                })
            # Audit 5.2: also record REJECTED proposals so the trace stops
            # claiming 100% acceptance. Matching is now by immutable
            # proposal_id rather than (ticker, action_type) — duplicate tickers
            # across actions are real, and a rejected proposal keeps its
            # identity instead of surfacing as `proposal_id: None`.
            for _rej in _rejected_proposals(allocation_data, ai_actions):
                _validations.append({
                    "proposal_id": _rej["proposal_id"],
                    "ticker": _rej["ticker"],
                    "action_type": _rej["action_type"],
                    "shares": _rej["shares"],
                    "price": _rej["price"],
                    "stop_loss": _rej.get("stop_loss"),
                    "take_profit": _rej.get("take_profit"),
                    "accepted": False, "modifications": [],
                    "rejection_reason": _rej["validation_status"],
                    "mandate_evidence": _rej.get("mandate_evidence"),
                })
            trace.add_step(_AVStep(
                step_name="ai_allocator_validate",
                started_at=_val_started_at,
                duration_ms=int((_time.time() - _val_start) * 1000),
                validations=_validations,
            ))

        ai_mode = successful_ai_mode

        thesis = allocation_data.get("portfolio_thesis", "")
        if thesis:
            print(f"\n  AI Portfolio Thesis: {thesis[:250]}{'...' if len(thesis) > 250 else ''}")
        print(f"  AI allocation: {len(valid_buys)} buy(s), {len(ai_sells)} sell(s)")

    except Exception as e:
        if _validation_committed:
            ai_mode = successful_ai_mode
            print(f"  [AI Allocator] Post-validation bookkeeping failed (AI decisions kept): {e}")
        else:
            ai_mode = "mechanical_fallback"
            print(f"  [AI Allocator] Error during AI allocation: {e}")
            print("  [AI Allocator] Falling back to Layer 1 mechanical sells")
            _alert_ai_bypass(state.portfolio_id, f"{type(e).__name__}: {str(e)[:200]}",
                             len(layer1_sells), trace)
            # If validation failed after partially constructing AI actions,
            # none of those actions survived canonical validation. Only the
            # explicit Layer-1 fallback may leave this branch.
            reviewed = []
            modified_ids = ()
            vetoed_by_type = {}
            claim_set = _rejected_proposals(allocation_data, [])
            if trace is not None:
                try:
                    from evaluation_runtime import record_mechanical_fallback
                    record_mechanical_fallback(
                        portfolio_id=state.portfolio_id,
                        trace_id=trace.trace_id,
                        occurred_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        allocation_data=allocation_data,
                        layer1_actions=layer1_sells,
                        menu_was_presented=_evaluation_menu_recorded,
                    )
                except Exception as _evaluation_exc:
                    logging.exception(
                        "EVALUATION TELEMETRY FAILURE while recording thrown-client "
                        "mechanical fallback; allocation continues: %s", _evaluation_exc,
                    )
            for sell_action in layer1_sells:
                reviewed.append(ReviewedAction(
                    original=sell_action,
                    decision=ReviewDecision.APPROVE,
                    ai_reasoning=sell_action.reason,
                    confidence=None,
                ))

    return AllocationResult(
        portfolio_id=state.portfolio_id,
        actions=reviewed,
        ai_mode=ai_mode,
        journal_draft=journal_draft,
        claim_set=claim_set,
        journal_contract="pm-plan-v1" if journal_draft and "decision_notes" in allocation_data else None,
        operator_plan_id=_plan_id,
        plan_consumed=bool(_plan_given and _pm_output_parsed and ai_mode != "mechanical_fallback"),
        plan_response=_plan_response if _plan_given else None,
        plan_response_problem=_plan_response_problem,
        plan_system_departures=_plan_system_departures,
        modified_ids=modified_ids,
        vetoed_by_type=vetoed_by_type,
    )


def _rejected_proposals(allocation_data: dict, ai_actions: list) -> list:
    """Parsed proposals that did not survive validation, keyed by proposal_id."""
    accepted_ids = {
        str(a.original.proposal_id) for a in ai_actions if a.original.proposal_id
    }
    out = []
    for key, action_type, reason in (
        ("allocation_plan", "BUY",
         "dropped in validation (off-universe / cap / budget / stop-target)"),
        ("sells", "SELL",
         "dropped in validation (not-held / share-cap / bad numbers)"),
    ):
        for item in (allocation_data.get(key) or []):
            if not isinstance(item, dict):
                continue
            pid = str(item.get("_proposal_id") or "")
            if pid and pid in accepted_ids:
                continue
            mandate_fit = item.get("mandate_fit")
            mandate_validation = (
                mandate_fit.get("validation")
                if isinstance(mandate_fit, dict) else None
            )
            validation_status = reason
            if (isinstance(mandate_validation, dict)
                    and mandate_validation.get("status") == MandateEvidenceStatus.REJECTED.value):
                codes = mandate_validation.get("reason_codes") or []
                validation_status = "mandate evidence rejected: " + ",".join(map(str, codes))
            out.append({
                "proposal_id": pid or None,
                "ticker": str(item.get("ticker", "")).strip().upper(),
                "action_type": action_type,
                "shares": item.get("shares"),
                "price": item.get("price"),
                "stop_loss": item.get("stop_loss"),
                "take_profit": item.get("take_profit"),
                "validation_status": item.get("_validation_status") or validation_status,
                "mandate_fit": mandate_fit,
                "mandate_evidence": mandate_validation,
            })
    return out


def _build_claim_set(allocation_data: dict, ai_actions: list) -> list:
    """Full proposal set for reconciliation — accepted first, then rejected."""
    claim_set = [
        {
            "proposal_id": a.original.proposal_id,
            "ticker": a.original.ticker,
            "action_type": a.original.action_type,
            "shares": a.original.shares,
            "price": a.original.price,
            "validation_status": None,
            "mandate_fit": a.original.mandate_fit,
            "mandate_evidence": (
                a.original.mandate_fit.get("validation")
                if isinstance(a.original.mandate_fit, dict) else None
            ),
        }
        for a in ai_actions
    ]
    claim_set.extend(_rejected_proposals(allocation_data, ai_actions))
    return claim_set


def _alert_ai_bypass(portfolio_id, reason: str, n_mech_sells: int, trace=None) -> None:
    """H2 (2026-07-05 audit): the AI-bypass fallback was SILENT — an expired
    key or Opus outage put every portfolio in unmonitored sells-only mode
    indefinitely, a directional behavior change nobody saw. Log it and record
    it in the decision trace, which the dashboard reads. Never raises.
    """
    # Never alert for a test/scratch portfolio — a leftover _test_pipeline_* /
    # test-* desk analyzed outside pytest must not raise a fleet alarm.
    _pid = str(portfolio_id or "")
    if _pid.startswith("_test") or _pid.startswith("test-") or _pid.startswith("_scratch"):
        print(f"  [AI Allocator] bypass alert suppressed for test portfolio {_pid}")
        return
    msg = (f"[{portfolio_id}] AI allocator BYPASSED — {reason}\n"
           f"All buys dropped; {n_mech_sells} mechanical stop-loss sell(s) only. "
           f"Fix the AI path or the portfolio trades sells-only until then.")
    # The dashboard shows this from the trace step recorded below (desk
    # exception + dock obligation); the log line is for the cron/service logs.
    print(f"  [AI Allocator] {msg}")
    if trace is not None:
        try:
            # A registered step type, NOT a bare BaseStep. BaseStep is absent
            # from STEP_REGISTRY, so adding one made the whole trace fail to
            # serialize — recording the fallback was what destroyed the record
            # of the run that fell back (maxfork, 2026-07-22).
            from decision_trace import AiAllocatorFallbackStep as _FBStep
            from datetime import datetime as _dt
            trace.add_step(_FBStep(
                step_name="ai_allocator_fallback",
                started_at=_dt.now().isoformat(),
                duration_ms=0,
                error=f"{reason} (mechanical_sells={n_mech_sells})",
                reason=reason,
                mechanical_sells=n_mech_sells,
            ))
        except Exception as trace_exc:
            logging.warning("analyze %s: AI-bypass step not recorded in the decision "
                            "trace: %s", portfolio_id, trace_exc)


# ─── Prompt Builder ────────────────────────────────────────────────────────────

def _pos_float(pos, key: str) -> float:
    """Read a numeric position field, coercing NaN/None/'' to 0.0.

    NaN floats are truthy, so `pos.get(k, 0) or 0` returns NaN — see the
    data-model gotchas in CLAUDE.md.
    """
    try:
        v = float(pos.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(v) else v


# Phrases that mean "this sell is justified by a stop being hit". If Claude uses
# any of these, the risk layer is the only authority allowed to confirm it —
# see _validate_allocation's stop-breach guard.
# The two halves of a breach claim must sit inside one clause, so an unrelated
# "Thesis broken. Stop $161.58" doesn't read as a breach claim. _CLAUSE is "any
# char except a clause break", where a "." only counts as a break when it isn't
# a decimal point — otherwise "$346.49 broken" would be split mid-price.
_BREACH_VERB = r"breach|broke|broken|break|trigger|violat|blown|blew|hit|exceed"
_CLAUSE = r"(?:[^.;\n]|\.(?=\d))"
_STOP_CLAIM_RE = re.compile(
    # "stop $346.49 broken", "stop loss triggered", "stop breach"
    rf"\bstop\w*(?:[\s\-_]*loss(?:es)?)?\b{_CLAUSE}{{0,40}}?\b(?:{_BREACH_VERB})"
    # "broke below my hard stop", "cleanly through my stop".
    # `\w*` is NOT allowed after through/below/under — "Underperforming"
    # matched "under" and flagged unrelated sells (audit of 611 live sells).
    rf"|\b(?:{_BREACH_VERB})\w*\b{_CLAUSE}{{0,40}}?\bstop\b"
    rf"|\b(?:through|below|under)\b{_CLAUSE}{{0,40}}?\bstop\b"
    # "stopped out"
    r"|\bstop\w*[\s\-_]+out\b"
    # "honoring the stop", "firing the stop"
    r"|\b(?:honou?r|fir)\w*[\s\-_]+(?:the|my|its|a)?[\s\-_]*stop\b",
    re.IGNORECASE,
)


# A breach claim that is DENIED is not a claim. The prompt tells the PM the risk
# layer is the only authority on breaches, so it says "NOT a stop breach" — and
# that disclaimer used to trip the guard, blocking 11/11 live sells 2026-07-22..26
# (BRO 5x over 4 days) with zero true positives. Only "not"/"never"/"n't" count,
# and only immediately before the claim inside the SAME clause: "no bounce, stop
# broken" and "Thesis is not intact. Stop $161.58 broken" must still block.
_NEGATION_RE = re.compile(r"\b(?:not|never|n't)\b", re.IGNORECASE)
# "not/never/n't" may sit a few words back inside the clause ("NOT a stop
# breach"). Bare "no" only counts when it directly abuts the claim ("No
# stop-breach claim") — otherwise "No bounce, stop broken" would disarm itself.
# A causal denial ("not because of a stop breach", "rather than a stop breach")
# runs past the 12-character window above, so it is matched by phrase: on
# 2026-12-21 Quiet Strength's AMPH exit was blocked by exactly that wording,
# which also cost the buy that needed its slot.
_NEG_TAIL_RE = re.compile(
    rf"(?:\b(?:not|never|n't)\b{_CLAUSE}{{0,12}}?|\bno\b[\s\-]*"
    r"|\b(?:not|never)\s+(?:because\s+of|due\s+to|owing\s+to|on\s+account\s+of|for|over|from|on)"
    r"\s+(?:(?:a|an|the|any|my|its)\s+)?"
    r"|\b(?:rather\s+than|instead\s+of)\s+(?:(?:a|an|the|any)\s+)?"
    r")[\s\-—,(]*$",
    re.IGNORECASE,
)
_PROSPECTIVE_STOP_RE = re.compile(
    r"\b(?:could|would|may|might|likely|before|approach\w*|near\w*|proximity|"
    r"risk(?:s|ed|ing)?\s+of|invite\w*)\b[^.;\n]{0,45}$",
    re.IGNORECASE,
)
_PROSPECTIVE_STOP_MATCH_RE = re.compile(
    r"\bstop[-\s]+triggered\s+(?:sale|exit)|\bstop\w*[\s\-_]+out\b[^.;\n]{0,20}\b(?:next|future|later)\b",
    re.IGNORECASE,
)


def _claims_stop_breach(reasoning: str) -> bool:
    """True if the sell rationale ASSERTS a stop was hit/breached.

    A negated mention ("NOT a stop breach", "not a stop-breach claim") asserts
    the opposite and does not arm the guard. One un-negated claim anywhere still
    blocks — the guard stays fail-safe.
    """
    if not reasoning:
        return False
    text = str(reasoning)
    for m in _STOP_CLAIM_RE.finditer(text):
        # Negation sitting inside the match ("stop (NOT a stop breach"), or
        # directly before it ("NOT a " + "stop breach").
        if _NEGATION_RE.search(m.group(0)):
            continue
        if _NEG_TAIL_RE.search(text[:m.start()]):
            continue
        # A forward-looking risk is not an assertion that the stop has already
        # fired. This distinction matters for proactive exits near a stop.
        clause_lead = text[max(0, m.start() - 55):m.start()]
        if _PROSPECTIVE_STOP_RE.search(clause_lead):
            continue
        if _PROSPECTIVE_STOP_MATCH_RE.search(m.group(0)):
            continue
        return True  # an un-negated breach claim
    return False


def _format_typed_evidence(candidate: dict) -> tuple[str, str]:
    """Render exact values once; group provenance instead of repeating it."""
    values: dict[str, object] = {}
    provenance: dict[tuple, list[str]] = {}
    for fact in candidate.get("evidence_facts") or []:
        if not isinstance(fact, dict) or fact.get("value") is None:
            continue
        values[str(fact.get("field"))] = fact.get("value")
        provenance.setdefault((
            fact.get("kind"), fact.get("source"), fact.get("as_of"),
            fact.get("age_days"), fact.get("status"),
        ), []).append(str(fact.get("field")))
    source_counts: dict[str, int] = {}
    for _, source, _, _, _ in provenance:
        key = str(source or "?")
        source_counts[key] = source_counts.get(key, 0) + 1
    provenance_parts = []
    for (_, source, as_of, age, status), fields in provenance.items():
        source_key = str(source or "?")
        suffix = f"[{','.join(fields)}]" if source_counts[source_key] > 1 else ""
        provenance_parts.append(
            f"{source_key}@{as_of or '?'}|{age if age is not None else '?'}d|"
            f"{status}{suffix}"
        )
    rendered = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return (rendered if values else "{}", ";".join(provenance_parts) or "none")


def _no_data_note(candidate: dict) -> str:
    """Mark a blank fundamentals category; empty for names with real data.

    The derived score for a category with no data is a neutral 50 placeholder.
    Absent key (older rows, caches, fixtures) means real data: no mark.
    """
    blank = [str(n) for n in (candidate.get("no_data_factors") or [])]
    if not blank:
        return ""
    return (f"NO DATA: {' and '.join(blank)} (the 50 shown is blank, "
            f"not a rating)")


def _typed_evidence_schema(scored_candidates: list, held_evidence_map: dict | None) -> str:
    """Render the field type/semantic legend once for the whole prompt."""
    schema: dict[str, tuple[str, tuple[str, ...], str]] = {}
    catalogs = [c.get("evidence_facts") or [] for c in scored_candidates]
    catalogs.extend((held_evidence_map or {}).values())
    for facts in catalogs:
        for fact in facts:
            if not isinstance(fact, dict) or fact.get("value") is None:
                continue
            field = str(fact.get("field") or "")
            shape = (
                str(fact.get("kind") or ""),
                tuple(fact.get("semantics") or ()),
                str(fact.get("source") or "?"),
            )
            if not field:
                continue
            if field in schema and schema[field] != shape:
                raise ValueError(f"conflicting typed-evidence schema for {field}")
            schema[field] = shape
    return ",".join(
        f"{field}[{kind}/{'+'.join(semantics)}/{source}]"
        for field, (kind, semantics, source) in schema.items()
    ) or "none"


def _held_position_evidence(state, *, evaluated_at: datetime) -> dict[str, list[dict]]:
    """Current, prompt-visible facts for safe press-a-winner proposals.

    Held names are intentionally absent from the watchlist candidate catalog.
    Without this separate catalog every press would fail evidence validation;
    accepting it without evidence would be a bypass. These are modest ledger
    facts, not a claim that current performance proves mandate fit.
    """
    out: dict[str, list[dict]] = {}
    if state.positions is None or state.positions.empty:
        return out
    for _, pos in state.positions.iterrows():
        ticker = str(pos.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        shares = int(_pos_float(pos, "shares"))
        pnl_pct = round(_pos_float(pos, "unrealized_pnl_pct"), 1)
        market_value = _pos_float(pos, "market_value")
        weight_pct = round(
            market_value / state.total_equity * 100 if state.total_equity > 0 else 0.0,
            1,
        )
        facts = []
        for field_name, value in (
            ("held_shares", shares),
            ("held_unrealized_pnl_pct", pnl_pct),
            ("held_weight_pct", weight_pct),
        ):
            facts.append(evidence_fact_to_dict(EvidenceFact(
                field=field_name, value=value, kind=EvidenceKind.RAW_VALUE,
                semantics=frozenset({EvidenceSemantic.MARKET_BEHAVIOR}),
                source="portfolio_state", as_of=evaluated_at, age_days=0.0,
                status=EvidenceStatus.CURRENT,
            )))
        out[ticker] = facts
    return out


SOCIAL_HEAT_SWITCH = "social_heat_prompt"
# Per-desk switch for the FACTOR EFFICACY block in the PM prompt. Off when absent.
FACTOR_EFFICACY_SWITCH = "factor_efficacy_prompt"
SOCIAL_HEAT_FIELD = "social_heat"
SOCIAL_HEAT_SOURCE = "apewisdom"


def _social_heat_fact(reading, ticker: str) -> dict:
    """The typed ``social_heat`` fact for one ticker from one ApeWisdom read.

    No reading means UNKNOWN with status UNKNOWN, never COLD: a failed read
    must not look like "nobody is talking about it". A cited UNKNOWN cannot
    support a buy (the mandate validator never verifies an UNKNOWN status).
    """
    heat = reading.heat(ticker)
    if heat is None:
        fact = EvidenceFact(
            field=SOCIAL_HEAT_FIELD, value="UNKNOWN", kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({EvidenceSemantic.MARKET_BEHAVIOR}),
            source=SOCIAL_HEAT_SOURCE, as_of=None, age_days=None,
            status=EvidenceStatus.UNKNOWN,
        )
    else:
        fact = EvidenceFact(
            field=SOCIAL_HEAT_FIELD, value=heat, kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({EvidenceSemantic.MARKET_BEHAVIOR}),
            source=SOCIAL_HEAT_SOURCE, as_of=reading.as_of, age_days=0.0,
            status=EvidenceStatus.CURRENT,
        )
    return evidence_fact_to_dict(fact)


def _social_heat_key(reading) -> str:
    """The one-time legend for ``social_heat``, with the read's provenance."""
    read_at = (f", read {reading.as_of.strftime('%Y-%m-%d %H:%M')} UTC"
               if reading.ok and reading.as_of is not None else "")
    unknown = "" if reading.ok else " UNKNOWN = no rank reading."
    return (
        f"SOCIAL HEAT KEY: social_heat = retail attention by ApeWisdom top-100 "
        f"Reddit mention rank{read_at}. SPIKING = rank 1-10, HOT = rank 11-50, "
        f"WARM = rank 51-100, COLD = not in the top 100.{unknown}"
    )


def _apply_social_heat(config: dict, scored_candidates: list,
                       held_evidence: dict, *, read=None):
    """Add a typed ``social_heat`` fact to every candidate and holding.

    Off unless the desk sets ``social_heat_prompt: true``. Off returns the very
    same objects and reads nothing, so the prompt is byte-identical. On makes
    one bounded ApeWisdom read (``social_sentiment.read_heat``) for the whole
    run; holdings need it because they are usually not on the watchlist.
    Candidate dicts are copied, never mutated: the caller's list is shared.

    Returns ``(candidates, held_evidence, key_line_or_None)``.
    """
    if not bool((config or {}).get(SOCIAL_HEAT_SWITCH, False)):
        return scored_candidates, held_evidence, None
    if read is None:
        from social_sentiment import read_heat as read
    reading = read()
    candidates = [
        {**c, "evidence_facts": [*(c.get("evidence_facts") or []),
                                 _social_heat_fact(reading, c.get("ticker", ""))]}
        for c in scored_candidates
    ]
    held = {
        ticker: [*facts, _social_heat_fact(reading, ticker)]
        for ticker, facts in (held_evidence or {}).items()
    }
    return candidates, held, _social_heat_key(reading)


AUDIENCE_SWITCH = "audience_facts_prompt"
ANALYST_COUNT_FIELD = "analyst_count"
ANALYST_COUNT_SOURCE = "yfinance.info"
VOLUME_SURGE_FIELD = "volume_surge"
VOLUME_SURGE_SOURCE = "bar_store"
AUDIENCE_KEY_LINE = (
    "AUDIENCE KEY: analyst_count = number of sell-side analysts covering the "
    "stock (Yahoo); 0 = Yahoo lists no analyst coverage. volume_surge = "
    "average daily volume over the last 10 sessions divided by the average "
    "over the last 63 sessions (1.00 = usual volume, above 1 = more trading "
    "than usual). UNKNOWN = no figure."
)


def _audience_fact(field: str, semantic: EvidenceSemantic, source: str,
                   observation) -> dict:
    """One typed audience fact; no observation means UNKNOWN, not a guess.

    A cited UNKNOWN cannot support a buy (the mandate validator never
    verifies an UNKNOWN status).
    """
    if observation is None:
        fact = EvidenceFact(
            field=field, value="UNKNOWN", kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({semantic}), source=source, as_of=None,
            age_days=None, status=EvidenceStatus.UNKNOWN,
        )
    else:
        fact = EvidenceFact(
            field=field, value=observation.value, kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({semantic}), source=source,
            as_of=observation.as_of, age_days=observation.age_days,
            status=observation.status,
        )
    return evidence_fact_to_dict(fact)


def _audience_facts_for(reading, ticker: str) -> list[dict]:
    key = str(ticker or "").strip().upper()
    return [
        _audience_fact(ANALYST_COUNT_FIELD, EvidenceSemantic.ANALYST_COVERAGE,
                       ANALYST_COUNT_SOURCE, reading.analysts.get(key)),
        _audience_fact(VOLUME_SURGE_FIELD, EvidenceSemantic.MARKET_BEHAVIOR,
                       VOLUME_SURGE_SOURCE, reading.volume.get(key)),
    ]


def _apply_audience_facts(config: dict, scored_candidates: list,
                          held_evidence: dict, *, info_cache: Optional[dict] = None,
                          read=None):
    """Add typed ``analyst_count`` and ``volume_surge`` facts to candidates and holdings.

    Off unless the desk sets ``audience_facts_prompt: true``. Off returns the
    very same objects and reads nothing, so the prompt is byte-identical. On
    reads local data only (``audience_facts.read_audience``: this run's
    ``.info``, the shared ``.info`` cache, one bar-store read). Candidate dicts
    are copied, never mutated. Scoring, gates and sizing never see these.

    Returns ``(candidates, held_evidence, key_line_or_None)``.
    """
    if not bool((config or {}).get(AUDIENCE_SWITCH, False)):
        return scored_candidates, held_evidence, None
    if read is None:
        from audience_facts import read_audience as read
    reading = read(scored_candidates, list((held_evidence or {}).keys()),
                   info_cache=info_cache)
    candidates = [
        {**c, "evidence_facts": [*(c.get("evidence_facts") or []),
                                 *_audience_facts_for(reading, c.get("ticker", ""))]}
        for c in scored_candidates
    ]
    held = {
        ticker: [*facts, *_audience_facts_for(reading, ticker)]
        for ticker, facts in (held_evidence or {}).items()
    }
    return candidates, held, AUDIENCE_KEY_LINE


PRICE_FACTS_SWITCH = "price_facts_prompt"
PRICE_FACT_FIELDS = ("return_5d", "return_20d", "return_60d", "rsi_14", "atr_pct")
PRICE_FACTS_SOURCE = "stock_scorer"
# Bars this old still read CURRENT across a long weekend; older is STALE.
PRICE_FACTS_CURRENT_MAX_AGE_DAYS = 5.0
PRICE_KEY_LINE = (
    "PRICE KEY: return_5d, return_20d, return_60d = % price change from the "
    "first to the last of the most recent 5, 20 and 60 daily closes. rsi_14 = "
    "14-session RSI (0-100). atr_pct = average true range over the last 14 "
    "sessions as % of the last close (a typical day's range). Computed from "
    "the daily bars the scores use, so the last close can be older than "
    "decision_price. A missing field means there were too few bars to compute it."
)


def _price_facts_for(trajectory: Optional[dict], *, now: datetime) -> list[dict]:
    """Typed price facts from one ``StockScore.price_facts`` dict; [] when none.

    ``as_of`` is the last bar's session close (16:00 ET), never later than
    ``now``: an intraday bar is as of now, not of a close that has not happened.
    """
    if not trajectory:
        return []
    as_of = None
    age = None
    status = EvidenceStatus.UNKNOWN
    session = trajectory.get("session")
    if session:
        try:
            from zoneinfo import ZoneInfo
            close = datetime.combine(
                date.fromisoformat(str(session)), datetime.min.time().replace(hour=16),
                tzinfo=ZoneInfo("America/New_York"),
            )
            as_of = min(close, now)
            age = round(max(0.0, (now - as_of).total_seconds() / 86400), 2)
            status = (EvidenceStatus.CURRENT if age <= PRICE_FACTS_CURRENT_MAX_AGE_DAYS
                      else EvidenceStatus.STALE)
        except (TypeError, ValueError) as exc:
            logging.warning("price facts: unreadable session %r: %s", session, exc)
    facts = []
    for field_name in PRICE_FACT_FIELDS:
        value = trajectory.get(field_name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if not math.isfinite(float(value)):
            continue
        facts.append(evidence_fact_to_dict(EvidenceFact(
            field=field_name, value=value, kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({EvidenceSemantic.MARKET_BEHAVIOR}),
            source=PRICE_FACTS_SOURCE, as_of=as_of, age_days=age, status=status,
        )))
    return facts


def _apply_price_facts(config: dict, scored_candidates: list, held_evidence: dict,
                       *, trajectories: Optional[dict], now: datetime):
    """Add typed price-trajectory facts to every candidate and holding that has them.

    Off unless the desk sets ``price_facts_prompt: true``. Off returns the very
    same objects, so the prompt is byte-identical. On reads nothing new: the
    values come from the scorer's ``StockScore.price_facts`` (candidates from
    Analyze's scoring, holdings from the risk layer's re-score), passed in as
    ``trajectories`` {ticker: price_facts}. Candidate dicts are copied, never
    mutated.

    Returns ``(candidates, held_evidence, key_line_or_None)``.
    """
    if not bool((config or {}).get(PRICE_FACTS_SWITCH, False)):
        return scored_candidates, held_evidence, None
    trajectories = {str(t).strip().upper(): v for t, v in (trajectories or {}).items()}
    candidates = [
        {**c, "evidence_facts": [
            *(c.get("evidence_facts") or []),
            *_price_facts_for(trajectories.get(str(c.get("ticker") or "").upper()), now=now),
        ]}
        for c in scored_candidates
    ]
    held = {
        ticker: [*facts, *_price_facts_for(trajectories.get(str(ticker).upper()), now=now)]
        for ticker, facts in (held_evidence or {}).items()
    }
    return candidates, held, PRICE_KEY_LINE


# The mandate gate's ruling on each candidate, on desks whose gate is enforcing.
# Yahoo's description is cut to 140 characters, which on AI Frontier read "offers
# various products and platforms in the United States, Europe..." for Alphabet:
# the PM skipped GOOGL, MSFT, AMZN and META for want of evidence the gate already
# had (2026-12-18).
MANDATE_FACT_FIELDS = ("mandate_verdict", "mandate_reason")
MANDATE_FACTS_SOURCE = "mandate_gate"
MANDATE_KEY_LINE = (
    "MANDATE KEY: mandate_verdict = this desk's own check of the company against "
    "YOUR MANDATE (in = clear fit, borderline = partial fit, out = does not fit). "
    "mandate_reason = why, from what the company does. Cite mandate_reason as "
    "evidence of mandate fit. Neither says anything about price, timing or "
    "whether the stock is a good buy. A missing field means not yet checked."
)


def _apply_mandate_facts(config: dict, scored_candidates: list, *, portfolio_id: str,
                         now: datetime, read=None):
    """Add the mandate gate's verdict and reason to every candidate that has one.

    Off unless the desk's gate is on ``enforce``. Off returns the very same
    object, so the prompt is byte-identical. Candidates only: the gate never
    sells, so holdings are not shown a verdict that could argue for one.
    Candidate dicts are copied, never mutated. A read failure is logged and the
    brief goes out without these facts.

    Returns ``(candidates, key_line_or_None)``.
    """
    if read is None:
        from mandate_gate import pm_verdicts as read
    try:
        verdicts = read(portfolio_id, config, [c.get("ticker") for c in scored_candidates])
    except Exception as exc:
        logging.error("mandate facts for %s unavailable, brief built without them: %s",
                      portfolio_id, exc)
        return scored_candidates, None
    if not verdicts:
        return scored_candidates, None

    def facts_for(ticker) -> list[dict]:
        row = verdicts.get(str(ticker or "").strip().upper())
        if not row:
            return []
        as_of = now
        if row.get("judged_at"):
            try:
                as_of = min(datetime.fromisoformat(str(row["judged_at"])).astimezone(), now)
            except ValueError as exc:
                logging.warning("mandate facts: unreadable judged_at for %s: %s", ticker, exc)
        age = round((now - as_of).total_seconds() / 86400, 2)
        # Always CURRENT: each scan re-judges a company whose facts changed.
        return [evidence_fact_to_dict(EvidenceFact(
            field=field_name, value=value, kind=EvidenceKind.RAW_VALUE,
            semantics=frozenset({EvidenceSemantic.BUSINESS_IDENTITY}),
            source=MANDATE_FACTS_SOURCE, as_of=as_of, age_days=age,
            status=EvidenceStatus.CURRENT,
        )) for field_name, value in zip(MANDATE_FACT_FIELDS, (row["verdict"], row["reason"]))]

    return [
        {**c, "evidence_facts": [*(c.get("evidence_facts") or []), *facts_for(c.get("ticker"))]}
        for c in scored_candidates
    ], MANDATE_KEY_LINE


# The tail line shows the facts PMs cite most often (decision traces, 226
# buys): revenue_growth, earnings_growth and forward_pe, after the composite
# score and market cap. Price facts follow when price_facts_prompt is on, and
# the mandate gate's ruling when the desk's gate is enforcing.
TAIL_FACT_FIELDS = ("composite_score", "market_cap_m", "revenue_growth",
                    "earnings_growth", "forward_pe", *PRICE_FACT_FIELDS,
                    *MANDATE_FACT_FIELDS)


def _tail_line(candidate: dict, sector: str) -> str:
    """One compact, citable line for a candidate past the detailed top 50."""
    by_field = {
        str(f.get("field")): f for f in (candidate.get("evidence_facts") or [])
        if isinstance(f, dict) and f.get("value") is not None
    }
    values = {name: by_field[name]["value"] for name in TAIL_FACT_FIELDS if name in by_field}
    not_current = [name for name in values
                   if str(by_field[name].get("status")) != EvidenceStatus.CURRENT.value]
    rendered = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    price = candidate.get("current_price", 0) or 0
    line = (f"\n  {candidate['ticker']} | ${float(price):.2f} | {sector or 'Unknown'} "
            f"| typed_facts={rendered}")
    if not_current:
        line += f" | not_current={','.join(not_current)}"
    return line


def _lesson_regime_filter(state, regime_on: bool, trend_view: bool,
                          market_view: Optional[MarketView]) -> Optional[str]:
    """The tag the PM's own lessons are filtered by; None shows them all.

    Trend view: the current Trend (UP or DOWN), or UNKNOWN when the view is
    unknown (then only ALL-tagged and ledger-grounded lessons show). Classic:
    the 3-way label, as before.
    """
    if not regime_on:
        return None
    if trend_view:
        return market_view.trend if market_view is not None and market_view.ok else "UNKNOWN"
    return state.regime.value if state.regime else "UNKNOWN"


def render_positions_block(state, *, sector_map: dict, effective_stop_map: Optional[dict] = None,
                           effective_stop_types: Optional[dict] = None,
                           held_evidence_map: Optional[dict] = None,
                           portfolio_id: Optional[str] = None) -> str:
    """The brief's CURRENT POSITIONS block, from the books in ``state``.

    Moved out of ``_build_allocation_prompt`` unchanged (Talk First, Task 2.3)
    so the chat words the books exactly as the brief does. With no
    ``effective_stop_map`` every stop is the stored fixed stop."""
    if not state.positions.empty:
        positions_lines = []
        for _, pos in state.positions.iterrows():
            ticker = pos["ticker"]
            pnl_pct = pos.get("unrealized_pnl_pct", 0) or 0
            weight = (pos["market_value"] / state.total_equity * 100) if state.total_equity > 0 else 0
            sector = sector_map.get(ticker, "Unknown")
            stop = pos.get("stop_loss", 0) or 0
            target = pos.get("take_profit", 0) or 0
            held_facts, held_provenance = _format_typed_evidence({
                "evidence_facts": (held_evidence_map or {}).get(ticker, [])
            })
            # Days held
            days_held = ""
            try:
                entry_date_val = pos.get("entry_date")
                if entry_date_val and str(entry_date_val) not in ("", "nan", "None"):
                    days = (date.today() - pd.to_datetime(entry_date_val).date()).days
                    days_held = f" ({days}d held)"
            except Exception as e:
                logging.warning("analyze %s: days held unavailable for %s: %s",
                                portfolio_id, ticker, e)

            # 2026-07-22 incident: the old format was
            #   "{shares} shares @ ${current_price}, P&L -6.6%, ... stop $X"
            # "N shares @ $X" is trade-confirmation syntax, so Claude read the
            # CURRENT price as the ENTRY price, then applied P&L a second time
            # to derive a phantom current price. On APPF that manufactured a
            # stop breach that did not exist and closed a live position at a
            # $23.5k realized loss. Entry and NOW are now labelled distinctly,
            # and the stop comparison is precomputed so Claude never has to do
            # the arithmetic that produced the phantom.
            now_px = _pos_float(pos, "current_price")
            entry_px = _pos_float(pos, "avg_cost_basis")
            shares_n = int(_pos_float(pos, "shares"))

            entry_part = f"entry ${entry_px:.2f} → " if entry_px > 0 else ""

            # The OPERATIVE stop is RiskLayer's recommended_stop — the tightest
            # of fixed/trailing/volatility/regime — not positions.csv's fixed
            # stop. Showing the fixed stop understated risk on every position:
            # BRO read as 4.6% of buffer against $62.41 while the system would
            # actually fire at $64.54 (1.2%). Show the stop that fires.
            eff_stop = (effective_stop_map or {}).get(ticker)
            try:
                eff_stop = float(eff_stop) if eff_stop is not None else None
            except (TypeError, ValueError):
                eff_stop = None
            if eff_stop is not None and (math.isnan(eff_stop) or eff_stop <= 0):
                eff_stop = None

            op_stop = eff_stop if eff_stop is not None else stop
            stop_kind = (effective_stop_types or {}).get(ticker, "") if eff_stop is not None else "fixed"
            kind_note = f" [{stop_kind}]" if stop_kind else ""
            # Surface the looser stored stop too, so the gap is never invisible.
            fixed_note = ""
            if eff_stop is not None and stop > 0 and abs(eff_stop - stop) > 0.005:
                fixed_note = f" (stored fixed stop ${stop:.2f} is LOOSER and does NOT govern)"

            if op_stop > 0 and now_px > 0:
                gap_pct = (now_px - op_stop) / op_stop * 100
                if now_px <= op_stop:
                    stop_part = (f"STOP ${op_stop:.2f}{kind_note} → BREACHED "
                                 f"(NOW is {abs(gap_pct):.1f}% BELOW stop){fixed_note}")
                else:
                    stop_part = (f"STOP ${op_stop:.2f}{kind_note} → NOT BREACHED "
                                 f"(NOW is {gap_pct:.1f}% ABOVE stop){fixed_note}")
            elif op_stop > 0:
                stop_part = f"STOP ${op_stop:.2f}{kind_note} → cannot evaluate (no current price)"
            else:
                stop_part = "STOP none set"

            if target > 0 and now_px > 0:
                target_part = f"target ${target:.2f} ({(target - now_px) / now_px * 100:+.1f}% away)"
            elif target > 0:
                target_part = f"target ${target:.2f}"
            else:
                target_part = "target none set"

            positions_lines.append(
                f"  {ticker}: {shares_n} sh | {entry_part}NOW ${now_px:.2f} "
                f"(P&L {pnl_pct:+.1f}%) | {stop_part} | {target_part} | "
                f"weight {weight:.1f}% | sector: {sector}{days_held}"
                f" | typed_facts={held_facts} | fact_provenance={held_provenance}"
            )
        positions_block = (
            "CURRENT POSITIONS (NOW = live market price; the stop comparison is "
            "already computed for you — do NOT re-derive prices from P&L%):\n"
            + "\n".join(positions_lines)
        )
    else:
        positions_block = "CURRENT POSITIONS: None (new portfolio — start fresh)"

    return positions_block


def render_sector_block(state, sector_map: dict) -> "tuple[str, dict]":
    """``(sector_block, sector_weight_map)``: the CURRENT SECTOR ALLOCATION block
    and sector -> (count, weight %) for the candidates' OVERLAP notes. Moved out
    of ``_build_allocation_prompt`` unchanged."""
    # Sector allocation
    sector_totals: dict = {}
    sector_counts: dict = {}
    if not state.positions.empty:
        for _, pos in state.positions.iterrows():
            sec = sector_map.get(pos["ticker"], "Unknown")
            sector_totals[sec] = sector_totals.get(sec, 0.0) + float(pos.get("market_value", 0) or 0)
            sector_counts[sec] = sector_counts.get(sec, 0) + 1

    # sector → (count, weight_pct) for candidate overlap annotations
    sector_weight_map: dict = {}
    if state.total_equity > 0:
        for sec, val in sector_totals.items():
            sector_weight_map[sec] = (sector_counts.get(sec, 0), val / state.total_equity * 100)

    sector_block = ""
    if sector_totals and state.total_equity > 0:
        sector_lines = []
        for sec, val in sorted(sector_totals.items(), key=lambda x: x[1], reverse=True):
            sector_lines.append(f"  {sec}: {val / state.total_equity * 100:.1f}% ({sector_counts.get(sec, 0)} positions)")
        sector_block = "CURRENT SECTOR ALLOCATION:\n" + "\n".join(sector_lines) + "\n"
    return sector_block, sector_weight_map


def _build_allocation_prompt(
    state,
    layer1_sells: list,
    scored_candidates: list,
    sector_map: dict,
    regime: MarketRegime,
    strategy_dna: str,
    available_cash: float,
    info_cache: Optional[dict] = None,
    full_watchlist: bool = False,
    regime_analysis: Optional[RegimeAnalysis] = None,
    market_view: Optional[MarketView] = None,
    prompt_extras: Optional[dict] = None,
    portfolio_id: str = None,
    mode: str = "full",
    effective_stop_map: Optional[dict] = None,
    effective_stop_types: Optional[dict] = None,
    preservation=None,
    held_evidence_map: Optional[dict] = None,
    section_sink: Optional[dict] = None,
    social_heat_key: Optional[str] = None,
    audience_key: Optional[str] = None,
    mission_block: Optional[str] = None,
    price_key: Optional[str] = None,
    mandate_key: Optional[str] = None,
    candidate_tail_size: int = 0,
    operator_plan_block: Optional[str] = None,
) -> "tuple[str, list[str]]":
    """Build the full allocation prompt for Claude.

    Returns (prompt, blocks_included) — the manifest of optional blocks that
    actually made it into the prompt, built from the same variables that
    assemble the text so it can never drift from the real headers.
    """

    memory_enabled = bool(state.config.get("memory_enabled", True))
    journal_enabled = bool(state.config.get("journal_enabled", True))
    # Clear Memory's history option: None on a desk that never used it.
    _history_hidden_before = None
    if memory_enabled and portfolio_id:
        from memory_clear import history_hidden_before
        _history_hidden_before = history_hidden_before(portfolio_id)

    def _visible_reentry(c: dict):
        """A past exit is memory: none with the Memory switch off, none from
        before a Clear Memory that hid history (the mechanical guard still applies)."""
        rc = c.get("reentry_context") if memory_enabled else None
        if rc and _history_hidden_before and str(rc.get("exit_date") or "") < _history_hidden_before:
            return None
        return rc

    if mode == "buys_only":
        mode_directive = (
            "\n⚠️ CASH DEPLOYMENT MODE: This run focuses only on new buys. "
            "Treat current positions as fixed — do not propose any sells. "
            "Available cash is current cash only (no sell proceeds to assume). "
            "Return empty `sells: []`.\n"
        )
    elif mode == "sells_only":
        mode_directive = (
            "\n⚠️ RISK REVIEW MODE: This run focuses only on existing positions. "
            "Do not propose any new buys. Return empty `allocation_plan: []`. "
            "Focus on broken theses, oversized positions, deteriorating factors, "
            "and Layer 1 flagged positions.\n"
        )
    else:
        mode_directive = ""

    # Capital-preservation directive (audit 4.1). When active, this is ENFORCED
    # by _validate_allocation — buys are dropped/downsized regardless of what
    # Claude returns — so the prompt tells the truth about the constraint.
    preservation_directive = ""
    if preservation is not None and getattr(preservation, "active", False):
        _halt = getattr(preservation, "halt_new_buys", False)
        _mult = getattr(preservation, "position_size_multiplier", 1.0)
        _trigs = getattr(preservation, "triggers", None) or []
        _trig_txt = ("; ".join(str(t) for t in _trigs)) if _trigs else "drawdown/loss thresholds"
        if _halt:
            preservation_directive = (
                f"\n🛑 CAPITAL PRESERVATION ACTIVE ({_trig_txt}). NEW BUYS ARE HALTED and will be "
                f"REJECTED by validation. Return an empty allocation_plan[]. You may still SELL "
                f"to reduce risk.\n"
            )
        else:
            preservation_directive = (
                f"\n⚠️ CAPITAL PRESERVATION ACTIVE ({_trig_txt}). New positions are sized at "
                f"{_mult:.0%} of normal — validation enforces this. Size conservatively.\n"
            )

    # Current positions block
    positions_block = render_positions_block(
        state, sector_map=sector_map, effective_stop_map=effective_stop_map,
        effective_stop_types=effective_stop_types, held_evidence_map=held_evidence_map,
        portfolio_id=portfolio_id)

    # Sector allocation
    sector_block, sector_weight_map = render_sector_block(state, sector_map)

    # At-risk positions flagged by risk analysis (Claude decides whether to sell)
    if layer1_sells:
        l1_lines = []
        for s in layer1_sells:
            value = s.shares * s.price
            # Same "@ $X" ambiguity as the positions block — s.price is the
            # CURRENT price, not a fill price. Label it explicitly.
            l1_lines.append(
                f"  {s.ticker}: {s.shares} sh, NOW ${s.price:.2f} "
                f"(position value ${value:,.0f}) — TRIGGER: {s.reason}"
            )
        l1_block = (
            "POSITIONS FLAGGED BY RISK ANALYSIS (you decide whether to sell — include in sells[] if you agree).\n"
            "THIS LIST IS THE ONLY AUTHORITY ON STOP BREACHES. A held position that is "
            "NOT listed here with a stop trigger has NOT breached its stop, no matter what "
            "arithmetic suggests:\n"
            + "\n".join(l1_lines) + "\n"
        )
    elif not state.positions.empty:
        # Explicit negative. Silence here previously left Claude free to invent a
        # breach; state plainly that the risk layer cleared every position.
        l1_block = (
            "POSITIONS FLAGGED BY RISK ANALYSIS: NONE. The risk layer evaluated every "
            "held position against its stop using live prices and found ZERO stop "
            "breaches. Do not classify any sell this run as a stop breach.\n"
        )
    else:
        l1_block = ""

    cand_lines = []
    recently_sold_summary: list = []  # (ticker, days_since_exit, exit_reason, meaningful_change)
    _tail_shown = 0  # compact tail lines rendered (candidate_tail_prompt)

    def _overlap_str(sec: str) -> str:
        # Audit 4.6: an unknown sector is NOT an affirmative diversification
        # claim. Saying "none (new sector)" for a sector-map miss told the PM
        # QLYS (Technology, in a 22.6%-tech book) was a new sector and it was
        # bought for $690K. Distinguish "unknown" from a genuinely new sector.
        if not sec or sec == "Unknown":
            return " | OVERLAP: sector UNKNOWN (verify before treating as diversifying)"
        info = sector_weight_map.get(sec)
        if not info or info[0] == 0:
            return " | OVERLAP: none (new sector)"
        cnt, wt = info
        tag = "HEAVY" if wt >= 30 else ("MODERATE" if wt >= 15 else "LIGHT")
        return f" | OVERLAP: {cnt} held in {sec} ({wt:.0f}% of book — {tag})"

    if full_watchlist:
        # Compact mode: one typed fact catalog per stock, all candidates visible.
        # Provenance is grouped instead of repeated per value, and the business
        # summary was capped at construction, so full-watchlist desks do not
        # ship hundreds of full company descriptions.
        candidates_to_show = _presented_candidates(scored_candidates, True)
        for c in candidates_to_show:
            ticker = c["ticker"]
            price = c.get("current_price", 0)
            sector = sector_map.get(ticker, c.get("sector", "Unknown"))
            data_comp = c.get("data_completeness", 6)
            _typed_values, _typed_provenance = _format_typed_evidence(c)
            _nd = _no_data_note(c)
            _nd_compact = f"| {_nd} " if _nd else ""

            cand_lines.append(
                f"\n  {ticker} | decision_price ${price:.2f} "
                f"({c.get('decision_price_source', 'scan_bar')}, "
                f"as_of={c.get('decision_price_as_of') or 'last regular bar'}) "
                f"| factor_coverage={data_comp}/6 "
                f"{_nd_compact}| typed_facts={_typed_values} "
                f"| fact_provenance={_typed_provenance}{_overlap_str(sector)}"
            )

            rc = _visible_reentry(c)
            if rc is not None:
                try:
                    cand_lines.append(_format_reentry_block(rc).rstrip())
                    recently_sold_summary.append((
                        ticker, rc.get("days_since_exit"), rc.get("exit_reason"), rc.get("meaningful_change", False)
                    ))
                except Exception as e:
                    logging.warning(
                        "ai_allocator: failed to format reentry block for %s: %s",
                        c.get("ticker"), e
                    )

        header = (f"ALL {len(candidates_to_show)} WATCHLIST CANDIDATES "
                  f"(sorted highest to lowest quant score — advisory data; you may pick any):"
                  f"\n{_FACTOR_KEY_COMPACT}"
                  f"\nTYPED FACT SCHEMA: "
                  f"{_typed_evidence_schema(scored_candidates, held_evidence_map)}")

    else:
        # Detailed mode: top 50, multi-line per stock (original behavior)
        candidates_to_show = _presented_candidates(scored_candidates, False)
        for c in candidates_to_show:
            ticker = c["ticker"]
            price = c.get("current_price", 0)
            sector = sector_map.get(ticker, c.get("sector", "Unknown"))
            data_comp = c.get("data_completeness", 6)
            _typed_values, _typed_provenance = _format_typed_evidence(c)
            cand_lines.append(f"\n  {ticker}: decision price ${price:.2f}")
            cand_lines.append(
                f"    factor_coverage={data_comp}/6 (coverage, not accuracy or confidence)"
            )
            _nd = _no_data_note(c)
            if _nd:
                cand_lines.append(f"    {_nd}")
            cand_lines.append(
                f"    decision_price: source={c.get('decision_price_source', 'scan_bar')} "
                f"as_of={c.get('decision_price_as_of') or 'last regular bar'}"
            )
            cand_lines.append(f"   {_overlap_str(sector).lstrip(' |')}")

            cand_lines.append(
                f"    typed_facts: {_typed_values}\n"
                f"    fact_provenance: {_typed_provenance}"
            )

            rc = _visible_reentry(c)
            if rc is not None:
                try:
                    cand_lines.append(_format_reentry_block(rc).rstrip())
                    recently_sold_summary.append((
                        ticker, rc.get("days_since_exit"), rc.get("exit_reason"), rc.get("meaningful_change", False)
                    ))
                except Exception as e:
                    logging.warning(
                        "ai_allocator: failed to format reentry block for %s: %s",
                        c.get("ticker"), e
                    )

        header = (f"WATCHLIST CANDIDATES (top {len(candidates_to_show)} by quant score "
                  f"— advisory data for your reasoning, sorted highest to lowest):"
                  f"\n{_FACTOR_KEY_FULL}"
                  f"\nTYPED FACT SCHEMA: "
                  f"{_typed_evidence_schema(scored_candidates, held_evidence_map)}")

        # Opt-in tail (candidate_tail_prompt): the next names past the
        # detailed top 50, one compact citable line each. Absent when off.
        tail = _presented_candidates(
            scored_candidates, False, candidate_tail_size)[len(candidates_to_show):]
        _tail_shown = len(tail)
        if tail:
            first = len(candidates_to_show) + 1
            cand_lines.append(
                f"\n\nMORE CANDIDATES (ranks {first}-{first + len(tail) - 1} of "
                f"{len(scored_candidates)} scored, same quant order; one line each: "
                f"ticker | decision price | sector | typed_facts). These are as "
                f"buyable and citable as the detailed rows, with the same schema; "
                f"a field named in not_current is STALE or undated and cannot "
                f"support a buy."
            )
            for c in tail:
                ticker = c["ticker"]
                sector = sector_map.get(ticker, c.get("sector", "Unknown"))
                line = _tail_line(c, sector)
                rc = _visible_reentry(c)
                if rc is not None:
                    days = rc.get("days_since_exit")
                    line += (f" | RECENTLY SOLD "
                             f"{f'{days}d ago' if days is not None else 'recently'}")
                    recently_sold_summary.append((
                        ticker, days, rc.get("exit_reason"), rc.get("meaningful_change", False)
                    ))
                cand_lines.append(line)

    # Gate transparency: when candidate_gates pre-filtered the board, the PM
    # is told what was removed and why — a filtered board must never look
    # like the whole board.
    # One legend for the social_heat typed fact (candidates and holdings),
    # beside the schema line it extends. Absent unless the desk switch is on.
    if social_heat_key:
        header += f"\n{social_heat_key}"
    # Same for the audience facts (analyst_count, volume_surge).
    if audience_key:
        header += f"\n{audience_key}"
    # Same for the price-trajectory facts (returns, RSI, ATR%).
    if price_key:
        header += f"\n{price_key}"
    # Same for the mandate gate's facts (verdict and reason).
    if mandate_key:
        header += f"\n{mandate_key}"

    _cg_note = (prompt_extras or {}).get("candidate_gate_note")
    if _cg_note:
        header += f"\n  NOTE: {_cg_note}"

    candidates_block = header + "".join(cand_lines)

    # RECENTLY SOLD summary — top-level visibility so Claude doesn't re-buy yesterday's exits
    recently_sold_block = ""
    if memory_enabled and recently_sold_summary:
        rs_lines = []
        # Audit 4.10: `x[1] or 999` mapped days_since_exit==0 (sold TODAY) to
        # 999, sorting today's exits LAST — the opposite of most-recent-first,
        # which is exactly the churn the block warns against. Use an explicit
        # None check so 0 stays first.
        for tk, days, reason, meaningful in sorted(
            recently_sold_summary, key=lambda x: x[1] if x[1] is not None else 999):
            d = f"{days}d ago" if days is not None else "recent"
            tag = "factor improved" if meaningful else "no meaningful change"
            rs_lines.append(f"  {tk}: sold {d} (reason: {reason}) — {tag}")
        recently_sold_block = (
            "RECENTLY SOLD FROM THIS PORTFOLIO (reentry guard — these names came off the book recently):\n"
            + "\n".join(rs_lines)
            + "\n  Do NOT re-buy a recently-sold name unless its factor profile has MEANINGFULLY improved\n"
            + "  since exit. Re-buying yesterday's losers is the most common avoidable mistake.\n"
        )

    # Market block. Left out entirely on a desk with the regime switched off.
    # The default view (regime.pm_view: trend_weather) states the benchmark's
    # Trend and Risk weather as facts. An UNKNOWN view (short, stale or failed
    # data) leaves the block out: PM prompts carry no pipeline-health caveats;
    # the classifier logs it and the decision trace records it.
    _regime_on = regime_enabled(state.config)
    _trend_view = pm_view(state.config) == PM_VIEW_TREND_WEATHER
    if not _regime_on:
        regime_block = ""
    elif _trend_view:
        regime_block = format_pm_block(market_view)
    elif regime_analysis is not None:
        gap = regime_analysis.sma_200_gap_pct
        ret_20d = regime_analysis.recent_return_20d
        gap_dir = "above" if gap >= 0 else "below"
        regime_block = (
            f"MARKET REGIME ({regime_analysis.benchmark_symbol}):\n"
            f"  Regime: {regime_analysis.regime.value} ({regime_analysis.regime_strength})\n"
            f"  Benchmark price: ${regime_analysis.current_price:.2f} — {gap:+.1f}% {gap_dir} 200d SMA\n"
            f"  50d SMA: ${regime_analysis.sma_50:.2f} | 200d SMA: ${regime_analysis.sma_200:.2f}\n"
            f"  20-day benchmark return: {ret_20d:+.1f}%\n"
            f"  Note: Regime is context for your judgment — not a mechanical constraint.\n"
            f"        Adjust selectivity and sizing as your mandate demands.\n"
        )
    else:
        regime_block = f"MARKET REGIME: {regime.value}\n"

    if _regime_on and stop_mode(state.config) == STOP_MODE_FLAT:
        _stop_candidates = (
            "your fixed stop, a trailing stop, a volatility stop, and a regime stop "
            f"{regime_stop_pct(state.config, regime):g}% below entry"
        )
    elif _regime_on:
        _stop_candidates = "your fixed stop, a trailing stop, a volatility stop, and a regime stop"
    else:
        _stop_candidates = "your fixed stop, a trailing stop, and a volatility stop"

    # Portfolio limits are rails, not deployment instructions. The old block
    # converted `initial_deployment_target_pct=90` into "deploy 90% THIS CYCLE"
    # and called cash misalignment. That generic quota overrode patient DNA.
    _max_positions = state.config.get("max_positions")
    _enforcement = state.config.get("constraint_enforcement", {}) or {}
    _configured_max_pct = state.config.get("max_position_pct")
    _position_line = (
        f"  - Maximum resulting size in any one name: "
        f"{float(_configured_max_pct):.1f}% of equity (enforced).\n"
        if _enforcement.get("max_position_pct") == "hard"
        and _configured_max_pct is not None
        else ""
    )
    _position_constraint_line = (
        f"- No resulting position may exceed {float(_configured_max_pct):.1f}% "
        f"of total equity "
        f"(${state.total_equity * float(_configured_max_pct) / 100:,.0f})\n"
        if _enforcement.get("max_position_pct") == "hard"
        and _configured_max_pct is not None
        else ""
    )
    _count_line = (
        f"  - Maximum total positions: {int(_max_positions)} (enforced).\n"
        if _enforcement.get("max_positions") == "hard" and _max_positions is not None
        else ""
    )
    _loss_line = (
        f"  - Maximum loss at the operative stop in any resulting name: "
        f"{float(state.config['max_loss_at_stop_pct']):.2f}% of total equity (enforced).\n"
        if _enforcement.get("max_loss_at_stop_pct") == "hard"
        else ""
    )
    _invested_line = (
        f"  - Maximum invested: {float(state.config['max_invested_pct']):.1f}% of equity "
        "(enforced ceiling, never a deployment target).\n"
        if _enforcement.get("max_invested_pct") == "hard"
        else ""
    )
    # Sector and top-three limits are per-desk opt-in switches (review phase
    # 6); the lines appear only when the desk has switched them on.
    _layer3 = ((state.config.get("enhanced_trading") or {}).get("layer3") or {})
    _sector_line = (
        f"  - Maximum in any one sector: {float(_layer3.get('sector_limit_pct', 40.0)):.1f}% "
        "of equity (enforced on buys; a name with unknown sector is not counted).\n"
        if _enforcement.get("sector_limit_pct") == "hard"
        else ""
    )
    _top3_line = (
        f"  - Maximum in the three largest positions combined: "
        f"{float(_layer3.get('top3_limit_pct', 45.0)):.1f}% of equity (enforced on buys).\n"
        if _enforcement.get("top3_limit_pct") == "hard"
        else ""
    )
    _exit_review = state.config.get("exit_review", {}) or {}
    _review_sessions = int(_exit_review.get("minimum_sessions", 0) or 0)
    _review_line = (
        f"  - Positions younger than {_review_sessions} sessions require an evidence review, not an age-based liquidation. "
        "A winner may continue when fresh catalyst, momentum, liquidity, and risk evidence remain supportive; "
        "a stop breach or independently broken thesis still takes priority.\n"
        if _review_sessions >= 1 and not _exit_review.get("forced_liquidation", False)
        else ""
    )
    _sizing_block = (
        "PORTFOLIO LIMITS (hard rails, not targets):\n"
        f"{_position_line}"
        f"{_count_line}"
        f"{_loss_line}"
        f"{_invested_line}"
        f"{_sector_line}"
        f"{_top3_line}"
        f"{_review_line}"
        "  - There is NO per-cycle deployment quota. Cash is a valid position when the "
        "shown evidence does not support a DNA-fit trade.\n"
    )
    _authority_sizing_line = (
        "You determine position sizes from the strategy DNA and evidenced conviction, "
        "within the hard limits above. You may hold any amount of cash; never deploy merely to hit a target."
    )

    # ─── Cash idle time note ────────────────────────────────────────────────────
    _cash_idle_note = ""
    if memory_enabled and prompt_extras is not None:
        _days_idle = prompt_extras.get("days_since_last_buy")
        if _days_idle is None:
            _cash_idle_note = " (no buys yet — fresh portfolio)"
        elif _days_idle == 0:
            _cash_idle_note = " (bought today)"
        else:
            _last_buy_str = (date.today() - timedelta(days=_days_idle)).isoformat()
            if not (_history_hidden_before and _last_buy_str < _history_hidden_before):
                _cash_idle_note = f" (idle {_days_idle}d — last buy {_last_buy_str})"

    # ─── New context blocks ──────────────────────────────────────────────────────
    _perf_block = ""
    _factor_block = ""
    _freshness_block = ""

    # STALE PRICE block (audit 4.9). state.stale_alerts is a
    # {ticker: consecutive_failed_refreshes} dict.
    # was computed and then hardcoded to "" in the AI path — the PM never saw
    # which positions were pricing on old data. Surface it.
    _stale_block = ""
    _stale = getattr(state, "stale_alerts", None) or {}
    if isinstance(_stale, dict) and _stale:
        _items = ", ".join(f"{t} ({n}x failed)" for t, n in sorted(_stale.items(), key=lambda kv: -kv[1]))
        _stale_block = (
            "⚠️ STALE PRICES — these held positions failed at least 2 consecutive quote refreshes; "
            "their P&L, weight, and stop distance may be unreliable. Do NOT act on a "
            "stop/target for these without a fresh price:\n  " + _items + "\n\n"
        )

    # DATA FRESHNESS (P1 manual-first, 2026-07-05): analyze can run at any hour
    # on any-age data — Claude must know exactly how stale its inputs are
    # instead of implicitly assuming market-open freshness.
    if prompt_extras and prompt_extras.get("data_freshness"):
        _fr = prompt_extras["data_freshness"]
        _wl_age_h = _fr.get("watchlist_age_hours")
        _wl_str = ("missing" if _wl_age_h is None
                   else f"{_wl_age_h:.1f}h old" + (" (refreshed just now)" if _fr.get("watchlist_refreshed") else ""))
        _freshness_block = (
            "DATA FRESHNESS:\n"
            f"  Market: {_fr.get('market_status', 'UNKNOWN')} (as of {_fr.get('as_of', '?')})\n"
            f"  Watchlist: {_wl_str}\n"
            f"  Position quotes: fetched live at analyze time\n"
        )
        if _fr.get("warnings"):
            _freshness_block += "  ⚠ " + "; ".join(_fr["warnings"]) + "\n"

    if prompt_extras:
        _stats = prompt_extras.get("trade_stats")
        _metrics = prompt_extras.get("portfolio_metrics")
        _factor_summary = prompt_extras.get("factor_summary")

        # PORTFOLIO PERFORMANCE — only when >= 5 completed trades AND metrics available
        if memory_enabled and not _history_hidden_before and _stats and _stats.total_trades >= 5 and _metrics:
            _rr = round(abs(_stats.avg_win_pct / _stats.avg_loss_pct), 2) if _stats.avg_loss_pct != 0.0 else float("inf")
            _perf_block = (
                f"PORTFOLIO PERFORMANCE:\n"
                f"  Total return: {_metrics.total_return_pct:+.1f}% vs benchmark {_metrics.benchmark_return_pct:+.1f}%"
                f" (alpha {_metrics.alpha_pct:+.1f}%)\n"
                f"  Current drawdown: {_metrics.current_drawdown_pct:+.1f}% from peak\n"
                f"  Win rate: {_stats.win_rate_pct:.0f}% over {_stats.total_trades} trades"
                f" | avg win {_stats.avg_win_pct:+.1f}% / avg loss {_stats.avg_loss_pct:+.1f}%\n"
                f"  Reward/risk ratio: {'∞ (no losing trades)' if _rr == float('inf') else f'{_rr:.2f}'}\n"
            )

        # Factor weights (audit 4.3). The old FACTOR INTELLIGENCE block
        # ranked factors by total_contribution, which is monotone in a factor's
        # AVERAGE SCORE, not its predictive power — so every factor showed the
        # same win rate and, in a losing book, it named the factor the desk
        # scores LOWEST on as "strongest" (Spearman -0.71 vs the Bayesian learner
        # on max; it told a momentum desk momentum was its weakest factor). The
        # permanent "trend: stable" was also bogus (its data file has no writer).
        # It was replaced with scoring.default_weights, which was then described
        # as learner output. It is not: learning is shadow-only and never writes
        # config, so these are the CONFIGURED weights (set at creation, inherited
        # on a fork, or edited by the operator) and the block says only that.
        _learned_w = ((state.config.get("scoring", {}) or {}).get("default_weights", {})) or {}
        if memory_enabled and not _history_hidden_before and _learned_w and _stats and _stats.total_trades >= 10:
            _ranked = sorted(_learned_w.items(), key=lambda kv: kv[1], reverse=True)
            _f_lines = [f"    {k:<18} weight {v:.0%}" for k, v in _ranked]
            if str(portfolio_id or "").strip().lower() == "asymmetric-catalyst-hunters":
                _factor_block = (
                    f"ACTIVE SCORING WEIGHTS ({_stats.total_trades} completed trades). These configured "
                    f"weights explain how the composite scores shown below were calculated. They are not "
                    f"evidence that a factor currently predicts returns; use the FACTOR EFFICACY block to "
                    f"judge current factor health. Unvalidated shadow weight candidates are excluded:\n"
                    + "\n".join(_f_lines) + "\n"
                )
            else:
                _factor_block = (
                    f"ACTIVE SCORING WEIGHTS ({_stats.total_trades} completed trades). These configured "
                    f"weights explain how the composite scores shown below were calculated. They are not "
                    f"evidence that a factor currently predicts returns:\n"
                    + "\n".join(_f_lines) + "\n"
                )

    # FACTOR EFFICACY (2026-07-23). The weights above say what this desk has
    # LEARNED; they cannot say whether a factor still works at all. Momentum
    # inverted the week of 06-22 and every desk kept buying it. This block is
    # the measurement: each factor's correlation with SUBSEQUENT benchmark-
    # relative returns over the trailing window. It describes the tape.
    _efficacy_block = ""
    # A controlled MAX shadow ablation found that this horizon-mismatched
    # context reduced its two-session selection quality. Keep factor efficacy
    # available to measurement and gate consumers; only omit its allocator
    # prompt block for MAX, which is the single component the test isolated.
    #
    # Shown only when the desk's own ``factor_efficacy_prompt`` switch is on
    # (off when absent, on no desk by default) AND Memory is on. The nightly
    # refresh keeps the report current, so what the switch controls is whether
    # the PM sees it, not whether it exists.
    if (memory_enabled and portfolio_id
            and bool(state.config.get(FACTOR_EFFICACY_SWITCH, False))
            and str(portfolio_id).strip().lower() != "max"):
        try:
            from factor_efficacy import format_efficacy_block, load_efficacy
            _efficacy_block = format_efficacy_block(load_efficacy(portfolio_id))
        except Exception as e:
            logging.warning("analyze %s: factor-efficacy block left out of the PM "
                            "prompt: %s", portfolio_id, e)

    # OPERATOR VETOES (2026-07-23). Proposals the operator unchecked before
    # EXECUTE were recorded in the trace and shown in the UI, but never reached
    # the model — so max re-proposed the identical SPCX sell eight times over
    # three weeks, never learning it had been declined. States facts only.
    _veto_block = ""
    if memory_enabled and portfolio_id:
        try:
            from veto_feedback import veto_block_for
            # state.positions is a DataFrame, not a list of objects — iterating
            # it yields COLUMN NAMES, which would have silently produced an
            # empty held-set inside this try/except.
            _pos_df = state.positions
            _held = set()
            if _pos_df is not None and not _pos_df.empty and "ticker" in _pos_df.columns:
                _held = {str(t).upper() for t in _pos_df["ticker"].tolist() if t}
            _veto_block = veto_block_for(portfolio_id, held_tickers=_held)
        except Exception as e:
            logging.warning("analyze %s: operator-veto block left out of the PM "
                            "prompt: %s", portfolio_id, e)

    _trade_history_block = ""
    if memory_enabled and portfolio_id:
        try:
            from recent_trades import get_recent_trade_details, format_trade_history_block
            trades = get_recent_trade_details(portfolio_id, limit=15)
            if len(trades) >= 3:
                _trade_history_block = format_trade_history_block(trades)
        except Exception as e:
            logging.warning("analyze %s: trade-history block left out of the PM "
                            "prompt: %s", portfolio_id, e)

    _clustered_history_block = ""
    if memory_enabled and portfolio_id:
        try:
            from recent_trades import get_recent_trade_details as _get_trades, format_clustered_history_block
            _clus_trades = _get_trades(portfolio_id, limit=15)
            if len(_clus_trades) >= 3:
                _clustered_history_block = format_clustered_history_block(_clus_trades)
        except Exception as e:
            logging.warning("analyze %s: clustered-history block left out of the PM "
                            "prompt: %s", portfolio_id, e)

    _observations_block = ""
    if memory_enabled and portfolio_id:
        try:
            from reflection import read_observations, read_shared_observations, format_observations_block
            from learning_state import dna_fingerprint
            _portfolio_obs = read_observations(portfolio_id)
            _shared_obs = read_shared_observations()
            _observations_block = format_observations_block(
                _portfolio_obs,
                regime=_lesson_regime_filter(state, _regime_on, _trend_view, market_view),
                shared=_shared_obs,
                target_dna_id=dna_fingerprint(state.config),
                allow_cross_dna=False,
            )
        except Exception as e:
            logging.warning("analyze %s: observations block left out of the PM "
                            "prompt: %s", portfolio_id, e)

    # ─── Macro context block (data only — no policy) ────────────────────────────
    held_for_news: list[str] = []
    if not state.positions.empty:
        held_for_news = [str(t).strip().upper() for t in state.positions["ticker"].tolist()]
    candidate_news_limit = int(
        ((state.config.get("discovery", {}) or {}).get("max_candidates", 100)) or 100
    )
    candidate_for_news = [
        str(candidate.get("ticker") or "").strip().upper()
        for candidate in scored_candidates[:candidate_news_limit]
        if str(candidate.get("ticker") or "").strip()
    ]
    news_tickers = list(dict.fromkeys(held_for_news + candidate_for_news))
    try:
        macro_block = get_macro_context(news_tickers)
    except Exception as e:
        logging.warning("analyze %s: macro context left out of the PM prompt: %s",
                        portfolio_id, e)
        macro_block = ""

    # ─── Journal block (P2: persistent PM memory) ────────────────────────────────
    # The DNA is your mandate; the journal is YOUR working memory across
    # sessions. Read it here, rewrite it via journal_update in the response.
    # Inherited vs earned experience. A fork is seeded at birth with its
    # parent's journal tail, and every desk gets CROSS-PORTFOLIO OBSERVATIONS
    # pooled from other books. Calling all of that "your own notes ... written
    # by you, for you" is FALSE for a desk that has closed nothing, and it is
    # what let maxfork — zero trades, ever — refuse to deploy $1M citing "my
    # own hard-won lesson" and "my proven edge (PANW/ATEN)", which are max's
    # trades. Lessons come from CLOSES; state the absence mechanically instead
    # of letting the desk infer ownership. Self-expiring: the moment the desk
    # closes a trade this block disappears on its own.
    _track = {"trades": 0, "closes": 0, "has_own_evidence": True}
    if memory_enabled and portfolio_id:
        try:
            from recent_trades import track_record
            _track = track_record(portfolio_id)
        except Exception as _tr_exc:
            logging.warning("analyze %s: track record unavailable to the PM: %s",
                            portfolio_id, _tr_exc)

    # An incubating desk's executes are refused outright (409 at
    # analysis_service.py:274). Nothing in this prompt used to say so, and
    # maxfork wrote "EXECUTED the entry I kept describing. Deployed ~90%
    # ($899k / 8 names)" for a book that has never held a share. Say it.
    _incubation_block = ""
    try:
        from portfolio_registry import get_portfolio_status
        if get_portfolio_status(portfolio_id) == "incubating":
            _incubation_block = (
                "\nINCUBATING DESK — YOUR PROPOSALS CANNOT EXECUTE:\n"
                "This desk is in incubation (analyze-only until promoted). Execution is "
                "refused at the service layer, so nothing you propose here will ever fill, "
                "no matter how it is approved. You are being graded on the QUALITY of the "
                "call, not on deployment.\n"
                "Write your journal in the CONDITIONAL — 'I would deploy X' — never in the "
                "past tense. Recording a deployment as done creates a false memory that you "
                "will read back next session as fact.\n"
            )
    except Exception as _inc_exc:
        logging.warning("analyze %s: incubation note left out of the PM prompt: %s",
                        portfolio_id, _inc_exc)

    _no_record_block = ""
    if memory_enabled and not _track.get("has_own_evidence", True):
        _no_record_block = (
            "\nNO TRACK RECORD — READ BEFORE WEIGHING ANY LESSON BELOW:\n"
            f"This desk has placed {_track.get('trades', 0)} trade(s) and closed "
            f"{_track.get('closes', 0)} position(s). You have no results of your own yet.\n"
            "So no lesson, win rate, or 'my edge' claim available to you was EARNED on this "
            "book. Whatever you know was inherited (a fork is seeded with its parent's "
            "journal at creation), pooled from other portfolios, or asserted by you in an "
            "earlier session from those same borrowed priors.\n"
            "Treat it as a PRIOR, not as evidence. Another desk's drawdown is not your "
            "drawdown, and its caution was calibrated to its own positions and losses, "
            "which you do not hold.\n"
            # Deliberately ends here. An earlier version closed with "Your mandate above
            # is the thing that IS yours — weight it accordingly", and maxfork's next run
            # visibly obeyed it: "The preamble is basically calling out my caution, so
            # maybe I should be thinking bigger here — closer to 70% deployment", moving
            # 63%→70% on no new evidence about any name. This block exists to retract a
            # false claim, not to argue for a direction. State the absence of a track
            # record and stop; which way that cuts is the PM's call, not the prompt's.
        )

    # Strategy epoch: when the DNA was replaced, journal notes written before
    # then describe the previous mandate. Facts only; self-expiring once the PM
    # journals under the new DNA (dna_change.strategy_change_block).
    _strategy_change_block = ""
    if memory_enabled and journal_enabled and portfolio_id:
        try:
            import dna_change
            from portfolio_journal import _history_path
            _strategy_change_block = dna_change.strategy_change_block(
                state.config, _history_path(portfolio_id))
        except Exception as _sc_exc:
            logging.warning("analyze %s: strategy-change note left out of the PM "
                            "prompt: %s", portfolio_id, _sc_exc)

    _journal_block = ""
    try:
        from portfolio_journal import read_journal, is_legacy_journal
        _journal_text = (
            read_journal(portfolio_id)
            if journal_enabled and memory_enabled and portfolio_id else None
        )
        if _journal_text:
            _journal_header = (
                "\nPORTFOLIO JOURNAL (your own notes from previous sessions — "
                "written by you, for you):\n"
                if _track.get("has_own_evidence", True) else
                "\nPORTFOLIO JOURNAL (your working notes — but nothing in them is backed "
                "by a closed trade of yours yet; see NO TRACK RECORD above):\n"
            )
            # Pre-cutover journals were written before execution, so their trade
            # claims were never checked against the ledger. Say so, rather than
            # letting the PM read a phantom fill as its own history.
            if portfolio_id and is_legacy_journal(portfolio_id):
                _journal_header += (
                    "!! UNVERIFIED (pre-reconciliation): this journal was written "
                    "BEFORE execution, so any trade, cash or position figure in it "
                    "may describe something that never happened. Treat it as "
                    "intent, not record. Your CURRENT POSITIONS and cash above are "
                    "the truth.\n"
                )
            _journal_block = (
                f"{_journal_header}"
                f"{_journal_text}\n"
            )
            # Accountability loop: show what the PM claimed a few sessions ago
            # next to what the ledger actually did since. Mechanical, not
            # model-generated — without this, confident theses are never graded.
            try:
                from portfolio_journal import journal_lookback
                from recent_trades import closed_trades_since
                _lb = journal_lookback(portfolio_id)
                if _lb and _lb.get("ts"):
                    _sc = closed_trades_since(portfolio_id, _lb["ts"])
                    if _sc is not None:
                        if _sc["n"] > 0:
                            _sc_line = (
                                f"Realized since then: {_sc['n']} closes "
                                f"({_sc['wins']}W/{_sc['losses']}L, "
                                f"{_sc['avg_pnl_pct']:+.1f}% avg, "
                                f"${_sc['total_pnl']:+,.0f} total P&L)."
                            )
                        else:
                            _sc_line = "Realized since then: 0 closed trades."
                        _legacy_tag = (
                            " [UNVERIFIED — written pre-reconciliation; its trade "
                            "claims were never checked against the ledger]"
                            if _lb.get("legacy") else ""
                        )
                        _journal_block += (
                            "\nJOURNAL ACCOUNTABILITY (mechanical scorecard — not your words):\n"
                            f"Your journal from {_lb['ts'][:10]} "
                            f"({_lb['versions_back']} versions back){_legacy_tag} said:\n"
                            f'  "{_lb["excerpt"]}"\n'
                            f"{_sc_line}\n"
                            "Grade that thesis in this session's decision_notes — keep what "
                            "the ledger proved, kill what it refuted.\n"
                        )
            except Exception as _acc_exc:
                logging.warning("analyze %s: journal accountability left out of the "
                                "PM prompt: %s", portfolio_id, _acc_exc)
        elif journal_enabled and memory_enabled:
            _journal_block = (
                "\nPORTFOLIO JOURNAL: (empty — this is your first journaled "
                "session; record hypotheses in decision_notes)\n"
            )
    except Exception as e:
        logging.warning("analyze %s: journal left out of the PM prompt: %s",
                        portfolio_id, e)

    # Cycles that executed but whose write-up failed. Ledger-derived, no model
    # call — this is what stops a failed finalization from costing the PM its
    # knowledge of what actually filled. Deliberately OUTSIDE the
    # journal-exists branch: a desk whose very first finalization failed has no
    # journal.md at all, and that is precisely when it most needs to be told
    # that trades happened.
    if journal_enabled and memory_enabled:
        try:
            from journal_finalizer import render_unreconciled_block
            _unrec = render_unreconciled_block(portfolio_id) if portfolio_id else None
            if _unrec:
                _journal_block += (
                    "\nUNRECONCILED CYCLES (mechanical — from the ledger, not from "
                    "your journal):\n" + _unrec + "\n"
                )
        except Exception as _ur_exc:
            # Without it the PM can read an unexecuted plan in its journal as done.
            logging.error("analyze %s: UNRECONCILED CYCLES block left out of the PM "
                          "prompt: %s", portfolio_id, _ur_exc)

    _journal_instructions = (
        "\nDECISION NOTES: Target at most 300 words and never exceed 400 words total "
        "across every field, including subject text; at most 12 notes. These are "
        "UNVERIFIED INTENT for the post-execution finalizer, not a replacement journal. "
        "Never assert a proposal was approved or filled. Use [] when no notes are needed. "
        "Portfolio thesis: at most 150 words. Per-action reasoning: concise thesis, "
        "principal risk and invalidation; at most 1200 characters. Target 4000-6000 "
        "visible output tokens. Each decision note has subject, hypothesis, watch_condition, "
        "and invalidation string fields. Retain every required action field and exact citation."
    )
    # The first line points at the RECENTLY SOLD block, which exists only when
    # the desk has memory on AND something was sold recently. Name the block
    # only when it is in this prompt.
    _reentry_block_ref = (
        "- If a candidate appears in the RECENTLY SOLD block above, treat it as "
        "guilty until proven innocent.\n"
        if recently_sold_block else ""
    )
    _reentry_guidance = (
        "\nREENTRY GUARD GUIDANCE:\n"
        + _reentry_block_ref
        + "- Do not re-buy a name sold within the last 7 days unless its factor profile "
        "shows meaningful improvement since exit.\n"
        "- Prefer a non-recent alternative when the prior setup has not changed.\n"
        if memory_enabled else ""
    )
    _asymmetric_portfolio_directive = ""
    if str(portfolio_id or "").strip().lower() == "asymmetric-catalyst-hunters":
        _asymmetric_portfolio_directive = (
            "\nPORTFOLIO OBJECTIVE: Asymmetric Catalyst Hunters must not have an empty "
            "portfolio; maintain at least one holding. If currently empty, identify "
            "the strongest evidenced eligible BUY, subject to deterministic validation "
            "and human approval. Never invent evidence or force an ineligible trade.\n"
        )

    # Talk First: the operator's plan and the plan_response it asks for. All
    # three are empty strings without a plan, so the brief is unchanged.
    _operator_plan_text = f"\n{operator_plan_block}" if operator_plan_block else ""
    if operator_plan_block:
        from talk_plan import PLAN_RESPONSE_EXAMPLE, PLAN_RESPONSE_REQUIRED
        _plan_response_example, _plan_response_required = PLAN_RESPONSE_EXAMPLE, PLAN_RESPONSE_REQUIRED
    else:
        _plan_response_example = _plan_response_required = ""

    prompt = f"""You are the portfolio manager for this trading portfolio. You PROPOSE stock selection and position sizing. Deterministic validation, human approval, and execution retain authority; your output cannot authorize a trade.

YOUR MANDATE — STRATEGY DNA:
{strategy_dna or "Generate alpha through disciplined stock selection. Buy high-quality companies with strong momentum. Preserve capital. Manage risk tightly."}
{_asymmetric_portfolio_directive}{mission_block or ""}{_operator_plan_text}
{_strategy_change_block}{_incubation_block}{_no_record_block}{_journal_block}

PORTFOLIO STATE:
- Total Equity: ${state.total_equity:,.0f}
- Available Cash: ${state.cash:,.0f}{_cash_idle_note}
- Current Positions: {state.num_positions}

{positions_block}

{sector_block}
{_stale_block}{_freshness_block}{_perf_block}{_factor_block}{_efficacy_block}{_veto_block}{_trade_history_block}{_clustered_history_block}{_observations_block}{regime_block}
{macro_block}
{l1_block}
{recently_sold_block}
{candidates_block}
{_sizing_block}{mode_directive}{preservation_directive}
HARD CONSTRAINTS (non-negotiable):
1. Total cost of ALL buys MUST NOT exceed available cash: ${available_cash:,.2f}
2. Every BUY entry in allocation_plan MUST include stop_loss and take_profit. NOTE: your stop_loss is a STARTING point — from the next cycle on, the risk layer sets the OPERATIVE stop as the TIGHTEST of {_stop_candidates}, so the position is usually protected TIGHTER than the number you set. Set an honest stop; the system will not run it looser than you asked.
{_position_constraint_line}3. "shares" must be positive integers (whole shares only)
4. Use each candidate's decision_price. During the regular session, candidates without a trusted current quote have already been removed. Before the open, after hours and when the market is closed, a decision_price is the latest observed print or the last regular bar; its source and as_of say which.
5. Every BUY must include mandate_fit. Copy a short, exact dna_quote from YOUR MANDATE and cite one or more typed_facts shown for that candidate. Every citation must repeat the exact displayed field, JSON value, kind, and one displayed semantic. Do not use memory or unstated facts. Citations authenticate what you read; without an explicit system-authored requirement they are labeled CITED_NOT_PROVEN, never VERIFIED and never proof that the stock fits. If the displayed facts cannot support your claim, do not buy it.

YOUR AUTHORITY:
- Quant scores are DATA INPUTS to inform your reasoning — they are NOT constraints
- You MAY buy low-scoring stocks if they fit the strategy DNA
- You MAY skip high-scoring stocks that don't fit the strategy
- You MAY propose 0 buys if conditions don't warrant new positions
- You MAY propose additional sells (beyond Layer 1) if positions are misaligned with the strategy
- {_authority_sizing_line}
- You MAY TRIM positions instead of full exits. Set "shares" to less than the held quantity to partially sell. Use trims when:
  * A winner has run hard and you want to lock in some profit but keep upside (sell 25-50%)
  * A position is oversized vs conviction or sector cap and needs to be reduced
  * Thesis is weakening but not broken — reduce exposure rather than fully exit
  * Use FULL sells for: stop-outs, broken thesis, dead money, locking gains on a fully reversed winner
- Each candidate line includes an OVERLAP annotation showing how many positions you already hold in that sector and what % of the book it represents. Treat this as data for your judgment — your strategy DNA tells you whether concentration is desired or to be avoided.

STOP BREACHES — THE RISK LAYER IS AUTHORITATIVE (non-negotiable):
- A position has breached its stop IF AND ONLY IF the CURRENT POSITIONS line says "STOP ... → BREACHED", or the ticker appears under POSITIONS FLAGGED BY RISK ANALYSIS with a stop trigger.
- Do NOT derive prices yourself. "NOW $X" is the live market price. Do NOT multiply it by the P&L% — that double-counts the loss and invents a breach that does not exist. This exact error closed a healthy position at a real loss on 2026-07-22.
- If your arithmetic disagrees with the "BREACHED / NOT BREACHED" label, the label is right and you are wrong. Say so and move on.
- You may still sell a NOT-BREACHED position for other reasons (broken thesis, dead money, sector trim, better opportunity) — but you must justify it on those grounds and must NOT call it a stop breach. Sells whose stated reason claims a stop breach on a NOT-BREACHED position are rejected mechanically before execution.

{_reentry_guidance}

Respond ONLY with valid JSON in this exact format (no markdown, no extra text):
{{
  "allocation_plan": [
    {{
      "ticker": "SYMBOL",
      "shares": 10,
      "price": 150.00,
      "stop_loss": 138.00,
      "take_profit": 180.00,
      "reasoning": "Why this fits the strategy DNA and current conditions",
      "mandate_fit": {{
        "dna_quote": "an exact phrase copied from YOUR MANDATE",
        "citations": [
          {{
            "field": "revenue_growth",
            "value": 0.2,
            "kind": "RAW_VALUE",
            "semantic": "GROWTH"
          }}
        ],
        "reasoning": "How the cited facts support the quoted mandate language; identify uncertainty and do not say the citation proves fit"
      }}
    }}
  ],
  "sells": [
    {{
      "ticker": "SYMBOL",
      "shares": 5,
      "price": 200.00,
      "reasoning": "Why selling — include flagged positions you agree with AND any others misaligned with strategy. For TRIMS, set shares < held quantity and explain (e.g. 'Trimming 50% to lock gains, keep half for further upside')."
    }}
  ],
  "portfolio_thesis": "Your overall allocation rationale and market view",
  "decision_notes": []{_plan_response_example}
}}
{_plan_response_required}
"allocation_plan" = new buys. "sells" = all sells you want to execute — flagged positions you agree should be sold plus any others. You propose; validation and the human retain approval authority. If no buys or sells, return empty arrays.
Note: buy validation uses current cash + proceeds from your sells[], so you can plan sells and buys together.
{_journal_instructions}"""

    # Explicit block manifest for the decision trace. The old approach —
    # substring markers sniffed against the assembled prompt — silently
    # underreported: three of eight markers never matched the real headers
    # ("RECENT TRADES" vs "YOUR RECENT TRADE DECISIONS", etc.), so traces
    # claimed the model never saw blocks it demonstrably received.
    blocks_included = [
        name for name, text in (
            ("incubating", _incubation_block),
            ("no_track_record", _no_record_block),
            ("journal", _journal_block),
            ("stale_prices", _stale_block),
            ("freshness", _freshness_block),
            ("performance", _perf_block),
            ("factor_intelligence", _factor_block),
            ("factor_efficacy", _efficacy_block),
            ("operator_vetoes", _veto_block),
            ("recent_trades", _trade_history_block),
            ("clustered_history", _clustered_history_block),
            ("observations", _observations_block),
            ("regime", regime_block),
            ("macro", macro_block),
            ("layer1_sells", l1_block),
            ("reentry_guard", recently_sold_block),
            ("candidates", candidates_block),
            ("sector_overlap", sector_block),
            ("social_heat", social_heat_key),
            ("audience", audience_key),
            ("price_facts", price_key),
            ("mandate_facts", mandate_key),
            ("candidate_tail", "tail" if _tail_shown else ""),
            ("mission", mission_block),
            ("operator_plan", operator_plan_block),
        ) if text and str(text).strip()
    ]

    if section_sink is not None:
        section_sink.update({
            "book_risk": positions_block + sector_block + l1_block + _stale_block + _freshness_block,
            "candidates": candidates_block,
            "market": str(regime_block) + str(macro_block),
            "memory": _journal_block + _perf_block + _factor_block + _efficacy_block + _veto_block + _trade_history_block + _clustered_history_block + _observations_block + recently_sold_block,
            # Underscore keys are not admission sections (call_plan skips
            # them): the texts whose spans the decision trace records, so a
            # Talk First chat can quote the last brief's market and candidates.
            "_regime": str(regime_block),
            "_macro": str(macro_block),
            "_candidates_text": candidates_block,
        })
        if operator_plan_block:
            section_sink["operator_plan"] = operator_plan_block
    return prompt, blocks_included


def section_spans(prompt: str, sink: dict) -> dict:
    """Character offsets of the market and candidate blocks in ``prompt``.

    ``{"regime": [start, end], "macro": [...], "candidates": [...]}``, from the
    underscore texts ``_build_allocation_prompt`` puts in its section sink, in
    the order they appear in the brief; a block that is empty or not found is
    left out."""
    spans: dict = {}
    cursor = 0
    for name, key in (("regime", "_regime"), ("macro", "_macro"),
                      ("candidates", "_candidates_text")):
        text = (sink or {}).get(key) or ""
        if not text.strip():
            continue
        start = prompt.find(text, cursor)
        if start < 0:
            continue
        spans[name] = [start, start + len(text)]
        cursor = start + len(text)
    return spans


# ─── Validation ───────────────────────────────────────────────────────────────

def _validate_ai_sells(
    allocation_data: dict,
    held_tickers: set,
    held_shares_map: dict,
    held_price_map: dict,
    held_stop_map: dict,
    triggered_stop_tickers: set,
) -> list:
    """Validate the AI's proposed sells against held positions, and attach a
    warning to any that claim a stop breach the risk layer did not flag (the
    sell is kept; the operator sees the warning). Extracted so it can run BEFORE
    buy validation, so the buy budget reflects only proceeds from sells that
    survive validation (audit 3.5).
    """
    ai_sells: list = []
    for sell in allocation_data.get("sells", []):
        ticker = str(sell.get("ticker", "")).strip().upper()
        if not ticker:
            continue
        try:
            shares = int(float(sell.get("shares", 0)))
            price = float(sell.get("price", 0))
        except (TypeError, ValueError):
            logging.error("PM sell %s dropped: shares %r / price %r are not numbers",
                          ticker, sell.get("shares"), sell.get("price"))
            continue
        if shares < 1 or price <= 0:
            continue
        if ticker not in held_tickers:
            print(f"  [Validate] Skipping sell {ticker}: not held")
            continue

        # ── Phantom stop-breach guard (2026-07-22 incident) ──────────────────
        # The risk layer is the sole authority on stop breaches. A sell whose
        # rationale claims a breach the risk layer didn't flag, and that price
        # vs stop doesn't confirm, is KEPT but carries a warning the operator
        # reads in Trade Review before deciding. It used to be dropped: the
        # detector is a keyword match, it fired on 23 of the 37 PM sells it saw
        # between July and December with no clear true positive, and a dropped
        # sell also sank the buy that needed its slot. Every trade is approved
        # by the operator (nothing auto-executes), so the sale of 2026-07-22
        # (APPF, $23,564.86) is a decision he now makes with the warning shown.
        reasoning = sell.get("reasoning", "AI-initiated sell")
        sell_warnings: list[str] = []
        if _claims_stop_breach(reasoning) and ticker not in triggered_stop_tickers:
            stop_px = held_stop_map.get(ticker) or 0
            now_px = held_price_map.get(ticker) or 0
            try:
                stop_px, now_px = float(stop_px), float(now_px)
            except (TypeError, ValueError):
                stop_px, now_px = 0.0, 0.0
            # now<=stop → genuine (no warning); now>stop → doubted;
            # no data → unverifiable (still warned, audit E9 — no fail-open).
            if not (stop_px > 0 and now_px > 0 and now_px <= stop_px):
                lead = ("The PM’s reason mentions a stop breach, but the risk "
                        "layer did not flag one.")
                if stop_px > 0 and now_px > 0:
                    sell_warnings.append(
                        f"{lead} The price now is ${now_px:,.2f}, "
                        f"{(now_px - stop_px) / stop_px * 100:.1f}% above the "
                        f"${stop_px:,.2f} stop."
                    )
                else:
                    sell_warnings.append(
                        f"{lead} There is no stop or price on file to check it against."
                    )
                print(f"  [Validate] WARNING sell {ticker}: rationale claims a stop breach, "
                      f"but the risk layer did not flag it. Kept, with a warning for the operator.")
                logging.warning(
                    "phantom_stop_breach_warned ticker=%s now=%.2f stop=%.2f reasoning=%r",
                    ticker, now_px, stop_px, str(reasoning)[:300],
                )

        # Pin sell price to the real held-position price.
        trusted_price = held_price_map.get(ticker, 0)
        if trusted_price and trusted_price > 0 and abs(price - trusted_price) / trusted_price > 0.05:
            print(f"  [Validate] {ticker}: sell price corrected ${price:.2f} → ${trusted_price:.2f}")
            price = trusted_price
        actual_shares = held_shares_map.get(ticker, 0)
        if shares > actual_shares:
            print(f"  [Validate] {ticker}: capping sell {shares} → {actual_shares} (held)")
            shares = actual_shares
        if shares < 1:
            continue
        kept = {
            "ticker": ticker,
            "shares": shares,
            "price": price,
            "reasoning": reasoning,
            # Validation builds a NEW dict rather than passing `sell` through,
            # so the parse-time ID must be carried explicitly. Dropping it here
            # would silently un-identify every validated sell — the
            # "fetched but not plumbed" class. Pinned by test.
            "_proposal_id": sell.get("_proposal_id"),
        }
        if sell_warnings:
            kept["warnings"] = sell_warnings
        ai_sells.append(kept)
    return ai_sells


def _validate_allocation(
    allocation_data: dict,
    available_cash: float,
    total_equity: float,
    scored_candidates: list,
    held_tickers: set | None = None,
    held_shares_map: dict | None = None,
    held_price_map: dict | None = None,
    held_stop_map: dict | None = None,
    triggered_stop_tickers: set | None = None,
    max_position_pct: float | None = None,
    min_cash_pct: float = 0.0,
    strategy_dna: str = "",
    require_mandate_evidence: bool = False,
    mode: str = "full",
    halt_new_buys: bool = False,
    size_multiplier: float = 1.0,
    held_evidence_map: dict | None = None,
    mission_halt_reason: Optional[str] = None,
) -> tuple[list, list]:
    """
    Enforce hard constraints on AI allocation output.

    The position count is not checked here. The canonical constraint engine
    that runs right after this owns it, and counts only new names: adding to
    a holding uses no slot and a partial trim frees none. This helper used to
    carry a second count cap that got both wrong; the only caller had passed
    it no limit since 2026-07-29, and it was removed in review phase 6.

    Returns:
        (valid_buys, ai_sells) — filtered and capped lists
    """
    # Mode enforcement — defense in depth. Even if Claude returned an off-side
    # list, drop it here so the wrong side never reaches the pipeline.
    if mode == "buys_only" and allocation_data.get("sells"):
        logging.warning(
            "buys_only mode: dropping %d sells Claude returned despite directive",
            len(allocation_data["sells"]),
        )
        allocation_data = {**allocation_data, "sells": []}
    elif mode == "sells_only" and allocation_data.get("allocation_plan"):
        logging.warning(
            "sells_only mode: dropping %d buys Claude returned despite directive",
            len(allocation_data["allocation_plan"]),
        )
        allocation_data = {**allocation_data, "allocation_plan": []}

    price_map = {c["ticker"]: c.get("current_price", 0) for c in scored_candidates}
    factor_scores_map = {c["ticker"]: c.get("factor_scores", {}) for c in scored_candidates}
    composite_map = {c["ticker"]: c.get("composite_score", 0.0) for c in scored_candidates}
    effective_max_pct = (
        float(max_position_pct) if max_position_pct is not None else None
    )
    max_position = (
        total_equity * effective_max_pct / 100.0
        if effective_max_pct is not None else None
    )
    if held_tickers is None:
        held_tickers = set()
    if held_shares_map is None:
        held_shares_map = {}
    if held_price_map is None:
        held_price_map = {}
    if held_stop_map is None:
        held_stop_map = {}
    if triggered_stop_tickers is None:
        triggered_stop_tickers = set()

    # Validate sells FIRST so the buy budget reflects only proceeds from sells
    # that survive validation (audit 3.5 / alloc-4). A rejected funding sell
    # (e.g. a not-held one) previously still inflated the budget:
    # $500K real cash + $871,850 phantom proceeds → $1.37M of buys approved.
    # A sell kept WITH A WARNING still funds buys: the operator sees the warning
    # before deciding, and execute re-runs the constraint engine on exactly the
    # sells he ticks, so unticking it shrinks or drops the buys that needed it.
    ai_sells = _validate_ai_sells(
        allocation_data, held_tickers, held_shares_map, held_price_map,
        held_stop_map, triggered_stop_tickers,
    )
    validated_proceeds = sum(s["shares"] * s["price"] for s in ai_sells)
    reserve = total_equity * max(0.0, float(min_cash_pct)) / 100.0
    buy_budget = max(0.0, available_cash + validated_proceeds - reserve)
    if validated_proceeds:
        print(f"  [Validate] buy budget: ${available_cash:,.0f} cash "
              f"+ ${validated_proceeds:,.0f} validated sell proceeds "
              f"- ${reserve:,.0f} reserve = ${buy_budget:,.0f}")

    # Capital preservation (audit 4.1): halt drops ALL buys; else downsize.
    if halt_new_buys and allocation_data.get("allocation_plan"):
        print(f"  [Validate] CAPITAL PRESERVATION: halting {len(allocation_data['allocation_plan'])} "
              f"new buy(s) — preservation active")
        allocation_data = {**allocation_data, "allocation_plan": []}

    # Mission tracker: a won or failed sprint (or an unreadable mission) buys
    # nothing. Hard, like the preservation halt; sells are untouched.
    if mission_halt_reason and allocation_data.get("allocation_plan"):
        for _buy in allocation_data["allocation_plan"]:
            if isinstance(_buy, dict):
                _buy["_validation_status"] = f"mission: {mission_halt_reason}"
        print(f"  [Validate] MISSION: rejecting {len(allocation_data['allocation_plan'])} "
              f"new buy(s) — {mission_halt_reason}")
        logging.warning("mission buy block: %d buy(s) rejected (%s)",
                        len(allocation_data["allocation_plan"]), mission_halt_reason)
        allocation_data = {**allocation_data, "allocation_plan": []}

    valid_buys = []
    running_cost = 0.0

    for buy in allocation_data.get("allocation_plan", []):
        ticker = str(buy.get("ticker", "")).strip().upper()
        if not ticker:
            continue

        # H3 (2026-07-05 audit): universe membership. Claude may only buy
        # tickers it was actually shown (scored candidates) or already holds
        # (press-a-winner). Anything else is a hallucinated or off-universe
        # pick — a real ticker outside the screened universe would fetch a
        # live price fine and sail through every other check.
        if ticker not in price_map and ticker not in held_tickers:
            print(f"  [Validate] Skipping {ticker}: not in scored candidates or held positions (off-universe)")
            continue

        shares = buy.get("shares", 0)
        price = buy.get("price", 0.0)
        stop_loss = buy.get("stop_loss")
        take_profit = buy.get("take_profit")
        reasoning = buy.get("reasoning", "AI allocation")

        mandate_fit = buy.get("mandate_fit")
        if require_mandate_evidence:
            candidate = next(
                (c for c in scored_candidates if c.get("ticker") == ticker), {}
            )
            normalized_fit = dict(mandate_fit) if isinstance(mandate_fit, dict) else {}
            try:
                raw_facts = (candidate.get("evidence_facts") or
                             (held_evidence_map or {}).get(ticker) or [])
                facts = tuple(
                    evidence_fact_from_dict(item)
                    for item in raw_facts
                )
                submission = evidence_submission_from_dict(
                    mandate_fit, known_kinds={fact.field: fact.kind for fact in facts}
                )
                # No desk currently supplies a trusted mechanical requirement.
                # Exact current citations are therefore authentic support, not
                # machine proof of arbitrary mandate prose.
                fit_result = validate_mandate_evidence(
                    mandate_text=strategy_dna,
                    submission=submission,
                    evidence=facts,
                    requirements=(),
                )
                fit_validation = mandate_evidence_result_to_dict(fit_result)
                if (fit_validation["status"] == MandateEvidenceStatus.CITED_NOT_PROVEN.value
                        and not any(
                            item.get("status") == MandateEvidenceStatus.VERIFIED.value
                            for item in fit_validation.get("citations", [])
                        )):
                    fit_validation["status"] = MandateEvidenceStatus.REJECTED.value
                    fit_validation["reason_codes"].append(
                        ReasonCode.CURRENT_PROVENANCED_CITATION_MISSING.value
                    )
            except (TypeError, ValueError) as exc:
                fit_validation = {
                    "status": MandateEvidenceStatus.REJECTED.value,
                    "reason_codes": [ReasonCode.SUBMISSION_MALFORMED.value],
                    "citations": [],
                    "matched_requirement": False,
                    "detail": str(exc)[:300],
                }
            normalized_fit["validation"] = fit_validation
            buy["mandate_fit"] = normalized_fit
            mandate_fit = normalized_fit
            if fit_validation["status"] == MandateEvidenceStatus.REJECTED.value:
                print(
                    f"  [Validate] Skipping {ticker}: mandate evidence rejected "
                    f"({','.join(fit_validation['reason_codes'])})"
                )
                continue

        # Shares must be positive integer
        try:
            shares = int(float(shares))
        except (TypeError, ValueError):
            print(f"  [Validate] Skipping {ticker}: invalid shares {buy.get('shares')}")
            continue
        # Capital-preservation downsizing (audit 4.1).
        if size_multiplier and size_multiplier != 1.0 and shares >= 1:
            _reduced = max(1, int(shares * size_multiplier))
            if _reduced != shares:
                print(f"  [Validate] {ticker}: preservation size ×{size_multiplier} → {shares}→{_reduced} shares")
                shares = _reduced
        if shares < 1:
            print(f"  [Validate] Skipping {ticker}: shares < 1")
            continue

        # Must have stop and target
        if stop_loss is None or take_profit is None:
            print(f"  [Validate] Skipping {ticker}: missing stop_loss or take_profit")
            continue

        try:
            price = float(price)
            stop_loss = float(stop_loss)
            take_profit = float(take_profit)
        except (TypeError, ValueError):
            print(f"  [Validate] Skipping {ticker}: invalid numeric values")
            continue

        if price <= 0:
            print(f"  [Validate] Skipping {ticker}: invalid price ${price}")
            continue

        # Stop must be below buy price, target must be above buy price
        if stop_loss >= price:
            print(f"  [Validate] Skipping {ticker}: stop_loss ${stop_loss:.2f} >= price ${price:.2f} (would trigger immediately)")
            continue
        if take_profit <= price:
            print(f"  [Validate] Skipping {ticker}: take_profit ${take_profit:.2f} <= price ${price:.2f}")
            continue

        # Pin the buy price to a trusted market source — never trust Claude's
        # stated price. It hallucinates round numbers, especially for held
        # positions being pressed (which aren't in the scored-candidate map and
        # so previously slipped through at Claude's invented price). Prefer the
        # scored-candidate price, then the held-position current price. On >5%
        # drift, re-anchor to it and rescale stop/target to preserve Claude's
        # intended %-distances + resize shares to preserve the dollar allocation
        # — the same correction the execute path applies at fill time.
        trusted_price = price_map.get(ticker, 0) or held_price_map.get(ticker, 0)
        if trusted_price and trusted_price > 0:
            drift = abs(price - trusted_price) / trusted_price
            if drift > 0.05:
                claude_price = price
                stop_pct = (claude_price - stop_loss) / claude_price if claude_price > 0 else 0.08
                target_pct = (take_profit - claude_price) / claude_price if claude_price > 0 else 0.20
                original_cost = shares * claude_price
                price = trusted_price
                stop_loss = round(price * (1 - stop_pct), 2)
                take_profit = round(price * (1 + target_pct), 2)
                shares = max(1, int(original_cost / price))
                print(f"  [Validate] {ticker}: price corrected ${claude_price:.2f} → ${price:.2f} "
                      f"(stop ${stop_loss:.2f}, target ${take_profit:.2f}, {shares} sh)")

        # Cap to the configured max on the RESULTING position, not just the new
        # buy (audit 5.1 / 2.2). Subtract any existing holding's value from the
        # headroom. A desk with no configured cap skips this check.
        cost = shares * price
        if max_position is not None:
            existing_value = (
                float(held_shares_map.get(ticker, 0) or 0)
                * float(held_price_map.get(ticker, 0) or 0)
            )
            headroom = max_position - existing_value
            if headroom <= 0:
                print(f"  [Validate] Skipping {ticker}: already at/over {effective_max_pct:.1f}% equity (${existing_value:,.0f}) — no room to add")
                continue
            if cost > headroom:
                allowed_shares = int(headroom / price)
                if allowed_shares < 1:
                    print(f"  [Validate] Skipping {ticker}: less than one share of concentration headroom")
                    continue
                shares = allowed_shares
                cost = shares * price
                print(f"  [Validate] {ticker}: capped so resulting position ≤ {effective_max_pct:.1f}% equity → {shares} shares "
                      f"(existing ${existing_value:,.0f} + new ${cost:,.0f})")

        # Cap to remaining budget (cash + validated sell proceeds).
        if running_cost + cost > buy_budget:
            affordable = max(0, int((buy_budget - running_cost) / price))
            if affordable < 1:
                print(f"  [Validate] Skipping {ticker}: insufficient budget (${buy_budget - running_cost:,.0f} remaining)")
                continue
            shares = affordable
            cost = shares * price
            print(f"  [Validate] {ticker}: reduced to {shares} shares (budget constraint)")

        running_cost += cost
        valid_buys.append({
            "ticker": ticker,
            "shares": shares,
            "price": price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "reasoning": reasoning,
            "factor_scores": factor_scores_map.get(ticker, {}),
            "composite_score": composite_map.get(ticker, 0.0),
            "mandate_fit": mandate_fit,
            # Same carry-through as the sell path above — new dict, so the
            # parse-time ID has to be threaded explicitly. Pinned by test.
            "_proposal_id": buy.get("_proposal_id"),
        })

    # (ai_sells was validated above, before the buy budget was computed.)

    return valid_buys, ai_sells


# ─── Action Conversion ────────────────────────────────────────────────────────

def _convert_to_reviewed_actions(
    valid_buys: list,
    ai_sells: list,
    regime: MarketRegime,
    ai_model: Optional[str] = None,
) -> list[ReviewedAction]:
    """Wrap validated AI allocation as ReviewedAction(APPROVE) objects."""
    result = []

    for buy in valid_buys:
        action = ProposedAction(
            action_type="BUY",
            ticker=buy["ticker"],
            shares=buy["shares"],
            price=buy["price"],
            stop_loss=buy["stop_loss"],
            take_profit=buy["take_profit"],
            # The candidate's real composite at decision time. Was hardcoded 0
            # for the entire AI era (2026-07-10 audit finding) — which blanked
            # post-mortem entry scores and silently killed the risk layer's
            # score-deterioration branch. The score is advisory to the PM but
            # the LEDGER must record what was actually on the screen.
            quant_score=float(buy.get("composite_score") or 0.0),
            factor_scores=buy.get("factor_scores", {}),
            regime=regime.value,
            reason="AI allocation",
            # Assigned at parse time, not here — rejected proposals need an
            # identity too, and full uuid4 (not an 8-hex truncation) because
            # this is the reconciliation key for money movements.
            proposal_id=buy.get("_proposal_id") or _uuid.uuid4().hex,
            mandate_fit=buy.get("mandate_fit"),
        )
        result.append(ReviewedAction(
            original=action,
            decision=ReviewDecision.APPROVE,
            ai_reasoning=buy["reasoning"],
            confidence=None,
            ai_model=ai_model,
        ))

    for sell in ai_sells:
        action = ProposedAction(
            action_type="SELL",
            ticker=sell["ticker"],
            shares=sell["shares"],
            price=sell["price"],
            stop_loss=0.0,
            take_profit=0.0,
            quant_score=0,
            factor_scores={},
            regime=regime.value,
            reason="AI allocation",
            proposal_id=sell.get("_proposal_id") or _uuid.uuid4().hex,
        )
        result.append(ReviewedAction(
            original=action,
            decision=ReviewDecision.APPROVE,
            ai_reasoning=sell["reasoning"],
            confidence=None,
            ai_model=ai_model,
            warnings=list(sell.get("warnings") or []),
        ))

    return result


# ─── Factor legend ────────────────────────────────────────────────────────────
#
# Every factor is a 0-100 SCORE where higher is better — including volatility,
# which is the one whose NAME implies the opposite. `stock_scorer` computes
# `score = 100 - (volatility * 20)`, so a high volatility score means a CALM
# stock. Nothing in the prompt said so, and on 2026-07-22 a desk built its
# entire selection template on "low volatility", read the scale backwards, and
# systematically picked the MOST volatile names believing they were the
# calmest. It compounded a second confusion: `vol=` in the compact line was
# VOLUME, and was read as volatility.
#
# Same lesson as the "N shares @ $X" entry-price misread — label what a number
# IS and state its direction; don't leave the model to infer either.

_VLTY_RULE = ("vlty is a CALMNESS score: HIGHER = CALMER / less volatile. "
              "A LOW vlty means a JUMPY stock. Do not read it as 'more volatile'.")

_VOLM_RULE = ("volm is RELATIVE VOLUME: the last 5 days' volume against the last 20 "
              "(50 = normal, 100 = double the usual). It measures unusual trading "
              "activity, NOT liquidity: a thinly traded stock can score 100.")

_FACTOR_KEY_COMPACT = (
    "  FACTOR KEY — all 0-100, HIGHER IS ALWAYS BETTER:\n"
    "    pm=price momentum · vt=value timing · volm=relative VOLUME "
    "· vlty=VOLATILITY score\n"
    f"    {_VLTY_RULE}\n"
    f"    {_VOLM_RULE}\n"
    "    volm and vlty are DIFFERENT factors — volm is unusual activity, vlty is calmness."
)

_FACTOR_KEY_FULL = (
    "  FACTOR KEY — all 0-100, HIGHER IS ALWAYS BETTER "
    "(price_momentum, earnings_growth, quality, volume, volatility, value_timing).\n"
    f"    {_VLTY_RULE}\n"
    f"    {_VOLM_RULE}"
)


# ─── JSON Parsing ─────────────────────────────────────────────────────────────

def _parse_json(response_text: str) -> dict:
    """Parse JSON from AI response, handling markdown blocks and formatting."""
    clean = response_text.strip()

    # Strip markdown code fences
    if "```json" in clean:
        clean = clean.split("```json")[1].split("```")[0]
    elif "```" in clean:
        parts = clean.split("```")
        if len(parts) >= 2:
            clean = parts[1]

    clean = clean.strip()

    # Seek to the first '{'. Anything before it is preamble.
    if not clean.startswith("{"):
        start = clean.find("{")
        if start < 0:
            raise ValueError(f"No JSON object found in AI response: {clean[:200]}")
        clean = clean[start:]

    # Decode the FIRST complete object and ignore whatever trails it.
    #
    # 2026-07-22 incident: maxfork produced a full ~$690K allocation, the model
    # appended a line after the closing brace, and json.loads raised
    # "Extra data: line 55 column 1 (char 3322)". The plan was discarded to
    # mechanical_fallback and surfaced to the operator as a bare "0 proposed" —
    # indistinguishable from the PM choosing not to trade. The old code only
    # trimmed boundaries when the text did NOT start with '{', so
    # prose→JSON→prose parsed while JSON→anything was fatal.
    #
    # raw_decode stops at the end of the first value, so it is also safe
    # against a trailing '}' inside prose, which a rfind('}') slice would
    # have swallowed into the object.
    decoder = json.JSONDecoder()
    try:
        return decoder.raw_decode(clean)[0]
    except json.JSONDecodeError as e:
        # Attempt to fix trailing commas (common LLM artifact)
        fixed = re.sub(r",(\s*[}\]])", r"\1", clean)
        try:
            return decoder.raw_decode(fixed)[0]
        except json.JSONDecodeError:
            raise ValueError(f"Could not parse JSON from AI response: {str(e)[:100]}")
