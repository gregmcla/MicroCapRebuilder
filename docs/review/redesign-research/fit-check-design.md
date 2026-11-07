# Research 2: LLM mandate fit-check for a desk's industry universe

Date: 2026-11-07. Web research only; no code changed.
Question: can a Haiku-class model read each company's business text and return in / out / unsure, with a one-line reason, against a plain-language mandate? And how should that be fed, calibrated, priced and re-run?

How strong each source is: **Strong** means peer-reviewed or official documentation. **Moderate** means a widely cited working paper or a primary vendor document. **Weak** means secondary press, a vendor blog, or a summary I could not check against the original. Statements marked **Judgement** are mine and have no source behind them.

---

## 1. How accurate is LLM zero-shot company classification?

### What the evidence shows

| Finding | Source | Strength |
|---|---|---|
| Embeddings of 10-K Item 1 text from 2,590 Russell 3000 filings (FY2022) recover the **GICS sector at about 0.90 accuracy** once fine-tuned (0.82 to 0.84 off the shelf, including GPT and PaLM embeddings). **GICS industry, 66 classes: 0.79 fine-tuned, 0.65 to 0.67 off the shelf.** Accuracy drops by roughly 10 to 15 points per level of finer granularity. | Vamvourellis et al., [Company Similarity using LLMs, arXiv 2308.08031](https://arxiv.org/html/2308.08031v1) | Moderate (arXiv, BlackRock authors) |
| The same paper finds **multi-business firms are the main source of disagreement**: Amazon spreads 36% Consumer Discretionary, 21% IT, 19% Industrials. Some firms such as 908 Devices and Varex sit nearer another sector's text cluster than their own GICS code. On return co-movement, nearest text peers beat GICS (correlation 0.47 against 0.36 for sector and 0.41 for industry). | same | Moderate |
| BERT-style classifiers on business descriptions reach about 88% over 13 broad industries. | [MDPI Information 15/2/89](https://www.mdpi.com/2078-2489/15/2/89); [MDPI 15/2/77](https://www.mdpi.com/2078-2489/15/2/77) | Weak to moderate |
| Zero-shot GPT-4 on general annotation tasks: across **27 social-science tasks, 9 had precision or recall below 0.5**. Performance depends heavily on the task. The **consistency** of repeated labels correlates with correctness. | Pangakis, Wolken, Fasching, [arXiv 2306.00176](https://arxiv.org/abs/2306.00176) | Moderate (widely cited) |
| ChatGPT zero-shot beat MTurk workers by about 25 points on relevance, stance and frame tasks. Its intercoder agreement was 91 to 97%, against 79% for trained annotators. | Gilardi, Alizadeh, Kubli, [PNAS 2023](https://arxiv.org/abs/2303.15056) | Strong (PNAS), but simple tasks |
| On real **codebooks** (complex concept definitions), small open models scored as low as **19% F1 zero-shot**. Instruction tuning on the codebook improved them substantially. Following the definitions, not reading the text, is where models fail. | Halterman & Keith, [Codebook LLMs, Political Analysis](https://arxiv.org/abs/2407.10747) | Strong |
| GPT-4 exposure labels under a written rubric matched human labels about as well as humans matched each other at the task level, **after the prompt was tuned against a sample of the authors' own labels**. | Eloundou et al., [GPTs are GPTs](https://arxiv.org/abs/2303.10130) | Moderate to strong |
| Fine-grained hierarchical labels perform much worse zero-shot (GPT-4 about 30% on a paper taxonomy). Short, context-poor text such as bank transaction strings scored about 60%. | [arXiv 2402.10409](https://arxiv.org/pdf/2402.10409); [arXiv 2508.05425](https://arxiv.org/pdf/2508.05425) | Weak (adjacent domains) |

I found **no published benchmark of an LLM judging a thesis** such as "captures value from AI adoption" against human labels. The nearest are theme-retrieval papers, for example [THEME, CIKM 2025](https://arxiv.org/html/2508.16936v1), which reports precision@k on retrieval but uses no human gold labels. The vendor theme engines from [Schwab](https://www.schwab.com/learn/story/schwabs-thematic-research-approach), [BlackRock](https://www.blackrock.com/us/individual/literature/whitepaper/tomorrows-themes-today.pdf) and [Bigdata.com](https://bigdata.com/blog/building-thematic-investment-baskets-with-generative-ai) publish no precision figures. **Plan on measuring your own accuracy.**

### Agreement rates to expect (Judgement, built from the numbers above)
- **Industry membership** ("is this an insurer, distributor, home-services or skilled-trades firm, a healthcare provider, a professional-services firm?"): 85 to 95% agreement with a careful human. This is GICS-sector-level difficulty.
- **Thesis fit** ("will it capture disproportionate value from AI adoption, as a beneficiary rather than a supplier?"): materially lower, perhaps 65 to 80%. Expect wide disagreement on the boundary, because humans disagree there too.

### Failure modes, with evidence

1. **Conglomerates and multi-segment firms.** A single label hides a mix of businesses ([2308.08031](https://arxiv.org/html/2308.08031v1)). For this mandate: a distributor with a software arm, an insurer with a large asset manager, or an industrial with a services division.
2. **Hype words and AI-washing.** AI talk on earnings calls rose without matching AI hiring, and AI "walk" (resume-based AI skills) predicts later patents while AI "talk" does not ([Li, AI Washing, 2025](https://bpb-us-e2.wpmucdn.com/sites.utdallas.edu/dist/8/1090/files/2025/09/AI_Washing_Boyuan_Li.pdf); [CLS Blue Sky summary](https://clsbluesky.law.columbia.edu/2025/03/03/how-accurate-are-corporate-ai-disclosures/?amp=1)). Moderate. A classifier that rewards the word "AI" in a description will over-select washers and suppliers. The mandate explicitly disfavors suppliers.
3. **Prior knowledge from the name ("distraction").** GPT-3.5's general knowledge of a company *hurt* its reading of the text in front of it. Anonymized inputs outperformed ([Glasserman & Lin, arXiv 2309.17322](https://arxiv.org/abs/2309.17322)). Moderate. A model shown a well-known ticker may answer from reputation rather than from the description.
4. **Vague or boilerplate descriptions.** Short, generic text degrades accuracy ([transaction-string study](https://arxiv.org/pdf/2508.05425)). Weak, by analogy. Insurer and bank 10-K Item 1 sections are dominated by regulatory boilerplate. Yahoo summaries of micro-caps are often a single sentence.
5. **Codebook drift.** Models answer the question they think was asked rather than the definition given ([Halterman & Keith](https://arxiv.org/abs/2407.10747)). A mandate that mixes industries with a thesis invites the model to grade only the easier half.
6. **Beneficiary versus disrupted (specific to this mandate).** Labor-intensity screens pick names that may be **disrupted** rather than helped. Goldman's 2025 labor-exposure screen surfaced H&R Block, Robert Half, Cognizant, EPAM and IQVIA ([Business Insider via AOL, 2025-11-18](https://www.aol.com/articles/goldman-sachs-pinpoints-5-stocks-101501986.html)). Staffing and IT services sell the very labor that AI substitutes. Goldman reportedly runs a separate "AI disruption" basket and excludes its names from the beneficiary screen ([secondary summary](https://www.congress.net/goldman-sachs-identifies-20-stocks-set-to-capture-ai-productivity-gains-as-corporate-adoption-widens/)). Weak source, sound logic. The mandate names "professional services", so the rubric must separate cost-side benefit from revenue-side substitution.

---

## 2. Which text gives the best signal, and how do you get it?

| Source | Signal quality | Access and cost | Notes |
|---|---|---|---|
| **Yahoo `longBusinessSummary`** (via yfinance) | Low to medium. One paragraph, third-party written, sometimes stale. Thin for micro-caps. | Free but unofficial scraping, subject to Yahoo's terms; can break or throttle. | Fine for industry membership on most names. Weak for the thesis. **Judgement.** |
| **Morningstar description** | Similar to Yahoo | No free API | Not worth pursuing. |
| **10-K Item 1 (Business)** | **Best general-purpose text.** It is the input in the GICS-recovery study above (0.90 sector). It is also the basis of Hoberg-Phillips text-based industries ([data library](https://hobergphillips.tuck.dartmouth.edu/)). It describes products, customers, segments, competition and **human capital** (headcount, a required disclosure since 2020), all of which matter for labor intensity. | Free from EDGAR. | Long: often 5k to 30k tokens. Truncate to the first ~6k tokens plus the human-capital subsection (**Judgement**). US domestic filers only. Foreign filers use 20-F Item 4. |
| **XBRL segment revenue** | Strong for the *mix* question (what share of revenue sits in qualifying businesses) | **The companyfacts and frames APIs carry only facts that "apply to the entire filing entity"** ([SEC API page](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)). Dimensional segment facts are therefore **not** in them. Segment data sits in the **Financial Statement and Notes data sets**, as `segments` axis=member strings ([SEC FSN docs](https://www.sec.gov/dera/data/financial-statement-and-notes-data-set); [field definitions PDF](https://www.sec.gov/files/aqfsn_1.pdf)), or comes from parsing each filing's XBRL (for example [edgartools dimension handling](https://edgartools.readthedocs.io/en/latest/xbrl/concepts/dimension-handling/)). | Member names are company-specific, such as "HomeServicesMember", so mapping them still needs an LLM or a human. Worth having for conglomerates only. **Judgement.** |
| **companyfacts (non-dimensional)** | Useful *numeric* features: Revenues, SG&A (`SellingGeneralAndAdministrativeExpense`), cost of revenue, and sometimes `LaborAndRelatedExpense` | Free, one call per company, or the nightly `companyfacts.zip` bulk file ([SEC](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)) | Tag coverage varies by filer. Many firms do not tag labor cost. |
| **Earnings-call transcripts** | Best for *what management says it is doing with AI* now. Also the most exposed to AI-washing ([Li 2025](https://bpb-us-e2.wpmucdn.com/sites.utdallas.edu/dist/8/1090/files/2025/09/AI_Washing_Boyuan_Li.pdf)). | **No reliable free source.** The SEC does not host them. Seeking Alpha and FMP are paid. | Goldman's 2025 screen required AI-for-productivity mentions on the last two calls ([OnInvest summary of Goldman/CNBC, 2025-11-20](https://en.oninvest.com/article/goldman-banks-and-traditional-companies-will-be-the-beneficiaries-of-the-next-phase-of-the-ai-boom)). Weak. Skip at first; consider later as an "adoption evidence" field, not as the fit input. |
| **SEC submissions JSON** | Free **SIC code** and description, former names, tickers | `data.sec.gov/submissions/CIK##########.json`, no key | A cheap deterministic first pass for industry membership. SIC is coarse and sometimes stale. |

### EDGAR mechanics (Strong, official)
- **Limits:** "Current max request rate: 10 requests/second." You must "declare your user agent in request headers", for example `MCR Research admin@yourdomain`. No API key is needed ([Accessing EDGAR Data](https://www.sec.gov/edgar/searchedgar/accessing-edgar-data.htm); [EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)). A missing User-Agent leads to 403s and temporary IP blocks (weak, third-party reports). Budget about 8 requests/second. edgartools defaults to 9 ([edgartools config](https://edgartools.readthedocs.io/en/latest/configuration/)).
- **Freshness:** the JSON APIs update in near real time. The bulk zips are rebuilt nightly at about 3 a.m. ET.
- **Getting Item 1 reliably:** use `edgartools`. Call `set_identity("Name email")`, then `Company(t).get_filings(form="10-K").latest().obj()`, then `tenk.business` or `tenk["Item 1"]` ([docs](https://edgartools.readthedocs.io/en/stable/concepts/data-objects/)). Property names vary by version, so pin the version. Guard against two common failures: table-of-contents capture (a very short Item 1), and "Item 1" bleeding into 1A. Reject anything under ~300 words and fall back to the Yahoo summary, flagged in the output. **Judgement.**
- **Full-text search** (`efts.sec.gov/LATEST/search-index`) is undocumented, covers 2001 onward, and caps out at 10,000 hits ([third-party notes](https://apify.com/scrupulous_waterbird_m4w/sec-edgar-full-text-search.md)). Weak. You do not need it for this job.
- **Fetch budget:** 3,000 companies × about 3 requests (submissions, filing index, document) ≈ 9,000 requests ≈ 20 minutes at 8 requests/second. Cache by accession number. **Judgement.**

---

## 3. Measuring "benefits from AI adoption" concretely

### Exposure measures

| Measure | What it captures | Data | Evidence it predicts anything | Strength |
|---|---|---|---|---|
| **Eisfeldt, Schubert, Taska, Zhang: firm GenAI workforce exposure** | Occupation-level GenAI task exposure, weighted by the firm's occupation mix (from Lightcast postings) | **Free download** of firm scores keyed by **GVKEY**, plus data-asset scores, at [artificialminushuman.com](https://artificialminushuman.com/). Assessed March 2023. "Research and educational purposes." | An Artificial-Minus-Human portfolio earned about **5% in the two weeks after ChatGPT** (about 0.4% a day), stronger where firms hold data assets. The channel is **labor substitution**: postings −8% and wages −0.6% per SD post-ChatGPT ([J. Finance, 2026](https://onlinelibrary.wiley.com/doi/10.1111/jofi.70089); [NBER w31222](https://www.nber.org/system/files/working_papers/w31222/w31222.pdf)). | Strong for the **event window**. I found **no published persistence test for 2024 to 2026**. |
| **Felten-Raj-Seamans AIOE / AIIE, language-modeling version** | Ability-based exposure by occupation, industry (AIIE) and county | Free (paper appendices and GitHub) | Most-exposed industries: **legal services and securities/investments**. Exposure is positively correlated with wages ([arXiv 2303.01157](https://arxiv.org/pdf/2303.01157)). This is an exposure map, not a returns test. | Moderate |
| **Webb (2020), patent-task overlap** | Pre-GenAI AI patents mapped to job tasks | SSRN appendix | AI is aimed at **high-skill** tasks, unlike robots and software ([SSRN 3482150](https://papers.ssrn.com/abstract=3482150)). Exposure is not adoption ([Brookings](https://www.brookings.edu/articles/what-jobs-are-affected-by-ai/)). | Moderate; dated |
| **Eloundou et al. "GPTs are GPTs"** | Task exposure under a rubric labelled by humans and GPT-4 | Free | Rubric method; no returns test ([arXiv 2303.10130](https://arxiv.org/abs/2303.10130)) | Moderate |
| **Goldman "AI productivity beneficiaries" basket** | Top quartile of the Russell 1000 by share of wage bill exposed × labor cost/sales. The 2025 version also requires AI-productivity mentions on calls. | Proprietary | **Returned 16% from Dec 2023 to Nov 2025, against 23% for the equal-weight S&P 500** ([OnInvest, Goldman/CNBC note 2025-11-19](https://en.oninvest.com/article/goldman-banks-and-traditional-companies-will-be-the-beneficiaries-of-the-next-phase-of-the-ai-boom)). Goldman says earnings are running ahead of prices. | Weak (secondary), but it is the only live post-consensus record I found, and it is **negative so far** |
| **Job-posting AI hiring (firm level)** | Actual adoption ("walk") | Firm-level data is **paid** (Lightcast, Revelio, LinkUp). Free data is aggregate only: [Indeed Hiring Lab AI tracker, CC-BY, GitHub](https://github.com/hiring-lab/ai-tracker) by country and sector; [Census BTOS](https://census.gov/library/stories/2026/05/ai-use-businesses.html) AI use by sector (about 18% of firms, Nov 2025 to Jan 2026; Information sector highest; question wording changed Nov 2025). | AI-skill hiring predicts **sales, employment and valuation growth via product innovation** (2010 to 2018 data) ([Babina et al., JFE 2024](https://alexxihe.github.io/jfe.pdf)). AI "walk" beats AI "talk" ([Li 2025](https://bpb-us-e2.wpmucdn.com/sites.utdallas.edu/dist/8/1090/files/2025/09/AI_Washing_Boyuan_Li.pdf)). | Strong (JFE) for pre-GenAI growth; no free firm-level source |
| **SG&A / revenue, labor cost / revenue** | The size of the addressable cost pool | Free from companyfacts | Adopters are bigger and more profitable (a selection effect, not causal) ([Bank of Finland conference paper](https://www.suomenpankki.fi/globalassets/bof/fi/ajankohtaista/tapahtumat/kalenteri/rice_sra2026.pdf)). Among S&P 500 firms, the deepest adopters show a margin "J-curve" via SG&A/COGS, which weakens with sector-year fixed effects ([arXiv 2607.08920](https://arxiv.org/html/2607.08920v1)). | Weak to moderate. **No causal evidence that high SG&A predicts AI margin gains.** |

### Before vs after consensus (2023 onward)
- **Before consensus, event window (Nov to Dec 2022):** labor-exposed firms rose on the ChatGPT news. Strong evidence ([Eisfeldt et al.](https://onlinelibrary.wiley.com/doi/10.1111/jofi.70089)). That was a repricing, and **a repricing is not a recurring premium**.
- **After consensus:**
  - The one published live labor-intensity basket lagged equal-weight by about 7 points over roughly two years (weak source).
  - Danish administrative data show **precisely zero effects of chatbots on earnings or hours**, confidence intervals ruling out effects above 1%, and time savings of about 3% ([Humlum & Vestergaard, NBER w33777](https://bfi.uchicago.edu/wp-content/uploads/2025/04/BFI_WP_2025-56-3.pdf)). Strong.
  - Fed research finds AI-related valuation gains that do not show up in productivity ([FEDS 2025-011](https://www.federalreserve.gov/econres/feds/files/2025011pap.pdf)). Moderate.
  - A 2026 working paper finds a positive long-short return for *AI-consumption* exposure, measured by token usage, not labor ([Borri, Liu, Tsyvinski, arXiv 2606.30583](https://arxiv.org/abs/2606.30583)). Weak to moderate; unrefereed; the pre/post split is not visible in the abstract.
- **Net (Judgement):** labor exposure is a defensible **definition** of "could benefit". It is **not** proven to predict returns or margins after 2023. A further reason, also my judgement: in competitive industries, cost savings tend to pass through to customers. The mandate's "disproportionate" value capture therefore needs a **pricing-power / moat** condition: fragmented customers, regulated pricing, scale, or switching costs. The fit check should label *fit to the mandate as written*, not predict returns. Return efficacy belongs in the system's existing factor-efficacy machinery.

---

## 4. Calibration process

### How many hand labels?
The operator already reviews the eligible list. That makes **precision a census, not a sample**, for "in" names: every false "in" gets seen. The real blind spot is **recall**: good companies silently marked "out".

Wilson 95% intervals (computed):

| Labels | Observed rate 80% | Observed rate 90% |
|---|---|---|
| 30 | 63–91% | 74–97% |
| 50 | 67–89% | 79–96% |
| 100 | 71–87% | 83–95% |
| 200 | 74–85% | 85–93% |

"Zero misses found in n random 'out' names" bounds the miss rate (95% upper limit) at 7.1% for n=50, 3.7% for n=100, 1.9% for n=200. **On a 2,700-name "out" pile, a 3.7% bound still allows about 100 missed companies.** Random sampling of the "out" pile is therefore too weak on its own.

Ways to stretch the labels:
- **Stratify and enrich.** Sample the "out" pile heavily near the boundary: names the second model or a rerun put "in" or "unsure", names whose SIC is in a mandate industry, and names with high labor-cost or SG&A share. Then reweight by stratum size to estimate overall recall. This is standard stratified estimation. The principled version is "active testing" with importance weights, which stays unbiased ([Kossen et al., ICML 2021](https://proceedings.mlr.press/v139/kossen21a.html)). Strong.
- **Prediction-powered inference** turns a small gold set plus the model's labels on everything into valid confidence intervals for quantities such as "share of the universe that fits" ([Angelopoulos et al., Science 2023](https://arxiv.org/abs/2301.09633); [PPI++](https://arxiv.org/abs/2311.01453)). Strong. It is useful if you ever report fleet-level fit rates.
- **Practical numbers (Judgement):** a **dev set of 60 to 80** hand labels for writing the prompt: 25 clear in, 25 clear out, the rest hard cases. Then a **locked test set of about 100**, stratified (about 40 drawn from model-"in", about 60 from model-"out", with the boundary over-sampled). That gives roughly ±8 to 10 points on recall and precision, enough to tell 70% from 90%. For a ~300-name universe this is about a third of the list. For 3,000 names, the same 100 plus enrichment still works.

### Two models and disagreement review
- An ensemble of diverse LLMs and prompts that disagree with the human label finds **real label errors**: above 95% ensemble confidence, over two-thirds of the "errors" were human mistakes ([Are LLMs Better than Reported?, EMNLP 2025](https://arxiv.org/html/2410.18889v2)). Moderate to strong. Run your own labels through the same check.
- Pangakis et al. show that **label consistency across runs predicts correctness** ([2306.00176](https://arxiv.org/abs/2306.00176)). Gilardi shows that lower temperature raised consistency. **Note:** current Claude models reject non-default `temperature`/`top_p`, so consistency must come from **different models or different prompt orderings**, not sampling settings (skill docs; Haiku 5.5 sampling parameters return a 400).
- Caution: ensemble disagreement did **not** predict genuinely ambiguous items in one 2026 study (AUC 0.47) ([NeurIPS 2026 abstract](https://neurips.cc/virtual/2026/178216)). Weak. Disagreement shows where to look; it does not prove a case is ambiguous.
- **Design (Judgement):** pass 1 runs Haiku on everything. Pass 2 runs a stronger model on everything. At batch prices this costs dollars, so you do not need to limit pass 2 to the "unsure" names (see §5). The operator reviews (a) the eligible list, as planned, (b) every disagreement, and (c) a 20-name random draw from "agreed out" each run as a tripwire.

### Prompt design that improves agreement
- **A written codebook beats a bare mandate.** Models fail at following definitions, not at reading text ([Halterman & Keith](https://arxiv.org/abs/2407.10747)). Eloundou et al. reached human-level agreement only by **tuning the rubric against a labelled sample** ([2303.10130](https://arxiv.org/abs/2303.10130)). Strong.
- **Examples near the boundary.** Gilardi's failures came from the lack of examples for an edge case. Anthropic's classification guide uses explicit category definitions, reasoning before the label, and evaluation on accuracy and cost per item ([Ticket routing guide](https://docs.anthropic.com/en/docs/about-claude/use-case-guides/ticket-routing)). Moderate.
- **Decompose the mandate.** Ask separate sub-questions (industry match; AI role: user vs supplier vs disrupted; cost pool; pricing power) and derive in/out/unsure *by rule* from the answers. This turns a holistic judgement into checkable parts and makes the reason line auditable. Judgement, consistent with the codebook findings.
- **Anonymize the company name** in the text: replace the name and ticker with "the Company" ([Glasserman & Lin](https://arxiv.org/abs/2309.17322)). Moderate.
- **Penalize AI vocabulary explicitly.** Instruct that the model must judge the business itself, and that mentions of "AI" or "machine learning" in the description are not evidence of benefit ([AI-washing literature](https://bpb-us-e2.wpmucdn.com/sites.utdallas.edu/dist/8/1090/files/2025/09/AI_Washing_Boyuan_Li.pdf)). Moderate.

---

## 5. Costs and batching (official Anthropic docs, fetched 2026-11-07)

- **Haiku 5.5** (prompts up to 100k tokens): input $0.10, 5-minute cache write $0.125, 1-hour cache write $0.20, cache hit $0.01, output $0.50 per MTok. Above 100k tokens, prices are 5× higher. **Batch: $0.05 input / $0.25 output.** Sonnet 5.5 batch: $1 / $5. Opus 5.5 batch: $2 / $10. Caching and batch discounts stack ([Pricing](https://platform.claude.com/docs/en/about-claude/pricing)).
- **Batches:** up to 100,000 requests or 256 MB per batch. "Most batches completing within 1 hour"; batches expire after 24 hours; results are kept 29 days. Batches cannot use `stream`, `fallbacks`, or `max_tokens: 0`. Cache hits inside a batch are "best-effort", typically 30 to 98%. The docs recommend the **1-hour cache TTL** for batches with shared context ([Batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)). Batches are not ZDR-eligible (29-day retention).
- **Caching:** minimum cacheable prefix is **512 tokens on Haiku 5.5** (4,096 on Haiku 4.5). At most 4 breakpoints. Caches are isolated per workspace. A cache hit requires a byte-identical prefix ([Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)).
- **Haiku 5.5 behavior:** adaptive thinking is on by default and billed as output. Set `output_config.effort` (`low` for this job). Non-default sampling parameters and prefill return a 400. Use structured outputs (`output_config.format`) for the JSON schema (skill reference).

**Worked cost estimate (Judgement, using the prices above).** Assume a cached prefix of about 2,500 tokens (mandate, codebook, examples), 6,000 tokens of company text, and about 400 output tokens including thinking.
- **3,000 companies, Haiku 5.5 batch:** input ≈ 3,000 × 6k × $0.05/M ≈ $0.90; prefix ≈ $0.04 cached or $0.38 uncached; output ≈ 1.2M × $0.25/M ≈ $0.30. **About $1.25 to $1.60 per full run.**
- **The same with Sonnet 5.5 as the second rater:** about $25. **With Opus 5.5:** about $50.
- **A 300-name desk:** cents with Haiku, about $2.50 with Sonnet.

**Implication:** cost does not constrain this job; label quality and EDGAR fetch time do. Caching saves cents here. Use it, since it is free to add, but don't design around it. The Haiku-only plan is a choice, not a necessity. A stronger model as second rater on every name is affordable.

---

## Recommended fit-check design

### Inputs (per company, cached by CIK + 10-K accession + mandate version)
1. **SIC code and description** from the submissions JSON. Free and deterministic; used as a prior and for stratifying samples. [Evidence: SEC API]
2. **10-K Item 1 text** via edgartools: the first ~6k tokens plus the "Human Capital" subsection, with the company name and ticker replaced by "the Company". Fallback: Yahoo summary, with `text_source: "yahoo"` and an automatic downgrade from "in" to "unsure" if the text is under ~150 words. [Evidence: 2308.08031 Item-1 accuracy; Glasserman & Lin anonymization. Length cut and downgrade rule: Judgement]
3. **Numeric context line** from companyfacts: revenue, SG&A/revenue, gross margin, and employee count if tagged. Given as facts, not as a verdict. [Judgement; SG&A is not proven predictive]
4. **Optional (phase 2):** segment-revenue mix from the Financial Statement and Notes data sets, for multi-segment filers only. [Evidence: SEC API dimensional exclusion; conglomerate failure mode]

### Prompt structure (one static, cached prefix; company block last)
1. **Role and task:** "You are applying a written investment mandate to one company. Judge the business as described, not its reputation."
2. **Mandate text**, verbatim and versioned.
3. **Codebook** with sub-questions:
   - Q1 industry match: which named group (insurer / home services and skilled trades / healthcare provider / distributor / professional services / none).
   - Q2 AI role: *user/adopter* / *supplier of AI* (chips, models, data centers, AI software sold as product) / *revenue disrupted by AI* (sells labor or information work that AI substitutes: staffing, BPO, IT services, tax prep, content) / *neutral*.
   - Q3 cost pool: is labor or SG&A a large share of costs?
   - Q4 capture: can it keep savings (pricing power, regulated pricing, scale, fragmented customers), or will competition pass them through?
   [Evidence: codebook findings; Goldman disruption split; pass-through logic is Judgement]
4. **Decision rule:** **in** = Q1 matches AND Q2 is user AND Q4 is not "passes through". **out** = Q1 none OR Q2 is supplier OR Q2 is disrupted with no offset. **unsure** = anything else, or text insufficient. [Judgement; derives the label mechanically from auditable parts]
5. **Anti-hype rule:** "The words AI or machine learning in the description are not evidence of benefit." [Evidence: AI-washing papers]
6. **6 to 10 worked examples** from the dev set, at least half of them boundary cases (an insurer with a big asset manager; a staffing firm; an HVAC roll-up; a distributor selling AI servers). [Evidence: Gilardi edge-case failure; Eloundou tuned rubric]
7. **Company block:** SIC, numbers, anonymized text.

### Output schema (structured outputs, enforced)
```json
{
  "industry_group": "insurer|home_services_trades|healthcare_provider|distributor|professional_services|none",
  "ai_role": "adopter|supplier|disrupted|neutral",
  "labor_cost_pool": "high|medium|low|unknown",
  "value_capture": "keeps|passes_through|unclear",
  "verdict": "in|out|unsure",
  "reason": "<= 25 words, must cite something from the text",
  "evidence_quote": "<= 20 words copied from the text",
  "text_source": "10k|yahoo",
  "multi_segment": true
}
```
Store `model`, `prompt_hash`, `mandate_version`, `accession`, and `run_id` alongside each record. [Judgement; the quote field makes reasons checkable against the source and discourages answers drawn from prior knowledge]

### Calibration steps
1. **Dev set (60 to 80 names), hand-labelled** by the operator using the same codebook. Iterate on the prompt until Haiku agrees on at least 85% of industry_group answers and is acceptable on verdict. Do not tune on the test set. [Evidence: Eloundou tuning; standard practice]
2. **Locked test set (about 100, stratified, boundary over-sampled).** Report precision and recall with Wilson intervals, plus per-field agreement. [Evidence: §4 table; Kossen active testing]
3. **Second rater:** run Sonnet 5.5 (or Opus 5.5) on the full universe in batch. Any verdict disagreement becomes "unsure" and goes to the operator. Before trusting it as gold, run your own labels through the same disagreement check. [Evidence: EMNLP 2025 ensemble; Pangakis consistency; cost §5]
4. **Each run, a tripwire:** 20 random "agreed out" names reviewed by hand. One or more surprising misses triggers a prompt review. [Judgement; addresses the recall blind spot]
5. **Acceptance bar (Judgement):** test-set recall ≥ 80% with a lower bound ≥ 70%, and precision ≥ 80%, before the list feeds a desk. If the thesis fields cannot reach this, ship **industry membership only** with an "AI role" flag for the operator, rather than a verdict.

### Re-run triggers
- **Mandate text or codebook changes** → new `mandate_version`. Rerun everything and repeat step 2 on the test set. [Judgement; caching is per mandate version]
- **New 10-K accession** for a company → rerun that company. [Judgement]
- **Model or prompt change** → rerun the test set first; promote only if it is no worse. [Judgement]
- **Universe additions** (IPOs, new tickers in the industry list) → run those names only. [Judgement]
- **Periodic:** a full rerun quarterly is affordable (about $25 with two raters on 3,000 names) and catches drift. [Evidence: §5 prices]
- **Do not rerun on price moves or news.** Fit describes the business, not momentum. [Judgement]

### What this design does not settle
Whether "AI-adoption beneficiaries" outperform after 2023 is **unproven**. The only live basket I found lagged equal-weight by about 7 points (Dec 2023 to Nov 2025), and micro-level productivity effects so far are small. The fit check should be judged on **label accuracy against the mandate**. Whether the mandate earns returns is a separate question for the desk's outcome tracking.
