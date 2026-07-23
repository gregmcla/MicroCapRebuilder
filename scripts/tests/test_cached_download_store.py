"""
cached_download reads scan-period, single-ticker requests through the local
bar store (Phase 3.6) — a scan should never hit the network when the store
already has enough sessions. 5d / non-scan periods / multi-ticker / store-miss
must all fall through to the existing network path unchanged.
"""
import sys, datetime as dt
from pathlib import Path
from unittest.mock import patch
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yf_session as yfs
import market_store as ms


def _seed(tmp_path, ticker="AAA", n=80):
    idx = pd.bdate_range("2026-01-02", periods=n)
    ms.write_bars(pd.DataFrame({
        "ticker": ticker, "date": [d.date() for d in idx],
        "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
        "adj_close": 49.5, "volume": 1_000_000, "dividend": 0.0,
        "split_factor": 1.0, "source": "yf",
        "ingested_at": pd.Timestamp("2026-07-23T17:00:00"),
    }))


def test_scan_period_served_from_store_no_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)

    def boom(*a, **k):
        raise AssertionError("network must not be hit for a store-served scan period")

    with patch.object(yfs.yf, "download", boom):
        df = yfs.cached_download("AAA", period="3mo")
    assert len(df) == 63 and "Close" in df.columns


def test_5d_always_goes_to_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period="5d")
    assert called["n"] == 1  # store never serves the live 5d path


def test_store_miss_falls_through_to_network(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("ZZZ", period="3mo")  # not in store
    assert called["n"] == 1


def test_kill_switch_disables_readthrough(tmp_path, monkeypatch):
    """MCR_STORE_READTHROUGH=0 bypasses the store entirely, even on a
    store-served scan period — instant rollback to network behavior."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    monkeypatch.setenv("MCR_STORE_READTHROUGH", "0")
    _seed(tmp_path)
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period="3mo")
    assert called["n"] == 1


def test_thin_store_falls_through_below_min_bars(tmp_path, monkeypatch):
    """A store with fewer than _STORE_MIN_BARS rows for the requested window
    must not be trusted to serve a score — fall through to network rather than
    degrade the scan with a thin sample."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path, n=20)  # well below _STORE_MIN_BARS (40)
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period="3mo")
    assert called["n"] == 1
