"""mandate_gate.decide: eligibility, precedence and the coverage rules."""
import time

import mandate_gate as mg
import mandate_model as mm
import mandate_store as ms
import metadata_cache as mc

PID = "aifrontier"
DNA = "Invest only in AI companies."
CFG = {"strategy_dna": DNA, "mandate_gate": {"mode": "enforce"}, "max_positions": 10}


def _names(n, prefix="T"):
    return [f"{prefix}{i:03d}" for i in range(n)]


def _seed(verdicts, dna=DNA, with_facts=True):
    """verdicts: {ticker: 'in'|'out'|'borderline'} with matching facts and rows."""
    cache = {t: ({"longName": t, "industry": "Software", "longBusinessSummary": "s"}, time.time())
             for t in verdicts}
    if with_facts:
        mc.save_info_cache(cache)
    facts = mc.company_facts(list(verdicts))
    rows = []
    for t, v in verdicts.items():
        rows.append({"dna_hash": ms.dna_hash(dna), "ticker": t, "verdict": v, "reason": "r",
                     "basis": "description", "facts_hash": ms.facts_hash(facts[t]) if t in facts else "x",
                     "prompt_version": mm.PROMPT_VERSION, "model": "m", "judged_at": "2026-12-18T10:00:00"})
    if rows:
        ms.append_verdicts(PID, rows)


def _decide(pool, core=(), board_before=60, history=(), run=None, config=CFG):
    return mg.decide(PID, config, pool=list(pool), core=set(core), board_before=board_before,
                     history=list(history), run=run)


def _mix(n_in, n_out=0, n_border=0):
    d = {f"I{i:03d}": "in" for i in range(n_in)}
    d.update({f"O{i:03d}": "out" for i in range(n_out)})
    d.update({f"B{i:03d}": "borderline" for i in range(n_border)})
    return d


def test_94pct_blocks_96pct_passes():
    v = _mix(60, 40)
    pool = list(v) + [f"W{i:03d}" for i in range(6)]            # 100 judged of 106 = 94.3%
    _seed(v)
    d = _decide(pool)
    assert not d.passed and d.block["status"] == "blocked"
    assert d.reason == "mandate gate: 6 of 106 names have no verdict (waiting for the next pass); board kept"
    d = _decide(list(v) + ["W0", "W1", "W2", "W3"])             # 100 of 104 = 96.2%
    assert d.passed and d.reason is None and d.block["waiting"] == 4
    assert d.block["status"] == "pass" and d.block["coverage"] == round(100 / 104, 4)


def test_zero_eligible_blocks():
    v = _mix(0, 100)
    _seed(v)
    d = _decide(v)
    assert not d.passed
    assert d.reason == "mandate gate: only 0 names eligible (need 20); board kept"


def test_minimum_is_the_desks_healthy_board_when_lower():
    v = _mix(12, 50)
    _seed(v)
    assert _decide(v, config={**CFG, "max_positions": 5}).passed          # min(20, max(10, 10)) = 10
    assert not _decide(v, config={**CFG, "max_positions": 50}).passed     # min(20, 30) = 20


def test_collapse_under_half_median_blocks():
    v = _mix(30, 70)
    _seed(v)
    hist = [{"mode": "enforce", "status": "pass", "dna_hash": ms.dna_hash(DNA), "eligible": e}
            for e in (80, 70, 90, 100, 80)]
    d = _decide(v, history=hist)
    assert not d.passed
    assert d.reason == "mandate gate: only 30 names eligible, under half this desk's usual 80; board kept"
    assert _decide(v, history=hist[:1] + [{"mode": "enforce", "status": "pass",
                                             "dna_hash": ms.dna_hash(DNA), "eligible": 40}]).passed


def test_collapse_ignores_shadow_and_blocked_rows():
    v = _mix(30, 70)
    _seed(v)
    hist = [{"mode": "shadow", "status": "shadow", "eligible": 500},
            {"mode": "enforce", "status": "blocked", "eligible": 500}]
    assert _decide(v, history=hist).passed


