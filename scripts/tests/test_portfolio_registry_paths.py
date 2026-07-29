#!/usr/bin/env python3
"""The registry must never be written outside the root the caller is using.

`REGISTRY_FILE` and `PORTFOLIOS_DIR` were import-time constants bound to the
repo root, so every test run rewrote the LIVE `data/portfolios.json` — the desk
registry, and a git-TRACKED file. It stayed byte-identical, which is exactly why
nobody noticed: `git status` was clean and only an mtime moved. A test that
added, renamed, or archived a desk would have edited the real registry silently,
and `get_portfolio_dir` would have minted real `data/portfolios/{id}/`
directories alongside it.

These pin the fix. They deliberately do NOT patch anything but `MCR_DATA_DIR`:
the previous generation of tests worked by patching the constants, which is what
allowed production to keep depending on them.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import portfolio_registry as pr


def _registry(default=None, **portfolios):
    return {"default_portfolio": default, "portfolios": dict(portfolios)}


def test_the_default_paths_are_unchanged(monkeypatch):
    """With the variable absent, both resolvers return exactly the old paths.

    The leak is only worth closing if closing it is invisible in production.
    """
    monkeypatch.delenv("MCR_DATA_DIR", raising=False)
    repo_data = Path(pr.__file__).parent.parent / "data"
    assert pr.data_dir() == repo_data
    assert pr.registry_file() == repo_data / "portfolios.json"
    assert pr.portfolios_dir() == repo_data / "portfolios"
    assert pr.get_portfolio_dir("acme") == repo_data / "portfolios" / "acme"


def test_the_import_time_constants_are_gone():
    """A leftover constant is worse than none: it reads as the path, so a test
    patches it, believes it is isolated, and production resolves its own."""
    assert not hasattr(pr, "REGISTRY_FILE")
    assert not hasattr(pr, "PORTFOLIOS_DIR")


def test_registry_writes_cannot_cross_roots(tmp_path, monkeypatch):
    """Two roots, same process, real writes. The core regression.

    Asserts all three properties at once: the new root is followed, the
    abandoned root keeps exactly what it had, and a later write never reaches
    back into it.
    """
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    pr.save_registry(_registry(default="desk-a", **{"desk-a": {"name": "A"}}))
    file_a = root_a / "portfolios.json"
    assert file_a.exists()
    assert pr.load_registry()["default_portfolio"] == "desk-a"

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    # A fresh root starts empty — proof the reader followed the move rather than
    # falling back to the previous file.
    assert pr.load_registry() == {"default_portfolio": None, "portfolios": {}}
    pr.save_registry(_registry(default="desk-b", **{"desk-b": {"name": "B"}}))
    file_b = root_b / "portfolios.json"
    assert file_b.exists()
    assert pr.load_registry()["default_portfolio"] == "desk-b"

    assert json.loads(file_a.read_text())["default_portfolio"] == "desk-a"

    before = file_a.stat().st_mtime_ns
    pr.save_registry(_registry(default="desk-b2", **{"desk-b": {"name": "B2"}}))
    assert file_a.stat().st_mtime_ns == before, "abandoned root was rewritten"
    assert json.loads(file_a.read_text())["default_portfolio"] == "desk-a"


def test_portfolio_directory_writes_cannot_cross_roots(tmp_path, monkeypatch):
    """`get_portfolio_dir` is what `create_portfolio` mkdirs. If it kept
    resolving an import-time root, a desk born under root B would land its
    directory under root A — in production, the real `data/portfolios/`."""
    root_a, root_b = tmp_path / "a", tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    dir_a = pr.get_portfolio_dir("shared-id")
    assert dir_a == root_a / "portfolios" / "shared-id"
    dir_a.mkdir(parents=True)

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    dir_b = pr.get_portfolio_dir("shared-id")
    assert dir_b == root_b / "portfolios" / "shared-id"
    assert dir_b != dir_a
    dir_b.mkdir(parents=True)

    assert sorted(p.name for p in (root_a / "portfolios").iterdir()) == ["shared-id"]
    assert sorted(p.name for p in (root_b / "portfolios").iterdir()) == ["shared-id"]


def test_serialization_and_trailing_newline_are_preserved(tmp_path, monkeypatch):
    """`indent=2` plus EXACTLY one trailing newline, insertion order, no
    sort_keys — byte-for-byte what the committed registry holds. Losing the
    newline is what used to leave the tracked file permanently dirty."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    registry = _registry(default="z", **{"z": {"name": "Z"}, "a": {"name": "A"}})
    pr.save_registry(registry)

    raw = (tmp_path / "portfolios.json").read_text()
    assert raw == json.dumps(registry, indent=2) + "\n"
    assert raw.endswith("}\n")
    assert not raw.endswith("}\n\n")
    # Insertion order survives — sorting would rewrite the whole committed file.
    assert list(json.loads(raw)["portfolios"]) == ["z", "a"]


