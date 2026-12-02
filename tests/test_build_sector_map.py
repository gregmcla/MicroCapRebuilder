"""A held name with a blank sector still gets one from the local metadata cache.

2026-12-01: MAX's PM brief showed ANT (10.4% of the book) as "sector: Unknown".
Its positions.csv sector was blank (Yahoo had not classified the post-IPO name
when it was bought) and it was no longer on the watchlist, so nothing named it.
`_build_sector_map` now falls back to `metadata_cache.resolve()` — local only,
never a write to positions.csv.

Isolation: the suite's autouse fixture points MCR_DATA_DIR at tmp_path, which
is all the `.info` cache and sector map need (metadata_cache resolves per call
and refuses the production files inside pytest). No ScoreStore here.
"""
import json
import time
from types import SimpleNamespace

import pandas as pd
import pytest

import metadata_cache
import unified_analysis
from unified_analysis import _build_sector_map

PID = "sector_map_desk"


@pytest.fixture(autouse=True)
def _watchlist_path(tmp_path, monkeypatch):
    """data_files binds its runtime root at import; point the one lookup
    _build_sector_map makes at tmp_path instead of the real data/ tree."""
    monkeypatch.setattr(unified_analysis, "get_watchlist_file",
                        lambda portfolio_id=None: tmp_path / "wl" / "watchlist.jsonl")


def _state(rows):
    return SimpleNamespace(
        portfolio_id=PID,
        positions=pd.DataFrame(rows, columns=["ticker", "sector"]),
    )


def _seed_cache(**sectors):
    """Fresh .info records, written through the metadata_cache seam."""
    now = time.time()
    assert metadata_cache.save_info_cache(
        {t: ({"sector": s, "industry": "x"}, now) for t, s in sectors.items()})


def _watchlist(entries):
    path = unified_analysis.get_watchlist_file(PID)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


def test_blank_held_name_gets_its_sector_from_the_metadata_cache():
    _seed_cache(ANT="Technology", SPCX="Industrials")
    smap = _build_sector_map(_state([("ANT", ""), ("SPCX", "Unknown"), ("ABBV", "Healthcare")]))
    assert smap == {"ANT": "Technology", "SPCX": "Industrials", "ABBV": "Healthcare"}


def test_positions_and_watchlist_still_outrank_the_cache():
    _seed_cache(ANT="Technology", ZZZ="Energy", ABBV="Wrong")
    _watchlist([{"ticker": "ZZZ", "sector": "Utilities"}])
    smap = _build_sector_map(_state([("ABBV", "Healthcare"), ("ZZZ", ""), ("ANT", "")]))
    assert smap["ABBV"] == "Healthcare"   # positions.csv wins
    assert smap["ZZZ"] == "Utilities"     # watchlist wins over the cache
    assert smap["ANT"] == "Technology"    # cache fills the remaining gap


def test_unknown_to_every_source_stays_absent_and_nothing_is_written(tmp_path):
    _seed_cache(OTHER="Energy")
    state = _state([("NEWIPO", "")])
    before = state.positions.copy()
    smap = _build_sector_map(state)
    assert "NEWIPO" not in smap
    assert state.positions.equals(before)  # read-only: the frame is not stamped
    assert not list(tmp_path.rglob("positions.csv"))


def test_cache_failure_degrades_to_the_old_result(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("cache unreadable")
    monkeypatch.setattr(metadata_cache, "resolve", boom)
    assert _build_sector_map(_state([("ANT", ""), ("ABBV", "Healthcare")])) == {"ABBV": "Healthcare"}


def test_cache_is_not_opened_when_every_held_name_has_a_sector(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("resolve must not run when nothing is unresolved")
    monkeypatch.setattr(metadata_cache, "resolve", boom)
    assert _build_sector_map(_state([("ABBV", "Healthcare")])) == {"ABBV": "Healthcare"}
