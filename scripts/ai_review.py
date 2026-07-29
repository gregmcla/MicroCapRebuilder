#!/usr/bin/env python3
"""
AI Review Module - The wisdom layer on top of quantitative decisions.

This module reviews proposed trades from the rule-based system and can:
- APPROVE: Execute as proposed
- MODIFY: Adjust position size, stop/target levels
- VETO: Block the trade with reasoning

The AI adds contextual wisdom that rules can't capture:
- Macro conditions not in the model
- Pattern recognition from experience
- Risk factors the quant model misses
- Timing considerations
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional
from dataclasses import dataclass

from schema import CLAUDE_MODEL, DEFAULT_AI_EFFORT
from reentry_guard import _format_reentry_block

# Import ProposedAction from centralized data structures
from enhanced_structures import ProposedAction

# Load environment
try:
    from dotenv import load_dotenv
    for env_path in [
        Path(__file__).resolve().parent.parent / ".env",
        Path.cwd() / ".env",
    ]:
        if env_path.exists():
            load_dotenv(env_path, override=True)
            break
except ImportError:
    pass

# ─── Review Decision Types ────────────────────────────────────────────────────

class ReviewDecision:
    APPROVE = "APPROVE"
    MODIFY = "MODIFY"
    VETO = "VETO"


@dataclass
class ReviewedAction:
    """An action after AI review."""
    original: ProposedAction
    decision: str  # APPROVE, MODIFY, VETO
    ai_reasoning: str
    # Optional model self-assessment, NOT a calibrated probability. AI-driven
    # allocation leaves this unset instead of fabricating a fixed score.
    confidence: Optional[float]
    # Modified values (only if decision == MODIFY)
    modified_shares: Optional[int] = None
    modified_stop: Optional[float] = None
    modified_target: Optional[float] = None
    # Model identifier — populated from response.model; used for cohort analysis
    ai_model: Optional[str] = None


def get_ai_client():
    """Get the Anthropic client."""
    anthropic_key = os.getenv("ANTHROPIC_API_KEY")
    if anthropic_key:
        try:
            import anthropic
            return anthropic.Anthropic(api_key=anthropic_key, timeout=120.0)
        except ImportError:
            pass
    return None


def _get_action_attr(action, attr, default=None):
    """Get an attribute from either a dict or a ProposedAction object."""
    if isinstance(action, dict):
        return action.get(attr, default)
    return getattr(action, attr, default)


def _build_review_prompt(
    proposed_actions: list,
    portfolio_context: dict,
    social_signals: Optional[dict] = None,
    info_cache: Optional[dict] = None,
) -> str:
    """Build the prompt for AI review. Accepts both dicts and ProposedAction objects.

    Args:
        proposed_actions: List of ProposedAction objects or dicts with action fields.
        portfolio_context: Dict with portfolio-level context (equity, cash, regime, etc.).
        social_signals: Optional dict mapping ticker -> SocialSignal for heat injection.
        info_cache: Optional dict mapping ticker -> yfinance .info dict for fundamental data.
    """
    sector_map = portfolio_context.get("sector_map", {})

    # Build a lookup from portfolio context positions for sell enrichment
    positions_lookup = {}
    for pos in portfolio_context.get("positions", []):
        positions_lookup[pos["ticker"]] = pos

    actions_text = ""
    for i, action in enumerate(proposed_actions, 1):
        ticker = _get_action_attr(action, "ticker", "")
        action_type = _get_action_attr(action, "action_type", "")
        shares = _get_action_attr(action, "shares", 0)
        price = _get_action_attr(action, "price", 0.0)
        stop_loss = _get_action_attr(action, "stop_loss", 0.0)
        take_profit = _get_action_attr(action, "take_profit", 0.0)
        quant_score = _get_action_attr(action, "quant_score", 0.0)
        factor_scores = _get_action_attr(action, "factor_scores", {})
        regime = _get_action_attr(action, "regime", "")
        reason = _get_action_attr(action, "reason", "")

        sector = sector_map.get(ticker, "Unknown")

        if action_type == "SELL":
            # Enrich sells with position P&L context
            pos = positions_lookup.get(ticker, {})
            pnl_pct = pos.get("pnl_pct", 0)
            weight = pos.get("weight", 0)
            market_value = shares * price if price else 0

            actions_text += f"""
