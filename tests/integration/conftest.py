"""
pytest fixtures for the analyze→execute integration suite.

Strategy:
- Isolated fixture portfolio under MCR_DATA_DIR/portfolios/_test_pipeline_<hex>/.
- All external services mocked at their import boundaries:
  * Anthropic client via ai_review.get_ai_client (used by ai_review + ai_allocator)
  * yfinance batch fetcher via price_layer.fetch_prices_batch
  * Public.com via public_quotes.fetch_live_quotes
  * Social sentiment via DISABLE_SOCIAL=true env var
  * News fetch via macro_context.get_position_headlines → {} (opt-in mock_news_off)
  * Everything else on Yahoo is offline by default (_yahoo_offline)
"""
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

if TYPE_CHECKING:  # the annotation on make_bars_df; pandas is imported per fixture
    import pandas as pd

# Ensure scripts/ + tests/integration are on the import path
REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(INTEGRATION_DIR))

from fixtures.seed_portfolio import (  # noqa: E402
    SeededPortfolio,
    cleanup_orphans,
    seed_portfolio as _seed_portfolio,
)


@pytest.fixture(scope="session", autouse=True)
def _clean_orphan_test_portfolios():
    """Sweep any leftover _test_pipeline_* dirs from prior crashed runs."""
    cleanup_orphans()
    yield
    cleanup_orphans()


@pytest.fixture(autouse=True)
def _desk_dirs_stay_in_the_isolated_tree(monkeypatch):
    """Bridge remaining import-time path constants to MCR_DATA_DIR.

    The top-level suite fixture already gives every test a fresh data root.
    Several legacy collaborators still cache repo-relative paths at import, so
    pin those globals to the same isolated root for the duration of each test.
    This keeps the integration contract intact without ever minting a transient
    `_test_pipeline_*` directory in production data.
    """
    import analysis_progress
    import analysis_service
    import data_files
    import data_freshness
    import decision_trace
    import portfolio_journal
    import screener_provider
    import stock_discovery
    import universe_provider
    import verify_ledger
    import watchlist_manager
    import yf_session

    isolated_data = Path(os.environ["MCR_DATA_DIR"])
    isolated_portfolios = isolated_data / "portfolios"
    monkeypatch.setattr(data_files, "DATA_DIR", isolated_data)
    monkeypatch.setattr(data_files, "PORTFOLIOS_DIR", isolated_portfolios)
    monkeypatch.setattr(analysis_service, "DATA_DIR", isolated_data)
    monkeypatch.setattr(analysis_service, "PORTFOLIOS_DIR", isolated_portfolios)
    monkeypatch.setattr(analysis_progress, "DATA_DIR", isolated_data)
    monkeypatch.setattr(data_freshness, "DATA_DIR", isolated_data)
    monkeypatch.setattr(decision_trace, "_DATA_DIR", isolated_portfolios)
    monkeypatch.setattr(portfolio_journal, "DATA_DIR", isolated_data)
    monkeypatch.setattr(screener_provider, "DATA_DIR", isolated_data)
    monkeypatch.setattr(stock_discovery, "DATA_DIR", isolated_data)
    monkeypatch.setattr(stock_discovery, "CONFIG_FILE", isolated_data / "config.json")
    monkeypatch.setattr(stock_discovery, "WATCHLIST_FILE", isolated_data / "watchlist.jsonl")
    monkeypatch.setattr(stock_discovery, "CORE_WATCHLIST_FILE", isolated_data / "core_watchlist.jsonl")
    monkeypatch.setattr(universe_provider, "DATA_DIR", isolated_data)
    monkeypatch.setattr(universe_provider, "CONFIG_FILE", isolated_data / "config.json")
    monkeypatch.setattr(universe_provider, "CURATED_UNIVERSE_FILE", isolated_data / "curated_universe.json")
    monkeypatch.setattr(universe_provider, "UNIVERSE_CACHE_FILE", isolated_data / "universe_cache.json")
    monkeypatch.setattr(verify_ledger, "DATA_DIR", isolated_data)
    monkeypatch.setattr(watchlist_manager, "DATA_DIR", isolated_data)
    monkeypatch.setattr(watchlist_manager, "BACKUP_DIR", isolated_data / "watchlist_backups")
    monkeypatch.setattr(watchlist_manager, "CONFIG_FILE", isolated_data / "config.json")
    monkeypatch.setattr(watchlist_manager, "WATCHLIST_FILE", isolated_data / "watchlist.jsonl")
    monkeypatch.setattr(watchlist_manager, "CORE_WATCHLIST_FILE", isolated_data / "core_watchlist.jsonl")
    monkeypatch.setattr(yf_session, "_CACHE_DIR", isolated_data / "yf_cache")


