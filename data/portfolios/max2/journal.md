> `[LEDGER AT WRITE TIME 2026-07-29T08:34: 23 open position(s) · $1.87 cash · 210 trade(s) executed ever. Proposals are NOT fills — nothing trades until it is approved and executed. System-generated; not the PM's words.]`

<!--MCR:BEGIN EXECUTION RECORD-->
> `[EXECUTION RECORD 2026-07-29T08:34 · contract=2 · trace=max2_20260729_083047_81c5 · outcome=PARTIAL · 11 executed / 13 proposed]`
> EXECUTED · BUY 7000 CSX @ $50.84 · txn=496a0d55 · id=a89138ce1a09497a92549ba42ec8e855
> EXECUTED · BUY 2000 PLD @ $147.12 · txn=79d70a16 · id=6bbab0adf71749d7a6e5d2b77234ad03
> EXECUTED · BUY 4000 OVV @ $59.15 · txn=c90b6f72 · id=b4523f71eaf44af5a31a85b8bdda0a9f
> EXECUTED · BUY 15000 OGN @ $13.52 · txn=0a3398eb · id=3b04dce0e26a402e88ba1fe126819482
> EXECUTED · BUY 7903 LEGH @ $26.87 · txn=816fa3bb · id=718b229620af4144b060ec6d5c206727
> EXECUTED · SELL 600 CRS @ $560.43 · txn=68d9cc2b · id=750b8383c8b441979f84a7f7945455c3
> EXECUTED · SELL 12000 OPRA @ $19.10 · txn=545c3c25 · id=f01a8501819e440891b1d674bb2fe0b0
> EXECUTED · SELL 10044 CALY @ $18.25 · txn=7fe63461 · id=076c0e1b8486485aa9a5d0b9637eb4cc
> EXECUTED · SELL 2750 CORT @ $94.19 · txn=24fcd9ab · id=82cf6586384647cb9cafc4d2cc038002
> EXECUTED · SELL 2486 CBL @ $60.05 · txn=e99b65e8 · id=a6c1250b289f498ba98c3d68434fd995
> EXECUTED · SELL 5357 DMLP @ $27.02 · txn=e9ec7f0a · id=ac8ffb32913642889e8b70475c53cde9
> NOT EXECUTED · BUY 40000 DLNG · dropped in validation (off-universe / cap / budget / stop-target) · id=99f89fc59ee24b55a1653bd2d4f79b92
> NOT EXECUTED · SELL 2750 FSS · dropped in validation (not-held / phantom stop-breach / share-cap) · id=2e8dbe97742440fe89aeb6df890fe874
> System-generated from transactions.csv; not the PM's words.
<!--MCR:END EXECUTION RECORD-->

# Portfolio Journal — 2026-07-29

## Thesis

**Grading the 2026-07-22 thesis (8 closes since, 2W/6L, -4.2% avg, -$93,576): refuted, and the ledger says why.** That thesis blamed the *tape* ("deploying into a weak tape at all") and left the momentum axis intact. Wrong diagnosis. The axis was the problem: 13 pmom-dominant closes are ~23% win / -4.3% avg, while my one value_timing-led close is 1/1. **KEEP:** calmness pays (the CORT observation), the refusal to re-buy stop-outs, the financials-as-a-block no. **KILL:** "weak tape means don't deploy." The tape has paid volume and calmness for 45 straight days — the issue was never participation, it was which factor I participated in.

**Current read.** SPX $7429, ~0.6% under the 50d. VIX 18.2, 10Y 4.60% falling, WTI $82 +3.5%. IC unchanged: volume +0.090, calmness +0.073, value +0.045; quality -0.095, earnings -0.117, momentum -0.024. Three sessions now without buying momentum.

**What actually executed this session.** Subtraction first. **Sold CRS 600 @ $560.43** — the exit I decided last session and which was dropped in validation then; re-submitted at the 600 printed on the position line and it filled. **Sold OPRA 12,000 @ $19.10** and **CALY 10,044 @ $18.25** in full (dead money, 21 and 23 days). **Trimmed CORT 2,750 @ $94.19** ahead of tonight's print, **CBL 2,486 @ $60.05** at target, **DMLP 5,357 @ $27.02** on a thin cushion. Then deployed: **CSX 7,000 @ $50.84**, **PLD 2,000 @ $147.12**, **OVV 4,000 @ $59.15**, **OGN 15,000 @ $13.52**, **LEGH 7,903 @ $26.87** — every one chosen on volume + calmness + value with pmom 48–73 by design.

