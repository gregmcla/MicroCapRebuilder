#!/usr/bin/env python3
"""`save_registry` must be byte-stable: a no-op save changes nothing.

`json.dump` emits no trailing newline, so every save stripped the one the
committed `data/portfolios.json` has. The registry is written by the test
suite, the running API, and portfolio_factory, so the tracked file sat
permanently dirty in `git status` — one byte of churn that had to be manually
reverted before every commit, and that masks real registry edits.

All fixtures here are static and vendored; `REGISTRY_FILE` is repointed at
tmp_path. Nothing reads or writes the live registry.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_registry as pr

# Vendored static copy — mirrors the real registry's SHAPE (nested portfolios
# dict, insertion-ordered keys, a default pointer) without reading data/.
# Deliberately not derived from the live file: a fixture templated from live
# data degrades silently when that data changes.
FIXTURE = {
    "default_portfolio": "max",
    "portfolios": {
        "max": {
            "name": "MAX",
            "universe": "microcap",
            "created": "2026-01-01",
            "active": True,
            "status": "active",
        },
        "quiet-strength": {
            "name": "Quiet Strength",
            "universe": "microcap",
            "created": "2026-02-01",
            "active": True,
            "status": "active",
        },
    },
    "schema_version": pr.REGISTRY_SCHEMA_VERSION,
}

CANONICAL = json.dumps(FIXTURE, indent=2) + "\n"


@pytest.fixture
def registry_at_tmp(tmp_path, monkeypatch):
    """Point the registry at a temp file seeded with the canonical rendering.

    Via `MCR_DATA_DIR`, which is now all it takes: `registry_file()` resolves
    per call. The old form patched a hardcoded module constant — the very thing
    that let production keep writing the live registry from the test suite.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    path = pr.registry_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CANONICAL)
    return path


def test_no_op_save_is_byte_identical(registry_at_tmp):
    """THE regression: load, save the same object back, nothing changes."""
    before = registry_at_tmp.read_bytes()
    pr.save_registry(pr.load_registry())
    assert registry_at_tmp.read_bytes() == before, (
        "a no-op save mutated the registry — this is the byte of churn that "
        "left data/portfolios.json permanently dirty")


def test_save_ends_with_exactly_one_newline(registry_at_tmp):
    text = registry_at_tmp.read_text()
    pr.save_registry(pr.load_registry())
    text = registry_at_tmp.read_text()
    assert text.endswith("\n")
    assert not text.endswith("\n\n"), "trailing newlines are accumulating"


def test_repeated_saves_do_not_accumulate_newlines(registry_at_tmp):
    for _ in range(5):
        pr.save_registry(pr.load_registry())
    text = registry_at_tmp.read_text()
    assert text == CANONICAL
    assert len(text) - len(text.rstrip("\n")) == 1


def test_canonical_format_is_indent_2_unsorted(registry_at_tmp):
    """Pins the exact format. sort_keys must NOT be introduced — the committed
    registry is in insertion order and sorting would rewrite the whole file."""
    pr.save_registry(FIXTURE)
    written = registry_at_tmp.read_text()
    assert written == json.dumps(FIXTURE, indent=2) + "\n"
    assert written != json.dumps(FIXTURE, indent=2, sort_keys=True) + "\n"


def test_real_edits_still_persist(registry_at_tmp):
    """Byte-stability must not come at the cost of actually saving changes."""
    reg = pr.load_registry()
    reg["portfolios"]["newdesk"] = {"name": "New Desk", "active": True}
    pr.save_registry(reg)
    assert "newdesk" in pr.load_registry()["portfolios"]
    assert registry_at_tmp.read_text().endswith("\n")


def test_save_creates_parent_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path / "nested" / "deeper"))
    path = pr.registry_file()
    assert not path.parent.exists()
    pr.save_registry(FIXTURE)
    assert path.read_text() == CANONICAL


def test_round_trip_preserves_content(registry_at_tmp):
    pr.save_registry(pr.load_registry())
    assert pr.load_registry() == FIXTURE
