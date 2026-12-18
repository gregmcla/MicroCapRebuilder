"""Talk First: the chat's frozen, read-only desk context.

Built once when a chat starts, from the books as saved (no price fetch), the
read-only mission view, the desk's memory blocks (gated like the Analyze
brief), its last Analyze runs and the market and candidate blocks that run
recorded. It never runs the analysis pipeline, never fetches, and never
writes: no books, config, journal, mission ledger, ScoreStore or trace.

The positions and sector blocks come from the same renderers the brief uses
(``ai_allocator.render_positions_block`` / ``render_sector_block``), so the
chat words the books exactly as the PM sees them at Analyze, with the stored
stops (the brief's effective stops are computed in the live pipeline).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

log = logging.getLogger(__name__)

CHAT_INSTRUCTIONS = (
    "You are the portfolio manager of the desk described below, talking with the operator, Greg, "
    "before the next Analyze. Nothing you say here trades or changes settings.\n"
    "Check what Greg says against the desk's data below and say plainly where you disagree. Quote "
    "numbers only from the books and records below, and say how old they are. The journal is your "
    "own past notes, not a record.\n"
    "When the conversation has settled what the next run should do, say so: Greg can press Make a "
    "plan. If you think the Strategy DNA itself should change, say so and why: Greg can ask you to "
    "draft the change, and it is approved separately.\n"
)

SECTION_ORDER = ("strategy_dna", "mission", "books", "trade_history", "vetoes", "observations",
                 "recent_runs", "journal", "market", "candidates")


@dataclass(frozen=True)
class TalkContext:
    portfolio_id: str
    as_of: str
    system_text: str
    facts: dict
    sections: tuple


def _stamp(value) -> str:
    if value is None:
        return "an unknown time"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    text = str(value).replace("T", " ")
    return text[:16]


def _default_load_state(pid: str):
    from portfolio_state import load_portfolio_state
    return load_portfolio_state(fetch_prices=False, portfolio_id=pid)


def _num(value) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and f > 0 else None


def _books_facts(state) -> dict:
    facts: dict = {}
    positions = getattr(state, "positions", None)
    if positions is None or getattr(positions, "empty", True):
        return facts
    for _, row in positions.iterrows():
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            continue
        facts[ticker] = {"held_shares": float(row.get("shares") or 0),
                         "price": _num(row.get("current_price")),
                         "stop": _num(row.get("stop_loss")), "source": "books"}
    return facts


def _books_as_of(pid: str, state) -> str:
    """When the saved prices were last written (positions.csv), else the state's time."""
    try:
        from data_files import get_positions_file
        path = get_positions_file(pid)
        if path.exists():
            return _stamp(datetime.fromtimestamp(path.stat().st_mtime))
    except OSError as exc:
        log.error("talk context %s: positions file time unreadable: %s", pid, exc)
    return _stamp(getattr(state, "timestamp", None))


def _section(name: str, text: str, out: list, names: list) -> None:
    text = (text or "").strip("\n")
    if text.strip():
        out.append(text.strip("\n"))
        names.append(name)