@pytest.fixture
def seed_portfolio(request):
    """
    Factory fixture: tests call seed_portfolio(positions=[...], watchlist=[...], ...)
    and receive a SeededPortfolio object. Cleanup runs automatically on test exit.
    """
    created: list[SeededPortfolio] = []

    def _factory(**kwargs) -> SeededPortfolio:
        sp = _seed_portfolio(**kwargs)
        # State-affecting services now fail closed on lifecycle. Register every
        # seeded desk in the isolated MCR_DATA_DIR registry instead of relying
        # on the old API-only validation bypass to make an unregistered desk
        # executable.
        from portfolio_registry import load_registry, save_registry
        registry = load_registry()
        registry.setdefault("portfolios", {})[sp.portfolio_id] = {
            "id": sp.portfolio_id,
            "name": sp.portfolio_id,
            "universe": "microcap",
            "created": "2026-01-01T00:00:00",
            "starting_capital": sp.starting_capital,
            "status": "active",
            "exclude_from_aggregates": False,
        }
        if registry.get("default_portfolio") is None:
            registry["default_portfolio"] = sp.portfolio_id
        save_registry(registry)
        created.append(sp)
        return sp

    yield _factory

    for sp in created:
        sp.cleanup()


@pytest.fixture(autouse=True)
def isolate_backups(tmp_path, monkeypatch):
    """The execute path snapshots books via backup_books (P0 2026-07-05).
    Redirect backups to tmp so tests never write into the real data/backups
    (the test-pollution class flagged in the same audit)."""
    import backup_books
    monkeypatch.setattr(backup_books, "DATA_DIR", tmp_path / "backup_data")


# ─── External service mocks ───────────────────────────────────────────────────


class MockAnthropicClient:
    """
    Stand-in for an anthropic.Anthropic client.

    Tests assign `.next_response` (a single MagicMock, a prompt-aware callable,
    or a list to round-robin)
    or `.side_effect` (a callable raised/returned on each call) before exercising
    the pipeline. messages.create() consumes from these.
    """

    def __init__(self):
        self.next_response = None
        self.side_effect = None
        self.calls: list[dict] = []
        self.messages = MagicMock()
        self.messages.create = self._create
        # The allocator streams when .stream exists (Analysis Theater T3).
        # Bind a real implementation — MagicMock's auto-attribute would return
        # garbage and silently break the streaming path in every test.
        self.messages.stream = self._stream
        from types import SimpleNamespace
        self.messages.count_tokens = lambda **kw: SimpleNamespace(input_tokens=100)

    def with_options(self, **kwargs):
        assert kwargs == {"max_retries": 0}
        return self

    class _MockStream:
        """Context manager mirroring the SDK's MessageStream surface."""

        def __init__(self, response):
            self._response = response

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __iter__(self):
            # Tests may attach canned stream events via response._stream_events
            return iter(getattr(self._response, "_stream_events", None) or [])

        def get_final_message(self):
            return self._response

    def _stream(self, **kwargs):
        # Records the call + honors side_effect exactly like create()
        response = self._create(**kwargs)
        # Older execution fixtures describe semantic actions, not wire schemas.
        # Upgrade their canned wire envelope; strict malformed-output cases live
        # in test_pm_contract and bypass this adapter.
        if kwargs.get("output_config", {}).get("format"):
            import json
            from types import SimpleNamespace
            body = json.loads(response.content[0].text)
            body.pop("cash_after_plan", None)
            old_note = body.pop("journal_update", None)
            body.setdefault("portfolio_thesis", "Hold")
            body.setdefault("decision_notes", ([{
                "subject": "portfolio", "hypothesis": old_note,
                "watch_condition": "Review current evidence", "invalidation": "Contrary evidence",
            }] if old_note else []))
            for action in body.get("allocation_plan", []):
                action.setdefault("mandate_fit", {"dna_quote": "test", "citations": [{
                    "field": "test_fixture", "value": 1, "kind": "RAW_VALUE", "semantic": "GROWTH"}],
                    "reasoning": "Synthetic fixture citation; not a verified mandate claim"})
            response.content = [SimpleNamespace(type="text", text=json.dumps(body))]
            if not isinstance(response.stop_reason, str):
                response.stop_reason = "end_turn"
            response.usage = SimpleNamespace(input_tokens=100, output_tokens=100)
            response._request_id = "fixture-request"
        return self._MockStream(response)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self.side_effect is not None:
            return self.side_effect(**kwargs)
        if isinstance(self.next_response, list):
            if not self.next_response:
                raise AssertionError("MockAnthropicClient ran out of canned responses")
            return self.next_response.pop(0)
        if getattr(self.next_response, "_mcr_prompt_factory", None) is True:
            return self.next_response(**kwargs)
        if self.next_response is None:
            # Reflection prompts (contain "EMIT CURATION OPERATIONS") get a no-op default
            # so execute tests don't have to queue a reflection response.
            messages = kwargs.get("messages") or []
            prompt_text = " ".join(
                str(m.get("content", "")) for m in messages if isinstance(m, dict)
            )
            if "EMIT CURATION OPERATIONS" in prompt_text:
                noop = MagicMock()
                noop.content = [MagicMock(text='{"retire": [], "update": [], "add": [], "add_shared": []}')]
                return noop
            raise AssertionError(
                "MockAnthropicClient.messages.create called but no response queued"
            )
        return self.next_response


