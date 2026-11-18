"""Disposable file-state and orchestration tests; no services are started."""
import fcntl
import importlib.util
import json
import os
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy/private-hosted"


def load(name):
    spec = importlib.util.spec_from_file_location(name, DEPLOY / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path):
    app = tmp_path / "app"
    data = app / "data"
    data.mkdir(parents=True)
    (app / ".synthetic-mcr").touch()
    (data / "portfolios").mkdir()
    desk = data / "portfolios/synthetic"
    desk.mkdir()
    (desk / ".last_analysis.json").write_text('{"trace_id":"pending"}')
    (desk / "journal_pending").mkdir()
    (desk / "journal_pending/pending.json").write_text('{"trace_id":"pending"}')
    (desk / "execution_recovery").mkdir()
    (desk / "execution_recovery/old.json").write_text('{"trace_id":"old"}')
    (desk / ".write.lock").touch()
    (desk / ".unclassified.lock").write_text('durable unknown data')
    (data / "portfolios/retired-unregistered").mkdir()
    (data / "portfolios/retired-unregistered/journal.md").write_text('unique history')
    (data / "backups/old").mkdir(parents=True)
    (data / "backups/old/history.txt").write_text('legacy')
    logs = app / "cron/logs"
    logs.mkdir(parents=True)
    (logs / "receipt.log").write_text('synthetic receipt')
    return app, {"data": data, "cron/logs": logs}, tmp_path / "backups", tmp_path / "control"


def test_full_hidden_state_restore_without_backup_recursion(tree, tmp_path):
    _, roots, backups, controls = tree
    native = load("native_backup")
    snapshot = native.create(roots, backups, controls, synthetic=True, free_bytes=30*1024**3)
    doc = native.verified_snapshot(snapshot)
    names = doc["manifest"]["files"]
    assert "data/portfolios/synthetic/.last_analysis.json" in names
    assert "data/portfolios/synthetic/journal_pending/pending.json" in names
    assert "data/portfolios/synthetic/execution_recovery/old.json" in names
    assert "data/portfolios/retired-unregistered/journal.md" in names
    assert "data/portfolios/synthetic/.unclassified.lock" in names
    assert "data/portfolios/synthetic/.write.lock" not in names
    assert not any(name.startswith("data/backups/") for name in names)
    target = tmp_path / "restored"
    native.restore(snapshot, target)
    assert (target / "data/portfolios/retired-unregistered/journal.md").read_text() == "unique history"
    with pytest.raises(ValueError, match="must not exist"):
        native.restore(snapshot, target)


def test_corrupted_archive_is_rejected_before_restore(tree, tmp_path):
    _, roots, backups, controls = tree
    native = load("native_backup")
    snapshot = native.create(roots, backups, controls, synthetic=True, free_bytes=30*1024**3)
    with (snapshot / "state.tar.gz").open("ab") as handle:
        handle.write(b"tamper")
    target = tmp_path / "restored"
    with pytest.raises(ValueError, match="checksum"):
        native.restore(snapshot, target)
    assert not target.exists()


def test_budget_and_space_fail_preserve_legacy_and_completed_copies(tree):
    _, roots, backups, controls = tree
    native = load("native_backup")
    snapshot = native.create(roots, backups, controls, synthetic=True, free_bytes=30*1024**3)
    pinned = backups / "legacy-archive"
    pinned.mkdir()
    (pinned / "history").write_text("unique")
    with pytest.raises(ValueError, match="headroom"):
        native.create(roots, backups, controls, synthetic=True, free_bytes=0)
    with pytest.raises(ValueError, match="budget"):
        native.create(roots, backups, controls, synthetic=True, budget_bytes=1, free_bytes=30*1024**3)
    assert (pinned / "history").read_text() == "unique"
    native.verified_snapshot(snapshot)


