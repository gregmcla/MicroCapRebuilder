#!/usr/bin/env python3
"""
Journal finalization — turn a pre-trade draft into reconciled working memory.

Contract 2 (2026-07-27). The allocator no longer writes journal.md at parse
time; it hands off a DRAFT, which is unverified intent. This module is what
converts that draft into a committed journal, and it only does so against
facts:

    prior journal  +  draft  +  reconciliation(proposal_id -> transaction)
                   +  post-trade ledger        -> finalized journal

Three independent safeguards, in decreasing order of trust:

  1. The EXECUTION RECORD block (rendered in portfolio_journal) is derived
     from transactions.csv and appended unconditionally. No keyword matching,
     so no false-positive class.
  2. The finalizer model rewrites the prose against the reconciliation.
  3. `find_unsupported_execution_claims` mechanically checks the REWRITTEN
     prose for affirmative execution claims about proposals that did not
     execute. One corrective retry, then a deterministic machine-composed
     journal rather than committing prose known to be false.

Why (3) is safe where the 2026-07-2x stop-breach keyword guard was not: that
guard sat on the LIVE SELL PATH and blocked real trades (11/11 false positives,
all on denials like "NOT a stop breach"). This one runs post-execution, on
narrative only. A false positive costs one retry and a less readable — but
still truthful — journal. It can never block a trade or alter the ledger.

Recovery: trades are durable in transactions.csv before this module runs. If
finalization fails afterwards, the cycle's facts are written to
journal_pending/<trace_id>.json and journal.md keeps its prior content.
Retries are strictly oldest-first; see `finalize_pending`.
"""
import json
import logging
import re
from contextvars import ContextVar
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from schema import CLAUDE_MODEL
from llm_provider import (
    OpenAIResponseError,
    call_openai_response,
    get_openai_client,
    normalize_effort,
    normalize_provider,
)
import portfolio_journal as pj

# Journal finalization writes persistent state that feeds later allocation
# decisions, but it is a bounded factual rewrite rather than open-ended PM
# judgment. A desk may therefore select a distinct journal provider/model and
# effort; absent those overrides it inherits the PM route and uses medium.
FINALIZER_EFFORT = "medium"
# Thinking counts against max_tokens. At 8,000 the newer models (Opus 5.5,
# Sonnet 5.5, Fable 5.2) ran out mid-answer and every finalization from late
# October to 2026-12-18 was discarded as incomplete; journals froze for weeks.
MAX_TOKENS = 32000
TIMEOUT_SECONDS = 600.0
# The prompt asks for at most WORD_TARGET words. A longer first draft gets one
# rewrite with its length quoted back; a second draft is accepted up to
# WORD_HARD_LIMIT, so one wordy cycle no longer freezes the journal.
WORD_TARGET = 600
WORD_HARD_LIMIT = 900

# A pending record stops auto-retrying after this many failures and becomes
# eligible for consolidation into a later cycle (see finalize_pending).
MAX_ATTEMPTS = 3

# Before 2026-12-18 every failure recorded this constant instead of a reason, so a
# record whose only error is this text has never told us why it failed, and the
# attempts it burned (the 3-failure cap above) were spent blind. Such a record gets
# a fresh set of attempts the next time it is drained, rather than sitting at the
# cap forever. A failure with a recorded reason still counts toward the cap.
LEGACY_GENERIC_ERRORS = frozenset({"finalization failed"})

# The execute caller writes the per-trace pending record after finalize(False).
# Keep its provider receipt in that same context so concurrent desk calls cannot
# attach one cycle's diagnostic to another cycle's recovery record.
_openai_failure_receipt: ContextVar[tuple[str, str, list[dict]] | None] = ContextVar(
    "journal_openai_failure_receipt", default=None,
)

# Why the most recent finalize() returned False. finalize() keeps its bool
# contract for existing callers; finalize_pending reads this after a False so
# the pending record's last_error names the real cause instead of a constant.
# A ContextVar (like the receipt above) keeps concurrent desks from reading one
# another's reason.
_failure_reason: ContextVar[Optional[str]] = ContextVar(
    "journal_failure_reason", default=None,
)
_REASON_MAX_CHARS = 400


def _set_failure(reason: str) -> None:
    """Record why this finalization failed, bounded and single-line."""
    flat = " ".join(str(reason).split())
    if len(flat) > _REASON_MAX_CHARS:
        flat = flat[:_REASON_MAX_CHARS - 1] + "…"
    _failure_reason.set(flat)


def last_failure_reason() -> Optional[str]:
    """The reason the most recent finalize() in this context returned False."""
    return _failure_reason.get()


def _portfolio_dir(portfolio_id: str) -> Path:
    """Resolved through portfolio_journal, NOT independently.

    A pending record is part of the journal's storage and must always land
    beside journal.md / journal_history.jsonl. Deriving it separately (e.g.
    from MCR_DATA_DIR) silently split the two: portfolio_journal.DATA_DIR is a
    module constant that is not env-aware, so under a test harness that sets
    MCR_DATA_DIR the journal went to one root and its recovery records to
    another. One source of truth avoids the whole class.
    """
    return pj.DATA_DIR / "portfolios" / portfolio_id


def pending_dir(portfolio_id: str) -> Path:
    return _portfolio_dir(portfolio_id) / "journal_pending"


