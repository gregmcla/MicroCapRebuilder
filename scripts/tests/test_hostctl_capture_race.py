"""The nightly capture must not abort on a job that started in the same instant.

2026-10-23 03:00 ET: mcr-backup.service and a catch-up tick started 3 ms apart.
capture() read the reviewed units' cgroups, then found catch-up's brand-new
mcr process before systemd reported it inside mcr-catchup.service, called it
"unmanaged" and aborted on the first look. The failed backup unit then failed
every health check until morning. A process that is still outside every
reviewed unit after a short settle window must still abort the capture.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy" / "private-hosted"
CATCHUP = "mcr-catchup.service"


@pytest.fixture
def h(tmp_path, monkeypatch):
    for path in (str(DEPLOY), str(REPO / "scripts")):
        if path not in sys.path:
            monkeypatch.syspath_prepend(path)
    spec = importlib.util.spec_from_file_location("hostctl_capture_race", DEPLOY / "hostctl.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    clock = {"now": 1000.0}
    states = {u: {"ActiveState": "inactive", "MainPID": "0", "ControlGroup": ""} for u in mod.UNITS}
    mod._test_clock, mod._test_states = clock, states
    monkeypatch.setattr(mod, "_clock", lambda: clock["now"])
    monkeypatch.setattr(mod, "_sleep", lambda s: clock.__setitem__("now", clock["now"] + s))
    monkeypatch.setattr(mod, "systemd_properties", lambda unit: dict(states[unit]))
    monkeypatch.setattr(mod, "enabled", lambda: True)
    monkeypatch.setattr(mod, "profile", lambda: "canonical")
    monkeypatch.setattr(mod, "admission_ready", lambda: True)
    monkeypatch.setattr(mod, "service_authorized", lambda unit: True)
    monkeypatch.setattr(mod, "control_dir", lambda: tmp_path / "run")
    monkeypatch.setattr(mod, "quiescence", lambda: True)
    monkeypatch.setattr(mod, "create", lambda *a, **k: "native-snapshot")
    monkeypatch.setitem(sys.modules, "managed_backups", types.SimpleNamespace(configured_store=lambda: None))
    return mod


def capture(h):
    return h.capture(Path("/nonexistent/source.tar.gz"), Path("/nonexistent/backups"), timeout=600)


def test_job_starting_in_the_same_instant_is_waited_for_not_aborted(h, monkeypatch):
    """First look: catch-up's process exists but its unit is not reported yet.
    Next looks: the unit is active (the process is inside it), then it finishes.
    The capture waits for the job instead of aborting."""
    looks = {"n": 0}

    def unknown(properties):
        looks["n"] += 1
        if looks["n"] == 1:
            # systemd reports the new unit's cgroup just after this look
            h._test_states[CATCHUP] = {"ActiveState": "active", "MainPID": "4242",
                                       "ControlGroup": "/system.slice/mcr-catchup.service"}
            return [4242]
        if looks["n"] == 3:
            # the catch-up tick finishes
            h._test_states[CATCHUP] = {"ActiveState": "inactive", "MainPID": "0", "ControlGroup": ""}
        return []

    monkeypatch.setattr(h, "unknown_mcr_processes", unknown)
    assert capture(h) == "native-snapshot"
    assert looks["n"] >= 4


def test_active_unit_without_a_reported_cgroup_yet_is_rechecked(h, monkeypatch):
    looks = {"n": 0}

    def unknown(properties):
        looks["n"] += 1
        if looks["n"] == 1:
            raise RuntimeError("active unit has no inspectable cgroup")
        return []

    monkeypatch.setattr(h, "unknown_mcr_processes", unknown)
    assert capture(h) == "native-snapshot"


def test_a_process_outside_every_reviewed_unit_still_aborts(h, monkeypatch):
    monkeypatch.setattr(h, "unknown_mcr_processes", lambda properties: [9999])
    started = h._test_clock["now"]
    with pytest.raises(RuntimeError, match="unmanaged mcr-account process; snapshot aborted"):
        capture(h)
    waited = h._test_clock["now"] - started
    assert h.UNMANAGED_GRACE_SECONDS <= waited < h.UNMANAGED_GRACE_SECONDS + 5


def test_a_unit_whose_cgroup_never_appears_still_aborts(h, monkeypatch):
    def unknown(properties):
        raise RuntimeError("active unit has no inspectable cgroup")

    monkeypatch.setattr(h, "unknown_mcr_processes", unknown)
    with pytest.raises(RuntimeError, match="inspectable cgroup"):
        capture(h)


# ── zombies are not unmanaged writers ────────────────────────────────────

def _fake_proc(tmp_path, entries):
    """entries: pid -> (uid, state). A zombie stays in /proc but leaves its
    unit's cgroup.procs, so it must not be judged against cgroup membership."""
    proc = tmp_path / "proc"
    for pid, (uid, state) in entries.items():
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "status").write_text(f"Name:\tpython\nState:\t{state}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
    return proc


def test_zombie_is_not_an_unmanaged_process(h, tmp_path, monkeypatch):
    """2026-10-23: an unreaped API child (state Z, created 23:02 ET) sat in
    /proc but not in mcr-api.service's cgroup.procs; the 03:00 capture called
    it unmanaged and aborted. A zombie cannot run, write or hold a lease."""
    monkeypatch.setattr(h.pwd, "getpwnam", lambda name: types.SimpleNamespace(pw_uid=999))
    proc = _fake_proc(tmp_path, {851619: (999, "Z (zombie)"), 777: (999, "S (sleeping)"), 1: (0, "S (sleeping)")})
    assert h.unknown_mcr_processes({}, proc_root=proc) == [777]


def test_live_mcr_process_outside_units_is_still_unmanaged(h, tmp_path, monkeypatch):
    monkeypatch.setattr(h.pwd, "getpwnam", lambda name: types.SimpleNamespace(pw_uid=999))
    proc = _fake_proc(tmp_path, {4242: (999, "R (running)")})
    assert h.unknown_mcr_processes({}, proc_root=proc) == [4242]
