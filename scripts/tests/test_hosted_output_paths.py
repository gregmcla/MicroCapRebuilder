"""Exercise real output writers with immutable code and writable synthetic state.

The mkdir guard models Linux EROFS even when pytest runs as root. It follows
the approved root data symlink, so only writes that stay in code are refused.
No backup-path override is installed: the application's default must work.
"""
import errno
import importlib.util
import json
import os
import shutil
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1]


@pytest.fixture
def hosted_layout(tmp_path, monkeypatch):
    release = tmp_path / "release"
    scripts = release / "scripts"
    scripts.mkdir(parents=True)
    state = tmp_path / "state"
    state.mkdir()
    (release / "data").symlink_to(state, target_is_directory=True)
    source = Path(os.environ.get("MCR_QA_WRITE_PATH_SOURCE", str(SCRIPTS)))
    for name in ("watchlist_manager", "generate_report"):
        shutil.copyfile(source / f"{name}.py", scripts / f"{name}.py")
        (scripts / f"{name}.py").chmod(0o444)
    scripts.chmod(0o555)
    release.chmod(0o555)

    monkeypatch.setenv("MCR_DATA_DIR", str(state))
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "0")
    import data_files
    import score_store
    from stock_discovery import StockDiscovery
    monkeypatch.setattr(data_files, "DATA_DIR", state)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", state / "portfolios")
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", state)
    for attr, value in (("_disk_info_cache", {}), ("_disk_cache_loaded", False),
                        ("_disk_cache_source", None), ("_disk_cache_signature", None)):
        monkeypatch.setattr(StockDiscovery, attr, value)

    real_mkdir = Path.mkdir

    def readonly_code_mkdir(path, *args, **kwargs):
        if path.resolve().is_relative_to(release):
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", readonly_code_mkdir)
    with pytest.raises(OSError) as refused:
        (release / "permission-probe").mkdir()
    assert refused.value.errno == errno.EROFS

    def load(name):
        alias = f"hosted_fixture_{name}"
        spec = importlib.util.spec_from_file_location(alias, scripts / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, alias, module)
        spec.loader.exec_module(module)
        return module

    wm = load("watchlist_manager")
    monkeypatch.setattr(wm, "load_config_from_files", lambda _pid: {})
    monkeypatch.setattr(wm, "load_config", lambda: {})

    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2030, 1, 2)

    monkeypatch.setattr(wm, "date", FixedDate)
    return release, state, wm, load


def seed_watchlist(manager, wm, ticker):
    manager._watchlist_file.parent.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(asdict(wm.WatchlistEntry(ticker=ticker))) + "\n").encode()
    manager._watchlist_file.write_bytes(content)
    manager._watchlist_file.chmod(0o600)
    return content


@pytest.mark.parametrize("portfolio_id", ["synthetic-alpha", "synthetic-beta", None])
def test_existing_watchlist_save_uses_writable_state_and_preserves_first_daily_copy(
        hosted_layout, portfolio_id):
    release, state, wm, _ = hosted_layout
    manager = wm.WatchlistManager(portfolio_id)
    original = seed_watchlist(manager, wm, "OLD")
    legacy = state / "backups" / "legacy-archive"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"protected legacy archive")

    manager._save_watchlist([wm.WatchlistEntry(ticker="FIRST")])
    backup = state / "backups" / "watchlist" / (portfolio_id or "_global") / "watchlist_2030-01-02.jsonl"
    assert backup.read_bytes() == original
    assert backup.stat().st_mode & 0o777 == 0o600
    manager._save_watchlist([wm.WatchlistEntry(ticker="SECOND")])
    assert backup.read_bytes() == original
    assert [entry.ticker for entry in manager._load_watchlist()] == ["SECOND"]
    assert not manager._watchlist_file.with_suffix(".jsonl.tmp").exists()
    assert legacy.read_bytes() == b"protected legacy archive"
    assert not (release / "backup").exists()


