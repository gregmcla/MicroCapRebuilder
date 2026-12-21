#!/usr/bin/env python3
"""
Post-Mortem Analysis Module for GScott.

Learns from every closed trade by:
- Comparing entry rationale with actual outcome
- Identifying what worked and what failed
- Tagging patterns for future reference
- Generating actionable recommendations

Every closed trade gets a "lesson learned."
"""

import json
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional
from pathlib import Path

import pandas as pd

from pandas_compat import concat_rows

# ─── Paths ───
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR.parent / "data"
TRANSACTIONS_FILE = DATA_DIR / "transactions.csv"
RATIONALES_FILE = DATA_DIR / "trade_rationales.jsonl"
POST_MORTEMS_FILE = DATA_DIR / "post_mortems.csv"


@dataclass
class PostMortem:
    """Post-mortem analysis for a closed trade."""
    transaction_id: str  # Links to the SELL transaction
    buy_transaction_id: str  # Links to the original BUY
    ticker: str
    close_date: str

    # Outcome
    entry_price: float
    exit_price: float
    pnl: float
    pnl_pct: float
    exit_reason: str  # STOP_LOSS, TAKE_PROFIT, MANUAL, SIGNAL
    holding_days: int

    # Entry context
    regime_at_entry: str
    regime_at_exit: str
    composite_score_at_entry: float
    signal_rank_at_entry: int

    # Analysis
    summary: str
    what_worked: List[str] = field(default_factory=list)
    what_failed: List[str] = field(default_factory=list)
    pattern_tags: List[str] = field(default_factory=list)
    recommendation: str = ""


class PostMortemAnalyzer:
    """Analyzes closed trades and generates post-mortems."""

    # Pattern tags
    PATTERNS = {
        "quick_stop": "Stopped out within 3 days",
        "quick_profit": "Hit take profit within 5 days",
        "regime_change": "Regime changed during holding period",
        "momentum_reversal": "High momentum score but lost money",
        "volatility_spike": "High volatility score but got stopped",
        "low_rank_winner": "Ranked #3+ but still profitable",
        "top_pick_loser": "Ranked #1 but lost money",
        "extended_hold": "Held for 30+ days",
    }

    def __init__(self):
        self.transactions_df = self._load_transactions()
        self.rationales = self._load_rationales()

    def _load_transactions(self) -> pd.DataFrame:
        """Load transactions."""
        if not TRANSACTIONS_FILE.exists():
            return pd.DataFrame()
        df = pd.read_csv(TRANSACTIONS_FILE)
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"])
        return df

    def _load_rationales(self) -> Dict[str, dict]:
        """Load trade rationales indexed by transaction_id."""
        rationales = {}
        if not RATIONALES_FILE.exists():
            return rationales

        with open(RATIONALES_FILE, "r") as f:
            for line in f:
                if line.strip():
                    try:
                        data = json.loads(line)
                        rationales[data.get("transaction_id", "")] = data
                    except json.JSONDecodeError:
                        pass
        return rationales

    def analyze_trade(
        self,
        sell_txn: dict,
        buy_txn: dict,
        current_regime: str = "UNKNOWN",
        avg_cost: float = None,
    ) -> PostMortem:
        """
        Generate post-mortem for a closed trade.

        Args:
            sell_txn: The SELL transaction dict
            buy_txn: The original BUY transaction dict
            current_regime: Current market regime

        Returns:
            PostMortem object with analysis
        """
        ticker = sell_txn["ticker"]
        # Audit 11.5: use the position's weighted-average cost basis when the
        # caller can supply it. buy_txn["price"] is only the LAST buy's price,
        # which mis-attributes P&L on positions built from multiple buys ($197K
        # of mis-attribution across the fleet, feeding factor_learning/bayesian/
        # reflection). Falls back to the last-buy price when avg_cost is absent.
        try:
            entry_price = float(avg_cost) if avg_cost and float(avg_cost) > 0 else float(buy_txn["price"])
        except (TypeError, ValueError):
            entry_price = float(buy_txn["price"])
        exit_price = sell_txn["price"]
        shares = sell_txn["shares"]

        pnl = (exit_price - entry_price) * shares
        pnl_pct = ((exit_price - entry_price) / entry_price) * 100

        # Calculate holding days
        buy_date = pd.to_datetime(buy_txn["date"])
        sell_date = pd.to_datetime(sell_txn["date"])
        holding_days = (sell_date - buy_date).days

        # Get entry context
        regime_at_entry = buy_txn.get("regime_at_entry", "UNKNOWN")
        composite_score = buy_txn.get("composite_score", 0)
        signal_rank = buy_txn.get("signal_rank", 0)

        factor_scores = parse_factor_scores(buy_txn.get("factor_scores", ""))
        exit_reason = sell_txn.get("reason", "MANUAL")
        analysis = build_outcome_analysis(
            ticker=ticker, pnl=pnl, pnl_pct=pnl_pct, holding_days=holding_days,
            exit_reason=exit_reason, regime_at_entry=regime_at_entry,
            current_regime=current_regime, signal_rank=signal_rank,
            factor_scores=factor_scores,
        )
        summary = analysis["summary"]
        what_worked = analysis["what_worked"]
        what_failed = analysis["what_failed"]
        pattern_tags = analysis["pattern_tags"]
        recommendation = analysis["recommendation"]

        return PostMortem(
            transaction_id=sell_txn.get("transaction_id", ""),
            buy_transaction_id=buy_txn.get("transaction_id", ""),
            ticker=ticker,
            close_date=sell_txn["date"] if isinstance(sell_txn["date"], str) else sell_txn["date"].isoformat(),
            entry_price=entry_price,
            exit_price=exit_price,
            pnl=round(pnl, 2),
            pnl_pct=round(pnl_pct, 2),
            exit_reason=exit_reason,
            holding_days=holding_days,
            regime_at_entry=regime_at_entry,
            regime_at_exit=current_regime,
            composite_score_at_entry=composite_score,
            signal_rank_at_entry=signal_rank,
            summary=summary,
            what_worked=what_worked,
            what_failed=what_failed,
            pattern_tags=pattern_tags,
            recommendation=recommendation,
        )

    def _generate_recommendation(
        self,
        pnl_pct: float,
        exit_reason: str,
        pattern_tags: List[str],
        what_failed: List[str],
        factor_scores: Dict[str, float],
    ) -> str:
        """Generate actionable recommendation from analysis."""
        return generate_recommendation(pnl_pct, exit_reason, pattern_tags, what_failed, factor_scores)


