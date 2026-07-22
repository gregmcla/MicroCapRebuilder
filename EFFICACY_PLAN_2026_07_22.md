# Efficacy Plan — why the live desks trail, and what to do

Created 2026-07-22, after the remediation. Distinct from `REMEDIATION_PLAN_2026_07_22.md`:
that fixed *correctness* (does the system tell the truth). This is about *efficacy*
(does the strategy make money vs. the benchmark).

## What the check found — and how it changed the recommendation

My first instinct was "enforce deployment — the idle cash is the alpha gap." **Checking
it proved that wrong**, which is exactly why it was worth checking. The idle cash on the
trailing desks is *partly deliberate*: ACH's own journal says it's "taking ONE clean DNA
match" — it's *selecting*, not stalling. Forcing more trades would dilute a working desk's
edge. The real lever is different.

**Live & meaningful desks** (gov-infra + manualbuy are paused/meaningless; excluded):

| Desk | Closed | Win% | Payoff | Expect/trade | Cash | Avg size | Target | Read |
|---|---|---|---|---|---|---|---|---|
| **max** | 287 | 41% | 2.2 | +$2,918 | 26% | **10.5%** | 12% | **Works** — sizes to conviction |
| **ACH** | 59 | 54% | 1.8 | +$2,410 | 56% | **6.3%** | 15% | Good picks, **half-sized** |
| **max2** | 94 | 54% | 1.1 | +$3,940 | 15% | 6.1% | 12% | Best expectancy; trails by *style* |
| **unloved** | 117 | 39% | 2.4 | +$372 | 53% | **3.2%** | **60%(!)** | 15 tiny positions — edge diluted |
| quiet-strength | 2 | — | — | — | 4% | 12.1% | 14% | Too new |
| consensus-lag | 0 | — | — | — | 14% | — | — | Born today |

**The finding:** the desk that works (max) sizes its positions to conviction (~10.5% vs a
12% target). The desks that trail **size their picks well below conviction** — ACH at 6.3%
of a 15% target, unloved at 3.2% spread across 15 names. And the mechanism is concrete:
**`enforce_max_positions` is OFF on max, ACH, unloved, and max2**, and that flag is what
renders the SIZING TARGETS block in the allocation prompt. So those desks get *no sizing
anchor* — the AI defaults to conservative 4-6% sizing. max escapes only because its "GO!
size with conviction" DNA overrides. unloved additionally carries a nonsensical
`max_position_pct: 60`, giving the AI no usable anchor even if the block rendered.

**So the lever is sizing-to-conviction, not trade frequency.** This *captures* the edge a
selective desk already has (ACH's 54% win / 1.8 payoff is real) instead of forcing it to
manufacture new, worse trades.

**Two honest caveats before acting:**
1. **The benchmark yardstick is itself suspect.** The audit's carry-forward (11.3): desks
   start ~90% deployed vs a 100%-invested index, and alpha isn't dividend-consistent. Some
   of the "trailing" is a measurement artifact. Fix the yardstick *before* judging desks.
2. **Sizing bigger is right only where the picks are good.** ACH (54% win, +EV) — yes.
   unloved (39% win, +$372 tiny) — its picks are marginal; bigger sizing there raises
   variance without a proven edge. unloved's problem is *style* (value microcaps in a
   momentum tape), not sizing. Different fix.

---

## Global constraints

- **MAX's DNA is protected** (memory `project_max_dna_protected`) — never change it. It's the
  reference for what "works" looks like; we clone *into* its pattern, never edit it.
- **Opt-in for behavior changes** (memory `feedback_opt_in_for_new_behavior`) — sizing/config
  changes are per-desk, applied deliberately, never fleet-wide by default.
- **Business decisions are Greg's** — retire/concentrate/kill calls are flagged as his; the
  plan builds the evidence and the levers, not the verdict.
- `data/portfolios/{id}/*.csv` are gitignored, no history — back up before any config write.

