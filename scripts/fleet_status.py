#!/usr/bin/env python3
"""Fleet status vector + obligations for the Control Room fleet view (spec §8.2).

Aggregates per-desk operational truth the engine already writes to disk into
two read-only payloads:

  * ``fleet_status_vector()`` — one DeskStatus per registered desk:
    LED, pending-batch count/age, analyzing flag, exception badges, and the
    fleet-wide single pulse (the oldest pending batch).
  * ``fleet_obligations()`` — the dock queue: pending batches (oldest first),
    running analyses, degraded scans, frozen quotes, over-cap desks, a desk
    whose AI was bypassed, protective sells blocked on price validation and a
    ledger divergence found after a fill (the last two are written by
    ``execution_alerts``).

Contract semantics:
  * READ-ONLY. This module never writes, renames, or mkdirs anything — it must
    be safe to poll every 5 seconds.
  * A "pending batch" is a slot file with at least one executable action
    (approved + modified) on a desk that CAN execute. Incubating desks analyze
    without executing, so their slots are research, never an authorization
    obligation — they get the INCUBATING info badge instead.
  * Exactly one desk fleet-wide gets ``pulse=True``: the oldest pending batch.
  * Exception copy must describe the underlying operational condition in
    plain language. The stale-price counter measures consecutive refresh
    failures, not trading sessions.
  * LED mapping: paused/retired → "off"; FALLBACK or LEDGER_DIVERGENCE present
    → "fault"; any other non-info exception → "warn"; incubating (clean) →
    "info"; else "ok".

Every per-desk probe is individually fault-isolated: one desk's unreadable
sidecar degrades that one signal, never the whole vector.
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

# Stable exception codes; display copy may evolve independently.
EXC_SCAN_DEGRADED = "SCAN_DEGRADED"
EXC_OVER_CAP = "OVER_CAP"
EXC_FROZEN_QUOTES = "FROZEN_QUOTES"
EXC_INCUBATING = "INCUBATING"
EXC_FALLBACK = "FALLBACK"
EXC_BLOCKED_SELL = "BLOCKED_SELL"
EXC_LEDGER_DIVERGENCE = "LEDGER_DIVERGENCE"
EXC_PRESERVATION_UNREADABLE = "PRESERVATION_UNREADABLE"

# Holdings with at least this many consecutive failed refreshes are stale
# (same threshold as portfolio_state's stale alerts).
FROZEN_QUOTE_THRESHOLD = 2


def _now() -> datetime:
    return datetime.now()


def _parse_ts(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except ValueError:
        return None


def _age_seconds(value, fallback_path: Optional[Path] = None) -> Optional[float]:
    """Age of an ISO timestamp; falls back to the file's mtime when unparsable."""
    ts = _parse_ts(value)
    if ts is not None:
        return max(0.0, (_now() - ts).total_seconds())
    if fallback_path is not None:
        try:
            return max(0.0, _now().timestamp() - fallback_path.stat().st_mtime)
        except OSError:
            return None
    return None


# ── per-desk probes (each read-only, each fault-isolated) ─────────────────────


def _pending_batches(portfolio_id: str) -> list[dict]:
    """Executable pending slots for one desk, one record per mode."""
    import analysis_service

    batches: list[dict] = []
    for mode in analysis_service.VALID_MODES:
        try:
            slot = analysis_service.pending_proposals(portfolio_id, mode)
            if not slot:
                continue
            executable = list(slot.get("approved") or []) + \
                list(slot.get("modified") or [])
            if not executable:
                continue  # resolved cycle (HOLD / all-vetoed) — nothing to authorize
            counts: dict[str, int] = {}
            for action in executable:
                original = action.get("original") or {}
                action_type = str(original.get("action_type") or "ACTION").upper()
                counts[action_type] = counts.get(action_type, 0) + 1
            age = _age_seconds(
                slot.get("timestamp"),
                fallback_path=analysis_service.slot_path(portfolio_id, mode),
            )
            batches.append({
                "mode": mode,
                "count": len(executable),
                "age_s": age,
                "trace_id": slot.get("trace_id"),
                "counts": counts,
                "validator_rejected": int((slot.get("summary") or {}).get("vetoed") or len(slot.get("vetoed") or [])),
                "sells_fund_buys": {
                    "sells": counts.get("SELL", 0),
                    "buys": counts.get("BUY", 0),
                },
            })
        except Exception as e:
            logging.debug("fleet_status: pending probe failed for %s/%s: %s",
                          portfolio_id, mode, e)
    return batches


