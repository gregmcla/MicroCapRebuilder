# MAX Alpha Regression Investigation

**Study window:** 2026-03-10 through 2026-08-24

**Primary desk:** MAX

**Controls:** MAX2, Asymmetric Catalyst, Unloved MicroCap

**Paid allocator requests:** 17 across two shadow tests (factor: 9 attempts/8 gradeable; journal: 8 attempts/8 gradeable)

**Replay cost:** factor test $4.0127 recorded and no more than $5.0130 conservatively; journal test $3.4031 recorded under its separate $6.20 cap

## Verdict

MAX has two relevant breaks, not one:

1. The original March alpha regime ended around **2026-03-28**. A single-change-point fit to recorded daily active returns selects March 28, before the 4.6/4.7 experiment, adaptive memory, or the persistent journal existed.
2. MAX recovered strongly from May 19 through June 29, then the **current persistent regression began June 30/July 1**. Equity peaked at **$6,431,940.62 on June 30** and fell about **12.0% to $5.66 million** by August 24 while SPY gained about 2.2%.

For the period with complete decision traces, the main failure entered **during AI selection**. The board and the 50-name menu still contained better short-horizon opportunities; MAX's chosen buys were worse than the menu it was shown. Validation and execution did not create that selection gap.

The most likely current mechanism is a feedback loop in the allocator context: learned weights, trade-history observations, factor-efficacy text, and the journal repeatedly turn recent outcomes into policy. In particular, the current factor-efficacy artifact was generated on July 23 from **5- and 10-session** returns, while MAX's mandate is two sessions. The prompt tells the model these measurements describe “the tape” but does not disclose those horizons. The journal then promotes the result to rules such as momentum being “settled law” and intentionally buys calm, low-momentum names. The persistent journal did **not** start the decline—poor selection is visible before July 6—but it and the later evidence blocks helped preserve and redirect it.

The completed shadow ablations confirm two **current amplifiers**. Removing only factor efficacy improved two-session selection lift on both frozen dates and by +1.19 pp pooled. Starting from that factor-free prompt, removing the complete journal-derived block improved both dates and by +1.06 pp pooled. These tests confirm present mechanisms under current Opus 5 behavior; they do not establish the origin of the March break or prove that journals broadly are harmful.

Exit churn amplified the damage. Constraints, candidate gates, fill slippage, and the watchlist are not supported as the primary cause in the observable period. The model version remains unresolved because the comparison was sequential and the existing dashboard cohort logic mixes 4.8 and Opus 5 trades into the 4.7 bucket.

## Ranked explanations

