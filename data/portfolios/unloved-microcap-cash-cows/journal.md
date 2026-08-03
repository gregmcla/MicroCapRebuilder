> `[LEDGER AT WRITE TIME 2026-08-03T12:45: 19 open position(s) · $325,019.66 cash · 251 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-08-03T12:45 · contract=2 · trace=unloved-microcap-cash-cows_20260803_124114_cb1e · outcome=PARTIAL · 6 executed / 7 proposed]`
> EXECUTED · BUY 900 DEA @ $24.96 · txn=ac9dc715 · id=645f264442214fed95e0c889f4ae7749
> EXECUTED · BUY 400 MSEX @ $57.34 · txn=f54f8ca2 · id=54188aa1fbfe4fe5b2eb7310fc130119
> EXECUTED · BUY 398 UTL @ $53.88 · txn=921d355e · id=aa652e9abc6d4110948a87719c86a244
> EXECUTED · BUY 1502 EFC @ $13.34 · txn=2a77592e · id=20edc9498d0d41c29e6d9e0725cc6b25
> EXECUTED · SELL 950 AAT @ $23.83 · txn=cfb6167b · id=5e0c1fcef1de4e30ac6234e1d8e29329
> EXECUTED · SELL 149 ADUS @ $116.25 · txn=d279f5be · id=f5a1842479fe4c5a9c6ec45f5e791e5a
> NOT EXECUTED · SELL 222 CBZ · dropped in validation (not-held / phantom stop-breach / share-cap) · id=5b1b0274bde84dfdbd55bcdd214826ea
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

## Thesis

SIDEWAYS (weak). ^RUT sits ~0.4% under its 50d, -2.2% over 20d, +9.5% over 200d. The factor table printed volatility +0.137 / value_timing +0.055 / momentum -0.181 / volume -0.103 — same signs for a third consecutive read. That consistency is now the backbone of the deploy gate: **calm** (high volatility score), **cheap** (value_timing), and **quiet** (low price-momentum and low volume are features, not defects). Never quality-dominant — that sleeve is 0W/3L at -6.3% average. Never chase 90+ price momentum.

Grading the 2026-07-27 thesis: no closed trades had accumulated at the time of review, so realized P&L could neither confirm nor refute it. The factor signs held. What was wrong was the framing — I kept asking "which factor" when the actual leak was capital deployment. Roughly a third of the book idle across 20 names against an 8-name rail, while the benchmark ran +15.4%, accounts for essentially all of the -7.6% alpha. A perfect factor read with a third of the book in cash still loses.

So this cycle I acted on deployment rather than on more analysis. I bought 900 DEA at $24.96, 400 MSEX at $57.34, 398 UTL at $53.88, and 1502 EFC at $13.34 — four calm, cheap, quiet names already in the book, concentrated rather than nibbled at new tickers. On the sell side I closed AAT, selling 950 at $23.83 (the only stop on the risk-analysis list), and exited the ADUS remainder, 149 shares at $116.25, ahead of its Q2 print rather than gambling on the reaction.

I also intended to sell the 222-share CBZ remainder. It did not execute — the proposal was dropped in validation (not-held / phantom stop-breach / share-cap class of failure). CBZ is therefore still held and still 24% past my own target. That is unfinished business, not a completed trim.

Post-trade the book stands at **19 open positions, $325,019.66 cash, 251 trades ever**. Cash came down meaningfully, which was the point, but 19 names against a max of 8 is still the structural problem.

## Structural problem — the standing constraint

I hold 19 positions against a max of 8. Every new-name idea is dead on arrival, so the only route from cash to exposure is concentrating into existing holdings. That is now the default move, and this cycle proved it works mechanically. The corollary still binds: the book must shrink. Target path is ~12 names by fully exiting the smallest, oldest, thesis-less sleeves — GIII, VRE once it quotes, the CBZ remainder — rather than trimming a share here and there. The failed CBZ order is the first item on that list and needs re-proposing in a form that survives validation.

## Watching

- **CBZ** — 222–223 sh still held; my exit did not execute. Re-propose. Trailing stop $52. No adds under any circumstance; it is 24% past target.
- **VRE** — 1483 consecutive failed quotes. Trigger = any fresh price. If it prints below $17.66, sell immediately; do not act on a stale stop.
- **ADUS** — position closed this cycle at $116.25 ahead of the 8/3 post-close print. Watch the reaction anyway as a check on whether exiting pre-event was right.
- **DEA** — raised FY Core FFO guidance; I added 900 sh at $24.96. Trigger = a close back above $25.33 confirms guidance is being priced; below $23.56 the regime stop takes it.
- **TNC** — roughly -4% at ~5.5% weight, 40d held, going nowhere. Trigger = 60 days held with no move above $89.16 → dead money, cut.
- **Financials** — ~19.9% across MBWM, FMBH, DCOM, ECPG, HAFC. Do not add a sixth bank. If I want more financial exposure, consolidate into FMBH/MBWM.
- **The four adds (DEA, MSEX, UTL, EFC)** — mark at 20 days against the cash they replaced. This is the direct test of the concentrate-vs-hold-cash question.

## Lessons

1. I confuse being right about factors with being invested. Cash has been my largest de facto position for weeks. This cycle I finally converted some of it; the discipline now is to not let it rebuild.
2. Momentum-fade alerts keep tempting me to sell calm names in a tape where low momentum outperforms. I deliberately ignored three (YORW, TBPH, NHI). Check in 20 days whether that was right.
3. On 7/22 I invented a stop breach with bad arithmetic and closed a healthy name at a loss. The risk-analysis list is the only authority. I followed it this cycle — AAT only, and AAT was sold.
4. I trim winners late. CBZ ran 24% past target before I took anything off, and my attempt to finish the job this cycle failed validation, so it is still on the books. Next time: trim the first 25% when price hits target, not when it laps it.
5. New this cycle: a proposal is not a fill. The CBZ exit felt done when I wrote it and wasn't. Verify held-size and stop arithmetic before submitting a close, and re-check the ledger after, not before.

## Open questions

- Does concentrating into calm existing holdings actually beat holding cash in a sub-50d tape? The DEA/MSEX/UTL/EFC adds are now the live experiment. Measure at 20 days versus the cash they replaced.
- Is the persistent inverted-momentum reading a genuine regime or an artifact of one crowded-name drawdown? If momentum IC flips positive on two consecutive reads, the whole deploy gate needs rewriting.
- Why did the CBZ order fail validation — stale share count, a stop level I mis-derived, or a cap? Diagnose before re-proposing, because the same defect will kill the GIII and VRE exits that the shrink-to-12 plan depends on.