def _running_analyses(portfolio_id: str) -> list[dict]:
    import analysis_service
    from analysis_progress import read_progress

    running: list[dict] = []
    for mode in analysis_service.VALID_MODES:
        try:
            doc = read_progress(portfolio_id, mode)
            if not doc or doc.get("status") != "running":
                continue
            stages = doc.get("stages") or []
            running.append({
                "mode": mode,
                "age_s": _age_seconds(doc.get("started_at")),
                "stage": (stages[-1].get("name") if stages else None),
            })
        except Exception as e:
            logging.debug("fleet_status: progress probe failed for %s/%s: %s",
                          portfolio_id, mode, e)
    return running


def _scan_degradation(portfolio_id: str) -> Optional[dict]:
    try:
        import scan_health
        health = scan_health.read(portfolio_id)
        if not health:
            return None
        status = health.get("status")
        degraded = bool(health.get("degraded")) or status in ("degraded", "aborted")
        if not degraded:
            return None
        board = health.get("board_after")
        if board is None:
            board = health.get("watchlist_active")
        return {
            "board": board if board is not None else "?",
            "universe": health.get("universe") if health.get("universe") is not None else "?",
            "reasons": list(health.get("reasons") or []),
            "age_s": _age_seconds(health.get("finished_at") or health.get("at")),
        }
    except Exception as e:
        logging.debug("fleet_status: scan probe failed for %s: %s", portfolio_id, e)
        return None


def _frozen_quotes(portfolio_id: str) -> Optional[dict]:
    try:
        from portfolio_registry import get_portfolio_dir
        path = get_portfolio_dir(portfolio_id) / "stale_prices.json"
        if not path.exists():
            return None
        tracker = json.loads(path.read_text())
        frozen = {}
        for ticker, failures in (tracker or {}).items():
            try:
                count = int(failures)
            except (TypeError, ValueError):
                continue
            if count >= FROZEN_QUOTE_THRESHOLD:
                frozen[str(ticker)] = count
        if not frozen:
            return None
        return {
            "tickers": frozen,
            "count": len(frozen),
            "max_failures": max(frozen.values()),
            "age_s": _age_seconds(None, fallback_path=path),
        }
    except Exception as e:
        logging.debug("fleet_status: stale-quote probe failed for %s: %s",
                      portfolio_id, e)
        return None


def _over_cap(portfolio_id: str) -> Optional[dict]:
    """Position count vs the validated config cap — only when the cap is a
    finite, enforced rail (schema-v5 contract; never inferred from prose)."""
    try:
        from data_files import load_config, get_positions_file
        config = load_config(portfolio_id) or {}
        cap = config.get("max_positions")
        if not config.get("enforce_max_positions"):
            return None
        if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
            return None
        from portfolio_state import _load_csv
        from schema import POSITION_COLUMNS, POSITION_OPTIONAL_COLUMNS
        positions = _load_csv(get_positions_file(portfolio_id), POSITION_COLUMNS,
                              optional=POSITION_OPTIONAL_COLUMNS)
        count = int(len(positions))
        if count <= cap:
            return None
        return {"count": count, "cap": cap}
    except Exception as e:
        logging.debug("fleet_status: over-cap probe failed for %s: %s",
                      portfolio_id, e)
        return None


def _latest_trace_is_fallback(portfolio_id: str) -> bool:
    """True when the desk's most recent decision trace shows the AI path was
    bypassed (an ``ai_allocator_fallback`` step)."""
    try:
        import decision_trace
        ddir = decision_trace._DATA_DIR / portfolio_id / "decisions"
        index = ddir / ".index.jsonl"
        if not index.exists():
            return False
        lines = [ln for ln in index.read_text().splitlines() if ln.strip()]
        if not lines:
            return False
        latest = json.loads(lines[-1])
        trace_id = str(latest.get("trace_id") or "")
        if not trace_id:
            return False
        trace_file = ddir / f"{trace_id}.json"
        if not trace_file.exists():
            return False
        trace = json.loads(trace_file.read_text())
        return any(
            isinstance(step, dict) and step.get("step_type") == "ai_allocator_fallback"
            for step in (trace.get("steps") or [])
        )
    except Exception as e:
        logging.debug("fleet_status: fallback probe failed for %s: %s",
                      portfolio_id, e)
        return False


def _execution_alert(portfolio_id: str, kind: str) -> Optional[dict]:
    """The desk's latest execute alert of ``kind`` ({age_s, lines}), or None."""
    try:
        import execution_alerts
        alert = execution_alerts.read_alert(portfolio_id, kind)
        if not alert:
            return None
        return {"age_s": _age_seconds(alert.get("at")), "lines": alert["lines"]}
    except Exception as e:
        logging.debug("fleet_status: %s probe failed for %s: %s", kind, portfolio_id, e)
        return None