def parse_factor_scores(value) -> Dict[str, float]:
    """The factor-score dict stored on a ledger buy row (empty when absent or unparsable)."""
    factor_scores = {}
    if value and isinstance(value, str):
        try:
            factor_scores = json.loads(value)
        except json.JSONDecodeError:
            pass
    return factor_scores


def build_outcome_analysis(
    *,
    ticker: str,
    pnl: float,
    pnl_pct: float,
    holding_days: int,
    exit_reason: str,
    regime_at_entry,
    current_regime: str,
    signal_rank,
    factor_scores: Dict[str, float],
) -> Dict[str, object]:
    """The rule-based write-up of one closed trade: summary, what worked/failed, tags, recommendation.

    Pure and deterministic (no model call, no I/O): everything follows from the
    numbers and entry context passed in. ``PostMortemAnalyzer.analyze_trade`` and
    the cost-basis restatement both call it, so a restated row reads the way a
    freshly written one would.
    """
    # Analyze what worked and what failed
    what_worked = []
    what_failed = []
    pattern_tags = []

    # Outcome-based analysis
    if pnl >= 0:
        what_worked.append(f"Trade was profitable: {pnl_pct:+.1f}%")
        if exit_reason == "TAKE_PROFIT":
            what_worked.append("Hit take profit target as planned")
    else:
        what_failed.append(f"Trade lost money: {pnl_pct:.1f}%")
        if exit_reason == "STOP_LOSS":
            what_failed.append("Stop loss triggered - thesis invalidated")

    # Factor-based analysis
    if factor_scores:
        top_factor = max(factor_scores.items(), key=lambda x: x[1])
        if pnl >= 0:
            what_worked.append(f"Strong {top_factor[0]} score ({top_factor[1]:.0f}) contributed to success")
        else:
            what_failed.append(f"High {top_factor[0]} score ({top_factor[1]:.0f}) didn't prevent loss")

    # Holding period analysis
    if holding_days <= 3:
        if pnl < 0:
            pattern_tags.append("quick_stop")
            what_failed.append("Stopped out very quickly - entry timing may be off")
    elif holding_days <= 5 and exit_reason == "TAKE_PROFIT":
        pattern_tags.append("quick_profit")
        what_worked.append("Quick profit - momentum thesis played out fast")
    elif holding_days >= 30:
        pattern_tags.append("extended_hold")

    # Regime analysis
    if regime_at_entry != current_regime and regime_at_entry != "UNKNOWN":
        pattern_tags.append("regime_change")
        if pnl < 0:
            what_failed.append(f"Regime changed from {regime_at_entry} to {current_regime} during hold")

    # Rank analysis
    if signal_rank == 1 and pnl < 0:
        pattern_tags.append("top_pick_loser")
        what_failed.append("Was top-ranked pick but still lost - scoring may need adjustment")
    elif signal_rank >= 3 and pnl >= 0:
        pattern_tags.append("low_rank_winner")
        what_worked.append(f"Ranked #{signal_rank} but still profitable - diversification pays")

    # Factor-specific patterns
    if factor_scores:
        momentum = factor_scores.get("momentum", 0)
        volatility = factor_scores.get("volatility", 0)

        if momentum >= 70 and pnl < 0:
            pattern_tags.append("momentum_reversal")
            what_failed.append("High momentum didn't sustain - possible reversal")

        if volatility >= 70 and exit_reason == "STOP_LOSS":
            pattern_tags.append("volatility_spike")

    # Generate summary
    if pnl >= 0:
        if exit_reason == "TAKE_PROFIT":
            summary = f"Successful trade: {ticker} hit target for {pnl_pct:+.1f}% in {holding_days} days"
        else:
            summary = f"Profitable exit: {ticker} closed at {pnl_pct:+.1f}%"
    else:
        if exit_reason == "STOP_LOSS":
            summary = f"Stop loss: {ticker} lost {abs(pnl_pct):.1f}% in {holding_days} days"
        else:
            summary = f"Loss taken: {ticker} closed at {pnl_pct:.1f}%"

    # Generate recommendation
    recommendation = generate_recommendation(
        pnl_pct, exit_reason, pattern_tags, what_failed, factor_scores
    )

    return {
        "summary": summary,
        "what_worked": what_worked,
        "what_failed": what_failed,
        "pattern_tags": pattern_tags,
        "recommendation": recommendation,
    }


