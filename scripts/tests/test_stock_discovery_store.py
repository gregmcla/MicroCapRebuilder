"""
Phase 3.7: a warm-store scan reads its prewarm bars directly from the local
Parquet store (`market_store.read_bars_dict`), never through `cached_download`
/ `_prewarm_cache` / `_fetch_price_data` — those are shared with
`risk_layer.py`'s live sell-signal scoring via `StockScorer` and must never
gain store awareness (see Task 6 review). The scan-only seam is the new
`StockDiscovery._load_universe_from_store` helper, called from
`_score_all_universe` BEFORE the existing network prewarm block.

Contract of the helper:
  - Store warm (has bars, newest session <= 1 session behind today): bulk
    loads `tickers` via `read_bars_dict`, populates
    `self._price_cache[f"{t}_3mo"]`, returns the count loaded (may be 0 if
    the store is warm but happens to miss every requested ticker).
  - Store cold/stale/empty/unreadable: returns None, touches no network
    itself, and its caller (`_score_all_universe`) is expected to fall back
    to the existing `_prewarm_cache` network path unchanged.

These tests exercise the helper directly rather than the full
`_score_all_universe` — that method's Phase 1b (Public.com live quotes) reads
`PUBLIC_API_KEY` from a real `.env` in this repo and would issue a genuine
network call regardless of `MCR_DATA_DIR`, and its cache sweep touches a
hardcoded `data/yf_cache` path that ignores `MCR_DATA_DIR` too — neither is
hermetic. The helper isolates exactly the new store-vs-network branch.
"""
import sys
from pathlib import Path
from unittest.mock import patch
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import market_store as ms


def _seed_warm(tickers, n=70):
    """Bars ending today (a warm store: age_sessions <= 1)."""
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)
    frames = []
    for t in tickers:
        frames.append(pd.DataFrame({
            "ticker": t, "date": [d.date() for d in idx],
            "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
            "adj_close": 49.5, "volume": 1_000_000, "dividend": 0.0,
            "split_factor": 1.0, "source": "yf",
            "ingested_at": pd.Timestamp.today(),
        }))
    ms.write_bars(pd.concat(frames, ignore_index=True))


def _make_discovery():
    from stock_discovery import StockDiscovery
    with patch.object(StockDiscovery, "__init__", lambda self, **kw: None):
        sd = StockDiscovery()
    sd._price_cache = {}
    sd._info_cache = {}
    sd._live_prices = {}
    sd.portfolio_id = None
    sd.discovery_config = {}
    return sd


def test_warm_store_scan_uses_store_no_network(tmp_path, monkeypatch):
    """Store warm + covers the requested universe: _price_cache is populated
    straight from market_store, and the network path (cached_download) is
    never touched — proven by making it raise if called."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_warm(["AAA", "BBB"])

    import stock_discovery

    def boom(*a, **k):
        raise AssertionError("network must not be hit when the store is warm")

    monkeypatch.setattr(stock_discovery, "cached_download", boom)

    sd = _make_discovery()
    loaded = sd._load_universe_from_store(["AAA", "BBB"])

    assert loaded == 2
    assert "AAA_3mo" in sd._price_cache
    assert "BBB_3mo" in sd._price_cache
    df = sd._price_cache["AAA_3mo"]
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert len(df) == 63  # tail(lookback_sessions=63)
    assert abs(float(df["Close"].iloc[-1]) - 49.5) < 1e-9


def test_cold_store_falls_back_to_network(tmp_path, monkeypatch):
    """Empty store: the helper reports "not warm" (None) and never touches
    _price_cache; the scan's existing network prewarm path is what actually
    runs afterwards (verified via _prewarm_cache/cached_download below)."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # No write_bars call at all — empty store.

    sd = _make_discovery()
    loaded = sd._load_universe_from_store(["AAA", "BBB"])

    assert loaded is None
    assert sd._price_cache == {}