def _archive_dir(portfolio_id: str) -> Path:
    return pending_dir(portfolio_id) / "archive"


# ─── Reconciliation ───────────────────────────────────────────────────────────


def build_reconciliation(claim_set: list, transactions: list,
                         drops: Optional[list] = None) -> dict:
    """Match the cycle's claim set against the transactions execute wrote.

    Matching is by immutable `proposal_id`, assigned at parse time so that
    validation-rejected proposals keep an identity too. Ticker is never used as
    a key — duplicate tickers across actions are real.
    """
    claim_set = list(claim_set or [])
    transactions = list(transactions or [])
    drops = list(drops or [])

    by_id: dict = {}
    for tx in transactions:
        pid = str(tx.get("source_proposal_id") or "").strip()
        if pid:
            by_id[pid] = tx

    from veto_feedback import OPERATOR_PASS_MARKER
    drop_reason: dict = {}
    for d in drops:
        pid = str(d.get("proposal_id") or "").strip()
        if pid:
            # A Pass is for the operator only. The journal record is read back
            # into the PM's prompt, so the proposal reads as plain "not
            # executed" and the operator's choice is not named.
            if str(d.get("dropped_at") or "") == OPERATOR_PASS_MARKER:
                continue
            drop_reason[pid] = str(d.get("dropped_at") or d.get("reason") or "").strip()

    executed, not_executed = [], []
    for c in claim_set:
        pid = str(c.get("proposal_id") or "").strip()
        tx = by_id.get(pid) if pid else None
        if tx:
            executed.append({
                "proposal_id": pid,
                "ticker": c.get("ticker"),
                "action": c.get("action_type"),
                "shares": tx.get("shares"),
                "price": tx.get("price"),
                "transaction_id": tx.get("transaction_id"),
                "exit_reason": c.get("exit_reason"),
            })
        else:
            reason = (c.get("validation_status")
                      or drop_reason.get(pid)
                      or "no transaction written")
            not_executed.append({
                "proposal_id": pid or None,
                "ticker": c.get("ticker"),
                "action": c.get("action_type"),
                "shares": c.get("shares"),
                "reason": reason,
                "exit_reason": c.get("exit_reason"),
            })
    return {"executed": executed, "not_executed": not_executed}


def classify_outcome(claim_set: list, reconciliation: dict,
                     incubating: bool = False) -> str:
    """Outcome class for a RESOLVED cycle.

    Callers decide whether a cycle is resolved at all — operator rejection,
    abandonment and retryable failure never reach this function.
    """
    if incubating:
        return pj.OUTCOME_INCUBATING_RESEARCH
    if not claim_set:
        # The model proposed nothing. Distinct from "proposed and all rejected".
        return pj.OUTCOME_INTENTIONAL_HOLD
    executed = list((reconciliation or {}).get("executed") or [])
    if not executed:
        # Zero fills, but WHY matters to the desk. A proposal carrying no
        # validation_status survived validation and was dropped later (stale
        # price, cash at fill time, share cap, micro-position floor). Telling
        # the PM "validation rejected you" when the execution layer refused
        # would teach it to distrust sound reasoning.
        survived = [c for c in claim_set if not c.get("validation_status")]
        return (pj.OUTCOME_EXECUTION_DROPPED if survived
                else pj.OUTCOME_VALIDATION_REJECTED)
    if len(executed) == len(claim_set):
        return pj.OUTCOME_FULL
    return pj.OUTCOME_PARTIAL


# ─── Prose truthfulness check ─────────────────────────────────────────────────

