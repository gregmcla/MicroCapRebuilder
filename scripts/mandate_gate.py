#!/usr/bin/env python3
"""Mandate gate: only names that fit a desk's DNA reach its watchlist.

Design: docs/superpowers/specs/2026-12-18-dna-relevance-filter-design.md.
Plan:   docs/superpowers/plans/2026-12-18-mandate-gate.md.

Each desk that opts in has every company in its scored pool judged once
against its DNA (in | out | borderline, one-line reason). The scan ranks only
eligible names and preserves the previous board whenever too few names have a
verdict. This module holds the logic; routes and the scan are thin callers.

Sections: config -> judge -> decide -> scan step -> full pass -> summary.
"""
import fcntl
import json
import logging
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Literal, Optional

import mandate_model
import mandate_store
import scan_health
from metadata_cache import company_facts

log = logging.getLogger(__name__)

MODES = ("off", "shadow", "enforce")
BORDERLINE = ("include", "exclude")
DEFAULTS = {"mode": "off", "borderline": "include", "max_names_per_pass": 3000, "max_usd_per_day": 5.0}


# ── config ────────────────────────────────────────────────────────────────────

def gate_config(config: Optional[dict]) -> dict:
    """Defaults merged with the desk's `mandate_gate` block. Never raises.

    A non-dict block, an unknown key, or a value of the wrong type reads as the
    default for that key, so a malformed file can never turn the gate on.
    """
    out = dict(DEFAULTS)
    block = (config or {}).get("mandate_gate") if isinstance(config, dict) else None
    if not isinstance(block, dict):
        return out
    if block.get("mode") in MODES:
        out["mode"] = block["mode"]
    if block.get("borderline") in BORDERLINE:
        out["borderline"] = block["borderline"]
    n = block.get("max_names_per_pass")
    if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 20000:
        out["max_names_per_pass"] = n
    usd = block.get("max_usd_per_day")
    if isinstance(usd, (int, float)) and not isinstance(usd, bool) and math.isfinite(usd) and 0 < usd <= 100:
        out["max_usd_per_day"] = float(usd)
    return out


def validate_mandate_block(block, strategy_dna) -> None:
    """Raise ValueError (field-named) for a malformed `mandate_gate` block."""
    if block is None:
        return
    if not isinstance(block, dict):
        raise ValueError("mandate_gate must be an object")
    unknown = sorted(set(block) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"mandate_gate has unknown keys: {', '.join(unknown)}")
    mode = block.get("mode", DEFAULTS["mode"])
    if mode not in MODES:
        raise ValueError(f"mandate_gate.mode must be one of: {', '.join(MODES)}")
    if block.get("borderline", DEFAULTS["borderline"]) not in BORDERLINE:
        raise ValueError(f"mandate_gate.borderline must be one of: {', '.join(BORDERLINE)}")
    if "max_names_per_pass" in block:
        n = block["max_names_per_pass"]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 20000:
            raise ValueError("mandate_gate.max_names_per_pass must be a whole number from 1 to 20000")
    if "max_usd_per_day" in block:
        usd = block["max_usd_per_day"]
        if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or not 0 < usd <= 100:
            raise ValueError("mandate_gate.max_usd_per_day must be a number above 0 and at most 100")
    if mode in ("shadow", "enforce") and not (isinstance(strategy_dna, str) and strategy_dna.strip()):
        raise ValueError("mandate_gate.mode needs a non-empty strategy_dna")


# ── judging ───────────────────────────────────────────────────────────────────

SCAN_MAX_NAMES = 80
SCAN_DEADLINE_S = 45
SCAN_CONCURRENCY = 2
PASS_CONCURRENCY = 4
PASS_REQUEST_TIMEOUT_S = 180
REJUDGE_AFTER_DAYS = 180


def _clock() -> float:
    """Seconds on a monotonic clock. A function so tests can replace it."""
    return time.monotonic()


def verdict_status(row: Optional[dict], facts_hash_now: str, now: Optional[datetime] = None) -> str:
    """How a stored verdict stands against today's facts: current, absent,
    facts_changed, prompt_changed or aged.

    A `name_only` verdict whose description has since arrived reads as
    `facts_changed`, because the summary is part of the facts hash. `aged`
    still counts as judged; it is queued last.
    """
    if not row:
        return "absent"
    if row.get("facts_hash") != facts_hash_now:
        return "facts_changed"
    if row.get("prompt_version") != mandate_model.PROMPT_VERSION:
        return "prompt_changed"
    try:
        judged = datetime.fromisoformat(str(row.get("judged_at")))
    except ValueError:
        return "prompt_changed"
    if (now or datetime.now()) - judged > timedelta(days=REJUDGE_AFTER_DAYS):
        return "aged"
    return "current"


