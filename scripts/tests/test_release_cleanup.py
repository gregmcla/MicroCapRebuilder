"""release_cleanup.py drops only the named, live, successful release's leftovers."""
import importlib.util
import json
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "private-hosted" / "release_cleanup.py"
_spec = importlib.util.spec_from_file_location("release_cleanup", _PATH)
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)


def _run_dir(root, name, ok=True):
    d = root / name
    (d / "restore" / "data").mkdir(parents=True)
    (d / "restore" / "data" / "book.csv").write_text("x")
    (d / "live.json").write_text(json.dumps({"ok": ok}))
    return d


@pytest.fixture
def server(tmp_path, monkeypatch):
    root = tmp_path / "lib"
    root.mkdir()
    release = tmp_path / "releases" / "v72-abc"
    release.mkdir(parents=True)
    (tmp_path / "current").symlink_to(release)
    monkeypatch.setattr(rc, "STATE_ROOT", root)
    monkeypatch.setattr(rc, "CURRENT", tmp_path / "current")
    monkeypatch.setattr(rc, "deploy_running", lambda: False)
    monkeypatch.setattr(rc, "mount_points", lambda: set())
    # plan() binds its defaults at import; route main() through the test roots.
    real = rc.plan
    monkeypatch.setattr(rc, "plan", lambda v, **k: real(v, state_root=root, current=tmp_path / "current", **k))
    return root


def test_apply_removes_only_this_releases_restore_copy(server):
    mine, older = _run_dir(server, "mcr-deploy-v72-r2"), _run_dir(server, "mcr-deploy-v71-r1")
    failed = _run_dir(server, "mcr-deploy-v72-r1", ok=False)
    longer = _run_dir(server, "mcr-deploy-v720-r1")
    assert rc.main(["v72", "--apply"]) == 0
    assert not (mine / "restore").exists() and (mine / "live.json").exists()
    assert all((d / "restore/data/book.csv").exists() for d in (older, failed, longer))


def test_without_apply_nothing_is_deleted(server):
    mine = _run_dir(server, "mcr-deploy-v72-r1")
    assert rc.main(["v72"]) == 0
    assert (mine / "restore/data/book.csv").exists()


@pytest.mark.parametrize("version", ["v71", "v7", "../v72", "72", ""])
def test_refuses_anything_but_the_live_release(server, version):
    _run_dir(server, "mcr-deploy-v71-r1")
    mine = _run_dir(server, "mcr-deploy-v72-r1")
    assert rc.main([version, "--apply"]) == 1
    assert (mine / "restore").exists() and (server / "mcr-deploy-v71-r1/restore").exists()


def test_refuses_a_failed_deploy_a_running_one_and_a_mount(server, monkeypatch):
    d = _run_dir(server, "mcr-deploy-v72-r1", ok=False)
    assert rc.main(["v72", "--apply"]) == 1
    (d / "live.json").write_text('{"ok": true}')
    monkeypatch.setattr(rc, "mount_points", lambda: {str(d / "restore" / "data")})
    assert rc.main(["v72", "--apply"]) == 1
    monkeypatch.setattr(rc, "mount_points", lambda: set())
    monkeypatch.setattr(rc, "deploy_running", lambda: True)
    assert rc.main(["v72", "--apply"]) == 1
    assert (d / "restore/data/book.csv").exists()


def test_unmounts_only_its_own_harness_workspace(server, monkeypatch):
    _run_dir(server, "mcr-deploy-v72-r1")
    work = server / "mcr-v72-linux" / "work"
    monkeypatch.setattr(rc, "mount_points", lambda: {str(work), str(server / "mcr-v71-linux" / "work")})
    calls = []
    monkeypatch.setattr(rc.subprocess, "run", lambda a, **k: calls.append(a))
    assert rc.main(["v72", "--apply"]) == 0
    assert calls == [["umount", str(work)]]
