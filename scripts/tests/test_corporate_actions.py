import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import corporate_actions as ca


def _overlap(dates, closes):
    return pd.DataFrame({"date": dates, "close": closes})


# --- brief's required tests (verbatim) --------------------------------

def test_uniform_shift_is_an_adjustment():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh = _overlap(dates, [10.0, 10.2, 10.1, 10.3])   # 10:1 split, uniform /10
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "adjustment" and abs(r["ratio"] - 0.1) < 1e-6


def test_split_yahoo_forgot_to_stamp_still_detected():
    # No Stock Splits column at all — the ratio shift is the only signal.
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [8.0, 8.4, 8.2, 8.6])
    fresh = _overlap(dates, [1.0, 1.05, 1.025, 1.075])  # uniform /8
    assert ca.detect_adjustment(stored, fresh)["kind"] == "adjustment"


def test_single_bar_error_is_not_an_adjustment():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh = _overlap(dates, [100.0, 51.0, 101.0, 103.0])  # one bad bar
    assert ca.detect_adjustment(stored, fresh)["kind"] == "error"


def test_no_shift_is_none():
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = _overlap(dates, [100.0, 102.0, 101.0, 103.0])
    fresh = _overlap(dates, [100.0, 102.0, 101.0, 103.05])  # within noise
    assert ca.detect_adjustment(stored, fresh)["kind"] == "none"


def test_adj_basis_id_changes_after_a_split():
    b1 = pd.DataFrame({"split_factor": [1.0, 1.0], "dividend": [0.0, 0.0],
                        "date": pd.bdate_range("2026-06-01", periods=2).date})
    b2 = b1.copy()
    b2.loc[1, "split_factor"] = 10.0
    assert ca.adj_basis_id(b1) != ca.adj_basis_id(b2)


# --- extra defensive tests (money-critical module; brief mandates >= 2) --

def test_no_overlap_dates_does_not_crash_and_is_none():
    stored = _overlap(pd.bdate_range("2026-06-01", periods=4), [100.0, 102.0, 101.0, 103.0])
    fresh = _overlap(pd.bdate_range("2026-07-01", periods=4), [10.0, 10.2, 10.1, 10.3])
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "none" and r["ratio"] is None


def test_empty_frames_do_not_crash_and_are_none():
    empty = pd.DataFrame({"date": [], "close": []})
    r = ca.detect_adjustment(empty, empty)
    assert r["kind"] == "none" and r["ratio"] is None


def test_zero_stored_close_is_guarded_not_inf_or_nan():
    dates = pd.bdate_range("2026-06-01", periods=4)
    # one bar has a corrupt stored close of 0.0; the other three agree (no shift)
    stored = _overlap(dates, [0.0, 102.0, 101.0, 103.0])
    fresh = _overlap(dates, [999.0, 102.0, 101.0, 103.0])
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "none"
    if r["ratio"] is not None:
        assert not math.isnan(r["ratio"]) and not math.isinf(r["ratio"])


def test_nan_stored_close_is_guarded_and_real_split_still_detected():
    dates = pd.bdate_range("2026-06-01", periods=5)
    # one stored close is NaN (missing bar); the remaining four bars carry a
    # clean uniform 10:1 split signature and must still be caught.
    stored = _overlap(dates, [float("nan"), 100.0, 102.0, 101.0, 103.0])
    fresh = _overlap(dates, [50.0, 10.0, 10.2, 10.1, 10.3])
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "adjustment"
    assert abs(r["ratio"] - 0.1) < 1e-6
    assert not math.isnan(r["ratio"]) and not math.isinf(r["ratio"])


def test_all_invalid_stored_closes_returns_none_not_crash():
    dates = pd.bdate_range("2026-06-01", periods=3)
    stored = _overlap(dates, [0.0, float("nan"), 0.0])
    fresh = _overlap(dates, [5.0, 5.0, 5.0])
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "none" and r["ratio"] is None


def test_adj_basis_id_stable_on_identical_inputs():
    bars = pd.DataFrame({"split_factor": [1.0, 1.0], "dividend": [0.0, 0.0],
                          "date": pd.bdate_range("2026-06-01", periods=2).date})
    assert ca.adj_basis_id(bars) == ca.adj_basis_id(bars.copy())


def test_adj_basis_id_changes_with_new_ex_dividend_date():
    dates = pd.bdate_range("2026-06-01", periods=3).date
    b1 = pd.DataFrame({"split_factor": [1.0, 1.0, 1.0], "dividend": [0.0, 0.5, 0.0], "date": dates})
    b2 = pd.DataFrame({"split_factor": [1.0, 1.0, 1.0], "dividend": [0.0, 0.0, 0.5], "date": dates})
    assert ca.adj_basis_id(b1) != ca.adj_basis_id(b2)


