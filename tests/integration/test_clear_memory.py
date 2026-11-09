"""Clear Memory: the operator resets what a desk's PM remembers.

The books are the one thing it must never touch, so most tests here compare them
byte for byte. The prompt tests use the seeded desk from test_memory_switch, whose
control run proves each memory source really reaches the PM.
"""
import fcntl
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier, Thread
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from fixtures.mock_responses import ai_allocator_buy_basket
from test_memory_switch import SENTINEL, _prompt, _round_trip, _seed_desk

UNTOUCHED = ("transactions.csv", "positions.csv", "daily_snapshots.csv", "post_mortems.csv",
             "config.json", "evaluation/ledger.jsonl", "learning/weight_candidates.json")
DRAFT_SENTINEL = "SENTINEL-OLD-DRAFT-NOTE"


def _lesson(id_: str, state: str) -> dict:
    return {"id": id_, "state": state, "claim": f"claim {id_}", "regime": "ALL"}


@pytest.fixture
def desk(seed_portfolio):
    """A desk holding every kind of memory, plus evidence that must not move."""
    sp = seed_portfolio(starting_capital=100_000.0, positions=[], transactions=_round_trip("AAPL"))
    d = sp.portfolio_dir
    (d / "post_mortems.csv").write_text("ticker,close_date\nAAPL,2026-01-01\n")
    (d / "evaluation").mkdir()
    (d / "evaluation/ledger.jsonl").write_text('{"event": "append-only"}\n')
    (d / "learning").mkdir()
    (d / "learning/weight_candidates.json").write_text("[]\n")
    (d / "journal.md").write_text(f"# Journal\n{SENTINEL}\n")
    (d / "journal_history.jsonl").write_text(
        json.dumps({"ts": "2026-01-01T00:00:00", "source": "ai_allocator", "content": "old",
                    "trace_id": "committed-trace"}) + "\n")
    (d / "journal_pending").mkdir()
    (d / "journal_pending/owed.json").write_text(json.dumps(
        {"trace_id": "owed", "created_at": "2026-01-02", "draft": DRAFT_SENTINEL}))
    (d / "journal_pending/archive").mkdir()
    (d / "journal_pending/archive/done.json").write_text("{}")
    (d / "observations.json").write_text(json.dumps({"cycle_count": 7, "observations": [
        _lesson("o1", "SHADOW"), _lesson("o2", "QUARANTINED"),
        _lesson("o3", "VALIDATING"), _lesson("o4", "PROMOTED"),
    ]}))
    return sp


@pytest.fixture
def client(monkeypatch, desk):
    from api.main import app
    from api.routes import portfolios
    monkeypatch.setattr(portfolios, "DATA_DIR", desk.portfolio_dir.parent.parent)
    return TestClient(app)


def _snapshot(d: Path) -> dict:
    return {name: (d / name).read_bytes() for name in UNTOUCHED if (d / name).exists()}


def _records(d: Path) -> list[dict]:
    return [json.loads(line) for line in (d / "memory_clears.jsonl").read_text().splitlines()]


def _everything(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*")
            if p.is_file() and not p.name.endswith(".lock")}


def test_notes_move_aside_and_the_books_do_not_change(desk, client):
    d = desk.portfolio_dir
    books = _snapshot(d)
    journal, history = (d / "journal.md").read_bytes(), (d / "journal_history.jsonl").read_bytes()
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"notes": True})
    assert r.status_code == 200, r.text
    body = r.json()
    archive = d / body["archive"]

    assert _snapshot(d) == books
    assert (archive / "journal.md").read_bytes() == journal
    assert (archive / "journal_history.jsonl").read_bytes() == history
    assert (archive / "journal_pending/owed.json").exists()
    assert (d / "journal_pending/archive/done.json").exists(), "already-closed write-ups stay"
    assert not (d / "journal.md").exists()
    assert not (d / "journal_pending/owed.json").exists()
    assert json.loads((d / "observations.json").read_text())["cycle_count"] == 7, "lessons not chosen"
    assert not (d / "memory_cutoff.json").exists(), "history not chosen"
    assert body["counts"]["write_ups"] == 1
    assert json.loads((archive / "manifest.json").read_text())["moved"] == body["moved"]

    record = _records(d)[-1]
    assert record["actor"] == "dashboard"
    assert record["options"] == {"notes": True, "lessons": False, "history": False}
    assert record["cleared_at"] == body["cleared_at"]