def generate_recommendation(
    pnl_pct: float,
    exit_reason: str,
    pattern_tags: List[str],
    what_failed: List[str],
    factor_scores: Dict[str, float],
) -> str:
    """Generate actionable recommendation from analysis."""
    if pnl_pct >= 0:
        if "quick_profit" in pattern_tags:
            return "Consider trailing stops to capture more upside on quick movers"
        return "Continue current strategy - trade executed as planned"

    # Loss-based recommendations
    if "quick_stop" in pattern_tags:
        return "Review entry timing - consider waiting for pullbacks before entry"

    if "momentum_reversal" in pattern_tags:
        return "Add confirmation signals before buying high-momentum stocks"

    if "regime_change" in pattern_tags:
        return "Monitor regime more closely - consider tighter stops during transitions"

    if "top_pick_loser" in pattern_tags:
        return "Review scoring weights - top picks shouldn't consistently lose"

    if exit_reason == "STOP_LOSS":
        return "Stop loss worked as intended - review if stop level was appropriate"

    return "Document lessons and move on - losses are part of trading"


def save_post_mortem(post_mortem: PostMortem, portfolio_id: str = None):
    """Save post-mortem to per-portfolio CSV file."""
    from data_files import get_post_mortems_file
    target = get_post_mortems_file(portfolio_id) if portfolio_id else POST_MORTEMS_FILE

    data = asdict(post_mortem)
    data["what_worked"] = json.dumps(data["what_worked"])
    data["what_failed"] = json.dumps(data["what_failed"])
    data["pattern_tags"] = json.dumps(data["pattern_tags"])

    df_new = pd.DataFrame([data])

    if target.exists():
        df_existing = pd.read_csv(target)
        df_combined = concat_rows([df_existing, df_new])
    else:
        df_combined = df_new

    df_combined.to_csv(target, index=False)


def load_post_mortems(portfolio_id: str = None) -> List[PostMortem]:
    """Load all post-mortems from file."""
    from data_files import get_post_mortems_file
    target = get_post_mortems_file(portfolio_id) if portfolio_id else POST_MORTEMS_FILE
    if not target.exists():
        return []

    df = pd.read_csv(target)
    post_mortems = []

    for _, row in df.iterrows():
        # Parse JSON strings back to lists
        what_worked = json.loads(row.get("what_worked", "[]"))
        what_failed = json.loads(row.get("what_failed", "[]"))
        pattern_tags = json.loads(row.get("pattern_tags", "[]"))

        pm = PostMortem(
            transaction_id=row["transaction_id"],
            buy_transaction_id=row["buy_transaction_id"],
            ticker=row["ticker"],
            close_date=row["close_date"],
            entry_price=row["entry_price"],
            exit_price=row["exit_price"],
            pnl=row["pnl"],
            pnl_pct=row["pnl_pct"],
            exit_reason=row["exit_reason"],
            holding_days=row["holding_days"],
            regime_at_entry=row["regime_at_entry"],
            regime_at_exit=row["regime_at_exit"],
            composite_score_at_entry=row["composite_score_at_entry"],
            signal_rank_at_entry=row["signal_rank_at_entry"],
            summary=row["summary"],
            what_worked=what_worked,
            what_failed=what_failed,
            pattern_tags=pattern_tags,
            recommendation=row["recommendation"],
        )
        post_mortems.append(pm)

    return post_mortems


