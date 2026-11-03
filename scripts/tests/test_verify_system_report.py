"""mcr verify prints why a check failed, not only FAIL (review phase 8)."""
import sys

import verify_system


def test_failed_check_reason_is_printed(monkeypatch, capsys):
    def _passes(pid):
        return True, "fine"

    def _fails(pid):
        return False, "ledger 10 vs book 20"

    def _raises(pid):
        raise OSError("positions.csv busy")

    monkeypatch.setattr(verify_system, "_CHECKS",
                        [("passes", _passes), ("fails", _fails), ("raises", _raises)])
    monkeypatch.setattr(verify_system, "_portfolio_ids", lambda: ["desk-a"])
    monkeypatch.setattr(sys, "argv", ["verify_system.py"])
    assert verify_system.main() == 1
    out = capsys.readouterr().out
    assert "FAIL desk-a fails: ledger 10 vs book 20" in out
    assert "FAIL desk-a raises: EXC positions.csv busy" in out
    assert "passes:" not in out
