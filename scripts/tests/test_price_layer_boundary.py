#!/usr/bin/env python3
"""Keeps market-data access behind price_layer: a new direct path fails here.

Each allowance names why that module is still outside. Remove an entry when the
module moves; never add one without a reason that holds up in review.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Modules that may import yfinance.
YFINANCE_ALLOWED = {
    "scripts/yf_session.py": "the transport: the cached and uncached downloads",
    "scripts/price_layer.py": "the layer itself",
    "scripts/portfolio_state.py": "attribute only, tests patch portfolio_state.yf.download",
    "scripts/macro_context.py": "Ticker.news, not a price (news is empty, see review phase 9)",
    "scripts/etf_holdings_provider.py": "Ticker.funds_data, ETF holdings not a price",
}

# Modules that may reach the download functions in yf_session.
DOWNLOAD_ALLOWED = {"scripts/price_layer.py"}

# Modules that may import public_quotes.
PUBLIC_ALLOWED = {
    "scripts/price_layer.py": "the layer itself",
    "scripts/stock_discovery.py": "unguarded off-session, a behaviour call left to Greg",
}

DOWNLOADS = {"cached_download", "uncached_download", "_serialized_download"}


def _sources():
    for base in ("scripts", "api"):
        for path in sorted((ROOT / base).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in rel or rel.startswith("scripts/archive/"):
                continue
            yield rel, ast.parse(path.read_text())


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                yield node.module, alias.name


def test_only_the_named_modules_import_yfinance():
    found = {rel for rel, tree in _sources()
             if any(module.split(".")[0] == "yfinance" for module, _ in _imports(tree))}
    assert found == set(YFINANCE_ALLOWED)


def test_only_the_layer_reaches_the_download_functions():
    # A bare `import yf_session` counts: it is how the layer reaches them.
    found = {rel for rel, tree in _sources()
             if any(module == "yf_session" and (name is None or name in DOWNLOADS)
                    for module, name in _imports(tree))}
    assert found == DOWNLOAD_ALLOWED


def test_only_the_named_modules_import_public_quotes():
    found = {rel for rel, tree in _sources()
             if any(module == "public_quotes" for module, _ in _imports(tree))}
    assert found == set(PUBLIC_ALLOWED)


def test_nothing_opts_into_the_bar_store_through_a_download():
    offenders = []
    for rel, tree in _sources():
        if rel == "scripts/yf_session.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and any(k.arg == "allow_store" for k in node.keywords):
                offenders.append(rel)
    assert offenders == []


def test_unified_analysis_still_loads_dotenv_at_import():
    # It did this through its old top-level public_quotes import, which the
    # layer now does lazily. Variables outside the repo-root .env depend on it.
    tree = ast.parse((ROOT / "scripts/unified_analysis.py").read_text())
    calls = [node.value.func.id for node in tree.body
             if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
             and isinstance(node.value.func, ast.Name)]
    assert "load_dotenv" in calls
