import sys, datetime as dt, pickle
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ingest_daily as ing
import market_store as ms


@pytest.fixture(autouse=True)
def _no_network_fundamentals(monkeypatch):
    """Every ing.ingest() call in this file now also runs fundamentals_slice
    (Task 5). Stub its default `.info` network fetch for every test in this
    file so a pre-existing test that only cares about bars never silently
    reaches yfinance. Tests that exercise fundamentals_slice directly pass
    their own `fetch_info` explicitly, which overrides this default anyway."""
    monkeypatch.setattr(ing, "_default_fetch_info", lambda t: {})


def _yf_frame(n, start=100.0, last_split=1.0):
    idx = pd.bdate_range("2026-06-01", periods=n)
    df = pd.DataFrame({
        "Open": start, "High": start+1, "Low": start-1, "Close": start,
        "Adj Close": start*0.99, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=idx)
    df.loc[idx[-1], "Stock Splits"] = last_split
    return df


def test_ingest_writes_the_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    fetch = lambda t, **k: _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert log["covered"] == 2
    assert len(ms.read_bars(tickers=["AAA"])) == 10


def test_partial_failure_isolated_per_ticker(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    def fetch(t, **k):
        if t == "BBB":
            raise RuntimeError("throttled")
        return _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert log["covered"] == 1
    assert len(ms.read_bars(tickers=["AAA"])) == 10   # AAA still landed


def test_rerun_same_day_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    fetch = lambda t, **k: _yf_frame(10)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert len(ms.read_bars(tickers=["AAA"])) == 10   # not doubled


def test_intraday_daily_bar_is_not_persisted(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    idx = pd.bdate_range("2026-09-24", periods=2)
    raw = pd.DataFrame({
        "Open": [100.0, 101.0], "High": [101.0, 102.0],
        "Low": [99.0, 100.0], "Close": [100.0, 101.0],
        "Adj Close": [100.0, 101.0], "Volume": [1_000_000, 200_000],
    }, index=idx)
    et = ZoneInfo("America/New_York")
    morning = dt.datetime(2026, 9, 25, 10, tzinfo=et)
    log = ing.ingest(tickers=["AAA"], now_date=morning.date(), now_at=morning,
                     fetch=lambda _ticker, **_kwargs: raw)
    assert log["covered"] == 1
    assert ms.read_bars(tickers=["AAA"])["date"].max() == dt.date(2026, 9, 24)

    final = raw.copy()
    final.loc[idx[-1], "Close"] = 105.0
    final.loc[idx[-1], "Adj Close"] = 105.0
    evening = dt.datetime(2026, 9, 25, 17, 30, tzinfo=et)
    log = ing.ingest(tickers=["AAA"], now_date=evening.date(), now_at=evening,
                     fetch=lambda _ticker, **_kwargs: final)
    assert log["quarantined"] == 0
    assert ms.read_bars(tickers=["AAA"])["date"].max() == dt.date(2026, 9, 25)


def test_old_intraday_close_is_replaced_after_confirmed_overlap(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    idx = pd.bdate_range("2026-09-14", periods=6)
    final = pd.DataFrame({
        "Open": 100.0, "High": 101.0, "Low": 99.0,
        "Close": 100.0, "Adj Close": 100.0, "Volume": 1_000_000,
    }, index=idx)
    final.loc[idx[-1], "Close"] = 103.0
    final.loc[idx[-1], "Adj Close"] = 103.0
    partial = final.copy()
    partial.loc[idx[-1], "Close"] = 95.0
    partial.loc[idx[-1], "Adj Close"] = 95.0
    seed = ing._yf_to_store_rows("AAA", partial)
    seed["ingested_at"] = pd.Timestamp("2026-09-21 09:33:00")
    ms.write_bars(seed)

    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 9, 24),
                     now_at=dt.datetime(2026, 9, 24, 18, tzinfo=ZoneInfo("America/New_York")),
                     fetch=lambda _ticker, **_kwargs: final)
    assert log["covered"] == 1
    assert log["quarantined"] == 0
    after = ms.read_bars(tickers=["AAA"]).sort_values("date")
    assert after["close"].iloc[-1] == 103.0

    # A disagreement on a previously completed bar must still quarantine.
    bad = final.copy()
    bad.loc[idx[-2], "Close"] = 109.0
    bad.loc[idx[-2], "Adj Close"] = 109.0
    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 9, 24),
                     now_at=dt.datetime(2026, 9, 24, 18, tzinfo=ZoneInfo("America/New_York")),
                     fetch=lambda _ticker, **_kwargs: bad)
    assert log["quarantined"] == 1


