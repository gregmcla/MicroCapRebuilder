"""_load_csv schema-drift warnings: known-optional columns are not drift."""
import pandas as pd

from portfolio_state import _load_csv
from schema import POSITION_COLUMNS, POSITION_OPTIONAL_COLUMNS


def _write(tmp_path, columns):
    path = tmp_path / "positions.csv"
    pd.DataFrame([{c: 1 for c in columns}]).to_csv(path, index=False)
    return path


def test_optional_session_columns_are_not_drift(tmp_path, capsys):
    path = _write(tmp_path, POSITION_COLUMNS + sorted(POSITION_OPTIONAL_COLUMNS))
    df = _load_csv(path, POSITION_COLUMNS, optional=POSITION_OPTIONAL_COLUMNS)
    assert "schema drift" not in capsys.readouterr().out
    assert set(POSITION_OPTIONAL_COLUMNS) <= set(df.columns)


def test_file_without_optional_columns_is_not_padded(tmp_path, capsys):
    # Older desks lack these columns; the loader must not add them as NaN,
    # because portfolio_state only defaults them to 0.0 when they are absent.
    path = _write(tmp_path, POSITION_COLUMNS)
    df = _load_csv(path, POSITION_COLUMNS, optional=POSITION_OPTIONAL_COLUMNS)
    assert "schema drift" not in capsys.readouterr().out
    assert not set(POSITION_OPTIONAL_COLUMNS) & set(df.columns)


def test_unknown_extra_column_still_warns_and_is_preserved(tmp_path, capsys):
    path = _write(tmp_path, POSITION_COLUMNS + ["surprise_col"])
    df = _load_csv(path, POSITION_COLUMNS, optional=POSITION_OPTIONAL_COLUMNS)
    assert "surprise_col" in capsys.readouterr().out
    assert "surprise_col" in df.columns


def test_missing_required_column_still_warns_and_is_added(tmp_path, capsys):
    path = _write(tmp_path, [c for c in POSITION_COLUMNS if c != "sector"])
    df = _load_csv(path, POSITION_COLUMNS, optional=POSITION_OPTIONAL_COLUMNS)
    assert "sector" in capsys.readouterr().out
    assert "sector" in df.columns
