#!/usr/bin/env python3
"""Unit tests for the shared metadata-cache seam (Stage 0).

Covers the three properties the seam exists to guarantee: one path rule,
writes that never lose a concurrent writer, and a hard refusal to touch the
real production cache from a test. Plus the pure resolution policy that
Stage 1 will consume.
"""
import json
import pickle
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import metadata_cache as mc


# ── path resolution ────────────────────────────────────────────────────────

def test_path_override_wins(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    assert mc.info_cache_file() == tmp_path / "yf_cache" / "stock_info_cache.pkl"
    assert mc.sector_map_file() == tmp_path / "sector_mapping.json"


def test_resolves_from_mcr_data_dir_per_call(tmp_path, monkeypatch):
    """The bug the seam fixes: paths must NOT be frozen at import time."""
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", None)
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "one"))
    assert mc.info_cache_file().is_relative_to(tmp_path / "one")
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "two"))
    assert mc.info_cache_file().is_relative_to(tmp_path / "two")


# ── production-path guard ──────────────────────────────────────────────────

def test_guard_blocks_real_info_cache_under_pytest():
    real = mc._real_paths()[0]
    with pytest.raises(RuntimeError, match="REAL production cache"):
        mc.load_info_cache(path=real)


def test_guard_blocks_real_sector_map_under_pytest():
    real = mc._real_paths()[1]
    with pytest.raises(RuntimeError, match="REAL production cache"):
        mc.load_sector_mapping(path=real)


def test_guard_blocks_writes_to_real_cache():
    real = mc._real_paths()[0]
    with pytest.raises(RuntimeError, match="REAL production cache"):
        mc.save_info_cache({"AAA": ({"sector": "Energy"}, 1.0)}, path=real)


def test_guard_can_be_opted_out_deliberately(monkeypatch):
    monkeypatch.setenv("MCR_ALLOW_REAL_CACHE", "1")
    mc._guard(mc._real_paths()[0], "read")  # must not raise; no file is opened


def test_guard_allows_isolated_paths(tmp_path):
    mc._guard(tmp_path / "yf_cache" / "stock_info_cache.pkl", "write")


# ── load robustness ────────────────────────────────────────────────────────

def test_load_missing_file_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    assert mc.load_info_cache() == {}
    assert mc.load_sector_mapping() == {}


def test_load_corrupt_pickle_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    target = mc.info_cache_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"not a pickle at all")
    assert mc.load_info_cache() == {}


def test_load_non_dict_payload_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    target = mc.info_cache_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as f:
        pickle.dump(["not", "a", "dict"], f)
    assert mc.load_info_cache() == {}


def test_corrupt_file_is_not_overwritten_blindly_on_read(tmp_path, monkeypatch):
    """A corrupt read returns {} but must not itself rewrite the file."""
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    target = mc.info_cache_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"garbage")
    mc.load_info_cache()
    assert target.read_bytes() == b"garbage"


# ── merge semantics ────────────────────────────────────────────────────────

def test_merge_records_newer_wins():
    base = {"A": ({"sector": "Energy"}, 100.0)}
    incoming = {"A": ({"sector": "Tech"}, 200.0)}
    assert mc.merge_records(base, incoming)["A"][0] == {"sector": "Tech"}


def test_merge_records_older_loses():
    base = {"A": ({"sector": "Tech"}, 200.0)}
    incoming = {"A": ({"sector": "Energy"}, 100.0)}
    assert mc.merge_records(base, incoming)["A"][0] == {"sector": "Tech"}


def test_merge_records_keeps_disjoint_entries():
    merged = mc.merge_records({"A": ({}, 1.0)}, {"B": ({}, 2.0)})
    assert set(merged) == {"A", "B"}


def test_merge_records_tolerates_malformed_record():
    merged = mc.merge_records({"A": "bogus"}, {"A": ({"sector": "Tech"}, 5.0)})
    assert merged["A"] == ({"sector": "Tech"}, 5.0)


def test_merge_meta_never_downgrades_a_real_sector():
    out = mc.merge_meta({"sector": "Technology"}, {"sector": "Unknown"})
    assert out["sector"] == "Technology"


