"""Talk First endpoints (scripts/talk_plan.py).

Plan routes: read the desk's active and reusable plan, approve a plan (by
hand, or from a chat and its draft), withdraw the active one, or use the last
one again. Chat routes: open a chat, read it, poll a turn's thinking, send a
turn, ask for the plan draft. None of them writes config, books, journal or
the mission ledger; a plan steers only the desk's next Analyze, which reads it
in run_unified_analysis.

Plan routes are declared before any ``/{chat_id}`` route so ``/plan`` is never
read as a chat id.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import JSONResponse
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
    kwargs: dict = {}
    if req.draft_id and not req.chat_id:
        raise HTTPException(status_code=400, detail="draft_id needs the chat_id it came from")
    try:
        if req.chat_id:
            import talk_chat
            try:
                kwargs = talk_chat.approval_context(portfolio_id, req.chat_id, req.draft_id, req.plan)
            except talk_chat.ChatNotFound as exc:
                raise HTTPException(status_code=404, detail=str(exc))
        return talk_plan.approve(portfolio_id, req.plan, **kwargs)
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


# ─── Chats (declared after /plan so "plan" is never read as a chat id) ──────

class TurnRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def _chat_errors(fn):
    """Map talk_chat's exceptions to HTTP answers."""
    import talk_chat
    import talk_plan
    try:
        return fn()
    except talk_chat.ChatNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except talk_chat.TalkBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except talk_chat.CeilingReached as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc), "spent_usd": exc.spent_usd,
                                                      "ceiling_usd": exc.ceiling_usd})
    except talk_chat.NoClient as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except talk_chat.PlanDraftInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except talk_plan.PlanConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except talk_plan.PlanInvalid as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except (TimeoutError, ConnectionError) as exc:
        _log.error("talk model call failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"The model call failed: {exc}")
    except Exception as exc:
        if type(exc).__module__.startswith("anthropic"):  # provider errors (APIError and the like)
            _log.error("talk model call failed: %s", exc)
            raise HTTPException(status_code=502, detail=f"The model call failed: {exc}")
        raise


@router.post("")
def start_chat(portfolio_id: str = Depends(validate_portfolio_id)):
    """Open a chat with the desk's PM; freezes the desk context. No model call."""
    import talk_chat
    try:
        return _chat_errors(lambda: talk_chat.start_chat(portfolio_id))
    except HTTPException:
        raise
    except Exception as exc:
        _log.error("talk %s: chat not started, desk context unreadable: %s", portfolio_id, exc)
        raise HTTPException(status_code=500, detail=f"The desk's books could not be read: {exc}")


@router.get("/{chat_id}")
def read_chat(chat_id: str = Path(pattern=_HEX32), portfolio_id: str = Depends(validate_portfolio_id)):
    import talk_chat
    return _chat_errors(lambda: talk_chat.read_chat(portfolio_id, chat_id))


@router.get("/{chat_id}/progress")
def chat_progress(chat_id: str = Path(pattern=_HEX32), portfolio_id: str = Depends(validate_portfolio_id)):
    """The thinking summary of the turn in flight, or ``{"status": "idle"}``."""
    import talk_chat
    return _chat_errors(lambda: talk_chat.read_progress(portfolio_id, chat_id))


@router.post("/{chat_id}/turn")
def chat_turn(req: TurnRequest, chat_id: str = Path(pattern=_HEX32),
              portfolio_id: str = Depends(validate_portfolio_id)):
    """Send Greg's message; answers when the PM has. Poll /progress meanwhile."""
    import talk_chat
    return _chat_errors(lambda: talk_chat.send_turn(portfolio_id, chat_id, req.message))


@router.post("/{chat_id}/plan-draft")
def chat_plan_draft(chat_id: str = Path(pattern=_HEX32), portfolio_id: str = Depends(validate_portfolio_id)):
    """Ask the PM to write the plan from the conversation."""
    import talk_chat
    return _chat_errors(lambda: talk_chat.draft_plan(portfolio_id, chat_id))