@pytest.fixture
def mock_anthropic():
    """Patch get_ai_client across ai_review + ai_allocator + reflection. Returns the mock client."""
    client = MockAnthropicClient()

    # Both modules import get_ai_client from ai_review; patching at the source
    # plus at the consumer reference covers both `from x import get_ai_client`
    # and `import x; x.get_ai_client()` patterns.
    patches = [
        patch("ai_review.get_ai_client", return_value=client),
        patch("ai_allocator.get_ai_client", return_value=client),
        patch("reflection.get_ai_client", return_value=client),
    ]
    for p in patches:
        p.start()
    yield client
    for p in patches:
        p.stop()


@pytest.fixture
def mock_yfinance():
    """
    Replace price_layer.fetch_prices_batch and its re-exports with a controllable mock.

    Tests assign `.prices` (dict[ticker, price]) and optionally `.prev_closes`.
    Returns the canonical 4-tuple shape: (prices, failures, prev_closes, today_closes).
    today_closes default to the current price (= regular-session close ≈ current during session).
    """
    holder = MagicMock()
    holder.prices = {}
    holder.prev_closes = {}
    holder.today_closes = {}
    holder.failures = []
    # Opt-in: apply the real fetch's bad-data filter (moves to <0.5x or >2x
    # the prior close are dropped, and offered to a crash_sink when given).
    holder.apply_daily_filter = False

    def _fetch(tickers, crash_sink=None):
        prices = {t: holder.prices.get(t, 50.0) for t in tickers}
        prev = {t: holder.prev_closes.get(t, holder.prices.get(t, 50.0)) for t in tickers}
        today = {t: holder.today_closes.get(t, prices[t]) for t in tickers}
        failures = list(holder.failures)
        if holder.apply_daily_filter:
            from portfolio_state import crash_move_is_plausible
            for t in list(prices):
                ratio = prices[t] / prev[t] if prev[t] else 1.0
                if ratio < 0.5 or ratio > 2.0:
                    if crash_sink is not None and crash_move_is_plausible(ratio):
                        crash_sink[t] = (prices[t], prev[t])
                    del prices[t], prev[t], today[t]
                    failures.append(t)
        return prices, failures, prev, today

    # Patch every consumer reference. `from price_layer import fetch_prices_batch`
    # rebinds the name at import time, so patching only the source module misses
    # callers like unified_analysis.execute_approved_actions.
    targets = [
        "price_layer.fetch_prices_batch",
        "portfolio_state.fetch_prices_batch",
        "unified_analysis.fetch_prices_batch",
    ]
    patches = []
    for tgt in targets:
        try:
            p = patch(tgt, side_effect=_fetch)
            p.start()
            patches.append(p)
        except (AttributeError, ModuleNotFoundError):
            pass
    yield holder
    for p in patches:
        p.stop()


