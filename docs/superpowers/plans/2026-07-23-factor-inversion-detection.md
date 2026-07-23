# Factor Inversion Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop MAX bleeding through a gate that hard-wires it into an inverted factor, and give every desk the ability to measure — and mechanically respond to — a factor that has stopped predicting.

**Architecture:** A new read-only measurement module (`factor_efficacy.py`) computes each factor's realized information coefficient (IC) against **benchmark-relative** forward returns, from data already on disk (`daily_scores.jsonl` + the daily scan's prewarmed bars). It persists a per-desk verdict file. Two consumers act on it: `candidate_gates` suspends a gate on a factor whose verdict is `INVERTED`, and the allocator prompt shows the PM the measured truth. Everything fails open — a missing or stale report reproduces today's exact behavior.

**Tech Stack:** Python 3 (`.venv/bin/python`), pandas/numpy, `yf_session.cached_download`, pytest, FastAPI (port 8001).

## Global Constraints

- `python3`, never `python`. Tests run via `.venv/bin/python -m pytest`.
- `except Exception as e:` — never bare `except:`.
- `pathlib.Path` for all paths. Import column names from `schema.py`.
- Cached bars only in the measurement path — never fan out to the network across the universe (`shadow_bench.py` discipline). SPY may fetch once.
- **Alpha, not raw return.** IC must be computed against benchmark-relative forward returns. Raw returns make every factor look inverted in a down tape.
- Merge-forward: a cold-cache run must never overwrite a good report with blanks.
- Fail-open everywhere on the money path. A malformed/absent efficacy report = today's behavior, with a note.
- Backward compatibility: `apply_candidate_gates(candidates, config)` must keep working unchanged for all callers and all existing tests.
- Suite must stay green: `.venv/bin/python -m pytest tests/ scripts/tests/` (664 green at plan time).
- Live money: config edits to `data/portfolios/*/config.json` are tracked in git — commit them separately with the measured justification in the message.

---

## File Structure

| File | Responsibility |
|---|---|
| `scripts/factor_efficacy.py` | **Create.** Compute per-factor IC vs benchmark-relative forward returns; assign verdicts; persist `factor_efficacy.json`; merge-forward. |
| `scripts/candidate_gates.py` | **Modify.** Accept an optional efficacy report; suspend gates on `INVERTED` factors; extend the note. |
| `scripts/unified_analysis.py:214-225` | **Modify.** Load the desk's efficacy report and pass it to `apply_candidate_gates`. |
| `scripts/ai_allocator.py:1054-1073, 1332` | **Modify.** Add a `FACTOR EFFICACY` prompt block + register it in `blocks_included`. |
| `scripts/mcr.py:433-444, 500-504` | **Modify.** Add `mcr factors` subcommand. |
| `api/routes/bench.py` | **Modify.** Add `GET /api/{portfolio_id}/factor-efficacy`. |
| `data/portfolios/max/config.json` | **Modify.** Remove the inverted `price_momentum` gate; set an evidence-based `composite_min`. |
| `scripts/tests/test_factor_efficacy.py` | **Create.** Unit tests for IC math, verdicts, merge-forward. |
| `scripts/tests/test_candidate_gates_efficacy.py` | **Create.** Tests for gate suspension + backward compatibility. |

---

## Task 1: Measure gate variants and choose MAX's config on evidence

Before writing production code, settle what MAX's gates *should* be. This task produces a number, not a feature.

**Files:**
- Create: `/private/tmp/claude-501/-Users-gregmclaughlin-MicroCapRebuilder/d715871e-a4dc-4131-9489-7f867a24107e/scratchpad/gate_sweep.py`

**Interfaces:**
- Produces: the chosen gate config for Task 7 (a dict written to the scratchpad as `gate_choice.json`).

- [ ] **Step 1: Write the sweep**

Sweep candidate gate configurations over `data/portfolios/max/daily_scores.jsonl`, grading each rule's top-20-by-composite selection at 5d and 10d forward alpha vs SPY. Variants: no gates; `volume>=40` alone; `price_momentum>=70` alone; the live pair; `composite_min` at 50/55/60; and `composite_min` combined with `volume>=40`.

- [ ] **Step 2: Run it**

Run: `.venv/bin/python <scratchpad>/gate_sweep.py`
Expected: a table of `rule → n, alpha@5d, alpha@10d, win rate`, plus `gate_choice.json`.

- [ ] **Step 3: Record the decision**

