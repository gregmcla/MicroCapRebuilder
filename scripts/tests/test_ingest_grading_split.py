"""The ingest record must be durable before evaluation grading runs.

2026-10-22 incident: on the 4-core VPS the post-write evaluation grading pass
outlasted cron/ingest.sh's 5400 s watchdog. The kill landed before the ingest
record was appended, so a run that had already written fresh bars left no
record, and maintenance_catchup would have re-run the whole ingest every tick.
Evaluation is telemetry and must never change ingest behaviour (AGENTS.md).
"""
import os
import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ingest_daily as ing  # noqa: E402


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(ing, "ingest",
                        lambda: seen.append("ingest") or {"requested": 1, "covered": 1})
    monkeypatch.setattr(ing, "_append_ingest_log", lambda record: seen.append("record"))
    monkeypatch.setattr(ing, "run_post_ingest_grading",
                        lambda: seen.append("grade") or {"cohorts": 0})
    return seen


def test_default_cli_writes_record_before_grading(calls):
    assert ing.main([]) == 0
    assert calls == ["ingest", "record", "grade"]


def test_skip_grading_leaves_grading_to_the_wrapper(calls):
    assert ing.main(["--skip-grading"]) == 0
    assert calls == ["ingest", "record"]


def test_grade_only_never_ingests_or_writes_a_record(calls):
    assert ing.main(["--grade-only"]) == 0
    assert calls == ["grade"]


@pytest.mark.parametrize("argv", [["--grade-only", "--skip-grading"],
                                  ["--grade-only", "--fundamentals-only"],
                                  ["--skip-grading", "--fundamentals-only"]])
def test_modes_are_mutually_exclusive(calls, argv):
    with pytest.raises(SystemExit) as exc:
        ing.main(argv)
    assert exc.value.code == 2
    assert calls == []


def test_ingest_itself_no_longer_grades(tmp_path, monkeypatch):
    import evaluation_runtime
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ing, "_default_fetch_info", lambda t: {})
    monkeypatch.setattr(evaluation_runtime, "grade_after_ingest",
                        lambda *a, **k: pytest.fail("ingest() must not grade"))
    record = ing.ingest(tickers=[])
    assert record["requested"] == 0


def test_grading_failure_never_escapes(monkeypatch):
    import evaluation_runtime

    def boom(*a, **k):
        raise RuntimeError("synthetic grading failure")

    monkeypatch.setattr(evaluation_runtime, "grade_after_ingest", boom)
    assert ing.run_post_ingest_grading()["errors"] >= 1


def test_grade_only_turns_sigterm_into_a_clean_exit(monkeypatch):
    """The wrapper's deadline sends SIGTERM. Raising SystemExit at a bytecode
    boundary lets open ledger appends close whole lines; the default SIGTERM
    action would kill the process wherever it stood."""
    def grade():
        os.kill(os.getpid(), signal.SIGTERM)
        for _ in range(100000):
            pass
        pytest.fail("SIGTERM must interrupt grading")

    monkeypatch.setattr(ing, "run_post_ingest_grading", grade)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        with pytest.raises(SystemExit) as exc:
            ing.main(["--grade-only"])
        assert exc.value.code == 143
    finally:
        signal.signal(signal.SIGTERM, previous)
