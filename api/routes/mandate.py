"""Mandate gate endpoints: the Watchlist panel's summary, the full pass, the
operator's overrides and one-name re-judging, and the first API for core pins.

Thin routes over scripts/mandate_gate.py, which holds the logic.
"""
import json
import logging
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import validate_portfolio_id
from hosted_runtime import tracked_thread

import mandate_gate
import mandate_model
import mandate_store
from portfolio_lock import portfolio_lock

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/portfolios", tags=["mandate"])

_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
GATE_OFF = "Turn the mandate gate on first."
PIN_CONTRADICTS_OUT = "Remove the pin first: a pin and an out override contradict each other."
OUT_CONTRADICTS_PIN = "Clear your out override first: a pin and an out override contradict each other."


def _config(pid: str) -> dict:
    import data_files
    return data_files.load_config(pid)


def _ticker(raw: str) -> str:
    t = str(raw).strip().upper()
    if not _TICKER.match(t):
        raise HTTPException(status_code=400, detail=f"'{raw}' is not a valid ticker")
    return t


def _pass_thread(pid: str) -> None:
    """Run the full pass, then rebuild the board through the normal scan job."""
    try:
        doc = mandate_gate.run_full_pass(pid)
    except mandate_gate.PassRunning:
        return
    except Exception as exc:  # run_full_pass reports failures in its status doc; this is a crash
        logger.error("mandate pass thread for %s crashed: %s", pid, exc)
        return
    try:
        if doc.get("status") == "complete" and mandate_gate.full_pass_exists(pid, doc.get("dna_hash", "")):
            from api.routes.discovery import start_scan
            start_scan(pid)
    except Exception as exc:
        logger.error("mandate pass for %s finished but the rescan did not start: %s", pid, exc)


def start_pass(pid: str) -> Optional[str]:
    """Start a full pass in the background. 'started', or 'running' if one already is."""
    if mandate_store.pass_running(pid):
        return "running"
    tracked_thread(target=_pass_thread, args=(pid,), name=f"mandate-pass-{pid}", daemon=True).start()
    return "started"


@router.get("/{portfolio_id}/mandate")
def get_mandate(portfolio_id: str = Depends(validate_portfolio_id)):
    return mandate_gate.summary(portfolio_id, _config(portfolio_id))


@router.post("/{portfolio_id}/mandate/pass")
def post_mandate_pass(portfolio_id: str = Depends(validate_portfolio_id)):
    config = _config(portfolio_id)
    if mandate_gate.gate_config(config)["mode"] == "off":
        raise HTTPException(status_code=400, detail=GATE_OFF)
    if start_pass(portfolio_id) == "running":
        raise HTTPException(status_code=409, detail="A full pass is already running.")
    return {"status": "running"}


@router.get("/{portfolio_id}/mandate/pass")
def get_mandate_pass(portfolio_id: str = Depends(validate_portfolio_id)):
    return mandate_gate.pass_status(portfolio_id)


class OverrideRequest(BaseModel):
    action: Literal["in", "out", "clear"]
    note: str = Field(default="", max_length=200)


@router.put("/{portfolio_id}/mandate/overrides/{ticker}")
def put_mandate_override(ticker: str, req: OverrideRequest,
                         portfolio_id: str = Depends(validate_portfolio_id)):
    t = _ticker(ticker)
    if req.action == "out" and t in set(mandate_gate._norm_set(mandate_gate._core_tickers(portfolio_id))):
        raise HTTPException(status_code=409, detail=PIN_CONTRADICTS_OUT)
    event = mandate_store.append_override(portfolio_id, t, req.action, req.note)
    if req.action == "clear":
        return {"ticker": t, "override": None}
    return {"ticker": t, "override": {"action": event["action"], "note": event["note"], "at": event["at"]}}


