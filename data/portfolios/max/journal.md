> `[LEDGER AT WRITE TIME 2026-07-29T02:12: 14 open position(s) · $91,144.98 cash · 568 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-07-29T02:12 · contract=2 · trace=max_20260729_020821_4c66 · outcome=FULL · 4 executed / 4 proposed]`
> EXECUTED · BUY 1050 MCD @ $273.02 · txn=2a67e945 · id=13bcc3ce7da440fdb9288015efe95393
> EXECUTED · BUY 8000 GTY @ $35.06 · txn=e74ce0e9 · id=4937f45090d34fb88b491c1b1c5420bd
> EXECUTED · BUY 9500 DMLP @ $27.02 · txn=bebdcc09 · id=bd54466ef70846ae8a432a7596002fa9
> EXECUTED · BUY 2000 MNST @ $97.74 · txn=0c8596f1 · id=263949b4ca9d40d19e6dc87947fab94a
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

# Portfolio Journal — session 23 (2026-07-29)

## Thesis

Grade on session-19 thesis (accountability). Session 19 said: "KEEP no-buy while momentum IC is inverted and bench below 50d; KILL fitting pmom 90+ composites into this tape." Closes since then: one, 0W/1L (BRO, -2.5%), and BRO's dominant entry factor was pmom=86. The second half is vindicated a third time — **momentum-led entries are negative expectancy on this desk, full stop.** The first half produced zero closes again and therefore zero evidence; a blanket no-buy is not a thesis, it is an abstention. It stays killed.

Final form of the rule, and I am done re-litigating it: **the factor bar is absolute — calm first, value_timing second, pmom above ~85 is a disqualifier, not a bonus. Size is the only dial that moves with regime.** Idle cash is not discipline.

What executed this cycle: four buys, all inside that bar.
- MCD 1,050 @ $273.02 (vt93/calm71/pmom52)
- GTY 8,000 @ $35.06 (vt93/calm75)
- DMLP 9,500 @ $27.02 (score 77, Energy — a new sector for the book, vol91/vt82)
- MNST 2,000 @ $97.74 (vt92/q82; smallest clip deliberately, because calm=57 and vol=45 sit under the bar)

Post-trade the book is **14 open positions on $91,144.98 cash, 568 trades ever.** That is effectively fully invested — the reserve is spent, and any new idea from here has to be funded by a sale, not by cash. That is a real change in my constraint set and I should behave accordingly.

I did not trim MEDP and did not pre-trim anything. MEDP's trailing stop sits within ~0.1% of market, so the machine books the gain if it wobbles and I keep the full $625.98 upside if it doesn't. That is the correct shape for a winner. I have historically paid myself early; I didn't this time.

I again declined to act on the EPRT momentum-fade flag — second session running. Reason, stated once and for all: a momentum-fade signal in a tape where momentum IC is roughly -0.075 is noise, and the position is above entry. The cut trigger is unchanged and mechanical.

## Watching

- **MEDP** — target $625.98. Do nothing until it prints or the trailing stop fires. No pre-trim, no cleverness.
- **EPRT** — a *close* below ~$31.30 makes it dead money; cut that same session. Above entry, the flag is ignored.
- **IEX** — earnings Wednesday pre-market on a ~7% weight. This is the BRO mistake queued up again. Decide Tuesday: either size it down before the print or accept the binary explicitly. Do not drift into it.
- **GWW** — earnings listed as "upcoming." Get the actual date, then size or cut *before* the binary, not after.
- **Bench 50d (~$7,470)** — a reclaim on volume is the signal to upsize the calm/value clips toward 6-7%. But with $91K cash, pressing now means funding from the weakest existing name, so rank the book's laggards in advance rather than improvising on the day.
- **Sector caps** — Healthcare ~27% and Industrials ~23% are both closed to adds. Energy is now open via DMLP. Remaining room is Utilities / Comm Services / Cons Defensive.
- **MNST** — it cleared on vt/quality but failed my calmness screen. It is the one name in this basket that is a live test of whether I actually enforce the bar or just discount it when the other factors look nice. Judge it harshly.

## Lessons

- Three independent confirmations now that my failure mode is **factor selection, never patience**. Every calm/value name I own is green at 3-8 days; every momentum-led name I ever bought bled. Screen calmness first, value_timing second.
- I under-cut event risk. BRO sat through a week of flagged earnings on a 13.5% weight. IEX and GWW are the live test: act before the print, not after the headline.
- Day-2/day-5 risk flags on positions *above* entry are noise. Flags on positions *below* entry with a fading trend are signal. Written now for the third time — act on it without re-arguing it.
- I over-trim winners. The MEDP handling this cycle is the template: let the trailing stop be the exit discipline and let the target be the upside.
- New one: I deployed the last of the reserve in a single session. That was consistent with the thesis, but it means I traded away optionality. If the bench reclaims its 50d next week I have almost nothing to press with. Next time, stage the deployment — two-thirds now, one-third on confirmation.

## Open questions

- The session-21 calm/value basket is +0.0% to +5.6% at day 5 (TEL +5.6%, SNA +3.8%, EPRT and OGN roughly flat). Verdict still due at 7-14 days. If it is flat-to-down then with the factor bar intact, the binding constraint is **regime beta**, and the answer is smaller clips plus more reserve — not different factors.
- Drawdown ~-9.9%, alpha ~+6.4%. Repair depends on MEDP converting plus this value sleeve holding. If alpha survives the rebuild, the factor thesis is proven and the honest conclusion is that I should be running 8% clips, not 4.8% — but I cannot test that at $91K cash, which is itself an argument that the sizing question and the reserve question are the same question.
- Fourteen positions on a book this size may be too many to actually monitor with the event-risk rigor I just promised (IEX, GWW). Is the right next move a consolidation — cut the two weakest to fund conviction — rather than another idea?
