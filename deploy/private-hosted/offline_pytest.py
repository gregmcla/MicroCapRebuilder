"""Opt-in verification plugin: disposable state, no credentials/outbound calls.

Run via verify.py, before collection. Never enabled by production services.
"""
import os
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def pytest_configure(config):
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if any(word in key for word in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            os.environ[key] = ""
    os.environ.pop("MCR_ALLOW_REAL_CACHE", None)
    os.environ.pop("INTEGRATION_TEST_ALLOW_REAL_API", None)
    os.environ["DISABLE_SOCIAL"] = "true"
    os.environ["MCR_PRIVATE_HOSTED"] = "0"
    real_connect = socket.socket.connect

    def connect(sock, address):
        if isinstance(address, tuple):
            host, port = address[:2]
            if host not in {"127.0.0.1", "::1", "localhost"} or port in {8001, 5173}:
                raise OSError("offline verification forbids external/live-service connections")
        return real_connect(sock, address)

    socket.socket.connect = connect
    # curl_cffi bypasses Python sockets. Unit tests may replace this boundary.
    import curl_cffi.requests

    def blocked(*args, **kwargs):
        raise OSError("offline verification forbids curl network calls")

    curl_cffi.requests.Session.request = blocked


@pytest.fixture(autouse=True)
def _aaa_hosted_verification_paths(tmp_path, monkeypatch):
    """Bridge legacy constants, retaining the resident per-call cache contract."""
    request_root = tmp_path
    monkeypatch.setenv("MCR_DATA_DIR", str(request_root))
    # These modules do not create data on import. Before any constructor or
    # test action, redirect their remaining static roots as well.
    import importlib
    names = ("data_files", "analysis_service", "analysis_progress", "data_freshness",
             "decision_trace", "portfolio_journal", "backup_books", "yf_session",
             "verify_ledger", "telegram_bot", "telegram_notifier")
    for name in names:
        module = importlib.import_module(name)
        for attr, value in list(vars(module).items()):
            if not isinstance(value, Path):
                continue
            try:
                rel = value.relative_to(ROOT / "data")
            except ValueError:
                continue
            monkeypatch.setattr(module, attr, request_root / rel)
    import score_store
    from stock_discovery import StockDiscovery
    monkeypatch.setattr(score_store, "DEFAULT_DATA_DIR", request_root)
    for attr, value in (("_disk_info_cache", {}), ("_disk_cache_loaded", False),
                        ("_disk_cache_source", None), ("_disk_cache_signature", None)):
        monkeypatch.setattr(StockDiscovery, attr, value)
    import journal_finalizer
    monkeypatch.setattr(journal_finalizer, "schedule_pending", lambda _pid: None)