_EXEC_VERBS = (
    r"sold|bought|purchased|exited|trimmed|added|acquired|closed(?:\s+out)?|"
    r"rotated|deployed|executed|filled|liquidated|opened|entered|took"
)
# Any of these in the same sentence means the sentence is DENYING or QUALIFYING
# the action, not asserting it. The stop-breach guard's fatal omission.
_NEGATIONS = (
    "not ", "n't", "never", "no ", "none", "zero", "rejected", "reject",
    "unexecuted", "unfilled", "did not", "didn't", "failed", "fail",
    "blocked", "phantom", "would have", "will ", "plan", "planned", "intend",
    "intended", "propose", "proposed", "proposal", "pending", "unable",
    "cannot", "can't", "couldn't", "attempt", "if ", "unless", "instead of",
    "rather than", "plans to", "want to", "wanted to", "plan to", "hold",
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")


def find_unsupported_execution_claims(text: str, not_executed: list) -> list:
    """Sentences asserting a fill for a proposal that did not execute.

    Negation-aware by construction: a sentence carrying any denial marker is
    never reported, so "prior sells never executed" and "this was NOT a stop
    breach" do not fire. Returns the offending sentences (for the corrective
    retry prompt), newest concern first.
    """
    if not text or not not_executed:
        return []
    tickers = {str(n.get("ticker") or "").strip().upper()
               for n in not_executed if n.get("ticker")}
    tickers.discard("")
    if not tickers:
        return []

    hits = []
    for raw in _SENTENCE_SPLIT.split(text):
        sentence = raw.strip()
        if not sentence:
            continue
        low = sentence.lower()
        # Machine blocks are ground truth, not PM prose — never flag them.
        if sentence.lstrip().startswith(">") or "MCR:" in sentence:
            continue
        if any(neg in low for neg in _NEGATIONS):
            continue
        if not re.search(rf"\b({_EXEC_VERBS})\b", low):
            continue
        for tk in tickers:
            if re.search(rf"\b{re.escape(tk)}\b", sentence):
                hits.append(sentence)
                break
    return hits


# ─── Prompt ───────────────────────────────────────────────────────────────────


def _ledger_block(ledger: dict) -> str:
    return (
        f"cash=${float(ledger.get('cash') or 0.0):,.2f} · "
        f"open_positions={int(ledger.get('positions') or 0)} · "
        f"total_trades_ever={int(ledger.get('trades') or 0)}"
    )


def _reconciliation_block(rec: dict) -> str:
    lines = []
    for e in (rec.get("executed") or []):
        lines.append(
            f"  EXECUTED    {e.get('action')} {e.get('shares')} {e.get('ticker')} "
            f"@ ${e.get('price')} (proposal {e.get('proposal_id')})"
        )
    for n in (rec.get("not_executed") or []):
        lines.append(
            f"  NOT EXECUTED {n.get('action')} {n.get('shares')} {n.get('ticker')} "
            f"— {n.get('reason')} (proposal {n.get('proposal_id')})"
        )
    return "\n".join(lines) or "  (no proposals this cycle)"


def build_finalization_prompt(*, prior_journal: str, prior_is_legacy: bool,
                              draft: str, reconciliation: dict, ledger: dict,
                              outcome: str, incubating: bool,
                              carried: Optional[list] = None,
                              violations: Optional[list] = None,
                              too_long_words: Optional[int] = None,
                              cycle_at: Optional[datetime] = None) -> str:
    cycle_note = ""
    if cycle_at is not None:
        cycle_note = (
            f"\n## WHEN THIS CYCLE RAN\nThis cycle ran {cycle_at:%Y-%m-%d %H:%M}; "
            f"it is being written up later ({datetime.now():%Y-%m-%d %H:%M}). Date "
            "anything you say about it by the cycle, not by today.\n"
        )
    legacy_note = ""
    if prior_is_legacy:
        legacy_note = (
            "\n!! The PRIOR JOURNAL below predates execution reconciliation. It may "
            "assert trades that never happened — on this book, 29 of 90 journal "
            "versions had no fill within an hour of being written. Treat every "
            "transactional statement in it (a sale, a purchase, a cash balance, a "
            "position count, a reserve) as UNVERIFIED INTENT, never as fact. Do not "
            "carry any such claim forward. Non-transactional content — thesis, "
            "lessons, what you are watching and why — may carry forward as "
            "narrative. All numbers come from the blocks below.\n"
        )

    carried_block = ""
    if carried:
        rows = []
        for c in carried:
            rows.append(f"  cycle {c.get('trace_id')} ({_cycle_label(c)}):")
            rows.append(_reconciliation_block(c.get("reconciliation") or {}))
        carried_block = (
            "\n## EARLIER UNRECONCILED CYCLES (fold these facts in — they never "
            "got written up)\n" + "\n".join(rows) + "\n"
        )

    violation_block = ""
    if violations:
        quoted = "\n".join(f'  - "{v}"' for v in violations)
        violation_block = (
            "\n## CORRECTION REQUIRED\nYour previous draft asserted that these "
            "actions occurred. They did NOT execute:\n" + quoted +
            "\nRewrite so no unexecuted proposal is described as completed. You "
            "may say what you intended and that it did not execute.\n"
        )

    if too_long_words:
        violation_block += (
            f"\n## LENGTH CORRECTION\nYour previous draft was {too_long_words} words. "
            f"The limit is {WORD_TARGET}. Rewrite it at {WORD_TARGET} words or fewer: "
            "keep the live thesis, what you are watching and why, and drop "
            "anything older that no longer bears on the next decision.\n"
        )

    research_note = ""
    if incubating:
        research_note = (
            "\nThis desk is INCUBATING: analyze-only. Execution is structurally "
            "disabled, so nothing you proposed could reach the market. Write this "
            "up as research, not as trading.\n"
        )

    return f"""You are the portfolio manager for `{outcome}` cycle write-up.

Rewrite your working journal so it describes ONLY what actually happened.

## PRIOR JOURNAL (your last committed memory)
{legacy_note}{prior_journal or "(none — this is your first journal)"}

## YOUR PRE-TRADE DRAFT — UNVERIFIED INTENT
This was written BEFORE validation, approval and execution. It describes what
you MEANT to do. It is not evidence that anything happened.

{draft}
{carried_block}
## WHAT THE LEDGER ACTUALLY DID THIS CYCLE
{_reconciliation_block(reconciliation)}

## POST-TRADE LEDGER (authoritative)
{_ledger_block(ledger)}
{research_note}{cycle_note}{violation_block}
## RULES
- Do not narrate purchases, sales, fills, balances or position counts. The machine execution record supplies transactional facts. Write only hypotheses, observations and watch conditions, at most 600 words.
- Past tense ONLY for actions in the EXECUTED list above.
- An action in NOT EXECUTED did not happen. Never write it as completed. If it
  matters, say plainly that you intended it and it did not execute, and why.
- Every position, cash and reserve figure comes from the POST-TRADE LEDGER.
  Do not compute balances from proceeds you did not receive.
- Keep the parts of the prior journal that are still true: thesis, lessons,
  what you are watching. Drop what the ledger contradicts.
- Do not write any line starting with `>` or containing `MCR:` — those regions
  are machine-generated and yours will be stripped.
- Under {pj.MAX_JOURNAL_CHARS - 1500} characters. Markdown with `## Thesis`,
  `## Watching`, `## Lessons`, `## Open questions`.

Return ONLY the journal markdown."""


# ─── Deterministic fallback ───────────────────────────────────────────────────


def compose_deterministic_journal(prior_journal: str, reconciliation: dict,
                                  outcome: str,
                                  prior_is_legacy: bool = False) -> str:
    """A truthful journal with no model call.

    Used when the finalizer is unavailable or returns prose we can prove false.

    `prior_is_legacy` is load-bearing, not cosmetic. A pre-cutover journal was
    written BEFORE execution, so its prose may assert trades that never
    happened — carrying `## Thesis\\nSOLD BRO in full` forward verbatim would
    launder exactly the phantom claim this contract exists to kill, and would
    do it with no model in the loop to catch it. When the prior is legacy we
    carry NOTHING and emit a machine-only journal: less continuity, but every
    sentence is true. Continuity resumes once the desk has one reconciled
    journal to carry forward from.
    """
    n_exec = len((reconciliation or {}).get("executed") or [])
    n_miss = len((reconciliation or {}).get("not_executed") or [])

    if prior_is_legacy:
        return "\n".join([
            "## Cycle note (machine-composed)",
            f"Narrative finalization was unavailable for this cycle "
            f"(outcome {outcome}). {n_exec} proposal(s) executed, {n_miss} did "
            f"not; the EXECUTION RECORD above is the authoritative account.",
            "",
            "The previous journal predates execution reconciliation, so its "
            "prose could not be verified against the ledger and has NOT been "
            "carried forward. Nothing above is inherited from it. Earlier "
            "versions remain in journal_history.jsonl for reference; treat any "
            "trade claim in them as unverified intent.",
        ]).strip()

    keep_heads = ("## thesis", "## watching", "## lessons", "## open questions")
    kept, current = [], None
    for line in (prior_journal or "").splitlines():
        low = line.strip().lower()
        if low.startswith("## "):
            current = low if low in keep_heads else None
            if current:
                kept.append(line)
            continue
        if current:
            kept.append(line)

    header = [
        "## Cycle note (machine-composed)",
        f"Narrative finalization was unavailable for this cycle "
        f"(outcome {outcome}). {n_exec} proposal(s) executed, {n_miss} did not; "
        f"the EXECUTION RECORD above is the authoritative account. Sections "
        f"below are carried forward from the previous (reconciled) journal and "
        f"describe earlier cycles, not this one.",
        "",
    ]
    return "\n".join(header + kept).strip() or "\n".join(header).strip()


# ─── Model call ───────────────────────────────────────────────────────────────


def _call_model(prompt: str, model: str, *, provider: str = "anthropic",
                effort: str = FINALIZER_EFFORT) -> Optional[str]:
    provider = normalize_provider(provider, field="journal_ai_provider")
    effort = normalize_effort(effort, field="journal_ai_effort")
    try:
        if provider == "openai":
            client = get_openai_client()
        else:
            from ai_review import get_ai_client
            client = get_ai_client()
            if client is not None:
                client = client.with_options(max_retries=0)
    except Exception as e:
        print(f"  [journal] no {provider} client for finalization: {e}")
        _set_failure(f"no {provider} client: {type(e).__name__}: {e}")
        return None
    if client is None:
        print(f"  [journal] no {provider} client for finalization")
        _set_failure(f"no {provider} client configured")
        return None
    try:
        if provider == "openai":
            response = call_openai_response(
                client,
                prompt=prompt,
                model=model,
                effort=effort,
                max_output_tokens=MAX_TOKENS,
                timeout=TIMEOUT_SECONDS,
            )
        else:
            create_kwargs = dict(
                model=model,
                max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
                timeout=TIMEOUT_SECONDS,
            )
            if effort in {"low", "medium", "high", "xhigh", "max"}:
                create_kwargs["thinking"] = {
                    "type": "adaptive", "display": "summarized"
                }
                create_kwargs["output_config"] = {"effort": effort}
            from pm_contract import bounded_call
            response = bounded_call(lambda _: client.messages.create(**create_kwargs), TIMEOUT_SECONDS)
    except OpenAIResponseError as e:
        current = _openai_failure_receipt.get()
        if current is not None:
            _openai_failure_receipt.set((
                current[0], current[1], [*current[2], asdict(e.receipt)][-8:],
            ))
        print(f"  [journal] finalization call failed: {e}")
        _set_failure(f"model call failed: {type(e).__name__}: {e}")
        return None
    except Exception as e:
        print(f"  [journal] finalization call failed: {e}")
        _set_failure(f"model call failed: {type(e).__name__}: {e}")
        return None
    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason not in {"end_turn", "completed"}:
        details = getattr(response, "stop_details", None)
        suffix = f" ({details})" if details else ""
        if stop_reason == "refusal":
            reason = f"refused{suffix}"
        else:
            reason = f"model stopped: {stop_reason}{suffix}"
        print(f"  [journal] incomplete/refused response ({reason}); journal unchanged")
        _set_failure(reason)
        return None
    try:
        for block in (response.content or []):
            if getattr(block, "type", None) == "text":
                return block.text
        if response.content:
            text = getattr(response.content[0], "text", "") or None
            if text is None:
                _set_failure("model response had no text block")
            return text
    except Exception as e:
        print(f"  [journal] could not read finalization response: {e}")
        _set_failure(f"unreadable model response: {type(e).__name__}: {e}")
        return None
    _set_failure("model response had no text block")
    return None


def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t.strip()


# ─── Finalize one cycle ───────────────────────────────────────────────────────


def finalize(portfolio_id: str, *, trace_id: str, draft: str,
             reconciliation: dict, outcome: str, ledger: dict,
             incubating: bool = False, config: Optional[dict] = None,
             carried: Optional[list] = None,
             cycle_at: Optional[datetime] = None,
             ledger_at=None) -> bool:
    """Produce and commit the reconciled journal for one cycle.

    `cycle_at` marks a DEFERRED write-up (a drained pending record): the entry is
    dated by the cycle it describes and `ledger` is stamped as that cycle's book.
    A synchronous caller omits it and gets the original write-time stamp.

    Returns True when journal.md was committed (or already had been). False
    means the caller should persist a pending record for retry — trades are
    already durable, so this never rolls anything back.
    """
    _openai_failure_receipt.set((portfolio_id, trace_id, []))
    _failure_reason.set(None)
    if pj.already_committed(portfolio_id, trace_id):
        _openai_failure_receipt.set(None)
        return True
    # A synchronous legacy caller must not bypass older queued cycles.
    predecessors = [r for r in list_pending(portfolio_id) if not pj.already_committed(portfolio_id, str(r.get("trace_id") or ""))]
    allowed = {str(c.get("trace_id")) for c in (carried or [])}
    for pending in predecessors:
        if str(pending.get("trace_id")) == trace_id:
            break
        if str(pending.get("trace_id")) not in allowed:
            _set_failure(f"blocked by older pending {pending.get('trace_id')}")
            return False

    config = config or {}
    if not config.get("journal_enabled", True):
        _set_failure("journal disabled")
        return False
    provider = normalize_provider(
        config.get("journal_ai_provider", config.get("ai_provider", "anthropic")),
        field="journal_ai_provider",
    )
    model = str(
        config.get("journal_ai_model")
        or config.get("ai_model")
        or CLAUDE_MODEL
    ).strip()
    effort = normalize_effort(
        config.get("journal_ai_effort", FINALIZER_EFFORT),
        field="journal_ai_effort",
    )
    if provider == "openai" and not (
        config.get("journal_ai_model") or config.get("ai_model")
    ):
        raise ValueError("OpenAI journal route requires an explicit model")
    not_executed = list((reconciliation or {}).get("not_executed") or [])

    # One CAS retry: if another mode commits between our read and our write,
    # re-read the (now newer) prior journal and finalize against it rather than
    # clobbering that cycle.
    for cas_attempt in (1, 2):
        # Snapshot the prior journal and its digest together, BEFORE the slow
        # model call. The lock is taken only at commit time.
        expected_digest = pj.journal_digest(portfolio_id)
        prior_journal = pj.read_journal(portfolio_id) or ""
        prior_is_legacy = pj.is_legacy_journal(portfolio_id)

        text = None
        violations: list = []
        too_long_words: Optional[int] = None
        for attempt in (1, 2):
            prompt = build_finalization_prompt(
                prior_journal=prior_journal, prior_is_legacy=prior_is_legacy,
                draft=draft, reconciliation=reconciliation, ledger=ledger,
                outcome=outcome, incubating=incubating, carried=carried,
                violations=violations or None, too_long_words=too_long_words,
                cycle_at=cycle_at,
            )
            raw = _call_model(
                prompt, model, provider=provider, effort=effort
            )
            if raw is None:
                if last_failure_reason() is None:
                    _set_failure("model call returned nothing")
                return False
            candidate = _strip_fences(raw)
            if not candidate:
                _set_failure("empty candidate")
                return False
            words = len(candidate.split())
            if words > WORD_TARGET and attempt == 1:
                print(f"  [journal] finalization attempt 1: {words} words, "
                      f"asking for {WORD_TARGET} or fewer")
                too_long_words = words
                violations = []
                continue
            if words > WORD_HARD_LIMIT:
                _set_failure(f"candidate too long: {words} words (limit {WORD_HARD_LIMIT})")
                return False
            too_long_words = None
            violations = find_unsupported_execution_claims(candidate, not_executed)
            if not violations:
                text = candidate
                break
            print(f"  [journal] finalization attempt {attempt}: "
                  f"{len(violations)} unsupported execution claim(s)")

        if text is None:
            # Two passes still asserted a fill that never happened. Committing
            # that prose is exactly the failure this contract exists to prevent.
            print("  [journal] falling back to deterministic composition")
            text = compose_deterministic_journal(
                prior_journal, reconciliation, outcome,
                prior_is_legacy=prior_is_legacy)

        try:
            committed = pj.commit_journal(
                portfolio_id, text, outcome,
                trace_id=trace_id, reconciliation=reconciliation,
                incubating=incubating, expected_digest=expected_digest,
                cycle_at=cycle_at, book=ledger, book_at=ledger_at,
            )
            if committed:
                _openai_failure_receipt.set(None)
            else:
                _set_failure("journal commit declined (empty content)")
            return committed
        except pj.JournalConflict as e:
            if cas_attempt == 2:
                print(f"  [journal] conflict persisted, deferring: {e}")
                _set_failure("journal conflict persisted")
                return False
            print(f"  [journal] {e} — re-finalizing against the newer journal")
    _set_failure("journal conflict persisted")
    return False


# ─── Pending records (per-trace, atomic) ──────────────────────────────────────


def _capture_stamp(payload: dict) -> None:
    """Note when the record's book was read, once, at creation.

    `ledger` is read right after the cycle executes, so "now" is the moment the
    book is as that cycle left it. A retry rewrite must never call this: by then
    "now" is a drain day, and stamping it would pass the drain's clock off as the
    cycle's.
    """
    if payload.get("ledger") and not payload.get("ledger_at"):
        payload["ledger_at"] = datetime.now().isoformat(timespec="seconds")


def write_pending(portfolio_id: str, record: dict, *,
                  capture_stamp: bool = True) -> Optional[Path]:
    """Persist one cycle's facts for retry. One file per trace_id.

    A single shared file would let a second failure clobber the first; each
    trace owns its own path so concurrent failures across modes or desks
    cannot collide.
    """
    trace_id = str(record.get("trace_id") or "").strip()
    if not trace_id:
        return None
    payload = dict(record)
    if capture_stamp:
        _capture_stamp(payload)
    current = _openai_failure_receipt.get()
    if (current is not None and current[0] == portfolio_id
            and current[1] == trace_id and current[2]):
        prior = list(payload.get("openai_failure_receipts") or [])
        payload["openai_failure_receipts"] = (prior + current[2])[-8:]
    d = pending_dir(portfolio_id)
    try:
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{trace_id}.json"
        import uuid
        tmp = p.with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, default=str))
        tmp.replace(p)
        return p
    except OSError as e:
        print(f"  [journal] could not persist pending record: {e}")
        return None
    finally:
        if current is not None and current[0] == portfolio_id and current[1] == trace_id:
            _openai_failure_receipt.set(None)