def test_two_desks_cannot_overwrite_each_others_daily_copy(hosted_layout):
    _, state, wm, _ = hosted_layout
    originals = {}
    for portfolio_id in ("synthetic-alpha", "synthetic-beta"):
        manager = wm.WatchlistManager(portfolio_id)
        originals[portfolio_id] = seed_watchlist(manager, wm, portfolio_id)
        manager._save_watchlist([wm.WatchlistEntry(ticker="NEW")])
    for portfolio_id, original in originals.items():
        backup = state / "backups" / "watchlist" / portfolio_id / "watchlist_2030-01-02.jsonl"
        assert backup.read_bytes() == original


def test_backup_failure_still_aborts_before_atomic_watchlist_write(hosted_layout, monkeypatch):
    _, _, wm, _ = hosted_layout
    manager = wm.WatchlistManager("synthetic-alpha")
    original = seed_watchlist(manager, wm, "OLD")

    def full_disk(*args, **kwargs):
        raise OSError(errno.ENOSPC, "Synthetic full disk")

    monkeypatch.setattr(wm.shutil, "copy", full_disk)
    with pytest.raises(OSError) as refused:
        manager._save_watchlist([wm.WatchlistEntry(ticker="NEW")])
    assert refused.value.errno == errno.ENOSPC
    assert manager._watchlist_file.read_bytes() == original
    assert not manager._watchlist_file.with_suffix(".jsonl.tmp").exists()


def test_frozen_watchlist_creates_no_daily_copy(hosted_layout):
    _, state, wm, _ = hosted_layout
    manager = wm.WatchlistManager("synthetic-alpha")
    original = seed_watchlist(manager, wm, "OLD")
    manager._writes_frozen = True
    with pytest.raises(wm.WatchlistWriteFrozen):
        manager._save_watchlist([wm.WatchlistEntry(ticker="NEW")])
    assert manager._watchlist_file.read_bytes() == original
    assert not (state / "backups").exists()


def test_cli_report_save_uses_writable_state_under_readonly_release(hosted_layout):
    release, state, _, load = hosted_layout
    report = load("generate_report")
    path = report.save_report("Synthetic report only\n")
    assert path.resolve() == state / "reports" / "daily_report.txt"
    assert path.read_text() == "Synthetic report only\n"
    assert not (release / "reports").exists()


def test_native_restore_covers_current_watchlist_and_report_without_backup_recursion(
        hosted_layout, tmp_path, monkeypatch):
    _, state, wm, load = hosted_layout
    manager = wm.WatchlistManager("synthetic-alpha")
    seed_watchlist(manager, wm, "OLD")
    manager._save_watchlist([wm.WatchlistEntry(ticker="NEW")])
    current = manager._watchlist_file.read_bytes()
    load("generate_report").save_report("Synthetic report only\n")
    (state.parent / ".synthetic-mcr").touch()
    monkeypatch.setenv("MCR_ROTATION_ENABLED", "0")
    source = SCRIPTS.parent / "deploy" / "private-hosted" / "native_backup.py"
    spec = importlib.util.spec_from_file_location("hosted_fixture_native_backup", source)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    snapshot = native.create({"data": state}, tmp_path / "native", tmp_path / "controls",
                             synthetic=True, free_bytes=30 * 1024**3)
    names = native.verified_snapshot(snapshot)["manifest"]["files"]
    assert "data/portfolios/synthetic-alpha/watchlist.jsonl" in names
    assert "data/reports/daily_report.txt" in names
    assert not any(name.startswith("data/backups/") for name in names)
    restored = tmp_path / "restored"
    native.restore(snapshot, restored)
    assert (restored / "data/portfolios/synthetic-alpha/watchlist.jsonl").read_bytes() == current
    assert (restored / "data/reports/daily_report.txt").read_text() == "Synthetic report only\n"
    assert not (restored / "data/backups").exists()
    assert (state / "backups/watchlist/synthetic-alpha/watchlist_2030-01-02.jsonl").is_file()
