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


def _norm_set(items) -> list:
    seen, out = set(), []
    for raw in items or []:
        t = str(raw).strip().upper()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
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

    counted: dict = {}
    for t in pool:
        row = loaded.by_ticker.get(t)
        if not row:
            continue
        if t in facts and verdict_status(row, mandate_store.facts_hash(facts[t]), now) not in ("current", "aged"):
            continue
        counted[t] = row
    judged = {t for t in pool if t in counted or t in overrides}

    eligible_pool, excluded = set(), set()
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
    core_out = {t for t in core_all if (overrides.get(t) or {}).get("action") == "out"}
    core_final = core_all - core_out
    excluded = (excluded - core_final) | core_out
    eligible = (eligible_pool | core_final) - core_out
    non_core = eligible - core_final

    failed = (run.failed & pool_set) if run else set()
    waiting = pool_set - judged - failed
    coverage = (len(judged) / len(pool)) if pool else 0.0

    if history is None:
        history = scan_health.mandate_history(pid, None)
    enforced = [b for b in history if b.get("mode") == "enforce" and b.get("status") == "pass"]
    first_enforced = not any(b.get("dna_hash") == dna_h for b in enforced)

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
        "mode": mode, "dna_hash": dna_h, "pool": len(pool),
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
                        excluded=excluded, first_enforced=first_enforced, block=block)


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

    `would_be` is the pins plus the first `max_tickers` eligible names by
    blended score. The doc is `mandate_shadow.json` beside the desk's other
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
