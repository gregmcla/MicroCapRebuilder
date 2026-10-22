"""
Journal lifecycle through the real allocator + execute path.

Contract 1 (2026-07-05) wrote journal.md at the allocator's PARSE step and this
file asserted that behaviour. Contract 2 (2026-07-27) inverts it: analyze
produces a DRAFT and nothing else; journal.md changes only after execution is
reconciled against the transactions actually written.

The regression that forced it: 29 of 90 allocator journal versions on the live
book had no fill within an hour of being written, and `max` 2026-07-24 asserted
"SOLD BRO (again — prior sells never executed)" against a zero-approved-action
trace. That memory was then read back into the next session's prompt as fact.
"""
import json

from unittest.mock import MagicMock

from fixtures.seed_portfolio import PIPELINE_STATUS_DIR  # noqa: F401 (path setup)


def _alloc_response(journal_update=None, plan=None, sells=None):
    body = {"allocation_plan": plan or [], "sells": sells or [],
            "portfolio_thesis": "t"}
    if journal_update is not None:
        body["journal_update"] = journal_update
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text=json.dumps(body))]
    resp.stop_reason = "end_turn"
    return resp


def _finalizer_response(text):
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text=text)]
    resp.stop_reason = "end_turn"
    return resp


def _analyze(pid):
    from unified_analysis import run_unified_analysis
    return run_unified_analysis(dry_run=True, portfolio_id=pid)


def _last_prompt(mock_anthropic):
    return " ".join(
        str(m.get("content", "")) for m in mock_anthropic.calls[-1].get("messages", [])
    )


def _seed(seed_portfolio, **kw):
    return seed_portfolio(
        starting_capital=50_000.0,
        config_overrides={"ai_driven": True, "full_watchlist_prompt": False,
                          **kw.pop("config_overrides", {})},
        watchlist=[],
        **kw,
    )


def _assert_closed_fallback_ledger(sp, *, menu_status):
    from evaluation_ledger import Cohort, EventType, read_events, verify_ledger

    path = sp.portfolio_dir / "evaluation" / "ledger.jsonl"
    verification = verify_ledger(path)
    assert verification.ok, verification.errors
    events = read_events(path)
    close = next(
        event for event in events
        if event.event_type == EventType.CYCLE_CLOSED.value
    )
    assert close.payload == {
        "decision_origin": "system_fallback",
        "disposition": "SYSTEM_FALLBACK_NO_ACTIONS",
    }
    menu = next(
        event for event in events
        if event.event_type == EventType.MENU_PRESENTED.value
    )
    assert menu.payload.get("presentation_status") == menu_status
    model_proposals = [
        event for event in events
        if event.event_type == EventType.MODEL_PROPOSAL.value
        and event.payload.get("proposal_origin") == "ai_model"
    ]
    assert model_proposals == []
    model_cohort = next(
        event for event in events
        if event.event_type == EventType.COHORT_SNAPSHOT.value
        and event.payload["cohort"] == Cohort.MODEL_PROPOSED.value
    )
    assert model_cohort.payload["members"] == []


# ─── Analyze produces a draft, never a journal ────────────────────────────────


def test_analyze_does_not_write_the_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Contract 2's central invariant, and the exact inversion of the old test."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    (sp.portfolio_dir / "journal.md").write_text("## Thesis\nprior truth\n")

    mock_anthropic.next_response = _alloc_response(
        journal_update="## Thesis\nSOLD BRO in full, freeing $780K."
    )
    result = _analyze(sp.portfolio_id)

    journal = (sp.portfolio_dir / "journal.md").read_text()
    assert journal.strip() == "## Thesis\nprior truth", \
        "analyze must not touch journal.md — the draft is unverified intent"
    assert "SOLD BRO" not in journal

    pending = result.get("pending_journal")
    assert pending and "SOLD BRO in full" in pending["draft"], \
        "the draft must ride the pending slot so execute can reconcile it"


