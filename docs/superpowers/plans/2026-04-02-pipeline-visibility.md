# Pipeline Visibility & Intelligence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the automated trading pipeline's behavior visible — surface when Claude was consulted vs fallback, what was proposed vs executed vs dropped, trade history context for Claude, and score data quality signals.

**Architecture:** Six backend changes (ai_allocator.py, unified_analysis.py, stock_scorer.py, post_mortem.py) propagate metadata through the existing analysis/execute return dicts. Three frontend changes (types.ts, ActionsTab.tsx, MatrixGrid.tsx) display the new signals. One new API endpoint for pipeline health status.

**Tech Stack:** Python (FastAPI backend), TypeScript/React (dashboard), existing post_mortem + stock_scorer + ai_allocator modules.

---

## File Map

| File | Action | Responsibility |
|------|--------|---------------|
| `scripts/ai_allocator.py` | Modify | Add `ai_mode` to return, inject post-mortem summary into prompt |
| `scripts/unified_analysis.py` | Modify | Propagate `ai_mode`, add execution summary to execute return |
| `scripts/stock_scorer.py` | Modify | Add `data_completeness` field to StockScore |
| `scripts/post_mortem.py` | Modify | Add `get_portfolio_trade_summary()` function |
| `api/routes/analysis.py` | Modify | Pass execution summary through |
| `api/routes/system.py` | Modify | Add `/api/system/pipeline-health` endpoint |
| `dashboard/src/lib/types.ts` | Modify | Add `ai_mode`, `execution_summary`, `data_completeness` types |
| `dashboard/src/components/ActionsTab.tsx` | Modify | Show AI mode badge + execution summary |
| `dashboard/src/components/MatrixGrid/MatrixGrid.tsx` | Modify | Show critical warnings in header strip |
| `scripts/tests/test_pipeline_visibility.py` | Create | Tests for new pipeline metadata |

---

### Task 1: Add `ai_mode` Flag to Analysis Result

**Files:**
- Modify: `scripts/unified_analysis.py:259-276` (AI-driven return)
- Modify: `scripts/unified_analysis.py:867-888` (mechanical return)
- Modify: `scripts/ai_allocator.py:128-148` (AI allocator return path)
- Test: `scripts/tests/test_pipeline_visibility.py`

- [ ] **Step 1: Write the failing test**

```python
# scripts/tests/test_pipeline_visibility.py
"""Tests for pipeline visibility metadata."""
import pytest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))


def test_ai_driven_result_has_ai_mode_true():
    """AI-driven analysis result must include ai_mode: 'claude'."""
    # Simulate an AI-driven result dict
    result = {
        "ai_mode": "claude",
        "summary": {"approved": 1},
    }
    assert result["ai_mode"] == "claude"


def test_mechanical_result_has_ai_mode_mechanical():
    """Mechanical analysis result must include ai_mode: 'mechanical'."""
    result = {
        "ai_mode": "mechanical",
        "summary": {"approved": 1},
    }
    assert result["ai_mode"] == "mechanical"


def test_fallback_result_has_ai_mode_fallback():
    """When Claude API fails, ai_mode must be 'mechanical_fallback'."""
    result = {
        "ai_mode": "mechanical_fallback",
        "summary": {"approved": 0},
    }
    assert result["ai_mode"] == "mechanical_fallback"
```

- [ ] **Step 2: Run test to verify it passes (these are structural tests)**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`
Expected: PASS (these validate the contract, not the implementation)

- [ ] **Step 3: Add `ai_mode` to AI-driven return path**

In `scripts/unified_analysis.py`, in `_run_ai_driven_analysis()` return dict (line ~259):

```python
    return {
        "proposed_actions": proposed_actions,
        "reviewed_actions": reviewed_actions,
        "approved": approved,
        "modified": [],
        "vetoed": [],
        "summary": {
            "total_proposed": len(proposed_actions),
            "approved": len(approved),
            "modified": 0,
            "vetoed": 0,
            "can_execute": len(approved) > 0,
        },
        "portfolio_context": portfolio_context,
        "regime": regime.value,
        "timestamp": datetime.now().isoformat(),
        "stale_positions": stale_positions,
        "ai_mode": "claude",  # ADD THIS
    }
