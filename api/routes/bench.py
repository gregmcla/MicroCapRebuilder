"""Shadow bench endpoints — the counterfactual record, read-only."""
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from api.deps import serialize, validate_portfolio_id

router = APIRouter(prefix="/api/{portfolio_id}", tags=["bench"])

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


@router.get("/shadow-bench")
def get_shadow_bench(
    portfolio_id: str = Depends(validate_portfolio_id),
    refresh: bool = Query(default=False, description="Recompute now instead of serving the last report"),
):
    """The desk's shadow-bench report: menu / proposed / unbought cohorts vs SPY
    at 5/10/20 trading-day horizons, priced from what the PM actually saw."""
    if refresh:
        try:
            from shadow_bench import run_bench
            return serialize(run_bench(portfolio_id))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    f = DATA_DIR / "portfolios" / portfolio_id / "shadow_bench.json"
    if not f.exists():
        raise HTTPException(status_code=404, detail="No bench report yet — run `mcr bench` or pass ?refresh=true")
    try:
        return serialize(json.loads(f.read_text()))
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=500, detail=f"bench report unreadable: {e}")


@router.get("/factor-efficacy")
def get_factor_efficacy(
    portfolio_id: str = Depends(validate_portfolio_id),
    refresh: bool = Query(default=False, description="Recompute now instead of serving the last report"),
):
    """Measured per-factor information coefficient against forward
    benchmark-relative returns. INVERTED means high scorers on that factor
    underperformed low ones — and any candidate gate on it is suspended."""
    if refresh:
        try:
            from factor_efficacy import compute_efficacy
            return serialize(compute_efficacy(portfolio_id))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    f = DATA_DIR / "portfolios" / portfolio_id / "factor_efficacy.json"
    if not f.exists():
        raise HTTPException(
            status_code=404,
            detail="No efficacy report yet — run `mcr factors --refresh` or pass ?refresh=true",
        )
    try:
        return serialize(json.loads(f.read_text()))
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=500, detail=f"efficacy report unreadable: {e}")