Action {i}:
  Type: SELL
  Ticker: {ticker}
  Sector: {sector}
  Shares: {shares}
  Current Price: ${price:.2f}
  Position Value: ${market_value:,.0f}
  Unrealized P&L: {pnl_pct:+.1f}%
  Portfolio Weight: {weight:.1f}%
  Market Regime: {regime}
  Sell Reason: {reason}
"""
        else:
            price_risk = ((price - stop_loss) / price * 100) if price else 0.0
            price_upside = ((take_profit - price) / price * 100) if price else 0.0

            actions_text += f"""
Action {i}:
  Type: {action_type}
  Ticker: {ticker}
  Sector: {sector}
  Shares: {shares}
  Price: ${price:.2f}
  Stop Loss: ${stop_loss:.2f} ({price_risk:.1f}% risk)
  Take Profit: ${take_profit:.2f} ({price_upside:.1f}% upside)
  Quant Score: {quant_score:.1f}/100
  Factor Scores: {json.dumps(factor_scores)}
  Market Regime: {regime}
  Quant Reason: {reason}
"""
            reentry_ctx = _get_action_attr(action, "reentry_context", None)
            if action_type == "BUY" and reentry_ctx is not None:
                try:
                    actions_text += _format_reentry_block(reentry_ctx)
                except Exception as e:
                    logging.warning(
                        "ai_review: failed to format reentry block for %s: %s", ticker, e
                    )

        # Social heat injection — only for BUY actions
        if action_type == "BUY" and social_signals and ticker:
            sig = social_signals.get(ticker)
            if sig:
                rank_str = f"WSB rank #{sig.ape_rank}" if sig.ape_rank is not None else "trending"
                heat_messages = {
                    "COLD":    "  Social Heat: COLD — factor signal appears independent of retail sentiment.",
                    "WARM":    "  Social Heat: WARM — some retail interest present, watch entry timing.",
                    "HOT":     "  Social Heat: HOT — high retail attention, verify this is not a crowded trade.",
                    "SPIKING": f"  Social Heat: SPIKING ({rank_str} on ApeWisdom/WSB) — extreme retail attention, elevated pump risk; apply extra scrutiny before approving.",
                }
                heat_line = heat_messages.get(sig.heat, "")
                if heat_line:
                    actions_text += heat_line + "\n"

        # Fundamental data injection — only for BUY actions
        if action_type == "BUY" and info_cache:
            info = info_cache.get(ticker, {}) if info_cache else {}
            if info:
                def _pct(v: Optional[float]) -> str:
                    return f"{v * 100:+.1f}%" if v is not None else "N/A"
                def _num(v: Optional[float], fmt: str = ".1f") -> str:
                    return f"{v:{fmt}}" if v is not None else "N/A"

                rev_growth = info.get("revenueGrowth")
                eq_growth = info.get("earningsQuarterlyGrowth")
                gross_margins = info.get("grossMargins")
                t_pe = info.get("trailingPE")
                f_pe = info.get("forwardPE")
                d2e = info.get("debtToEquity")
                roe = info.get("returnOnEquity")
                description = (info.get("longBusinessSummary") or "")[:200]
                actions_text += f"""  === Fundamental Data ===
  Revenue Growth: {_pct(rev_growth)}
  Earnings Growth (Q): {_pct(eq_growth)}
  Gross Margin: {_pct(gross_margins)}
  P/E (Trailing/Forward): {_num(t_pe)} / {_num(f_pe)}
  Debt/Equity: {_num(d2e)}
  ROE: {_pct(roe)}
  Description: {description if description else "N/A"}
"""

    projected_sectors = portfolio_context.get("projected_sector_allocation", {})
    if projected_sectors:
        sorted_sectors = sorted(projected_sectors.items(), key=lambda x: x[1], reverse=True)
        sector_lines = "\n".join(f"  {s}: {p:.1f}%" for s, p in sorted_sectors)
        sector_section = f"""
