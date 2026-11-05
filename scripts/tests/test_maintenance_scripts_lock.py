"""Review finding §10: the two maintenance scripts that rewrite a book follow
the desk-lock contract. Network lookups run outside the lock; the
read-modify-write runs inside it, so a trade or snapshot that lands while the
lookups run is kept, not overwritten by a stale copy.

Everything lives under tmp_path (MCR_DATA_DIR and data_files are redirected
by the conftest).
"""
import fcntl
import json

import pandas as pd
import pytest

import backfill_dna_signals
import repair_benchmark_history


def _lock_is_held(data_root, portfolio_id) -> bool:
    """True when another holder has the desk's flock (a separate open file
    description cannot take it without blocking)."""
    lock = data_root / "portfolios" / portfolio_id / ".write.lock"
    if not lock.exists():
        return False
    with open(lock, "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
        return False


@pytest.fixture
def write_spy(monkeypatch, tmp_path):
    """Record whether the desk lock was held at each CSV write."""
    seen: list[bool] = []
    real = pd.DataFrame.to_csv

    def spy(self, path, *args, **kwargs):
        if spy.portfolio_id is not None:  # ignore the test's own seeding writes
            seen.append(_lock_is_held(tmp_path, spy.portfolio_id))
        return real(self, path, *args, **kwargs)

    spy.portfolio_id = None
    monkeypatch.setattr(pd.DataFrame, "to_csv", spy)
    return spy, seen


# ─── backfill_dna_signals ────────────────────────────────────────────────────

def test_backfill_writes_under_the_lock_and_keeps_a_concurrent_trade(tmp_path, monkeypatch, write_spy):
    pid = "desk"
    desk = tmp_path / "portfolios" / pid
    desk.mkdir(parents=True)
    tx = desk / "transactions.csv"
    pd.DataFrame([
        {"transaction_id": "t1", "ticker": "AAA", "action": "BUY", "shares": 10},
        {"transaction_id": "t2", "ticker": "BBB", "action": "BUY", "shares": 5},
    ]).to_csv(tx, index=False)
    monkeypatch.setattr(backfill_dna_signals, "_DATA_DIR", tmp_path)
    (tmp_path / "social_cache").mkdir()
    (tmp_path / "social_cache" / f"{pid}_social.json").write_text(json.dumps({"AAA": {"heat": "hot"}}))
    spy, seen = write_spy
    spy.portfolio_id = pid
    lookups_saw_lock: list[bool] = []

    def lookup(ticker):
        lookups_saw_lock.append(_lock_is_held(tmp_path, pid))
        if ticker == "BBB":  # a trade is booked while the lookups run
            with open(tx, "a") as handle:
                handle.write("t3,CCC,SELL,1\n")
        return {"AAA": 1500.0, "BBB": 250.0}[ticker]

    monkeypatch.setattr(backfill_dna_signals, "_fetch_market_cap_m", lookup)
    result = backfill_dna_signals.backfill_portfolio(pid)

    assert lookups_saw_lock == [False, False]   # network outside the lock
    assert seen == [True]                       # the rewrite inside it
    after = pd.read_csv(tx, keep_default_na=False)
    assert after["transaction_id"].tolist() == ["t1", "t2", "t3"]
    assert after.loc[0, "heat_at_entry"] == "HOT"
    assert float(after.loc[0, "market_cap_at_entry_m"]) == 1500.0
    assert float(after.loc[1, "market_cap_at_entry_m"]) == 250.0
    assert after.loc[2, "market_cap_at_entry_m"] == ""  # the sale is not a buy
    assert result["filled_heat"] == 1 and result["filled_mcap"] == 2


def test_backfill_dry_run_writes_nothing(tmp_path, monkeypatch, write_spy):
    pid = "desk"
    desk = tmp_path / "portfolios" / pid
    desk.mkdir(parents=True)
    tx = desk / "transactions.csv"
    pd.DataFrame([{"transaction_id": "t1", "ticker": "AAA", "action": "BUY", "shares": 10}]).to_csv(
        tx, index=False)
    before = tx.read_bytes()
    monkeypatch.setattr(backfill_dna_signals, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(backfill_dna_signals, "_fetch_market_cap_m", lambda _t: 900.0)
    spy, seen = write_spy
    spy.portfolio_id = pid
    result = backfill_dna_signals.backfill_portfolio(pid, dry_run=True)
    assert result == {"portfolio_id": pid, "would_fill_heat": 0, "would_fill_mcap": 1, "dry_run": True}
    assert seen == [] and tx.read_bytes() == before


# ─── repair_benchmark_history ────────────────────────────────────────────────

def test_repair_writes_under_the_lock_and_keeps_a_concurrent_snapshot(tmp_path, monkeypatch, write_spy):
    pid = "desk"
    desk = tmp_path / "portfolios" / pid
    desk.mkdir(parents=True)
    (desk / "config.json").write_text(json.dumps({"benchmark_symbol": "^GSPC"}))
    snaps = desk / "daily_snapshots.csv"
    pd.DataFrame([
        {"date": "2026-10-01", "total_equity": 100.0, "benchmark_value": 6500.0},
        {"date": "2026-10-02", "total_equity": 101.0, "benchmark_value": 179.28},  # a stock price
    ]).to_csv(snaps, index=False)
    monkeypatch.setattr(repair_benchmark_history, "DATA_DIR", tmp_path)
    spy, seen = write_spy
    spy.portfolio_id = pid
    fetch_saw_lock: list[bool] = []

    def closes(symbol, start, end):
        fetch_saw_lock.append(_lock_is_held(tmp_path, pid))
        with open(snaps, "a") as handle:  # the update job snapshots meanwhile
            handle.write("2026-10-03,102.0,6600.0\n")
        return pd.Series({"2026-10-01": 6500.0, "2026-10-02": 6550.0, "2026-10-03": 6600.0})

    monkeypatch.setattr(repair_benchmark_history, "_closes", closes)
    result = repair_benchmark_history.repair_desk(pid)

    assert fetch_saw_lock == [False] and seen == [True]
    after = pd.read_csv(snaps)
    assert after["date"].tolist() == ["2026-10-01", "2026-10-02", "2026-10-03"]
    assert after["benchmark_value"].tolist() == [6500.0, 6550.0, 6600.0]
    assert result["repaired"] == 1 and result["rows"] == 3
    backup = desk / result["backup"]
    assert pd.read_csv(backup)["benchmark_value"].tolist() == [6500.0, 179.28, 6600.0]


def test_repair_with_no_reference_history_takes_no_lock_and_writes_nothing(tmp_path, monkeypatch, write_spy):
    pid = "desk"
    desk = tmp_path / "portfolios" / pid
    desk.mkdir(parents=True)
    (desk / "config.json").write_text(json.dumps({"benchmark_symbol": "^GSPC"}))
    snaps = desk / "daily_snapshots.csv"
    pd.DataFrame([{"date": "2026-10-01", "benchmark_value": 179.28}]).to_csv(snaps, index=False)
    before = snaps.read_bytes()
    monkeypatch.setattr(repair_benchmark_history, "DATA_DIR", tmp_path)
    monkeypatch.setattr(repair_benchmark_history, "_closes", lambda *a: None)
    spy, seen = write_spy
    spy.portfolio_id = pid
    result = repair_benchmark_history.repair_desk(pid)
    assert result["skipped"] == "no history for ^GSPC"
    assert seen == [] and snaps.read_bytes() == before


# ─── A blank or whole-number column takes the value that repairs it ──────────

def test_backfill_sectors_fills_an_all_blank_column(monkeypatch, tmp_path):
    import backfill_sectors
    import data_files

    positions = data_files.get_positions_file("desk")
    positions.parent.mkdir(parents=True, exist_ok=True)
    positions.write_text("ticker,shares,sector\nAAA,10,\nBBB,5,\n")
    monkeypatch.setattr(backfill_sectors, "_resolve_sector", lambda ticker: "Energy" if ticker == "AAA" else "")
    result = backfill_sectors.backfill_portfolio("desk")
    assert result["still_blank"] == ["BBB"]
    assert positions.read_text() == "ticker,shares,sector\nAAA,10,Energy\nBBB,5,\n"


def test_repair_writes_a_fractional_level_into_a_whole_number_column(tmp_path, monkeypatch):
    pid = "desk"
    desk = tmp_path / "portfolios" / pid
    desk.mkdir(parents=True)
    (desk / "config.json").write_text(json.dumps({"benchmark_symbol": "^GSPC"}))
    snaps = desk / "daily_snapshots.csv"
    snaps.write_text("date,benchmark_value\n2026-10-01,6500\n2026-10-02,179\n2026-10-03,6600\n")
    monkeypatch.setattr(repair_benchmark_history, "DATA_DIR", tmp_path)
    monkeypatch.setattr(repair_benchmark_history, "_closes", lambda *a: pd.Series(
        {"2026-10-01": 6500.0, "2026-10-02": 6550.25, "2026-10-03": 6600.0}))
    assert repair_benchmark_history.repair_desk(pid)["repaired"] == 1
    assert snaps.read_text() == "date,benchmark_value\n2026-10-01,6500.0\n2026-10-02,6550.25\n2026-10-03,6600.0\n"
