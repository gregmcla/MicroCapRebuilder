"""Build rich per-trade detail block for Claude's analyze prompt.

Replaces the aggregate-stats trade history block with the last N closed trades
shown one-by-one: entry reasoning, factor scores at entry, regime, outcome, exit
summary, pattern tags. Lets Claude reason about its prior decisions specifically.
"""
import ast
import json
import os
from pathlib import Path
from typing import List, Dict, Any

import pandas as pd


def _data_dir() -> Path:
    return Path(os.environ.get("MCR_DATA_DIR") or (Path(__file__).parent.parent / "data"))


def _parse_list(raw) -> list:
    """Handle Python list-repr ('[a, b]') and JSON list strings."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return []
    if isinstance(raw, list):
        return raw
    s = str(raw).strip()
    if not s or s in ("[]", "{}"):
        return []
    try:
        return json.loads(s)
    except (json.JSONDecodeError, ValueError):
        try:
            v = ast.literal_eval(s)
            return v if isinstance(v, list) else []
        except (ValueError, SyntaxError):
            return []


def _parse_json(raw) -> dict:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return {}
    s = str(raw).strip()
    if not s or s == "{}":
        return {}
    try:
        return json.loads(s)
    except (json.JSONDecodeError, ValueError):
        return {}


def closed_trades_since(portfolio_id: str, since_iso: str) -> Dict[str, Any] | None:
    """Mechanical scorecard: closed-trade outcomes since a timestamp.

    Reads post_mortems.csv directly (the ledger's exit record). Returns
    {"n", "wins", "losses", "avg_pnl_pct", "total_pnl"} — n may be 0 —
    or None when the ledger is missing/unreadable or the timestamp is
    unparseable. Used by the journal accountability block in the allocator
    prompt, so it must never raise.
    """
    pm_file = _data_dir() / "portfolios" / portfolio_id / "post_mortems.csv"
    if not pm_file.exists():
        return None
    try:
        since = pd.to_datetime(since_iso)
        if pd.isna(since):
            return None
    except (ValueError, TypeError):
        return None
    try:
        pm = pd.read_csv(pm_file, dtype=str)
    except Exception as e:
        print(f"  [recent_trades] post_mortems read failed (non-fatal): {e}")
        return None
    empty = {"n": 0, "wins": 0, "losses": 0, "avg_pnl_pct": 0.0, "total_pnl": 0.0}
    if pm.empty or "close_date" not in pm.columns:
        return empty
    dates = pd.to_datetime(pm["close_date"], errors="coerce", format="mixed")
    pnl_pct = pd.to_numeric(pm.get("pnl_pct"), errors="coerce")
    pnl = pd.to_numeric(pm.get("pnl"), errors="coerce")
    mask = dates.notna() & (dates >= since) & pnl_pct.notna()
    n = int(mask.sum())
    if n == 0:
        return empty
    sel_pct = pnl_pct[mask]
    wins = int((sel_pct > 0).sum())
    return {
        "n": n,
        "wins": wins,
        "losses": n - wins,
        "avg_pnl_pct": float(sel_pct.mean()),
        "total_pnl": float(pnl[mask].fillna(0.0).sum()),
    }


def get_recent_trade_details(portfolio_id: str, limit: int = 15) -> List[Dict[str, Any]]:
    """Return the last N closed trades with rich per-trade detail.

    Joins transactions.csv (BUY rows for entry context) with post_mortems.csv
    (exit context) using buy_transaction_id — avoids the ticker-only matching
    bug that plagues factor_learning.py.
    """
    pdir = _data_dir() / "portfolios" / portfolio_id
    tx_file = pdir / "transactions.csv"
    pm_file = pdir / "post_mortems.csv"
    if not tx_file.exists() or not pm_file.exists():
        return []

    try:
        tx = pd.read_csv(tx_file, dtype=str)
        pm = pd.read_csv(pm_file, dtype=str)
    except Exception:
        return []
    if pm.empty:
        return []

    pm["close_date"] = pd.to_datetime(pm["close_date"], errors="coerce", format="mixed")
    # Clear Memory's history option: trades closed before that day stay in the
    # books but no longer reach the PM or its post-trade reflection.
    from memory_clear import history_hidden_before
    hidden_before = history_hidden_before(portfolio_id)
    if hidden_before:
        pm = pm[pm["close_date"].map(
            lambda d: not pd.isna(d) and d.date().isoformat() >= hidden_before)]
        if pm.empty:
            return []
    pm = pm.sort_values("close_date", ascending=False).head(limit)

    buys = tx[tx["action"] == "BUY"].set_index("transaction_id", drop=False)
    out: List[Dict[str, Any]] = []
    for _, row in pm.iterrows():
        buy_id = row.get("buy_transaction_id", "")
        buy = buys.loc[buy_id] if buy_id in buys.index else None

        factor_scores = _parse_json(buy["factor_scores"]) if buy is not None else {}
        # Exclude fundamental factors that defaulted to 50 (no real data) from top-factors display
        _FUNDAMENTAL_DEFAULTS = {"earnings_growth", "quality"}
        top_factors = sorted(
            (
                (k, int(float(v))) for k, v in factor_scores.items()
                if v not in (None, "")
                and not (k in _FUNDAMENTAL_DEFAULTS and int(float(v)) == 50)
            ),
            key=lambda kv: -kv[1],
        )[:3]

        rationale = _parse_json(buy["trade_rationale"]) if buy is not None else {}
        entry_reasoning = rationale.get("ai_reasoning") or rationale.get("quant_reason") or ""

        out.append({
            "ticker": row["ticker"],
            "entry_date": str(buy["date"])[:10] if buy is not None else "",
            "exit_date": str(row["close_date"])[:10],
            "pnl_pct": float(row.get("pnl_pct") or 0.0),
            "holding_days": int(float(row.get("holding_days") or 0)),
            "regime": row.get("regime_at_entry") or "UNKNOWN",
            "exit_reason": row.get("exit_reason") or "",
            "entry_reasoning": entry_reasoning,
            "top_factors": top_factors,
            "exit_summary": (row.get("summary") or "")[:200],
            "pattern_tags": _parse_list(row.get("pattern_tags")),
        })
    return out


def format_trade_history_block(trades: List[Dict[str, Any]]) -> str:
    """Render trades as a multiline string for prompt injection."""
    if not trades:
        return ""
    wins = sum(1 for t in trades if t["pnl_pct"] > 0)
    header = (
        f"YOUR RECENT TRADE DECISIONS ({len(trades)} most recent closes, "
        f"{wins} winners / {len(trades) - wins} losers):\n"
        "Each entry shows what you said at entry, the factor scores you saw, and what happened.\n"
        "Look for systematic patterns — entries you'd want to repeat or avoid.\n\n"
    )
    lines = []
    for t in trades:
        factors_str = ", ".join(f"{k}={v}" for k, v in t["top_factors"]) or "n/a"
        tags_str = f" [{', '.join(t['pattern_tags'])}]" if t["pattern_tags"] else ""
        lines.append(
            f"  {t['ticker']:6} {t['entry_date']} → {t['exit_date']} "
            f"({t['holding_days']}d, {t['regime']}) "
            f"{t['pnl_pct']:+.1f}% [{t['exit_reason']}]\n"
            f"    Top factors at entry: {factors_str}\n"
            f"    You said: \"{t['entry_reasoning']}\"\n"
            f"    Outcome: {t['exit_summary']}{tags_str}\n"
        )
    return header + "\n".join(lines) + "\n"


def cluster_by_dominant_factor(trades: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Group trades by their #1 entry factor. Trades with no top_factors → 'unknown' bucket."""
    clusters: Dict[str, List[Dict[str, Any]]] = {}
    for t in trades:
        tf = t.get("top_factors") or []
        key = tf[0][0] if tf else "unknown"
        clusters.setdefault(key, []).append(t)
    return clusters


def format_clustered_history_block(trades: List[Dict[str, Any]]) -> str:
    """Cluster trades by dominant entry factor and render win/loss/avg-P&L per cluster."""
    if not trades:
        return ""
    clusters = cluster_by_dominant_factor(trades)
    ordered = sorted(clusters.items(), key=lambda kv: -len(kv[1]))
    lines = []
    for factor, group in ordered:
        wins = sum(1 for t in group if t["pnl_pct"] > 0)
        losses = len(group) - wins
        win_rate = (wins / len(group) * 100) if group else 0.0
        avg_pnl = sum(t["pnl_pct"] for t in group) / len(group)
        avg_hold = sum(t.get("holding_days") or 0 for t in group) / len(group)
        sample = ", ".join(
            f"{t['ticker']}({t['pnl_pct']:+.0f}%)"
            for t in sorted(group, key=lambda x: -x["pnl_pct"])[:5]
        )
        lines.append(
            f"  {factor:18} {len(group)} trades, {wins}W/{losses}L "
            f"({win_rate:.0f}% win), {avg_pnl:+.1f}% avg, {avg_hold:.0f}d avg hold\n"
            f"    Top by P&L: {sample}\n"
        )
    header = (
        f"\nTRADES CLUSTERED BY DOMINANT ENTRY FACTOR ({len(trades)} closes):\n"
        "What kinds of entries have actually paid off — and which haven't.\n\n"
    )
    return header + "".join(lines)


def track_record(portfolio_id: str) -> Dict[str, Any]:
    """How much experience this desk actually has of its OWN.

    Lessons come from CLOSES — an open position has taught nothing yet. A desk
    with zero closes holds only inherited belief: a fork is seeded at birth with
    its parent's journal tail, and every desk receives CROSS-PORTFOLIO
    OBSERVATIONS pooled from other books. Without this the allocation prompt
    introduces that text as "your own notes ... written by you, for you", and
    one journal rewrite later the desk is citing another desk's trades as
    "my proven edge" (maxfork/max, 2026-07-22).

    Returns {"trades", "closes", "has_own_evidence"}. Feeds the prompt, so it
    must never raise.
    """
    pdir = _data_dir() / "portfolios" / portfolio_id
    trades = 0
    closes = 0
    try:
        tx = pdir / "transactions.csv"
        if tx.exists():
            trades = len(pd.read_csv(tx, dtype=str))
    except Exception as e:
        print(f"  [recent_trades] transactions read failed (non-fatal): {e}")
    try:
        pm = pdir / "post_mortems.csv"
        if pm.exists():
            closes = len(pd.read_csv(pm, dtype=str))
    except Exception as e:
        print(f"  [recent_trades] post_mortems read failed (non-fatal): {e}")
    return {"trades": trades, "closes": closes, "has_own_evidence": closes > 0}
