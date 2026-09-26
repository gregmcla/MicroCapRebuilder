# MCR scoring: shared measurements, mandate-specific selection

Research and source audit, 2026-09-26. This is a design recommendation, not an
approved factor rollout or evidence that a proposed strategy will outperform.

## Recommendation

Keep a common, versioned library of market and company measurements. Give each
desk an explicit candidate-selection profile tied to its mandate, holding
period, and required evidence. Retain the existing six-factor composite as a
named baseline for comparison. A single default ranking should not determine
the opportunity set for every strategy.

Do not ask the creation model to invent arbitrary factor percentages from prose.
Have it propose a supported profile, explain the fit, identify unavailable
measurements, and flag contradictory instructions for operator review. New
profiles should undergo chronological out-of-sample and prospective shadow
evaluation before adoption. Learning remains off where the operator disabled it.

## What the current code actually does

- All 14 saved desk configurations use the same six factor names. Nine still
  have the exact 25/15/15/10/15/20 default weights. MAX, MAX2, MAX Fork,
  Asymmetric Catalyst, and Unloved Microcap Cash Cows have different weights.
  This count includes paused and retired configurations.
- Universe presets in `scripts/portfolio_registry.py` supply scoring defaults.
  The normal interview path in `scripts/portfolio_factory.py` sets the mandate,
  universe and risk settings but does not derive a scoring profile from DNA.
  Forks can inherit parent weights; the lower-level creation API also supports
  explicit scoring weights. The capability exists without a consistent policy.
- `scripts/stock_scorer.py` reads `default_weights`; the saved bull/sideways/bear
  weight tables are ignored. The numbers are heuristic scores, not calibrated
  expected returns or probabilities of winning.
- In score-all discovery, `scripts/stock_discovery.py` applies eligibility and
  fundamental pre-screens, calculates the composite, and requires the discovery
  floor (default 30). `scripts/watchlist_manager.py` uses composite plus 0.3
  times the prior recorded day's score change to build a bounded board, then
  applies sector balancing where enabled.
- `scripts/unified_analysis.py` re-scores the watchlist, applies any desk
  candidate gates, and passes candidates to the allocator. The normal allocator
  prompt contains the top 50 unless `full_watchlist_prompt` is enabled. That
  setting is absent on the four currently active desks inspected.
- The PM can choose a lower-ranked presented candidate for mandate fit. It cannot
  reliably repair exclusions earlier in this sequence. Expanding discovery to
  all supported listings therefore does not make the PM's candidate menu broad
  or mandate-complete by itself.
- MAX2 already differs: specialized discovery instead of score-all, 35% volume,
  30% price momentum, and declared 1/2-session factor-efficacy horizons. It still
  uses the shared scorer in the subsequent AI analysis path.

These are code/config observations, not a causal explanation of portfolio P&L.

## Where the current design conflicts with mandates

| Desk or mandate | Evidence its selection process should prioritize | Current limitation |
| --- | --- | --- |
| MAX / MAX2, next two sessions | Recent event surprise, short-horizon response, participation, spread/liquidity and gap risk | Generic 5/20/60-session trend plus quarterly company metrics cannot establish a two-session edge; MAX efficacy still defaults to 5/10 sessions |
| Asymmetric Catalyst | Verified catalyst date, surprise/inflection, breakout, float/participation, funding runway | Its current low-volatility and entry-timing weights total 45.3%, potentially demoting the violent breakouts the DNA requests; the six-factor score contains no catalyst clock |
| Unloved Microcap Cash Cows | Cash-flow yield and persistence, insider purchases, dilution, coverage/neglect, balance-sheet capacity | The six-factor score contains no direct free-cash-flow yield or insider-buying measure |
| Reinvestment Engines (paused) | Incremental returns on capital, reinvestment runway, cash conversion, valuation against long-term economics | Its default score is 70% price/volume-derived despite a multi-year business mandate |
| Quiet Strength (paused) | Strength plus verified low attention and changes in attention | Social data may enrich the board, but it is not a component of the six-factor score that selects the board |
| Top Score Candidates | One explicit, reproducible definition of score and ranking | “Own the highest score” defines behavior without defining the horizon or economic outcome the score should predict |

These are hypotheses about fit. They do not establish replacement weights.
The natural-language Asymmetric mandate also retains an under-$300M statement
while the operator later explicitly selected a $50M–$500B config range. The
structured, later operator setting should remain authoritative; a future profile
review should surface that conflict rather than silently restore the old limit.