@dataclass
class JudgeRun:
    sent: int = 0
    judged: int = 0
    failed: set = field(default_factory=set)
    waiting: set = field(default_factory=set)    # no facts record yet
    skipped: set = field(default_factory=set)    # left for later by a cap or the deadline
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: Optional[str] = None
    errors: list = field(default_factory=list)
    stop_reason: Optional[str] = None            # None | names_cap | usd_cap | deadline | no_client
    store_error: Optional[str] = None            # the verdict file was unreadable (moved aside)


def _company_payload(ticker: str, f: dict) -> dict:
    return {"ticker": ticker, "name": f.get("name", ""), "sector": f.get("sector", ""),
            "industry": f.get("industry", ""), "market_cap_usd": f.get("market_cap"),
            "summary": f.get("summary", "")}


def judge(pid: str, dna: str, tickers: list, *, client, kind: Literal["scan", "pass", "one"],
          max_names: int, max_usd_per_day: float, deadline_s: float, concurrency: int,
          force: bool = False, facts: Optional[dict] = None,
          on_progress: Optional[Callable[[int, int], None]] = None) -> JudgeRun:
    """Judge the names that have no current verdict. Never raises, never saves a failure.

    `tickers` are given best rank first. Facts come from `company_facts` unless
    passed; a name with no facts record is `waiting`. Names are sent in order:
    absent / facts_changed / prompt_changed first (all names with force=True),
    then aged, cut at `max_names`, in batches of `BATCH_SIZE` run in waves of
    `concurrency` on a pool that is shut down (`wait=True`) before returning.

    Each wave is admitted only if today's recorded spend plus the wave's
    estimate fits `max_usd_per_day`. Concurrent scan and pass admissions are
    check-then-call, so the cap can be overshot by at most the requests in
    flight on the other side (about 4 x $0.09); a reservation scheme isn't
    worth it for a $5 cap.
    """
    run = JudgeRun()
    started = _clock()
    seen: set = set()
    ordered = []
    for raw in tickers:
        t = str(raw).strip().upper()
        if t and t not in seen:
            seen.add(t)
            ordered.append(t)
    facts = company_facts(ordered) if facts is None else {str(k).strip().upper(): v for k, v in facts.items()}
    run.waiting = {t for t in ordered if t not in facts}
    have = [t for t in ordered if t in facts]
    if client is None:
        run.stop_reason = "no_client"
        return run

    loaded = mandate_store.load_verdicts(pid, mandate_store.dna_hash(dna))
    if loaded.error:
        run.store_error = loaded.error
        run.errors.append(loaded.error)
        return run
    now = datetime.now()
    fresh, aged = [], []
    for t in have:
        status = verdict_status(loaded.by_ticker.get(t), mandate_store.facts_hash(facts[t]), now)
        if status == "aged":
            aged.append(t)
        elif status != "current" or force:
            fresh.append(t)
    queue_ = fresh + aged
    if len(queue_) > max_names:
        run.skipped = set(queue_[max_names:])
        queue_ = queue_[:max_names]
        run.stop_reason = "names_cap"
    batches = [queue_[i:i + mandate_model.BATCH_SIZE] for i in range(0, len(queue_), mandate_model.BATCH_SIZE)]
    total = len(queue_)
    done = 0
    dna_h = mandate_store.dna_hash(dna)

    def run_batch(batch: list, timeout_s: float):
        companies = [_company_payload(t, facts[t]) for t in batch]
        result = mandate_model.call_batch(client, dna, companies, timeout_s=timeout_s)
        if result.input_tokens or result.output_tokens or result.cost_usd:
            mandate_store.record_spend(pid, kind=kind, requests=1, input_tokens=result.input_tokens,
                                       output_tokens=result.output_tokens, cost_usd=result.cost_usd)
        if result.ok:
            stamp = datetime.now().isoformat(timespec="seconds")
            mandate_store.append_verdicts(pid, [{
                "dna_hash": dna_h, "ticker": t, "verdict": result.verdicts[t]["verdict"],
                "reason": result.verdicts[t]["reason"], "basis": result.verdicts[t]["basis"],
                "facts_hash": mandate_store.facts_hash(facts[t]),
                "prompt_version": mandate_model.PROMPT_VERSION, "model": result.model,
                "judged_at": stamp} for t in batch])
        return batch, result

    pos = 0
    with ThreadPoolExecutor(max_workers=max(1, concurrency), thread_name_prefix="mandate-judge") as pool:
        while pos < len(batches):
            remaining = deadline_s - (_clock() - started)
            if remaining <= 0:
                run.stop_reason = "deadline"
                break
            spent = mandate_store.spent_today_usd(pid)
            wave, committed = [], 0.0
            while pos < len(batches) and len(wave) < max(1, concurrency):
                est = mandate_model.estimate_request_usd(len(batches[pos]))
                if spent + committed + est > max_usd_per_day:
                    break
                committed += est
                wave.append(batches[pos])
                pos += 1
            if not wave:
                run.stop_reason = "usd_cap"
                break
            timeout_s = max(1.0, min(float(PASS_REQUEST_TIMEOUT_S), remaining))
            futures = [(b, pool.submit(run_batch, b, timeout_s)) for b in wave]
            for submitted, fut in futures:
                try:
                    batch, result = fut.result()
                except Exception as exc:  # a store write failed; the names stay unjudged
                    log.error("mandate batch for %s crashed: %s", pid, exc)
                    run.errors.append(f"{type(exc).__name__}: {exc}")
                    run.requests += 1
                    run.sent += len(submitted)
                    run.failed.update(submitted)
                    done += len(submitted)
                    continue
                run.requests += 1
                run.sent += len(batch)
                run.input_tokens += result.input_tokens
                run.output_tokens += result.output_tokens
                run.cost_usd = round(run.cost_usd + result.cost_usd, 6)
                run.model = result.model or run.model
                if result.ok:
                    run.judged += len(batch)
                else:
                    run.failed.update(batch)
                    run.errors.append(result.error or "batch failed")
                done += len(batch)
                if on_progress is not None:
                    try:
                        on_progress(done, total)
                    except Exception as exc:  # progress is cosmetic
                        log.warning("mandate progress callback failed: %s", exc)
    unsent = {t for b in batches[pos:] for t in b}
    run.skipped |= unsent
    return run