def test_split_triggers_heal_refetch(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    # Seed the store on the OLD basis.
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 10),
               fetch=lambda t, **k: _yf_frame(8, start=80.0))
    # Next run: a 10:1 split — fresh bars come back on the new basis (/10).
    calls = {"n": 0}
    def fetch(t, **k):
        calls["n"] += 1
        return _yf_frame(8, start=8.0, last_split=10.0)   # uniform /10 vs stored
    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 11), fetch=fetch)
    assert log["healed"] == 1
    assert calls["n"] >= 2   # detect on the incremental fetch, then a full re-fetch

    # Strengthen: prove the heal actually REPLACED old-basis closes, not just
    # incremented a counter (a heal that no-ops on write would still leave
    # log["healed"]==1 and calls["n"]>=2 but the store untouched).
    after = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    assert not (after["close"].round(2) == 80.0).any()
    assert (after["close"].round(2) == 8.0).all()


def test_heal_replaces_full_history_past_2y(tmp_path, monkeypatch):
    """The store never prunes, so in steady state a ticker's stored span can
    exceed the fixed 2y the heal re-fetch used to request. A confirmed split
    must re-fetch the ENTIRE stored history (or a guaranteed superset, e.g.
    period="max") — a fixed 2y re-fetch would leave every stored row older
    than that window permanently stranded on the old (pre-split) basis, a
    silent mixed-basis series. This test must FAIL against the fixed-2y heal
    and PASS once the heal is sized to the full stored span."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    # Seed a store spanning MORE than 2 years, entirely on the OLD basis.
    full_span = pd.bdate_range("2023-06-01", "2026-06-10")
    seed = pd.DataFrame({
        "Open": 80.0, "High": 81.0, "Low": 79.0, "Close": 80.0,
        "Adj Close": 79.5, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=full_span)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 10), fetch=lambda t, **k: seed)

    before = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    assert len(before) > 504                              # sanity: truly spans > 2y
    assert (before["close"] == 80.0).all()
    assert before["date"].min() < dt.date(2024, 6, 11)     # rows older than 2y-ago exist

    # Next run: a uniform 10:1 split shows up on the incremental fetch. The
    # mock below faithfully simulates what a real re-fetch would return for
    # whatever window is requested — a "period=2y" heal (the OLD, buggy call)
    # gets only the trailing ~2 years; a "period=max" heal (the fix) gets the
    # ENTIRE span, matching real yfinance semantics (Close is retroactively
    # split-adjusted, so any window fetched today reads on the new basis).
    def fetch(t, **k):
        if "period" not in k:
            # incremental, warm-ticker fetch: small recent window, new basis
            idx = full_span[-8:]
            df = pd.DataFrame({
                "Open": 8.0, "High": 8.1, "Low": 7.9, "Close": 8.0,
                "Adj Close": 7.95, "Volume": 1_000_000,
                "Dividends": 0.0, "Stock Splits": 0.0,
            }, index=idx)
            df.loc[idx[-1], "Stock Splits"] = 10.0
            return df
        if k["period"] == "max":
            idx = full_span.union(pd.bdate_range("2026-06-11", periods=1))
        else:
            # Simulates a real "2y" yfinance response: only the trailing
            # ~2 years — deliberately NOT a full re-fetch, so it can never
            # heal dates older than ~2y-ago. This is what the OLD (buggy)
            # fixed-2y heal call receives.
            idx = full_span[full_span >= (pd.Timestamp("2026-06-10") - pd.Timedelta(days=730))]
        return pd.DataFrame({
            "Open": 8.0, "High": 8.1, "Low": 7.9, "Close": 8.0,
            "Adj Close": 7.95, "Volume": 1_000_000,
            "Dividends": 0.0, "Stock Splits": 0.0,
        }, index=idx)

    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 11), fetch=fetch)
    assert log["healed"] == 1

    after = ms.read_bars(tickers=["AAA"])
    assert not (after["close"].round(2) == 80.0).any()   # no old-basis row survives
    assert after["close"].min().round(2) == 8.0
    assert after["close"].max().round(2) == 8.0
    assert after["date"].min() == before["date"].min()   # full pre-2y span still present


def test_heal_with_short_refetch_quarantines_not_heals(tmp_path, monkeypatch):
    """C1 fix: the heal path's guard on `full_fresh.empty` alone is not
    enough — a period="max" response can come back NON-EMPTY but SHORT
    (starting after the stored minimum date, e.g. a data source that caps
    history depth). Upserting that would rebase only the dates it covers and
    leave every OLDER stored row permanently stranded on the pre-split
    basis — the exact mixed-basis corruption this subsystem exists to
    prevent. Must quarantine instead of healing, and the store must be left
    byte-for-byte unchanged (no row rewritten, no mixed basis)."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    # Seed a store spanning MORE than 2 years, entirely on the OLD basis.
    full_span = pd.bdate_range("2023-06-01", "2026-06-10")
    seed = pd.DataFrame({
        "Open": 80.0, "High": 81.0, "Low": 79.0, "Close": 80.0,
        "Adj Close": 79.5, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=full_span)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 10), fetch=lambda t, **k: seed)

    before = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    assert before["date"].min() == full_span[0].date()   # sanity: full span stored

    # Next run: a uniform 10:1 split shows up on the incremental fetch, but
    # the "max"-period heal re-fetch comes back TRUNCATED — non-empty, but
    # starting well after the stored minimum date (simulates a data source
    # that caps history depth even for period="max").
    def fetch(t, **k):
        if "period" not in k:
            # incremental, warm-ticker fetch: small recent window, new basis
            idx = full_span[-8:]
            df = pd.DataFrame({
                "Open": 8.0, "High": 8.1, "Low": 7.9, "Close": 8.0,
                "Adj Close": 7.95, "Volume": 1_000_000,
                "Dividends": 0.0, "Stock Splits": 0.0,
            }, index=idx)
            df.loc[idx[-1], "Stock Splits"] = 10.0
            return df
        # heal re-fetch ("max"): SHORT — only the trailing ~30 sessions,
        # nowhere close to the stored minimum date (2023-06-01).
        idx = full_span[-30:]
        return pd.DataFrame({
            "Open": 8.0, "High": 8.1, "Low": 7.9, "Close": 8.0,
            "Adj Close": 7.95, "Volume": 1_000_000,
            "Dividends": 0.0, "Stock Splits": 0.0,
        }, index=idx)

    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 11), fetch=fetch)

    assert log["quarantined"] == 1
    assert log["healed"] == 0
    assert log["covered"] == 0

    after = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    pd.testing.assert_frame_equal(before, after)   # no row rewritten — no mixed basis