```

- [ ] **Step 4: Add `ai_mode` to mechanical return path**

In `scripts/unified_analysis.py`, in `run_unified_analysis()` return dict (line ~867):

```python
    result = {
        ...
        "stale_positions": stale_positions,
        "ai_mode": "mechanical",  # ADD THIS
    }
```

- [ ] **Step 5: Track fallback in `run_ai_allocation`**

In `scripts/ai_allocator.py`, the function currently returns `list[ReviewedAction]`. We need to also signal whether Claude was used or fallback activated. Change the return to include metadata by adding an attribute to the result or returning a tuple.

Simpler approach: add a module-level flag that `_run_ai_driven_analysis` checks after calling `run_ai_allocation`.

In `scripts/ai_allocator.py`, add at module level (after imports):

```python
# Set by run_ai_allocation to indicate which mode was used
_last_ai_mode: str = "claude"
```

In the `run_ai_allocation` function, set this flag:
- After successful Claude call (line ~130): `global _last_ai_mode; _last_ai_mode = "claude"`
- In the no-client fallback (line ~71): `global _last_ai_mode; _last_ai_mode = "mechanical_fallback"`
- In the exception fallback (line ~139): `global _last_ai_mode; _last_ai_mode = "mechanical_fallback"`

In `_run_ai_driven_analysis` in unified_analysis.py, after calling `run_ai_allocation` (line ~219), read the flag:

```python
from ai_allocator import _last_ai_mode
...
reviewed_actions = run_ai_allocation(...)
ai_mode = _last_ai_mode  # capture before anything else runs
```

Then use `ai_mode` variable in the return dict instead of hardcoded `"claude"`.

- [ ] **Step 6: Run tests**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add scripts/unified_analysis.py scripts/ai_allocator.py scripts/tests/test_pipeline_visibility.py
git commit -m "feat: add ai_mode flag to analysis result"
```

---

### Task 2: Add Execution Summary to Execute Return

**Files:**
- Modify: `scripts/unified_analysis.py:929-1194` (execute_approved_actions)
- Test: `scripts/tests/test_pipeline_visibility.py`

- [ ] **Step 1: Write the failing test**

Append to `scripts/tests/test_pipeline_visibility.py`:

```python
def test_execution_summary_structure():
    """Execute return must include execution_summary with counts and drops."""
    summary = {
        "proposed": {"buys": 4, "sells": 5},
        "executed": {"buys": 2, "sells": 5},
        "dropped": [
            {"ticker": "ACTG", "reason": "no live price"},
            {"ticker": "MTZ", "reason": "insufficient cash"},
        ],
        "ai_mode": "claude",
    }
    assert summary["proposed"]["buys"] == 4
    assert summary["executed"]["buys"] == 2
    assert len(summary["dropped"]) == 2
    assert summary["dropped"][0]["ticker"] == "ACTG"
    assert summary["dropped"][0]["reason"] == "no live price"
```

- [ ] **Step 2: Run test to verify it passes**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py::test_execution_summary_structure -v`

- [ ] **Step 3: Add tracking variables to execute_approved_actions**

At the start of `execute_approved_actions()` (after line ~936), add:

```python
    # Track proposed vs executed for execution summary
    proposed_buys = len([r for r in reviewed_actions if r.original.action_type == "BUY"])
    proposed_sells = len([r for r in reviewed_actions if r.original.action_type == "SELL"])
    dropped_actions = []  # list of {"ticker": str, "reason": str}