Pick the rule with the best 10d alpha that keeps a workable board (median survivors ≥ 30). Write the chosen dict + the measured deltas into `gate_choice.json` for Task 7's commit message.

---

## Task 2: `factor_efficacy.py` — IC computation and verdicts

**Files:**
- Create: `scripts/factor_efficacy.py`
- Test: `scripts/tests/test_factor_efficacy.py`

**Interfaces:**
- Produces:
  - `FACTORS: tuple[str, ...]` = `("momentum", "quality", "earnings", "volume", "volatility", "value_timing")`
  - `GATE_FACTOR_ALIASES: dict[str, str]` mapping gate config keys → score keys (`{"price_momentum": "momentum"}`)
  - `classify(ic_mean: float | None, n: int, top_alpha: float | None, bottom_alpha: float | None) -> str` → one of `PREDICTIVE` / `NEUTRAL` / `INVERTED` / `UNKNOWN`
  - `compute_efficacy(portfolio_id: str, lookback_days: int = 45) -> dict`
  - `load_efficacy(portfolio_id: str) -> dict | None` (read-only, never computes)
  - `inverted_factors(report: dict | None) -> set[str]` — score-key names whose verdict is `INVERTED`
  - `format_efficacy_block(report: dict | None) -> str` — allocator prompt text, `""` when unusable
  - Report shape:
    ```python
    {"portfolio_id": str, "generated_at": str, "lookback_days": int,
     "n_observations": int, "benchmark": "SPY", "horizons": [5, 10],
     "factors": {"<score_key>": {"ic": {"5": float|None, "10": float|None},
                                 "ic_mean": float|None, "n": int,
                                 "top_decile_alpha": float|None,
                                 "bottom_decile_alpha": float|None,
                                 "verdict": str}}}
    ```

- [ ] **Step 1: Write the failing tests**

```python
#!/usr/bin/env python3
"""Factor efficacy — IC math, verdicts, merge-forward, fail-open."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import factor_efficacy as fe


def test_classify_flags_inversion_only_with_evidence():
    # Negative IC + top decile genuinely below bottom decile = INVERTED
    assert fe.classify(-0.06, 500, top_alpha=-5.0, bottom_alpha=-1.0) == "INVERTED"


def test_classify_requires_decile_confirmation():
    # Negative IC but the deciles disagree -> not enough evidence to invert a gate
    assert fe.classify(-0.06, 500, top_alpha=1.0, bottom_alpha=-1.0) == "NEUTRAL"


def test_classify_unknown_below_min_observations():
    assert fe.classify(-0.50, 10, top_alpha=-9.0, bottom_alpha=0.0) == "UNKNOWN"


def test_classify_predictive():
    assert fe.classify(0.20, 500, top_alpha=2.0, bottom_alpha=-4.0) == "PREDICTIVE"


def test_classify_none_ic_is_unknown():
    assert fe.classify(None, 500, top_alpha=None, bottom_alpha=None) == "UNKNOWN"


def test_inverted_factors_extracts_score_keys():
    report = {"factors": {
        "momentum": {"verdict": "INVERTED"},
        "value_timing": {"verdict": "PREDICTIVE"},
        "volume": {"verdict": "UNKNOWN"},
    }}
    assert fe.inverted_factors(report) == {"momentum"}


def test_inverted_factors_none_report_is_empty():
    assert fe.inverted_factors(None) == set()
    assert fe.inverted_factors({}) == set()


def test_format_block_empty_when_no_report():
    assert fe.format_efficacy_block(None) == ""
    assert fe.format_efficacy_block({"factors": {}}) == ""


def test_format_block_names_the_inverted_factor():
    report = {"n_observations": 900, "lookback_days": 45, "benchmark": "SPY",
              "factors": {
                  "momentum": {"ic_mean": -0.08, "n": 900, "verdict": "INVERTED",
                               "top_decile_alpha": -5.5, "bottom_decile_alpha": -2.1},
                  "value_timing": {"ic_mean": 0.19, "n": 900, "verdict": "PREDICTIVE",
                                   "top_decile_alpha": 2.2, "bottom_decile_alpha": -4.6},
              }}
    block = fe.format_efficacy_block(report)
    assert "momentum" in block and "INVERTED" in block
    assert "value_timing" in block and "PREDICTIVE" in block


def test_merge_forward_keeps_prior_when_new_is_blank(tmp_path):
    prior = {"portfolio_id": "x", "n_observations": 800,
             "factors": {"momentum": {"verdict": "INVERTED", "ic_mean": -0.08, "n": 800}}}
    fresh = {"portfolio_id": "x", "n_observations": 0, "factors": {}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["factors"]["momentum"]["verdict"] == "INVERTED"
    assert merged.get("stale") is True


def test_merge_forward_prefers_fresh_when_it_has_data():
    prior = {"n_observations": 800, "factors": {"momentum": {"verdict": "INVERTED", "n": 800}}}
    fresh = {"n_observations": 900, "factors": {"momentum": {"verdict": "PREDICTIVE", "n": 900}}}
    merged = fe.merge_forward(prior, fresh)
    assert merged["factors"]["momentum"]["verdict"] == "PREDICTIVE"
    assert not merged.get("stale")


def test_load_efficacy_missing_file_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_DATA_DIR", str(tmp_path))
    assert fe.load_efficacy("nonexistent-desk") is None


def test_ic_is_zero_for_constant_factor():
    # A factor with no variance cannot correlate with anything
    rows = [{"f": 50.0, "alpha": a} for a in (1.0, -2.0, 3.0, -4.0)]
    assert fe.pearson([r["f"] for r in rows], [r["alpha"] for r in rows]) is None


def test_pearson_matches_known_value():
    assert fe.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert fe.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest scripts/tests/test_factor_efficacy.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'factor_efficacy'`

