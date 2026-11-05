#!/usr/bin/env python3
"""The one source for Today and after-hours figures."""

from datetime import date

import pandas as pd
import pytest

from price_layer import session_change
from session_figures import combine_session_figures, session_figures


def frame(reg, ext):
    return pd.DataFrame({"regular_session_change": reg, "extended_hours_change": ext})


def test_splits_regular_from_extended():
    f = session_figures(frame([60, 40], [30, 20]), 10150.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pnl"] == 100.0 and f["extended_pnl"] == 50.0
    assert f["regular_pct"] == pytest.approx(1.0)      # 100 / (10150 - 100 - 50)
    assert f["extended_pct"] == pytest.approx(0.495, abs=.001)  # 50 / (10150 - 50)
    assert f["extended_kind"] == "after_hours" and f["is_today"] is True
    assert f["session_date"] == "2026-11-04"


def test_regular_hours_has_no_extended_line():
    f = session_figures(frame([10], [5]), 1000.0, session_status="regular_hours",
                        last_session_date="2026-11-03", today=date(2026, 11, 4))
    assert f["extended_kind"] is None and f["extended_pnl"] == 0.0 and f["extended_pct"] == 0.0
    assert f["is_today"] is True and f["session_date"] == "2026-11-04"


def test_pre_market_kind_and_last_session_label():
    f = session_figures(frame([10], [5]), 1000.0, session_status="pre_market",
                        last_session_date="2026-11-04", today=date(2026, 11, 5))
    assert f["extended_kind"] == "pre_market" and f["is_today"] is False
    assert f["session_date"] == "2026-11-04"


def test_pre_market_never_calls_a_snapshot_from_this_morning_today():
    f = session_figures(frame([10], [5]), 1000.0, session_status="pre_market",
                        last_session_date="2026-11-05", today=date(2026, 11, 5))
    assert f["is_today"] is False and f["session_date"] == "2026-11-04"


def test_overnight_keeps_after_hours_figure():
    f = session_figures(frame([10], [5]), 1000.0, session_status="closed",
                        last_session_date="2026-11-04", today=date(2026, 11, 5))
    assert f["extended_pnl"] == 5.0 and f["extended_kind"] == "after_hours"
    assert f["is_today"] is False


def test_closed_with_no_extended_move_has_no_extended_line():
    f = session_figures(frame([10], [0]), 1000.0, session_status="closed",
                        last_session_date="2026-11-04", today=date(2026, 11, 5))
    assert f["extended_kind"] is None


def test_weekend_is_not_today():
    f = session_figures(frame([10], [0]), 1000.0, session_status="closed",
                        last_session_date="2026-11-06", today=date(2026, 11, 7))
    assert f["is_today"] is False and f["session_date"] == "2026-11-06"


def test_no_snapshots_on_a_weekend_falls_back_to_friday():
    f = session_figures(frame([], []), 1000.0, session_status="closed",
                        last_session_date=None, today=date(2026, 11, 8))
    assert f["session_date"] == "2026-11-06"


def test_missing_columns_return_zeroes():
    f = session_figures(pd.DataFrame({"ticker": ["A"]}), 1000.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pnl"] == 0.0 and f["regular_pct"] == 0.0
    assert f["extended_pnl"] == 0.0 and f["extended_pct"] == 0.0


def test_missing_values_count_as_zero():
    f = session_figures(frame([10, None], [None, 5]), 1000.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pnl"] == 10.0 and f["extended_pnl"] == 5.0


def test_position_sold_today_is_not_counted():
    # Review Focus 1: a name sold today is gone from positions, so its move is
    # not in the sum. This pins today's behaviour; Greg decides if it changes.
    before = frame([60, 40], [0, 0])
    after_selling_one = before.iloc[[0]]
    f = session_figures(after_selling_one, 1000.0, session_status="regular_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pnl"] == 60.0


def test_zero_or_negative_base_gives_zero_percent():
    f = session_figures(frame([100], [0]), 100.0, session_status="regular_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pct"] == 0.0


def test_combine_recomputes_percent_on_summed_base():
    today = date(2026, 11, 4)
    a = session_figures(frame([100], [50]), 10150.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=today)
    b = session_figures(frame([-20], [10]), 1990.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=today)
    c = combine_session_figures([(a, 10150.0), (b, 1990.0)])
    assert c["regular_pnl"] == 80.0 and c["extended_pnl"] == 60.0
    assert c["regular_pct"] == pytest.approx(80 / (12140 - 80 - 60) * 100, abs=.001)
    assert c["extended_pct"] == pytest.approx(60 / (12140 - 60) * 100, abs=.001)
    assert c["extended_kind"] == "after_hours" and c["is_today"] is True


def test_combine_of_nothing_is_empty_zeroes():
    c = combine_session_figures([])
    assert c["regular_pnl"] == 0.0 and c["extended_kind"] is None and c["session_date"] is None


def test_session_change_before_the_open():
    # Review Focus 2: what these columns mean before the open.
    assert session_change(11, 9, 10, 1)[0] == 1 and session_change(11, 9, 10, 1)[2] == 1
