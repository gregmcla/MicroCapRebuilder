"""Phase 3.10 — the verification pass for the local Parquet bar store.

Proves the four things the whole Phase-3 store rebuild stands or falls on,
hermetically (no network, no real ingest, MCR_DATA_DIR always pointed at a
fresh tmp_path so nothing here ever touches the real repo's data/):

  A. Score-neutrality (the plan's PRIMARY acceptance test): scoring a store
     frame (market_store.read_bars_dict) against scoring the frame yfinance's
     auto_adjust=True would have returned for the SAME bars must agree within
     1e-6, including a dividend-paying case.
  B. Zero-network + latency: a warm, few-hundred-ticker store load makes NO
     outbound calls; wall-clock is recorded (no hard threshold — flaky).
  C. Degraded mode: store empty + network unreachable -> the scan doesn't
     crash, and .scan_health.json reports the coverage HONESTLY (Phase-1
     scan contract), not a silent success.
  D. Deferred follow-ups from earlier task reviews:
     D1. Per-desk coverage floor in StockDiscovery._load_universe_from_store
         (a globally-warm store thin on THIS desk's universe must fall
         through to the network, not silently starve _price_cache).
     D2. bars_covered regression — a store-warm scan's scan_health record
         must reflect the store-populated count end-to-end.
     D3. Fundamentals info-cache: fundamentals_slice merges (never clobbers)
         and its write is readable by StockDiscovery's own disk-cache loader.
"""
import time
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

import market_store as ms
import scan_health
import ingest_daily
import score_store
from stock_discovery import StockDiscovery
from stock_scorer import StockScorer


# ─────────────────────────────── isolation ─────────────────────────────────