def test_incremental_fetch_passes_period_none_for_stale_ticker(tmp_path, monkeypatch):
    """C2 fix: the incremental (warm-ticker) fetch must pass period=None
    EXPLICITLY. cached_download()/yf.download() default period="1y", and
    yfinance 0.2.65 (verified against the installed source) computes
    `end = start + period_td` whenever BOTH `period` and `start` are set and
    `end` is None — so an unset (defaulted) period would silently turn a
    >1y-stale ticker's incremental fetch into a window with a hard end date
    in the PAST: no recent bars come back, detect_adjustment sees no drift,
    and the same dead window is re-requested every run forever. Assert
    directly on the kwargs the injected fetch receives — `period` must be
    present AND None (not merely absent, which would silently re-introduce
    the bug via cached_download's own default), and `start` must anchor near
    the stale stored tail, not "now"."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    # Seed a ticker whose last stored bar is > 1 year stale relative to the
    # next run's now_date (a long quarantine streak / rotated-out-then-back
    # ticker — exactly the case C2 describes).
    stale_last = pd.bdate_range(end="2025-01-15", periods=1)[0]
    seed_idx = pd.bdate_range(end=stale_last, periods=8)
    seed = pd.DataFrame({
        "Open": 50.0, "High": 51.0, "Low": 49.0, "Close": 50.0,
        "Adj Close": 49.5, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=seed_idx)
    ing.ingest(tickers=["AAA"], now_date=dt.date(2025, 1, 15), fetch=lambda t, **k: seed)

    now_date = dt.date(2026, 6, 11)   # ~1.4 years after the last stored bar
    captured_kwargs = []

    def fetch(t, **k):
        captured_kwargs.append(k)
        start = pd.Timestamp(k.get("start", now_date))
        idx = pd.bdate_range(start.normalize(), now_date)
        return pd.DataFrame({
            "Open": 50.0, "High": 51.0, "Low": 49.0, "Close": 50.0,
            "Adj Close": 49.5, "Volume": 1_000_000,
            "Dividends": 0.0, "Stock Splits": 0.0,
        }, index=idx)

    ing.ingest(tickers=["AAA"], now_date=now_date, fetch=fetch)

    assert len(captured_kwargs) == 1
    kw = captured_kwargs[0]
    assert "period" in kw and kw["period"] is None, (
        "incremental fetch must pass period=None explicitly — an absent "
        "period kwarg silently re-defaults to cached_download's period='1y' "
        "and reintroduces the stuck-window bug"
    )
    assert "start" in kw
    requested_start = pd.Timestamp(kw["start"])
    # Anchored a few sessions before the STORED tail (~2025-01-15), not at
    # "now" (2026-06-11) and not at now - 1y either.
    assert requested_start < pd.Timestamp(stale_last)
    assert requested_start < pd.Timestamp(now_date) - pd.Timedelta(days=300)


def test_stale_gap_does_not_blind_append_new_basis(tmp_path, monkeypatch):
    """A cron outage/deploy gap that exceeds the incremental fetch window must
    not silently defeat split detection. Ticker AAA: the gap since the last
    stored bar is long, but the incremental fetch is anchored to guarantee
    overlap with the stored tail, so the split IS detected and healed. Ticker
    BBB: even the anchored fetch finds no overlap (a data-source gap, e.g. a
    delisting/relisting) — this must be skipped/quarantined, never blind-
    appended as a new-basis frame onto old-basis stored history."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    # Seed both tickers on the OLD basis, last bar well before the "today" of
    # the next run (a gap that exceeds a fixed 1mo incremental window).
    seed_idx = pd.bdate_range(end="2026-01-01", periods=8)
    seed = pd.DataFrame({
        "Open": 50.0, "High": 51.0, "Low": 49.0, "Close": 50.0,
        "Adj Close": 49.5, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=seed_idx)
    ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 1, 1),
               fetch=lambda t, **k: seed)

    before = ms.read_bars(tickers=["AAA", "BBB"])
    bbb_before = before[before["ticker"] == "BBB"].sort_values("date").reset_index(drop=True)

    today = pd.Timestamp("2026-06-11")

    def fetch(t, **k):
        if t == "BBB":
            # Data-source gap: no matter what start/period was requested, the
            # provider simply has no data reaching back to the stored tail
            # (e.g. a delisting/relisting symbol gap).
            idx = pd.bdate_range("2026-04-01", today)
            return pd.DataFrame({
                "Open": 5.0, "High": 5.1, "Low": 4.9, "Close": 5.0,
                "Adj Close": 4.95, "Volume": 1_000_000,
                "Dividends": 0.0, "Stock Splits": 0.0,
            }, index=idx)
        # AAA: realistic "today, post-split" response for whatever window
        # was requested — Close is retroactively split-adjusted, so any
        # window fetched today reads on the new basis (5.0).
        if "start" in k:
            start = pd.Timestamp(k["start"])
        elif k.get("period") == "1mo":
            start = today - pd.Timedelta(days=31)
        elif k.get("period") == "2y":
            start = today - pd.Timedelta(days=730)
        else:
            start = pd.Timestamp("2020-01-01")
        idx = pd.bdate_range(start.normalize(), today)
        return pd.DataFrame({
            "Open": 5.0, "High": 5.1, "Low": 4.9, "Close": 5.0,
            "Adj Close": 4.95, "Volume": 1_000_000,
            "Dividends": 0.0, "Stock Splits": 0.0,
        }, index=idx)

    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 11), fetch=fetch)

    assert log["healed"] == 1        # AAA: anchored fetch found overlap, split healed
    assert log["quarantined"] == 1   # BBB: no overlap even after anchoring — skipped

    aaa_after = ms.read_bars(tickers=["AAA"])
    assert not (aaa_after["close"].round(2) == 50.0).any()
    assert (aaa_after["close"].round(2) == 5.0).all()

    # BBB must be untouched — no blind append of the disjoint new-basis frame.
    bbb_after = ms.read_bars(tickers=["BBB"]).sort_values("date").reset_index(drop=True)
    pd.testing.assert_frame_equal(bbb_before, bbb_after)


