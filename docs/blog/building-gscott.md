# The best trader I have is a sentence I wrote as a joke

The best-performing trader in my system is a sentence I typed without thinking. It manages five million dollars (on paper), it's roughly doubled the market, and its entire investing philosophy — the whole thing, the complete strategic mandate — is this:

> *Extreme aggressive approach. Your only goal is to make the MAXIMUM amount of money in the next 2 trading days, by any means necessary. GO!*

I wrote that to test whether a feature worked. It was supposed to be a throwaway. Three months later it was beating every carefully-engineered strategy I'd built, and I had to sit down and do forensics on it — on a thing I'd made — to figure out what it had actually learned to do. That investigation is the most interesting thing that's happened to me in a year of building this, so let me back up and tell it properly.

## What the thing is

I have a system that lets Claude run stock portfolios. Not "suggest a stock once." Run them — discover candidates, decide what to buy, size the positions, cut the losers, ride the winners, week after week. It started, almost two years ago, as the dumbest possible version of this: a Python script that read a list of microcap tickers, picked a few, wrote them to a CSV, and compared the total to the S&P. That was it. The first commits are things like *"Delete portfolio.csv"* and *"Add files via upload."* I named it MicroCapRebuilder because all it did was rebuild a small portfolio from a watchlist.

Then it sat untouched for months, and when I came back to it I didn't improve it — I detonated it. Over about a week it grew a six-factor scoring model, market-regime detection, a risk layer, a learning loop that does post-mortems on closed trades, and the piece that changed everything: a second brain. The scoring model would rank stocks on momentum, volume, volatility, value-timing, quality, and earnings growth — cold, quantitative, the same math every time. And then Claude would look at the proposals and *argue*. Approve this one. Veto that one. Trim this, the thesis has decayed. The machine could now disagree with itself, and the disagreement was usually right.

From there it became a platform. Many portfolios, each walled off from the others — its own positions, its own history, its own personality. And that last word is doing real work, because the personalities are just *prompts*. Each portfolio has what I call a strategy DNA: a plain-English paragraph telling it how to think. Some of mine are careful, considered, the product of actual thought about factor exposure and drawdown tolerance.

And one of them is the GO! sentence.

## The joke that wouldn't stop winning

I called it MAX. I gave it five million in paper capital and the unhinged little mandate above, fully expecting it to either do nothing interesting or set itself on fire. Aggressive momentum portfolios are supposed to be fragile — they chase, they overtrade, they buy tops and panic-sell bottoms. That's the textbook.

MAX did not read the textbook. It just started winning, and it kept winning, and after a while it was the single best book in the whole system — out in front of strategies I'd spent real time designing, on the back of a one-liner that ends in an exclamation point and a war cry. For a long time I just enjoyed it and didn't ask questions, the way you don't ask too many questions about the one slot machine that keeps paying.

What finally forced the issue was a small, deeply unsettling observation: **MAX wasn't doing what I'd told it to do.** Its config — the actual settings file — says it uses a 7% stop loss and a 20% take-profit. Clean, mechanical rules. But when I looked at its real trades, those numbers were nowhere. It wasn't stopping out at 7%. It wasn't taking profits at 20%. It was doing something else entirely, something the config never described, and that something was working. The map and the territory had quietly come apart, and the territory was the one making money.

So I stopped reading the config and started reading the trades. All 449 of them. 250 closed positions, every entry and exit, every holding period. I wanted to know what MAX actually *was*, as opposed to what it claimed to be.

## What it was actually doing

Here's the first number that stopped me: **MAX wins 40% of the time.**

It's wrong more often than it's right. By a lot. If you watched it trade and didn't keep score, you'd think it was bad at this. Six out of ten ideas don't pan out.

And then the second number, the one that explains the first: when MAX is right, it makes about **+10.6%**. When it's wrong, it loses about **−3.8%**. The winners are nearly three times the size of the losers. You can be wrong most of the time and still run away with the game, as long as your rare wins dwarf your frequent losses — and that's not a hope or a vibe, it's just arithmetic. Forty percent of the time you make ten and a half, sixty percent of the time you lose under four. Do that over and over and you compound upward, looking foolish on most individual trades and brilliant on the only metric that matters.

But *how* does a portfolio produce that shape? That's where the real machinery showed up, and where the joke prompt turned out to be quietly genius.

Look at how long MAX holds things. The losers, it kills in a **median of two days.** The winners, it rides for a **median of nine days, sometimes out past forty.** That asymmetry — fast to abandon, slow to leave — is the entire engine. It's the oldest advice in trading, cut your losses and let your winners run, except nobody actually does it because doing it requires being wrong, fast, and unsentimental, ten times in a row, while a winner makes you sweat for three weeks. MAX has no ego and no sweat glands. It just does it.