@router.post("/{portfolio_id}/mandate/judge/{ticker}")
def post_mandate_judge(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    t = _ticker(ticker)
    config = _config(portfolio_id)
    cfg = mandate_gate.gate_config(config)
    if cfg["mode"] == "off":
        raise HTTPException(status_code=400, detail=GATE_OFF)
    from metadata_cache import company_facts
    facts = company_facts([t])
    if t not in facts:
        raise HTTPException(status_code=409, detail=f"{t} is waiting for company data; it can be judged after the next data refresh.")
    client = mandate_model.get_client()
    if client is None:
        raise HTTPException(status_code=503, detail=mandate_gate.NO_KEY_MESSAGE)
    run = mandate_gate.judge(portfolio_id, config.get("strategy_dna") or "", [t], client=client, kind="one",
                             max_names=1, max_usd_per_day=cfg["max_usd_per_day"], deadline_s=60,
                             concurrency=1, force=True, facts=facts)
    if run.judged != 1:
        why = "today's budget is used up" if run.stop_reason == "usd_cap" else "the model didn't answer cleanly"
        raise HTTPException(status_code=502, detail=f"{t} couldn't be judged just now ({why}). Try again.")
    row = next((r for r in mandate_gate.summary(portfolio_id, config)["rows"] if r["ticker"] == t), None)
    return {"ticker": t, "row": row}


# ── core pins: the first API for core_watchlist.jsonl ─────────────────────────

def _line_ticker(raw: str) -> Optional[str]:
    """The ticker a core-file line names (dict or bare string), else None."""
    try:
        row = json.loads(raw)
    except ValueError:
        return None
    if isinstance(row, dict) and row.get("ticker"):
        return str(row["ticker"]).strip().upper()
    if isinstance(row, str):
        return row.strip().upper()
    return None


def _write_core_lines(path: Path, lines: list) -> None:
    """Replace the core file atomically. Lines are kept exactly as they were."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write("".join(line + "\n" for line in lines))
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read_core_lines(path: Path) -> list:
    return [l for l in (path.read_text().splitlines() if path.exists() else []) if l.strip()]


@router.put("/{portfolio_id}/core/{ticker}")
def put_core_pin(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    import data_files
    t = _ticker(ticker)
    path = data_files.get_core_watchlist_file(portfolio_id)
    with portfolio_lock(portfolio_id):
        override = mandate_store.load_overrides(portfolio_id).get(t)
        if override and override["action"] == "out":
            raise HTTPException(status_code=409, detail=OUT_CONTRADICTS_PIN)
        lines = _read_core_lines(path)
        if any(_line_ticker(l) == t for l in lines):
            return {"ticker": t, "pinned": True}
        lines.append(json.dumps({"ticker": t, "added": date.today().isoformat(), "source": "dashboard"}))
        _write_core_lines(path, lines)
    return {"ticker": t, "pinned": True}


def _core_via_watchlist(portfolio_id: str, t: str) -> bool:
    import data_files
    path = data_files.get_watchlist_file(portfolio_id)
    try:
        lines = path.read_text().splitlines() if path.exists() else []
    except OSError:
        return False
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if (isinstance(row, dict) and str(row.get("ticker", "")).strip().upper() == t
                and row.get("source") == "CORE" and row.get("status", "ACTIVE") == "ACTIVE"):
            return True
    return False


@router.delete("/{portfolio_id}/core/{ticker}")
def delete_core_pin(ticker: str, portfolio_id: str = Depends(validate_portfolio_id)):
    import data_files
    t = _ticker(ticker)
    path = data_files.get_core_watchlist_file(portfolio_id)
    with portfolio_lock(portfolio_id):
        lines = _read_core_lines(path)
        kept = [l for l in lines if _line_ticker(l) != t]
        if len(kept) != len(lines):
            _write_core_lines(path, kept)
        still = _core_via_watchlist(portfolio_id, t)
    return {"ticker": t, "pinned": False, "still_core_via_watchlist": still}
