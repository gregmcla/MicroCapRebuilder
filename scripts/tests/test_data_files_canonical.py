"""Paper mode is retired: there is one canonical ledger per desk."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import data_files as df


def test_ledger_paths_are_always_unsuffixed(tmp_path, monkeypatch):
    monkeypatch.setattr(df, "DATA_DIR", tmp_path)
    monkeypatch.setattr(df, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    desk = tmp_path / "portfolios" / "desk"
    desk.mkdir(parents=True)
    # Even an obsolete key copied in by an old client cannot redirect data.
    (desk / "config.json").write_text(json.dumps({"mode": "paper"}))

    assert df.get_positions_file("desk") == desk / "positions.csv"
    assert df.get_transactions_file("desk") == desk / "transactions.csv"
    assert df.get_daily_snapshots_file("desk") == desk / "daily_snapshots.csv"
    assert df.get_all_data_files("desk") == {
        "positions": desk / "positions.csv",
        "transactions": desk / "transactions.csv",
        "snapshots": desk / "daily_snapshots.csv",
    }


def test_production_configs_and_data_have_no_paper_mode_artifacts():
    data = Path(__file__).resolve().parents[2] / "data"
    configs = [data / "config.json", *sorted((data / "portfolios").glob("*/config.json"))]
    for path in configs:
        config = json.loads(path.read_text())
        assert "mode" not in config, path
        assert "paper_trading" not in config, path
    assert not list(data.rglob("*_paper.csv"))


def test_lifecycle_is_not_duplicated_in_desk_configs():
    data = Path(__file__).resolve().parents[2] / "data"
    for path in sorted((data / "portfolios").glob("*/config.json")):
        config = json.loads(path.read_text())
        assert "status" not in config, path
        assert "incubating" not in config, path
