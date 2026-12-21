#!/usr/bin/env python3
"""Factor efficacy — does each factor still predict? (2026-07-23)

Why this exists. Between 2026-06-15 and 2026-06-22 momentum inverted: MTUM went
+36.6% (03-10..06-19) to -9.0% (06-22..07-23), and inside max's own scored
universe the TOP price_momentum decile returned -5.53% alpha at 10 days while
the bottom decile returned -2.11%. Every desk's win rate broke the same week
(fleet 45% -> 15%). Nothing in the system could see it:

  - `regime_weights` are dead code — the scorer reads `default_weights` only,
    so there is no live regime switch.
  - `min_score_threshold` is collapsed to min()=40 and only stamps the trace.
  - `factor_learning`'s FACTOR INTELLIGENCE block ranked factors by a statistic
    monotone in their AVERAGE SCORE, not their predictive power.
  - `candidate_gates` enforced `price_momentum >= 70` on max — a static bet on
    one factor — and hard-wired the desk deeper into the failing one.

This module measures the thing none of those measured: the realized information
coefficient (IC) of each factor against **benchmark-relative** forward returns.

Benchmark-relative is load-bearing. Against RAW forward returns every factor
looks inverted in a down tape, which would disarm every gate at once for the
wrong reason. Alpha vs SPY isolates the factor from the market.

Inputs are already on disk — `daily_scores.jsonl` (per-ticker factor scores per
scan day) and the daily scan's prewarmed bars. Cached bars ONLY: this must never
fan out to the network across the universe (`shadow_bench.py` discipline). SPY
may fetch once.

Output: `data/portfolios/{id}/factor_efficacy.json` — derived data, merge-forward
so a cold-cache run never overwrites a good report with blanks.

Consumed by:
  - `candidate_gates.apply_candidate_gates` — an INVERTED factor's floor is
    SUSPENDED for that cycle (the system stops betting on a factor its own
    ledger says has stopped working).
  - `ai_allocator` — the PM is shown the measured verdicts.
  - `mcr factors` / `GET /api/{id}/factor-efficacy`.

A verdict describes THE TAPE, not the desk's skill. INVERTED means high scorers
on that factor underperformed low scorers over the trailing window.
"""
import json
import logging
import os
import signal
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set

# Score keys as written by ScoreStore (scripts/score_store.py).
FACTORS = ("momentum", "quality", "earnings", "volume", "volatility", "value_timing")

# Two namespaces for the same six factors. `candidate_gates` config and a
# candidate's `factor_scores` use the scorer's public names
# (`unified_analysis.py:183-190, 647-654`); ScoreStore writes the short ones
# (`score_store.py`). Two of the six differ — map them in exactly one place.
GATE_FACTOR_ALIASES = {
    "price_momentum": "momentum",
    "earnings_growth": "earnings",
}

# The long-running desks retain these defaults. A desk may declare a focused
# horizon set in ``factor_efficacy.horizons``; MAX2 uses (1, 2).
HORIZONS = (5, 10)
BENCHMARK = "SPY"

# A verdict can disarm a live gate, so the bar for INVERTED is deliberately
# high: a negative IC *and* decile confirmation *and* a real sample.
MIN_OBSERVATIONS = 150
IC_INVERTED = -0.03
IC_PREDICTIVE = 0.05

MAX_TICKERS = 600           # deterministic stride sample — bounded and reproducible
DEFAULT_LOOKBACK_DAYS = 45
DECILE = 0.10


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _report_path(portfolio_id: str) -> Path:
    return _data_dir() / "portfolios" / portfolio_id / "factor_efficacy.json"


# ── statistics ────────────────────────────────────────────────────────────────