@pytest.fixture
def mock_public_com():
    """
    Replace public_quotes.fetch_live_quotes with a controllable mock.

    Tests assign `.prices` (dict[ticker, price]). When a ticker is missing,
    falls back to None to simulate an outage on that name.
    """
    holder = MagicMock()
    holder.prices = {}

    def _fetch(tickers):
        # public_quotes.fetch_live_quotes returns (prices_dict, failures_list)
        prices = {t: holder.prices[t] for t in tickers if t in holder.prices}
        failures = [t for t in tickers if t not in holder.prices]
        return prices, failures

    # Patch at the consumer references inside unified_analysis as well, since
    # `from public_quotes import fetch_live_quotes` rebinds the name.
    p1 = patch("public_quotes.fetch_live_quotes", side_effect=_fetch)
    p2 = patch("unified_analysis.fetch_live_quotes", side_effect=_fetch, create=True)
    p1.start()
    try:
        p2.start()
    except (AttributeError, ModuleNotFoundError):
        p2 = None
    yield holder
    p1.stop()
    if p2 is not None:
        p2.stop()


@pytest.fixture(autouse=True)
def mock_social_off(monkeypatch):
    """Disable social sentiment for every integration test (no Stocktwits/ApeWisdom calls)."""
    monkeypatch.setenv("DISABLE_SOCIAL", "true")


@pytest.fixture(autouse=True)
def _yahoo_offline(monkeypatch):
    """Yahoo is unreachable unless a test seeds data (mock_bars, mock_yfinance,
    mock_info_prewarm, mock_news_off).

    Analyze/execute tests used to reach live Yahoo through seams nothing
    mocked — the prompt's macro indicators and headlines, the regime
    benchmark, scorer bars, the state-fetch route, discovery's `.info`
    prewarm and execute's last-mile sector lookup — so their inputs moved with
    the market. Empty bars and a failing Ticker are exactly what those paths
    see when Yahoo is down, and they already treat that as non-fatal.
    """
    import pandas as pd
    import yfinance

    class _OfflineTicker:
        def __init__(self, ticker, *args, **kwargs):
            self.ticker = ticker

        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            raise OSError(f"Yahoo is offline in integration tests: Ticker({self.ticker!r}).{name}")

    # The provider entry points themselves, so every consumer binding of
    # cached_download is covered and a test's own patch of either still wins
    # (test_store_scan's `patch("yfinance.download", side_effect=_boom)`).
    monkeypatch.setattr(yfinance, "download", lambda *args, **kwargs: pd.DataFrame())
    monkeypatch.setattr(yfinance, "Ticker", _OfflineTicker)


@pytest.fixture
def mock_news_off(monkeypatch):
    """Stub macro_context news fetch to no headlines (non-fatal failure simulation).

    It used to patch a `_fetch_ticker_news` that no longer exists inside an
    `except AttributeError: pass`, so it silently did nothing; a missing
    target now fails loudly.
    """
    import macro_context

    monkeypatch.setattr(macro_context, "get_position_headlines", lambda *a, **k: {})


@pytest.fixture
def mock_bars(monkeypatch):
    """
    Patch yf_session.cached_download (+ consumer references) to return seeded bars.

    Tests assign holder.bars[ticker] = pd.DataFrame(...) with at least 'Close', 'High',
    'Low', 'Open', 'Volume' columns. Returns the holder. Period argument is ignored
    by default — tests that need period-specific bars can set holder.bars_by_period.
    """
    import pandas as pd

    holder = MagicMock()
    holder.bars = {}
    holder.bars_by_period = {}  # {(ticker, period): df}
    holder.calls: list[tuple] = []

    def _fetch(tickers, period: str = "1y", **kwargs):
        ticker = tickers if isinstance(tickers, str) else tickers[0]
        holder.calls.append((ticker, period))
        df = holder.bars_by_period.get((ticker, period))
        if df is None:
            df = holder.bars.get(ticker)
        return df.copy() if df is not None else pd.DataFrame()

    targets = [
        "yf_session.cached_download",
        "stock_scorer.cached_download",
        "stock_discovery.cached_download",
    ]
    patches = []
    for tgt in targets:
        try:
            p = patch(tgt, side_effect=_fetch)
            p.start()
            patches.append(p)
        except (AttributeError, ModuleNotFoundError):
            pass
    yield holder
    for p in patches:
        p.stop()


