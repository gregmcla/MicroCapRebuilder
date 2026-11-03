#!/usr/bin/env python3
"""Remove ignored settings from one desk's ``config.json`` (``mcr config prune``).

Dry run by default: it lists exactly which keys it would remove and proves that
nothing the system reads would change. ``apply`` rewrites the file under the
desk lock, after a backup copy, using the same atomic write the rest of MCR
uses, and re-checks the result from disk.

``max`` is refused outright, dry run included: MAX's DNA and config are
protected and never change.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config_keys import find_ignored_keys, strip_ignored_keys
from portfolio_config import (
    ConfigContractError,
    atomic_write_config,
    constraint_policy_from_config,
    migrate_config_document,
    validate_config_document,
)
from portfolio_lock import portfolio_lock

PROTECTED_DESKS = frozenset({"max"})


class PruneRefused(Exception):
    """The prune was refused; nothing was written."""


@dataclass
class PrunePlan:
    desk: str
    removed: list[dict[str, Any]] = field(default_factory=list)
    stripped: dict[str, Any] = field(default_factory=dict)

    @property
    def settings(self) -> int:
        return sum(item["settings"] for item in self.removed)


def _read_view(doc: dict) -> dict:
    """What the system reads: the loaded document, minus the ignored keys."""
    return strip_ignored_keys(migrate_config_document(doc))


def plan_prune(desk: str, raw: dict) -> PrunePlan:
    """Work out, and prove, the removal for one config document.

    Raises ``PruneRefused`` for a protected desk or if the removal would change
    anything that is read. Nothing is written.
    """
    if desk.lower() in PROTECTED_DESKS:
        raise PruneRefused(f"{desk}: this desk's config is protected and is never changed")
    try:
        validate_config_document(raw)
    except ConfigContractError as exc:
        raise PruneRefused(f"{desk}: the config does not validate today, so it is left alone: {exc}") from exc

    removed = find_ignored_keys(raw)
    stripped = strip_ignored_keys(raw)
    try:
        validate_config_document(stripped)
    except ConfigContractError as exc:
        raise PruneRefused(f"{desk}: the pruned config would not validate: {exc}") from exc
    if constraint_policy_from_config(raw) != constraint_policy_from_config(stripped):
        raise PruneRefused(f"{desk}: pruning would change the risk policy")
    if _read_view(raw) != _read_view(stripped):
        raise PruneRefused(f"{desk}: pruning would change a value that is read")
    return PrunePlan(desk=desk, removed=removed, stripped=stripped)


def prune_desk(desk: str, config_path: Path, *, apply: bool) -> tuple[PrunePlan, Path | None]:
    """Plan, and with ``apply`` carry out, the prune. Returns (plan, backup path)."""
    config_path = Path(config_path)
    if desk.lower() in PROTECTED_DESKS:
        raise PruneRefused(f"{desk}: this desk's config is protected and is never changed")
    if not config_path.is_file():
        raise PruneRefused(f"{desk}: no config at {config_path}")
    if not apply:
        return plan_prune(desk, json.loads(config_path.read_text())), None

    with portfolio_lock(desk):
        # Read inside the lock so the plan is made from the file being replaced.
        original_text = config_path.read_text()
        plan = plan_prune(desk, json.loads(original_text))
        if not plan.removed:
            return plan, None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = config_path.with_name(f"{config_path.name}.pre-prune-{stamp}")
        if backup.exists():
            raise PruneRefused(f"{desk}: backup already exists: {backup}")
        shutil.copy2(config_path, backup)
        atomic_write_config(config_path, plan.stripped, normalize=False)
        try:
            written = json.loads(config_path.read_text())
            if written != plan.stripped:
                raise PruneRefused(f"{desk}: file on disk differs from the pruned config")
            if _read_view(written) != _read_view(json.loads(original_text)):
                raise PruneRefused(f"{desk}: a read value changed after the write")
        except (PruneRefused, ConfigContractError, ValueError):
            _restore(config_path, original_text)
            raise
        return plan, backup


def _restore(config_path: Path, original_text: str) -> None:
    """Put the original bytes back with a same-directory atomic replace."""
    temp = config_path.with_name(f".{config_path.name}.restore.tmp")
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(original_text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, config_path)