def test_merge_meta_upgrades_unknown():
    out = mc.merge_meta({"sector": "Unknown"}, {"sector": "Healthcare"})
    assert out["sector"] == "Healthcare"


def test_merge_meta_upgrades_blank_and_missing():
    assert mc.merge_meta({"sector": ""}, {"sector": "Energy"})["sector"] == "Energy"
    assert mc.merge_meta({}, {"sector": "Energy"})["sector"] == "Energy"


def test_merge_meta_does_not_null_out_existing_values():
    out = mc.merge_meta({"marketCap": 1_000}, {"marketCap": None})
    assert out["marketCap"] == 1_000


@pytest.mark.parametrize("value,expected", [
    ("Technology", True), ("Unknown", False), ("", False),
    (None, False), ("  ", False), ("none", False),
])
def test_is_real_sector(value, expected):
    assert mc.is_real_sector(value) is expected


# ── sector map write policy ────────────────────────────────────────────────

def test_sector_map_save_merges_and_never_downgrades(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    mc.save_sector_mapping({"AAA": "Technology", "BBB": "Energy"})
    mc.save_sector_mapping({"AAA": "Unknown", "CCC": "Utilities"})
    out = mc.load_sector_mapping()
    assert out["AAA"] == "Technology", "a real sector was downgraded to Unknown"
    assert out["BBB"] == "Energy", "a concurrent entry was clobbered"
    assert out["CCC"] == "Utilities"


def test_sector_map_is_valid_json_on_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", tmp_path)
    mc.save_sector_mapping({"AAA": "Technology"})
    assert json.loads(mc.sector_map_file().read_text()) == {"AAA": "Technology"}


# ── local resolution policy ────────────────────────────────────────────────

NOW = 1_000_000_000.0
FRESH = NOW - 10 * 86400          # inside the 30d TTL
STALE = NOW - 200 * 86400         # well past it


def test_resolve_fresh_record_gives_sector_and_fundamentals():
    cache = {"AAA": ({"sector": "Technology", "marketCap": 5e8}, FRESH)}
    r = mc.resolve(["AAA"], cache=cache, sector_map={}, now=NOW)
    assert r.resolved == {"AAA": "Technology"}
    assert r.fundamentals["AAA"]["marketCap"] == 5e8
    assert r.provisional == []
    assert r.refresh_queue == []


def test_resolve_stale_sector_is_provisional_not_fundamentals():
    """A stale real sector is a usable fallback; its fundamentals are not."""
    cache = {"AAA": ({"sector": "Technology", "marketCap": 5e8}, STALE)}
    r = mc.resolve(["AAA"], cache=cache, sector_map={}, now=NOW)
    assert r.resolved == {"AAA": "Technology"}
    assert r.provisional == ["AAA"]
    assert "AAA" not in r.fundamentals, "stale fundamentals must not be trusted"
    assert r.refresh_queue == ["AAA"], "a stale record must be queued for refresh"


def test_resolve_falls_back_to_sector_map():
    r = mc.resolve(["AAA"], cache={}, sector_map={"AAA": "Healthcare"}, now=NOW)
    assert r.resolved == {"AAA": "Healthcare"}
    assert r.missing == []
    assert r.refresh_queue == ["AAA"], "no fresh record — still needs a refresh"


def test_resolve_unknown_everywhere_is_missing():
    cache = {"AAA": ({"sector": "Unknown"}, FRESH)}
    r = mc.resolve(["AAA"], cache=cache, sector_map={"AAA": "Unknown"}, now=NOW)
    assert r.missing == ["AAA"]
    assert r.resolved == {}


def test_resolve_absent_ticker_is_missing_and_queued():
    r = mc.resolve(["ZZZ"], cache={}, sector_map={}, now=NOW)
    assert r.missing == ["ZZZ"]
    assert r.refresh_queue == ["ZZZ"]


def test_resolve_never_touches_the_network(monkeypatch):
    """Structural: the module imports no network client at all."""
    src = Path(mc.__file__).read_text()
    for forbidden in ("yfinance", "requests", "urllib", "http"):
        assert forbidden not in src, f"metadata_cache must stay offline ({forbidden})"


def test_resolve_normalises_case_and_whitespace():
    cache = {"AAA": ({"sector": "Energy"}, FRESH)}
    r = mc.resolve([" aaa "], cache=cache, sector_map={}, now=NOW)
    assert r.resolved == {"AAA": "Energy"}


# ── class-level cache must be keyed to its data root ───────────────────────

def test_disk_cache_reloads_when_data_root_changes(tmp_path, monkeypatch):
    """`_disk_cache_loaded` alone is not a valid cache key: class state
    outlives a data root. If MCR_DATA_DIR moves, root A's fundamentals must
    not keep being served from root B."""
    from stock_discovery import StockDiscovery

    root_a, root_b = tmp_path / "a", tmp_path / "b"
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", None)
    StockDiscovery._disk_cache_loaded = False
    StockDiscovery._disk_cache_source = None
    StockDiscovery._disk_cache_signature = None
    StockDiscovery._disk_info_cache = {}

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, 100.0)})
    StockDiscovery._load_disk_info_cache()
    assert "AAA" in StockDiscovery._disk_info_cache

    # Move the root. B has its own, different contents.
    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    mc.save_info_cache({"BBB": ({"sector": "Utilities"}, 200.0)})
    StockDiscovery._load_disk_info_cache()

    assert "BBB" in StockDiscovery._disk_info_cache
    assert "AAA" not in StockDiscovery._disk_info_cache, \
        "root A's fundamentals leaked into root B"