@pytest.fixture
def mock_info_prewarm(monkeypatch):
    """
    Patch stock_discovery.prewarm_info_for_tickers to return seeded .info dicts.

    Tests assign holder.info[ticker] = {"sector": ..., "marketCap": ..., ...}.
    """
    holder = MagicMock()
    holder.info = {}

    def _prewarm(tickers, *args, **kwargs):
        return {t: holder.info.get(t, {}) for t in tickers}

    # Patch at all consumer reference points
    targets = [
        "stock_discovery.prewarm_info_for_tickers",
        "unified_analysis.prewarm_info_for_tickers",
    ]
    patches = []
    for tgt in targets:
        try:
            p = patch(tgt, side_effect=_prewarm)
            p.start()
            patches.append(p)
        except (AttributeError, ModuleNotFoundError):
            pass
    yield holder
    for p in patches:
        p.stop()


def make_bars_df(closes: list[float], start_date: str = "2026-01-01") -> "pd.DataFrame":
    """
    Helper: build a DataFrame of OHLCV bars from a list of closing prices.

    Used by tests to seed mock_bars. Open/High/Low/Volume are derived deterministically
    from Close so the scorer's calculations don't div-by-zero.
    """
    import pandas as pd

    n = len(closes)
    dates = pd.date_range(start=start_date, periods=n, freq="B")
    return pd.DataFrame(
        {
            "Open": [c * 0.99 for c in closes],
            "High": [c * 1.02 for c in closes],
            "Low": [c * 0.97 for c in closes],
            "Close": closes,
            "Volume": [1_000_000] * n,
        },
        index=dates,
    )


@pytest.fixture(autouse=True)
def _preservation_inactive_by_default(monkeypatch):
    """Allocation/execute tests exercise trade logic, not the global capital-
    preservation drawdown state. That state (audit 4.1 is now ENFORCED) would
    otherwise halt buys whenever the machine's live books are in a drawdown,
    making the ai-driven suite depend on live P&L. Default preservation →
    inactive; tests that assert the halt call _validate_allocation directly with
    explicit flags."""
    import capital_preservation
    from types import SimpleNamespace
    inactive = SimpleNamespace(active=False, halt_new_buys=False,
                               position_size_multiplier=1.0, triggers=[],
                               stop_loss_tightening_pct=0.0)
    monkeypatch.setattr(capital_preservation, "get_preservation_status",
                        lambda *a, **k: inactive)


@pytest.fixture(autouse=True)
def _market_open_by_default(monkeypatch):
    """Execute tests exercise fill logic, not the wall clock. The market-status
    gate (audit 0.1) would otherwise block execution whenever the suite runs
    outside 9:30–16:00 ET, making the whole integration suite time-of-day
    flaky. Default market_status → OPEN; tests that assert the gate patch it
    themselves. Patched at the definition site (data_freshness) AND at the
    call site's import (unified_analysis imports it lazily, so definition-site
    patch is what binds)."""
    import data_freshness
    monkeypatch.setattr(data_freshness, "market_status", lambda *a, **k: "OPEN")
    monkeypatch.setattr(
        data_freshness,
        "execution_window",
        lambda *a, **k: {
            "allowed": True,
            "market_status": "OPEN",
            "requires_extended_quote": False,
            "message": "Regular-hours execution is available.",
        },
    )


@pytest.fixture(autouse=True)
def _no_real_anthropic_key(monkeypatch):
    """
    Guard against accidental real API calls if a test forgets to use mock_anthropic.
    Forces ANTHROPIC_API_KEY="" so get_ai_client() returns None and the code path
    falls through to mechanical handling rather than hitting the real API.
    Tests that need an AI client must use the mock_anthropic fixture, which patches
    get_ai_client directly and bypasses this.
    """
    if not os.environ.get("INTEGRATION_TEST_ALLOW_REAL_API"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")


@pytest.fixture(autouse=True)
def _bypass_validate_portfolio_id_for_test_portfolios():
    """
    Allow tests that hit the FastAPI app via TestClient to use the
    `_test_pipeline_<hex>` portfolios created by seed_portfolio — those
    aren't in the global registry, so validate_portfolio_id would 404.

    For test-prefixed IDs, return the id unchanged. For everything else,
    fall through to the real registry check.
    """
    from api.main import app
    from api import deps as api_deps

    real = api_deps.validate_portfolio_id

    def _bypass(portfolio_id: str = "") -> str:
        if portfolio_id.startswith("_test_pipeline_"):
            return portfolio_id
        return real(portfolio_id)

    app.dependency_overrides[api_deps.validate_portfolio_id] = _bypass
    try:
        yield
    finally:
        app.dependency_overrides.pop(api_deps.validate_portfolio_id, None)