def list_pending(portfolio_id: str) -> list:
    """Pending records, strictly oldest-first by the cycle's own time.

    Several can drain at once (agenteconomy committed six in one pass); sorting
    by when each cycle ran keeps the journal history in cycle order.
    """
    d = pending_dir(portfolio_id)
    if not d.exists():
        return []
    out = []
    for f in d.glob("*.json"):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        rec["_path"] = str(f)
        out.append(rec)
    out.sort(key=_cycle_sort_key)
    return out


def record_cycle_at(rec: dict) -> Optional[datetime]:
    """When this pending record's cycle ran (id timestamp, else created_at)."""
    return pj.cycle_datetime(rec.get("trace_id"), rec.get("created_at"))


def _cycle_label(rec: dict) -> str:
    at = record_cycle_at(rec)
    return pj._minute(at) if at is not None else str(rec.get("created_at") or "unknown time")


def _cycle_sort_key(rec: dict) -> tuple:
    at = record_cycle_at(rec)
    return (at.isoformat() if at is not None else str(rec.get("created_at") or ""),
            str(rec.get("trace_id") or ""))


def _archive(portfolio_id: str, rec: dict, **extra) -> None:
    path = rec.get("_path")
    try:
        adir = _archive_dir(portfolio_id)
        adir.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in rec.items() if k != "_path"}
        payload.update(extra)
        payload["archived_at"] = datetime.now().isoformat(timespec="seconds")
        (adir / f"{rec.get('trace_id')}.json").write_text(
            json.dumps(payload, indent=2, default=str))
        if path:
            Path(path).unlink(missing_ok=True)
    except OSError as e:
        print(f"  [journal] archive failed for {rec.get('trace_id')}: {e}")