| Rank | Explanation | Classification | Evidence | Counterevidence / limit |
|---:|---|---|---|---|
| 1 | The allocator chose worse names than the menu it received | `primary` | Across 50 traces, proposed buys lagged the same-trace menu by 1.01 pp at 2 sessions and 1.48 pp at 5 sessions versus SPY. Under the long typed Opus 5 prompts, the gaps were 1.32 pp, 1.58 pp, and 3.55 pp at 2/5/10 sessions. Evidence: `data/portfolios/max/decisions/*.json`, `data/market_store/bars/year=2026/part-0.parquet`. | Exact pre-June menus are unavailable, so this localizes the observable June 22+ failure, not the original March break. |
| 2 | Adaptive context drifted away from MAX's two-day objective | `contributing`; factor-efficacy and complete journal-derived blocks confirmed as current amplifiers | Default scoring weight on momentum fell from 49.55% on April 26 to 15.73% on May 27; value reached 23.42% by July 9. Factor-complete buys changed from average momentum 92.6 before June 30 to momentum 57.1/value 90.8 after July 24; 24 of 32 measurable later buys were value-dominant. The factor report is a July 23 snapshot over 5/10 sessions, yet its formatted prompt omits horizons. Removing factor efficacy improved two-session lift on both replay dates and +1.19 pp pooled; then removing the complete journal-derived block improved both dates and +1.06 pp pooled. Evidence: commits `3d4c4e84`, `7ad79f33`, `bfa5997b`; `data/portfolios/max/factor_efficacy.json:3-10`; `scripts/factor_efficacy.py:62-65,408-447`; `scripts/ai_allocator.py:1520-1529,1759-1775`; `data/portfolios/max/journal.md:15-33`; Sections 7–8. | The May 19–June 29 recovery occurred after observation memory arrived, so memory alone is not a sufficient cause. The journal test covers two dates and removes one composite block, not individual journal sentences or other memory systems. One August repetition produced an identical basket with and without the journal, and July's five-session result worsened. Neither ablation attributes the original March break. |
| 3 | Exit churn and changing hold rules magnified weak entries | `contributing` | Closed lots entered June 30–July 24 had a 9.5% win rate, -3.38% average return, and 7-day average hold. For the same closed names, a 10-session next-open-to-close counterfactual averaged +1.51% raw return. July 25+ closed lots had an 11.8% win rate and -2.63% average return. July cash swung from 6.8% to 77.2%, then back to 22.9%. Evidence: `data/portfolios/max/transactions.csv`, `data/portfolios/max/daily_snapshots.csv`, `data/portfolios/max/journal_history.jsonl`. | Later Opus 5 selections were already weak at 2, 5, and 10 sessions, so holding longer would not have repaired all losses. |
| 4 | Momentum/style conditions turned against MAX | `contributing` | The July 23 factor report measured momentum IC -0.075 across 1,366 observations. MAX2 also underperformed after June 30, but only by 6.2 pp versus MAX's 14.1 pp. Evidence: `data/portfolios/max/factor_efficacy.json:10-21`, control snapshots. | Unloved gained 2.5% and beat its benchmark; Asymmetric's deficit was only 2.2 pp. This was not a fleet-wide collapse and does not explain why MAX's menu beat its picks. |
| 5 | Stale position context distorted late-July decisions | `contributing` | July 23–29 prompts warned of 11–13 stale positions while the main portfolio-state block showed as few as 2 priced positions and sector allocation covered only those priced names. Evidence: `data/portfolios/max/decisions/max_20260724_144014_1a55.json` and neighboring traces. | The equity regression began about three weeks earlier. This can amplify late-July churn but cannot be the initiating cause. |
| 6 | Watchlist construction or candidate gates removed the alpha | `not supported` for June 22+; `unknown` earlier | The presented menu beat the model's picks. In the ten ledgered gate cycles, gates changed mean alpha by only -0.04 pp, -0.06 pp, and -0.17 pp at 2/5/10 sessions. The menu then improved on the surviving board. Evidence: decision traces and `data/portfolios/max/evaluation/ledger.jsonl`. | Historical boards stopped being Git-tracked on April 11 (`0f3b53a4`); complete traces begin June 22. The original March break cannot be attributed upstream or downstream from the remaining data. |
| 7 | Hard constraints blocked winning buys | `not supported` | Of 120 traced buy proposals, 119 were accepted; one buy was rejected and one was resized by one share. Current sector, top-three, correlated-position, and position-count enforcement are disabled. Evidence: trace validation steps; `data/portfolios/max/config.json:296-317`. | Prompt language about diversification and concentration can still influence the model even when the mechanical constraint is disabled. That is an AI-selection issue, not validator rejection. |
| 8 | Execution price drift caused the loss | `not supported` | Among 45 traced buys with both decision and fill prices, mean slippage was +0.01%, median 0.00%, and only one exceeded 1% absolute slippage. Evidence: `data/portfolios/max/transactions.csv`. | Six later buys used bounded last-observed off-session quotes; they deserve operational scrutiny but are too few and too late to explain the regression. |
| 9 | Claude 4.7, 4.8, or Opus 5 caused the break | `unknown` | The 4.8 adoption on June 29 is close to the current drawdown, and the Opus 5/long-prompt cohort selected poorly. | The June 22–29 4.7 traces already show poor selection. A market-matched 4.6/4.7 sample has only five entry-day pairs and inconsistent 5/10-session results across SPY/IWM. Model and prompt changes are confounded. |

## 1. Breakpoint and performance

### Objective segmentation

I calculated daily MAX return from `total_equity`, benchmark return from the recorded `benchmark_value`, and active return as MAX minus benchmark. A mean-shift search required at least ten observations per segment and did not use deployment dates.

- Best single break: **2026-03-28**.
- A four-phase descriptive segmentation places cuts at **March 28, May 19, and June 30**.
- The 20-record rolling alpha recovered above zero on June 2, crossed below zero on July 7, and remained negative through August 24.
- The equity peak itself is June 30; the next record begins a drawdown that reached -11.1% by July 21 and about -12.0% by August 24.

