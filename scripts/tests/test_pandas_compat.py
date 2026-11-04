"""Pins the table rules in pandas_compat on pandas 2 and pandas 3 alike.

The expected values were recorded on pandas 2.3.1, the version the books have
always been written with. Every test must pass unchanged on both versions.
"""
import numpy as np
import pandas as pd
import pytest

from pandas_compat import as_text, concat_rows, set_cell

pytestmark = pytest.mark.filterwarnings("error::FutureWarning")

EMPTY = pd.DataFrame(columns=["a"])


def _frame(*values):
    return pd.DataFrame({"a": list(values)})


def _csv_cells(frame):
    return frame.to_csv(index=False).splitlines()[1:]


@pytest.mark.parametrize("first, second, kind, cells", [
    # The rows pandas 2 warned about: a blank column beside floats stays float.
    (_frame(1.5), _frame(None), "f", ["1.5", '""']),
    (_frame(None), _frame(1.5), "f", ['""', "1.5"]),
    (EMPTY, _frame(3.5), "f", ["3.5"]),
    (_frame(3.5), EMPTY, "f", ["3.5"]),
    # Everything else already agreed across versions and must stay as it is.
    (_frame(1), _frame(None), "O", ["1", '""']),
    (_frame(None), _frame(1), "O", ['""', "1"]),
    (EMPTY, _frame(3), "O", ["3"]),
    (_frame(1), _frame(np.nan), "f", ["1.0", '""']),
    (_frame(np.nan), _frame(1), "f", ['""', "1.0"]),
    (_frame(1.5), _frame(np.nan), "f", ["1.5", '""']),
    (_frame("x"), _frame(None), "O", ["x", '""']),
    (_frame("x"), _frame(np.nan), "O", ["x", '""']),
    (_frame(np.nan), _frame("x"), "O", ['""', "x"]),
    (EMPTY, _frame("x"), "O", ["x"]),
    (_frame("x"), _frame(1.5), "O", ["x", "1.5"]),
    (_frame(1.5), _frame(""), "O", ["1.5", '""']),
    (_frame(np.nan), _frame(None), "O", ['""', '""']),
])
def test_concat_rows_keeps_each_column_type_and_csv_text(first, second, kind, cells):
    combined = concat_rows([first, second])
    assert combined["a"].dtype.kind == kind
    assert _csv_cells(combined) == cells


def test_concat_rows_keeps_column_order_and_fills_a_missing_column():
    combined = concat_rows([
        pd.DataFrame({"x": [1.5], "blank": [None], "y": ["t"]}),
        pd.DataFrame({"x": [2.5], "blank": [4.5], "z": [7]}),
    ])
    assert list(combined.columns) == ["x", "blank", "y", "z"]
    assert combined.to_csv(index=False).splitlines() == [
        "x,blank,y,z", "1.5,,t,", "2.5,4.5,,7.0",
    ]


def test_concat_rows_does_not_change_the_frames_it_was_given():
    disk = _frame(None)
    concat_rows([disk, _frame(1.5)])
    assert disk["a"].dtype == object


def test_set_cell_fractional_value_widens_a_whole_number_column():
    frame = pd.DataFrame({"current_price": [15, 20]})
    set_cell(frame, 0, "current_price", 15.25)
    assert frame["current_price"].tolist() == [15.25, 20.0]
    assert _csv_cells(frame) == ["15.25", "20.0"]


def test_set_cell_whole_value_leaves_a_whole_number_column_alone():
    frame = pd.DataFrame({"shares": [15, 20]})
    set_cell(frame, 0, "shares", 10.0)
    assert frame["shares"].dtype.kind == "i"
    assert _csv_cells(frame) == ["10", "20"]


@pytest.mark.parametrize("value, kind", [(12, "i"), (12.5, "f"), (np.float64(12.5), "f"), (np.nan, "f")])
def test_set_cell_number_into_float_or_int_column_stays_numeric(value, kind):
    frame = pd.DataFrame({"a": [1, 2]} if kind == "i" else {"a": [1.5, 2.5]})
    set_cell(frame, 0, "a", value)
    assert frame["a"].dtype.kind == kind


def test_set_cell_nan_into_int_column_makes_it_float():
    frame = pd.DataFrame({"a": [1, 2]})
    set_cell(frame, 0, "a", np.nan)
    assert frame["a"].dtype.kind == "f"
    assert _csv_cells(frame) == ['""', "2.0"]


def test_set_cell_text_into_an_all_blank_column():
    # A blank CSV column reads as all-NaN floats, however text-like it is.
    frame = pd.DataFrame({"effective_stop_type": [np.nan, np.nan]})
    set_cell(frame, 1, "effective_stop_type", "trailing")
    assert _csv_cells(frame) == ['""', "trailing"]


@pytest.mark.parametrize("column", [[1, 2], [1.5, 2.5]])
def test_set_cell_text_into_a_number_column(column):
    frame = pd.DataFrame({"a": column})
    set_cell(frame, 0, "a", "x")
    assert frame["a"].tolist() == ["x", column[1]]


def test_set_cell_number_into_a_text_column():
    frame = pd.DataFrame({"heat": ["", ""]})
    set_cell(frame, 0, "heat", 1500.0)
    assert _csv_cells(frame) == ["1500.0", '""']


def test_set_cell_text_and_missing_into_a_text_column_stay_text():
    frame = pd.DataFrame({"sector": ["Energy", "Tech"]})
    set_cell(frame, 0, "sector", "Utilities")
    set_cell(frame, 1, "sector", None)
    assert frame["sector"].iloc[0] == "Utilities"
    assert pd.isna(frame["sector"].iloc[1])
    assert _csv_cells(frame) == ["Utilities", '""']


def test_set_cell_into_a_bool_column():
    frame = pd.DataFrame({"a": [True, False]})
    set_cell(frame, 0, "a", False)
    assert frame["a"].dtype.kind == "b"
    set_cell(frame, 0, "a", "x")
    assert frame["a"].tolist() == ["x", False]


def test_set_cell_creates_a_new_column():
    frame = pd.DataFrame({"a": [1]})
    set_cell(frame, 0, "b", 2.5)
    set_cell(frame, 0, "c", "x")
    assert frame["b"].tolist() == [2.5]
    assert frame["c"].tolist() == ["x"]


def test_as_text_writes_a_missing_cell_as_nan():
    assert as_text(pd.Series(["x", np.nan])).tolist() == ["x", "nan"]
    assert as_text(pd.Series([1.5, np.nan])).tolist() == ["1.5", "nan"]
    assert as_text(pd.Series([np.nan, np.nan])).tolist() == ["nan", "nan"]