- [ ] **Step 3: Implement `scripts/factor_efficacy.py`**

Implement per the interface above. Key constants:

```python
FACTORS = ("momentum", "quality", "earnings", "volume", "volatility", "value_timing")
GATE_FACTOR_ALIASES = {"price_momentum": "momentum"}
HORIZONS = (5, 10)
BENCHMARK = "SPY"
MIN_OBSERVATIONS = 150
IC_INVERTED = -0.03
IC_PREDICTIVE = 0.05
MAX_TICKERS = 600          # deterministic stride sample — reproducible, bounded
DEFAULT_LOOKBACK_DAYS = 45
```

`classify` returns `UNKNOWN` when `ic_mean is None or n < MIN_OBSERVATIONS`; `INVERTED` when `ic_mean <= IC_INVERTED` **and** `top_alpha` and `bottom_alpha` are both present **and** `top_alpha < bottom_alpha` (the double condition — a negative correlation alone is not enough to suspend a live gate); `PREDICTIVE` when `ic_mean >= IC_PREDICTIVE`; else `NEUTRAL`.

`pearson(xs, ys)` returns `None` when `len < 3` or either series has zero variance.

`compute_efficacy` reads `daily_scores.jsonl`, keeps rows within `lookback_days`, takes a deterministic stride sample of at most `MAX_TICKERS` tickers, loads closes via `cached_download(ticker, period="3mo")` (cached-only; skip on miss), computes forward alpha `= ticker_return - spy_return` per horizon, then per factor computes IC and decile alphas. Writes via `merge_forward` to `data/portfolios/{id}/factor_efficacy.json`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest scripts/tests/test_factor_efficacy.py -v`
Expected: PASS (13 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/factor_efficacy.py scripts/tests/test_factor_efficacy.py
git commit -m "feat(learn): measure whether each factor still predicts — the inversion detector"
```

---

## Task 3: Suspend gates on inverted factors

**Files:**
- Modify: `scripts/candidate_gates.py`
- Test: `scripts/tests/test_candidate_gates_efficacy.py`

**Interfaces:**
- Consumes: `factor_efficacy.inverted_factors`, `factor_efficacy.GATE_FACTOR_ALIASES`
- Produces: `apply_candidate_gates(scored_candidates, config, efficacy=None) -> (list, str)` — third arg optional, defaults to today's behavior.

- [ ] **Step 1: Write the failing tests**

