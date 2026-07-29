#!/usr/bin/env python3
"""Read-only checks for the Stage-4 evaluation foundation.

Examples:
  python3 scripts/evaluation_check.py ledger /path/to/ledger.jsonl
  python3 scripts/evaluation_check.py counterfactual fixture.json
  python3 scripts/evaluation_check.py promotion fixture.json

The JSON fixture commands are intentionally file-in/file-out and never touch a
portfolio.  Live wiring can use the underlying pure modules directly.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from counterfactual_grader import (
    AdjustedBar,
    CounterfactualCase,
    aggregate_outcomes,
    grade_cases,
)
from evaluation_ledger import verify_ledger
from promotion_evidence import FrozenHypothesis, PromotionObservation, assess_promotion


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text())


def _ledger(path: str) -> tuple[dict, int]:
    result = verify_ledger(path)
    return asdict(result), 0 if result.ok else 2


def _counterfactual(path: str) -> tuple[dict, int]:
    raw = _load(path)
    cases = [CounterfactualCase(**item) for item in raw["cases"]]
    assets = {
        symbol: [AdjustedBar(**bar) for bar in bars]
        for symbol, bars in raw.get("bars_by_symbol", {}).items()
    }
    benchmarks = {
        symbol: [AdjustedBar(**bar) for bar in bars]
        for symbol, bars in raw.get("benchmark_bars_by_symbol", {}).items()
    }
    outcomes = grade_cases(cases, assets, benchmarks)
    grouped: dict[tuple[str, str, int], list] = {}
    for outcome in outcomes:
        grouped.setdefault(
            (outcome.trace_id, outcome.cohort, outcome.horizon_sessions), []
        ).append(outcome)
    claims = [
        aggregate_outcomes(group, minimum_coverage=float(raw.get("minimum_coverage", 0.95)))
        for group in grouped.values()
    ]
    return {
        "outcomes": [asdict(outcome) for outcome in outcomes],
        "claims": [asdict(claim) for claim in claims],
    }, 0


def _promotion(path: str) -> tuple[dict, int]:
    raw = _load(path)
    result = assess_promotion(
        FrozenHypothesis(**raw["hypothesis"]),
        [PromotionObservation(**item) for item in raw["validation_observations"]],
        **raw.get("settings", {}),
    )
    return asdict(result), 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify/grade MCR evaluation artifacts")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("ledger", "verify an append-only ledger and its hash chain"),
        ("counterfactual", "grade a counterfactual JSON fixture"),
        ("promotion", "assess independent promotion evidence from JSON"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("path")
    args = parser.parse_args(argv)

    if args.command == "ledger":
        payload, exit_code = _ledger(args.path)
    elif args.command == "counterfactual":
        payload, exit_code = _counterfactual(args.path)
    else:
        payload, exit_code = _promotion(args.path)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
