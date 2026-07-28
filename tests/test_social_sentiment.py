# tests/test_social_sentiment.py
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, "scripts")

from social_sentiment import SocialSentimentProvider, SocialSignal, classify_heat


# Stocktwits was removed 2026-06-01 (HTTP 403 on every request, never a usable
# signal). Heat is now driven purely by ApeWisdom (WSB) rank:
#   SPIKING <= 10, HOT <= 50, WARM <= 100, COLD otherwise / unranked.
# classify_heat keeps a second positional param for backward-compatible call
# sites; it is ignored.


def test_classify_heat_cold():
    assert classify_heat(None) == "COLD"
    assert classify_heat(None, 40.0) == "COLD"   # legacy 2nd arg ignored
    assert classify_heat(150) == "COLD"           # outside the top 100


def test_classify_heat_warm():
    assert classify_heat(75) == "WARM"   # rank 51-100
    assert classify_heat(100) == "WARM"  # inclusive upper boundary


def test_classify_heat_hot():
    assert classify_heat(35) == "HOT"    # rank 11-50
    assert classify_heat(50) == "HOT"    # inclusive upper boundary


def test_classify_heat_spiking():
    assert classify_heat(10) == "SPIKING"  # rank <= 10
    assert classify_heat(1) == "SPIKING"


def test_classify_heat_boundaries():
    assert classify_heat(10) == "SPIKING"
    assert classify_heat(11) == "HOT"     # just past spiking
    assert classify_heat(50) == "HOT"
    assert classify_heat(51) == "WARM"    # just past hot
    assert classify_heat(100) == "WARM"
    assert classify_heat(101) == "COLD"   # just past warm


def test_classify_heat_ignores_legacy_second_arg():
    # The old Stocktwits bullish-% arg must be accepted and ignored, never crash.
    assert classify_heat(5, 99.0) == "SPIKING"
    assert classify_heat(80, 10.0) == "WARM"
    assert classify_heat(30, None) == "HOT"


def test_social_signal_defaults():
    sig = SocialSignal(ticker="TSLA")
    assert sig.heat == "COLD"
    assert sig.ape_rank is None
    assert sig.error is None


def test_get_signals_returns_cold_on_error():
    provider = SocialSentimentProvider(portfolio_id="test")
    provider._cache = {}  # don't depend on on-disk cache
    with patch("social_sentiment.requests.get", side_effect=Exception("network error")):
        signals = provider.get_signals(["AAPL", "TSLA"])
    assert "AAPL" in signals
    # ApeWisdom failed → no rank → COLD (degrades gracefully, no crash)
    assert signals["AAPL"].heat == "COLD"
    assert signals["AAPL"].ape_rank is None


def test_get_signals_uses_apewisdom_rank():
    provider = SocialSentimentProvider(portfolio_id="test")
    provider._cache = {}
    mock_ape = {"TSLA": {"rank": 5, "mentions": 500, "upvotes": 200}}
    with patch.object(provider, "_fetch_apewisdom", return_value=mock_ape):
        signals = provider.get_signals(["TSLA"])
    assert signals["TSLA"].ape_rank == 5
    assert signals["TSLA"].heat == "SPIKING"        # rank <= 10
    assert signals["TSLA"].st_bullish_pct is None   # Stocktwits removed


def test_cache_is_written_and_read(tmp_path):
    provider = SocialSentimentProvider(portfolio_id="test")
    provider._cache = {}
    provider._cache_file = tmp_path / "test_social.json"
    with patch.object(provider, "_fetch_apewisdom", return_value={}):
        provider.get_signals(["NVDA"])
    assert provider._cache_file.exists()
    # Second call should read from cache without fetching ApeWisdom again.
    with patch.object(provider, "_fetch_apewisdom", side_effect=Exception("should not call")):
        signals = provider.get_signals(["NVDA"])
    assert "NVDA" in signals


# ══════════════════════════════════════════════════════════════════════════
# Path isolation
#
# `DATA_DIR`/`SOCIAL_CACHE_DIR` used to be import-time constants off the repo
# root, with an import-time `mkdir` beside them. Two consequences, both live:
# importing the module created a directory in the real tree, and every provider
# wrote to the real `data/social_cache/` regardless of `MCR_DATA_DIR` — so the
# tests above this line deposited fixture sentiment for TSLA into production on
# every full-suite run. The autouse isolation in `tests/conftest.py` could not
# help, because the module never consulted the variable it sets.
#
# The fix is per-call resolution, and these pin it. Deliberately NOT a broader
# autouse override: a fixture that papers over an import-time constant leaves
# the constant there for the next caller (cron, the API, `mcr`) to trip over.
# ══════════════════════════════════════════════════════════════════════════

