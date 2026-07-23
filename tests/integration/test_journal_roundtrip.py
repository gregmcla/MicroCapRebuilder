"""
Journal round-trip through the real allocator path (P2, 2026-07-05 roadmap).

Session N writes journal_update → session N+1's prompt carries it. The
amnesia fix, pinned end-to-end.
"""
import json

from unittest.mock import MagicMock

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _alloc_response(journal_update=None, plan=None):
    body = {"allocation_plan": plan or [], "sells": [], "portfolio_thesis": "t"}
    if journal_update is not None:
        body["journal_update"] = journal_update
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text=json.dumps(body))]
    resp.stop_reason = "end_turn"
    return resp


def _analyze(pid):
    from unified_analysis import run_unified_analysis
    return run_unified_analysis(dry_run=True, portfolio_id=pid)


def _last_prompt(mock_anthropic):
    return " ".join(
        str(m.get("content", "")) for m in mock_anthropic.calls[-1].get("messages", [])
    )


def _seed(seed_portfolio):
    return seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False},
        watchlist=[],
    )


def test_journal_written_then_fed_back_next_session(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)

    # Session 1: empty journal → prompt says first session; Claude writes one
    mock_anthropic.next_response = _alloc_response(
        journal_update="## Thesis\nBULL tape. Watching HIPO for band retest."
    )
    _analyze(sp.portfolio_id)
    p1 = _last_prompt(mock_anthropic)
    assert "PORTFOLIO JOURNAL" in p1
    assert "first journaled" in p1

    journal_file = sp.portfolio_dir / "journal.md"
    assert journal_file.exists(), "journal_update was not persisted"
    assert "Watching HIPO" in journal_file.read_text()

    # Session 2: the journal comes back in the prompt
    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nv2")
    from unified_analysis import run_unified_analysis  # fresh call, cooldown bypassed by direct call
    run_unified_analysis(dry_run=True, portfolio_id=sp.portfolio_id)
    p2 = _last_prompt(mock_anthropic)
    assert "Watching HIPO" in p2, "previous session's journal missing from prompt — amnesia not fixed"
    # This fixture has closed nothing, so the journal is introduced as working
    # notes NOT yet backed by its own results, and the NO TRACK RECORD block
    # fires. The "written by you, for you" framing is reserved for desks with
    # real closes — claiming it here is what let maxfork adopt max's trades as
    # "my proven edge" (2026-07-22).
    assert "your working notes" in p2
    assert "NO TRACK RECORD" in p2

    # And v2 replaced v1, with history keeping both
    assert "v2" in journal_file.read_text()
    hist = (sp.portfolio_dir / "journal_history.jsonl").read_text().strip().splitlines()
    assert len(hist) == 2


def test_missing_journal_update_preserves_previous_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    (sp.portfolio_dir / "journal.md").write_text("do not lose me\n")

    mock_anthropic.next_response = _alloc_response(journal_update=None)  # field omitted
    _analyze(sp.portfolio_id)

    assert (sp.portfolio_dir / "journal.md").read_text().strip() == "do not lose me"


def test_allocator_failure_never_touches_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Fallback path (API error) must not write or erase memory."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    (sp.portfolio_dir / "journal.md").write_text("survives outages\n")

    mock_anthropic.side_effect = RuntimeError("api down")
    result = _analyze(sp.portfolio_id)
    assert result.get("ai_mode") == "mechanical_fallback"
    assert (sp.portfolio_dir / "journal.md").read_text().strip() == "survives outages"
