"""Source coverage must not be truncated for a desk that opts out of sampling."""
import pytest

import universe_provider as module
from universe_provider import UniverseProvider, UniverseTier


@pytest.mark.parametrize("limit,expected", [(None, 6005), (3000, 3100), (300, 400)])
def test_extended_limit_and_daily_scan_scope(monkeypatch, limit, expected):
    config = {"universe": {
        "sources": {"curated": {"enabled": False}, "etf_holdings": {"enabled": False},
                    "exchange_listings": {"enabled": True}},
        "tiers": {"core": {"max_tickers": 100},
                  "extended": {"max_tickers": limit, "scan_frequency": "daily"}},
    }}
    symbols = {f"T{i:05}" for i in range(6005)}
    monkeypatch.setattr(module, "load_config", lambda _pid: config)
    monkeypatch.setattr(UniverseProvider, "_save_cache", lambda self: None)

    def load_exchange(self):
        for ticker in sorted(symbols):
            self._add_ticker(ticker, UniverseTier.EXTENDED, "EXCHANGE_LISTING", "")

    monkeypatch.setattr(UniverseProvider, "_load_exchange_listings", load_exchange)
    provider = UniverseProvider("fixture")
    scanned = provider.get_todays_scan_universe()
    assert len(scanned) == len(set(scanned)) == expected
    if limit is None:
        assert set(scanned) == symbols


@pytest.mark.parametrize("settings,expected", [({}, 3000), ({"max_scan_tickers": None}, 6005),
                                               ({"max_scan_tickers": 1000}, 1000)])
def test_discovery_respects_explicit_unlimited_scan(monkeypatch, settings, expected):
    from stock_discovery import StockDiscovery

    symbols = [f"T{i:05}" for i in range(6005)]
    discovery = StockDiscovery(universe=symbols)
    discovery.discovery_config = {**settings, "score_all_enabled": True}
    # Observe the exact symbols dispatched to scoring without network or writes.
    monkeypatch.setattr(discovery, "_score_all_universe", lambda: discovery.scan_universe.copy())
    scanned = discovery.run_all_scans()
    assert len(scanned) == len(set(scanned)) == expected
    if settings.get("max_scan_tickers", 3000) is None:
        assert set(scanned) == set(symbols)
