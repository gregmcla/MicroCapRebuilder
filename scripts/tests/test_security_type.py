#!/usr/bin/env python3
"""Tests for security_type.is_fund_like — the Phase 0.2 fund filter.

The stakes are asymmetric: a false positive silently blinds a desk to a real
operating company, so the name stage must be conservative and the info stage
decisive.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import security_type
from security_type import is_fund_like


@pytest.fixture(autouse=True)
def _hermetic_blocklist(tmp_path, monkeypatch):
    """These tests exercise the classifier STAGES; the live seeded blocklist
    (data/fund_blocklist.json) would short-circuit them. Point at an empty
    tmp blocklist and reset the process cache both sides."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    security_type._bl_cache = None
    yield
    security_type._bl_cache = None


# ── name stage: the CEFs that actually flooded the July boards ────────────────

def test_name_catches_real_cefs():
    assert is_fund_like("MYI", name="BlackRock MuniYield Quality Fund, Inc.")
    assert is_fund_like("MMU", name="Western Asset Managed Municipals Fund Inc.")
    # BHK "BlackRock Core Bond Trust": Trust without investment-company vocab
    # is deliberately NOT name-matched (REIT protection); the .info stage
    # catches it via legalType/fundFamily.
    assert not is_fund_like("BHK", name="BlackRock Core Bond Trust")
    assert is_fund_like("BHK", name="BlackRock Core Bond Trust",
                        info={"fundFamily": "BlackRock"})
    assert is_fund_like("EHI", name="Western Asset Global High Income Fund Inc.")
    assert is_fund_like("XYZ", name="Nuveen Closed-End Municipal Trust")


def test_name_spares_operating_companies():
    assert not is_fund_like("ECPG", name="Encore Capital Group, Inc.")
    assert not is_fund_like("V", name="Visa Inc.")
    assert not is_fund_like("FDS", name="FactSet Research Systems Inc.")  # 'FDS' ≠ FUNDS
    assert not is_fund_like("KLIC", name="Kulicke and Soffa Industries, Inc.")


def test_name_spares_reits():
    assert not is_fund_like("ESS", name="Essex Property Trust, Inc.")
    assert not is_fund_like("OPI", name="Office Properties Income Trust")
    assert not is_fund_like("O", name="Realty Income Corporation")


# ── info stage: definitive signals ─────────────────────────────────────────────

def test_info_legal_type_catches_trust_named_funds():
    # "The Gabelli Multimedia Trust" passes the name stage by design;
    # the .info stage must catch it.
    assert is_fund_like("GGT", name="The Gabelli Multimedia Trust Inc.",
                        info={"legalType": "Closed-Ended Investment Company"})


def test_info_quote_type_and_fund_family():
    assert is_fund_like("SPY", info={"quoteType": "ETF"})
    assert is_fund_like("ABC", info={"fundFamily": "BlackRock"})
    assert is_fund_like("DEF", info={"category": "Muni National Long"})  # category, no sector
    assert not is_fund_like("GHI", info={"category": "whatever", "sector": "Technology"})
    assert not is_fund_like("JPM", info={"quoteType": "EQUITY", "sector": "Financial Services"})


def test_missing_data_is_never_fund_like():
    assert not is_fund_like("ABC")
    assert not is_fund_like("ABC", name=None, info={})


def test_common_stock_etf_mandate_rejects_preferreds_warrants_units_and_cefs():
    allowed = {"common_stock", "etf"}
    assert not security_type.is_disallowed_instrument("SPY", info={"quoteType": "ETF"}, allowed_security_types=allowed)
    assert not security_type.is_disallowed_instrument("AAPL", info={"quoteType": "EQUITY"}, allowed_security_types=allowed)
    assert security_type.is_disallowed_instrument("ABC-P", name="ABC Preferred Stock", allowed_security_types=allowed)
    assert security_type.is_disallowed_instrument("ABC-W", name="ABC Warrant", allowed_security_types=allowed)
    assert security_type.is_disallowed_instrument("ABC-U", name="ABC Units", allowed_security_types=allowed)
    assert security_type.is_disallowed_instrument("MYI", name="BlackRock MuniYield Quality Fund", allowed_security_types=allowed)


def test_allowlist_wins():
    assert not is_fund_like("MYI", name="BlackRock MuniYield Quality Fund, Inc.",
                            allowlist={"MYI"})
    assert not is_fund_like("myi", name="BlackRock MuniYield Quality Fund, Inc.",
                            allowlist={"MYI"})


def test_info_business_summary_catches_trust_named_cefs():
    """Live-verified 2026-07-10: GGT/BHK/GUT/GAB carry quoteType=EQUITY and no
    fundFamily — the business summary is the only reliable .info signal."""
    assert is_fund_like("GGT", info={
        "quoteType": "EQUITY", "sector": "Financial Services",
        "longBusinessSummary": "The Gabelli Multimedia Trust Inc. is a closed-ended equity mutual fund launched by GAMCO Investors, Inc."})
    assert is_fund_like("BHK", info={
        "quoteType": "EQUITY", "sector": "Financial Services",
        "longBusinessSummary": "BlackRock Core Bond Trust is a closed-ended fixed income mutual fund launched by BlackRock, Inc."})
    # A real asset manager must NOT match
    assert not is_fund_like("BLK", info={
        "quoteType": "EQUITY", "sector": "Financial Services",
        "longBusinessSummary": "BlackRock, Inc. is a publicly owned investment manager."})
    # An operating company whose summary mentions funding must NOT match
    assert not is_fund_like("SOFI", info={
        "quoteType": "EQUITY", "sector": "Financial Services",
        "longBusinessSummary": "SoFi Technologies provides lending and funds transfer services."})