def test_shared_writer_lease_blocks_snapshot(tree):
    _, roots, backups, controls = tree
    controls.mkdir()
    with (controls / "writers.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH)
        with pytest.raises(BlockingIOError):
            load("native_backup").create(roots, backups, controls, synthetic=True, free_bytes=30*1024**3)
    assert not list(backups.glob("native-*"))


def test_capture_detects_change_and_keeps_incomplete_only(tree, monkeypatch):
    _, roots, backups, controls = tree
    native = load("native_backup")
    original = native.inventory
    calls = []
    def inventory(roots):
        calls.append(1)
        if len(calls) == 2:
            (roots["data"] / "new-durable-record.json").write_text('{}')
        return original(roots)
    monkeypatch.setattr(native, "inventory", inventory)
    with pytest.raises(ValueError, match="changed"):
        native.create(roots, backups, controls, synthetic=True, free_bytes=30*1024**3)
    assert not list(backups.glob("native-*"))
    assert list(backups.glob(".incomplete-*"))


def test_state_symlink_and_output_overlap_refused(tree):
    _, roots, backups, controls = tree
    native = load("native_backup")
    with pytest.raises(ValueError, match="overlaps"):
        native.create(roots, roots["data"] / "new-output", controls, synthetic=True)
    (roots["data"] / "escape").symlink_to(controls)
    with pytest.raises(ValueError, match="symlink"):
        native.create(roots, backups, controls, synthetic=True)


def test_retention_preview_union_keeps_oldest_desk_floor(tree):
    _, _, backups, _ = tree
    books = backups / "books"
    for i in range(15):
        desk = books / f"snapshot-{i:02}" / f"desk-{i:02}"
        desk.mkdir(parents=True)
        os.utime(desk.parent, (i, i))
    legacy = backups / "legacy-archive"
    legacy.mkdir()
    (legacy / "unique").write_text("preserve")
    report = load("native_backup").retention_preview(backups, books)
    assert report["book_effective_count"] == 15
    assert not report["book_candidates"]
    assert report["preview_only"]
    assert (legacy / "unique").exists()


def test_hosted_book_retention_never_prunes(monkeypatch, tmp_path):
    import backup_books
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    monkeypatch.setenv("MCR_BOOK_BACKUP_DIR", str(tmp_path / "books"))
    old = tmp_path / "books" / "old"
    old.mkdir(parents=True)
    (old / "unique-history").write_text("preserve")
    os.utime(old, (1, 1))
    backup_books._prune_old()
    assert (old / "unique-history").exists()


def test_per_boot_arm_and_fence_block_new_writers(monkeypatch, tmp_path):
    import hosted_runtime as runtime
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    monkeypatch.setenv("MCR_HOSTED_PROFILE", "canonical")
    monkeypatch.setenv("MCR_CONTROL_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        with runtime.writer_lease():
            pytest.fail("unarmed writer admitted")
    (tmp_path / "armed").touch()
    with runtime.writer_lease():
        pass
    (tmp_path / "fenced").touch()
    with pytest.raises(RuntimeError):
        with runtime.writer_lease():
            pytest.fail("fenced writer admitted")


def test_daemon_worker_count_covers_queued_and_running(monkeypatch):
    import hosted_runtime as runtime
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    release = threading.Event()
    before = runtime.activity()["background_workers"]
    worker = runtime.tracked_thread(target=lambda: release.wait(5), daemon=True)
    worker.start()
    try:
        assert runtime.activity()["background_workers"] == before + 1
    finally:
        release.set()
        worker.join(5)
    assert runtime.activity()["background_workers"] == before


def test_timer_schedule_preserves_et_dst_and_manual_actions():
    schedule = json.loads((DEPLOY / "schedule.json").read_text())
    assert not schedule["auto_analyze"] and not schedule["auto_execute"]
    # Descriptive only (no code reads it): the job timers run on the server.
    # Analyze and execute stay manual whatever this says.
    assert schedule["timers_installed_enabled"] is True
    et = ZoneInfo(schedule["timezone"])
    utc = ZoneInfo("UTC")
    assert datetime(2026, 3, 6, 6, 30, tzinfo=et).astimezone(utc).hour == 11
    assert datetime(2026, 3, 9, 6, 30, tzinfo=et).astimezone(utc).hour == 10
    assert datetime(2026, 10, 30, 17, tzinfo=et).astimezone(utc).hour == 21
    assert datetime(2026, 11, 2, 17, tzinfo=et).astimezone(utc).hour == 22
    for timer in (DEPLOY / "systemd").glob("*.timer"):
        assert "Persistent=false" in timer.read_text()
        assert "America/New_York" in timer.read_text()


def test_packager_determinism_excludes_state_secrets_and_tests(tmp_path):
    builder = load("build_package")
    app = tmp_path / "app"
    for rel, content in {"api/main.py": "print('synthetic')", "cron/scan.sh": "#!/bin/bash\ntrue", "cron/logs/private.txt": "private", "api/secrets.env": "SECRET=synthetic",
                         "data/portfolios.json": "private runtime", "scripts/tests/test_private.py": "private fixture",
                         "dashboard/dist/index.html": "<html>synthetic</html>",
                         "deploy/private-hosted/source-snapshot.json": '{"base_commit":"synthetic","source_overlays":{}}'}.items():
        path = app / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    subprocess.run(['git', 'init', '-q', str(app)], check=True)
    subprocess.run(['git', 'add', '--', 'api/main.py', 'cron/scan.sh'], cwd=app, check=True)
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                    '-c', 'user.name=Synthetic Test', '-c',
                    'user.email=synthetic@example.invalid', 'commit', '-qm', 'fixture'],
                   cwd=app, check=True)
    first = builder.build(app, tmp_path / "first.tar.gz")
    second = builder.build(app, tmp_path / "second.tar.gz")
    assert first["sha256"] == second["sha256"]
    manifest = json.loads((tmp_path / "first.tar.gz.manifest.json").read_text())
    assert "cron/scan.sh" in manifest["files"]
    assert not any(name.startswith("cron/logs/") for name in manifest["files"])
    assert not any(name.startswith("data/") or name.endswith(".env") or "/tests/" in name for name in manifest["files"])
    with pytest.raises(ValueError, match="already exists"):
        builder.build(app, tmp_path / "first.tar.gz")
    (app / "api/key.py").write_text("-----BEGIN PRIVATE KEY-----\n" + "A" * 64 + "\n-----END PRIVATE KEY-----\n")
    with pytest.raises(ValueError, match="private key"):
        builder.build(app, tmp_path / "refused.tar.gz")


