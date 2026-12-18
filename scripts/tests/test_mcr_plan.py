"""`mcr plan` (Talk First, Task 2.6): thin wrappers on talk_plan."""
import json
from types import SimpleNamespace

import pandas as pd
import pytest

import mcr
import talk_plan

PID = "cli-desk"


@pytest.fixture(autouse=True)
def desk(monkeypatch):
    import portfolio_registry
    monkeypatch.setattr(portfolio_registry, "get_portfolio_meta",
                        lambda pid: SimpleNamespace(id=pid, status="active", in_rotation=True))
    monkeypatch.setattr(talk_plan, "_default_load_state", lambda _pid: SimpleNamespace(
        positions=pd.DataFrame([{"ticker": "IBEX", "shares": 300, "current_price": 12.5, "stop_loss": 11.0}])))


def test_set_then_show_prints_the_block(tmp_path, capsys):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps({"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}],
                             "goals": [], "notes": "Be patient"}))
    assert mcr.main(["plan", "set", PID, "--file", str(f)]) == 0
    out = capsys.readouterr().out
    assert "approved; it steers the next Analyze" in out
    assert mcr.main(["plan", "show", PID]) == 0
    out = capsys.readouterr().out
    assert "OPERATOR PLAN (written by the operator, Greg, before this run." in out
    assert 'L1. "Leave IBEX alone"' in out and "IBEX: held 300 sh, price $12.50, stop $11.00" in out


def test_withdraw_and_reactivate(tmp_path, capsys):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps({"notes": "Be patient"}))
    mcr.main(["plan", "set", PID, "--file", str(f)])
    assert mcr.main(["plan", "withdraw", PID]) == 0
    assert talk_plan.read_active(PID) is None
    assert mcr.main(["plan", "withdraw", PID]) == 1
    assert mcr.main(["plan", "reactivate", PID]) == 0
    assert talk_plan.read_active(PID)["notes"] == "Be patient"
    assert mcr.main(["plan", "reactivate", PID]) == 1


def test_invalid_file_fails_cleanly(tmp_path, capsys):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps({"limits": [], "goals": []}))
    assert mcr.main(["plan", "set", PID, "--file", str(f)]) == 1
    assert "at least one" in capsys.readouterr().out
    assert mcr.main(["plan", "set", PID]) == 2
