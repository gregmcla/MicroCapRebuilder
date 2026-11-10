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


def test_no_two_yahoo_names_share_a_key():
    keys = [yt.key(name) for name in yt.industry_sectors()]
    assert len(keys) == len(set(keys))
    assert len({yt.key(name) for name in yt.sectors()}) == 11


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
    # plural-insensitive, unique word, and the "Tech" alias (review of PR 19)
    ("Tech", "Technology"),
    ("Financial", "Financial Services"),
    ("Industrial", "Industrials"),
    ("Communication", "Communication Services"),
    ("Basic Material", "Basic Materials"),
])
def test_sector_names(given, yahoo):
    assert yt.resolve_sector(given) == yahoo


@pytest.mark.parametrize("given", ["Payroll", "", None, "Tech Stuff", "Logistics",
                                   # two sectors hold the word
                                   "Consumer", "Services"])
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
    # ambiguous word-subset that is not a family: several industries hold it
    "Retail",
    "Medical",
    "Services",
    # a sector in the industry list is not translated into an industry
    "Technology",
    "Healthcare",
    "",
    None,
])
def test_industry_names_that_match_nothing(given):
    assert yt.expand_industry(given) == []
    assert yt.resolve_industry(given) is None


def test_ambiguous_word_subset_really_has_several_candidates():
    words = {"retail"}
    candidates = [name for name in yt.industry_sectors() if words <= set(yt.key(name).split())]
    assert len(candidates) > 1


# ── Review of PR 19: plurals, families ───────────────────────────────────────

@pytest.mark.parametrize("given, yahoo", [
    ("Semiconductor", "Semiconductors"),           # not "Semiconductor Equipment & Materials"
    ("Restaurant", "Restaurants"),
    ("Airline", "Airlines"),
    ("Chemical", "Chemicals"),                     # not "Specialty Chemicals"
    ("Railroad", "Railroads"),
    ("Shell Company", "Shell Companies"),
    ("Advertising Agency", "Advertising Agencies"),
    ("Footwear & Accessory", "Footwear & Accessories"),
    ("Medical Device", "Medical Devices"),
    ("Insurance Broker", "Insurance Brokers"),
    ("Business Service", "Specialty Business Services"),
])
def test_singular_and_plural_spellings_match_the_same_industry(given, yahoo):
    assert yt.expand_industry(given) == [yahoo]


def test_a_plural_insensitive_exact_match_always_beats_the_word_subset_rule():
    """For every Yahoo industry whose last word is a plural, the singular
    spelling must resolve to that industry and nothing longer."""
    checked = 0
    for industry in yt.industry_sectors():
        words = industry.split()
        last = words[-1]
        if last.endswith("ies") and len(last) > 4:
            singular = last[:-3] + "y"
        elif last.endswith("s") and not last.endswith("ss") and len(last) > 3:
            singular = last[:-1]
        else:
            continue
        variant = " ".join(words[:-1] + [singular])
        assert yt.expand_industry(variant) == [industry], variant
        checked += 1
    assert checked > 40


@pytest.mark.parametrize("given, family", [
    ("Software", ["Software - Application", "Software - Infrastructure"]),
    ("Banks", ["Banks - Diversified", "Banks - Regional"]),
    ("Bank", ["Banks - Diversified", "Banks - Regional"]),
    ("Insurance", ["Insurance - Life", "Insurance - Property & Casualty", "Insurance - Reinsurance",
                   "Insurance - Specialty", "Insurance - Diversified"]),
    ("Drug Manufacturers", ["Drug Manufacturers - General", "Drug Manufacturers - Specialty & Generic"]),
    ("Beverages", ["Beverages - Brewers", "Beverages - Wineries & Distilleries", "Beverages - Non-Alcoholic"]),
    ("Real Estate", ["Real Estate - Development", "Real Estate - Diversified"]),
])
def test_a_family_name_expands_to_every_member(given, family):
    assert yt.expand_industry(given) == family
    assert yt.resolve_industry(given) is None      # not one industry


def test_reit_and_utilities_families():
    assert len(yt.expand_industry("REIT")) == 9 and len(yt.expand_industry("REITs")) == 9
    assert all(n.startswith("REIT - ") for n in yt.expand_industry("REIT"))
    utilities = yt.expand_industry("Utilities")
    assert len(utilities) == 6 and all(n.startswith("Utilities - ") for n in utilities)
    assert "Insurance Brokers" not in yt.expand_industry("Insurance")
    assert "Real Estate Services" not in yt.expand_industry("Real Estate")


def test_resolve_names_reports_translations_and_misses_in_order():
    out = yt.resolve_names(
        ["Financials", "Industrials"],
        ["Logistics", "Payroll & HR Services", "Insurance Brokers", "Power Infrastructure"],
    )
    assert out["sectors"] == ["Financial Services", "Industrials"]
    assert out["industries"] == ["Integrated Freight & Logistics", "Insurance Brokers"]
    assert out["translated"] == [
        {"kind": "sector", "given": "Financials", "yahoo": ["Financial Services"]},
        {"kind": "industry", "given": "Logistics", "yahoo": ["Integrated Freight & Logistics"]},
    ]
    # Insurance Brokers is in Financial Services, which is listed: nothing added.
    assert out["sector_added"] == []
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
                   "translated": [], "unmatched": [], "sector_added": []}


def test_a_family_reads_as_a_list_in_the_report_and_its_line():
    out = yt.resolve_names([], ["Software", "Software - Application"])
    assert out["industries"] == ["Software - Application", "Software - Infrastructure"]
    assert out["translated"] == [{"kind": "industry", "given": "Software",
                                  "yahoo": ["Software - Application", "Software - Infrastructure"]}]
    assert yt.describe_translation(out["translated"][0]) == (
        'Industry "Software" is read as Yahoo\'s "Software - Application" and "Software - Infrastructure"')


def test_an_industry_outside_the_listed_sectors_is_reported_once():
    out = yt.resolve_names(["Industrials"], ["Insurance Brokers", "Trucking"])
    assert out["sectors"] == ["Industrials"]
    assert out["sector_added"] == [{"industry": "Insurance Brokers", "sector": "Financial Services"}]
    assert yt.describe_sector_added(out["sector_added"][0]) == (
        "Insurance Brokers is in Financial Services, which this desk did not list; "
        "it is searched anyway")
    # With no sectors listed there is nothing to add.
    assert yt.resolve_names([], ["Insurance Brokers"])["sector_added"] == []


def test_rewrite_names_stores_yahoo_names_and_keeps_misses_as_written():
    sectors, industries, report = yt.rewrite_names(
        ["Financials"], ["Software", "Payroll & HR Services", "Insurance Brokers"])
    assert sectors == ["Financial Services"]
    assert industries == ["Software - Application", "Software - Infrastructure",
                          "Payroll & HR Services", "Insurance Brokers"]
    assert report["unmatched"] == [{"kind": "industry", "given": "Payroll & HR Services"}]
    assert report["sector_added"] == [
        {"industry": "Software - Application", "sector": "Technology"},
        {"industry": "Software - Infrastructure", "sector": "Technology"},
    ]
    assert set(report) == {"translated", "unmatched", "sector_added"}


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
