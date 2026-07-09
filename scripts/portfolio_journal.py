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
    content = str(target["content"]).strip()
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


def write_journal(portfolio_id: str, content: str, source: str = "ai_allocator") -> bool:
    """Replace the journal (atomic) and append the version to history.

    Returns True on write, False when content is empty/whitespace (an empty
    update is treated as "no update", never as "erase the journal" — a
    truncated or lazy response must not destroy accumulated memory).
    """
    content = (content or "").strip()
    if not content:
        return False
    if len(content) > MAX_JOURNAL_CHARS:
        content = content[:MAX_JOURNAL_CHARS] + "\n\n[truncated at cap]"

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
