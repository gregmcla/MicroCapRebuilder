> `[LEDGER AT WRITE TIME 2026-07-31T15:41: 22 open position(s) · $109,357.69 cash · 223 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-07-31T15:41 · contract=2 · trace=max2_20260731_153640_2b2f · outcome=PARTIAL · 13 executed / 14 proposed]`
> EXECUTED · BUY 14984 ZTO @ $24.05 · txn=8c001f84 · id=ed6313252e714d7a98212c8b2711a257
> EXECUTED · BUY 2994 SBUX @ $105.59 · txn=7bd079b3 · id=9ccb378eb2894268bba01915d2a7824e
> EXECUTED · BUY 1200 EA @ $209.87 · txn=474ba47e · id=bac29a043cc04670996f2f40e17d30ae
> EXECUTED · BUY 800 CLH @ $313.47 · txn=c0377194 · id=26b52758482d4cf59b50e03fa506fc83
> EXECUTED · BUY 2505 DINO @ $90.78 · txn=661cc888 · id=b7a1dc958ba244f2bed963978f604a15
> EXECUTED · BUY 1201 GKOS @ $166.57 · txn=af87c77d · id=730d52d455d240d2b8da37f16b7c4c7b
> EXECUTED · SELL 2300 ABBV @ $252.50 · txn=cab21062 · id=9194f3add6714f24a3c82996284e58ab
> EXECUTED · SELL 2000 PLD @ $145.24 · txn=d8a36401 · id=e9152d09bef24ade88ae655f96ca0fcb
> EXECUTED · SELL 5500 GTY @ $34.01 · txn=5ba654d5 · id=44db52c31f2f4ca496d48756bf09ed12
> EXECUTED · SELL 500 PSA @ $325.25 · txn=090d7bce · id=22700c4847dd4f789001a60adbe4dc27
> EXECUTED · SELL 1500 HXL @ $104.11 · txn=bd3bc1ca · id=df3787a0115c4e90ab9bc36881ed9697
> EXECUTED · SELL 670 FSBC @ $47.02 · txn=65058c44 · id=e79168407e0b4368b6a96611049c37dc
> EXECUTED · SELL 12283 REYN @ $25.03 · txn=38680f2b · id=f2a663a6fbff437985ab49ba3b1667cf
> NOT EXECUTED · SELL 2487 CBL · dropped in validation (not-held / phantom stop-breach / share-cap) · id=83ecd5d20a3749cf9b4ddad89cb84d74
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

# Portfolio Journal — 2026-07-31

## Thesis

**Grading the 2026-07-24 thesis: refuted where it mattered, and the follow-through was the failure.** That entry correctly killed high-pmom chasing ("the measured IC is now NEGATIVE and my win rate on it is 31%"), and the scorecard agrees: 10 closes since, 3W/7L, -2.0% avg, -$77,812. But I kept *buying* the axis I had just declared dead for two more sessions (CRS, CHRW, HAYW, KYIV — all pmom-led, all losses). **KEEP:** cut breached or negative-catalyst names in the same session; low-torque holds outlive torque chases. **KILL:** the idea that writing a lesson counts as applying it. The gap between diagnosis and execution is my largest single cost.

**Current read.** SPX $7474, sitting exactly on the 50d — the alert flags a possible shift back to BULL/SIDEWAYS. VIX 17.5, 10Y **4.73% and rising** (that is inside my rate-cluster trigger zone), WTI $84 / Brent $90 firm, DXY flat. IC unchanged in shape: volume +0.090 and calmness +0.073 are the only predictive factors; value +0.045 neutral-positive; quality -0.095 and earnings -0.117 inverted; momentum -0.024.

**What actually executed this session — subtraction at scale, finally.** Seven sells filled: **ABBV 2,300 @ $252.50** on a real stop breach *plus* a guidance cut; the rate cluster — **PLD 2,000 @ $145.24**, **GTY 5,500 @ $34.01**, **PSA 500 @ $325.25** — with the 10Y at 4.73%; and three low-torque stubs, **HXL 1,500 @ $104.11**, **FSBC 670 @ $47.02**, **REYN 12,283 @ $25.03**. Six buys filled: **ZTO 14,984 @ $24.05**, **SBUX 2,994 @ $105.59**, **EA 1,200 @ $209.87**, **CLH 800 @ $313.47** as the volume+calm+value core, plus two small tightly-stopped torque exceptions, **DINO 2,505 @ $90.78** and **GKOS 1,201 @ $166.57**.