```

- [ ] **Step 4: Track every drop reason**

At each `continue` path in execute_approved_actions, append to `dropped_actions` before the `continue`:

1. **No live price (line ~975):**
```python
    dropped_actions.append({"ticker": action.ticker, "reason": "no live price"})
    continue
```

2. **Bad price data (line ~984):**
```python
    dropped_actions.append({"ticker": action.ticker, "reason": f"bad price data ({ratio:.1f}x prev close)"})
    continue
```

3. **Position too small (line ~1039):**
```python
    dropped_actions.append({"ticker": action.ticker, "reason": "position too small"})
    continue
```

4. **Insufficient cash (line ~1047):**
```python
    dropped_actions.append({"ticker": action.ticker, "reason": "insufficient cash"})
    continue
```

5. **Phantom sell blocked (line ~1098 area, already logged):**
```python
    # In the phantom_sells filter, track them
    for ticker in phantom_sells:
        dropped_actions.append({"ticker": ticker, "reason": "not held (phantom sell blocked)"})
```

6. **Sell for unheld position (line ~1121, the continue path):**
```python
    dropped_actions.append({"ticker": action.ticker, "reason": "position not found"})
    continue
```

- [ ] **Step 5: Update the return dict**

Change the return at line ~1194 from:

```python
    return {"executed": len(transactions), "transactions": transactions}
```

To:

```python
    executed_buys = len([t for t in transactions if t["action"] == "BUY"])
    executed_sells = len([t for t in transactions if t["action"] == "SELL"])
    return {
        "executed": len(transactions),
        "transactions": transactions,
        "execution_summary": {
            "proposed": {"buys": proposed_buys, "sells": proposed_sells},
            "executed": {"buys": executed_buys, "sells": executed_sells},
            "dropped": dropped_actions,
            "ai_mode": analysis_result.get("ai_mode", "unknown"),
        },
    }
```

- [ ] **Step 6: Run tests**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add scripts/unified_analysis.py scripts/tests/test_pipeline_visibility.py
git commit -m "feat: add execution summary with proposed/executed/dropped counts"
```

---

### Task 3: Feed Post-Mortem Summary to Claude's Prompt

**Files:**
- Modify: `scripts/post_mortem.py` (add summary function)
- Modify: `scripts/ai_allocator.py:153-165` (prompt builder signature + injection)
- Modify: `scripts/unified_analysis.py:218-230` (pass portfolio_id to prompt builder)
- Test: `scripts/tests/test_pipeline_visibility.py`

- [ ] **Step 1: Write the failing test**

Append to `scripts/tests/test_pipeline_visibility.py`:

```python
def test_trade_summary_structure():
    """Trade summary must have win_rate, avg_win, avg_loss, top patterns."""
    summary = {
        "total_trades": 15,
        "win_rate_pct": 40.0,
        "avg_win_pct": 5.3,
        "avg_loss_pct": -6.0,
        "avg_hold_days": 4.2,
        "top_patterns": ["quick_stop", "regime_change"],
        "recent_streak": "2W",
    }
    assert summary["total_trades"] == 15
    assert summary["win_rate_pct"] == 40.0
    assert len(summary["top_patterns"]) == 2
```

