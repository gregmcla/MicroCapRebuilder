import sys, datetime as dt
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ingest_daily as ing
import market_store as ms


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
