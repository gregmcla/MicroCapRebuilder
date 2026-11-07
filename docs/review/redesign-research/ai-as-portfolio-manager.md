# LLM as portfolio manager: evidence review (compiled 2026-11-07)

Scope: four questions about a system where Claude acts as PM for mandate-defined ("DNA") desks. Today it sees the top 50 names from a momentum-weighted factor score and proposes trades that a human approves.

How to read this: each claim comes with its source link and a one-line **Strength** note. Most of this literature is arXiv preprints with short windows. Unless noted otherwise, assume it is not peer-reviewed. Figures marked "abstract-level" were read from abstracts or listings, not the full PDFs.

Skepticism rules used throughout:
- A backtest that runs before the model's training cutoff is contaminated by default (see section 1a).
- A test on one stock or a fixed universe of today's large caps has survivorship bias.
- Fewer than about 12 months out-of-sample is too short to separate skill from noise. A Sharpe ratio's standard error over a few months is about as large as the Sharpe itself.

---

## 1. How well do LLMs pick stocks and manage portfolios, and under what setup?

### 1a. Look-ahead and memorization bias is the dominant confound

| Claim | Source | Strength |
|---|---|---|
| GPT-4o recalls exact pre-cutoff S&P 500 levels, unemployment and GDP prints, and shows no recall after its cutoff. Telling it to "respect the date" does not stop the recall. It also reconstructs masked entities from small clues. The authors argue that small post-cutoff samples cannot tell skill from memorization. | Lopez-Lira, Tang & Zhu, "The Memorization Problem" (2025–26) https://arxiv.org/abs/2504.14765 , https://papers.ssrn.com/abstract=5217505 | **Strong** (well-designed and directly tested; one model family). |
| LLM trading agents' backtest returns "evaporate" after the model's knowledge cutoff. The best agent's performance drops about 50%, and TradingAgents shows a 55.68% Sharpe decay. | Li et al., "Profit Mirage" (Oct 2025) https://arxiv.org/abs/2510.07920 | **Moderate–strong** (directly tests the claim; the authors also sell a fix, FactFin). |
| A "distraction effect" (the model's prior knowledge of a company) hurt more than look-ahead bias did. Anonymized headlines beat named headlines in-sample, especially for large firms. | Glasserman & Lin (2023) https://arxiv.org/abs/2309.17322 | **Moderate** (GPT-3.5, headline sentiment only). |
| Models trained only on point-in-time text (ChronoGPT) get news-return Sharpe ratios comparable to a larger Llama. The authors read this as look-ahead being "modest" for *news-sentiment* tasks. | He, Lv, Manela & Wu (2025) https://arxiv.org/abs/2502.21206 | **Moderate** (narrow task; this is a lower bound and does not cover agentic portfolio decisions). |
| A statistical test for look-ahead bias in LLM forecasts. | Gao, Jiang & Yan (Dec 2025) https://arxiv.org/abs/2512.23847 | Methodological. |

**Implication:** the only valid evidence about *your* system is its own forward record, accrued after the model's cutoff. No historical backtest of Claude-as-PM is trustworthy.

### 1b. Headline results from agent frameworks, and how they hold up

| Claim | Source | Strength |
|---|---|---|
| **FINSABER:** across 20 years and more than 100 symbols chosen without survivorship bias, LLM timing strategies' reported advantages "vanish." They are "overly conservative in bull markets" and "overly aggressive in bear markets." The authors recommend regime and trend awareness over adding framework complexity. | Li, Kim, Cucuringu & Ma (2025) https://arxiv.org/abs/2505.07078 | **Strong** (the best long-horizon, bias-aware test; covers timing strategies such as FinMem/FinAgent, not stock selection). |
| **StockBench** (contamination-free, Mar–Jul 2025, DJIA-type names, GPT-5, Claude-4, Qwen3 and others): most models fail to beat equal-weight buy-and-hold. Agents struggle in downturns, and static finance-QA skill does not translate into trading skill. | Tsinghua/BUPT (Oct 2025) https://arxiv.org/abs/2510.02209 | **Moderate** (clean timing, but a few months and a small hand-picked universe). |
| **LiveTradeBench** (50 days live, 21 LLMs): general benchmark rank (LMArena) has roughly zero correlation with stock-trading results (Spearman about 0.05). No transaction costs are modeled. | UIUC (Nov 2025) https://arxiv.org/abs/2511.03628 | **Moderate–weak** (live, but 50 days and no costs). |
| **"The Alpha Illusion"** (position paper and reproduction on a 2025–26 window): TradingAgents' Sharpe fell from 0.43 to 0.22 after costs, and it lost to buy-and-hold on 4 of 5 stocks. QuantAgent went from -0.96 to -1.15. The paper also reports overconfident language, weak numerical execution and "parametric prior lock-in." It recommends using LLMs as upstream text extractors, with risk and execution kept in conventional code. | https://www.alphaxiv.org/overview/2605.16895 (arXiv 2605.16895) | **Moderate** (post-cutoff reproduction, but a small number of stocks). |
| A scoping audit of more than 50 LLM-trading papers finds that execution realism (point-in-time data, costs, turnover, universe construction) is "weakly standardized." | Yao et al. (2026) https://arxiv.org/abs/2606.08285 | Meta-evidence that most claims cannot be compared. |
| **TradingAgents** (bull/bear debate, trader and risk roles) claims Sharpe and drawdown wins on AAPL, NVDA and META. | Xiao et al. (2024) https://arxiv.org/abs/2412.20138 | **Weak** (a few mega-caps, pre-cutoff window, gross of costs). |
| **FinMem / FinAgent / FinCon** (layered memory, reflection, manager–analyst hierarchy) report large gains, and FinAgent's reflection ablation adds 45–101% annual return. | https://arxiv.org/abs/2311.13743 , https://arxiv.org/abs/2402.18485 , https://arxiv.org/abs/2407.06567 | **Weak** (single-stock, pre-cutoff, short windows; exactly the setups FINSABER and Profit Mirage debunk). |
| **MarketSenseAI 2.0** (RAG over 10-Ks, earnings calls and macro reports, plus agents): S&P 100 cumulative return of 125.9% vs 73.5% for the index (2023–24), and a +33.8% Sortino on the S&P 500 in 2024. | Fatouros et al. (2025) https://arxiv.org/abs/2502.00415 | **Weak–moderate** (rich-input design worth copying; test years overlap with GPT-4o-era training data, and the index is a current-constituent large-cap universe). |
| **Lopez-Lira & Tang:** GPT-4 headline scores predict next-day returns, concentrated in small caps and bad news. In the v6 update (Oct 2025), strategy returns *decline as LLM adoption rises*. | https://arxiv.org/abs/2304.07619 | **Strong for decay** (the edge in public text is being arbitraged away; next-day horizon only). |
| **Pelster & Val:** a live test during Q2 2023 earnings season found GPT-4 ratings positively related to subsequent returns and earnings surprises. A later paper calls the recommendations inconsistent and prompt-sensitive. | Finance Research Letters 2024; summary https://cxoadvisory.com/investing-expertise/gpt-4-as-stock-ranker ; critique https://arxiv.org/pdf/2603.19944v2 | **Weak–moderate** (genuinely live, but one quarter). |
| **Kim, Muhn & Nikolaev**, "Financial Statement Analysis with LLMs" (GPT-4 beats analysts at earnings direction): **withdrawn by the authors** after a co-author's replication found inconsistencies. | Withdrawal notice https://faculty.chicagobooth.edu/valeri-nikolaev/ongoing-research-projects ; paper https://arxiv.org/abs/2407.17866 | Do **not** rely on it. Often cited, now withdrawn. |
| **Alpha Arena** (real money): in Season 1 (crypto, Oct–Nov 2025) more than half of the models lost money, and Qwen3-Max won with +22%. In Season 1.5 (US stocks) one model won and several lost. The organizers say results are not statistically meaningful. | https://www.thinkadvisor.com/2026/05/06/why-ai-bots-arent-ready-to-replace-your-fund-manager/ , https://forklog.com/en/ai-model-grok-4-2-triumphs-in-trading-tournament/amp | **Weak** (weeks long, $10k accounts, no controls). |
| The LLM works as a *filter on a quant shortlist*: ChatGPT reads recent firm news for stocks about to enter a momentum portfolio, and those scores drive inclusion and weights. This beats plain momentum on Sharpe and Sortino in-sample and in a stated post-cutoff out-of-sample test, net of costs, with the largest gains in concentrated portfolios. | Anic, Barbon, Seiz & Zarattini (Oct 2025) https://arxiv.org/abs/2510.26228 | **Moderate** (one of the few positive results that addresses the cutoff; the LLM vets rather than originates). |

### 1c. Which inputs help, and which behaviors hurt

**Inputs that help, with moderate evidence:**
- Firm-specific news, filings and earnings calls processed into structured judgments (Anic et al.; MarketSenseAI; Lopez-Lira & Tang).
- Anonymizing company identity, or stripping it to "economic logic," reduces both memorization and the distraction effect (Glasserman & Lin; Lopez-Lira et al.).
- Price history alone, given to an LLM as text, has no good evidence of value.
- Raw fundamentals tables: the headline evidence (Kim et al.) is withdrawn.

**Behaviors that hurt:**

| Claim | Source | Strength |
|---|---|---|
| **Attention and herding to popular names:** asked to manage household portfolios, ChatGPT-5 put 18–20% in NVDA and Gemini held a median of 4.5 stocks. Picks are driven by media attention: chosen stocks had about 10x the average firm's news count, and semiconductors averaged 40.9% of portfolios. No significant abnormal returns. | Carlin, Israelsen & Wazzan, NBER WP 35153 (Apr 2026) https://ideas.repec.org/p/nbr/nberwo/35153.html | **Moderate** (NBER preliminary report; tests unsophisticated prompts). |
| **Built-in style priors:** most models prefer tech, large caps and contrarian bets, and those preferences escalate into confirmation bias that persists against counter-evidence. | Lee et al., ICAIF '25 https://arxiv.org/abs/2507.20957 ; leaderboard https://linqalpha.com/leaderboard | **Moderate** (synthetic scenarios). |
| **Momentum and extrapolation** emerge in bubble-like simulated markets, and debiasing prompts shrink them. In standard experimental markets, LLMs trade closer to fundamentals than humans and herd *weakly*. | https://arxiv.org/html/2604.18373v1 ; https://arxiv.org/abs/2502.15800 ; https://arxiv.org/abs/2602.01022 | **Mixed / weak** (lab markets). Momentum chasing in your system is more likely to come from the *momentum-ranked input list* than from the model. |
| **Overtrading and costs:** most frameworks report gross returns, and costs halve TradingAgents' Sharpe. | Alpha Illusion (above); EvolveTrade https://arxiv.org/pdf/2609.17632 | **Moderate.** |
| **Regime failure:** too timid in bull markets and too aggressive in bear markets. | FINSABER (above) | **Strong-ish.** |

---

## 2. Long list vs pre-ranked short list; anchoring; two-stage designs

### 2a. Position and order effects in long lists

| Claim | Source | Strength |
|---|---|---|
| Models use information at the start and end of the context best and degrade in the middle. Performance also falls as the input grows, even for long-context models. Newer models are much better, but "context rot" persists across 18 frontier models. | Liu et al., "Lost in the Middle" https://arxiv.org/abs/2307.03172 ; Chroma 2025 https://www.zeroentropy.dev/concepts/context-rot/ (secondary) | **Strong** for the existence of the effect; its size on current Claude models is untested for your task. |
| LLM rankers are sensitive to candidate order and show popularity bias. Shuffling and re-ranking several times ("bootstrapping") reduces both. | Hou et al., ECIR 2024 https://arxiv.org/abs/2305.08845 ; follow-up https://arxiv.org/abs/2508.02020 | **Strong** (replicated in recommender systems). |
| Permutation self-consistency (shuffle the list, rank about 5–20 times, aggregate with Kemeny) improves listwise ranking by 7–18% (GPT-3.5) and 8–16% (LLaMA-2-70B), with diminishing returns after 5–10 calls. | Tang et al., NAACL 2024 https://arxiv.org/abs/2310.07712 | **Strong** (a cheap, proven fix). |
| Primacy and recency effects appear in *financial* binary decisions, vary with model scale, and reappear under different prompts. | Qwen2.5 study (2025) https://arxiv.org/abs/2508.18427 | **Moderate** (small open models only). |
| Explicit instructions to "ignore position" do not fix position bias. | https://arxiv.org/html/2505.04948v1 | **Weak–moderate.** |

### 2b. Does a pre-ranked numeric score bias the model?

There is no paper that tests "factor score in the prompt → LLM pick" directly. The nearest evidence is consistent and points to yes:

| Claim | Source | Strength |
|---|---|---|
| **Fin-Bias** (8,868 analyst reports, ACL Findings 2026): with the analyst rating kept, removed or faked, LLMs "herd the explicit bias in context." Secondary summaries report up to 90% alignment with a planted signal, and accuracy collapsing to analyst level once the rating is visible. | Hu & Zhao https://arxiv.org/abs/2605.09106 | **Moderate–strong** (the closest analogue to showing a score; the numbers come from a secondary summary). |
| Numeric anchoring appears in most LLMs. CoT, "ignore the anchor" and reflection prompts do *not* reliably remove it. Explicit reasoning helps somewhat. | https://arxiv.org/abs/2412.06593 ; https://link.springer.com/article/10.1007/s42001-025-00435-2 ; https://arxiv.org/abs/2505.15392 ; finance-specific: https://arxiv.org/abs/2402.12713 | **Moderate** (lab tasks). |
| Sycophancy in agentic finance tasks: models change answers when given rebuttals. Normalizing inputs with an LLM pre-filter helps. | ICLR 2026 https://iclr.cc/virtual/2026/10016489 | **Moderate.** |

**Implication for the current design:** a momentum-sorted top-50 list with visible scores applies three biases at once: the filter itself, the sort order, and the numeric anchor. Expect the PM's picks to look like "momentum names that also pass a mandate-sounding story." Seen alongside 2c, this mainly removes mandate-fit names before the PM ever sees them.

### 2c. Two-stage designs in the literature and in practice

| Claim | Source | Strength |
|---|---|---|
| **Agentic screening, then quant weights:** two LLM agents (fundamentals and news) screen the S&P 500 down to a shortlist, then a precision-matrix estimator sets weights. The paper proves a Sharpe consistency result under "mild screening errors" and reports a better Sharpe than unscreened or conventional screens (2020–24). | Caner, Capponi, Sun & Tan (2026) https://arxiv.org/abs/2603.23300 | **Moderate–weak** (theory is solid; the empirical window overlaps training cutoffs). |
| **Quant shortlist, then LLM vetting** (the reverse order). | Anic et al. (above) | **Moderate.** |
| **Score, then strategy, then selection modules** (3S-Trader). | https://arxiv.org/abs/2510.17393 | **Weak.** |
| **Cascades:** retrieve-then-rerank and cheap-model-first cascades (RankGPT sliding windows, FrugalGPT) are standard in information retrieval. I found **no** finance paper that specifically tests "cheap model screens for mandate fit, strong model decides" with an ablation. It is a sound transfer from IR, not finance-proven. | Tang et al. above; https://arxiv.org/abs/2305.05176 (FrugalGPT) | Inference by analogy. |
| **Practice:** Man Numeric's "AlphaGPT" agent generates and backtests signals, with humans in the loop. Magnetar's planned agent fund scrapes filings and news to surface ideas, and humans keep execution. These show agent screening feeding human decisions, not a measured two-tier LLM. | https://www.bloomberg.com/news/articles/2025-07-10/man-group-says-agentic-ai-is-now-devising-quant-trading-signals ; https://www.pulse.bot/ai/news/magnetar-to-launch-ai-powered-hedge-fund-with-bots-replacing-analyst-teams-11ebb8dd-4dbc-4e12-a22d-59f9072396b6/ | Practitioner news only. |

---

## 3. Memory, reflection and learning from feedback

| Claim | Source | Strength |
|---|---|---|
| **Experience-following:** agents copy retrieved past cases whenever inputs look similar, so stored errors propagate and *amplify*. Storing everything ("add-all") did worse than no memory. Quality-gated addition plus pruning gave about +10% absolute. | Xiong et al., ACL 2026 https://arxiv.org/abs/2505.16067 | **Strong** (general agents, not trading, but directly about memory policy). |
| **Memory confabulation:** Reflexion-style agents write false self-diagnoses into memory and reuse them against contradicting evidence. *Binary outcome feedback produces more frozen wrong beliefs*, while specific, programmatically extracted failure signals fix it (correct mentions 0% to 86%, repetition rate 0.64 to 0.10). | Dixit, Kamal & Oates, ICML 2026 https://arxiv.org/abs/2605.29463 | **Moderate–strong** (non-finance tasks; the mechanism transfers). |
| Without external feedback, intrinsic self-correction does not improve reasoning and sometimes hurts it. | Huang et al., ICLR 2024 https://arxiv.org/abs/2310.01798 | **Strong.** |
| As memory consolidation proceeds, its usefulness first rises, then degrades below the no-memory baseline. Surveys recommend "reflection grounding": every lesson must cite specific episodes. | https://arxiv.org/pdf/2603.07670 (survey); https://arxiv.org/pdf/2606.30306 | **Moderate** (surveys and preprints). |
| In trading specifically, reflection modules show large in-sample gains (FinAgent, FinMem), but those come from the pre-cutoff, single-stock setups that FINSABER and Profit Mirage invalidate. FINSABER's finding that agents are "over-conservative in bull markets" fits with reflection on losses breeding caution. | see section 1b | **Weak** for benefit. The over-caution link is my inference, not tested. |
| Confirmation bias: models cling to initial judgments as counter-evidence grows, so a stored thesis tends to entrench. | Lee et al. https://arxiv.org/abs/2507.20957 | **Moderate.** |
| **Human vetoes:** I found **no** study measuring how to represent human rejections to a trading agent. Practice (LangChain HITL middleware, hackathon trading agents) returns the rejection as a tool result with its reason, logs it, and sometimes grades it counterfactually. Related evidence: Fin-Bias shows explicit human opinions in context get herded toward, and the confabulation paper shows specific feedback beats binary feedback. | https://lablab.ai/ai-hackathons/alpaca-ai-trading-agents-hackathon/quantxtreme/alpaca-trading-committee ; Fin-Bias and Honest Lying above | **No direct evidence**; design by inference. |

**Inferred design rules (not tested in trading):**
1. Feed vetoes as structured facts (what was rejected, when, the human's stated reason, and what happened to the stock since), not as verdicts like "you were wrong." That matches the confabulation paper's "specific, not binary" result. It also avoids herding a model toward the human's opinion, which Fin-Bias shows models do with whatever opinion is in context.
2. Gate what enters memory. Only lessons tied to resolved outcomes should be kept, with expiry or pruning (experience-following).
3. Keep counterfactual grading of rejected ideas outside the model. That is the only way to tell whether the vetoes or the PM were right, and without it reflection cannot be checked.

---

## 4. Can LLMs judge thematic exposure ("who benefits from AI adoption") from text, and does it predict returns?

| Claim | Source | Strength |
|---|---|---|
| **Eisfeldt, Schubert & Zhang (later with Taska):** ChatGPT scored about 19k O*NET tasks for exposure, mapped to firms through workforce data. High-exposure ("Artificial Minus Human") firms earned about +0.4%/day excess for about two weeks after ChatGPT's launch, about 5% cumulative, with alpha surviving five-factor controls. The mechanism is labor substitution. | NBER w31222 https://www.nber.org/papers/w31222 | **Strong as an event study; not a tradable forward signal** (one event, already priced). |
| **ECB WP 3093** (Ca' Zorzi, Manu & Lopardo, 2025): LLM-scored GenAI exposure on S&P 500 earnings calls, split into opportunity, adoption and risk. +1pp exposure goes with +0.26% quarterly excess return, and diff-in-diff gives +2.4%/qtr after ChatGPT. Earnings expectations improved only modestly, so this was a re-rating, not proven earnings. | https://econpapers.repec.org/RePEc:ecb:ecbwps:20253093 | **Moderate** (in-sample panel, 2014–23). |
| **Basu et al.** (13,757 firms, 44 countries, 2010–25): one SD more transcript AI exposure goes with +1.37%/yr. No abnormal return *before* ChatGPT once large-cap growth tilts are controlled for. | https://strathprints.strath.ac.uk/97605/ | **Moderate** (broad, but the effect is concentrated in one regime). |
| **AI talk vs AI walk:** transcript AI mentions raise short-run CARs, but only *actual AI hiring* (from resumes) predicts long-run gains and patents. After 2019, talk stopped predicting walk ("AI washing"). | Boyuan Li (AFA/AEA 2026) https://bpb-us-e2.wpmucdn.com/sites.utdallas.edu/dist/8/1090/files/2025/09/AI_Washing_Boyuan_Li.pdf | **Moderate** (working paper; very relevant: text alone is gameable). |
| 10-K keyword AI indices match or beat 14 AI ETFs on risk-return (NASDAQ, 2011–23). | Ante & Saggu (2025) https://arxiv.org/abs/2501.01763 | **Weak** (in-sample keyword method). |
| LLM-classified AI-use disclosures in annual reports predict sales, employment, capex and R&D growth, but are not tested on returns. | https://clsbluesky.law.columbia.edu/2024/12/19/what-are-companies-disclosing-about-their-use-of-ai/ | **Moderate** for real effects. |
| **THEME:** general-purpose embeddings capture financial themes poorly. Fine-tuned, return-aware embeddings improve thematic retrieval and portfolios, and the authors flag long-run performance as unproven. | Lee et al., CIKM '25 https://arxiv.org/abs/2508.16936 | **Weak–moderate.** |
| **Thematic investing base rate:** new thematic ETFs hold attention-grabbing, overvalued stocks (high past returns, media coverage, sentiment) and underperform after launch. | Ben-David, Franzoni, Kim & Moussawi, RFS 2023 https://www.nber.org/papers/w28369 | **Strong.** A "beneficiaries" mandate inherits this risk if beneficiary status becomes consensus. |
| **"Beneficiaries over suppliers" in markets:** Goldman's AI baskets split into Phase 2 (infrastructure), Phase 3 (AI-enabled revenue) and Phase 4 (labor-productivity beneficiaries). Its 2026 "AI productivity beneficiaries" list was pitched as a top trade. Secondary reports suggest the labor-productivity screen lagged equal-weight S&P 500 from Dec 2023 (unverified). | https://en.oninvest.com/article/goldman-banks-and-traditional-companies-will-be-the-beneficiaries-of-the-next-phase-of-the-ai-boom ; https://www.itiger.com/news/1107581028 | **Weak** (sell-side, secondary). |
| **The market can read "beneficiary" as "victim":** in Feb 2026 the S&P 500 insurance brokers index fell 10.7% in a week on AI-disruption fears. Software, wealth management, real-estate services and logistics fell too. Analysts called it overdone. Several sectors in the example DNA (insurers and brokers, professional services, distributors) sit right on the line between AI winners and AI losers. | https://www.insurancejournal.com/news/national/2026/02/10/857525.htm ; https://www.home.saxo/en-gb/content/articles/equities/ai-fear-trade-12022026 | **Factual news; interpretation is mine.** |

**Bottom line on Q4:**
- LLMs can produce *measures* of AI exposure from text that correlate with real outcomes and with the 2022–24 re-rating.
- No study shows LLM-judged "AI-adoption beneficiary" status predicting returns *forward, out-of-sample, after the theme became consensus*.
- Text claims are gameable (talk vs walk). Hard evidence (hiring, margins, labor-cost share) is better.
- The judgment is a classification task the model does reasonably well. Whether the classification earns alpha is a separate, unproven question.

---

## 5. Design implications for MCR (synthesis, not evidence)

1. **Score the system only on post-cutoff forward performance.** Desk records accrued live are the only valid evidence; treat any backtest of the LLM PM as contaminated (Memorization Problem, Profit Mirage).
2. **Stop letting a momentum score pick the PM's universe for a mandate desk.** The filter, its order and the visible score all push the PM toward momentum (Fin-Bias, anchoring, Hou et al.). Make mandate fit the first stage instead: a cheap model or rules over the full universe, cached per filing or quarter. Pass factor data as context with no rank order, or hide the composite score.
3. **Neutralize order effects.** Shuffle candidates and run several passes (permutation self-consistency), or have the model score each name on its own, pointwise, against the mandate rubric, then aggregate in code.
4. **Use the LLM where the evidence is positive.** That means reading filings, calls and news into structured, per-name judgments (Anic et al., MarketSenseAI) and vetting a shortlist. Keep sizing, risk limits, cost and turnover controls, and regime handling in deterministic code (Alpha Illusion, FINSABER).
5. **Counter popularity and attention bias.** Consider anonymizing or de-emphasizing names in the first-pass screen (Glasserman & Lin), and cap concentration mechanically (Carlin et al.).
6. **Memory: gate it, ground it and grade it.**
   - Store only lessons tied to resolved outcomes, with citations and expiry (Xiong et al., Honest Lying).
   - Represent vetoes as specific facts plus the human's stated reason plus the realized counterfactual, not as verdicts.
   - Measure veto outcomes outside the model before teaching anything.
7. **For an AI-beneficiary mandate, require hard evidence of adoption** (hiring, margin and labor-cost data) over transcript AI talk (Li). Track whether the theme is already priced: thematic crowding is the documented failure mode (Ben-David et al.), and in Feb 2026 the market treated several "beneficiary" sectors as AI victims.
