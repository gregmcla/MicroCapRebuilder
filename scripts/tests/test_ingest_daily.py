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