def test_draft_is_preserved_in_the_decision_trace(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Rejected / abandoned cycles keep their reasoning here and nowhere else."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    mock_anthropic.next_response = _alloc_response(
        journal_update="## Thesis\nwatching the tape")
    result = _analyze(sp.portfolio_id)

    trace_file = sp.portfolio_dir / "decisions" / f"{result['trace_id']}.json"
    steps = json.loads(trace_file.read_text())["steps"]
    parse = next(s for s in steps if s["step_name"] == "ai_allocator_parse")
    assert "watching the tape" in (parse.get("journal_draft") or "")


def test_missing_draft_preserves_previous_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    (sp.portfolio_dir / "journal.md").write_text("do not lose me\n")
    mock_anthropic.next_response = _alloc_response(journal_update=None)
    _analyze(sp.portfolio_id)
    assert (sp.portfolio_dir / "journal.md").read_text().strip() == "do not lose me"


def test_memoryless_desk_omits_history_and_never_captures_a_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(
        seed_portfolio,
        config_overrides={
            "memory_enabled": False,
            "journal_enabled": False,
            "learning": {"enabled": False},
        },
    )
    (sp.portfolio_dir / "journal.md").write_text("SECRET PRIOR MEMORY\n")
    mock_anthropic.next_response = _alloc_response(
        journal_update="THE MODEL TRIED TO WRITE MEMORY"
    )

    result = _analyze(sp.portfolio_id)
    prompt = _last_prompt(mock_anthropic)

    assert "SECRET PRIOR MEMORY" not in prompt
    assert "PORTFOLIO JOURNAL" not in prompt
    assert '"journal_update"' not in prompt
    assert "JOURNAL (journal_update)" not in prompt
    assert "pending_journal" not in result
    assert (sp.portfolio_dir / "journal.md").read_text() == "SECRET PRIOR MEMORY\n"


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
    _assert_closed_fallback_ledger(sp, menu_status=None)


def test_prompt_failure_records_truthful_pre_menu_fallback_lifecycle(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
    monkeypatch,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    import ai_allocator
    monkeypatch.setattr(
        ai_allocator,
        "_build_allocation_prompt",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("prompt failed")),
    )

    result = _analyze(sp.portfolio_id)

    assert result.get("ai_mode") == "mechanical_fallback"
    _assert_closed_fallback_ledger(
        sp, menu_status="SKIPPED_AI_UNAVAILABLE",
    )


# ─── Committed journals feed the next prompt ──────────────────────────────────


def test_committed_journal_is_fed_back_next_session(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)

    import portfolio_journal as pj
    pj.commit_journal(sp.portfolio_id, "## Thesis\nWatching HIPO for band retest.",
                      pj.OUTCOME_INTENTIONAL_HOLD, trace_id="seed-trace",
                      reconciliation={"executed": [], "not_executed": []})

    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nv2")
    _analyze(sp.portfolio_id)
    prompt = _last_prompt(mock_anthropic)
    assert "PORTFOLIO JOURNAL" in prompt
    assert "Watching HIPO" in prompt, "amnesia fix must still hold"
    assert "UNVERIFIED (pre-reconciliation)" not in prompt


