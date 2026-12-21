"""The 'multiple positions near stop' warning uses the same stop and the same
denominator as the Book: the operative stop (effective_stop, else stop_loss),
as a percent of the current price."""
import pandas as pd

from early_warning import EarlyWarningSystem


def _system():
    return EarlyWarningSystem.__new__(EarlyWarningSystem)


def _row(ticker, price, stop_loss, effective_stop=None):
    return {"ticker": ticker, "current_price": price, "stop_loss": stop_loss, "effective_stop": effective_stop}


def test_near_stop_warning_counts_positions_near_their_operative_stop():
    # Fixed stops are far (10%), but the trailing/volatility stop sits within 3%.
    book = pd.DataFrame([
        _row("AAA", 100.0, 90.0, 98.0),
        _row("BBB", 100.0, 90.0, 97.5),
        _row("CCC", 100.0, 90.0, 97.0),
        _row("DDD", 100.0, 90.0, 80.0),
    ])
    warnings = _system()._check_positions_near_stop(book)
    assert [w.metric_value for w in warnings] == [3]


def test_near_stop_warning_falls_back_to_fixed_stop_and_ignores_unarmed_rows():
    book = pd.DataFrame([
        _row("AAA", 100.0, 98.0),
        _row("BBB", 100.0, 97.5),
        _row("CCC", 100.0, 97.0),
        _row("DDD", 100.0, 0.0),
    ])
    warnings = _system()._check_positions_near_stop(book)
    assert [w.metric_value for w in warnings] == [3]