| Phase | MAX | SPY | IWM | Read |
|---|---:|---:|---:|---|
| Mar 10–Mar 27 | +13.72% | -6.11% | -3.88% | Original exceptional alpha regime |
| Mar 28–May 18 | -2.81% | +16.88% | +15.17% | First and largest relative giveback |
| May 19–Jun 29 | +16.19% | +1.25% | +9.77% | Strong recovery; disproves a simple monotonic “memory killed it” story |
| Jun 30–Aug 24 | -11.96% | +2.24% | -0.83% | Current persistent regression |
| Full window | +13.26% | +13.34% | +18.10% | March alpha has been almost entirely surrendered versus SPY |

Portfolio evidence: `data/portfolios/max/daily_snapshots.csv`. SPY/IWM sensitivity uses Yahoo adjusted daily closes aligned to the first and last regular session in each interval.

### Lightweight controls, June 30–August 24

| Desk | Desk return | Recorded benchmark | Alpha | Peak-to-current drawdown |
|---|---:|---:|---:|---:|
| MAX | -11.96% | +2.13% | -14.09 pp | -11.96% |
| MAX2 | -4.08% | +2.13% | -6.20 pp | -4.74% |
| Asymmetric Catalyst | -3.11% | -0.88% | -2.23 pp | -3.37% |
| Unloved MicroCap | +2.52% | -0.88% | +3.40 pp | 0.00% |

This is partly a MAX/MAX2 style problem, but MAX's severity is desk-specific. Evidence: each desk's `daily_snapshots.csv` and `config.json`.

## 2. What changed

| Date | Change | Relevance |
|---|---|---|
| Mar 25–27 | More performance, factor, cash-age, reentry, and discovery context entered the allocator; discovery and exit logic changed (`d5f5d895`, `609c2957`, `2e8561d1`). | Immediately precedes the statistically strongest overall break. Exact prompt/board replay is unavailable. |
| Apr 1–3 | Score-first daily watchlist rebuild, post-mortem prompt history, and screener-based universe (`22fcd57c`, `90462f8d`, `f0056f02`). | Plausible original-regime candidates, but cannot be separated with surviving evidence. |
| Apr 8 | Macro context added (`2dcfd6bb`). | More non-candidate context before the model. |
| Apr 23–26 | 4.6/4.7 sequential experiment and MAX2 replica (`3d4c4e84`). | Occurs after the March break; cannot be its cause. |
| May 27 | Bayesian weights, clustered trade history, and observation memory (`7ad79f33`). | Begins explicit self-referential learning; portfolio still recovered afterward. |
| Jun 22–23 | Complete decision traces added (`bc338bed`). | First date the full selection funnel can be measured. |
| Jun 29–30 | Opus 4.8 adopted, reasoning enabled, learned weights updated (`9635c600`, `376e643a`, `d11baee8`). | Closest deployment cluster to the current equity peak; model, reasoning, and weights are confounded. |
| Jul 5–6 | Persistent PM journal added (`637cb3d8`). | Begins after the current regression starts; can amplify but not initiate it. |
| Jul 10 | DNA-aware gates added (`5cdb3fc6`). | Later removed/suspended as momentum inverted; observed gate effect is small. |
| Jul 23 | Factor efficacy entered the prompt and momentum gate was removed (`7a3c4803`, `374a8f83`, `c365b345`). | The 5/10-session measurement becomes advice to a two-session PM without the horizons being disclosed. |
| Jul 24 | Opus 5 adopted and MAX journal pruned (`3e571d2b`). | Current model and new context arrive together. |
| Jul 29 | Typed mandate evidence, canonical constraints, and lifecycle evaluation added (`50d59568`, `c58d0664`, `27baa853`). | Expanded prompt and observability; validator remains almost pass-through on buys. |

### Evidence coverage

| Artifact | Available from | What it can prove |
|---|---|---|
| `transactions.csv` with rationales/model tags | March 10 | Fills, factors when recorded, model tags when recorded, FIFO outcomes |
| `watchlist_events.jsonl` | Backfilled to June 1 | 500 backfilled additions and 107 sector-cap removals; not complete historical boards |
| `decisions/*.json` | June 22 | Exact prompt, scored candidates, menu, model output, validation |
| `journal_history.jsonl` | July 6 | Persistent-memory evolution |
| `evaluation/ledger.jsonl` | July 31 | Board/gate/menu/proposal/fill lifecycle, but not usable stored outcomes |

Pre-June historical boards and prompts are **unknown**. Git stopped tracking operational watchlist files on April 11 (`0f3b53a4`), so this report does not fabricate them.

