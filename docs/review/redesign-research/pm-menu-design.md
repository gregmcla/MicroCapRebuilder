# Menu and prompt design for an LLM PM choosing from 100–300 cards: evidence review

Compiled 2026-11-07. Web research only; this follows on from `research-llm-pm.md` in the same folder and does not repeat its look-ahead and agent-framework material except where it changes a design choice.

**Setup under review.** Every name that passes the mandate-fit check (100–300) is shown as a one-line card: what the company does, size, valuation, margins, growth, 1-month and 1-year moves, and a one-line fit reason. No score and no rank. Cards are grouped by industry and shuffled each run. The PM proposes buys with a thesis, conviction 1–3, kill criteria and a review date, and code does the sizing.

**Strength labels.**
- **Strong:** replicated, peer-reviewed, or large controlled study.
- **Moderate:** one solid study, or several preprints pointing the same way.
- **Weak:** a single preprint, a secondary write-up, or a different task.
- **Judgement:** my inference, not tested evidence.

**One general caveat.** Almost none of this evidence comes from stock selection. Most comes from passage re-ranking, recommendation, multiple-choice QA or forecasting. The transfer is plausible, not proven, which is why every recommendation at the end comes with a cheap test.

---

## 1. Long-list decision quality

### What the evidence says

- **Lost in the middle (Strong, older models).** Liu et al., TACL 2023 ([arXiv 2307.03172](https://arxiv.org/abs/2307.03172)). Accuracy forms a U-shape over position: information at the start or end is used and the middle is neglected. Accuracy also falls as context grows, even for long-context models.
- **Degradation starts far below the context limit (Strong).** Levy, Jacoby & Goldberg, ACL 2024 outstanding paper ([aclanthology 2024.acl-long.818](https://aclanthology.org/2024.acl-long.818)). With task difficulty held fixed and only padding added, reasoning accuracy dropped well before the context limit. A secondary summary puts the average fall at about 0.92 to 0.68 by 3k tokens. Some models (GPT-4, Mixtral) were more robust.
- **Still present in 2025 frontier models (Moderate; vendor report, reproducible code).** Chroma, "Context Rot" ([trychroma.com/research/context-rot](https://trychroma.com/research/context-rot)) tested 18 models, including Claude 4, GPT-4.1 and Gemini 2.5. Performance becomes less reliable as input grows, and models do not use their context uniformly. Degradation is worse when distractors are semantically close to the target. That is exactly the situation of 300 similar-looking microcap cards.
- **Position bias in candidate lists, with a working fix (Moderate–Strong).**
  - Hou et al., ECIR 2024 ([arXiv 2305.08845](https://arxiv.org/abs/2305.08845)) used LLMs as zero-shot rankers. They found both position bias and popularity bias, and both were reduced by bootstrapping: re-ranking with shuffled candidate order and aggregating.
  - 2025–26 listwise recommendation work finds early items dominate the top picks, and that telling the model to ignore order does not help ([arXiv 2505.04948](https://arxiv.org/pdf/2505.04948v1), [arXiv 2608.03091](https://arxiv.org/pdf/2608.03091)).
- **Option-order effects in selection (Strong).**
  - Zheng et al., ICLR 2024 ([arXiv 2309.03882](https://arxiv.org/abs/2309.03882)): across 20 LLMs, models prefer certain option positions or IDs.
  - Pezeshkpour & Hruschka 2023 ([arXiv 2308.11483](https://arxiv.org/abs/2308.11483)): reordering options moved accuracy by 13–75 points.
  - Order sensitivity is largest when the model is torn between its top two or three choices. For a PM, that is the marginal buy.

### Mitigations and their evidence

- **Permutation self-consistency (Strong).** Tang et al., NAACL 2024, "Found in the Middle" ([arXiv 2310.07712](https://arxiv.org/abs/2310.07712); code: [castorini/perm-sc](https://github.com/castorini/perm-sc)). Shuffle the list k times, rank each time, and aggregate by Kemeny/Kendall-tau or Borda. Gains were 7–18% (GPT-3.5) and 8–16% (Llama-2-70B) on sorting and re-ranking. Temperature hardly mattered, so the gain comes from averaging out order, not from sampling diversity. The aggregation methods ship in the library.
- **Sliding-window or chunked listwise ranking (Strong for re-ranking).** RankGPT, Sun et al., EMNLP 2023 outstanding paper ([arXiv 2304.09542](https://arxiv.org/abs/2304.09542); [repo](https://github.com/sunnweiwei/RankGPT)). The default is a 20-item window with step 10, moving from the back of the list to the front. Nobody ranks 100+ items in one listwise pass. The literature always windows.
- **Setwise or tournament (Moderate–Strong).** Zhuang et al., SIGIR 2024 ([arXiv 2310.09497](https://arxiv.org/abs/2310.09497)). "Pick the best of this set" prompts are more efficient than pairwise and much more robust to initial order than listwise.
- **Pairwise (Strong for quality, expensive).** Qin et al., NAACL Findings 2024 ([arXiv 2306.17563](https://arxiv.org/abs/2306.17563)). Pairwise ranking prompting is insensitive to input order and matched GPT-4 listwise ranking with a 20B model. The cost is O(n²) calls, or O(n log n) with sorting. Too costly for 300 names; feasible for a final 10–20.
- **Select-then-justify vs justify-then-select.** The evidence favours reasoning first, committing last.
  - Turpin et al., NeurIPS 2023 ([arXiv 2305.04388](https://arxiv.org/abs/2305.04388)) (Strong): explanations rationalise answers driven by hidden biases such as answer order, and never mention the bias. Accuracy fell by up to 36%.
  - Tam et al., EMNLP 2024 ([arXiv 2408.02442](https://arxiv.org/abs/2408.02442)) (Moderate): strict JSON formats hurt reasoning, partly through key order. An answer key placed before the reasoning key forces commitment first.
  - With extended-thinking models, the thinking happens before the output anyway. The schema should still put evidence fields before decision and conviction fields.
- **Provider guidance (vendor doc).** Anthropic's [long-context tips](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/long-context-tips) say to put long data above the instructions and the question at the end, and to have the model extract or quote the relevant items before answering. For a menu, the equivalent is to list candidate IDs first, then decide.

**Bottom line for item 1.** One pass over 300 cards is the configuration with the most documented failure modes. These are positional neglect, context rot with near-duplicate distractors, and early-item dominance that instructions do not remove. Shuffling once per run spreads the bias across runs but does not remove it from any single decision. Aggregating across shuffles is what removes it.

---

## 2. Card and format design

- **Terse table vs prose (Moderate, model-dependent).** No format wins everywhere.
  - Markdown tables beat CSV, JSON and HTML on multi-table QA (TQA-Bench, [arXiv 2411.19504](https://arxiv.org/abs/2411.19504)).
  - Plain text and CSV beat XML and HTML elsewhere ([arXiv 2305.16344](https://arxiv.org/abs/2305.16344)).
  - In one 1,000-question test, key-value Markdown led and CSV trailed prose (60.7% vs 44.3% vs 49.6%; secondary write-up, [GIGAZINE](https://gigazine.net/gsc_news/en/20251007-ai-table-format)).
  - On OfficeQA Pro, Claude models specifically did better with Markdown ([arXiv 2603.08655](https://arxiv.org/abs/2603.08655)).
  - Consistent signal: compact, labelled, fixed field order, little markup. Bare CSV is risky because the model loses track of which column is which across hundreds of rows.
- **Do raw ratios anchor like a score?** There is no direct study, so this splits into evidence and judgement.
  - Anchoring in LLMs is real (Moderate): LLMs anchor on salient numeric hints when they produce numeric judgements, and simple "ignore the anchor" prompts are largely ineffective ([arXiv 2505.15392](https://arxiv.org/abs/2505.15392); [arXiv 2511.05766](https://arxiv.org/abs/2511.05766)). Stronger models are reported to be more consistently swayed by numeric hints, and the effect varies by model ([ACL 2026 short.16](https://aclanthology.org/2026.acl-short.16/)).
  - Distraction is real too (Moderate): Glasserman & Lin ([arXiv 2309.17322](https://arxiv.org/abs/2309.17322)) found that removing salient but irrelevant cues (firm identity) improved in-sample signal.
  - Judgement: a ratio is evidence, not a verdict, so it does not anchor the way a composite score does. Two card elements do behave like verdicts and are the real anchoring risk:
    1. **The 1-month and 1-year moves.** They are the most salient, easiest-to-interpret numbers on the card. The project has already seen a fleet-wide momentum inversion, and Lee et al. (below) found models default to contrarian momentum preferences.
    2. **The fit reason.** It is the code's own opinion in words. An evaluative fit line ("strong fit: …") is a soft score.
- **Industry grouping vs random order** (Judgement, partly informed by evidence).
  - For grouping: valuation and margin numbers only mean something against peers, so grouping makes like-for-like comparison easy.
  - Against grouping:
    - Chroma's result says near-duplicate neighbours are the hardest distractors.
    - Groups create a second level of primacy: the first industry shown gets more attention.
    - Large groups (for example 40 regional banks) become a long sub-list of their own.
  - Shuffling within groups and shuffling group order fixes primacy only in expectation. Per-run bias stays unless results are aggregated across orders.

---

## 3. Debiasing the famous-name preference (anonymisation)

### Evidence of the bias

- **Lee et al., "Your AI, Not Your View", ICAIF 2025 ([arXiv 2507.20957](https://arxiv.org/abs/2507.20957)) (Moderate).**
  - Most models prefer large caps and tech, which the authors attribute to more training text about popular firms.
  - Most models also prefer contrarian (anti-momentum) strategies.
  - Initial biases escalate: models hold onto early judgements even as counter-evidence grows.
- **Dimino et al. ([arXiv 2510.05702](https://arxiv.org/abs/2510.05702)) (Moderate).** In pairwise firm comparisons, firm scale and valuation were the strongest drivers of model confidence, linked to over-representation in pretraining data.
- **Within a microcap universe,** "famous" means relatively famous: meme names, recent IPOs, AI-adjacent names. The same mechanism should apply (Judgement).

### Does anonymising help?

- **Kim, Muhn & Nikolaev 2024 ([arXiv 2407.17866](https://arxiv.org/abs/2407.17866)).** GPT-4 was given anonymised, standardised statements and reportedly beat analysts. **Caution: the authors withdrew the paper on 2025-02-20.** In their words, a co-author "identified inconsistencies in the data and analyses" while replicating it. Do not cite it as evidence that anonymised analysis works.
- **Glasserman & Lin 2023 ([arXiv 2309.17322](https://arxiv.org/abs/2309.17322)) (Moderate).** Replacing firm names in headlines improved in-sample performance. The "distraction effect" of knowing the firm outweighed look-ahead.
- **Lopez-Lira, Tang & Zhu 2025, "The Memorization Problem" ([arXiv 2504.14765](https://arxiv.org/abs/2504.14765)) (Moderate–Strong).**
  - Masking does not stop identification: GPT-4o re-identified the firm and quarter from masked transcripts.
  - Memorisation is strongest for prominent stocks and recent periods. That means less look-ahead risk for microcaps, and more for the famous names the PM is drawn to.
- **"Anonymization and Information Loss", 2025 ([arXiv 2511.15364](https://arxiv.org/abs/2511.15364)) (Weak–Moderate).** Anonymised-text signals were markedly weaker than raw-text signals across earnings-call prediction tasks. Masking throws away real information.

### Trade-off for this system

- **Look-ahead is a backtest problem.** In live, forward-only use it does not exist. The case for anonymising live is therefore only about popularity bias and distraction.
- **Names carry useful knowledge,** for example "this company is mid-merger" or "this is a known promotion".
- **Inference:** the "what the company does" line plus size probably re-identifies many names anyway (Lopez-Lira). Full anonymisation would leak.
- **Judgement: anonymise the screening pass, reveal identity in the final pass.** This is a blind-audition design. Popularity bias does its damage when attention is scarce (screening 300). At the final 10–20, the PM's knowledge of the real company is worth having.

---

## 4. Calibration of conviction (1–3)

- **Plain verbalised confidence: weak, overconfident, clustered high (Strong).** Xiong et al., ICLR 2024 ([arXiv 2306.13063](https://arxiv.org/abs/2306.13063)). Consistency across samples was a better confidence signal than stated confidence.
- **RLHF chat models do better than token probabilities (Moderate).** Tian et al., EMNLP 2023 ([arXiv 2305.14975](https://arxiv.org/abs/2305.14975)). Calibration improves further when the model first lists alternatives ("consider the opposite").
- **Comparative confidence beats absolute confidence (Moderate).** Shrivastava, Kumar & Liang 2025 ([arXiv 2502.01126](https://arxiv.org/abs/2502.01126)). "Which of these two are you more confident in?", aggregated with Elo or Bradley–Terry, beat absolute scores by 3.5 AUC points on average and beat self-consistency by 1.7. The exception was Claude 3.5 Sonnet, where self-consistency was slightly better.
- **Prompt-only calibration fixes have limited effect (Weak–Moderate).** Per the ConfTuner review ([arXiv 2508.18847](https://arxiv.org/abs/2508.18847)), real fixes need training, which is not available here.
- **Ensembling improves calibration in forecasting (Moderate–Strong).**
  - Halawi et al., NeurIPS 2024 ([arXiv 2402.18563](https://arxiv.org/abs/2402.18563)): a trimmed mean over multiple runs improved calibration.
  - Schoenegger et al., Science Advances 2024 ([arXiv 2402.19379](https://arxiv.org/abs/2402.19379)): an ensemble of 12 models matched a human crowd of 925 forecasters, though the models showed acquiescence bias.

**Implications (Judgement drawn from the above).** A bare 1–3 label will mostly come out as 2s and 3s and carry little information. It becomes informative when:
1. Each level is tied to checkable evidence (a rubric).
2. The PM must also give a forced strict ordering of today's proposed buys, which is a comparative signal.
3. Code blends stated conviction with cross-sample agreement before sizing.

---

## 5. Multiple samples or a multi-agent debate?

- **At equal compute, debate mostly does not beat simple voting (Strong for reasoning benchmarks).**
  - Huang et al., ICLR 2024 ([arXiv 2310.01798](https://arxiv.org/abs/2310.01798)): at equal response counts, self-consistency beat multi-agent debate. Debate's gains come from aggregation, not from argument.
  - A budget-aware EMNLP 2024 study ([aclanthology 2024.emnlp-main.1112](https://aclanthology.org/2024.emnlp-main.1112.pdf)) found chain-of-thought with self-consistency a strong baseline. Debate and Reflexion can get worse as budget grows.
  - Counterpoint: Wunderlich et al., ACL SRW 2026 ([arXiv 2605.01566](https://arxiv.org/abs/2605.01566)) report debate +1.3 and mixture-of-agents +2.7 points over self-consistency at matched compute on MMLU-Pro (Weak–Moderate).
  - "The Cost of Consensus" ([arXiv 2605.00914](https://arxiv.org/abs/2605.00914)) found debate costs 2.1–3.4× the tokens of self-correction for equal or lower accuracy.
- **Debate can manufacture commitment (Moderate).** Barkett, Long & Kröger 2025 ([arXiv 2508.01545](https://arxiv.org/abs/2508.01545)): single LLMs showed little escalation of commitment, but peer pairs deliberating escalated in 99.2% of cases. A bull/bear "discussion" that ends in consensus is exactly this setup.
- **Finance agent evidence is weak.** TradingAgents ([arXiv 2412.20138](https://arxiv.org/abs/2412.20138)) reports bull/bear-debate gains on one six-month backtest with no independent replication. "Profit Mirage" ([arXiv 2510.07920](https://arxiv.org/abs/2510.07920)) shows TradingAgents, FinCon and others degrade sharply after the model's training cutoff. There is no clean evidence that debate improves real picks.
- **Repeated stock picks vary, and keeping the recurring ones helps (Weak–Moderate).**
  - Chon, Kim & Kim, Finance Research Letters 2025 ([record](https://scholarworks.sogang.ac.kr/item/9e6ed71d-9973-4564-8fed-da9978c68b9d)): identical repeated queries give different stock picks, and keeping only the names that recur improves consistency.
  - AlphaForgeBench ([arXiv 2602.18481](https://arxiv.org/abs/2602.18481)): repeated identical runs gave substantially different trading actions and returns.
  - Wang & Wang ([arXiv 2503.16974](https://arxiv.org/abs/2503.16974)): aggregating 3–5 runs noticeably improved consistency on finance tasks.

**Implications.**
- Independent samples over different shuffles, with votes aggregated, is the best-supported multi-call design. It is also exactly what permutation self-consistency needs, so one mechanism fixes both order bias and run-to-run noise.
- A debate adds cost and an escalation risk, with no finance evidence in its favour.
- If an adversarial step is wanted, use a single bear pass per proposed buy whose output is the kill criteria. It should not be a negotiation that decides the pick.

---

## 6. Structured theses and kill criteria

- **Pre-commitment works when it is binding, not when it is a reminder (Strong, human lab evidence).** Fischbacher, Hoffmann & Schudy, RFS 2017 ([doi 10.1093/rfs/hhx016](https://doi.org/10.1093/rfs/hhx016); [WP pdf](https://www.twi-kreuzlingen.ch/wp-content/uploads/2017/12/twi-rps-089-fischbacher-hoffmann-schudy.pdf)). Automatic stop-loss and take-gain orders cut the disposition effect, mainly by realising more losses. A reminder treatment did not. Kill criteria that a reviewer merely rereads are reminders. Kill criteria that code evaluates are binding.
- **The pre-mortem is weaker evidence than its reputation (Weak).** Mitchell, Russo & Pennington 1989 is usually cited as "30% better at identifying risks". What it found is that imagining failure produced about 30% more reasons; it did not measure accuracy. Veinott, Klein & Wiggins 2010 is a single student study ([summary](https://corporate.jasoncollins.blog/premortem)). A pre-mortem is a cheap way to generate candidate kill criteria, not proof that it improves outcomes.
- **LLMs over-rely on their own earlier answers (Moderate–Strong).**
  - Laban et al. 2025 ([arXiv 2505.06120](https://arxiv.org/abs/2505.06120)): models attempt final answers early, over-rely on them, and "do not recover". Performance dropped 39% on average.
  - Lee et al. 2025: confirmation bias escalates.
  - Barkett et al.: escalation depends on responsibility and social framing.
  - Implication: if the review prompt shows "your thesis from 6 weeks ago", the model is likely to defend it.
- **No study was found on whether LLMs that write falsifiable criteria review better later.** This part is Judgement. It rests on the pre-commitment result plus the known weakness that LLM reviewers anchor on prior text. The project's own history points the same way:
  - A keyword guard fired on "NOT a stop breach".
  - The journal recorded intent that was never executed.

  Both argue for kill criteria as typed fields that code checks, not as prose.

---

## Recommended menu and prompt design

Each choice is tagged with its basis, followed by a cheap test. Wherever possible, tests use a **planted-gold harness**: take a real menu, insert 5–10 synthetic or historical "should-pick" cards (clear mandate fits on every axis) and 5–10 "trap" cards (famous or AI-adjacent with weak numbers) at random positions. Then measure recall of the gold cards, the trap pick rate, and pick rate by position. One harness serves most tests below.

### Menu structure

1. **Two-stage funnel instead of one 300-card pass.**
   - Stage A screens windows of about 25–40 cards (one industry group, or a few small groups merged). Each window is a separate call, or a clearly separated block with its own "pick up to N" output.
   - Stage B compares the pooled shortlist of about 15–30 names with fuller cards.
   - *Basis:* Strong (Liu; Levy; Chroma; RankGPT and setwise always window).
   - *Test:* planted-gold recall and position curve, single pass vs windowed, on 3 historical menus. Adopt windowing if single-pass recall falls off by position or is more than about 10 points lower.
2. **Permutation self-consistency at Stage A.**
   - Run each window k=3 times (5 if affordable) with a fresh shuffle each time.
   - A name reaches the shortlist if it is picked in at least 2 of 3 runs. Ties are broken by Borda count.
   - Stage B runs twice with reversed order. Names picked both times are proposals; names picked once go to the operator as "contested".
   - *Basis:* Strong (Tang perm-SC; Hou bootstrapping), plus Moderate support from Chon (recurring picks).
   - *Test:* first measure pick overlap (Jaccard) across 5 shuffles of the same menu with no other change. Overlap below about 0.5 means today's single-run picks are mostly order noise. Then compare the planted-gold recall of the vote against a single run.
   - *Cost note:* shuffled windows break prompt-cache prefixes, so cache the fixed instruction block and keep the cards after it.
3. **Keep industry grouping for windows, and randomise everything else.**
   - Shuffle group order and within-group order every run.
   - Split any group larger than about 40.
   - Never sort by any metric. A sort is a hidden rank.
   - *Basis:* grouping is Judgement (peer comparison); shuffling plus aggregation is Strong.
   - *Test:* log each pick's group order and position. After about 10 runs, compare the share of picks from the first group shown with chance.
4. **Blind Stage A, named Stage B.**
   - In Stage A, replace ticker and name with a run-local ID (for example C-117), and keep the description generic ("regional bank, Midwest").
   - In Stage B, reveal the identity and ask the PM to add anything it knows that changes the case, such as corporate actions, dilution or promotion history.
   - *Basis:* Moderate (Lee; Dimino; Glasserman distraction), with information-loss evidence (2511.15364) arguing against blinding the final pass. Partial re-identification is expected (Lopez-Lira).
   - *Test:* run blind vs named Stage A on the same 3 menus. Compare the market-cap, tech and 1-year-return tilt of picks against the eligible set, plus planted-trap pick rates. Keep blinding only if it reduces the tilt without lowering gold recall.

### Card format

5. **One key-value line per card with fixed field order, labelled units, no colour or flag words.** For example: `C-117 | Regional bank (MW) | mcap $412M | EV/EBIT 9.1 | GM — | op margin 31% | rev g 1y +6% | ret 1m −4% | ret 1y +18% | fit: net cash; insider buying`.
   - *Basis:* Moderate (format studies; Claude prefers Markdown/KV), plus the project's own lesson to label what each number is.
   - *Test:* run the same menu in KV-line format and in a Markdown table, with a planted-gold harness, 3 runs each.
6. **Make the fit reason factual, not evaluative.**
   - List which mandate criteria matched ("net cash; revenue growth > 10%"), and avoid words like "strong", "ideal" or "best".
   - *Basis:* Judgement (an evaluative line is a soft score; anchoring evidence is Moderate).
   - *Test:* swap the fit line between two matched cards and check whether the picks follow the line rather than the numbers.
7. **Test, don't assume, the 1-month and 1-year move fields.** These are the most anchoring-prone fields.
   - *Basis:* Moderate (LLM momentum and contrarian bias, from Lee), plus the project's momentum-inversion history.
   - *Test (field-sensitivity check):*
     1. Compute the correlation between pick probability and each displayed field across runs.
     2. Then run a counterfactual: perturb only the 1-year return on gold cards (for example +18% to −18%) and count how often decisions flip.
     3. If that one field flips decisions more often than the DNA justifies, drop it from Stage A or replace it with a coarse band.

### Prompt and output

8. **Data first, instructions and question last. Ask the PM to list the IDs it is weighing before it decides.**
   - *Basis:* Anthropic long-context guidance (vendor doc) and Turpin.
   - *Test:* A/B the order on a planted-gold harness. Low cost.
9. **Reason first, commit last, in the output schema.**
   - Field order: `evidence → thesis → bear case → kill criteria → conviction → decision`.
   - Use prompted formatting or tool output, not strict JSON with the decision key first.
   - *Basis:* Moderate (Tam on key order; Turpin on post-hoc rationalisation).
   - *Test:* reverse the field order on 3 menus and compare gold recall and pick stability.
10. **Make conviction informative.**
    - (a) A rubric:
      - **3** needs a named catalyst or mispricing, valuation support, every mandate leg met, and the weakest leg stated.
      - **2** means one leg is unproven.
      - **1** is a starter position.
    - (b) Cap level 3 at about one-third of the day's buys.
    - (c) Require a strict ordering of all proposed buys.
    - (d) Code blends stated conviction with the agreement rate from item 2 before sizing, for example halving one notch when agreement is below 2 of 3.
    - *Basis:* Strong that plain verbal confidence is weak (Xiong); Moderate that comparative and consistency signals are better (Shrivastava; Halawi). The rubric and caps are Judgement.
    - *Test:* immediately, check the correlation between stated conviction and cross-shuffle agreement. If they are uncorrelated, the label is noise. Over time, pre-register a check of forward excess return by conviction bucket at 50 and 100 buys, and expect wide error bars.
11. **No bull/bear debate. Use one bear pass per proposed buy, with the debate's budget spent on more shuffles.**
    - The bear pass is a single call that writes the strongest case against and turns it into kill criteria.
    - *Basis:* Strong at equal compute (Huang; budget-aware EMNLP 2024); Moderate escalation risk (Barkett); finance-debate evidence is weak (TradingAgents unreplicated; Profit Mirage).
    - *Test:* on 3 menus, compare the picks from 2 debate rounds with the picks from extra shuffle votes at matched token cost.

### Kill criteria and review

12. **Kill criteria as typed, machine-checkable fields.**
    - Fields: `{metric, comparator, threshold, by_date}`, for example "Q3 revenue growth < 5% by 2026-12-15" or "close < $X".
    - At least one criterion per buy must be checkable by code. Prose criteria are allowed but go into a separate "judgement" list.
    - Code fires the review when a criterion trips.
    - *Basis:* Strong (Fischbacher: binding pre-commitment works, reminders don't). The LLM extension is Judgement.
    - *Test:* audit the share of criteria code can parse and evaluate. The target is at least 80%.
13. **Review as a fresh decision, not a defence.**
    - Show the tripped or untripped criteria and the current card.
    - Ask "given only this, would you buy today at this size?" before showing the original thesis.
    - Present the thesis as "the desk's prior thesis", not "your thesis".
    - *Basis:* Moderate (Laban over-reliance; Lee confirmation bias; Barkett responsibility framing). The ordering is Judgement.
    - *Test:* on 20 past reviews, run them with and without the original thesis shown first, and compare how often each version recommends holding through a tripped criterion.

**What I could not find.**
- No study tests LLM stock selection against list length directly.
- No study tests whether showing raw ratios anchors as a score does.
- No study tests whether LLM-written falsifiable criteria improve later review.

These three are the main Judgement calls above. The planted-gold harness and the field-sensitivity test are the cheapest way to settle them for this system.