# ─── Defensive tests (not in the brief, added for this task) ────────────────

def test_error_quarantines_and_leaves_stored_history_untouched(tmp_path, monkeypatch):
    """A single-bar data glitch (not a real corporate action) must NOT rescale
    stored history. It should quarantine (skip) the ticker this run and leave
    the store exactly as it was."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 10),
               fetch=lambda t, **k: _yf_frame(8, start=50.0))
    before = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)

    # One overlap bar is way off (a bad tick); the rest agree at ratio 1.0.
    idx = pd.bdate_range("2026-06-01", periods=8)
    glitch = pd.DataFrame({
        "Open": 50.0, "High": 51.0, "Low": 49.0, "Close": 50.0,
        "Adj Close": 49.5, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=idx)
    glitch.loc[idx[-1], "Close"] = 65.0  # +30% single-bar glitch, not a split

    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 11),
                      fetch=lambda t, **k: glitch)

    assert log["quarantined"] == 1
    assert log["healed"] == 0
    assert log["covered"] == 0
    after = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    pd.testing.assert_frame_equal(before, after)


def test_fleet_universe_unions_scan_and_held_never_drops_owned_name(tmp_path, monkeypatch):
    """fleet_universe() must union every active desk's scan universe with its
    held tickers, and never drop a ticker the fleet actually owns even if no
    desk's discovery universe surfaces it today."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))

    class FakeMeta:
        def __init__(self, pid):
            self.id = pid

    monkeypatch.setattr(ing, "list_portfolios",
                         lambda active_only=True: [FakeMeta("max"), FakeMeta("gscott")])
    monkeypatch.setattr(ing, "get_todays_scan_universe",
                         lambda pid: {"max": ["aaa", "bbb"], "gscott": ["ccc"]}[pid])

    def fake_positions_file(pid):
        p = tmp_path / f"{pid}_positions.csv"
        if pid == "max":
            pd.DataFrame({"ticker": ["zzz"]}).to_csv(p, index=False)
        return p

    monkeypatch.setattr(ing, "get_positions_file", fake_positions_file)

    assert ing.fleet_universe() == ["AAA", "BBB", "CCC", "ZZZ"]