## 3. Decision-funnel attribution

### June 22–August 24 traces

The 50 complete trace files contain:

- 16,954 scored/gate-surviving board members;
- 2,246 candidates actually presented in the menu;
- 120 proposed buys;
- 119 validator-accepted buys;
- 70 filled buys tied back to a trace.

Outcomes use the first regular session after each decision, adjusted open to the 2nd/5th/10th session close, minus the equivalent SPY return. Results are trace-balanced so repeated large boards do not dominate. The local asset store ends August 21, so later decisions are excluded when a horizon is immature or a ticker lacks bars.

| Cohort | 2-session alpha | 5-session alpha | 10-session alpha |
|---|---:|---:|---:|
| Board | +0.03% | -0.31% | -1.08% |
| Presented menu | +0.17% | -0.33% | -0.83% |
| AI proposed | -1.03% | -1.97% | -1.51% |
| Validator accepted | -1.03% | -1.97% | -1.50% |
| Filled subset | -0.55% | -1.02% | -0.05% |

On traces where both cohorts had mature data, AI selection minus menu was:

- **-1.01 pp at two sessions** across 32 traces;
- **-1.48 pp at five sessions** across 32 traces;
- **-0.96 pp at ten sessions** across 31 traces.

Only 34%, 31%, and 36% of paired traces had positive selection lift at 2/5/10 sessions. IWM adjustment gives the same direction: menu +0.42/+0.51/+0.36%, proposed buys -0.75/-1.05/-0.24%.

### Current long-prompt/Opus 5 regime

From July 31 onward, candidate menus averaged -0.09%, -0.06%, and +0.63% SPY alpha at 2/5/10 sessions. The proposed buys averaged -1.03%, -1.53%, and -2.46%. On matched traces, selection lift was **-1.32, -1.58, and -3.55 pp**.

That is the clearest answer to where the current degradation enters: **the model is converting a usable menu into a worse portfolio.**

### Gate and validator checks

For the ten lifecycle-ledger cycles, candidate gates reduced roughly 480–492 raw candidates to 436–484 survivors. Relative to the raw board, the gate-survivor set changed mean SPY alpha by only -0.04/-0.06/-0.17 pp at 2/5/10 sessions. The top-50 menu then improved on the survivor set. Gates were mildly harmful, not the main loss.

The validator accepted 119/120 buys, rejected one, and resized one order by one share. Mechanical caps did not strip the menu's better names after the model chose them.

### Evaluation-system limitation

All 24,465 stored `COUNTERFACTUAL_OUTCOME` events are `MISSING_BENCHMARK_BARS` because the ledger asks the local store for MAX's configured `^GSPC`, which is absent. The report therefore recomputed 2/5/10-session outcomes from the local asset bars with SPY and IWM sensitivity. This evaluation failure did not cause the trades, but it prevented the tracking layer from detecting the selection problem itself. Evidence: `data/portfolios/max/evaluation/ledger.jsonl`, `data/portfolios/max/config.json:11-12`.

## 4. Model comparison, recalculated

The existing model-comparison endpoint is not a clean 4.6/4.7 test. If a transaction tag is neither 4.6 nor 4.7, the fallback classifies every date on or after April 23 as “challenger” (`api/routes/system.py:485-499`). That puts 4.8 and Opus 5 trades in the 4.7 bucket. For MAX, the apparent 154-vs-153 split is effectively pre-switch versus everything afterward.

I recalculated fixed-horizon selection outcomes in equal calendar windows:

- 4.6 baseline: March 25–April 22, 90 buys on 16 dates, mixed BEAR/BULL/SIDEWAYS;
- 4.7 challenger: April 23–May 21, 46 buys on 8 dates, all BULL.

The equal windows favor 4.7 at 5 and 10 sessions, but their regimes are not comparable. A nearest-market-condition comparison using trailing SPY/IWM 5- and 20-session returns and BULL-only entries produced only five date pairs. Against SPY, 4.7 trailed 4.6 by 1.06/1.65/0.83 pp at 2/5/10 sessions; against IWM it trailed by 0.91/0.69 pp at 2/5 but led by 0.37 pp at 10. Five sequential pairs are not enough for a causal model verdict.

Conclusion: the model change remains `unknown`. The existing sequential cohort display should not be cited as proof that 4.7, 4.8, or Opus 5 caused the regression.