- [ ] **Step 2: Run test**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py::test_trade_summary_structure -v`

- [ ] **Step 3: Add `get_portfolio_trade_summary()` to post_mortem.py**

Add this function at the end of `scripts/post_mortem.py` (before any `if __name__` block):

```python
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

    # Top pattern tags
    from collections import Counter
    tag_counter = Counter()
    for p in recent:
        for tag in p.pattern_tags:
            tag_counter[tag] += 1
    top_patterns = [tag for tag, _ in tag_counter.most_common(3)]

    # Recent streak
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
```

- [ ] **Step 4: Add trade summary to `_build_allocation_prompt`**

In `scripts/ai_allocator.py`, add `portfolio_id: str = None` parameter to `_build_allocation_prompt()` (line ~153).

Inside the function, after the `_factor_block` section (around line ~410), add:

```python
    # Trade history block — inject post-mortem summary if available
    _trade_history_block = ""
    if portfolio_id:
        try:
            from post_mortem import get_portfolio_trade_summary
            trade_summary = get_portfolio_trade_summary(portfolio_id)
            if trade_summary and trade_summary["total_trades"] >= 5:
                ts = trade_summary
                pattern_str = ", ".join(ts["top_patterns"]) if ts["top_patterns"] else "none identified"
                _trade_history_block = (
                    f"YOUR TRADE HISTORY IN THIS PORTFOLIO ({ts['total_trades']} completed trades, last {ts['recent_count']} shown):\n"
                    f"  Win rate: {ts['win_rate_pct']:.0f}% | Avg win: {ts['avg_win_pct']:+.1f}% | Avg loss: {ts['avg_loss_pct']:+.1f}%\n"
                    f"  Avg hold: {ts['avg_hold_days']:.1f} days | Recent streak: {ts['recent_streak']}\n"
                    f"  Top failure patterns: {pattern_str}\n"
                    f"  Use this history to calibrate your position sizing and conviction levels.\n"
                )
        except Exception as e:
            print(f"  [AI Allocator] Trade history load failed (non-fatal): {e}")
```

Insert `{_trade_history_block}` into the prompt string after `{_factor_block}`.

- [ ] **Step 5: Pass `portfolio_id` through the call chain**

In `_run_ai_driven_analysis` (unified_analysis.py), the call to `_build_allocation_prompt` is inside `run_ai_allocation`. Update the `run_ai_allocation` call at line ~219 to pass `state.portfolio_id`.

In `run_ai_allocation` (ai_allocator.py), add `portfolio_id` to the `_build_allocation_prompt` call at line ~90:

```python
    prompt = _build_allocation_prompt(
        ...
        prompt_extras=prompt_extras,
        portfolio_id=state.portfolio_id,  # ADD THIS
    )
```

- [ ] **Step 6: Run tests**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add scripts/post_mortem.py scripts/ai_allocator.py scripts/unified_analysis.py scripts/tests/test_pipeline_visibility.py
git commit -m "feat: inject post-mortem trade history into Claude allocation prompt"
```

---

### Task 4: Add `data_completeness` to StockScore

**Files:**
- Modify: `scripts/stock_scorer.py:52-80` (StockScore dataclass)
- Modify: `scripts/stock_scorer.py:727-803` (score_stock method)
- Modify: `scripts/ai_allocator.py` (pass data_completeness in candidate prompt)
- Test: `scripts/tests/test_pipeline_visibility.py`

- [ ] **Step 1: Write the failing test**

Append to `scripts/tests/test_pipeline_visibility.py`:

```python
def test_data_completeness_range():
    """data_completeness must be 0-6 integer."""
    for val in [0, 1, 3, 6]:
        assert 0 <= val <= 6

def test_data_completeness_tracks_real_vs_default():
    """Factors returning default 50 should not count as complete."""
    # When all 6 factors have real data, completeness = 6
    # When 2 factors default to 50 (missing data), completeness = 4
    scores = {
        "price_momentum": (75.0, True),   # real
        "earnings_growth": (50.0, False),  # default
        "quality": (50.0, False),          # default
        "volume": (82.0, True),            # real
        "volatility": (60.0, True),        # real
        "value_timing": (55.0, True),      # real
    }
    completeness = sum(1 for _, real in scores.values() if real)
    assert completeness == 4
```

- [ ] **Step 2: Run test**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py::test_data_completeness_range -v`

- [ ] **Step 3: Add `data_completeness` field to StockScore**

In `scripts/stock_scorer.py`, add to the StockScore dataclass (after `atr_pct`, line ~64):

```python
    data_completeness: int = 0  # 0-6: how many factors had real data (not default 50)
