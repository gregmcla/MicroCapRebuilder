#!/usr/bin/env python3
"""
Decision Trace — structured per-analyze-cycle record of every branch in the pipeline.

For each /analyze run, we emit a DecisionTrace containing typed step variants
(RegimeDetectionStep, Layer1RiskStep, AiAllocatorCallStep, etc.) that capture
what the pipeline considered, what it rejected and why, and what it produced.

The trace is the substrate for:
  - The DECISIONS dashboard tab (legible reasoning per trade)
  - Decision diffing (why did Claude flip on AVGO between Tuesday and Thursday?)
  - Position lineage (#17), capital allocator attribution (#14), DNA
    visualization (#16), multi-step planning (#20).

Layout on disk (per portfolio):
  data/portfolios/{id}/decisions/{trace_id}.json   — one file per cycle
  data/portfolios/{id}/decisions/.index.jsonl      — append-only summary line per cycle

`save_trace()` is atomic (tmp + replace). `.index.jsonl` append is locked via
fcntl.flock for safe concurrent writes (cron + manual analyze can interleave).
"""

import fcntl
import json
import time
import uuid
from dataclasses import dataclass, field, asdict, fields
from datetime import datetime
from pathlib import Path
from typing import Optional


# ─── Step variants ───────────────────────────────────────────────────────────
# kw_only=True lets subclasses add required fields after BaseStep's defaulted
# `error` field without ordering pain. Each step is self-describing.

@dataclass(kw_only=True)
class BaseStep:
    step_name: str
    started_at: str           # ISO8601
    duration_ms: int
    error: Optional[str] = None


@dataclass(kw_only=True)
class RegimeDetectionStep(BaseStep):
    benchmark_symbol: str
    regime: str               # "BULL" / "BEAR" / "SIDEWAYS"
    sma_50: float
    sma_200: float
    # Deprecated: always 1.0 (nothing sizes by regime; the multiplier was removed
    # 2026-11). Kept, and still written, so this step stays byte-compatible with
    # v56's loader, which passes every stored field to this class.
    position_size_factor: float
    cache_hit: bool


@dataclass(kw_only=True)
class MarketViewStep(BaseStep):
    """The Trend and Risk-weather view the PM was given (2026-11 redesign).

    ``market_view`` is ``market_trend.MarketView.to_dict()``, health included:
    status, reason, bars used, last bar date, symbol. A step of its own so a
    build that predates it (v56) degrades it to BaseStep and still loads the
    trace. Written only for a desk on the trend view with the regime on.
    """
    market_view: dict


@dataclass(kw_only=True)
class Layer1RiskStep(BaseStep):
    positions_reviewed: int
    flagged: list             # [{ticker, reason, score_drop, ...}]
    not_flagged: list         # ticker list


@dataclass(kw_only=True)
class WatchlistScoringStep(BaseStep):
    total_scored: int
    threshold_applied: float
    top_n_selected: int
    candidates: list          # [{ticker, score, factor_scores, score_delta}, ...]
    # Audit 5.3: on the ai_driven path the min-score threshold is ADVISORY —
    # candidates are shown to the PM as "you may pick any", nothing is filtered
    # (top_n_selected == total_scored). This flag records whether the threshold
    # actually gated anything, so the trace stops implying a filter that a
    # reader would otherwise infer from `threshold_applied`.
    threshold_enforced: bool = False


@dataclass(kw_only=True)
class AiAllocatorPromptStep(BaseStep):
    blocks_included: list     # ["macro", "observations", "factor_scores", ...]
    prompt_char_count: int
    prompt_text: str          # inline (~30KB)
    candidate_count: int
    held_count: int
    # Talk First (2026-12): where the market and candidate blocks sit in
    # prompt_text ({"regime": [start, end], "macro": [...], "candidates": [...]},
    # non-empty blocks only), and each presented candidate's decision price.
    section_spans: Optional[dict] = None
    presented_prices: Optional[dict] = None


