#!/usr/bin/env python3
"""System event feed for the Control Room ribbon (spec §8.6, plan task 1.3).

Aggregates append-only operational records the engine already writes into one
newest-first feed:

  ANALYZE  per-desk ``decisions/.index.jsonl`` (one line per analyze cycle)
  EXECUTE  the ``execute_step`` attached to recent decision traces
  SCAN     per-desk ``.scan_health_history.jsonl`` (Scan Contract verdicts)
  BOOKS    ``data/pipeline_status/{portfolio_id}.json`` execution records
  MAINT    ``data/pipeline_status/maintenance_catchup.json``

Contract semantics:
  * READ-ONLY — never creates directories or files; safe to poll every 15s.
  * ``Event = {ts, kind, level: ok|warn|fault, portfolio_id, text, meta}``.
    ``portfolio_id`` is None for fleet-level records (MAINT).
  * Newest first; ``since_iso`` keeps only events strictly after that
    timestamp; ``limit`` caps the result AFTER sorting.
  * A malformed line/file degrades that one event source, never the feed.
  * User-facing ``text`` follows the Terminology Contract (2026-07-30):
    "portfolio" as the entity noun, "proposed trades" for actionable
    proposals — machine identifiers stay in ``meta``.

Paths resolve per call from ``MCR_DATA_DIR`` (scan_health pattern), so tests
are hermetic via the env var alone.
"""
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

DEFAULT_LIMIT = 60
MAX_LIMIT = 200
# Execute probes load full trace files (they carry inline prompts); bound the
# per-desk cost so the feed stays cheap under polling.
TRACE_PROBES_PER_DESK = 20


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _portfolios_dir() -> Path:
    return _data_dir() / "portfolios"


def _pipeline_status_dir() -> Path:
    return _data_dir() / "pipeline_status"


