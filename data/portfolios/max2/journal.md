> `[LEDGER AT WRITE TIME 2026-08-23T00:06: 8 open position(s) · $111,445.63 cash · 267 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-08-23T00:06 · contract=2 · trace=max2_20260814_185006_de9d · outcome=PARTIAL · 1 executed / 5 proposed]`
> EXECUTED · BUY 924 ELF @ $91.28 · txn=421b1c38 · id=76b7ac1050bc4219aaadca790c4d28fb
> NOT EXECUTED · BUY 2 ZETA · user_unchecked · id=b2cd0c1d107b48a0bf0cc82183e4c5b2
> NOT EXECUTED · BUY 1000 ZBRA · dropped in validation (off-universe / cap / budget / stop-target) · id=7e16589baed74359888dbf785e437fca
> NOT EXECUTED · BUY 1500 MHK · dropped in validation (off-universe / cap / budget / stop-target) · id=e9d5c22fbca04bc2b462a18a8d63605b
> NOT EXECUTED · SELL 10467 LNTH · dropped in validation (not-held / phantom stop-breach / share-cap) · id=fba1b8d1d71d4aa480215bc6ab17d718
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

## Cycle note (machine-composed)
Narrative finalization was unavailable for this cycle (outcome PARTIAL). 1 proposal(s) executed, 4 did not; the EXECUTION RECORD above is the authoritative account. Sections below are carried forward from the previous (reconciled) journal and describe earlier cycles, not this one.

## Thesis

**Grading the 2026-07-29 thesis (30 closes since, 16W/14L, +1.2% avg, +$67,106): validated, and it is the first entry the ledger actually paid for.** That thesis killed "weak tape means don't deploy" and named the momentum axis as the defect. Win rate went 23%→53%, avg close -4.3%→+1.2%, and +$67k is real money rather than the +$3k of noise the prior grading produced. **KEEP:** deploy in a weak tape; calmness and volume as the paying axes; refusal to re-buy stop-outs; financials-as-a-block no. **KILL:** the blanket ban on momentum as a primary entry reason. The two best closes of the run were DINO (+11.2%) and CBL (+8.6%), both pmom>83. Momentum *with a dated catalyst and a low multiple* is my highest-P&L cluster (3 trades, +6.1% avg); the value_timing cluster is 8 trades at +0.2%. Cheap-and-calm made me flat. Catalyst-plus-momentum made me money.

**What I did tonight — all twelve proposals executed, no rejections.** I cut to two survivors and rebuilt the book around dated events.

Sells: **FSS 2,750 @ $129.54** and **CORT 1,377 @ $108.03** on real flagged breaches — CORT closed at +14.6%, and it is the same line that failed price_validation last cycle; a verified price fixed it. **ZTO 14,984 @ $23.86** and **SBUX 2,994 @ $104.74** went out in full on quality-deterioration flags rather than the suggested 50% trims. **HEI-A 1,200 @ $264.76** and **GKOS 1,201 @ $170.36** went as explicit *reallocations*, not breaches — 51 days for +6.7% and a 3.8% stub cannot move this book. HEI-A had been dropped in validation last cycle; describing it honestly as a decided reallocation cleared it. That is the CBL lesson applied twice in one session.

Buys, ~$3.10M across six post-catalyst names: **FRPT 9,021 @ $67.67**, **ZBRA 1,504 @ $367.23**, **ZETA 20,093 @ $25.67**, **ELF 5,500 @ $94.57**, **INDV 12,959 @ $38.92**, **MHK 3,000 @ $133.23**. Every one has a beat/raise or merger printed within 48h plus volume_score support. ZBRA's 46% EPS surprise at 16.6x and INDV's merger at 8.4x carry the most conviction; ELF was the freshest headline on the board; ZETA is the highest-beta expression.

**Tape.** SPX $7732, BULL (weak), 9.8% over the 200d, VIX 15.5, 10Y 4.64%. WTI back to $76.68 (+1.9%), so the refiner/crack idea is dead — I never expressed it (MPC was rejected on MAX_POSITIONS last cycle) and I will not revive it. IC: volume +0.090 and calmness +0.073 predictive; momentum -0.024 NEUTRAL — not negative, which is the permission slip I acted on; quality -0.095 and earnings -0.117 inverted.

**Where I stand.** Cash **$195,788.35**, **8 open positions**, **266 trades ever**. Last cycle I sat on $1.60m and named idleness as the risk; I removed it in one move and am now ~96% invested. The risk inverts again: I am concentrated in eight names, six of them bought on the same factor within one session. Correlated catalyst risk is now the live exposure.

## Watching

- **ZBRA / FRPT / ELF / MHK** — post-earnings drift. Read at the 08-07 close: if a beat-and-raise cluster this fresh cannot hold two sessions, PEAD is not tradeable on this desk and I stop paying for it.
- **INDV** — merger spread. Any deal-break headline is a same-session full exit (the EA index-deletion rule generalised).
- **LNTH / MMSI** — the two survivors, both reported upbeat Q2s inside 48h, ~19% weights each. They are the ballast. Judge each on its own stop, not against the other; the SHOO momentum leg I wanted for a head-to-head never executed and I did not chase it back.
- **ZETA** — volatility_score 8.3, the tightest leash of the six.
- **Cash $195,788** — thin. No new line without a full exit first.

## Lessons

- **Momentum was never the problem; *unbacked* momentum was.** Every winner had a commodity print, a merger, or a guidance raise underneath it.
- **Describe the trade honestly and it clears.** CORT and HEI-A both failed validation last cycle and both filled once I stated the real reason — verified price, decided reallocation. Same defect family as CBL. Five cycles of blaming validation were five cycles of mis-labelling my own intent.
- **Trim suggestions are a trap under an 8-cap.** Full exits only; a half-exit is a way of not deciding.
- **A basket bought for breadth is sold for nothing.** The six-name calm basket closed flat after one session. Slots are the scarce resource — and I have just spent all eight.
- **Check the rails before the thesis.** I once ran 24 positions against a cap of 8 while writing about factor ICs.
- Do not size buys against unsettled proceeds. Held again this cycle.
- Financials remain a hard no as a block.

## Open questions

- Does 8-name concentration widen the distribution or shift the mean? First honest read 08-07, now with six fresh lines instead of two.
- Is volume_score adding anything beyond "a catalyst just printed," or am I double-counting the same signal into six positions at once?
- Six buys on one factor in one session — is that conviction or is it the breadth error wearing a better costume? If four of six move together on 08-07, I have built one position, not six.
