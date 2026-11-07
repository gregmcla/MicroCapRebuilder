# How a desk finds and holds stocks today: the settings map

2026-11-07. Read-only. Code: main at 1472cad5a, the code the server runs as v51. Settings: the live `config.json` of all seven desks (six active, plus paused Unloved), copied from the server this morning. Five tracers read the code, one area each. Their full tables, with file and line for every setting, are in [settings-map/](settings-map/). The findings marked **checked** below I confirmed myself against the code and the live books. The others come from a tracer and have not been re-checked yet.

## The short answer

The DNA decides much less than it looks like it does. It shapes a desk in three places: the AI interview at creation, the PM's prompt, and the PM's own judgement. Everything between the market and the PM runs on the same generic machinery for every desk. That machinery is momentum-weighted and mostly the defaults. After the PM decides, a fixed stop system overrides the stop the PM asked for.

The seven desks hold 185 different settings between them. The dashboard can change 21 of them. About half the 185 change nothing on today's desks: they are never read, read only on a path these desks don't take, shown but not used, or kept only as a record.

## The funnel, step by step

1. **The universe.** Every scan builds a fresh list of candidates from four sources:
   - the Yahoo screener, using the sectors and industries the interview chose at creation;
   - the top holdings of a set of ETFs, added with no sector filter, so any company in those funds gets in (an empty ETF list means all 34 defaults, not none);
   - 5 to 15 seed names from the interview;
   - on MAX and MAX2, every US exchange listing as well.
2. **Filters.** Price, volume and market cap floors, plus a few fundamentals checks. They're the same kind of filter on every desk.
3. **Scoring.** Every survivor gets the same six-factor score: momentum, earnings growth, quality, volume, volatility and value timing. Agentic, Paperwork and Durable still carry the untouched starting weights, with momentum the largest at 25% (**checked**). Weighted by how much each factor actually varies between stocks, momentum explains 40–58% of the score's spread, while earnings and quality together explain 13–18% (tracer, measured on the Mac's older copy of the universe).
4. **The watchlist.** The top-scoring names, up to 150–500, with a 25% cap per sector.
5. **What the PM sees.** At Analyze the watchlist is re-scored, sorted and cut to the **top 50**. The PM gets those 50 with their factor scores, fundamentals and decision price. It gets no price history, and no news, which has been empty since about October 1.
6. **The PM decides.** The DNA sits word for word at the top of its prompt. The only mechanical DNA check confirms that the PM quoted the DNA word for word and cited real numbers. It does not check that a stock fits the DNA.
7. **Guards.** Position caps, loss-at-stop, max positions, cash floor and the reentry guard resize or drop proposals.
8. **Holding.** Stops are a separate system. See the first finding below.

No scan, universe or watchlist code reads the DNA text. After creation, a DNA edit re-proposes only the market-cap range, never the sectors or industries.

## What's wrong right now

**1. The stop the PM asks for is never the stop in force (checked).** The system keeps a fixed stop, a trailing stop, a volatility stop and a regime stop, and uses the tightest one. The volatility stop always exists and is never more than 10% below cost. The regime stop is 7% while the market reads sideways. On the live books, the PMs set stops 12–13% below cost, and the stop in force is 6–7% on nearly every holding. Two examples:

- Durable's ABBV has a PM stop 13.6% below cost and an effective stop 7% below.
- Paperwork's BRO has a PM stop 13.0% below cost and an effective stop 7% below.

The 25% stop on Agentic and Paperwork, MAX2's 18% and Durable's 15% can never fire. The PM isn't told any of this. A stop breach doesn't sell automatically. It becomes a flag the PM acts on, so a long-horizon desk is told to reconsider names on a 7% dip.

**2. The PM is told its weights were learned when they weren't (checked).** On Agentic, Paperwork and Durable the prompt shows a block headed "LEARNED FACTOR WEIGHTS" that says the learner "raises the weight of factors that preceded YOUR wins". The weights shown are the starting defaults every desk is born with.

