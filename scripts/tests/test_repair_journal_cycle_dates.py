"""repair_journal_cycle_dates — re-date entries committed under a drain's clock.

Everything runs against a tmp data root; nothing here touches data/.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_journal as pj  # noqa: E402
import repair_journal_cycle_dates as rj  # noqa: E402

DESK = "sprint-15"
TRACE = "sprint-15_20261205_130407_98fe"
SAME_DAY = "sprint-15_20261218_093000_0a0a"
DRAIN = "2026-12-18T09:54"


def _entry_text(trace, written):
    return "\n".join([
        f"> `[LEDGER AT WRITE TIME {written}: 5 open position(s) · $309.70 cash · "
        f"40 trade(s) executed ever. Proposals are NOT fills — nothing trades until it "
        f"is approved and executed. System-generated; not the PM's words.]`",
        "",
        "<!--MCR:BEGIN EXECUTION RECORD-->",
        f"> `[EXECUTION RECORD {written} · contract=2 · trace={trace} · "
        f"outcome=FULL · 1 executed / 1 proposed]`",
        "> EXECUTED · BUY 10 ABC @ $1.00 · txn=t · id=p",
        "<!--MCR:END EXECUTION RECORD-->",
        "",
        "## Thesis\nWatching.",
        "",
    ])


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    d = tmp_path / "portfolios" / DESK
    d.mkdir(parents=True)
    old, same = _entry_text(TRACE, DRAIN), _entry_text(SAME_DAY, "2026-12-18T09:40")
    hist = [
        {"ts": "2026-12-01T10:00:00", "source": "factory", "content": "birth"},
        {"ts": DRAIN + ":12", "source": "ai_allocator", "content": old,
         "trace_id": TRACE, "journal_contract": 2},
        {"ts": "2026-12-18T09:40:05", "source": "ai_allocator", "content": same,
         "trace_id": SAME_DAY, "journal_contract": 2},
    ]
    (d / "journal_history.jsonl").write_text(
        "\n".join(json.dumps(e) for e in hist) + "\nnot json\n")
    (d / "journal.md").write_text(same)
    return tmp_path


def _hist(root):
    out = []
    for line in (root / "portfolios" / DESK / "journal_history.jsonl").read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append(line)
    return out


def test_dry_run_reports_and_writes_nothing(root, capsys):
    before = {p.name: p.read_bytes() for p in (root / "portfolios" / DESK).iterdir()}
    assert rj.main(["--data-dir", str(root)]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert f"{TRACE}: 2026-12-18T09:54:12 -> 2026-12-05T13:04:07" in out
    assert SAME_DAY not in out                       # same-day entry is already right
    assert "1 entry would be re-dated" in out
    after = {p.name: p.read_bytes() for p in (root / "portfolios" / DESK).iterdir()}
    assert before == after


def test_apply_redates_history_and_keeps_originals_beside(root):
    original = (root / "portfolios" / DESK / "journal_history.jsonl").read_bytes()
    assert rj.main(["--data-dir", str(root), "--apply"]) == 0
    d = root / "portfolios" / DESK
    backups = list(d.glob("journal_history.jsonl.pre-cycle-date-*"))
    assert len(backups) == 1 and backups[0].read_bytes() == original
    entries = _hist(root)
    fixed = entries[1]
    assert fixed["ts"] == "2026-12-05T13:04:07"
    assert fixed["written_at"] == "2026-12-18T09:54:12"
    assert fixed["redated_by"] == "repair_journal_cycle_dates"
    assert "EXECUTION RECORD 2026-12-05T13:04 " in fixed["content"]
    assert " · written 2026-12-18T09:54" in fixed["content"]
    assert fixed["chars"] == len(fixed["content"])
    # untouched: other desks' entries, same-day entries and the unparseable line
    assert entries[0]["ts"] == "2026-12-01T10:00:00"
    assert entries[2]["ts"] == "2026-12-18T09:40:05"
    assert entries[3] == "not json"


def test_no_archived_book_means_relabel_not_fabricate(root):
    rj.main(["--data-dir", str(root), "--apply"])
    content = _hist(root)[1]["content"]
    assert "LEDGER AT WRITE TIME 2026-12-18T09:54" in content
    assert "5 open position(s) · $309.70 cash" in content   # the numbers it had
    assert "this entry describes cycle 2026-12-05T13:04" in content
    assert "LEDGER AT CYCLE TIME" not in content
    assert _hist(root)[1]["ledger_basis"] == "write_time"


def test_archived_pending_record_supplies_the_cycles_own_book(root):
    arch = root / "portfolios" / DESK / "journal_pending" / "archive"
    arch.mkdir(parents=True)
    (arch / f"{TRACE}.json").write_text(json.dumps({
        "trace_id": TRACE, "ledger": {"positions": 3, "cash": 1234.5, "trades": 9,
                                      "incubating": False}}))
    rj.main(["--data-dir", str(root), "--apply"])
    fixed = _hist(root)[1]
    assert fixed["ledger_basis"] == "cycle"
    assert "LEDGER AT CYCLE TIME 2026-12-05T13:04: 3 open position(s) · $1,234.50" in fixed["content"]
    assert "309.70" not in fixed["content"]


def test_current_journal_md_is_repaired_when_it_is_the_drained_entry(root):
    d = root / "portfolios" / DESK
    (d / "journal.md").write_text(_entry_text(TRACE, DRAIN))
    rj.main(["--data-dir", str(root), "--apply"])
    text = (d / "journal.md").read_text()
    assert "EXECUTION RECORD 2026-12-05T13:04 " in text
    assert "## Thesis\nWatching." in text                    # the prose is untouched
    assert len(list(d.glob("journal.md.pre-cycle-date-*"))) == 1
    # still parses as a contract-2 journal for the writer's idempotency probe
    assert pj.already_committed(DESK, TRACE)


def test_second_run_is_a_noop(root, capsys):
    rj.main(["--data-dir", str(root), "--apply"])
    d = root / "portfolios" / DESK
    snapshot = {p.name: p.read_bytes() for p in d.iterdir() if "pre-cycle" not in p.name}
    capsys.readouterr()
    rj.main(["--data-dir", str(root), "--apply"])
    assert "0 entries re-dated" in capsys.readouterr().out
    assert snapshot == {p.name: p.read_bytes() for p in d.iterdir()
                        if "pre-cycle" not in p.name}
    assert len(list(d.glob("journal_history.jsonl.pre-cycle-date-*"))) == 1


def test_entries_written_by_the_new_code_are_left_alone(root):
    NEW = "sprint-15_20261205_130407_98fa"
    d = root / "portfolios" / DESK
    pj.commit_journal(DESK, "## Thesis\nnew", "INTENTIONAL_HOLD", trace_id=NEW,
                      reconciliation={}, cycle_at=pj.cycle_time_from_trace_id(TRACE),
                      book={"positions": 1, "cash": 1.0, "trades": 1})
    before = (d / "journal_history.jsonl").read_text()
    plan = rj.plan_desk(d)
    assert all(c[0] != NEW for c in plan.history_changes)
    assert plan.journal_change is None
    assert plan.skipped == []                       # it parsed, and was judged fine
    assert (d / "journal_history.jsonl").read_text() == before


def test_desk_filter_limits_the_repair(root):
    other = root / "portfolios" / "other"
    other.mkdir()
    (other / "journal_history.jsonl").write_text(json.dumps(
        {"ts": DRAIN + ":12", "content": _entry_text("other_20261205_130407_98fe", DRAIN)}) + "\n")
    rj.main(["--data-dir", str(root), "--apply", "--desk", DESK])
    assert json.loads((other / "journal_history.jsonl").read_text())["ts"] == DRAIN + ":12"
    assert _hist(root)[1]["ts"] == "2026-12-05T13:04:07"


def test_apply_takes_the_journal_writers_lock(root, monkeypatch, capsys):
    d = root / "portfolios" / DESK
    (d / ".journal.lock").write_text("1")                   # a writer holds it
    real = pj.journal_lock
    monkeypatch.setattr(pj, "journal_lock", lambda pid, timeout=30.0: real(pid, timeout=0.2))
    before = (d / "journal_history.jsonl").read_bytes()
    rj.main(["--data-dir", str(root), "--apply"])
    assert "could not take the journal lock" in capsys.readouterr().out
    assert (d / "journal_history.jsonl").read_bytes() == before
    assert not list(d.glob("*.pre-cycle-date-*"))


def test_lock_is_released_after_apply(root):
    rj.main(["--data-dir", str(root), "--apply"])
    assert not (root / "portfolios" / DESK / ".journal.lock").exists()


def test_factory_note_quoting_an_old_execution_record_is_left_alone(tmp_path, monkeypatch):
    """A DNA/settings note copies the desk's LAST execution record into its text.

    Its trace is that last trade (Aug 31), not the note's own cycle: a note written
    on Nov 19 must keep its date, and journal.md (the note) must not be touched.
    """
    monkeypatch.setattr(pj, "DATA_DIR", tmp_path)
    desk = "unloved-microcap-cash-cows"
    trade = "unloved-microcap-cash-cows_20260831_112442_0e77"
    d = tmp_path / "portfolios" / desk
    d.mkdir(parents=True)
    note = _entry_text(trade, "2026-08-31T11:29")
    hist = [{"ts": "2026-11-19T12:02:29", "source": "factory", "content": note}]
    (d / "journal_history.jsonl").write_text(json.dumps(hist[0]) + "\n")
    (d / "journal.md").write_text(note)
    before = {p.name: p.read_bytes() for p in d.iterdir()}

    plan = rj.plan_desk(d)
    assert plan.history_changes == []
    assert plan.journal_change is None
    assert rj.main(["--data-dir", str(tmp_path), "--apply"]) == 0
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before
