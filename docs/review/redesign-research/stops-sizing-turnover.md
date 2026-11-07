# Stops, sizing, turnover and regime filters: evidence review for a horizon-aware desk design

Prepared 2026-11-07. Web research only; no code was read or changed.

Strength-of-evidence key:
- **Strong**: peer-reviewed, long sample, replicated or net of costs.
- **Moderate**: peer-reviewed but gross of costs, one sample, or many parameters tested.
- **Weak**: practitioner or vendor data, a student thesis, an unaudited backtest, or theory with no direct test.

Most of the numbers below come from abstracts and well-known summaries (CXO Advisory, Alpha Architect). One paper (Antón, Cohen & Polk) was read in full. A figure that might differ between versions of a paper is flagged.

---

## 0. The arithmetic that frames everything (my own calculation, not from a paper)

Take a stock with no drift and annualised volatility σ. The chance that it touches a stop b% below entry within T years is roughly 2·N(−ln(1/(1−b)) / (σ√T)).

| σ (annual) | Stop | Within 3 months | Within 1 year |
|---|---|---|---|
| 35% (a calm small cap) | 6% | ~72% | ~86% |
| 50% (a typical microcap) | 6% | ~80% | ~90% |
| 50% | 15% | ~52% | ~74% |
| 50% | 25% | ~25% | ~57% |

A 6–8% stop on a microcap is therefore not a thesis-break detector. It is a near-certain event inside one review cycle, whether or not anything has changed. With **tightest-of-four** logic, the noisiest component always sets the line. A 3–5-year value desk will see most of its book flagged within a quarter, for reasons that are mostly noise.

---

## 1. Stop-losses: when they help and when they hurt