@dataclass(kw_only=True)
class AiAllocatorCallStep(BaseStep):
    model: str
    response_char_count: int
    response_token_count: Optional[int]
    finish_reason: str
    raw_response: str          # inline
    attempt: int = 1
    max_tokens: Optional[int] = None
    effort: Optional[str] = None
    schema_version: Optional[str] = None
    prompt_sha256: Optional[str] = None
    counted_input_tokens: Optional[int] = None
    input_token_ceiling: Optional[int] = None
    section_budgets: Optional[dict] = None
    usage: Optional[dict] = None
    request_id: Optional[str] = None
    response_id: Optional[str] = None
    terminal_status: Optional[str] = None
    terminal_reason: Optional[str] = None
    terminal_error: Optional[str] = None
    last_event: Optional[str] = None
    requested_model: Optional[str] = None


@dataclass(kw_only=True)
class AiAllocatorParseStep(BaseStep):
    cleanup_applied: list      # ["stripped_markdown", "removed_trailing_commas", ...]
    parsed_buys: list
    parsed_sells: list
    parsed_trims: list
    parse_error: Optional[str] = None
    # The PM's pre-trade thesis, exactly as written, before validation or
    # execution. This is where an unexecuted draft lives permanently: rejected,
    # abandoned and superseded cycles keep their reasoning here and never reach
    # journal.md. Contract 2, 2026-07-27.
    journal_draft: Optional[str] = None


@dataclass(kw_only=True)
class AiAllocatorValidateStep(BaseStep):
    validations: list          # [{proposal_id, ticker, action_type, accepted, modifications, rejection_reason}]


@dataclass(kw_only=True)
class AiAllocatorFallbackStep(BaseStep):
    """The AI path was bypassed and the run fell back to mechanical sells.

    A first-class step because this is the single most important thing a trace
    can record: the desk did NOT trade on Claude's plan. `reason` carries the
    exception or condition; `mechanical_sells` is how many Layer-1 sells were
    executed in its place (0 on a desk with no positions, which is how this
    surfaces to the operator as a bare "0 proposed").
    """
    reason: str = ""
    mechanical_sells: int = 0


@dataclass(kw_only=True)
class ResultAssembleStep(BaseStep):
    mode_filter: str
    approved_count: int
    modified_count: int
    vetoed_count: int
    micro_position_dropped: list


@dataclass(kw_only=True)
class ExecuteStep(BaseStep):
    proposal_ids_processed: list
    transactions_written: list # [{proposal_id, transaction_id, ticker, action, shares, price}]
    drops: list                # [{proposal_id, ticker, reason, dropped_at}]
    attempts: list = field(default_factory=list)  # immutable per-attempt summaries


# ─── Discriminator registry ──────────────────────────────────────────────────
# Used during JSON (de)serialization since asdict() loses the runtime class.

STEP_REGISTRY: dict[str, type[BaseStep]] = {
    "regime_detection": RegimeDetectionStep,
    "market_view": MarketViewStep,
    "layer1_risk": Layer1RiskStep,
    "watchlist_scoring": WatchlistScoringStep,
    "ai_allocator_prompt": AiAllocatorPromptStep,
    "ai_allocator_call": AiAllocatorCallStep,
    "ai_allocator_parse": AiAllocatorParseStep,
    "ai_allocator_validate": AiAllocatorValidateStep,
    "ai_allocator_fallback": AiAllocatorFallbackStep,
    "result_assemble": ResultAssembleStep,
    "execute": ExecuteStep,
}

# Reverse lookup: class → discriminator key
_CLASS_TO_KEY = {cls: key for key, cls in STEP_REGISTRY.items()}

UNKNOWN_STEP_KEY = "unknown_step"


def _step_type_key(step: BaseStep) -> str:
    """Discriminator for a step, degrading rather than raising.

    This used to be a bare `_CLASS_TO_KEY[type(step)]`. `_alert_ai_bypass`
    recorded the AI fallback with a raw `BaseStep` (not in the registry), so
    serialization raised KeyError and `save_trace` failed — meaning the act of
    recording a fallback destroyed the whole trace, and the forensic record
    vanished on exactly the runs that had already gone wrong (maxfork,
    2026-07-22). A trace is evidence; never lose all of it over one step.
    """
    key = _CLASS_TO_KEY.get(type(step))
    if key:
        return key
    name = type(step).__name__
    print(f"[trace] unregistered step class {name} — recording as {UNKNOWN_STEP_KEY}")
    return UNKNOWN_STEP_KEY


