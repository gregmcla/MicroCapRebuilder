"""The scan asks Public.com in the regular session only (2026-07-05 stale quotes)."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import stock_discovery as sd


@pytest.fixture
def scan(monkeypatch):
    import data_freshness
    import public_quotes

    knobs = SimpleNamespace(status="OPEN", configured=True, calls=[], error=None)
    monkeypatch.setattr(data_freshness, "market_status", lambda: knobs.status)
    monkeypatch.setattr(public_quotes, "is_configured", lambda: knobs.configured)

    def fetch(tickers):
        knobs.calls.append(list(tickers))
        if knobs.error:
            raise knobs.error
        return {"AAA": 101.0}, ["BBB"]

    monkeypatch.setattr(public_quotes, "fetch_live_quotes", fetch)
    obj = sd.StockDiscovery.__new__(sd.StockDiscovery)
    obj.scan_universe = ["AAA", "BBB"]
    obj._live_prices = {}
    knobs.obj = obj
    return knobs


def test_regular_session_uses_public_quotes(scan):
    scan.obj._refresh_live_prices()

    assert scan.calls == [["AAA", "BBB"]]
    assert scan.obj._live_prices == {"AAA": 101.0}


@pytest.mark.parametrize("status", ["PRE_MARKET", "AFTER_HOURS", "CLOSED", "WEEKEND"])
def test_off_session_never_asks_public(scan, status):
    scan.status = status

    scan.obj._refresh_live_prices()

    assert scan.calls == []
    assert scan.obj._live_prices == {}


def test_off_session_clears_prices_from_an_earlier_session(scan):
    scan.obj._live_prices = {"AAA": 99.0}
    scan.status = "CLOSED"

    scan.obj._refresh_live_prices()

    assert scan.obj._live_prices == {}


def test_not_configured_never_asks_public(scan):
    scan.configured = False

    scan.obj._refresh_live_prices()

    assert scan.calls == []
    assert scan.obj._live_prices == {}


def test_a_public_failure_leaves_no_live_prices(scan):
    scan.error = OSError("down")

    scan.obj._refresh_live_prices()

    assert scan.obj._live_prices == {}


def test_a_session_check_failure_never_asks_public(scan, monkeypatch):
    import data_freshness

    def broken():
        raise ValueError("no clock")

    monkeypatch.setattr(data_freshness, "market_status", broken)

    scan.obj._refresh_live_prices()

    assert scan.calls == []
    assert scan.obj._live_prices == {}


def test_both_scan_paths_use_the_guarded_refresh():
    source = Path(sd.__file__).read_text()
    methods = {node.name: node for node in ast.walk(ast.parse(source))
               if isinstance(node, ast.FunctionDef)}

    for name in ("_score_all_universe", "run_all_scans"):
        calls = [node.func.attr for node in ast.walk(methods[name])
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
        assert "_refresh_live_prices" in calls, name
