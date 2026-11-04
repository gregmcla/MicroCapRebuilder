"""Same inputs give byte-identical books (review phase 10).

Freezes what ``execute_approved_actions`` does: books, sidecar files, the result,
what it prints and logs, and the order of every network call, lock step and book
write. See ``fixtures/execute_harness.py`` for how, and for the short list of
things normalized. The expected text lives in ``fixtures/execute_golden/``.

A difference here means behaviour changed. To accept a deliberate change, rewrite
the files and read their diff:

    MCR_WRITE_EXECUTE_GOLDENS=1 .venv/bin/python -m pytest tests/integration/test_execute_characterization.py
"""
import difflib
import os

import pytest

from fixtures import execute_real_seams  # noqa: F401  (keeps the real session rules)
from fixtures.execute_harness import GOLDEN_DIR, render, run_scenario
from fixtures.execute_scenarios import BY_NAME, SCENARIOS

WRITE = os.environ.get("MCR_WRITE_EXECUTE_GOLDENS") == "1"


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.name for s in SCENARIOS])
def test_execute_output_matches_golden(scenario, seed_portfolio, tmp_path, monkeypatch):
    text = render(run_scenario(scenario, seed_portfolio=seed_portfolio, tmp_path=tmp_path,
                               monkeypatch=monkeypatch))
    readable = text.replace('\\"', '"')
    missing = [needle for needle in scenario.must_show if needle not in readable]
    assert not missing, f"{scenario.name} no longer reaches its path; absent: {missing}"
    path = GOLDEN_DIR / f"{scenario.name}.json"
    if WRITE:
        GOLDEN_DIR.mkdir(exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return
    expected = path.read_bytes().decode("utf-8") if path.exists() else ""
    if text != expected:
        diff = "\n".join(list(difflib.unified_diff(
            expected.splitlines(), text.splitlines(), "golden", "this run", lineterm="", n=2,
        ))[:80])
        pytest.fail(f"{scenario.name} changed:\n{diff}", pytrace=False)


def test_every_golden_has_a_scenario():
    stored = {path.stem for path in GOLDEN_DIR.glob("*.json")}
    assert stored == set(BY_NAME) or WRITE
