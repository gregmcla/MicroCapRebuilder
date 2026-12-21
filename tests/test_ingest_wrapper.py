"""Functional checks of cron/ingest.sh against a stub ingest script.

2026-10-22: on the VPS the evaluation grading pass ran inside the ingest
process and outlasted the 5400 s watchdog. The kill landed before the ingest
record was written, the wrapper printed an older run's record as its verdict,
and catch-up would have re-run the full ingest every tick. These tests run the
real wrapper in a scratch repo with short deadlines.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UNITS = REPO / "deploy" / "private-hosted" / "systemd"

STUB = r'''
import json, os, signal, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
calls = root / "calls.txt"
def note(text):
    with calls.open("a") as f:
        f.write(text + "\n")
note(" ".join(sys.argv[1:]))
if "--grade-only" in sys.argv:
    def term(*_):
        note("grade-terminated")
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, term)
    time.sleep(float(os.environ.get("STUB_GRADE_SECONDS", "0")))
    note("grade-finished")
    sys.exit(0)
time.sleep(float(os.environ.get("STUB_INGEST_SECONDS", "0")))
log = root / "data" / "market_store" / "meta" / "ingest_log.jsonl"
log.parent.mkdir(parents=True, exist_ok=True)
with log.open("a") as f:
    f.write(json.dumps({"ts": "this-run", "args": sys.argv[1:]}) + "\n")
'''

KNOBS = ("MCR_INGEST_TIMEOUT_SECONDS", "MCR_INGEST_JOB_BUDGET_SECONDS",
         "MCR_INGEST_SKIP_GRADING", "MCR_INGEST_RUN_GRADING", "MCR_GRADING_TERM_GRACE_SECONDS",
         "MCR_EFFICACY_TIMEOUT_SECONDS", "MCR_EFFICACY_MIN_SECONDS", "MCR_INGEST_SKIP_EFFICACY")


# Stand-in for scripts/factor_efficacy.py: records its argv, then behaves as told.
EFFICACY_STUB = r'''
import os, signal, sys, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
with (root / "efficacy_calls.txt").open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
def term(*_):
    with (root / "efficacy_calls.txt").open("a") as f:
        f.write("efficacy-terminated\n")
    raise SystemExit(143)
signal.signal(signal.SIGTERM, term)
time.sleep(float(os.environ.get("STUB_EFFICACY_SECONDS", "0")))
sys.exit(int(os.environ.get("STUB_EFFICACY_RC", "0")))
'''


@pytest.fixture
def repo(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash not available")
    (tmp_path / "cron").mkdir()
    for name in ("ingest.sh", "lockdir.sh"):
        shutil.copy(REPO / "cron" / name, tmp_path / "cron" / name)
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "activate").write_text("")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "ingest_daily.py").write_text(STUB)
    (tmp_path / "scripts" / "factor_efficacy.py").write_text(EFFICACY_STUB)
    return tmp_path


def run(repo, *args, **env):
    full = {k: v for k, v in os.environ.items() if k not in KNOBS}
    full.update(MCR_MARKET_DATA_LOCKDIR=str(repo / "lock"),
                MCR_ALLOW_WEEKEND_INGEST="1", **env)
    out = subprocess.run(["bash", str(repo / "cron" / "ingest.sh"), *args],
                         env=full, capture_output=True, text=True, timeout=120)
    log = "".join(p.read_text() for p in (repo / "cron" / "logs").glob("ingest_*.log"))
    calls_file = repo / "calls.txt"
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return out.returncode, log, calls


def test_record_is_kept_when_grading_hits_the_job_deadline(repo):
    rc, log, calls = run(repo, MCR_INGEST_RUN_GRADING="1", MCR_INGEST_JOB_BUDGET_SECONDS="3",
                         MCR_GRADING_TERM_GRACE_SECONDS="5", STUB_GRADE_SECONDS="60")
    assert rc == 0, log
    assert calls == ["--skip-grading", "--grade-only", "grade-terminated"]
    assert 'VERDICT: {"ts": "this-run"' in log
    assert "EVALUATION GRADING INCOMPLETE" in log


def test_grading_runs_to_completion_inside_the_budget(repo):
    rc, log, calls = run(repo, MCR_INGEST_RUN_GRADING="1", MCR_INGEST_JOB_BUDGET_SECONDS="60")
    assert rc == 0, log
    assert calls == ["--skip-grading", "--grade-only", "grade-finished"]
    assert "EVALUATION GRADING COMPLETE" in log


def test_timed_out_ingest_never_reports_an_older_record(repo):
    meta = repo / "data" / "market_store" / "meta"
    meta.mkdir(parents=True)
    (meta / "ingest_log.jsonl").write_text(json.dumps({"ts": "older-run"}) + "\n")
    rc, log, calls = run(repo, MCR_INGEST_TIMEOUT_SECONDS="1", STUB_INGEST_SECONDS="30")
    assert rc == 124, log
    assert "older-run" not in log
    assert "no ingest record written by this run" in log
    assert not any("--grade-only" in c for c in calls)


def test_grading_runs_by_default(repo):
    rc, log, calls = run(repo)
    assert rc == 0, log
    assert calls == ["--skip-grading", "--grade-only", "grade-finished"]
    assert "EVALUATION GRADING COMPLETE" in log
    assert 'VERDICT: {"ts": "this-run"' in log


def test_grading_can_be_turned_off(repo):
    rc, log, calls = run(repo, MCR_INGEST_RUN_GRADING="0")
    assert rc == 0, log
    assert calls == ["--skip-grading"]
    assert "EVALUATION GRADING OFF" in log
    assert 'VERDICT: {"ts": "this-run"' in log


def test_catchup_ingest_skips_grading_even_when_turned_on(repo):
    rc, log, calls = run(repo, MCR_INGEST_SKIP_GRADING="1", MCR_INGEST_RUN_GRADING="1")
    assert rc == 0, log
    assert calls == ["--skip-grading"]
    assert "EVALUATION GRADING SKIPPED" in log


def test_fundamentals_mode_never_grades(repo):
    rc, log, calls = run(repo, "--fundamentals-only")
    assert rc == 0, log
    assert calls == ["--fundamentals-only"]


def efficacy_calls(repo):
    path = repo / "efficacy_calls.txt"
    return path.read_text().splitlines() if path.exists() else []


def test_efficacy_refresh_runs_after_the_ingest_with_a_deadline_argument(repo):
    rc, log, _ = run(repo)
    assert rc == 0, log
    [call] = efficacy_calls(repo)
    assert re.fullmatch(r"--refresh-all --deadline \d+", call), call
    assert log.index("VERDICT") < log.index("FACTOR EFFICACY REFRESH START")
    assert "FACTOR EFFICACY REFRESH COMPLETE" in log


def test_a_failing_efficacy_refresh_never_changes_the_ingest_exit_code(repo):
    rc, log, _ = run(repo, STUB_EFFICACY_RC="3")
    assert rc == 0, log
    assert "FACTOR EFFICACY REFRESH INCOMPLETE (rc=3)" in log


def test_a_hung_efficacy_refresh_is_killed_at_its_own_deadline(repo):
    rc, log, _ = run(repo, MCR_EFFICACY_TIMEOUT_SECONDS="3", MCR_EFFICACY_MIN_SECONDS="1",
                     MCR_GRADING_TERM_GRACE_SECONDS="2", STUB_EFFICACY_SECONDS="60")
    assert rc == 0, log
    assert efficacy_calls(repo)[-1] == "efficacy-terminated"
    assert "FACTOR EFFICACY REFRESH TIMEOUT after 3s" in log
    assert "FACTOR EFFICACY REFRESH INCOMPLETE" in log


def test_efficacy_refresh_never_outlives_the_job_budget(repo):
    rc, log, _ = run(repo, MCR_INGEST_JOB_BUDGET_SECONDS="2", MCR_EFFICACY_TIMEOUT_SECONDS="1500",
                     MCR_EFFICACY_MIN_SECONDS="60")
    assert rc == 0, log
    assert efficacy_calls(repo) == []
    assert "FACTOR EFFICACY REFRESH SKIPPED: under 60s of job budget left" in log


def test_no_efficacy_refresh_after_a_failed_ingest_or_when_switched_off(repo):
    rc, log, _ = run(repo, MCR_INGEST_TIMEOUT_SECONDS="1", STUB_INGEST_SECONDS="30")
    assert rc == 124, log
    assert efficacy_calls(repo) == []
    assert "FACTOR EFFICACY REFRESH SKIPPED: the ingest did not complete" in log
    rc, log, _ = run(repo, MCR_INGEST_SKIP_EFFICACY="1")
    assert rc == 0, log
    assert efficacy_calls(repo) == []


def test_fundamentals_mode_never_refreshes_efficacy(repo):
    rc, log, _ = run(repo, "--fundamentals-only")
    assert rc == 0, log
    assert efficacy_calls(repo) == []


def _default(body, name):
    return int(re.search(r"\$\{%s:-(\d+)\}" % name, body).group(1))


def _start_timeout_seconds(unit):
    value = re.search(r"^TimeoutStartSec=(\d+)(h|min|s)?$",
                      (UNITS / unit).read_text(), re.M)
    return int(value.group(1)) * {"h": 3600, "min": 60, "s": 1, None: 1}[value.group(2)]


@pytest.mark.parametrize("unit", ["mcr-ingest.service", "mcr-catchup.service"])
def test_default_job_budget_finishes_inside_the_systemd_unit(unit):
    body = (REPO / "cron" / "ingest.sh").read_text()
    budget = _default(body, "MCR_INGEST_JOB_BUDGET_SECONDS")
    grace = _default(body, "MCR_GRADING_TERM_GRACE_SECONDS")
    assert _default(body, "MCR_INGEST_TIMEOUT_SECONDS") <= budget
    # The wrapper may overrun its budget by the TERM grace plus the KILL step.
    assert budget + grace + 60 < _start_timeout_seconds(unit)


# ── cron/scan.sh exit status ──────────────────────────────────────────────

SCAN_MCR_STUB = r'''#!/usr/bin/env bash
# Stub `mcr fetch`: exit with the code named for the desk in STUB_RC_<desk>,
# or STUB_RC_FLEET for the fleet-wide call.
desk=""
while [ "$#" -gt 0 ]; do
    if [ "$1" = "--portfolio" ]; then desk="$2"; shift; fi
    shift
done
if [ -z "$desk" ]; then exit "${STUB_RC_FLEET:-0}"; fi
var="STUB_RC_${desk//-/_}"
exit "${!var:-0}"
'''

FAKE_DATE = r'''#!/usr/bin/env bash
# A fixed weekday, so the scan's weekend guard never skips the test.
if [ "${1:-}" = "+%u" ]; then echo 3; else exec /bin/date "$@"; fi
'''


@pytest.fixture
def scan_repo(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash not available")
    (tmp_path / "cron").mkdir()
    for name in ("scan.sh", "lockdir.sh"):
        shutil.copy(REPO / "cron" / name, tmp_path / "cron" / name)
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "activate").write_text("")
    (tmp_path / "scripts").mkdir()
    for name in ("list_portfolios.py",):
        (tmp_path / "scripts" / name).write_text("print('max2')\n")
    for name, body in (("mcr", SCAN_MCR_STUB), ("bin/date", FAKE_DATE)):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)
    return tmp_path


def run_scan(repo, *args, **env):
    full = dict(os.environ, MCR_MARKET_DATA_LOCKDIR=str(repo / "lock"),
                PATH=f"{repo / 'bin'}:{os.environ['PATH']}", **env)
    out = subprocess.run(["bash", str(repo / "cron" / "scan.sh"), *args],
                         env=full, capture_output=True, text=True, timeout=60)
    log = "".join(p.read_text() for p in (repo / "cron" / "logs").glob("scan_*.log"))
    return out.returncode, log


def test_degraded_fleet_scan_is_not_a_job_failure(scan_repo):
    rc, log = run_scan(scan_repo, STUB_RC_FLEET="3")
    assert rc == 0, log
    assert "degraded" in log.lower()


def test_failed_fleet_scan_still_fails_the_job(scan_repo):
    rc, log = run_scan(scan_repo, STUB_RC_FLEET="1")
    assert rc == 1, log


def test_degraded_target_desk_is_reported_but_not_a_failure(scan_repo):
    rc, log = run_scan(scan_repo, "max", "max2", STUB_RC_max2="3")
    assert rc == 0, log
    assert "degraded: max2" in log


def test_failed_target_desk_fails_the_job_even_beside_a_degraded_one(scan_repo):
    rc, log = run_scan(scan_repo, "max2", "stan", STUB_RC_max2="3", STUB_RC_stan="1")
    assert rc == 1, log