# ─── Trace container ─────────────────────────────────────────────────────────

@dataclass
class DecisionTrace:
    trace_id: str
    portfolio_id: str
    portfolio_name: str
    analyze_mode: str         # "full" / "buys_only" / "sells_only"
    branch: str               # "ai_driven" (the only live branch; "mechanical" reserved)
    started_at: str
    completed_at: str = ""
    duration_ms: int = 0
    steps: list = field(default_factory=list)
    final_summary: dict = field(default_factory=dict)
    config_snapshot: dict = field(default_factory=dict)
    execute_step: Optional[ExecuteStep] = None
    # Talk First: True when an operator plan steered this run (the PM call
    # finished and parsed with the plan in its brief), so scorecards can split
    # steered from unsteered runs.
    steered: bool = False
    operator_plan_id: Optional[str] = None
    _start_time: float = field(default=0.0, repr=False)

    def add_step(self, step: BaseStep) -> None:
        self.steps.append(step)

    def finalize(self) -> None:
        if self._start_time:
            self.duration_ms = int((time.time() - self._start_time) * 1000)
        self.completed_at = datetime.now().isoformat()

    def to_dict(self) -> dict:
        """Serialize with step_type discriminators."""
        out = {
            "trace_id": self.trace_id,
            "portfolio_id": self.portfolio_id,
            "portfolio_name": self.portfolio_name,
            "analyze_mode": self.analyze_mode,
            "branch": self.branch,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_ms": self.duration_ms,
            "final_summary": self.final_summary,
            "config_snapshot": self.config_snapshot,
            "steered": self.steered,
            "operator_plan_id": self.operator_plan_id,
            "steps": [
                {**asdict(s), "step_type": _step_type_key(s)}
                for s in self.steps
            ],
            "execute_step": (
                {**asdict(self.execute_step), "step_type": "execute"}
                if self.execute_step
                else None
            ),
        }
        return out


def new_trace(
    portfolio_id: str,
    portfolio_name: str,
    mode: str,
    branch: str,
    config: dict,
) -> DecisionTrace:
    """Construct a fresh trace; call save_trace() at end of analyze."""
    now = datetime.now()
    trace_id = f"{portfolio_id}_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    return DecisionTrace(
        trace_id=trace_id,
        portfolio_id=portfolio_id,
        portfolio_name=portfolio_name,
        analyze_mode=mode,
        branch=branch,
        started_at=now.isoformat(),
        config_snapshot=_sanitize_config(config),
        _start_time=time.time(),
    )


def _sanitize_config(config: dict) -> dict:
    """Strip secrets from config snapshot (api keys etc.)."""
    out = json.loads(json.dumps(config, default=str))  # deep copy + JSON-safe
    dp = out.get("data_provider", {})
    if "alpha_vantage_api_key" in dp:
        dp["alpha_vantage_api_key"] = "***"
    return out


# ─── Persistence ─────────────────────────────────────────────────────────────

_DATA_DIR = Path(__file__).parent.parent / "data" / "portfolios"


def _decisions_dir(portfolio_id: str) -> Path:
    d = _DATA_DIR / portfolio_id / "decisions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_trace(trace: DecisionTrace) -> Path:
    """Atomic write of trace JSON + append to index. Returns the trace file path."""
    trace.finalize()
    out_dir = _decisions_dir(trace.portfolio_id)
    out_path = out_dir / f"{trace.trace_id}.json"
    tmp_path = out_path.with_suffix(".json.tmp")

    with tmp_path.open("w") as f:
        json.dump(trace.to_dict(), f, indent=2, default=str)
    tmp_path.replace(out_path)

    _append_index(out_dir, trace)
    return out_path