# ── deciding ──────────────────────────────────────────────────────────────────

COVERAGE_MIN = 0.95
MIN_ELIGIBLE = 20
COLLAPSE_FACTOR = 0.5
COLLAPSE_WINDOW = 5


@dataclass
class GateDecision:
    mode: str
    passed: bool
    reason: Optional[str]
    eligible: set          # tickers allowed on the board (includes core)
    core: set              # Greg's pins, minus any he also excluded
    excluded: set          # judged names that may not be added
    first_enforced: bool
    block: dict            # the scan-health `mandate` block
    fit: set = field(default_factory=set)  # eligible names judged in (or pinned / overridden in)

    def fit_first(self, rows: list, ticker=lambda r: r[0]) -> list:
        """`rows` with clear fits ahead of borderline names, order otherwise kept.

        Borderline names fill the slots the fits leave. Ranked together on the
        generic composite, they took 50 of AI Frontier's 75 slots while Meta,
        Micron and KLA sat below the cut (2026-12-18).
        """
        return sorted(rows, key=lambda r: ticker(r) not in self.fit)


def _norm_set(items) -> list:
    seen, out = set(), []
    for raw in items or []:
        t = str(raw).strip().upper()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def counted_rows(pool: list, by_ticker: dict, facts: dict, now: Optional[datetime] = None) -> dict:
    """The stored verdicts that still count for `pool`: current or aged against
    today's facts. A name with no facts record keeps its verdict (it can't be
    checked); one whose facts changed is waiting to be judged again."""
    out: dict = {}
    for t in pool:
        row = by_ticker.get(t)
        if not row:
            continue
        if t in facts and verdict_status(row, mandate_store.facts_hash(facts[t]), now) not in ("current", "aged"):
            continue
        out[t] = row
    return out


