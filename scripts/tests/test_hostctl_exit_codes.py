"""hostctl must hand the job's own exit code to systemd.

2026-10-22: on the VPS the first automatic catch-up failed its unit. Its scan
step ran `mcr fetch` through the hosted shim (`hostctl run cli`); MAX2's scan
completed degraded and `mcr fetch` exited 3, but hostctl ran the child with
check=True, so the 3 became a CalledProcessError traceback and exit 1. The
scan wrapper then counted MAX2 as a real failure. The same flattening turned a
lock deferral (75) from cron/scan.sh or cron/ingest.sh into 1, defeating the
units' SuccessExitStatus=75.
"""
import contextlib
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy" / "private-hosted"


@pytest.fixture
def hostctl(tmp_path, monkeypatch):
    for path in (str(DEPLOY), str(REPO / "scripts")):
        if path not in sys.path:
            monkeypatch.syspath_prepend(path)
    spec = importlib.util.spec_from_file_location("hostctl_exit_codes", DEPLOY / "hostctl.py")
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    root = tmp_path / "release"
    (root / "scripts").mkdir(parents=True)
    (root / "cron").mkdir()
    (root / "scripts" / "mcr.py").write_text("import sys\nsys.exit(int(sys.argv[1]))\n")
    (root / "cron" / "scan.sh").write_text('exit "${STUB_RC:-0}"\n')
    monkeypatch.setattr(h, "ROOT", root)
    monkeypatch.setattr(h, "enabled", lambda: True)
    monkeypatch.setattr(h, "profile", lambda: "canonical")
    monkeypatch.setattr(h, "service_authorized", lambda unit: True)
    monkeypatch.setattr(h, "writer_lease", contextlib.nullcontext)
    monkeypatch.setenv("TZ", "America/New_York")
    monkeypatch.chdir(tmp_path)
    return h


@pytest.mark.parametrize("rc", [0, 1, 3, 75, 124])
def test_cli_child_exit_code_is_returned_unchanged(hostctl, rc):
    assert hostctl.run_command("cli", [str(rc)]) == rc


@pytest.mark.parametrize("rc", [0, 3, 75])
def test_main_exits_with_the_child_code(hostctl, monkeypatch, rc):
    monkeypatch.setattr(sys, "argv", ["hostctl.py", "run", "cli", str(rc)])
    assert hostctl.main() == rc


def test_scheduled_scan_lock_deferral_reaches_systemd_as_75(hostctl, monkeypatch):
    monkeypatch.setenv("STUB_RC", "75")
    monkeypatch.setattr(sys, "argv", ["hostctl.py", "run", "scan"])
    assert hostctl.main() == 75


def test_child_killed_by_signal_maps_to_shell_convention(hostctl):
    (hostctl.ROOT / "scripts" / "mcr.py").write_text("import os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n")
    assert hostctl.run_command("cli", []) == 128 + 15


def test_unapproved_job_is_still_refused(hostctl, monkeypatch):
    monkeypatch.setattr(hostctl, "service_authorized", lambda unit: False)
    monkeypatch.setattr(sys, "argv", ["hostctl.py", "run", "scan"])
    assert hostctl.main() == 75  # refusal path unchanged: RuntimeError -> 75
