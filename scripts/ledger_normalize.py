#!/usr/bin/env python3
"""Add missing columns to a desk's ``transactions.csv`` (``mcr ledger normalize``).

A ledger written before a column existed lacks it, and every load prints a
"CSV schema drift" warning. This adds the missing declared columns
(``schema.TRANSACTION_COLUMNS``) at the END of the header, with a blank cell on
every existing row. It never reorders columns, rewrites a value, drops a row, or
touches any other file. Column order is left alone on purpose: everything reads
the ledger by column name.

Dry run by default: it shows which columns it would add and for how many rows,
and proves, from a second read of the text it would write, that the row count
and every existing cell are unchanged and that the ledger's cash and holdings
are identical. ``apply`` repeats the plan inside the desk lock (so it is made
from the file being replaced), copies the file aside, replaces it atomically,
re-reads it from disk, and runs the books' own verification. If verification
finds a problem the original did not already have, the original bytes go back.

The file is processed as text cells (``csv``), never through pandas, so a value
like ``0.10`` or a JSON cell cannot be reformatted on the way through.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pandas as pd

from portfolio_lock import portfolio_lock
from schema import TRANSACTION_COLUMNS


class NormalizeRefused(Exception):
    """The ledger was left exactly as it was."""


@dataclass
class NormalizePlan:
    desk: str
    path: Path
    rows: int
    columns_before: list[str]
    columns_to_add: list[str] = field(default_factory=list)
    new_text: str = ""
    checks: list[str] = field(default_factory=list)  # each one a thing proven true

    @property
    def changes(self) -> bool:
        return bool(self.columns_to_add)


def _parse(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


def _serialise(rows: list[list[str]]) -> str:
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def _ledger_totals(text: str) -> tuple[float, dict]:
    """Cash change and holdings the ledger implies, read the way the books read it."""
    from portfolio_state import calculate_cash
    from verify_ledger import derive_holdings

    frame = pd.read_csv(io.StringIO(text))
    return round(calculate_cash(frame, 0.0), 6), derive_holdings(frame)


def plan_normalize(desk: str, path: Path) -> NormalizePlan:
    """Work out, and prove, the change for one ledger. Writes nothing.

    Raises ``NormalizeRefused`` if the file is not a plain, rectangular CSV or
    if any proof fails.
    """
    path = Path(path)
    if not path.is_file():
        raise NormalizeRefused(f"{desk}: no ledger at {path}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
        raise NormalizeRefused(f"{desk}: the ledger has a byte-order mark or Windows line endings; left alone")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NormalizeRefused(f"{desk}: the ledger is not UTF-8: {exc}") from exc

    rows = _parse(text)
    if not rows or not rows[0]:
        raise NormalizeRefused(f"{desk}: the ledger has no header row")
    header, body = rows[0], rows[1:]
    if len(set(header)) != len(header):
        raise NormalizeRefused(f"{desk}: the ledger header repeats a column name")
    ragged = [n + 2 for n, row in enumerate(body) if len(row) != len(header)]
    if ragged:
        raise NormalizeRefused(f"{desk}: rows {ragged[:5]} do not have {len(header)} cells; left alone")
    if _serialise(rows) != text:
        raise NormalizeRefused(
            f"{desk}: the ledger is not in the plain form this tool writes, so rewriting it "
            "would change more than the header; left alone"
        )

    plan = NormalizePlan(desk=desk, path=path, rows=len(body), columns_before=list(header))
    plan.columns_to_add = [c for c in TRANSACTION_COLUMNS if c not in header]
    if not plan.columns_to_add:
        return plan

    padding = [""] * len(plan.columns_to_add)
    new_rows = [header + plan.columns_to_add] + [row + padding for row in body]
    plan.new_text = _serialise(new_rows)

    # Prove it from a fresh read of the text that would be written.
    after = _parse(plan.new_text)
    width = len(header)
    if len(after) - 1 != len(body):
        raise NormalizeRefused(f"{desk}: the row count would change")
    plan.checks.append(f"row count unchanged ({len(body)})")
    if after[0][:width] != header or after[0][width:] != plan.columns_to_add:
        raise NormalizeRefused(f"{desk}: the header would change beyond the added columns")
    plan.checks.append("existing columns keep their order; new ones go on the end")
    for number, (old, new) in enumerate(zip(body, after[1:]), start=1):
        if new[:width] != old or any(new[width:]):
            raise NormalizeRefused(f"{desk}: row {number} would change")
    plan.checks.append(f"all {len(body) * width} existing cells identical; every new cell blank")
    try:
        totals_equal = _ledger_totals(text) == _ledger_totals(plan.new_text)
    except (ValueError, KeyError, TypeError) as exc:
        raise NormalizeRefused(f"{desk}: the ledger cannot be replayed, so it is left alone: {exc}") from exc
    if not totals_equal:
        raise NormalizeRefused(f"{desk}: cash or holdings would change")
    plan.checks.append("cash and holdings the ledger implies are identical")
    return plan


def _verify_books(desk: str) -> list[str]:
    from verify_ledger import verify_portfolio
    return verify_portfolio(desk)


def _replace_atomically(path: Path, data: bytes) -> None:
    temp = path.with_name(f".{path.name}.normalize.tmp")
    try:
        with open(temp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copymode(path, temp)
        os.replace(temp, path)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def normalize_desk(
    desk: str,
    path: Path,
    *,
    apply: bool,
    verify: Callable[[str], list[str]] = _verify_books,
) -> tuple[NormalizePlan, Path | None]:
    """Plan, and with ``apply`` carry out, the repair. Returns (plan, backup path)."""
    path = Path(path)
    if not apply:
        return plan_normalize(desk, path), None

    with portfolio_lock(desk):
        # Planned inside the lock, from the bytes about to be replaced.
        original = path.read_bytes() if path.is_file() else b""
        plan = plan_normalize(desk, path)
        if not plan.changes:
            return plan, None
        problems_before = set(verify(desk))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = path.with_name(f"{path.name}.pre-normalize-{stamp}")
        if backup.exists():
            raise NormalizeRefused(f"{desk}: backup already exists: {backup}")
        shutil.copy2(path, backup)
        _replace_atomically(path, plan.new_text.encode("utf-8"))
        try:
            if path.read_bytes() != plan.new_text.encode("utf-8"):
                raise NormalizeRefused(f"{desk}: the file on disk differs from what was written")
            new_problems = [p for p in verify(desk) if p not in problems_before]
            if new_problems:
                raise NormalizeRefused(
                    f"{desk}: the books' own check found a new problem after the write: {new_problems[0]}"
                )
        except Exception:
            _replace_atomically(path, original)
            raise
        plan.checks.append("books' own check (verify_ledger) reports no new problem")
        return plan, backup


def normalize_all(
    desks: dict[str, Path],
    *,
    apply: bool,
    verify: Callable[[str], list[str]] = _verify_books,
) -> list[tuple[str, NormalizePlan, Path | None]]:
    """Normalize several desks. All must plan cleanly before any file is written."""
    for desk, path in desks.items():
        plan_normalize(desk, path)
    return [(desk, *normalize_desk(desk, path, apply=apply, verify=verify)) for desk, path in desks.items()]