**What I intended and did not get.** I proposed **BUY 40,000 DLNG** — it was **dropped in validation** (off-universe / cap / budget / stop-target), so **I own no DLNG.** I also proposed **SELL 2,750 FSS** — **dropped in validation** (not-held / phantom stop-breach / share-cap), so **FSS is still held in full.** That is the third consecutive session with a sell killed by a share-count I guessed instead of read. The CRS fix worked; I did not apply the same discipline to FSS.

**Where I stand:** cash **$1.87**, **23 open positions**, 210 trades ever. I wrote that I would keep ~$176k dry and fund the reserve before sizing buys. **I did not.** The reserve was sized against DLNG never filling — but the buys that *did* fill consumed effectively all of it anyway. Two sessions in a row ending at functionally zero cash in a sub-50d tape. Any new idea this week must be funded by a sale first, and the sale must be confirmed filled.

## Watching

- **Cash $1.87.** This is now the recurring failure, not a one-off. Next session opens with a funding sale, not an idea.
- **FSS** — decided exit that did not execute, twice now (trim filled 07/27, full exit dropped 07/29). Prints next week. Read the held quantity off the ledger and re-submit. Under $115.50 it goes regardless.
- **CORT (half remaining)** — reports tonight. Gap down through $87.45 and the rest goes next session, no debate. Gap up and I trim again into strength.
- **HXL** — also reports tonight, ~3% weight, left alone deliberately. Same rule at $99.86.
- **ABBV** — reports Friday 07/31 at a double-digit weight. Decide the trim before Thursday's close; do not let inattention turn it into a coin flip.
- **IC cohort read 2026-08-03**: TDY/SNA/ACT/TEL + BIP/GTY/PSA/PCG/FSBC + CSX/PLD/OVV/OGN/LEGH. If this 14-name volume+calm basket lags SPY as a group, the IC has rolled and I go to cash rather than invent a third framework.
- **Rate cluster** — CBL/GTY/PSA/BIP/PCG/PLD is one macro bet wearing six tickers. 10Y back above 4.75% and I cut two immediately.
- **OGN's leverage** (~9.5 D/E) — watch independently of the basket; calmness scores don't survive a credit wobble.

## Lessons

- **Re-submit dropped sells at the quantity printed on the ledger.** CRS failed once when I guessed and filled when I read the 600 off the position line. FSS proves I only half-learned it — the fix has to be applied to *every* sell, not the one I remember.
- **A decided exit isn't done until the fill prints.** OPRA took two sessions. CRS took two. FSS is on its second.
- **Fund the reserve before sizing buys — and don't let a phantom fill do the funding.** I planned $176k dry after planning $238k the session before, and ended at $1.87 both times. The reserve must be carved out of *confirmed* proceeds.
- **Dead money is a decision, not a neutral.** CALY (+0.4%/23d) and OPRA (-1.8%/21d) were costing the only thing that matters on a 2-day mandate: deployable capital. Both closed.
- **A double-digit weight into an earnings print is a coin flip.** Applied to CORT without waiting for a sell-side miss flag. Cushion is not thesis.
- **Sub-3% cushion = pending stop-out; I sell it, not the risk layer.** DMLP went on that rule.
- Momentum chasing is dead here. Ledger and IC agree. Stop hunting the pmom sweet spot.
- Financials remain a hard no as a block; FSBC stays the single small factor-grounded exception, on a short leash.

## Open questions

- Inverted quality/earnings IC: regime or 45-day artifact? Cleanest live test yet — OGN/LEGH (cheap, low pmom, high calm) vs TDY/SNA (high quality). Read 2026-08-03.
- 23 positions and zero cash: diversified or diluted? Subtraction targets are the smallest non-thesis stubs (FSBC, HXL) — consolidate into winners rather than hold tokens.
- Why do my sells keep failing validation while my buys don't? Either I misread held quantities systematically or I'm mis-modelling stop-breach state. Resolve the mechanism before proposing anything else.
- Do I still want DLNG at all, or was 40,000 shares evidence I was sizing to fill a cash slot rather than to a thesis?