def _parse_ts(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        # Naive comparison basis: producers mix naive and tz-aware stamps;
        # ordering only needs a consistent single axis.
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except ValueError:
        return None


def _jsonl_rows(path: Path, tail: int) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    try:
        lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
    except OSError as e:
        logging.debug("system_events: unreadable %s: %s", path, e)
        return []
    for line in lines[-max(1, tail):]:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _analyze_events(portfolio_id: str, ddir: Path, tail: int) -> list[dict]:
    events = []
    for row in _jsonl_rows(ddir / ".index.jsonl", tail):
        proposed = int(row.get("approved") or 0) + int(row.get("modified") or 0)
        vetoed = int(row.get("vetoed") or 0)
        events.append({
            "ts": row.get("timestamp"),
            "kind": "ANALYZE",
            "level": "ok",
            "portfolio_id": portfolio_id,
            "text": (
                f"ANALYZE {str(portfolio_id).upper()} · {proposed} proposed "
                f"trades · {vetoed} validator-rejected"
            ),
            "meta": {
                "trace_id": row.get("trace_id"),
                "mode": row.get("mode"),
                "approved": row.get("approved"),
                "modified": row.get("modified"),
                "vetoed": vetoed,
            },
        })
    return events


def _execute_events(portfolio_id: str, ddir: Path) -> list[dict]:
    events = []
    for row in _jsonl_rows(ddir / ".index.jsonl", TRACE_PROBES_PER_DESK):
        trace_id = str(row.get("trace_id") or "")
        if not trace_id:
            continue
        trace_file = ddir / f"{trace_id}.json"
        if not trace_file.exists():
            continue
        try:
            trace = json.loads(trace_file.read_text())
        except (OSError, json.JSONDecodeError) as e:
            logging.debug("system_events: unreadable trace %s: %s", trace_file, e)
            continue
        step = trace.get("execute_step")
        if not isinstance(step, dict):
            continue
        transactions = len(step.get("transactions_written") or [])
        drops = len(step.get("drops") or [])
        disposition = (trace.get("disposition") or {}).get("state") or (
            "filled" if transactions else "dropped"
        )
        events.append({
            "ts": step.get("started_at") or trace.get("completed_at"),
            "kind": "EXECUTE",
            "level": "ok" if transactions else "warn",
            "portfolio_id": portfolio_id,
            "text": (
                f"EXECUTE {str(portfolio_id).upper()} · {transactions} filled "
                f"· {drops} dropped"
            ),
            "meta": {
                "trace_id": trace_id,
                "transactions": transactions,
                "drops": drops,
                "disposition": disposition,
            },
        })
    return events


def _scan_events(portfolio_id: str, desk_dir: Path, tail: int) -> list[dict]:
    events = []
    for row in _jsonl_rows(desk_dir / ".scan_health_history.jsonl", tail):
        status = row.get("status") or ("degraded" if row.get("degraded") else "healthy")
        if status == "aborted":
            level = "fault"
        elif row.get("degraded"):
            level = "warn"
        else:
            level = "ok"
        covered = row.get("bars_covered")
        universe = row.get("universe")
        coverage = (
            f" · coverage {covered}/{universe}"
            if covered is not None and universe else ""
        )
        events.append({
            "ts": row.get("finished_at"),
            "kind": "SCAN",
            "level": level,
            "portfolio_id": portfolio_id,
            "text": (
                f"SCAN {str(portfolio_id).upper()} · {status}{coverage} "
                f"· board {row.get('board_after')}"
            ),
            "meta": {
                "status": status,
                "universe": universe,
                "bars_covered": covered,
                "board_after": row.get("board_after"),
                "elapsed_seconds": row.get("elapsed_seconds"),
                "warnings": list(row.get("warnings") or []),
            },
        })
    return events


def _pipeline_events() -> list[dict]:
    status_dir = _pipeline_status_dir()
    if not status_dir.exists():
        return []
    events = []
    for path in sorted(status_dir.glob("*.json")):
        try:
            doc = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as e:
            logging.debug("system_events: unreadable %s: %s", path, e)
            continue
        if not isinstance(doc, dict):
            continue
        if path.name == "maintenance_catchup.json":
            status = str(doc.get("status") or "unknown")
            level = "ok" if status in ("ok", "complete", "success") else "warn"
            events.append({
                "ts": doc.get("finished_at") or doc.get("started_at"),
                "kind": "MAINT",
                "level": level,
                "portfolio_id": None,
                "text": f"MAINT · maintenance catch-up {status}",
                "meta": {"status": status, "tasks": len(doc.get("tasks") or [])},
            })
            continue
        portfolio_id = doc.get("portfolio_id")
        if not portfolio_id:
            continue
        proposed = doc.get("proposed") or {}
        executed = doc.get("executed") or {}
        anomaly = (
            doc.get("ai_mode") == "mechanical_fallback"
            or (int(proposed.get("buys") or 0) > 0
                and int(executed.get("buys") or 0) == 0)
        )
        events.append({
            "ts": doc.get("timestamp"),
            "kind": "BOOKS",
            "level": "warn" if anomaly else "ok",
            "portfolio_id": portfolio_id,
            "text": (
                f"BOOKS {str(portfolio_id).upper()} · executed "
                f"{executed.get('buys', 0)} buys / {executed.get('sells', 0)} "
                f"sells of {proposed.get('buys', 0)}/{proposed.get('sells', 0)} proposed"
            ),
            "meta": {
                "ai_mode": doc.get("ai_mode"),
                "proposed": proposed,
                "executed": executed,
                "dropped": len(doc.get("dropped") or []),
            },
        })
    return events


def recent_events(since_iso: Optional[str] = None,
                  limit: int = DEFAULT_LIMIT) -> list[dict]:
    """Newest-first system events across the fleet. See module docstring."""
    try:
        limit = max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError):
        limit = DEFAULT_LIMIT

    events: list[dict] = []
    try:
        from portfolio_registry import list_portfolios
        roster = list_portfolios(active_only=False)
    except Exception as e:
        logging.warning("system_events: registry unavailable: %s", e)
        roster = []

    for meta in roster:
        portfolio_id = meta.id
        desk_dir = _portfolios_dir() / portfolio_id
        ddir = desk_dir / "decisions"
        try:
            events.extend(_analyze_events(portfolio_id, ddir, limit))
            events.extend(_execute_events(portfolio_id, ddir))
            events.extend(_scan_events(portfolio_id, desk_dir, limit))
        except Exception as e:
            logging.debug("system_events: desk %s probe failed: %s", portfolio_id, e)

    try:
        events.extend(_pipeline_events())
    except Exception as e:
        logging.debug("system_events: pipeline status probe failed: %s", e)

    since_dt = _parse_ts(since_iso)
    if since_dt is not None:
        events = [
            e for e in events
            if (_parse_ts(e.get("ts")) or datetime.min) > since_dt
        ]

    events.sort(key=lambda e: _parse_ts(e.get("ts")) or datetime.min, reverse=True)
    return events[:limit]
