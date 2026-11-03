#!/usr/bin/env python3
"""Fail CI only on ruff findings in lines this change added or modified.

The repository carries an old Python lint backlog. Checking whole files would
make CI red on the first touch of any file, so this reports a finding only
when its line appears in `git diff -U0 <base>...HEAD`. The backlog is left for
its own cleanup phase; new code is held to the rules below.

Usage: ruff_changed_lines.py <base-sha>
"""
import json
import re
import subprocess
import sys

# Real defects only: pyflakes (undefined names, unused imports/variables,
# redefinitions) and syntax errors. Style rules are deliberately excluded.
RULES = "F,E9"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(base: str) -> dict[str, set[int]]:
    diff = subprocess.run(
        ["git", "diff", "-U0", "--diff-filter=AM", f"{base}...HEAD", "--", "*.py"],
        check=True, capture_output=True, text=True,
    ).stdout
    lines: dict[str, set[int]] = {}
    current = None
    for row in diff.splitlines():
        if row.startswith("+++ "):
            path = row[4:]
            current = path[2:] if path.startswith("b/") else None
            if current:
                lines.setdefault(current, set())
            continue
        match = HUNK.match(row)
        if match and current:
            start, count = int(match.group(1)), int(match.group(2) or 1)
            lines[current].update(range(start, start + count))
    return {path: rows for path, rows in lines.items() if rows}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    lines = changed_lines(sys.argv[1])
    if not lines:
        print("No changed Python lines.")
        return 0
    result = subprocess.run(
        ["ruff", "check", "--isolated", "--no-cache", "--select", RULES,
         "--output-format", "json", "--exit-zero", *sorted(lines)],
        check=True, capture_output=True, text=True,
    )
    findings = [
        item for item in json.loads(result.stdout or "[]")
        if item["location"]["row"] in lines.get(
            item["filename"].removeprefix(f"{_repo_root()}/"), set())
    ]
    print(f"Checked {sum(map(len, lines.values()))} changed lines in {len(lines)} file(s).")
    for item in findings:
        path = item["filename"].removeprefix(f"{_repo_root()}/")
        print(f"{path}:{item['location']['row']}:{item['location']['column']}: "
              f"{item['code']} {item['message']}")
    return 1 if findings else 0


def _repo_root() -> str:
    return subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


if __name__ == "__main__":
    sys.exit(main())
