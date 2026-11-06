#!/usr/bin/env python3
"""The operator approves or demotes a desk's lessons.

Greg, 2026-11-06: no lesson had ever cleared the evidence bar for promotion, so
none reached a PM. He wants to judge them himself: an approved lesson goes in this
desk's PM brief while Memory is on, and a demoted one comes back out.

This doesn't touch ledger-bound promotion or a lesson's state (see
``learning_state.operator_approval_is_valid``). Nothing changes until someone
clicks, and every decision is appended to lesson_decisions.jsonl in the desk.
"""
import json
import os
from datetime import datetime, timezone
from typing import Any, Optional

from learning_state import (
    OPERATOR_APPROVAL_KEY,
    LearningState,
    dna_fingerprint,
    lesson_claim_fingerprint,
    observation_is_live,
    observation_state,
    operator_approval_is_valid,
)
from reflection import _atomic_write_json, _learning_lock, _obs_file, _read_json_file, read_observations

DECISIONS_FILE = "lesson_decisions.jsonl"
APPROVER = "operator"


class LessonDecisionRefused(ValueError):
    """The decision can't apply to this lesson as it stands."""


class LessonNotFound(LookupError):
    pass


def _desk_config(portfolio_id: str) -> dict:
    return json.loads((_obs_file(portfolio_id).parent / "config.json").read_text())


def _status(lesson: dict, dna_id: str) -> str:
    if operator_approval_is_valid(lesson, target_dna_id=dna_id):
        return "approved"
    if observation_is_live(lesson, target_dna_id=dna_id, allow_cross_dna=False):
        return "promoted"
    if observation_state(lesson) is LearningState.RETIRED:
        return "retired"
    if OPERATOR_APPROVAL_KEY in lesson:
        return "lapsed"  # Approved, but the DNA or the wording has changed since.
    return "not_approved"


def lessons_view(portfolio_id: str) -> dict[str, Any]:
    """Everything the Learning view shows, approved first, then best evidence."""
    config = _desk_config(portfolio_id)
    dna_id = dna_fingerprint(config)
    rows = []
    for lesson in read_observations(portfolio_id):
        rows.append({
            "id": lesson.get("id"),
            "claim": lesson.get("claim") or "",
            "status": _status(lesson, dna_id),
            "regime": lesson.get("regime"),
            "sample_size": lesson.get("sample_size"),
            "win_rate": lesson.get("win_rate"),
            "checked_against_ledger": lesson.get("stats_source") == "ledger",
            "first_seen": lesson.get("first_seen"),
            "earlier_dna": bool(lesson.get("source_dna_id")) and lesson.get("source_dna_id") != dna_id,
            "retirement_proposed": bool(lesson.get("retirement_proposed_at")),
        })
    order = {"approved": 0, "promoted": 1, "lapsed": 2, "not_approved": 3, "retired": 4}
    rows.sort(key=lambda r: (order[r["status"]], not r["checked_against_ledger"], -(r["sample_size"] or 0)))
    return {
        "memory_enabled": config.get("memory_enabled", True) is not False,
        "reach_pm": sum(1 for r in rows if r["status"] in ("approved", "promoted")),
        "lessons": rows,
    }


def decide_lesson(portfolio_id: str, lesson_id: str, decision: str,
                  now: Optional[str] = None) -> dict[str, Any]:
    """Approve or demote one lesson. Raises for an unknown id or a refused change."""
    if decision not in ("approve", "demote"):
        raise LessonDecisionRefused("Decision must be approve or demote.")
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    dna_id = dna_fingerprint(_desk_config(portfolio_id))
    path = _obs_file(portfolio_id)
    with _learning_lock(portfolio_id):
        doc = _read_json_file(path, {"observations": []})
        lessons = list(doc.get("observations") or [])
        lesson = next((o for o in lessons if o.get("id") == lesson_id), None)
        if lesson is None:
            raise LessonNotFound(lesson_id)
        if observation_state(lesson) is LearningState.RETIRED:
            raise LessonDecisionRefused("This lesson is retired.")
        if decision == "approve":
            lesson[OPERATOR_APPROVAL_KEY] = {
                "approved_by": APPROVER,
                "approved_at": now,
                "dna_id": dna_id,
                "claim_sha256": lesson_claim_fingerprint(lesson),
            }
        else:
            if OPERATOR_APPROVAL_KEY not in lesson:
                raise LessonDecisionRefused(
                    "Only a lesson approved here can be demoted. A promoted lesson's "
                    "state belongs to its evidence record.")
            lesson.pop(OPERATOR_APPROVAL_KEY)
        doc["observations"] = lessons
        doc["updated"] = now
        _atomic_write_json(path, doc)
        with open(path.parent / DECISIONS_FILE, "a", encoding="utf-8") as log:
            log.write(json.dumps({
                "at": now, "lesson_id": lesson_id, "decision": decision, "by": APPROVER,
                "dna_id": dna_id, "claim": lesson.get("claim") or "",
            }) + "\n")
            log.flush()
            os.fsync(log.fileno())
    return {"lesson_id": lesson_id, "status": _status(lesson, dna_id)}
