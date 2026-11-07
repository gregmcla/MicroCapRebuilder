# MCR internal evidence, 2026-11-07 (live server, read-only)

## Where the PM's buys sit on the scored board
Uniform choice from a 50-name menu would put 20% in ranks 1-10, 30% in 11-25, 50% in 26-50.
- max: 202 buys over 53 runs. 92 from 1-10 (49% of on-board), 47 from 11-25, 48 from 26-50, 15 not on board.
- max2: 136 buys / 45 runs. 60 / 31 / 38, 7 off board. 47% top-10.
- ACH: 52 / 25 runs. 16 / 15 / 21. 31% top-10.
- agenteconomy 11 buys, paperwork 20, durable 15: small samples, roughly spread.
Reading: on max and max2 the PM picks from the top 10 at 2.4x the uniform rate. Either the score has signal it agrees with, or list order/primacy steers it. Nothing beyond rank 50 can be bought except names it already knows.

## Outcomes (FIFO by average cost, sells only)
- max: 411 sells, 39% win, avg win +10.7%, avg loss -3.6%, median hold 7d, realized +$267.5K. 180 of 411 sells mention a stop.
- max2: 179 sells, 49% win, +18.3% / -5.4%, median 9d, +$306K. 104 of 179 mention a stop.
- ACH: 72 sells, 49% win, +12.6% / -5.1%, median 15.5d, +$117K. 50 of 72 mention a stop.
- unloved (paused): 141 sells, 45% win, median 14d, +$66K.
- agenteconomy: 4 sells, all losses, avg -9.1%, median hold 4 days, -$34K. Every one driven by risk-layer flags: "momentum fade (3 closes below 5-day SMA)" twice, "STOP LOSS (regime) breached ... the regime stop governs", "This is an authoritative breach". A multi-year thematic DNA trading like a momentum desk.
- paperwork, durable: no closed trades yet (8 and 5 days old).

## Return vs benchmark since inception (daily_snapshots benchmark_value)
- max 03-10→11-06: +5.4% vs +9.2%.
- max2 04-23→11-06: +5.5% vs +4.2%.
- ACH 03-23→11-06: +13.1% vs +10.5%.
- agenteconomy 12 days: -1.9% vs -2.9%. paperwork 8 days: +2.8% vs -3.9%. durable 5 days: -0.4% vs -2.1%.
Caveat: benchmark column had corruption history (fixed); not re-audited here.

## Stops in force (positions.csv effective_stop)
PM stops 12-13% below cost on agenteconomy, paperwork, durable; effective stop 6-7% (regime 7% SIDEWAYS, volatility 6%) or trailing +5%.

## Size of a real industry screen for the new DNA (server .info cache, 7,364 records, Yahoo's 11 sectors / 145 industries)
26 Yahoo industries matching the DNA (insurance x6, brokers, medical care facilities, medical distribution, diagnostics, health info, industrial/food/electronics distribution, specialty business services, consulting, staffing, E&C, building products, residential construction, rental & leasing, security, personal services, waste, trucking, freight): 716 names, 301 at $2B+.

## Other
- MAX's 11 Nov 6 buys were committed from Greg's Chrome at 00:03 ET Nov 7 (OFF-SESSION WEEKEND fills).
- MAX now runs on gpt-6.1-sol (openai) per config_snapshot.

## What sold names did next (bar store, vs SPY; SPY bars end 2026-10-23)
Sells on max, max2, ACH, unloved, agenteconomy, excluding emergency closes and manual sells. "Stop-breach" means the rationale names a stop and a breach/trigger/hit.
- Stop-breach sells, +20 sessions: n=284, median -1.1% vs SPY, 45% beat SPY after the sale.
- Stop-breach sells, +60 sessions: n=203, median -10.8% vs SPY, 35% beat SPY.
- Other PM sells, +20 sessions: n=383, median -1.6%, 45% beat SPY.
- Other PM sells, +60 sessions: n=336, median -6.2%, 36% beat SPY.
Reading: on these mostly short-horizon desks, selling on a stop was usually right. Caveat: these are mostly small caps in a period when small caps lagged large caps, so SPY flatters the "sold names did badly" reading. No long-horizon desk has enough sells to test.