def test_the_journal_view_starts_over_without_showing_the_marker(desk, client):
    client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"notes": True})
    doc = client.get(f"/api/portfolios/{desk.portfolio_id}/journal").json()
    assert doc["content"] is None and doc["versions"] == [] and doc["total_versions"] == 0


def test_lessons_clear_every_state_and_leave_the_evaluation_ledger_alone(desk, client):
    d = desk.portfolio_dir
    before = (d / "observations.json").read_bytes()
    ledger = (d / "evaluation/ledger.jsonl").read_bytes()
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"lessons": True})
    assert r.status_code == 200, r.text
    assert not (d / "observations.json").exists()
    assert r.json()["counts"] == {"lessons": 4, "lessons_approved": 1}
    assert (d / r.json()["archive"] / "observations.json").read_bytes() == before, "moved verbatim"
    assert (d / "evaluation/ledger.jsonl").read_bytes() == ledger
    assert (d / "journal.md").exists(), "notes not chosen"
    from reflection import read_observations
    assert read_observations(desk.portfolio_id) == []


def test_all_three_at_once(desk, client):
    d = desk.portfolio_dir
    books = _snapshot(d)
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear",
                    json={"notes": True, "lessons": True, "history": True})
    assert r.status_code == 200, r.text
    assert _snapshot(d) == books
    assert not (d / "journal.md").exists()
    assert (d / "memory_cutoff.json").exists()
    from memory_clear import memory_summary
    summary = memory_summary(desk.portfolio_id)
    assert summary["has_journal"] is False and summary["journal_versions"] == 0
    assert summary["lessons"] == 0 and summary["lessons_approved"] == 0
    assert summary["history_hidden_before"] == datetime.now().date().isoformat()
    assert summary["last_cleared_at"] == r.json()["cleared_at"]


def test_nothing_chosen_is_refused_and_changes_nothing(desk, client):
    before = _everything(desk.portfolio_dir)
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={})
    assert r.status_code == 400
    assert _everything(desk.portfolio_dir) == before


@pytest.mark.parametrize("mode_file", [".analyzing.lock", ".analyzing.buys.lock", ".analyzing.sells.lock"])
def test_refused_while_analyze_runs_on_any_mode(desk, client, mode_file):
    d = desk.portfolio_dir
    (d / mode_file).write_text(f"{os.getpid()} 0")
    before = _everything(d)
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"notes": True})
    assert r.status_code == 409 and "Analyze is running" in r.json()["detail"]
    assert _everything(d) == before
    assert [p.name for p in d.glob(".analyzing*.lock")] == [mode_file], "only the running lock remains"


def test_analyze_cannot_start_during_a_clear(desk):
    from analysis_service import AnalyzeInProgress, _claim_analyze_lock
    from memory_clear import _analyze_blocked
    with _analyze_blocked(desk.portfolio_id):
        with pytest.raises(AnalyzeInProgress):
            _claim_analyze_lock(desk.portfolio_id, "full")
    assert not list(desk.portfolio_dir.glob(".analyzing*.lock"))


def test_refused_while_trades_execute(desk, client):
    d = desk.portfolio_dir
    (d / ".executing.json").write_text("{}")
    before = _everything(d)
    r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"lessons": True})
    assert r.status_code == 409 and "being executed" in r.json()["detail"]
    assert _everything(d) == before


def test_refused_while_a_journal_write_up_runs(desk, client):
    d = desk.portfolio_dir
    with (d / "journal_pending/.worker.lock").open("a") as worker:
        fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = client.post(f"/api/portfolios/{desk.portfolio_id}/memory/clear", json={"notes": True})
    assert r.status_code == 409 and "written up" in r.json()["detail"]
    assert (d / "journal.md").exists()


def test_a_failure_part_way_puts_everything_back(desk, monkeypatch):
    import memory_clear
    d = desk.portfolio_dir
    before = _everything(d)
    real = memory_clear._write_line

    def fail_on_record(path, record):
        if path.name == memory_clear.RECORD_FILE:
            raise OSError("disk full")
        real(path, record)

    monkeypatch.setattr(memory_clear, "_write_line", fail_on_record)
    with pytest.raises(OSError):
        memory_clear.clear_memory(desk.portfolio_id, notes=True, lessons=True, history=True)
    assert _everything(d) == before
    assert not (d / "memory_archive").exists() or not list((d / "memory_archive").iterdir())


