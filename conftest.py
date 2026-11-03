"""Repository-wide backstops: a test run must leave live state alone.

tests/conftest.py and scripts/tests/conftest.py isolate the known data paths
per test (`_isolate_data_dir`). This file makes whatever they miss fail loudly
instead of silently writing the operator's tree or calling Yahoo — the
2026-10-22 full gate left a `.last_analysis.json` slot, a Telegram pending
approval, an empty `_test_position_lineage/decisions/` directory and seven
live Yahoo downloads in the real `data/`, and every test still passed.

  1. Session guard on `data/`: every path under the repository's `data/`
     (files and directories, size + mtime) is recorded at session start and
     compared at session end. Any addition, removal or modification fails the
     run and is listed in the terminal summary. Directory mtimes are included
     so a file created and deleted again still shows. A dashboard or other
     writer running against this checkout trips it too — stop it first.
  2. Per-test Yahoo guard: yfinance's transport (curl_cffi) and DNS lookups
     of *.yahoo.com through the Python socket layer (requests, e.g. yfscreen)
     are refused, and a test that attempted either fails at teardown even if
     the code under test swallowed the error. Stub the provider seam
     (`yf_session.cached_download`, `yf.download`, `yf.Ticker`) instead.
  3. Per-test model-provider guard: DNS lookups of *.anthropic.com and
     *.openai.com are refused the same way. The suites blank the API keys,
     but ai_review, strategy_generator and telegram_notifier reload .env with
     override=True on first import, which can restore a real key mid-test
     (2026-11-03: post-execute reflection reached api.anthropic.com from a
     test run on a machine with a .env). Patch `get_ai_client` /
     `get_openai_client` or use the mock_anthropic fixture instead.

Loaded when pytest runs from the repository root, as every documented gate
does: with no ini file the rootdir is the invocation directory, and conftest
files above the rootdir are not read.
"""
import os
import socket
from pathlib import Path

import pytest

REPO_DATA_DIR = Path(__file__).resolve().parent / "data"

_DATA_SNAPSHOT = pytest.StashKey[dict]()
_DATA_CHANGES = pytest.StashKey[list]()


def _snapshot_data_tree() -> dict[str, tuple[int, int]]:
    """(size, mtime_ns) for data/ itself and every entry beneath it."""
    entries: dict[str, tuple[int, int]] = {}
    if not REPO_DATA_DIR.is_dir():
        return entries
    for dirpath, dirnames, filenames in os.walk(REPO_DATA_DIR):
        for path in [Path(dirpath)] + [Path(dirpath, name) for name in dirnames + filenames]:
            if path.name == ".DS_Store":  # Finder writes these whenever a window is open
                continue
            try:
                st = path.lstat()
            except FileNotFoundError:
                continue
            entries[path.relative_to(REPO_DATA_DIR).as_posix()] = (st.st_size, st.st_mtime_ns)
    return entries


def pytest_sessionstart(session):
    session.config.stash[_DATA_SNAPSHOT] = _snapshot_data_tree()


def pytest_sessionfinish(session, exitstatus):
    before = session.config.stash.get(_DATA_SNAPSHOT, None)
    if before is None:
        return
    after = _snapshot_data_tree()

    def label(rel: str) -> str:
        return "data/" if rel == "." else f"data/{rel}"

    changes = [f"added     {label(p)}" for p in sorted(after.keys() - before.keys())]
    changes += [f"removed   {label(p)}" for p in sorted(before.keys() - after.keys())]
    changes += [
        f"modified  {label(p)}"
        for p in sorted(before.keys() & after.keys())
        if before[p] != after[p]
    ]
    if not changes:
        return
    session.config.stash[_DATA_CHANGES] = changes
    if session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    changes = config.stash.get(_DATA_CHANGES, None)
    if not changes:
        return
    terminalreporter.section("real data/ changed during this test session", sep="!", red=True)
    for line in changes:
        terminalreporter.line(line, red=True)
    terminalreporter.line(
        "A test resolved a path outside tmp_path: redirect that module's data root in "
        "_isolate_data_dir (tests/conftest.py and scripts/tests/conftest.py). "
        "If another process writes this checkout, stop it and rerun."
    )


def _is_yahoo_host(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if not isinstance(host, str):
        return False
    host = host.rstrip(".").lower()
    return host == "yahoo.com" or host.endswith(".yahoo.com")


@pytest.fixture(autouse=True)
def _no_live_yahoo(monkeypatch):
    import curl_cffi.requests

    attempts: list[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def blocked_curl_request(session, method, url, *args, **kwargs):
        attempts.append(f"{method} {url}")
        raise OSError("live Yahoo is blocked in tests; stub the provider seam")

    def guarded_getaddrinfo(host, *args, **kwargs):
        if _is_yahoo_host(host):
            attempts.append(f"DNS lookup {host}")
            raise socket.gaierror(socket.EAI_NONAME, "live Yahoo is blocked in tests")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(curl_cffi.requests.Session, "request", blocked_curl_request)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield
    if attempts:
        pytest.fail(
            "test reached live Yahoo (blocked by the root conftest):\n  "
            + "\n  ".join(dict.fromkeys(attempts)),
            pytrace=False,
        )


_MODEL_PROVIDER_DOMAINS = ("anthropic.com", "openai.com")


def _is_model_provider_host(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if not isinstance(host, str):
        return False
    host = host.rstrip(".").lower()
    return any(host == domain or host.endswith("." + domain) for domain in _MODEL_PROVIDER_DOMAINS)


@pytest.fixture(autouse=True)
def _no_live_model_providers(monkeypatch, _no_live_yahoo):
    attempts: list[str] = []
    yahoo_guarded_getaddrinfo = socket.getaddrinfo  # chain onto the Yahoo guard

    def guarded_getaddrinfo(host, *args, **kwargs):
        if _is_model_provider_host(host):
            attempts.append(f"DNS lookup {host}")
            raise socket.gaierror(socket.EAI_NONAME, "live model providers are blocked in tests")
        return yahoo_guarded_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield
    if attempts:
        pytest.fail(
            "test reached a live model provider (blocked by the root conftest):\n  "
            + "\n  ".join(dict.fromkeys(attempts)),
            pytrace=False,
        )