### Eligibility is part of the strategy

The generic discovery path rejects known negative gross margins and revenue
declines worse than 15%. Those choices may fit a healthy-business screen but can
exclude turnaround or event-driven opportunities before the PM sees them.
Security-type, price-integrity, tradability and metadata requirements should be
explicitly distinguished from investment preferences. A speculative desk still
needs honest data; it need not adopt the same profitability preferences as a
compounder.

The new desk's deterministic fundamentals resolution prevents completely absent
fundamentals from producing a wholly neutral fundamental score. It does not mean
every component is measured: individual missing factors can still return 50.
Coverage should be a separate, visible attribute, with profile-specific handling
of genuinely required evidence. Missing evidence must not masquerade as average
business quality or be invented by the PM.

### Factor labels hide economic choices

`value_timing` measures proximity to a 20-day average and an RSI preference. It
does not measure fundamental value. Low realized volatility is positively scored
for every desk. Gross-margin and debt thresholds are absolute across businesses,
so sector/accounting differences can influence rankings. Momentum, RSI and
moving-average distance also reuse price information: six labels do not imply
six independent signals.

Peer-aware measurement could help compare businesses without imposing sector
allocation caps. It should itself be validated and made explicit; comparing
within a sector and limiting the portfolio's sector exposure are separate choices.

## What external evidence supports—and does not establish