def _fake_desks(monkeypatch, tmp_path, configs):
    """Active desks `configs` = {desk_id: config dict, or None for an unreadable one}."""
    class FakeMeta:
        def __init__(self, pid):
            self.id = pid

    monkeypatch.setattr(ing, "list_portfolios",
                        lambda active_only=True: [FakeMeta(pid) for pid in configs])

    def fake_load_config(pid):
        if configs[pid] is None:
            raise FileNotFoundError(pid)
        return configs[pid]

    monkeypatch.setattr(ing, "load_config", fake_load_config)
    monkeypatch.setattr(ing, "get_positions_file", lambda pid: tmp_path / f"{pid}_positions.csv")


def test_benchmark_symbols_are_spy_plus_every_active_desks_benchmarks(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _fake_desks(monkeypatch, tmp_path, {
        "max": {"benchmark_symbol": "^gspc", "fallback_benchmark": "SPY"},
        "small": {"benchmark_symbol": "^RUT"},
        "mid": {"benchmark_symbol": " ^MID "},
        "blank": {"benchmark_symbol": None},
    })
    assert ing.benchmark_symbols() == ["SPY", "^GSPC", "^MID", "^RUT"]


def test_benchmark_symbols_survive_an_unreadable_config_or_registry(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _fake_desks(monkeypatch, tmp_path, {"good": {"benchmark_symbol": "^RUT"}, "bad": None})
    caplog.set_level("WARNING")
    assert ing.benchmark_symbols() == ["SPY", "^RUT"]
    assert "could not read config for bad" in caplog.text

    def boom(active_only=True):
        raise OSError("registry unreadable")

    monkeypatch.setattr(ing, "list_portfolios", boom)
    assert ing.benchmark_symbols() == ["SPY"]


def test_default_ingest_always_stores_benchmarks_but_not_their_fundamentals(tmp_path, monkeypatch):
    """What-if grading needs each desk's benchmark in the store every night, even
    though no desk's scan universe or holdings contain an index (the cause of the
    MISSING_BENCHMARK_BARS outcomes); an index has no `.info` to refresh."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _fake_desks(monkeypatch, tmp_path, {"max": {"benchmark_symbol": "^GSPC"}})
    monkeypatch.setattr(ing, "get_todays_scan_universe", lambda pid: ["AAA"])
    sliced = []

    def fake_slice(universe, **kwargs):
        sliced.append(list(universe))
        return 0

    monkeypatch.setattr(ing, "fundamentals_slice", fake_slice)
    fetched = []

    def fetch(ticker, **kwargs):
        fetched.append(ticker)
        return _yf_frame(10)

    log = ing.ingest(now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert sliced == [["AAA"]]
    assert sorted(fetched) == ["AAA", "SPY", "^GSPC"]
    assert log["requested"] == 3 and log["covered"] == 3
    assert len(ms.read_bars(tickers=["^GSPC"])) == 10
    assert len(ms.read_bars(tickers=["SPY"])) == 10


def test_explicit_ticker_list_is_not_widened_with_benchmarks(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    _fake_desks(monkeypatch, tmp_path, {"max": {"benchmark_symbol": "^GSPC"}})
    fetched = []
    log = ing.ingest(tickers=["AAA"], now_date=dt.date(2026, 6, 15),
                     fetch=lambda t, **k: (fetched.append(t), _yf_frame(10))[1])
    assert fetched == ["AAA"] and log["requested"] == 1


# ─── Task 5: amortized fundamentals refresh ─────────────────────────────────

def test_fundamentals_refreshes_oldest_slice(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    got = []
    def fetch_info(t):
        got.append(t)
        return {"sector": "Technology", "marketCap": 1e9}
    n = ing.fundamentals_slice([f"T{i:02d}" for i in range(60)],
                               per_day=2, fetch_info=fetch_info)
    assert n == 2 and len(got) == 2   # only ceil(universe/30)=2 per run


def test_fundamentals_selects_oldest_and_unseen_first(tmp_path, monkeypatch):
    """Unseen tickers (no cache entry at all) rank ahead of any seen entry,
    and among seen entries the OLDEST stored as_of goes first. A freshly
    (1-day-old) refreshed ticker must not be re-selected this run."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    universe = [f"T{i:02d}" for i in range(5)]

    cache_dir = tmp_path / "yf_cache"
    cache_dir.mkdir(parents=True)
    now = dt.datetime(2026, 7, 23).timestamp()
    seeded = {
        "T00": ({"sector": "A"}, now - 20 * 86400),   # 20 days old
        "T01": ({"sector": "B"}, now - 1 * 86400),    # 1 day old -- freshest
        "T02": ({"sector": "C"}, now - 25 * 86400),   # 25 days old
        # T03, T04: unseen -- no cache entry at all.
    }
    with open(cache_dir / "stock_info_cache.pkl", "wb") as f:
        pickle.dump(seeded, f)

    got = []
    def fetch_info(t):
        got.append(t)
        return {"sector": "X"}

    n = ing.fundamentals_slice(universe, per_day=3,
                                now_date=dt.date(2026, 7, 23), fetch_info=fetch_info)
    assert n == 3
    assert set(got) == {"T03", "T04", "T02"}   # unseen + oldest-of-the-seen
    assert "T01" not in got                    # freshest must not be re-picked


def test_fundamentals_fetch_failure_does_not_abort_slice(tmp_path, monkeypatch):
    """One ticker's fetch_info raising must not stop the rest of the slice."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    universe = [f"T{i:02d}" for i in range(3)]

    def fetch_info(t):
        if t == "T00":
            raise RuntimeError("throttled")
        return {"sector": "X"}

    n = ing.fundamentals_slice(universe, per_day=3, fetch_info=fetch_info)
    assert n == 2   # T00 failed; T01 and T02 still refreshed

    with open(tmp_path / "yf_cache" / "stock_info_cache.pkl", "rb") as f:
        cache = pickle.load(f)
    assert "T00" not in cache
    assert "T01" in cache and "T02" in cache


def test_ingest_calls_fundamentals_slice(tmp_path, monkeypatch):
    """ingest() wires fundamentals_slice in end-to-end: same universe, the
    documented ceil(len/30) amortization, and reports the count."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    got = []
    def fetch_info(t):
        got.append(t)
        return {"sector": "Technology"}
    fetch = lambda t, **k: _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15),
                      fetch=fetch, fetch_info=fetch_info)
    assert log["fundamentals_refreshed"] == 1   # ceil(2/30) == 1
    assert len(got) == 1


