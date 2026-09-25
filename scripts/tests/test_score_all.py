import sys
from pathlib import Path
import pytest
import pandas as pd
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent))


def test_score_all_method_exists():
    """StockDiscovery must have a _score_all_universe method."""
    from stock_discovery import StockDiscovery
    assert hasattr(StockDiscovery, '_score_all_universe'), "_score_all_universe method is missing"


def test_run_all_scans_routes_to_score_all_for_small_universe():
    """run_all_scans should call _score_all_universe when universe < 500 tickers."""
    from stock_discovery import StockDiscovery

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = [f"TICK{i}" for i in range(100)]  # small universe
        sd.discovery_config = {}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd.portfolio_id = "test"

        with patch.object(sd, '_score_all_universe', return_value=[]) as mock_score_all, \
             patch.object(sd, '_prewarm_cache'), \
             patch.object(sd, '_prewarm_info_cache'):
            sd.run_all_scans()
            mock_score_all.assert_called_once()


def test_run_all_scans_uses_score_all_for_large_universe():
    """run_all_scans should always call _score_all_universe, regardless of universe size."""
    from stock_discovery import StockDiscovery

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = [f"TICK{i}" for i in range(600)]  # large universe
        sd.discovery_config = {}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd.portfolio_id = "test"

        with patch.object(sd, '_score_all_universe', return_value=[]) as mock_score_all, \
             patch.object(sd, '_prewarm_cache'), \
             patch.object(sd, '_prewarm_info_cache'):
            sd.run_all_scans()
            mock_score_all.assert_called_once()


def test_score_all_runs_for_large_universe():
    """run_all_scans() uses _score_all_universe() regardless of universe size."""
    from stock_discovery import StockDiscovery

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = [f"TICK{i}" for i in range(600)]  # > 500
        sd.discovery_config = {}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd.portfolio_id = "test"

        called = []
        with patch.object(sd, '_score_all_universe', side_effect=lambda: called.append(True) or []), \
             patch.object(sd, '_prewarm_cache'), \
             patch.object(sd, '_prewarm_info_cache'):
            sd.run_all_scans()

        assert len(called) == 1, "_score_all_universe should always be called"


def test_configured_scan_mode_does_not_return_early_to_score_all():
    from stock_discovery import StockDiscovery

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = ["AAA"]
        sd.discovery_config = {"score_all_enabled": False, "scan_types": {
            "momentum_breakouts": True,
            "oversold_bounces": False,
            "sector_leaders": False,
            "volume_anomalies": True,
            "relative_volume_surge": True,
        }}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd.portfolio_id = None

        with patch.object(sd, '_score_all_universe') as score_all, \
             patch.object(sd, '_prewarm_cache'), \
             patch.object(sd, '_prewarm_info_cache'), \
             patch.object(sd, '_passes_price_volume_filter', return_value=True), \
             patch.object(sd, 'scan_momentum_breakouts', return_value=[]), \
             patch.object(sd, 'scan_volume_anomalies', return_value=[]), \
             patch.object(sd, 'scan_relative_volume_surge', return_value=[]):
            sd.run_all_scans()

    score_all.assert_not_called()


def test_scan_led_mode_accounts_for_every_survivor_and_excludes_degraded_names():
    """The specialized-scan path must satisfy the same fail-closed contract.

    MAX2 is the live regression: score_all_enabled=False used to return no
    reconciliation at all, so its healthy scan was blocked and retried forever.
    """
    from stock_discovery import DiscoveredStock, StockDiscovery
    import scan_resolution as sr

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.scan_universe = ["MATCH", "NO_MATCH", "DEGRADED"]
        sd.discovery_config = {
            "score_all_enabled": False,
            "scan_types": {
                "momentum_breakouts": True,
                "oversold_bounces": False,
                "sector_leaders": False,
                "volume_anomalies": False,
                "relative_volume_surge": False,
            },
        }
        sd.config = {"discovery": sd.discovery_config}
        sd._price_cache = {}
        sd._info_cache = {}
        sd._live_prices = {}
        sd._degraded_info = {}
        sd.portfolio_id = None

        matched = DiscoveredStock(
            "MATCH", "MOMENTUM_BREAKOUT", 70, "Technology", 1000,
            500_000, 20, 5, 55, 2, 3, "2026-08-03", "test")

        def mark_degraded(_tickers):
            sd._degraded_info = {
                "DEGRADED": sr.REASON_REFRESH_FAILED,
            }

        with patch.object(sd, '_score_all_universe') as score_all, \
             patch.object(sd, '_prewarm_cache'), \
             patch.object(sd, '_prewarm_info_cache', side_effect=mark_degraded), \
             patch.object(sd, '_passes_price_volume_filter', return_value=True), \
             patch.object(sd, 'scan_momentum_breakouts', return_value=[matched]) as momentum:
            got = sd.run_all_scans()

    score_all.assert_not_called()
    assert [c.ticker for c in got] == ["MATCH"]
    momentum.assert_called_once()
    assert sorted(momentum.call_args.args[0]) == ["MATCH", "NO_MATCH"]
    recon = sd._reconciliation
    assert recon.survivors == 3
    assert recon.scored == 1
    assert recon.degraded == {"DEGRADED": sr.REASON_REFRESH_FAILED}
    assert recon.rejected == {"NO_MATCH": "scan_no_match"}
    assert recon.balanced is True


def test_max2_rank_includes_fresh_candidate_news_and_short_horizon_signals():
    from stock_discovery import DiscoveredStock, StockDiscovery

    with patch.object(StockDiscovery, '__init__', lambda self, **kw: None):
        sd = StockDiscovery()
        sd.discovery_config = {
            "max_candidates": 100,
            "ranking": {"model": "max2_two_day_expected_return", "news_max_age_days": 2},
            "filters": {"min_avg_dollar_volume": 25_000_000},
        }
        sd._live_prices = {}
        index = pd.bdate_range("2026-01-01", periods=30)
        closes = [10 + i * 0.2 for i in range(30)]
        sd._price_cache = {"AAA_3mo": pd.DataFrame({
            "Close": closes,
            "Open": [value - 0.05 for value in closes],
            "High": [value + 0.1 for value in closes],
            "Low": [value - 0.1 for value in closes],
            "Volume": [600_000] * 29 + [2_400_000],
        }, index=index)}
        candidate = DiscoveredStock("AAA", "MOMENTUM_BREAKOUT", 60, "Technology", 1_000,
                                    600_000, closes[-1], 10, 60, 1, 1, "2026-02-12", "")
        with patch("macro_context.get_position_headlines", return_value={
            "AAA": [{"title": "Fresh catalyst", "age_minutes": 60}],
        }):
            ranked = sd._rank_max2_two_day_candidates([candidate])

    assert ranked[0].discovery_score > 60
    assert "fresh catalysts 1" in ranked[0].notes