def test_parallel_clears_lose_nothing(desk):
    """Real contention: both clears run; whichever wins, every file ends up archived once."""
    import memory_clear
    d = desk.portfolio_dir
    journal = (d / "journal.md").read_bytes()
    start, results = Barrier(4), []

    def run():
        start.wait()
        try:
            results.append(memory_clear.clear_memory(desk.portfolio_id, notes=True))
        except memory_clear.MemoryClearRefused as e:
            results.append(e)

    threads = [Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    done = [r for r in results if isinstance(r, dict)]
    assert len(results) == 4 and done
    archived = [p for p in (d / "memory_archive").rglob("journal.md")]
    assert len(archived) == 1 and archived[0].read_bytes() == journal
    assert not (d / "journal.md").exists()
    assert len(_records(d)) == len(done)
    assert not list(d.glob(".analyzing*.lock"))


def test_waiting_proposals_cannot_carry_old_notes_into_the_fresh_journal(desk):
    from analysis_service import slot_path
    from memory_clear import clear_memory
    from unified_analysis import finalize_cycle_journal
    import portfolio_journal as pj
    pid = desk.portfolio_id
    claim = {"proposal_id": "p1", "ticker": "AAPL", "action": "BUY", "shares": 5}
    slot = {"trace_id": "waiting-trace", "approved": [claim], "pending_journal": {
        "portfolio_id": pid, "draft": DRAFT_SENTINEL, "contract": "pm-plan-v1",
        "claim_set": [claim], "created_at": "2026-11-06T10:00:00", "committed": False,
    }}
    slot_path(pid, "full").write_text(json.dumps(slot))

    body = clear_memory(pid, notes=True)
    assert body["counts"]["proposal_notes"] == 1
    saved = json.loads(slot_path(pid, "full").read_text())
    assert saved["pending_journal"]["draft"] == ""
    assert saved["pending_journal"]["claim_set"] == [claim], "a fill can still be reconciled"
    assert saved["approved"] == [claim]
    archived = desk.portfolio_dir / body["archive"] / "waiting_proposals" / ".last_analysis.json"
    assert DRAFT_SENTINEL in archived.read_text()

    assert finalize_cycle_journal(saved, pid, transactions=[], drops=[]) is True
    journal = pj.read_journal(pid)
    assert DRAFT_SENTINEL not in journal and SENTINEL not in journal
    assert "EXECUTION RECORD" in journal
    assert "predates execution" not in journal, "an empty journal is not a legacy one"


def test_an_already_written_up_cycle_is_not_written_up_again(desk):
    from analysis_service import slot_path
    from memory_clear import clear_memory
    import portfolio_journal as pj
    slot_path(desk.portfolio_id, "full").write_text(json.dumps({
        "trace_id": "committed-trace",
        "pending_journal": {"draft": DRAFT_SENTINEL, "claim_set": []},
    }))
    clear_memory(desk.portfolio_id, notes=True)
    assert pj.already_committed(desk.portfolio_id, "committed-trace")
    assert pj.journal_lookback(desk.portfolio_id) is None, "the marker is not a thesis to grade"


# ── What actually reaches the PM ────────────────────────────────────────────


def _analyze_prompt(sp, mock_anthropic) -> str:
    from unified_analysis import run_unified_analysis
    mock_anthropic.calls.clear()
    mock_anthropic.next_response = ai_allocator_buy_basket(
        ["AAPL", "MSFT"], shares_each=10, price_each=100.0)
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    return _prompt(mock_anthropic)


def _add_rejection(sp, days_ago: int) -> None:
    when = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
    decisions = sp.portfolio_dir / "decisions"
    decisions.mkdir(exist_ok=True)
    (decisions / f"old-{days_ago}.json").write_text(json.dumps({"execute_step": {
        "started_at": when,
        "drops": [{"ticker": "NVDA", "action_type": "BUY", "dropped_at": "user_unchecked"}],
    }}))


def _seed(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic):
    sp, _ = _seed_desk(seed_portfolio, mock_bars, mock_yfinance, mock_public_com,
                       mock_anthropic, memory_on=True)
    _add_rejection(sp, 2)
    return sp


def test_notes_only_leaves_the_books_view_and_empties_the_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, mock_bars,
):
    sp = _seed(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic)
    cfg_path = sp.portfolio_dir / "config.json"
    cfg = json.loads(cfg_path.read_text())
    cfg["strategy_dna_changed_at"] = "2026-01-01T00:00:00"
    cfg_path.write_text(json.dumps(cfg))
    before = _analyze_prompt(sp, mock_anthropic)
    assert SENTINEL in before and "Reentry Context" in before and "NVDA" in before

    from memory_clear import clear_memory
    clear_memory(sp.portfolio_id, notes=True)
    after = _analyze_prompt(sp, mock_anthropic)
    assert SENTINEL not in after
    assert "PORTFOLIO JOURNAL: (empty" in after
    assert "STRATEGY CHANGED" not in after, "no journal left to warn about"
    assert "Reentry Context" in after and "NVDA" in after, "history was not chosen"