def _append_index(out_dir: Path, trace: DecisionTrace) -> None:
    """Append summary line to .index.jsonl. fcntl-locked for concurrent safety."""
    summary = _index_line(trace)
    index_path = out_dir / ".index.jsonl"
    with index_path.open("a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(json.dumps(summary, default=str) + "\n")
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _index_line(trace: DecisionTrace) -> dict:
    """Build the one-line index summary. Includes proposal_ids and tickers
    so search-by-proposal and search-by-ticker are O(scan_index) not
    O(scan_all_trace_files)."""
    tickers: set[str] = set()
    proposal_ids: list[str] = []

    for s in trace.steps:
        if isinstance(s, WatchlistScoringStep):
            for c in s.candidates:
                t = c.get("ticker")
                if t:
                    tickers.add(t)
        elif isinstance(s, AiAllocatorValidateStep):
            for v in s.validations:
                if v.get("ticker"):
                    tickers.add(v["ticker"])
                if v.get("proposal_id"):
                    proposal_ids.append(v["proposal_id"])
        elif isinstance(s, Layer1RiskStep):
            for f_ in s.flagged:
                if f_.get("ticker"):
                    tickers.add(f_["ticker"])

    if trace.execute_step:
        for txn in trace.execute_step.transactions_written:
            if txn.get("ticker"):
                tickers.add(txn["ticker"])
            if txn.get("proposal_id") and txn["proposal_id"] not in proposal_ids:
                proposal_ids.append(txn["proposal_id"])

    summary = trace.final_summary or {}
    return {
        "trace_id": trace.trace_id,
        "timestamp": trace.started_at,
        "mode": trace.analyze_mode,
        "branch": trace.branch,
        "approved": summary.get("approved", 0),
        "modified": summary.get("modified", 0),
        "vetoed": summary.get("vetoed", 0),
        # False for cycles that predate real modified/vetoed counts (they always read 0).
        "counts_recorded": bool(summary.get("counts_recorded", False)),
        "tickers": sorted(tickers),
        "proposal_ids": proposal_ids,
        "steered": bool(trace.steered),
        "operator_plan_id": trace.operator_plan_id,
    }


# ─── Reads ───────────────────────────────────────────────────────────────────

def load_trace(portfolio_id: str, trace_id: str) -> DecisionTrace:
    """Reconstruct a DecisionTrace from disk."""
    path = _decisions_dir(portfolio_id) / f"{trace_id}.json"
    with path.open() as f:
        data = json.load(f)
    return _trace_from_dict(data)


def _known(cls, d: dict) -> dict:
    """The keys of ``d`` that are dataclass fields of ``cls``.

    A trace written by a newer build may carry fields this build does not
    know (Talk First Phase 2 adds some). They are dropped on read, and stay on
    disk, so a rolled-back build still loads every trace."""
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in d.items() if k in names}


def _step_from_dict(d: dict) -> BaseStep:
    d = dict(d)  # shallow copy so caller's data isn't mutated
    step_type = d.pop("step_type")
    # Symmetric with _step_type_key: an unrecognized step_type (a trace written
    # by a newer build, or the legacy "unknown_step") must not make the whole
    # trace unreadable. Degrade to the base fields and keep the record.
    cls = STEP_REGISTRY.get(step_type)
    if cls is None:
        return BaseStep(**_known(BaseStep, d))
    return cls(**_known(cls, d))


def _trace_from_dict(data: dict) -> DecisionTrace:
    steps_data = data.pop("steps", [])
    execute_data = data.pop("execute_step", None)
    known = _known(DecisionTrace, data)
    known.pop("_start_time", None)  # runtime only; never trusted from disk
    trace = DecisionTrace(**known, _start_time=0.0)
    trace.steps = [_step_from_dict(s) for s in steps_data]
    if execute_data:
        trace.execute_step = _step_from_dict(execute_data)
    return trace


def list_recent(portfolio_id: str, limit: int = 20) -> list[dict]:
    """Tail of .index.jsonl, newest first."""
    index_path = _decisions_dir(portfolio_id) / ".index.jsonl"
    if not index_path.exists():
        return []
    lines = [l for l in index_path.read_text().strip().split("\n") if l]
    out = [json.loads(l) for l in lines[-limit:]]
    return list(reversed(out))


def latest_call(portfolio_id: str) -> dict:
    """The desk's latest full Analyze in a few hundred bytes: when it ran, the
    thesis the PM wrote, and how many buys and sells passed validation. Home
    shows one per desk; loading whole traces (~100 KB each) for a sentence was
    the alternative. Read-only: never creates the decisions directory."""
    calls = recent_calls(portfolio_id, 1)
    return calls[0] if calls else {"trace_id": None}