def test_packaged_provenance_distinguishes_overlay_from_commit(tmp_path, monkeypatch):
    import coverage_capture as capture
    monkeypatch.setattr(capture, "_REPO_ROOT", tmp_path)
    (tmp_path / "BUILD-MANIFEST.json").write_text(json.dumps({"base_commit": "a"*40, "source_overlays": {"code.py": "changed"}}))
    assert capture.git_sha() is None
    assert capture.artifact_provenance()["source_overlays"] == {"code.py": "changed"}


@pytest.fixture
def controller(monkeypatch, tmp_path):
    ctl = load("hostctl")
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    monkeypatch.setenv("MCR_HOSTED_PROFILE", "canonical")
    monkeypatch.setenv("MCR_CONTROL_DIR", str(tmp_path / "controls"))
    ctl.control_dir().mkdir()
    (ctl.control_dir() / "armed").write_text(json.dumps({'services': ['mcr-api.service', 'mcr-backup.timer']}))
    states = {unit: "inactive" for unit in ctl.UNITS}
    states["mcr-api.service"] = "active"
    commands = []
    monkeypatch.setattr(ctl, "systemd_properties", lambda unit: {"ActiveState": states[unit]})
    monkeypatch.setattr(ctl, "unit_children", lambda row: [])
    monkeypatch.setattr(ctl, "unknown_mcr_processes", lambda rows: [])
    def run(command, **kwargs):
        commands.append(command)
        states[command[2]] = "inactive" if command[1] == "stop" else "active"
    monkeypatch.setattr(ctl.subprocess, "run", run)
    return ctl, states, commands


def test_drain_timeout_does_not_stop_or_capture(controller, monkeypatch, tmp_path):
    ctl, states, commands = controller
    monkeypatch.setattr(ctl, "quiescence", lambda: False)
    monkeypatch.setattr(ctl, "create", lambda *a, **k: pytest.fail("capture while busy"))
    with pytest.raises(RuntimeError, match="timed out"):
        ctl.capture(tmp_path / "artifact", tmp_path / "backups", timeout=0)
    assert commands == [] and states["mcr-api.service"] == "active"
    assert not (ctl.control_dir() / "fenced").exists()


def test_unmanaged_writer_aborts_without_stop(controller, monkeypatch, tmp_path):
    ctl, _, commands = controller
    monkeypatch.setattr(ctl, "unknown_mcr_processes", lambda rows: [999])
    with pytest.raises(RuntimeError, match="unmanaged"):
        ctl.capture(tmp_path / "artifact", tmp_path / "backups", timeout=0)
    assert commands == []