def test_stale_store_falls_back_to_network(tmp_path, monkeypatch):
    """Store has data, but its newest session is more than 1 session behind
    today — also treated as cold."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # 10 sessions ending well before today.
    stale_end = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=10)[0]
    idx = pd.bdate_range(end=stale_end, periods=30)
    ms.write_bars(pd.DataFrame({
        "ticker": "AAA", "date": [d.date() for d in idx],
        "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
        "adj_close": 49.5, "volume": 1_000_000, "dividend": 0.0,
        "split_factor": 1.0, "source": "yf",
        "ingested_at": pd.Timestamp.today(),
    }))

    sd = _make_discovery()
    loaded = sd._load_universe_from_store(["AAA"])

    assert loaded is None
    assert sd._price_cache == {}


def test_kill_switch_disables_store_load(tmp_path, monkeypatch):
    """C4 fix: MCR_STORE_READTHROUGH=0 is the documented instant-rollback
    kill switch (CLAUDE.md/PROJECT_STATE.md). `yf_session.cached_download`
    already checked it, but that path is dead for the scan — this method
    (`_load_universe_from_store`) is the ONLY path that actually feeds it.
    A WARM, fully-covering store must still report None (not a store hit)
    when the switch is off, and the caller must actually run the network
    prewarm rather than silently using the store."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MCR_STORE_READTHROUGH", "0")
    _seed_warm(["AAA", "BBB"])

    sd = _make_discovery()
    loaded = sd._load_universe_from_store(["AAA", "BBB"])

    assert loaded is None, "kill switch must force None even though the store is warm"
    assert sd._price_cache == {}

    # Wiring-level: _score_all_universe must fall through to the network
    # prewarm, not silently use the store.
    sd2 = _make_discovery()
    sd2.scan_universe = ["AAA", "BBB"]
    with patch.object(sd2, "_prewarm_cache") as mock_prewarm, \
         patch("yf_session.sweep_stale_cache", lambda *a, **k: 0), \
         patch("public_quotes.is_configured", lambda: False):
        from stock_discovery import StockDiscovery
        StockDiscovery._score_all_universe(sd2)
    mock_prewarm.assert_called()


def _run_score_all_safely(sd, monkeypatch):
    """Run the real _score_all_universe with only the genuinely-external
    subsystems neutralized: `sweep_stale_cache` operates on a hardcoded real
    data/yf_cache path (ignores MCR_DATA_DIR), and public_quotes would make a
    real Public.com call in this repo (PUBLIC_API_KEY lives in a real .env).
    Neither is store-vs-network wiring, so both are stubbed out; everything
    else (throttle stats, fd limit) is pure in-memory/harmless and runs for
    real. With `_price_cache` left empty by the mocked prewarm methods, the
    price/volume prefilter rejects every ticker and the method returns early
    (`if not survivors: return []`) before ever touching StockScorer/network."""
    import yf_session
    import public_quotes
    monkeypatch.setattr(yf_session, "sweep_stale_cache", lambda *a, **k: 0)
    monkeypatch.setattr(public_quotes, "is_configured", lambda: False)
    from stock_discovery import StockDiscovery
    StockDiscovery._score_all_universe(sd)


def test_score_all_universe_wiring_skips_prewarm_when_store_warm(tmp_path, monkeypatch):
    """Integration point: _score_all_universe must call the store-load helper
    BEFORE the network prewarm and skip _prewarm_cache entirely when it
    reports a warm store."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    sd = _make_discovery()
    sd.scan_universe = ["AAA", "BBB"]

    with patch.object(sd, "_load_universe_from_store", return_value=2) as mock_load, \
         patch.object(sd, "_prewarm_cache") as mock_prewarm:
        _run_score_all_safely(sd, monkeypatch)

    mock_load.assert_called_once_with(["AAA", "BBB"])
    mock_prewarm.assert_not_called()


def test_score_all_universe_wiring_runs_prewarm_when_store_cold(tmp_path, monkeypatch):
    """Integration point: when the store-load helper reports cold (None),
    _score_all_universe must still run the existing network prewarm path."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    sd = _make_discovery()
    sd.scan_universe = ["AAA", "BBB"]

    with patch.object(sd, "_load_universe_from_store", return_value=None) as mock_load, \
         patch.object(sd, "_prewarm_cache") as mock_prewarm:
        _run_score_all_safely(sd, monkeypatch)

    mock_load.assert_called_once_with(["AAA", "BBB"])
    mock_prewarm.assert_called()