def _full_mode_rows(portfolio_id: str):
    """Index rows of full-mode runs, newest first."""
    index_path = _DATA_DIR / portfolio_id / "decisions" / ".index.jsonl"
    if not index_path.exists():
        return
    lines = [l for l in index_path.read_text().strip().split("\n") if l]
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (row.get("mode") or "full") != "full":
            continue
        yield row


def recent_calls(portfolio_id: str, limit: int = 3) -> list:
    """The desk's last ``limit`` full Analyze runs, newest first, each as
    ``{"trace_id", "timestamp", "thesis", "buys", "sells", "steered"}``.
    Read-only. A trace that cannot be read keeps its index facts."""
    decisions = _DATA_DIR / portfolio_id / "decisions"
    calls: list = []
    for row in _full_mode_rows(portfolio_id):
        if len(calls) >= limit:
            break
        out = {"trace_id": row.get("trace_id"), "timestamp": row.get("timestamp"),
               "thesis": "", "buys": 0, "sells": 0, "steered": bool(row.get("steered"))}
        calls.append(out)
        try:
            data = json.loads((decisions / f"{row['trace_id']}.json").read_text())
        except (OSError, ValueError, KeyError):
            continue
        for step in data.get("steps", []):
            name = step.get("step_name") or step.get("name")
            if name == "ai_allocator_call" and step.get("raw_response"):
                raw = str(step["raw_response"]).strip()
                if raw.startswith("```"):
                    raw = raw.strip("`").removeprefix("json").strip()
                try:
                    out["thesis"] = str(json.loads(raw).get("portfolio_thesis") or "").strip()
                except (ValueError, AttributeError):
                    pass
            elif name == "ai_allocator_validate":
                for v in step.get("validations") or []:
                    if v.get("accepted") is not True:
                        continue
                    kind = str(v.get("action_type") or "").upper()
                    if kind == "BUY":
                        out["buys"] += 1
                    elif kind == "SELL":
                        out["sells"] += 1
    return calls


def last_prompt_sections(portfolio_id: str) -> dict:
    """What the PM was shown at the desk's newest full Analyze: the recorded
    market and candidate blocks (cut from the prompt by ``section_spans``) and
    each presented candidate's decision price. A trace from before spans were
    recorded gives ``fallback_candidates`` (the scored top 50) and no texts.
    Read-only; ``{}`` when there is no readable full-mode trace."""
    decisions = _DATA_DIR / portfolio_id / "decisions"
    for row in _full_mode_rows(portfolio_id):
        try:
            data = json.loads((decisions / f"{row['trace_id']}.json").read_text())
        except (OSError, ValueError, KeyError):
            continue
        out = {"trace_id": row.get("trace_id"), "timestamp": row.get("timestamp") or data.get("timestamp"),
               "regime": None, "macro": None, "candidates": None,
               "presented_prices": {}, "fallback_candidates": []}
        scored: list = []
        for step in data.get("steps", []):
            name = step.get("step_name") or step.get("name")
            if name == "ai_allocator_prompt":
                text = step.get("prompt_text") or ""
                for key, span in (step.get("section_spans") or {}).items():
                    if key in ("regime", "macro", "candidates") and isinstance(span, list) and len(span) == 2:
                        out[key] = text[span[0]:span[1]].strip() or None
                out["presented_prices"] = dict(step.get("presented_prices") or {})
            elif name == "watchlist_scoring":
                scored = step.get("candidates") or []
        if out["candidates"] is None:
            out["fallback_candidates"] = [
                {"ticker": c.get("ticker"), "score": c.get("score")}
                for c in scored[:50] if isinstance(c, dict) and c.get("ticker")]
        return out
    return {}
    return out


def find_trace_id_by_proposal(portfolio_id: str, proposal_id: str) -> Optional[str]:
    """Return the trace_id of the trace whose proposals include `proposal_id`.
    Index scan: O(N) on lines but skips full trace file loads."""
    index_path = _decisions_dir(portfolio_id) / ".index.jsonl"
    if not index_path.exists():
        return None
    # Reverse scan — newer traces typically queried more often
    for line in reversed([l for l in index_path.read_text().strip().split("\n") if l]):
        try:
            summary = json.loads(line)
        except json.JSONDecodeError:
            continue
        if proposal_id in (summary.get("proposal_ids") or []):
            return summary["trace_id"]
    return None


