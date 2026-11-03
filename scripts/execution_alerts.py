#!/usr/bin/env python3
"""Durable execution alerts a desk's operator has to see.

Two conditions used to be sent only to Telegram: a protective SELL dropped
because its live price failed validation, and a ledger/positions divergence
found right after a fill. They now land in a small per-desk file that
``fleet_status`` reads, so the dashboard shows them as a desk exception and a
dock obligation.

One file per kind (``<desk>/.alert_<kind>.json``), each replaced whole with an
atomic write, so there is no read-modify-write to lose updates. An execute that
finds the condition absent clears the file, so an alert always describes the
desk's latest execute. Nothing here ever raises: telemetry must not block a
fill or fail the response.
"""
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

BLOCKED_SELL = "blocked_sell"
LEDGER_DIVERGENCE = "ledger_divergence"
# Set by capital_preservation.get_preservation_status (analyze and update),
# not by execute; its next clean read clears it.
PRESERVATION_UNREADABLE = "preservation_unreadable"
KINDS = (BLOCKED_SELL, LEDGER_DIVERGENCE, PRESERVATION_UNREADABLE)


def _path(portfolio_id: str, kind: str) -> Path:
    from portfolio_registry import get_portfolio_dir
    return get_portfolio_dir(portfolio_id) / f".alert_{kind}.json"


def set_alert(portfolio_id: Optional[str], kind: str, lines: list) -> None:
    """Record ``lines`` for ``kind`` on the desk; an empty list clears it."""
    if not portfolio_id or kind not in KINDS:
        return
    try:
        path = _path(portfolio_id, kind)
        if not lines:
            path.unlink(missing_ok=True)
            return
        if not path.parent.is_dir():
            return  # never mint a desk directory
        doc = {"at": datetime.now().isoformat(timespec="seconds"),
               "lines": [str(line) for line in lines][:10]}
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(doc, fh)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    except Exception as exc:
        logging.warning("execution alert %s for %s not recorded: %s", kind, portfolio_id, exc)


def read_alert(portfolio_id: str, kind: str) -> Optional[dict]:
    """The desk's current alert of ``kind`` ({at, lines}), or None."""
    try:
        path = _path(portfolio_id, kind)
        if not path.exists():
            return None
    except Exception as exc:
        logging.debug("execution alert %s path unresolved for %s: %s", kind, portfolio_id, exc)
        return None
    try:
        doc = json.loads(path.read_text())
        lines = [str(line) for line in (doc.get("lines") or [])]
        return {"at": doc.get("at"), "lines": lines} if lines else None
    except Exception as exc:
        # The file exists, so an alert was raised; hiding it would read as
        # "no divergence". Show that it could not be read instead.
        logging.warning("execution alert %s unreadable for %s: %s", kind, portfolio_id, exc)
        return {"at": None, "lines": [f"alert file could not be read: {type(exc).__name__}"]}