```python
#!/usr/bin/env python3
"""Candidate gates must not enforce a floor on a factor that has inverted."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from candidate_gates import apply_candidate_gates

CONFIG = {"candidate_gates": {"price_momentum": 70, "volume": 40, "min_survivors": 5}}


def _cand(t, mom, vol, comp):
    return {"ticker": t, "composite_score": comp,
            "factor_scores": {"momentum": mom, "volume": vol}}


BOARD = [_cand(f"T{i}", mom=90 if i < 6 else 20, vol=60, comp=60 - i)
         for i in range(20)]


def test_without_efficacy_behaviour_is_unchanged():
    kept, note = apply_candidate_gates(BOARD, CONFIG)
    assert len(kept) == 6
    assert "price_momentum>=70" in note


def test_inverted_momentum_suspends_only_that_gate():
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 20                      # momentum floor no longer applied
    assert "SUSPENDED" in note and "price_momentum" in note
    assert "volume>=40" in note                 # the other gate still stated


def test_predictive_factor_gate_still_enforced():
    eff = {"factors": {"momentum": {"verdict": "PREDICTIVE"}}}
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 6


def test_unknown_verdict_leaves_gate_armed():
    eff = {"factors": {"momentum": {"verdict": "UNKNOWN"}}}
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 6


def test_all_gates_suspended_returns_full_board():
    eff = {"factors": {"momentum": {"verdict": "INVERTED"},
                       "volume": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, CONFIG, efficacy=eff)
    assert len(kept) == 20
    assert "SUSPENDED" in note


def test_malformed_efficacy_fails_open_to_armed_gates():
    kept, _ = apply_candidate_gates(BOARD, CONFIG, efficacy={"factors": "nonsense"})
    assert len(kept) == 6


def test_composite_min_unaffected_by_factor_inversion():
    cfg = {"candidate_gates": {"price_momentum": 70, "composite_min": 55, "min_survivors": 1}}
    eff = {"factors": {"momentum": {"verdict": "INVERTED"}}}
    kept, note = apply_candidate_gates(BOARD, cfg, efficacy=eff)
    assert all(c["composite_score"] >= 55 for c in kept)
    assert "composite>=55" in note
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest scripts/tests/test_candidate_gates_efficacy.py -v`
Expected: FAIL — `apply_candidate_gates() got an unexpected keyword argument 'efficacy'`

- [ ] **Step 3: Implement**

Add the `efficacy` parameter. After `factor_mins` is parsed, resolve suspensions inside a `try/except Exception` (fail-open to armed gates):

```python
suspended = {}
try:
    from factor_efficacy import inverted_factors, GATE_FACTOR_ALIASES
    bad = inverted_factors(efficacy)
    for gate_key in list(factor_mins):
        score_key = GATE_FACTOR_ALIASES.get(gate_key, gate_key)
        if score_key in bad:
            suspended[gate_key] = factor_mins.pop(gate_key)
except Exception as e:
    logging.warning("factor efficacy unavailable, gates stay armed: %s", e)
```

When `suspended` is non-empty, prepend to the note:
`"CANDIDATE GATES: {keys} SUSPENDED — measured INVERTED over the trailing window (high scores underperformed low ones); this desk's floor on {keys} is not being enforced this cycle. "`

Keep the existing bypass/fail-open branches and the `dropped`/`kept` accounting intact. When every factor gate is suspended and no `composite_min` is set, return the full board with the suspension note.

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python -m pytest scripts/tests/test_candidate_gates_efficacy.py scripts/tests/ -k "gate" -v`
Expected: PASS, and all pre-existing gate tests still pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/candidate_gates.py scripts/tests/test_candidate_gates_efficacy.py
git commit -m "fix(gates): suspend a factor floor the ledger says has inverted"
```

---

## Task 4: Wire efficacy into the live analyze path

**Files:**
- Modify: `scripts/unified_analysis.py:214-225`

**Interfaces:**
- Consumes: `factor_efficacy.load_efficacy`, `apply_candidate_gates(..., efficacy=...)`

- [ ] **Step 1: Modify the call site**

```python
try:
    from candidate_gates import apply_candidate_gates
    _eff = None
    try:
        from factor_efficacy import load_efficacy
        _eff = load_efficacy(_portfolio_id)
    except Exception as e:
        logging.warning("factor_efficacy load failed (gates stay armed): %s", e)
    scored_candidates, _gate_note = apply_candidate_gates(
        scored_candidates, config, efficacy=_eff
    )
    if _gate_note:
        print(f"  {_gate_note}")
except Exception as e:
    logging.warning("candidate_gates failed (fail-open, full board): %s", e)
```

Confirm the portfolio-id variable in scope at that point (it is `_portfolio_id` elsewhere in this function — verify before writing, do not assume).

- [ ] **Step 2: Verify the integration suite**

Run: `.venv/bin/python -m pytest tests/integration/ -v`
Expected: PASS (97 tests)

- [ ] **Step 3: Commit**