def test_borderline_include_and_exclude():
    v = _mix(30, 10, 25)
    _seed(v)
    inc = _decide(v)
    assert inc.eligible == {t for t in v if t[0] in "IB"} and inc.block["eligible"] == 55
    exc = _decide(v, config={**CFG, "mandate_gate": {"mode": "enforce", "borderline": "exclude"}})
    assert exc.eligible == {t for t in v if t[0] == "I"}
    assert {t for t in v if t[0] in "BO"} <= exc.excluded
    assert inc.block["in"] == 30 and inc.block["out"] == 10 and inc.block["borderline"] == 25


def test_out_override_beats_pin():
    v = _mix(40, 10)
    _seed(v)
    ms.append_override(PID, "I000", "out")
    d = _decide(v, core={"I000", "I001"})
    assert "I000" not in d.eligible and "I000" in d.excluded
    assert d.core == {"I001"} and "I001" in d.eligible


def test_pin_beats_out_verdict():
    v = _mix(40, 10)
    _seed(v)
    d = _decide(v, core={"O000"})
    assert "O000" in d.eligible and "O000" in d.core and "O000" not in d.excluded
    assert d.block["eligible"] == 40 and d.block["core"] == 1


def test_pin_outside_the_judged_pool_is_still_eligible():
    v = _mix(40, 10)
    _seed(v)
    assert "ZZZ" in _decide(v, core={"ZZZ"}).eligible


def test_in_override_beats_out_verdict():
    v = _mix(40, 10)
    _seed(v)
    ms.append_override(PID, "O000", "in", "actually AI")
    d = _decide(v)
    assert "O000" in d.eligible and d.block["overrides_applied"] == 1


def test_override_counts_as_judged_without_a_verdict():
    v = _mix(40, 10)
    _seed(v)
    ms.append_override(PID, "NEW1", "in")
    d = _decide(list(v) + ["NEW1"])
    assert "NEW1" in d.eligible and d.block["waiting"] == 0


def test_overrides_survive_dna_change():
    v = _mix(40, 10)
    _seed(v)
    ms.append_override(PID, "O001", "in")
    new = {**CFG, "strategy_dna": "A different mandate entirely."}
    _seed(v, dna=new["strategy_dna"])
    d = mg.decide(PID, new, pool=list(v), core=set(), board_before=60, history=[])
    assert "O001" in d.eligible


def test_dna_edit_reason_names_previous_dna():
    v = _mix(40, 10)
    _seed(v)
    new = {**CFG, "strategy_dna": "A different mandate entirely."}
    d = mg.decide(PID, new, pool=list(v), core=set(), board_before=60, history=[])
    assert not d.passed
    assert d.reason == "mandate gate: board built under the previous DNA; re-judging (0 of 50 judged); board kept"


def test_corrupt_file_blocks_with_reason():
    path = ms.verdicts_path(PID)
    path.parent.mkdir(parents=True)
    path.write_text("{garbage\n")
    d = _decide(_names(50))
    assert not d.passed
    assert d.reason == "mandate gate: verdict file unreadable (moved aside); board kept"
    assert list(path.parent.glob("mandate_verdicts.corrupt-*"))


def test_store_error_from_the_judge_run_is_reported():
    run = mg.JudgeRun(store_error="verdict file unreadable (moved aside)")
    d = _decide(_names(50), run=run)
    assert d.reason == "mandate gate: verdict file unreadable (moved aside); board kept"


def test_new_desk_reason_says_no_board_yet():
    v = _mix(40, 10)
    _seed(v)
    d = _decide(list(v) + _names(20), board_before=0)
    assert not d.passed and d.reason.endswith("no board built yet")
    assert _decide(list(v) + _names(20), board_before=None).reason.endswith("no board built yet")


def test_coverage_causes():
    v = _mix(40, 10)
    _seed(v)
    pool = list(v) + _names(20)
    assert "model unavailable" in _decide(pool, run=mg.JudgeRun(stop_reason="no_client")).reason
    assert "daily budget reached" in _decide(pool, run=mg.JudgeRun(stop_reason="usd_cap")).reason
    d = _decide(pool, run=mg.JudgeRun(failed=set(_names(20))))
    assert "(20 failed)" in d.reason and d.block["failed"] == 20 and d.block["waiting"] == 0