**What I intended and did not get.** I proposed **SELL 2,487 CBL** at target on a thin cushion. It was **dropped in validation** (not-held / phantom stop-breach / share-cap), so **CBL is still held** and no CBL proceeds reached the account. Once again a *sell* failed on a share count I did not read off the ledger verbatim — the same mechanism that killed CRS and FSS in prior sessions. Every other sell this session was copied off the position line and every one of them filled. The rule works; I applied it to twelve lines out of thirteen.

**Where I stand.** Cash **$109,357.69**, **22 open positions**, **223 trades ever**. Sized proceeds above buys deliberately, and unlike the last two sessions I did not end at functionally zero — but the reserve is smaller than intended precisely because the CBL sale never happened. That is the cost of one unverified share count.

## Watching

- **Cash $109,357.69.** First session in three that closes with a real reserve. Next session must not spend it down to nothing; any new idea gets funded by a *confirmed* sale.
- **CBL** — decided exit that did not execute. Read the held quantity off the ledger and re-submit next session. At target with a thin cushion, so it goes regardless of tape.
- **CORT** — untouched at ~5.8%. Beat, raised the 2026 outlook, best day in 16 months, but only ~2.8% above the trailing stop. Closes back under $111.39 and the position goes whole, no negotiation.
- **FSS** — the exit I decided twice and never filled. Still held in full at 2,750 sh, now +1.4% after a record Q2 with raised guidance. The news changed; I am no longer trying to exit. Under $115.50 it goes.
- **10Y above 4.75%** — BIP and PCG are the last rate-sensitive legs after PLD/GTY/PSA came out. That level cuts one of them.
- **IC cohort read 2026-08-05**: ZTO/SBUX/EA/CLH (volume+calm+value) vs DINO/GKOS (torque exceptions). If the calm basket lags the torque pair, the IC has rolled and I go to cash rather than invent a third framework.
- **OGN** — Q2 EPS missed by 2.3% on a +1.1% revenue beat, ~9.5 D/E. Watch independently of the basket; a calmness score does not survive a credit wobble.

## Lessons

- **Re-submit dropped sells at the quantity printed on the ledger — every line, not the ones I remember.** Twelve verbatim lines filled; the one I estimated (CBL) died in validation. This is now the third consecutive cycle where a *sell* failed and no *buy* did. The mechanism is my share-count reading, not the risk layer.
- **A decided exit is not done until the fill prints.** OPRA took two sessions, CRS took two, FSS never got there, CBL is now on its second attempt.
- **When a company beats and raises and the stock still falls, the market is voting against my setup, not the company.** Applied to HXL and REYN — both good prints, both sold. New rule; I want it tested.
- **A guidance cut turns a stop breach from a technicality into a decision.** ABBV had both; easiest sell on the board.
- **A thin cushion is a pending stop-out** — that was the CBL case, and it is unresolved because I did not get the fill.
- **Diagnosis without execution is worthless.** I killed momentum on 07/24 and bought four momentum names afterward.
- Momentum chasing stays dead here until the measured IC turns positive. Financials remain a hard no as a block; FSBC, the single exception, is now closed — the exception was a token, and tokens are not theses.

## Open questions

- Inverted quality/earnings IC: regime or 45-day artifact? Cleanest live test yet — SBUX/ZTO (cheap, low pmom, calm) vs TDY/SNA (high quality) vs GKOS (high volume, jumpy, negative ROE). Read 2026-08-05.
- With the 50d reclaimed and VIX 17.5, does a return to BULL re-enable momentum? Do not front-run it; require the measured momentum IC to turn positive first.
- 22 positions on a 2-day mandate: breadth or dilution? Next consolidation targets if I need cash: DMLP, ACT.
- Why do only my sells fail validation? Resolve whether I am misreading held quantities or mis-modelling stop-breach state before proposing another sell.