def test_legacy_journal_is_labelled_unverified_in_the_prompt(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """A pre-cutover journal may assert trades that never happened. The PM must
    be told, rather than reading a phantom fill as its own history."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    from portfolio_journal import write_journal
    write_journal(sp.portfolio_id, "## Thesis\nSOLD BRO, kept $741K reserve.")

    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nv2")
    _analyze(sp.portfolio_id)
    prompt = _last_prompt(mock_anthropic)
    assert "UNVERIFIED (pre-reconciliation)" in prompt
    assert "Treat it as intent, not record" in prompt


def test_strategy_change_is_stated_until_a_new_journal_is_written(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """2026-10-22: after a DNA rewrite the PM kept grading theses written under
    the old mandate. The prompt now dates the change, until the PM journals."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    import portfolio_journal as pj
    pj.commit_journal(sp.portfolio_id, "## Thesis\nOld-mandate thesis.",
                      pj.OUTCOME_INTENTIONAL_HOLD, trace_id="seed-trace",
                      reconciliation={"executed": [], "not_executed": []})
    from datetime import datetime, timedelta
    path = sp.portfolio_dir / "config.json"
    cfg = json.loads(path.read_text())
    cfg["strategy_dna_changed_at"] = (datetime.now() + timedelta(seconds=1)).isoformat(timespec="seconds")
    path.write_text(json.dumps(cfg))

    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nv2")
    _analyze(sp.portfolio_id)
    prompt = _last_prompt(mock_anthropic)
    assert "STRATEGY CHANGED" in prompt
    assert prompt.index("STRATEGY CHANGED") < prompt.index("PORTFOLIO JOURNAL")


# ─── Cross-desk isolation ─────────────────────────────────────────────────────


def test_draft_never_leaks_between_desks(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """The fleet analyzes several desks in one process. Under the old module
    global, desk B omitting a draft inherited desk A's."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    desk_a = _seed(seed_portfolio)
    desk_b = _seed(seed_portfolio)

    mock_anthropic.next_response = _alloc_response(
        journal_update="## Thesis\nDESK A PRIVATE THESIS")
    res_a = _analyze(desk_a.portfolio_id)
    assert "DESK A PRIVATE THESIS" in res_a["pending_journal"]["draft"]

    mock_anthropic.next_response = _alloc_response(journal_update=None)
    res_b = _analyze(desk_b.portfolio_id)
    draft_b = (res_b.get("pending_journal") or {}).get("draft")
    assert json.loads(draft_b)["decision_notes"] == [], "desk B must not inherit desk A's notes"
    assert "DESK A PRIVATE THESIS" not in json.dumps(res_b, default=str)


# ─── Proposal identity ────────────────────────────────────────────────────────


def test_rejected_proposals_keep_an_identity(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """IDs are stamped at parse time, so validation-rejected proposals are
    traceable instead of surfacing as `proposal_id: None`."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    mock_anthropic.next_response = _alloc_response(
        journal_update="## Thesis\nx",
        # Not held and not on the watchlist → rejected in validation.
        sells=[{"ticker": "NOTHELD", "shares": 10, "price": 5.0,
                "reasoning": "exit"}],
    )
    result = _analyze(sp.portfolio_id)

    claim_set = result["pending_journal"]["claim_set"]
    rejected = [c for c in claim_set if c["ticker"] == "NOTHELD"]
    assert rejected, "a rejected proposal must still appear in the claim set"
    pid = rejected[0]["proposal_id"]
    assert pid and len(pid) == 32, f"expected a full uuid4 hex, got {pid!r}"
    assert rejected[0]["validation_status"]


def test_proposal_ids_are_full_uuids_end_to_end(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nx")
    result = _analyze(sp.portfolio_id)
    for action in result.get("proposed_actions") or []:
        assert len(action.proposal_id) == 32


# ─── Execute-side reconciliation ──────────────────────────────────────────────


def _analysis_with_draft(sp, draft, claim_set, approved=None):
    return {
        "approved": approved or [],
        "modified": [],
        "ai_mode": "claude",
        "trace_id": "trace-exec-1",
        "regime": "BULL",
        "pending_journal": {
            "portfolio_id": sp.portfolio_id,
            "draft": draft,
            "claim_set": claim_set,
            "created_at": "2026-07-27T10:00:00",
            "committed": False,
        },
    }


def test_operator_veto_leaves_the_journal_untouched(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off,
):
    """The veto is recorded in the trace; it must not replace working memory
    with a plan that never executed."""
    sp = _seed(seed_portfolio)
    import portfolio_journal as pj
    pj.commit_journal(sp.portfolio_id, "## Thesis\ncommitted truth",
                      pj.OUTCOME_INTENTIONAL_HOLD, trace_id="seed",
                      reconciliation={"executed": [], "not_executed": []})
    before = (sp.portfolio_dir / "journal.md").read_text()

    analysis = _analysis_with_draft(
        sp, "## Thesis\nSOLD BRO in full.",
        [{"proposal_id": "p1", "ticker": "BRO", "action_type": "SELL",
          "shares": 10, "price": 60.0, "validation_status": None}])

    from unified_analysis import execute_approved_actions
    execute_approved_actions(
        analysis, portfolio_id=sp.portfolio_id,
        user_rejected_proposals=[{"ticker": "BRO", "action_type": "SELL",
                                  "shares": 10, "price": 60.0,
                                  "proposal_id": "p1",
                                  "decision_bucket": "approved"}])

    assert (sp.portfolio_dir / "journal.md").read_text() == before
    assert not pj.already_committed(sp.portfolio_id, "trace-exec-1")


def test_slot_without_pending_journal_is_a_no_op(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off,
):
    """`mcr trade` and every pre-contract-2 slot — including the one currently
    parked on the live max desk — carry no pending_journal."""
    sp = _seed(seed_portfolio)
    from unified_analysis import execute_approved_actions
    result = execute_approved_actions(
        {"approved": [], "modified": [], "ai_mode": "manual"},
        portfolio_id=sp.portfolio_id)
    assert result["executed"] == 0
    assert not (sp.portfolio_dir / "journal.md").exists()


def test_zero_action_cycle_finalizes_truthfully(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """A HOLD draft that claims a sale must not land as prose claiming a sale."""
    sp = _seed(seed_portfolio)
    analysis = _analysis_with_draft(
        sp, "## Thesis\nSOLD BRO in full, freeing capital.",
        [{"proposal_id": "p1", "ticker": "BRO", "action_type": "SELL",
          "shares": 10, "price": 60.0,
          "validation_status": "dropped in validation"}])

    mock_anthropic.next_response = [
        _finalizer_response("## Thesis\nSOLD BRO in full, freeing capital."),
        _finalizer_response("## Thesis\nI intended to exit BRO; it did not "
                            "execute and the position is unchanged."),
    ]

    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    text = (sp.portfolio_dir / "journal.md").read_text()
    import journal_finalizer as jf
    assert jf.find_unsupported_execution_claims(
        text, [{"ticker": "BRO", "action": "SELL"}]) == []
    assert "SOLD BRO in full" not in text
    assert "NOT EXECUTED · SELL 10 BRO" in text


def test_finalizer_failure_defers_without_losing_trades(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Trades are durable before finalization runs; a journal failure may not
    roll one back or overwrite the prior journal."""
    sp = _seed(seed_portfolio)
    import portfolio_journal as pj
    pj.commit_journal(sp.portfolio_id, "## Thesis\nprior committed truth",
                      pj.OUTCOME_INTENTIONAL_HOLD, trace_id="seed",
                      reconciliation={"executed": [], "not_executed": []})
    before = (sp.portfolio_dir / "journal.md").read_text()

    analysis = _analysis_with_draft(
        sp, "## Thesis\ndraft",
        [{"proposal_id": "p1", "ticker": "BRO", "action_type": "SELL",
          "shares": 10, "price": 60.0, "validation_status": "rejected"}])
    mock_anthropic.side_effect = RuntimeError("finalizer down")

    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    assert (sp.portfolio_dir / "journal.md").read_text() == before
    pending = sp.portfolio_dir / "journal_pending" / "trace-exec-1.json"
    assert pending.exists(), "the cycle's facts must survive for retry"
    assert json.loads(pending.read_text())["reconciliation"]["not_executed"]


# ─── Blocker regressions (independent review, 2026-07-27) ─────────────────────


def test_ai_outage_still_returns_a_structured_result(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off, monkeypatch,
):
    """BLOCKER: the `client is None` branch returned a bare list after the
    contract-2 refactor, so a missing API key would crash the caller at
    `_alloc.actions` — precisely when the mechanical fallback exists to keep
    the desk running."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    (sp.portfolio_dir / "journal.md").write_text("## Thesis\nsurvives an outage\n")

    import ai_allocator
    monkeypatch.setattr(ai_allocator, "get_ai_client", lambda: None)

    result = _analyze(sp.portfolio_id)

    assert result.get("ai_mode") == "mechanical_fallback"
    assert (sp.portfolio_dir / "journal.md").read_text().strip() == \
        "## Thesis\nsurvives an outage"
    assert not (result.get("pending_journal") or {}).get("draft")
    _assert_closed_fallback_ledger(
        sp, menu_status="SKIPPED_AI_UNAVAILABLE",
    )


def test_ai_outage_returns_allocationresult_directly(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off, monkeypatch,
):
    """Pin the type at the boundary, not just its downstream effect."""
    sp = _seed(seed_portfolio)
    import ai_allocator
    from portfolio_state import load_portfolio_state
    from market_regime import MarketRegime
    monkeypatch.setattr(ai_allocator, "get_ai_client", lambda: None)

    state = load_portfolio_state(fetch_prices=False, portfolio_id=sp.portfolio_id)
    out = ai_allocator.run_ai_allocation(
        state=state, layer1_sells=[], scored_candidates=[], sector_map={},
        regime=MarketRegime.BULL, warning_severity=0, strategy_dna="",
        info_cache={}, regime_analysis=None, prompt_extras=None, mode="full",
        trace=None, effective_stops={},
    )
    assert isinstance(out, ai_allocator.AllocationResult)
    assert out.ai_mode == "mechanical_fallback"
    assert out.journal_draft is None and out.claim_set == []


def test_commit_exception_still_writes_exactly_one_recovery_record(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com,
    mock_news_off, monkeypatch,
):
    """BLOCKER: an exception from commit_journal was swallowed with no recovery
    record, so the cycle's fills were never narrated AND never surfaced as
    unreconciled — silently lost."""
    sp = _seed(seed_portfolio)
    import portfolio_journal as pj
    monkeypatch.setattr(
        pj, "commit_journal",
        lambda *a, **k: (_ for _ in ()).throw(OSError("disk exploded")))

    analysis = _analysis_with_draft(
        sp, "## Thesis\ndraft",
        [{"proposal_id": "p1", "ticker": "BRO", "action_type": "SELL",
          "shares": 10, "price": 60.0, "validation_status": "rejected"}])
    mock_anthropic.next_response = _finalizer_response(
        "## Thesis\nI intended to exit BRO; it did not execute.")

    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    pending_dir = sp.portfolio_dir / "journal_pending"
    records = sorted(pending_dir.glob("*.json"))
    assert len(records) == 1, f"expected exactly one recovery record, got {records}"
    rec = json.loads(records[0].read_text())
    assert rec["trace_id"] == "trace-exec-1"
    assert "disk exploded" in rec["last_error"]
    assert rec["reconciliation"]["not_executed"][0]["ticker"] == "BRO"


def test_unreconciled_cycles_surface_with_no_journal_at_all(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """A desk whose FIRST finalization failed has no journal.md — the moment it
    most needs telling that trades happened."""
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    assert not (sp.portfolio_dir / "journal.md").exists()

    import journal_finalizer as jf
    jf.write_pending(sp.portfolio_id, {
        "trace_id": "lost-cycle",
        "created_at": "2026-07-27T10:00:00",
        "outcome": "FULL",
        "draft": "d",
        "reconciliation": {
            "executed": [{"proposal_id": "p1", "ticker": "ZZZ", "action": "BUY",
                          "shares": 10, "price": 12.5,
                          "transaction_id": "tx1"}],
            "not_executed": [],
        },
        "ledger": {}, "attempts": 1,
    })

    mock_anthropic.next_response = _alloc_response(journal_update="## Thesis\nx")
    _analyze(sp.portfolio_id)
    prompt = _last_prompt(mock_anthropic)
    assert "UNRECONCILED CYCLES" in prompt
    assert "ZZZ" in prompt


def test_superseded_cycle_is_recorded_in_its_trace(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off,
):
    """An abandoned draft never reaches journal.md, so the trace is the only
    place it survives — and must say it was abandoned, not still pending.

    Uses a slot with EXECUTABLE actions: a zero-action cycle is *resolved*
    (committed at analyze time), not abandoned, and correctly skips this path.
    """
    sp = _seed(seed_portfolio)
    import analysis_service
    from decision_trace import new_trace, save_trace

    trace = new_trace(sp.portfolio_id, sp.portfolio_id, "full", "ai_driven", {})
    save_trace(trace)
    trace_id = trace.trace_id

    analysis_service._write_slot(sp.portfolio_id, "full", {
        "approved": [{"original": {"ticker": "AAPL", "action_type": "BUY",
                                   "shares": 10, "price": 100.0,
                                   "proposal_id": "p1"}}],
        "modified": [], "trace_id": trace_id, "ai_mode": "claude",
        "pending_journal": {"portfolio_id": sp.portfolio_id,
                            "draft": "## Thesis\nabandoned thesis",
                            "claim_set": [], "created_at": "2026-07-27T10:00:00",
                            "committed": False},
    })

    analysis_service._record_superseded_slot(sp.portfolio_id, "full")

    trace_file = sp.portfolio_dir / "decisions" / f"{trace_id}.json"
    disp = (json.loads(trace_file.read_text()).get("disposition") or {})
    assert disp.get("state") == "superseded"
    assert "never committed" in disp.get("note", "")

    import portfolio_journal as pj
    assert not pj.already_committed(sp.portfolio_id, trace_id)
    assert not (sp.portfolio_dir / "journal.md").exists()


def test_resolved_cycle_is_not_marked_superseded(
    seed_portfolio, mock_yfinance, mock_public_com, mock_news_off,
):
    """A committed (HOLD / rejected / incubating) cycle is resolved, not
    abandoned — mislabelling it would misreport why it never executed."""
    sp = _seed(seed_portfolio)
    import analysis_service
    import portfolio_journal as pj
    from decision_trace import new_trace, save_trace

    trace = new_trace(sp.portfolio_id, sp.portfolio_id, "full", "ai_driven", {})
    save_trace(trace)
    pj.commit_journal(sp.portfolio_id, "## Thesis\nheld",
                      pj.OUTCOME_INTENTIONAL_HOLD, trace_id=trace.trace_id,
                      reconciliation={"executed": [], "not_executed": []})
    analysis_service._write_slot(sp.portfolio_id, "full", {
        "approved": [], "modified": [], "trace_id": trace.trace_id,
        "pending_journal": {"draft": "d", "claim_set": []},
    })

    analysis_service._record_superseded_slot(sp.portfolio_id, "full")

    trace_file = sp.portfolio_dir / "decisions" / f"{trace.trace_id}.json"
    assert not json.loads(trace_file.read_text()).get("disposition")


def test_incubating_analysis_has_one_truthful_terminal_evaluation(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """The service, not the inner analyzer, owns incubation finalization.

    Regression: a zero-action incubating run was first closed as an ordinary
    HOLD, then the service tried to reuse the stable close ID for
    INCUBATING_RESEARCH. The second append correctly failed as conflicting
    evidence, leaving the ledger with the wrong terminal reason.
    """
    mock_yfinance.prices = {}
    mock_public_com.prices = {}
    sp = _seed(seed_portfolio)
    from portfolio_registry import load_registry, save_registry
    registry = load_registry()
    registry["portfolios"][sp.portfolio_id]["status"] = "incubating"
    save_registry(registry)
    mock_anthropic.next_response = [
        _alloc_response(journal_update="## Thesis\nI would hold this cycle."),
        _finalizer_response("## Thesis\nNo orders can execute during incubation."),
    ]

    import analysis_service
    result = analysis_service.analyze(
        sp.portfolio_id, force=True, refresh_watchlist=False,
    )

    assert result["ai_mode"] == "claude"
    from evaluation_ledger import EventType, read_events, verify_ledger
    path = sp.portfolio_dir / "evaluation" / "ledger.jsonl"
    verification = verify_ledger(path)
    assert verification.ok, verification.errors
    closes = [
        event for event in read_events(path)
        if event.event_type == EventType.CYCLE_CLOSED.value
    ]
    assert len(closes) == 1
    assert closes[0].payload["disposition"] == "INCUBATING_RESEARCH"


def test_execution_dropped_outcome_reaches_the_journal(
    seed_portfolio, mock_anthropic, mock_yfinance, mock_public_com, mock_news_off,
):
    """Survived validation, dropped at fill time — not VALIDATION_REJECTED."""
    sp = _seed(seed_portfolio)
    analysis = _analysis_with_draft(
        sp, "## Thesis\ndraft",
        [{"proposal_id": "p1", "ticker": "SNA", "action_type": "BUY",
          "shares": 10, "price": 400.0, "validation_status": None}])
    mock_anthropic.next_response = _finalizer_response(
        "## Thesis\nMy SNA buy did not execute.")

    from unified_analysis import execute_approved_actions
    execute_approved_actions(analysis, portfolio_id=sp.portfolio_id)

    text = (sp.portfolio_dir / "journal.md").read_text()
    assert "outcome=EXECUTION_DROPPED" in text
    assert "VALIDATION_REJECTED" not in text
