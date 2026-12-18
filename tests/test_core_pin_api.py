"""Core pin routes: lock, atomic write, idempotence, and the contradiction with an out override."""
import json
import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import mandate_store as ms  # noqa: E402
from api.routes import mandate as routes  # noqa: E402

PID = "aifrontier"


@pytest.fixture(autouse=True)
def _desk(monkeypatch, tmp_path):
    import data_files
    monkeypatch.setattr(data_files, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", tmp_path / "portfolios")
    (tmp_path / "portfolios" / PID).mkdir(parents=True)
    return tmp_path / "portfolios" / PID


def _core(desk):
    return desk / "core_watchlist.jsonl"


def test_pin_writes_atomically_and_keeps_other_lines(_desk):
    _core(_desk).write_text(json.dumps({"ticker": "OLD1", "note": "x"}) + "\n" + json.dumps("OLD2") + "\n")
    out = routes.put_core_pin("ant", portfolio_id=PID)
    assert out == {"ticker": "ANT", "pinned": True}
    lines = _core(_desk).read_text().splitlines()
    assert lines[0] == json.dumps({"ticker": "OLD1", "note": "x"}) and lines[1] == json.dumps("OLD2")
    added = json.loads(lines[2])
    assert added["ticker"] == "ANT" and added["source"] == "dashboard" and added["added"]
    assert not list(_desk.glob("core_watchlist.jsonl.*.tmp"))


def test_pin_is_idempotent_and_matches_bare_strings(_desk):
    _core(_desk).write_text(json.dumps("ANT") + "\n")
    routes.put_core_pin("ANT", portfolio_id=PID)
    routes.put_core_pin("ant", portfolio_id=PID)
    assert len(_core(_desk).read_text().splitlines()) == 1


def test_pin_refused_with_out_override(_desk):
    ms.append_override(PID, "ANT", "out")
    with pytest.raises(HTTPException) as exc:
        routes.put_core_pin("ANT", portfolio_id=PID)
    assert exc.value.status_code == 409
    assert exc.value.detail == "Clear your out override first: a pin and an out override contradict each other."
    assert not _core(_desk).exists()
    ms.append_override(PID, "ANT", "in")
    routes.put_core_pin("ANT", portfolio_id=PID)


def test_unpin_drops_every_line_for_the_ticker(_desk):
    _core(_desk).write_text("\n".join([json.dumps({"ticker": "ANT"}), json.dumps("ant"),
                                       json.dumps({"ticker": "KEEP"})]) + "\n")
    out = routes.delete_core_pin("ANT", portfolio_id=PID)
    assert out == {"ticker": "ANT", "pinned": False, "still_core_via_watchlist": False}
    assert [json.loads(l) for l in _core(_desk).read_text().splitlines()] == [{"ticker": "KEEP"}]


def test_unpin_of_an_unpinned_name_is_a_noop(_desk):
    assert routes.delete_core_pin("ANT", portfolio_id=PID)["pinned"] is False
    assert not _core(_desk).exists()


def test_unpin_reports_core_kept_by_watchlist_entry(_desk):
    _core(_desk).write_text(json.dumps({"ticker": "ANT"}) + "\n")
    (_desk / "watchlist.jsonl").write_text(
        json.dumps({"ticker": "ANT", "source": "CORE", "status": "ACTIVE"}) + "\n"
        + json.dumps({"ticker": "OLD", "source": "CORE", "status": "REMOVED"}) + "\n")
    assert routes.delete_core_pin("ANT", portfolio_id=PID)["still_core_via_watchlist"] is True
    assert routes.delete_core_pin("OLD", portfolio_id=PID)["still_core_via_watchlist"] is False


def test_pin_takes_desk_lock(_desk):
    seen = []

    class Rec:
        def __init__(self, pid):
            seen.append(pid)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with patch.object(routes, "portfolio_lock", Rec):
        routes.put_core_pin("ANT", portfolio_id=PID)
        routes.delete_core_pin("ANT", portfolio_id=PID)
    assert seen == [PID, PID]


def test_parallel_pins_lose_none(_desk):
    errors = []

    def pin(prefix):
        try:
            for i in range(20):
                routes.put_core_pin(f"{prefix}{i:02d}", portfolio_id=PID)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=pin, args=(p,)) for p in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors
    assert len(_core(_desk).read_text().splitlines()) == 40


def test_bad_ticker_400():
    for fn in (routes.put_core_pin, routes.delete_core_pin):
        with pytest.raises(HTTPException) as exc:
            fn("../x", portfolio_id=PID)
        assert exc.value.status_code == 400