def decide(pid: str, config: dict, *, pool: list, core: set, board_before: Optional[int],
           history: Optional[list] = None, run: Optional[JudgeRun] = None,
           context: Literal["scan", "rebuild"] = "scan",
           facts: Optional[dict] = None) -> GateDecision:
    """Rule on the pool: who is eligible, and whether the board may be rebuilt.

    Pure of side effects except reading the verdict file, which moves a corrupt
    one aside. `history` is a list of earlier scan-health `mandate` blocks
    (None reads them from scan history). `context` only labels the caller
    (scan or the birth rebuild); the rules are the same.
    """
    cfg = gate_config(config)
    mode = cfg["mode"]
    dna = (config or {}).get("strategy_dna") or ""
    dna_h = mandate_store.dna_hash(dna)
    pool = _norm_set(pool)
    pool_set = set(pool)
    core_all = set(_norm_set(core))
    loaded = mandate_store.load_verdicts(pid, dna_h)
    store_error = loaded.error or (run.store_error if run else None)
    overrides = mandate_store.load_overrides(pid)
    facts = company_facts(pool) if facts is None else facts
    now = datetime.now()

    counted = counted_rows(pool, loaded.by_ticker, facts, now)
    judged = {t for t in pool if t in counted or t in overrides}

    eligible_pool, excluded, fit = set(), set(), set()
    for t in pool:
        if t not in judged:
            continue
        ov = (overrides.get(t) or {}).get("action")
        if ov == "in":
            ok = True
        elif ov == "out":
            ok = False
        else:
            v = counted[t]["verdict"]
            ok = v == "in" or (v == "borderline" and cfg["borderline"] == "include")
        (eligible_pool if ok else excluded).add(t)
        if ok and (ov == "in" or counted[t]["verdict"] == "in"):
            fit.add(t)
    core_out = {t for t in core_all if (overrides.get(t) or {}).get("action") == "out"}
    core_final = core_all - core_out
    excluded = (excluded - core_final) | core_out
    eligible = (eligible_pool | core_final) - core_out
    fit = (fit | core_final) - core_out
    non_core = eligible - core_final

    failed = (run.failed & pool_set) if run else set()
    waiting = pool_set - judged - failed
    coverage = (len(judged) / len(pool)) if pool else 0.0

    if history is None:
        history = scan_health.mandate_history(pid, None)
    # Only scans under the same DNA and borderline setting are comparable. A
    # blocked scan never joins this history, so comparing across an edit that
    # legitimately halves the eligible count would keep the old board forever.
    # Blocks written before `borderline_policy` existed all ran on "include".
    enforced = [b for b in history if b.get("mode") == "enforce" and b.get("status") == "pass"
                and b.get("dna_hash") == dna_h
                and b.get("borderline_policy", "include") == cfg["borderline"]]
    first_enforced = not enforced

    kept = "no board built yet" if not board_before else "board kept"
    minimum = min(MIN_ELIGIBLE, scan_health.minimum_healthy_board(config))
    medians = [b.get("eligible") for b in enforced[-COLLAPSE_WINDOW:] if isinstance(b.get("eligible"), (int, float))]
    reason: Optional[str] = None
    if store_error:
        reason = f"mandate gate: verdict file unreadable (moved aside); {kept}"
    elif not loaded.by_ticker and mandate_store.any_verdicts_for_other_hash(pid, dna_h):
        reason = (f"mandate gate: board built under the previous DNA; re-judging "
                  f"({len(judged)} of {len(pool)} judged); {kept}")
    elif not pool:
        reason = f"mandate gate: no names to judge; {kept}"
    elif coverage < COVERAGE_MIN:
        if run is not None and run.stop_reason == "no_client":
            cause = "model unavailable"
        elif mandate_store.pass_running(pid):
            cause = "a full pass is running"
        elif run is not None and run.stop_reason == "usd_cap":
            cause = "daily budget reached"
        elif failed:
            cause = f"{len(failed)} failed"
        else:
            cause = "waiting for the next pass"
        reason = f"mandate gate: {len(pool) - len(judged)} of {len(pool)} names have no verdict ({cause}); {kept}"
    elif len(non_core) < minimum:
        reason = f"mandate gate: only {len(non_core)} names eligible (need {minimum}); {kept}"
    elif medians and len(non_core) < COLLAPSE_FACTOR * statistics.median(medians):
        med = statistics.median(medians)
        med_txt = f"{med:.0f}" if float(med).is_integer() else f"{med:g}"
        reason = (f"mandate gate: only {len(non_core)} names eligible, under half this desk's "
                  f"usual {med_txt}; {kept}")

    shadow = mode == "shadow"
    passed = shadow or reason is None
    status = "shadow" if shadow else ("pass" if reason is None else "blocked")
    verdict_counts = {k: sum(1 for r in counted.values() if r["verdict"] == k) for k in mandate_store.VERDICTS}
    block = {
        "mode": mode, "dna_hash": dna_h, "borderline_policy": cfg["borderline"], "pool": len(pool),
        "in": verdict_counts["in"], "out": verdict_counts["out"], "borderline": verdict_counts["borderline"],
        "waiting": len(waiting), "failed": len(failed),
        "overrides_applied": sum(1 for t in pool if t in overrides),
        "eligible": len(non_core), "core": len(core_final), "coverage": round(coverage, 4),
        "requests": run.requests if run else 0,
        "input_tokens": run.input_tokens if run else 0, "output_tokens": run.output_tokens if run else 0,
        "cost_usd": run.cost_usd if run else 0.0, "model": run.model if run else None,
        "status": status, "reason": reason, "first_enforced": first_enforced,
    }
    return GateDecision(mode=mode, passed=passed, reason=reason, eligible=eligible, core=core_final,
                        excluded=excluded, first_enforced=first_enforced, block=block, fit=fit)