def _is_legacy_generic_failure(rec: dict) -> bool:
    """True when the record's only failure evidence is the pre-reason constant."""
    if rec.get("openai_failure_receipts"):
        return False  # a provider receipt is a real, recorded reason
    err = str(rec.get("last_error") or "").strip().lower().rstrip(".")
    return err in LEGACY_GENERIC_ERRORS


def effective_attempts(rec: dict) -> int:
    """Attempts that count toward MAX_ATTEMPTS.

    Failures that never recorded why are not held against the record: those
    attempts were the generic-message era's, and the cap would otherwise orphan
    the record for good (nothing retries a degraded record on its own).
    """
    if _is_legacy_generic_failure(rec):
        return 0
    try:
        return int(rec.get("attempts") or 0)
    except (TypeError, ValueError):
        return 0


def _is_degraded(rec: dict) -> bool:
    return effective_attempts(rec) >= MAX_ATTEMPTS


def finalize_pending(portfolio_id: str, consolidate_only: bool = False) -> dict:
    """Retry outstanding finalizations, oldest-first.

    Ordering rules — each finalization consumes the prior committed journal, so
    committing a newer cycle while an older one is outstanding would write from
    a stale base and skip a cycle:

      * A record that has NOT exhausted its attempts and fails again STOPS the
        chain. Newer records wait; nothing is skipped ahead of it.
      * A record that HAS exhausted its attempts (degraded) is not allowed to
        deadlock everything behind it. Its narrative is abandoned, but its
        mechanical facts are CARRIED into the next record's finalization and
        appear in that journal. It is archived only once the absorbing commit
        succeeds, so nothing is lost if that also fails.
      * If every outstanding record is degraded there is nothing to absorb them
        yet; they stay pending and surface in the allocator prompt via
        `render_unreconciled_block` until a later cycle folds them in, or an
        operator runs `consolidate_only`.

    `consolidate_only=True` is the explicit operator escape hatch: commit a
    deterministic, machine-composed journal that absorbs every pending record
    with no model call. Always terminates.
    """
    records = list_pending(portfolio_id)
    if not records:
        return {"pending": 0, "committed": 0, "carried": 0, "blocked": None}

    incubating = _read_incubating(portfolio_id)
    config = _read_config(portfolio_id)

    if consolidate_only:
        merged = _merge_reconciliations(records)
        prior = pj.read_journal(portfolio_id) or ""
        outcome = (pj.OUTCOME_PARTIAL if merged["executed"]
                   else pj.OUTCOME_EXECUTION_DROPPED)
        # Legacy prose is never laundered through the escape hatch either.
        text = compose_deterministic_journal(
            prior, merged, outcome,
            prior_is_legacy=pj.is_legacy_journal(portfolio_id))
        trace_id = str(records[-1].get("trace_id"))
        newest = records[-1]
        ok = pj.commit_journal(
            portfolio_id, text, outcome,
            trace_id=trace_id, reconciliation=merged, incubating=incubating,
            cycle_at=record_cycle_at(newest), book=newest.get("ledger"),
            book_at=newest.get("ledger_at"))
        if ok:
            for r in records:
                _archive(portfolio_id, r, consolidated_into=trace_id,
                         resolution="operator_consolidation")
        return {"pending": len(records), "committed": 1 if ok else 0,
                "carried": len(records) - 1 if ok else 0, "blocked": None}

    carried: list = []
    committed = 0
    for rec in records:
        trace_id = str(rec.get("trace_id") or "")

        if pj.already_committed(portfolio_id, trace_id):
            _archive(portfolio_id, rec, resolution="already_committed")
            continue

        if _is_degraded(rec):
            # Abandon its narrative, keep its facts for the next live record.
            carried.append(rec)
            continue

        ok = finalize(
            portfolio_id,
            trace_id=trace_id,
            draft=str(rec.get("draft") or ""),
            reconciliation=rec.get("reconciliation") or {},
            outcome=str(rec.get("outcome") or pj.OUTCOME_PARTIAL),
            ledger=rec.get("ledger") or {},
            incubating=incubating,
            config=config,
            carried=[{k: v for k, v in c.items() if k != "_path"} for c in carried],
            cycle_at=record_cycle_at(rec),
            ledger_at=rec.get("ledger_at"),
        )
        if ok:
            committed += 1
            for c in carried:
                _archive(portfolio_id, c, consolidated_into=trace_id,
                         resolution="consolidated")
            carried = []
            _archive(portfolio_id, rec, resolution="finalized")
            continue

        if _is_legacy_generic_failure(rec):
            # Fresh start for a record that only ever failed blind; keep the old
            # count for the audit trail.
            rec["attempts_before_reasons"] = int(rec.get("attempts") or 0)
        rec["attempts"] = effective_attempts(rec) + 1
        reason = last_failure_reason() or "finalization failed (no reason recorded)"
        rec["last_error"] = reason
        rec["last_attempt_at"] = datetime.now().isoformat(timespec="seconds")
        if rec["attempts"] >= MAX_ATTEMPTS:
            rec["degraded"] = True
        else:
            rec.pop("degraded", None)
        # This line lands in the drain log (journal_pending/drain.log).
        print(f"  [journal] {portfolio_id} {trace_id}: attempt {rec['attempts']}/"
              f"{MAX_ATTEMPTS} failed — {reason}"
              + (" [degraded]" if rec.get("degraded") else ""))
        write_pending(portfolio_id, {k: v for k, v in rec.items() if k != "_path"},
                      capture_stamp=False)
        return {"pending": len(records), "committed": committed,
                "carried": len(carried), "blocked": trace_id}

    return {"pending": len(records), "committed": committed,
            "carried": len(carried), "blocked": None}


