"""Analysis and execution endpoints — thin HTTP shims over analysis_service.

All analyze/execute logic (locking, cooldown, freshness refresh, slot claim,
cherry-pick) lives in scripts/analysis_service.py, the ONE path shared with
the mcr CLI and cron (P1, 2026-07-05 roadmap). This module only
maps HTTP to service calls and service exceptions to status codes.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from api.deps import validate_portfolio_id

import analysis_service

_log = logging.getLogger(__name__)


class RejectedProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    # One of analysis_service.REJECT_REASON_CODES; validated in the service.
    reason_code: str
    note: Optional[str] = None


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Human approval is keyed by the immutable proposal identity, never by
    # ticker. One analyze cycle can legitimately contain more than one action
    # for the same ticker; ticker selection would approve/reject them together.
    selected_proposal_ids: Optional[list[str]] = None
    # Off-session override. The human dashboard sends it outside regular hours;
    # desks can also opt in via config execution.allow_closed_market. Active
    # extended sessions prefer a <=5-minute quote, then use a timestamped,
    # bounded last-observed minute; closed periods use the same observed path.
    # Neither may silently substitute a daily close or model price.
    allow_closed: bool = False
    expected_trace_id: Optional[str] = None
    # Control Room task 1.6: optional reason annotations for the proposals the
    # operator left unchecked. Never changes WHICH proposals execute — that is
    # still selected_proposal_ids; ids here must be disjoint from it.
    rejected: Optional[list[RejectedProposal]] = None
    # Trade Review "Pass": proposals turned down privately. Not executed, kept
    # in the operator's record only, never reported to the PM. Disjoint from
    # selected_proposal_ids and from rejected.
    passed: Optional[list[str]] = None


class DiscardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The batch the operator was looking at. A newer batch is never discarded.
    expected_trace_id: str


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The operator-approved subset, by immutable proposal identity (never
    # ticker — one cycle can hold several actions for the same ticker).
    accepted_proposal_ids: list[str]


class DecisionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "accept" | "reject" | "pass" | null (null deletes the key → back to
    # undecided). NOTE: internal field values stay accept/reject/pass; the UI
    # labels them Approve/Reject/Pass per the Terminology Contract.
    decision: Optional[str] = None
    reason_code: Optional[str] = None
    note: Optional[str] = None


class DecisionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: dict[str, Optional[DecisionEntry]]


router = APIRouter(prefix="/api/{portfolio_id}")


def _validate_mode(mode: str) -> str:
    if mode not in analysis_service.VALID_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"invalid mode '{mode}' (allowed: {sorted(analysis_service.VALID_MODES)})",
        )
    return mode


@router.post("/analyze")
def analyze(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
    force: bool = Query(default=False),
):
    """Run unified analysis (dry run) through the shared guarded path.

    Returns the cached result when the last analysis for this portfolio+mode
    is <60s old (unless force=true). 409 when an analyze is already running.
    """
    mode = _validate_mode(mode)
    try:
        return analysis_service.analyze(portfolio_id, mode=mode, force=force)
    except analysis_service.AnalyzeInProgress as e:
        raise HTTPException(status_code=409, detail=str(e))
    except analysis_service.LifecycleConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("analyze failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/progress")
def analyze_progress(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
):
    """Live progress of the current/last analyze run (Analysis Theater).

    Poll-friendly: small JSON, atomic writes on the producer side. Returns
    {"status": "idle"} when no run has ever been recorded.
    """
    mode = _validate_mode(mode)
    from analysis_progress import read_progress
    doc = read_progress(portfolio_id, mode)
    return doc if doc is not None else {"status": "idle"}


@router.get("/analyze/pending")
def analyze_pending(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
):
    """The pending (un-executed) analysis slot, if any.

    Lets the dashboard rehydrate its proposals view after a page reload —
    the slot file persists on disk; the browser's memory does not.
    """
    mode = _validate_mode(mode)
    doc = analysis_service.pending_proposals(portfolio_id, mode)
    return doc if doc is not None else {"pending": False}


@router.post("/analyze/decisions")
def record_decisions(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
    body: DecisionsRequest = Body(...),
):
    """Persist operator tri-state decisions against the pending slot.

    Sidecar-scoped to the slot's trace_id: superseded by a new analyze,
    cleared when execute consumes the slot. Reject requires a reason_code.
    400 on unknown ids / bad entries / no pending slot.
    """
    mode = _validate_mode(mode)
    payload = {
        proposal_id: (entry.model_dump() if entry is not None else None)
        for proposal_id, entry in body.decisions.items()
    }
    try:
        return analysis_service.record_decisions(portfolio_id, payload, mode=mode)
    except analysis_service.NoAnalysisToExecute as e:
        raise HTTPException(status_code=400, detail=str(e))
    except analysis_service.ExecuteConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("record_decisions failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/decisions")
def get_decisions(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
):
    """The recorded operator decisions for the current pending slot.

    {trace_id, decisions}; empty decisions when there is no slot or the
    sidecar belongs to an older slot generation.
    """
    mode = _validate_mode(mode)
    try:
        return analysis_service.read_decisions(portfolio_id, mode=mode)
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("get_decisions failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analyze/discard")
def discard_run(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
    body: DiscardRequest = Body(...),
):
    """Discard Run: throw away the whole waiting batch; nothing executes.

    The batch is archived and marked discarded, never deleted. 400 when there
    is nothing pending; 409 when an execute is running or the batch is not the
    one the operator was looking at.
    """
    mode = _validate_mode(mode)
    try:
        return analysis_service.discard_slot(
            portfolio_id, mode=mode, expected_trace_id=body.expected_trace_id,
        )
    except analysis_service.NoAnalysisToExecute as e:
        raise HTTPException(status_code=400, detail=str(e))
    except analysis_service.ExecuteConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("discard failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/execute/preview")
def execute_preview(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
    body: PreviewRequest = Body(...),
):
    """Engine-truth feasibility for an operator-selected subset (read-only).

    Runs the same constraint engine the execute path re-runs, against the
    pending slot's decision-time prices, WITHOUT claiming the slot and without
    any network fetch. 400 when there is no pending analysis (consistent with
    /execute) or when an accepted proposal ID is unknown; 409 when the slot
    itself is unsafe to cherry-pick.
    """
    mode = _validate_mode(mode)
    try:
        return analysis_service.preview_slot(
            portfolio_id, body.accepted_proposal_ids, mode=mode,
        )
    except analysis_service.NoAnalysisToExecute as e:
        raise HTTPException(status_code=400, detail=str(e))
    except analysis_service.ExecuteConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("execute_preview failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/execute")
def execute(
    portfolio_id: str = Depends(validate_portfolio_id),
    mode: str = Query(default="full"),
    body: Optional[ExecuteRequest] = Body(None),
):
    """Execute approved actions from the last analysis run for the given mode."""
    mode = _validate_mode(mode)
    selected = body.selected_proposal_ids if body else None
    allow_closed = bool(body.allow_closed) if body else False
    rejected = (
        [item.model_dump() for item in body.rejected]
        if body and body.rejected else None
    )
    try:
        return analysis_service.execute_slot(
            portfolio_id, mode=mode, selected_proposal_ids=selected,
            allow_closed=allow_closed, rejected=rejected,
            expected_trace_id=body.expected_trace_id if body else None,
            passed=body.passed if body else None,
        )
    except analysis_service.NoAnalysisToExecute as e:
        raise HTTPException(status_code=400, detail=str(e))
    except analysis_service.ExecuteConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        # A 500 carries only the message; keep the traceback in the server log.
        _log.exception("execute failed for %s", portfolio_id)
        raise HTTPException(status_code=500, detail=str(e))
