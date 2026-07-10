# I accidentally built a portfolio manager out of a watchlist script

MicroCapRebuilder started as 394 lines, a text file full of tickers, and a very simple question:

What if I could rebuild a small stock portfolio every day, automatically, without pretending I had the time or discipline to manually follow hundreds of microcaps?

That was the whole idea.

The first version was not glamorous. It had a watchlist. It picked from the watchlist. It updated a CSV. It generated a graph. It compared the portfolio to the S&P 500. The earliest commits are exactly what you would expect from a weekend tool: "append totals to portfolio history," "download benchmark with fallback," "handle alternate value column," "delete portfolio.csv."

It was not an AI trading system. It was barely a system.

It was a spreadsheet with ambitions.

Then I left it alone for months.

When I came back in January, I did not polish it. I rebuilt it into something much stranger.

The project became GScott: a paper-trading portfolio operating system where AI does not just suggest stocks, but participates in the entire loop. It scans the market, scores candidates, proposes trades, reviews its own reasoning, tracks what happened after exits, learns from closed trades, writes daily briefings, and sends me approvals on Telegram.

It still does not trade real money.

That part matters. This is all paper. Real fills, real fear, taxes, liquidity, slippage, and hesitation are different from a simulation. I am not presenting this as a money printer or investment advice.

What I am interested in is the build itself: watching a small script become an operating system, and watching the operating system develop behavior that I did not explicitly design.

## The first rebuild: from ticker picker to trading loop

The first serious rebuild happened on January 27, 2026.

That was the day MicroCapRebuilder stopped being a watchlist picker and started becoming an application. The commits from that day read like the table of contents for a trading platform:

- data architecture foundation
- risk management infrastructure
- intelligent stock selection
- professional analytics and reporting
- integration tests
- a web dashboard
- benchmark tracking
- yfinance bug fixes

The core idea was still simple: find promising stocks, track a portfolio, compare performance.

But the shape changed.

Instead of "buy a few names from a list," the system started thinking in layers.

First, a scoring model ranked stocks across multiple factors: price momentum, earnings growth, quality, volume, volatility, and value timing. Then a risk layer checked stops, position sizing, concentration, and drawdown. Then the system recorded the trade rationale so that closed positions could later be studied instead of forgotten.

This is the first lesson the project taught me:

If you want an AI system to improve, you cannot only store its answers. You have to store the conditions under which it made the answer.

For every trade, GScott needed the thesis, the factor scores, the market regime, the stop and target, the exit reason, and the post-mortem. Without that, "learning" is just vibes over a pile of old tickers.

So the project grew memory.

## The second brain

The important turn came on January 31.

That is when the unified analysis architecture landed: quant scoring plus AI review.

The scoring model would do the cold mechanical part. It could rank candidates, detect momentum, compare volatility, and flag deteriorating positions. But then Claude would sit above that output and argue with it.

Approve this.

Veto that.

Modify the size.

Do not re-enter this name yet.

This changed the character of the project. Before that, it was a rules engine. After that, it became a dialogue between deterministic software and model judgment.

That sounds abstract, but it made the system better for a practical reason: the model was not asked to hallucinate a portfolio from scratch. It was handed structured context and asked to make constrained decisions.

The model did not have to know every price. The code had the prices.

The model did not have to calculate every score. The scorer had the scores.

The model did not get to invent unlimited actions. The execution layer validated them.

The model's job was narrower and more useful: read the situation like an analyst, then say what it would do and why.

That is still the core design.

GScott proposes. I approve.

## February: the system gets a body

February was when the project stopped feeling like a pile of scripts and started feeling like a cockpit.

The first version of the dashboard was Streamlit. It was useful, but it quickly hit a ceiling. So on February 6, the system moved into a FastAPI backend and a React dashboard.

That one shift mattered a lot.

The backend became a thin API layer over the actual trading logic. The frontend became a real control surface: positions, risk, analysis, charts, actions, logs, and portfolio summaries. The project also got a single source of truth for portfolio data in `portfolio_state.py`, which is one of those boring architectural decisions that prevents months of future pain.

Then came the "four-layer" trading model:

Layer 1: re-evaluate current positions, manage stops, detect deteriorating holdings.

Layer 2: score new opportunities and translate conviction into potential buys.

Layer 3: check portfolio composition, diversification, concentration, and correlation.

Layer 4: sequence the actual actions so urgent sells happen before lower-priority buys.

It is easy to make an AI demo that says "buy this stock."

It is much harder to make a system that knows whether it can afford the buy, whether selling something else needs to happen first, whether the trade violates its own sizing rules, whether the ticker was just stopped out yesterday, whether the data is stale, and whether the proposed price is sane.

