"""Runs execute_approved_actions and records everything it does, for byte comparison.

This is the "same inputs give byte-identical books" check behind review phase 10
(docs/review/2026-11-stage2-decisions.md section 3). One run of one scenario
(execute_scenarios.py) produces one text document holding:

- ``files``: every file under the isolated data tree that the run added, changed
  or removed, with its full contents, plus the list of files left untouched;
- ``result`` and ``raised``: the returned dict, or the exception that escaped;
- ``stdout`` and ``logs``: what the operator's terminal and the log would show;
- ``calls``: every network call, lock step and book write, in order, each with
  the lock depth it ran at and a hash of the three book files at that moment.
  This is what pins ordering and lock scope. A network call moved inside the
  lock, or a write moved past a guard, changes this list even when the final
  books come out the same.

How little is normalized (the PR lists the same thing):

1. The clock is frozen at a per-scenario instant, not scrubbed afterwards:
   ``datetime.now``, ``date.today`` and ``time.time`` all answer that instant, so
   real timestamps (and the session the real ``market_status`` derives from
   them) stay in the comparison. ``duration_ms`` is therefore always 0.
2. ``uuid4`` answers a counter, so generated IDs stay in the comparison and their
   call order is pinned.
3. The temp directory and the checkout path in text are replaced with ``<TMP>``
   and ``<REPO>``.
4. Logs keep level, logger name and message. Timestamps and tracebacks are
   dropped; a traceback names functions and line numbers, which an extraction
   changes on purpose.
5. The desk ID is fixed, by fixing the seed's random suffix.
6. ``TZ`` is set for the run, so the machine's zone cannot leak into the output.
7. In ``calls``, the tickers for the book-mark fetch are sorted, because the state
   loader builds that list from a set.

Everything outside the function under test stays real where it can run offline:
the book writers, the constraint engine, the evaluation ledger, the journal, the
ledger verifier. Stubbed: Yahoo, Public.com, the post-execute reflection (an LLM
call), the journal's background process, and the regime reader (a process-wide
cache would otherwise leak between tests).
"""
from __future__ import annotations

import base64
import contextlib
import datetime as _dt_module
import hashlib
import io
import json
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import patch
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_DIR = Path(__file__).resolve().parent / "execute_golden"
DESK_ID = "_test_pipeline_golden"

# Wednesday for every weekday session, the Saturday after for the weekend. These
# sit in the past on purpose: backup pruning compares real file mtimes to the
# clock, and a real mtime must never read as older than the frozen "now".
SESSIONS = {
    "OPEN": _dt_module.datetime(2026, 10, 28, 11, 0, tzinfo=ET),
    "OPEN_FIRST_MINUTES": _dt_module.datetime(2026, 10, 28, 9, 35, tzinfo=ET),
    "PRE_MARKET": _dt_module.datetime(2026, 10, 28, 8, 0, tzinfo=ET),
    "AFTER_HOURS": _dt_module.datetime(2026, 10, 28, 17, 0, tzinfo=ET),
    "CLOSED": _dt_module.datetime(2026, 10, 28, 21, 30, tzinfo=ET),
    "WEEKEND": _dt_module.datetime(2026, 10, 31, 12, 0, tzinfo=ET),
}

_REAL_DATETIME = _dt_module.datetime
_REAL_DATE = _dt_module.date
_clock: list[_dt_module.datetime] = []


class _DatetimeMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DATETIME)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, _REAL_DATETIME)


class _DateMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DATE)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, _REAL_DATE)


class FrozenDatetime(_REAL_DATETIME, metaclass=_DatetimeMeta):
    @classmethod
    def now(cls, tz=None):
        if not _clock:
            return _REAL_DATETIME.now(tz)
        moment = _clock[-1].astimezone(tz or ET)
        if tz is None:
            moment = moment.replace(tzinfo=None)
        return cls(moment.year, moment.month, moment.day, moment.hour, moment.minute,
                   moment.second, moment.microsecond, tzinfo=moment.tzinfo)

    @classmethod
    def today(cls):
        return cls.now()

    @classmethod
    def utcnow(cls):
        return cls.now(_dt_module.timezone.utc).replace(tzinfo=None)