```bash
git add scripts/unified_analysis.py
git commit -m "feat(analyze): gates consult measured factor efficacy on the live path"
```

---

## Task 5: Show the PM the measured truth

**Files:**
- Modify: `scripts/ai_allocator.py` (near the `LEARNED FACTOR WEIGHTS` block ~1054-1073, and `blocks_included` ~1332)

**Interfaces:**
- Consumes: `factor_efficacy.load_efficacy`, `factor_efficacy.format_efficacy_block`

- [ ] **Step 1: Add the block**

After `_factor_block` is built, add:

```python
_efficacy_block = ""
if portfolio_id:
    try:
        from factor_efficacy import load_efficacy, format_efficacy_block
        _efficacy_block = format_efficacy_block(load_efficacy(portfolio_id))
    except Exception as e:
        print(f"  [AI Allocator] Factor efficacy load failed (non-fatal): {e}")
```

Insert `_efficacy_block` into the prompt immediately after `_factor_block`, and register it in `blocks_included` as `("factor_efficacy", _efficacy_block)` directly after `("factor_intelligence", _factor_block)`.

The block must state plainly that these are **measured** correlations against forward benchmark-relative returns over the trailing window, that they describe the tape and not the desk's skill, and that an `INVERTED` factor means high scores on it underperformed low ones.

- [ ] **Step 2: Verify the prompt renders**

Run: `.venv/bin/python -c "
import sys; sys.path.insert(0,'scripts')
from portfolio_state import load_portfolio_state
from ai_allocator import _build_allocation_prompt
s = load_portfolio_state(fetch_prices=False, portfolio_id='max')
p, b = _build_allocation_prompt(s, [], portfolio_id='max')
print('factor_efficacy' in b, 'FACTOR EFFICACY' in p)
"`
Expected: `True True`

- [ ] **Step 3: Run the allocator tests**

Run: `.venv/bin/python -m pytest scripts/tests/ -k "allocator or prompt" -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add scripts/ai_allocator.py
git commit -m "feat(prompt): tell the PM which of its factors still predict"
```

---

## Task 6: Surfaces — CLI and API

**Files:**
- Modify: `scripts/mcr.py` (add `cmd_factors` near `cmd_bench:433`, parser near `:500`)
- Modify: `api/routes/bench.py`

- [ ] **Step 1: Add `mcr factors`**

```python
def cmd_factors(args) -> int:
    """Which factors still predict? Measured IC vs forward alpha."""
    import json as _json
    from factor_efficacy import compute_efficacy, load_efficacy
    from portfolio_registry import list_portfolios
    ids = [args.portfolio] if args.portfolio else list(list_portfolios(active_only=True))
    for pid in ids:
        rep = compute_efficacy(pid, lookback_days=args.days) if args.refresh else load_efficacy(pid)
        print(f"\n═══ {pid} ═══")
        if not rep:
            print("  no report yet — run with --refresh")
            continue
        print(f"  n={rep.get('n_observations', 0)} obs over {rep.get('lookback_days')}d vs {rep.get('benchmark')}")
        for name, f in sorted(rep.get("factors", {}).items(),
                              key=lambda kv: -(kv[1].get("ic_mean") or -9)):
            ic = f.get("ic_mean")
            print(f"  {name:<14} IC {('%+.3f' % ic) if ic is not None else '   n/a':>7}  {f.get('verdict')}")
    return 0
```

Parser:

```python
fx = sub.add_parser("factors", help="measured factor efficacy: which factors still predict")
fx.add_argument("--portfolio")
fx.add_argument("--days", type=int, default=45)
fx.add_argument("--refresh", action="store_true", help="recompute instead of reading the last report")
fx.set_defaults(func=cmd_factors)
```

Match the existing dispatch style in this file (verify how `cmd_bench` is wired before writing — `set_defaults(func=...)` vs an `if args.cmd` ladder).

- [ ] **Step 2: Add the route**

```python
@router.get("/factor-efficacy")
def get_factor_efficacy(
    portfolio_id: str = Depends(validate_portfolio_id),
    refresh: bool = Query(default=False, description="Recompute now instead of serving the last report"),
):
    """Measured per-factor information coefficient vs forward benchmark-relative
    returns. INVERTED means high scores on that factor underperformed low ones."""
    if refresh:
        try:
            from factor_efficacy import compute_efficacy
            return serialize(compute_efficacy(portfolio_id))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    f = DATA_DIR / "portfolios" / portfolio_id / "factor_efficacy.json"
    if not f.exists():
        raise HTTPException(status_code=404, detail="No efficacy report yet — run `mcr factors --refresh` or pass ?refresh=true")
    try:
        return serialize(json.loads(f.read_text()))
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=500, detail=f"efficacy report unreadable: {e}")
```