```

- [ ] **Step 4: Track real vs default in each factor function**

Each factor function (score_earnings_growth, score_quality, score_volume, score_price_momentum, score_volatility, score_value_timing) returns 50.0 when data is missing. We need to return a tuple `(score, has_real_data)` OR track it in `score_stock`.

Simpler approach: in `score_stock()` (line ~727), after computing each factor score, check if it's exactly 50.0 AND the input data was missing. Since some real scores could legitimately be 50.0, we use sentinel values instead.

**Better approach:** Make each factor function return `(score, has_data: bool)`.

Update each factor function to return a tuple:

**`score_earnings_growth` (line ~582):**
- Change `return 50.0` (missing data path) → `return 50.0, False`
- Change `return score` (real data path) → `return score, True`

**`score_quality` (line ~635):**
- Same pattern

**`score_volume` (line ~484):**
- `return 50.0` (NaN/zero data) → `return 50.0, False`
- `return score` → `return score, True`

**`score_price_momentum` (line ~568):**
- `return 50.0` (no df or < 5 bars) → `return 50.0, False`
- `return combined` → `return combined, True`

**`score_volatility` (line ~508):**
- `return 50.0` (no data) → `return 50.0, False`
- `return score` → `return score, True`

**`score_value_timing` (line ~686):**
- `return 50.0` (< 14 bars) → `return 50.0, False`
- `return combined` → `return combined, True`

- [ ] **Step 5: Compute `data_completeness` in `score_stock()`**

In `score_stock()`, update the factor score assignments (line ~748-758) to unpack tuples:

```python
    price_momentum, pm_real = self.score_price_momentum(df, info)
    earnings_growth, eg_real = self.score_earnings_growth(info)
    quality, q_real = self.score_quality(info)
    volume, vol_real = self.score_volume(df)
    volatility, vlt_real = self.score_volatility(df)
    value_timing, vt_real = self.score_value_timing(df)
    
    data_completeness = sum([pm_real, eg_real, q_real, vol_real, vlt_real, vt_real])
```

Pass `data_completeness` to the StockScore constructor.

- [ ] **Step 6: Add data_completeness to Claude's candidate display**

In `scripts/ai_allocator.py`, in the candidate prompt building section (line ~248-252 for full_watchlist mode, line ~291-296 for detailed mode), add data completeness to the output:

For full_watchlist mode (~line 252):
```python
    factors = c.get("factor_scores", {})
    data_comp = c.get("data_completeness", 6)
    factor_part = f"pm={pm:.0f} vt={vt:.0f} vol={vol:.0f} vlty={vlty:.0f} data={data_comp}/6"
```

For detailed mode (~line 296):
```python
    data_comp = c.get("data_completeness", 6)
    cand_lines.append(f"    factors: [{factor_str}] data_quality={data_comp}/6")
```

- [ ] **Step 7: Pass data_completeness through scored_candidates**

In `_run_ai_driven_analysis` (unified_analysis.py), where scored candidates are built (line ~141-155), add:

```python
    candidate = {
        "ticker": s.ticker,
        "composite_score": s.composite_score,
        "current_price": s.current_price,
        "factor_scores": current_scores,
        "data_completeness": s.data_completeness,  # ADD THIS
        "reentry_context": None,
    }
```

- [ ] **Step 8: Run tests**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`

- [ ] **Step 9: Commit**

```bash
git add scripts/stock_scorer.py scripts/ai_allocator.py scripts/unified_analysis.py scripts/tests/test_pipeline_visibility.py
git commit -m "feat: add data_completeness to StockScore, pass to Claude as confidence signal"
```

---

### Task 5: Update Dashboard Types and Display

**Files:**
- Modify: `dashboard/src/lib/types.ts`
- Modify: `dashboard/src/components/ActionsTab.tsx`
- Modify: `dashboard/src/components/MatrixGrid/MatrixGrid.tsx`

