# Research: building a mandate-driven universe and ranking funnel

Prepared 2026-11-07. Web research plus live checks against the project's own yfinance 0.2.65 / yfscreen 0.1.2 install and Yahoo's live screener. No code was changed.

How strong the evidence is, by tag:
- **[Strong]**: peer-reviewed and widely replicated, or checked live today.
- **[Moderate]**: a peer-reviewed paper or an official methodology document that has not been widely replicated.
- **[Weak]**: a practitioner write-up, a secondary summary, or a figure I could not check against the original.

---

## 0. Live checks on Yahoo (most decision-relevant; run today)

1. **The Yahoo screener silently returns 0 results for any industry name that contains " - ".** [Strong, observed 2026-11-07]
   - I queried `region=us AND industry=<name>` against Yahoo's screener endpoint (yfinance `screen()`).
   - Names without a dash work: `Tools & Accessories` → 33, `Insurance Brokers` → 30, `Specialty Business Services` → 153, `Medical Care Facilities` → 145, `Engineering & Construction` → 192, `Oil & Gas E&P` → 465.
   - Every dashed name returned **0**: `Insurance - Life`, `Insurance - Property & Casualty`, `Software - Application`, `Banks - Regional`, `REIT - Office`, `Utilities - Regulated Electric`, `Drug Manufacturers - General`.
   - I tried 13 spellings: em dash, en dash, no spaces, slug form (`insurance-life`), HTML entity, and others. All returned 0.
   - 34 of the 145 industries contain " - ". That covers **every insurance sub-industry except Insurance Brokers, both bank industries, all REITs, all regulated utilities, both software industries and both drug-manufacturer industries.** For an "insurers + healthcare providers" mandate, an industry-filtered screen therefore cannot return P&C, life, specialty or diversified insurers at all.
   - Workaround: screen by **sector** only (e.g. Financial Services returns 3,551 names, all regions). Then filter locally on `.info['industryKey']` / `['industry']`, which is populated correctly. Example: TRV → `industry='Insurance - Property & Casualty'`, `industryKey='insurance-property-casualty'`.

2. **The project's screener ANDs the sector group with the industry group.** [Strong, read in code]
   - `scripts/screener_provider.py` uses `yfscreen.create_query`. That puts each field's values into its own OR group and ANDs the groups together: (sector₁ OR sector₂…) AND (industry₁ OR …).
   - So an industry whose sector isn't listed is dropped, and an invalid industry name adds nothing, with no error.

3. **Industry names currently in desk configs that match nothing.** [Strong, checked against the live taxonomy]
   - I did not check which of these desks are active.
   - `trump`: `Oil & Gas`, `Banks`, `Autos`, `Coal` are not Yahoo industries.
   - `unloved-microcap-cash-cows`: `Drug Manufacturers—Specialty & Generic` uses the old em-dash spelling and is invalid.
   - `ai-picks-and-shovels`: `Utilities - Regulated Electric` and `REIT - Specialty` are valid names but are in the dashed set, so they return 0.

4. **Validation sources disagree.** [Strong]
   - yfinance 0.2.65 `EquityQuery` does **not** accept `industry` at all. Its valid equity EQ fields are `region`, `exchange`, `sector` and `peer_group` (`yfinance/const.py: EQUITY_SCREENER_EQ_MAP`). `EquityQuery('eq',['industry',…])` raises `ValueError: Invalid field`.
   - The project goes around this by using `yfscreen`, which does list `industry`.
   - yfscreen's bundled `data/industry.csv` has bugs:
     - The 14 Basic Materials industries are duplicated under Consumer Defensive and under Technology.
     - Tools & Accessories appears as the placeholder `FILTERLABEL_TOOLS_ACCESSORIES`.
   - Do not validate against yfscreen's list. Use yfinance's `SECTOR_INDUSTY_MAPPING` keys (the misspelling is in the source) or the live `yf.Sector(key).industries` display names. The full list is in section 2.
   - The live list I pulled is saved as JSON next to this file: `/private/tmp/claude-501/-Users-gregmclaughlin-MicroCapRebuilder/24bfc73f-0723-441a-8a7a-c325a0eedad4/scratchpad/redesign/yahoo_taxonomy.json`. It holds (key, display name) pairs per sector.

