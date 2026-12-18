"""mandate_gate.judge: what to send, caps, and never saving a failure."""
import threading
import time
from datetime import datetime, timedelta

import httpx
import pytest

import mandate_gate as mg
import mandate_model as mm
import mandate_store as ms
import metadata_cache as mc

from .mandate_fakes import fake_client

PID = "aifrontier"
DNA = "Invest only in AI companies."


def _seed_facts(tickers, summary="Makes AI things.", **extra):
    cache = {t: ({"longName": f"{t} Inc", "sector": "Technology", "industry": "Software",
                  "marketCap": 1e9, "longBusinessSummary": summary, **extra}, time.time())
             for t in tickers}
    mc.save_info_cache(cache)


def _judge(tickers, client, **kw):
    args = dict(client=client, kind="scan", max_names=80, max_usd_per_day=5.0, deadline_s=60, concurrency=2)
    args.update(kw)
    return mg.judge(PID, DNA, tickers, **args)


def _names(n, prefix="T"):
    return [f"{prefix}{i:03d}" for i in range(n)]


def test_valid_batch_writes_verdicts_with_hashes():
    _seed_facts(["NVDA", "AMD"])
    client, cap = fake_client(lambda t: "in" if t == "NVDA" else "borderline")
    run = _judge(["NVDA", "AMD"], client)
    assert run.judged == 2 and run.sent == 2 and not run.failed and run.requests == 1
    rows = ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker
    assert rows["NVDA"]["verdict"] == "in" and rows["AMD"]["verdict"] == "borderline"
    facts = mc.company_facts(["NVDA"])["NVDA"]
    assert rows["NVDA"]["facts_hash"] == ms.facts_hash(facts)
    assert rows["NVDA"]["prompt_version"] == mm.PROMPT_VERSION
    assert rows["NVDA"]["model"] == "claude-sonnet-5-5" and rows["NVDA"]["basis"] == "description"
    assert ms.spent_today_usd(PID) == pytest.approx(run.cost_usd) and run.cost_usd > 0


def test_failed_batch_writes_nothing_and_is_retried():
    _seed_facts(["NVDA", "AMD"])
    bad, _ = fake_client(status=500)
    run = _judge(["NVDA", "AMD"], bad)
    assert run.failed == {"NVDA", "AMD"} and run.judged == 0 and run.errors
    assert not ms.verdicts_path(PID).exists()
    good, cap = fake_client()
    run2 = _judge(["NVDA", "AMD"], good)
    assert run2.judged == 2 and not run2.failed


@pytest.mark.parametrize("kw", [
    {"mutate": lambda rows: rows[:-1]},
    {"mutate": lambda rows: rows + [{"ticker": "ZZZ", "verdict": "in", "reason": "x"}]},
    {"raw_text": "{oops"},
    {"stop_reason": "refusal", "raw_text": ""},
    {"error": httpx.ReadTimeout("slow")},
])
def test_every_failure_kind_saves_nothing(kw):
    _seed_facts(["NVDA", "AMD"])
    client, _ = fake_client(**kw)
    run = _judge(["NVDA", "AMD"], client)
    assert run.failed == {"NVDA", "AMD"} and run.judged == 0
    assert not ms.verdicts_path(PID).exists()


def test_current_verdicts_are_not_resent():
    _seed_facts(["NVDA", "AMD"])
    client, cap = fake_client()
    _judge(["NVDA", "AMD"], client)
    n = cap.n
    run = _judge(["NVDA", "AMD"], client)
    assert run.sent == 0 and run.requests == 0 and cap.n == n


def test_facts_change_rejudges():
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    _judge(["NVDA"], client)
    _seed_facts(["NVDA"], summary="Pivoted to selling soap.")
    run = _judge(["NVDA"], client)
    assert run.sent == 1 and cap.n == 2


def test_name_only_upgrades_when_summary_appears():
    _seed_facts(["ANT"], summary="")
    client, cap = fake_client()
    _judge(["ANT"], client)
    assert ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker["ANT"]["basis"] == "name_only"
    _seed_facts(["ANT"], summary="Anthropic builds AI models.")
    run = _judge(["ANT"], client)
    assert run.sent == 1
    assert ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker["ANT"]["basis"] == "description"


def test_prompt_version_change_rejudges(monkeypatch):
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    _judge(["NVDA"], client)
    monkeypatch.setattr(mm, "PROMPT_VERSION", 2)
    assert _judge(["NVDA"], client).sent == 1


def test_force_resends_current_verdicts():
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    _judge(["NVDA"], client)
    assert _judge(["NVDA"], client, force=True).sent == 1


def test_aged_verdicts_are_queued_last_and_still_resent():
    _seed_facts(["OLD", "NEW"])
    facts = mc.company_facts(["OLD"])["OLD"]
    old = (datetime.now() - timedelta(days=200)).isoformat(timespec="seconds")
    ms.append_verdicts(PID, [{
        "dna_hash": ms.dna_hash(DNA), "ticker": "OLD", "verdict": "in", "reason": "x", "basis": "description",
        "facts_hash": ms.facts_hash(facts), "prompt_version": mm.PROMPT_VERSION, "model": "m", "judged_at": old}])
    assert mg.verdict_status(ms.load_verdicts(PID, ms.dna_hash(DNA)).by_ticker["OLD"],
                             ms.facts_hash(facts)) == "aged"
    client, cap = fake_client()
    run = _judge(["OLD", "NEW"], client)
    assert cap.sent_batches == [["NEW", "OLD"]] and run.judged == 2


