#!/usr/bin/env python3
"""Migrate the tracked base + registered desk configs to the current contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from portfolio_config import atomic_write_config, migrate_config_document


def config_paths(repo_root: Path) -> list[Path]:
    data = repo_root / "data"
    registry = json.loads((data / "portfolios.json").read_text())
    desk_paths = [
        data / "portfolios" / portfolio_id / "config.json"
        for portfolio_id in registry.get("portfolios", {})
    ]
    return [data / "config.json", *desk_paths]


def migrate_all(repo_root: Path, *, write: bool) -> list[Path]:
    changed: list[Path] = []
    for path in config_paths(repo_root):
        if not path.exists():
            raise FileNotFoundError(f"registered config missing: {path}")
        raw = json.loads(path.read_text())
        normalized = migrate_config_document(raw)
        if normalized != raw:
            changed.append(path)
            if write:
                atomic_write_config(path, normalized)
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true",
                        help="write migrations (default is check-only)")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    changed = migrate_all(repo_root, write=args.write)
    for path in changed:
        print(path.relative_to(repo_root))
    if changed and not args.write:
        print(f"{len(changed)} config(s) require migration")
        return 1
    print(f"validated {len(config_paths(repo_root))} config(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