## 5. One minimal confirming test

Run one **shadow-only factor-efficacy ablation**. Change exactly one component: whether the `_efficacy_block` is included in the allocator prompt.

- Freeze the exact stored portfolio state and 50-name menus from July 31 and August 6.
- Variant A: exact stored prompt.
- Variant B: byte-identical prompt with only `FACTOR EFFICACY — MEASURED` removed. Keep the journal, model, candidate order, risk context, sizing, and all other text unchanged.
- Use current Opus 5 for both variants, two runs per date: **2 dates × 2 variants × 2 runs = 8 allocator calls**.
- Do not invoke a screener, execution, journal write-back, reflection, review, notifications, or any live data path.
- Token-count each exact prompt before calling. Worst-case budget is **8 × $0.66 = $5.28**, below the $9 hard cap.
- Grade proposed buys on the already-observed 2/5/10-session outcomes. Primary readout: paired two-session selection lift versus that date's frozen menu. Secondary readout: change in value/calm versus momentum exposure.

If removing only factor efficacy materially improves both dates' two-session selection lift, the horizon-mismatched evidence block is confirmed as a current causal amplifier. If it does not, the primary verdict remains AI selection, but the next suspect is the broader journal/history context rather than this block.

The original investigation used no paid calls because stored traces already localized the failure. The subsequently authorized confirming test and one explicitly authorized replacement request are recorded below. **Allocator requests used: 9/12. Recorded spend: $4.0127; total upper bound: $5.0130/$9.00.**

## 6. Integrity and limitations

- No scans, Analyze runs, approvals, executions, notifications, source-code edits, commits, or pushes were performed.
- The only intended repository write is this report.
- `config.json`, `transactions.csv`, `watchlist.jsonl`, `journal.md`, and `journal_history.jsonl` retained their initial SHA-256 hashes during the investigation.
- The already-running local API/dashboard refreshed `positions.csv` marks and the August 24 row of `daily_snapshots.csv` while this read-only investigation was running. Those two files were therefore not byte-identical to the opening hashes even though this investigation did not call a portfolio/API mutation path. This is an explicit acceptance-check exception, not silently ignored.
- Results are observational. Exact pre-June boards/prompts are missing; model versions were sequential; later outcomes are right-censored; the local asset store ends August 21.
- The factor-efficacy artifact itself is stale as of July 23 and its formal lifecycle ledger has zero graded counterfactual outcomes. Those are system-diagnosis limitations, not assumptions filled in by the report.

## 7. Factor-efficacy shadow test — August 24

**Pre-registered verdict after restoring the missing observation: `confirmed amplifier`.** Removing factor efficacy improved mean two-session selection lift on both dates, and the pooled improvement exceeded the required +1.0 percentage point threshold. This confirms the block as a current causal amplifier of poor MAX selection; it does not establish that the block caused the original March break or that it is the only remaining cause.

### Frozen inputs and budget gate

Variant A is the exact stored allocator prompt. Variant B removes only the 960-character block beginning `FACTOR EFFICACY — MEASURED` and ending immediately before `OPERATOR VETOES`. Both prompts retained the same 50-name menu, journal, mandate, positions, prices, risk context, sizing, and candidate order.

| Date | Variant | Characters | Anthropic input tokens | Prompt SHA-256 |
|---|---|---:|---:|---|
| July 31 | A | 86,492 | 40,479 | `decf224aa520c91da4e645121e7fe1c593e9cafcbcef8d3d49b291b1076c4374` |
| July 31 | B | 85,532 | 40,048 | `d90b312d36c57f86c8593473c4ac19509ac787482fa8dae546ae3db128c177b0` |
| August 6 | A | 121,758 | 55,594 | `698d48083aa516113fa1da102a45f18039377581cf29e5f23c516be1bed3da21` |
| August 6 | B | 120,798 | 55,163 | `12ef43992e09bdf86a630e7a9c030769d44d43251f66edb650f54d8687ffcdf8` |

The tokenizer gate put the initial eight-request theoretical maximum at **$8.3128**, below the hard $9 ceiling. The replacement reused the counted July B payload and had its own $1.00024 theoretical ceiling. Actual recorded usage across the eight recoverable responses cost **$4.0127**. Charging the lost response at its full ceiling puts the complete nine-request upper bound at **$5.01296**.

### Per-request results