def get_portfolio_trade_summary(portfolio_id: str, max_trades: int = 20) -> Optional[dict]:
    """Build a concise trade history summary for Claude's allocation prompt."""
    pms = load_post_mortems(portfolio_id=portfolio_id)
    if not pms or len(pms) < 3:
        return None

    recent = pms[-max_trades:]
    wins = [p for p in recent if p.pnl > 0]
    losses = [p for p in recent if p.pnl <= 0]
    win_rate = len(wins) / len(recent) * 100 if recent else 0

    avg_win = sum(p.pnl_pct for p in wins) / len(wins) if wins else 0
    avg_loss = sum(p.pnl_pct for p in losses) / len(losses) if losses else 0
    avg_hold = sum(max(0, p.holding_days) for p in recent) / len(recent) if recent else 0

    from collections import Counter
    tag_counter = Counter()
    for p in recent:
        for tag in p.pattern_tags:
            tag_counter[tag] += 1
    top_patterns = [tag for tag, _ in tag_counter.most_common(3)]

    streak = ""
    if len(recent) >= 2:
        last_results = ["W" if p.pnl > 0 else "L" for p in recent[-5:]]
        current = last_results[-1]
        count = 0
        for r in reversed(last_results):
            if r == current:
                count += 1
            else:
                break
        streak = f"{count}{current}"

    return {
        "total_trades": len(pms),
        "recent_count": len(recent),
        "win_rate_pct": round(win_rate, 1),
        "avg_win_pct": round(avg_win, 1),
        "avg_loss_pct": round(avg_loss, 1),
        "avg_hold_days": round(avg_hold, 1),
        "top_patterns": top_patterns,
        "recent_streak": streak,
    }


def get_recent_post_mortems(n: int = 5, portfolio_id: str = None) -> List[PostMortem]:
    """Get the most recent post-mortems."""
    all_pm = load_post_mortems(portfolio_id=portfolio_id)
    return all_pm[-n:] if all_pm else []


def format_post_mortem_text(pm: PostMortem) -> str:
    """Format a post-mortem as readable text."""
    lines = []
    lines.append(f"Post-Mortem: {pm.ticker}")
    lines.append(f"Date: {pm.close_date}")
    lines.append(f"Result: {pm.pnl_pct:+.1f}% (${pm.pnl:+,.2f})")
    lines.append(f"Exit: {pm.exit_reason} after {pm.holding_days} days")
    lines.append("")
    lines.append(f"Summary: {pm.summary}")
    lines.append("")

    if pm.what_worked:
        lines.append("What Worked:")
        for w in pm.what_worked:
            lines.append(f"  + {w}")
        lines.append("")

    if pm.what_failed:
        lines.append("What Failed:")
        for f in pm.what_failed:
            lines.append(f"  - {f}")
        lines.append("")

    if pm.pattern_tags:
        lines.append(f"Patterns: {', '.join(pm.pattern_tags)}")
        lines.append("")

    lines.append(f"Recommendation: {pm.recommendation}")

    return "\n".join(lines)


# ─── CLI for Testing ───
if __name__ == "__main__":
    print("\n─── Post-Mortem Analysis Demo ───\n")

    # Create a sample post-mortem
    sample_buy = {
        "transaction_id": "buy123",
        "date": "2026-01-20",
        "ticker": "CRDO",
        "price": 100.0,
        "regime_at_entry": "BULL",
        "composite_score": 72.5,
        "signal_rank": 1,
        "factor_scores": json.dumps({
            "price_momentum": 78,
            "earnings_growth": 65,
            "quality": 72,
            "value_timing": 55,
            "volume": 60,
            "volatility": 65
        })
    }

    sample_sell = {
        "transaction_id": "sell456",
        "date": "2026-01-27",
        "ticker": "CRDO",
        "price": 92.0,
        "shares": 10,
        "reason": "STOP_LOSS"
    }

    analyzer = PostMortemAnalyzer()
    pm = analyzer.analyze_trade(sample_sell, sample_buy, current_regime="SIDEWAYS")

    print(format_post_mortem_text(pm))