def test_rollback_reuses_old_hash_without_a_call():
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    mg.judge(PID, "DNA version A", ["NVDA"], client=client, kind="pass", max_names=80,
             max_usd_per_day=5.0, deadline_s=60, concurrency=1)
    mg.judge(PID, "DNA version B", ["NVDA"], client=client, kind="pass", max_names=80,
             max_usd_per_day=5.0, deadline_s=60, concurrency=1)
    n = cap.n
    run = mg.judge(PID, "DNA version A", ["NVDA"], client=client, kind="scan", max_names=80,
                   max_usd_per_day=5.0, deadline_s=60, concurrency=1)
    assert run.sent == 0 and cap.n == n


def test_names_cap_leaves_rest_skipped():
    names = _names(100)
    _seed_facts(names)
    client, cap = fake_client()
    run = _judge(names, client, max_names=80)
    assert cap.n == 2 and run.sent == 80 and run.stop_reason == "names_cap"
    assert run.skipped == set(names[80:]) and len(run.skipped) == 20


def test_batches_are_forty_names():
    names = _names(90)
    _seed_facts(names)
    client, cap = fake_client()
    _judge(names, client, max_names=500, concurrency=1)
    assert [len(b) for b in cap.sent_batches] == [40, 40, 10]


def test_usd_cap_stops_before_the_call():
    _seed_facts(["NVDA"])
    ms.record_spend(PID, kind="pass", requests=1, input_tokens=1, output_tokens=1, cost_usd=4.999)
    client, cap = fake_client()
    run = _judge(["NVDA"], client)
    assert run.stop_reason == "usd_cap" and cap.n == 0 and run.skipped == {"NVDA"}
    assert not ms.verdicts_path(PID).exists()


def test_daily_cap_counts_spend_from_both_kinds():
    names = _names(120)
    _seed_facts(names)
    ms.record_spend(PID, kind="pass", requests=1, input_tokens=1, output_tokens=1, cost_usd=2.0)
    ms.record_spend(PID, kind="scan", requests=1, input_tokens=1, output_tokens=1, cost_usd=2.85)
    # Each real batch costs about $0.089 (14,600 in, 6,000 out); 4.85 spent leaves room for one.
    client, cap = fake_client(input_tokens=14600, output_tokens=6000)
    run = _judge(names, client, max_names=500, concurrency=1)
    assert run.stop_reason == "usd_cap" and cap.n == 1 and run.sent == 40
    assert len(run.skipped) == 80


def test_deadline_stops_new_batches(monkeypatch):
    names = _names(120)
    _seed_facts(names)
    ticks = iter([0.0, 1.0, 2.0, 100.0, 100.0, 100.0, 100.0])
    monkeypatch.setattr(mg, "_clock", lambda: next(ticks, 100.0))
    client, cap = fake_client()
    run = _judge(names, client, max_names=500, concurrency=1, deadline_s=45)
    assert run.stop_reason == "deadline" and 0 < cap.n < 3 and run.skipped


def test_no_judging_threads_survive():
    names = _names(100)
    _seed_facts(names)
    client, _ = fake_client()
    _judge(names, client, max_names=500, concurrency=4)
    assert not [t for t in threading.enumerate() if t.name.startswith("mandate-judge")]


def test_waiting_names_without_facts_are_not_sent():
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    run = _judge(["NVDA", "NEWCO"], client)
    assert run.waiting == {"NEWCO"} and run.sent == 1 and cap.sent_batches == [["NVDA"]]


def test_no_client_judges_nothing():
    _seed_facts(["NVDA"])
    run = _judge(["NVDA"], None)
    assert run.stop_reason == "no_client" and run.judged == 0
    assert not ms.verdicts_path(PID).exists()


def test_corrupt_verdict_file_sends_nothing_and_reports_store_error():
    _seed_facts(["NVDA"])
    path = ms.verdicts_path(PID)
    path.parent.mkdir(parents=True)
    path.write_text("{garbage\n")
    client, cap = fake_client()
    run = _judge(["NVDA"], client)
    assert run.store_error and cap.n == 0 and run.judged == 0


def test_progress_callback_reports_names_done():
    names = _names(90)
    _seed_facts(names)
    client, _ = fake_client()
    seen = []
    _judge(names, client, max_names=500, concurrency=1, on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(40, 90), (80, 90), (90, 90)]


def test_duplicate_and_lowercase_tickers_are_folded():
    _seed_facts(["NVDA"])
    client, cap = fake_client()
    run = _judge(["nvda", "NVDA", " nvda "], client)
    assert run.sent == 1 and cap.sent_batches == [["NVDA"]]