OWNER_PICK_REASON = "Placed on this desk by its owner."


def pm_verdicts(pid: str, config: dict, tickers: list) -> dict:
    """What the PM is told about fit: {ticker: {verdict, reason, judged_at}}.

    Empty unless this desk's gate is on `enforce`: shadow verdicts steer
    nothing. The owner's word wins over the model's: a pin or an "in" override
    reads as in, and a name the owner excluded carries nothing (it is on its
    way off the board). Names without a verdict are simply absent.
    """
    cfg = gate_config(config)
    if cfg["mode"] != "enforce":
        return {}
    dna_h = mandate_store.dna_hash((config or {}).get("strategy_dna") or "")
    rows = mandate_store.load_verdicts(pid, dna_h).by_ticker
    overrides = mandate_store.load_overrides(pid)
    pins = set(_norm_set(_core_tickers(pid)))
    out: dict = {}
    for t in _norm_set(tickers):
        row = rows.get(t)
        action = (overrides.get(t) or {}).get("action")
        if action == "out":
            continue
        if (action == "in" or t in pins) and (not row or row["verdict"] != "in"):
            out[t] = {"verdict": "in", "reason": OWNER_PICK_REASON,
                      "judged_at": (overrides.get(t) or {}).get("at") if action == "in" else None}
        elif row:
            out[t] = {"verdict": row["verdict"], "reason": row["reason"], "judged_at": row["judged_at"]}
    return out


# ── the scan step ─────────────────────────────────────────────────────────────

def scan_step(pid: str, config: dict, *, ranked: list, scanned: Optional[set], extra: list,
              core: set, board_before: Optional[int], judge_now: bool,
              client=None) -> Optional[GateDecision]:
    """Judge a few new names, then rule on the pool. None when the gate is off.

    `ranked` is every fresh ScoreStore row best first, as (ticker, composite,
    delta). The pool is those names the scan actually saw (all of them when the
    fossil guard didn't run), then live-discovered extras, then Greg's pins.
    Incremental judging is capped (`SCAN_*`) and skipped while a full pass runs
    or when `judge_now` is false; nothing builds a client unless it will judge.
    """
    cfg = gate_config(config)
    if cfg["mode"] == "off":
        return None
    pool = _norm_set([t for t, _c, _d in ranked if scanned is None or t in scanned]
                     + list(extra) + sorted(core))
    run: Optional[JudgeRun] = None
    if judge_now and not mandate_store.pass_running(pid):
        try:
            use = client if client is not None else mandate_model.get_client()
            run = judge(pid, (config or {}).get("strategy_dna") or "", pool, client=use, kind="scan",
                        max_names=min(SCAN_MAX_NAMES, cfg["max_names_per_pass"]),
                        max_usd_per_day=cfg["max_usd_per_day"], deadline_s=SCAN_DEADLINE_S,
                        concurrency=SCAN_CONCURRENCY)
        except Exception as exc:  # judging is best effort; the coverage rules still decide
            log.error("mandate judging for %s failed: %s", pid, exc)
            run = JudgeRun(errors=[f"{type(exc).__name__}: {exc}"], stop_reason="no_client")
    return decide(pid, config, pool=pool, core=core, board_before=board_before, run=run, context="scan")


def write_shadow(pid: str, decision: GateDecision, would_be: list, board_now: list) -> None:
    """Record what an enforcing scan would have built, without building it.

    `would_be` is the pins plus the first `max_tickers` eligible names, clear
    fits first and then by blended score. The doc is `mandate_shadow.json` beside the desk's other
    runtime files; the board itself is not touched.
    """
    now_set, would_set = set(board_now), set(would_be)
    mandate_store.write_json_atomic(mandate_store.shadow_path(pid), {
        "at": datetime.now().isoformat(timespec="seconds"),
        "dna_hash": decision.block.get("dna_hash"),
        "would_be_board": list(would_be),
        "would_drop": sorted(now_set - would_set),
        "would_add": sorted(would_set - now_set),
        "block": decision.block,
    })


# ── full pass ─────────────────────────────────────────────────────────────────

PASS_DEADLINE_S = 1800
NO_KEY_MESSAGE = "No Anthropic key is set on this server."


class PassRunning(RuntimeError):
    """A full pass already holds this desk's pass lock."""


def _core_tickers(pid: str) -> list:
    """Pinned tickers from core_watchlist.jsonl (dict or bare-string lines)."""
    import data_files
    path = data_files.get_core_watchlist_file(pid)
    out = []
    try:
        lines = path.read_text().splitlines() if path.exists() else []
    except OSError as exc:
        log.error("core watchlist for %s unreadable: %s", pid, exc)
        return []
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("ticker"):
            out.append(row["ticker"])
        elif isinstance(row, str):
            out.append(row)
    return out