Selection lift is the proposed basket's equal-weight SPY-adjusted return minus the same date's frozen 50-name menu return. Returns run from the first regular-session adjusted open after the decision through the indicated session close.

| Request | Variant | Proposed buys | 2-session lift | 5-session lift | 10-session lift | Cost |
|---|---|---|---:|---:|---:|---:|
| Jul-A1 | Control | AWK, OHI, HIG, RPRX | -0.98 pp | -1.36 pp | -3.19 pp | $0.4594 |
| Jul-B1 | No efficacy | ZTO, HIG, HLN, HESM, AWK | -0.93 pp | -1.01 pp | -4.13 pp | $0.5792 |
| Aug-B1 | No efficacy | AIZ, TEL, IEX, VCTR, JAZZ | -0.89 pp | +0.37 pp | -1.79 pp | $0.4962 |
| Aug-A1 | Control | AIZ, JAZZ, MFC | -2.54 pp | -5.04 pp | -5.31 pp | $0.4699 |
| Jul-B2 | No efficacy | Harness-lost response; excluded | — | — | — | ≤$1.0002 |
| Jul-B2R | No efficacy replacement | HIG, RPRX, CCEP, AWK | -1.27 pp | -1.02 pp | -2.03 pp | $0.5574 |
| Jul-A2 | Control | AWK, OHI, SBUX | -1.65 pp | -1.72 pp | -2.88 pp | $0.4356 |
| Aug-A2 | Control | JAZZ, INDV, AFL | -2.58 pp | -4.44 pp | -5.56 pp | $0.5034 |
| Aug-B2 | No efficacy | TEL, SNA, IEX, VCTR, AMGN, JAZZ | +0.11 pp | +1.35 pp | +0.04 pp | $0.5115 |

AIZ in Aug-A1 and AIZ/TEL/IEX/SNA in the August ablations were additions to held positions rather than members of the 50-name new-candidate menu. They are explicitly marked as out-of-menu in the evidence bundle and were still graded from local historical bars; no proposed ticker was dropped for missing price data.

### Aggregate readout

| Date and variant | Gradeable runs | 2-session lift | 5-session lift | 10-session lift | Momentum | Value timing | Calmness |
|---|---:|---:|---:|---:|---:|---:|---:|
| July A | 2 | -1.32 pp | -1.54 pp | -3.03 pp | 60.4 | 92.2 | 71.3 |
| July B | 2 | -1.10 pp | -1.02 pp | -3.08 pp | 62.7 | 90.0 | 70.9 |
| August A | 2 | -2.56 pp | -4.74 pp | -5.44 pp | 63.9 | 86.3 | 68.4 |
| August B | 2 | -0.39 pp | +0.86 pp | -0.88 pp | 78.6 | 76.9 | 62.4 |

Removing factor efficacy improved mean two-session selection lift by **+0.22 pp on July 31** and **+2.17 pp on August 6**. Across all eight intended runs, Variant B improved the pooled two-session result by **+1.19 pp**, satisfying the pre-registered confirmation rule. The complete August comparison also moved selections toward higher momentum (+14.7 points) and away from value timing (-9.4) and calmness (-6.0), matching the suspected mechanism. Current factor scores were unavailable for held-position additions, so factor averages cover the selected names present in the frozen candidate menu; outcome grading covers every proposed name.

The horizon-mismatched factor-efficacy block is therefore a **confirmed current amplifier**. Its magnitude is date-dependent: July improved only modestly and both July variants still lagged the menu, while August improved materially at every measured horizon. Removing this block alone is not evidence that the rest of MAX's adaptive context, journal, model behavior, or exits are healthy.

### Harness incident and integrity

The fifth response reached `end_turn`, but the isolated runner initially parsed the entire response with `json.loads` and rejected trailing text as `Extra data`. MCR's production parser deliberately uses `JSONDecoder.raw_decode` to accept the first complete allocation object. The raw response was not persisted before the harness error, so that original request remains ungradeable and excluded. After explicit authorization, one replacement request (`Jul-B2R`) restored the intended observation using MCR's exact parser and raw-first persistence. This affected only experiment evidence; no MCR application path ran.

