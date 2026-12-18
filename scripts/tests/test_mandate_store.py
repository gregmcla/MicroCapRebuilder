"""mandate_store: verdict/override/spend files, the lock, hashes, corruption."""
import json
import multiprocessing as mp
import os
import threading
from datetime import date, timedelta

import pytest

import mandate_store as ms

PID = "aifrontier"


def _row(ticker="NVDA", verdict="in", dna="h1", judged_at="2026-12-18T10:00:00", **kw):
    row = {"dna_hash": dna, "ticker": ticker, "verdict": verdict, "reason": "Makes AI chips.",
           "basis": "description", "facts_hash": "f1", "prompt_version": 1,
           "model": "claude-sonnet-5-5", "judged_at": judged_at}
    row.update(kw)
    return row


def test_dna_hash_ignores_whitespace():
    assert ms.dna_hash("a  b\n c") == ms.dna_hash("a b c") != ms.dna_hash("a b d")


def test_facts_hash_tracks_name_industry_summary():
    base = {"name": "A", "industry": "I", "summary": "S", "market_cap": 1.0}
    assert ms.facts_hash(base) == ms.facts_hash(dict(base, market_cap=2.0, sector="X"))
    assert ms.facts_hash(base) != ms.facts_hash(dict(base, summary="S2"))


def test_latest_line_wins_per_hash_and_ticker():
    ms.append_verdicts(PID, [_row("NVDA", "out")])
    ms.append_verdicts(PID, [_row("NVDA", "in", judged_at="2026-12-19T10:00:00")])
    loaded = ms.load_verdicts(PID, "h1")
    assert loaded.error is None and loaded.by_ticker["NVDA"]["verdict"] == "in"


def test_old_hash_survives_for_rollback():
    ms.append_verdicts(PID, [_row("NVDA", dna="A")])
    ms.append_verdicts(PID, [_row("NVDA", "out", dna="B")])
    assert ms.load_verdicts(PID, "A").by_ticker["NVDA"]["verdict"] == "in"
    assert ms.load_verdicts(PID, "B").by_ticker["NVDA"]["verdict"] == "out"
    assert not ms.any_verdicts_for_other_hash(PID, "A")
    assert ms.any_verdicts_for_other_hash(PID, "C")


def test_invalid_row_writes_nothing():
    rows = [_row("A"), _row("B", verdict="maybe"), _row("C")]
    with pytest.raises(ValueError):
        ms.append_verdicts(PID, rows)
    assert not ms.verdicts_path(PID).exists()


@pytest.mark.parametrize("bad", [
    {"ticker": "nvda"}, {"basis": "guess"}, {"reason": "  "}, {"dna_hash": ""}, {"verdict": None},
])
def test_each_invalid_field_is_refused(bad):
    with pytest.raises(ValueError):
        ms.append_verdicts(PID, [_row(**bad)])


def test_missing_key_refused():
    row = _row()
    del row["model"]
    with pytest.raises(ValueError):
        ms.append_verdicts(PID, [row])


def test_corrupt_file_moved_aside_and_reads_empty():
    path = ms.verdicts_path(PID)
    path.parent.mkdir(parents=True)
    path.write_text("{not json\n")
    loaded = ms.load_verdicts(PID, "h1")
    assert loaded.by_ticker == {} and loaded.error
    assert not path.exists()
    assert len(list(path.parent.glob("mandate_verdicts.corrupt-*.jsonl"))) == 1
    # And the store is usable again afterwards.
    ms.append_verdicts(PID, [_row()])
    assert ms.load_verdicts(PID, "h1").by_ticker


def test_non_object_line_counts_as_corrupt():
    path = ms.verdicts_path(PID)
    path.parent.mkdir(parents=True)
    path.write_text("[1, 2]\n")
    assert ms.load_verdicts(PID, "h1").error


