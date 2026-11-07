# What a desk should do: a redesign proposal

2026-11-07. For discussion. Nothing here is built or decided.

Inputs:

- the settings map from this morning: [2026-11-07-settings-map.md](2026-11-07-settings-map.md);
- MCR's own record, measured on the server today: [redesign-research/mcr-own-evidence.md](redesign-research/mcr-own-evidence.md);
- nine research reports in [redesign-research/](redesign-research/), with sources and an evidence-strength note on every claim. Round one: AI as portfolio manager; stops, sizing and turnover; universe and ranking. Round two: exits for long desks, the PM menu, judging desks, the fit check, news and filings, and a review of the real PM prompts.

Most of the research is recent preprints. I spot-checked figures, not every source.

## 1. What a desk is for

A desk is a test of one idea, its DNA, run with money. The system has five jobs:

1. Put in front of the PM the companies the DNA is about.
2. Tell the PM true facts about them.
3. Turn the PM's judgement into sized trades, inside limits you set.
4. Look after holdings the way the DNA's horizon calls for.
5. Keep an honest record, so you can judge whether the idea works.

The machinery itself should hold no opinion about which stocks are good. That belongs to the DNA and the PM. Today the machinery has opinions of its own that no DNA asked for:

- a momentum-weighted score decides which 50 names the PM sees;
- the tightest of four stops, usually 6–7%, holds every position;
- short-term flags such as "3 closes below the 5-day average" push the PM to sell.

On a fast desk those happen to fit. On a 3–5 year desk they fight the DNA. Agentic's only four sells were all losses, held a median of 4 days, and every one began with one of those flags.

## 2. What the evidence says about the AI's part

- **Old backtests prove nothing.** Models remember past prices, and agent returns drop about half after a model's training cutoff. Only a desk's forward record counts.
- **Careful tests mostly find no edge for an AI picking stocks on its own.** The cleanest positive result uses the model to read and vet a shortlist, with code doing the sizing and risk.
- **The model copies what it's shown.** It leans toward any score in its prompt, toward names near the top of a list, and toward famous names. MCR shows the same: on MAX and MAX2, about half of all buys came from the top 10 of the 50 names shown, 2.4 times an even spread.
- **Memory can make it worse.** An agent that stores every past mistake, or writes its own lessons from bare right-or-wrong feedback, tends to lock in false beliefs. Your approval gate on lessons is the right instinct.
- **Stops depend on style.** Tight stops cost money on single stocks held for years: below about 10% they mostly catch noise, once costs are counted. On momentum strategies stops do help. MCR agrees: names sold on stop breaches, mostly on MAX, MAX2 and Asymmetric, trailed the S&P by a median of about 11% over the next 60 sessions. So the answer is a different exit rule per desk, not getting rid of stops.
- **Sizing belongs in code.** Managers' best ideas do beat the rest of their book. But free-hand sizing usually subtracts value, and equal weight plus a small, rule-based tilt for conviction beats it.

So the AI does the reading and judging, code does the numbers, and the AI never sees a number it would just copy.

## 3. The design, stage by stage

### A. Creation becomes a charter you approve

The interview reads the DNA and proposes a short charter, each choice with its reason. You see all of it, change any of it, and only then does the desk exist. After birth it runs one scan and no Analyze.

The charter is about ten choices:

1. **Universe:** industries picked from Yahoo's real list of 145, a market-cap range, named companies to include or exclude, and whether anything outside those industries may enter (off by default).
2. **Fit rule:** a few sentences on what counts as in or out. For your new DNA: "benefits from AI adoption, not a supplier of AI".
3. **Horizon:** days to weeks, months, or years. The horizon sets sensible starting values for 4, 6 and 7.
4. **Lens:** the facts the PM sees first, such as quality and valuation for a long desk, or recent moves for a fast one.
5. **Sizing:** number of positions, target weight, maximum position and cash floor.
6. **Exit rule:** either a price stop (width and trailing) or a thesis review (see F).
7. **Regime:** on or off.
8. **Benchmark.**
9. **Model.**
10. **Memory:** on or off.

The charter is the desk's whole configuration. Settings shows exactly these choices and nothing else. Everything else becomes a fixed rule in code, the same for every desk.

### B. Finding stocks

1. **Universe.** Screen by Yahoo sector, then filter industries locally from each company's own record. This gets around two problems found today: the screener returns nothing for any industry with " - " in its name (every insurance industry except Insurance Brokers), and a wrong sector name silently empties the list, as happened to Paperwork. Add your named companies. Drop the sector-blind ETF backfill. Use the whole exchange listing only for a desk whose charter says "any stock".
2. **Fit check.** A cheap model reads each company's business description against the fit rule and returns in, out or unsure, with one line of reason. Results are saved per company and DNA version, so only new names and DNA edits cost anything. The researcher puts a full pass at well under a dollar per desk.
3. **The eligible list.** What passes, shown to you with the reasons. This is where you see what your DNA means in actual companies, and where you catch the fit check getting it wrong. The research expects about 80% agreement, so read the first list properly.

