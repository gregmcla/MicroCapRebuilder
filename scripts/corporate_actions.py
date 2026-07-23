#!/usr/bin/env python3
"""Corporate-action detection for the local bar store.

Pure functions over DataFrames -- no I/O, no network, no store access. That
is deliberate: the nightly ingest (Task 4) owns deciding what to DO (heal vs
quarantine); this module only classifies what the overlap between yesterday's
stored bars and today's freshly-fetched bars is telling us.

Why this matters: yfinance's `Close` is *always* retroactively split- and
dividend-adjusted. A persistent bar store that simply appends new rows to old
ones will carry a discontinuity of exactly the split ratio at the seam where
a corporate action occurred. Left undetected, `stock_scorer._calculate_momentum`
would read a 1:10 reverse split as +900% momentum and rank that name #1 on a
live-money desk that trades microcaps -- exactly where reverse splits are
common (Nasdaq's $1 continued-listing bid rule).

Detection is free: the nightly ingest already re-fetches a small window of
dates that overlap the store's most recent bars (to catch late corrections).
This module compares stored vs. freshly-fetched closes over that overlap and
classifies the result:

  - "adjustment": a UNIFORM multiplicative shift across every overlap bar.
    Real corporate action (split and/or the vendor silently re-basing
    dividends). The ingest should HEAL: re-base stored history by the ratio.
  - "error": a shift confined to one (or a few) overlap bar(s) while the
    rest agree. A bad tick / vendor glitch, not a real adjustment. The
    ingest should QUARANTINE that fetch, never rescale stored history for it.
  - "none": no material shift. Nothing to do.

Getting "adjustment" vs "error" wrong is asymmetrically dangerous. Calling a
real split an "error" just delays the fix (quarantine today, most likely
resolved automatically once the overlap window is fully adjusted). Calling a
data glitch an "adjustment" would rescale the ENTIRE stored history by a
bogus ratio -- silent, permanent corruption of the factor-scoring inputs for
every date before the glitch. Every ambiguous branch below is written to
prefer "error"/"none" over "adjustment".
"""

import hashlib

import pandas as pd

# max(r)/min(r) below this => overlap bars agree closely enough to call it
# "one ratio" (a real, uniform adjustment) rather than a lone bad bar.
UNIFORM_SPREAD_THRESHOLD = 1.001

# |median(r) - 1| above this => the uniform ratio found is not just
# float/rounding noise -- it is a real corporate-action-sized shift.
ADJUSTMENT_MATERIALITY_THRESHOLD = 0.005

# When overlap bars do NOT agree, this gates whether the disagreement is
# worth flagging as "error" at all. Without this gate, a single 1-cent
# rounding difference on a sub-$1 microcap close can push max(r)/min(r)
# just over UNIFORM_SPREAD_THRESHOLD with no real anomaly present. We only
# call it "error" if some bar's ratio is materially (>0.5%) off from 1.
ERROR_MATERIALITY_THRESHOLD = 0.005


def _finite_nonzero_mask(numeric: pd.Series) -> pd.Series:
    """True where `numeric` is a real, finite, non-zero number.

    Avoids importing numpy: NaN != NaN is a stdlib-safe NaN check, and
    comparing abs() to a literal `inf` catches +/-infinity without needing
    `math.isinf` in a vectorized context.
    """
    return (numeric == numeric) & (numeric.abs() != float("inf")) & (numeric != 0)


def _finite_mask(numeric: pd.Series) -> pd.Series:
    """True where `numeric` is a real, finite number (zero allowed)."""
    return (numeric == numeric) & (numeric.abs() != float("inf"))


def _overlap_ratios(stored: pd.DataFrame, fresh: pd.DataFrame) -> list:
    """Join `stored` and `fresh` on `date`, return fresh.close/stored.close
    for every overlapping bar where both closes are usable numbers.

    Guards: a stored close of 0/NaN/inf, or a NaN/inf fresh close, would
    produce an inf/NaN ratio that could misfire the thresholds in
    `detect_adjustment` -- those bars are silently dropped from the ratio
    list rather than propagated. This is expected data-quality guarding
    (individual missing/corrupt bars in a market data feed are routine),
    not exception suppression.
    """
    if stored is None or fresh is None or len(stored) == 0 or len(fresh) == 0:
        return []
    if "date" not in stored.columns or "date" not in fresh.columns:
        return []
    if "close" not in stored.columns or "close" not in fresh.columns:
        return []

    merged = pd.merge(
        stored[["date", "close"]],
        fresh[["date", "close"]],
        on="date",
        how="inner",
        suffixes=("_stored", "_fresh"),
    )
    if merged.empty:
        return []

    stored_close = pd.to_numeric(merged["close_stored"], errors="coerce")
    fresh_close = pd.to_numeric(merged["close_fresh"], errors="coerce")

    valid = _finite_nonzero_mask(stored_close) & _finite_mask(fresh_close)
    if not valid.any():
        return []

    return (fresh_close[valid] / stored_close[valid]).tolist()