And here's the part that made me laugh out loud: **that "2 trading days" in the joke prompt? It never once meant the holding period.** MAX doesn't sell winners in two days. It sells *losers* in two days. The urgency I wrote into the DNA — make the maximum, two days, GO — didn't make it impatient with its winners. It made it ruthless with its mistakes. The instruction shaped how fast it cut bait on a bad idea, and left the good ideas completely alone to run. I had been mildly annoyed, for months, that MAX was "inconsistent" — sometimes it'd dump a name in a day, sometimes it'd hold for three weeks, and both kept working. I thought it was a flaw. It was the whole strategy. If I had "fixed" it — if I'd forced it to actually exit everything in two days like the prompt literally says — I'd have strangled every one of the long winners that *are* the returns.

There was more. Almost none of MAX's exits — about 10% — came from the mechanical stop in its config. The other 90% were judgment calls: Claude looking at a position and deciding *this isn't working anymore* and getting out, on its own read, not on a number. Its entries were pure price action — explosive momentum, high volatility, fundamentals ignored entirely — and it built its biggest positions not by making big bets up front but by *adding to things that were already working*, pressing its winners as they proved themselves. Conviction earned, not assumed.

None of that is in the config. All of it is in the behavior. The strategy was *emergent* — it lived in the interaction between a vague, aggressive instruction and a capable model with enough latitude to interpret it, and it was better than anything I'd specified precisely. That's the lesson I keep turning over: I got beaten by a portfolio I under-designed. The looseness wasn't sloppiness. The looseness was the edge.

## The ghosts in the machine

I don't want to make this sound like a clean triumph, because running an AI that touches money — even pretend money — is mostly a long education in the specific, creative ways software lies to you.

The worst lies were never loud crashes. They were stale data wearing a confident face. One morning I opened the dashboard and a position was down seventy-two percent. Gut-drop. Except it wasn't — a price feed had hiccuped and handed the system $5.75 for a stock that was actually trading at $20.75, and the system, trusting, wrote it straight into the book as a catastrophic loss. The number was garbage but it looked exactly like a number. Another time, a stock-screener call quietly failed, returned nothing, and the system *cached the nothing* — so for a full day, several live portfolios were scanning a completely empty universe, finding no opportunities, and reporting total success, because zero results is a perfectly valid-looking result. And my favorite: a single ticker sat pinned at the #1 spot in a watchlist for six weeks, recommended above everything else, on the strength of one great score it had earned forty-three days earlier and never updated. It had quietly stopped qualifying weeks ago. The system just kept showing me the fossil. When I finally checked, *most* of that watchlist was fossils — old scores nobody had told to expire.

The pattern, every single time: a system that fails silently and serves you stale data is far more dangerous than one that fails loudly and stops. A crash you notice. A confident wrong number you act on.

And then there's the AI's own particular brand of bullshit, which you have to learn to smell. It once proposed buying a stock and justified it with completely accurate financials — the right revenue growth, the right valuation — while describing it as an entirely different company. It had the *numbers* right and the *identity* invented, because the prompt fed it real fundamentals but let it narrate the business from memory, and its memory made something up with total confidence. Another time it cited a news article to support a trade — an article it had never read, because all it actually had was the headline. The model is a phenomenal analyst and a fluent liar in exactly the same breath, and the only defense is to never let its prose override the data, and to keep a human finger on the trigger. Nothing in my system executes on its own. Claude proposes; I approve. That's not a limitation I'm working to remove. That's the design.

## Where it is now

The thing that started as a CSV script now runs six portfolios at once. It writes its own notebook — after every round of trades, it reflects on what happened and leaves itself regime-tagged notes ("in a bull market, pressing winners in this factor profile worked; here's the sample size"), and it reads those notes back to itself the next time it decides. Every morning it narrates the entire book to me in plain English, like a junior analyst giving me the overnight. I can approve or kill a trade from my phone over Telegram while I'm getting coffee.

And I did the obvious thing with what I learned from MAX: I built a new portfolio whose strategy is, explicitly, *what MAX actually does* rather than what MAX claims to do. The asymmetry, the fast cuts, the pressed winners, written down on purpose this time, running on the newest, most capable model with real extended reasoning behind every decision. Whether deliberately encoding the emergent strategy works as well as the accident that produced it — I genuinely don't know yet. That's the next experiment.

I should say the honest things. It's all paper money; real fills and real fear are different animals. It's been a bull market the whole time, which is the easy mode for a strategy that lives on rare, fat winners — the real test is the first ugly stretch, and it hasn't had one. And the AI is noisy enough that I'd never hand it the keys.

But none of that is the part I think about. The part I think about is that I built a system to be smart, and the smartest thing in it is a sentence I wrote as a joke — and that I only understood why it was smart by treating my own creation like a stranger and reading its diary. You build these things expecting to be the author. Sometimes you find out you were just the person who set the conditions, and the interesting behavior wrote itself.

GO, I guess.