# ── assembly ──────────────────────────────────────────────────────────────────


def _desk_status(meta) -> dict:
    """One DeskStatus. ``pulse`` is stamped later, fleet-wide."""
    desk = {
        "portfolio_id": meta.id,
        "name": meta.name,
        "status": meta.status,
        "led": "off",
        "pending": 0,
        "pending_age_s": None,
        "analyzing": False,
        "exceptions": [],
        "pulse": False,
    }
    if not meta.in_rotation:
        return desk  # paused/retired: out of rotation, LED off, no probing

    exceptions: list[dict] = []

    if _latest_trace_is_fallback(meta.id):
        exceptions.append({
            "code": EXC_FALLBACK,
            "text": "⚠ AI BYPASSED — MECHANICAL FALLBACK",
            "info": False,
        })

    ledger = _execution_alert(meta.id, "ledger_divergence")
    if ledger:
        exceptions.append({
            "code": EXC_LEDGER_DIVERGENCE,
            "text": "⚠ LEDGER DIVERGENCE — RECONCILE THE BOOKS",
            "info": False,
        })

    blocked = _execution_alert(meta.id, "blocked_sell")
    if blocked:
        exceptions.append({
            "code": EXC_BLOCKED_SELL,
            "text": f"⚠ {len(blocked['lines'])} SELL BLOCKED ON PRICE CHECK",
            "info": False,
        })

    preservation = _execution_alert(meta.id, "preservation_unreadable")
    if preservation:
        exceptions.append({
            "code": EXC_PRESERVATION_UNREADABLE,
            "text": "⚠ CAPITAL PRESERVATION UNREADABLE — RULES SKIPPED",
            "info": False,
        })

    scan = _scan_degradation(meta.id)
    if scan:
        exceptions.append({
            "code": EXC_SCAN_DEGRADED,
            "text": f"⚠ SCAN DEGRADED · {scan['board']}/{scan['universe']}",
            "info": False,
        })

    over = _over_cap(meta.id)
    if over:
        exceptions.append({
            "code": EXC_OVER_CAP,
            "text": f"⚠ OVER CAP {over['count']}>{over['cap']} · REDUCE-ONLY",
            "info": False,
        })

    frozen = _frozen_quotes(meta.id)
    if frozen:
        position_word = "POSITION" if frozen["count"] == 1 else "POSITIONS"
        exceptions.append({
            "code": EXC_FROZEN_QUOTES,
            "text": f"{frozen['count']} {position_word} USING STALE PRICES",
            "info": False,
        })

    if meta.status == "incubating":
        exceptions.append({
            "code": EXC_INCUBATING,
            "text": "INCUBATING — CANNOT EXECUTE",
            "info": True,
        })

    # Pending batches are authorization obligations — only meaningful on a
    # desk that can execute. Incubating slots are analyze-only research.
    if meta.can_execute:
        batches = _pending_batches(meta.id)
        desk["pending"] = sum(b["count"] for b in batches)
        ages = [b["age_s"] for b in batches if b["age_s"] is not None]
        desk["pending_age_s"] = max(ages) if ages else None

    desk["analyzing"] = bool(_running_analyses(meta.id))
    desk["exceptions"] = exceptions

    codes = {e["code"] for e in exceptions}
    warn_codes = {e["code"] for e in exceptions if not e["info"]}
    if EXC_FALLBACK in codes or EXC_LEDGER_DIVERGENCE in codes:
        desk["led"] = "fault"
    elif warn_codes:
        desk["led"] = "warn"
    elif meta.status == "incubating":
        desk["led"] = "info"
    else:
        desk["led"] = "ok"
    return desk


def fleet_status_vector() -> dict:
    """{generated_at, desks: [DeskStatus]} in registry order."""
    from portfolio_registry import list_portfolios

    desks = [_desk_status(meta) for meta in list_portfolios(active_only=False)]

    # Exactly one pulse fleet-wide: the oldest pending batch.
    oldest = None
    for desk in desks:
        if desk["pending"] > 0 and desk["pending_age_s"] is not None:
            if oldest is None or desk["pending_age_s"] > oldest["pending_age_s"]:
                oldest = desk
    if oldest is not None:
        oldest["pulse"] = True

    return {
        "generated_at": _now().isoformat(timespec="seconds"),
        "desks": desks,
    }