def detect_adjustment(stored: pd.DataFrame, fresh: pd.DataFrame) -> dict:
    """Classify the overlap between `stored` and `fresh` bars (same tickers,
    dates in the `date` column, closes in `close`).

    Returns {"kind": "adjustment"|"error"|"none", "ratio": float|None, "detail": str}.
    `ratio` is only populated for "adjustment" (the median overlap ratio,
    i.e. the split/adjustment factor to re-base stored history by).
    """
    ratios = _overlap_ratios(stored, fresh)
    if not ratios:
        return {"kind": "none", "ratio": None, "detail": "no valid overlapping bars to compare"}

    r = pd.Series(ratios, dtype="float64")
    lo, hi = r.min(), r.max()

    if lo <= 0:
        # A non-positive ratio can only happen if a "valid" fresh close was
        # <= 0 (stored side is already guarded > 0 above). That is not a
        # coherent multiplicative shift -- quarantine rather than divide.
        return {
            "kind": "error",
            "ratio": None,
            "detail": f"non-positive ratio in overlap (min={lo}); cannot be a clean adjustment",
        }

    spread = hi / lo
    median_r = float(r.median())
    uniform = spread < UNIFORM_SPREAD_THRESHOLD

    if uniform:
        if abs(median_r - 1.0) > ADJUSTMENT_MATERIALITY_THRESHOLD:
            return {
                "kind": "adjustment",
                "ratio": median_r,
                "detail": f"uniform ratio {median_r:.6f} across {len(ratios)} overlap bar(s)",
            }
        return {
            "kind": "none",
            "ratio": None,
            "detail": f"uniform but immaterial ratio {median_r:.6f} (< {ADJUSTMENT_MATERIALITY_THRESHOLD} threshold)",
        }

    # Not uniform: overlap bars disagree with each other. Only worth
    # flagging as an error if some bar's ratio is materially off from 1 --
    # otherwise this is rounding noise that happened to cross the spread
    # threshold without any real anomaly present.
    max_dev = float((r - 1.0).abs().max())
    if max_dev > ERROR_MATERIALITY_THRESHOLD:
        return {
            "kind": "error",
            "ratio": None,
            "detail": (
                f"non-uniform overlap ratios (spread={spread:.4f}, max_dev={max_dev:.4f}); "
                "likely a single-bar data error, not a real adjustment"
            ),
        }
    return {
        "kind": "none",
        "ratio": None,
        "detail": f"non-uniform but immaterial (spread={spread:.4f}, max_dev={max_dev:.4f})",
    }


def adj_basis_id(ticker_bars: pd.DataFrame) -> str:
    """Fingerprint of a ticker's adjustment basis: a hash of
    (cumulative split_factor product, latest ex-dividend date).

    Lets a run prove a ticker's basis has not silently drifted between two
    points in time -- if either the cumulative split product or the latest
    ex-dividend date changes, the id changes.
    """
    if ticker_bars is None or len(ticker_bars) == 0:
        product = 1.0
        latest_ex_div = None
    else:
        if "split_factor" in ticker_bars.columns:
            factors = pd.to_numeric(ticker_bars["split_factor"], errors="coerce").fillna(1.0)
            product = float(factors.prod()) if len(factors) else 1.0
        else:
            product = 1.0

        latest_ex_div = None
        if "dividend" in ticker_bars.columns and "date" in ticker_bars.columns:
            dividends = pd.to_numeric(ticker_bars["dividend"], errors="coerce").fillna(0.0)
            ex_div_dates = ticker_bars.loc[dividends > 0, "date"]
            if not ex_div_dates.empty:
                latest_ex_div = str(max(ex_div_dates))

    basis = (round(product, 6), latest_ex_div)
    return hashlib.sha256(repr(basis).encode("utf-8")).hexdigest()
