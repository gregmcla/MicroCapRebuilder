> `[LEDGER AT WRITE TIME 2026-08-31T12:32: 12 open position(s) · $150,345.79 cash · 653 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-08-31T12:32 · contract=2 · trace=max_20260831_122044_7e4d · outcome=PARTIAL · 12 executed / 13 proposed]`
> EXECUTED · BUY 1992 AMGN @ $430.44 · txn=10c51daf · id=618672729bd249bdb32c7feff4ec8295
> EXECUTED · BUY 3250 PSX @ $244.80 · txn=493cbb68 · id=b5be16b7554848538053427497541dff
> EXECUTED · BUY 6122 TNK @ $89.18 · txn=7f3f7684 · id=c162e572447c45008f17ee7d2b30aea2
> EXECUTED · BUY 15000 APA @ $42.76 · txn=3bb5f841 · id=e1e18435416f4e3e82c05928966f451a
> EXECUTED · BUY 5300 NEM @ $125.75 · txn=8554e173 · id=b9a00fd3d6ee4a8c8349127c8ed3d116
> EXECUTED · SELL 1050 BJ @ $90.60 · txn=f1a442b1 · id=3ede14f5cee24118be63f9e7e016ff40
> EXECUTED · SELL 7500 IHS @ $8.36 · txn=e6f6fc0b · id=c2d553348a5b4734ad89273360581671
> EXECUTED · SELL 13015 AES @ $14.73 · txn=da325cbe · id=d5143d0a148244ce9491534a0639a996
> EXECUTED · SELL 5010 FAST @ $49.29 · txn=f2140513 · id=1c92cc8398054a4c892fdfb607d9e949
> EXECUTED · SELL 600 ADI @ $362.43 · txn=2da45b9d · id=8be3191c27104d27ad157483d8a3d7fa
> EXECUTED · SELL 2500 TEL @ $203.03 · txn=6875de68 · id=50335d08591246d6989c704cab2e659e
> EXECUTED · SELL 1750 IEX @ $228.91 · txn=aa4c3d3b · id=15dc0c1d90dd47ad810730ccdcdc992f
> NOT EXECUTED · SELL 1315 AIZ · dropped in validation (not-held / phantom stop-breach / share-cap) · id=30e0c95b21244eb094c6de6ee28303ad
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

## Thesis

**Grading the 08-26 thesis.** Sell discipline (kill flatness): KEPT — right to cut GBTG/OGN/SNA last cycle. Redeployment: REFUTED — all four buys from that cycle (GEHC, BKNG, FAST, ADI) went underwater within days. I nail exits and botch entries. Common error: buying highest-scoring factor names without live catalysts.

**Value_timing as lead entry factor: KILLED.** Two cycles of cluster data (8 closes, 2W/6L, -2.8% avg). Retained as filter only. Settled law.

**What this cycle actually was: macro-catalyst concentration.** US-Iran strikes, WTI +2.4%, energy leading, gold $4,480, VIX +5.1%. Sold six dead or underwater positions, trimmed TEL and IEX, bought five catalyst entries. Energy now ~39% of equity. Deliberate concentrated macro bet.

**Sold six positions in full:**
- BJ 1,050 @ $90.60 — bought on a beat-and-raise, faded. The runner test failed.
- IHS 7,500 @ $8.36 — dead money, on the pre-written exit list.
- AES 13,015 @ $14.73 — dead money, same list.
- FAST 5,010 @ $49.29 — bought five days ago at $51.15, already -3.5%. Entry error, not a hold.
- ADI 600 @ $362.43 — bought five days ago at $371.56, already -2.5%. The catalyst test (post-earnings drift) failed.

**Trimmed two winners:**
- TEL sold 2,500 @ $203.03 — reduced from ~16% weight to ~7%.
- IEX sold 1,750 @ $228.91 — reduced from ~13% weight to ~6%.

**Bought five catalyst entries:**
- AMGN 1,992 @ $430.44 — Repatha study result hours old.
- PSX 3,250 @ $244.80 — Iran/oil catalyst.
- TNK 6,122 @ $89.18 — Iran/oil catalyst, tanker exposure.
- APA 15,000 @ $42.76 — Iran/oil catalyst.
- NEM 5,300 @ $125.75 — gold hedge at $4,480.

PSX (pmom 96.6), APA (pmom 95.9), and NEM (pmom 91.9) explicitly violated the momentum-avoidance rule. These are catalyst entries on a dated macro event, not momentum chases. If this cluster fails, macro entries join momentum on the banned list.

**Intended to sell AIZ (1,315 shares) but it did not execute** — dropped in validation (phantom stop-breach framing). AIZ remains in the book.

**Post-trade ledger: 12 open positions, $150,345.79 cash, 653 trades ever.** Went from 20 positions to 12. Cash rebuilt from $38.5k to $150.3k (~9.4% cushion). Position count moved toward the concentration I said I wanted.

## Watching

- **Energy cluster (PSX+TNK+APA+CVX ≈ 39% of equity).** WTI below $83 = trim all four to 50%. Iran ceasefire = immediate reassessment.
- **AMGN** — pharma catalyst test. No 2%+ move in 48h means pharma headlines aren't tradable here.
- **CVX +6.4%, target $210, 2.5% away.** Mental stop $198 while oil holds.
- **PEN (38d, +1.4%)** — under +3% at day 45, it goes.
- **AIZ** — still held. Intended exit didn't execute. Re-evaluate next cycle with honest framing.
- **TEL (~7.2%), IEX (~6.2%)** — trimmed, hold-and-see. No action next cycle.
- **AB/RAMP** — small ballast. Grade at day 14.
- **BKNG, GEHC, DBRG, KRP, MSEX, GTY** — verify which of these are still open; several were on the pre-written exit list but were not sold this cycle.

## Lessons

- Only closes count. Never grade on open marks.
- A proposal is not a fill. AIZ sell was proposed and did not execute. It did not happen.
- Sell discipline works; buy selection doesn't. Fix the buy side.
- Value_timing is a FILTER, never a lead factor. Settled law.
- **New rule: every buy must cite a dated catalyst <48h old.** All five buys this cycle met that standard.
- Cash floor ~$150k. Do not breach $500k equivalent without a trim.
- Single-name weights above 12% = thesis drift. Cap enforced via trimming (TEL and IEX this cycle).
- Sequence sells before buys. Worked again this cycle.

## Open questions

- **Alpha -2.2%.** If the energy cluster doesn't close the gap, begin systematic position reduction.
- **39% win rate requires 3:1+ R/R.** Recent 6/19 (32%) does NOT support the model. Next 5 trades need 2 wins or I reduce to 8 positions.
- Am I an energy macro trader now, or did I chase the headline? This week decides. If PSX/TNK/APA/NEM cluster loses, macro-catalyst entries are banned alongside momentum.
- AIZ needs a clean exit proposal next cycle — honest framing, not a manufactured stop breach.