1. **Shared factor research is useful.** Asness, Moskowitz and Pedersen find
   value and momentum effects across eight markets/asset classes and negative
   correlation between the two styles. This supports testing complementary
   signals. It does not validate MCR's RSI-based “value” label or its weights.
   [Value and Momentum Everywhere](https://www.aqr.com/Insights/Research/Journal-Article/Value-and-Momentum-Everywhere).
2. **Definitions and horizons matter.** MSCI's April 2025 momentum methodology
   combines six- and twelve-month returns, excludes the most recent month,
   adjusts for volatility, and uses turnover buffers. MCR's short-window formula
   is a different signal; the momentum literature is not automatic validation
   of a two-day trading rule.
   [MSCI Momentum Indexes Methodology](https://www.msci.com/documents/10199/698e8a1a-541f-84e0-ea6c-d6fb22146e1f).
3. **Comparability can be designed.** MSCI's sector-neutral quality index measures
   quality relative to sector peers using ROE, leverage and earnings variability.
   Its construction is an example of explicit measurement design, not a reason
   to impose its allocation rules on MCR.
   [MSCI World Sector Neutral Quality Index](https://www.msci.com/indexes/index/705169/msci-world-sector-neutral-quality-index).
4. **Customization raises overfitting risk.** Harvey and Liu explain how trying
   many strategies inflates apparent results and requires adjustment for multiple
   tests. Hand-tuning fourteen desks on recent outcomes can manufacture evidence.
   [Evaluating Trading Strategies](https://people.duke.edu/~charvey/Research/Published_Papers/P116_Evaluating_trading_strategies.pdf).
5. **Trading costs depend on the style.** Frazzini, Israel and Moskowitz find
   materially different cost/capacity tradeoffs across strategies, including
   difficulties for short-term reversal. MCR's simulation should evaluate
   turnover, spread and plausible slippage alongside gross returns; their
   institutional estimates are not direct cost estimates for MCR's small stocks.
   [Trading Costs of Asset Pricing Anomalies](https://www.aqr.com/Insights/Research/Working-Paper/Trading-Costs-of-Asset-Pricing-Anomalies).

## Refreshed MCR evidence

Recomputed on September 26 with the existing `compute_efficacy` implementation,
redirecting report reads/writes to a fresh research directory. Production score
history/configs were inputs; the production efficacy files consumed by candidate
gates were not changed. The pricing helper used bounded batches and fetched
missing bar-cache entries. Raw results and limitations are preserved in
[scoring-efficacy.json](2026-09-26-scoring-efficacy.json).

| Desk | Horizons, sessions | Paired observations (largest horizon sample) | Finding |
| --- | --- | ---: | --- |
| Top Score Candidates | 5, 10 | 0 | Scores begin today; no forward outcomes yet |
| MAX | 5, 10 | 4,757 | Earnings IC +0.0804, low-volatility +0.0848; momentum -0.0297 |
| MAX, additional mandate-matched check | 1, 2 | 5,874 | Momentum IC -0.0423 and volume -0.0545, both classified INVERTED by the existing diagnostic |
| MAX2 | 1, 2 | 0 | No recent score-history rows available to this evaluator |
| Asymmetric Catalyst | 5, 10 | 3,020 | Earnings +0.0956, low-volatility +0.1010; entry timing -0.0175 |
| Unloved Microcap Cash Cows | 5, 10 | 2,288 | Quality +0.1814 and earnings +0.2135 |

IC values above are the implementation's mean of its two pooled Pearson
correlations with forward SPY-relative returns. They are descriptive, not
significance tests. The older desks had only 19 score dates in the 45-calendar-day
lookback; repeated ticker observations and overlapping returns are not thousands
of independent trials. Price coverage was 598/600 for MAX at 5/10 sessions,
600/600 for its later 1/2-session check, 593/600 for Asymmetric, and 344/347 for
Unloved. These coverage values also constrain comparisons.

This challenges two tempting shortcuts. First, a score labeled momentum does not
automatically predict the next two days. Second, the measured low-volatility
relationship means removing defensive inputs simply because they sound unlike
an aggressive mandate could discard information. The right response is an
explicit horizon/objective and a controlled comparison, not chasing the latest
IC or fitting weights to this window.

MAX2's specialized discovery path does not write the score-all daily history.
Its lack of observations here is an instrumentation gap, not a zero-return or
zero-skill finding. Instrument the actual shortlisted and rejected opportunities
before claiming its current weights have been validated. A score-first desk
created today likewise cannot supply a performance verdict today.

## Proposed architecture

1. **Shared observations:** timestamped prices, volumes, fundamentals and sourced
   events, with provenance, availability time and missingness.
2. **Supported strategy profiles:** declared horizon, eligibility, required
   evidence, factor definitions/normalization, weights, discovery channels and
   ranking policy. Use a small set of testable families instead of bespoke
   unbounded formulas generated by an LLM.
3. **Candidate retrieval from multiple routes:** broad baseline leaders,
   mandate-specific evidence leaders, and a bounded research/discovery route.
   Deduplicate and attach why each name entered. Route quotas would be research
   capacity choices, not sector allocations. Measure what each route misses.
4. **Separate outputs:** baseline score, strategy fit/rank, evidence coverage,
   and execution/risk facts. Do not imply that a 75 means a 75% chance of profit
   or that scores from different profiles share a calibrated scale.
5. **PM plus deterministic controls:** present the relevant evidence and choices;
   preserve human approval and independent execution revalidation. A purely
   score-following desk should eventually use an explicit deterministic ranking
   policy, including tie handling and any operator-approved turnover buffer.
6. **Versioned evaluation:** record the profile, factor definitions, input
   availability timestamps, exact board, exclusion reasons and selected actions.

## Evaluation before rollout

Keep the current baseline frozen. Compare a small predeclared set of alternatives:
existing board/ranking; mandate-specific retrieval with existing scoring; and
mandate-specific retrieval plus ranking. This distinguishes a coverage improvement
from a weighting improvement. Evaluate a deterministic score-following baseline
separately from PM selection so model decisions do not obscure scorer quality.

Use chronological held-out periods, an embargo for overlapping forward-return
windows, and prospective shadow boards. Require point-in-time fundamentals and
event publication times; today's metadata and surviving listings cannot prove a
historically executable strategy. Measure daily rank correlation, top-versus-bottom
spreads, board recall/coverage, net returns, turnover, drawdown and mandate
adherence at the desk's intended horizon. Report independent dates as well as
ticker-date counts, uncertainty, missing data and the number of variants tried.

For long-horizon desks, a few weeks of forward performance cannot validate a
multi-year thesis. Existing factor-efficacy statistics are diagnostics: they pool
observations, sample at most 600 tickers, use SPY for every desk and default to
5/10-session outcomes. They are not an optimizer or an out-of-sample profile test.

## Change delivered now

Top Score Candidates has `discovery.watchlist.max_sector_pct: null`. The common
balancer honors explicit null before the legacy/Stage-3 split, while preserving
omitted-setting defaults and explicit numeric call overrides. Its canonical
execution policy already has no sector cap. The current board needed no rewrite.

Verification: 112 focused tests passed, live config and balancer checked, API
restarted on 127.0.0.1:8001 and healthy, all four desk system-verifier checks passed.
Other desk settings, factors, weights and live gate reports were not changed.
