#!/usr/bin/env python3
"""A transient OSError must NOT delete a valid cache file (audit 0.3).

`cached_download`'s cache-read block was wrapped in a blanket
`except Exception -> unlink`. Under a cron scan the process hits the fd soft
limit (256) and `open(cache_file, "rb")` raises OSError(Errno 24, "Too many
open files"). That was caught as "corrupt cache file, removing" and the valid
bars were deleted — forcing a re-download, which opens more fds, which trips
Errno 24 again: a self-amplifying data-destruction spiral.

An OSError is a transient IO/fd condition, never corruption. It must leave the
cache file intact.
"""

import pickle
import sys
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yf_session as yfs  # noqa: E402


def _seed_cache(tmp_path):
    """Write a valid, content-matching cache file and return (dir, key, path)."""
    yfs._CACHE_DIR = tmp_path
    # Build the exact cache key cached_download will compute for this request.
    df = pd.DataFrame({"Close": [10.0, 10.5]})
    # Reproduce the key derivation by calling once with a stubbed download that
    # writes our df, so the on-disk file matches the request's key + content.
    with patch.object(yfs.yf, "download", return_value=df), \
         patch.object(yfs, "_content_matches_tickers", return_value=True):
        yfs.cached_download("AAA", period="5d")
    files = list(tmp_path.glob("*.pkl"))
    assert len(files) == 1, files
    return files[0]


def test_oserror_on_read_does_not_delete_the_cache(tmp_path):
    cache_file = _seed_cache(tmp_path)
    assert cache_file.exists()

    def _raise_oserror(*a, **k):
        raise OSError(24, "Too many open files")

    # Fresh call: cache hit path opens + pickle.load. Make the load raise Errno 24.
    with patch.object(yfs.pickle, "load", side_effect=_raise_oserror), \
         patch.object(yfs.yf, "download", return_value=pd.DataFrame()):
        yfs.cached_download("AAA", period="5d")

    assert cache_file.exists(), "valid cache file was deleted on a transient OSError"


def test_genuine_corruption_still_evicts(tmp_path):
    """A real unpickling error (corruption) must still delete the file."""
    cache_file = _seed_cache(tmp_path)

    def _raise_unpickling(*a, **k):
        raise pickle.UnpicklingError("bad pickle")

    with patch.object(yfs.pickle, "load", side_effect=_raise_unpickling), \
         patch.object(yfs.yf, "download", return_value=pd.DataFrame()):
        yfs.cached_download("AAA", period="5d")

    assert not cache_file.exists(), "genuinely corrupt cache file should be evicted"