def test_hiding_history_removes_older_trades_rejections_and_reentry_from_the_prompt(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off, mock_bars,
    monkeypatch,
):
    sp = _seed(seed_portfolio, mock_bars, mock_yfinance, mock_public_com, mock_anthropic)
    # Enough closed trades for the performance and learned-weights blocks to show.
    import unified_analysis
    stats = SimpleNamespace(total_trades=12, avg_win_pct=9.0, avg_loss_pct=-5.0, win_rate_pct=60.0)
    metrics = SimpleNamespace(total_return_pct=4.0, benchmark_return_pct=3.0, alpha_pct=1.0,
                              current_drawdown_pct=-2.0)
    monkeypatch.setattr(unified_analysis.TradeAnalyzer, "calculate_trade_stats", lambda self: stats)
    monkeypatch.setattr(unified_analysis.PortfolioAnalytics, "calculate_all_metrics", lambda self: metrics)
    cfg_path = sp.portfolio_dir / "config.json"
    cfg = json.loads(cfg_path.read_text())
    cfg.setdefault("scoring", {})["default_weights"] = {"momentum": 0.6, "quality": 0.4}
    cfg_path.write_text(json.dumps(cfg))
    from recent_trades import get_recent_trade_details
    from veto_feedback import recent_vetoes
    before = _analyze_prompt(sp, mock_anthropic)
    assert "Reentry Context" in before and "(idle " in before and "NVDA" in before
    assert "PORTFOLIO PERFORMANCE" in before and "ACTIVE SCORING WEIGHTS" in before
    assert get_recent_trade_details(sp.portfolio_id) and recent_vetoes(sp.portfolio_id)
    books = (sp.portfolio_dir / "transactions.csv").read_bytes()

    from memory_clear import clear_memory
    clear_memory(sp.portfolio_id, history=True)
    after = _analyze_prompt(sp, mock_anthropic)
    assert "Reentry Context" not in after and "(idle " not in after and "NVDA" not in after
    assert "PORTFOLIO PERFORMANCE" not in after and "ACTIVE SCORING WEIGHTS" not in after
    assert SENTINEL in after, "notes were not chosen"
    assert get_recent_trade_details(sp.portfolio_id) == []
    assert recent_vetoes(sp.portfolio_id) == []
    assert (sp.portfolio_dir / "transactions.csv").read_bytes() == books

    # New rejections, from the clear day on, still reach the PM.
    _add_rejection(sp, 0)
    assert [v["ticker"] for v in recent_vetoes(sp.portfolio_id)] == ["NVDA"]


def test_a_corrupt_cutoff_cannot_take_the_desk_down(desk):
    from memory_clear import history_hidden_before
    (desk.portfolio_dir / "memory_cutoff.json").write_text("{not json")
    assert history_hidden_before(desk.portfolio_id) is None


def test_a_desk_that_never_cleared_has_no_cutoff(desk):
    from memory_clear import history_hidden_before
    assert history_hidden_before(desk.portfolio_id) is None
    assert not (desk.portfolio_dir / "memory_cutoff.json").exists()


def test_moved_files_are_recorded_when_a_module_reaches_the_desk_through_a_link(tmp_path):
    """On the server journal paths run through /opt/mcr/.../data, a link to the real data
    root. Comparing the two spellings raised after the file had moved, so every clear that
    included the PM's notes rolled back with a 400."""
    from memory_clear import _Changes

    real = tmp_path / "real" / "portfolios" / "desk"
    real.mkdir(parents=True)
    (tmp_path / "linked").symlink_to(tmp_path / "real")
    (real / "journal.md").write_text("notes")

    changes = _Changes(real / "memory_archive" / "stamp", real)
    changes.move(tmp_path / "linked" / "portfolios" / "desk" / "journal.md", "journal.md")

    assert changes.moved == [{"from": "journal.md", "to": "memory_archive/stamp/journal.md"}]
    assert (real / "memory_archive" / "stamp" / "journal.md").read_text() == "notes"
    changes.roll_back()
    assert (real / "journal.md").read_text() == "notes"