def test_reading_a_missing_registry_creates_nothing(tmp_path, monkeypatch):
    """Resolution and reads are side-effect free; only writes create."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    assert pr.load_registry() == {"default_portfolio": None, "portfolios": {}}
    pr.registry_file()
    pr.portfolios_dir()
    pr.get_portfolio_dir("nobody")
    assert not list(tmp_path.iterdir())


def test_state_affecting_lookup_fails_closed_without_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    with pytest.raises(pr.RegistryError, match="missing"):
        pr.get_portfolio_meta("desk")


def test_status_is_the_only_persisted_lifecycle_source(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pr.save_registry({
        "default_portfolio": "desk",
        "portfolios": {
            "desk": {
                "id": "desk", "name": "Desk", "universe": "microcap",
                "created": "2026-01-01", "starting_capital": 1_000.0,
                "active": True, "status": "active",
                "exclude_from_aggregates": False,
            }
        },
    })
    previous, meta = pr.set_portfolio_status("desk", "paused")
    stored = pr.load_registry(strict=True)["portfolios"]["desk"]
    assert previous == "active"
    assert meta.in_rotation is False and meta.can_execute is False
    assert stored["status"] == "paused"
    assert "active" not in stored


def test_create_never_overwrites_a_corrupt_existing_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    path = tmp_path / "portfolios.json"
    path.write_text("{broken")
    with pytest.raises(pr.RegistryError, match="failed to load"):
        pr.create_portfolio("desk", "Desk", "microcap", 1_000.0)
    assert path.read_text() == "{broken"
    assert not (tmp_path / "portfolios" / "desk").exists()


def test_pause_resume_repairs_default_and_preserves_explicit_aggregate_optout(
        tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pr.save_registry({
        "default_portfolio": "desk",
        "portfolios": {
            "desk": {
                "id": "desk", "name": "Desk", "universe": "microcap",
                "created": "2026-01-01", "starting_capital": 1_000.0,
                "status": "active", "exclude_from_aggregates": True,
            }
        },
    })
    pr.set_portfolio_status("desk", "paused")
    assert pr.load_registry(strict=True)["default_portfolio"] is None
    pr.set_portfolio_status("desk", "active")
    stored = pr.load_registry(strict=True)
    assert stored["default_portfolio"] == "desk"
    assert stored["portfolios"]["desk"]["exclude_from_aggregates"] is True
    assert pr.get_portfolio_meta("desk").counts_toward_aggregates is False


def test_retired_status_is_terminal(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    pr.save_registry({
        "default_portfolio": None,
        "portfolios": {
            "desk": {
                "id": "desk", "name": "Desk", "universe": "microcap",
                "created": "2026-01-01", "starting_capital": 1_000.0,
                "status": "retired", "exclude_from_aggregates": False,
            }
        },
    })
    with pytest.raises(pr.RegistryError, match="retired to active"):
        pr.set_portfolio_status("desk", "active")


def test_importing_the_module_creates_nothing(tmp_path):
    """Import and collection must have no filesystem side effect at all."""
    root = tmp_path / "fresh"
    root.mkdir()
    scripts = str(Path(__file__).resolve().parent.parent)
    program = textwrap.dedent(f"""
        import sys, pathlib
        sys.path.insert(0, {scripts!r})
        import portfolio_registry as pr
        pr.data_dir(); pr.registry_file(); pr.portfolios_dir()
        pr.get_portfolio_dir("x")
        leftovers = sorted(str(p) for p in pathlib.Path({str(root)!r}).rglob("*"))
        assert not leftovers, leftovers
    """)
    proc = subprocess.run([sys.executable, "-c", program],
                          env={**os.environ, "MCR_DATA_DIR": str(root)},
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not list(root.rglob("*"))


def test_the_real_registry_is_never_the_target_under_isolation(tmp_path, monkeypatch):
    """The leak itself, stated as an assertion rather than left to a manifest."""
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    real = Path(pr.__file__).parent.parent / "data" / "portfolios.json"
    assert pr.registry_file() != real
    assert pr.get_portfolio_dir("max").parent != real.parent / "portfolios"
