"""Traces written by a newer build still load (Talk First, Task 1.3).

Phase 2 adds fields to DecisionTrace and AiAllocatorPromptStep. A build rolled
back from Phase 2 must still read the traces Phase 2 wrote."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import decision_trace  # noqa: E402
from decision_trace import (  # noqa: E402
    AiAllocatorPromptStep, ExecuteStep, _step_from_dict, _trace_from_dict,
)


def _prompt_step(**extra):
    return {
        "step_type": "ai_allocator_prompt", "step_name": "prompt",
        "started_at": "2026-12-18T09:00:00", "duration_ms": 5,
        "blocks_included": ["macro"], "prompt_char_count": 10, "prompt_text": "0123456789",
        "candidate_count": 3, "held_count": 1, **extra,
    }


def _trace(**extra):
    return {
        "trace_id": "t1", "portfolio_id": "desk", "portfolio_name": "Desk",
        "analyze_mode": "full", "branch": "ai_driven", "started_at": "2026-12-18T09:00:00",
        "completed_at": "2026-12-18T09:01:00", "duration_ms": 60000,
        "final_summary": {"approved": 1}, "config_snapshot": {}, "steps": [_prompt_step()],
        "execute_step": None, **extra,
    }


def test_trace_with_unknown_top_level_key_loads():
    trace = _trace_from_dict(_trace(steered=True, operator_plan_id="abc"))
    assert trace.trace_id == "t1" and trace.portfolio_id == "desk"
    assert trace.final_summary == {"approved": 1} and trace.duration_ms == 60000
    assert isinstance(trace.steps[0], AiAllocatorPromptStep)


def test_trace_ignores_a_stray_start_time():
    trace = _trace_from_dict(_trace(_start_time=123.0))
    assert trace._start_time == 0.0


def test_step_with_unknown_field_loads():
    step = _step_from_dict(_prompt_step(section_spans={"candidates": [0, 5]},
                                        presented_prices={"ABC": 1.0}))
    assert isinstance(step, AiAllocatorPromptStep)
    assert step.prompt_text == "0123456789" and step.candidate_count == 3


def test_execute_step_with_unknown_field_loads():
    trace = _trace_from_dict(_trace(execute_step={
        "step_type": "execute", "step_name": "execute", "started_at": "2026-12-18T09:02:00",
        "duration_ms": 1, "proposal_ids_processed": ["p1"], "transactions_written": [],
        "drops": [], "attempts": [], "future_field": 1,
    }))
    assert isinstance(trace.execute_step, ExecuteStep)
    assert trace.execute_step.proposal_ids_processed == ["p1"]


def test_round_trip_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(decision_trace, "_DATA_DIR", tmp_path)
    trace = _trace_from_dict(_trace())
    decision_trace.save_trace(trace)
    loaded = decision_trace.load_trace("desk", "t1")
    assert loaded.to_dict() == trace.to_dict()
