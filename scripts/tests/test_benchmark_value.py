#!/usr/bin/env python3
"""benchmark_value must be the configured index or nothing at all.

Root cause (2026-07-23): `fetch_benchmark_value` called raw `yf.download`,
bypassing `cached_download`'s mismatched-ticker guard, so yfinance's habit of
handing back a previously-downloaded frame wrote POSITION PRICES into the
benchmark column — verified exact matches on max (HCI@179.28, UNF@263.94,
TS@53.80, KOP@43.09). It also silently fell back to an ETF at a different
scale (^GSPC 7407 vs SPY 738), mixing two instruments in one unlabelled series.
21-50% of rows were corrupt on every desk.
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_state as ps


def _frame(value: float, ticker: str = "^GSPC"):
    return pd.DataFrame(
        {"Close": [value]},
        index=pd.to_datetime(["2026-07-23"]),
    ).rename(columns={"Close": "Close"}).assign(_t=ticker).drop(columns=["_t"])


CFG = {"benchmark_symbol": "^GSPC", "fallback_benchmark": "SPY"}


def test_returns_the_index_level_on_a_clean_fetch():
    with patch("yf_session.uncached_download", return_value=_frame(7407.46)):
        assert ps.fetch_benchmark_value(CFG) == 7407.46


def test_empty_frame_returns_none_not_a_guess():
    with patch("yf_session.uncached_download", return_value=pd.DataFrame()):
        assert ps.fetch_benchmark_value(CFG) is None


def test_never_substitutes_the_fallback_etf_scale():
    # SPY (~738) must never land in a ^GSPC (~7407) series. A failed primary
    # fetch yields None so the row is written blank.
    with patch("yf_session.uncached_download", return_value=pd.DataFrame()):
        assert ps.fetch_benchmark_value(CFG) is None


def test_rejects_a_value_far_from_the_last_known_good():
    # A position price (HCI @ 179.28) offered against a ~7400 index.
    with patch("yf_session.uncached_download", return_value=_frame(179.28)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) is None


def test_accepts_a_normal_daily_move_against_last_good():
    with patch("yf_session.uncached_download", return_value=_frame(7391.23)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) == 7391.23


def test_accepts_a_large_but_plausible_move():
    # -8% is a crash day, not a data error — must still be recorded.
    with patch("yf_session.uncached_download", return_value=_frame(6884.58)):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) == 6884.58


def test_no_last_good_still_rejects_absurd_scale():
    # First-ever row: nothing to compare against, but an index quoted at 32.74
    # is not an index. The floor is a static plausibility band per symbol class.
    with patch("yf_session.uncached_download", return_value=_frame(32.74)):
        assert ps.fetch_benchmark_value(CFG, last_good=None) is None


def test_nan_is_rejected():
    """NaN comparisons are ALL False, so a NaN sails through every threshold —
    and `save_snapshot` writes on truthiness, where NaN is True. This is how
    blank/garbage cells got written in the first place."""
    with patch("yf_session.uncached_download", return_value=_frame(float("nan"))):
        assert ps.fetch_benchmark_value(CFG, last_good=7483.24) is None
        assert ps.fetch_benchmark_value(CFG, last_good=None) is None


def test_nan_is_truthy_the_footgun_this_guards():
    # Documents why the guard is needed at all.
    assert bool(float("nan")) is True
    assert (float("nan") < 1000.0) is False


def test_repair_treats_nan_cell_as_corrupt():
    from repair_benchmark_history import disagrees_with_reference, is_implausible
    nan = float("nan")
    assert is_implausible(nan, "^GSPC")
    assert disagrees_with_reference(nan, 7407.46)


def test_fetch_exception_returns_none():
    with patch("yf_session.uncached_download", side_effect=RuntimeError("throttled")):
        assert ps.fetch_benchmark_value(CFG) is None


def test_uses_the_guarded_live_path_not_raw_yf_download():
    """CLAUDE.md: never call yf.download directly — cached_download carries the
    mismatched-ticker guard that this bug needed.

    Checked on the AST, not the text: the docstring legitimately *names*
    yf.download while explaining the bug, so a substring search would fail on
    its own explanation.
    """
    import ast

    src = (Path(__file__).resolve().parent.parent / "price_layer.py").read_text()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "fetch_benchmark_value")
    called = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                base = f.value
                called.add(f"{getattr(base, 'id', '')}.{f.attr}")
            elif isinstance(f, ast.Name):
                called.add(f.id)
    assert "yf.download" not in called, f"raw yf.download is back: {called}"
    # live_bars, never the bars cache: see the mid-session tests below.
    assert "live_bars" in called
    assert "daily_bars" not in called


# ── never the session's earlier frame (2026-11-19) ─────────────────────────────
# The 09:32 update cached a 5d frame ending in the open session; the 12:00 and
# 16:15 runs reused it, so MAX's 2026-11-19 row held 7406.57 against a 7175.83
# close. These stub yfinance's own download (the cache under it is the real
# one, redirected to tmp_path by conftest), so they exercise the cache itself.

def _session_frame(last: float):
    return pd.DataFrame(
        {"Open": [7300.0, last], "High": [7300.0, last], "Low": [7300.0, last],
         "Close": [7300.0, last], "Volume": [1, 1]},
        index=pd.to_datetime(["2026-11-18", "2026-11-19"]),
    )


def test_a_mid_session_cached_frame_is_not_served(monkeypatch):
    import yf_session

    served = {"frame": _session_frame(7406.57)}       # the 09:32 print
    calls = []

    def download(tickers, **kwargs):
        calls.append(tickers)
        return served["frame"]

    monkeypatch.setattr("yfinance.download", download)
    # Inside any TTL: the morning job fills the bars cache with this exact window.
    monkeypatch.setattr(yf_session, "_current_ttl", lambda: 12 * 3600)
    morning = yf_session.cached_download("^GSPC", period="5d", interval="1d", progress=False)
    assert float(morning["Close"].iloc[-1]) == 7406.57
    assert len(calls) == 1

    served["frame"] = _session_frame(7175.83)         # the close, at 16:15
    assert ps.fetch_benchmark_value(CFG, last_good=7300.0) == 7175.83
    assert len(calls) == 2, "fetch_benchmark_value must go to the provider, not the cache"


def test_benchmark_fetch_never_reads_or_writes_the_bars_cache():
    with patch("yf_session.cached_download",
               side_effect=AssertionError("bars cache consulted")) as cached, \
         patch("yf_session.uncached_download", return_value=_frame(7175.83)) as live:
        assert ps.fetch_benchmark_value(CFG, last_good=7406.57) == 7175.83
    cached.assert_not_called()
    live.assert_called_once()
    args, kwargs = live.call_args
    assert args == ("^GSPC",)
    assert kwargs["period"] == "5d" and kwargs["interval"] == "1d"


@pytest.mark.parametrize("level, last_good", [
    (float("nan"), 7300.0),     # NaN is truthy; save_snapshot would write it
    (179.28, None),             # a stock price, below any index level
    (9200.0, 7300.0),           # +26% vs last good: outside the daily band
    (5400.0, 7300.0),           # -26%
])
def test_guards_still_reject_bad_values_on_the_live_path(level, last_good):
    with patch("yf_session.uncached_download", return_value=_frame(level)):
        assert ps.fetch_benchmark_value(CFG, last_good=last_good) is None


def test_live_path_failure_is_none_not_a_cached_value():
    with patch("yf_session.uncached_download", return_value=pd.DataFrame()), \
         patch("yf_session.cached_download", return_value=_frame(7406.57)):
        assert ps.fetch_benchmark_value(CFG) is None


# ── the repair tool ───────────────────────────────────────────────────────────

def test_is_implausible_flags_position_prices_and_passes_index_levels():
    from repair_benchmark_history import is_implausible
    assert is_implausible(179.28, "^GSPC")      # HCI's price
    assert is_implausible(247.64, "^RUT")       # IWM-scale, not ^RUT
    assert is_implausible(32.74, "^GSPC")
    assert not is_implausible(7391.23, "^GSPC")
    assert not is_implausible(2931.90, "^RUT")
    assert not is_implausible(3757.39, "^MID")


def test_is_implausible_handles_blank_and_garbage():
    from repair_benchmark_history import is_implausible
    assert is_implausible(None, "^GSPC")
    assert is_implausible("", "^GSPC")
    assert is_implausible("abc", "^GSPC")


def test_scale_floor_alone_misses_a_wrong_INDEX():
    """The floor catches stock prices but not another index at similar scale —
    this is the class the first repair pass missed (^RUT 2931 in a ^GSPC series,
    ^GSPC 7483 in a ^MID series)."""
    from repair_benchmark_history import is_implausible
    assert not is_implausible(2931.90, "^GSPC")   # passes the floor...
    assert not is_implausible(7483.24, "^MID")


def test_reference_comparison_catches_the_wrong_index():
    from repair_benchmark_history import disagrees_with_reference
    assert disagrees_with_reference(2931.90, 7407.46)    # ^RUT in a ^GSPC row
    assert disagrees_with_reference(7483.24, 3757.39)    # ^GSPC in a ^MID row
    assert disagrees_with_reference(29298.0, 2931.90)    # 10x artifact
    assert disagrees_with_reference(179.28, 7407.46)     # stock price


def test_reference_comparison_tolerates_rounding_and_stale_session():
    from repair_benchmark_history import disagrees_with_reference
    assert not disagrees_with_reference(7407.46, 7407.46)
    assert not disagrees_with_reference(7401.00, 7407.46)   # within 2%


def test_reference_comparison_leaves_cells_alone_without_a_reference():
    from repair_benchmark_history import disagrees_with_reference
    assert not disagrees_with_reference(7407.46, None)
    assert not disagrees_with_reference(7407.46, 0)


def test_reference_comparison_honours_a_tight_max_drift():
    from repair_benchmark_history import disagrees_with_reference
    # 0.5% off the close: inside the default 2%, outside a 0.05% tolerance.
    assert not disagrees_with_reference(7211.71, 7175.83)
    assert disagrees_with_reference(7211.71, 7175.83, max_drift=0.0005)
    assert not disagrees_with_reference(7175.83, 7175.83, max_drift=0.0005)
    assert not disagrees_with_reference(7176.00, 7175.83, max_drift=0.0005)  # rounding


def _seed_desk(root, rows):
    import json
    desk = root / "portfolios" / "desk"
    desk.mkdir(parents=True)
    (desk / "config.json").write_text(json.dumps({"benchmark_symbol": "^GSPC"}))
    snaps = desk / "daily_snapshots.csv"
    pd.DataFrame(rows).to_csv(snaps, index=False)
    return desk, snaps


def test_max_drift_repairs_a_half_percent_drift_the_default_leaves(tmp_path, monkeypatch):
    import repair_benchmark_history as repair

    desk, snaps = _seed_desk(tmp_path, [
        {"date": "2026-11-18", "total_equity": 100.0, "benchmark_value": 7300.00},
        {"date": "2026-11-19", "total_equity": 101.0, "benchmark_value": 7211.71},  # +0.5%
    ])
    monkeypatch.setattr(repair, "DATA_DIR", tmp_path)
    monkeypatch.setattr(repair, "_closes", lambda symbol, start, end: pd.Series(
        {"2026-11-18": 7300.00, "2026-11-19": 7175.83}))

    default = repair.repair_desk("desk")
    assert default["corrupt"] == 0 and default["repaired"] == 0
    assert "backup" not in default
    assert pd.read_csv(snaps)["benchmark_value"].tolist() == [7300.00, 7211.71]

    dry = repair.repair_desk("desk", dry_run=True, max_drift=0.0005)
    assert dry["corrupt"] == 1 and dry["repaired"] == 1 and "backup" not in dry
    assert pd.read_csv(snaps)["benchmark_value"].tolist() == [7300.00, 7211.71]

    tight = repair.repair_desk("desk", max_drift=0.0005)
    assert tight["repaired"] == 1
    assert pd.read_csv(snaps)["benchmark_value"].tolist() == [7300.00, 7175.83]
    backup = desk / tight["backup"]
    assert pd.read_csv(backup)["benchmark_value"].tolist() == [7300.00, 7211.71]


def test_cli_max_drift_dry_run_prints_per_desk_counts(tmp_path, monkeypatch, capsys):
    import repair_benchmark_history as repair

    _, snaps = _seed_desk(tmp_path, [
        {"date": "2026-11-19", "total_equity": 101.0, "benchmark_value": 7406.57},
    ])
    before = snaps.read_bytes()
    monkeypatch.setattr(repair, "DATA_DIR", tmp_path)
    monkeypatch.setattr(repair, "_closes", lambda symbol, start, end: pd.Series(
        {"2026-11-19": 7175.83}))
    monkeypatch.setattr(sys, "argv", ["repair_benchmark_history.py",
                                      "--max-drift", "0.0005", "--dry-run"])

    assert repair.main() == 0
    out = capsys.readouterr().out
    assert "max drift 0.0005 (dry run)" in out
    row = next(line for line in out.splitlines() if "^GSPC" in line)
    assert row.split()[:6] == ["desk", "^GSPC", "1", "1", "1", "0"]
    assert "WOULD REPAIR: 1 of 1" in out
    assert snaps.read_bytes() == before


def test_cli_rejects_a_drift_that_is_not_a_fraction(monkeypatch):
    import repair_benchmark_history as repair

    monkeypatch.setattr(sys, "argv", ["repair_benchmark_history.py", "--max-drift", "2"])
    with pytest.raises(SystemExit):
        repair.main()


def test_reference_closes_drop_the_open_session_bar(monkeypatch):
    """Before 16:00 ET today's daily bar is a moving level, not a close."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    import repair_benchmark_history as repair

    frame = _session_frame(7406.57)
    with patch("yf_session.uncached_download", return_value=frame) as live, \
         patch("yf_session.cached_download",
               side_effect=AssertionError("bars cache consulted")):
        et = ZoneInfo("America/New_York")
        mid = repair._closes("^GSPC", "2026-11-18", "2026-11-19",
                             now=datetime(2026, 11, 19, 12, 0, tzinfo=et))
        after = repair._closes("^GSPC", "2026-11-18", "2026-11-19",
                               now=datetime(2026, 11, 19, 16, 30, tzinfo=et))
    assert live.call_count == 2
    assert list(mid.index) == ["2026-11-18"]
    assert list(after.index) == ["2026-11-18", "2026-11-19"]