---

## 1. How professional managers build a universe and idea pipeline from a mandate

### 1a. Choosing an industry classification
- **GICS** (MSCI/S&P) assigns each company to one sub-industry by its principal business activity, measured mainly by revenue, with earnings and market perception as secondary inputs. It is reviewed annually. [Strong, official] ([MSCI GICS](https://www.msci.com/indexes/index-resources/gics))
  - It is proprietary and licensed, so you cannot get it free.
- **GICS beats SIC, NAICS and Fama-French on capital-markets tasks.** Bhojraj, Lee & Oler (2003, JAR) compared them on return co-movement, valuation multiples and growth. GICS's edge holds year after year and is largest among large firms. The other three schemes differ little from each other. [Moderate–Strong; the paper is classic, but its data predate 2003] ([RePEc](https://econpapers.repec.org/RePEc:bla:joares:v:41:y:2003:i:5:p:745-774))
- **Yahoo's taxonomy is Morningstar's Global Equity Classification Structure (2019 revision): 11 sectors, 55 industry groups, 145 industries.** Each stock maps to the single industry that best reflects its underlying business. [Strong: the counts match yfinance's 11/145 exactly] ([Morningstar GECS 2019 PDF](https://advisor.morningstar.com/Enterprise/VTC/MorningstarGlobalEquityClassStructure2019v3.pdf))
  - In quality it is roughly comparable to GICS. Like any single-label scheme, it cannot express "insurer that benefits from AI."
- **SIC from EDGAR** is free per company in `data.sec.gov/submissions/CIK##########.json`. I checked TRV live: `sic: 6331`, `sicDescription: Fire, Marine & Casualty Insurance`. Bulk `submissions.zip` and `companyfacts.zip` (XBRL fundamentals) are republished nightly, with no API key. [Strong] ([SEC API docs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces))
  - SIC is the weakest classification for return co-movement (Bhojraj et al.). Use it as a cross-check, not as the primary filter.
- **Text-based classification (Hoberg-Phillips TNIC).**
  - It builds firm-pair similarity from 10-K product descriptions and re-forms industries every year, so membership moves as a firm's product mix changes.
  - It is free to download from the [Hoberg-Phillips Data Library](https://hobergphillips.tuck.dartmouth.edu/), which covers roughly 1989–2023.
  - It comes in a TNIC-3 baseline (granularity similar to 3-digit SIC) and a preliminary doc2vec-based "ETNIC". [Strong as research; Moderate for practical use, because data lag about a year and the files are big]
  - Citation: Hoberg & Phillips (2016, JPE). See also the [NBER Reporter summary](https://www.nber.org/reporter/2022number4/using-computational-linguistics-identify-competitors-and-competitive-interactions).
- **Embeddings over business descriptions** reproduce GICS groupings. Nearby companies in embedding space also have correlated returns, and, unlike codes, embeddings let you *rank* similarity. [Moderate, arXiv/BlackRock] ([Vamvourellis et al. 2023](https://arxiv.org/pdf/2308.08031)) A sparse-autoencoder follow-up says its features capture fundamentals better than sector codes. [Weak–Moderate, preprint] ([arXiv 2412.02605](https://arxiv.org/abs/2412.02605))

**Takeaway:** use Yahoo (Morningstar) industries as a coarse, validated gate. A thematic mandate, especially "beneficiaries, not suppliers," cannot be expressed in any single-label code. It needs a separate exposure layer built from text.

### 1b. How index providers build thematic baskets
- **MSCI Thematic Relevance Score (2022 methodology).** [Strong, official] ([PDF](https://www.msci.com/indexes/documents/methodology/2_MSCI_Thematic_Relevance_Score_Methodology_20220519.pdf))
  - NLP generates theme phrases, refreshed every year.
  - *Direct* eligibility: at least one theme word appears in a company's business-segment names.
  - *Indirect* eligibility: at least two distinct theme words appear in its summary business description.
  - Score = (revenue from matched segments + discount factor × revenue from matched SIC codes) / total revenue.
  - A fallback covers companies that are "isolated" in a traditional industry: top quartile by keyword matches, with at least 5 unique keywords, gets a peer-average score.
  - Standard thematic indexes require a score of at least 25% ([Tech 125 example](https://www.msci.com/eqb/methodology/meth_docs/MSCI_USA_Tech_125.pdf)).
- **MSCI Strategy Explorer (newer).** An LLM checks each business-segment description against written in-scope and out-of-scope criteria for each sub-theme, over several passes. Exposure is the revenue share of matched segments. It replaces keyword scoring. [Moderate, product page] ([MSCI](https://www.msci.com/data-and-analytics/index-data/strategy-explorer))
  - **This is the closest public template for the desks: a mandate written as include and exclude criteria, judged by an LLM per company, then weighted by revenue share.**
- **Solactive ARTIS.** An NLP engine reads filings, news and business descriptions and produces a theme relevance score. Indexes apply a sector pre-filter, then ARTIS, then committee review. Weights combine market cap and relevance. [Weak–Moderate, press and product pages] ([Solactive ARTIS](https://solactive.com/artis/))
- **Morningstar Next-Gen AI.** It uses analyst-assigned thematic exposure scores (at least 1 to qualify), about 50 names, and ignores sector boundaries. [Moderate] ([Morningstar](https://indexes.morningstar.com/insights/index-ip/bltba8c6cf37b426198/next-generation-artificial-intelligence))
  - Morningstar's thematic method generally favors *producers* over downstream users. That is the opposite of the "beneficiaries over suppliers" mandate, so AI ETF holdings are the wrong seed list for that desk. [Weak: general document, not confirmed for this index]
- **Goldman Sachs "Phase 4" AI-productivity basket** is a direct public analogue to "beneficiaries over suppliers." It takes the top 25% of the Russell 1000 by labor cost as a share of revenue, combined with the share of wages exposed to automation. One write-up adds that firms must have mentioned AI efficiency on earnings calls, and that AI-infrastructure names are excluded. [Weak: press summaries; the original note was not found] ([Benzinga](https://www.benzinga.com/news/25/11/48901345/ai-trade-stocks-to-buy-2026-nvidia-profitability-capex-artificial-intelligence), [Bloomberg 2023](https://www.bloomberg.com/news/articles/2023-08-25/goldman-sachs-sees-long-term-ai-trade-reaching-far-beyond-nvidia))
- **Academic version of the same idea.** Eisfeldt, Schubert & Zhang build firm-level generative-AI exposure from task, occupation and firm-workforce data. After ChatGPT's release, high-exposure firms beat low-exposure firms by about 0.4% a day over the event window. The gains came mainly through labor substitution, with wide variation within industries. [Moderate, NBER WP] ([NBER w31222](https://www.nber.org/papers/w31222))
  - Within-industry variation is exactly why an industry filter alone cannot express this mandate.
  - Task-exposure scores come from Eloundou et al. (Science 2024) ([arXiv](https://arxiv.org/abs/2303.10130)). A critique says they measure the technical feasibility of 2023 LLMs and correlate strongly with cognitive task content. [Moderate] ([arXiv 2606.23633](https://arxiv.org/pdf/2606.23633))
- **Warning about seeding from ETF holdings.** Ben-David, Franzoni, Kim & Moussawi (RFS 2023): specialized/thematic ETFs lose about 30% risk-adjusted over their first five years. Their holdings are attention-grabbing, high-past-return, media-heavy stocks that later deflate. [Strong, RFS] ([RePEc](https://econpapers.repec.org/RePEc:oup:rfinst:v:36:y:2023:i:3:p:987-1042.), [NBER w28369](https://www.nber.org/papers/w28369))
  - Adding top ETF holdings with no mandate filter, then ranking by momentum, leans the universe toward exactly that profile.

### 1c. Keeping the universe tied to the thesis (practitioner pattern)
- Quality managers deliberately start from a small *investable universe* defined by mandate criteria. Fundsmith says it discards most of the market up front and keeps an investable list of about 65–75 companies, screened on sustained high return on operating capital, hard-to-replicate advantages and low leverage. [Weak–Moderate: interviews and fund reports] ([Morningstar interview](https://www.morningstar.co.uk/uk/news/127922/terry-smith-choose-quality-stocks-over-value-investing.aspx), [Fundsmith](https://www.fundsmith.co.uk/news/2024/5553-the-market-nzz-valuation-is-not-as-important-as-quality/))
- Long-horizon growth managers put every idea through a fixed question framework. Baillie Gifford LTGG's 10 questions ask, for example, whether sales can double in five years, what happens over ten years and beyond, and what the competitive advantage is. Their stated aim is "discovery rather than coverage." [Weak–Moderate, manager literature] ([Baillie Gifford](https://bailliegifford.com/literature-library/institutional-only-literature/philosophy-and-process/long-term-global-growth-philosophy-and-process))
- The common structure across MSCI, Solactive, Goldman and managers:
  1. Write explicit inclusion and exclusion criteria.
  2. Apply a coarse sector or industry pre-filter.
  3. Score per-company exposure from text, ideally revenue-weighted.
  4. Apply a minimum threshold (MSCI uses 25%).
  5. Re-run on a schedule (annual or quarterly) plus on events.
  6. Have a human or committee review edge cases.
- **Nobody ranks the theme universe on a generic momentum score before the thesis filter.**

---

## 2. Yahoo Finance sector and industry taxonomy (authoritative)

Source: yfinance 0.2.65 `yfinance/const.py` `SECTOR_INDUSTY_MAPPING` (keys), plus live `yf.Sector(key).industries` display names pulled 2026-11-07. That is 11 sectors and 145 industries, identical to Morningstar GECS 2019. In the original list, † marks names containing " - ", which **returned 0 results from the screener's `industry` filter today** (section 0); filter those locally on `.info['industryKey']`.

The † names are:
- Real Estate: all REITs, Real Estate - Development, Real Estate - Diversified
- Utilities: all six Utilities - …
- Consumer Defensive: Beverages - Brewers / Non-Alcoholic / Wineries & Distilleries
- Financial Services: Banks - Diversified/Regional, Insurance - Diversified/Life/Property & Casualty/Reinsurance/Specialty
- Healthcare: Drug Manufacturers - General / Specialty & Generic
- Technology: Software - Application / Infrastructure

The full list follows. Sector display name comes first, then the screener `sector` value (the key in parentheses).

- **Basic Materials** (`basic-materials`, 14): Agricultural Inputs; Aluminum; Building Materials; Chemicals; Coking Coal; Copper; Gold; Lumber & Wood Production; Other Industrial Metals & Mining; Other Precious Metals & Mining; Paper & Paper Products; Silver; Specialty Chemicals; Steel
- **Communication Services** (`communication-services`, 7): Advertising Agencies; Broadcasting; Electronic Gaming & Multimedia; Entertainment; Internet Content & Information; Publishing; Telecom Services
- **Consumer Cyclical** (`consumer-cyclical`, 23): Apparel Manufacturing; Apparel Retail; Auto & Truck Dealerships; Auto Manufacturers; Auto Parts; Department Stores; Footwear & Accessories; Furnishings, Fixtures & Appliances; Gambling; Home Improvement Retail; Internet Retail; Leisure; Lodging; Luxury Goods; Packaging & Containers; Personal Services; Recreational Vehicles; Residential Construction; Resorts & Casinos; Restaurants; Specialty Retail; Textile Manufacturing; Travel Services
- **Consumer Defensive** (`consumer-defensive`, 12): Beverages - Brewers; Beverages - Non-Alcoholic; Beverages - Wineries & Distilleries; Confectioners; Discount Stores; Education & Training Services; Farm Products; Food Distribution; Grocery Stores; Household & Personal Products; Packaged Foods; Tobacco
- **Energy** (`energy`, 8): Oil & Gas Drilling; Oil & Gas E&P; Oil & Gas Equipment & Services; Oil & Gas Integrated; Oil & Gas Midstream; Oil & Gas Refining & Marketing; Thermal Coal; Uranium
- **Financial Services** (`financial-services`, 15): Asset Management; Banks - Diversified; Banks - Regional; Capital Markets; Credit Services; Financial Conglomerates; Financial Data & Stock Exchanges; Insurance - Diversified; Insurance - Life; Insurance - Property & Casualty; Insurance - Reinsurance; Insurance - Specialty; Insurance Brokers; Mortgage Finance; Shell Companies
- **Healthcare** (`healthcare`, 11): Biotechnology; Diagnostics & Research; Drug Manufacturers - General; Drug Manufacturers - Specialty & Generic; Health Information Services; Healthcare Plans; Medical Care Facilities; Medical Devices; Medical Distribution; Medical Instruments & Supplies; Pharmaceutical Retailers
- **Industrials** (`industrials`, 25): Aerospace & Defense; Airlines; Airports & Air Services; Building Products & Equipment; Business Equipment & Supplies; Conglomerates; Consulting Services; Electrical Equipment & Parts; Engineering & Construction; Farm & Heavy Construction Machinery; Industrial Distribution; Infrastructure Operations; Integrated Freight & Logistics; Marine Shipping; Metal Fabrication; Pollution & Treatment Controls; Railroads; Rental & Leasing Services; Security & Protection Services; Specialty Business Services; Specialty Industrial Machinery; Staffing & Employment Services; Tools & Accessories; Trucking; Waste Management
- **Real Estate** (`real-estate`, 12): REIT - Diversified; REIT - Healthcare Facilities; REIT - Hotel & Motel; REIT - Industrial; REIT - Mortgage; REIT - Office; REIT - Residential; REIT - Retail; REIT - Specialty; Real Estate - Development; Real Estate - Diversified; Real Estate Services
- **Technology** (`technology`, 12): Communication Equipment; Computer Hardware; Consumer Electronics; Electronic Components; Electronics & Computer Distribution; Information Technology Services; Scientific & Technical Instruments; Semiconductor Equipment & Materials; Semiconductors; Software - Application; Software - Infrastructure; Solar
- **Utilities** (`utilities`, 6): Utilities - Diversified; Utilities - Independent Power Producers; Utilities - Regulated Electric; Utilities - Regulated Gas; Utilities - Regulated Water; Utilities - Renewable

Field names:
- Screener (Yahoo / yfscreen) uses `sector`, with display-name values such as `"Financial Services"`. It also takes `industry` with display-name values; dashed names fail.
  - Other equity EQ fields: `region` (e.g. `us`), `exchange` (US codes: ASE, BTS, CXI, NCM, NGM, NMS, NYQ, OEM, OQB, OQX, PCX, PNK, YHD) and `peer_group`.
  - `peer_group` is a separate, coarser, GICS-like list (e.g. "Insurance", "Banks", "Software & Services", "Traders & Distributors"). It works in the screener but its coverage looks partial; see open gaps.
- `.info` fields: `sector`, `sectorKey`, `industry`, `industryKey`, `industryDisp`, `longBusinessSummary`. TRV's summary is 1,645 characters; HCA's is 978.
- Numeric screener fields for quality/value tilts exist in `EQUITY_SCREENER_FIELDS`, for example:
  - `returnonequity.lasttwelvemonths`, `returnontotalcapital.lasttwelvemonths`
  - `grossprofitmargin.lasttwelvemonths`, `totaldebtequity.lasttwelvemonths`
  - `lastclosetevebit.lasttwelvemonths`, `peratio.lasttwelvemonths`
  - `leveredfreecashflow.lasttwelvemonths`, `altmanzscoreusingtheaveragestockinformationforaperiod.lasttwelvemonths`
  - `consecutive_years_of_dividend_growth_count`
- Older `.info` data and older configs used an em dash (`Software—Application`). Normalize `—`/`–` to ` - ` before comparing.

**Validation recipe:**
1. Build the allowed set from `yfinance.const.SECTOR_INDUSTY_MAPPING`, or cache `yf.Sector(k).industries` once.
2. Reject any configured name not in the set.
3. Send only non-dashed industries to the screener.
4. Treat dashed ones as a sector-level screen plus a local `industryKey` filter.
5. Have desk creation offer the LLM a pick-list from this set instead of free text.

---

## 3. What a mandate-aware ranking stage should look like

### Evidence on factors and their horizons
- **Profitability / quality**
  - Novy-Marx (2013, JFE): gross profits-to-assets predicts returns about as well as book-to-market, and it is a *growth-side* characteristic that hedges value. [Strong] ([RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:108:y:2013:i:1:p:1-28), [NBER WP](https://www.nber.org/papers/w15940))
  - Asness, Frazzini & Pedersen, "Quality Minus Junk" (RAS 2019): quality means profitability, growth, safety and payout. QMJ earns high risk-adjusted returns. The price of quality varies over time, and a cheap price of quality predicts higher QMJ returns. [Strong] ([SSRN](https://papers.ssrn.com/abstract=2312432))
  - Fama-French five-factor (JFE 2015): adding profitability (RMW) and investment (CMA) makes HML redundant in their US sample. [Strong, with mixed international replication] ([paper copy](https://r.jordan.im/download/investing/fama2015.pdf))
- **Value**
  - Lakonishok, Shleifer & Vishny (1994, JF): value works because investors extrapolate past growth too far, and the payoff plays out over several post-formation years. [Strong as a paper; I did not check the per-year table text] ([RePEc](https://econpapers.repec.org/RePEc:bla:jfinan:v:49:y:1994:i:5:p:1541-78))
  - Value and momentum correlate negatively (about −0.5 within asset classes), so combining them improves Sharpe ratios. [Strong] ([Asness, Moskowitz & Pedersen 2013](https://pages.stern.nyu.edu/~lpederse/papers/ValMomEverywhere.pdf))
- **Momentum**
  - Returns peak over 3–12 month formation and holding windows (Jegadeesh-Titman). Cumulative returns in months 13–60 after formation are *negative*: momentum partly reverses. [Strong] ([NBER w7159](https://www.nber.org/papers/w7159))
  - Momentum crashes in "panic" rebounds after market declines, when past losers carry betas above 3. [Strong] ([Daniel & Moskowitz 2016](https://www.nber.org/papers/w20439))
- **Low volatility / low beta**
  - Betting Against Beta (Frazzini & Pedersen 2014): a premium across 20 equity markets and other asset classes; US Sharpe ratio about 0.78 for 1926–2012. [Strong, with method critiques from Novy-Marx & Velikov] ([summary](https://alphaarchitect.com/betting-against-beta-bab-construction/))
- **How fast signals decay**
  - Flint & Vermaak (JPM 2021, 12 markets, 2002–2019) measure how long factor exposures persist. Value decays slowest, then low volatility, then quality. Momentum and investment decay fastest.
  - Their suggested rebalance intervals: Value 3–4 months, Momentum 3, Quality 4–5, Low Vol 5–6, Investment 1. [Moderate; numbers via secondary summary] ([Quantpedia summary](https://quantpedia.com/how-often-should-we-rebalance-equity-factor-portfolios/), [SSRN 3986499](https://papers.ssrn.com/abstract=3986499))
  - Note that this measures exposure turnover, not how long returns last. Momentum's *return* horizon is 3–12 months with later reversal. Value and profitability premia play out over years.
- **Turnover and cost**
  - Novy-Marx & Velikov (RFS 2016): anomalies with under 50% one-sided monthly turnover mostly survive trading costs, while few higher-turnover strategies do. Size, value and profitability have the most capacity. A buy/hold band (keep holdings you would not actively buy) is the most effective simple cost fix. [Strong] ([NBER w20721](https://www.nber.org/papers/w20721))
- **Microcaps and decay**
  - Hou, Xue & Zhang (RFS 2020): with microcaps controlled via NYSE breakpoints and value weighting, 65% of 452 anomalies fail at t=1.96, and 82% at t=2.78. Value, momentum, investment and profitability replicate better than most. Microcaps are about 60% of stocks but about 3% of market cap. [Strong] ([NBER w23394](https://www.nber.org/papers/w23394))
  - McLean & Pontiff (JF 2016): predictor returns are 26% lower out-of-sample and 58% lower after publication. [Strong] ([paper](https://www.gwern.net/doc/economics/2016-mclean.pdf))

### Implications for the design
1. **The ranking weights should come from the mandate's horizon, not a single global default.**
   - A 3–5 year quality/value mandate should rank mostly on:
     - profitability and quality: gross profitability or ROIC, margin stability, low leverage or accruals
     - value: EV/EBIT, FCF yield
     - investment: low asset growth
   - Low-volatility can serve as a safety sleeve.
   - Momentum should be at most a timing or risk tie-breaker. Momentum is a 3–12 month signal that partly reverses by months 13–60, so a momentum-heavy rank fights a 3–5 year thesis.
   - A momentum mandate does the reverse, but should still pair momentum with value or quality, because of the negative correlation and crash risk.
2. **Rank only after the mandate gate.** Rank within the mandate universe, preferably within each industry or sub-theme bucket so one industry's factor profile does not take over the list. Do not rank the global pool and then hope the top 50 fit.
3. **Match refresh cadence to signal speed.** Quality/value desks need a quarterly re-rank plus a hold band. Momentum desks need monthly re-ranks.
4. **Be sceptical of factor efficacy in microcaps.** Most anomalies weaken there, and the project's own memory notes that momentum inverted across the whole fleet in 2026.

---

## 4. Giving the LLM the whole mandate-filtered universe instead of a top 50

### Evidence on the pieces
- **Batch, pointwise mandate-fit classification is the industry pattern.** MSCI Strategy Explorer judges each segment description against in-scope and out-of-scope criteria with an LLM, over several passes. BlackRock's Thematic Robot combines LLM knowledge with earnings-call text, and a PM corrects the output. [Moderate] ([MSCI](https://www.msci.com/data-and-analytics/index-data/strategy-explorer), [BlackRock](https://www.blackrock.com/us/financial-professionals/insights/ai-investing))
- **Accuracy of text-based classification.** On 34,338 company descriptions labeled with GICS, fine-tuned or zero-shot transformer classifiers reach a sector-level F1 of about 0.80–0.81. ChatGPT-generated descriptions did worse. [Moderate] ([Rizinski et al.](https://arxiv.org/abs/2305.01028))
  - Expect roughly 80%-level agreement at coarse levels, so build in a human or second-pass check for borderline cases.
- **Embeddings work well for retrieval and similarity.** They reproduce GICS and track return correlation (Vamvourellis et al.). THEME (CIKM 2025) retrieves thematic stock candidates from a theme query using contrastive stock embeddings. [Moderate] ([arXiv 2508.16936](https://arxiv.org/pdf/2508.16936v2.pdf))
  - Embeddings are cheap enough to cover the whole universe. Use them to *recall* candidates, and an LLM to *judge* fit.
- **Long lists hurt LLM attention.** Accuracy follows a U-shape, and items in the middle of a long context are used worst ("Lost in the Middle"). [Strong] ([TACL](https://arxiv.org/abs/2307.03172))
  - Listwise LLM reranking works best in windows of about 20 items with sliding overlap (RankGPT, EMNLP 2023 Outstanding Paper). [Strong] ([arXiv 2304.09542](https://arxiv.org/pdf/2304.09542))
  - So a 1,000-card prompt is a weaker design than "screen everyone, then show the PM a grouped, fit-filtered set."
- **Look-ahead bias.** An LLM's training-data knowledge of a company inflates backtested "skill." One test estimates memorization substantially amplifies apparent return-prediction power. [Moderate, preprint] ([arXiv 2512.23847](https://arxiv.org/pdf/2512.23847))
  - Judge fit only from supplied text (`longBusinessSummary`, 10-K Item 1), and don't treat backtests of LLM mandate-fit as clean.
- **Cost.** Anthropic's Message Batches API gives 50% off all tokens. Batches hold up to 100,000 requests or 256 MB, and most finish within an hour, 24 hours at most. Batch and prompt-caching discounts stack, though cache hits in batches are best-effort (30–98%). Batch prices today: Haiku 5.5 $0.05 in / $0.25 out per MTok (prompts under 100K tokens), Sonnet 5.5 $1 / $5. [Strong, official docs fetched 2026-11-07] ([Batch docs](https://platform.claude.com/docs/en/build-with-claude/batch-processing))
  - Worked estimate for 5,000 names, each request carrying about 800 cached mandate tokens, about 350 tokens of business summary plus fundamentals, and about 60 output tokens. That is roughly 5.75M input and 0.3M output tokens.
  - Haiku 5.5 batch ≈ $0.36 per desk per full pass. Sonnet 5.5 batch ≈ $7. Caching lowers both.
  - Cost is negligible. The real constraint is the quality of the fit judgement.

### Recommended funnel (synthesis)
1. **Coarse gate (free, deterministic):** the mandate becomes a validated list of Yahoo sectors and industries, chosen from the section 2 list. Run a sector-level screen, then filter locally on `industryKey`. Add cap, liquidity and listing filters. Cross-check with EDGAR SIC. Drop the ETF-holdings source unless the holdings pass the same gate.
2. **Recall (cheap):** embed `longBusinessSummary` (or 10-K Item 1 from EDGAR) for the whole bar universe once a quarter. Pull the nearest neighbours of the mandate text and of the desk's seed tickers, so off-taxonomy names (an insurer that is really a services firm) get in.
3. **Fit judgement (cheap model, batch):** write the mandate as explicit include and exclude criteria, as MSCI does. For a beneficiaries-not-suppliers mandate, exclude: "sells AI chips, cloud, data centres or AI software."
   - Per company, have the model return fit 0–3, sub-theme tag, a one-line reason and the evidence span.
   - Cache the result by (ticker, description hash, mandate hash) and re-run only when either changes.
   - Optionally add a revenue-share estimate from segment data (XBRL `companyfacts`), which mirrors MSCI's 25% threshold.
4. **Mandate-aware rank within the fit set:** horizon-appropriate factor weights (section 3), ranked within each sub-theme bucket, with a hold band.
5. **PM view:**
   - Show the PM *every* name that passes fit, as compact one-line cards: ticker | sub-theme | fit | one-line thesis tag | 4–6 mandate-relevant numbers (ROIC, GP/A, EV/EBIT, net debt/EBITDA, revenue growth, 12m return). That is about 40–60 tokens each, so 300 names come to about 15k tokens.
   - Group cards by sub-theme and order within groups by the mandate rank.
   - If the fit set is very large, run windowed, RankGPT-style shortlisting per group rather than cutting to a global top 50.

### Open evidence gaps
- I found no public head-to-head study measuring LLM accuracy against analyst labels for "AI beneficiary" judgements. Calibrate locally: hand-label about 100 names per desk and measure agreement before relying on it.
- I probed `peer_group` after writing the above. It does work as a screener route (US + peer_group, observed 2026-11-07): Insurance 150 results (CB, PGR…), Banks 368, Software & Services 462, Utilities 177, Real Estate 349.
  - These counts look low for full-market coverage, and the names resemble ESG-ratings peer groups. I have not confirmed the source, so `peer_group` may cover only rated firms.
  - The sector screen plus local `industryKey` filter remains the complete route. Use `peer_group` only as a supplement.
- I could not read the original Goldman Phase 4 note or the Flint & Vermaak half-life tables. Those figures come from summaries.