PROJECTED SECTOR ALLOCATION (after all proposed buys):
{sector_lines}

If any sector is heavily overweighted relative to portfolio diversity goals, consider VETOing or MODIFYing (reducing size) lower-conviction picks in that sector.
"""
    else:
        sector_section = ""

    prompt = f"""You are GScott's risk management AI. You review proposed trades from the quantitative system and decide whether to APPROVE, MODIFY, or VETO each one.

PORTFOLIO CONTEXT:
- Total Equity: ${portfolio_context.get('total_equity', 0):,.0f}
- Cash Available: ${portfolio_context.get('cash', 0):,.0f}
- Current Positions: {portfolio_context.get('num_positions', 0)}
- Market Regime: {portfolio_context.get('regime', 'UNKNOWN')}
- Recent Win Rate: {portfolio_context.get('win_rate', 0):.0%}

CURRENT POSITIONS:
{json.dumps(portfolio_context.get('positions', []), indent=2)}
{sector_section}
PROPOSED ACTIONS TO REVIEW:
{actions_text}

For each proposed action, provide your decision in this JSON format:
{{
  "reviews": [
    {{
      "ticker": "SYMBOL",
      "decision": "APPROVE" | "MODIFY" | "VETO",
      "reasoning": "Brief explanation of your decision",
      "confidence": 0.0-1.0,
      "modified_shares": null or new_number (only if MODIFY),
      "modified_stop": null or new_price (only if MODIFY),
      "modified_target": null or new_price (only if MODIFY)
    }}
  ]
}}

DECISION GUIDELINES:
- APPROVE if the quant signal is strong AND you see no red flags
- MODIFY if the idea is good but position size or levels should be adjusted
- VETO if you see risks the quant model missed (correlation, sector concentration, timing, macro)
- Use your judgment on sector concentration — there are no hard rules, but use common sense: if 60%+ of proposed capital is going into one sector, critically evaluate whether each pick genuinely earns its spot or if some are just riding the sector wave

- ROTATION SELLS: Sells labeled "ROTATION: Upgrading to {{ticker}}" sell a modestly-performing position to fund a higher-scoring candidate. A 20+ point score gap generally justifies the switch.
- SELL REASONING: For sell actions, your reasoning MUST address the specific sell reason (stop loss, take profit, rotation, thesis misalignment, etc.) and the position's P&L. Do NOT give generic market commentary — explain why THIS position should be sold NOW.
- FUNDAMENTALS: Strong quality metrics (positive gross margins, ROE > 5%, low debt) can justify approving a moderate quant score
- N/A for fundamental data means the data was unavailable from yfinance — it is NOT a red flag

Be protective but not overly cautious. A 70+ score with good regime usually deserves APPROVE.

