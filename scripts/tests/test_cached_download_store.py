"""
cached_download reads scan-period, single-ticker requests through the local
bar store (Phase 3.6) — a scan should never hit the network when the store
already has enough sessions. 5d / non-scan periods / multi-ticker / store-miss
must all fall through to the existing network path unchanged.

Phase 3.6 review: the read-through is OPT-IN via allow_store=True (default
False). This is what structurally guarantees the live decision path
(risk_layer's Layer-1 sell-signal checks, market_regime, execute, benchmark,
macro — none of which pass allow_store) can never be served stale data from
the store. Tests below that exercise store *service* pass allow_store=True
explicitly; the default-off behavior gets its own dedicated test.
"""
import sys, datetime as dt, math
from pathlib import Path
from unittest.mock import patch
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yf_session as yfs
import market_store as ms
import stock_scorer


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
        df = yfs.cached_download("AAA", period="3mo", allow_store=True)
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
        yfs.cached_download("AAA", period="3mo", allow_store=True)
    assert called["n"] == 1  # kill switch wins even though the caller opted in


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
        yfs.cached_download("AAA", period="3mo", allow_store=True)
    assert called["n"] == 1  # thin store rejected even though the caller opted in


def test_readthrough_off_by_default_goes_to_network(tmp_path, monkeypatch):
    """Phase 3.6 review: allow_store defaults to False. Even when the store
    fully covers a single-ticker scan-period request, omitting allow_store
    must skip the store entirely and hit the network — this is the structural
    guarantee that risk_layer/market_regime/execute/benchmark/macro (none of
    which pass allow_store) can never be served from the store."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period="3mo")  # no allow_store kwarg at all
    assert called["n"] == 1


def test_multi_ticker_never_uses_store(tmp_path, monkeypatch):
    """Even with allow_store=True and full store coverage, list input must
    bypass the store — the read-through is single-ticker only."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path, ticker="AAA")
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download(["AAA"], period="3mo", allow_store=True)
    assert called["n"] == 1


def test_cached_download_handles_period_none_in_cache_key(tmp_path, monkeypatch):
    """C2 companion: ingest_daily's incremental (warm-ticker) fetch now
    passes period=None explicitly so yfinance honors [start, now) instead of
    [start, start+1y] (see scripts/tests/test_ingest_daily.py). cached_download
    builds its cache key by string-interpolating `period` — this must not
    raise for period=None, and a repeat call with the same args must still
    hit the cache rather than re-downloading."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        df1 = yfs.cached_download("AAA", period=None, start=dt.date(2026, 1, 1))
        df2 = yfs.cached_download("AAA", period=None, start=dt.date(2026, 1, 1))

    assert called["n"] == 1          # second call served from cache, not re-downloaded
    assert not df1.empty and not df2.empty


def test_real_consumer_shape_from_store(tmp_path, monkeypatch):
    """The store-served frame must be genuinely usable, not just column-shaped:
    exact OHLCV columns, an ascending DatetimeIndex, and a real stock_scorer
    scoring helper must be able to consume it and return a number. (Task 7
    wires a real scan consumer to pass allow_store; until then this asserts
    the frame contract directly.)"""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(yfs, "_CACHE_DIR", tmp_path / "yf_cache")
    _seed(tmp_path)

    def boom(*a, **k):
        raise AssertionError("network must not be hit for a store-served scan period")

    with patch.object(yfs.yf, "download", boom):
        df = yfs.cached_download("AAA", period="3mo", allow_store=True)

    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.is_monotonic_increasing

    scorer = stock_scorer.StockScorer(config={})
    score, rsi = scorer.score_rsi(df)
    assert isinstance(score, float) and not math.isnan(score)
    assert isinstance(rsi, float) and not math.isnan(rsi)


def test_not_before_rejects_older_cache_entry_but_keeps_newer(tmp_path, monkeypatch):
    """`not_before`: a cache entry whose write time predates the given epoch
    is treated as expired even inside the TTL (2026-09-25 partial-bar incident:
    ingest_daily passes the most recent 17:00 ET final-bar cutoff here)."""
    import os, time
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    cache_dir = tmp_path / "yf_cache"
    monkeypatch.setattr(yfs, "_CACHE_DIR", cache_dir)
    monkeypatch.setattr(yfs, "_TTL_OVERRIDE", 10 ** 9)
    called = {"n": 0}

    def net(*a, **k):
        called["n"] += 1
        return pd.DataFrame({"Close": [1.0, 2.0]})

    with patch.object(yfs.yf, "download", net):
        yfs.cached_download("AAA", period=None, start=dt.date(2026, 1, 1))
        assert called["n"] == 1
        (f,) = cache_dir.glob("*.pkl")
        old = time.time() - 6 * 3600
        os.utime(f, (old, old))
        # Entry is older than the cutoff -> refetch.
        yfs.cached_download("AAA", period=None, start=dt.date(2026, 1, 1),
                            not_before=time.time() - 3600)
        assert called["n"] == 2
        # Rewritten just now -> a cutoff in the past is a hit.
        yfs.cached_download("AAA", period=None, start=dt.date(2026, 1, 1),
                            not_before=time.time() - 3600)
        assert called["n"] == 2
