#!/usr/bin/env python3
"""
Every "this price looks wrong" rule, named for what it protects.

The bands below are deliberately different widths. Each was set by a separate
incident on a separate path, and review phase 9 gathered them without unifying
the numbers, so every caller keeps the threshold it had:

    Rule                    Band          Compares                  Protects
    DAILY_BAD_TICK_BAND     0.5 - 2x      Yahoo close / own prior   the price cache (marks, stops)
    FILL_MOVE_BAND          0.7 - 1.3x    fill price / prior close  a simulated fill
    MARK_CROSS_SOURCE_BAND  0.85 - 1.15x  Public.com / Yahoo        a position mark
    FILL_CROSS_SOURCE_TOLERANCE  +/-2%    |Public - Yahoo| / Yahoo  which source a fill uses

The comparison forms are part of the rule. A NaN ratio fails every comparison,
so ``outside`` reads it as in band while ``contains`` reads it as out of band,
and ``abs(a - b) / b`` is not float-identical to a ratio band at its edge. Each
caller keeps the form it had, which is why the band has both methods and the
2% rule stays a tolerance. Changing any of this changes which prices trade.

Pure functions only: no I/O and no imports from the rest of MCR, so the fetch
layer, the state loader and execution can all use it without an import cycle.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class PriceBand:
    """A range for ``price / reference``, inclusive at both ends."""

    low: float
    high: float

    def contains(self, ratio: float) -> bool:
        """True when ``ratio`` is inside the band. NaN is not inside."""
        return self.low <= ratio <= self.high

    def outside(self, ratio: float) -> bool:
        """True when ``ratio`` is past either edge. NaN is not past an edge."""
        return ratio > self.high or ratio < self.low

    def below(self, ratio: float) -> bool:
        """True when ``ratio`` is under the low edge."""
        return ratio < self.low


# A Yahoo daily close more than double or under half its own prior close is the
# signature of an unadjusted split or a bad tick, far wider than a real day.
# Dropping it makes the ticker a fetch failure, so the caller keeps its last
# known price instead of recording a phantom stop.
DAILY_BAD_TICK_BAND = PriceBand(0.5, 2.0)

# The fill price against the prior close, for buys and sells from any source. A
# mis-fetched price corrupts proceeds and cash, so this is tighter than the
# daily filter. (2026-07-05 audit H4 extended it from buys to sells.)
FILL_MOVE_BAND = PriceBand(0.70, 1.30)

# Public.com against Yahoo for marking a held position. Outside this Yahoo wins:
# Public.com served weeks-old quotes on 2026-07-05 and corrupted 27 positions.
MARK_CROSS_SOURCE_BAND = PriceBand(0.85, 1.15)

# Public.com against Yahoo for a fill or a decision price. A fill books real
# ledger cash, so the sources must agree closely before Public.com is used.
FILL_CROSS_SOURCE_TOLERANCE = 0.02

# Crash-day protective sells (review phase 6, per-desk switch
# ``execution.protective_sells_on_crash_days``, off by default). The bad-data
# filters above throw out any move to half the prior close or less. With the
# switch on, a fall that deep is accepted for a held position only when it
# passes ``crash_move_is_plausible`` AND a second, independent source quotes
# the same price (``crash_quote_confirmed``). Broken quotes rarely survive
# both: a bad Yahoo tick or a stale Public.com quote disagree with each other,
# and an unadjusted forward split lands on an exact split ratio. Up-moves and
# buys keep the old filters.
CRASH_FLOOR_RATIO = 0.05          # a fall of more than 95% is treated as broken
CRASH_CONFIRM_TOLERANCE = 0.05    # the two sources must agree within 5%
_SPLIT_RATIOS = (1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10)
_SPLIT_RATIO_TOLERANCE = 0.015    # within 1.5% of 1/N reads as an unadjusted split

# Below this, a "benchmark level" is a stock price that leaked into the column:
# every tracked index (^GSPC ~7400, ^RUT ~2900) is above it, and every corrupt
# value found in 2026-07 was far below.
MIN_PLAUSIBLE_INDEX_LEVEL = 1000.0

# Widest one-session move an index can plausibly make. Black Monday 1987 was
# -20.5%; anything past this is bad data, not a market event.
MAX_PLAUSIBLE_INDEX_DAILY_MOVE = 0.25


def daily_close_is_bad_tick(ratio: float) -> bool:
    """True when ``close / prior close`` from Yahoo is too far to be a real day."""
    return DAILY_BAD_TICK_BAND.outside(ratio)


def fill_move_out_of_band(ratio: float) -> bool:
    """True when ``fill price / prior close`` means the fill must not happen."""
    return FILL_MOVE_BAND.outside(ratio)


def fill_move_below_band(ratio: float) -> bool:
    """True when ``fill price / prior close`` is a fall past the fill band's floor."""
    return FILL_MOVE_BAND.below(ratio)


def mark_sources_agree(ratio: float) -> bool:
    """True when ``Public.com / Yahoo`` is close enough to mark with Public.com."""
    return MARK_CROSS_SOURCE_BAND.contains(ratio)


def fill_source_disagreement(public: float, yahoo: float) -> float:
    """Fraction of the Yahoo price by which Public.com differs. Yahoo must be > 0."""
    return abs(public - yahoo) / yahoo


def fill_sources_agree(public: float, yahoo: float) -> bool:
    """True when Public.com is close enough to Yahoo to price a fill or decision."""
    return fill_source_disagreement(public, yahoo) <= FILL_CROSS_SOURCE_TOLERANCE


def crash_move_is_plausible(ratio: float) -> bool:
    """True when ``price / prior close`` can be a real fall, not a broken quote."""
    if not (isinstance(ratio, (int, float)) and math.isfinite(ratio)):
        return False
    if not CRASH_FLOOR_RATIO <= ratio < 1.0:
        return False
    return not any(abs(ratio - split) <= split * _SPLIT_RATIO_TOLERANCE
                   for split in _SPLIT_RATIOS)


def crash_quote_confirmed(price: float, second_source: float | None) -> bool:
    """True when an independent quote agrees with ``price`` within tolerance."""
    if not price or price <= 0 or not second_source or second_source <= 0:
        return False
    return abs(second_source - price) / price <= CRASH_CONFIRM_TOLERANCE
