"""The root conftest's backstops must actually fire.

Each test copies the repository-root conftest.py into a throwaway pytester
project, so its `data/` guard watches that project's `data/` and never the
real one, then runs a deliberately leaky inner suite in a subprocess.
"""
from pathlib import Path

pytest_plugins = ["pytester"]

ROOT_CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


def _project(pytester) -> None:
    pytester.makeconftest(ROOT_CONFTEST.read_text())
    (pytester.path / "data" / "telegram" / "pending").mkdir(parents=True)
    (pytester.path / "data" / "portfolios.json").write_text("{}")


def test_session_fails_when_a_test_writes_the_data_tree(pytester):
    _project(pytester)
    pytester.makepyfile("""
        from pathlib import Path

        DATA = Path(__file__).parent / "data"

        def test_leaks_a_slot_and_rewrites_the_registry():
            (DATA / "portfolios" / "synthetic").mkdir(parents=True)
            (DATA / "portfolios" / "synthetic" / ".last_analysis.json").write_text("{}")
            (DATA / "portfolios.json").write_text('{"portfolios": {}}')
    """)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=1)
    assert result.ret == 1
    result.stdout.fnmatch_lines([
        "*real data/ changed during this test session*",
        "added     data/portfolios",
        "added     data/portfolios/synthetic",
        "added     data/portfolios/synthetic/.last_analysis.json",
        "modified  data/",
        "modified  data/portfolios.json",
    ])


def test_session_passes_when_the_data_tree_is_only_read(pytester):
    _project(pytester)
    pytester.makepyfile("""
        from pathlib import Path

        def test_reads_only():
            assert (Path(__file__).parent / "data" / "portfolios.json").read_text() == "{}"
    """)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=1)
    assert result.ret == 0
    result.stdout.no_fnmatch_line("*real data/ changed*")


def test_a_swallowed_yahoo_call_still_fails_the_test(pytester):
    _project(pytester)
    pytester.makepyfile("""
        import socket

        import curl_cffi.requests

        def test_yfinance_transport():
            try:  # yfinance and yf_session turn transport errors into empty frames
                curl_cffi.requests.Session().get("https://query1.finance.yahoo.com/v8/finance/chart/SPY")
            except OSError:
                pass

        def test_requests_dns():
            try:  # yfscreen goes through requests, i.e. Python's resolver
                socket.getaddrinfo("query2.finance.yahoo.com", 443)
            except OSError:
                pass

        def test_local_resolution_is_untouched():
            assert socket.getaddrinfo("localhost", 8001)
    """)
    result = pytester.runpytest_subprocess("-p", "no:cacheprovider")

    result.assert_outcomes(passed=3, errors=2)
    result.stdout.fnmatch_lines([
        "*test reached live Yahoo*",
        "*GET https://query1.finance.yahoo.com/v8/finance/chart/SPY",
        "*test reached live Yahoo*",
        "*DNS lookup query2.finance.yahoo.com",
    ])