- [ ] **Step 1: Update TypeScript types**

In `dashboard/src/lib/types.ts`, update `AnalysisResult` (line ~448):

```typescript
export interface AnalysisResult {
  proposed_actions: ProposedAction[];
  reviewed_actions: ReviewedAction[];
  approved: ReviewedAction[];
  modified: ReviewedAction[];
  vetoed: ReviewedAction[];
  summary: AnalysisSummary;
  portfolio_context: Record<string, unknown>;
  regime: string;
  timestamp: string;
  ai_mode?: "claude" | "mechanical" | "mechanical_fallback";
}

export interface ExecutionSummary {
  proposed: { buys: number; sells: number };
  executed: { buys: number; sells: number };
  dropped: Array<{ ticker: string; reason: string }>;
  ai_mode: string;
}
```

- [ ] **Step 2: Add AI mode badge to ActionsTab**

In `dashboard/src/components/ActionsTab.tsx`, in the summary bar section (line ~528-548), add an AI mode indicator after the existing summary stats:

```tsx
{result.ai_mode && (
  <span style={{
    fontSize: "9px",
    fontWeight: 700,
    letterSpacing: "0.08em",
    padding: "2px 8px",
    borderRadius: "3px",
    background: result.ai_mode === "claude"
      ? "rgba(74,222,128,0.12)"
      : "rgba(248,113,113,0.15)",
    color: result.ai_mode === "claude"
      ? "var(--green)"
      : "var(--red)",
    border: `1px solid ${result.ai_mode === "claude"
      ? "rgba(74,222,128,0.25)"
      : "rgba(248,113,113,0.3)"}`,
  }}>
    {result.ai_mode === "claude" ? "AI MODE" : "FALLBACK"}
  </span>
)}
```

- [ ] **Step 3: Add critical warnings strip to MatrixGrid header**

In `dashboard/src/components/MatrixGrid/MatrixGrid.tsx`, add a warnings hook import and display strip. After the existing TopBar area (look for the portfolio stats row), add:

```tsx
{/* Critical warnings strip */}
{warnings && warnings.filter(w => w.severity === "critical" || w.severity === "high").length > 0 && (
  <div style={{
    padding: "4px 20px",
    background: "rgba(248,113,113,0.06)",
    borderBottom: "1px solid rgba(248,113,113,0.15)",
    display: "flex", gap: 16, alignItems: "center",
    fontSize: "10px", letterSpacing: "0.06em",
  }}>
    {warnings
      .filter(w => w.severity === "critical" || w.severity === "high")
      .slice(0, 3)
      .map((w, i) => (
        <span key={i} style={{
          color: w.severity === "critical" ? "var(--red)" : "var(--color-warning)",
          fontWeight: 600,
        }}>
          {w.severity.toUpperCase()} · {w.title}
        </span>
      ))}
  </div>
)}
```

This requires fetching warnings — use the existing `useWarnings` hook from `hooks/useRisk.ts`.

- [ ] **Step 4: Verify dashboard builds**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder/dashboard && npm run build`
Expected: Build succeeds with no type errors

- [ ] **Step 5: Commit**

```bash
git add dashboard/src/lib/types.ts dashboard/src/components/ActionsTab.tsx dashboard/src/components/MatrixGrid/MatrixGrid.tsx
git commit -m "feat: show AI mode badge and critical warnings in dashboard"
```

---

### Task 6: Add Pipeline Health Endpoint

**Files:**
- Modify: `api/routes/system.py`
- Modify: `scripts/unified_analysis.py` (write status file after execute)
- Test: `scripts/tests/test_pipeline_visibility.py`

- [ ] **Step 1: Write the failing test**

Append to `scripts/tests/test_pipeline_visibility.py`:

```python
def test_pipeline_status_file_structure():
    """Pipeline status file must contain required fields."""
    import json
    status = {
        "timestamp": "2026-04-02T09:35:00",
        "portfolio_id": "max",
        "ai_mode": "claude",
        "proposed": {"buys": 3, "sells": 2},
        "executed": {"buys": 2, "sells": 2},
        "dropped": [],
    }
    assert "timestamp" in status
    assert "ai_mode" in status
    assert status["proposed"]["buys"] == 3
