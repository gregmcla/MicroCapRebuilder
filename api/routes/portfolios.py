#!/usr/bin/env python3
"""Portfolio management endpoints."""

import json
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from typing import Literal, Optional

from pydantic import BaseModel, field_validator, model_validator
from api.deps import validate_portfolio_id

from portfolio_registry import (
    list_portfolios, create_portfolio,
    rename_portfolio, get_default_portfolio_id, UNIVERSE_PRESETS,
)
from strategy_generator import suggest_config_for_dna
from portfolio_state import load_portfolio_state
from ledger_pnl import realized_pnl as ledger_realized_pnl
from session_pnl import sold_today_pnl
from dataclasses import asdict

DATA_DIR = Path(__file__).parent.parent.parent / "data"
logger = logging.getLogger(__name__)


def _deep_merge(base: dict, overrides: dict) -> dict:
    """Recursively merge overrides into base dict."""
    result = base.copy()
    for key, value in overrides.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _config_path(portfolio_id: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / "config.json"

router = APIRouter(prefix="/api/portfolios", tags=["portfolios"])


class CreatePortfolioRequest(BaseModel):
    id: str
    name: str
    universe: str
    starting_capital: float
    sectors: list[str] | None = None
    trading_style: str | None = None
    ai_config: dict | None = None
    sector_weights: dict[str, int] | None = None
    ai_driven: bool = False
    strategy_dna: str | None = None

    @field_validator("id")
    @classmethod
    def safe_id(cls, v: str) -> str:
        # Prevents path traversal — id is used to construct filesystem paths.
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", v):
            raise ValueError(
                "id must be alphanumeric/dash/underscore, 1-64 chars, start with alphanumeric"
            )
        return v


@router.get("")
def get_portfolios(all: bool = False):
    """List portfolios. Default: rotation members only (active + incubating).
    all=true includes paused/retired — the Manage view needs them or a paused
    desk becomes unresumable."""
    portfolios = list_portfolios(active_only=not all)
    return {
        "portfolios": [asdict(p) for p in portfolios],
        "default_portfolio": get_default_portfolio_id(),
    }


@router.post("")
def create_new_portfolio(req: CreatePortfolioRequest, background_tasks: BackgroundTasks):
    try:
        meta = create_portfolio(
            portfolio_id=req.id, name=req.name,
            universe=req.universe, starting_capital=req.starting_capital,
            sectors=req.sectors, trading_style=req.trading_style,
            ai_config=req.ai_config,
            sector_weights=req.sector_weights,
            ai_driven=req.ai_driven,
            strategy_dna=req.strategy_dna,
        )
        background_tasks.add_task(_trigger_scan, req.id)
        return {"portfolio": asdict(meta), "message": f"Created portfolio '{req.name}'"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── The Hiring Desk (portfolio_factory) — thin shims only ─────────────────────


class InterviewRequest(BaseModel):
    mandate: str
    starting_capital: float


@router.post("/interview")
def interview(req: InterviewRequest):
    """The desk reads a mandate and derives config params WITH reasoning."""
    import portfolio_factory as factory
    try:
        return factory.interview_mandate(req.mandate, req.starting_capital)
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class BirthRequest(BaseModel):
    id: str
    starting_capital: float
    mandate: str = ""
    interview: dict | None = None
    name: str | None = None
    incubate: bool = False
    ai_model: str | None = None

    @field_validator("id")
    @classmethod
    def safe_id(cls, v: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", v):
            raise ValueError("id must be alphanumeric/dash/underscore, 1-64 chars")
        return v


@router.post("/birth")
def birth(req: BirthRequest, background_tasks: BackgroundTasks):
    """Atomic creation via the factory; day-zero (the first scan only; no Analyze) runs in
    the background so the response is immediate."""
    import portfolio_factory as factory
    try:
        result = factory.birth(
            portfolio_id=req.id,
            starting_capital=req.starting_capital,
            mandate=req.mandate,
            interview=req.interview,
            name=req.name,
            incubate=req.incubate,
            run_day_zero=False,
            ai_model=req.ai_model,
        )
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    background_tasks.add_task(factory.day_zero, req.id)
    result["day_zero"] = "started"
    return result


class ForkRequest(BaseModel):
    new_id: str
    starting_capital: float
    mandate_tweak: str = ""
    incubate: bool = True

    @field_validator("new_id")
    @classmethod
    def safe_id(cls, v: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", v):
            raise ValueError("new_id must be alphanumeric/dash/underscore, 1-64 chars")
        return v


@router.post("/{portfolio_id}/fork")
def fork_portfolio(req: ForkRequest, background_tasks: BackgroundTasks,
                   portfolio_id: str = Depends(validate_portfolio_id)):
    """New desk from a parent — inherits learned weights + journal wisdom."""
    import portfolio_factory as factory
    try:
        result = factory.fork(
            parent_id=portfolio_id,
            portfolio_id=req.new_id,
            starting_capital=req.starting_capital,
            mandate_tweak=req.mandate_tweak,
            incubate=req.incubate,
            run_day_zero=False,
        )
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    background_tasks.add_task(factory.day_zero, req.new_id)
    result["day_zero"] = "started"
    return result


class LifecycleRequest(BaseModel):
    action: str  # promote | pause | resume | retire


@router.post("/{portfolio_id}/lifecycle")
def lifecycle(req: LifecycleRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    import portfolio_factory as factory
    verbs = {"promote": factory.promote, "pause": factory.pause,
             "resume": factory.resume, "retire": factory.retire}
    fn = verbs.get(req.action)
    if fn is None:
        raise HTTPException(status_code=400,
                            detail=f"unknown action '{req.action}' (allowed: {sorted(verbs)})")
    try:
        return fn(portfolio_id)
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))


class RecapitalizeRequest(BaseModel):
    amount: float  # positive = deposit, negative = withdraw
    note: str = ""


@router.post("/{portfolio_id}/recapitalize")
def recapitalize(req: RecapitalizeRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    """Deposit/withdraw as a ledger event — return math stays true."""
    import portfolio_factory as factory
    try:
        return factory.recapitalize(portfolio_id, req.amount, req.note)
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/random-dna")
def random_dna():
    """Generate a random creative strategy DNA via Claude."""
    import os
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="No API key configured")

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key, timeout=30.0)
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{
                "role": "user",
                "content": (
                    "Generate a creative, specific, and actionable portfolio strategy DNA. "
                    "Be bold and opinionated. Use this structured brief format:\n\n"
                    "Style: [one of: Momentum, Value, Growth, Income, Contrarian, Thematic]\n"
                    "Aggression: [Conservative/Moderate/Aggressive/YOLO]\n"
                    "Cap: [Micro/Small/Mid/Large/All] with dollar range\n"
                    "Hold: [timeframe]\n"
                    "Concentration: [number of positions]\n"
                    "Sectors: [1-3 specific sectors]\n"
                    "Thesis: [2-3 sentences — the unique edge or angle. Be specific about WHAT to buy and WHY. "
                    "Make it something a real trader would actually run. No generic platitudes.]\n\n"
                    "Return ONLY the structured brief, nothing else."
                ),
            }],
        )
        dna = response.content[0].text.strip()
        return {"dna": dna}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class SuggestConfigRequest(BaseModel):
    strategy_dna: str
    starting_capital: float