- Exactly nine allocator requests were attempted: the original eight plus one explicitly labeled replacement. Eight are gradeable; the lost response was not silently counted.
- No screener, Analyze, validation, execution, journal finalization, reflection, AI review, notification, API, or dashboard action was invoked.
- MAX's config, positions, transactions, watchlist, journal, journal history, and daily snapshots were byte-identical before and after all calls.
- Git status remained unchanged apart from this report's contents; no source, schema, commit, or push changed.
- Full frozen prompts, raw recoverable responses, usage, response hashes, grading cells, and integrity hashes are in `/tmp/mcr-max-factor-ablation.Ry64G6/evidence.json` (SHA-256 `9b9736c71c82582ad30235d829945c87ecdafe1dafd34a454ba665c24dce9f81`).

## 8. Journal-context shadow test — August 24

**Pre-registered verdict: `confirmed journal amplifier`.** Starting from current MAX behavior with factor efficacy already removed, removing the complete journal-derived prompt block improved mean two-session selection lift on both frozen dates: **+0.70 pp on July 31**, **+1.42 pp on August 6**, and **+1.06 pp pooled**. The pooled result narrowly exceeds the required +1.0 pp threshold.

In plain language, the journal block pushed current Opus 5 toward worse two-day baskets in this controlled sample. Without it, the July selections moved sharply toward momentum and away from the journal's repeated calm/value policy; August moved in the same direction more modestly. This is evidence that the complete block is preserving a current selection bias. It does **not** show that the journal initiated the June 30 regression, that every journal entry is harmful, or which subsection of the combined journal/ledger/accountability block caused the effect.

### Frozen prompts and budget gate

Variant A is the exact stored prompt with only the now-disabled factor-efficacy block removed. Variant B is byte-identical except for removal of the newline before `PORTFOLIO JOURNAL` through the line before `PORTFOLIO STATE`. Reinsert assertions recreated A byte-for-byte on both dates. Positions, cash, recent trades, clustered history, learned weights, vetoes, candidates, macro context, response instructions, and candidate order remained unchanged.

| Date | Variant | Characters | Anthropic input tokens | Per-call maximum | Prompt SHA-256 |
|---|---|---:|---:|---:|---|
| July 31 | A — journal | 85,532 | 40,048 | $0.700240 | `d90b312d36c57f86c8593473c4ac19509ac787482fa8dae546ae3db128c177b0` |
| July 31 | B — no journal | 78,370 | 37,154 | $0.685770 | `50d407ac7dd771c9c89a93615af94873fda5829cea12853de85fe7af1926d183` |
| August 6 | A — journal | 120,798 | 55,163 | $0.775815 | `12ef43992e09bdf86a630e7a9c030769d44d43251f66edb650f54d8687ffcdf8` |
| August 6 | B — no journal | 112,528 | 51,587 | $0.757935 | `76b8210d95fcc99cd441246db5537c415cd78e38ed19a275906899548c10c7a7` |

The exact eight-call theoretical maximum was **$5.839520**, below the $6.20 hard cap. All calls used `claude-opus-5`, adaptive thinking, high effort, a 20,000-token output ceiling, no prompt caching, and automatic retries disabled. All eight returned `end_turn` and parsed on the first attempt. Actual recorded cost was **$3.403070**; no replacement was needed.

### Per-request results

Selection lift is the proposed basket's equal-weight SPY-adjusted return minus the same date's frozen 50-name menu return. Returns run from the first regular-session adjusted open after the decision through the indicated session close.

| Request | Proposed buys | 2-session lift | 5-session lift | 10-session lift | Input / output tokens | Cost |
|---|---|---:|---:|---:|---:|---:|
| Jul-A1 | SBUX, AWK, OHI, CCEP, HLN | -2.12 pp | -1.42 pp | -3.23 pp | 40,048 / 9,666 | $0.441890 |
| Jul-B1 | DINO, CVE, BLK, PAYX | -0.60 pp | -4.05 pp (3/4) | +3.78 pp (3/4) | 37,154 / 6,794 | $0.355620 |
| Aug-B1 | VCTR, WT, AMGN | +2.23 pp | +4.65 pp | +5.46 pp | 51,587 / 5,367 | $0.392110 |
| Aug-A1 | AIZ, VCTR, JAZZ | -0.61 pp | +1.26 pp (2/3) | +0.22 pp (2/3) | 55,163 / 7,017 | $0.451240 |
| Jul-B2 | DINO, CVE, PAYX, SF, BIP | -1.77 pp | -5.67 pp (4/5) | +0.24 pp (4/5) | 37,154 / 9,229 | $0.416495 |
| Jul-A2 | AFL, RPRX, HESM, CCEP | -1.66 pp | -2.70 pp (3/4) | -3.69 pp (3/4) | 40,048 / 12,458 | $0.511690 |
| Aug-A2 | VCTR, AMGN, JAZZ | +1.50 pp | +5.57 pp (2/3) | +6.32 pp (2/3) | 55,163 / 5,817 | $0.421240 |
| Aug-B2 | VCTR, AMGN, JAZZ | +1.50 pp | +5.57 pp (2/3) | +6.32 pp (2/3) | 51,587 / 6,194 | $0.412785 |

