"""Fleet-level Control Room endpoints — thin shims over scripts/fleet_status.

Read-only aggregation across all registered desks (status vector + dock
obligations). No business logic here; the shapes are owned by
scripts/fleet_status.py. Included in api/main.py BEFORE the
/api/{portfolio_id}-scoped routers so /api/fleet/* can never be captured as a
portfolio_id.
"""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/fleet")


@router.get("/status-vector")
def status_vector():
    """Per-desk LED/pending/analyzing/exception vector with the fleet pulse."""
    from fleet_status import fleet_status_vector
    try:
        return fleet_status_vector()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/obligations")
def obligations():
    """The dock queue: pending batches (oldest first) + operational obligations."""
    from fleet_status import fleet_obligations
    try:
        return fleet_obligations()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
