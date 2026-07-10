# GScott End-to-End Pipeline Gap Analysis
**Date:** 2026-04-02 | **Iteration:** 3 of 3 (Final)

## Context

- **25 of 28 portfolios are AI-driven** (Claude replaces Layers 2-4)
- **Pipeline is fully automated via cron** — no human in the loop for daily trades
- Dashboard is for monitoring and manual overrides, not the primary execution path
- Early warning system exists but doesn't surface alerts to the dashboard UI

This means: **silent failures in an automated pipeline are more dangerous than in a manual one.** Nobody is watching when things break.

---

## Pipeline Flow

```
6:30 AM   SCAN     universe → discovery → watchlist
9:35 AM   EXECUTE  analyze + execute in one pass (--execute flag)
12:00 PM  UPDATE   refresh prices, save snapshot
4:15 PM   UPDATE   end-of-day snapshot
```

---

## GAPS (Prioritized for Automated Trading)

### TIER 1: Fix Now (Automated Pipeline Risk)

**GAP 1: Silent Pipeline Collapse**
Every step swallows exceptions. In an automated pipeline with no human watching, a broken ETF fetch → empty universe → no discoveries → stale watchlist → no buys can persist for days undetected. The cron job completes "successfully" every morning.

**Fix:** Add a `pipeline_status` dict to every analyze/execute result. Write it to a status file. The API watchdog (runs every 15 min) checks for anomalies: "0 candidates discovered," "Claude fallback activated," "0 buys executed for 3 consecutive days."

**GAP 2: Invisible Claude Fallback**
When the Anthropic API is down at 9:35 AM, the automated pipeline silently falls back to Layer 1 mechanical sells with zero buys. The portfolio bleeds positions with no new entries until someone notices. No alert, no log distinction.

**Fix:** Add `"ai_mode": "claude" | "mechanical_fallback"` to the analysis result. Log it prominently. The API watchdog checks for `mechanical_fallback` and alerts.

**GAP 3: Buys Silently Dropped at Execute**
7 drop mechanisms exist. In the automated pipeline, if Public.com API is down at 9:35 AM, every buy gets `continue`'d (no live price). The execute "succeeds" with 0 buys, 5 sells. Portfolio shrinks. Return dict says `{"executed": 5}` — technically true.

**Fix:** Add execution summary to return dict:
```json
{
  "proposed": {"buys": 4, "sells": 5},
  "executed": {"buys": 0, "sells": 5},
  "dropped": [
    {"ticker": "ACTG", "reason": "no live price"},
    {"ticker": "MTZ", "reason": "no live price"}
  ],
  "ai_mode": "claude"
}
```

---

### TIER 2: Fix Soon (Data Quality)

**GAP 4: Missing Data Scores as Average**
Stocks with zero yfinance data get 50/100 composite — same as mediocre stocks with full data. In an automated system, ghost tickers accumulate on watchlists and get proposed as buys. Claude sees "score 50" and can't distinguish "no data" from "average stock."

**Fix:** Add `data_completeness: int` (0-6) to StockScore. Pass to Claude in the prompt: "ACTG: score 72, data 4/6 (missing: earnings, quality)." Claude can weight its decisions by data confidence.

**GAP 5: Post-Mortem Data Not Fed to Claude**
361 post-mortems exist across portfolios. Claude makes allocation decisions without knowing: "your last 10 sells in this portfolio were 3W/7L, top failure pattern is quick_stop (60%), avg hold 2.3 days." This is actionable context that costs ~200 tokens.

**Fix:** In `_build_allocation_prompt`, add a TRADE HISTORY block summarizing the portfolio's last N post-mortems: win rate, avg win/loss, top pattern tags, avg hold days. Already have the data, just need to inject it.

**GAP 6: Early Warnings Don't Surface to Dashboard**
The early warning system generates rich alerts (drawdown %, losing streak count, concentration risk, near-stop positions) with severity levels. These trigger position size reductions. But the dashboard never shows them — user sees the effect (smaller positions) without seeing why.

**Fix:** The `/api/{portfolio_id}/warnings` endpoint already exists and returns structured warnings. The dashboard just doesn't display them prominently. Surface them in the TopBar or as a notification strip.

---

### TIER 3: Fix When Convenient

**GAP 7: No Analyze Freshness Check**
Only matters for dashboard manual flow (not cron). The automated pipeline analyzes and executes atomically. Low priority since dashboard is secondary.

**GAP 8: Two Divergent Execution Paths**
Dashboard (two HTTP calls) vs cron (single process). Different failure modes but cron is the primary path and works correctly. Unifying would be cleaner but isn't causing bugs.

**GAP 9: Regime Divergence Across Portfolios**
Portfolios on different benchmarks (^GSPC vs ^RUT) can see opposite regimes. Architecturally interesting but not a bug — different strategies intentionally track different benchmarks.

**GAP 10: No User Modification of Actions**
All-or-nothing execution. Low priority since the system is automated — manual cherry-picking isn't the workflow. Would be nice for the rare manual override.

---

## OPPORTUNITIES (Ranked by Impact)

### 1. Pipeline Health Watchdog (High Impact, Medium Effort)
Extend the existing `cron/api_watchdog.sh` (runs every 15 min) to check:
- Did the 9:35 AM execute run? What was `ai_mode`?
- Were any buys dropped? How many?
- Is the watchlist stale (0 discoveries for 3+ days)?
- Did any portfolio hit a CRITICAL early warning?

Write status to a file. Add a `/api/system/pipeline-health` endpoint. Show a status indicator in the dashboard.

### 2. Trade History in Claude's Prompt (High Impact, Low Effort)
Inject portfolio post-mortem summary into the allocation prompt. Claude currently makes decisions blind to its own track record in each portfolio. ~15 lines of code, ~200 tokens per prompt.

### 3. Score Confidence Signal (Medium Impact, Medium Effort)
Track which of the 6 scoring factors had real data vs defaulted to 50. Pass as a data quality signal to Claude alongside composite scores.

### 4. Dashboard Alert Strip (Medium Impact, Low Effort)
The early warning system generates alerts but they're invisible. Show a notification bar below the TopBar when warnings are active: "CRITICAL: EXAS is 100% of portfolio. HIGH: 4-trade losing streak."

### 5. Execution Replay / Audit Trail (Medium Impact, Medium Effort)
Store each analyze→execute cycle as a dated JSON file. Enables: "What did Claude propose on March 28? What actually executed? What was the P&L on those trades?" Historical accountability.

---

## IMPLEMENTATION PLAN

**Phase 1: Visibility (1 session)**
- Add `ai_mode` flag to analysis result (ai_allocator.py, ~3 lines)
- Add execution summary to execute return (unified_analysis.py, ~15 lines)
- Surface early warnings in dashboard (TopBar or notification strip)

**Phase 2: Intelligence (1 session)**
- Feed post-mortem summary to Claude prompt (ai_allocator.py, ~20 lines)
- Add `data_completeness` to StockScore (stock_scorer.py, ~10 lines per factor)

**Phase 3: Reliability (1 session)**
- Extend API watchdog to check pipeline health indicators
- Add `/api/system/pipeline-health` endpoint
- Log pipeline status per-run to a structured file

---

## WHAT CHANGED THIS SESSION (For Reference)

Fixes already implemented today that address related concerns:
1. Duplicate sell prevention (PTEN phantom cash bug)
2. Claude as final decision-maker on stops (Layer 1 → advisory flags)
3. Factor scores now recorded on buy transactions
4. Post-mortems routed to per-portfolio files + backfilled
5. Sell validation guards (held_tickers check + share cap)
6. Phantom sell filter with logging in execute path
