#!/usr/bin/env python3
"""Audit/migrate legacy learning artifacts into the governed state machine.

Default mode is read-only.  ``--write`` adds lifecycle/provenance metadata to
observations and captures each registered desk's immutable weight baseline.
No observation is deleted and no desk config is written.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Mapping

from learning_state import (
    LearningState,
    _atomic_write_json,
    _learning_lock,
    dna_fingerprint,
    ensure_weight_baseline,
    observation_state,
    utc_now,
)


LIVE_SOURCE_STATUSES = frozenset({"active", "incubating"})


@contextmanager
def _shared_observation_lock(root: Path):
    lock_path = Path(root) / "shared_observations.json.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _registry(root: Path) -> dict[str, dict]:
    path = root / "portfolios.json"
    if not path.exists():
        return {}
    return dict(json.loads(path.read_text()).get("portfolios") or {})


def _config(root: Path, portfolio_id: str) -> dict:
    path = root / "portfolios" / portfolio_id / "config.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def _migration_state(
    observation: Mapping[str, Any],
    *,
    source_statuses: list[str | None],
) -> tuple[LearningState, str]:
    if any(status not in LIVE_SOURCE_STATUSES for status in source_statuses):
        return LearningState.QUARANTINED, "source desk is paused, retired, or absent"
    if observation.get("stats_source") != "ledger":
        return LearningState.QUARANTINED, "legacy claim lacks ledger-grounded provenance"
    return LearningState.SHADOW, "legacy ledger-grounded claim requires independent validation"


def _migrate_one(
    observation: Mapping[str, Any],
    *,
    source_portfolio_id: str | None,
    source_dna_id: str | None,
    source_statuses: list[str | None],
    now: str,
) -> tuple[dict, bool]:
    out = dict(observation)
    existing_raw = out.get("state")
    valid_existing = existing_raw in {state.value for state in LearningState}
    target, reason = _migration_state(out, source_statuses=source_statuses)

    # A later retirement/deletion of the source must close the old transfer
    # path even if an artifact had previously advanced.  Otherwise preserve an
    # already-governed state exactly.
    force_quarantine = target is LearningState.QUARANTINED and any(
        status not in LIVE_SOURCE_STATUSES for status in source_statuses
    )
    changed = False
    if not valid_existing or force_quarantine:
        previous = observation_state(out).value if valid_existing else None
        if existing_raw != target.value:
            out["state"] = target.value
            history = list(out.get("state_history") or [])
            history.append({
                "from": previous,
                "to": target.value,
                "at": now,
                "actor": "learning-state-migration",
                "reason": reason,
            })
            out["state_history"] = history
            changed = True
    if source_portfolio_id and not out.get("source_portfolio_id"):
        out["source_portfolio_id"] = source_portfolio_id
        changed = True
    if source_dna_id and not out.get("source_dna_id"):
        out["source_dna_id"] = source_dna_id
        changed = True
    if not out.get("provenance"):
        out["provenance"] = (
            "ledger-grounded" if out.get("stats_source") == "ledger" else "legacy-unverified"
        )
        changed = True
    if out.get("artifact_type") != "observation":
        out["artifact_type"] = "observation"
        changed = True
    return out, changed


def migrate_learning_state(root: Path, *, write: bool, now: str | None = None) -> dict:
    root = Path(root)
    stamp = now or utc_now()
    registry = _registry(root)
    report: dict[str, Any] = {
        "configs_checked": 0,
        "baselines_needed": [],
        "observation_files_changed": [],
        "states": {state.value: 0 for state in LearningState},
    }

    # Freeze the weights that are active at cutover. This never writes config.
    for portfolio_id in sorted(registry):
        cfg_path = root / "portfolios" / portfolio_id / "config.json"
        if not cfg_path.exists():
            continue
        cfg_bytes = cfg_path.read_bytes()
        cfg = json.loads(cfg_bytes)
        report["configs_checked"] += 1
        baseline = root / "portfolios" / portfolio_id / "learning" / "baseline_weights.json"
        if not baseline.exists():
            report["baselines_needed"].append(portfolio_id)
            if write:
                ensure_weight_baseline(
                    portfolio_id,
                    (cfg.get("scoring") or {}).get("default_weights") or {},
                    config_sha256=hashlib.sha256(cfg_bytes).hexdigest(),
                    root=root,
                    now=stamp,
                )

    portfolios_root = root / "portfolios"
    for obs_file in sorted(portfolios_root.glob("*/observations.json")):
        portfolio_id = obs_file.parent.name
        lock = _learning_lock(portfolio_id, root=root) if write else nullcontext()
        with lock:
            cfg = _config(root, portfolio_id)
            dna_id = dna_fingerprint(cfg) if cfg else None
            status = (registry.get(portfolio_id) or {}).get("status")
            payload = json.loads(obs_file.read_text())
            migrated: list[dict] = []
            file_changed = False
            for observation in payload.get("observations") or []:
                item, changed = _migrate_one(
                    observation,
                    source_portfolio_id=portfolio_id,
                    source_dna_id=dna_id,
                    source_statuses=[status],
                    now=stamp,
                )
                migrated.append(item)
                file_changed |= changed
                report["states"][observation_state(item).value] += 1
            if file_changed:
                report["observation_files_changed"].append(str(obs_file.relative_to(root)))
            if write and file_changed:
                new_payload = dict(payload)
                new_payload["observations"] = migrated
                new_payload["learning_schema_version"] = 1
                new_payload["migrated_at"] = stamp
                _atomic_write_json(obs_file, new_payload)

    shared_file = root / "shared_observations.json"
    if shared_file.exists():
        lock = _shared_observation_lock(root) if write else nullcontext()
        with lock:
            payload = json.loads(shared_file.read_text())
            migrated = []
            file_changed = False
            for observation in payload.get("observations") or []:
                sources = [str(p) for p in observation.get("portfolios") or [] if p]
                statuses = [(registry.get(source) or {}).get("status") for source in sources]
                source = sources[0] if len(sources) == 1 else None
                if len(sources) != 1:
                    # A pooled legacy record has no proof that its contributors
                    # share one DNA. Treat that missing provenance as quarantine.
                    statuses = [*statuses, None]
                source_cfg = _config(root, source) if source else {}
                item, changed = _migrate_one(
                    observation,
                    source_portfolio_id=source,
                    source_dna_id=dna_fingerprint(source_cfg) if source_cfg else None,
                    source_statuses=statuses or [None],
                    now=stamp,
                )
                migrated.append(item)
                file_changed |= changed
                report["states"][observation_state(item).value] += 1
            if file_changed:
                report["observation_files_changed"].append(str(shared_file.relative_to(root)))
            if write and file_changed:
                new_payload = dict(payload)
                new_payload["observations"] = migrated
                new_payload["learning_schema_version"] = 1
                new_payload["migrated_at"] = stamp
                _atomic_write_json(shared_file, new_payload)

    report["requires_write"] = bool(
        report["baselines_needed"] or report["observation_files_changed"]
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="apply migration")
    parser.add_argument(
        "--data-dir", type=Path,
        default=Path(__file__).resolve().parents[1] / "data",
        help="MCR data root (default: repository data/)",
    )
    args = parser.parse_args()
    report = migrate_learning_state(args.data_dir, write=args.write)
    print(json.dumps(report, indent=2))
    return 0 if args.write or not report["requires_write"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