# ─── Specialized-scan branch (score_all_enabled: false) ──────────────────────
#
# 2026-10-22 VPS scans: MAX2 — the only desk with score_all_enabled false —
# never consulted the store. Its branch of run_all_scans called
# _prewarm_cache(scan_universe) with the default ("1y", "3mo") periods, made
# 131 live yf_bars downloads, spent 376 s in price prewarm and was degraded
# "wall clock 429s over budget 240s", while the score-all desks finished from
# the store in 40-60 s. These scans also read "1y" frames (momentum
# breakouts' 52-week high, oversold bounces' 200-day SMA), so the store must
# fill both cache keys.


def _make_specialized_discovery(universe):
    sd = _make_discovery()
    sd.scan_universe = list(universe)
    sd.full_universe = False
    sd.discovery_config = {
        "score_all_enabled": False,
        "max_scan_tickers": None,
        "scan_types": {
            "momentum_breakouts": True,
            "oversold_bounces": True,
            "sector_leaders": True,
            "volume_anomalies": True,
            "relative_volume_surge": True,
        },
    }
    return sd


def _run_specialized_safely(sd, monkeypatch):
    """Run the real specialized branch of run_all_scans with only the
    genuinely external subsystems neutralized: Public.com (real .env key),
    the survivors' `.info` prewarm (live Yahoo fundamentals), and the
    network bar download, which is recorded rather than performed so a test
    can prove which tickers reached it. Every scan type runs for real
    against whatever the price cache holds."""
    import public_quotes
    import stock_discovery
    monkeypatch.setattr(public_quotes, "is_configured", lambda: False)
    monkeypatch.setattr(sd, "_prewarm_info_cache", lambda tickers: None, raising=False)

    network_calls = []

    def record_download(tickers, *a, **k):
        network_calls.append(([tickers] if isinstance(tickers, str) else list(tickers),
                              k.get("period")))
        return pd.DataFrame()

    monkeypatch.setattr(stock_discovery, "cached_download", record_download)

    seen = []
    real_fetch = sd._fetch_price_data

    def spy_fetch(ticker, period="3mo"):
        df = real_fetch(ticker, period)
        seen.append((ticker, period, None if df is None else len(df)))
        return df

    monkeypatch.setattr(sd, "_fetch_price_data", spy_fetch, raising=False)

    from stock_discovery import StockDiscovery
    result = StockDiscovery.run_all_scans(sd)
    return result, network_calls, seen


