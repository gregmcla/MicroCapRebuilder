# What a desk should do: a redesign proposal

2026-11-07. For discussion. Nothing here is built or decided.

Inputs:

- the settings map from this morning: [2026-11-07-settings-map.md](2026-11-07-settings-map.md);
- MCR's own record, measured on the server today: [redesign-research/mcr-own-evidence.md](redesign-research/mcr-own-evidence.md);
- three research reports, with sources and an evidence-strength note on every claim: [AI as portfolio manager](redesign-research/ai-as-portfolio-manager.md), [stops, sizing and turnover](redesign-research/stops-sizing-turnover.md), and [universe and ranking](redesign-research/universe-and-ranking.md).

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

### C. What the PM sees

- **Every eligible name, as a one-line card:** what the company does, size, valuation, margins, growth, its 1-month and 1-year moves, and the fit reason.
- **No score and no rank.** Names are grouped by industry and shuffled each run.
- **If the list is too long** (more than about 150), the desk's lens narrows it, and the narrowing is shown on the desk.
- **The book as facts:** holdings, cash and limits.

### D. Deciding

The PM proposes buys and sells. For each buy it gives:

- the thesis;
- a conviction level of 1, 2 or 3;
- what would prove it wrong;
- when to look at it again.

It doesn't choose share counts.

### E. Sizing, in code

Target weight times a conviction factor (for example 0.75, 1.0 or 1.5), capped by maximum position, cash floor and maximum positions. The loss-at-stop limit applies only to desks with a price stop.

### F. Holding

- **Price-stop desks** (MAX, MAX2 and Asymmetric look like this today) get one stop. Its width is scaled to how much the stock normally moves and judged on closing prices, it trails up, and the regime stop applies only if the charter turns it on. Never the tightest of four.
- **Thesis desks** get no price stop. A review is triggered by:
  - a fall against the benchmark that is large for that stock;
  - an earnings report;
  - one of the PM's own "what would prove it wrong" conditions;
  - the scheduled review date.

  The PM is told plain facts, such as "down 18% against the S&P since you bought, earnings Tuesday", never "breach". The 5-day-average and momentum-fade flags don't apply to these desks.

### G. Rejections in Trade Review

- **Reject:** the PM is told, as facts. This is what happens today.
- **Pass:** the PM never hears about it. It's recorded for you only.
- **Discard Run:** the whole batch is thrown away, and its journal note is marked discarded, so the PM doesn't remember buys that never happened.

### H. The record

Each desk shows its return against its own benchmark, plus the count at each funnel step: universe, eligible and shown to the PM. That makes a broken screen obvious the day it breaks.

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
   - correct the false "learned weights" text;
   - fix the screener (sector screen, local industry filter, names checked against Yahoo's list).

   Fixing the screener changes Paperwork's and Agentic's candidate lists, so I'd ask you per desk before it applies to them.
2. **Prove the fit check before building on it:** run it read-only on your new DNA's 716 companies and show you the eligible list with reasons. Optionally, the order test on one desk's last menu, which costs a couple of PM calls.
3. **The charter and the creation review screen,** then create the new desk with it.
4. **Thesis-style holding** for long desks.
5. **Remove the inert settings,** and make Settings show the charter.

Each step is one release, and you get a go or no-go before each.

## 9. Decisions only you can make

1. Should the PM stop seeing scores and ranks? My view: yes.
2. A cheap-model fit check, with the eligible list shown to you? My view: yes.
3. An exit rule per desk, price stop or thesis review? My view: yes.
4. Pass and Discard Run in Trade Review? My view: yes.
5. Start with step 2, the fit check on your new DNA, so you can see it work before anything is built? My view: yes.