class FrozenDate(_REAL_DATE, metaclass=_DateMeta):
    @classmethod
    def today(cls):
        if not _clock:
            return _REAL_DATE.today()
        moment = _clock[-1].astimezone(ET)
        return cls(moment.year, moment.month, moment.day)


def _project_modules():
    roots = (str(REPO_ROOT / "scripts"), str(REPO_ROOT / "api"), str(REPO_ROOT / "tests"))
    for module in list(sys.modules.values()):
        source = getattr(module, "__file__", None) or ""
        if source.startswith(roots):
            yield module


@contextmanager
def frozen_clock(instant: _dt_module.datetime):
    """Freeze the clock everywhere the project reads it, then put it all back.

    Also sweeps modules first imported during the run, so nothing keeps a frozen
    class after this returns.
    """
    uuid_counter = {"n": 0}

    def _uuid4():
        uuid_counter["n"] += 1
        return uuid.UUID(f"{uuid_counter['n']:08x}-0000-4000-8000-000000000000")

    real_time, real_uuid4, real_tz = time.time, uuid.uuid4, os.environ.get("TZ")
    _clock.append(instant)
    _dt_module.datetime = FrozenDatetime
    _dt_module.date = FrozenDate
    time.time = lambda: instant.timestamp()
    uuid.uuid4 = _uuid4
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    for module in _project_modules():
        if getattr(module, "datetime", None) is _REAL_DATETIME:
            module.datetime = FrozenDatetime
        if getattr(module, "date", None) is _REAL_DATE:
            module.date = FrozenDate
    try:
        yield
    finally:
        _clock.pop()
        _dt_module.datetime = _REAL_DATETIME
        _dt_module.date = _REAL_DATE
        time.time = real_time
        uuid.uuid4 = real_uuid4
        if real_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = real_tz
        time.tzset()
        for module in _project_modules():
            if getattr(module, "datetime", None) is FrozenDatetime:
                module.datetime = _REAL_DATETIME
            if getattr(module, "date", None) is FrozenDate:
                module.date = _REAL_DATE