def test_specialized_scan_uses_warm_store_no_network_prewarm(tmp_path, monkeypatch):
    """Warm store covering the universe with a full year of bars: the
    specialized branch never calls the network prewarm, never downloads a
    store-covered ticker, and the scan types read 63-session 3mo frames and
    252-session 1y frames straight from the price cache."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_warm(["AAA", "BBB"], n=300)

    sd = _make_specialized_discovery(["AAA", "BBB"])
    with patch.object(sd, "_prewarm_cache") as mock_prewarm:
        _, network_calls, seen = _run_specialized_safely(sd, monkeypatch)

    mock_prewarm.assert_not_called()
    downloaded = {t for tickers, _ in network_calls for t in tickers}
    assert not downloaded & {"AAA", "BBB"}, network_calls

    for t in ("AAA", "BBB"):
        assert len(sd._price_cache[f"{t}_3mo"]) == 63
        assert len(sd._price_cache[f"{t}_1y"]) == 252
        assert list(sd._price_cache[f"{t}_1y"].columns) == ["Open", "High", "Low", "Close", "Volume"]
        # momentum breakouts / oversold bounces read the 1y frame,
        # sector leaders / volume scans read the 3mo frame.
        assert (t, "1y", 252) in seen
        assert (t, "3mo", 63) in seen


def test_store_1y_load_derives_identical_3mo_frames(tmp_path, monkeypatch):
    """One store read at the 1y window feeds both keys; its 3mo slice is
    exactly the frame the score-all path's 63-session read produces."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_warm(["AAA", "BBB"], n=300)

    three_month_only = _make_discovery()
    assert three_month_only._load_universe_from_store(["AAA", "BBB"]) == 2
    assert "AAA_1y" not in three_month_only._price_cache

    both = _make_discovery()
    assert both._load_universe_from_store(["AAA", "BBB"], periods=("1y", "3mo")) == 2
    for t in ("AAA", "BBB"):
        pd.testing.assert_frame_equal(both._price_cache[f"{t}_3mo"],
                                      three_month_only._price_cache[f"{t}_3mo"])
        year = both._price_cache[f"{t}_1y"]
        assert len(year) == 252
        pd.testing.assert_frame_equal(year.tail(63), both._price_cache[f"{t}_3mo"])


def test_store_1y_load_fetches_short_and_missing_history_from_network(tmp_path, monkeypatch):
    """A 1y frame comes from the store only when it spans the full 252
    sessions: a shorter local history may be the store's backfill depth, not
    the ticker's, and a truncated year would understate the 52-week high and
    fail the 200-day SMA. Short names get only their 1y fetched from the
    network; a name absent from the store gets both periods, exactly as the
    network prewarm would have fetched it."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _seed_warm(["AAA", "BBB", "CCC"], n=300)
    _seed_warm(["SHRT"], n=100)

    sd = _make_discovery()
    with patch.object(sd, "_prewarm_cache") as mock_prewarm:
        loaded = sd._load_universe_from_store(
            ["AAA", "BBB", "CCC", "SHRT", "GONE"], periods=("1y", "3mo"))

    assert loaded == 4
    assert len(sd._price_cache["SHRT_3mo"]) == 63
    assert "SHRT_1y" not in sd._price_cache
    assert len(sd._price_cache["AAA_1y"]) == 252
    calls = [(list(c.args[0]), c.kwargs.get("periods")) for c in mock_prewarm.call_args_list]
    assert (["GONE"], ("1y", "3mo")) in calls
    assert (["SHRT"], ("1y",)) in calls
    assert len(calls) == 2


def test_specialized_scan_cold_store_keeps_network_prewarm(tmp_path, monkeypatch):
    """Empty store: the specialized branch runs the same network prewarm it
    always has — the whole universe, default ("1y", "3mo") periods."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    sd = _make_specialized_discovery(["AAA", "BBB"])
    with patch.object(sd, "_prewarm_cache") as mock_prewarm:
        _run_specialized_safely(sd, monkeypatch)

    mock_prewarm.assert_called_once()
    args, kwargs = mock_prewarm.call_args
    assert sorted(args[0]) == ["AAA", "BBB"]
    assert kwargs == {}


def test_specialized_scan_kill_switch_keeps_network_prewarm(tmp_path, monkeypatch):
    """MCR_STORE_READTHROUGH=0 with a warm, fully covering store: the
    specialized branch ignores the store and runs the network prewarm."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MCR_STORE_READTHROUGH", "0")
    _seed_warm(["AAA", "BBB"], n=300)

    sd = _make_specialized_discovery(["AAA", "BBB"])
    with patch.object(sd, "_prewarm_cache") as mock_prewarm:
        _run_specialized_safely(sd, monkeypatch)

    mock_prewarm.assert_called_once()
    args, kwargs = mock_prewarm.call_args
    assert sorted(args[0]) == ["AAA", "BBB"]
    assert kwargs == {}
    assert sd._price_cache == {}
