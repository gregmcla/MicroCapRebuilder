"""What-if grading, switched back on (2026-12): benchmark bars arrive late.

Covers the append-only supersession of an earlier MISSING_BENCHMARK_BARS outcome
once the benchmark's bars exist, the bounded-memory structure of the grading pass
(bars read once per symbol, outcomes appended in batches) and the governance
boundary: grading appends outcome evidence only and promotes nothing.
"""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

import evaluation_runtime as runtime
import learning_state
import market_store
from evaluation_ledger import EventType, ledger_path, read_events, verify_ledger

DECISION = "2026-07-24T14:00:00+00:00"
SESSIONS = ["2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30", "2026-07-31", "2026-08-03"]


def _record_cycle(trace_id="trace-a", tickers=("AAA",), benchmark="^GSPC", pid="desk"):
    state = SimpleNamespace(
        portfolio_id=pid, positions=pd.DataFrame(), cash=0.0, total_equity=0.0,
        config={"benchmark_symbol": benchmark}, regime_analysis=None,
    )
    trace = SimpleNamespace(trace_id=trace_id, started_at=DECISION, branch="ai_driven")
    assert runtime.record_cycle_open(state, trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id=pid, trace_id=trace_id, occurred_at=DECISION,
        input_tickers=list(tickers),
        scored_candidates=[{"ticker": t, "composite_score": 70} for t in tickers],
        gate_outcomes=[{"ticker": t, "passed": False, "reason_codes": ["COMPOSITE_BELOW_MIN"]}
                       for t in tickers],
        survivors=[],
    )


def _bars(symbols, sessions):
    rows = []
    for symbol in symbols:
        for index, day in enumerate(sessions):
            price = 100.0 + index
            rows.append({
                "ticker": symbol, "date": day, "open": price, "high": price + 1,
                "low": price - 1, "close": price + 0.5, "adj_close": price + 0.5,
                "volume": 100, "dividend": 0, "split_factor": 1, "source": "fixture",
                "ingested_at": pd.Timestamp("2026-08-04"),
            })
    market_store.write_bars(pd.DataFrame(rows))


def _outcomes(pid="desk"):
    return [
        event for event in read_events(ledger_path(pid), verify=True)
        if event.event_type == EventType.COUNTERFACTUAL_OUTCOME.value
    ]