For your new DNA, the matching industries hold about 716 US companies, 301 of them $2B or bigger. The fit check would trim that further.

### C. What the PM sees, in two rounds

Updated after the second round of research. One pass over 300 cards is the setup with the most known failure modes: accuracy drops well before the length limit, and the bias toward early items survives being told to ignore order.

1. **Screen.** The eligible list in batches of 25–40 one-line cards, with company names hidden so famous names get no head start. The batches are run three times in different orders, and only names picked at least twice go through.
2. **Decide.** The 15–30 survivors are shown with names, compared side by side in two different orders.

The cards hold what the company does, size, valuation, margins, growth and the fit reason. They show no score or rank. The 1-month and 1-year moves are the most likely anchors, so the PM gets them only in round 2. The book is given as facts: holdings, cash and limits.

### D. Deciding

The PM proposes buys and sells. For each buy it gives:

- the thesis;
- its picks ranked against each other, instead of a bare 1–3 conviction label, which research finds is mostly noise;
- what would prove it wrong, written as conditions code can check, such as "gross margin below 30%" or "loses the X contract";
- when to look at it again.

It doesn't choose share counts. Conviction for sizing comes from the ranking and from how consistently the name survived the three screening passes.

### E. Sizing, in code

Target weight times a conviction factor (for example 0.75, 1.0 or 1.5), capped by maximum position, cash floor and maximum positions. The loss-at-stop limit applies only to desks with a price stop.

### F. Holding

- **Price-stop desks** (MAX, MAX2 and Asymmetric look like this today) get one stop. Its width is scaled to how much the stock normally moves and judged on closing prices, it trails up, and the regime stop applies only if the charter turns it on. Never the tightest of four.
- **Thesis desks** get no price stop. Professional managers lose most of their value when they sell: their sales trailed randomly selling another holding by 0.5–1.1% a year, except sales made around earnings. So a price fall only starts a review, and a sale needs a business reason. The starting rules below are judgement and get checked against MCR's history first:
  - **A "prove it wrong" condition is hit:** full review. The case for holding must explain why the condition no longer applies.
  - **Each earnings report:** a light review. A full review follows a sharp 3-day drop (about two standard deviations) or a guidance cut.
  - **A large fall against the market:** 2.5 times the stock's own volatility over six months, kept between 20% and 40%. The researcher's simulation gives about two noise-only reviews a year on a 20-name desk.
  - **A loss of 50% from cost:** a re-check where selling is the default. A loss of 75%, a delisting or a bankruptcy exits automatically. Sizing, not stops, is the real protection.
  - **Scheduled:** at least once a year.

  The review asks "would you buy it today at this price?", without showing cost or gain. The 5-day-average and momentum-fade flags don't apply to these desks.

### G. Rejections in Trade Review

- **Reject:** the PM is told, as facts. This is what happens today.
- **Pass:** the PM never hears about it. It's recorded for you only.
- **Discard Run:** the whole batch is thrown away, and its journal note is marked discarded, so the PM doesn't remember buys that never happened.

### H. The record

The count at each funnel step (universe, eligible, screened in, shown) is on the desk, so a broken screen is obvious the day it breaks.

Judging a desk is harder than it looks. Against the S&P 500, a concentrated desk's return says almost nothing for years: a real 10% a year edge at typical tracking error takes about a decade to stand out from luck. With eight desks running, one will look good by luck alone. So the scorecard leans on:

- **A fair benchmark:** an equal-weight basket of the desk's own eligible list. That roughly halves the noise, which shortens the wait about four times. The S&P stays as the "was it worth more than the index?" line.
- **Grading each decision:** did the picks beat the names the PM saw and passed on? Did sells beat simply holding? How does the desk compare with a random desk drawn from the same list under the same rules?
- **Plain labels:** "Unproven" until at least 12 months and about 40 graded decisions. Stopping a broken desk can happen faster than crowning a good one.

### I. Data the PM is missing

- **Headlines.** News has been empty since Yahoo retired the address yfinance used. Since about November 3 the call raises an error, which MCR hides. Yahoo's search and per-stock RSS still work on the current version, so headlines can come back without the yfinance upgrade.
- **Filings.** SEC EDGAR is free and tags every 8-K with item codes. NVRI's June 1 filing carried the codes for a sale and a spinoff, so a plain check on those codes would have flagged the corporate action MAX bought into.
- **Earnings dates.** Yahoo's are stale. Alpha Vantage and Nasdaq give the full US calendar free, and that is what drives the earnings reviews in F.

The whole stack is free, or $29 a month for a better headline feed.

### J. The PM prompt itself

The candidate list is 71–86% of each prompt. The rest has problems of its own, checked against the saved prompts:

