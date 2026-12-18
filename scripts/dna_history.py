"""A desk's Strategy DNA version history, with the settings derived from it.

Every DNA change (from Settings, a Talk First chat, a rollback, desk creation or
a fork) appends one line to ``data/portfolios/{id}/dna_history.jsonl``. Each
line keeps the DNA text and the DNA-derived settings that were in force with
it, so a rollback restores both: restoring the text alone would leave newer
settings that no longer match it.

The file lives beside the desk's ``config.json`` and is resolved from that
path, so callers (and tests that redirect the config path) need no data root
of their own. Appends are ``fcntl``-locked, like ``decision_trace``'s index.

Nothing here writes config. A rollback is applied by the caller through the
existing validated config route, with the payload from ``rollback_changes``.
"""
from __future__ import annotations

import copy
import fcntl
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import dna_change

log = logging.getLogger(__name__)

HISTORY_FILE = "dna_history.jsonl"
SOURCES = frozenset({"baseline", "settings", "chat", "rollback", "created", "forked"})

# The settings dna_change derives from a DNA, plus the switches the config
# contract ties to two of them. A finite max_positions must be hard-enforced
# (enforce_max_positions + constraint_enforcement.max_positions) and a finite
# max_position_pct must be 'hard' (null must be 'disabled'), so a rollback that
# restored the numbers alone could fail validation.
DNA_SETTING_PATHS: tuple[str, ...] = tuple(path for path, *_ in dna_change._FIELDS) + (
    "enforce_max_positions",
    "constraint_enforcement.max_positions",
    "constraint_enforcement.max_position_pct",
)

_ENTRY_KEYS = ("dna", "dna_sha256", "settings", "derivation", "changed_at",
               "source", "chat_id", "parent_id")


def history_path(config_path: Path) -> Path:
    return Path(config_path).parent / HISTORY_FILE


def _now_iso(now: Optional[datetime]) -> str:
    return (now or datetime.now()).isoformat(timespec="seconds")


def snapshot(config: dict) -> dict:
    """The DNA and its derived settings as they stand in ``config``."""
    dna = config.get("strategy_dna") or ""
    return {
        "dna": dna,
        "dna_sha256": dna_change.dna_sha(dna),
        "settings": {path: copy.deepcopy(dna_change._read(config, path)) for path in DNA_SETTING_PATHS},
        "derivation": copy.deepcopy(config.get("dna_derivation")),
    }


def _same_version(a: dict, b: dict) -> bool:
    # The text is compared by its sha (whitespace at the ends does not make a
    # version). A changed derivation alone is not a new version either.
    return a["dna_sha256"] == b["dna_sha256"] and a["settings"] == b["settings"]


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown DNA history source {source!r}; expected one of {sorted(SOURCES)}")


def _entry(snap: dict, *, changed_at, source: str, chat_id=None, parent_id=None) -> dict:
    return {**snap, "changed_at": changed_at, "source": source,
            "chat_id": chat_id, "parent_id": parent_id}


def _append_locked(path: Path, build) -> list[dict]:
    """Append the entries ``build(is_empty)`` returns, under an exclusive lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.seek(0, 2)
            entries = build(f.tell() == 0)
            for entry in entries:
                f.write(json.dumps({k: entry[k] for k in _ENTRY_KEYS}) + "\n")
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    return entries


def append_change(config_path: Path, before: dict, after: dict, *, source: str,
                  chat_id: Optional[str] = None, now: Optional[datetime] = None) -> Optional[dict]:
    """Record ``after`` as a new version when its DNA or derived settings differ
    from ``before``; returns the appended entry or None. The first write to a
    desk without history seeds a ``baseline`` entry from ``before``, so an
    existing desk can roll back to what it had before history began."""
    _check_source(source)
    old, new = snapshot(before), snapshot(after)
    if _same_version(old, new):
        return None
    entry = _entry(new, changed_at=_now_iso(now), source=source, chat_id=chat_id)

    def build(is_empty: bool) -> list[dict]:
        if not is_empty:
            return [entry]
        baseline_at = before.get("strategy_dna_changed_at") or before.get("created_at") or None
        return [_entry(old, changed_at=baseline_at, source="baseline"), entry]

    _append_locked(history_path(config_path), build)
    return entry


def record_birth(config_path: Path, config: dict, *, source: str, parent_id: Optional[str] = None,
                 now: Optional[datetime] = None) -> dict:
    """Record a new desk's first version (``created`` or ``forked``)."""
    _check_source(source)
    if source not in ("created", "forked"):
        raise ValueError(f"a birth is recorded as 'created' or 'forked', not {source!r}")
    entry = _entry(snapshot(config), changed_at=_now_iso(now), source=source, parent_id=parent_id)
    _append_locked(history_path(config_path), lambda _empty: [entry])
    return entry


def read_history(config_path: Path) -> list[dict]:
    """Every version, oldest first. ``version`` is the entry's 1-based line
    number, so it stays the same if an unreadable line is skipped."""
    path = history_path(config_path)
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return []
    rows = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            log.warning("dna_history: skipped unreadable line %d of %s: %s", number, path, exc)
            continue
        if not isinstance(row, dict) or not isinstance(row.get("settings"), dict):
            log.warning("dna_history: skipped malformed line %d of %s", number, path)
            continue
        rows.append({**row, "version": number})
    return rows


def rollback_changes(entry: dict) -> dict:
    """Nested ``changes`` for ``PUT /config`` that restore this version: the DNA
    text, every derived setting (None included, so a limit the version did not
    have is cleared), and the derivation record when the version had one."""
    changes: dict = {"strategy_dna": entry.get("dna") or ""}
    settings = dict(entry.get("settings") or {})
    # The contract switches are never null in a valid config. If a version did
    # not record one, derive it from its number the way the contract requires.
    count = settings.get("max_positions")
    finite_count = count is not None and count != 999
    if settings.get("enforce_max_positions") is None:
        settings["enforce_max_positions"] = finite_count
    if settings.get("constraint_enforcement.max_positions") is None:
        settings["constraint_enforcement.max_positions"] = "hard" if finite_count else "disabled"
    if settings.get("constraint_enforcement.max_position_pct") is None:
        settings["constraint_enforcement.max_position_pct"] = (
            "hard" if settings.get("max_position_pct") is not None else "disabled")
    for path in DNA_SETTING_PATHS:
        node = changes
        *parents, leaf = path.split(".")
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = copy.deepcopy(settings.get(path))
    if entry.get("derivation") is not None:
        changes["dna_derivation"] = copy.deepcopy(entry["derivation"])
    return changes
