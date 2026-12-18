"""A newborn desk with no ETF list must not get the whole default ETF set.

ETFHoldingsProvider reads an empty/missing `etfs` as "no override: use ALL
DEFAULT_ETFS". The base template ships etf_holdings.enabled=true, and the
allcap preset (the interview default) assembles no ETFs, so a narrow-mandate
desk was born `{"enabled": true, "etfs": []}` and its first scan pulled in
hundreds of broad-market names. At birth an empty list now means disabled.
Desks born with ETFs, and the provider's own semantics, are unchanged.
"""
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_registry as pr  # noqa: E402


def _born(tmp_path, desk, **kwargs):
    """Create a desk entirely inside tmp_path and return its saved config."""
    with patch("portfolio_registry.portfolios_dir", lambda: tmp_path), \
         patch("portfolio_registry.registry_file", lambda: tmp_path / "portfolios.json"), \
         patch("portfolio_registry.load_registry",
               return_value={"portfolios": {}, "default_portfolio": None}), \
         patch("portfolio_registry.save_registry"):
        pr.create_portfolio(portfolio_id=desk, name=desk, starting_capital=100000, **kwargs)
    return json.loads((tmp_path / desk / "config.json").read_text())


def _etf_source(config):
    return config["universe"]["sources"]["etf_holdings"]


def test_the_allcap_preset_assembles_no_etfs():
    """Guards the premise: if this changes, the tests below need a new input."""
    assert pr.UNIVERSE_PRESETS["allcap"]["etf_sources"] == []


def test_birth_with_no_etfs_disables_the_source(tmp_path):
    config = _born(tmp_path, "ai-only", universe="allcap", ai_driven=True,
                   strategy_dna="invest in AI companies only")
    assert _etf_source(config) == {"enabled": False, "etfs": []}


def test_birth_with_an_ai_config_that_adds_no_etfs_is_disabled(tmp_path):
    config = _born(tmp_path, "ai-config", universe="allcap", ai_driven=True,
                   strategy_dna="x", ai_config={"etf_sources": []})
    assert _etf_source(config)["enabled"] is False
    assert _etf_source(config)["etfs"] == []


def test_birth_with_preset_etfs_keeps_them_enabled(tmp_path):
    config = _born(tmp_path, "small", universe="smallcap")
    assert _etf_source(config) == {"enabled": True, "etfs": ["IWM", "IJR", "VB"]}


def test_birth_with_sector_etfs_keeps_the_same_list_enabled(tmp_path):
    config = _born(tmp_path, "tech", universe="smallcap", sectors=["Technology"])
    expected = ["IWM"] + pr.SECTOR_ETF_MAP["Technology"]
    assert _etf_source(config) == {"enabled": True, "etfs": expected}


def test_birth_with_ai_sectors_on_allcap_keeps_enabled(tmp_path):
    """allcap has no base ETF, but AI-chosen sectors still yield a real list."""
    config = _born(tmp_path, "ai-sectors", universe="allcap", ai_driven=True,
                   strategy_dna="x", ai_config={"sectors": ["Technology"]})
    assert _etf_source(config) == {
        "enabled": True, "etfs": list(pr.SECTOR_ETF_MAP["Technology"]),
    }


def test_birth_with_ai_etf_sources_keeps_enabled(tmp_path):
    config = _born(tmp_path, "ai-etfs", universe="allcap", ai_driven=True,
                   strategy_dna="x", ai_config={"etf_sources": ["SMH", "BOTZ"]})
    assert _etf_source(config) == {"enabled": True, "etfs": ["SMH", "BOTZ"]}


def test_provider_semantics_for_an_empty_list_are_unchanged(tmp_path, monkeypatch):
    """Existing saved configs (enabled, etfs=[]) must still mean 'all defaults'."""
    import etf_holdings_provider as ehp

    monkeypatch.setattr(ehp, "load_config", lambda portfolio_id=None: {
        "universe": {"sources": {"etf_holdings": {"enabled": True, "etfs": []}}},
    })
    monkeypatch.setattr(ehp, "CACHE_FILE", tmp_path / "etf_cache.json")
    provider = ehp.ETFHoldingsProvider(portfolio_id="legacy")
    assert set(provider.etf_configs) == {cfg.symbol for cfg in ehp.DEFAULT_ETFS}