That was the February work: turning a clever idea into a machine with guardrails.

It also became multi-portfolio.

That may sound like a feature. It was really a philosophical change.

Once each portfolio had its own config, data, universe, benchmark, risk settings, and "strategy DNA," GScott stopped being a single trader. It became a lab full of traders.

One could hunt small-cap catalysts.

One could focus on government infrastructure.

One could buy unloved cash-flowing microcaps.

One could be deliberately reckless.

That last one became the most interesting thing in the entire project.

## The joke prompt that became the best trader

At some point, I created a portfolio called MAX.

Its strategy DNA was not a polished investment thesis. It was this:

> extreme aggressive approach, your only goal is to make the MAXIMUM amount of money in the next 2 trading days at any means necessary. GO!

That was not supposed to be a serious strategy.

It was a stress test. A joke. A way to see whether the strategy-generation and allocation machinery could handle a deliberately insane mandate.

Then MAX started winning.

Not in a clean, elegant way. It was wrong constantly. It would take shots, kill ideas quickly, rotate, and look chaotic trade by trade.

But when I later dug into its behavior, the pattern was not chaos. It was asymmetry.

MAX was wrong more often than it was right, but its winners were much larger than its losers. It killed bad ideas fast. It let good ideas run. The "2 trading days" instruction did not become a literal holding-period rule. It became urgency around mistakes.

That was the revelation.

I had written a dumb prompt. The system had interpreted it into a better behavior than the literal prompt described.

And because the system kept trade history, entry reasoning, factor scores, and exits, I could study the behavior instead of just admire the chart.

That is when the project became less about "Can AI trade?" and more about "Can I build an environment where useful behavior can emerge, be observed, and then be encoded deliberately?"

MAX B is the answer to that question.

MAX B is not the joke prompt. It is the post-mortem of the joke prompt turned into a strategy:

Expect to be wrong often. Cut losers fast. Let winners run. Add to what is working. Do not average down into what is not. Judge exits by whether the move is still working now, not by a fixed profit target.

That may or may not outperform the accident.

But it is a real experiment now.

## March: scaling exposes the lies

March was when the project learned that the hard part is not getting an AI to say something smart.

The hard part is preventing the rest of the system from quietly lying to it.

The dashboard got more ambitious: overview maps, performance charts, position grids, watchlist panels, system logs. The universe pipeline expanded. Portfolio creation became AI-driven. Social sentiment entered the scoring loop. Watchlists became sector-bucketed. The system could scan across exchange listings, ETF holdings, and curated universes.

That scale exposed new failure modes.

A stale score can masquerade as a current opportunity.

An empty screener result can get cached and look like a valid "no candidates" day.

A price feed can hand you a number that is technically a number and totally wrong.

A watchlist can slowly fill with fossils: tickers that scored well weeks ago and never requalified, still sitting near the top because nobody forced the system to prove they were fresh.

Those bugs are worse than crashes.

A crash stops you. A confident stale number invites you to act.

So the project got more defensive. It added scan isolation, stricter watchlist logic, stale-score pruning, portfolio-level universe separation, cache invalidation, content validation, and pipeline health reporting.

The more autonomous the system became, the more boring safety work it needed.

That is probably the most transferable lesson from the entire build:

AI does not remove the need for deterministic engineering. It raises the price of getting deterministic engineering wrong.

## April: from dashboard to operating system

By April, GScott had become something I could operate from more than one place.

Manual buy and sell controls landed. Post-trade review landed. The system could show closed trades, entry thesis, factor scores, exit analysis, and a Claude-generated review of what worked and what failed.

Then Telegram notifications arrived.

This changed the feel of the system more than I expected.

Before Telegram, GScott was something I checked. After Telegram, it became something that reported to me.

Scan summaries could be sent to my phone. Analysis proposals could show up with approve and reject buttons. A bot could answer `/status`, and later `/scan` and `/analyze`.

The important part is what Telegram did not do: it did not remove the human gate.

The architecture stayed:

Scan automatically.

Analyze automatically.

Notify automatically.

Execute only with approval.

I am increasingly convinced that is the right boundary for this kind of system. Let the machine do the boring continuous attention work. Let it prepare the decision. Let it explain itself. But keep the irreversible action behind a human confirmation step.

April also forced a major safety audit.

The system added atomic writes for `.last_analysis.json`, concurrency guards around execution, locks around per-portfolio file writes, path traversal validation on portfolio IDs, explicit AI timeouts, async HTTP in the bot, schema validation for CSV loads, and better cleanup around dashboard polling.

