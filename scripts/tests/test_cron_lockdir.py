from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "cron" / "lockdir.sh"


def _run(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f'source "{HELPER}"\n{script}'],
        check=False,
        capture_output=True,
        text=True,
    )


def test_acquire_and_release_records_owner(tmp_path):
    lock = tmp_path / "job.lock"
    result = _run(
        f'mcr_acquire_lockdir "{lock}" scan 3600\n'
        f'rc=$?\ncat "{lock}/pid"\n'
        f'mcr_release_lockdir "{lock}" "$$"\n'
        f'printf "rc=%s exists=%s\\n" "$rc" "$([ -e "{lock}" ] && echo yes || echo no)"'
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].isdigit()
    assert lines[-1] == "rc=0 exists=no"


def test_live_owner_is_deferred_without_stealing(tmp_path):
    lock = tmp_path / "job.lock"
    lock.mkdir()
    (lock / "pid").write_text(f"{os.getpid()}\n")
    result = _run(
        f'mcr_acquire_lockdir "{lock}" scan 0\n'
        'rc=$?\nprintf "rc=%s message=%s\\n" "$rc" "$MCR_LOCK_MESSAGE"'
    )
    assert result.returncode == 0
    assert "rc=75" in result.stdout
    assert f"pid {os.getpid()}" in result.stdout
    assert (lock / "pid").read_text().strip() == str(os.getpid())


def test_dead_owner_is_recovered(tmp_path):
    lock = tmp_path / "job.lock"
    lock.mkdir()
    (lock / "pid").write_text("99999999\n")
    result = _run(
        f'mcr_acquire_lockdir "{lock}" ingest 3600\n'
        f'rc=$?\nprintf "rc=%s message=%s\\n" "$rc" "$MCR_LOCK_MESSAGE"\n'
        f'mcr_release_lockdir "{lock}" "$$"'
    )
    assert result.returncode == 0, result.stderr
    assert "rc=0" in result.stdout
    assert "Recovered abandoned ingest lock" in result.stdout
    assert not lock.exists()


def test_young_ownerless_legacy_lock_is_not_stolen(tmp_path):
    lock = tmp_path / "job.lock"
    lock.mkdir()
    result = _run(
        f'mcr_acquire_lockdir "{lock}" scan 3600\n'
        'rc=$?\nprintf "rc=%s message=%s\\n" "$rc" "$MCR_LOCK_MESSAGE"'
    )
    assert result.returncode == 0
    assert "rc=75" in result.stdout
    assert "no owner PID" in result.stdout
    assert lock.exists()


def test_old_ownerless_legacy_lock_is_recovered(tmp_path):
    lock = tmp_path / "job.lock"
    lock.mkdir()
    old = 1_700_000_000
    os.utime(lock, (old, old))
    result = _run(
        f'mcr_acquire_lockdir "{lock}" scan 1\n'
        f'rc=$?\nprintf "rc=%s message=%s\\n" "$rc" "$MCR_LOCK_MESSAGE"\n'
        f'mcr_release_lockdir "{lock}" "$$"'
    )
    assert result.returncode == 0, result.stderr
    assert "rc=0" in result.stdout
    assert "Recovered abandoned scan lock" in result.stdout
    assert not lock.exists()


def test_unexpected_lock_contents_fail_closed(tmp_path):
    lock = tmp_path / "job.lock"
    lock.mkdir()
    (lock / "mystery").write_text("do not delete")
    old = 1_700_000_000
    os.utime(lock, (old, old))
    result = _run(
        f'mcr_acquire_lockdir "{lock}" scan 1\n'
        'rc=$?\nprintf "rc=%s message=%s\\n" "$rc" "$MCR_LOCK_MESSAGE"'
    )
    assert result.returncode == 0
    assert "rc=1" in result.stdout
    assert "unexpected data" in result.stdout
    assert (lock / "mystery").read_text() == "do not delete"