- [ ] **Step 3: Verify both**

Run: `./mcr factors --portfolio max --refresh`
Expected: a factor table with `momentum` showing a negative IC and verdict `INVERTED`.

Restart uvicorn, then:
Run: `curl -s http://localhost:8001/api/max/factor-efficacy | head -40`
Expected: JSON report, HTTP 200.

- [ ] **Step 4: Commit**

```bash
git add scripts/mcr.py api/routes/bench.py
git commit -m "feat(surface): mcr factors + GET /factor-efficacy"
```

---

## Task 7: Fix MAX's gate (the immediate money change)

**Files:**
- Modify: `data/portfolios/max/config.json`

Do this **last** so the auto-suspend machinery already exists as a backstop — but do it explicitly rather than relying on it, because a cold-cache report yields `UNKNOWN`, which leaves gates armed.

- [ ] **Step 1: Apply the config from Task 1's `gate_choice.json`**

Remove `price_momentum` from `candidate_gates`. Apply whatever `composite_min` / `volume` decision Task 1 measured.

- [ ] **Step 2: Verify the board opens up**

Run: `.venv/bin/python -c "
import sys, json; sys.path.insert(0,'scripts')
from candidate_gates import apply_candidate_gates
cfg = json.load(open('data/portfolios/max/config.json'))
print('gates now:', cfg.get('candidate_gates'))
"`
Expected: no `price_momentum` key.

- [ ] **Step 3: Commit with the measured justification**

```bash
git add data/portfolios/max/config.json
git commit -m "fix(max): drop the momentum gate — the factor inverted

Measured over 2026-06-23..07-23 on max's own scored universe:
price_momentum IC vs 10d forward alpha is NEGATIVE; the gated top-20
returned -1.83% alpha (38% win) vs -0.53% ungated. Gate survival fell
32-40% (late June) to 5.6-12.8% (late July) — the board was strangled
into the one factor that stopped working."
```

---

## Task 8: Verify the whole system

- [ ] **Step 1: Full suite**

Run: `.venv/bin/python -m pytest tests/ scripts/tests/`
Expected: ≥664 passed (664 at plan time + new tests), 0 failed.

- [ ] **Step 2: Standing system check**

Run: `.venv/bin/python scripts/verify_system.py`
Expected: all green across desks (maxfork `ledger_reconciles FAIL` is known noise — a desk with 0 trades).

- [ ] **Step 3: Restart the API**

Run: `uvicorn api.main:app --host 127.0.0.1 --port 8001` (background), then `curl -s http://localhost:8001/api/health`
Expected: healthy.

- [ ] **Step 4: End-to-end dry check on MAX**

Confirm the gate note and the efficacy block both appear in a freshly built allocator prompt for `max`, and that the candidate count is materially larger than under the old gate.

- [ ] **Step 5: Update `PROJECT_STATE.md` and commit**

Record: the diagnosis (break week 2026-06-22, fleet-wide, momentum inversion), the measured gate cost, what shipped, and the fact that `INVERTED` verdicts auto-suspend gates going forward.

---

## Self-Review

**Spec coverage:** #1 (fix the gate) = Tasks 1 + 7. #2 (notice a factor inverted) = Tasks 2–6. Verification = Task 8. No gaps.

**Placeholder scan:** every code step carries real code; Task 1 is deliberately a measurement task whose output is a number, and its output file is named and consumed by Task 7.

**Type consistency:** `apply_candidate_gates(candidates, config, efficacy=None)` is used identically in Tasks 3, 4. `load_efficacy` / `compute_efficacy` / `format_efficacy_block` / `inverted_factors` signatures match across Tasks 2, 3, 4, 5, 6. `GATE_FACTOR_ALIASES` maps the config key `price_momentum` to the score key `momentum` — the one naming mismatch in the system, handled in exactly one place.

**Known risk:** `MIN_OBSERVATIONS = 150` with `MAX_TICKERS = 600` over a 45-day window should yield ~1–2k observations for an active desk. A desk with a short score history returns `UNKNOWN` and keeps today's behavior — correct, but it means new desks get no protection until they have history.
