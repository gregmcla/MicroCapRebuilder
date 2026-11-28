"""Mission tracker endpoints (scripts/mission.py).

GET is a pure read of the sprint ledger and the books as saved. The only
write here is the operator restart; sprint transitions are written by Analyze.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException

from api.deps import validate_portfolio_id

router = APIRouter(prefix="/api/{portfolio_id}", tags=["mission"])
_log = logging.getLogger(__name__)


@router.get("/mission")
def get_mission(portfolio_id: str = Depends(validate_portfolio_id)):
    """The desk's mission: current sprint, progress and history. Never writes.

    A corrupt ledger answers 200 with status "unavailable", never a 500.
    """
    from mission import read_view
    return read_view(portfolio_id)


@router.post("/mission/restart")
def restart_mission(portfolio_id: str = Depends(validate_portfolio_id)):
    """Start a new sprint at current equity.

    Allowed from a failed sprint, or from a won sprint once the book is flat.
    """
    from mission import MissionRefused, restart
    try:
        return restart(portfolio_id)
    except MissionRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc))
