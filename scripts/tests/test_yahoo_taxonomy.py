"""Yahoo's sector and industry names, and the deterministic resolver.

The examples are the real names found in live desk configs on 2026-11-09.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import yahoo_taxonomy as yt


def test_the_list_is_yahoos_11_sectors_and_145_industries():
    assert len(yt.sectors()) == 11
    assert len(yt.industry_sectors()) == 145
    assert "Financial Services" in yt.sectors()


def test_the_csv_quirks_are_corrected():
    # Basic Materials' industries are repeated under two other sectors in the
    # file; each belongs to the first sector it is listed under.
    assert yt.industry_sectors()["Gold"] == "Basic Materials"
    assert yt.industry_sectors()["Steel"] == "Basic Materials"
    assert "Gold" not in yt.industries_by_sector()["Technology"]
    # The untranslated label is replaced with the name Yahoo's screener accepts.
    assert "FILTERLABEL_TOOLS_ACCESSORIES" not in yt.industry_sectors()
    assert yt.industry_sectors()["Tools & Accessories"] == "Industrials"


def test_no_two_yahoo_names_normalise_alike():
    keys = [yt.normalise(name) for name in yt.industry_sectors()]
    assert len(keys) == len(set(keys))
    assert len({yt.normalise(name) for name in yt.sectors()}) == 11


@pytest.mark.parametrize("given, yahoo", [
    ("Financials", "Financial Services"),
    ("Consumer Discretionary", "Consumer Cyclical"),
    ("Consumer Staples", "Consumer Defensive"),
    ("Information Technology", "Technology"),
    ("Health Care", "Healthcare"),
    ("Materials", "Basic Materials"),
    ("Telecommunication Services", "Communication Services"),
    ("Communications", "Communication Services"),
    ("Financial Services", "Financial Services"),
    ("  financial   SERVICES ", "Financial Services"),
])
def test_sector_names(given, yahoo):
    assert yt.resolve_sector(given) == yahoo


@pytest.mark.parametrize("given", ["Payroll", "", None, "Tech Stuff", "Logistics"])
def test_sector_names_that_match_nothing(given):
    assert yt.resolve_sector(given) is None


@pytest.mark.parametrize("given, yahoo", [
    # word-subset, one industry holds every word
    ("Logistics", "Integrated Freight & Logistics"),
    ("Electrical Equipment", "Electrical Equipment & Parts"),
    ("Business Services", "Specialty Business Services"),
    ("Regional Banks", "Banks - Regional"),
    # long dash, en dash, no spaces, "and"
    ("Drug Manufacturers—Specialty & Generic", "Drug Manufacturers - Specialty & Generic"),
    ("Drug Manufacturers – Specialty and Generic", "Drug Manufacturers - Specialty & Generic"),
    ("Insurance-Life", "Insurance - Life"),
    ("aerospace and defense", "Aerospace & Defense"),
    ("Furnishings Fixtures & Appliances", "Furnishings, Fixtures & Appliances"),
    # aliases
    ("Oil & Gas Exploration & Production", "Oil & Gas E&P"),
    ("Air Freight & Logistics", "Integrated Freight & Logistics"),
    # exact
    ("Insurance Brokers", "Insurance Brokers"),
    ("Software - Application", "Software - Application"),
])
def test_industry_names(given, yahoo):
    assert yt.resolve_industry(given) == yahoo


@pytest.mark.parametrize("given", [
    # no Yahoo equivalent at all
    "Payroll & HR Services",
    "Multi-location Services",
    "Power Infrastructure",
    # ambiguous word-subset: more than one industry holds every word
    "Insurance",
    "Software",
    "Banks",
    "Retail",
    # a sector in the industry list is not translated into an industry
    "Technology",
    "",
    None,
])
def test_industry_names_that_match_nothing(given):
    assert yt.resolve_industry(given) is None


def test_ambiguous_word_subset_really_has_several_candidates():
    words = {"insurance"}
    candidates = [name for name in yt.industry_sectors()
                  if words <= set(yt.normalise(name).split())]
    assert len(candidates) > 1


def test_resolve_names_reports_translations_and_misses_in_order():
    out = yt.resolve_names(
        ["Financials", "Industrials"],
        ["Logistics", "Payroll & HR Services", "Insurance Brokers", "Power Infrastructure"],
    )
    assert out["sectors"] == ["Financial Services", "Industrials"]
    assert out["industries"] == ["Integrated Freight & Logistics", "Insurance Brokers"]
    assert out["translated"] == [
        {"kind": "sector", "given": "Financials", "yahoo": "Financial Services"},
        {"kind": "industry", "given": "Logistics", "yahoo": "Integrated Freight & Logistics"},
    ]
    assert out["unmatched"] == [
        {"kind": "industry", "given": "Payroll & HR Services"},
        {"kind": "industry", "given": "Power Infrastructure"},
    ]
    assert yt.describe_unmatched(out["unmatched"]) == (
        "These search names matched nothing on Yahoo: Payroll & HR Services, Power Infrastructure")
    assert yt.describe_unmatched([]) is None


def test_exact_names_pass_through_untouched():
    out = yt.resolve_names(["Industrials"], ["Trucking", "Railroads", "Trucking"])
    assert out == {"sectors": ["Industrials"], "industries": ["Trucking", "Railroads", "Trucking"],
                   "translated": [], "unmatched": []}


def test_the_dashed_industry_table_agrees_with_yahoos_list():
    import screener_provider as sp

    dashed = {name: sector for name, sector in yt.industry_sectors().items() if " - " in name}
    assert dashed == sp.DASHED_INDUSTRY_SECTOR


def test_prompt_list_groups_every_industry_under_its_sector():
    text = yt.prompt_list()
    lines = text.splitlines()
    assert len(lines) == 11
    industrials = next(line for line in lines if line.startswith("- Industrials:"))
    assert "Integrated Freight & Logistics" in industrials and "Tools & Accessories" in industrials
    for industry in yt.industry_sectors():
        assert industry in text


def test_a_missing_list_is_reported_not_guessed(monkeypatch, tmp_path):
    yt._taxonomy.cache_clear()
    yt._indexes.cache_clear()
    monkeypatch.setattr(yt, "_csv_path", lambda: tmp_path / "missing.csv")
    try:
        with pytest.raises(yt.TaxonomyUnavailable):
            yt.resolve_sector("Financials")
    finally:
        monkeypatch.undo()
        yt._taxonomy.cache_clear()
        yt._indexes.cache_clear()