def test_missing_benchmark_outcome_is_superseded_by_append_only_revision(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle()

    # Only the stock has bars: the benchmark (^GSPC) was never ingested.
    _bars(["AAA"], SESSIONS[:2])
    first = runtime.grade_after_ingest(horizons=(1, 5))
    assert first["errors"] == 0
    missing = _outcomes()
    assert {event.payload["status"] for event in missing} == {"MISSING_BENCHMARK_BARS"}
    assert {event.payload["horizon_sessions"] for event in missing} == {1, 5}
    before_bytes = ledger_path("desk").read_bytes()
    before_ids = {event.event_id for event in missing}

    # The benchmark's bars arrive; five sessions are not yet mature for 5d.
    _bars(["^GSPC"], SESSIONS[:2])
    second = runtime.grade_after_ingest(horizons=(1, 5))
    assert second["errors"] == 0
    after = _outcomes()
    # History is untouched: the old bytes are an exact prefix of the new ledger.
    assert ledger_path("desk").read_bytes().startswith(before_bytes)
    assert verify_ledger(ledger_path("desk")).ok
    revisions = {event.event_id: event for event in after if event.event_id not in before_ids}
    assert len(after) == len(missing) * 2 and len(revisions) == len(missing)
    one_day = next(e for e in revisions.values() if e.payload["horizon_sessions"] == 1)
    assert one_day.payload["status"] == "GRADED"
    assert one_day.payload["alpha_pct"] is not None
    assert one_day.payload["benchmark_symbol"] == "^GSPC"
    # It names the earlier fact it supersedes, and reuses no earlier event ID.
    assert one_day.payload["supersedes_revision_id"] in before_ids
    assert one_day.event_id not in before_ids
    five_day = next(e for e in revisions.values() if e.payload["horizon_sessions"] == 5)
    assert five_day.payload["status"] == "HORIZON_NOT_MATURE"

    # The same night again changes nothing, whether the outcome is terminal or not mature.
    assert runtime.grade_after_ingest(horizons=(1, 5))["outcome_attempts"] == 0

    # More sessions mature the 5d horizon: one more appended revision, 1d stays terminal.
    _bars(["AAA", "^GSPC"], SESSIONS)
    third = runtime.grade_after_ingest(horizons=(1, 5))
    assert third["errors"] == 0 and third["outcome_attempts"] == 1
    final = _outcomes()
    assert len(final) == len(after) + 1
    mature = [e for e in final if e.payload["horizon_sessions"] == 5][-1]
    assert mature.payload["status"] == "GRADED"
    assert mature.payload["supersedes_revision_id"] == five_day.payload["revision_id"]
    assert len({event.event_id for event in final}) == len(final)
    assert verify_ledger(ledger_path("desk")).ok
    assert runtime.grade_after_ingest(horizons=(1, 5))["outcome_attempts"] == 0


def test_graded_outcome_is_never_recomputed_when_bars_are_restated(monkeypatch, tmp_path):
    """A graded outcome is terminal: a later restated price cannot reopen it or
    abort the desk's pass (the grader rejects conflicting graded revisions)."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle()
    _bars(["AAA", "^GSPC"], SESSIONS)
    assert runtime.grade_after_ingest(horizons=(1,))["errors"] == 0
    graded = _outcomes()
    assert [e.payload["status"] for e in graded] == ["GRADED"]

    restated = pd.DataFrame([{
        "ticker": "AAA", "date": SESSIONS[0], "open": 90.0, "high": 95.0, "low": 85.0,
        "close": 91.0, "adj_close": 91.0, "volume": 100, "dividend": 0, "split_factor": 1,
        "source": "fixture", "ingested_at": pd.Timestamp("2026-08-05"),
    }])
    market_store.write_bars(restated)
    summary = runtime.grade_after_ingest(horizons=(1,))
    assert summary["errors"] == 0 and summary["outcome_attempts"] == 0
    assert [e.event_id for e in _outcomes()] == [e.event_id for e in graded]


def test_grading_batches_appends_and_reads_each_symbol_once(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    tickers = ["AAA", "BBB", "CCC"]
    for number in range(3):
        _record_cycle(trace_id=f"trace-{number}", tickers=tickers)
    _bars([*tickers, "^GSPC"], SESSIONS)

    batches = []
    real_append = runtime.append_events
    monkeypatch.setattr(runtime, "append_events",
                        lambda drafts, *, path: (batches.append(len(drafts)), real_append(drafts, path=path))[1])
    reads = []
    real_read = market_store.read_bars
    monkeypatch.setattr(market_store, "read_bars",
                        lambda **kwargs: (reads.append(sorted(kwargs["tickers"])), real_read(**kwargs))[1])
    monkeypatch.setattr(runtime, "_GRADING_FLUSH_EVENTS", 4)

    summary = runtime.grade_after_ingest(horizons=(1, 5))
    assert summary["errors"] == 0
    expected = 3 * len(tickers) * 2
    assert summary["outcomes"] == expected == sum(batches)
    assert max(batches) <= 4 and len(batches) > 1
    # Three traces share one board: its symbols are read from the store once.
    assert sorted(symbol for call in reads for symbol in call) == sorted([*tickers, "^GSPC"])
    assert len(_outcomes()) == expected
    assert verify_ledger(ledger_path("desk")).ok


def test_a_failed_batch_is_loud_counted_and_retried_next_pass(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle(tickers=["AAA", "BBB"])
    _bars(["AAA", "BBB", "^GSPC"], SESSIONS)
    real_append = runtime.append_events

    def broken(drafts, *, path):
        raise OSError("disk full")

    monkeypatch.setattr(runtime, "append_events", broken)
    caplog.set_level("ERROR")
    failed = runtime.grade_after_ingest(horizons=(1,))
    assert failed["errors"] == 1 and failed["outcomes"] == 0
    assert "EVALUATION TELEMETRY FAILURE" in caplog.text
    assert _outcomes() == []

    monkeypatch.setattr(runtime, "append_events", real_append)
    retry = runtime.grade_after_ingest(horizons=(1,))
    assert retry["errors"] == 0 and retry["outcomes"] == 2


def test_one_desks_bad_ledger_does_not_stop_the_others(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle(pid="alpha", trace_id="trace-alpha")
    _record_cycle(pid="beta", trace_id="trace-beta")
    _bars(["AAA", "^GSPC"], SESSIONS)
    broken = ledger_path("alpha")
    broken.write_bytes(broken.read_bytes().replace(b"CYCLE_OPENED", b"CYCLE_OPENEX", 1))
    caplog.set_level("ERROR")
    summary = runtime.grade_after_ingest(horizons=(1,))
    assert summary["errors"] == 1
    assert "portfolio=alpha" in caplog.text
    assert [e.payload["status"] for e in _outcomes("beta")] == ["GRADED"]


def test_grading_appends_outcome_evidence_only_and_promotes_nothing(monkeypatch, tmp_path):
    """Turning grading on must not let anything reach a PM prompt: only
    COUNTERFACTUAL_OUTCOME facts are appended, and a lesson whose state string
    says PROMOTED stays inert without its immutable, operator-approved event."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle()
    types_before = {e.event_type for e in read_events(ledger_path("desk"), verify=True)}
    _bars(["AAA", "^GSPC"], SESSIONS)
    assert runtime.grade_after_ingest(horizons=(1, 5))["errors"] == 0
    events = read_events(ledger_path("desk"), verify=True)
    new_types = {e.event_type for e in events} - types_before
    assert new_types == {EventType.COUNTERFACTUAL_OUTCOME.value}
    assert not any(e.event_type == EventType.PROMOTION_EVIDENCE.value for e in events)

    config = {"starting_capital": 1000}
    (tmp_path / "portfolios" / "desk").mkdir(parents=True, exist_ok=True)
    lesson = {
        "id": "h1", "state": "PROMOTED", "claim": "buy dips",
        "source_portfolio_id": "desk", "source_dna_id": learning_state.dna_fingerprint(config),
        "stats_source": "ledger",
    }
    assert learning_state.observation_is_live(
        lesson, target_dna_id=lesson["source_dna_id"], root=tmp_path) is False
    lesson["promotion_authorization"] = {"approved_by": "claude", "portfolio_id": "desk"}
    assert learning_state.observation_is_live(
        lesson, target_dna_id=lesson["source_dna_id"], root=tmp_path) is False


@pytest.mark.parametrize("flush", [1, 3, 10_000])
def test_batch_size_does_not_change_what_is_recorded(monkeypatch, tmp_path, flush):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle(tickers=["AAA", "BBB"])
    _bars(["AAA", "BBB", "^GSPC"], SESSIONS)
    monkeypatch.setattr(runtime, "_GRADING_FLUSH_EVENTS", flush)
    assert runtime.grade_after_ingest(horizons=(1, 5))["errors"] == 0
    got = sorted((e.payload["case_id"], e.payload["status"], e.event_id) for e in _outcomes())
    assert len(got) == 4 and all(status == "GRADED" for _, status, _ in got)
    # The ids are the same whatever the batch size: a retry on a smaller or larger
    # batch reuses them instead of writing a second fact.
    assert len({event_id for _, _, event_id in got}) == 4


@pytest.mark.parametrize("raw", [
    b"", b"\n", b'{"a":1}', b'{"a":1}\n', b'{"a":1}\n\n{"b":2}\n', b"  \n{\"a\":\"\xc3\xa9\"}\n",
])
def test_ledger_lines_match_the_old_split_for_every_nonblank_line(raw):
    import evaluation_ledger as ledger
    old = [line for line in raw.decode("utf-8").split("\n") if line.strip()]
    assert [line for line in ledger._ledger_lines(raw) if line.strip()] == old


def test_shared_strings_leave_every_event_equal_to_what_was_written(monkeypatch, tmp_path):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _record_cycle(tickers=["AAA", "BBB"])
    path = ledger_path("desk")
    import json
    on_disk = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    from dataclasses import asdict
    assert [asdict(event) for event in read_events(path, verify=True)] == on_disk
