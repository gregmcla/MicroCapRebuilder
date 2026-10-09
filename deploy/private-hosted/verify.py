#!/usr/bin/env python3
"""Run pytest with a collection-time disposable root and outbound denial."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
def main():
    qa_root = Path(os.environ.get("MCR_QA_ROOT", tempfile.mkdtemp(prefix="mcr-hosted-qa-")))
    qa_root.mkdir(parents=True, exist_ok=True)
    os.environ["MCR_DATA_DIR"] = str(qa_root / "collection-data")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.chdir(ROOT)
    import pytest

    raise SystemExit(pytest.main(["-p", "offline_pytest", *sys.argv[1:]]))


if __name__ == "__main__":
    main()
