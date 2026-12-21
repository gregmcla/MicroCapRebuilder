# Result E: what the PM sees, and what stands between it and a trade

Code read at main = HEAD = 1472cad5a (the working tree's scripts/ and dashboard/ match main). Read only; nothing was run except read-only greps and one read-only pass over the local `data/portfolios/*/config.json`. Those configs are the **Mac copy, which is stale**. The server is authoritative.

All paths are relative to /Users/gregmclaughlin/MicroCapRebuilder.

---

## A. Numbered flow: Analyze to execution

1. **Entry: `analysis_service.analyze`** (scripts/analysis_service.py:394)
   - It checks the lifecycle: only `in_rotation` desks may run (:417).
   - It takes a per-desk lock.
   - It returns the cached slot if the last one is under 60 s old and `force` is off (`ANALYZE_COOLDOWN_SECONDS=60`, :49, :433).
   - If the watchlist is stale it rescans first (:446-451).
   - It retries pending journal finalizations (:461), then calls `run_unified_analysis(dry_run=True)` (:464).
   - It writes the slot `.last_analysis[.buys|.sells].json` (:466-469). Before that it marks the previous slot SUPERSEDED (:299-337) and clears stale decision sidecars.

2. **`run_unified_analysis`** (scripts/unified_analysis.py:1039)
   - It loads the state with live prices (:1074) and refuses a desk without `ai_driven` (:1088).
   - It starts a decision trace.
   - It runs **Layer 1 RiskLayer** (`_run_layer1_risk`, :950): stop, target and deterioration sell *flags* plus `updated_stops` (the operative stops). Config: RiskLayer reads the desk config (stops, trailing, regime stop; not traced further).
   - It calls `_run_ai_driven_analysis` (:420).

3. **Candidate board** (`_run_ai_driven_analysis`, :458-643)
   1. It takes ACTIVE watchlist entries minus held tickers (:465-475). The scan builds the watchlist upstream: `discovery.filters` `min_price` (default 5), `max_price`, `min_avg_volume` (default 200k), `min_market_cap_m`/`max_market_cap_m` (stock_discovery.py:525-590), plus the watchlist max-size trim (watchlist_manager.py:452). Analyze applies none of these again.
   2. It prewarms fundamentals (`prewarm_info_for_tickers`) and records `fundamentals_as_of`/`age_days` (:478-510).
   3. It scores every candidate with `StockScorer.score_watchlist` using 3-month bars from the local store (:514-520).
      - `score_stock` returns None, so the name silently drops, when it has no bars or a NaN or non-positive price (stock_scorer.py:764-800).
      - **No stale-bar guard exists on this path.** I found none in stock_scorer, unified_analysis or ai_allocator. The only stale-bar code in stock_discovery is a cache sweep (:1577).
   4. It sorts by `composite_score` descending (:579).
   5. **`candidate_gates`** (candidate_gates.py, called :591-620). These are per-desk factor floors plus `composite_min`.
      - Gates **fail open** below `min_survivors` (default 10).
      - A floor on a factor that `factor_efficacy` measures as INVERTED is **suspended** for the cycle. Efficacy is loaded only when `memory_enabled` (:599).
      - A note goes into the candidates header.
      - Local configs: only **max** has gates (`{"composite_min":60,"min_survivors":10}`).
   6. **`min_score_threshold` is NOT enforced** on the AI path. It is recorded as `threshold_enforced=False`, "advisory" (:671-689).
   7. **Decision-price refresh** (`_refresh_ai_candidate_prices`, :286-415).
      - During OPEN or PRE_MARKET, any candidate without a trusted current quote is **removed** (:398-403). Yahoo is cross-checked with Public.com when available.
      - In AFTER_HOURS, CLOSED or WEEKEND, candidates are repriced to the last 1-minute print in batches of 50, or keep the last regular bar. None are removed.
      - Quirk: AFTER_HOURS hits the first branch (:309), so the extended-hours branch at :363 only runs for PRE_MARKET.
   8. Sector evidence is upserted per candidate from the sector map (:762-768).
   9. Other prompt inputs gathered: `TradeAnalyzer` stats, `PortfolioAnalytics` metrics, days since last buy, freshness context (:713-759). `FactorLearner.get_factor_summary()` is fetched into `prompt_extras["factor_summary"]` (:745-750) but **never rendered**: fetched, not plumbed.

4. **Menu cut** (`ai_allocator._presented_candidates`, :92-94). The PM sees `scored_candidates[:50]` unless `full_watchlist_prompt` is true, which shows all. **Verified: top 50.** Ranking is the post-gate, post-refresh composite order. Locally only `reality-override` has `full_watchlist_prompt: true`.
   - Per-candidate data, detailed mode (:1357-1392):
     - decision price, its source and as-of time
     - `factor_coverage=N/6`
     - an OVERLAP line: sector held weight, tagged LIGHT/MODERATE/HEAVY (≥15/≥30%), or "UNKNOWN (verify...)"
     - `typed_facts` JSON plus provenance:
       - raw `yfinance.info`: industry, business_summary (140 chars), revenue_growth, earnings_growth, gross_margin, roe, debt_to_equity (÷100), forward_pe, trailing_pe, market_cap_m. These carry status CURRENT, or STALE once older than the fundamentals TTL, or UNKNOWN.
       - derived scores: composite, price_momentum, earnings_growth_score, quality_score, value_timing, volume_score, volatility_score
       - sector, with status UNKNOWN (unified_analysis.py:138-215)
     - a reentry block when the name was recently sold (needs `memory_enabled`)
   - **Not given to the PM:** raw price history or bars, the 5-day move (kept out on purpose, :453-455), the `factor_scores` dict, and the `evidence` dict. Only the typed facts render.
   - **News is empty:** headlines are off unless the env var `MCR_NEWS_HEADLINES=1` is set (macro_context.py:151-175). The macro block is then only the 7 indicators: WTI, Brent, Gold, DXY, VIX, 10Y, SPY.
   - Compact mode (`full_watchlist_prompt`) puts the same data on one line per stock.

5. **Prompt assembly** (`_build_allocation_prompt`, :1074-2059). The block order is in the table in section B.

6. **PM call** (:356-455).
   - `ai_provider` (anthropic/openai) and `ai_model` (else `CLAUDE_MODEL`); `ai_effort` (default `DEFAULT_AI_EFFORT`).
   - Anthropic goes through `pm_contract.call_plan` (pm_contract.py:160), which sets these limits:
     - **input admission:** 64K tokens for the whole prompt, plus per-section ceilings: book_risk 10K, candidates 40K, market 16K, memory 16K
     - an exceeded limit **raises, which means mechanical fallback with all buys dropped**
     - output: 48K tokens, with one 64K retry on `max_tokens`
     - JSON schema enforced
   - **Failure means mechanical fallback.** On no client, a prompt error, a parse error or truncation, only Layer-1 sells execute and all buys drop, with an alert (`_alert_ai_bypass`, :850).

7. **Parse** (`pm_contract.parse_plan`, :62-132).
   - Schema-validated.
   - Thesis over 150 words or notes over 400 words are dropped, but the plan is kept.
   - **A duplicate ticker across buys and sells raises, so the whole plan goes to fallback** (:126-131).
   - `trims` is stamped (ai_allocator.py:83) but not in the schema. Trims are sells with fewer shares.
   - Proposal IDs are minted here (:74-89).

8. Validators: see section C.

9. **Slot written.** Every surviving action is APPROVE. Rejected proposals stay in `claim_set` and the trace. Trade Review shows them as "Validator-rejected, never reached you".

10. **Trade Review → `POST /api/{pid}/execute`** → `execute_slot` (analysis_service.py:512) → `execute_approved_actions` (unified_analysis.py:2885). Execution guards are listed in C3.

---

## B. Prompt blocks, in order (ai_allocator.py:1934-2022)

Global switches:
- `memory_enabled` (default True) gates most memory blocks.
- `journal_enabled` (default True) gates journal blocks.
- Clear Memory's `history_hidden_before` hides older history.

`blocks_included` manifest: :2029-2050.

| # | Block | What it says | Setting(s) | Steers? (quote) |
|---|---|---|---|---|
| 0 | Preamble | "You PROPOSE ... Deterministic validation, human approval, and execution retain authority" | none | No |
| 1 | **STRATEGY DNA** (:1936-1937) | The desk mandate verbatim | `strategy_dna` (or `strategy.strategy_dna`), read at unified_analysis.py:440 | Yes, by design. **Default when the DNA is empty:** "Buy high-quality companies with strong momentum. Preserve capital." (a momentum tilt) |
| 2 | Asymmetric directive (:1925-1932) | Hard-coded for `asymmetric-catalyst-hunters` only | **portfolio_id hard-coded, no config** | **Yes, toward buying:** "must not have an empty portfolio; maintain at least one holding. If currently empty, identify the strongest evidenced eligible BUY" |
| 3 | STRATEGY CHANGED (:1800-1809; dna_change.py:161) | The DNA was replaced on date X; earlier journal notes describe the old mandate | `strategy_dna_changed_at`; memory and journal on. Expires after the first journal entry under the new DNA | No (facts only) |
| 4 | INCUBATING DESK (:1757-1773) | "YOUR PROPOSALS CANNOT EXECUTE"; write the journal in the conditional | registry status `incubating` | Mild: "graded on the QUALITY of the call, not on deployment" |
| 5 | NO TRACK RECORD (:1775-1795) | 0 closes, so lessons are inherited priors | memory on and `track_record.has_own_evidence=False` | Deliberately neutral; the directional tail line was removed |
| 6 | PORTFOLIO JOURNAL (:1811-1884) | Full journal.md. Header "your own notes ... written by you, for you", or a no-record variant; "!! UNVERIFIED" tag on a legacy journal | journal and memory on | Content is the PM's own prior text, so it can carry forward its own biases |
| 6a | JOURNAL ACCOUNTABILITY (:1844-1873) | Thesis from 3 versions back (600 chars) plus realized closes since | same | "Grade that thesis ... keep what the ledger proved, kill what it refuted" (process instruction, not a direction) |
| 6b | UNRECONCILED CYCLES (:1892-1904) | Cycles that executed but whose write-up failed (from the ledger) | journal and memory on | No |
| 7 | PORTFOLIO STATE | Equity, cash, and idle-cash note "(idle Nd — last buy ...)" | idle note needs memory on | Mild: the idle-days count invites deployment pressure (unsure how much) |
| 8 | CURRENT POSITIONS (:1155-1247) | Per holding: entry → NOW, P&L, operative stop (BREACHED / NOT BREACHED precomputed, with stop type), target, weight, sector, days held, typed facts | none; stops come from RiskLayer | "do NOT re-derive prices from P&L%" (an anti-error rule) |
| 9 | CURRENT SECTOR ALLOCATION (:1264-1269) | Sector % and position count | none | No |
| 10 | STALE PRICES (:1558-1566) | Held names that failed ≥2 quote refreshes | `state.stale_alerts` | "Do NOT act on a stop/target for these without a fresh price" |
| 11 | DATA FRESHNESS (:1571-1583) | Market status, watchlist age, warnings (stale watchlist, market not OPEN) | always, when the context builds | No |
| 12 | PORTFOLIO PERFORMANCE (:1590-1601) | Return vs benchmark, alpha, drawdown, win rate, reward/risk | memory on, history not hidden, ≥5 trades | Implicit: a losing record may induce caution. No directive |
| 13 | LEARNED FACTOR WEIGHTS (:1612-1631) | Ranked `scoring.default_weights` | memory on, ≥10 trades; reads **config `scoring.default_weights`** | **Yes:** "higher weight = the factor the ledger found more predictive for this desk". The asymmetric desk gets neutral wording instead ("not evidence that a factor currently predicts"). Unsure whether each desk's config weights really come from the learner |
| 14 | FACTOR EFFICACY (:1638-1650; factor_efficacy.py:408-447) | IC per factor (PREDICTIVE / NEUTRAL / INVERTED), top vs bottom decile alpha | memory on; **hard-coded off for `max`** (:1643-1644) | **Yes:** "INVERTED = high scorers on that factor UNDERPERFORMED low scorers. **Weight it against, not for.**" |
| 15 | OPERATOR VETOES (:1656-1670; veto_feedback.py:116-163) | Per ticker and action: declined N times, last date, size, "still held", "Reason given: CODE ("note")" | memory on; 30-day lookback (constant, not config); Clear Memory cutoff | Designed neutral: "not a standing prohibition — you may propose any of these again. If you do, state what has CHANGED" |
| 16 | YOUR RECENT TRADE DECISIONS (:1672-1681; recent_trades.py:165) | The last ≤15 closes: entry factors, "You said", outcome | memory on, ≥3 closes | "Look for systematic patterns — entries you'd want to repeat or avoid" |
| 17 | TRADES CLUSTERED BY DOMINANT ENTRY FACTOR (:1683-1692; recent_trades.py:201) | Wins, losses and average P&L per dominant factor | memory on, ≥3 closes | Implicit factor tilt: "What kinds of entries have actually paid off — and which haven't" |
| 18 | OBSERVATIONS (:1694-1710; reflection.py:126-215) | Operator-approved or live own observations (cap 10), plus cross-portfolio ones (cap 5); same DNA fingerprint only | memory on; observation state and approval; regime label | "Weigh these as evidence — not as commandments" |
| 19 | MARKET REGIME (:1429-1448) | Regime and strength, SPY vs 200-day SMA, 20-day return | `regime.enabled` (default on). Local configs: no desk sets it off | "Regime is context ... not a mechanical constraint. **Adjust selectivity and sizing as your mandate demands.**" Mild steer. The hard-constraint text also says "(currently the regime stop governs every position)" |
| 20 | MACRO CONTEXT (:1712-1730) | 7 indicators at the latest daily close; headlines empty | env `MCR_NEWS_HEADLINES` (off); `discovery.max_candidates` sets how many tickers news is fetched for | No (data only) |
| 21 | POSITIONS FLAGGED BY RISK ANALYSIS (:1271-1298) | Layer-1 flags with triggers, or an explicit "NONE ... ZERO stop breaches" | Layer-1 RiskLayer config | "THIS LIST IS THE ONLY AUTHORITY ON STOP BREACHES" (anti-error) |
| 22 | RECENTLY SOLD (:1409-1427) | Recently sold candidates on the menu: days ago, reason, factor improved or not | memory on; `enhanced_trading.reentry_guard.{enabled, lookback_days=30, meaningful_change_threshold_pts=10}` | **Yes, against re-buys:** "Re-buying yesterday's losers is the most common avoidable mistake." The per-candidate block says "Critically justify reentry or reject." |
| 23 | WATCHLIST CANDIDATES (:1300-1407) | Top-50 or all; FACTOR KEY (vlty = calmness); TYPED FACT SCHEMA; gate note | `full_watchlist_prompt`, `candidate_gates` | Header: "advisory data". OVERLAP tags HEAVY/MODERATE/LIGHT. Gate note: "removed as unfit for this desk's DNA" |
| 24 | PORTFOLIO LIMITS (:1457-1534) | Hard rails: max position %, max positions, loss at stop, max invested, sector, top-3, exit-review line | `max_position_pct`, `max_positions`, `max_loss_at_stop_pct`, `max_invested_pct`, `constraint_enforcement.*`, `enhanced_trading.layer3.{sector_limit_pct, top3_limit_pct}`, `exit_review.{minimum_sessions, forced_liquidation}` | Deliberately anti-quota: "There is NO per-cycle deployment quota. Cash is a valid position"; "never deploy merely to hit a target" |
| 25 | Mode directive (:1117-1132) | buys_only: no sells; sells_only: no buys | `mode` | Yes (scope) |
| 26 | CAPITAL PRESERVATION (:1137-1153) | Buys halted, or size × multiplier | `risk_management.capital_preservation.{enabled, triggers.drawdown_threshold_pct=10, risk_score_threshold=40, actions.halt_new_buys=True, reduce_position_size_multiplier=0.5}` | Yes, and enforced |
| 27 | HARD CONSTRAINTS (:1955-1960) | Cash cap, stop and target required, whole shares, use decision_price, **mandate_fit citation rule** | as above | "If the displayed facts cannot support your claim, do not buy it." |
| 28 | YOUR AUTHORITY (:1962-1974) | You may buy low scores, skip high scores, make 0 buys, trim | none | Trim guidance: "A winner has run hard ... (sell 25-50%)" |
| 29 | STOP BREACHES (:1976-1980) | The label is authoritative; a `stop_hit` sell the risk layer did not flag is kept with a warning (it used to be rejected on a keyword match) | none | Anti-error |
| 30 | REENTRY GUARD GUIDANCE (:1916-1924) | "treat it as guilty until proven innocent"; no re-buy within 7 days without improvement | memory on | **Yes, against re-buys** |
| 31 | JSON format and DECISION NOTES (:1984-2022) | Output schema; notes ≤300-400 words | none | No |

---

## C. Everything that can drop, resize or block a proposal

### C1. At analyze time: `_validate_allocation` (ai_allocator.py:2151-2431) and `_validate_ai_sells` (:2064-2148)

1. **Mode side-drop:** buys_only drops sells; sells_only drops buys (:2184-2195). Set by `mode`.
2. **Sells** (validated first):
   - not held → dropped
   - non-numeric shares or price, or shares < 1 → dropped
   - **phantom stop-breach guard:** every sell carries a required `exit_reason` from a fixed list (`scripts/exit_reasons.py`). Only `stop_hit` is checked: if the risk layer did not flag the ticker and now > stop (or the data is missing), the sell is kept and carries a warning the operator reads in Trade Review (changed 2026-12-21; it used to be dropped on a keyword match of the reasoning); it is left out of accept-all and `mcr approve --yes` and must be decided on its own (`_validate_ai_sells` in `ai_allocator.py`). A missing or unknown reason is kept unchecked and shown as "Reason not given"
   - price pinned to the held price on >5% drift
   - shares capped to the holding
3. **Buy budget** = cash + *validated* sell proceeds − `min_cash_pct` reserve (:2226-2232).
4. **Capital preservation:** `halt_new_buys` drops all buys; otherwise the share count is multiplied (:2235-2238, :2322-2327).
5. **Off-universe:** a ticker that is neither on the shown board (post-gate, post-refresh `scored_candidates`) nor held is dropped (:2253-2255).
   - Note: the universe is the full `scored_candidates`, **not the top 50 shown**. A name ranked 51+ that the PM never saw would pass this check (unlikely in practice).
6. **Mandate evidence** (`require_mandate_evidence=True`, :2264-2314; mandate_evidence.py:344):
   - **rejects** when:
     - the `dna_quote` is missing, or is not a normalized substring of the DNA
     - citations are missing
     - a cited field is absent from that candidate's (or holding's) typed facts
     - the value, kind or semantic mismatches
     - the evidence is STALE, from the future, or its age mismatches
   - also rejects when no citation is individually VERIFIED (CURRENT_PROVENANCED_CITATION_MISSING). In practice the PM must cite at least one current fact, for example a derived score or fresh fundamentals; the sector fact is always UNKNOWN, so it cannot carry a buy alone.
   - `requirements=()` is always passed, so the best possible result is CITED_NOT_PROVEN.