def _merge_reconciliations(records: list) -> dict:
    merged = {"executed": [], "not_executed": []}
    for r in records:
        rec = r.get("reconciliation") or {}
        merged["executed"].extend(rec.get("executed") or [])
        merged["not_executed"].extend(rec.get("not_executed") or [])
    return merged


def _read_incubating(portfolio_id: str) -> bool:
    from portfolio_registry import get_portfolio_status
    return get_portfolio_status(portfolio_id) == "incubating"


def _read_config(portfolio_id: str) -> dict:
    try:
        cfg = _portfolio_dir(portfolio_id) / "config.json"
        if cfg.exists():
            return json.loads(cfg.read_text())
    except Exception:
        pass
    return {}


def render_unreconciled_block(portfolio_id: str) -> Optional[str]:
    """Machine-generated facts for cycles whose narrative never got written.

    This is why a failed finalization never blocks trading: the PM still learns
    exactly what filled and what did not, straight from transactions.csv, with
    no model call involved. Only the prose is missing.
    """
    records = list_pending(portfolio_id)
    if not records:
        return None
    lines = [
        f"UNRECONCILED CYCLES: {len(records)} cycle(s) executed but were never "
        f"written up. The facts below come from the ledger, not from a journal.",
    ]
    for rec in records:
        rc = rec.get("reconciliation") or {}
        lines.append(f"— cycle {rec.get('trace_id')} (ran {_cycle_label(rec)}):")
        for e in (rc.get("executed") or []):
            lines.append(f"    EXECUTED {e.get('action')} {e.get('shares')} "
                         f"{e.get('ticker')} @ ${e.get('price')}")
        for n in (rc.get("not_executed") or []):
            lines.append(f"    NOT EXECUTED {n.get('action')} {n.get('shares')} "
                         f"{n.get('ticker')} — {n.get('reason')}")
        if not (rc.get("executed") or rc.get("not_executed")):
            lines.append("    (no proposals)")
    return "\n".join(lines)


