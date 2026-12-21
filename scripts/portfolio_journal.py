#!/usr/bin/env python3
"""
Portfolio journal — the PM's persistent memory (P2, 2026-07-05 roadmap).

Before this, every analyze session started from amnesia: Opus-grade judgment
was paid for daily and its continuity erased nightly. The journal is the
living layer on top of the static strategy DNA: Claude reads it at the start
of every allocation session and rewrites it at the end — running thesis,
names it's watching and why, self-observations ("I keep selling winners
early in BULL tapes"), lessons that post-mortems are too structured to hold.

Files (per portfolio):
    journal.md              — current journal (full replacement each session)
    journal_history.jsonl   — append-only audit of every version (ts + text)

The journal is NOT a trade log (the ledger holds truth) and NOT config
(DNA holds strategy). It's working memory.

CONTRACT 2 (2026-07-27) — post-execution reconciliation
-------------------------------------------------------
Contract 1 wrote the journal at the allocator's PARSE step, before validation,
before approval, before execution. 29 of 90 allocator versions on the live book
had no fill within an hour of the write, and `max` 2026-07-24 asserted
"SOLD BRO" in past tense against a zero-approved-action trace. The journal is
read back into the next cycle's prompt, so a phantom fill became the next
session's premise.

Under contract 2, an allocator draft reaches journal.md ONLY through
`commit_journal()`, which requires a reconciled outcome derived from the
transactions the execute path actually wrote. Two independent mechanisms:

  1. `journal_finalizer` rewrites the prose against real fills (model call).
  2. A machine-generated EXECUTION RECORD block is appended unconditionally,
     derived from proposal_id -> transaction matching. It needs no keyword
     detection, so it has no false-positive class.

`write_journal()` survives for portfolio_factory's initial birth entry.
Subsequent trusted factory notes use `append_factory_entry()` so status and
capital events cannot erase the last reconciled machine record.

Journals written before the cutover carry no contract marker and are treated
as LEGACY: their transactional prose is unverified and must never be read back
as fact. Existing journals are never mutated by this module.
"""
import contextlib
import hashlib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# A cycle's id is minted at analyze time as <portfolio>_<YYYYMMDD>_<HHMMSS>_<hex4>
# (decision_trace.new_trace). That timestamp is when the cycle ran, and it is the
# date an entry written from that cycle must carry — no matter how much later a
# deferred drain gets round to committing it.
_TRACE_TS_RE = re.compile(r"_(\d{8})_(\d{6})_[0-9A-Fa-f]+$")


