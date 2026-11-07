# Thesis-review exits for 3–5 year desks: evidence and practice

Research date: 2026-11-07. Web research only. No code was changed.

**Evidence-strength key**
- **Strong**: peer-reviewed, large sample, replicated or uncontested.
- **Moderate**: peer-reviewed but contested, decaying, or not directly on point.
- **Weak**: practitioner statements, firm marketing, or secondary summaries.
- **Judgement**: my inference. No direct evidence.

Some items were read only through abstracts or secondary summaries, and each one is marked as such. The most important primary sources were read directly: the Akepanidtaworn et al. draft and the Baillie Gifford sell-discipline note.

---

## 0. The findings that matter most for the design

1. **Professional selling is the weak link, and the cause is attention, not missing skill.** Institutional PMs buy with skill. Their sales, however, underperform a *random-sell* counterfactual by **50–110 bp over one year**. Sales made around **earnings announcements** beat the counterfactual about as much as their buys do. The costly pattern is selling whatever has the **most extreme past returns**, best or worst, which they call a salience heuristic. PMs who rely on it most heavily lose **>140 bp/yr**. (Strong.) For our design this means two things. Earnings-anchored reviews have direct support. A review triggered by drawdown alone is triggered by salience, so the review itself has to carry the fundamental work.
2. **Large drawdowns are normal for eventual long-run winners.** Mauboussin & Callahan studied ~6,500 US stocks from 1985 to 2024. The median stock's maximum drawdown was ~85%, and more than half never regained their prior peak. The **20 best total-return stocks had a median maximum drawdown of 72%**, took 2.9 years to bottom and 4.3 years to recover. (Strong as descriptive base rates.) Any absolute loss line tighter than about −70% would have forced the sale of most eventual mega-winners.
3. **Yet ~40% of stocks suffer a "catastrophic", unrecovered decline.** J.P. Morgan defines this as −70% from peak with an eventual loss of ≥60%, measured on the Russell 3000 from 1980 to 2014. (Strong, descriptive.) Drawdown size alone cannot tell the two groups apart. Fundamentals have to.
4. **Price-based stops on individual stocks do not beat buy-and-hold after costs.** Tight stops lose clearly. Wide stops checked every 10 days roughly match buy-and-hold on a risk-adjusted basis by cutting downside volatility (Lo & Remorov 2017). Stops add value only when returns are serially correlated, as in momentum or regime switches (Kaminski & Lo 2014). (Strong.) This supports keeping trailing stops on the *momentum* desks and dropping them on the thesis desks.
5. **Leading long-horizon practitioners describe a "hold discipline".** They sell when the thesis is broken by new information, when management disappoints or misallocates capital, or when valuation has fully priced the growth. Most explicitly reject price-based exits (Baillie Gifford, Akre, Fundsmith historically). There is a notable 2026 exception: after a weak period, Terry Smith said Fundsmith's "do nothing" rule needs revising and that he will use earnings momentum and exit losers faster. (Weak, practitioner.)

---

## 1. How long-horizon fundamental managers structure sell discipline

### 1a. Academic evidence on professional selling

