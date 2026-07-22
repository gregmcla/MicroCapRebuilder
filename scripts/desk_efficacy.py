#!/usr/bin/env python3
"""Per-desk efficacy: is each desk actually beating its benchmark? (audit Phase 14)

The top-level "is the system working" question. Realized P&L can be positive
while a desk badly trails a rising market (unloved: +6% return, −8 alpha). This
prints, per desk: lifetime return, benchmark return over the SAME window, alpha,
and the trade stats (win rate, payoff ratio, expectancy) — so a sustained
negative-alpha desk is visible continuously, not discovered in an audit.

Read-only. Fetches each desk's benchmark via the cached session.

    .venv/bin/python scripts/desk_efficacy.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# Default benchmark per desk universe; overridden by config.benchmark_symbol.
_DEFAULT_BENCH = "SPY"


def _desks() -> list[str]:
    reg = json.loads((DATA_DIR / "portfolios.json").read_text())
    return list(reg.get("portfolios", {}))


def _bench_return(symbol: str, start: str, end: str) -> float | None:
    try:
        from yf_session import cached_download
        df = cached_download(symbol, start=start, progress=False, auto_adjust=True)
        if df is None or df.empty:
            return None
        closes = df["Close"]
        if isinstance(closes, pd.DataFrame):
            closes = closes.iloc[:, 0]
        closes = closes.dropna()
        closes.index = pd.to_datetime(closes.index)
        end_ts = pd.Timestamp(end)
        upto = closes[closes.index <= end_ts]
        if len(upto) < 2:
            return None
        return (float(upto.iloc[-1]) / float(closes.iloc[0]) - 1) * 100
    except Exception:
        return None


def _realized_stats(pid: str):
    """FIFO realized P&L per closed lot → (win_rate, payoff, expectancy, n)."""
    f = DATA_DIR / "portfolios" / pid / "transactions.csv"
    if not f.exists():
        return None
    t = pd.read_csv(f)
    if t.empty or "action" not in t.columns:
        return None
    t = t.sort_values("date", kind="stable")
    closed = []
    for tk, g in t.groupby("ticker"):
        sh = 0.0; cost = 0.0
        for _, r in g.iterrows():
            a = str(r.get("action", "")).upper()
            try:
                px = float(r["price"]); n = float(r["shares"])
            except Exception:
                continue
            if a == "BUY" and n > 0:
                sh += n; cost += n * px
            elif a == "SELL" and sh > 0:
                use = min(n, sh); avg = cost / sh
                closed.append(use * (px - avg))
                cost -= avg * use; sh -= use
    if not closed:
        return None
    wins = [c for c in closed if c > 0]; losses = [c for c in closed if c <= 0]
    wr = len(wins) / len(closed) * 100
    aw = (sum(wins) / len(wins)) if wins else 0.0
    al = (sum(losses) / len(losses)) if losses else 0.0
    payoff = (aw / abs(al)) if al else float("inf")
    exp = sum(closed) / len(closed)
    return wr, payoff, exp, len(closed)


def main() -> int:
    print(f"\n{'DESK':30}{'days':>6}{'return%':>9}{'bench%':>9}{'alpha':>8}"
          f"{'win%':>7}{'payoff':>8}{'expect$':>10}")
    print("-" * 87)
    beat = 0; total = 0
    for pid in _desks():
        snap_f = DATA_DIR / "portfolios" / pid / "daily_snapshots.csv"
        cfg_f = DATA_DIR / "portfolios" / pid / "config.json"
        if not snap_f.exists():
            continue
        d = pd.read_csv(snap_f)
        if d.empty or "total_equity" not in d.columns or len(d) < 2:
            continue
        dc = next((c for c in d.columns if "date" in c.lower()), None)
        if not dc:
            continue
        d = d.sort_values(dc)
        start_d, end_d = str(d[dc].iloc[0])[:10], str(d[dc].iloc[-1])[:10]
        days = (pd.Timestamp(end_d) - pd.Timestamp(start_d)).days
        cfg = json.loads(cfg_f.read_text()) if cfg_f.exists() else {}
        start_eq = float(cfg.get("starting_capital", d["total_equity"].iloc[0]))
        end_eq = float(d["total_equity"].iloc[-1])
        ret = (end_eq / start_eq - 1) * 100 if start_eq > 0 else 0.0
        bench = str(cfg.get("benchmark_symbol", _DEFAULT_BENCH))
        br = _bench_return(bench, start_d, end_d)
        alpha = (ret - br) if br is not None else None
        stats = _realized_stats(pid)
        wr = f"{stats[0]:.0f}" if stats else "—"
        payoff = f"{stats[1]:.1f}" if stats and stats[1] != float("inf") else "—"
        exp = f"{stats[2]:,.0f}" if stats else "—"
        total += 1
        if alpha is not None and alpha > 0:
            beat += 1
        flag = "" if (alpha is None or alpha >= -2) else "  ⚠ underperforming"
        print(f"{pid:30}{days:>6}{ret:>8.1f}%"
              f"{(f'{br:.1f}%' if br is not None else '  n/a'):>9}"
              f"{(f'{alpha:+.1f}' if alpha is not None else ' n/a'):>8}"
              f"{wr:>7}{payoff:>8}{exp:>10}{flag}")
    print("-" * 87)
    print(f"\n{beat} of {total} desks beat their benchmark (positive alpha).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