def cycle_time_from_trace_id(trace_id) -> Optional[datetime]:
    """The moment a cycle ran, read off its id; None when the id carries none."""
    m = _TRACE_TS_RE.search(str(trace_id or "").strip())
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def _parse_naive(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def cycle_datetime(trace_id, created_at=None) -> Optional[datetime]:
    """When the cycle ran: the id's timestamp, else the pending record's creation time."""
    return cycle_time_from_trace_id(trace_id) or _parse_naive(created_at)


def _minute(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes")


# Bumped when the journal's trust semantics change. Contract 2 = every
# allocator-authored version is reconciled against real fills before it lands.
JOURNAL_CONTRACT = 2

# Outcome classes. Which of these commit at all is decided by the callers
# (analysis_service / unified_analysis); this module only records them.
OUTCOME_FULL = "FULL"
OUTCOME_PARTIAL = "PARTIAL"
OUTCOME_INTENTIONAL_HOLD = "INTENTIONAL_HOLD"
OUTCOME_VALIDATION_REJECTED = "VALIDATION_REJECTED"
# Survived validation, then produced no transaction anyway — stale-price
# filter, insufficient cash at fill time, share cap, micro-position floor.
# Distinct from VALIDATION_REJECTED because the desk's proposal was SOUND and
# the execution layer dropped it; collapsing the two would teach the PM that
# its reasoning was rejected when the ledger is what refused.
OUTCOME_EXECUTION_DROPPED = "EXECUTION_DROPPED"
OUTCOME_INCUBATING_RESEARCH = "INCUBATING_RESEARCH"

COMMITTABLE_OUTCOMES = frozenset({
    OUTCOME_FULL,
    OUTCOME_PARTIAL,
    OUTCOME_INTENTIONAL_HOLD,
    OUTCOME_VALIDATION_REJECTED,
    OUTCOME_EXECUTION_DROPPED,
    OUTCOME_INCUBATING_RESEARCH,
})


class JournalConflict(Exception):
    """The journal changed under us between reading it and committing.

    Analyze locks are per (portfolio, mode), so `full` and `buys` can finalize
    concurrently. Both would read the same prior journal and the loser's write
    would silently erase the winner's cycle. commit_journal takes a
    portfolio-wide lock and compare-and-swaps on the prior journal's digest.
    """

# ~1.5-2K tokens. Enough for a real thesis + watchlist + lessons; small
# enough that it can't crowd out candidates in the prompt.
MAX_JOURNAL_CHARS = 8000


def _journal_path(portfolio_id: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / "journal.md"


def _history_path(portfolio_id: str) -> Path:
    return DATA_DIR / "portfolios" / portfolio_id / "journal_history.jsonl"


def read_journal(portfolio_id: str) -> Optional[str]:
    """Current journal text, or None if the portfolio has never written one."""
    p = _journal_path(portfolio_id)
    if not p.exists():
        return None
    try:
        text = p.read_text().strip()
        return text or None
    except OSError:
        return None


def journal_lookback(portfolio_id: str, versions_back: int = 3,
                     max_excerpt_chars: int = 600) -> Optional[dict]:
    """An earlier allocator-written journal version, for mechanical thesis grading.

    The accountability loop: the allocator prompt shows the PM what it claimed
    N sessions ago next to what the ledger did since — confident theses stop
    being free. Returns {"ts", "excerpt", "versions_back"} for the allocator
    version `versions_back` before the latest (clamped to the oldest), or None
    when fewer than 2 allocator-written versions exist. Prefers the "## Thesis"
    section — that's the falsifiable part.
    """
    versions = [e for e in _history_entries(portfolio_id)
                if e.get("source") == "ai_allocator" and e.get("content")]
    if len(versions) < 2:
        return None
    idx = max(0, len(versions) - 1 - versions_back)
    target = versions[idx]
    # Strip the ledger stamp: the accountability block grades the PM's OWN
    # thesis, and a system-generated line at the top would crowd the excerpt.
    content = _strip_stamps(str(target["content"]).strip())
    t = content.lower().find("## thesis")
    if t >= 0:
        nxt = content.find("\n## ", t + 3)
        content = (content[t:nxt] if nxt > t else content[t:]).strip()
    excerpt = content[:max_excerpt_chars]
    if len(content) > max_excerpt_chars:
        excerpt += "…"
    # Contract of the GRADED version, not of the current journal. A pre-cutover
    # excerpt may itself contain phantom trade claims, so the accountability
    # block must label it rather than grading the desk against fiction.
    try:
        graded_contract = int(target.get("journal_contract") or 0)
    except (TypeError, ValueError):
        graded_contract = 0
    return {
        # The cycle's date for a deferred entry (see commit_journal), so the
        # accountability block and its "realized since" window start when the
        # thesis was formed, not when a drain got to writing it up.
        "ts": str(target.get("ts") or ""),
        "written_at": str(target.get("written_at") or target.get("ts") or ""),
        "excerpt": excerpt,
        "versions_back": (len(versions) - 1) - idx,
        "journal_contract": graded_contract,
        "legacy": graded_contract < JOURNAL_CONTRACT,
    }


_STAMP_MARKER = "LEDGER AT WRITE TIME"
# A deferred entry carries the book its cycle left behind, captured when the cycle
# executed, not the book on the day a drain finally wrote it up.
_CYCLE_STAMP_MARKER = "LEDGER AT CYCLE TIME"
_STAMP_MARKERS = (_STAMP_MARKER, _CYCLE_STAMP_MARKER)


def _is_stamp_line(line: str) -> bool:
    return any(m in line for m in _STAMP_MARKERS)


def _ledger_facts(portfolio_id: str) -> dict:
    """Ground truth for the stamp, read straight off the books.

    Must never raise — it runs inside every journal write, which runs inside
    every allocation.
    """
    pdir = DATA_DIR / "portfolios" / portfolio_id
    facts = {"positions": 0, "cash": 0.0, "trades": 0, "incubating": False}
    try:
        import pandas as pd
        pos = pdir / "positions.csv"
        if pos.exists():
            facts["positions"] = int(len(pd.read_csv(pos)))
    except Exception:
        pass
    try:
        import pandas as pd
        tx = pdir / "transactions.csv"
        if tx.exists():
            facts["trades"] = int(len(pd.read_csv(tx)))
    except Exception:
        pass
    try:
        from portfolio_state import load_portfolio_state
        facts["cash"] = float(load_portfolio_state(
            fetch_prices=False, portfolio_id=portfolio_id).cash)
    except Exception:
        pass
    try:
        from portfolio_registry import get_portfolio_status
        facts["incubating"] = get_portfolio_status(portfolio_id) == "incubating"
    except Exception:
        pass
    return facts


_BLOCK_BEGIN_RE = re.compile(r"^\s*<!--MCR:BEGIN\s+(.+?)\s*-->\s*$")
_BLOCK_END_RE = re.compile(r"^\s*<!--MCR:END\s+(.+?)\s*-->\s*$")


def _strip_stamps(text: str) -> str:
    """Remove every machine-generated region, including forged ones.

    The PM cannot be allowed to author or carry forward a machine block — it
    rewrites the journal wholesale each session, so a forged one would persist
    and read as system-generated truth. Two forms are stripped:

      * legacy single-line ledger stamps (contract 1)
      * fenced <!--MCR:BEGIN x--> ... <!--MCR:END x--> regions (contract 2)

    An unterminated BEGIN strips only its own marker line — a truncated
    response must not silently delete the rest of the journal.
    """
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = _BLOCK_BEGIN_RE.match(lines[i])
        if m:
            name = m.group(1)
            for j in range(i + 1, len(lines)):
                end = _BLOCK_END_RE.match(lines[j])
                if end and end.group(1) == name:
                    i = j + 1
                    break
            else:
                i += 1  # unterminated: drop the marker only
            continue
        if not _is_stamp_line(lines[i]):
            out.append(lines[i])
        i += 1
    return "\n".join(out).strip()


def _strip_ledger_stamp(text: str) -> str:
    """Remove only the replaceable ledger header from persisted journal text.

    Unlike `_strip_stamps`, this deliberately preserves fenced machine blocks.
    It is only for trusted, already-persisted journal content; allocator-authored
    text must continue through `_strip_stamps` so it cannot forge system truth.
    """
    return "\n".join(
        line for line in (text or "").splitlines()
        if not _is_stamp_line(line)
    ).strip()


def _machine_block(name: str, body_lines: list) -> str:
    """Fence a machine-generated region so `_strip_stamps` can always find it."""
    inner = "\n".join(f"> {ln}" for ln in body_lines)
    return f"<!--MCR:BEGIN {name}-->\n{inner}\n<!--MCR:END {name}-->"


def journal_digest(portfolio_id: str) -> str:
    """Content digest of journal.md — the compare-and-swap token."""
    p = _journal_path(portfolio_id)
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return ""


_LOCK_STALE_SECONDS = 120


@contextlib.contextmanager
def journal_lock(portfolio_id: str, timeout: float = 30.0):
    """Portfolio-wide, cross-process lock for the journal COMMIT only.

    Deliberately narrow. The analyze lock is per (portfolio, mode), so two
    modes finalizing at once would both read the same prior journal and the
    second write would erase the first cycle. This serializes the
    read-verify-write, and nothing else: the finalizer's model call happens
    OUTSIDE it, so a 300s API call can never hold up a trade or another mode.
    """
    d = DATA_DIR / "portfolios" / portfolio_id
    d.mkdir(parents=True, exist_ok=True)
    lock_path = d / ".journal.lock"
    deadline = time.time() + timeout
    fd = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
            except OSError:
                age = 0.0
            if age > _LOCK_STALE_SECONDS:
                # Holder died mid-commit. The commit itself is an atomic
                # tmp+rename, so nothing is half-written; reclaim the lock.
                lock_path.unlink(missing_ok=True)
                continue
            if time.time() >= deadline:
                raise JournalConflict(
                    f"could not acquire journal lock for {portfolio_id} in {timeout}s")
            time.sleep(0.05)
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        fd = None
        yield
    finally:
        if fd is not None:
            os.close(fd)
        lock_path.unlink(missing_ok=True)


# The canonical marker lives INSIDE journal.md, so contract version and
# idempotency survive a failed history append (which is non-fatal by design —
# the journal itself is saved first).
_MARKER_RE = re.compile(r"contract=(\d+)\s+·\s+trace=(\S+)")


def _marker_from_journal(portfolio_id: str) -> dict:
    text = read_journal(portfolio_id) or ""
    m = _MARKER_RE.search(text)
    if not m:
        return {}
    try:
        return {"journal_contract": int(m.group(1)), "trace_id": m.group(2)}
    except (TypeError, ValueError):
        return {}


def render_execution_record(reconciliation: dict, outcome: str,
                            incubating: bool = False,
                            trace_id: str = "",
                            cycle_at: Optional[datetime] = None) -> str:
    """The unspoofable half of the contract: what the ledger actually did.

    Built from proposal_id -> transaction matching, never from prose. Emitted
    unconditionally on every commit — there is no keyword detection here and
    therefore no false-positive class (contrast the 2026-07-2x stop-breach
    keyword guard, which fired on 11/11 denials).
    """
    executed = list((reconciliation or {}).get("executed") or [])
    not_executed = list((reconciliation or {}).get("not_executed") or [])

    # Dated by its cycle. A deferred entry records when it was written too, so a
    # reader can tell a Dec 5 cycle committed on Dec 18 from a same-day one.
    now = datetime.now()
    when = cycle_at or now
    written = (f" · written {_minute(now)}"
               if cycle_at is not None and _minute(cycle_at) != _minute(now) else "")
    body = [
        f"`[EXECUTION RECORD {_minute(when)} · "
        f"contract={JOURNAL_CONTRACT} · trace={trace_id or 'unknown'} · "
        f"outcome={outcome} · {len(executed)} executed / "
        f"{len(executed) + len(not_executed)} proposed{written}]`",
    ]
    if incubating:
        body.append("**RESEARCH — EXECUTION DISABLED (incubating).** This desk "
                    "analyzes only; no proposal here can reach the market.")
    for e in executed:
        body.append(
            f"EXECUTED · {e.get('action')} {e.get('shares')} {e.get('ticker')} "
            f"@ ${_fmt_price(e.get('price'))} · txn={e.get('transaction_id') or '?'} "
            f"· id={e.get('proposal_id') or '?'}"
        )
    for n in not_executed:
        body.append(
            f"NOT EXECUTED · {n.get('action')} {n.get('shares')} {n.get('ticker')} "
            f"· {n.get('reason') or 'no transaction written'} "
            f"· id={n.get('proposal_id') or '?'}"
        )
    if not executed and not not_executed:
        body.append("No actions were proposed this cycle. Nothing executed.")
    elif not executed:
        body.append("NOTHING EXECUTED THIS CYCLE. Every proposal above is "
                    "unfilled; the book did not change.")
    body.append("System-generated from transactions.csv; not the PM's words.")
    return _machine_block("EXECUTION RECORD", body)


def _fmt_price(v) -> str:
    try:
        return f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return "?"


def _usable_book(book) -> Optional[dict]:
    """A cycle-time book captured on a pending record, or None if it can't be trusted.

    Records written before the fix carry the same keys (positions/cash/trades,
    read right after execution), but a test or hand-built record may carry `{}`.
    """
    if not isinstance(book, dict):
        return None
    try:
        return {"positions": int(book["positions"]), "cash": float(book["cash"]),
                "trades": int(book["trades"])}
    except (KeyError, TypeError, ValueError):
        return None


_STAMP_TAIL = ("Proposals are NOT fills — nothing trades until it is approved and "
               "executed. System-generated; not the PM's words.]`")


def render_cycle_stamp(book: dict, at: datetime, written: str,
                       incubating: bool = False) -> str:
    """The stamp for a book captured when a cycle executed (also used by the repair)."""
    gate = (" · EXECUTE DISABLED (incubating: analyze-only until promoted)"
            if incubating else "")
    return (
        f"> `[{_CYCLE_STAMP_MARKER} {_minute(at)}: "
        f"{book['positions']} open position(s) · ${book['cash']:,.2f} cash · "
        f"{book['trades']} trade(s) executed ever{gate}. "
        f"This is the book as the cycle left it, not the book when the entry "
        f"was written ({written}). {_STAMP_TAIL}"
    )


def _ledger_stamp(portfolio_id: str, *, cycle_at: Optional[datetime] = None,
                  book: Optional[dict] = None, book_at=None,
                  incubating: Optional[bool] = None) -> str:
    """The machine ledger header.

    Plain call: the live book, stamped now (unchanged).

    With `cycle_at` (a deferred entry whose cycle ran earlier):
      * a usable captured `book` -> the book as that cycle left it, under the
        CYCLE TIME marker, with the write time recorded alongside;
      * no usable book -> the live book is still shown, but labelled as the
        write-time book and not the cycle's. It is never passed off as the cycle's.
    """
    now = datetime.now()
    captured = _usable_book(book) if cycle_at is not None else None
    if captured is not None:
        return render_cycle_stamp(captured, _parse_naive(book_at) or cycle_at,
                                  _minute(now), bool(incubating))
    f = _ledger_facts(portfolio_id)
    gate = " · EXECUTE DISABLED (incubating: analyze-only until promoted)" if f["incubating"] else ""
    deferred = ""
    if cycle_at is not None:
        deferred = (f"Ledger at write time {now:%Y-%m-%d}; this entry describes cycle "
                    f"{_minute(cycle_at)}, and the book above is not that cycle's. ")
    return (
        f"> `[{_STAMP_MARKER} {_minute(now)}: "
        f"{f['positions']} open position(s) · ${f['cash']:,.2f} cash · "
        f"{f['trades']} trade(s) executed ever{gate}. "
        f"{deferred}{_STAMP_TAIL}"
    )


def write_journal(portfolio_id: str, content: str, source: str = "ai_allocator") -> bool:
    """Replace the journal (atomic) and append the version to history.

    Returns True on write, False when content is empty/whitespace (an empty
    update is treated as "no update", never as "erase the journal" — a
    truncated or lazy response must not destroy accumulated memory).

    FACTORY ENTRY ONLY (contract 2, 2026-07-27). This is the replacement path
    for portfolio_factory's initial birth note, which makes no trade claims.
    Subsequent status/capital notes use `append_factory_entry()`. An allocator
    draft must go through `commit_journal()`, which requires a reconciled
    outcome — see the module docstring for why.

    Every write is stamped with the ledger as it stands at write time.
    """
    content = (content or "").strip()
    if not content:
        return False
    content = _strip_stamps(content)
    if not content:
        return False
    # Reserve room for the stamp so the STORED journal still respects the cap —
    # it is sized to not crowd candidates out of the prompt.
    stamp = _ledger_stamp(portfolio_id)
    budget = MAX_JOURNAL_CHARS - len(stamp) - 2
    if len(content) > budget:
        content = content[:budget] + "\n\n[truncated at cap]"
    # Stamp goes FIRST — it must be read before the narrative it qualifies.
    content = f"{stamp}\n\n{content}"

    p = _journal_path(portfolio_id)
    p.parent.mkdir(parents=True, exist_ok=True)

    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(content + "\n")
        tmp.replace(p)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise

    # Append-only history — every version survives for audit/rollback.
    _append_history(portfolio_id, source=source, content=content)
    return True


def append_factory_entry(portfolio_id: str, entry: str,
                         source: str = "factory") -> bool:
    """Append a trusted factory note without destroying machine truth.

    Status and capital changes operate on the trusted journal already on disk.
    Passing that journal back through `write_journal()` is unsafe because that
    API must strip every machine block from model-authored replacement text.
    This narrow append path refreshes only the ledger header and preserves the
    authoritative EXECUTION RECORD produced by `commit_journal()`.
    """
    entry = (entry or "").strip()
    if not entry:
        return False

    with journal_lock(portfolio_id):
        existing = read_journal(portfolio_id) or ""
        body = _strip_ledger_stamp(existing)

        stamp = _ledger_stamp(portfolio_id)
        budget = MAX_JOURNAL_CHARS - len(stamp) - 2
        content = (body.rstrip() + "\n\n" if body else "") + entry
        if len(content) > budget and body:
            # The lifecycle note itself must survive the cap. Preserve the
            # authoritative record at the front, then trim only journal prose.
            suffix = "\n\n[truncated at cap]"
            record_end = body.find("<!--MCR:END EXECUTION RECORD-->")
            if record_end >= 0:
                record_end += len("<!--MCR:END EXECUTION RECORD-->")
                protected = body[:record_end].rstrip()
                prose = body[record_end:].strip()
            else:
                protected = ""
                prose = body.strip()
            fixed = len(protected) + len(entry) + 4
            prose_budget = budget - fixed - len(suffix)
            if prose_budget >= 0:
                trimmed = prose[:prose_budget].rstrip() + suffix
                pieces = [piece for piece in (protected, trimmed, entry) if piece]
                content = "\n\n".join(pieces)
            else:
                # A pathological machine record can itself exceed the prompt
                # cap. Never corrupt system truth merely to satisfy the cap.
                content = "\n\n".join(
                    piece for piece in (protected, entry) if piece)
        content = f"{stamp}\n\n{content}"

        p = _journal_path(portfolio_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        try:
            tmp.write_text(content + "\n")
            tmp.replace(p)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

        _append_history(portfolio_id, source=source, content=content)
    return True


def _append_history(portfolio_id: str, *, source: str, content: str,
                    extra: Optional[dict] = None) -> None:
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "chars": len(content),
        "content": content,
    }
    if extra:
        entry.update(extra)
    try:
        with _history_path(portfolio_id).open("a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError as e:
        print(f"[journal] history append failed (journal itself saved): {e}")


def _history_entries(portfolio_id: str) -> list:
    hp = _history_path(portfolio_id)
    if not hp.exists():
        return []
    out = []
    try:
        with hp.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return out


def journal_contract(portfolio_id: str) -> int:
    """Contract version of the CURRENT journal.md (0 = legacy / pre-cutover).

    The in-file marker is authoritative: the history append is non-fatal by
    design (the journal is saved first), so history alone cannot be the source
    of contract truth — a failed append would make a reconciled journal read as
    legacy forever. History is the fallback.
    """
    marker = _marker_from_journal(portfolio_id)
    if marker.get("journal_contract"):
        return int(marker["journal_contract"])
    for entry in reversed(_history_entries(portfolio_id)):
        try:
            return int(entry.get("journal_contract") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def is_legacy_journal(portfolio_id: str) -> bool:
    """True when journal.md predates reconciliation.

    A legacy journal may assert trades that never executed — 29 of 90 live
    allocator versions had no fill within an hour. Callers must NOT read its
    transactional prose as fact.
    """
    return journal_contract(portfolio_id) < JOURNAL_CONTRACT


def already_committed(portfolio_id: str, trace_id: str) -> bool:
    """Idempotency probe — has this trace already produced a committed version?

    Checks the in-file marker as well as history: a non-fatal history-append
    failure must not make a committed cycle look uncommitted and get finalized
    (and re-billed) a second time.
    """
    if not trace_id:
        return False
    if _marker_from_journal(portfolio_id).get("trace_id") == trace_id:
        return True
    return any(e.get("trace_id") == trace_id for e in _history_entries(portfolio_id))


def commit_journal(portfolio_id: str, content: str, outcome: str, *,
                   trace_id: str, reconciliation: Optional[dict] = None,
                   incubating: bool = False,
                   expected_digest: Optional[str] = None,
                   source: str = "ai_allocator",
                   cycle_at: Optional[datetime] = None,
                   book: Optional[dict] = None,
                   book_at=None) -> bool:
    """The ONLY path from an allocator draft to journal.md (contract 2).

    Unlike `write_journal`, this cannot be called without an outcome and a
    reconciliation derived from real fills. The EXECUTION RECORD is appended
    unconditionally, so even if the prose is wrong the reader gets ground truth
    attached to it.

    Idempotent on `trace_id`: a second call for the same cycle is a no-op, which
    is what makes the recovery-retry path safe to run repeatedly.

    `expected_digest` is a compare-and-swap token from `journal_digest()`, taken
    before the (unlocked, slow) model call. If journal.md changed in the
    meantime — another mode finalizing concurrently — this raises
    JournalConflict rather than clobbering that cycle.

    `cycle_at` is for a DEFERRED commit: the entry is dated by the cycle it
    describes (history `ts`, the EXECUTION RECORD time and the ledger stamp), and
    `written_at` records when it actually landed. `book` is the post-trade book
    captured when that cycle executed; without a usable one the stamp says
    plainly that it shows the write-time book. Left None, behaviour is the
    original: stamped now, from the live book.
    """
    if outcome not in COMMITTABLE_OUTCOMES:
        raise ValueError(f"refusing to commit journal with outcome={outcome!r}")

    content = _strip_stamps((content or "").strip())
    if not content:
        return False

    with journal_lock(portfolio_id):
        # Re-check inside the lock: another mode may have committed this very
        # trace while we were waiting.
        if already_committed(portfolio_id, trace_id):
            print(f"  [journal] {trace_id} already committed — no-op")
            return True

        if expected_digest is not None:
            current = journal_digest(portfolio_id)
            if current != expected_digest:
                raise JournalConflict(
                    f"journal.md for {portfolio_id} changed under us "
                    f"(expected {expected_digest[:12] or 'empty'}, "
                    f"found {current[:12] or 'empty'})")

        stamp = _ledger_stamp(portfolio_id, cycle_at=cycle_at, book=book,
                              book_at=book_at, incubating=incubating)
        record = render_execution_record(reconciliation or {}, outcome,
                                         incubating=incubating,
                                         trace_id=trace_id, cycle_at=cycle_at)
        header = f"{stamp}\n\n{record}"

        # Reserve room for the header, the blank lines around it, AND the
        # truncation suffix — otherwise a capped journal lands OVER the cap,
        # which is what the cap exists to prevent (it is sized so the journal
        # cannot crowd candidates out of the allocation prompt).
        _suffix = "\n\n[truncated at cap]"
        budget = max(0, MAX_JOURNAL_CHARS - len(header) - len(_suffix) - 4)
        body_text = content
        if len(body_text) > budget:
            body_text = body_text[:budget] + _suffix

        body = f"{header}\n\n{body_text}\n"

        p = _journal_path(portfolio_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        try:
            tmp.write_text(body)
            tmp.replace(p)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

        extra = {
            "journal_contract": JOURNAL_CONTRACT,
            "trace_id": trace_id,
            "outcome": outcome,
        }
        if cycle_at is not None:
            # `ts` is the date every reader (dashboard, accountability lookback,
            # strategy-change check) shows: the cycle's, not the drain's.
            extra.update({
                "ts": cycle_at.isoformat(timespec="seconds"),
                "cycle_at": cycle_at.isoformat(timespec="seconds"),
                "written_at": datetime.now().isoformat(timespec="seconds"),
                "ledger_basis": ("cycle" if _usable_book(book) is not None
                                 else "write_time"),
            })
        _append_history(portfolio_id, source=source, content=body, extra=extra)
    return True