7. Invalid shares; shares < 1; missing stop or target; non-numeric values; price ≤ 0 → dropped.
8. stop ≥ price or target ≤ price → dropped.
9. **Price pin:** if the PM's price drifts >5% from the board or held price, the trade is re-anchored, stop and target rescaled by percentage, and shares resized to keep the dollar amount (:2365-2378).
10. **`max_position_pct`** caps the resulting position. No headroom → dropped (:2384-2401).
11. **Budget:** shares cut to the remaining budget, or dropped (:2404-2411).
12. **Canonical constraint engine** (`apply_constraints`, ai_allocator.py:629-651; policy at portfolio_config.py:463; engine portfolio_constraints.py:428-686). Each trade is accepted, resized or rejected for:
    - INSUFFICIENT_CASH
    - MAX_POSITIONS (`max_positions` when enforcement is `hard`; counts new names only)
    - OVER_CAP_NEW_NAME_NO_COUNT_REDUCTION (`require_count_reduction_for_new_names_when_over_max_positions`)
    - MAX_POSITION_PCT
    - MAX_LOSS_AT_STOP_PCT (`max_loss_at_stop_pct`, always hard)
    - MAX_INVESTED_PCT (always hard)
    - MIN_CASH_PCT (always hard)
    - MAX_SECTOR_PCT and MAX_TOP3_PCT (only when `constraint_enforcement.sector_limit_pct` / `top3_limit_pct` is `hard`; values from `enhanced_trading.layer3`; all local desks have them `disabled`)
    - INVALID_STOP
    - OPERATIVE_STOP_BREACHED on adding to a held name whose operative stop ≥ price
    - STOP_NOT_LOOSENED (the stop is raised to the existing operative stop)
    - SELL_CAPPED_TO_HOLDING

    Unknown sector does not block (evidence mode OBSERVE).
