# The Portfolio That Taught Me What I Was Building

Most projects do not begin as the thing they become.

MicroCapRebuilder began as a script.

Not an app. Not a platform. Not an AI agent. A script.

It had a watchlist of tiny public companies, a few CSV files, and a job: rebuild a small portfolio from the list, update the numbers, and draw a chart against the market. It was the kind of thing you build because you are annoyed with yourself. I wanted to follow more microcaps than I had time to follow. The obvious solution was to make a machine do the remembering.

That was all.

The first version did not think. It did not have a personality. It did not learn. It was a little mechanical clerk that moved tickers around and wrote down totals.

Then I left it alone.

When I came back months later, something had changed. Not in the code. In my ambition for it.

I no longer wanted a script that tracked a portfolio. I wanted a system that could run one.

That sounds like a small distinction, but it is the whole story.

Tracking a portfolio is accounting. Running a portfolio is judgment.

Accounting asks: what happened?

Judgment asks: what should happen next?

So the project started growing organs.

First came the scoring model. It looked at momentum, volume, volatility, quality, earnings growth, and value timing. This was the cold part of the machine. It did not care about stories. It just ranked things.

Then came risk. Stops. Position sizing. Concentration limits. Capital preservation. The things you add after you realize a machine that only knows how to buy is not a trader. It is a liability.

Then came memory. Every trade needed a reason. Every exit needed an explanation. Every closed position needed a post-mortem. Without that, the system could not learn anything. It could only repeat itself with more confidence.

The biggest change came when I added a second brain.

The scoring model would produce candidates. Then Claude would review them.

Approve this.

Veto that.

Resize this.

Do not buy that one again; it just failed for the same reason.

This was the moment the system became interesting.

Not because the AI was magic. The useful part was almost the opposite. The AI was useful because it was constrained.

It did not have to invent prices. The code had prices.

It did not have to invent scores. The model had scores.

It did not have to execute trades. The execution layer did that, after validation.

Its job was judgment inside a box.

That is a much better shape for AI than "be smart about everything."

The system became a conversation between two kinds of intelligence: deterministic code and probabilistic judgment. The code was good at being exact. The model was good at noticing when the exact answer was missing the point.

That combination is surprisingly powerful.

It is also surprisingly dangerous if you do not build the boring parts.

A model can be wrong in dramatic ways. But software is more often wrong in quiet ways. Quiet wrongness is worse.

A stale price looks like a price.

An empty scan result looks like a clean scan.

A six-week-old score looks like conviction.

A cached failure looks like a fact.

The project taught me that the scariest bugs in an AI system are not hallucinations. They are stale data with good posture.

If a model says something absurd, you may catch it. If a dashboard shows a number in the right font, you believe it.

So GScott, as the project came to be called, became more defensive. It learned to distrust its inputs. It added cache invalidation, price sanity checks, per-portfolio locks, atomic writes, schema validation, stale-score pruning, path validation, execution guards, and tests around the analyze-to-execute path.

This is not the glamorous part. But it is the part that matters.

Autonomy does not reduce the need for correctness. It compounds the cost of being incorrect.

As the system got safer, it also got bigger.

It stopped being one portfolio and became many. Each portfolio had its own capital, benchmark, universe, risk settings, and strategy DNA.

This changed everything.

A single AI portfolio is a toy. A set of portfolios is a lab.

One portfolio could hunt unloved microcap cash cows. Another could look for government infrastructure winners. Another could chase small-cap catalysts. Another could run the same strategy with a different model. The system became less like a trader and more like an ecology of traders.

The strangest one was MAX.

MAX began as a joke.

Its entire strategy was basically: make as much money as possible in the next two trading days. GO.

I expected it to be stupid.

Instead it became the most interesting portfolio in the system.

At first it looked chaotic. It traded aggressively. It was wrong often. It would buy something, change its mind quickly, and move on. If you watched individual trades, it did not look wise.

But the aggregate behavior was not chaotic. It was asymmetric.

MAX was not trying to be right all the time. It was trying to make being right matter more than being wrong.

It cut losers quickly. It let winners run. It added to positions that were already proving themselves. It did not treat a fixed profit target as sacred. It seemed to understand, in behavior if not in words, that the point was not to win arguments with each trade. The point was to shape the distribution.

That was the most important lesson of the whole project.

The system did not merely follow instructions. It interpreted them.

The "two trading days" line did not become a literal holding period. It became impatience with failure. That is a much better interpretation than the one I would have hardcoded.

This is one of the strange things about building with AI. Sometimes the vague instruction is not a bug. Sometimes it is room for judgment.

But you only get to learn that if the system records what happened.

If I had only looked at the config, I would have misunderstood MAX. The config said one thing. The behavior said another. The behavior was the truth.

So I did what you do when an accident teaches you something. I made it deliberate.

MAX B is the post-mortem of MAX turned into a strategy. It says explicitly what MAX discovered accidentally: expect to be wrong often, cut losers fast, ride winners, press what works, and judge exits by whether the move is still alive.

I do not know yet whether the deliberate version will beat the accident.

That is the experiment.

This is another thing the project taught me: the goal of an AI system is not to make a perfect decision once. It is to create a loop where decisions become evidence.

Scan.

Score.

Judge.

Approve.

Execute.

Review.

Learn.

Brief.

Repeat.

That loop is the product.

The dashboard now feels less like a dashboard and more like a morning meeting. GScott summarizes the whole book. It compares the portfolios to the market. It shows what moved, what changed, what needs attention. It can send analysis to my phone. I can approve or reject proposals from Telegram. It writes notes to itself after trades. It updates factor weights by regime. It remembers observations from old mistakes.

The original version rebuilt a microcap portfolio.

The current version rebuilds its own understanding of the portfolio.

That is the real evolution.

I started by trying to automate attention. I ended up building something closer to a research process.

Not a replacement for judgment. A machine for producing better judgment.

There is an important difference.

The bad version of AI investing is asking a model, "What should I buy?"

The better version is building a system that asks:

What do we own?

Why do we own it?

What changed?

What did we believe when we bought it?

Was that belief right?

What kind of mistake was it?

Have we made this mistake before?

Is this score fresh?

Is this price real?

Is this action allowed?

What would we do if we had no ego?

Those questions are much more valuable than a ticker.

The funny thing is that MicroCapRebuilder still has the same basic desire inside it that it had on day one. It is still trying to solve the problem of limited attention. There are too many companies, too many prices, too many small signals, too many ways to forget why you did something.

The difference is that now the machine does not merely remember the tickers.

It remembers the reasoning.

And sometimes, when the reasoning and the behavior disagree, it has enough history to notice.

That may be the most useful thing any AI system can do: notice what you are actually doing.

Not what your config says.

Not what your strategy deck says.

Not what you think you believe.

What your decisions reveal.

MicroCapRebuilder began as a script for rebuilding a portfolio.

It became a system for rebuilding conviction.

