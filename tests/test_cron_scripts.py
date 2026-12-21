"""Tests for cron/ shell scripts — syntax, permissions, and watchdog behavior."""
import subprocess
import os
import stat
from pathlib import Path

CRON_DIR = Path(__file__).parent.parent / "cron"
SCRIPTS = ["scan.sh", "execute.sh", "update.sh", "api_watchdog.sh", "ingest.sh", "catchup.sh"]


def test_cron_dir_exists():
    """cron/ directory must exist."""
    assert CRON_DIR.is_dir(), f"cron/ directory not found at {CRON_DIR}"


def test_all_scripts_exist():
    """All scripts in SCRIPTS must be present."""
    for name in SCRIPTS:
        path = CRON_DIR / name
        assert path.exists(), f"Missing script: {path}"


def test_all_scripts_executable():
    """All scripts must have the executable bit set."""
    for name in SCRIPTS:
        path = CRON_DIR / name
        if path.exists():
            mode = os.stat(path).st_mode
            assert mode & stat.S_IXUSR, f"{name} is not executable (chmod +x missing)"


def test_all_scripts_pass_syntax_check():
    """All scripts must pass bash -n (syntax validation)."""
    for name in SCRIPTS:
        path = CRON_DIR / name
        if path.exists():
            result = subprocess.run(
                ["bash", "-n", str(path)],
                capture_output=True,
                text=True,
            )
            assert result.returncode == 0, (
                f"{name} failed bash syntax check:\n{result.stderr}"
            )


def test_all_scripts_have_shebang():
    """All scripts must start with #!/usr/bin/env bash."""
    for name in SCRIPTS:
        path = CRON_DIR / name
        if path.exists():
            first_line = path.read_text().splitlines()[0]
            assert first_line == "#!/usr/bin/env bash", (
                f"{name} missing shebang, got: {first_line!r}"
            )


def test_watchdog_exits_cleanly_when_api_healthy():
    """
    Watchdog must exit 0 AND not touch the log when API is up.
    Assumes the API is running (integration test — skip if port 8001 not listening).
    """
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    api_up = sock.connect_ex(("localhost", 8001)) == 0
    sock.close()

    if not api_up:
        import pytest
        pytest.skip("API not running on port 8001 — skipping watchdog live test")

    watchdog = CRON_DIR / "api_watchdog.sh"
    if not watchdog.exists():
        import pytest
        pytest.skip("api_watchdog.sh not yet created")

    log_path = CRON_DIR / "logs" / "api_watchdog.log"
    log_size_before = log_path.stat().st_size if log_path.exists() else 0

    env = os.environ.copy()
    # This test exercises only watchdog health behavior. The production
    # watchdog normally launches maintenance catch-up, which is intentionally
    # suppressed here so a test can never start a real scan or ingest.
    env["MCR_DISABLE_CATCHUP"] = "1"
    result = subprocess.run(
        ["bash", str(watchdog)],
        capture_output=True,
        text=True,
        cwd=str(CRON_DIR.parent),
        env=env,
    )

    assert result.returncode == 0, (
        f"Watchdog exited non-zero when API was healthy:\n{result.stderr}"
    )

    log_size_after = log_path.stat().st_size if log_path.exists() else 0
    assert log_size_after == log_size_before, (
        "Watchdog wrote to log when API was healthy — it may have restarted the API"
    )


def test_watchdog_spares_a_live_but_busy_api():
    """Regression guard for the 2026-07-23 incident: the watchdog killed a
    healthy-but-busy API mid-scan. It must now (a) distinguish a gone process
    from a slow one and (b) require consecutive failures before restarting a
    live-but-unhealthy API — never kill on the first missed health check."""
    watchdog = (CRON_DIR / "api_watchdog.sh")
    if not watchdog.exists():
        import pytest
        pytest.skip("api_watchdog.sh not present")
    body = watchdog.read_text()
    # Process-liveness gate: a gone process restarts now, a live one is judged
    # on strikes.
    assert "pgrep -f \"uvicorn api.main:app\"" in body
    # Consecutive-failure guard exists and is not a single strike.
    assert "STRIKE_LIMIT" in body
    assert "NOT killing" in body or "not killing" in body.lower()
    # The old unconditional first-failure kill must be gone: every pkill of the
    # API is now gated behind the RESTART decision.
    assert "if [ \"$RESTART\" -eq 1 ]" in body


def test_ingest_and_scan_share_the_market_data_lock():
    """Ingest and scan both hammer Yahoo and mutate the same bar caches.

    They must therefore serialize at the wrapper boundary.  The catch-up
    supervisor will retry a deferred scan after ingestion completes; allowing
    them to overlap instead turns batch fetches into timeout-heavy per-ticker
    fallbacks.
    """
    ingest = CRON_DIR / "ingest.sh"
    scan = CRON_DIR / "scan.sh"
    if not ingest.exists() or not scan.exists():
        import pytest
        pytest.skip("ingest.sh or scan.sh not present")

    ingest_body = ingest.read_text()
    scan_body = scan.read_text()

    shared = "/tmp/mcr_market_data.lock"
    assert shared in ingest_body
    assert shared in scan_body
    assert "/tmp/mcr_ingest.lock" not in ingest_body
    assert "/tmp/mcr_scan.lock" not in scan_body
    assert '"market-data job"' in ingest_body
    assert '"market-data job"' in scan_body


def test_ingest_has_hard_deadline_and_controlled_weekend_catchup():
    body = (CRON_DIR / "ingest.sh").read_text()
    assert 'MCR_INGEST_TIMEOUT_SECONDS:-5400' in body
    assert 'RC=124' in body
    assert 'MCR_ALLOW_WEEKEND_INGEST' in body
    assert 'mcr_release_lockdir "$LOCKDIR" "$$"' in body


def test_ingest_refreshes_factor_efficacy_as_bounded_telemetry():
    """The nightly efficacy refresh runs after the ingest record, under its own
    deadline inside the job budget, and can never change the ingest's exit code."""
    body = (CRON_DIR / "ingest.sh").read_text()
    start = body.index("Factor efficacy refresh")
    block = body[start:body.rindex("exit $RC")]
    assert body.index("EVALUATION GRADING") < start          # after the ingest + grading step
    assert 'scripts/factor_efficacy.py --refresh-all' in block
    assert 'MCR_EFFICACY_TIMEOUT_SECONDS:-1500' in block
    assert 'JOB_BUDGET_SECONDS' in block                      # never past the job budget
    assert 'run_with_deadline "$EFFICACY_SECONDS"' in block
    assert 'MCR_INGEST_SKIP_EFFICACY' in block
    assert 'RC=' not in block.replace("EFFICACY_RC=", "").replace("GRADE_RC=", "")
    assert body.rstrip().endswith("exit $RC")


def test_scan_wrapper_accepts_target_portfolios_for_catchup():
    """A stale desk must not make catch-up rescan the entire active fleet."""
    body = (CRON_DIR / "scan.sh").read_text()
    assert 'TARGETS=("$@")' in body
    assert '--portfolio "$portfolio_id" --scan --scan-only' in body
    assert 'OK_TARGETS=""' in body and 'FAILED_TARGETS=""' in body
    assert 'FAILED_TARGETS[*]' not in body