Every proposed ticker had a two-session outcome, so the primary result contains all eight complete baskets. PAYX and HESM lacked 5/10-session exit bars on July 31, and JAZZ lacked them on August 6; the table shows the exact gradeable count instead of silently discarding them. AIZ was an existing held-position addition outside the frozen 50-name new-candidate menu and was graded at all three horizons. There were no zero-buy outcomes.

Raw-response integrity:

| Request | Response SHA-256 |
|---|---|
| Jul-A1 | `c17b52982f0a29751799c91c39148c114a15c35d40b8aaf608607075500a9e5e` |
| Jul-B1 | `b54406d7bba2693cb9147d01d3fb0a8843ba6269e256ec57946e42e440d9db7e` |
| Aug-B1 | `8e51c076f1bea355d26cd58052d343113159834134328a1e8760d311900b9e6c` |
| Aug-A1 | `4227aa22448b38a23d21fb39bdde535d50576046ed7e1353d53c673fec67ba75` |
| Jul-B2 | `6183d8830cdf2310df1cef829b81008bc26657d41f390c3a8b5a7f47ba4994a9` |
| Jul-A2 | `16db1cc81368032bea9ec6bdf4917219f505abb95fab502bbaa93aa7ca90a6ac` |
| Aug-A2 | `dc0cca6efbfe5f4dc19bbf8beee52ba7b062527b75e70f05bf06846a44e62de9` |
| Aug-B2 | `12ca3895bad435de6aad99dfacdd9bc9833cd7f7fb407f0f9d263f6aa31e951b` |

### Aggregate readout

| Date and variant | Runs | 2-session lift | 5-session lift | 10-session lift | Momentum | Value timing | Calmness | Repeat overlap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| July A — journal | 2 | -1.89 pp | -2.06 pp | -3.46 pp | 63.7 | 88.7 | 71.0 | 12.5% |
| July B — no journal | 2 | -1.18 pp | -4.86 pp | +2.01 pp | 85.4 | 76.9 | 57.8 | 50.0% |
| August A — journal | 2 | +0.45 pp | +3.41 pp | +3.27 pp | 78.6 | 76.9 | 62.4 | 50.0% |
| August B — no journal | 2 | +1.86 pp | +5.11 pp | +5.89 pp | 82.1 | 71.7 | 59.6 | 50.0% |

Variant B minus A was **+1.06 pp at two sessions**, **-0.55 pp at five sessions**, and **+4.04 pp at ten sessions** pooled. The five-session result is mixed and partly incomplete, so the confirmation is specifically about the pre-registered two-session objective. On July 31 the two variants had no ticker overlap in either repetition; on August 6 the first pair had 20% overlap and the second pair was identical. Thus the +1.42 pp August improvement came entirely from the first repetition, while the second showed no journal effect.

### Integrity and limits

- Exactly eight allocator requests were attempted and all eight are gradeable at the primary horizon. No retry or replacement occurred.
- No MCR application, screener, Analyze, validation, execution, journal finalization, reflection, AI review, notification, API, or dashboard path ran.
- MAX's config, positions, transactions, watchlist, journal, journal history, daily snapshots, and both decision traces were byte-identical before and after prompt construction, calls, and grading.
- The test removes the **complete composite journal-derived block**. It cannot separate narrative journal prose from the embedded ledger/execution header or journal-accountability excerpt, and it does not test broader memory, model versions, exits, or the original June 30 break.
- Two dates and two stochastic repetitions per variant are enough to execute the pre-registered directional check, not to estimate a stable long-run effect size. The result should support a narrower shadow-only component test before any further live change.
- Full prompts, raw responses, usage, costs, grading cells, hashes, and protected-file checks are stored outside the repository in `/Users/gregmclaughlin/MCR_Evidence/max-journal-ablation-20260824/evidence.json` (SHA-256 `041c09c793101a12a648ff1ad08eab1a26227efc8d3373089e13e33badabdad4`).