def pending_health(portfolio_id: str) -> dict:
    """Surface for `mcr status` / the API — never silently accumulate."""
    records = list_pending(portfolio_id)
    oldest = records[0].get("created_at") if records else None
    return {
        # A desk with the journal off can never drain what it has left; callers
        # that count "work still to do" must not count those records.
        "journal_enabled": bool(_read_config(portfolio_id).get("journal_enabled", True)),
        "pending": len(records),
        "degraded": sum(1 for r in records if _is_degraded(r)),
        "oldest_created_at": oldest,
        "trace_ids": [r.get("trace_id") for r in records],
    }


def enqueue_pending(portfolio_id: str, record: dict) -> bool:
    """Create a recovery record once, atomically, without resetting retry state."""
    import os
    import uuid
    directory = pending_dir(portfolio_id)
    directory.mkdir(parents=True, exist_ok=True)
    record = dict(record)
    _capture_stamp(record)
    path = directory / f"{record['trace_id']}.json"
    temporary = directory / f".{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps(record, indent=2, default=str))
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass
        return True
    finally:
        temporary.unlink(missing_ok=True)


DRAIN_LOG_NAME = "drain.log"
DRAIN_LOG_MAX_BYTES = 1_000_000


def drain_log_path(portfolio_id: str) -> Path:
    """Per-desk log of detached drain workers, beside the pending records."""
    return pending_dir(portfolio_id) / DRAIN_LOG_NAME


