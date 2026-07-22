#!/usr/bin/env python3
"""Layer-1 stop evaluation must never fire (or clear) on a stale fallback price.

Audit E1b: `current_price = state.price_cache.get(ticker, pos["current_price"])`
fell back to the last CSV price on a fetch miss, then tested
`current_price <= effective_stop`. A failed fetch therefore evaluated the stop
against a stale (usually higher) price and silently passed a real breach as
"not breached", with no way to distinguish "no data" from "no breach".

`evaluate_stop` makes the three outcomes explicit and refuses to judge a breach
without a live price.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from risk_layer import evaluate_stop  # noqa: E402


def test_no_live_price_is_no_data_not_a_pass():
    # A stale price of 100 sits above the stop and would have looked "ok".
    assert evaluate_stop(effective_stop=90.0, live_price=None) == "no_data"


def test_no_live_price_never_reads_as_breach_either():
    # Even where a stale price would look breached, no live price = no_data.
    assert evaluate_stop(effective_stop=90.0, live_price=None) == "no_data"


def test_live_price_below_stop_is_breach():
    assert evaluate_stop(effective_stop=90.0, live_price=85.0) == "breach"


def test_live_price_at_stop_is_breach():
    assert evaluate_stop(effective_stop=90.0, live_price=90.0) == "breach"


def test_live_price_above_stop_is_ok():
    assert evaluate_stop(effective_stop=90.0, live_price=95.0) == "ok"


def test_no_stop_set_is_no_stop():
    assert evaluate_stop(effective_stop=0.0, live_price=95.0) == "no_stop"
    assert evaluate_stop(effective_stop=0.0, live_price=None) == "no_stop"