@router.post("/suggest-config")
def suggest_config(req: SuggestConfigRequest):
    """Use AI to suggest portfolio config from strategy DNA."""
    try:
        result = suggest_config_for_dna(req.strategy_dna, req.starting_capital)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{portfolio_id}/journal")
def get_journal(portfolio_id: str = Depends(validate_portfolio_id)):
    """The PM's journal: current text + full version history (read-only).

    The journal is rewritten wholesale by the allocator each update, so the
    history file is the PM's thinking evolving version by version.
    """
    from memory_clear import MARKER_SOURCE
    from portfolio_journal import read_journal
    content = read_journal(portfolio_id)
    history = []
    hist_path = _config_path(portfolio_id).parent / "journal_history.jsonl"
    if hist_path.exists():
        try:
            with open(hist_path) as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entry = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        # Clear Memory's marker is not a version of the journal.
                        if entry.get("source") != MARKER_SOURCE:
                            history.append(entry)
        except OSError:
            pass
    return {
        "content": content,
        "versions": history[-50:],  # bound the payload; newest last
        "total_versions": len(history),
    }


class LessonDecisionRequest(BaseModel):
    decision: str  # approve | demote


@router.get("/{portfolio_id}/lessons")
def get_lessons(portfolio_id: str = Depends(validate_portfolio_id)):
    """This desk's lessons and which of them reach its PM."""
    from lesson_decisions import lessons_view
    return lessons_view(portfolio_id)


