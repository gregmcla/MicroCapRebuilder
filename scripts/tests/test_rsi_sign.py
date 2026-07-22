#!/usr/bin/env python3
"""RSI must not be sign-inverted for a series with no down day (audit 1.17/S3).

`rs = avg_gain / avg_loss.replace(0, np.inf)` sent rs→0 when avg_loss==0, giving
RSI = 100 - 100/(1+0) = 0 (maximally OVERSOLD) for a pure uptrend or a flat/
halted print — which then scored as a screaming buy. No losses = RSI 100.
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stock_scorer import StockScorer  # noqa: E402


def _rsi(closes, period=14):
    s = StockScorer()
    df = pd.DataFrame({"Close": closes})
    return s._calculate_rsi(df, period=period).iloc[-1]


def test_pure_uptrend_is_overbought_not_oversold():
    closes = [100 * (1.01 ** i) for i in range(40)]  # monotonic +1%/day, no down day
    rsi = _rsi(closes)
    assert rsi > 90, f"a no-down-day uptrend must read overbought (~100), got {rsi:.1f}"


def test_flat_series_is_neutral_not_zero():
    closes = [100.0] * 40  # perfectly flat: no gain, no loss
    rsi = _rsi(closes)
    assert 40 <= rsi <= 60, f"a flat series should be ~neutral, got {rsi:.1f}"


def test_downtrend_is_oversold():
    closes = [100 * (0.99 ** i) for i in range(40)]  # monotonic down
    rsi = _rsi(closes)
    assert rsi < 10, f"a no-up-day downtrend must read oversold (~0), got {rsi:.1f}"


def test_mixed_series_is_mid_range():
    closes = [100, 101, 100, 102, 101, 103, 102, 104, 103, 105, 104, 106, 105, 107, 106]
    rsi = _rsi(closes)
    assert 40 < rsi < 90, f"a mixed uptrend should be mid-high, got {rsi:.1f}"