def _open_drain_log(portfolio_id: str):
    """Open the desk's drain log for append, rotating once past the size cap.

    Returns None when the log cannot be opened; the caller then falls back to
    discarding output rather than failing the dispatch.
    """
    path = drain_log_path(portfolio_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.stat().st_size > DRAIN_LOG_MAX_BYTES:
                path.replace(path.with_name(path.name + ".1"))
        except FileNotFoundError:
            pass
        return path.open("ab")
    except OSError as e:
        logging.getLogger(__name__).warning(
            "journal drain log unavailable for %s: %s", portfolio_id, e)
        return None


def schedule_pending(portfolio_id: str) -> None:
    """Dispatch durable recovery off the operator path. A per-desk flock serializes it.

    The detached worker's stdout/stderr go to `journal_pending/drain.log` beside
    the records. They used to be discarded, which hid every reason a
    finalization failed. The log lives under the desk's data directory, so it
    works the same under systemd (mcr-api.service) and in development, and the
    child keeps writing after the API process moves on.
    """
    import os
    import subprocess
    import sys
    if not _read_config(portfolio_id).get("journal_enabled", True) or not list_pending(portfolio_id):
        return
    env = dict(os.environ)
    # Preserve the configured data root across the process boundary.
    env["MCR_DATA_DIR"] = str(_portfolio_dir(portfolio_id).parent.parent)
    env["PYTHONUNBUFFERED"] = "1"  # a killed worker must not take its log with it
    log = _open_drain_log(portfolio_id)
    out = log if log is not None else subprocess.DEVNULL
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--drain", portfolio_id, str(pj.DATA_DIR)],
                         stdin=subprocess.DEVNULL, stdout=out,
                         stderr=subprocess.STDOUT if log is not None else subprocess.DEVNULL,
                         start_new_session=True, env=env)
    finally:
        if log is not None:
            log.close()  # the child holds its own copy of the descriptor


def _drain_worker(portfolio_id: str) -> None:
    from hosted_runtime import writer_lease
    with writer_lease():
        _drain_worker_with_lease(portfolio_id)


def _drain_worker_with_lease(portfolio_id: str) -> None:
    import fcntl
    directory = pending_dir(portfolio_id)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        # Pick up cycles enqueued during a slow model call. Failed records
        # wait for a later dispatch; never spin or burn repeated model attempts.
        while True:
            before = {str(r.get("trace_id")) for r in list_pending(portfolio_id)}
            result = finalize_pending(portfolio_id)
            after = {str(r.get("trace_id")) for r in list_pending(portfolio_id)}
            if result.get("blocked") or not (after - before):
                break


if __name__ == "__main__":
    import os
    import sys
    if len(sys.argv) == 4 and sys.argv[1] == "--drain":
        pj.DATA_DIR = Path(sys.argv[3]).resolve()
        print(f"[{datetime.now().isoformat(timespec='seconds')}] "
              f"journal drain start {sys.argv[2]} (pid {os.getpid()})", flush=True)
        try:
            _drain_worker(sys.argv[2])
        finally:
            print(f"[{datetime.now().isoformat(timespec='seconds')}] "
                  f"journal drain end {sys.argv[2]}", flush=True)