def test_disk_cache_refuses_to_save_across_data_roots(tmp_path, monkeypatch):
    """A view loaded from root A must never be written into root B."""
    from stock_discovery import StockDiscovery

    root_a, root_b = tmp_path / "a", tmp_path / "b"
    monkeypatch.setattr(mc, "_PATH_OVERRIDE", None)
    StockDiscovery._disk_cache_loaded = False
    StockDiscovery._disk_cache_source = None
    StockDiscovery._disk_cache_signature = None
    StockDiscovery._disk_info_cache = {}

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    mc.save_info_cache({"AAA": ({"sector": "Energy"}, 100.0)})
    StockDiscovery._load_disk_info_cache()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    StockDiscovery._save_disk_info_cache()

    assert mc.load_info_cache() == {}, "root A's data was written into root B"
    # The stale view is dropped so the next read reloads correctly.
    assert StockDiscovery._disk_cache_loaded is False
    assert StockDiscovery._disk_cache_source is None


def test_same_root_and_unchanged_file_loads_only_once(tmp_path, monkeypatch):
    """The cache key is (path, file signature), not path alone.

    Revised for the signature keying: this pins the CHEAP half of the
    contract — an unchanged file must not trigger a repeat unpickle of a
    33 MB payload. The other half (an external same-path replacement MUST
    become visible) is covered in test_metadata_hydration_stage1.py.
    """
    from stock_discovery import StockDiscovery

    monkeypatch.setattr(mc, "_PATH_OVERRIDE", None)
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    StockDiscovery._disk_cache_loaded = False
    StockDiscovery._disk_cache_source = None
    StockDiscovery._disk_cache_signature = None
    StockDiscovery._disk_info_cache = {}

    calls = {"n": 0}
    real_load = mc.load_info_cache

    def counting_load(*a, **k):
        calls["n"] += 1
        return real_load(*a, **k)

    monkeypatch.setattr(mc, "load_info_cache", counting_load)
    StockDiscovery._load_disk_info_cache()
    StockDiscovery._load_disk_info_cache()
    StockDiscovery._load_disk_info_cache()
    assert calls["n"] == 1


def test_coverage_counts_provisional_for_sector_but_not_fresh():
    cache = {
        "F1": ({"sector": "Energy", "marketCap": 1}, FRESH),
        "P1": ({"sector": "Utilities"}, STALE),
        "M1": ({}, STALE),
    }
    r = mc.resolve(["F1", "P1", "M1"], cache=cache, sector_map={}, now=NOW)
    assert r.sector_coverage == pytest.approx(2 / 3)   # F1 + P1
    assert r.fresh_coverage == pytest.approx(1 / 3)    # F1 only