def attach_execute_step(
    portfolio_id: str,
    trace_id: str,
    step: ExecuteStep,
) -> bool:
    """Load an existing trace, set its execute_step, and atomically rewrite.

    Returns True on success, False if the trace file is missing (e.g. cron's
    .last_analysis.json was created before tracing landed). Non-fatal — execute
    proceeds even if attachment fails.
    """
    path = _decisions_dir(portfolio_id) / f"{trace_id}.json"
    if not path.exists():
        return False
    with path.open() as f:
        data = json.load(f)
    incoming = {**asdict(step), "step_type": "execute"}
    existing = data.get("execute_step") or {}
    attempt = {
        "started_at": step.started_at,
        "duration_ms": step.duration_ms,
        "proposal_ids_processed": list(step.proposal_ids_processed),
        "transactions_written": list(step.transactions_written),
        "drops": list(step.drops),
    }
    if existing:
        def _unique(records, keys):
            out, seen = [], set()
            for record in records:
                marker = tuple(str(record.get(key) or "") for key in keys)
                if marker in seen:
                    continue
                seen.add(marker)
                out.append(record)
            return out

        incoming["started_at"] = existing.get("started_at") or step.started_at
        incoming["duration_ms"] = int(existing.get("duration_ms") or 0) + int(
            step.duration_ms or 0
        )
        incoming["proposal_ids_processed"] = list(dict.fromkeys(
            list(existing.get("proposal_ids_processed") or [])
            + list(step.proposal_ids_processed)
        ))
        incoming["transactions_written"] = _unique(
            list(existing.get("transactions_written") or [])
            + list(step.transactions_written),
            ("transaction_id", "proposal_id"),
        )
        # ``drops`` is the latest lifecycle view supplied by execution. The
        # caller supplies cumulative *terminal* drops when a batch resolves,
        # so temporary quote misses must not linger beside later fills. The
        # immutable attempt history below still preserves every retry reason.
        incoming["drops"] = _unique(list(step.drops), (
            "proposal_id", "dropped_at", "reason",
        ))
        incoming["attempts"] = list(existing.get("attempts") or []) + [attempt]
    else:
        incoming["attempts"] = [attempt]
    data["execute_step"] = incoming

    tmp_path = path.with_suffix(".json.tmp")
    with tmp_path.open("w") as f:
        json.dump(data, f, indent=2, default=str)
    tmp_path.replace(path)
    return True


def attach_disposition(portfolio_id: str, trace_id: str, disposition: str,
                       note: str = "") -> bool:
    """Record how a cycle ENDED when it never reached execution.

    Contract 2 keeps unexecuted drafts out of journal.md, which leaves the
    trace as the only place a superseded or abandoned cycle exists. Without
    this, such a cycle is indistinguishable from one still awaiting approval.

    Returns False if the trace file is missing. Non-fatal by design.
    """
    path = _decisions_dir(portfolio_id) / f"{trace_id}.json"
    if not path.exists():
        return False
    try:
        with path.open() as f:
            data = json.load(f)
        data["disposition"] = {
            "state": disposition,
            "note": note,
            "recorded_at": datetime.now().isoformat(timespec="seconds"),
        }
        tmp_path = path.with_suffix(".json.tmp")
        with tmp_path.open("w") as f:
            json.dump(data, f, indent=2, default=str)
        tmp_path.replace(path)
        return True
    except (OSError, json.JSONDecodeError):
        return False


def list_by_ticker(portfolio_id: str, ticker: str, limit: int = 50) -> list[dict]:
    """All trace summaries that touched `ticker`. Newest first."""
    index_path = _decisions_dir(portfolio_id) / ".index.jsonl"
    if not index_path.exists():
        return []
    out = []
    for line in reversed([l for l in index_path.read_text().strip().split("\n") if l]):
        try:
            summary = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ticker in (summary.get("tickers") or []):
            out.append(summary)
            if len(out) >= limit:
                break
    return out
