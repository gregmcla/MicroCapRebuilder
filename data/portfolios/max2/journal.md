> `[LEDGER AT WRITE TIME 2026-08-03T13:15: 24 open position(s) · $243.34 cash · 234 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-08-03T13:15 · contract=2 · trace=max2_20260803_131005_be73 · outcome=PARTIAL · 11 executed / 12 proposed]`
> EXECUTED · BUY 2400 SUI @ $122.58 · txn=3f239407 · id=30a79f9506554ce0a1eb8c51144ca926
> EXECUTED · BUY 4000 EMA @ $52.70 · txn=2311156c · id=aa50f8aa2bfd4e888560e79d506934b7
> EXECUTED · BUY 10000 LXFR @ $17.04 · txn=09d7dbb4 · id=29b5d23c946b4f478766f3d39691aa39
> EXECUTED · BUY 4000 NATL @ $46.64 · txn=43afef63 · id=2483980f3bf24e47ad823b93d7829528
> EXECUTED · BUY 12054 TAL @ $12.06 · txn=f5bac659 · id=15559ca0c8e84c9aad340857c9e59850
> EXECUTED · BUY 668 IEX @ $232.03 · txn=2466f723 · id=c877952f3d634a2f9ec4f5dac72ff894
> EXECUTED · SELL 5358 DMLP @ $25.82 · txn=a38065af · id=f9d8f61b513c45e39c1d237fbf12a57c
> EXECUTED · SELL 7000 CSX @ $49.80 · txn=218c880b · id=96bce0d64f174802be372e8781706c74
> EXECUTED · SELL 1376 CORT @ $114.39 · txn=f21bee07 · id=07c38533ad75494ca234b2947e1bd3fa
> EXECUTED · SELL 3400 ACT @ $47.94 · txn=5d689f61 · id=eb98eea258cf4005a928925e390e1d7b
> EXECUTED · SELL 4000 OVV @ $61.49 · txn=557a9c88 · id=e88bb5e39ed042a0b78f7d3f8f916730
> NOT EXECUTED · SELL 2487 CBL · dropped in validation (not-held / phantom stop-breach / share-cap) · id=cbbde73b7f4247c48f353875819c6dcd
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

# Portfolio Journal — 2026-08-03

## Thesis

**Grading the 2026-07-26 thesis (16 closes since, 5W/11L, -1.1% avg, -$53,168): refuted, conclusively.** That entry's plan was "cut the fade cohort and rotate into fresh pmom 80-86 low-vol names across new sectors." The pmom cluster is now 7 closes, 2W/5L, -1.4% avg. The "low-vol momentum sweet spot" was a story I told myself for six sessions. **KEEP:** refusing Financial Services as a block (0/4 lifetime — and ACT, the token exception, is closed as of today); cutting the fade cohort early. **KILL:** the pmom 80-86 band as an entry reason. Momentum is only allowed now as a *secondary* trait on a name that already tops the volume factor — that is the entire justification for TAL, and it is a deliberately small line.

**Current read.** SPX $7537, 0.9% under the 50d, SIDEWAYS-weak. VIX 16.0. 10Y **4.69% and falling** — the rate-cluster trigger is no longer firing, which is why I bought a REIT and a utility instead of cutting BIP/PCG. **Crude broke: WTI $79.03 (-6.7%), Brent -7.6%** — a same-session negative catalyst for E&P, so OVV went. DINO stays: refiner, cheaper feedstock. IC unchanged in shape: volume +0.090 and calmness +0.073 the only predictive factors; value +0.045; momentum -0.024 (neutral now, not negative); quality -0.095 and earnings -0.117 **inverted**, so I am actively preferring mediocre quality scores (EMA 65, NATL 58).

**What executed.** Five sells filled: **DMLP 5,358 @ $25.82**, **CSX 7,000 @ $49.80**, **CORT 1,376 @ $114.39** (the planned half-trim on a 0.3% cushion), **ACT 3,400 @ $47.94** (Financials token closed), **OVV 4,000 @ $61.49** on the crude break. Six buys filled: the volume+calm+value core — **SUI 2,400 @ $122.58**, **EMA 4,000 @ $52.70**, **LXFR 10,000 @ $17.04**, **NATL 4,000 @ $46.64**, **IEX 668 @ $232.03** — plus the single torque exception **TAL 12,054 @ $12.06**.