def _creation_seeds(pid: str) -> list:
    """Companies the creation interview named (curated_universe.json), as day_zero reads them."""
    import data_files
    path = data_files.get_core_watchlist_file(pid).parent / "curated_universe.json"
    try:
        doc = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        return []
    out = []
    for section in (doc.values() if isinstance(doc, dict) else []):
        if isinstance(section, dict):
            for tier in ("tier_1_core", "tier_2_extended"):
                out.extend(section.get(tier) or [])
    return [str(t) for t in out]


def pass_pool(pid: str, config: Optional[dict] = None) -> list:
    """Every name a full pass judges, best rank first: fresh scored names, then
    pins, then the companies named at creation.

    Builder's call: universe names that never scored are not judged. They
    cannot rank, so judging them would cost money with no effect on the board.
    """
    from score_store import ScoreStore
    ranked = [t for t, _c, _d in ScoreStore(pid).get_top_by_blended(n=None, delta_weight=0.3)]
    return _norm_set(ranked + _core_tickers(pid) + _creation_seeds(pid))


def estimate_pass(pid: str, config: dict) -> dict:
    """What a full pass would send and cost right now. Reads only."""
    cfg = gate_config(config)
    dna = (config or {}).get("strategy_dna") or ""
    pool = pass_pool(pid, config)
    facts = company_facts(pool)
    waiting = [t for t in pool if t not in facts]
    loaded = mandate_store.load_verdicts(pid, mandate_store.dna_hash(dna))
    now = datetime.now()
    todo = [t for t in pool if t in facts and verdict_status(
        loaded.by_ticker.get(t), mandate_store.facts_hash(facts[t]), now) != "current"]
    todo = todo[:cfg["max_names_per_pass"]]
    size = mandate_model.BATCH_SIZE
    batches = [todo[i:i + size] for i in range(0, len(todo), size)]
    est = round(sum(mandate_model.estimate_request_usd(len(b)) for b in batches), 2)
    return {"names": len(todo), "waiting_for_facts": len(waiting), "requests": len(batches),
            "est_usd": est, "max_names": cfg["max_names_per_pass"],
            "usd_left_today": round(max(0.0, cfg["max_usd_per_day"] - mandate_store.spent_today_usd(pid)), 2)}


def pass_status(pid: str) -> dict:
    """The last pass's status doc. `running` is believed only while the pass
    lock is held; otherwise the process died mid-pass and it reads `interrupted`."""
    doc = mandate_store.read_json(mandate_store.pass_status_path(pid))
    if doc is None:
        return {"status": "none"}
    if doc.get("status") == "running" and not mandate_store.pass_running(pid):
        doc = {**doc, "status": "interrupted"}
    return doc


def full_pass_exists(pid: str, dna_hash_value: str) -> bool:
    """True when at least 95% of the pass pool has a verdict under this DNA hash."""
    pool = pass_pool(pid)
    if not pool:
        return False
    have = mandate_store.load_verdicts(pid, dna_hash_value).by_ticker
    return sum(1 for t in pool if t in have) / len(pool) >= COVERAGE_MIN


