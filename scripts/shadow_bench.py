#!/usr/bin/env python3
"""Shadow bench — the counterfactual record (Phase 0.1, 2026-07-10 plan).

The July post-mortem proved the system cannot distinguish discipline from
blindness: nobody could say whether not-buying was alpha until it was
hand-computed. This module makes that question answerable mechanically,
every day, at the horizons that matter.

For every full analyze in the window it grades three cohorts against SPY
at 5 / 10 / 20 trading-day horizons, priced from the exact numbers the PM
saw on its screen (the prompt's candidate lines, via the decision trace):

  menu      — the top-N candidates shown to the PM (grades the BOARD)
  proposed  — the buys the PM asked for (grades the PM's picks)
  unbought  — menu minus proposed (grades the REST OF THE BOARD)

NOTE on `unbought` (renamed from `refused` 2026-07-21): it is *not* a
discipline signal. The decision trace records buys/sells/trims but has no
structured list of names the PM explicitly considered and declined — an
unbought ticker was usually never mentioned. So `unbought` measures
"the board minus the handful bought," which is ≈ `menu` by construction.
Do not read a positive `unbought` alpha as "refusing paid off." A genuine
discipline cohort would require the allocator to emit declined tickers.

Returns use the prompt price as entry basis and cached bars only
(scans prewarm the whole universe daily, so closes are on disk; a missing
ticker is skipped and counted, never fetched from the network here).

Output: data/portfolios/{id}/shadow_bench.json — derived data. A cold-cache
run (no benchmark bars) will NOT overwrite a good report with blanks, and
previously graded cells are carried forward (merge-forward) so coverage
never silently regresses — grades come from immutable historical closes.
Consumed by `mcr bench` and GET /api/{id}/shadow-bench.

Pre-registered checkpoint (2026-07-22): the July buy cohort at the 10-day
horizon decides whether "July buying lost money" survives.
"""
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

MENU_TOP_N = 20
HORIZONS = (5, 10, 20)
BENCHMARK = "SPY"

_CAND_LINE = re.compile(
    r"^\s{2}([A-Z][A-Z0-9.\-]{0,6}): score=(\d+)/100, \$([0-9.]+)"
)


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


# ── decision harvesting ────────────────────────────────────────────────────────

def parse_shown_candidates(prompt_text: str) -> List[dict]:
    """The candidates exactly as the PM saw them: ticker + prompt price."""
    out = []
    for line in prompt_text.splitlines():
        m = _CAND_LINE.match(line)
        if m:
            try:
                out.append({"ticker": m.group(1), "price": float(m.group(3))})
            except ValueError:
                continue
    return out