@pytest.fixture(autouse=True)
def _isolate_store(tmp_path, monkeypatch):
    """Every test in this file gets its own empty market_store / scan_health
    / fundamentals-cache tree — never the real repo's data/.

    market_store.py, scan_health.py, and ingest_daily.py all resolve their
    data dir from MCR_DATA_DIR per-call, so the env var alone isolates them.
    Two other things touched by the real _score_all_universe path do NOT
    read MCR_DATA_DIR — both confirmed the hard way while developing this
    file (see task-10-report.md for the incident writeup):

    1. The shared disk `.info` cache. Historically this was
       `StockDiscovery._INFO_DISK_CACHE_DIR` / `_INFO_DISK_CACHE_FILE`, class
       attributes fixed at import time from a hardcoded `DATA_DIR`. An
       incompletely-isolated run of the bars_covered test (D2) overwrote the
       real ~30MB production fundamentals cache with an empty dict (recovered
       from a stale worktree copy). Those attributes are gone:
       `scripts/metadata_cache.py` owns the file, resolves its path per call
       from MCR_DATA_DIR, and refuses outright to open the production cache
       anywhere inside a pytest process (collection included). We do NOT pin
       `_PATH_OVERRIDE` here — that would freeze the path and defeat the
       per-call contract; MCR_DATA_DIR is canonical. `_disk_info_cache` /
       `_disk_cache_loaded` / `_disk_cache_source` / `_disk_cache_signature`
       are still class-level state that persists across instances within a
       process.
    2. score_store.ScoreStore.__init__ creates
       `<DEFAULT_DATA_DIR>/portfolios/{id}/` unconditionally (mkdir runs in
       the constructor, before save_scores is ever called), using a
       hardcoded `DEFAULT_DATA_DIR` — a bare `patch(...save_scores...)`
       does NOT stop the directory from being created for real.

    Patch both here, once, for every test in this module — never rely on an
    individual test remembering to."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(StockDiscovery, "_disk_cache_loaded", False)
    monkeypatch.setattr(StockDiscovery, "_disk_info_cache", {})
    monkeypatch.setattr(StockDiscovery, "_disk_cache_source", None)
    monkeypatch.setattr(StockDiscovery, "_disk_cache_signature", None)
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", tmp_path / "data")
    return tmp_path


# ─────────────────────────────── bar builders ──────────────────────────────


def _bdate_index(n: int) -> pd.DatetimeIndex:
    return pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)


def _raw_ticker_bars(ticker: str, n: int = 70, base: float = 50.0,
                      wave_amp: float = 1.5, wave_period: int = 15,
                      trend: float = 0.15, dividend_at: int = None,
                      dividend_amt: float = 0.0,
                      volume_base: int = 1_000_000) -> pd.DataFrame:
    """One ticker's raw daily bars in the STORE's own basis: `close` is
    split-adjusted/dividend-UNadjusted, `adj_close` is split+dividend
    adjusted, `open`/`high`/`low` are on the `close` basis.

    When `dividend_at` is given (an index into the window), every bar
    STRICTLY BEFORE it is retroactively rescaled by the single-dividend
    adjustment ratio (today's price is unchanged; history is rebased) — the
    one case market_store.read_bars_dict's basis fix exists for.
    """
    idx = _bdate_index(n)
    i = np.arange(n, dtype=float)
    raw_close = base * (1 + trend * i / n) + wave_amp * np.sin(2 * np.pi * i / wave_period)
    raw_close = np.round(raw_close, 4)

    adj_close = raw_close.copy()
    if dividend_at is not None and 0 < dividend_at < n:
        price_before = raw_close[dividend_at - 1]
        factor = (price_before - dividend_amt) / price_before
        adj_close[:dividend_at] = raw_close[:dividend_at] * factor

    dividend_col = np.zeros(n)
    if dividend_at is not None and 0 <= dividend_at < n:
        dividend_col[dividend_at] = dividend_amt

    volume = volume_base + (np.arange(n) % 7) * 50_000 - (np.arange(n) % 3) * 20_000

    return pd.DataFrame({
        "ticker": ticker,
        "date": [d.date() for d in idx],
        "open": raw_close * 0.995,
        "high": raw_close * 1.012,
        "low": raw_close * 0.985,
        "close": raw_close,
        "adj_close": adj_close,
        "volume": volume.astype(float),
        "dividend": dividend_col,
        "split_factor": 1.0,
        "source": "yf",
        "ingested_at": pd.Timestamp.today(),
    })


def _network_basis_frame(raw_df: pd.DataFrame, lookback: int = 63) -> pd.DataFrame:
    """What yfinance's auto_adjust=True would have returned for the SAME
    bars: every OHLC column scaled by the per-row adj_close/close ratio,
    Close set to adj_close, Volume untouched. Built directly off the raw
    table (NOT through market_store) — an independent reference for the
    round-trip comparison."""
    g = raw_df.sort_values("date").tail(lookback)
    close = g["close"].to_numpy(dtype=float)
    adj_close = g["adj_close"].to_numpy(dtype=float)
    factor = adj_close / close
    return pd.DataFrame({
        "Open": g["open"].to_numpy(dtype=float) * factor,
        "High": g["high"].to_numpy(dtype=float) * factor,
        "Low": g["low"].to_numpy(dtype=float) * factor,
        "Close": adj_close,
        "Volume": g["volume"].to_numpy(dtype=float),
    }, index=pd.DatetimeIndex(pd.to_datetime(g["date"])))


def _fake_benchmark(n: int = 40) -> pd.DataFrame:
    """A small, fixed benchmark frame so score_relative_strength is
    deterministic and IDENTICAL for both scorer instances under test — the
    only thing that should differ between the two score_stock() calls is the
    ticker's own O/H/L/C/V basis."""
    idx = _bdate_index(n)
    close = 100.0 + np.arange(n, dtype=float) * 0.1
    return pd.DataFrame({
        "Open": close * 0.995, "High": close * 1.01, "Low": close * 0.99,
        "Close": close, "Volume": 2_000_000.0,
    }, index=idx)


def _seed_many(tickers: list, n_bars: int = 70, base: float = 50.0) -> None:
    """Vectorized seed of many tickers' bars in one write_bars() call —
    used by the latency/zero-network and bars_covered tests."""
    idx = _bdate_index(n_bars)
    frames = []
    for j, t in enumerate(tickers):
        b = base + (j % 25)
        frames.append(pd.DataFrame({
            "ticker": t, "date": [d.date() for d in idx],
            "open": b * 0.995, "high": b * 1.01, "low": b * 0.985,
            "close": b, "adj_close": b * 0.99,
            "volume": float(500_000 + (j % 11) * 20_000),
            "dividend": 0.0, "split_factor": 1.0,
            "source": "yf", "ingested_at": pd.Timestamp.today(),
        }))
    ms.write_bars(pd.concat(frames, ignore_index=True))


def _fake_discovery(portfolio_id: str = None, config: dict = None) -> StockDiscovery:
    """Bypass StockDiscovery.__init__ (which builds a network-backed dynamic
    universe) — mirrors scripts/tests/test_stock_discovery_store.py's
    established hermetic-instance pattern."""
    with patch.object(StockDiscovery, "__init__", lambda self, **kw: None):
        sd = StockDiscovery()
    sd._price_cache = {}
    sd._info_cache = {}
    sd._live_prices = {}
    sd.portfolio_id = portfolio_id
    sd.discovery_config = {}
    sd.config = config if config is not None else {}
    sd.full_universe = False
    return sd


# ═════════════════════ A. score-neutrality (PRIMARY) ═══════════════════════

_SCORE_FIELDS = (
    "price_momentum_score", "earnings_growth_score", "quality_score",
    "volume_score", "volatility_score", "value_timing_score",
    "composite_score", "current_price", "atr_pct",
)


def _sample_raw_frames() -> list:
    return [
        _raw_ticker_bars("PLNA", base=42.0, trend=0.05, wave_amp=1.0, wave_period=11),
        _raw_ticker_bars("PLNB", base=8.0, trend=-0.10, wave_amp=0.6, wave_period=9),
        _raw_ticker_bars("TRNA", base=120.0, trend=0.25, wave_amp=4.0, wave_period=21),
        _raw_ticker_bars("VOLA", base=15.0, trend=0.0, wave_amp=3.0, wave_period=6),
        # The dividend case — adj_close != close — this is the case
        # market_store's O/H/L basis-scaling fix exists for.
        _raw_ticker_bars("DIVA", base=60.0, trend=0.08, wave_amp=1.2,
                          wave_period=13, dividend_at=45, dividend_amt=0.75),
        # A second, larger dividend on a lower-priced name.
        _raw_ticker_bars("DIVB", base=6.5, trend=0.02, wave_amp=0.4,
                          wave_period=8, dividend_at=30, dividend_amt=0.20),
    ]


def test_store_scores_match_network_scores():
    """Task 10.A (PRIMARY acceptance test). For every sample ticker —
    including two DIVIDEND-paying cases — the composite AND every individual
    factor computed from the store's read_bars_dict frame must equal the
    same computed from the auto_adjust=True-equivalent frame, within 1e-6.
    Any divergence is reported by name/field rather than the tolerance being
    loosened."""
    frames = _sample_raw_frames()
    ms.write_bars(pd.concat(frames, ignore_index=True))

    benchmark = _fake_benchmark()
    divergences = []

    for raw in frames:
        ticker = str(raw["ticker"].iloc[0])
        store_frame = ms.read_bars_dict([ticker], lookback_sessions=63)[ticker]
        network_frame = _network_basis_frame(raw, lookback=63)

        assert list(store_frame.columns) == ["Open", "High", "Low", "Close", "Volume"]
        assert len(store_frame) == len(network_frame) == 63

        scorer_store = StockScorer(config={})
        scorer_net = StockScorer(config={})
        with patch.object(StockScorer, "_fetch_price_data", return_value=benchmark):
            score_store_ = scorer_store.score_stock(ticker, df=store_frame)
            score_net = scorer_net.score_stock(ticker, df=network_frame)

        assert score_store_ is not None, f"{ticker}: store frame produced no score"
        assert score_net is not None, f"{ticker}: network frame produced no score"

        for field in _SCORE_FIELDS:
            a = getattr(score_store_, field)
            b = getattr(score_net, field)
            if abs(a - b) > 1e-6:
                divergences.append(f"{ticker}.{field}: store={a!r} vs network={b!r}")

    assert not divergences, (
        "score-neutrality FAILED (store vs network-basis frame) for:\n"
        + "\n".join(divergences)
    )


# ═══════════════════ B. zero-network + latency ═════════════════════════════


def test_store_load_zero_network_and_latency(capsys):
    """Task 10.B. A warm, few-hundred-ticker store load: yf.download AND
    stock_discovery.cached_download are both patched to RAISE — the store
    path must populate _price_cache and raise nothing. Wall-clock is printed
    (no hard threshold assertion — timing assertions are flaky in CI)."""
    n_tickers = 300
    tickers = [f"T{i:04d}" for i in range(n_tickers)]
    _seed_many(tickers, n_bars=70)

    def _boom(*a, **k):
        raise AssertionError("network must not be reached when the store is warm")

    sd = _fake_discovery()
    with patch("yfinance.download", side_effect=_boom), \
         patch("stock_discovery.cached_download", side_effect=_boom):
        t0 = time.perf_counter()
        loaded = sd._load_universe_from_store(tickers)
        elapsed = time.perf_counter() - t0

    assert loaded == n_tickers
    assert len(sd._price_cache) == n_tickers
    for t in (tickers[0], tickers[150], tickers[-1]):
        assert f"{t}_3mo" in sd._price_cache
        assert list(sd._price_cache[f"{t}_3mo"].columns) == ["Open", "High", "Low", "Close", "Volume"]

    with capsys.disabled():
        print(f"\n[Task 10.B] {n_tickers}-ticker warm-store load: "
              f"{elapsed:.4f}s wall-clock, zero network calls")


# ═══════════════════════ C. degraded mode ═══════════════════════════════════


def test_degraded_scan_reports_honest_coverage():
    """Task 10.C. Store empty (cold) AND network unreachable (patched to
    raise): the scan must not crash, and .scan_health.json must record the
    coverage HONESTLY — near-zero bars_covered, and finish() must actually
    mark the run degraded on the G1 coverage gate. A silent success on no
    data fails this test."""
    portfolio_id = "test_desk_degraded"
    tickers = [f"D{i:03d}" for i in range(20)]
    # No write_bars call at all — the store is empty/cold for this desk.

    scan_health.begin(portfolio_id, universe_intended=len(tickers),
                       board_before=50, config={})

    def _boom(*a, **k):
        raise ConnectionError("network unreachable")

    sd = _fake_discovery(portfolio_id=portfolio_id)
    sd.scan_universe = tickers

    with patch("yfinance.download", side_effect=_boom), \
         patch("stock_discovery.cached_download", side_effect=_boom), \
         patch("yf_session.sweep_stale_cache", lambda *a, **k: 0), \
         patch("public_quotes.is_configured", lambda: False):
        result = StockDiscovery._score_all_universe(sd)  # must not raise

    assert result == []

    health = scan_health.read(portfolio_id)
    assert health is not None
    assert health.get("bars_covered") == 0, (
        "degraded scan must record TRUTHFUL near-zero coverage, not silence")
    assert health.get("universe") == len(tickers)

    verdict = scan_health.finish(portfolio_id, config={}, board_after=50)
    assert verdict["degraded"] is True, "zero coverage must trip the G1 gate"
    assert any("coverage" in r for r in verdict["reasons"]), verdict["reasons"]


# ═══════════ D1. per-desk coverage floor (stock_discovery.py fix) ═══════════


def test_thin_store_coverage_falls_through_to_network():
    """Task 10.D1. A store that is warm GLOBALLY but covers only ~10% of
    THIS desk's universe must be treated as unusable for this desk and fall
    through to the network prewarm — not silently starve _price_cache with a
    thin partial hit."""
    covered_tickers = [f"C{i:02d}" for i in range(3)]
    _seed_many(covered_tickers, n_bars=70)

    desk_universe = covered_tickers + [f"U{i:02d}" for i in range(27)]  # 30 total, 10% covered
    assert len(covered_tickers) / len(desk_universe) == pytest.approx(0.10)

    sd = _fake_discovery()
    loaded = sd._load_universe_from_store(desk_universe)

    assert loaded is None, "10% coverage must be treated as unusable, not a partial hit"
    assert sd._price_cache == {}, "a below-floor store load must not partially populate _price_cache"

    # Wiring-level: the REAL (unmocked) coverage-floor logic must still send
    # _score_all_universe down the existing network-prewarm branch.
    sd2 = _fake_discovery()
    sd2.scan_universe = desk_universe
    with patch.object(sd2, "_prewarm_cache") as mock_prewarm, \
         patch("yf_session.sweep_stale_cache", lambda *a, **k: 0), \
         patch("public_quotes.is_configured", lambda: False):
        StockDiscovery._score_all_universe(sd2)
    mock_prewarm.assert_called()


def test_full_coverage_store_is_still_used_directly():
    """Companion to the floor test above: full (100%) coverage must NOT be
    penalized by the new floor logic — this is the pre-existing contract
    (scripts/tests/test_stock_discovery_store.py) re-asserted here since the
    floor check sits right next to it."""
    tickers = ["FULA", "FULB"]
    _seed_many(tickers, n_bars=70)

    sd = _fake_discovery()
    loaded = sd._load_universe_from_store(tickers)

    assert loaded == 2
    assert set(sd._price_cache) == {"FULA_3mo", "FULB_3mo"}


def test_globally_warm_store_refreshes_stale_tickers_individually():
    names = [f"F{i}" for i in range(10)]
    frames = []
    for name in names:
        bars = _raw_ticker_bars(name)
        frames.append(bars.iloc[:-3] if name in {"F8", "F9"} else bars)
    ms.write_bars(pd.concat(frames, ignore_index=True))

    sd = _fake_discovery()
    def network_only_for_stale(tickers, periods):
        assert set(tickers) == {"F8", "F9"}
        assert periods == ("3mo",)
        for ticker in tickers:
            sd._price_cache[f"{ticker}_3mo"] = pd.DataFrame(
                {"Close": [50.0]}, index=[pd.Timestamp.today().normalize()])

    with patch.object(sd, "_prewarm_cache", side_effect=network_only_for_stale) as refresh:
        loaded = sd._load_universe_from_store(names)
    assert loaded == 8
    refresh.assert_called_once()
    assert set(sd._price_cache) == {f"{name}_3mo" for name in names}


def test_globally_warm_but_mostly_stale_store_falls_back():
    names = [f"S{i}" for i in range(10)]
    frames = []
    for name in names:
        bars = _raw_ticker_bars(name)
        frames.append(bars if name in {"S0", "S1"} else bars.iloc[:-3])
    ms.write_bars(pd.concat(frames, ignore_index=True))

    sd = _fake_discovery()
    assert sd._load_universe_from_store(names) is None
    assert sd._price_cache == {}


# ═══════════════ D2. bars_covered regression (store-warm scan) ═════════════


def test_bars_covered_reflects_store_populated_count_end_to_end():
    """Task 10.D2. A store-warm scan's scan_health record must show
    bars_covered equal to the number of tickers ACTUALLY served from the
    store end-to-end (bars_ready heartbeat inside _score_all_universe) — this
    number has a documented history of silent bugs (2026-07-23 coverage
    incident: a 24%-covered scan reported degraded:false)."""
    tickers = [f"S{i:03d}" for i in range(40)]
    _seed_many(tickers, n_bars=70, base=42.0)

    portfolio_id = "test_desk_warm"
    scan_health.begin(portfolio_id, universe_intended=len(tickers),
                       board_before=10, config={})

    sd = _fake_discovery(portfolio_id=portfolio_id)
    sd.scan_universe = tickers

    def _boom(*a, **k):
        raise AssertionError("network must not be hit when the store is warm")

    with patch("stock_discovery.cached_download", side_effect=_boom), \
         patch("yf_session.sweep_stale_cache", lambda *a, **k: 0), \
         patch("public_quotes.is_configured", lambda: False), \
         patch.object(StockDiscovery, "_get_stock_info", return_value={}), \
         patch.object(StockScorer, "_fetch_price_data", return_value=_fake_benchmark()), \
         patch.object(score_store.ScoreStore, "save_scores", lambda self, scores: None):
        StockDiscovery._score_all_universe(sd)

    health = scan_health.read(portfolio_id)
    assert health is not None
    assert health["universe"] == len(tickers)
    assert health["bars_covered"] == len(tickers), (
        "bars_covered must reflect every ticker the store actually served, "
        "end-to-end through the real scan wiring"
    )


# ══════════════ D3. fundamentals info-cache regressions ════════════════════


def test_fundamentals_slice_merges_not_clobbers():
    """Task 10.D3(i). fundamentals_slice() must MERGE its refreshed slice
    into the existing on-disk cache, never replace the whole dict — seed
    many unrelated entries, refresh an unrelated small slice, and confirm
    every seeded entry survives byte-for-byte."""
    unrelated = {f"U{i:03d}": ({"sector": "Whatever", "n": i}, 1_000.0 + i)
                 for i in range(50)}
    ingest_daily._save_info_cache(unrelated)

    fetched = {"NEW1": {"sector": "Tech"}, "NEW2": {"sector": "Healthcare"}}
    n = ingest_daily.fundamentals_slice(
        ["NEW1", "NEW2"], per_day=5, fetch_info=lambda t: fetched.get(t, {}))
    assert n == 2

    cache = ingest_daily._load_info_cache()
    for ticker, entry in unrelated.items():
        assert cache.get(ticker) == entry, f"unrelated entry {ticker} was clobbered"
    assert cache["NEW1"][0] == {"sector": "Tech"}
    assert cache["NEW2"][0] == {"sector": "Healthcare"}


def test_fundamentals_slice_write_is_readable_by_stock_discovery():
    """Task 10.D3(ii). Cross-reader round-trip: a fundamentals_slice() write
    must be in the EXACT schema StockDiscovery._load_disk_info_cache expects
    (ticker -> (info_dict, timestamp)) — prove it by writing through
    ingest_daily and reading back through StockDiscovery's own loader.

    Isolation (class-level, not MCR_DATA_DIR-aware) is handled centrally by
    the `_isolate_store` autouse fixture above — see its docstring for why
    that matters here specifically.
    """
    info = {"sector": "Industrials", "marketCap": 123_000_000}
    n = ingest_daily.fundamentals_slice(["XYZ"], per_day=1, fetch_info=lambda t: info)
    assert n == 1

    StockDiscovery._load_disk_info_cache()
    assert "XYZ" in StockDiscovery._disk_info_cache
    read_info, read_ts = StockDiscovery._disk_info_cache["XYZ"]
    assert read_info == info
    assert isinstance(read_ts, float)