13. A whole-plan failure (any exception before validation commits) sends the plan to **mechanical fallback**: all buys drop and only Layer-1 sells remain.

### C2. Operator (Trade Review)
- Each row must be accepted, or rejected with a reason code (THESIS_WEAK, SIZE, DATA_DOUBT, TIMING, OTHER) and an optional note. Code: state.ts:22, :95-118; analysis_service.py:788.
- Arming requires all rows decided, an open execution window and a fresh `/execute/preview` (ReviewView.tsx:422).

### C3. At execute time: `execute_approved_actions` (unified_analysis.py:2885-3126)
1. **Decision-record gate:** no saved trace means blocked (:1524-1542).
2. **Market gate:** off-session needs `allow_closed` (the UI sends it off-session) or `execution.allow_closed_market` (:1545-1603). It runs only when there are actions.
3. **Fill quotes:**
   - regular session: Public.com and Yahoo cross-checked; a lone Public.com quote is refused (:1717-1782)
   - off-session: observed 1-minute prints only (:1664-1714)
   - no trusted price → the trade is retained for retry
4. **Prior-close band:** an out-of-band move is treated as bad data and dropped (`fill_move_out_of_band`). Crash-day protective sells are allowed only with two confirming sources (`protective_sells_on_crash_days`, off by default) (:1826-1858).
5. **Open-gap guard (sells only):** `execution.open_gap_guard.{enabled=True, window_minutes=15, gap_pct=3}` defers the sell (:1867-1883, :1314).
6. **Decision-drift guard:** `guard_decision_drift` (default True, always on off-session) and `decision_drift_pct` (default 0.02). A larger drift is a terminal drop, but `protective_sells_skip_drift_guard` (off by default) exempts protective sells (:1887-1918). Otherwise buys are re-priced, keeping dollars and stop/target percentages (:1921-1937).
7. **Unconfirmed price:** dropped or retained; a blocked-sell alert is raised (:2016-2074).
8. **Retry guard:** never replay a proposal already filled for this trace (:2100-2145).
9. **Constraint engine re-run** under the lock with fresh book and prices. It may shrink or reject, never enlarge (:2148-2211).
10. **Size floor:** a buy under max(5 shares, $250) is dropped (:2321-2332). Running cash also caps buys.
11. **Phantom-sell guard:** a sell of an unheld name is dropped (`_drop_phantom_sells`).