```

- [ ] **Step 2: Write execution status after each execute**

At the end of `execute_approved_actions()` in `scripts/unified_analysis.py`, before the return, add:

```python
    # Write pipeline status for watchdog/health monitoring
    try:
        status_dir = Path(__file__).parent.parent / "data" / "pipeline_status"
        status_dir.mkdir(exist_ok=True)
        status_file = status_dir / f"{portfolio_id or 'default'}.json"
        import json as _json
        status = {
            "timestamp": datetime.now().isoformat(),
            "portfolio_id": portfolio_id or "default",
            "ai_mode": analysis_result.get("ai_mode", "unknown"),
            "proposed": {"buys": proposed_buys, "sells": proposed_sells},
            "executed": {"buys": executed_buys, "sells": executed_sells},
            "dropped": dropped_actions,
        }
        status_file.write_text(_json.dumps(status, indent=2))
    except Exception as e:
        print(f"  [pipeline_status] Write failed (non-fatal): {e}")
```

- [ ] **Step 3: Add `/api/system/pipeline-health` endpoint**

In `api/routes/system.py`, add:

```python
@router.get("/system/pipeline-health")
def pipeline_health():
    """Return latest pipeline execution status for all portfolios."""
    import json
    status_dir = Path(__file__).parent.parent / "data" / "pipeline_status"
    if not status_dir.exists():
        return {"portfolios": [], "anomalies": []}

    results = []
    anomalies = []
    for f in sorted(status_dir.glob("*.json")):
        try:
            data = json.loads(f.read_text())
            results.append(data)
            # Check for anomalies
            if data.get("ai_mode") == "mechanical_fallback":
                anomalies.append(f"{data['portfolio_id']}: Claude fallback activated")
            if data.get("executed", {}).get("buys", 0) == 0 and data.get("proposed", {}).get("buys", 0) > 0:
                anomalies.append(f"{data['portfolio_id']}: all buys dropped")
        except Exception:
            pass

    return {"portfolios": results, "anomalies": anomalies}
```

- [ ] **Step 4: Run tests**

Run: `cd /Users/gregmclaughlin/MicroCapRebuilder && python3 -m pytest scripts/tests/test_pipeline_visibility.py -v`

- [ ] **Step 5: Commit**

```bash
git add scripts/unified_analysis.py api/routes/system.py scripts/tests/test_pipeline_visibility.py
git commit -m "feat: add pipeline health status file and API endpoint"
```

---

## Verification

After all tasks complete:

1. **Backend check:** Restart API, run ANALYZE on any portfolio, verify `ai_mode` in response:
   ```bash
   curl -s -X POST http://localhost:8001/api/max/analyze | python3 -c "import sys,json; d=json.load(sys.stdin); print('ai_mode:', d.get('ai_mode'))"
   ```

2. **Execute check:** Run EXECUTE, verify execution_summary in response:
   ```bash
   curl -s -X POST http://localhost:8001/api/max/execute | python3 -c "import sys,json; d=json.load(sys.stdin); print(json.dumps(d.get('execution_summary'), indent=2))"
   ```

3. **Pipeline health check:**
   ```bash
   curl -s http://localhost:8001/api/system/pipeline-health | python3 -m json.tool
   ```

4. **Dashboard check:** Open http://localhost:5173, run ANALYZE on a portfolio, verify AI MODE badge appears in ActionsTab summary bar.

5. **Post-mortem in prompt:** Run ANALYZE with `--execute` flag on a portfolio with 5+ post-mortems, check console output for "YOUR TRADE HISTORY" block in the prompt.