def pearson(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    """Pearson correlation, or None when it is undefined.

    None (not 0.0) for <3 points or a zero-variance series: a constant factor
    cannot correlate with anything, and reporting 0.0 would read as a measured
    neutral rather than an absent measurement.
    """
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    sxx = sum(d * d for d in dx)
    syy = sum(d * d for d in dy)
    if sxx <= 0 or syy <= 0:
        return None
    return sum(a * b for a, b in zip(dx, dy)) / ((sxx ** 0.5) * (syy ** 0.5))


def classify(ic_mean: Optional[float], n: int,
             top_alpha: Optional[float], bottom_alpha: Optional[float]) -> str:
    """PREDICTIVE / NEUTRAL / INVERTED / UNKNOWN for one factor.

    INVERTED requires BOTH a materially negative IC and decile confirmation
    (the top decile actually underperformed the bottom). A negative correlation
    on its own is not enough to suspend a gate on a live money path.
    """
    if ic_mean is None or n < MIN_OBSERVATIONS:
        return "UNKNOWN"
    if ic_mean <= IC_INVERTED:
        if top_alpha is not None and bottom_alpha is not None and top_alpha < bottom_alpha:
            return "INVERTED"
        return "NEUTRAL"
    if ic_mean >= IC_PREDICTIVE:
        return "PREDICTIVE"
    return "NEUTRAL"


# ── pricing (cached bars only) ────────────────────────────────────────────────

BATCH_SIZE = 150


def _close_series(ticker: str):
    """Daily closes for ONE ticker; None when absent. Used for the benchmark."""
    try:
        from price_layer import daily_bars
        df = daily_bars(ticker, period="3mo")
        if df is None or df.empty:
            return None
        closes = df["Close"]
        if hasattr(closes, "columns"):
            closes = closes.iloc[:, 0]
        closes.index = [str(i)[:10] for i in closes.index]
        return closes.dropna()
    except Exception as e:
        logging.debug("factor_efficacy: no bars for %s: %s", ticker, e)
        return None


def _batch_close_series(tickers: List[str], *, min_sessions: int = 10) -> Dict[str, object]:
    """Closes for many tickers in chunked batch downloads.

    Per-ticker `daily_bars` MISSES for scan-universe names: the daily scan
    prewarms with a batch call, which caches under a batch key. Fetching 600
    tickers one at a time would therefore be 600 network round-trips against a
    provider we already throttle-manage — the exact fan-out this module is
    supposed to avoid. Chunking mirrors `stock_discovery._prewarm_cache`.
    """
    out: Dict[str, object] = {}
    try:
        from price_layer import daily_bars
    except Exception as e:
        logging.warning("factor_efficacy: price_layer unavailable: %s", e)
        return out

    for i in range(0, len(tickers), BATCH_SIZE):
        chunk = tickers[i:i + BATCH_SIZE]
        try:
            df = daily_bars(chunk, period="3mo", interval="1d", progress=False)
        except Exception as e:
            logging.warning("factor_efficacy: batch %d failed: %s", i // BATCH_SIZE, e)
            continue
        if df is None or getattr(df, "empty", True):
            continue
        try:
            closes = df["Close"]
        except (KeyError, TypeError):
            continue
        for t in chunk:
            try:
                s = closes[t] if hasattr(closes, "columns") else closes
            except (KeyError, TypeError):
                continue
            s = s.dropna()
            if len(s) < min_sessions:
                continue
            s.index = [str(x)[:10] for x in s.index]
            out[t] = s
    return out


def _horizon_return(closes, d0: str, horizon: int) -> Optional[float]:
    """Percent return from the first session >= d0 to `horizon` sessions later."""
    if closes is None or len(closes) == 0:
        return None
    dates = list(closes.index)
    i0 = next((i for i, d in enumerate(dates) if d >= d0), None)
    if i0 is None or i0 + horizon >= len(dates):
        return None
    entry = float(closes.iloc[i0])
    if entry <= 0:
        return None
    return 100.0 * (float(closes.iloc[i0 + horizon]) / entry - 1.0)


# ── computation ───────────────────────────────────────────────────────────────

def _stride_sample(items: List[str], cap: int) -> List[str]:
    """Deterministic evenly-spread subset — reproducible across runs, unlike
    random sampling, so a verdict can be re-derived from the same inputs."""
    if len(items) <= cap:
        return items
    step = len(items) / float(cap)
    return [items[int(i * step)] for i in range(cap)]


def _read_scores(portfolio_id: str, lookback_days: int) -> List[dict]:
    path = _data_dir() / "portfolios" / portfolio_id / "daily_scores.jsonl"
    if not path.exists():
        return []
    cutoff = (date.today() - timedelta(days=lookback_days)).isoformat()
    rows = []
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(r.get("date", "")) >= cutoff and r.get("ticker"):
                rows.append(r)
    return rows


def configured_horizons(portfolio_id: str) -> tuple[int, ...]:
    """Return a desk's declared forward-return horizons, or legacy defaults.

    This deliberately reads configuration only. Efficacy remains a derived
    measurement and does not mutate the desk config or learning state.
    """
    try:
        from data_files import load_config
        raw = load_config(portfolio_id)
        configured = (raw.get("factor_efficacy") or {}).get("horizons")
        if not isinstance(configured, list) or not configured:
            return HORIZONS
        horizons = tuple(int(value) for value in configured)
        if any(value < 1 for value in horizons) or len(set(horizons)) != len(horizons):
            return HORIZONS
        return horizons
    except (TypeError, ValueError, OSError, ImportError):
        return HORIZONS


def compute_efficacy(portfolio_id: str,
                     lookback_days: int = DEFAULT_LOOKBACK_DAYS,
                     horizons: Optional[Sequence[int]] = None) -> dict:
    """Measure every factor's IC vs forward alpha and persist the verdicts."""
    active_horizons = tuple(horizons) if horizons is not None else configured_horizons(portfolio_id)
    if not active_horizons or any(not isinstance(h, int) or h < 1 for h in active_horizons):
        raise ValueError("horizons must contain unique positive session counts")
    if len(set(active_horizons)) != len(active_horizons):
        raise ValueError("horizons must be unique")
    rows = _read_scores(portfolio_id, lookback_days)
    fresh = {
        "portfolio_id": portfolio_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "lookback_days": lookback_days,
        "benchmark": BENCHMARK,
        "horizons": list(active_horizons),
        "n_observations": 0,
        "factors": {},
    }

    if rows:
        tickers = _stride_sample(sorted({r["ticker"] for r in rows}), MAX_TICKERS)
        keep = set(tickers)
        rows = [r for r in rows if r["ticker"] in keep]

        bench = _close_series(BENCHMARK)
        series = _batch_close_series(tickers, min_sessions=max(active_horizons) + 1)
        # A throttled chunk silently shrinks the sample. Record coverage so a
        # degraded run is visible instead of reading as a complete one.
        fresh["tickers_requested"] = len(tickers)
        fresh["tickers_priced"] = len(series)
        fresh["degraded"] = bool(tickers) and len(series) < 0.6 * len(tickers)

        # horizon -> paired (factor scores, forward alpha)
        pairs: Dict[int, List[dict]] = {h: [] for h in active_horizons}
        for r in rows:
            closes = series.get(r["ticker"])
            if closes is None:
                continue
            d0 = str(r.get("date", ""))
            for h in active_horizons:
                tr = _horizon_return(closes, d0, h)
                br = _horizon_return(bench, d0, h)
                if tr is None or br is None:
                    continue
                pairs[h].append({"alpha": tr - br, "row": r})

        fresh["n_observations"] = max((len(pairs[h]) for h in active_horizons), default=0)

        for factor in FACTORS:
            ics: Dict[str, Optional[float]] = {}
            n_seen = 0
            top_a = bot_a = None
            for h in active_horizons:
                obs = [p for p in pairs[h] if isinstance(p["row"].get(factor), (int, float))]
                xs = [float(p["row"][factor]) for p in obs]
                ys = [p["alpha"] for p in obs]
                ics[str(h)] = pearson(xs, ys)
                n_seen = max(n_seen, len(obs))
                # Decile alphas from the longest configured horizon that has a
                # real sample, so a desk's declared holding period controls the
                # confirmation read.
                if len(obs) >= MIN_OBSERVATIONS:
                    ranked = sorted(zip(xs, ys))
                    k = max(1, int(len(ranked) * DECILE))
                    bot_a = sum(y for _, y in ranked[:k]) / k
                    top_a = sum(y for _, y in ranked[-k:]) / k

            present = [v for v in ics.values() if v is not None]
            ic_mean = sum(present) / len(present) if present else None
            fresh["factors"][factor] = {
                "ic": {k: (round(v, 4) if v is not None else None) for k, v in ics.items()},
                "ic_mean": round(ic_mean, 4) if ic_mean is not None else None,
                "n": n_seen,
                "top_decile_alpha": round(top_a, 2) if top_a is not None else None,
                "bottom_decile_alpha": round(bot_a, 2) if bot_a is not None else None,
                "verdict": classify(ic_mean, n_seen, top_a, bot_a),
            }

    report = merge_forward(load_efficacy(portfolio_id), fresh)
    path = _report_path(portfolio_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, indent=2))
    tmp.replace(path)
    return report


# ── merge-forward ─────────────────────────────────────────────────────────────

def _usable(report: Optional[dict]) -> bool:
    if not isinstance(report, dict):
        return False
    factors = report.get("factors")
    return bool(isinstance(factors, dict) and factors and report.get("n_observations"))


def merge_forward(prior: Optional[dict], fresh: dict) -> dict:
    """Never let a cold-cache run erase a good report.

    A run with no usable data returns the prior marked `stale`; otherwise the
    fresh report wins, carrying forward any factor the fresh run could not
    measure so coverage never silently regresses.
    """
    if not _usable(prior):
        return fresh
    if not _usable(fresh):
        carried = dict(prior)
        carried["stale"] = True
        carried["stale_reason"] = "recompute produced no usable observations; serving prior verdicts"
        # `generated_at` stays the time the verdicts were MEASURED. Stamping the
        # failed attempt's time there made a stale report read as fresh in the
        # Learning view, which matters now that recompute runs every night.
        carried["last_attempt_at"] = fresh.get("generated_at")
        return carried
    merged = dict(fresh)
    factors = dict(fresh.get("factors") or {})
    for name, cell in (prior.get("factors") or {}).items():
        if name not in factors:
            factors[name] = cell
    merged["factors"] = factors
    merged.pop("stale", None)
    merged.pop("stale_reason", None)
    return merged


# ── consumers ─────────────────────────────────────────────────────────────────

def load_efficacy(portfolio_id: str) -> Optional[dict]:
    """The last persisted report, or None. Never computes, never raises."""
    path = _report_path(portfolio_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        logging.warning("factor_efficacy: report unreadable for %s: %s", portfolio_id, e)
        return None


def inverted_factors(report: Optional[dict]) -> Set[str]:
    """Score-key names measured INVERTED. Empty on anything unusable."""
    if not isinstance(report, dict):
        return set()
    factors = report.get("factors")
    if not isinstance(factors, dict):
        return set()
    out = set()
    for name, cell in factors.items():
        if isinstance(cell, dict) and cell.get("verdict") == "INVERTED":
            out.add(name)
    return out


def format_efficacy_block(report: Optional[dict]) -> str:
    """The allocator prompt block. Empty string when there is nothing to say."""
    if not isinstance(report, dict):
        return ""
    factors = report.get("factors")
    if not isinstance(factors, dict) or not factors:
        return ""
    usable = {k: v for k, v in factors.items()
              if isinstance(v, dict) and v.get("verdict") in ("PREDICTIVE", "NEUTRAL", "INVERTED")}
    if not usable:
        return ""

    ranked = sorted(usable.items(), key=lambda kv: -(kv[1].get("ic_mean") or -9))
    lines = []
    for name, cell in ranked:
        ic = cell.get("ic_mean")
        ic_s = f"{ic:+.3f}" if ic is not None else "  n/a"
        top, bot = cell.get("top_decile_alpha"), cell.get("bottom_decile_alpha")
        spread = ""
        if top is not None and bot is not None:
            spread = f" | top-decile {top:+.1f}% vs bottom-decile {bot:+.1f}%"
        lines.append(f"    {name:<16} IC {ic_s}  {cell.get('verdict')}{spread}")

    n = report.get("n_observations", 0)
    days = report.get("lookback_days", DEFAULT_LOOKBACK_DAYS)
    bench = report.get("benchmark", BENCHMARK)
    header = (
        f"FACTOR EFFICACY — MEASURED, last {days} days, {n:,} scored-name observations "
        f"vs {bench}. This is the correlation between each factor's score and the "
        f"stock's SUBSEQUENT return relative to the benchmark. It describes THE TAPE, "
        f"not your skill:\n"
    )
    footer = (
        "\n    INVERTED = high scorers on that factor UNDERPERFORMED low scorers. "
        "Weight it against, not for. NEUTRAL = no measurable edge either way right now. "
        "These are the recent regime, not permanent truths — a factor can come back.\n"
    )
    if report.get("stale"):
        measured = str(report.get("generated_at") or "")[:10]
        footer += (
            "    NOTE: the latest recompute found no usable data; these are the previous verdicts"
            + (f", measured {measured}" if measured else "")
            + ".\n"
        )
    return header + "\n".join(lines) + footer


# ── nightly refresh ───────────────────────────────────────────────────────────

DEFAULT_PER_DESK_SECONDS = 300


class _DeskTimeout(Exception):
    """One desk's recompute outlived its own time bound."""


def _compute_with_bound(compute, portfolio_id: str, seconds: Optional[float]):
    """Run `compute(portfolio_id)`, abandoning it after `seconds` (main thread,
    POSIX). The report is written atomically only at the very end of a compute,
    so abandoning one mid-way leaves the prior report exactly as it was."""
    usable = (seconds and seconds > 0 and hasattr(signal, "setitimer")
              and threading.current_thread() is threading.main_thread())
    if not usable:
        return compute(portfolio_id)

    def _expired(signum, frame):
        raise _DeskTimeout(f"exceeded {int(seconds)}s")

    previous = signal.signal(signal.SIGALRM, _expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return compute(portfolio_id)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def refresh_all(portfolio_ids: Optional[Sequence[str]] = None, *,
                deadline_seconds: Optional[float] = None,
                per_desk_seconds: Optional[float] = DEFAULT_PER_DESK_SECONDS,
                compute=None, clock=time.monotonic) -> dict:
    """Recompute every active desk's report; one desk's failure never stops the rest.

    Telemetry, never a trading authority: it does not raise, and it can only
    replace a desk's report through `compute_efficacy`, whose merge-forward
    keeps the prior verdicts (marked stale) when a run measures nothing.

    `deadline_seconds` bounds the whole pass: no desk is started once it has
    passed. `per_desk_seconds` bounds each desk, so a hung fetch costs one desk,
    not the rest.

    Returns {"refreshed", "stale", "no_scores", "failed", "not_reached"}.
    """
    compute = compute or compute_efficacy
    if portfolio_ids is None:
        from portfolio_registry import list_portfolios
        portfolio_ids = [p.id for p in list_portfolios(active_only=True)]
    ids = list(portfolio_ids)
    result: dict = {"refreshed": [], "stale": [], "no_scores": [], "failed": {}, "not_reached": []}
    started = clock()
    for index, pid in enumerate(ids):
        if deadline_seconds is not None and clock() - started >= deadline_seconds:
            result["not_reached"] = ids[index:]
            break
        try:
            # A desk that has never been scored has nothing to measure. Writing
            # an empty report for it would only turn a 404 into a blank page.
            if not _read_scores(pid, DEFAULT_LOOKBACK_DAYS):
                result["no_scores"].append(pid)
                continue
            report = _compute_with_bound(compute, pid, per_desk_seconds)
        except BaseException as e:  # noqa: BLE001 - SystemExit/Ctrl-C re-raised below
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            logging.warning("factor_efficacy: refresh failed for %s: %s", pid, e)
            result["failed"][pid] = f"{type(e).__name__}: {e}"
            continue
        if isinstance(report, dict) and report.get("stale"):
            result["stale"].append(pid)
        else:
            result["refreshed"].append(pid)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`python3 scripts/factor_efficacy.py --refresh-all [--deadline S]`.

    Always exits 0 once it has run: the nightly job must not fail because a
    measurement did. The per-desk outcome is printed for the job log.
    """
    import argparse
    parser = argparse.ArgumentParser(description="Recompute factor efficacy for every active desk.")
    parser.add_argument("--refresh-all", action="store_true", required=True)
    parser.add_argument("--deadline", type=float, default=None,
                        help="seconds after which no further desk is started")
    parser.add_argument("--per-desk", type=float, default=DEFAULT_PER_DESK_SECONDS,
                        help="seconds one desk may take before it is abandoned")
    args = parser.parse_args(argv)
    try:
        out = refresh_all(deadline_seconds=args.deadline, per_desk_seconds=args.per_desk)
    except Exception as e:  # noqa: BLE001 - registry unreadable etc.; never fail the caller
        print(f"FACTOR EFFICACY REFRESH: could not run: {type(e).__name__}: {e}")
        return 0
    print("FACTOR EFFICACY REFRESH: "
          f"{len(out['refreshed'])} refreshed, {len(out['stale'])} kept prior (no usable data), "
          f"{len(out['no_scores'])} no scores yet, {len(out['failed'])} failed, "
          f"{len(out['not_reached'])} not reached before the deadline")
    for pid in out["stale"]:
        print(f"  kept prior verdicts: {pid}")
    for pid, why in out["failed"].items():
        print(f"  failed: {pid}: {why}")
    for pid in out["not_reached"]:
        print(f"  not reached: {pid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