def test_snapshot_failure_restarts_only_original_services(controller, monkeypatch, tmp_path):
    from types import SimpleNamespace
    ctl, states, commands = controller
    monkeypatch.setattr(ctl, "quiescence", lambda: True)
    def fail(*args, **kwargs):
        assert (ctl.control_dir() / "fenced").exists()
        assert states["mcr-api.service"] == "inactive"
        raise ValueError("synthetic failed snapshot")
    monkeypatch.setattr(ctl, "create", fail)
    with pytest.raises(ValueError):
        ctl.capture_main(SimpleNamespace(source_package=tmp_path / "artifact", backup_root=tmp_path / "backups", budget_bytes=0, timeout=10))
    assert commands == [["systemctl", "stop", "mcr-api.service"], ["systemctl", "start", "mcr-api.service"]]
    assert not (ctl.control_dir() / "fenced").exists()


def test_measured_budget_checks_archive_and_metadata_overhead(tree):
    _, roots, backups, controls = tree
    native = load("native_backup")
    raw = sum(row["size"] for row in native.inventory(roots)["files"].values())
    with pytest.raises(ValueError, match="actual compressed"):
        native.create(roots, backups, controls, synthetic=True, budget_bytes=raw, free_bytes=30*1024**3)
    assert not list(backups.glob("native-*"))
    assert list(backups.glob(".incomplete-*"))


def test_managed_uuid_native_cap_stops_capture_without_pruning(tree, tmp_path, monkeypatch):
    import managed_backups as managed
    _,roots,_,controls=tree
    (tmp_path/'.synthetic-mcr').touch()
    managed.enroll(tmp_path/'new-managed',tmp_path/'authority/policy.json','synthetic',synthetic=True)
    store=managed.Store(tmp_path/'authority/policy.json')
    for i in range(14):
        stage=store.root/'native'/f'.new-{i}'; stage.mkdir(); (stage/'state').write_text('synthetic')
        store.complete(stage,'native',['desk'],capture_id='old')
    monkeypatch.setenv('MCR_PRIVATE_HOSTED','1'); monkeypatch.setenv('MCR_ROTATION_ENABLED','1')
    monkeypatch.setenv('MCR_ROTATION_POLICY_FILE',str(store.policy_file))
    with pytest.raises(ValueError,match='count limit'):
        load('native_backup').create(roots,store.root/'native',controls,synthetic=True,free_bytes=30*1024**3)
    assert len(store.records())==14



def test_fenced_managed_capture_verifies_full_native_before_book_rotation(tree,tmp_path,monkeypatch):
    import managed_backups as managed
    _,roots,_,controls=tree
    controls.mkdir(); (controls/'fenced').touch()
    (tmp_path/'.synthetic-mcr').touch()
    managed.enroll(tmp_path/'new-managed',tmp_path/'authority/policy.json','synthetic',synthetic=True)
    store=managed.Store(tmp_path/'authority/policy.json')
    legacy=store.root.parent/'legacy'; legacy.mkdir(); (legacy/'unique').write_text('preserve')
    for i in range(11):
        stage=store.root/'books'/f'.new-{i}'; stage.mkdir(); (stage/'book').write_text('synthetic')
        store.complete(stage,'books',['synthetic'])
    monkeypatch.setenv('MCR_PRIVATE_HOSTED','1'); monkeypatch.setenv('MCR_ROTATION_ENABLED','1')
    monkeypatch.setenv('MCR_ROTATION_POLICY_FILE',str(store.policy_file))
    result=load('hostctl').managed_capture(roots,store,controls,synthetic=True,free_bytes=30*1024**3)
    doc=load('native_backup').verified_snapshot(result)
    assert 'data/portfolios/retired-unregistered/journal.md' in doc['manifest']['files']
    assert set(store.receipt(result)['desks'])=={'synthetic','retired-unregistered'}
    assert len([row for row in store.records() if row['kind']=='books'])==10
    assert (legacy/'unique').read_text()=='preserve'
    restored=tmp_path/'fresh-restore'; load('native_backup').restore(result,restored)
    assert (restored/'data/portfolios/synthetic/.last_analysis.json').read_text()=='{"trace_id":"pending"}'