def collect_decisions(portfolio_id: str, since: str) -> List[dict]:
    """One row per (desk, date): the LAST full-mode analyze of each day."""
    ddir = _data_dir() / "portfolios" / portfolio_id / "decisions"
    if not ddir.exists():
        return []
    by_day: Dict[str, dict] = {}
    for f in sorted(ddir.glob("*.json")):
        try:
            t = json.loads(f.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        if t.get("analyze_mode") not in (None, "full"):
            continue
        ts = t.get("started_at") or ""
        if ts[:10] < since:
            continue
        steps = {s.get("step_name"): s for s in t.get("steps", [])}
        prompt = (steps.get("ai_allocator_prompt") or {}).get("prompt_text")
        if not prompt:
            continue
        shown = parse_shown_candidates(prompt)[:MENU_TOP_N]
        parsed = steps.get("ai_allocator_parse") or {}
        raw_buys = parsed.get("parsed_buys") or []
        proposed = []
        for b in raw_buys if isinstance(raw_buys, list) else []:
            if isinstance(b, dict) and b.get("ticker"):
                try:
                    proposed.append({"ticker": str(b["ticker"]),
                                     "price": float(b.get("price") or 0)})
                except (TypeError, ValueError):
                    continue
        by_day[ts[:10]] = {
            "date": ts[:10],
            "trace_id": t.get("trace_id"),
            "shown": shown,
            "proposed": proposed,
        }
    return [by_day[d] for d in sorted(by_day)]


# ── pricing (cached bars only) ─────────────────────────────────────────────────

def _close_series(ticker: str):
    """Daily closes from the disk cache; None when absent. Never hits network
    for equities (scans prewarm the universe daily); SPY may fetch once."""
    try:
        from yf_session import cached_download
        df = cached_download(ticker, period="3mo")
        if df is None or df.empty:
            return None
        closes = df["Close"]
        if hasattr(closes, "columns"):
            closes = closes.iloc[:, 0]
        closes.index = [str(i)[:10] for i in closes.index]
        return closes.dropna()
    except Exception:
        return None


def horizon_return(closes, d0: str, horizon: int) -> Optional[float]:
    """Return from the first session ≥ d0 to `horizon` sessions later.
    None when the exit bar doesn't exist yet (row too young) or d0 precedes
    the cached window."""
    if closes is None or len(closes) == 0:
        return None
    dates = list(closes.index)
    i0 = next((i for i, d in enumerate(dates) if d >= d0), None)
    if i0 is None or i0 + horizon >= len(dates):
        return None
    entry = float(closes.iloc[i0])
    exit_ = float(closes.iloc[i0 + horizon])
    if entry <= 0:
        return None
    return exit_ / entry - 1.0


def grade_cohort(entries: List[dict], d0: str, horizon: int,
                 series_cache: Dict[str, object]) -> Optional[dict]:
    """Equal-weight cohort return at prompt-price entry basis."""
    rets, skipped = [], 0
    for e in entries:
        t, p0 = e["ticker"], e.get("price") or 0
        if t not in series_cache:
            series_cache[t] = _close_series(t)
        closes = series_cache[t]
        if closes is None or p0 <= 0:
            skipped += 1
            continue
        dates = list(closes.index)
        i0 = next((i for i, d in enumerate(dates) if d >= d0), None)
        if i0 is None or i0 + horizon >= len(dates):
            skipped += 1
            continue
        # Sanity band (same philosophy as the execute path's prev-close
        # check): a prompt price wildly off the entry-day close is bad data
        # — e.g. IESC shown at $2.41 vs a real ~$600 (stale-quote artifact
        # caught by this bench's first live run). Grade truth, not poison.
        entry_close = float(closes.iloc[i0])
        if entry_close <= 0 or abs(p0 / entry_close - 1.0) > 0.5:
            skipped += 1
            continue
        exit_ = float(closes.iloc[i0 + horizon])
        rets.append(exit_ / p0 - 1.0)
    if not rets:
        return None
    return {
        "n": len(rets),
        "skipped": skipped,
        "avg_return_pct": round(100 * sum(rets) / len(rets), 2),
        "win_rate": round(sum(1 for r in rets if r > 0) / len(rets), 3),
    }


# ── merge-forward: never let coverage silently regress ─────────────────────────

_COHORTS = ("menu", "proposed", "unbought")


def _prior_cohort(horizon: dict, cohort: str) -> Optional[dict]:
    """Read a cohort cell from a prior horizon dict, migrating the legacy
    `refused` key to `unbought` (reports written before 2026-07-21)."""
    if cohort == "unbought" and horizon.get("unbought") is None:
        return horizon.get("refused")
    return horizon.get(cohort)


def _migrate_horizon(horizon: dict) -> dict:
    """A prior horizon dict copied with `refused` renamed to `unbought`."""
    return {
        "spy_pct": horizon.get("spy_pct"),
        "menu": horizon.get("menu"),
        "proposed": horizon.get("proposed"),
        "unbought": _prior_cohort(horizon, "unbought"),
    }


def _load_prior_report(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _merge_forward(new_rows: List[dict], prior_rows: List[dict]) -> List[dict]:
    """Carry prior graded cells into the new report wherever the new run lost
    them (cold cache) or graded fewer names than before. Grades derive from
    immutable historical closes, so a cell that graded once stays valid — the
    only reason it would shrink or vanish is a missing bar this run. Same-date
    only: decisions that aged out of the window are dropped, not resurrected."""
    prior_by_date = {r.get("date"): r for r in prior_rows}
    for row in new_rows:
        prior = prior_by_date.get(row.get("date"))
        if not prior:
            continue
        prior_h = prior.get("horizons", {}) or {}
        row_h = row.setdefault("horizons", {})
        for h in HORIZONS:
            hk = str(h)
            old = prior_h.get(hk)
            if not old:
                continue
            new = row_h.get(hk)
            if not new:
                # Whole horizon vanished this run — restore it wholesale.
                row_h[hk] = _migrate_horizon(old)
                continue
            for c in _COHORTS:
                ov, nv = _prior_cohort(old, c), new.get(c)
                if nv is None and ov is not None:
                    new[c] = ov                                   # lost → restore
                elif nv is not None and ov is not None and ov.get("n", 0) > nv.get("n", 0):
                    new[c] = ov                                   # prior more complete
            if new.get("spy_pct") is None and old.get("spy_pct") is not None:
                new["spy_pct"] = old["spy_pct"]
    return new_rows


# ── the bench ──────────────────────────────────────────────────────────────────

def run_bench(portfolio_id: str, lookback_days: int = 30) -> dict:
    """Rebuild the shadow bench for one desk. Returns the report it wrote.

    Cold-cache safety (2026-07-21): if the benchmark bars are unavailable the
    run is uncalibrated — it keeps the last good report rather than clobbering
    it with blanks. Otherwise prior graded cells are merged forward so coverage
    can only grow."""
    import pandas as pd
    since = (pd.Timestamp.now() - pd.Timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    decisions = collect_decisions(portfolio_id, since=since)
    spy = _close_series(BENCHMARK)
    out = _data_dir() / "portfolios" / portfolio_id / "shadow_bench.json"
    prior = _load_prior_report(out)

    # Without the benchmark, nothing can be graded against SPY. Never overwrite
    # a good report with a blind run — return the prior, flagged stale.
    if spy is None and prior is not None:
        stale = dict(prior)
        stale["stale"] = True
        stale["write_skipped_reason"] = "benchmark_unavailable"
        print(f"[bench] {portfolio_id}: benchmark ({BENCHMARK}) bars unavailable "
              f"(cold cache) — kept prior report, not overwritten")
        return stale

    series_cache: Dict[str, object] = {}
    rows = []
    for dec in decisions:
        unbought = [s for s in dec["shown"]
                    if s["ticker"] not in {p["ticker"] for p in dec["proposed"]}]
        row = {"date": dec["date"], "trace_id": dec["trace_id"],
               "shown_n": len(dec["shown"]), "proposed_n": len(dec["proposed"]),
               "horizons": {}}
        for h in HORIZONS:
            spy_ret = horizon_return(spy, dec["date"], h)
            entry = {
                "spy_pct": round(100 * spy_ret, 2) if spy_ret is not None else None,
                "menu": grade_cohort(dec["shown"], dec["date"], h, series_cache),
                "proposed": grade_cohort(dec["proposed"], dec["date"], h, series_cache),
                "unbought": grade_cohort(unbought, dec["date"], h, series_cache),
            }
            if any(v for k, v in entry.items() if k != "spy_pct"):
                row["horizons"][str(h)] = entry
        rows.append(row)

    if prior is not None:
        rows = _merge_forward(rows, prior.get("decisions", []))

    report = {
        "portfolio_id": portfolio_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "lookback_days": lookback_days,
        "decisions": rows,
        "summary": summarize(rows),
    }
    if spy is None:
        report["benchmark_unavailable"] = True   # first-ever run with a cold cache
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=1))
    tmp.replace(out)
    return report


def summarize(rows: List[dict]) -> dict:
    """Across all graded decisions: cohort-vs-SPY alpha per horizon."""
    agg: Dict[str, dict] = {}
    for h in HORIZONS:
        hk = str(h)
        buckets = {"menu": [], "proposed": [], "unbought": []}
        spy_vals = []
        for row in rows:
            hz = row.get("horizons", {}).get(hk)
            if not hz:
                continue
            if hz.get("spy_pct") is not None:
                spy_vals.append(hz["spy_pct"])
            for k in buckets:
                if hz.get(k):
                    buckets[k].append(hz[k]["avg_return_pct"])
        entry = {"decisions_graded": max((len(v) for v in buckets.values()), default=0),
                 "spy_avg_pct": round(sum(spy_vals) / len(spy_vals), 2) if spy_vals else None}
        for k, vals in buckets.items():
            if vals:
                avg = round(sum(vals) / len(vals), 2)
                entry[k] = {"avg_return_pct": avg,
                            "alpha_vs_spy_pct": round(avg - entry["spy_avg_pct"], 2)
                            if entry["spy_avg_pct"] is not None else None}
            else:
                entry[k] = None
        agg[hk] = entry
    return agg


def run_bench_all(lookback_days: int = 30) -> dict:
    """Bench every active desk; returns {portfolio_id: summary}."""
    reg_file = _data_dir() / "portfolios.json"
    try:
        reg = json.loads(reg_file.read_text()).get("portfolios", {})
    except (OSError, json.JSONDecodeError) as e:
        print(f"[bench] registry unreadable: {e}")
        return {}
    out = {}
    for pid, meta in reg.items():
        if not meta.get("active"):
            continue
        try:
            out[pid] = run_bench(pid, lookback_days=lookback_days)["summary"]
        except Exception as e:
            print(f"[bench] {pid} failed (non-fatal): {e}")
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Shadow bench — grade menus, picks, refusals vs SPY")
    ap.add_argument("--portfolio", help="one desk (default: all active)")
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()
    if args.portfolio:
        rep = run_bench(args.portfolio, lookback_days=args.days)
        print(json.dumps(rep["summary"], indent=2))
    else:
        for pid, summary in run_bench_all(lookback_days=args.days).items():
            print(f"\n═══ {pid} ═══")
            print(json.dumps(summary, indent=2))
