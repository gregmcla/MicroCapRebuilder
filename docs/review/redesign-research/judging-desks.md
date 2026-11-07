# Judging a desk: when is a 6–20 name, forward-only AI desk "working"?

Web research, 2026-11-07. Evidence strength tags:
**[Strong]** peer-reviewed and widely used or replicated; **[Moderate]** peer-reviewed but contested, or a solid practitioner standard;
**[Weak]** practitioner or secondary source only; **[Calc]** my arithmetic from a cited formula; **[Judgement]** my recommendation, not established by the sources.

Why forward-only is right: LLMs leak look-ahead knowledge into "historical" forecasts. Glasserman & Lin (2023) found GPT sentiment
backtests contaminated mainly by a "distraction" effect from what the model knows about the company, not only by look-ahead
([arXiv 2309.17322](https://arxiv.org/abs/2309.17322)). Gao, Jiang & Yan (2025) measure the leak directly: prompts more likely to be in
the training data raise the LLM's predictive effect by about 37% of baseline ([arXiv 2512.23847](https://arxiv.org/abs/2512.23847)). **[Moderate]**
The price of forward-only evidence is that it accumulates in calendar time, so everything below is about using that time efficiently.

---

## 1. Statistical power: how long before the equity curve means anything

### The core arithmetic
- The t-stat of mean active return is roughly **t ≈ IR × √(years)**, where IR = annual alpha ÷ annual tracking error (TE).
  The Sharpe ratio works the same way against zero. **[Strong]** Lo (2002), "The Statistics of Sharpe Ratios", FAJ 58(4):36–52
  ([CFA page](https://rpc.cfainstitute.org/research/financial-analysts-journal/2002/the-statistics-of-sharpe-ratios),
  [PDF](https://traders.studentorg.berkeley.edu/papers/The-Statistics-of-Sharpe-Ratios.pdf)). For i.i.d. normal returns,
  SE(SR) ≈ √((1 + SR²/2)/T), so **one year of data gives an annual Sharpe a standard error of about 1.0, and three years about 0.6.**
  Lo also shows that serial correlation can overstate annualised Sharpe by more than 65%. Measure momentum desks on weekly or monthly returns, not daily ones.
- **Minimum Track Record Length** (Bailey & López de Prado, "The Sharpe Ratio Efficient Frontier", J. Risk 15(2), 2012;
  [RePEc](https://ideas.repec.org/a/rsk/journ4/2223785.html); [explainer](https://portfoliooptimizer.io/blog/the-probabilistic-sharpe-ratio-bias-adjustment-confidence-intervals-hypothesis-testing-and-minimum-track-record-length/)):
  MinTRL = 1 + [1 − skew·SR + (kurt−1)/4·SR²]·(z_α /(SR − SR*))², with SR measured per period. **[Strong]**
  95% one-sided confidence that the true SR > 0, monthly data **[Calc]**:

  | Observed annual Sharpe (or IR) | MinTRL, normal returns | MinTRL, skew −1, kurtosis 6 |
  |---|---|---|
  | 0.5 | 132 months (11 yr) | 153 months |
  | 1.0 | 35 months | 46 months |
  | 1.5 | 17 months | 25 months |
  | 2.0 | 10 months | 17 months |

  Small-cap, stop-loss-driven desks tend to be fat-tailed, so read the right-hand column.

### Concrete numbers for concentrated desks **[Calc]**
TE against the S&P 500 for a 6–20 name small or mid-cap book is typically **15–25%** (the higher end for microcaps or a single
sector). Against a well-matched benchmark it can fall to **6–12%** (see §3). Years needed to detect a true annual alpha:

**A. Bare "t > 1.645" (one-sided 5%; only a coin-flip chance of seeing it even if the alpha is real)**

| True alpha \ TE | 6% | 10% | 15% | 20% | 25% |
|---|---|---|---|---|---|
| 3%/yr | 10.8 | 30 | 68 | 120 | 188 |
| 5%/yr | 3.9 | 10.8 | 24 | 43 | 68 |
| 10%/yr | 1.0 | 2.7 | 6.1 | 10.8 | 17 |
| 15%/yr | 0.4 | 1.2 | 2.7 | 4.8 | 7.5 |

**B. One-sided 5% with 80% power (a "reasonable confidence" design)**

| True alpha \ TE | 6% | 10% | 15% | 20% | 25% |
|---|---|---|---|---|---|
| 5%/yr | 8.9 | 25 | 56 | 99 | 155 |
| 10%/yr | 2.2 | 6.2 | 14 | 25 | 39 |
| 15%/yr | 1.0 | 2.7 | 6.2 | 11 | 17 |

**C. Same as B, Bonferroni-corrected for 8 desks:** 10% alpha at 10% TE takes 11 years; 15% alpha at 10% TE takes 5 years.

**Takeaways**
1. Against the S&P 500 at 20% TE, **a desk delivering a true 10%/yr alpha, which would be exceptional, needs about 11 years to clear a bare
   t = 1.645**. Within the operator's few-times-a-year horizon, the equity curve against the S&P 500 is almost pure noise.
2. **TE is the biggest lever.** Required time scales with TE². Halving TE by using a matched benchmark (20% → 10%) cuts the
   required time by 4×. This is the single most valuable change to how desks are judged.
3. A Sharpe or IR above about 1.5 sustained for 1.5–2 years is the only equity-curve result that becomes informative inside the operator's horizon.
   A 2.0+ result after 1 year is itself suspicious (regime or factor luck, see §4) more often than it is skill.

### Prior: most active strategies have no alpha
- Fama & French (2010), "Luck versus Skill in the Cross-Section of Mutual Fund Returns", JF 65(5):1915–47: a bootstrap
  shows few funds beat their benchmark net of costs, with evidence of skill only in the tails of gross returns
  ([PDF](https://mba.tuck.dartmouth.edu/bespeneckbo/default/AFA611-Eckbo%20web%20site/AFA611-S8C-FamaFrench-LuckvSkill-JF10.pdf)). **[Strong]**
- Barras, Scaillet & Wermers (2010), "False Discoveries in Mutual Fund Performance", JF 65(1): about 75% of funds have zero
  alpha, and the share of skilled funds fell to almost none by 2006 ([PDF](https://terpconnect.umd.edu/~wermers/FDR_published.pdf)). **[Strong]**
- Harvey & Liu (2022, JF 77(3)) argue the Fama-French bootstrap under-detects skill
  ([PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P151_Luck_versus_skill.pdf)). **[Moderate]** The prior is "mostly zero", not "always zero".
- Consequence **[Calc + Judgement]**: shrink observed alpha toward zero. With a prior SD of true alpha of 4%/yr, the posterior keeps only
  τ²/(τ² + TE²/T) of the observed number:

  | Months | TE 10% | TE 20% |
  |---|---|---|
  | 6 | 7% | 2% |
  | 12 | 14% | 4% |
  | 24 | 24% | 7% |
  | 36 | 32% | 11% |
  | 60 | 44% | 17% |

  After 12 months at 20% TE, a +20% excess return shrinks to a believable +0.8%/yr.

### Monitoring beats significance testing for the kill side
Philips, Yashchin & Stein (2003), "Using Statistical Process Control to Monitor Active Managers", JPM Fall 2003, 86–94:
a CUSUM on excess returns, switching from "good" (IR 0.5) to "bad" (IR 0), detects flat-to-benchmark performance in about **41 months**
against **about 16 years** for a t-test to reach 2. It is robust to the distribution of returns
([IBM page](https://research.ibm.com/publications/using-statistical-process-control-to-monitor-active-managers); implemented as
`cusumActMgr` in R [factorAnalytics](https://rdrr.io/github/chindhanai/factorAnalytics/man/cusumActMgr.html)). **[Moderate]**
The point is that "is this desk broken?" is a faster question than "is this desk skilled?".

---

## 2. Better evidence per decision than the equity curve

### Why it helps, and what it cannot do
Per-decision grading does not escape the √T law if decisions are correlated in time. It adds power in three ways:
(a) **matching** removes common sector and factor noise from each decision, lowering effective TE;
(b) it uses **outcomes the curve never contains**: names seen but passed, vetoed trades, sells, exits;
(c) it raises **breadth**. Grinold's fundamental law, IR ≈ IC × √breadth (Grinold & Kahn, *Active Portfolio Management*), means
a ranking over 50 shortlisted names carries far more information than the 10 that were bought. **[Strong for the principle; Calc for the following]**
A PM that ranks a 50-name shortlist has an IC standard error of about 1/√49 ≈ 0.14 per cross-section. Over about 130 non-overlapping
dates a true IC of 0.05 reaches t ≈ 2, and an IC of 0.10 needs about 33 dates. Cross-sectional correlation (sector shocks) lowers effective N.
Use non-overlapping horizons or Newey-West errors. For a weekly momentum desk this is 1–2.5 years. For a desk that holds for years it stays slow.

### The counterfactual ladder: a single-desk analogue of Brinson
Brinson, Hood & Beebower (1986, FAJ) and Brinson-Fachler split active return into allocation, selection and interaction
([Morningstar methodology](https://morningstardirect.morningstar.com/clientcomm/Morningstar-Equity-Performance-Attribution-Methodology.pdf)). **[Strong as a method]**
For one desk the sector "allocation" layer matters less than the stages of the pipeline. Grade each stage as the spread between two
adjacent equal-weighted counterfactuals, all over the same dates and the same fixed horizon. **[Judgement; built from BHB plus DGTW plus random-portfolio logic]**

| Step | Counterfactual A → B | Measures |
|---|---|---|
| Mandate / beta | S&P 500 → EW of the desk's **eligible universe** | what the mandate earned before any skill (not the PM's credit) |
| Screen | eligible-universe EW → EW of the **shortlist the PM saw** | scan/scoring edge |
| Selection | shortlist EW → EW of **names bought** (same entry date and horizon) | PM pick skill ("pick-vs-pass spread") |
| Sizing | EW of picks → **actual weights** | conviction sizing |
| Timing / exit | picks held for the fixed grading horizon → **actual entry and exit path** | entry delay, stops, early sells |
| Operator | actual path → path **if vetoes had not happened** (ghost-traded) | value added by the human |

Supporting evidence:
- **Pick vs. pass / conviction.** Cohen, Polk & Silli, "Best Ideas": managers' highest-conviction positions beat both the market
  and their own other holdings by roughly 1–4% a quarter, depending on version and benchmark; the rest add little
  ([PDF](https://personal.lse.ac.uk/polk/research/BestIdeas.pdf)). **[Moderate]** This supports testing the sizing step and the
  conviction-return slope inside a desk.
- **Grade sells separately.** Akepanidtaworn, Di Mascio, Imas & Schmidt, "Selling Fast and Buying Slow", JF 78(6), 2023:
  institutional PMs show real skill in buys, but their sells *underperform a random-sell benchmark*
  ([NBER w29076](https://www.nber.org/papers/w29076)). **[Strong]** The counterfactual for a sell is: (i) keeping the name for the
  grading horizon, and (ii) selling a random other holding instead.
- **Random portfolios / opportunity distributions.** Surz's Portfolio Opportunity Distributions and Burns' random portfolios: simulate
  thousands of portfolios from the *same* eligible list under the *same* constraints (count, max weight, holding rules), then report the
  desk's percentile ([Burns](https://www.burns-stat.com/documents/random-portfolios-practice-and-theory);
  [overview](https://portfoliooptimizer.io/blog/random-portfolio-benchmarking-simulation-based-performance-evaluation-in-finance/)). **[Moderate]**
  This "monkey desk" is the most honest null for a constrained, concentrated, sector-restricted desk.

### Hit rate and payoff: report them, don't judge on them
- The SE of a hit rate is √(p(1−p)/N): **±11pp at N=20, ±8pp at 40, ±5pp at 100**. Telling 55% from 50% at about 2σ takes
  about 400 independent decisions. **[Calc]**
- Use expectancy = hit rate × average win − (1 − hit rate) × average loss, in matched-excess terms. Hit rate alone rewards
  a desk that takes small wins and large losses. **[Strong, standard]**
- Fix the **grading horizon per desk in advance**, for example 20 trading days for momentum and 126/252 for long-horizon desks.
  Choosing the horizon after seeing results is a multiple-testing problem. **[Judgement following Harvey-Liu logic]**

### Grading vetoes and passes
- **Vetoes:** ghost-trade every vetoed proposal at the proposal-time price and size, and grade it on the same horizon and benchmark.
  Veto value = Σ(actual alternative − ghost). Report the count and the cumulative value; don't judge single vetoes. **[Judgement]**
- **Passes:** the shortlist names not bought are the selection counterfactual. If the PM gives a rank or score for every name it saw,
  the per-date rank IC (§2) is the highest-power skill test available to these desks. **[Judgement + Strong principle]**
- **Forecast calibration:** when the PM states a target, stop or catalyst with a date, score hit-by-date with a Brier score
  ([overview](https://en.wikipedia.org/wiki/Brier_score)). This is the main fast evidence for long-horizon desks, whose return evidence takes years. **[Moderate]**

---

## 3. Benchmark choice for thematic and sector-restricted desks

- **Why the S&P 500 is unfair.** For a desk restricted to insurers, distributors or healthcare providers, most of the active return against the S&P 500 is
  the sector's return against the index, which the PM has no control over. That inflates TE, which (§1) multiplies the time needed to
  judge skill by TE². In a narrow-leadership market (megacap tech) the desk looks bad for reasons that have nothing to do with its picks.
  Sensoy (2009, JFE 92:25–39) shows mismatched benchmarks are common and distort evaluation
  ([RePEc](https://ideas.repec.org/a/eee/jfinec/v92y2009i1p25-39.html)). **[Strong]**
  Cremers, Petajisto & Zitzewitz (2013, CFR) show that even standard benchmarks have non-zero "alpha" under factor models, and that
  index-based benchmark models evaluate managers better ([NBER w18050](https://www.nber.org/papers/w18050)). **[Strong]**
- **Better options, best first:**
  1. **EW of the desk's own eligible universe** (rebalanced on the same schedule, with point-in-time membership): the PM's real opportunity set,
     and it cancels the mandate's sector and size tilt. Use it as the **skill benchmark**. **[Moderate; follows from POD and random-portfolio logic]**
  2. **Characteristic-matched (DGTW).** Daniel, Grinblatt, Titman & Wermers (1997, JF 52(3)) match each holding to one of 125
     size × book-to-market × momentum portfolios. This separates characteristic timing from selection
     ([RePEc](https://ideas.repec.org/a/bla/jfinan/v52y1997i3p1035-58.html)). **[Strong]** A cheap version: match each pick to the
     EW return of eligible-universe names in its own size and 12-month-momentum tercile. This strips out "the desk is just a momentum or microcap ETF".
  3. **Sector or size ETFs** as a quick, transparent proxy: equal-weight sector ETFs (for example insurance or healthcare-provider funds),
     an equal-weight S&P 500 for EW desks, small or microcap indices for small-cap desks. Check each ETF's construction against the mandate. **[Weak; practical]**
- **Keep the S&P 500, for a different question.** The skill question is "did the PM beat its own opportunity set?" (benchmark 1 or 2).
  The usefulness question is "was this better than just owning SPY?". Report both. **Decide skill on the matched benchmark and usefulness on SPY.** **[Judgement]**
- Active Share and TE describe *how* active a desk is (Cremers & Petajisto 2009, RFS; concentrated, high-Active-Share stock pickers did best,
  and TE alone did not predict returns: [summary](https://www.cxoadvisory.com/?p=1488)). **[Moderate]** These are descriptors, not verdicts.

---

## 4. Multiple testing across 6–8 desks: don't crown the lucky one

- **Expected best-of-K by luck alone** (Bailey & López de Prado, "The Deflated Sharpe Ratio", 2014,
  [SSRN 2460551](https://papers.ssrn.com/abstract=2460551)): E[max] ≈ SE × [(1−γ)Φ⁻¹(1−1/K) + γΦ⁻¹(1−1/(Ke))]. **[Strong]**
  For **K = 6, 8, 12, 20 the best null desk is expected to show 1.30, 1.46, 1.66 and 1.90 standard errors** **[Calc]**. After one year
  (SE ≈ 1.0 annual Sharpe), **the best of 8 zero-skill desks is expected to show a Sharpe of about 1.5**. The Deflated Sharpe Ratio
  tests against that expected maximum, not against zero, and also corrects for skew and kurtosis.
- **Haircuts and hurdles.** Harvey & Liu, "Backtesting" (JPM 2015) turn a Sharpe into a t-stat, adjust the p-value for the number of tests
  (Bonferroni, Holm, or BHY false-discovery rate) and convert back. The haircut is non-linear: marginal results are cut hardest
  ([PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF)). Harvey, Liu & Zhu argue that new
  factors need t > 3.0 ([SSRN 2513152](https://papers.ssrn.com/abstract=2513152)). **[Strong]** With 8 desks, Bonferroni at one-sided 5% means **t ≥ 2.5**. **[Calc]**
- **Best-of-several tests.** White's Reality Check (2000) and Hansen's SPA test (2005) ask whether the best of several strategies beats a benchmark
  after accounting for the search. SPA is available in Python `arch` ([docs](https://bashtage.github.io/arch/doc/multiple-comparison/generated/arch.bootstrap.SPA.html)). **[Strong]**
- **What counts toward K [Judgement, following the DSR and Harvey-Liu logic]:** every desk ever run, *including deleted ones*, and every
  material change to a desk's mandate or model, which is a new trial that resets the clock for the changed part. Forks that inherit the parent's history are not independent trials.
  Correlated desks (similar universes) have a smaller effective K but are also more likely to be lucky together in the same regime. Check whether
  "the winning desks" share one factor exposure before crediting skill.
- **What a sane rule looks like:** keep and kill are not symmetric. Killing can rest on *process* evidence and on CUSUM
  ("no longer distinguishable from flat"). Crowning, meaning more capital, cloning, or holding it up as proof, needs a deflated,
  matched-benchmark result *plus* agreement from the per-decision evidence. Given the "mostly zero alpha" prior, the default verdict
  for a young desk is "unproven", not "working" or "broken". **[Judgement grounded in §1 priors]**

---

## 5. What a compact, honest one-desk scorecard should show

1. **Clock and sample:** months live (since the last material mandate change), number of independent decisions graded, and the
   **MinTRL the current IR would need**, shown as "X of Y months". This tells the reader how much to trust everything else.
2. **Two benchmarks side by side:** excess return against the matched (eligible-universe EW) benchmark, labelled skill; against the S&P 500, labelled usefulness;
   each with TE, IR and a confidence band rather than a point estimate.
3. **Shrunk alpha** (§1 table) next to raw alpha.
4. **Counterfactual ladder** (§2): screen, selection, sizing and timing/exit, each in bp with an SE; sells graded against hold and against random-sell.
5. **Random-portfolio percentile** against the same eligible list and constraints.
6. **Decision stats:** expectancy, hit rate with ±SE, payoff ratio, rank IC where available, forecast Brier score.
7. **Operator layer:** veto count and cumulative veto value.
8. **Risk and process:** max drawdown against the desk's own ex-ante expected drawdown, mandate breaches, CUSUM state.
9. **Deflation context:** this desk's position among all K desks ever run, with its Deflated Sharpe or Holm-adjusted p-value.
10. **Verdict word:** Unproven / On track / Working / Broken, from the rule below, never from the raw curve.

---

## Recommended scorecard and decision rule

**Metrics, windows, thresholds** (Calc = from the cited formula; J = judgement)

| # | Metric | Window | Threshold / use | Basis |
|---|---|---|---|---|
| M1 | Monthly excess return vs **EW eligible-universe** benchmark (point-in-time) | Since last material change; also rolling 12 months | Primary skill series. TE from it feeds everything else | Sensoy 2009; CPZ 2013; DGTW 1997; J |
| M2 | Excess return vs S&P 500 | Same | Usefulness only; never a kill trigger on its own | J |
| M3 | IR on M1 with 90% CI, plus **MinTRL progress** | Monthly data, at least 12 months before showing an IR | "Working" requires elapsed months ≥ MinTRL for the current IR, at skew and kurtosis measured from the desk's own returns | Bailey-LdP 2012; Lo 2002 |
| M4 | Shrunk alpha (prior SD 4%/yr) | Cumulative | Display; a desk is not "working" if shrunk alpha < 1%/yr | Barras et al. 2010 prior; prior SD is J |
| M5 | **Pick-vs-pass spread** (picks vs shortlist EW, fixed horizon) and rank IC if the PM ranks the shortlist | Per decision date; cumulative t with Newey-West | t ≥ 2 supports "working"; t ≤ 0 after at least 40 graded dates is a warning | Grinold-Kahn; Cohen-Polk-Silli; J |
| M6 | Sell grading: sold names vs (a) kept for the horizon, (b) a random other holding | Cumulative | Negative and t ≤ −2 → fix the exit rules (don't kill the desk) | Akepanidtaworn et al. 2023 |
| M7 | Random-portfolio percentile (1,000+ monkey desks, same list and constraints) | Cumulative | ≥ 90th percentile supports "working"; ≤ 25th after 18 months is a warning | Surz/Burns; thresholds J |
| M8 | Expectancy, hit rate ± SE, payoff ratio | Cumulative, fixed horizon | Display only; hit rate is not a verdict below about 100 decisions | Calc |
| M9 | CUSUM on M1 (good IR 0.5, bad IR 0) | Monthly, continuous | An alarm triggers a **review/pause**, not deletion | Philips-Yashchin-Stein 2003 |
| M10 | Drawdown vs the desk's ex-ante expected drawdown; mandate breaches | Continuous | Drawdown > 1.5× expected, or a repeated mandate breach → pause now | J |
| M11 | Veto count and value | Cumulative | Shows whether the operator layer helps; no desk verdict | J |
| M12 | Deflated Sharpe / Holm-adjusted t across all K desks ever run | Each review | Needed to crown | Bailey-LdP 2014; Harvey-Liu 2015 |

**Decision rule (applied at the few reviews a year)**

- **Before 12 months, or before 40 graded decision dates: "Unproven".** No keep or kill on performance. Act only on M10, process
  failures. **[Calc: at TE ≥ 10% no plausible alpha is detectable sooner; J for the 40]**
- **Pause** (keep running it as a zero-cost ghost so evidence keeps accumulating) if **any** of the following:
  M10 trips; the M9 CUSUM alarms *and* the M5 pick-vs-pass spread is ≤ 0; or after 18+ months M7 ≤ 25th percentile *and*
  M5 t ≤ 0. **[J built on Philips et al. and §2]**
- **Delete** a paused desk if a further 6–12 months as a ghost shows no improvement in M5 and M7, or if its mandate
  is judged uninteresting even if it worked. Count the deleted desk in K forever. **[J]**
- **"On track"** if M5 t ≥ 1.5 and M7 ≥ 75th percentile, with no M9 or M10 alarm. Keep it at normal size. **[J]**
- **"Working" (eligible for more capital, cloning, or citation as proof)** only when **all** of the following hold:
  (a) one-sided t on M1 ≥ **2.5** (Bonferroni for 8 desks; use Holm or the Deflated Sharpe with the real K), or Deflated Sharpe ≥ 0.95;
  (b) elapsed months ≥ MinTRL for the observed IR; (c) M5 t ≥ 2 **or** M7 ≥ 90th percentile, so the curve and the decisions agree;
  (d) the result isn't explained by one factor: the M1 excess survives a size- and momentum-matched (DGTW-style) check.
  **[Calc + Strong sources for a, b; J for combining them]**
- **Never**: rank desks against each other by raw return vs the S&P 500; reset a desk's clock without counting a new trial; or let a
  12-month Sharpe below about 1.5 move a desk out of "Unproven" (the expected best-of-8 by luck after one year is about 1.46). **[Calc]**
- **Long-horizon desks (holds measured in years):** return evidence can't meet the "working" bar in under about 3–5 years. Judge them in the
  meantime on forecast calibration (Brier on dated theses and catalysts), M5 over fewer, longer horizons, and process. Expect "Unproven" for a long time. **[J; follows from §1–2]**