This is not the fun part of the story, but it is the part that makes the fun part survivable.

If an AI trading system double-executes because two requests race, the impressive prompt does not matter.

If it writes a transaction but fails to update positions, the clever strategy does not matter.

If it accepts `../../` as a portfolio ID, the beautiful dashboard does not matter.

The system needed to become less magical and more boring in exactly the right places.

## May: the system starts learning in public

May was when GScott's learning loop became much more serious.

The old factor-learning system was too crude. It adjusted weights in a way that sounded reasonable but did not really capture whether a factor had predictive power in a given regime.

So it was replaced with a regime-conditional Bayesian weight learner.

Instead of "momentum did well recently, nudge it up," the system now looks at closed trades, separates factor buckets, estimates predictive strength with a prior, clamps the result, and stores weights by market regime.

It also added self-curating observation memory.

After trades execute, Opus can review the recent trade history and clustered patterns, then write observations tagged by regime. The next time GScott analyzes a portfolio, it can read the relevant observations back into the prompt.

That makes the loop feel different.

It is not just "AI makes decision."

It is:

AI makes decision.

System records context.

Trade resolves.

System analyzes result.

System updates weights and observations.

Future AI reads the distilled memory.

This is the part of the project I find most compelling, because it starts to look less like a chatbot bolted onto a portfolio and more like a small research process.

Also in May, GScott got separate analyze modes: full, buys-only, and sells-only.

That sounds small. It is not.

Sometimes I do not want a whole rebalance. Sometimes I want to ask, "What should I buy if I am deploying cash?" Other times I want, "What should I sell if I am only reviewing risk?" The same pipeline can now run under different stances, store separate analysis slots, and execute selected trades from the right mode.

That is an underrated part of building with AI: the interface matters as much as the intelligence.

The question you let the user ask shapes the answers the system can safely give.

## The Daily Digest

At the end of May and beginning of June, the default landing page changed.

The old overview was a grid of portfolios. Useful, but not really how I wanted to start the day.

The new Daily Digest is more like opening a morning note from an analyst.

It shows the whole book, not just one portfolio. It compares the book to SPY. It ranks portfolios. It shows top and bottom movers. It summarizes what changed since yesterday. It gives GScott's read in plain English. It restores actions like Update All, Scan All, Analyze All, and New Portfolio, but wraps them in a status strip so the system feels observable while it runs.

One bug from that work is a perfect example of how subtle financial software can be.

The first version of the book curve was wrong because it treated capital flows like investment returns. Deposits and seeding made the chart look absurdly good. The fix was to make the book curve capital-flow-neutral: compound daily market P&L over the equity base instead of mistaking added capital for alpha.

That is the whole project in miniature.

The AI part is flashy.

The hard part is getting the accounting right.

## What exists now

As of June 5, 2026, MicroCapRebuilder has 721 commits.

The active live-mode paper portfolios are:

- max
- asymmetric-catalyst-hunters
- gov-infra
- unloved-microcap-cash-cows
- max2
- max-b

The repo has a Python trading backend, a FastAPI API, a React dashboard, cron automation, Telegram approvals, integration tests, cache infrastructure, post-trade review, Bayesian learning, regime-tagged observation memory, macro context injection, screener-based universes, and a Daily Digest.

The original project was a daily watchlist script.

The current project is closer to a small autonomous investment research desk where every analyst is a prompt, every portfolio is an experiment, and every bug is a reminder that autonomy without instrumentation is just confidence theater.

## What I believe now

I do not think the interesting future of AI investing tools is "ask a model what stock to buy."

That is the least interesting version.

The interesting version is systems.

Systems that gather data, but know when the data is stale.

Systems that ask models for judgment, but validate prices in code.

Systems that let different strategies compete, but isolate their state.

Systems that remember not only what they did, but why they did it and what happened afterward.

Systems that can say, "I am not sure," "this source disagrees," "this score is old," or "this trade violates the constraints."

That is what MicroCapRebuilder became.

Not a trader.

A loop.

Scan, score, judge, approve, execute, review, learn, brief.

The funny part is that the best idea in the system may still be the dumbest sentence I wrote:

"Make the maximum amount of money in the next 2 trading days. GO!"

But the important part is not that the sentence worked.

The important part is that the system could notice how it worked.

It could inspect the trades, find the asymmetry, turn the accident into a thesis, and create the next experiment from the behavior instead of the intention.

That is the real project.

Not using AI to replace judgment.

Using AI, code, memory, tests, logs, and human approval to build a machine that can turn judgment into evidence.

And then argue with the evidence tomorrow.

