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
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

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
    hp = _history_path(portfolio_id)
    if not hp.exists():
        return None
    versions = []
    try:
        with hp.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("source") == "ai_allocator" and entry.get("content"):
                    versions.append(entry)
    except OSError:
        return None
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
    return {
        "ts": str(target.get("ts") or ""),
        "excerpt": excerpt,
        "versions_back": (len(versions) - 1) - idx,
    }


_STAMP_MARKER = "LEDGER AT WRITE TIME"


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
        cfg = pdir / "config.json"
        if cfg.exists():
            facts["incubating"] = bool(json.loads(cfg.read_text()).get("incubating"))
    except Exception:
        pass
    return facts


def _strip_stamps(text: str) -> str:
    """Remove any stamp lines, including ones the model wrote itself.

    The PM cannot be allowed to author or carry forward a stamp — it rewrites
    the journal wholesale each session, so a forged line would otherwise
    persist and read as system-generated truth.
    """
    return "\n".join(ln for ln in text.splitlines() if _STAMP_MARKER not in ln).strip()


def _ledger_stamp(portfolio_id: str) -> str:
    f = _ledger_facts(portfolio_id)
    gate = " · EXECUTE DISABLED (incubating: analyze-only until promoted)" if f["incubating"] else ""
    return (
        f"> `[{_STAMP_MARKER} {datetime.now().isoformat(timespec='minutes')}: "
        f"{f['positions']} open position(s) · ${f['cash']:,.2f} cash · "
        f"{f['trades']} trade(s) executed ever{gate}. "
        f"Proposals are NOT fills — nothing trades until it is approved and executed. "
        f"System-generated; not the PM's words.]`"
    )


def write_journal(portfolio_id: str, content: str, source: str = "ai_allocator") -> bool:
    """Replace the journal (atomic) and append the version to history.

    Returns True on write, False when content is empty/whitespace (an empty
    update is treated as "no update", never as "erase the journal" — a
    truncated or lazy response must not destroy accumulated memory).

    Every write is stamped with the ledger as it stands at write time. The
    journal is written right after the model's response is parsed — before
    validation, before approval, before execution — so a PM describing its plan
    in the past tense produces a permanent record of trades that never
    happened. maxfork journaled "EXECUTED ... Deployed ~90% ($899k / 8 names)"
    with zero trades on the books, read it back next session, and re-proposed
    bigger. The stamp is mechanical and unspoofable, so the prose can be
    whatever the PM likes while the facts stay attached to it.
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
    try:
        with _history_path(portfolio_id).open("a") as f:
            f.write(json.dumps({
                "ts": datetime.now().isoformat(timespec="seconds"),
                "source": source,
                "chars": len(content),
                "content": content,
            }) + "\n")
    except OSError as e:
        print(f"[journal] history append failed (journal itself saved): {e}")
    return True