**3. Paperwork's screener can't find its own DNA (checked).** Its sectors include "Financials", and its industries include "Insurance Brokers" and "Payroll & HR Services". "Financials" isn't one of Yahoo's sector names. A stock has to match both a sector and an industry, so the brokers and payroll firms never match. The live screener returns 15 names, all industrial distributors: GWW, FAST, FERG and the like. The rest of Paperwork's 80-name watchlist comes from ETF holdings ranked by the generic score, and 16 of the 80 are healthcare names. Agentic's sector list has the same kind of problem ("Consumer Discretionary" and "Consumer Staples" aren't Yahoo names). Its 150-name watchlist includes 32 healthcare and 19 utility names (**checked**).

**4. Settings that look like they work but don't (tracer).**

- `min_score_threshold` is written on every trace and filters nothing.
- The 18 regime weights are shown on the dashboard, but the scorer never uses them.
- The Settings screen's Discovery fields edit `universe.filters`, which the scan never reads. MAX, for example, shows a 500-share volume floor while the scan uses 100,000.
- The Settings label for the stop says the PM's allocation uses it. It doesn't, because the PM is never told that number.
- On Asymmetric and Unloved, editing the stop or the allocation silently changes the hard loss-at-stop limit, because that limit is calculated from the two.

**5. Prompt rules hard-coded by desk name (tracer).**

- Asymmetric's prompt has a fixed line saying it "must not have an empty portfolio".
- MAX's prompt leaves out the factor-efficacy block.
- When the regime is on, a fixed sentence says "the regime stop governs every position". That's false wherever a tighter stop wins.
- Nothing rebuilds the factor-efficacy numbers on a schedule, so the four desks with memory on may be reading weeks-old efficacy figures.

**6. Rejections (tracer, matches what I found yesterday).** Every proposal you uncheck at commit goes into the PM's prompt for 30 days. The only way to throw a batch away without that is to run Analyze again. A rejection saved in Trade Review but never committed is never fed back.

**7. Smaller things (tracer).**

- A ticker that appears as both a buy and a sell throws away the whole plan.
- Agentic and Paperwork drop any company over about $1 trillion from discovery.
- On Agentic, Paperwork and Durable the 25% per-sector cap is fixed in code, whatever the setting says. Names cut by it aren't replaced.

## What creation does today (tracer, matches my own read)

The interview reads the DNA and sets:

- the name and refined DNA;
- a universe preset;
- stop, allocation, loss-at-stop, max position and max positions;
- screener sectors and industries, which nothing checks against Yahoo's real names;
- 5 to 15 seed tickers.

Everything else comes from the preset, which has the same scoring weights in all six presets, or from the template config and code defaults. That covers the scan types, the 20% take-profit, the stop layers, the 500-slot watchlist and the 3,000-name scan. The interview also writes a watchlist note, which is then thrown away. After birth, the desk runs a full-universe scan and then a full Analyze.

## What this means for the new desk

Created today, the AI-beneficiaries DNA would get:

- an interview-picked list of sectors and industries that may not match Yahoo's names, as happened on Paperwork;
- ETF holdings from any sector;
- a momentum-weighted ranking deciding which 50 names the PM sees;
- a 6–7% stop in force on a 3–5 year thesis.

Each of these works against the DNA before the PM gets a say.

## A shape to discuss (not decided)

Roughly, the settings sort into three groups:

- **Should follow the DNA, chosen at creation and shown to you before the desk goes live:** what goes into the universe (real industries, checked against Yahoo, plus whether ETF backfill is allowed at all), how candidates are ranked before the PM sees them, the stop width, position size, max positions, loss at stop, and the benchmark.
- **One fixed rule for every desk:** scan budget, data-quality filters, the per-trade guards, the board-shrink guard, and the scan schedule.
- **Delete:** the settings that do nothing (about half), the dashboard fields that edit settings nothing reads, and the per-desk rules hard-coded in the prompt.

Three real choices sit underneath that:

1. **Ranking.** Should a generic score choose the PM's 50 at all? Options: weights set from the DNA at creation; showing the PM the whole screened list, which works if a real industry screen is small enough (not yet measured); or a cheap DNA-fit pass that ranks names by how well they match the DNA.
2. **Stops.** Should the stop the DNA and the PM choose be the stop in force, with the volatility and regime stops only for desks that ask for them?
3. **Creation.** Should creation become a review step, where you see every setting that matters with the interview's reason and change any of them before the desk exists, with no automatic Analyze?

Fixes 1 to 3 above can also ship by themselves, ahead of any redesign.