def test_adj_basis_id_does_not_crash_on_missing_columns():
    bars = pd.DataFrame({"date": pd.bdate_range("2026-06-01", periods=2).date})
    # no split_factor / dividend columns at all -- should not raise
    result = ca.adj_basis_id(bars)
    assert isinstance(result, str) and len(result) > 0


# --- Phase 3.3 review fixes --------------------------------------------

def test_single_overlap_bar_is_not_adjustment():
    # Exactly one overlapping date: spread == 1.0 trivially, so a naive
    # "uniform" check would call this a clean adjustment off one bar. One
    # bar cannot distinguish a real uniform split from a single bad tick.
    dates = pd.bdate_range("2026-06-01", periods=1)
    stored = _overlap(dates, [100.0])
    fresh = _overlap(dates, [1000.0])  # 10x shift, only one overlap bar
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "error"
    assert r["ratio"] is None


def test_nan_guarding_down_to_single_bar_is_not_adjustment():
    # 5-bar overlap window; NaN-guarding drops four of the five stored
    # closes, leaving exactly ONE valid bar sitting on a 10x shift. This
    # must not be classified as an adjustment even though it would have
    # been correctly detected as one with more surviving bars.
    dates = pd.bdate_range("2026-06-01", periods=5)
    stored = _overlap(
        dates, [float("nan"), float("nan"), float("nan"), float("nan"), 100.0]
    )
    fresh = _overlap(dates, [50.0, 60.0, 70.0, 80.0, 1000.0])
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] != "adjustment"


def test_date_dtype_mismatch_still_detects_split():
    # stored side: datetime64 dates (as persisted in the bar store).
    # fresh side: the SAME calendar dates as python `date` objects (a
    # common yfinance/CSV round-trip type) -- an exact-dtype merge would
    # silently yield zero overlap rows and let this real split through
    # undetected as "none".
    dates = pd.bdate_range("2026-06-01", periods=4)
    stored = pd.DataFrame({"date": dates, "close": [100.0, 102.0, 101.0, 103.0]})
    fresh = pd.DataFrame({"date": dates.date, "close": [10.0, 10.2, 10.1, 10.3]})  # uniform /10
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "adjustment"
    assert abs(r["ratio"] - 0.1) < 1e-6


# --- Phase 3.3 re-review: NaT phantom-join hardening --------------------

def test_unparseable_dates_do_not_phantom_join():
    # One real overlapping bar (a genuine 10x uniform shift) plus, on each
    # side, a row whose date is a garbage string that fails to parse.
    # `pd.to_datetime(..., errors="coerce")` maps both distinct garbage
    # strings to NaT -- pre-fix, pandas' inner merge treats NaT == NaT and
    # joins the two garbage rows into a PHANTOM second overlap bar (here
    # engineered to also land on ratio 0.1), which would wrongly promote
    # what should be a single-bar-guarded "error" into a 2-bar-confirmed
    # "adjustment". Post-fix, the unparseable rows are dropped before the
    # merge, so exactly one real bar survives and the single-bar guard
    # must fire.
    good_date = pd.bdate_range("2026-06-01", periods=1)[0]
    stored = pd.DataFrame({
        "date": [good_date, "not-a-real-date"],
        "close": [100.0, 50.0],
    })
    fresh = pd.DataFrame({
        "date": [good_date, "also-garbage-but-different"],
        "close": [10.0, 5.0],  # same 0.1 ratio the phantom pairing would produce
    })
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "error"
    assert r["ratio"] is None


def test_iso_string_dates_detect_split():
    # stored side: datetime64 dates (as persisted in the bar store).
    # fresh side: the SAME calendar dates as ISO strings ("2026-06-01",
    # ...) -- a distinct real-world shape from the python `date`-object
    # case above (e.g. a JSON/CSV round-trip). Closes the test gap the
    # Phase 3.3 re-review noted: the code already handles this via
    # pd.to_datetime, this just guards it explicitly.
    dates = pd.bdate_range("2026-06-01", periods=4)
    iso_strings = [d.strftime("%Y-%m-%d") for d in dates]
    stored = pd.DataFrame({"date": dates, "close": [100.0, 102.0, 101.0, 103.0]})
    fresh = pd.DataFrame({"date": iso_strings, "close": [10.0, 10.2, 10.1, 10.3]})  # uniform /10
    r = ca.detect_adjustment(stored, fresh)
    assert r["kind"] == "adjustment"
    assert abs(r["ratio"] - 0.1) < 1e-6