def test_ingest_survives_fundamentals_slice_failure(tmp_path, monkeypatch):
    """A fundamentals-subsystem failure must never abort the bars ingest."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    def boom(*a, **k):
        raise RuntimeError("fundamentals subsystem down")
    monkeypatch.setattr(ing, "fundamentals_slice", boom)
    fetch = lambda t, **k: _yf_frame(10)
    log = ing.ingest(tickers=["AAA", "BBB"], now_date=dt.date(2026, 6, 15), fetch=fetch)
    assert log["covered"] == 2               # bars ingest unaffected
    assert log["fundamentals_refreshed"] == 0
    assert len(ms.read_bars(tickers=["AAA"])) == 10


# ─── 2026-09-25 incident: cached partial-day bars + stranded single-bar errors ──

def _et(*args):
    return dt.datetime(*args, tzinfo=ZoneInfo("America/New_York"))


def _seed_warm(ticker, idx, close=100.0, last_close=None, ingested_at="2026-09-20 17:05:00"):
    frame = pd.DataFrame({
        "Open": close, "High": close + 1, "Low": close - 1,
        "Close": close, "Adj Close": close, "Volume": 1_000_000,
        "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=idx)
    if last_close is not None:
        frame.loc[idx[-1], "Close"] = last_close
        frame.loc[idx[-1], "Adj Close"] = last_close
        frame.loc[idx[-1], "Volume"] = 130_000
    seed = ing._yf_to_store_rows(ticker, frame)
    seed["ingested_at"] = pd.Timestamp(ingested_at)
    ms.write_bars(seed)
    return frame


def test_cached_partial_day_bar_served_after_cutoff_is_not_stored(tmp_path, monkeypatch):
    """2026-09-25: a mid-session ingest filled the yf_bars download cache with
    partial-day bars. The 17:00 run then got cache hits, `_closed_bars_only`
    passed everything (now >= 17:00), and the stale intraday candle was stored
    as the final 2026-09-25 bar. The ingest's default fetch must treat a cache
    entry written before the most recent final-bar cutoff as expired."""
    import yf_session as yfs
    from unittest.mock import patch
    import os
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    cache_dir = tmp_path / "yf_cache"
    monkeypatch.setattr(yfs, "_CACHE_DIR", cache_dir)
    # Make the plain TTL irrelevant: only the final-bar cutoff may reject the entry.
    monkeypatch.setattr(yfs, "_TTL_OVERRIDE", 10 ** 9)

    idx = pd.bdate_range("2026-09-14", periods=9)        # 09-14 .. 09-24
    _seed_warm("AAA", idx)
    fetch_idx = pd.bdate_range("2026-09-14", periods=10)  # .. 09-25
    final = pd.DataFrame({
        "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0,
        "Adj Close": 100.0, "Volume": 1_000_000, "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=fetch_idx)
    partial = final.copy()
    partial.loc[fetch_idx[-1], "Close"] = 99.0
    partial.loc[fetch_idx[-1], "Adj Close"] = 99.0
    partial.loc[fetch_idx[-1], "Volume"] = 130_000

    served = {"frame": partial, "calls": 0}

    def net(*_a, **_k):
        served["calls"] += 1
        return served["frame"]

    with patch.object(yfs.yf, "download", net):
        # 11:00 ET run: fills the cache with the partial bar; store keeps 09-24.
        morning = _et(2026, 9, 25, 11, 0)
        log = ing.ingest(tickers=["AAA"], now_date=morning.date(), now_at=morning)
        assert log["covered"] == 1 and served["calls"] == 1
        assert ms.read_bars(tickers=["AAA"])["date"].max() == dt.date(2026, 9, 24)
        # Backdate the cache entry to the morning fetch time.
        files = list(cache_dir.glob("*.pkl"))
        assert len(files) == 1
        stamp = morning.timestamp()
        os.utime(files[0], (stamp, stamp))

        # 17:30 ET run: Yahoo now has the final bar; the cache must NOT serve
        # the morning's partial candle.
        served["frame"] = final
        evening = _et(2026, 9, 25, 17, 30)
        log = ing.ingest(tickers=["AAA"], now_date=evening.date(), now_at=evening)
        assert served["calls"] == 2, "evening ingest must bypass the pre-cutoff cache entry"
        assert log["quarantined"] == 0 and log["covered"] == 1
        after = ms.read_bars(tickers=["AAA"]).sort_values("date")
        assert after["date"].iloc[-1] == dt.date(2026, 9, 25)
        assert after["close"].iloc[-1] == 100.0

        # The entry the evening run just wrote (after the cutoff) is still a
        # valid hit for the same request later that evening: no re-download.
        served["frame"] = None  # would blow up _yf_to_store_rows if downloaded
        later = _et(2026, 9, 25, 19, 0)
        same_start = pd.Timestamp(dt.date(2026, 9, 24)) - pd.Timedelta(
            days=ing._INCREMENTAL_OVERLAP_BUFFER_DAYS
        )
        again = ing._default_fetch(later)(
            "AAA", start=same_start, period=None, auto_adjust=False, actions=True
        )
        assert served["calls"] == 2
        assert again["Close"].iloc[-1] == 100.0


def test_lone_last_bar_within_band_is_replaced_not_stranded(tmp_path, monkeypatch):
    """536 tickers sat at last stored date 2026-09-25 for weeks because their
    confirmed (ingested_at >= 17:00) last bar was ~1% off Yahoo's final close:
    "error" -> quarantine -> same overlap next night -> quarantine forever.
    When the ONLY disagreeing overlap bar is the most recent stored bar and the
    deviation is inside the replacement band, upsert it and advance."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    idx = pd.bdate_range("2026-09-14", periods=10)       # .. 09-25
    _seed_warm("AAA", idx, last_close=99.0, ingested_at="2026-09-25 17:04:00")

    fetch_idx = pd.bdate_range("2026-09-14", periods=28)  # .. 10-21
    fresh = pd.DataFrame({
        "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0,
        "Adj Close": 100.0, "Volume": 1_000_000, "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=fetch_idx)                                     # 09-25 final close = 100 (~1% off)

    now = _et(2026, 10, 21, 17, 30)
    log = ing.ingest(tickers=["AAA"], now_date=now.date(), now_at=now,
                     fetch=lambda _t, **_k: fresh)
    assert log["quarantined"] == 0
    assert log["covered"] == 1
    assert log["healed"] == 0
    assert log.get("last_bar_replaced") == 1
    after = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    assert after["date"].iloc[-1] == dt.date(2026, 10, 21)
    replaced = after.loc[after["date"] == dt.date(2026, 9, 25)]
    assert len(replaced) == 1
    assert replaced["close"].iloc[0] == 100.0
    assert replaced["volume"].iloc[0] == 1_000_000


@pytest.mark.parametrize("case", ["two_bars_off", "last_bar_far_off", "older_bar_off"])
def test_real_overlap_errors_still_quarantine(tmp_path, monkeypatch, case):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    idx = pd.bdate_range("2026-09-14", periods=10)       # .. 09-25
    _seed_warm("AAA", idx, ingested_at="2026-09-25 17:04:00")
    before = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)

    fetch_idx = pd.bdate_range("2026-09-14", periods=28)
    fresh = pd.DataFrame({
        "Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.0,
        "Adj Close": 100.0, "Volume": 1_000_000, "Dividends": 0.0, "Stock Splits": 0.0,
    }, index=fetch_idx)
    if case == "two_bars_off":
        fresh.loc[fetch_idx[9], "Close"] = 101.0   # 09-25, +1%
        fresh.loc[fetch_idx[8], "Close"] = 101.0   # 09-24, +1%
    elif case == "last_bar_far_off":
        fresh.loc[fetch_idx[9], "Close"] = 120.0   # +20%: outside the band
    else:
        fresh.loc[fetch_idx[8], "Close"] = 101.0   # only an OLDER bar is off

    now = _et(2026, 10, 21, 17, 30)
    log = ing.ingest(tickers=["AAA"], now_date=now.date(), now_at=now,
                     fetch=lambda _t, **_k: fresh)
    assert log["quarantined"] == 1
    assert log["covered"] == 0
    assert "last_bar_replaced" not in log
    after = ms.read_bars(tickers=["AAA"]).sort_values("date").reset_index(drop=True)
    pd.testing.assert_frame_equal(before, after)
