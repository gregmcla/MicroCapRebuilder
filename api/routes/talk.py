"""Talk First endpoints (scripts/talk_plan.py).

Plan routes: read the desk's active and reusable plan, approve a plan,
withdraw the active one, or use the last one again. None of them writes
config, books, journal or the mission ledger; a plan steers only the desk's
next Analyze, which reads it in run_unified_analysis.

Plan routes are declared before any ``/{chat_id}`` route so ``/plan`` is never
read as a chat id.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import validate_portfolio_id

router = APIRouter(prefix="/api/{portfolio_id}/talk", tags=["talk"])
_log = logging.getLogger(__name__)

_HEX32 = r"^[0-9a-f]{32}$"


class ApprovePlanRequest(BaseModel):
    plan: dict
    chat_id: Optional[str] = Field(default=None, pattern=_HEX32)
    draft_id: Optional[str] = Field(default=None, pattern=_HEX32)


class PlanIdRequest(BaseModel):
    plan_id: str = Field(pattern=_HEX32)


@router.get("/plan")
def get_plan(portfolio_id: str = Depends(validate_portfolio_id)):
    """``{"active", "reusable", "error"}``. Never writes. An unreadable plan
    file answers 200 with ``error`` set, never a 500."""
    import talk_plan
    active, error = None, None
    try:
        active = talk_plan.read_active(portfolio_id)
    except talk_plan.PlanUnreadable as exc:
        error = str(exc)
        _log.error("talk plan %s unreadable: %s", portfolio_id, exc)
    reusable = None if (active or error) else talk_plan.reusable(portfolio_id)
    return {"active": active, "reusable": reusable, "error": error}


@router.post("/plan/approve")
def approve_plan(req: ApprovePlanRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    """Make ``plan`` the desk's active plan; it steers the next Analyze."""
    import talk_plan
    if req.chat_id or req.draft_id:
        raise HTTPException(status_code=400, detail="This server has no Talk First chats yet; "
                                                    "approve a plan without chat_id")
    try:
        return talk_plan.approve(portfolio_id, req.plan)
    except talk_plan.PlanInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except talk_plan.PlanConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/plan/withdraw")
def withdraw_plan(req: PlanIdRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    """Drop the active plan without a run. 409 when it is not the active plan."""
    import talk_plan
    if not talk_plan.withdraw(portfolio_id, req.plan_id):
        raise HTTPException(status_code=409, detail="That plan is not the desk's active plan.")
    return {"withdrawn": True, "plan_id": req.plan_id}


@router.post("/plan/reactivate")
def reactivate_plan(req: PlanIdRequest, portfolio_id: str = Depends(validate_portfolio_id)):
    """Use the most recently used or withdrawn plan again, for the next Analyze."""
    import talk_plan
    try:
        return talk_plan.reactivate(portfolio_id, req.plan_id)
    except talk_plan.PlanConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