### 1.1 Theory: stops only add return when returns are serially correlated
- **Kaminski & Lo (2014), "When do stop-loss rules stop losses?"**, *J. Financial Markets* 18:234–254. [MIT open access](https://dspace.mit.edu/bitstream/handle/1721.1/114876/Lo_When%20Do%20Stop-Loss.pdf) · [RePEc](https://econpapers.repec.org/RePEc:eee:finmar:v:18:y:2014:i:c:p:234-254)
  - Under a random walk, a stop-loss always lowers expected return. The "stopping premium" is negative.
  - Stops add return only with momentum (positive serial correlation) or persistent regime-switching.
  - Stops always cut variance, because the position sits in a safer asset part of the time.
  - Empirically, the rule was applied to a **broad index portfolio** (index futures, daily data), not single stocks. "At longer sampling frequencies" some policies raised return and cut volatility.
  - The earlier working paper (US equities, 1950–2004, monthly, bonds as the safe asset) found stops added 50–100 bp/month *during stop-out periods*. That is a conditional figure, not an annual one.
  - **Strength: strong for theory, moderate for evidence.** The evidence is index-level and backward-looking.
- **Lo & Remorov (2017), "Stop-loss strategies with serial correlation, regime switching, and transaction costs"**, *J. Financial Markets* 34:1–15. [MIT DSpace](https://dspace.mit.edu/handle/1721.1/107017) · [CXO summary](https://www.cxoadvisory.com/equity-premium/stop-losses-on-stock-positions-in-depth)
  - Single US stocks, 1964–2014, with **actual bid-ask spreads**. Simulations assume a 0.2% half-spread.
  - **Tight stops significantly lower returns versus buy-and-hold, mainly because of trading costs.** Wide stops do better but still trail on raw return.
  - Wide stops checked over **10-day** windows give roughly buy-and-hold risk-adjusted returns. They consistently cut maximum drawdown and improve skew.
  - A one-day execution delay helps, especially for tight stops, because prices revert within the day.
  - Key mechanism: single-stock autocorrelation was positive in the first half of the sample and **significantly negative in the second half**. Recent decades are hostile to tight stops.
  - Regime-switching makes wide stops attractive only when bear-regime volatility is high and **regime switches are infrequent**.
  - Caveats: costs exclude market impact and fees, and many parameter combinations were tested.
  - **Strength: strong.** Net of costs, single stocks, long sample.

### 1.2 Empirical work on single stocks
- **Dai, Marshall, Nguyen & Visaltanachoti (2021), "Risk reduction using trailing stop-loss rules"**, *Int'l Review of Finance* 21(4):1334–1352. [RePEc](https://econpapers.repec.org/RePEc:bla:irvfin:v:21:y:2021:i:4:p:1334-1352) · [CXO summary](https://www.cxoadvisory.com/technical-trading/trailing-stop-loss-effectiveness-for-stocks)
  - 25,997 US stocks including delisted ones, 1926–2016. Trailing stops of 1%, 5%, 10% and 20%, with exit and re-entry at the next day's close.
  - Mean returns are lower than buy-and-hold. Total and downside risk are lower, most of all in **declining markets**.
  - **After transaction costs, the downside-risk benefit disappears for stops tighter than 10%.** Stops of 10–20% stay useful.
  - Stops work best for stocks that eventually delisted, and for volatile, liquid, low book-to-market (expensive or growth) stocks.
  - Caveats:
    - Costs are higher during the declines when stops fire.
    - Deep stops fire together in crashes, so a multi-stock book ends up mostly in cash.
    - Delisted stocks drive much of the benefit, and they are identified in-sample.
  - **Strength: strong.** This is the best direct evidence on stop width.
- **Lei & Li (2009), "The value of stop loss strategies"**, *Financial Services Review* 18(1). [Journal page](https://openjournals.libs.uga.edu/fsr/article/view/4933)
  - NYSE/AMEX stocks, 1970–2005, random buy dates, fixed and trailing stops, historical plus simulated paths.
  - Stops **neither reduce nor increase losses** versus buy-and-hold. Their value is mainly lower risk (standard deviation).
  - **Strength: moderate.**
- **Snorrason & Yusupov (2009)**, Lund master's thesis, OMX Stockholm 30, 1998–2009, quarterly holding periods. [LUP](https://lup.lub.lu.se/student-papers/search/publication/1474565)
  - 15–20% trailing stops did best. **5% was the only level below buy-and-hold.**
  - **Strength: weak.** Student thesis, short sample with two crashes, large-cap only, no costs.
- **Clare, Seaton, Smith & Thomas (2013), "Breaking into the blackbox"**, *J. Asset Management* 14(3). [City open access](https://openaccess.city.ac.uk/17842/8/BLACKBOX%20%20%20SSRN-id2126476.pdf)
  - S&P 500 index, not single stocks.
  - Popular stop rules add no value. **Monthly decisions beat daily ones**, because overtrading eats returns.
  - The best "stop" was simply a change in the trend signal itself.
  - **Strength: moderate.** Index-level.
- **Morningstar Canada "Quant Concepts"**: a 15-holding value model, 2002–2019. Adding a 15% stop cut annualised return from 12.2% to 11.3%. [link](https://www.morningstar.ca/ca/news/198392/quant-concepts-cutting-your-losses.aspx)
  - **Strength: weak.** One backtest. It is the only value-specific test I found.

### 1.3 Momentum is the case where stops are best supported
- **Han, Zhou & Zhu (2016), "Taming momentum crashes: a simple stop-loss strategy"**, SSRN 2407199. [CXO summary](https://www.cxoadvisory.com/technical-trading/stop-losses-to-avoid-stock-momentum-crashes/) · [Alpha Architect](https://alphaarchitect.com/2016/08/taming-the-momentum-roller-coaster-fact-or-fiction/)
  - US stocks 1926–2013. Monthly decile momentum with a 10/15/20% stop from the formation price, checked daily.
  - Equal-weighted worst month improves from −49.8% to about −11%. Average return and Sharpe roughly double (Sharpe 0.17 to 0.40 at a 15% stop).
  - Caveats:
    - **Gross of costs.** Turnover rises (winner side 39% to 49%), and fills in stop-out conditions are costly for illiquid names.
    - Much of the gain comes from the **short-loser leg** and a handful of crash months.
    - Parameter-snooping risk.
  - **Strength: moderate.** Stops fit momentum theory (positive autocorrelation) but are unproven net of costs. They are less relevant to long-only books, since much of the benefit sits on the short side.

### 1.4 Value and fundamental books: stops are mostly a cost
- No peer-reviewed study tests stops on value or quality books specifically. The indirect evidence points one way:
  - Stops pay only with positive autocorrelation (Kaminski & Lo). Short-horizon single-stock returns now mean-revert (Lo & Remorov). Value is a mean-reversion bet.
  - Stops add the most for **low book-to-market** (expensive) stocks (Dai et al.), which is the opposite of a value book.
  - The biggest long-run winners have huge drawdowns along the way. Mauboussin & Callahan (2025), "Drawdowns and recoveries" ([Eaton Vance PDF](https://www.eatonvance.com/content/dam/im/assets/publication/thought-leadership/consilient-observer/article_drawdownsandrecoveries.pdf)): 6,500 US stocks, 1985–2024. About 93% fell 50% or more at some point. The top 20 compounders averaged roughly a 72% maximum drawdown (secondary figure). More than half never regained their prior high.
  - Bessembinder (2018, *JFE*): about 4% of stocks account for all net US wealth creation since 1926. [ASU summary](https://news.wpcarey.asu.edu/20180917-do-stocks-outperform-treasury-bills) A tight stop systematically cuts the right tail that pays for the whole strategy.
- **"Doubling down"** (Rhinesmith, Harvard working paper, 1990–2013). [Alpha Architect](https://alphaarchitect.com/2014/11/does-doubling-down-work/)
  - Positions that hedge-fund managers **add to after a drawdown** earned 5–15% a year in risk-adjusted outperformance over 6–9 months.
  - This is not explained by short-term reversal or by best-idea size. Managers usually avoid doing it because of career risk.
  - **Strength: moderate.** Unpublished, but it directly contradicts "price drop means sell" for fundamental managers.

### 1.5 Volatility-scaled (ATR) stops
- There is **no rigorous head-to-head study** of ATR versus fixed-percentage stops on single stocks. Practitioner tests are mixed, and ATR adds parameters, so overfitting risk goes up. **Strength: weak.**
- The principle is still sound. Any price trigger should be scaled to the stock's own volatility and to the review horizon (σ√T). Otherwise the trigger rate varies wildly across names.
- The one credible practitioner implementation (below) uses **relative-return volatility**, not ATR.

### 1.6 What long-horizon managers actually do instead
- **Eastspring Investments (2025), "Stop-loss for alpha protection".** [link](https://www.eastspring.com/insights/deep-dives/stop-loss-for-alpha-protection)
  - The trigger is the stock's **active return versus the market**, scaled by its own rolling active volatility. It fires a **thesis review**, not a sale.
  - The team may cut, exit, hold, or **add**.
  - Asia ex-Japan, one year after the trigger: 65% hit rate (the stock kept underperforming). Median −10% relative, **mean +6%**, interquartile range −32% to +17%.
  - In other words, the flag finds more losers than winners, but the winners it would have sold make the average roughly neutral. Hence "review, don't auto-sell".
  - **Strength: weak to moderate.** Period and sample size not disclosed.
- **Sell rules in practice** (Aleph Blog commentary). [link](https://alephblog.com/?p=6848)
  - A typical blend: review at −20% from cost, presumptive sale near −30%, a time limit (for example no appreciation in 3 years), and sale on thesis invalidation or valuation. Studies of fund sell rules show little difference between "sell on deterioration" and "sell when down from cost".
  - **Strength: weak.**
- **Pod-shop drawdown limits** (multi-manager hedge funds). [Wall Street Oasis thread](https://www.wallstreetoasis.com/forum/hedge-fund/multi-manager-risk-limits) · [Substack](https://youngandcalculated.substack.com/p/risk-management-inside-a-pod-how)
  - The hard limits are on the **PM's whole book** (about 5% drawdown halves capital, 7.5–10% ends the mandate), not on single positions.
  - Single positions are managed by risk budget and relative stops set per strategy.
  - **Strength: weak** (industry lore), but consistent across sources.
- **Behavioural evidence on why sell triggers need structure**
  - **Akepanidtaworn, Di Mascio, Imas & Schmidt (2023), "Selling fast and buying slow"**, *J. Finance* 78:3055–3098. [NBER w29076](https://www.nber.org/papers/w29076)
    - 783 institutional portfolios, 2000–2016. Buys show clear skill. **Sells underperform even random selling.**
    - The cause is attention: managers spend their effort on buys. Sales of extreme performers, where attention is high, were fine.
    - **Strength: strong.**
  - **Essentia Analytics** (vendor data, about 10,000 position episodes, 43 portfolios, 14 years). [Institutional Investor](https://www.institutionalinvestor.com/article/b1hxzwxndzj7rc/Active-Equity-Managers-Actually-Do-Generate-Alpha-Here-s-How-They-Squander-It)
    - Alpha is front-loaded and decays with position age. The top quartile held about 133 business days versus 257 on average. The proposed fix is **time-based "is the thesis still live?" alerts**.
    - **Strength: weak to moderate.**

---

## 2. Position sizing for concentrated discretionary books

### 2.1 Conviction weighting
- **Antón, Cohen & Polk, "Best Ideas"** (April 2021 draft; earlier Cohen, Polk & Silli 2010). [LSE PDF](https://personal.lse.ac.uk/polk/research/BestIdeas.pdf) (read in full)
  - US mutual funds 1983–2018, plus hedge funds. A "best idea" is the holding with the **largest overweight, scaled by idiosyncratic volatility** (an implied information ratio), not simply the largest raw weight.
  - Best ideas beat the market and the rest of the portfolio by **2.8–4.5% a year**. Six-factor alpha is about 35–37 bp/month (t about 3.3), and the gain does not reverse later.
  - **The rest of the portfolio shows no significant alpha.** Cohen has said that past the 3rd to 5th idea, returns look like the market.
  - Effects are strongest in illiquid, growth and momentum stocks. Holdings-based, so gross of trading costs.
  - **Strength: strong** for "conviction picks outperform". Weaker for "so concentrate harder": the paper argues managers over-diversify for business reasons, but does not test a live concentrated fund.
- **Concentration and active share**
  - Kacperczyk, Sialm & Zheng (2005, *J. Finance*): funds with above-median industry concentration earned about 1.58%/yr before expenses and 0.33%/yr after. [NBER](https://www.nber.org/papers/w10770.pdf)
  - Cremers & Petajisto (2009): the highest-active-share funds beat their benchmarks. [Yale PDF](https://depot.som.yale.edu/icf/papers/fileuploads/2370/original/06-14.pdf)
  - Yeung et al. (2012): concentrated versions of the same funds' preferences beat diversified versions. [RePEc](https://econpapers.repec.org/RePEc:uts:pwcwps:18)
  - **Strength: moderate.** Later samples show smaller effects.

### 2.2 But discretionary sizing often destroys value
- **Inalytics** (752 institutional portfolios, 2024). [press release](https://www.mrm-london.com/whats-happening/press/research-process-stock-picking-the-dominant-source-of-alpha-in-88-of-institutional-portfolios-finds-new-research-by-inalytics/) · [Institutional Investor](https://www.institutionalinvestor.com/article/b1xp73qfbp3lnf/In-Active-Management-Alpha-Comes-Down-to-One-Thing)
  - Stock selection is the dominant source of alpha (about 383 bp/yr for skilled managers). **Sizing averaged −11 bp.** Only 46% of managers had positive sizing alpha.
- **Alpha Theory** (about 200 client funds, 2012–2025; vendor of sizing software). [2025 review](https://www.alphatheory.com/blog/alpha-theory-2025-year-in-review-position-sizing-as-a-persistent-edge)
  - **Equal-weighting clients' own picks beat their actual sizing by about 1.6–1.7%/yr.** Rules-based sizing from price targets times conviction beat actual sizing by about 4.3%/yr (a hypothetical rebuild).
- **Strength: weak to moderate.** Vendor data, but two independent datasets agree in direction: selection skill is common, sizing skill is rare, and **rule-based sizing beats discretionary sizing**.

### 2.3 Kelly, fractional Kelly and estimation error
- MacLean, Thorp & Ziemba (2010), "Good and bad properties of the Kelly criterion", *Quantitative Finance*. [Berkeley PDF](https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf)
  - Full Kelly maximises long-run growth but is very risky over short horizons.
  - **Errors in the mean dominate** the input-error impact, means : variances : covariances at about 100:3:1 for a log-utility (Kelly) investor, per the Chopra–Ziemba work they cite.
  - Fractional Kelly (half or less) is the standard defence.
  - **Strength: strong** (theory and simulation).
- DeMiguel, Garlappi & Uppal (2009, *RFS*). [LBS](https://london.edu/faculty-and-research/academic-research/o/optimal-versus-naive-diversification-how-inefficient-is-the-1n-portfolio-strategy-p7805)
  - Optimised mean-variance weights do not reliably beat 1/N out of sample. With realistic parameters, centuries of data would be needed.
  - **Strength: strong.**
- Implication: an LLM's "conviction" is a noisy estimate of expected return. Size off it with a **heavily shrunk** tilt around equal weight, about quarter- to half-Kelly in spirit, not by free-form allocation.

### 2.4 Volatility and risk scaling
- **Barroso & Santa-Clara (2015), "Momentum has its moments"**, *JFE* 116:111–120. [RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:116:y:2015:i:1:p:111-120)
  - Scaling momentum exposure to a volatility target nearly doubles its Sharpe ratio and largely removes crashes. Applied at factor level.
  - **Strength: strong** for momentum. It holds up out of sample.
- **Moreira & Muir (2017), "Volatility-managed portfolios"**, *J. Finance*. [NBER](https://www.nber.org/papers/w22208)
  - Cutting exposure when recent variance is high produces in-sample alpha across many factors.
- **Cederburg, O'Doherty, Wang & Yan (2020)**, *JFE* 138:95–117. [Lehigh PDF](https://www.lehigh.edu/~xuy219/research/COWY.pdf)
  - Across 103 strategies, **volatility management does not systematically win out of sample**. Momentum, ROE and betting-against-beta were the exceptions.
- **Strength:** volatility-scaled exposure is well supported for momentum and weak for value or the market as a whole. At position level, risk-parity-style sizing (smaller positions in more volatile names) is mainly a **risk-equalisation** tool. That is sensible, but do not expect it to add return.

### 2.5 Number of positions in a concentrated book
- **Campbell, Lettau, Malkiel & Xu (2001, *J. Finance*)**: rising idiosyncratic volatility has increased the number of stocks needed to diversify. [NBER](https://www.nber.org/papers/w7590.pdf)
  - Textbook figures: about 20 stocks cut single-stock risk from about 49% to about 20%, at large-cap volatilities.
  - Microcaps have far higher idiosyncratic volatility, so **15–25 microcaps still carry a lot of stock-specific risk**.
- **Bessembinder skew**: the fewer the names, the more likely the book misses the few big winners and trails the median, even with zero skill.
- Antón, Cohen & Polk: alpha concentrates in the top few names per manager. **The tension**: concentrate enough that the best ideas matter, but not so much that the right-tail lottery is lost. For a fleet, the fleet-level number of names is what matters for aggregate risk.

---

## 3. Holding period, turnover and how often to re-evaluate

- **Trading costs are large and mostly hidden**
  - Edelen, Evans & Kadlec (2013, *FAJ*): 1,758 US equity funds, 1995–2006. Trading costs averaged **1.44%/yr**, more than the 1.19% expense ratio, and were strongly negatively related to performance. [CFA Institute](https://rpc.cfainstitute.org/research/financial-analysts-journal/2013/shedding-light-on-invisible-costs-trading-costs-and-mutual-fundperformance)
  - Carhart (1997): roughly 0.95% of trade value lost per trade. [RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:52:y:1997:i:1:p:57-82)
  - Microcap spreads are often 1–5%, so each round trip costs about one full spread plus market impact.
  - **Strength: strong.**
- **Novy-Marx & Velikov (2016, *RFS*)**: anomalies with one-sided monthly turnover **below about 50%** mostly survive costs; few above it do. A buy/hold band (no-trade zone) is the most effective cost fix. [PDF](https://mysimon.rochester.edu/novy-marx/research/ToAatTC.pdf)
  - **Strength: strong.**
- **Overtrading**
  - Barber & Odean (2000): the highest-turnover households earned 11.4% versus the market's 17.9% (1991–1996), with similar gross returns, so costs explain the gap. [Berkeley](https://faculty.haas.berkeley.edu/odean/papers/returns/Returns.html)
  - Clare et al. (index level): monthly decisions beat daily ones.
  - Lo & Remorov: 10-day checks beat daily checks.
  - **Strength: strong.**
- **Counterpoint: skilled trading pays**
  - Pástor, Stambaugh & Taylor (2017, *J. Finance*): a fund performs better in periods when it trades *more than usual* (about +0.65%/yr per one standard deviation of turnover), especially small, high-fee funds. The cross-sectional relation disappears without fund fixed effects. [NBER](https://www.nber.org/papers/w20700)
  - Lesson: trading in response to *opportunities* is fine. Trading in response to *noise flags* is not.
- **Patience**
  - Cremers & Pareek (2016, *JFE*, "Patient capital outperformance"): among high-active-share funds, **only those with holding durations of 2 years or more outperform** (about +2.3%/yr net in the top group). Frequent traders underperform regardless of active share. [Alpha Architect](https://alphaarchitect.com/2015/04/is-passive-perfect-high-active-share-long-term-investing-works-better/)
  - **Strength: strong to moderate.** Later samples show smaller effects.
- **How quickly alpha decays**
  - Di Mascio, Lines & Naik (2017, "Alpha decay"): the alpha on institutional trades accrues over about **12 months**, while the average holding period is about 2.2 years. [PDF](https://www.top1000funds.com/wp-content/uploads/2021/05/SSRN-id2580551.pdf)
  - Essentia: alpha is front-loaded within about 6 months.
  - **Strength: moderate.**
- **Review frequency and behaviour**
  - Myopic loss aversion: Benartzi & Thaler (1995); Gneezy & Potters (1997); Gneezy, Kapteyn & Potters (2003, *J. Finance*). More frequent evaluation makes agents less willing to hold risky, positive-expected-value assets. [Gneezy PDF](https://Rady.ucsd.edu/_files/faculty-research/uri-gneezy/evaluation-periods.pdf)
  - An AI shown "stop breached" every day faces the machine version of the same framing.
  - **Strength: strong in the lab; it carries over to an LLM only by analogy.**
- **Implied review cadences**
  - Momentum: a 10-day to monthly risk check.
  - Long-horizon fundamental: a quarterly, earnings-driven thesis review, plus an explicit "has the alpha run out?" check at about 6–12 months.
  - Hold the book in between unless something fundamental changes.

---

## 4. Market-regime filters on single-stock long books

- **Momentum and market state (the strongest regime result)**
  - Cooper, Gutierrez & Hameed (2004, *J. Finance*), US 1929–1995: momentum earns 0.93%/month after a 3-year *up* market and −0.37% (not significant) after a *down* market. [Typeset](https://typeset.io/pdf/market-states-and-momentum-4wtc7g4rqv.pdf) Not universal: reversed in China, mixed in Spain.
  - Daniel & Moskowitz (2016, *JFE*), "Momentum crashes": crashes happen in "panic states" (after market declines, when volatility is high) as **past losers rebound**. A dynamic strategy that scales exposure on forecast mean and variance roughly doubles the Sharpe ratio. [NBER](https://www.nber.org/papers/w20439)
  - **Strength: strong.** A momentum desk should reduce exposure after bear markets with high volatility, which is *cutting gross*, not tightening stops.
- **Trend filters (200-day or 10-month)**
  - Faber (2007; 2018 out-of-sample update): at **asset-class or index level**, drawdowns fall sharply but returns are about the same. [Swedroe](https://www.etf.com/sections/index-investor-corner/swedroe-why-financial-trends-persist)
  - Zakamulin (2014–2017): after removing look-ahead bias and charging realistic costs (50 bp one-way), the best moving-average timing rule barely beats buy-and-hold; out-of-sample gains are uneven and many signals are false in both bull and bear markets. [J. Asset Mgmt](https://link.springer.com/article/10.1057/jam.2014.25)
  - **Strength: moderate.** Helps drawdowns, not reliably returns, and has data-mining risk.
- **Moving-average timing on single stocks**
  - Han, Yang & Zhou (2013, *JFQA*): moving-average timing on volatility-sorted portfolios works best in high-volatility stocks. [Cambridge](https://resolve.cambridge.org/core/journals/journal-of-financial-and-quantitative-analysis/article/new-anomaly-the-crosssectional-profitability-of-technical-analysis/B9E41049F2E55B4F274D46E72ECA8E29)
  - Lim, Wang & Yao (2018, *JBF*): time-series momentum exists in individual US stocks (1927–2017), conditional on market state. [Lancaster](https://eprints.lancs.ac.uk/id/eprint/128366)
  - Both are gross of costs. Supports trend-aware exits for **momentum-style desks**.
- **Tightening stops in bear regimes: no direct evidence**
  - The theory (Kaminski & Lo; Lo & Remorov) says it helps only if bear regimes are persistent, high-volatility and rarely switch.
  - Practical problems:
    1. Costs and spreads widen exactly when the stops fire (Dai et al.; Lo & Remorov).
    2. Stops fire together, so the book jumps to cash near the bottom.
    3. The best days cluster inside bear markets and below the 200-day average: all 10 of the S&P 500's best days fell in recessions. [Wells Fargo](https://www.wellsfargo.com/investment-institute/sr-perils-time-volatile-markets) · [Irrelevant Investor](https://www.theirrelevantinvestor.com/p/miss-worst-days-miss-best-days)
    4. Value and beaten-down stocks lead rebounds (the Daniel & Moskowitz loser-rebound mechanism). A value book that tightens stops in a bear market sells the stocks most likely to lead the rebound.
  - **Strength of the case *for* regime-tightened stops on value desks: weak.**

---

## 5. Data-mining and sample cautions

- Almost every stop-loss success (Han, Zhou & Zhu; Dai et al.'s gross results; Snorrason & Yusupov) is **gross of costs**, and draws much of its benefit from a few crashes (1932, 2001, 2008–09) or from delisting avoidance.
- Studies with realistic costs (Lo & Remorov; Dai et al. net; Zakamulin) find tight stops lose.
- Many studies test grids of thresholds and re-entry rules and report the best one. Discount the headline numbers by roughly half.
- Single-stock autocorrelation turned negative in recent decades (Lo & Remorov), which hurts tight stops in exactly the period that matters.
- Best Ideas, active share and concentration are holdings-based or fund-level results. Survivorship and later-sample shrinkage apply: Cremers & Pareek's later estimate is about 1% versus the original 2%+.
- Vendor evidence (Alpha Theory, Inalytics, Essentia, Eastspring) is directionally useful but not independently audited.
- Microcap results are hit hardest by costs: spreads of 1–5%, and stop-outs happen when liquidity is thinnest.

---

## 6. What this implies for a horizon-aware design

**1. Make stop width a function of desk horizon and style, not a fleet-wide tightest-of.** Taking the minimum of four stops guarantees the noisiest one governs.
   - **Short-horizon momentum desks (2-day to a few weeks)**: price stops are justified, since momentum and positive autocorrelation are the one setting where theory and evidence agree.
     - Width of at least 10%, or volatility-scaled to about 2–3σ over the holding horizon.
     - Checked on a close or multi-day basis, not intraday; one-day delayed execution helps.
     - Trailing stops beat fixed ones here.
   - **Long-horizon value and fundamental desks (1–5 years)**: drop mechanical price stops, or set them at about 25–35% from entry as a catastrophe or delisting guard only. Replace them with:
     - (a) A **thesis-break review** triggered by *fundamental* events: earnings or guidance miss, a kill criterion written down at entry, balance-sheet deterioration, corporate action.
     - (b) A **relative-return, volatility-scaled review flag** in the Eastspring style: active return versus benchmark or sector below −k·σ_active·√T. Calibrate k so it fires on about 10–20% of positions per quarter, not about 80%.
     - (c) A **time-based review** at fixed cadences (each earnings report or quarter), plus an "is the alpha spent?" check at about 6–12 months (alpha-decay evidence).
     - The review outcome must be allowed to be **hold or add**, not only sell (doubling-down evidence; Eastspring outcomes).
   - Middle-horizon desks interpolate between the two.

**2. Decouple sizing from stop distance on long-horizon desks.** Under a max-loss-at-stop rule, an artificially tight stop *allows a bigger position*, and widening the stop to sensible levels will *shrink* allowed sizes. Use loss-at-stop sizing on momentum desks, where the stop is real. On fundamental desks, size by:
   - (i) target weight times a shrunk conviction tilt,
   - (ii) a volatility cap: each name's contribution to desk volatility at or below X, so volatile microcaps get smaller weights,
   - (iii) a max position %.

**3. Use conviction weighting, but keep it rule-based and shrunk.** Best-ideas evidence says the top few names carry the alpha. Inalytics and Alpha Theory say discretionary sizing usually subtracts value, and equal-weighting a manager's own picks beat their sizing. Practical form:
   - Equal weight plus a bounded tilt (for example 0.5× to 2× base) mapped from a small set of conviction tiers.
   - Conviction expressed relative to risk (the Best Ideas definition: tilt scaled by idiosyncratic volatility).
   - About half-Kelly or less in spirit.
   - Do not let the AI choose arbitrary weights.

**4. Treat number of positions as a fleet-level and desk-level risk choice.** Concentrated desks (about 10–20 names) are defensible because of where alpha sits. With microcap idiosyncratic volatility and Bessembinder skew, expect wide outcome dispersion. Aggregate risk is diversified across desks, not within one.

**5. Budget turnover explicitly.**
   - Use a no-trade band (Novy-Marx & Velikov) so marginal rebalances don't trade.
   - Track realised cost per desk using effective spread at fill.
   - Make long-horizon desks pay a visible cost hurdle for every sale. The Cremers & Pareek result (patient, active books win; fast, active ones don't) is the target behaviour.

**6. Frame breach flags carefully for the AI.** Akepanidtaworn et al. show sell decisions are where attention fails. Myopic-loss-aversion evidence shows frequent loss feedback biases toward exiting risky, positive-expected-value positions. A flag should state facts and the desk's horizon ("down 9% versus entry; that is 0.6σ over the 3-year horizon; thesis kill criteria: X, Y; none triggered"), and should not imply a sell recommendation.

**7. Regime: change exposure, not stop tightness, and only where evidence supports it.**
   - Momentum desks: reduce gross or new buys after market drawdowns with high volatility (Cooper, Gutierrez & Hameed; Daniel & Moskowitz), and volatility-target momentum exposure (Barroso & Santa-Clara).
   - Value and long-horizon desks: no regime-tightened stops. The evidence says whipsaw, spread widening and missing the rebound outweigh the drawdown benefit. If anything, bear regimes are when these desks should be able to deploy.
   - Any regime overlay belongs at **desk gross-exposure level** (like pod-shop book-level drawdown limits), not as per-position stops.

**8. Validate before switching.** The strongest claim here is negative: tight single-stock stops lose net of costs. The positive claims (thesis-review triggers, conviction tilts) rest on weaker evidence. The system's own history could settle the main question: for every past breach on a long-horizon desk, compare the next 3, 6 and 12-month relative return of positions that were held versus sold, with costs. Run that before and after any change.
