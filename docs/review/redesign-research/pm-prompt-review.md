# Research 2: the PM prompt outside the candidate list (2026-11-07)

Inputs I read:
- the six saved prompts and replies in `scratchpad/redesign/prompts/` (traces 2026-10-30 to 2026-11-06)
- `scripts/ai_allocator.py`, `scripts/pm_contract.py`, `scripts/llm_provider.py`, `scripts/macro_context.py` at main `5b98f4471`
- `settings-map/result_E.md`

I ran no state-changing commands. The Mac `data/` configs are stale, so I took per-desk settings from the prompt text, not from config.

Caveats:
- **Token figures are characters ÷ 4.** The candidate rows are dense JSON and probably tokenize at about 3 characters per token, so candidate tokens are likely understated by 20–30%.
- **The MAX reply is cut at exactly 20,000 characters.** The extraction script (`prompts.py`, `[:20000]`) did that, not the model, so the cut-off is not evidence of truncation.

---

## Part 1. What the PM is actually given

### 1.1 Section inventory (in prompt order)

Shares are by characters, from `r2/seg.py`.

| # | Section | Share (chars; ~tokens) | What it tells the PM | Built at | Fed by |
|---|---|---|---|---|---|
| 0 | Preamble | 219; ~55 | You propose; validation and human approval decide | ai_allocator.py:1934 | constant |
| 1 | YOUR MANDATE — STRATEGY DNA | 210–1,020 (0.4–1.6%); 50–255 | The desk mandate, verbatim | :1936-1937 (text read at unified_analysis.py:440) | `strategy_dna`. An empty DNA gets a momentum-tilted default ("strong momentum") |
| 1a | PORTFOLIO OBJECTIVE (asymmetric desk only) | 291; ~70 | "must not have an empty portfolio" | :1925-1932 | **hard-coded portfolio_id** |
| 2 | NO TRACK RECORD | ~600; ~150 | 0 closes, so treat lessons as priors | :1775-1795 | ledger closes; memory on |
| 3 | PORTFOLIO JOURNAL (+ execution record) | 2,966–5,709 (4–9%); 740–1,430 | The PM's own notes from the last finalizer run, plus a ledger stamp from write time | :1811-1884 | journal.md; journal and memory on |
| 3a | UNRECONCILED CYCLES | 635; ~160 | Cycles that executed but were never written up, from the ledger | :1892-1904 | ledger |
| 4 | PORTFOLIO STATE | ~100; ~30 | Equity, cash, "(idle Nd — last buy …)" | :1940-1944, :1537-1547 | book |
| 5 | CURRENT POSITIONS | 55–5,611 (0.1–8.2%); up to 1,400 | entry → NOW, P&L, operative stop with type and BREACHED label, the looser stored stop, target, weight, sector, days held, typed_facts | :1155-1247 | book plus RiskLayer stops |
| 6 | CURRENT SECTOR ALLOCATION | ~200; ~50 | Sector % and counts | :1264-1269 | book |
| 7 | DATA FRESHNESS | 130–310; 30–80 | Market status, watchlist age, "⚠ market is CLOSED — Closed-market execution is available…" | :1571-1583 | clock and scan |
| 8 | OPERATOR VETOES (durablevalue) | 654; ~160 | Declined proposals with reasons | :1656-1670, veto_feedback.py | decisions/*.json |
| 9 | YOUR RECENT TRADE DECISIONS (agenteconomy) | 2,262; ~565 | The last closes with "You said" and outcome | :1672-1681, recent_trades.py | ledger plus decision traces |
| 10 | TRADES CLUSTERED BY DOMINANT ENTRY FACTOR | 239; ~60 | Win/loss by dominant factor (n=3) | :1683-1692 | same |
| 11 | MARKET REGIME | ~310; ~78 | Regime, benchmark vs 50d/200d SMA, 20d return, plus "Adjust selectivity and sizing as your mandate demands" | :1429-1448 | `regime.enabled`, benchmark bars |
| 12 | MACRO CONTEXT | ~240; ~60 | 7 indicators "latest daily close; retrieved HH:MM UTC" (headlines are off) | macro_context.py:277-341, :1712-1730 | daily bars |
| 13 | POSITIONS FLAGGED BY RISK ANALYSIS | ~400; ~100 | Layer-1 triggers, and "THIS LIST IS THE ONLY AUTHORITY ON STOP BREACHES" | :1271-1298 | RiskLayer |
| 14 | **WATCHLIST CANDIDATES** | **48,755–49,775 (71–86%); ~12.2K by ÷4, likely 14–16K real** | Top 50; FACTOR KEY; TYPED FACT SCHEMA; gate note; one row per name | :1300-1407, key at :2514-2530 | scan plus scorer (out of scope) |
| 15 | PORTFOLIO LIMITS | 425–731 (~0.8%); ~110–180 | Max position %, max positions, loss at stop, max invested, exit-review line, "NO per-cycle deployment quota" | :1457-1534 | config |
| 16 | HARD CONSTRAINTS (1–5) | ~1,350 (2.1%); ~340 | Cash cap; stop/target required, with the "regime stop governs every position" note; repeat of max position %; whole shares; use decision_price; mandate_fit citation rules | :1955-1960, :1450-1455 | config |
| 17 | YOUR AUTHORITY | 1,318 (2%); ~330 | MAY buy low or skip high scores, 0 buys, extra sells, trims ("sell 25-50%"), OVERLAP is data | :1962-1974 | constant |
| 18 | STOP BREACHES — RISK LAYER IS AUTHORITATIVE | 953 (1.5%); ~240 | Label is right, don't derive prices, phantom-breach sells are rejected | :1976-1980 | constant |
| 19 | REENTRY GUARD GUIDANCE (memory-on desks) | 316; ~80 | "guilty until proven innocent"; no re-buy within 7 days | :1916-1924 | `memory_enabled` only |
| 20 | JSON format and example | 1,530 (2.5%); ~380 | Output schema by example, plus field semantics | :1984-2019 | constant |
| 21 | DECISION NOTES rules | 626 (1%); ~155 | Word limits, "Target 4000-6000 visible output tokens" | :1906-1915 | constant |

Totals per desk:

| Desk | Chars | Candidate share | Model |
|---|---|---|---|
| max | 57,055 | 85.6% | gpt-6.1-sol |
| max2 | 60,672 | 81.4% | gpt-6.1-terra |
| asymmetric | 59,555 | 82.1% | claude-opus-4-6 |
| agenteconomy | 68,415 | 71.3% | claude-opus-4-8 |
| paperworkarbitrage | 63,928 | 76.3% | claude-opus-4-8 |
| durablevalue | 68,222 | 73.0% | gpt-6.1-terra |

Breakdown of the candidate block, for the other researcher (max prompt):
- fact_provenance lines: 8,300 chars. They are identical on every row, and every row ends with `portfolio_sector_map@?|?d|UNKNOWN`.
- Repeated JSON keys: about 13,700 chars.
- business_summary stubs: 8,000 chars.

So roughly 60% of the block is boilerplate.

**Everything that is not candidates is 8–17K chars (about 2–4K tokens).** The rule text in sections 15–21 is about 6.5K chars (about 1.6K tokens), byte-identical across desks apart from config numbers. Explaining the output format (sections 20 and 21, plus HARD #5) takes about 2.8K chars (about 700 tokens, 4–5% of the prompt).

### 1.2 Transport: what "the prompt" is for each provider

- **Claude desks** (pm_contract.py:160-240):
  - The whole prompt is **one user message**, with no system prompt.
  - `output_config.format = json_schema`, which is constrained decoding. `maxLength`, `maxItems` and minimums are stripped for the provider and enforced locally.
  - Adaptive thinking with `effort` (default `"high"`, schema.py:130).
  - Token admission: 64K whole-prompt ceiling, plus section ceilings.
  - No `cache_control`.
- **OpenAI desks** (llm_provider.py:188-220):
  - `responses.stream(input=prompt)`, which is again one user-role input, with no `instructions`/developer message.
  - **No `text.format` json_schema.** The schema exists only as prose. A JSON-mode or schema failure is caught only by the local `parse_plan`, which sends the plan to mechanical fallback with all buys dropped.
  - **No input-token admission check.**
  - `reasoning.effort` "high", with summary "detailed".
- **The prompt has no stable prefix longer than the preamble plus the DNA** (about 300 tokens), which is below every cache minimum (Opus 4.6: 4,096; Opus 4.8 and gpt-6.1: 1,024). Caching is therefore impossible as built, even if it were switched on.

### 1.3 Flags

#### A. Instructions that steer a direction

Each of these argues rather than states a fact.

1. **Asymmetric PORTFOLIO OBJECTIVE** (hard-coded id, :1926): "must not have an empty portfolio… identify the strongest evidenced eligible BUY". This is a buy-steer that is not in the DNA, and it contradicts "Cash is a valid position" and "You MAY propose 0 buys". It was idle on 11-06 (5 held).
2. **Trim guidance in YOUR AUTHORITY:** "A winner has run hard and you want to lock in some profit… (sell 25-50%)", plus a list of when to use FULL sells. This is a profit-taking policy and a size prescription, identical for every DNA.
3. **REENTRY GUARD GUIDANCE:** "treat it as guilty until proven innocent"; "Prefer a non-recent alternative". The RECENTLY SOLD block itself (not present in these six prompts) adds "Re-buying yesterday's losers is the most common avoidable mistake."
4. **Regime note:** "Adjust selectivity and sizing as your mandate demands." Mild, but every regime-on reply sized against it:
   - agenteconomy: "Sized moderately (~13%) given a weak sideways tape"
   - durablevalue: "one measured addition in a weak sideways market"
5. **NO TRACK RECORD:** "Another desk's drawdown is not your drawdown, and its caution was calibrated to its own positions". This argues against caution. It is well-meant, but it is an argument.
6. **RECENT TRADES / CLUSTERED headers:** "entries you'd want to repeat or avoid"; "What kinds of entries have actually paid off". With n=3 this invited agenteconomy's "consistent with three recent value_timing losses".
7. **"Target 4000-6000 visible output tokens"** (:1912). An output-length target pulls toward more or longer actions. Four of six replies ignored it (about 750–1,000 tokens). MAX (about 5K+) and paperwork (about 2.9K) were the long ones, with 11 and 10 buys.
8. **"There is NO per-cycle deployment quota. Cash is a valid position…"**, said twice (LIMITS and AUTHORITY). It is a deliberate counter-steer, written as an argument, and duplicated.
9. **Candidate gate note:** "5 of 500 scored candidates removed as unfit for this desk's DNA". The gate is a config floor (`composite>=60`), not the DNA. This is false attribution.
10. Latent (not rendered in any of the six):
    - the "LEARNED FACTOR WEIGHTS… higher weight = the factor the ledger found more predictive" wording (:1626). Config weights come from presets, forks or AI config (portfolio_registry.py:659/689/745, portfolio_factory.py:336). The learner only writes shadow candidates (bayesian_weights.py:189), so this line is likely false wherever it renders.
    - the FACTOR EFFICACY "Weight it against, not for."

#### B. Contradictions with the mechanics that actually apply

1. **"(currently the regime stop governs every position)" is a hard-coded string** (:1452) whenever regime is on. Count of operative stop types in the prompts:

   | Desk | Regime | Trailing | Volatility | Fixed |
   |---|---|---|---|---|
   | asymmetric | 4 | 1 | 0 | 0 |
   | agenteconomy | 3 | 1 | 2 | 0 |
   | durablevalue | 12 | 0 | 1 | 0 |

   The line is false on all three desks with holdings. On max and paperwork the book was empty, so it is meaningless there.
2. **The regime note says it is "not a mechanical constraint", yet the regime stop *is* the mechanical stop on most positions.** On durablevalue every regime stop is exactly 7.0% below entry (ABBV 295.30→274.63; KO 94.28→87.68; STE 244.33→227.23).
3. **The PM is told to "Set an honest stop", but its stop almost never governs.**
   - Every held position shows "stored fixed stop … is LOOSER and does NOT govern" except on max2 (regime off).
   - The PMs keep setting 10–14% stops: ATO 10%, MA 12.8%, JAKK 10%, paperwork 12–13%.
   - The asymmetric PM sized JAKK so the loss at its *own* 10% stop was 1.39% of equity against the 1.40% cap. The operative stop will be about 7%, so the real risk is about 1%, and its target and stop arithmetic was done against a stop that will not exist.
   - It is told the stop is a starting point, but not the number it will become.
4. **max2 DNA conditions on regime** ("aggressive at buying when the market is Sideways or Bear… picky selling… when it's Bull"), **but max2's regime switch is off, so no regime block is sent.** The PM noticed: "SPY's daily gain and VIX of 25.82 do not establish a Bull, Bear, or Sideways regime."
5. **REENTRY GUARD GUIDANCE points at "the RECENTLY SOLD block above", which is absent in all three prompts that carry the guidance.** The guidance is gated on `memory_enabled`, not on the block existing. It also says "7 days", while the block's lookback config defaults to 30 days, and "meaningful improvement" is undefined (the code uses 10 points).
6. **FACTOR KEY names do not match the field names.**
   - The key says factors are "price_momentum, earnings_growth, quality, volume, volatility", but the typed_facts fields are `earnings_growth_score`, `quality_score`, `volume_score`, `volatility_score`.
   - **`earnings_growth` is a different field:** the raw yfinance ratio (ROKU 6.389, ABBV 21.677).
   - RECENT TRADES prints "earnings_growth=80" meaning the score.
   - The key also gives the "vlty" rule, but full mode never shows "vlty". The paperwork PM wrote "Calm (vlty 57.3)".
   - I saw no misread in these replies, but this is the same collision class as the 07-22 "vol=" bug.
7. **Output-length rules conflict:** notes ≤300–400 words, thesis ≤150 words and ≤1,200 chars per action, against "Target 4000-6000 visible output tokens", against "You MAY propose 0 buys".
8. **Asymmetric objective** against "Cash is a valid position" (see A1).

#### C. False, stale or unlabeled numbers

1. **MACRO "latest daily close; retrieved HH:MM"**:
   - It carries no as-of date.
   - The values were byte-identical at 13:30, 14:04, 15:30 and 21:15 ET on 11-06. After 16:00 the "latest daily close" should have been 11-06's own close, so the 21:15 values look one day stale (inferred, not verified).
   - The regime "Benchmark price $7406.60" is likewise identical at 14:04 and 21:15 ET, with no as-of.
2. **The risk-flag line "AII: 2800 sh, NOW $26.85 (position value $75,180)"**: 2,800 is the shares *to sell* (the 50% partial). The holding is 5,600, and "position value" is the value of the sale. That is the "N sh @ $X" class again. The PM read it correctly this time.
3. **"SIDEWAYS (weak)"**: strength is undefined. In RECENT TRADES, "(4d, SIDEWAYS)" and "[INTELLIGENCE]" are unlabeled tags.
4. **The journal's "[LEDGER AT WRITE TIME …]" stamp carries an old cash figure, and the PM reused it.**
   - agenteconomy's reply says "Cash ~$340k post-trades". The journal's stamp says $340,541 (10-25).
   - The real post-trade figure is $419,385 + $78,045 − $127,310 ≈ $370K.
5. **Arithmetic in prose is unreliable on Claude desks** (n=2):
   - asymmetric "Cash reserve of ~$90K post-trades" (actual ≈ $243K)
   - agenteconomy, above

   The two GPT desks that stated cash were exact: durablevalue $144,430.70 and max2 $1.74M.
6. NO TRACK RECORD on durablevalue: "placed 13 trade(s)… You have no results of your own yet" while it holds 13 positions with live P&L. It is literally true (0 closes), but it reads oddly.

#### D. Per-desk rules that come from the id or legacy, not the DNA

- asymmetric:
  - PORTFOLIO OBJECTIVE (:1926)
  - "ACTIVE SCORING WEIGHTS" neutral wording (:1616, latent)
- max: FACTOR EFFICACY suppressed by id (:1644, latent)
- Memory-on desks only: the REENTRY guidance (wording fixed, block often missing)
- Regime on: the false "regime stop governs every position" line. Regime off (max2): correct three-stop wording, but no regime data for a regime-conditioned DNA.
- Provider:
  - Claude desks get constrained decoding and token admission.
  - OpenAI desks get neither.
  - These are two different contracts behind the same text.
- Memory visibility:
  - max, max2 and asymmetric show no journal or history at all (Clear Memory or history cut-off).
  - agenteconomy, paperwork and durable show 3–6K chars of it.
  - Same model and DNA style, very different context.

#### E. Duplicated content

- **Stop-breach authority, said 3–4 times:**
  - positions header ("the stop comparison is already computed… do NOT re-derive")
  - risk-flag header ("THIS LIST IS THE ONLY AUTHORITY")
  - STOP BREACHES block (4 bullets)
  - the "NONE… ZERO stop breaches" variant
- **Max position %:** LIMITS, and again as an unnumbered line inside HARD CONSTRAINTS between items 2 and 3.
- **Cash figure:** STATE ($419,385), HARD #1 ($419,385.00), and the journal stamp (stale).
- **"Cash is valid / no quota":** LIMITS and AUTHORITY.
- **"Scores are advisory / not constraints":** candidate header and AUTHORITY.
- **Journal "## Thesis" restates the DNA nearly verbatim** (agenteconomy, paperwork, durable).
- **Position lines repeat their own numbers in typed_facts JSON:** held_shares, pnl, weight.

#### F. Things the PM is told but cannot act on

- **DATA FRESHNESS:**
  - "Position quotes: fetched live at analyze time"
  - "Watchlist: 0.5h old"
  - "Closed-market execution is available using the most recent actual one-minute market print; its source and timestamp will be recorded."

  This is execution plumbing and pipeline telemetry, close to the "no pipeline-health caveats" line.
- **HARD #4:** "During an active session, candidates without a trusted current quote have already been removed."
- **HARD #5's VERIFIED / CITED_NOT_PROVEN explanation:** `requirements=()` is always passed, so VERIFIED is unreachable. The PMs now write the ritual "CITED_NOT_PROVEN:" into their reasoning (max, max2, durable, agenteconomy).
- **mandate_fit is satisfiable by a vacuous quote.** MAX quoted "optimal allocations" on all 11 buys, because its DNA has no selection criteria to quote.
- **Paperwork journal:**
  - "every order was rejected as SUBMISSION_MALFORMED"
  - "What specifically makes the submission malformed…? I need the exact validation requirement"

  The PM could not see why. It spent its first decision note on "Submission format fix".
- **"decision_notes… for the post-execution finalizer"** is internal plumbing.
- **max2: a DNA keyed on regime, with no regime given** (B4).

#### G. Output schema

- Prose example: 1,530 chars. Field semantics are folded into the example strings ("Why selling — include flagged positions you agree with AND any others…").
- Notes limits: 626 chars. Citation rules: about 620 chars.
- On Claude desks the schema is enforced by the API, so the example is redundant except for the length limits that the provider schema strips.
- On OpenAI desks the prose is the only contract.
- `trims` is not in the schema; a trim is a sell with fewer shares, which is explained in prose twice.
- Field names `reasoning` (×3) are a forward risk. Anthropic's refusal docs list "A `reasoning`, `thinking`, or `trace` field in JSON output" as a `reasoning_extraction` trigger on the classifier models (Opus 5/5.5, Fable 5.x, Sonnet/Haiku 5.5), not on the 4.6/4.8 in use today. `call_plan` treats any non-`end_turn` as failure, which means mechanical fallback with all buys dropped. Rename the fields (for example `thesis` or `why`) before moving any desk to those models.

### 1.4 What the replies show: followed vs misread

**Followed:**
- **Stop-breach authority:**
  - agenteconomy: "Risk layer flags SHOP as STOP LOSS (regime)… This is an authoritative breach."
  - max2: "This is a quality-degradation decision, not a stop breach."
  - durablevalue: "its operative stop is not breached"
- **Exit-review line** (max2): "The position is only one session old; the score deterioration, rather than age, drives…"
- **Max-positions rail** (max2): the FLYW buy is "conditional on a complete AVPT exit freeing a slot". The book held 8 of 8.
- **Loss-at-stop rail:** asymmetric sized to 1.39% against 1.40%; paperwork "single-name stop loss well under 2.5%".
- **Vacuous-proof wording:** every mandate_fit reasoning says CITED_NOT_PROVEN or "do not prove".
- **Partial flag** (asymmetric): it trimmed exactly the 2,800 flagged shares.

**Misread or anchored:**
- **Journal anchoring (paperwork):** it re-proposed the *identical share counts* from the failed 10-29 plan (AJG 37, BRO 143, ADP 33… NEE 60) at new prices. Its first note is about the submission format.
- **Journal anchoring (agenteconomy):**
  - it reused the journal's "add markers" ("My own add markers (50d reclaim or VIX<16) are NOT met")
  - it reused the journal's stale $340k cash
  - it re-proposed MA, which had been rejected for DNA_QUOTE_NOT_FOUND
- **Journal anchoring (durablevalue):** "one position slot available for a banking or defense opportunity" comes straight from its journal's Watching list.
- **max2 asked for data it was not given** (regime), see B4.
- **Generic habit over DNA** (asymmetric): "Consumer Cyclical adds sector diversification", under a DNA that says "No diversification pretense".
- **The MAX persona DNA was declined by the model:** "These observations cannot establish an optimal allocation or predictive certainty." It deployed about 70% across 11 names at 5–10% each, against a 55% cap.
- **Output-length target ignored** by four of six replies.

---

## Part 2. Research: long decision prompts to frontier models (2025–2026)

Strength key: **V** = vendor documentation (authoritative for that model family, but self-reported); **S/M/W** = strong, moderate or weak independent evidence.

### 2.1 Where data and instructions go

- **Claude: long data first, the question last.** Anthropic: "Put long-form data at the top… above your query, instructions, and examples", and "Queries at the end can improve response quality by up to 30 percent in tests" — https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices (V).
  - It also recommends wrapping documents in XML tags and asking the model to quote the relevant parts first.
- **GPT: instructions at both ends.** OpenAI's GPT-4.1 guide: "place your instructions at both the beginning and end of the provided context"; if only one, "above the provided context works better than below" — https://developers.openai.com/cookbook/examples/gpt4-1_prompting_guide (V; written for 4.1, still the latest OpenAI long-context guidance I found).
  - On conflicts, GPT-4.1 follows the instruction "closer to the end of the prompt".
  - Suggested order: Role and Objective, Instructions, Reasoning Steps, Output Format, Examples, Context, final instructions.
- **Both are satisfied by a "sandwich":**
  1. stable rules first (also the cacheable prefix)
  2. the data, in tagged sections
  3. a short restatement of the task and output at the end

  MCR today has the DNA first, data in the middle and rules last. That fits Claude's advice. For GPT it lacks the rules up front.
- **Lost in the middle** — Liu et al., https://arxiv.org/abs/2307.03172 (S for the existence of the effect; its size on current models is unknown). **Context rot** — Chroma, https://www.trychroma.com/research/context-rot (M):
  - all 18 models degrade as input grows
  - distractors compound the drop
  - Claude models abstain more under distractors; GPT models give more "confident but incorrect" answers

  For MCR, the journal's stale numbers are exactly the distractor type: plausible, near-duplicate facts. The agenteconomy $340k is a live example.
- **Length alone hurts reasoning:** Levy, Jacoby & Goldberg, "Same Task, More Tokens" (ACL 2024), https://arxiv.org/abs/2402.14848 (S on 2024 models). Accuracy fell from about 0.92 to 0.68 by 3K tokens of padding. Newer models are much more robust, but the direction holds. Cutting the 60% boilerplate in the candidate rows is the biggest available lever (the other researcher's scope).

### 2.2 System or developer message vs user content

- Anthropic: a role in the system prompt "focuses Claude's behavior" (same page, V).
- OpenAI reasoning guide: "Developer messages are the new system messages"; keep prompts simple and direct; do not ask for chain of thought; use delimiters — https://developers.openai.com/api/docs/guides/reasoning-best-practices (V).
- The instruction-hierarchy training exists (Wallace et al., https://arxiv.org/abs/2404.13208), but **"Control Illusion"** finds the system/user split does not reliably establish priority across six models — Geng et al. 2025, https://arxiv.org/abs/2502.15851 (M).
- **Implication: put rules in system/developer for clarity, caching and some injection resistance, but keep mechanical enforcement as the authority (MCR already does).**
  - Today, third-party text (yfinance `business_summary`, the model-written journal, operator notes) sits at the same privilege as the rules.
  - Moving rules up a level does not make them binding. Moving untrusted text into clearly tagged data sections makes it less likely to be read as instructions.

### 2.3 Structured outputs vs a prose schema

- **Claude** `output_config.format`: "guarantee schema-compliant responses through constrained decoding". Exceptions are refusal and `max_tokens`.
  - Unsupported keywords (min/max, maxLength, array bounds beyond 0/1) return a 400 error; MCR strips them.
  - Claude "automatically receives an additional system prompt explaining the expected output format".
  - Compiled grammars are cached for 24 hours.
  - https://platform.claude.com/docs/en/build-with-claude/structured-outputs (V)
- **OpenAI** Responses API: `text.format: {type: "json_schema", strict: true}` enforces the schema; JSON mode does not. The first call with a new schema adds latency. Keep `text.format` stable for caching. Check refusal and incomplete status — https://developers.openai.com/api/docs/guides/structured-outputs (V). **MCR's OpenAI path uses neither.**
- **Does a format constraint hurt reasoning?**
  - Tam et al. "Let Me Speak Freely?" (EMNLP 2024), https://arxiv.org/abs/2408.02442, found JSON-format restrictions reduced reasoning accuracy on non-reasoning 2024 models (M; disputed by dottxt's rebuttal).
  - With thinking or reasoning on, the reasoning happens before the constrained answer, so this mostly does not apply. MCR runs effort "high" on both providers (inference, W).
- **Reasoning fields in JSON:** see 1.3 G. The Anthropic refusal docs say to keep reasoning in thinking blocks and ask for "a short explanation" or "the evidence behind a result" instead — https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback (V).

### 2.4 Reasoning effort and thinking

- **Opus 4.8:**
  - "use a minimum of `high` effort for most intelligence-sensitive use cases"
  - "respects effort levels strictly"
  - thinking is off unless `thinking: adaptive` is set
  - "interprets prompts literally… does not infer requests you didn't make"
  - https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-4-8 (V)
  - Literalism matters: the false "regime stop governs every position" and the dangling "RECENTLY SOLD block above" are read as stated.
- **`budget_tokens` is deprecated on 4.6 and returns a 400 on 4.7+.** Effort is the control. MCR does this right.
- **GPT-5 family:**
  - contradictory or vague instructions are "more damaging", and the model "expends reasoning tokens searching for a way to reconcile" them
  - emphatic "Be THOROUGH" framing was counterproductive
  - https://developers.openai.com/cookbook/examples/gpt-5/gpt-5_prompting_guide (V)
  - This applies directly to B1–B8.

### 2.5 Prompt caching

- **Anthropic:**
  - prefix-based, ordered tools → system → messages; segments must be 100% identical
  - minimum 4,096 tokens on Opus 4.6 and 1,024 on Opus 4.8
  - 5-minute write costs 1.25× and a read 0.1×
  - automatic caching is available
  - changing effort or thinking config invalidates the message cache
  - https://platform.claude.com/docs/en/build-with-claude/prompt-caching (V)
- **OpenAI:** automatic, ≥1,024 tokens, static content first. On gpt-6.1 Sol and Terra, reads cost 0.05× and 30-minute writes 1.25× — https://developers.openai.com/api/docs/guides/prompt-caching (V).
- **For MCR the benefit is small.** Each desk runs Analyze a few times a day, so most calls will miss a 5–30-minute TTL. A static block of about 1.6–2K tokens would not even reach Opus 4.6's minimum. **Put stable content first because it is free and helps GPT's both-ends advice, not for the money.**

### 2.6 How many rules, and does stating a reason help?

- **Instruction density:** IFScale — Jaroslawicz et al., NeurIPS 2025, https://arxiv.org/abs/2507.11538 (M; synthetic keyword task):
  - compliance falls as instruction count rises, with a bias toward earlier instructions
  - even the best models reach about 68% at 500 instructions

  MCR's tail carries about 35 distinct rules. Every non-load-bearing one dilutes the load-bearing ones.
- **Reasons:** Anthropic says giving the "motivation behind your instructions… explaining to Claude why" improves targeting (V; illustrated, not quantified). It also advises softening "CRITICAL: You MUST" language on Opus 4.5/4.6, which "might now overtrigger" (V). OpenAI's GPT-5 guide makes the same point.
  - I found **no independent controlled study** showing that stated rationale raises rule compliance on frontier models. Treat it as vendor guidance.
  - The MCR replies are consistent with it: the stop rule with its 07-22 story was followed every time.
- **Social-authority framing beat role-based priority** in Control Illusion (M). The prompt's "non-negotiable"/"authoritative" language may help, but mechanics are what bind.

### 2.7 Claude vs GPT differences that matter here

| Topic | Claude (Opus 4.6/4.8) | GPT (6.1 Sol/Terra, per 5.x and 4.1 guides) |
|---|---|---|
| Instruction placement | Data on top, question at the end | Instructions at both ends; if one, above |
| Conflicts | Literal on 4.8; follows what is written | Later instruction tends to win (4.1); spends reasoning reconciling (5.x) |
| Schema | Constrained decoding (used) | Strict json_schema available (**unused**) |
| Rule location | System prompt (unused) | Developer message (unused) |
| Cache minimum | 4,096 (4.6) / 1,024 (4.8) | 1,024 |
| Under distractors | Abstains more | Hallucinates more confidently (Chroma) |
| Future risk | `reasoning` fields → reasoning_extraction refusals on 5-series | Refusal field must be checked |

Observed in these replies (n=6, anecdotal): the GPT desks computed post-trade cash exactly; both Claude desks were wrong. The Claude desks leaned harder on the journal.

---

## Recommended prompt structure

Principles: one fact once, each number labeled with what it is and its as-of time, no arguments, no plumbing, and identical wording across desks except DNA and config numbers. The same structure serves both providers:
- **Part A** goes in the system prompt (Claude) or developer message (OpenAI), and is cache-stable per desk.
- **Part B** goes in the user message: the data, inside tags.
- **Part C** closes the user message.

### Part A — Rules (system or developer; stable)

1. **ROLE** (2 lines). "You propose; validation and the operator decide. Your output cannot trade." Keep today's preamble.
2. **MANDATE** `<mandate>`: the DNA verbatim, nothing else.
   - Remove the asymmetric PORTFOLIO OBJECTIVE. If Greg wants it, it belongs in that desk's DNA.
   - Remove the momentum default for an empty DNA; refuse to run instead.
3. **HOW THE SYSTEM WILL TREAT YOUR PROPOSAL**: facts, one line each, numbered, with each rule's reason in one clause.
   - **Stops:** "The operative stop is the tightest of: your stop, a trailing stop, a volatility stop[, a regime stop]. On this desk today a new position's regime stop is X% below entry." Compute X from config. Drop "regime stop governs every position". Drop "Regime is… not a mechanical constraint", or say instead that the regime stop is mechanical.
   - **Rails** (from config, once): max position %, max positions, max loss at the operative stop, max invested, min cash. **Delete the duplicate max-position line in HARD.**
   - **Breach authority, once:** "A position is in breach only if its line says BREACHED or it is flagged below. Do not compute breaches. Sells that claim a breach otherwise are rejected." Keep the 07-22 reason in one clause. Delete the other 2–3 restatements.
   - **Citations:** "Each buy quotes the mandate verbatim and cites displayed facts exactly; the validator checks authenticity, not fit." Delete the VERIFIED / CITED_NOT_PROVEN taxonomy.
   - **Whole shares; use decision_price.** Delete "candidates without a trusted quote have already been removed".
4. **YOUR LATITUDE**: four facts, no policy.
   - may buy any shown name, skip any, propose zero, sell or trim any holding
   - cash has no minimum deployment
   - **Cut:** the trim recipe ("sell 25-50%", "use FULL sells for…"), "guilty until proven innocent", "prefer a non-recent alternative", "Adjust selectivity and sizing…", "Look for patterns…", the anti-caution sentence in NO TRACK RECORD, and the second copy of "cash is valid".
5. **OUTPUT**: provider-enforced schema (Claude format, already done; **OpenAI `text.format` strict json_schema, new**), plus a short field glossary.
   - Each glossary entry says what the field *is*. For example: "sells[].shares = shares to sell; fewer than held = trim".
   - Drop "Target 4000-6000 visible output tokens"; keep the per-field caps.
   - Rename the `reasoning` fields (`thesis`, `why`) before any desk moves to a 5-series Claude model.

### Part B — Facts (user message, in tags, most-needed first)

6. `<book as_of=…>`: state, positions, sector allocation, flagged positions.
   - Fix the flag line: "sell 2,800 of 5,600 held; value of sale $75,180".
   - Keep "entry → NOW", the BREACHED label and the "% above stop".
   - Drop the held typed_facts JSON unless held names can be cited for adds.
7. `<market as_of=…>`: regime (with the benchmark close *date*, and what "weak" means) and indicators, **each with its close date, not a retrieval time**.
   - For a desk with regime off but a DNA that references regime (max2), flag it to Greg. Do not silently send or withhold it.
8. `<history>` (memory-on only), placed **after the book and market, never before them**:
   - the ledger-derived items first: unreconciled cycles, vetoes, recent closes
   - then the journal, headed with its write date and "figures here are as of that date; the book above is current"
   - **strip the journal's cash/position stamp**, or recompute it
   - for RECENT TRADES, label `(held 4d, regime at entry SIDEWAYS)` and define or drop `[INTELLIGENCE]`
   - for CLUSTERED, show n and hide it below about 10 closes
   - show the REENTRY note only when RECENTLY SOLD exists, using the configured window and threshold
9. `<candidates>`: out of scope. One fix here:
   - the gate note should say "removed by this desk's composite floor (config)", not "unfit for this desk's DNA"
   - align the FACTOR KEY names with the field names, and rename raw `earnings_growth` (for example `earnings_growth_yoy`) so it cannot collide with the score

### Part C — Closing task (user message, last)

10. **TASK** (3–4 lines): "Using only the facts above, propose the plan that best serves the mandate. Return the JSON only." This is the query-at-end for Claude and the second end for GPT.

### Cut entirely

- DATA FRESHNESS telemetry: watchlist age, "quotes fetched live", and the closed-market execution notice. Keep only the market status (open/closed and time) as a fact.
- HARD #4's pipeline note and the "post-execution finalizer" wording.
- The LEARNED FACTOR WEIGHTS wording (latent). If it ever renders, call it "configured scoring weights", which is what they are.

### Cheap tests

For every change, first measure the baseline: replay one saved prompt five times on the same model to get run-to-run noise (actions Jaccard, buy count, cash figure, rejects). Replays read the saved prompt files and touch no desk state.

| Change | Cheap test |
|---|---|
| Fix the stop line (compute X; drop "governs every position") | Unit test on `_build_allocation_prompt`: on fixtures with mixed stop types, the claim never appears. Replay durablevalue and asymmetric: does the PM's stop distance move toward the real operative distance, and does the loss-at-stop sizing change? |
| Move the journal after the book and market; strip its stamp | Replay agenteconomy ×5 before and after. Count replies whose stated post-trade cash is within 2% of the true figure (today 0 of 1, copied $340k). Replay paperwork: are share counts still identical to the 10-29 plan? |
| Rules into system/developer; data tagged; closing task | Replay all six ×5 and compare validator outcomes. Parse and mandate-evidence checks can run offline on the replies. Accept if no metric is worse than baseline noise. |
| OpenAI strict json_schema | Count `parse_plan` failures and mechanical fallbacks on OpenAI desks in the last 30 days of traces, then ×20 replays with `text.format`. Expected: 0 parse failures and unchanged actions. |
| Remove trim recipe, reentry argument, regime "adjust", anti-caution line | Replay ×5: trim share-fraction distribution, number of buys and invested % against baseline. A steer was doing work if the distribution shifts. Report the shift to Greg rather than tuning it back. |
| Drop the "4000-6000 tokens" target | Replay MAX and paperwork ×5: output tokens and number of buys. Expect the same buys and fewer tokens. |
| Gate REENTRY guidance on the block existing; configured window | Unit test: no "RECENTLY SOLD block above" text without that block. |
| Label fixes (flag line, macro and regime as-of, FACTOR KEY names, raw `earnings_growth` rename) | Unit test with string asserts. Replay asymmetric with a partial flag: does the trim still equal the flagged shares? |
| Remove the asymmetric objective (Greg's call) | Replay asymmetric with a synthetic empty book ×5, with and without the objective. Report how often it buys with no DNA-fit evidence. |
| max2 regime/DNA mismatch (Greg's call, a config question) | None needed. Show Greg the reply quote and ask whether to enable regime for max2 or edit the DNA. |
| Rename the `reasoning` fields | Schema unit test, plus one replay per Claude desk. Required before any 5-series model trial. |
