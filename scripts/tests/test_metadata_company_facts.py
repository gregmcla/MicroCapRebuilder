"""metadata_cache.company_facts: descriptive fields for the mandate gate."""
import os
import time
from unittest.mock import patch

import metadata_cache as mc

DAY = 86400


def _seed(records, sectors=None):
    mc.save_info_cache(records)
    if sectors:
        mc.save_sector_mapping(sectors)


def test_stale_record_keeps_its_description():
    old = time.time() - 90 * DAY
    _seed({"AAA": ({"longName": "Alpha Corp", "sector": "Technology",
                    "industry": "Semiconductors", "marketCap": 5e9,
                    "longBusinessSummary": "Makes chips."}, old)})
    facts = mc.company_facts(["aaa"])
    assert facts["AAA"] == {"name": "Alpha Corp", "sector": "Technology",
                            "industry": "Semiconductors", "market_cap": 5e9,
                            "summary": "Makes chips."}


def test_missing_record_is_absent():
    _seed({"AAA": ({"longName": "Alpha"}, time.time())})
    assert "ZZZ" not in mc.company_facts(["AAA", "ZZZ"])


def test_summary_capped_at_1500():
    _seed({"AAA": ({"longBusinessSummary": "x" * 4000}, time.time())})
    assert len(mc.company_facts(["AAA"])["AAA"]["summary"]) == 1500 == mc.COMPANY_SUMMARY_CHARS


def test_name_falls_back_to_short_name_then_blank():
    _seed({"AAA": ({"shortName": "Alpha"}, time.time()), "BBB": ({}, time.time())})
    facts = mc.company_facts(["AAA", "BBB"])
    assert facts["AAA"]["name"] == "Alpha"
    assert facts["BBB"] == {"name": "", "sector": "", "industry": "", "market_cap": None, "summary": ""}


def test_sector_falls_back_to_sector_map():
    _seed({"AAA": ({"sector": "Unknown"}, time.time())}, sectors={"AAA": "Energy"})
    assert mc.company_facts(["AAA"])["AAA"]["sector"] == "Energy"


def test_bad_market_cap_is_none():
    _seed({"AAA": ({"marketCap": float("nan")}, time.time()), "BBB": ({"marketCap": 0}, time.time())})
    facts = mc.company_facts(["AAA", "BBB"])
    assert facts["AAA"]["market_cap"] is None and facts["BBB"]["market_cap"] is None


def test_reads_only():
    _seed({"AAA": ({"longName": "Alpha"}, time.time())}, sectors={"AAA": "Energy"})
    path = mc.info_cache_file()
    before = os.stat(path).st_mtime_ns
    mc.company_facts(["AAA", "ZZZ"])
    assert os.stat(path).st_mtime_ns == before


def test_uses_supplied_cache_without_loading():
    with patch.object(mc, "load_info_cache", side_effect=AssertionError("loaded")):
        facts = mc.company_facts(["AAA"], cache={"AAA": ({"longName": "Alpha", "sector": "Utilities"}, 1.0)},
                                 sector_map={})
    assert facts["AAA"]["name"] == "Alpha"