@router.post("/{portfolio_id}/lessons/{lesson_id}/decision")
def decide_on_lesson(
    lesson_id: str,
    req: LessonDecisionRequest,
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Approve a lesson for this desk's PM, or demote it (scripts/lesson_decisions.py)."""
    from lesson_decisions import LessonDecisionRefused, LessonNotFound, decide_lesson
    try:
        return decide_lesson(portfolio_id, lesson_id, req.decision)
    except LessonNotFound:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    except LessonDecisionRefused as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ClearMemoryRequest(BaseModel):
    notes: bool = False
    lessons: bool = False
    history: bool = False


@router.get("/{portfolio_id}/memory")
def get_memory_summary(portfolio_id: str = Depends(validate_portfolio_id)):
    """What Clear Memory would act on right now."""
    from memory_clear import memory_summary
    return memory_summary(portfolio_id)


@router.post("/{portfolio_id}/memory/clear")
def clear_desk_memory(
    req: ClearMemoryRequest,
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Reset the chosen parts of what this desk's PM remembers (scripts/memory_clear.py).

    Files move to a dated archive in the desk. The books are never touched.
    """
    from memory_clear import MemoryClearRefused, clear_memory
    try:
        return clear_memory(portfolio_id, notes=req.notes, lessons=req.lessons, history=req.history)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except MemoryClearRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/{portfolio_id}/config")
def get_portfolio_config(portfolio_id: str = Depends(validate_portfolio_id)):
    """Return the validated config contract for a portfolio."""
    path = _config_path(portfolio_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    from portfolio_config import ConfigContractError, validate_config_document
    try:
        return validate_config_document(json.loads(path.read_text()))
    except (OSError, json.JSONDecodeError, ConfigContractError) as exc:
        raise HTTPException(status_code=500, detail=f"invalid portfolio config: {exc}")


class UpdateConfigRequest(BaseModel):
    changes: dict
    # Where a DNA change came from, recorded in the desk's DNA history.
    source: Literal["settings", "chat", "rollback"] = "settings"
    chat_id: Optional[str] = None

    @model_validator(mode="after")
    def chat_id_only_for_chat(self) -> "UpdateConfigRequest":
        if self.chat_id is not None:
            if self.source != "chat":
                raise ValueError("chat_id is only accepted with source 'chat'")
            if not re.fullmatch(r"[0-9a-f]{32}", self.chat_id):
                raise ValueError("chat_id must be 32 lowercase hex characters")
        return self


_REGISTRY_OWNED_CONFIG_KEYS = {
    "active", "status", "incubating", "mode", "paper_trading",
}


def _trigger_scan(portfolio_id: str):
    """Background task: re-scan watchlist with updated config."""
    try:
        import sys
        scripts_dir = Path(__file__).parent.parent.parent / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        from watchlist_manager import WatchlistManager
        load_portfolio_state(fetch_prices=False, portfolio_id=portfolio_id)
        mgr = WatchlistManager(portfolio_id=portfolio_id)
        mgr.update_watchlist(run_discovery=True)
    except Exception as e:
        print(f"[config rescan] {portfolio_id}: {e}")


@router.put("/{portfolio_id}/config")
def update_portfolio_config(
    req: UpdateConfigRequest,
    background_tasks: BackgroundTasks,
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Deep-merge changes into config.json and trigger a watchlist rescan."""
    forbidden = sorted(_REGISTRY_OWNED_CONFIG_KEYS.intersection(req.changes))
    if forbidden:
        raise HTTPException(
            status_code=400,
            detail=("These fields are not desk config: " + ", ".join(forbidden)
                    + ". Use the lifecycle endpoint for portfolio status."),
        )
    path = _config_path(portfolio_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    current = json.loads(path.read_text())
    updated = _deep_merge(current, req.changes)
    # A DNA edit starts a new strategy epoch: the PM prompt notes the change
    # until the PM writes its first journal under the new DNA (dna_change.py).
    if "strategy_dna" in req.changes and (req.changes.get("strategy_dna") or "").strip() != (
            current.get("strategy_dna") or "").strip():
        from datetime import datetime as _dt
        updated["strategy_dna_changed_at"] = _dt.now().isoformat(timespec="seconds")
    # Settings exposes universe.filters, while StockDiscovery reads
    # discovery.filters. Keep edits to their shared bounds in sync, including
    # any active upstream screener, so a displayed edit actually reaches scans.
    universe_changes = req.changes.get("universe") or {}
    filter_changes = (universe_changes.get("filters") or {}) if isinstance(universe_changes, dict) else {}
    discovery_changes = req.changes.get("discovery") or {}
    explicit = (discovery_changes.get("filters") or {}) if isinstance(discovery_changes, dict) else {}
    if isinstance(filter_changes, dict):
        for key in ("min_market_cap_m", "max_market_cap_m", "min_avg_volume", "min_price", "max_price"):
            if key not in filter_changes:
                continue
            requested = filter_changes[key]
            if isinstance(explicit, dict) and key in explicit and explicit[key] != requested:
                raise HTTPException(status_code=400, detail=f"Conflicting universe and discovery filter: {key}")
            updated.setdefault("discovery", {}).setdefault("filters", {})[key] = requested
            screener = updated.get("universe", {}).get("sources", {}).get("screener", {})
            if screener.get("enabled") and key in ("min_market_cap_m", "max_market_cap_m"):
                cap_key = "market_cap_min" if key == "min_market_cap_m" else "market_cap_max"
                try:
                    cap_value = float(requested) * 1_000_000 if requested is not None else None
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"Invalid market cap filter: {key}")
                explicit_screen = universe_changes.get("sources", {}).get("screener", {})
                if cap_key in explicit_screen and explicit_screen[cap_key] != cap_value:
                    raise HTTPException(status_code=400, detail=f"Conflicting universe and screener filter: {key}")
                screener[cap_key] = cap_value
    # Preserve the declared derivation when the dashboard changes either input.
    # An explicit loss-limit edit must also explicitly select its source and is
    # left for the contract validator to accept or reject.
    if (
        current.get("max_loss_at_stop_source") == "derived_legacy_allocation_x_stop"
        and "max_loss_at_stop_pct" not in req.changes
        and "max_loss_at_stop_source" not in req.changes
        and {"risk_per_trade_pct", "default_stop_loss_pct"}.intersection(req.changes)
    ):
        updated["max_loss_at_stop_pct"] = round(
            float(updated["risk_per_trade_pct"])
            * float(updated["default_stop_loss_pct"]) / 100.0,
            4,
        )
    from portfolio_config import ConfigContractError, atomic_write_config
    import mandate_gate
    from mandate_store import dna_hash
    gate_before = mandate_gate.gate_config(current)["mode"]
    gate_after = mandate_gate.gate_config(updated)["mode"]
    if gate_before == "shadow" and gate_after == "enforce":
        # Shadow keeps the old board while enforce rebuilds it; refuse the
        # switch until the desk has verdicts for its whole pool under this DNA.
        # Off -> enforce is allowed: the coverage rules keep the current board
        # until the pass the save starts has finished.
        dna_now = dna_hash(updated.get("strategy_dna") or "")
        if not mandate_gate.full_pass_exists(portfolio_id, dna_now):
            raise HTTPException(status_code=400,
                                detail="Run a full pass before switching from shadow to enforce.")
    try:
        saved = atomic_write_config(path, updated)
    except ConfigContractError as exc:
        raise HTTPException(status_code=400, detail=f"invalid config update: {exc}")
    mandate_pass = None
    try:
        dna_changed = dna_hash(saved.get("strategy_dna") or "") != dna_hash(
            current.get("strategy_dna") or "")
        if gate_after != "off" and (gate_before == "off" or dna_changed):
            from api.routes.mandate import start_pass
            mandate_pass = start_pass(portfolio_id)
    except Exception as exc:  # the save is done; a pass that did not start is reported, never undone
        logger.error("[config] %s: mandate pass did not start: %s", portfolio_id, exc)
        mandate_pass = None
    # Version the DNA and its derived settings. The config is already saved; a
    # history failure is reported, never allowed to undo the save.
    history_error = None
    try:
        import dna_history
        dna_history.append_change(path, current, saved, source=req.source, chat_id=req.chat_id)
    except Exception as exc:
        history_error = f"{type(exc).__name__}: {exc}"
        logger.error("[config] %s: DNA history was not recorded: %s", portfolio_id, history_error)
    rescan = _needs_rescan(req.changes)
    if rescan:
        background_tasks.add_task(_trigger_scan, portfolio_id)
        message = "Config updated. Rescanning watchlist in background."
    else:
        message = "Config updated. No rescan needed: takes effect at the next Analyze."
    if mandate_pass == "started":
        message += " A full pass of the mandate gate is judging companies in the background."
    elif mandate_pass == "running":
        message += " A full pass of the mandate gate is already running."
    response = {"success": True, "message": message, "rescan_queued": rescan,
                "screener_names": _screener_names(updated), "mandate_pass": mandate_pass}
    if history_error is not None:
        response["dna_history_error"] = history_error
    return response


@router.get("/{portfolio_id}/dna/history")
def dna_history_route(portfolio_id: str = Depends(validate_portfolio_id)):
    """Every DNA version, newest first, each with the PUT /config changes that
    restore it (source "rollback"). Reads only."""
    import dna_history
    path = _config_path(portfolio_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    entries = [{**entry, "rollback_changes": dna_history.rollback_changes(entry)}
               for entry in reversed(dna_history.read_history(path))]
    return {"entries": entries}


# Settings that change only what the PM's prompt holds or how it reasons.
# Scan, discovery and watchlist code reads none of them (grep-checked, and
# pinned by tests/test_portfolio_config_api.py), so a change to these alone does
# not need a full watchlist rescan; it takes effect at the next Analyze.
PROMPT_ONLY_CONFIG_KEYS = frozenset({
    "price_facts_prompt",
    "candidate_tail_prompt",
    "candidate_tail_size",
    "social_heat_prompt",
    "audience_facts_prompt",
    "factor_efficacy_prompt",
    "ai_effort",
    # Which model writes the plan and the journal. Read only by the PM call, the
    # journal finalizer and display code; a model change used to start a full
    # watchlist rescan for nothing (2026-12-18).
    "ai_model",
    "ai_provider",
    "journal_ai_model",
    "journal_ai_provider",
})


def _needs_rescan(changes: dict) -> bool:
    """True unless every changed key is a prompt-only setting."""
    return not changes or not set(changes) <= PROMPT_ONLY_CONFIG_KEYS


def _screener_names(config: dict):
    """How the saved screener's sector and industry names read on Yahoo:
    ``{"translated", "unmatched", "sector_added"}``, or None when the desk has no
    screener or Yahoo's list cannot be read. The config is not changed; the
    scan translates the same way."""
    screener = ((config.get("universe") or {}).get("sources") or {}).get("screener")
    if not isinstance(screener, dict):
        return None
    import yahoo_taxonomy
    try:
        names = yahoo_taxonomy.resolve_names(
            screener.get("sectors") or [], screener.get("industries") or [])
    except yahoo_taxonomy.TaxonomyUnavailable as exc:
        print(f"[config] Yahoo's sector and industry list is unavailable: {exc}")
        return None
    return {key: names[key] for key in ("translated", "unmatched", "sector_added")}


class DnaProposalRequest(BaseModel):
    strategy_dna: str


@router.post("/{portfolio_id}/dna/proposal")
def propose_dna_settings(
    req: DnaProposalRequest,
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Settings a new DNA implies (before / after / why). Reads only; one AI
    interview call, the same one the Hiring Desk runs at creation. The owner
    applies the accepted changes through PUT /config."""
    import dna_change
    from portfolio_factory import FactoryError, interview_mandate
    path = _config_path(portfolio_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    current = json.loads(path.read_text())
    try:
        interview = interview_mandate(req.strategy_dna, float(current.get("starting_capital") or 0) or 100_000.0)
    except FactoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return dna_change.build_proposal(current, interview, req.strategy_dna)


@router.get("/{portfolio_id}/dna/alignment")
def dna_alignment(portfolio_id: str = Depends(validate_portfolio_id)):
    """Where the DNA, the settings derived from it and the watchlist disagree."""
    import dna_change
    from data_files import get_watchlist_file
    path = _config_path(portfolio_id)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    rows = []
    watchlist = get_watchlist_file(portfolio_id)
    if watchlist.exists():
        for line in watchlist.read_text().splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("status", "ACTIVE") == "ACTIVE":
                rows.append(row)
    return dna_change.alignment(json.loads(path.read_text()), rows)


class RenamePortfolioRequest(BaseModel):
    name: str


@router.put("/{portfolio_id}/rename")
def rename_portfolio_endpoint(
    req: RenamePortfolioRequest,
    portfolio_id: str = Depends(validate_portfolio_id),
):
    """Update the display name of a portfolio."""
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="Name cannot be empty")
    try:
        rename_portfolio(portfolio_id, req.name.strip())
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"success": True, "name": req.name.strip()}


@router.delete("/{portfolio_id}")
def delete_portfolio(portfolio_id: str = Depends(validate_portfolio_id)):
    """Permanently delete a paused or retired desk. There is no undo."""
    import portfolio_factory as factory
    try:
        return factory.delete(portfolio_id)
    except factory.FactoryError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/pm-models")
def get_pm_models():
    """The PM models offered at creation and in Settings, and the default."""
    from pm_models import catalog
    return catalog()


@router.get("/universes")
def get_universes():
    return {k: {"label": v["label"]} for k, v in UNIVERSE_PRESETS.items()}


@router.get("/overview")
def get_overview():
    """Aggregate view across all portfolios."""
    # Determine session status once — gates whether we fetch live prices for the
    # extended-hours split. During regular hours, AH is definitionally 0 so we
    # skip the price fetch entirely. After 4pm/pre-market we fetch (60s cache
    # per portfolio keeps repeat hits cheap).
    session_status = "closed"
    execution_window = {
        "allowed": False,
        "market_status": "CLOSED",
        "requires_extended_quote": False,
        "quote_policy": "unknown",
        "message": "Execution window is unavailable.",
    }
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime as _dt
        from data_freshness import execution_window as _execution_window
        from data_freshness import market_status as _market_status

        _now_et = _dt.now(ZoneInfo("America/New_York"))
        _raw_status = _market_status(_now_et)
        session_status = {
            "OPEN": "regular_hours",
            "PRE_MARKET": "pre_market",
            "AFTER_HOURS": "after_hours",
        }.get(_raw_status, "closed")
        execution_window = _execution_window(_now_et, status=_raw_status)
    except Exception:
        session_status = "regular_hours" if date.today().weekday() < 5 else "closed"

    needs_live_prices = session_status in ("after_hours", "pre_market")

    portfolios = list_portfolios(active_only=True)

    def _f(v, default=0.0):
        try:
            fv = float(v)
            return default if math.isnan(fv) or math.isinf(fv) else fv
        except Exception:
            return default

    def _load_one(p):
        """Load and summarise a single portfolio. Runs in a thread pool."""
        try:
            state = load_portfolio_state(fetch_prices=needs_live_prices, portfolio_id=p.id)

            snapshots = state.snapshots
            day_pnl = 0.0
            market_open_today = date.today().weekday() < 5
            # Audit 1.1: prefer the live per-position regular-session move (the
            # true market move) over the snapshot's equity-delta day_pnl, which a
            # trade realizing a stale mark can sign-flip.
            _used_live = False
            # Shares sold today have left the position sum, so add their move back. Before
            # the open the position moves are still yesterday's, so today's sales wait.
            _sold_today = (sold_today_pnl(state.transactions, date.today())
                           if market_open_today and session_status != "pre_market" else 0.0)
            _has_moves = not state.positions.empty and "regular_session_change" in state.positions.columns
            if market_open_today and (_has_moves or _sold_today):
                _held = float(state.positions["regular_session_change"].fillna(0).sum()) if _has_moves else 0.0
                day_pnl = round(_held + _sold_today, 2)
                _used_live = True
            if not _used_live and market_open_today and len(snapshots) >= 1:
                today_row = snapshots.iloc[-1]
                if str(today_row.get("date", "")).startswith(date.today().isoformat()):
                    day_pnl = float(today_row.get("day_pnl", 0) or 0)

            regular_session_pnl = day_pnl
            extended_hours_pnl = 0.0
            if (
                needs_live_prices
                and not state.positions.empty
                and "extended_hours_change" in state.positions.columns
            ):
                extended_hours_pnl = float(state.positions["extended_hours_change"].fillna(0).sum())

            starting_capital = float(state.config.get("starting_capital", 50000))
            positions = state.positions
            unrealized_pnl = 0.0
            if len(positions) > 0 and "unrealized_pnl" in positions.columns:
                unrealized_pnl = float(positions["unrealized_pnl"].sum())

            total_deposits = 0.0
            total_withdrawals = 0.0
            txns = state.transactions
            if not txns.empty and "action" in txns.columns:
                for _action, _value in zip(txns["action"], txns["total_value"]):
                    _amount = _f(_value)
                    if _action == "DEPOSIT":
                        total_deposits += _amount  # capital move, not P&L
                    elif _action == "WITHDRAW":
                        total_withdrawals += _amount
            # In ledger order: a date sort put date-only sells ahead of their buys (2026-11-06).
            realized_pnl, _ = ledger_realized_pnl(txns)

            all_time_pnl = round(realized_pnl + unrealized_pnl, 2)
            # Return denominator = capital actually put in: starting + deposits.
            # Withdrawals don't shrink it — the desk still earned on that money.
            capital_base = starting_capital + total_deposits
            total_return_pct = round((all_time_pnl / capital_base) * 100, 2) if capital_base > 0 else 0.0

            deployed_pct = 0.0
            if state.total_equity > 0:
                deployed_pct = round(state.positions_value / state.total_equity * 100, 1)

            pos_rows = []
            if len(positions) > 0 and p.counts_toward_aggregates:
                for _, pos in positions.iterrows():
                    try:
                        pos_rows.append({
                            "portfolio_id": p.id,
                            "portfolio_name": p.name,
                            "ticker": str(pos["ticker"]),
                            "pnl": _f(pos.get("unrealized_pnl")),
                            "pnl_pct": _f(pos.get("unrealized_pnl_pct")),
                            "market_value": _f(pos.get("market_value")),
                            "day_change_pct": _f(pos.get("day_change_pct")),
                        })
                    except Exception:
                        pass

            sparkline: list[float] = []
            equity_curve: list[float] = []
            if len(snapshots) >= 2:
                sparkline = [float(v) for v in snapshots["total_equity"].tail(30).tolist()]
            if len(snapshots) >= 2 and "day_pnl_pct" in snapshots.columns:
                equity_curve = [float(v) for v in snapshots["day_pnl_pct"].tail(60).tolist()]

            summary = {
                "id": p.id, "name": p.name, "universe": p.universe,
                "equity": state.total_equity, "cash": state.cash,
                "positions_value": state.positions_value,
                "num_positions": state.num_positions,
                "regime": state.regime.value if state.regime else None,
                "unrealized_pnl": round(unrealized_pnl, 2),
                "day_pnl": round(day_pnl, 2),
                "session_status": session_status,
                "regular_session_pnl": round(regular_session_pnl, 2),
                "extended_hours_pnl": round(extended_hours_pnl, 2),
                "all_time_pnl": round(all_time_pnl, 2),
                "total_return_pct": round(total_return_pct, 2),
                "net_deposits": round(total_deposits - total_withdrawals, 2),
                "status": getattr(p, "status", "active"),
                "deployed_pct": deployed_pct,
                "sparkline": sparkline,
                "equity_curve": equity_curve,
                "exclude_from_aggregates": p.exclude_from_aggregates,
                "counts_toward_aggregates": p.counts_toward_aggregates,
            }
            contributes = p.counts_toward_aggregates
            # capital_base (starting + deposits) is what aggregates into the
            # return denominator — deposits are capital-in, not P&L.
            return summary, pos_rows, state, capital_base, unrealized_pnl, all_time_pnl, day_pnl, regular_session_pnl, extended_hours_pnl, contributes
        except Exception as e:
            return {"id": p.id, "name": p.name, "universe": p.universe, "error": str(e)}, [], None, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False

    # Fetch all portfolios in parallel — wall-clock time = slowest single portfolio
    # instead of sum of all, which was causing the 25-30s overview timeout.
    summaries = []
    all_positions = []
    total_equity = 0.0
    total_cash = 0.0
    total_day_pnl = 0.0
    total_regular_session_pnl = 0.0
    total_extended_hours_pnl = 0.0
    total_unrealized_pnl = 0.0
    total_positions = 0
    total_all_time_pnl = 0.0
    total_starting_capital = 0.0

    with ThreadPoolExecutor(max_workers=min(len(portfolios), 8)) as pool:
        futures = {pool.submit(_load_one, p): p for p in portfolios}
        for fut in as_completed(futures):
            result = fut.result()
            summary, pos_rows, state, starting_capital, unrealized_pnl, all_time_pnl, day_pnl, regular_pnl, eh_pnl, contributes = result
            summaries.append(summary)
            all_positions.extend(pos_rows)
            if contributes and state is not None:
                total_equity += state.total_equity
                total_cash += state.cash
                total_day_pnl += day_pnl
                total_regular_session_pnl += regular_pnl
                total_extended_hours_pnl += eh_pnl
                total_unrealized_pnl += unrealized_pnl
                total_all_time_pnl += all_time_pnl
                total_starting_capital += starting_capital
                total_positions += state.num_positions

    # Restore deterministic portfolio ordering (futures complete in arrival order).
    portfolio_order = {p.id: i for i, p in enumerate(portfolios)}
    summaries.sort(key=lambda s: portfolio_order.get(s.get("id", ""), 999))

    # Sort cross-portfolio positions for top/bottom movers
    valid = [x for x in all_positions if x["pnl_pct"] != 0]
    top_movers = sorted(valid, key=lambda x: x["pnl_pct"], reverse=True)[:5]
    bottom_movers = sorted(valid, key=lambda x: x["pnl_pct"])[:5]

    return {
        "total_equity": round(total_equity, 2),
        "total_cash": round(total_cash, 2),
        "total_day_pnl": round(total_day_pnl, 2),
        "session_status": session_status,
        "execution_window": execution_window,
        "total_regular_session_pnl": round(total_regular_session_pnl, 2),
        "total_extended_hours_pnl": round(total_extended_hours_pnl, 2),
        "total_unrealized_pnl": round(total_unrealized_pnl, 2),
        "total_all_time_pnl": round(total_all_time_pnl, 2),
        "total_starting_capital": round(total_starting_capital, 2),
        "total_return_pct": round((total_all_time_pnl / total_starting_capital * 100) if total_starting_capital > 0 else 0.0, 2),
        # Return on Invested Capital — P&L over capital currently deployed
        # (equity - cash = positions value), vs total_return_pct which is over
        # total capital. Higher than total return by the cash-drag amount.
        "total_roic_pct": round((total_all_time_pnl / (total_equity - total_cash) * 100) if (total_equity - total_cash) > 0 else 0.0, 2),
        "total_positions": total_positions,
        "top_movers": top_movers,
        "bottom_movers": bottom_movers,
        "all_positions": all_positions,
        "portfolios": summaries,
    }