- **A false stop line.** "Currently the regime stop governs every position" is hard-coded on every desk with regime on. It's false on most holdings, and the PM is asked to "set an honest stop" that never applies.
- **A missing block.** The reentry note points to "the RECENTLY SOLD block above", which isn't there.
- **The MAX citation.** MAX cited the same two words, "optimal allocations", as its mandate quote on all 11 buys. The citation check can't catch that.
- **The journal anchors the PM.** Agentic copied a stale cash figure from it, and Paperwork re-proposed the exact share counts of a failed plan.
- **Hard-coded rules and fixed recipes:** Asymmetric's "never empty" line, a fixed "sell 25–50%" trim recipe and "guilty until proven innocent".
- **Wrong labels.** Factor names don't match the field names, and one shares figure is the amount to sell, not the amount held.
- **MAX2's regime.** Its DNA leans on regime, but its regime switch is off, so it gets no regime data.
- **No output enforcement on OpenAI.** Desks on OpenAI models have no enforced output format. Claude desks do.

The recommended structure: fixed rules first, tagged data in the middle, a short task last. That suits both Claude and GPT. Code stays the authority for every rule.

## 4. What goes away

- About half the 185 settings, the ones that do nothing.
- The Settings fields that edit settings nothing reads.
- The generic score as the gatekeeper of the PM's menu.
- ETF backfill.
- The tightest-of-four stop, and short-term flags on long desks.
- Per-desk rules hard-coded in the prompt.
- The false "learned weights" block.
- The automatic Analyze after creation.

## 5. What stays

- The books and the ledger.
- Trade Review.
- You approve every trade.
- The execution limits.
- The lesson approval gate.
- Desks stay independent of each other.

## 6. Honest limits

- **None of this creates an edge.** It makes each desk a fair test of its own DNA. Some DNAs will still lose, and the honest response then is to pause or delete them, not to tune them.
- **The fit check is an AI judgement.** It will be wrong sometimes, so the eligible list needs your eye.
- **Hiding the score is a bet.** It could still carry signal that the PM is right to follow. A cheap test settles it: give the PM the same menu twice in different orders and compare the picks.
- **About your DNA (what the desk would be testing, not advice):** the research finds AI exposure can be measured from company text, but finds no evidence it has predicted returns since the theme went mainstream. In February 2026, insurance brokers fell 10.7% in a week on fears that AI would hurt them. The market is arguing about exactly these sectors, so the desk would be a real test.

## 7. Existing desks

New behavior is opt-in. Every existing desk keeps working as it does now. When the charter exists, each desk gets one drafted from its DNA and current settings, and moves over only when you approve that desk's charter. MAX's config changes still need your OK.

## 8. Order of work, cheapest proof first

1. **Small fixes, one release:**
   - remove the automatic Analyze after creation;
   - add Pass and Discard Run;
   - correct the false prompt lines: "learned weights", "the regime stop governs every position" and the missing "RECENTLY SOLD" reference;
   - turn on enforced output for OpenAI desks;
   - fix the screener (sector screen, local industry filter, names checked against Yahoo's list);
   - bring headlines back through Yahoo search.

   Fixing the screener changes Paperwork's and Agentic's candidate lists, so I'd ask you per desk before it applies to them.
2. **Prove the fit check before building on it:** run it read-only on your new DNA's 716 companies and show you the eligible list with reasons. It asks four separate questions per company: fits the industries, user or supplier of AI or at risk from it, size of the labor cost, keeps the savings. The verdict follows by rule, and two models rate every name so you see their disagreements. You label about 100 companies, sampled near the boundary, to measure it. If it can't get about 80% right, the desk keeps the industry list with an AI-role flag instead of a verdict. Optionally, the order test on one desk's saved prompt, which costs a few PM calls.
3. **The charter and the creation review screen,** then create the new desk with it.
4. **The two-round menu and the restructured prompt,** tested by replaying saved prompts several times against their normal run-to-run variation.
5. **Thesis-style holding** for long desks, with EDGAR events and the earnings calendar feeding the reviews.
6. **The honest scorecard:** own-list benchmark, graded decisions, and a random-desk comparison.
7. **Remove the inert settings,** and make Settings show the charter.

Each step is one release, and you get a go or no-go before each.

## 9. Decisions only you can make

1. Should the PM stop seeing scores and ranks? My view: yes.
2. A cheap-model fit check, with the eligible list shown to you? My view: yes.
3. An exit rule per desk, price stop or thesis review? My view: yes.
4. Pass and Discard Run in Trade Review? My view: yes.
5. Start with step 2, the fit check on your new DNA, so you can see it work before anything is built? My view: yes.
6. Three desk-specific calls the prompt review raised:
   - Should Asymmetric keep "never be empty"?
   - Should MAX2's regime switch match its regime-based DNA?
   - Should MAX's character-style DNA get a plain mandate line the PM can actually cite?