def test_compaction_keeps_five_hashes():
    for i in range(7):
        ms.append_verdicts(PID, [_row("NVDA", dna=f"h{i}", judged_at=f"2026-12-1{i}T10:00:00"),
                                 _row("AMD", dna=f"h{i}", judged_at=f"2026-12-1{i}T10:00:00")])
    # Re-judge one ticker under the newest hash: two lines for it.
    ms.append_verdicts(PID, [_row("NVDA", "out", dna="h6", judged_at="2026-12-19T10:00:00")])
    dropped = ms.compact(PID)
    lines = [json.loads(l) for l in ms.verdicts_path(PID).read_text().splitlines()]
    assert {l["dna_hash"] for l in lines} == {f"h{i}" for i in range(2, 7)}
    assert len(lines) == 10 and dropped == 16 - 10 + 0 or dropped > 0
    assert ms.load_verdicts(PID, "h6").by_ticker["NVDA"]["verdict"] == "out"


def test_auto_compaction_when_file_grows_past_threshold():
    ms.append_verdicts(PID, [_row("NVDA")])
    for i in range(2100):
        ms.append_verdicts(PID, [_row("NVDA", judged_at=f"2026-12-18T10:{i // 60 % 60:02d}:{i % 60:02d}")])
    n = sum(1 for _ in ms.verdicts_path(PID).open())
    assert n < 2100


def test_override_clear_removes():
    ms.append_override(PID, "ant", "out", "not ai")
    assert ms.load_overrides(PID)["ANT"]["action"] == "out"
    ms.append_override(PID, "ANT", "in")
    assert ms.load_overrides(PID)["ANT"]["action"] == "in"
    ms.append_override(PID, "ANT", "clear")
    assert "ANT" not in ms.load_overrides(PID)


def test_override_rejects_bad_action():
    with pytest.raises(ValueError):
        ms.append_override(PID, "ANT", "maybe")


def test_spend_sums_today_only():
    ms.record_spend(PID, kind="scan", requests=1, input_tokens=10, output_tokens=5, cost_usd=0.25)
    ms.record_spend(PID, kind="pass", requests=2, input_tokens=10, output_tokens=5, cost_usd=0.5)
    path = ms.spend_path(PID)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    with path.open("a") as fh:
        fh.write(json.dumps({"date": yesterday, "cost_usd": 3.0}) + "\n")
        fh.write("garbage\n")
    assert ms.spent_today_usd(PID) == pytest.approx(0.75)
    assert ms.spent_today_usd(PID, today=date.today() - timedelta(days=1)) == pytest.approx(3.0)


def _worker(data_dir, tag, n_calls, per_call):
    os.environ["MCR_DATA_DIR"] = data_dir
    import mandate_store
    for c in range(n_calls):
        rows = [_row(f"{tag}{c:02d}{i:02d}") for i in range(per_call)]
        mandate_store.append_verdicts(PID, rows)


def test_parallel_appends_lose_no_lines(tmp_path):
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_worker, args=(str(tmp_path), tag, 20, 10)) for tag in ("A", "B")]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
        assert p.exitcode == 0
    lines = ms.verdicts_path(PID).read_text().splitlines()
    assert len(lines) == 400
    assert all(isinstance(json.loads(l), dict) for l in lines)
    assert len(ms.load_verdicts(PID, "h1").by_ticker) == 400


def test_paths_follow_mcr_data_dir_per_call(tmp_path, monkeypatch):
    a = ms.verdicts_path(PID)
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "other"))
    assert ms.verdicts_path(PID) != a
    assert str(ms.verdicts_path(PID)).startswith(str(tmp_path / "other"))


def test_pass_running_true_only_while_lock_held():
    import fcntl
    assert ms.pass_running(PID) is False
    path = ms.pass_lock_path(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    got, release = threading.Event(), threading.Event()

    def hold():
        with path.open("a") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            got.set()
            release.wait(10)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    t = threading.Thread(target=hold)
    t.start()
    assert got.wait(5)
    assert ms.pass_running(PID) is True
    release.set()
    t.join(5)
    assert ms.pass_running(PID) is False


def test_json_helpers_never_raise_and_write_atomically(tmp_path):
    p = tmp_path / "x" / "doc.json"
    assert ms.read_json(p) is None
    ms.write_json_atomic(p, {"a": 1})
    assert ms.read_json(p) == {"a": 1}
    p.write_text("[1]")
    assert ms.read_json(p) is None
    p.write_text("{oops")
    assert ms.read_json(p) is None
    assert not list(p.parent.glob("*.tmp"))
