"""Stranded capture stages, native restore refusals, and the restore verifier.

A capture that dies mid-copy leaves `<root>/.incomplete-<uuid>`. The intended
handling: never adopted as a backup, never deleted automatically, and reported
so a person can review it (hostctl status lists it in invalid_snapshots).
Complements test_native_hosting.py and test_managed_backups.py; all state is
disposable under tmp_path.
"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy/private-hosted"


def load(name):
    spec = importlib.util.spec_from_file_location(f"stage_{name}", DEPLOY / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def native_root(tmp_path):
    """One verified native snapshot plus a stranded stage and a corrupt folder."""
    native = load("native_backup")
    data = tmp_path / "app/data"
    (data / "portfolios/desk").mkdir(parents=True)
    (data / "portfolios/desk/journal.md").write_text("history")
    (data.parent / ".synthetic-mcr").touch()  # native capture refuses real trees
    root = tmp_path / "backups"
    snapshot = native.create({"data": data}, root, tmp_path / "control",
                             synthetic=True, free_bytes=30 * 1024**3)
    stranded = root / ".incomplete-0123456789abcdef"
    stranded.mkdir()
    (stranded / "state.tar.gz").write_bytes(b"partial")
    corrupt = root / "native-19700101T000000Z-deadbeef"
    corrupt.mkdir()
    (corrupt / "snapshot.json").write_text("{not json")
    return native, root, snapshot, stranded, corrupt


def test_retention_preview_never_counts_a_stranded_or_corrupt_stage(native_root):
    native, root, snapshot, stranded, corrupt = native_root
    preview = native.retention_preview(root)
    listed = preview["daily_keep"] + preview["daily_candidates"]
    assert listed == [str(snapshot)]
    assert stranded.is_dir() and corrupt.is_dir()  # preview deletes nothing


def test_status_reports_stranded_and_corrupt_stages_without_touching_them(native_root, monkeypatch):
    _native, root, snapshot, stranded, corrupt = native_root
    monkeypatch.syspath_prepend(str(DEPLOY))  # hostctl imports its siblings by name
    hostctl = load("hostctl")
    import managed_backups
    monkeypatch.setattr(managed_backups, "configured_store", lambda: None)
    monkeypatch.setenv("MCR_BACKUP_BUDGET_BYTES", "0")
    monkeypatch.setenv("MCR_BACKUP_MAX_AGE_HOURS", "24")

    report = hostctl.status(root)
    assert sorted(report["invalid_snapshots"]) == sorted([stranded.name, corrupt.name])
    assert report["backup_overdue"] is False  # the verified snapshot still counts
    assert stranded.is_dir() and corrupt.is_dir() and snapshot.is_dir()


def test_restore_refuses_when_space_is_short_and_creates_nothing(native_root, tmp_path, monkeypatch):
    native, _root, snapshot, _stranded, _corrupt = native_root
    monkeypatch.setattr(native.shutil, "disk_usage", lambda _p: SimpleNamespace(free=0))
    target = tmp_path / "restore-target"
    with pytest.raises(ValueError, match="insufficient restore space"):
        native.restore(snapshot, target)
    assert not target.exists()


def test_restore_refuses_a_stranded_stage(native_root, tmp_path):
    native, _root, _snapshot, stranded, _corrupt = native_root
    with pytest.raises((ValueError, OSError)):
        native.restore(stranded, tmp_path / "never")
    assert not (tmp_path / "never").exists()


def test_restore_round_trips_every_file_byte_for_byte(native_root, tmp_path):
    native, _root, snapshot, _stranded, _corrupt = native_root
    target = tmp_path / "restored"
    document = native.restore(snapshot, target)
    assert (target / "data/portfolios/desk/journal.md").read_text() == "history"
    assert set(document["manifest"]["files"]) == {"data/portfolios/desk/journal.md"}


# ─── verify_restore: semantic checks on a restored tree ─────────────────────

@pytest.fixture
def restored(tmp_path, monkeypatch):
    """A minimal restored tree the verifier accepts; tests then damage it."""
    import data_files
    import portfolio_state
    # verify() repoints these module globals and MCR_DATA_DIR; register them
    # with monkeypatch first so teardown restores the originals.
    for attr in ("DATA_DIR", "PORTFOLIOS_DIR", "CONFIG_FILE"):
        monkeypatch.setattr(data_files, attr, getattr(data_files, attr))
    monkeypatch.setattr(portfolio_state, "_get_cached_regime_analysis",
                        portfolio_state._get_cached_regime_analysis)
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "unused"))

    root = tmp_path / "restore"
    data = root / "data"
    desk = data / "portfolios/desk"
    desk.mkdir(parents=True)
    baseline = Path(__file__).resolve().parents[2] / "tests/integration/fixtures/baseline_config.json"
    (desk / "config.json").write_text(baseline.read_text())
    (data / "portfolios.json").write_text(json.dumps({"portfolios": {"desk": {
        "id": "desk", "name": "desk", "universe": "microcap", "created": "2026-01-01T00:00:00",
        "starting_capital": 100000.0, "status": "active"}}}))
    from schema import POSITION_COLUMNS, TRANSACTION_COLUMNS
    tx = [{"transaction_id": "t1", "date": "2026-10-01", "ticker": "AAA", "action": "BUY",
           "shares": 10, "price": 10.0, "total_value": 100.0}]
    pd.DataFrame(tx, columns=TRANSACTION_COLUMNS).to_csv(desk / "transactions.csv", index=False)
    pos = [{"ticker": "AAA", "shares": 10, "avg_cost_basis": 10.0, "current_price": 10.0,
            "market_value": 100.0}]
    pd.DataFrame(pos, columns=POSITION_COLUMNS).to_csv(desk / "positions.csv", index=False)
    return load("verify_restore"), root, desk


def test_clean_restore_verifies(restored):
    verify_restore, root, _desk = restored
    result = verify_restore.verify(root)
    assert result["ok"], result
    assert result["desks"] == [{"desk": "desk", "lifecycle": "active", "holdings_reconcile": True,
                                "evaluation_events": 0, "durable_pending": 0}]


def test_unreconciled_holdings_are_reported(restored):
    verify_restore, root, desk = restored
    frame = pd.read_csv(desk / "positions.csv")
    frame.loc[0, "shares"] = 11
    frame.to_csv(desk / "positions.csv", index=False)
    result = verify_restore.verify(root)
    assert not result["ok"] and "desk: holdings do not reconcile" in result["errors"]


def test_negative_ledger_holdings_are_reported(restored):
    verify_restore, root, desk = restored
    frame = pd.read_csv(desk / "transactions.csv")
    sell = frame.iloc[0].copy()
    sell["transaction_id"], sell["action"], sell["shares"] = "t2", "SELL", 25
    pd.concat([frame, sell.to_frame().T]).to_csv(desk / "transactions.csv", index=False)
    pd.read_csv(desk / "positions.csv").iloc[0:0].to_csv(desk / "positions.csv", index=False)
    result = verify_restore.verify(root)
    assert "desk: negative ledger holdings" in result["errors"]


def test_broken_evaluation_ledger_is_reported(restored):
    verify_restore, root, desk = restored
    (desk / "evaluation").mkdir()
    (desk / "evaluation/ledger.jsonl").write_text('{"truncated":\n')
    result = verify_restore.verify(root)
    assert not result["ok"]
    assert any(error.startswith("desk: invalid ledger line 1") for error in result["errors"])


def test_pending_record_that_is_not_an_object_is_reported(restored):
    verify_restore, root, desk = restored
    (desk / "journal_pending").mkdir()
    (desk / "journal_pending/broken.json").write_text("[1, 2]")
    result = verify_restore.verify(root)
    assert "desk: pending record is not an object" in result["errors"]
    assert result["desks"][0]["durable_pending"] == 1


def test_verifier_refuses_the_runtime_tree_and_a_missing_registry(restored, tmp_path):
    verify_restore, _root, _desk = restored
    with pytest.raises(ValueError, match="isolated restore"):
        verify_restore.verify(verify_restore.ROOT)
    (tmp_path / "empty/data").mkdir(parents=True)
    with pytest.raises(ValueError, match="registry missing"):
        verify_restore.verify(tmp_path / "empty")