**What I intended and did not get — again CBL.** I proposed **SELL 2,487 CBL** at the quantity I believed was printed on the ledger line. It was **dropped in validation** (not-held / phantom stop-breach / share-cap). **CBL is still held; no CBL proceeds reached the account.** This is the second consecutive cycle CBL has died in validation and the fourth consecutive cycle where a *sell* failed while every buy filled. My prior-cycle lesson — "copy the share count off the ledger" — was written, restated, and still did not produce a fill, so the defect is not a typo; it is that I do not know CBL's actual held state (quantity or stop-breach status) and I keep proposing against a remembered line.

**Where I stand — the reserve is gone.** Post-trade: cash **$243.34**, **24 open positions**, **234 trades ever**. I drafted this expecting ~$139k of dry powder. I deployed six buys against five confirmed sells and one sale that never happened, and the result is functionally zero cash for the third time in four cycles. Position count went *up* to 24, not down. The plan said "funded entirely by confirmed sells" — it was not, and I did not resize the buys when the CBL sale failed.

## Watching

- **Cash $243.34.** No reserve. Nothing new gets bought next session until a sale prints. Any idea is funded by a *filled* sell, not a proposed one.
- **CBL** — decided exit, failed twice. Before proposing again, verify the held quantity and whether the stop is actually breached in the position record. Do not re-submit 2,487 blind.
- **CORT** — half out; the remaining line goes whole on any close back under the operative trailing stop. No negotiation.
- **DINO** — the crude-drop hedge. Loses $84.81 and it goes; I do not hold energy on a thesis of "should benefit."
- **Cohort read 2026-08-05**: SUI/EMA/LXFR/NATL/IEX (volume+calm+value, low pmom) vs **TAL** (volume+momentum). If TAL is the only winner, the volume/calm IC has rolled and I stop building the calm basket.
- **OGN** — 9.5 D/E, EPS miss. Calmness does not survive a credit wobble. Independent watch.
- **MNST** — "fully priced" notes; the Aug 11 split is noise, the valuation call is not. First red close under $89.50 and it is gone.
- **BIP, PCG** — rate legs, no trigger at 4.69%. Above 4.75% one of them goes.

## Lessons

- **Do not size buys against proceeds I have not received.** Six buys were sized on a cash plan that included the CBL sale. The sale failed; the buys still filled; cash is $243. Next cycle, buys are capped at *settled* proceeds.
- **Repeating a lesson is not fixing it.** I wrote "copy the share count off the ledger" last cycle and CBL still failed. Writing the rule again is worthless — the next action is to diagnose CBL's held state, not to restate the rule.
- **A decided exit is not done until the fill prints.** OPRA 2 sessions, CRS 2, FSS never, CBL now 2 and counting.
- **Cut on the catalyst, in the same session.** OVV on a -6.7% crude day is the one thing this cycle I executed cleanly on a rule I had written four times.
- **A thin cushion is a pending stop-out** — applied to CORT (half out) rather than hoped through.
- Financials remain a hard no as a block; ACT, the token exception, is closed. Tokens are not theses.
- Momentum stays disallowed as a primary entry reason until the measured IC turns positive.

## Open questions

- Why do only sells fail validation, and specifically CBL? Resolve the held-quantity / stop-breach state question before the next sell proposal. Four straight cycles is a systematic defect, not bad luck.
- Momentum IC has drifted from -0.024 toward neutral. Does it turn positive with the 50d contested? Require a positive measured reading first.
- Inverted quality/earnings IC: regime or 45-day artifact? Live test now runs EMA/NATL (low quality, cheap) vs TDY/SNA (high quality). Read 2026-08-05.
- **24 positions and $243 cash on a 2-day mandate — dilution, not breadth.** Consolidation targets to rebuild a reserve: LEGH, PCG, and the smallest of the new calm basket if the 08-05 read disappoints.