---

## Phase 0 — Fix the yardstick first (you can't act on a wrong measurement)

**Why first:** every downstream decision ("does unloved beat its benchmark?") depends on a
fair comparison. Right now it isn't fair.

### Task 0.1 — Deployment-adjusted, dividend-consistent benchmark (audit 11.3)
- [ ] In `analytics.py` Jensen/alpha + `desk_efficacy.py`: compare the desk's return to the
  benchmark **over the desk's actual deployed capital and period**, not a 100%-invested index
  from day one. Use a consistent dividend basis (both adjusted or both not).
- [ ] **Verify:** re-run `desk_efficacy.py`; confirm the alpha for a desk that held large cash
  (ACH 56%) is no longer penalized for capital it never deployed.

### Task 0.2 — Make efficacy a standing report, not a one-off
- [ ] Exclude paused desks from `desk_efficacy.py` (gov-infra/manualbuy shouldn't muddy it).
- [ ] Add a **kill/keep verdict column**: `RETIRE` if per-trade expectancy < 0 over ≥50 closed
  trades; `REVIEW` if negative alpha over a full regime cycle; `KEEP` otherwise.
- [ ] **Verify:** the report prints a verdict per live desk; no live desk currently trips
  `RETIRE` (gov-infra would, but it's paused).

**GATE:** `desk_efficacy.py` gives a fair alpha and a kill/keep verdict per live desk.

---

## Phase 1 — Sizing to conviction (the verified lever)

**Why:** the trailing desks have good/decent picks sized at half-conviction because they get
no sizing anchor. This is the highest-leverage, evidence-backed change.

### Task 1.1 — Decouple the sizing anchor from the count cap
- [ ] In `ai_allocator.py`, the SIZING TARGETS block only renders when
  `enforce_max_positions: true` — which *also* turns on hard position-count truncation. These
  are two different things. Gate the sizing-guidance block on its own flag (or render it
  whenever `max_position_pct` is sane), so a desk can get sizing guidance WITHOUT the count cap.
- [ ] **Verify:** build a prompt for ACH; confirm the SIZING TARGETS block appears without
  `enforce_max_positions`.

### Task 1.2 — Give ACH and max2 a real sizing anchor (opt-in, per desk)
- [ ] Back up books. For ACH and max2: keep `max_position_pct` (15 / 12), set the sizing
  anchor on, `deploy_target` already 90%. This tells the AI: standard names land at ~12-15%,
  high-conviction can flex to the 25% ceiling — instead of defaulting to 6%.
- [ ] **Do NOT** force trade frequency — ACH stays free to hold cash when it sees no setup.
  The change is *size the setups you do take to conviction*.
- [ ] **Verify:** next manual analyze, confirm ACH's proposed buys are sized ~12-15%, not 6%;
  the prompt shows the anchor; a low-conviction run can still propose 0 buys.

### Task 1.3 — Fix unloved's nonsensical 60% target
- [ ] `unloved` has `max_position_pct: 60` — meaningless (a single 60% position). Set it to a
  sane value for a diversified value book (e.g. 8-12%), and reduce the position count so it
  isn't 15 tiny 3% names. The goal: fewer, conviction-sized value positions, not confetti.
- [ ] **Verify:** proposed unloved positions cluster near the new target, position count falls.

**GATE:** ACH/max2 size to conviction on the next analyze; unloved's target is sane. Re-run
`desk_efficacy` after a few cycles — expectation: ACH's absolute return rises toward its
benchmark *without* a drop in win rate (edge captured, not diluted).

---

## Phase 2 — The unloved decision (style, not sizing)

**Why separate:** unloved trails because value microcaps lagged a momentum-led market and its
edge-per-trade is thin (+$372). Bigger sizing there is a leveraged bet on a marginal edge.

### Task 2.1 — Give it a defined trial with a kill rule (Greg's call)
- [ ] Decide: (a) **concentrate** — fewer, bigger value positions (Phase 1.3) and give it one
  full regime cycle (through a choppy/down stretch where value should shine), with a rule:
  *if it can't beat its benchmark over a cycle that includes a non-momentum regime, its style
  has no edge and it retires or re-DNAs into max's pattern*; or (b) **re-DNA now** if you don't
  believe value-microcap has an edge in this environment.
- [ ] **This is a business decision.** The plan's job is the rule + the measurement (Phase 0),
  not the verdict. I can implement either once you choose.

**GATE:** unloved has an explicit trial window + kill rule on the calendar, or a re-DNA decision.

---

## Phase 3 — Clean up the dead weight

**Why:** gov-infra and manualbuy are paused and meaningless but still exist; gov-infra would
trip the RETIRE rule (−$889/trade over 67 trades). max-b is paused too.

### Task 3.1 — Formally retire the meaningless desks (Greg's call)
- [ ] Via `portfolio_factory.retire` (the lifecycle path): retire gov-infra and manualbuy so
  they leave the registry rotation, stop appearing in efficacy, and their intent is recorded.
  (They're already out of cron.) Confirm no resource use.
- [ ] max-b: decide keep-paused vs retire — it has −$1,610/trade over 28 trades (smaller
  sample). Your call.
- [ ] **Verify:** `list_portfolios.py` and `desk_efficacy.py` show only the desks you care about.

**GATE:** the fleet the system tracks == the fleet you actually run.

---

## Phase 4 — Make it a standing discipline, not a one-time look

**Why:** the whole point of `desk_efficacy` + a fair yardstick is that kill/keep becomes a
*rule that runs*, so you never again discover a −$889/trade desk in an audit months later.

### Task 4.1 — Schedule the efficacy verdict + surface it
- [ ] Run `desk_efficacy.py` weekly (cron) and Telegram/log the kill/keep verdicts; flag any
  desk that trips RETIRE or REVIEW.
- [ ] Optionally add the per-desk alpha tile to the dashboard overview (the backend already
  computes benchmark comparison).
- [ ] **Verify:** a simulated negative-expectancy desk trips the alert.

**GATE:** kill/keep is a weekly signal, not a memory you have to hold.

---

## The bigger question (worth sitting with, not a task)

max is your **only** large-sample proven edge (+3.3 alpha, 287 trades, the trend-following
signature: low win rate, high payoff, cut-losers/let-winners). You've *already* concentrated
by pausing the desks you don't believe in. The open question is whether the remaining
trailing desks (ACH, unloved) have a *distinct, testable* edge worth capital, or whether the
honest move is to clone max's pattern into more desks and let `desk_efficacy` retire what
doesn't replicate it. Phase 0-1 buy you the evidence to answer that fairly; the answer is
yours.

## Sequencing & effort

0 → 1 → (2, 3 in parallel) → 4. Phase 0 is mandatory-first (fair measurement). Phase 1 is the
real leverage and mostly config + one small prompt change. Phases 2-3 are decisions I
implement once you choose. Phase 4 makes it durable.

| Phase | What | Risk |
|---|---|---|
| 0 measurement | fix benchmark math, kill/keep report | low (read-only-ish) |
| 1 sizing | decouple anchor, enable per desk, fix unloved target | medium (behavior — opt-in, per desk) |
| 2 unloved | trial+kill or re-DNA | **your decision** |
| 3 cleanup | retire meaningless desks | low (your decision) |
| 4 discipline | scheduled efficacy verdict | low |

## What I recommend first
**Phase 0, then Phase 1.2 on ACH only.** Fix the yardstick, then give your best-picking
trailing desk (ACH: 54% win, +$2,410/trade) a real sizing anchor and watch one cycle. If its
absolute return climbs toward its benchmark with the win rate intact, the thesis is proven and
you roll it to max2. If not, we learned it cheaply on one desk. That's the smallest experiment
that tests the whole idea.