def test_the_default_production_path_is_unchanged(monkeypatch):
    """With the variable absent, the resolver must return exactly the old path.

    The leak is only worth fixing if the fix is invisible in production.
    """
    import social_sentiment as ss

    monkeypatch.delenv("MCR_DATA_DIR", raising=False)
    repo_data = Path(ss.__file__).parent.parent / "data"
    assert ss.data_dir() == repo_data
    assert ss.social_cache_dir() == repo_data / "social_cache"
    assert (SocialSentimentProvider(portfolio_id="acme")._cache_file
            == repo_data / "social_cache" / "acme_social.json")


def test_providers_follow_a_data_dir_move_within_one_process(tmp_path, monkeypatch):
    """Two roots, same process, real writes — the regression proper.

    A per-call resolver that is secretly memoised would pass a single-root test
    and fail this one. Asserts all three properties: the new root is used, the
    abandoned root is never written again, and the two providers do not share a
    file.
    """
    import social_sentiment as ss

    root_a, root_b = tmp_path / "a", tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_a))
    prov_a = SocialSentimentProvider(portfolio_id="p")
    prov_a._cache = {"AAA": {"ticker": "AAA", "fetched_at": 0}}
    prov_a._save_cache()

    monkeypatch.setenv("MCR_DATA_DIR", str(root_b))
    prov_b = SocialSentimentProvider(portfolio_id="p")
    prov_b._cache = {"BBB": {"ticker": "BBB", "fetched_at": 0}}
    prov_b._save_cache()

    file_a = root_a / "social_cache" / "p_social.json"
    file_b = root_b / "social_cache" / "p_social.json"
    assert file_a.exists() and file_b.exists()
    assert prov_b._cache_file == file_b, "a new provider did not follow the move"
    assert prov_a._cache_file != prov_b._cache_file

    # The abandoned root keeps exactly what it had — the move is not a copy, and
    # nothing reaches back into it.
    assert json.loads(file_a.read_text()) == {"AAA": {"ticker": "AAA", "fetched_at": 0}}
    assert json.loads(file_b.read_text()) == {"BBB": {"ticker": "BBB", "fetched_at": 0}}

    before = sorted(p.name for p in (root_a / "social_cache").iterdir())
    prov_b._cache["CCC"] = {"ticker": "CCC", "fetched_at": 0}
    prov_b._save_cache()
    assert sorted(p.name for p in (root_a / "social_cache").iterdir()) == before
    assert json.loads(file_a.read_text()) == {"AAA": {"ticker": "AAA", "fetched_at": 0}}


def test_importing_the_module_creates_nothing(tmp_path):
    """Import and collection must have no filesystem side effect at all.

    A subprocess, because the module is already imported in this one — the
    import-time `mkdir` this replaces would have run long before any assertion
    here could see it. Points `MCR_DATA_DIR` at an empty root so "created
    nothing" is checkable rather than masked by a directory that already exists
    in production.
    """
    import subprocess
    import sys as _sys
    import textwrap

    root = tmp_path / "fresh"
    root.mkdir()
    scripts = str(Path(__file__).resolve().parent.parent / "scripts")
    program = textwrap.dedent(f"""
        import sys, pathlib
        sys.path.insert(0, {scripts!r})
        import social_sentiment as ss
        # Resolving a path must not create it either.
        ss.data_dir(); ss.social_cache_dir()
        leftovers = sorted(str(p) for p in pathlib.Path({str(root)!r}).rglob("*"))
        print(leftovers)
        assert not leftovers, leftovers
    """)
    proc = subprocess.run([_sys.executable, "-c", program],
                          env={**os.environ, "MCR_DATA_DIR": str(root)},
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not list(root.rglob("*")), list(root.rglob("*"))


def test_the_suite_no_longer_writes_the_real_social_cache(tmp_path, monkeypatch):
    """The leak itself, pinned by behaviour rather than by remembering.

    Reproduces what the tests above this file's isolation section do — build a
    provider with no explicit `_cache_file` and fetch — and asserts the write
    lands in the isolated root. Under the old import-time constant this wrote
    `data/social_cache/test_social.json` in the real tree.
    """
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    provider = SocialSentimentProvider(portfolio_id="test")
    provider._cache = {}
    mock_ape = {"TSLA": {"rank": 5, "mentions": 500, "upvotes": 200}}
    with patch.object(provider, "_fetch_apewisdom", return_value=mock_ape):
        provider.get_signals(["TSLA"])

    written = tmp_path / "social_cache" / "test_social.json"
    assert written.exists(), "provider did not write into the isolated root"
    assert "TSLA" in json.loads(written.read_text())

    repo_real = Path(__file__).resolve().parent.parent / "data" / "social_cache"
    assert provider._cache_file.parent != repo_real