---

## D. Operator vetoes: recording and feedback

- **What the UI sends.** `crApi.execute` (dashboard/src/control-room/lib/api.ts:179-194) POSTs `/api/{pid}/execute` with `{selected_proposal_ids: approvedIds, rejected: [{proposal_id, reason_code, note?}], allow_closed}`.
  - `expected_trace_id` is not sent from this call.
  - Decisions are also autosaved, debounced, to `POST /analyze/decisions`, a sidecar `.decisions[.buys|.sells].json` tied to the slot's trace_id (useTradeReview.ts:87-140; analysis_service.py:817-910).
- **Recording.** `execute_slot` (analysis_service.py:650-679) turns **every unselected proposal** into a `user_rejected_proposals` record.
  - It does this whether or not a reason was given: with `selected_proposal_ids=[]` and no `rejected` list, every proposal becomes a veto with no reason.
  - The reason and note are attached when supplied.
  - `_user_rejection_drops` (unified_analysis.py:1619-1649) writes them into the trace `execute_step.drops` with `dropped_at="user_unchecked"`, plus ticker, action, shares, price, reason_code and note.
  - This happens even when nothing executes: the early return at :2940 only applies when there are no actions **and** no rejections.
- **Feedback.** `veto_feedback.recent_vetoes` (veto_feedback.py:53-113):
  - scans `data/portfolios/<id>/decisions/*.json` for `execute_step.drops` with that sentinel
  - window: `DEFAULT_LOOKBACK_DAYS=30` (a constant, not config), limited further by the Clear Memory cutoff
  - aggregates per (ticker, action): count, last date, latest size, latest reason and note
  - renders the block only when `memory_enabled` is on (ai_allocator.py:1657)
  - **sidecar decisions alone are never read**; only committed executes count