class _CaptureLogs(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(f"{record.levelname} {record.name}: {record.getMessage()}")


@dataclass
class Scenario:
    """One desk, one set of market answers, one call (or more) to the function."""

    name: str
    must_show: tuple = ()          # text the document must contain: the scenario hit its path
    session: str = "OPEN"
    starting_capital: float = 100_000.0
    config: dict = field(default_factory=dict)
    holdings: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    approved: list = field(default_factory=list)
    modified: list = field(default_factory=list)
    rejected: list | None = None
    allow_closed: bool = False
    analysis: dict = field(default_factory=dict)   # extra analysis_result keys
    trace_id: str | None = "trace-golden"
    trace_file: bool = True        # seed the decision-trace file execute attaches to
    evaluation_seed: bool = True   # seed the cycle's opening evidence, as analyze would
    portfolio_id_argument: bool = True
    yahoo: dict = field(default_factory=dict)      # ticker -> fill price; absent = no answer
    prev: dict = field(default_factory=dict)       # ticker -> prior close; default = yahoo
    marks: dict = field(default_factory=dict)      # ticker -> book mark under the lock
    public: dict = field(default_factory=dict)
    public_configured: bool = True
    extended: dict = field(default_factory=dict)   # ticker -> (price, iso time)
    observed: dict = field(default_factory=dict)   # ticker -> (price, iso time)
    daily_filter: bool = False     # apply the 0.5x-2x bad-data filter inside the Yahoo stub
    info: dict = field(default_factory=dict)       # ticker -> company info
    heat: dict = field(default_factory=dict)       # ticker -> ApeWisdom rank
    faults: dict = field(default_factory=dict)     # seam name -> (exception, nth call or None)
    constraints_pass_through: bool = False         # reach the backstops behind the engine
    missing_entry_columns: bool = False            # a broken deploy of entry_signals
    state_lacks_columns: tuple = ()                # ledger columns the loaded state does not have
    prepare: Callable | None = None                # edits the seeded desk before the call
    then: dict | None = None       # a second call: field overrides, carrying retry progress


class _Recorder:
    def __init__(self, scenario: Scenario, desk_dir: Path):
        self.scenario = scenario
        self.desk_dir = desk_dir
        self.calls: list[str] = []
        self.lock_depth = 0
        self.atomic_depth = 0
        self.seen: dict[str, int] = {}

    def _books(self) -> str:
        digest = hashlib.sha1()
        for name in ("transactions.csv", "positions.csv", "daily_snapshots.csv"):
            path = self.desk_dir / name
            digest.update(path.read_bytes() if path.exists() else b"<absent>")
        return digest.hexdigest()[:10]

    def note(self, name: str, detail: Any = None) -> None:
        line = f"lock={self.lock_depth} atomic={self.atomic_depth} books={self._books()} {name}"
        if detail is not None:
            line += " " + json.dumps(detail, sort_keys=True, default=str, ensure_ascii=False)
        self.calls.append(line)

    def fault(self, name: str) -> None:
        self.seen[name] = self.seen.get(name, 0) + 1
        planned = self.scenario.faults.get(name)
        if not planned:
            return
        exc, nth = planned
        if nth is None or nth == self.seen[name]:
            raise exc


def _tickers(values) -> list:
    return [str(v) for v in (values or [])]


def _action_tickers(actions) -> list:
    return [f"{r.original.action_type} {r.original.ticker}" for r in (actions or [])]


def _install_stubs(rec: _Recorder, scenario_ref: list, monkeypatch) -> None:
    """Stub the outside world and wrap every seam whose order the document pins."""
    import backup_books
    import bayesian_weights  # noqa: F401  (bound at import by unified_analysis)
    import data_files
    import data_freshness
    import decision_trace
    import entry_signals
    import evaluation_runtime
    import execution_alerts
    import journal_finalizer
    import portfolio_constraint_bridge
    import portfolio_lock
    import portfolio_state
    import post_mortem  # noqa: F401
    import price_layer
    import public_quotes
    import recent_trades
    import reflection
    import social_sentiment
    import unified_analysis
    import verify_ledger

    def current() -> Scenario:
        return scenario_ref[0]

    def wrap(module, attr: str, name: str, detail=None):
        real = getattr(module, attr)

        def wrapper(*args, **kwargs):
            rec.note(name, detail(*args, **kwargs) if detail else None)
            rec.fault(name)
            return real(*args, **kwargs)

        monkeypatch.setattr(module, attr, wrapper)

    # ── Market data ────────────────────────────────────────────────────────
    def yahoo_daily(tickers, crash_sink=None, *, use_marks=False):
        s = current()
        source = {**s.yahoo, **s.marks} if use_marks else s.yahoo
        prices = {t: source[t] for t in tickers if t in source}
        prev = {t: s.prev.get(t, source[t]) for t in tickers if t in source}
        today = dict(prices)
        failures = [t for t in tickers if t not in source]
        if s.daily_filter:
            from price_sanity import crash_move_is_plausible
            for t in list(prices):
                ratio = prices[t] / prev[t] if prev[t] else 1.0
                if ratio < 0.5 or ratio > 2.0:
                    if crash_sink is not None and crash_move_is_plausible(ratio):
                        crash_sink[t] = (prices[t], prev[t])
                    del prices[t], prev[t], today[t]
                    failures.append(t)
        return prices, failures, prev, today

    def fill_daily(tickers, crash_sink=None):
        rec.note("yahoo.daily_bars[fill]", {"tickers": _tickers(tickers),
                                           "crash_sink": crash_sink is not None})
        rec.fault("yahoo.daily_bars[fill]")
        return yahoo_daily(tickers, crash_sink)

    def state_daily(tickers, crash_sink=None):
        # Sorted: the state loader builds this list from a set.
        rec.note("yahoo.daily_bars[book marks]", {"tickers": sorted(_tickers(tickers)),
                                                 "crash_sink": crash_sink is not None})
        rec.fault("yahoo.daily_bars[book marks]")
        return yahoo_daily(tickers, crash_sink, use_marks=True)

    def extended(tickers, *, session_status, **_):
        rec.note("yahoo.extended_1m", {"tickers": _tickers(tickers), "session": session_status})
        rec.fault("yahoo.extended_1m")
        s = current()
        found = {t: s.extended[t] for t in tickers if t in s.extended}
        return ({t: v[0] for t, v in found.items()},
                [t for t in tickers if t not in found],
                {t: v[1] for t, v in found.items()})

    def observed(tickers, **_):
        rec.note("yahoo.last_observed_1m", {"tickers": _tickers(tickers)})
        rec.fault("yahoo.last_observed_1m")
        s = current()
        found = {t: s.observed[t] for t in tickers if t in s.observed}
        return ({t: v[0] for t, v in found.items()},
                [t for t in tickers if t not in found],
                {t: v[1] for t, v in found.items()})

    def public_fetch(tickers):
        rec.note("public.quotes", {"tickers": _tickers(tickers)})
        rec.fault("public.quotes")
        s = current()
        return ({t: s.public[t] for t in tickers if t in s.public},
                [t for t in tickers if t not in s.public])

    monkeypatch.setattr(unified_analysis, "fetch_prices_batch", fill_daily)
    monkeypatch.setattr(portfolio_state, "fetch_prices_batch", state_daily)
    monkeypatch.setattr(price_layer, "fetch_prices_batch", state_daily)
    monkeypatch.setattr(unified_analysis, "fetch_extended_hours_prices", extended)
    monkeypatch.setattr(unified_analysis, "fetch_last_observed_prices", observed)
    monkeypatch.setattr(public_quotes, "fetch_live_quotes", public_fetch)
    monkeypatch.setattr(public_quotes, "is_configured", lambda: current().public_configured)

    # fetch_buy_facts runs its threads for real; only the answers are canned.
    def company_info(ticker):
        s = current()
        if ticker not in s.info:
            return {}
        return dict(s.info[ticker])

    monkeypatch.setattr(price_layer, "company_info", company_info)
    monkeypatch.setattr(social_sentiment, "fetch_ape_rank_map",
                        lambda: dict(current().heat))
    if rec.scenario.heat:
        monkeypatch.delenv("DISABLE_SOCIAL", raising=False)
    if rec.scenario.missing_entry_columns:
        monkeypatch.delattr(entry_signals, "entry_columns")

    # ── The real session rules, driven by the frozen clock ─────────────────
    from fixtures.execute_real_seams import REAL_EXECUTION_WINDOW, REAL_MARKET_STATUS

    def market_status(now=None):
        rec.fault("market_status")
        return REAL_MARKET_STATUS(now)

    monkeypatch.setattr(data_freshness, "market_status", market_status)
    monkeypatch.setattr(data_freshness, "execution_window", REAL_EXECUTION_WINDOW)

    # The book-mark cache is process-wide and keyed by desk and session, and every
    # scenario is the same desk under a frozen clock. Each starts with it empty; a
    # second call in one scenario still sees it, as a real retry within the TTL would.
    monkeypatch.setattr(portfolio_state, "_price_cache", {})

    # A fixed regime: the real reader keeps a process-wide cache, which would let
    # another test's run change this one's document.
    monkeypatch.setattr(portfolio_state, "_get_cached_regime_analysis",
                        lambda config: SimpleNamespace(regime=_bull()))
    # Likewise a fixed Trend view: post-execute reflection tags new lessons
    # with the current Trend (regime.pm_view: trend_weather, the default).
    monkeypatch.setattr(portfolio_state, "get_cached_market_view",
                        lambda config=None: _trend_up())

    # ── Lock and rollback scope ────────────────────────────────────────────
    real_lock = portfolio_lock.portfolio_lock

    @contextmanager
    def traced_lock(*args, **kwargs):
        rec.note("lock.wait")
        rec.fault("lock.wait")
        with real_lock(*args, **kwargs):
            rec.lock_depth += 1
            rec.note("lock.held")
            try:
                yield
            finally:
                rec.note("lock.release")
                rec.lock_depth -= 1

    monkeypatch.setattr(portfolio_lock, "portfolio_lock", traced_lock)

    real_atomic = unified_analysis._atomic_state_writes

    @contextmanager
    def traced_atomic(*args, **kwargs):
        rec.note("atomic.enter")
        with real_atomic(*args, **kwargs):
            rec.atomic_depth += 1
            try:
                yield
            finally:
                rec.atomic_depth -= 1
        rec.note("atomic.exit")

    monkeypatch.setattr(unified_analysis, "_atomic_state_writes", traced_atomic)

    # ── Book writes and reads ──────────────────────────────────────────────
    wrap(unified_analysis, "load_portfolio_state", "state.load",
         lambda *a, **k: {"fetch_prices": k.get("fetch_prices")})
    if rec.scenario.state_lacks_columns:
        # The real loader restores every ledger column, so the duplicate guard's
        # handling of a missing one can only be reached from here.
        load = unified_analysis.load_portfolio_state

        def load_without_columns(*args, **kwargs):
            state = load(*args, **kwargs)
            return replace(state, transactions=state.transactions.drop(
                columns=list(current().state_lacks_columns)))

        monkeypatch.setattr(unified_analysis, "load_portfolio_state", load_without_columns)
    wrap(unified_analysis, "save_transactions_batch", "books.save_transactions",
         lambda state, rows: [f"{r['action']} {r['ticker']} {r['shares']}" for r in rows])
    wrap(unified_analysis, "update_position", "books.update_position",
         lambda state, ticker, shares, price, *a, **k: [ticker, shares, price])
    wrap(unified_analysis, "remove_position", "books.remove_position",
         lambda state, ticker, *a, **k: ticker)
    wrap(unified_analysis, "save_positions", "books.save_positions")

    # ── Everything the function reaches through a lazy import ──────────────
    wrap(backup_books, "backup_books", "backup_books")
    wrap(data_files, "load_config", "config.read", lambda pid=None, *a, **k: None)
    wrap(entry_signals, "fetch_buy_facts", "entry_signals.fetch_buy_facts",
         lambda tickers, deadline=None: {"tickers": _tickers(tickers), "deadline": deadline})
    wrap(execution_alerts, "set_alert", "alerts.set",
         lambda pid, kind, lines: {"kind": kind, "lines": [str(x) for x in (lines or [])]})
    wrap(verify_ledger, "verify_portfolio", "verify_ledger")
    wrap(decision_trace, "attach_execute_step", "trace.attach_execute_step",
         lambda **k: {"drops": [f"{d.get('ticker')} {d.get('dropped_at')}" for d in k["step"].drops],
                      "fills": [t.get("ticker") for t in k["step"].transactions_written]})
    wrap(evaluation_runtime, "record_human_decisions", "evaluation.human_decisions")
    wrap(evaluation_runtime, "record_execution", "evaluation.execution")
    wrap(evaluation_runtime, "record_cycle_closed", "evaluation.cycle_closed",
         lambda **k: {"disposition": k.get("disposition"),
                      "decision_origin": k.get("decision_origin")})
    wrap(recent_trades, "get_recent_trade_details", "recent_trades")
    wrap(unified_analysis, "_apply_weight_adjustments", "learning.apply_weights")
    wrap(unified_analysis, "save_post_mortem", "post_mortem.save")
    wrap(unified_analysis, "finalize_cycle_journal", "journal.finalize",
         lambda analysis, pid, **k: {"transactions": len(k.get("transactions") or []),
                                     "drops": len(k.get("drops") or [])})
    wrap(unified_analysis, "_ledger_alert", "alerts.ledger_alert")

    real_analyze_trade = unified_analysis.PostMortemAnalyzer.analyze_trade

    def analyze_trade(self, *args, **kwargs):
        rec.note("post_mortem.analyze", {"avg_cost": kwargs.get("avg_cost")})
        rec.fault("post_mortem.analyze")
        return real_analyze_trade(self, *args, **kwargs)

    monkeypatch.setattr(unified_analysis.PostMortemAnalyzer, "analyze_trade", analyze_trade)

    # ── The two stubs an offline run needs ─────────────────────────────────
    def run_reflection(pid, regime, trades, *a, **k):
        rec.note("reflection.llm", {"regime": regime, "trades": len(trades)})
        rec.fault("reflection.llm")
        return None

    monkeypatch.setattr(reflection, "run_reflection", run_reflection)

    def schedule_pending(pid):
        rec.note("journal.schedule_background")

    monkeypatch.setattr(journal_finalizer, "schedule_pending", schedule_pending)

    real_constraints = portfolio_constraint_bridge.apply_constraints

    def apply_constraints(*args, **kwargs):
        rec.note("constraints.apply", {"actions": _action_tickers(kwargs.get("actions")),
                                       "execution_recheck": kwargs.get("execution_recheck")})
        rec.fault("constraints.apply")
        if current().constraints_pass_through:
            return SimpleNamespace(drops=[], report=SimpleNamespace(decisions=[]),
                                   actions=list(kwargs.get("actions") or []))
        return real_constraints(*args, **kwargs)

    monkeypatch.setattr(portfolio_constraint_bridge, "apply_constraints", apply_constraints)


def _bull():
    from market_regime import MarketRegime
    return MarketRegime.BULL


def _trend_up():
    from market_trend import MarketView
    return MarketView(symbol="^RUT", status="OK", trend="UP", weather="NORMAL")


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = path.read_bytes()
    return out


def _text_or_b64(raw: bytes):
    try:
        return raw.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return {"base64": base64.b64encode(raw).decode("ascii")}


def _plain(value):
    """The JSON shape of a result, keeping every value visible."""
    return json.loads(json.dumps(value, default=str, sort_keys=True))


def _analysis_for(s: Scenario) -> dict:
    analysis = {"approved": deepcopy(s.approved), "modified": deepcopy(s.modified),
                "ai_mode": "claude", "regime": "BULL",
                "portfolio_context": {"sector_map": {}}}
    if s.trace_id:
        analysis["trace_id"] = s.trace_id
    analysis.update(deepcopy(s.analysis))
    return analysis


def _seed_evaluation_cycle(s: Scenario, instant: _dt_module.datetime) -> None:
    """Write what analyze writes before execute, so execute's evidence is accepted.

    The ledger refuses execution facts for a cycle that never opened. Without this
    the run would only ever freeze that refusal.
    """
    import evaluation_runtime as runtime

    from portfolio_state import load_portfolio_state

    at = instant.isoformat()
    state = load_portfolio_state(fetch_prices=False, portfolio_id=DESK_ID)
    allocation: dict = {"allocation_plan": [], "sells": []}
    accepted = []
    for reviewed in s.approved + s.modified:
        original = reviewed["original"]
        if not original.get("proposal_id"):
            continue
        key = "sells" if original["action_type"] == "SELL" else "allocation_plan"
        allocation[key].append({"_proposal_id": original["proposal_id"],
                                "ticker": original["ticker"], "shares": original["shares"],
                                "price": original["price"]})
        accepted.append(SimpleNamespace(
            original=SimpleNamespace(proposal_id=original["proposal_id"],
                                     shares=original["shares"]),
            modified_shares=reviewed.get("modified_shares"),
        ))
    for vetoed in s.rejected or []:
        key = "sells" if vetoed.get("action_type") == "SELL" else "allocation_plan"
        allocation[key].append({"_proposal_id": vetoed["proposal_id"], "ticker": vetoed["ticker"],
                                "shares": vetoed["shares"], "price": vetoed["price"]})
        accepted.append(SimpleNamespace(
            original=SimpleNamespace(proposal_id=vetoed["proposal_id"], shares=vetoed["shares"]),
            modified_shares=None,
        ))
    buys = [row["ticker"] for row in allocation["allocation_plan"]]
    trace = SimpleNamespace(trace_id=s.trace_id, started_at=at, branch="ai_driven")
    assert runtime.record_cycle_open(state, trace, "full")
    assert runtime.record_board_and_gates(
        portfolio_id=DESK_ID, trace_id=s.trace_id, occurred_at=at, input_tickers=buys,
        scored_candidates=[{"ticker": t, "composite_score": 70, "current_price": 100}
                           for t in buys],
        gate_outcomes=[{"ticker": t, "passed": True, "reason_codes": []} for t in buys],
        survivors=[{"ticker": t, "composite_score": 70} for t in buys],
    )
    assert runtime.record_menu(
        portfolio_id=DESK_ID, trace_id=s.trace_id, occurred_at=at,
        candidates=[{"ticker": t, "current_price": 100} for t in buys],
    )
    assert runtime.record_model_proposals(
        portfolio_id=DESK_ID, trace_id=s.trace_id, occurred_at=at, allocation_data=allocation,
    )
    assert runtime.record_validator_decisions(
        portfolio_id=DESK_ID, trace_id=s.trace_id, occurred_at=at, allocation_data=allocation,
        accepted_actions=accepted,
    )


def run_scenario(scenario: Scenario, *, seed_portfolio, tmp_path: Path, monkeypatch) -> dict:
    """Run one scenario in this test's isolated tree; return its document."""
    import backup_books  # noqa: F401
    import unified_analysis

    instant = SESSIONS[scenario.session]
    with frozen_clock(instant):
        with patch("fixtures.seed_portfolio.secrets.token_hex", lambda n: "golden"):
            sp = seed_portfolio(
                starting_capital=scenario.starting_capital,
                config_overrides=scenario.config,
                positions=deepcopy(scenario.holdings),
                transactions=deepcopy(scenario.transactions),
            )
        assert sp.portfolio_id == DESK_ID
        if scenario.prepare:
            scenario.prepare(sp)
        if scenario.trace_id and scenario.trace_file:
            decisions = sp.portfolio_dir / "decisions"
            decisions.mkdir(exist_ok=True)
            (decisions / f"{scenario.trace_id}.json").write_text(json.dumps({
                "trace_id": scenario.trace_id, "portfolio_id": DESK_ID,
            }))
        if scenario.trace_id and scenario.evaluation_seed:
            _seed_evaluation_cycle(scenario, instant)
        before = _tree(tmp_path)

        scenario_ref = [scenario]
        rec = _Recorder(scenario, sp.portfolio_dir)
        logs = _CaptureLogs()
        stdout = io.StringIO()
        root_logger = logging.getLogger()
        root_logger.addHandler(logs)
        runs: list[dict] = []
        with monkeypatch.context() as patched:
            _install_stubs(rec, scenario_ref, patched)
            analysis = _analysis_for(scenario)
            call_kwargs = {"allow_closed": scenario.allow_closed}
            if scenario.rejected is not None:
                call_kwargs["user_rejected_proposals"] = deepcopy(scenario.rejected)
            pid_arg = DESK_ID if scenario.portfolio_id_argument else None
            try:
                with contextlib.redirect_stdout(stdout):
                    while True:
                        analysis_in = json.dumps(analysis, sort_keys=True, default=str)
                        rec.seen.clear()
                        try:
                            result = unified_analysis.execute_approved_actions(
                                analysis, portfolio_id=pid_arg, **call_kwargs)
                            runs.append({"result": _plain(result)})
                        except Exception as exc:
                            result = None
                            runs.append({"raised": f"{type(exc).__name__}: {exc}"})
                        runs[-1]["analysis_argument_changed"] = (
                            json.dumps(analysis, sort_keys=True, default=str) != analysis_in
                        )
                        current = scenario_ref[0]
                        if current.then is None:
                            break
                        # Carry the handoff analysis_service would persist in the slot.
                        overrides = dict(current.then)
                        next_scenario = Scenario(**{**current.__dict__, **overrides, "then": overrides.get("then")})
                        carry_progress = overrides.get("analysis") is None
                        scenario_ref[0] = next_scenario
                        rec.scenario = next_scenario
                        analysis = _analysis_for(next_scenario)
                        if carry_progress and result and result.get("_execution_progress"):
                            analysis["_execution_progress"] = result["_execution_progress"]
                        call_kwargs["allow_closed"] = next_scenario.allow_closed
            finally:
                root_logger.removeHandler(logs)

        after = _tree(tmp_path)

    tmp_text = str(tmp_path)
    resolved_text = str(tmp_path.resolve())

    def scrub(text: str) -> str:
        return (text.replace(resolved_text, "<TMP>").replace(tmp_text, "<TMP>")
                .replace(str(REPO_ROOT), "<REPO>"))

    return {
        "scenario": scenario.name,
        "session": scenario.session,
        "runs": _scrub_tree(runs, scrub),
        "stdout": [scrub(line) for line in stdout.getvalue().split("\n")],
        "logs": [scrub(line) for line in logs.lines],
        "calls": _scrub_tree(rec.calls, scrub),
        "files_changed": {
            path: _scrub_tree(_text_or_b64(raw), scrub) for path, raw in after.items()
            if before.get(path) != raw
        },
        "files_removed": sorted(set(before) - set(after)),
        "files_untouched": sorted(p for p, raw in after.items() if before.get(p) == raw),
    }


def _scrub_tree(value, scrub):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [_scrub_tree(v, scrub) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_tree(v, scrub) for k, v in value.items()}
    return value


def render(document: dict) -> str:
    """The exact text a golden file holds. Comparison is on this string."""
    return json.dumps(document, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