def fleet_obligations() -> dict:
    """{generated_at, items: [Obligation]}.

    Pending batches sort first, oldest first (they carry the pulse and the
    AWAIT-YOU badge); the remaining kinds follow, oldest first.
    """
    from portfolio_registry import list_portfolios

    items: list[dict] = []
    for meta in list_portfolios(active_only=False):
        if not meta.in_rotation:
            continue

        if meta.can_execute:
            for batch in _pending_batches(meta.id):
                buys = batch["sells_fund_buys"]["buys"]
                sells = batch["sells_fund_buys"]["sells"]
                # Terminology Contract (2026-07-30): actionable proposals are
                # "proposed trades" awaiting review — never "open decisions".
                items.append({
                    "kind": "pending_batch",
                    "portfolio_id": meta.id,
                    "name": meta.name,
                    "age_s": batch["age_s"],
                    "headline": (
                        f"{str(meta.name).upper()} · {batch['count']} "
                        f"proposed trades — undecided"
                    ),
                    "detail": (
                        f"{sells} sells fund {buys} buys · "
                        f"{batch['validator_rejected']} validator-rejected"
                    ),
                    "batch": {
                        "counts": batch["counts"],
                        "validator_rejected": batch["validator_rejected"],
                        "mode": batch["mode"],
                        "trace_id": batch["trace_id"],
                        "sells_fund_buys": batch["sells_fund_buys"],
                    },
                })

        for run in _running_analyses(meta.id):
            items.append({
                "kind": "analysis_running",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": run["age_s"],
                "headline": "ANALYSIS RUNNING",
                "detail": (
                    f"mode {run['mode']}"
                    + (f" · stage {run['stage']}" if run.get("stage") else "")
                ),
            })

        if _latest_trace_is_fallback(meta.id):
            items.append({
                "kind": "ai_bypassed",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": 0.0,
                "headline": "AI BYPASSED — MECHANICAL FALLBACK",
                "detail": "Buys were dropped; only stop-loss sells ran. Fix the AI path.",
            })

        ledger = _execution_alert(meta.id, "ledger_divergence")
        if ledger:
            items.append({
                "kind": "ledger_divergence",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": ledger["age_s"],
                "headline": "LEDGER DIVERGENCE AFTER A FILL",
                "detail": "Books need manual reconciliation: " + "; ".join(ledger["lines"][:3]),
            })

        blocked = _execution_alert(meta.id, "blocked_sell")
        if blocked:
            items.append({
                "kind": "blocked_sell",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": blocked["age_s"],
                "headline": f"{len(blocked['lines'])} SELL BLOCKED ON PRICE CHECK",
                "detail": "Handle manually if protective: " + "; ".join(blocked["lines"][:3]),
            })

        preservation = _execution_alert(meta.id, "preservation_unreadable")
        if preservation:
            items.append({
                "kind": "preservation_unreadable",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": preservation["age_s"],
                "headline": "CAPITAL PRESERVATION STATUS UNREADABLE",
                "detail": "No buy halt, size cut or stop tightening applied: "
                          + "; ".join(preservation["lines"][:3]),
            })

        scan = _scan_degradation(meta.id)
        if scan:
            items.append({
                "kind": "degraded_scan",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": scan["age_s"],
                "headline": f"SCAN DEGRADED · {scan['board']}/{scan['universe']}",
                "detail": "; ".join(str(r) for r in scan["reasons"]) or "scan degraded",
            })

        frozen = _frozen_quotes(meta.id)
        if frozen:
            tickers = ", ".join(sorted(frozen["tickers"]))
            position_word = "POSITION" if frozen["count"] == 1 else "POSITIONS"
            items.append({
                "kind": "frozen_quotes",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": frozen["age_s"],
                "headline": f"{frozen['count']} {position_word} USING STALE PRICES",
                "detail": (
                    f"{tickers} · longest failed refresh streak: "
                    f"{frozen['max_failures']}"
                ),
            })

        over = _over_cap(meta.id)
        if over:
            items.append({
                "kind": "over_cap",
                "portfolio_id": meta.id,
                "name": meta.name,
                "age_s": 0.0,
                "headline": f"OVER CAP {over['count']}>{over['cap']}",
                "detail": "REDUCE-ONLY until the book is back under its cap",
            })

    def _sort_key(item: dict):
        kind_rank = 0 if item["kind"] == "pending_batch" else 1
        age = item["age_s"] if item["age_s"] is not None else -1.0
        return (kind_rank, -age)

    items.sort(key=_sort_key)
    return {
        "generated_at": _now().isoformat(timespec="seconds"),
        "items": items,
    }