**Akepanidtaworn, Di Mascio, Imas & Schmidt, "Selling Fast and Buying Slow: Heuristics and Trading Performance of Institutional Investors", *Journal of Finance* 78(6), 2023.** This is the paper sometimes remembered as "selling fiascos". Draft read directly: [NBER w29076](https://ideas.repec.org/p/nbr/nberwo/29076.html), [2018 draft PDF](https://static1.squarespace.com/static/57967bc7cd0f68048126361d/t/5bf9c5f4352f534626cf326f/1543095798186/Selling+Fast+and+Buying+Slow.pdf).
- **Sample:** 783 institutional portfolios averaging ~$573M; 4.4M trades from 2000 to 2016.
- **Buys:** beat both the benchmark and a "randomly add to an existing holding" counterfactual.
- **Sells:** trail a counterfactual that randomly sells a different held position not traded that day, by **50–110 bp at one year** depending on specification, and the result holds after risk adjustment.
- **Earnings days:** sales on or around the holding's earnings announcement *beat* the counterfactual by about as much as buys do. Sales on non-announcement days consistently trail it.
- **Mechanism:** PMs sell positions with **extreme** past returns, the top and bottom bins, at rates more than 50% higher than neighbouring bins. The U-shape survives stock-date fixed effects. The top-quartile heuristic users lose more than 140 bp/yr against random selling.
- **When it gets worse:** selling is worse when attention is stretched, for example when many distinct names are sold at once or when cash is being raised for a purchase.
- **Strength: Strong.**
- **Design implications:**
  - Make information events the main review trigger.
  - Do not let "worst performer in the book" or "best performer in the book" drive a sale by itself.
  - Do not sell to fund a new buy without a separate review of the name being sold.
  - Measure the reviewer's sales against a random-sell counterfactual (§4).

**Disposition effect among professionals.**
- [Frazzini 2006, *JF* 61(4)](https://ideas.repec.org/a/bla/jfinan/v61y2006i4p2017-2046.html): mutual fund managers sell a higher share of their winners than their losers. Stocks with large unrealized gains underreact to good news, and stocks with large unrealized losses underreact to bad news, which creates drift. An event strategy built on this earned >200 bp/month alpha in 1980–2002. (Strong for the effect. The alpha comes from the abstract.)
- [Jin & Scherbina 2011, *RFS* 24(3)](https://econpapers.repec.org/RePEc:oup:rfinst:v:24:y:2011:i:3:p:786-820): new fund managers sell inherited momentum losers faster than any other decile. Continuing managers hold their losers, which is consistent with sunk-cost attachment. (Strong for the behaviour. I did not retrieve whether those sales added return.)
- **Design implication:** the reviewer should judge the position as a *fresh* decision. Cost-basis and P&L framing feed the disposition effect.

**Pre-mortems and pre-committed kill criteria.**
- [Klein, "Performing a Project Premortem", HBR, Sept 2007](https://hbr.org/2007/09/performing-a-project-premortem) cites Mitchell, Russo & Pennington (1989, *J. Behavioral Decision Making* 2(1)). In that study, imagining the failure has already happened ("prospective hindsight") raised the number of reasons people generated by ~30%. Secondary sources point out that the effect is on the *number* of reasons, not necessarily their accuracy ([summary](https://clearermoves.pages.dev/learn/pre-mortem/)). (Moderate for generating more failure modes. Weak for better outcomes.)
- I found no study showing that pre-written kill criteria improve portfolio returns. **The case for them is logical, not empirical.** Their value is that they move the definition of "broken" to a moment before loss aversion and the disposition effect set in. (Judgement.)
- Practitioners do use them. Fund-manager interviews describe writing a one-page pre-mortem with a list of "sell triggers" per company ([AJ Bell](https://www.ajbell.co.uk/news/why-fund-manager-calls-it-quits-stock) and [TWST sell-discipline interviews](https://www.twst.com/news/69-what8217s-your-sell-discipline); weak).

### 1b. Practitioner frameworks (all Weak: self-description, not measured)

| Manager | Sell triggers as stated | Price or valuation role |
|---|---|---|
| **Baillie Gifford** ([May 2024 "Sell discipline"](https://media.bailliegifford.com/mws/ubvks4sa/20240524135041_baillie-gifford-film-our-take-on-sell-discipline-transcript-may-2024.pdf), read directly) | Sell "if new information emerges which undermines our original investment thesis", or when valuation indicates the growth is "fully recognised". | Calls its approach "hold discipline". Says almost every big winner had periods when the price "had fallen significantly" and selling was tempting. |
| **Akre Capital** ("three-legged stool": business quality, management integrity and talent, reinvestment runway) ([Marcellus](https://marcellus.in/story/chuck-akre-the-three-legged-stool/), [Azolla](https://azolla.substack.com/p/chuck-akres-three-legged-stool)) | A sale is discussed when a leg is "broken or injured". | Akre has written that valuation and price targets play no role in sell decisions. Momentum, quarterly beats and misses, and downgrades are ignored. |
| **Fundsmith / Terry Smith** ([GuruFocus](https://www.gurufocus.com/news/1148255/lessons-on-when-to-sell-from-terry-smith), [ShareSoc meeting notes](https://www.sharesoc.org/blog/company-news/fundsmith-equity-fund-investors-meeting/)) | Four stated reasons: a bid; overvaluation; management "do mad things" (e.g. capital misallocation, cited when Amazon was sold); the company turns out not to be good. The informal rule attributed to the team is to sell when management begins to disappoint. | **2026 shift:** the H1 2026 letter followed −2.9% against MSCI World +11.2% and 51.8% turnover. Smith said the "do nothing" leg needs revising and pledged to use earnings momentum and exit positions not working ([Morningstar](https://global.morningstar.com/en-gb/funds/what-terry-smiths-latest-fundsmith-letter-means-investors), [Trustnet](https://www.trustnet.com/news/13480281/has-terry-smith-fixed-fundsmiths-problem-or-found-an-excuse)). |
| **Marathon** (capital cycle; [Chancellor, *Capital Returns*](https://www.goodreads.com/book/show/31813360)) | Supply side: exit when capital and capacity flood into an industry and asset growth is high. | Valuation enters through the capital cycle. I found no explicit sell rule; these are secondary summaries. |
| **Phil Fisher** (*Common Stocks and Uncommon Profits*, 1958) | Three reasons only: the original purchase was a mistake; the company no longer qualifies; a clearly better use of the money. | Explicitly argues against selling on price or overvaluation alone. |
| **Relative-underperformance review** (one value manager quoted in [TWST interviews](https://www.twst.com/news/69-what8217s-your-sell-discipline); [UK Pensions Regulator tutorial](https://education.thepensionsregulator.gov.uk/pluginfile.php/133/mod_data/content/2591/Intro%20to%20investment%20-%20Tutorial%209%20Reviewing%20investments.pdf)) | Underperforming the S&P 500 by **20%** "requires us to review the holding" and make a case for continuing to hold. This is not an automatic sale. | This is the closest practitioner analogue to the proposed design. |

**Common pattern.** Practitioners sell on (a) a broken thesis or kill criterion, (b) a management or capital-allocation failure, (c) valuation that has fully priced the outcome (Baillie Gifford, Fundsmith; rejected by Akre), and (d) a better use of capital (Fisher). Price falls lead to *reviews*, never to sales by themselves. Baillie Gifford's own [LatAm team](https://www.bailliegifford.com/en/uk/institutional-investor/literature-library/institutional-only-literature/latam-quarterly-newsletters/baillie-gifford-latam-quarterly-update-q4-2022) and the Japan Trust manager say they are "better at holding than selling". Even committed holders treat selling as their weak spot, which is consistent with Akepanidtaworn et al.

**Review cadence.** I found no published evidence on the best cadence. In practice firms run event-driven reviews (results, management change, a broken thesis tenet) plus a periodic full re-underwriting, typically annual. (Weak / Judgement.)

### 1c. Drawdowns of long-run winners: Mauboussin & Callahan

[Mauboussin & Callahan, "Drawdowns and Recoveries: Base Rates for Bottoms and Bounces", Counterpoint Global, May 2025](https://www.morganstanley.com/im/en-au/institutional-investor/insights/articles/drawdowns-and-recoveries.html). The original PDF returned 403, so the figures come from the summaries in [TKer](https://www.tker.co/p/best-performing-stocks-experience-large-max-drawdowns) and [A Wealth of Common Sense](https://awealthofcommonsense.com/2025/05/not-all-stocks-recover-their-losses/).
- **Sample:** ~6,500 US stocks, 1985–2024. Median drawdown ~85%, median 2.5 years peak to trough. More than half never recover their prior peak.
- **Top 20 performers by total shareholder return:** median maximum drawdown **72%**, 2.9 years to the trough, 4.3 years back to the peak.
- **After the trough:** median annualized abnormal return of 8% over 5 years and 12% over 10 years, conditional on buying at the low. That figure has hindsight bias built in.
- **Risk link:** riskier stocks have deeper drawdowns and recover less often.
- **Diagnostic value:** one secondary review ([DG Investments](https://dginv.com/wp-content/uploads/2025/08/Curious-Case-of-Stock-Price-Drawdowns.pdf)) concludes that a steep drawdown has not reliably predicted poor long-run performance, except arguably at extremes of −90% or worse. (Weak, secondary.)
- **Related base rates:**
  - [J.P. Morgan "Agony & Ecstasy"](https://www.jpmorgan.com/content/dam/jpmorgan/documents/wealth-management/the-agony-and-the-ecstasy-2024.pdf) ([2014 edition](https://www.chase.com/content/dam/privatebanking/en/mobile/documents/eotm/eotm_2014_09_02_agonyescstasy.pdf)): ~40% of Russell 3000 stocks had a catastrophic, unrecovered decline from 1980 to 2014.
  - [Bessembinder, "Do Stocks Outperform Treasury Bills?" (*JFE* 2018)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2900447): a small minority of stocks produce all net wealth creation. Returns are extremely right-skewed, which is the cost of selling a winner too early.

---

## 2. Concrete, calibratable trigger levels

### 2a. What the evidence says about each trigger type

| Trigger | Evidence that it separates signal from noise | Strength |
|---|---|---|
| **Earnings-event review** | Professional sales on announcement days are informed (Akepanidtaworn et al.). Earnings-window reaction (EAR) and earnings surprise both predict drift ([Chan, Jegadeesh & Lakonishok 1996, *JF*](https://ideas.repec.org/a/bla/jfinan/v51y1996i5p1681-1713.html): ~41% of the momentum premium accrues around announcements; [Brandt et al. 2008, EAR drift ~12.5%/yr long-short per Quantpedia](https://quantpedia.com/strategy-tags/earnings-announcement/)). | Strong as a time to decide. Moderate as a predictor (see §3 on decay). |
| **Guidance cut or profit warning** | Downward guidance depresses returns, and the penalty outweighs the premium from later beating the lowered bar ([Rees & Twedt via CXO](https://www.cxoadvisory.com/fundamental-valuation/weak-guidance-vs-beating-consensus)). Negative drift follows management-forecast news and is smaller when forecasts are more credible ([*RAST* 2012](https://springerlink.bibliotecabuap.elogim.com/doi/10.1007/s11142-012-9217-4)). UK profit warnings show 3-month negative drift, larger for qualitative warnings (Bulkley & Herrerias; seen only in search summaries). S&P Capital IQ found a ~−4.2% 3-day reaction and insignificant longer-run drift in 2003–2015 ([press release](https://press.spglobal.com/2016-01-06-Positive-Pre-Announced-Corporate-Earnings-Guidance-Has-Significant-Upside-Impact-on-Stock-Performance-S-P-Capital-IQ-and-SNL-Research-Finds)). | Moderate. |
| **Analyst estimate revisions** | Revision momentum predicts returns: a 9.7 pp next-year spread for a moving average of consensus revisions in Chan, Jegadeesh & Lakonishok's [1999 FAJ follow-up](https://rpc.cfainstitute.org/research/financial-analysts-journal/1999/the-profitability-of-momentum-strategies). [Robeco](https://robeco.com/en-au/insights/2023/02/quant-chart-taming-momentum-crashes) uses 3-month FY1 EPS revisions as a momentum component with shallower drawdowns. | Moderate to Strong. The data may not be available to us. |
| **Relative price drawdown (6–12 months)** | Relative losers keep underperforming for the next 6–12 months (price momentum; [George & Hwang 2004](https://typeset.io/pdf/the-52-week-high-and-momentum-investing-4u9j16d52p.pdf): distance from the 52-week high predicts returns and does not reverse). Over 3–5 years, however, extreme losers tend to *reverse* (De Bondt & Thaler, long-term reversal), and over 1 month they also reverse (short-term reversal). | Moderate, but **horizon-conflicted**: informative over months, ambiguous over our 3–5 year holding period. |
| **Volatility-scaled relative move** | Scaling by the stock's own residual volatility is standard in residual momentum ([Blitz, Huij & Martens 2011](https://robeco.com/en-au/insights/2023/02/quant-chart-taming-momentum-crashes); fewer crashes than raw momentum). I found **no study of vol-scaled drawdown as a *review* trigger**. | Judgement, borrowing from Moderate evidence. |
| **Absolute drawdown from high** | Not diagnostic. The best stocks had a median 72% maximum drawdown (Mauboussin & Callahan). | Strong *against* using it as a sell rule. |
| **Kill criterion hit** | No outcome study. It is pre-commitment logic. | Judgement. |
| **Management or capital-allocation red flags** (CEO/CFO exit, large acquisition, auditor change, restatement) | Practitioner consensus (Fundsmith, Akre's management leg). | Weak (practice). |

### 2b. Noise base rates for a vol-scaled relative-drawdown trigger (my simulation)

I simulated 4,000 stocks × 5 years of benchmark-relative daily returns with zero drift (pure noise), under both Gaussian and fat-tailed (Student-t, 4 degrees of freedom) shocks. The trigger fires when the drawdown from the trailing-W-day peak reaches ≥ k × σ_daily × √W, with one trigger per W days at most.

| Window | k = 1.5 | k = 2.0 | k = 2.5 | k = 3.0 |
|---|---|---|---|---|
| 63 days | 1.1 /stock/yr | 0.5 | 0.17 | 0.05 |
| 126 days | 0.6 | 0.25 | **0.09** | 0.03 |

Fat tails changed these rates by less than 10%. For a 20-name desk, 126 days at k = 2.5 produces about **2 noise-only reviews a year**. 63 days at k = 2 produces about 10. Real data has volatility clustering, which will raise the rate when σ comes from a trailing one-year window. Treat these figures as the floor.

**Caveat for microcaps.** With 50% annual residual volatility, 2.5σ over 126 days is about a 88% relative fall, which is useless as a trigger. With 20% residual volatility it is about 35%. A pure volatility scale therefore needs a floor and a cap (§6). (Judgement.)

---

## 3. Earnings-event evidence for review triggers

- **PEAD has decayed for large caps but persists in microcaps.** [Martineau 2022, *Critical Finance Review*](https://cfr.ivo-welch.info/published/papers/martineau2021rest.pdf) finds no PEAD in large stocks since about 2006, and only a recent disappearance in microcaps. In 2025 rebuttals, drift is alive in samples that include microcaps (Hirshleifer, Peng & Wang, *RFS*, t ≈ 14; Dickerson et al., *JFE*). Subrahmanyam's replication gives t = 2.18 with all stocks and t = 1.43 excluding microcaps ([UCLA Anderson Review](https://anderson-review.ucla.edu/is-post-earnings-announcement-drift-a-thing-again/)). (Moderate.) For a microcap book, a bad earnings reaction is still a meaningful signal of further near-term underperformance. For large caps, most of the information is in the price on the day.
- **Asymmetric "torpedo" reaction for growth and quality stocks.** [Skinner & Sloan 2002, *RAST*](https://www.bus.umich.edu/FacultyResearch/Research/RichardSloan.htm): growth (high price/book) stocks react much more strongly to negative surprises than to positive ones. After controlling for this asymmetry, the growth–value return gap disappears. Some later work disputes how robust it is. (Moderate.) A large negative reaction in a richly valued "quality" name is partly a revaluation of expectations. The review question becomes whether the thesis needed the old growth rate.
- **Disposition effect at earnings.** Frazzini (2006): a holder sitting on a loss underreacts to bad news. That is the exact situation of a reviewer looking at a fallen position after a bad print. (Strong.)
- **Guidance cuts.** Negative short-window reactions and continued drift over about 3 months for warnings and low-credibility guidance; the long-run effect is weaker (§2a). (Moderate.)
- **Gap.** I found **no study** that conditions specifically on "quality or value stock + large negative earnings reaction → probability of further underperformance over 1–3 years". Any such base rate shown to the reviewer would have to be computed from our own data. (Gap.)

---

## 4. Keeping the LLM reviewer from always selling or always holding

### Evidence on LLM decision biases (mostly preprints; Weak to Moderate)
- **Status-quo bias.** LLM agents reproduce Samuelson & Zeckhauser's status-quo bias, including in portfolio-allocation framings ([Horton, "Homo Silicus", arXiv 2301.07543](https://arxiv.org/pdf/2301.07543), and later multi-model replications seen only in secondary summaries). The risk is that the model always holds.
- **Confirmation and entrenchment.** "Your AI, Not Your View" ([arXiv 2507.20957](https://arxiv.org/abs/2507.20957v2)) finds that LLMs in investment analysis cling to their initial judgements despite counter-evidence, prefer large caps, and lean contrarian. The risk is a reviewer anchored on its own thesis.
- **Disposition effect in LLM traders.** The evidence is mixed. One study of 14 frontier LLMs ([arXiv 2604.18373](https://arxiv.org/pdf/2604.18373)) finds a pronounced disposition effect, with gains raising the propensity to sell even after controlling for the models' own price expectations. Another ([Garcia, SSRN 5901742](https://papers.ssrn.com/abstract=5901742)) finds a *reversed* effect, selling losers 3:1. The direction depends on the setup, so it **must be measured on our own reviewer**.
- **Sycophancy under challenge.** In the FlipFlop study ([arXiv 2311.08596](https://arxiv.org/abs/2311.08596)), models flip their answers ~46% of the time when asked "Are you sure?", and accuracy drops. Adding a second "devil's advocate" pass that challenges the first verdict mostly adds noise.

### What the human evidence says the default should be
- Akepanidtaworn et al. show that **sales without new information are worse than random sales**. That argues for **hold when no specific fundamental evidence is cited**.
- Frazzini and Jin & Scherbina show that **holding losers out of attachment is also costly**. That argues against a blanket hold default once a kill criterion has been hit.
- **Recommendation (Judgement):** make *hold* the tie-break, not the default.
  - Keep the prompt neutral.
  - Require SELL to cite a specific broken kill criterion or thesis element, or a better use of capital.
  - Require HOLD to name the evidence that would change the decision and to set the next review date.
  - **If a kill criterion was hit, flip the burden of proof:** HOLD must explain why the criterion no longer applies. Rewriting the criterion in the same review should be logged as "moved goalposts".

### Prompt and process design (Judgement, each item tied to the evidence above)
1. **Frame the review as a fresh decision.** Ask: "Would you buy this position today, at today's price and at its current weight, against the desk's other candidates?" Outcomes are HOLD / TRIM / SELL / ADD. *(Disposition effect; Jin & Scherbina's fresh eyes.)*
2. **Omit cost basis and unrealized P&L.** Show relative performance as a fact, with no gain or loss language. *(Frazzini; this also matches the project's earlier lesson that a "N shares @ $X" prompt was misread as an entry price.)*
3. **Show base rates in both directions, stated as facts without argument:**
   - The top-20 long-run stocks had a median 72% maximum drawdown.
   - About 40% of stocks suffer a catastrophic decline they never recover from.
   - Stocks that trailed over 6–12 months have tended to keep trailing for months.
   - Institutional sales on non-news days have underperformed random sales.
4. **Put the thesis and the kill criteria verbatim at the top, then list what changed since entry** (fundamentals, estimates, guidance, management). Ask the reviewer to grade each kill criterion as intact, weakened or broken *before* it gives a verdict.
5. **No "are you sure?" second pass** (FlipFlop). If a second opinion is wanted, run an *independent* sample and require agreement before a SELL on a non-kill trigger (self-consistency). Judgement.
6. **Limit batches.** Selling is worse when many names are sold together or cash is raised for a buy. Cap the number of reviews per desk per run, and never review a sale only as the funding leg of a buy.
7. **Calibration loop.** Log every review outcome, then score the forward 3-, 6- and 12-month benchmark-relative returns of (a) positions sold after review, (b) positions held after review, and (c) a random-sell counterfactual drawn from the same desk and date (Akepanidtaworn's method). Watch the hold rate after kill-criterion hits. A rate near 100% or near 0% means the reviewer is biased.

---

## 5. Hard catastrophic backstop

- **Practice.** I found no long-horizon quality or growth manager (Baillie Gifford, Akre, Fundsmith) that publishes an absolute loss line. One value manager reviews at **−20% relative to the S&P 500**, a review rather than a sale. (Weak.)
- **Evidence on absolute stops for individual stocks:**
  - [Lo & Remorov 2017](https://dspace.mit.edu/handle/1721.1/107017) (US stocks 1964–2014; [CXO summary](https://www.cxoadvisory.com/equity-premium/stop-losses-on-stock-positions-in-depth)): tight stops lose to buy-and-hold, mainly through trading costs. Wide stops checked every 10 days roughly match buy-and-hold risk-adjusted by cutting the maximum drawdown. Executing one day late beats immediate execution because of short-term reversal. The widest stop tested was ~14% over 10 days, so −35% or −50% lines are untested there. (Strong for what was tested.)
  - [Kaminski & Lo 2014](https://dspace.mit.edu/entities/publication/bb69ca4b-0cdc-487f-831d-63b2e84fafee): stops always reduce expected return under a random walk, and help only with momentum or regime switching. (Strong, theory plus index-level data.)
  - [Han, Zhou & Zhu](https://alphaarchitect.com/taming-the-momentum-roller-coaster-fact-or-fiction/): a 10% stop on momentum portfolios cut the worst month from −49.8% to −11.4% (equal-weighted, gross of costs). This supports the **momentum desks'** stops, not the thesis desks. (Moderate.)
- **Base rates against a tight absolute line:** the top-20 winners had a median 72% maximum drawdown. Against that, ~40% of stocks suffer unrecovered catastrophic declines. **No study I found shows that an absolute −35% or −50% exit improves long-horizon returns.**
- **Conclusion (Judgement):**
  - Treat the catastrophic backstop as **insurance plus a forced re-underwriting**, not as a source of alpha.
  - The most dependable backstop is **position sizing at entry**: cap each name so that a total loss costs only a few percent of the desk.
  - Pair it with **non-overridable sales on objective terminal events**: delisting notice, bankruptcy filing, going-concern opinion, trading halt beyond N days, or a pending corporate action that makes the price stale. The last one matches the project's NVRI incident.
  - Price-based lines should force a high-burden review rather than an automatic sale. The one exception is a deep line, where the default flips to sell unless the PM actively re-underwrites the position.

---

## 6. Concrete defaults for a 3–5 year desk

Notation:
- **σ_res** is the annualized volatility of daily benchmark-relative (residual) returns over the trailing 252 days.
- **σ_W** = σ_res × √(W/252).
- **"Relative drawdown"** is the fall in the benchmark-relative cumulative log return from its peak over the trailing W days.

| # | Trigger | Starting rule | What happens | Basis |
|---|---|---|---|---|
| 1 | **Kill criterion hit** | Any pre-written criterion is objectively met. The PM writes criteria at entry with a measurable form where possible: metric, threshold and source. | Immediate full review with the **burden flipped** (§4). Rewriting a criterion is flagged. | Judgement on pre-commitment; practice (Akre, Baillie Gifford "thesis undermined") |
| 2 | **Earnings report or 10-Q/10-K** | A **light review every report** that checks kill criteria against the new numbers. Escalate to a full review if any of these hold: (a) the 3-day abnormal return z = AR₋₁..₊₁ / (σ_res,daily × √3) is ≤ **−2.0**; (b) guidance is cut or withdrawn; (c) a key thesis metric misses the PM's stated expectation. | Full review within 1–2 trading days of the event. Do not execute on the announcement day itself, to let the price settle. | Akepanidtaworn (Strong: earnings-time sales are informed); EAR, SUE and guidance drift (Moderate; still alive in microcaps); z = −2 itself is Judgement (~5–8% of reports by chance) |
| 3 | **Relative drawdown, vol-scaled** | W = **126 trading days**. Trigger when the relative drawdown is ≥ **2.5 × σ_W**, **clamped to between 20% and 40% relative**. Cool-down: no re-trigger for 63 days after a HOLD unless the drawdown deepens by a further 1 × σ_W. | Full review. A SELL must cite fundamentals; price alone is not enough. | About 0.09 noise triggers per stock per year before clamping (my simulation, §2b). 6–12 month relative losers keep trailing (Moderate). Salience sells are costly (Strong). The 20% floor matches practitioner use. The window, k and clamp are **Judgement** |
| 4 | **Estimate revisions** (if data exists) | FY1 consensus EPS cut by ≥ **15%** over 90 days, or FY2 by ≥ **10%**. | Full review. | Chan, Jegadeesh & Lakonishok and Robeco (Moderate to Strong for the signal); thresholds are Judgement |
| 5 | **Management or capital event** | CEO or CFO departure, auditor change or resignation, restatement, an acquisition worth ≥ 25% of market cap, a dilutive raise of ≥ 10% of shares, or an activist or bid. | Full review. | Practice (Fundsmith "management do mad things", Akre's management leg); Weak |
| 6 | **Scheduled review** | The PM sets a review date at entry, **12 months at most**. After any HOLD, the next date is 6–12 months out. | Full re-underwriting as a new buy. | Practice; Judgement |
| 7 | **Thesis achieved or valuation full** | Price ≥ the PM's own fair value or target written at entry, **or** the position's weight exceeds its cap. | Review in which **TRIM is the main option considered**. A full exit needs a thesis reason. | Selling extreme winners is costly (Strong); Bessembinder right skew (Strong); Baillie Gifford and Fundsmith sell on full valuation (Weak) |
| 8 | **Catastrophic backstop: review** | Absolute −**50%** from entry, **or** relative −**40%** from entry. | Mandatory re-underwriting. The **default flips to SELL** unless the reviewer affirms a buy at today's price with every kill criterion intact. | Judgement. The top-20 winners' median 72% maximum drawdown argues against an automatic sale here; ~40% catastrophic losses argue for a hard look |
| 9 | **Catastrophic backstop: automatic** | Delisting notice, bankruptcy or going-concern opinion, halt beyond 5 days, pending merger, spin-off or reverse split making the price stale, **or** absolute −**75%** from entry. | Automatic exit or freeze with an operator alert. No LLM override. | Judgement. −75% is beyond the median maximum drawdown of eventual winners, so it is rarely triggered by noise. Objective events are terminal |
| 10 | **Sizing as the real backstop** | Maximum initial weight sized so that a total loss is ≤ about **4–5% of desk NAV**. No averaging down without a full review. | — | Judgement; the Lo-Remorov and Kaminski-Lo evidence says price stops do not add value |

**Process defaults**

- **Reviewer framing:** "Buy today at today's price?" No cost basis. Base rates in both directions, stated as facts.
- **Verdict rules:** SELL needs a specific cited reason. HOLD needs the evidence that would change its mind and a next review date. Hold is the tie-break only when no kill criterion has been hit.
- **Execution:** at the next close after the review (Lo & Remorov: a one-day delay beats immediate execution). Never on the announcement day.
- **Throughput:** at most about 3 full reviews per desk per run. A sale is never reviewed only as the funding leg of a buy (Akepanidtaworn's evidence on stretched attention).
- **Calibration:** score every review against a random-sell counterfactual over 3, 6 and 12 months. Revisit k, the clamp and the z threshold after about 50 reviews. The simulated noise trigger rate is roughly 2 per 20-name desk per year; if the live rate runs far above that, volatility clustering or the clamp floor is the cause.
- **Momentum desks (unchanged):** a single trailing stop on closes, scaled by volatility. Supported by Kaminski & Lo's serial-correlation case and Han, Zhou & Zhu's crash reduction.

**Gaps.**
- No study tests vol-scaled relative drawdown as a *review* trigger.
- No study tests pre-written kill criteria against returns.
- No study conditions "large negative earnings reaction" specifically on quality or value names over 1–3 years.
- All three should be measured on our own history before the numbers above are treated as more than starting points.