def test_pass_running_is_named_as_the_cause():
    import fcntl
    v = _mix(40, 10)
    _seed(v)
    path = ms.pass_lock_path(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        d = _decide(list(v) + _names(20))
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    assert "a full pass is running" in d.reason


def test_first_enforced_true_until_a_pass_row_for_this_hash():
    v = _mix(40, 10)
    _seed(v)
    h = ms.dna_hash(DNA)
    assert _decide(v).first_enforced
    assert _decide(v, history=[{"mode": "enforce", "status": "pass", "dna_hash": "other"}]).first_enforced
    assert _decide(v, history=[{"mode": "shadow", "status": "shadow", "dna_hash": h}]).first_enforced
    assert not _decide(v, history=[{"mode": "enforce", "status": "pass", "dna_hash": h, "eligible": 40}]).first_enforced


def test_shadow_never_blocks():
    v = _mix(0, 100)
    _seed(v)
    cfg = {**CFG, "mandate_gate": {"mode": "shadow"}}
    d = mg.decide(PID, cfg, pool=list(v), core=set(), board_before=60, history=[])
    assert d.passed and d.block["status"] == "shadow" and d.block["reason"]


def test_changed_facts_do_not_count_as_judged():
    v = _mix(40, 10)
    _seed(v)
    mc.save_info_cache({"I000": ({"longName": "I000", "industry": "Software",
                                  "longBusinessSummary": "pivoted"}, time.time() + 5)})
    d = _decide(v)
    assert "I000" not in d.eligible and d.block["waiting"] == 1


def test_block_carries_run_costs():
    v = _mix(40, 10)
    _seed(v)
    run = mg.JudgeRun(requests=2, input_tokens=100, output_tokens=50, cost_usd=0.12, model="claude-sonnet-5-5")
    b = _decide(v, run=run).block
    assert (b["requests"], b["input_tokens"], b["output_tokens"], b["cost_usd"], b["model"]) == (
        2, 100, 50, 0.12, "claude-sonnet-5-5")
    assert b["mode"] == "enforce" and b["dna_hash"] == ms.dna_hash(DNA) and b["pool"] == 50


def test_default_history_reads_scan_health(tmp_path):
    import scan_health
    v = _mix(40, 10)
    _seed(v)
    scan_health.begin(PID, universe_intended=100, board_before=60, config={})
    scan_health.finish(PID, bars_covered=90, scored=90, survivors=90, candidates=80, board_after=60, config={},
                       mandate={"mode": "enforce", "status": "pass", "dna_hash": ms.dna_hash(DNA), "eligible": 40})
    d = mg.decide(PID, CFG, pool=list(v), core=set(), board_before=60)
    assert not d.first_enforced


EXCLUDE = {**CFG, "mandate_gate": {"mode": "enforce", "borderline": "exclude"}}


def test_dropping_borderline_is_not_a_collapse():
    """AI Frontier 2026-12-18: 239 eligible fell to 92 on the setting alone, and
    the blocked scan could never lower its own baseline."""
    v = _mix(30, 20, 60)
    _seed(v)
    h = ms.dna_hash(DNA)
    old = [{"mode": "enforce", "status": "pass", "dna_hash": h, "eligible": 90}]   # no borderline_policy key
    d = _decide(v, history=old, config=EXCLUDE)
    assert d.passed and d.first_enforced and d.block["borderline_policy"] == "exclude"
    # Under the new setting its own history still catches a real collapse.
    same = [{**old[0], "borderline_policy": "exclude"}]
    assert not _decide(v, history=same, config=EXCLUDE).passed


def test_narrower_dna_is_not_a_collapse():
    v = _mix(30, 70)
    _seed(v)
    assert _decide(v, history=[{"mode": "enforce", "status": "pass", "dna_hash": "older", "eligible": 400}]).passed


def test_fit_is_in_verdicts_in_overrides_and_pins():
    v = _mix(30, 10, 25)
    _seed(v)
    b = sorted(t for t in v if t[0] == "B")
    ms.append_override(PID, b[0], "in")
    d = _decide(v, core={b[1]})
    assert d.fit == {t for t in v if t[0] == "I"} | {b[0], b[1]}
    rows = [(b[2], 90), (b[0], 80), (b[3], 70)]
    assert d.fit_first(rows) == [rows[1], rows[0], rows[2]]