def run_full_pass(pid: str, *, client=None, on_progress: Optional[Callable[[int, int], None]] = None,
                  config: Optional[dict] = None) -> dict:
    """Judge the whole pass pool. Holds the pass lock for the entire run.

    Raises `PassRunning` if another pass holds it. Writes `mandate_pass.json`
    as it goes. Returns the final status doc; a failure is a status of
    `error`, never an exception.
    """
    if config is None:
        import data_files
        config = data_files.load_config(pid)
    cfg = gate_config(config)
    dna = (config or {}).get("strategy_dna") or ""
    lock_path = mandate_store.pass_lock_path(pid)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PassRunning(f"a full pass is already running for {pid}") from None
        try:
            return _run_pass_locked(pid, config, cfg, dna, client, on_progress)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _run_pass_locked(pid, config, cfg, dna, client, on_progress) -> dict:
    path = mandate_store.pass_status_path(pid)
    dna_h = mandate_store.dna_hash(dna)
    doc = {"status": "running", "started_at": datetime.now().isoformat(timespec="seconds"),
           "done": 0, "total": 0, "dna_hash": dna_h}
    try:
        if not dna.strip():
            raise ValueError("This desk has no strategy DNA to judge by.")
        doc["total"] = estimate_pass(pid, config)["names"]
        mandate_store.write_json_atomic(path, doc)

        def progress(done: int, total: int) -> None:
            doc.update(done=done, total=total)
            mandate_store.write_json_atomic(path, doc)
            if on_progress is not None:
                on_progress(done, total)

        use = client if client is not None else mandate_model.get_client()
        run = judge(pid, dna, pass_pool(pid, config), client=use, kind="pass",
                    max_names=cfg["max_names_per_pass"], max_usd_per_day=cfg["max_usd_per_day"],
                    deadline_s=PASS_DEADLINE_S, concurrency=PASS_CONCURRENCY, on_progress=progress)
        error = None
        if run.stop_reason == "no_client":
            error = NO_KEY_MESSAGE
        elif run.store_error:
            error = run.store_error
        elif run.sent and not run.judged:
            error = run.errors[0] if run.errors else "no batch could be judged"
        doc.update(status="error" if error else "complete", error=error,
                   finished_at=datetime.now().isoformat(timespec="seconds"),
                   cost_usd=run.cost_usd, judged=run.judged, failed=len(run.failed),
                   skipped=len(run.skipped), waiting=len(run.waiting), stop_reason=run.stop_reason)
    except Exception as exc:  # a pass never raises; the panel reads the status doc
        log.error("mandate pass for %s failed: %s", pid, exc)
        doc.update(status="error", error=str(exc) or type(exc).__name__,
                   finished_at=datetime.now().isoformat(timespec="seconds"))
    try:
        mandate_store.write_json_atomic(path, doc)
    except OSError as exc:
        log.error("mandate pass status for %s not written: %s", pid, exc)
    return doc


# ── command line ──────────────────────────────────────────────────────────────

def cli_judge(pid: str, yes: bool, out=print) -> int:
    """`mcr mandate judge <desk> [--yes]`: print the estimate; with --yes, run the pass."""
    import data_files
    config = data_files.load_config(pid)
    if not (config.get("strategy_dna") or "").strip():
        out(f"{pid} has no strategy DNA to judge by.")
        return 1
    est = estimate_pass(pid, config)
    wait = f" ({est['waiting_for_facts']} waiting for company data)" if est["waiting_for_facts"] else ""
    out(f"{pid}: {est['names']} companies to judge in {est['requests']} requests, "
        f"about ${est['est_usd']:.2f}{wait}. Left in today's budget: ${est['usd_left_today']:.2f}.")
    if not yes:
        out("Add --yes to start (paid).")
        return 0
    try:
        doc = run_full_pass(pid, config=config)
    except PassRunning as exc:
        out(str(exc))
        return 1
    if doc.get("status") == "error":
        out(f"The full pass failed: {doc.get('error')}")
        return 1
    out(f"Judged {doc.get('judged', 0)} companies, ${doc.get('cost_usd', 0.0):.2f} spent"
        + (f"; {doc['failed']} couldn't be judged" if doc.get("failed") else "")
        + (f"; {doc['skipped']} left for later ({doc['stop_reason']})" if doc.get("skipped") else "") + ".")
    out(f"Next scan rebuilds the board; or run: mcr fetch --portfolio {pid} --scan")
    return 0


def cli_status(pid: str, out=print) -> int:
    """`mcr mandate status <desk>`: the gate's mode, verdict counts and the last pass."""
    import data_files
    config = data_files.load_config(pid)
    cfg = gate_config(config)
    dna_h = mandate_store.dna_hash(config.get("strategy_dna") or "")
    loaded = mandate_store.load_verdicts(pid, dna_h)
    counts = {k: sum(1 for r in loaded.by_ticker.values() if r["verdict"] == k) for k in mandate_store.VERDICTS}
    status = pass_status(pid)
    out(f"{pid}: mandate gate {cfg['mode']}; {counts['in']} in, {counts['borderline']} borderline, "
        f"{counts['out']} out judged under the current DNA.")
    out(f"Last full pass: {status.get('status')}"
        + (f", ${status['cost_usd']:.2f}" if isinstance(status.get("cost_usd"), (int, float)) else "")
        + (f" ({status['done']} of {status['total']})" if status.get("status") == "running" else "") + ".")
    out(f"Spent today: ${mandate_store.spent_today_usd(pid):.2f} of ${cfg['max_usd_per_day']:.2f}.")
    return 0


# ── panel summary ─────────────────────────────────────────────────────────────

def _held_tickers(pid: str) -> set:
    """Tickers the desk holds right now, through the state loader (no prices fetched)."""
    from portfolio_state import load_portfolio_state
    state = load_portfolio_state(fetch_prices=False, portfolio_id=pid)
    if state.positions is None or state.positions.empty:
        return set()
    return {str(t).strip().upper() for t in state.positions["ticker"]}


