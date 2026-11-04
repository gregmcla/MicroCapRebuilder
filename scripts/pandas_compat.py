#!/usr/bin/env python3
"""The few table operations whose result changed between pandas 2 and pandas 3.

MCR's books are CSV files, and what lands in them depends on the type pandas
gives each column. pandas 3 changed three of those rules. Each function here
pins today's result so the books read and write the same on both versions:

    concat_rows  pandas 2 ignored a blank column when typing a combined column;
                 pandas 3 counts it, which turns a number column into text-typed.
    set_cell     pandas 2 widened a column when a value did not fit its type;
                 pandas 3 raises, which would stop a price update or a trade.
    as_text      pandas 2 turned a missing cell into the text "nan" on astype(str);
                 pandas 3 keeps it missing, so comparisons against text change.

Pure functions only: imports nothing from the rest of MCR.
"""
from pandas.api.types import (
    is_bool,
    is_bool_dtype,
    is_float,
    is_float_dtype,
    is_integer,
    is_integer_dtype,
    is_number,
    is_scalar,
    is_string_dtype,
)
import pandas as pd


def _is_blank(column: pd.Series) -> bool:
    return column.empty or bool(column.isna().all())


def concat_rows(frames: list) -> pd.DataFrame:
    """``pd.concat(frames, ignore_index=True)`` with pandas 2's column types.

    The only case the versions disagree on: a column of floats stacked with an
    empty or all-None column stays float on pandas 2 and becomes ``object`` on
    pandas 3. So that blank column becomes float first. Everything else, an int
    or text column beside a blank one included, already matches.
    """
    frames = list(frames)
    for column in dict.fromkeys(name for frame in frames for name in frame.columns):
        values = [frame[column] for frame in frames if column in frame.columns]
        filled = [series for series in values if not _is_blank(series)]
        if not filled or not all(is_float_dtype(series) for series in filled):
            continue
        for position, frame in enumerate(frames):
            if column in frame.columns and not is_float_dtype(frame[column]) and _is_blank(frame[column]):
                frames[position] = frame.assign(**{column: frame[column].astype("float64")})
    return pd.concat(frames, ignore_index=True)


def _wider_type(column: pd.Series, value) -> str | None:
    """The type ``column`` must become to hold ``value``, or None if it fits."""
    dtype = column.dtype
    if is_scalar(value) and pd.isna(value):
        return "object" if is_bool_dtype(dtype) else None
    if is_bool_dtype(dtype):
        return None if is_bool(value) else "object"
    if is_integer_dtype(dtype):
        if is_integer(value) or (is_float(value) and float(value).is_integer()):
            return None
        return "float64" if is_float(value) else "object"
    if is_float_dtype(dtype):
        return None if is_number(value) and not is_bool(value) else "object"
    if is_string_dtype(dtype) and dtype != object:
        return None if isinstance(value, str) else "object"
    return None


def set_cell(frame: pd.DataFrame, row, column: str, value) -> None:
    """``frame.at[row, column] = value``, widening the column as pandas 2 did.

    A whole-number money column read from CSV is int64 and an all-blank one is
    float64. pandas 2 widened them to take a fractional price or a text label;
    pandas 3 raises TypeError. Only a value that does not fit widens the column,
    so a value that does fit leaves every other cell's CSV text unchanged.
    """
    if column not in frame.columns:
        frame[column] = float("nan")
    wider = _wider_type(frame[column], value)
    if wider is not None:
        frame[column] = frame[column].astype(wider)
    frame.at[row, column] = value


def as_text(series: pd.Series) -> pd.Series:
    """``series.astype(str)`` where a missing cell becomes the text ``"nan"``."""
    return series.astype(str).fillna("nan")