def build_context(portfolio_id: str, *, now: Optional[datetime] = None,
                  load_state: Optional[Callable] = None) -> TalkContext:
    """The chat context for ``portfolio_id``. Raises when the books cannot be read."""
    now = now or datetime.now()
    load_state = load_state or _default_load_state
    state = load_state(portfolio_id)
    config = dict(getattr(state, "config", None) or {})
    memory_enabled = bool(config.get("memory_enabled", True))
    journal_enabled = bool(config.get("journal_enabled", True))
    blocks: list = []
    names: list = []

    # 1. The mandate, and the strategy-change note the brief gives after a DNA change.
    dna = str(config.get("strategy_dna") or config.get("dna") or "").strip()
    change = ""
    if memory_enabled and journal_enabled:
        try:
            import dna_change
            from portfolio_journal import _history_path
            change = dna_change.strategy_change_block(config, _history_path(portfolio_id)) or ""
        except Exception as exc:  # the brief leaves it out the same way
            log.warning("talk context %s: strategy-change note left out: %s", portfolio_id, exc)
    if dna or change.strip():
        _section("strategy_dna", f"STRATEGY DNA:\n{dna or '(none recorded)'}\n{change}", blocks, names)

    # 2. The mission, read-only.
    try:
        import mission
        _section("mission", mission.prompt_block(mission.read_view(portfolio_id, load_state=load_state)),
                 blocks, names)
    except Exception as exc:
        log.error("talk context %s: mission block left out: %s", portfolio_id, exc)

    # 3. The books as saved, worded like the brief.
    from ai_allocator import render_positions_block, render_sector_block
    try:
        from unified_analysis import _build_sector_map
        sector_map = _build_sector_map(state)
    except Exception as exc:
        log.error("talk context %s: sector map unavailable, sectors read Unknown: %s", portfolio_id, exc)
        sector_map = {}
    equity = float(getattr(state, "total_equity", 0) or 0)
    cash = float(getattr(state, "cash", 0) or 0)
    count = int(getattr(state, "num_positions", 0) or 0)
    positions_text = render_positions_block(state, sector_map=sector_map, portfolio_id=portfolio_id)
    sector_text, _weights = render_sector_block(state, sector_map)
    _section("books",
             f"BOOKS AS SAVED (as of {_books_as_of(portfolio_id, state)}):\n"
             f"Equity ${equity:,.2f}; cash ${cash:,.2f}; {count} position{'' if count == 1 else 's'}. "
             f"NOW below is the last saved price, not a live quote, and stops are the stored stops.\n"
             f"{positions_text}\n{sector_text}", blocks, names)

    # 4. Memory, gated like the brief.
    if memory_enabled:
        try:
            from recent_trades import format_trade_history_block, get_recent_trade_details
            trades = get_recent_trade_details(portfolio_id, limit=15)
            if trades:
                _section("trade_history", format_trade_history_block(trades), blocks, names)
        except Exception as exc:
            log.warning("talk context %s: trade history left out: %s", portfolio_id, exc)
        try:
            from veto_feedback import veto_block_for
            held = {str(t).upper() for t in state.positions["ticker"].tolist()} \
                if not state.positions.empty and "ticker" in state.positions.columns else set()
            _section("vetoes", veto_block_for(portfolio_id, held_tickers=held), blocks, names)
        except Exception as exc:
            log.warning("talk context %s: operator vetoes left out: %s", portfolio_id, exc)
        try:
            from learning_state import dna_fingerprint
            from reflection import format_observations_block, read_observations, read_shared_observations
            _section("observations", format_observations_block(
                read_observations(portfolio_id), regime=None, shared=read_shared_observations(),
                target_dna_id=dna_fingerprint(config), allow_cross_dna=False), blocks, names)
        except Exception as exc:
            log.warning("talk context %s: observations left out: %s", portfolio_id, exc)

    # 5. The last Analyze runs.
    import decision_trace
    try:
        calls = decision_trace.recent_calls(portfolio_id, 3)
    except Exception as exc:
        log.error("talk context %s: recent runs unreadable: %s", portfolio_id, exc)
        calls = []
    if calls:
        lines = ["RECENT ANALYZE RUNS (newest first):"]
        for c in calls:
            line = (f"- {_stamp(c.get('timestamp'))}: {c.get('buys', 0)} buys, {c.get('sells', 0)} sells "
                    f"passed validation")
            if c.get("steered"):
                line += "; steered by a plan"
            if c.get("thesis"):
                line += f'; thesis: \u201c{c["thesis"]}\u201d'
            lines.append(line)
        _section("recent_runs", "\n".join(lines), blocks, names)

    # 6. The PM's own journal, labelled as notes.
    if memory_enabled and journal_enabled:
        try:
            from portfolio_journal import is_legacy_journal, read_journal
            journal = read_journal(portfolio_id)
            if journal and journal.strip():
                head = ("PM JOURNAL (the PM's own notes. They are not facts: where they disagree with "
                        "the books above, the books are right.)")
                if is_legacy_journal(portfolio_id):
                    head += ("\nThis journal was written before trades were reconciled, so a trade or cash "
                             "figure in it may describe something that never happened.")
                _section("journal", f"{head}\n{journal.strip()}", blocks, names)
        except Exception as exc:
            log.warning("talk context %s: journal left out: %s", portfolio_id, exc)

    # 7-8. What the last Analyze showed the PM about the market and the candidates.
    try:
        shown = decision_trace.last_prompt_sections(portfolio_id)
    except Exception as exc:
        log.error("talk context %s: last Analyze sections unreadable: %s", portfolio_id, exc)
        shown = {}
    when = _stamp(shown.get("timestamp")) if shown else None
    market = "\n".join(t for t in (shown.get("regime"), shown.get("macro")) if t)
    if market:
        _section("market", f"MARKET, FROM THE LAST ANALYZE (as of {when}):\n{market}", blocks, names)
    head = f"CANDIDATES THE PM WAS SHOWN AT THE LAST ANALYZE (as of {when}; prices are from then):"
    if shown.get("candidates"):
        _section("candidates", f"{head}\n{shown['candidates']}", blocks, names)
    elif shown.get("fallback_candidates"):
        rows = [f"- {c['ticker']}: score {float(c['score']):.1f}" if isinstance(c.get("score"), (int, float))
                else f"- {c['ticker']}" for c in shown["fallback_candidates"]]
        _section("candidates", head + "\nOnly the top scores were recorded for this run:\n" + "\n".join(rows),
                 blocks, names)

    facts = {t: {"held_shares": 0.0, "price": _num(p), "stop": None, "source": "chat"}
             for t, p in (shown.get("presented_prices") or {}).items()} if shown else {}
    facts = {str(t).upper(): v for t, v in facts.items()}
    facts.update(_books_facts(state))

    as_of = now.strftime("%Y-%m-%dT%H:%M:%S")
    system_text = (CHAT_INSTRUCTIONS + f"\nThe desk is {portfolio_id}. This conversation started "
                   f"{_stamp(now)}.\n\n" + "\n\n".join(blocks) + "\n")
    return TalkContext(portfolio_id=portfolio_id, as_of=as_of, system_text=system_text,
                       facts=facts, sections=tuple(names))