Respond ONLY with the JSON, no other text."""

    return prompt


def build_review_prompt(
    proposed_actions: list,
    portfolio_context: dict,
    social_signals: Optional[dict] = None,
    info_cache: Optional[dict] = None,
) -> str:
    """Public wrapper around _build_review_prompt. Accepts ProposedAction objects or dicts."""
    return _build_review_prompt(proposed_actions, portfolio_context,
                                social_signals=social_signals,
                                info_cache=info_cache)


def review_proposed_actions(
    proposed_actions: list,
    portfolio_context: dict,
    batch_size: int = 10,
    social_signals: Optional[dict] = None,
    info_cache: Optional[dict] = None,
) -> list:
    """
    Review proposed actions using AI.

    Returns list of ReviewedAction objects.
    """
    if not proposed_actions:
        return []

    client = get_ai_client()

    if client is None:
        # FAIL CLOSED (2026-07-05 audit H6): this is the risk-veto layer — an
        # unavailable reviewer must block the batch, not wave it through. The
        # old behavior auto-approved everything on outage, deleting the veto
        # exactly when the AI stack was failing.
        return [
            ReviewedAction(
                original=action,
                decision=ReviewDecision.VETO,
                ai_reasoning="AI review unavailable — failing closed (no unreviewed trades)",
                confidence=0.0,
            )
            for action in proposed_actions
        ]

    # Batch large numbers of actions to avoid overwhelming the AI
    if len(proposed_actions) > batch_size:
        all_reviewed = []
        for i in range(0, len(proposed_actions), batch_size):
            batch = proposed_actions[i:i + batch_size]
            batch_reviewed = _review_batch(client, batch, portfolio_context,
                                           social_signals=social_signals,
                                           info_cache=info_cache)
            all_reviewed.extend(batch_reviewed)
        return all_reviewed

    return _review_batch(client, proposed_actions, portfolio_context,
                         social_signals=social_signals,
                         info_cache=info_cache)


def _review_batch(client, proposed_actions: list, portfolio_context: dict,
                  social_signals: Optional[dict] = None,
                  info_cache: Optional[dict] = None) -> list:
    """Review a batch of proposed actions."""

    prompt = build_review_prompt(proposed_actions, portfolio_context,
                                 social_signals=social_signals,
                                 info_cache=info_cache)

    # Reasoning effort for this risk-veto path. ON by default
    # (DEFAULT_AI_EFFORT in schema.py); opt out per portfolio with
    # `ai_effort: ""` in portfolio_context. Mirrors ai_allocator: adaptive
    # thinking + output_config.effort, with a raised output ceiling and timeout
    # so a reasoning pass can't crowd out the JSON or hit the default timeout.
    effort = str((portfolio_context or {}).get("ai_effort", DEFAULT_AI_EFFORT) or "").lower()
    create_kwargs = {
        "model": CLAUDE_MODEL,
        "max_tokens": 16000,
        "messages": [{"role": "user", "content": prompt}],
    }
    if effort in ("low", "medium", "high", "xhigh", "max"):
        create_kwargs["thinking"] = {"type": "adaptive"}
        create_kwargs["output_config"] = {"effort": effort}
        create_kwargs["max_tokens"] = 32000
        create_kwargs["timeout"] = 600.0

    try:
        response = client.messages.create(**create_kwargs)
        # Adaptive thinking may prepend thinking block(s) — grab the text block,
        # not content[0] (which would be a ThinkingBlock when it reasoned).
        response_text = ""
        for _b in (response.content or []):
            if getattr(_b, "type", None) == "text":
                response_text = _b.text
                break
        if not response_text and response.content:
            response_text = getattr(response.content[0], "text", "") or ""

        # Check for empty response
        if not response_text or not response_text.strip():
            raise ValueError("Empty response from AI")

        # H6: a truncated response yields a SHORTER reviews array, and every
        # action missing from it used to default to APPROVE — the risk layer
        # silently vanished for the tail of the batch. Treat truncation as
        # total failure (except handler fails closed).
        _stop_reason = str(getattr(response, "stop_reason", "") or "")
        if _stop_reason == "max_tokens":
            raise ValueError("AI review truncated (stop_reason=max_tokens) — refusing partial review")

        # Parse JSON response
        # Handle potential markdown code blocks and extra text
        clean_text = response_text.strip()

        # Remove markdown code blocks
        if "```json" in clean_text:
            clean_text = clean_text.split("```json")[1].split("```")[0]
        elif "```" in clean_text:
            parts = clean_text.split("```")
            if len(parts) >= 2:
                clean_text = parts[1]

        # Try to find JSON object boundaries
        clean_text = clean_text.strip()
        if not clean_text.startswith("{"):
            # Find first { and last }
            start = clean_text.find("{")
            end = clean_text.rfind("}") + 1
            if start >= 0 and end > start:
                clean_text = clean_text[start:end]
            else:
                raise ValueError(f"No JSON found in response: {clean_text[:200]}")

        # Try parsing, with fallback to fix common issues
        try:
            reviews_data = json.loads(clean_text)
        except json.JSONDecodeError as e:
            # Try fixing common issues: trailing commas
            import re
            fixed_text = clean_text
            # Remove trailing commas before } or ]
            fixed_text = re.sub(r',(\s*[}\]])', r'\1', fixed_text)
            try:
                reviews_data = json.loads(fixed_text)
            except json.JSONDecodeError:
                raise ValueError(f"Invalid JSON after fixes: {str(e)[:100]}")

        # Map reviews back to actions
        reviews_by_ticker = {r["ticker"]: r for r in reviews_data.get("reviews", [])}

        # Authoritative model id from the API response (not the requested constant)
        response_model = getattr(response, "model", CLAUDE_MODEL)

        reviewed_actions = []
        for action in proposed_actions:
            review = reviews_by_ticker.get(action.ticker)
            if review is None:
                # H6: the reviewer didn't cover this action — that's a missing
                # review, not an approval. Fail closed per-action.
                reviewed_actions.append(ReviewedAction(
                    original=action,
                    decision=ReviewDecision.VETO,
                    ai_reasoning="No review returned for this action — failing closed",
                    confidence=0.0,
                    ai_model=response_model,
                ))
                continue

            reviewed_actions.append(ReviewedAction(
                original=action,
                decision=review.get("decision", ReviewDecision.VETO),
                ai_reasoning=review.get("reasoning", "No reasoning provided"),
                confidence=review.get("confidence", 0.5),
                modified_shares=review.get("modified_shares"),
                modified_stop=review.get("modified_stop"),
                modified_target=review.get("modified_target"),
                ai_model=response_model,
            ))

        return reviewed_actions

    except Exception as e:
        # FAIL CLOSED (H6): a broken reviewer blocks the batch. The old
        # auto-approve-on-error deleted the risk veto during outages.
        return [
            ReviewedAction(
                original=action,
                decision=ReviewDecision.VETO,
                ai_reasoning=f"AI review error: {str(e)[:200]} — failing closed",
                confidence=0.0,
            )
            for action in proposed_actions
        ]


def format_review_summary(reviewed_actions: list) -> str:
    """Format a human-readable summary of the review."""
    if not reviewed_actions:
        return "No actions to review."

    lines = ["=" * 60, "AI REVIEW SUMMARY", "=" * 60, ""]

    approved = [r for r in reviewed_actions if r.decision == ReviewDecision.APPROVE]
    modified = [r for r in reviewed_actions if r.decision == ReviewDecision.MODIFY]
    vetoed = [r for r in reviewed_actions if r.decision == ReviewDecision.VETO]

    if approved:
        lines.append(f"✅ APPROVED ({len(approved)}):")
        for r in approved:
            lines.append(f"   {r.original.action_type} {r.original.ticker} - {r.ai_reasoning}")
            lines.append(f"      Confidence: {r.confidence:.0%}")
        lines.append("")

    if modified:
        lines.append(f"🔧 MODIFIED ({len(modified)}):")
        for r in modified:
            mods = []
            if r.modified_shares:
                mods.append(f"shares: {r.original.shares} → {r.modified_shares}")
            if r.modified_stop:
                mods.append(f"stop: ${r.original.stop_loss:.2f} → ${r.modified_stop:.2f}")
            if r.modified_target:
                mods.append(f"target: ${r.original.take_profit:.2f} → ${r.modified_target:.2f}")
            lines.append(f"   {r.original.action_type} {r.original.ticker} - {r.ai_reasoning}")
            lines.append(f"      Changes: {', '.join(mods)}")
            lines.append(f"      Confidence: {r.confidence:.0%}")
        lines.append("")

    if vetoed:
        lines.append(f"❌ VETOED ({len(vetoed)}):")
        for r in vetoed:
            lines.append(f"   {r.original.action_type} {r.original.ticker} - {r.ai_reasoning}")
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Test the review system
    test_actions = [
        ProposedAction(
            action_type="BUY",
            ticker="CRDO",
            shares=10,
            price=120.50,
            stop_loss=110.86,
            take_profit=144.60,
            quant_score=78.5,
            factor_scores={"price_momentum": 82, "volatility": 71, "volume": 65, "earnings_growth": 72, "quality": 68, "value_timing": 55},
            regime="BULL",
            reason="Strong momentum with relative strength above benchmark"
        ),
    ]

    test_context = {
        "total_equity": 50000,
        "cash": 10000,
        "num_positions": 15,
        "regime": "BULL",
        "win_rate": 0.55,
        "positions": []
    }

    print("Testing AI Review...")
    reviews = review_proposed_actions(test_actions, test_context)
    print(format_review_summary(reviews))