def _board_tickers(pid: str) -> set:
    import data_files
    path = data_files.get_watchlist_file(pid)
    out = set()
    if not path.exists():
        return out
    for raw in path.read_text().splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("ticker") and row.get("status", "ACTIVE") == "ACTIVE":
            out.add(str(row["ticker"]).strip().upper())
    return out


def _predates(at: Optional[str], saved: Optional[str]) -> bool:
    try:
        return bool(at and saved and datetime.fromisoformat(at) < datetime.fromisoformat(saved))
    except ValueError:
        return False


def summary(pid: str, config: dict) -> dict:
    """Everything the Mandate panel shows. Never raises: a section that fails is
    replaced by an `error` string, so a bad file can't 500 the desk."""
    cfg = gate_config(config)
    dna = (config or {}).get("strategy_dna") or ""
    dna_h = mandate_store.dna_hash(dna)
    saved_at = (config or {}).get("strategy_dna_changed_at") or (config or {}).get("created_at")
    # Load the verdicts FIRST: an unreadable file is moved aside by whoever
    # reads it first, and the panel must still be told it happened.
    first_error = mandate_store.load_verdicts(pid, dna_h).error
    out: dict = {"mode": cfg["mode"], "dna_hash": dna_h, "dna_saved_at": saved_at,
                 "counts": {"in": 0, "borderline": 0, "out": 0, "waiting": 0},
                 "last_scan": None, "pass": {"status": "none"}, "estimate": None, "rows": []}
    try:
        out["last_scan"] = (scan_health.read(pid) or {}).get("mandate")
    except Exception as exc:
        out["last_scan_error"] = str(exc)
    try:
        out["pass"] = pass_status(pid)
    except Exception as exc:
        out["pass"] = {"status": "none", "error": str(exc)}
    try:
        out["estimate"] = estimate_pass(pid, config)
    except Exception as exc:
        out["estimate_error"] = str(exc)
    try:
        out["rows"], out["counts"], verdict_error = _summary_rows(pid, config, cfg, dna_h, saved_at)
        if verdict_error or first_error:
            out["verdict_error"] = verdict_error or first_error
    except Exception as exc:
        log.error("mandate summary rows for %s failed: %s", pid, exc)
        out["rows_error"] = f"{type(exc).__name__}: {exc}"
        if first_error:
            out["verdict_error"] = first_error
    return out


def _summary_rows(pid: str, config: dict, cfg: dict, dna_h: str, saved_at):
    from score_store import ScoreStore
    ranked = ScoreStore(pid).get_top_by_blended(n=None, delta_weight=0.3)
    rank_of = {t: (i + 1, c) for i, (t, c, _d) in enumerate(ranked)}
    pool = pass_pool(pid, config)
    facts = company_facts(pool)
    loaded = mandate_store.load_verdicts(pid, dna_h)
    counted = counted_rows(pool, loaded.by_ticker, facts)
    overrides = mandate_store.load_overrides(pid)
    pins = set(_norm_set(_core_tickers(pid)))
    seeds = set(_norm_set(_creation_seeds(pid)))
    board = _board_tickers(pid)
    try:
        held = _held_tickers(pid)
    except Exception as exc:
        log.warning("held positions unreadable for %s: %s", pid, exc)
        held = set()
    counts = {"in": 0, "borderline": 0, "out": 0, "waiting": 0}
    rows = []
    for t in pool:
        v = counted.get(t)
        ov = overrides.get(t)
        action = (ov or {}).get("action")
        if action in ("in", "out"):
            effective = action
        elif v:
            effective = v["verdict"]
        else:
            effective = None
        counts[effective or "waiting"] += 1
        if effective is None:
            ok = None
        elif t in pins and action != "out":
            ok = True
        else:
            ok = effective == "in" or (effective == "borderline" and cfg["borderline"] == "include")
        if ok is None:
            status = "waiting"
        elif not ok:
            status = "out"
        elif t in board:
            status = "on_board"
        else:
            status = "eligible_below_cutoff"
        rank, score = rank_of.get(t, (None, None))
        rows.append({
            "ticker": t, "name": (facts.get(t) or {}).get("name", ""),
            "verdict": v["verdict"] if v else None, "reason": v["reason"] if v else "",
            "basis": v["basis"] if v else None, "judged_at": v["judged_at"] if v else None,
            "score": score, "rank": rank, "on_board": t in board, "pinned": t in pins, "held": t in held,
            "override": ({"action": ov["action"], "note": ov.get("note", ""), "at": ov.get("at")} if ov else None),
            "override_predates_dna": bool(ov) and _predates(ov.get("at"), saved_at),
            "named_at_creation": t in seeds, "status": status})
    return rows, counts, loaded.error