- **Discarding a whole batch without recording vetoes.** There is **no supported discard**.
  - No API route deletes or dismisses a slot (api/routes/analysis.py has only analyze, progress, pending, decisions, execute/preview, execute), and the dashboard has no "discard batch" or "reject all" control.
  - The only veto-free path is **running Analyze again** (after the 60 s cooldown, or with `force`). `_record_superseded_slot` marks the old cycle `superseded` in its trace and closes the evaluation cycle as SUPERSEDED. `_clear_stale_decisions` drops the old sidecar. No `user_unchecked` drops are written. The cost is a fresh PM call.
  - Rejecting every row in Trade Review and committing **does** record vetoes, and the UI only allows it while the execution window is open.
  - Deleting `.last_analysis.json` by hand is unsupported and would leave the cycle open (unsure of the full side effects).

---

## E. The strategy DNA

- **How the DNA enters.** It is read at unified_analysis.py:440 (`strategy_dna`, else `strategy.strategy_dna`) and placed verbatim as "YOUR MANDATE — STRATEGY DNA" at the top of the prompt (ai_allocator.py:1936-1937). It is also hashed (`dna_fingerprint`) to filter observations by DNA, and its change date drives the STRATEGY CHANGED block.
- **Mechanical checks against the DNA.**
  - **Mandate evidence:** the buy's `dna_quote` must appear verbatim in the DNA, and its citations must exactly match the displayed typed facts (mandate_evidence.py:366-371, :463-525).
  - **This checks citation authenticity, not fit.** `requirements=()` is always passed (ai_allocator.py:2279-2287: "No desk currently supplies a trusted mechanical requirement"), so nothing tests whether a cited value satisfies the quoted mandate. A buy can quote any DNA phrase and cite any current fact.
  - The other "DNA-aware" mechanism is `candidate_gates`. Its numeric floors come from config, not from the DNA text, and the PM is told the dropped names were "unfit for this desk's DNA".
  - Everything else, including whether a candidate fits the mandate, is the PM's judgement.
- **Hard-coded per-desk exceptions.**
  - max: no factor-efficacy block.
  - asymmetric-catalyst-hunters: the "must not have an empty portfolio" directive, and neutral factor-weight wording.

## F. Local config snapshot (Mac copy, may be stale)

| Desk (registry status) | `candidate_gates` | `full_watchlist_prompt` | Memory | Other |
|---|---|---|---|---|
| max (active) | `{composite_min:60, min_survivors:10}` | off | on | `ai_model` gpt-6.1-sol |
| max2 (active) | none | off | on | `exit_review.minimum_sessions` 2 |
| asymmetric-catalyst-hunters (active) | none | off | default on | `allow_closed_market` |
| reality-override (paused) | not noted | true | off | |
| pure-score-chaser (paused) | not noted | not noted | off | |

- No desk sets `regime.enabled:false`, `guard_decision_drift`, or sector/top-3 to hard.
