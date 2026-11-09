# MCR review — Stage 2 decisions (2026-11-02)

Stage 2 of the [review plan](2026-11-review-plan.md). It builds on the
[Stage 1 findings](2026-11-stage1-findings.md). For each topic below: what it
is today, what has actually gone wrong because of it, what changing it would
cost and risk, a recommendation, and a blank line for **Greg's call**.

Recommendations use three words:

- **Keep**: leave as it is.
- **Change now**: do it early in Stage 4.
- **Change later**: worth doing, but only after the earlier phases are in place.

**Two rules apply to every change below.**

1. **MAX is off-limits.** Its DNA and config file are not edited, even to
   remove settings that do nothing.
2. **Any change to how a desk trades is opt-in per desk.** It ships behind a
   setting that is off by default, and existing desks keep their current
   behaviour until Greg turns it on for a given desk.

Everything in Stage 4 is either behaviour-neutral or opt-in.

## What was checked for this stage

Everything here was read-only. No code, data, config or service was changed.

**Live server** (release v33), using reads and listings only:
- The real ledger headers for all 7 desks.
- Every desk config.
- The systemd timers and crontabs.
- The service logs since 2026-10-01.

**Mac:** the 13 failing tests were rerun one file at a time to read their
error messages.

**Bug hunt:** a focused `/code-review` (high effort, report-only) covered:
- execution (`execute_approved_actions`);
- the book and ledger writes;
- pricing;
- the PM-output checks (`_validate_allocation`);
- the stop-loss step (`risk_layer.py`).

It produced 10 candidates. Each one was then checked by reading the code
around it and the live desk settings. **Confirmed** means the code does what
the finding says. **Latent** means the code is wrong, but no live desk setting
or recent log shows it happening.

### Stage 1 findings, re-checked on the server

**The roster.** The server has 7 desks. Six are active (`max`, `max2`,
`asymmetric-catalyst-hunters`, `agenteconomy`, `paperworkarbitrage`,
`durablevalue`) and one is paused (`unloved-microcap-cash-cows`). All 7 are
`ai_driven: true` on config schema 5.

**#3, settings that do nothing.** All 99 do-nothing settings found on the Mac
are present on all 7 server desks. The server configs have 345 setting paths in
total, so at least 29% do nothing. Three of the 99 exist only on `max2`. The
template that new desks copy (`data/config.json`) carries 34 of the
never-read settings and all 51 of the old-layer ones. None of the 99 appears as
a control in the dashboard's Settings screen. That was checked by text search,
so confidence is medium.

**#7, ledger column drift.**
- `agenteconomy`'s `transactions.csv` lacks `heat_at_entry` and
  `market_cap_at_entry_m` (confirmed).
- The other 6 ledgers have every column, but 4 of them (`max`, `max2`,
  `asymmetric-catalyst-hunters`, `unloved-microcap-cash-cows`) store the
  columns in a different order from the schema.
- The positions and daily-snapshot files all match.

The cause is twofold. First, when a desk's very first trade creates the ledger
file, the columns are whatever that trade row happened to carry
(`portfolio_state.py:1224`); since v30, new desks get a full header at birth.
Second, no code that executes trades ever fills those two columns. Only the
one-off `backfill_dna_signals.py` script does. The server shows 0 of 9 buys
filled on `agenteconomy` and 0 of 11 on `durablevalue`. On `max`, 110 of 340
buys are filled, and the latest buy (2026-11-02) is blank.

**#8, unlocked book writes.** `backfill_dna_signals.py` and
`repair_benchmark_history.py` are shipped in the v33 release, but nothing
schedules them. They are not in any systemd unit, cron entry or `mcr` command.
They run only if a person starts them by hand. The Telegram bot service is
**masked** (switched off) on the server.

### The 13 failing tests (#1): none points at a bug in the trading code

| Tests | Why they fail | Mac-only or real? |
|---|---|---|
| 3 in `test_dna_genome.py` | Their fixtures are dated 2026-05-01 and have aged out of the 90-day window the code measures. | **Real, but the test is broken, not the code.** They fail on every machine, and more dated fixtures will expire the same way. |
| 2 (`test_flag_off_equivalence`, `test_resolution_audit`) | They read the real desk list and configs, and trip on `reality-override`, a desk that exists only in the Mac's stale data (it was deleted from the server). | **Mac-only** (stale data). The flaw is real, though: the tests depend on whatever desks exist. |
| 8 in `test_position_lineage.py` | One data path isn't redirected in the test setup, so the tests read the Mac's real data. One error shows real `SPCX` history leaking in. | **Mac-only** (path setup). A 2026-10-22 note records that they pass on the server's runner. |

---

## 1. Automatic test runs (CI)

**Today.** Nothing runs the tests automatically when code is pushed. Tests
run when an agent or Greg remembers to. The full backend suite (about 2,590
tests, 97 seconds) runs only on the Mac. The server's release harness runs a
subset (504 tests at v29) before each deploy, which is the nearest thing to CI.

**What has gone wrong.**
- The 13 failures have been carried as "known" since at least 2026-10-22, so a
  14th would be easy to miss.
- In 2026-07, the integration suite silently ran on empty configs for days,
  after the desk it copied from was retired.
- The fix that keeps tests out of real data (`55862bbb5`) was written on a
  side branch and noted as "not merged" on 2026-10-22. It is in main now, but
  nothing flagged the gap in the meantime.

**Cost and risk.** Low. It takes about an hour or two to set up a GitHub Actions
workflow: backend suite, dashboard lint, typecheck and tests. A run of about 3
minutes should fit within GitHub's free monthly minutes for a private repo
(the repo is private); the current allowance wasn't checked. The repo's own guard
already blocks tests from touching `data/` or reaching Yahoo. Nothing about how
desks trade changes.

**Recommendation: Change now** (Stage 4, phase 1). Every later phase is only
safe if something checks it automatically.

**Greg's call:** Accepted the recommendation (2026-11-02).

## 2. The 13 failing tests

**Today.** See the table above: 3 broken tests, and 10 that fail only because
of the Mac's environment.

**What has gone wrong.** Failures nobody fixes teach everyone to ignore red. A
CI run would be red on day one.

**Cost and risk.** Very low, because only test files change:
- Give the 3 date tests dates relative to today.
- Point the 2 roster tests at a frozen fixture instead of the real desks.
- Redirect the one path in the lineage tests.

**Recommendation: Change now**, in the same phase as CI, so CI starts green.

**Greg's call:** Accepted the recommendation (2026-11-02).

## 3. Splitting `execute_approved_actions`

**Today.** One function, 1,126 lines (`unified_analysis.py:1994`), does all
simulated execution. That covers pricing, the guards, constraints, cash, the
ledger writes, positions, journals and evaluation. Tests run 86% of its lines.

**What has gone wrong.** Every past execution incident added another guard
inside this same function: the stale Public.com quotes (07-05), the CBZ
prior-close fill, the KLIC gap-down sale, APPF drift and JAKK. Two confirmed
bugs from this review sit deep inside it, where a reader would easily miss
them:
- A network call in the middle of the book write.
- A share cap applied after the ledger row is already written.

**Cost and risk.** High. This is the money path. Splitting it safely needs
CI, more tests that freeze its current behaviour, and a "same inputs give
byte-identical books" check before and after. Done carelessly, it could change
fills.

**Recommendation: Change later.** Do it as pure extraction into named steps,
only after phases 1–3. Fix the two bugs below first, as small separate changes.

**Greg's call:** Accepted the recommendation (2026-11-02).

**Done (review phase 10, pull request, not merged):** the function now reads as
a list of named private steps, and it still holds the desk lock and the rollback
guard itself. A harness froze its behaviour first
(`tests/integration/test_execute_characterization.py`), and its golden files did
not change at any commit. Found while splitting, none changed:
- **A second sale of one name in a batch** is written to the ledger before the
  position check that would stop or cap it. The ledger then sells more than the
  position lost, and the post-write check raises the divergence alert. The
  constraint engine caps this first, so only a failure of the engine reaches it.
  This is what remains of finding 7e.
- **An action that is neither a buy nor a sell** would be cash-checked as a buy
  and reported as executed with no ledger row. The engine rejects it first.
- **The slippage model** (off on every desk) books the slipped price in the
  ledger, but running cash and position cost use the quote.
- **Ledger prices round to cents, positions keep four decimals.** On a $1.2467
  fill the ledger shows $1.25 while its total value and the position use $1.2467.
- **A post-mortem's average cost** includes buys from earlier, closed rounds in
  the same name.
- **A bad `decision_drift_pct` or `slippage_bps`** raises a raw error after the
  price calls, not a blocked message. Nothing is written.
- **A modified buy keeps its modified size and levels when the price is refreshed.**
  A buy's own shares, stop and target are rescaled to the fresh price, but the
  values the fill actually uses when set (`modified_shares`, `modified_stop`,
  `modified_target`) are not.
- **A malformed `attempts` count in a retry slot** raises after the trades are
  written, so the status file, trace, evaluation and journal are skipped.
- **The desk config is read separately** by the market gate, the price guards,
  the open-gap guard (once per sale) and the constraint step, so an edit mid-run
  can give one execute two views of it.

## 4. Settings that do nothing (enforce or remove)

**Today.** 99 setting paths on every live desk have no effect on how it trades:

- **37 are never read** by any code. Examples: all of `data_provider.*`; the
  `learning.auto_tuning`, `conviction_calibration`, `fast_pattern_learning` and
  `stop_optimization` blocks; `scoring.rsi.thresholds.*`;
  `discovery.watchlist.remove_poor_performers` and its three siblings;
  `chart_days`.
- **51 are read only by the old rule layers** that AI desks skip (§5). These
  are all of `enhanced_trading.layer2`, `layer3` and `layer4`, `rotation.*`,
  `initial_deployment_target_pct` and `learning.confidence_*`.
- **11 are written or validated but never acted on.** Most are harmless
  records, like `birth.*`, or labels the validator checks.

**What has gone wrong.** The 2026-07-22 audit traced about 50 "the config says
X but nothing enforces it" findings to this one cause. People and agents
reasonably assume a setting in the file does something.

**Enforce or remove?**
- **Remove** (or move into a clearly labelled `legacy` block) the 37
  never-read keys and the 51 old-layer keys. Enforcing them would bring back
  the old rule system.
- **Possibly enforce, opt-in only:** sector limit, top-3 concentration and
  correlated-positions limits. These are real risk controls. The V5 config
  already has switches for them, set to `"disabled"`. Turning one on for a
  desk is a trading change, so it is Greg's choice per desk.
- **Keep:** the record-keeping keys (`birth.*`, `strategy.created_via`) and
  the validator labels.

**Cost and risk.** Low if it's done in this order:
1. Clean the template `data/config.json`, so new desks start clean.
2. Have the config loader say "ignored" for these keys.
3. Clean existing desk files one at a time, with Greg's OK. (Later Greg
   pre-approved all 7 desks, MAX included; see below.)

Removing a key no code reads cannot change behaviour, but each desk file is
live state on the server.

**Recommendation: Change later** (after CI and dead code): template first,
then the per-desk cleanups Greg approves.

**Update 2026-11-03:** Greg lifted MAX's protection ("max doesnt need to be protected")
and pre-approved the prune for all 7 desks, MAX included ("approve all"). It runs after
phase 5 ships, with a backup of each file first, and only removes keys nothing reads.

**Greg's call:** Accepted the recommendation (2026-11-02). Sector and concentration limits stay
**off on every desk**, but desk Settings gains a switch to turn the **sector**
and **top-3** limits on per desk. Today they can't be turned on at all: the
config validator rejects anything but "disabled", and
`constraint_policy_from_config` passes them to the engine as `None`. The engine
already has tested sector logic, so the work is to allow "hard" for these two,
pass them through with sector evidence, and add the switch. This happens in
phase 6, because switching one on changes trading. The **correlation** limit is
not offered: it needs price-history evidence and its own failure rules, which is
too much new machinery for what it adds. Its keys get removed with the other
dead settings.

## 5. The old rule-based layers and unused modules

**Today.** About 1,900 lines of the old mechanical layers
(`opportunity_layer.py`, `composition_layer.py`, `execution_sequencer.py` and
helpers in `unified_analysis.py`) run for no desk. Every desk is AI-driven and
returns early at `unified_analysis.py:1528`. They are still tested; the
composition layer is 95% covered.

On top of that are leftover modules with no users, about 1,800 lines:
`webapp_helpers.py`, `strategy_pivot.py`, the avatar files, `scripts/test_integration.py`
and others. The dashboard has an unused 1,654-line `observatory/engine.ts`.

**What has gone wrong.** Audits and agents spend time reading, testing and
"fixing" code that never runs. In July this made enforcement look present when
it wasn't.

**Cost and risk.** Low with CI in place: it is mostly deletion, and git keeps
the history. The one real question is Greg's: **will MCR ever run a non-AI
(rule-based) desk?** If yes, keep the layers and say so. If no, retire them.

**Recommendation: Change later** (phase 4). Remove the unused modules and
`engine.ts` without debate, and remove the old layers if Greg answers "no
non-AI desks".

**Greg's call:** No: MCR will never run a non-AI desk (2026-11-02). Remove the
old rule layers in phase 4.

## 6. Test coverage for the stop-loss step and Telegram

**Today.** The stop-loss and trailing-stop step that runs on every desk
(`risk_layer.process`) has 38% of its lines run by tests. The Telegram bot,
whose APPROVE button can execute a whole batch, has 25%, and it is masked on
the server.

**What has gone wrong.** The bug hunt found three confirmed stop-related
problems (§7a–c), all in code paths with thin test coverage.

**Cost and risk.** Low; this means adding tests only.

**Recommendation: Change now** for the stop-loss step: add tests before any
other change touches it. For Telegram, **change later**. Either retire the
APPROVE path, since the dashboard is the operator path and the bot is masked,
or test it before it is ever unmasked.

**Greg's call:** Accepted the recommendation (2026-11-02). **Remove Telegram entirely**, both
the bot and the notifier: Greg uses MCR on his phone instead. It is part of
phase 4 (dead code). Any alert that only goes to Telegram today gets a home in
the dashboard first, so no warning is lost.

## 7. Confirmed bugs from the money-path bug hunt

These are separate from the structural topics, but they belong here because
fixing them is a decision too.

**a. Protective sales are blocked on crash days.** *Confirmed in code; it has
not yet hit a held position.*
- **What happens:** a move to half the prior close or less (or to double it or
  more) is thrown out as bad data in the price fetch
  (`portfolio_state.py:592`). At execution, any sale more than 30% from the
  prior close is dropped for good as "bad data" (`unified_analysis.py:2315`),
  and only an alert is sent.
- **Why it matters:** a microcap that falls 40% overnight can't be stop-sold
  that day, and on a drop of more than 50% the stop isn't even evaluated.
- **What the server logs show** (since 2026-10-01): the "bad data, sell
  skipped" block never fired. The price filter did throw out two real-looking
  collapses: ARI at 0.37× its prior close (10-30) and DRUG at 0.42× (11-02).
  No desk held either one, so the only effect was on the candidate list. Had
  either been held, its stop would not have been checked.
- **Fix:** a narrower rule for protective sells. It changes behaviour, so it is
  opt-in per desk.

**b. Off-session stops are judged on the last close.** *Closed as intended
behaviour (Greg, 2026-11-03); no code change.*
- **What happens:** before the open and after the close, a name with no fresh
  extended-hours quote is priced at its last regular close (today's 4pm close
  after hours, the previous session's close before the open). The stop check
  judges on that price (`portfolio_state.py:150` with `risk_layer.py:470`).
- **Why it was raised:** a breach that happens only in after-hours trading,
  with no print in the last five minutes, reads "ok".
- **Greg's call:** "It should be whatever it was when it last closed or if
  the afterhours price is available it should use that". That is exactly the
  existing behaviour. Blocking the last close would also have removed the
  after-hours stop proposal for a holding that closed below its stop. Phase 3
  replaced the two xfail tests with ordinary tests that pin this rule
  (`scripts/tests/test_risk_layer_process.py`).

**c. A 2% price move cancels a stop sale.** *Confirmed; intended design, with
a side effect.*
- **What happens:** the decision-drift guard also applies to sales, and its
  drop is final (`unified_analysis.py:2348`).
- **Why it matters:** a stop sale in a falling stock is cancelled once the
  price slips more than 2% before approval.
- **What the server logs show:** the guard fired twice since 2026-10-01 (SNX
  on 10-10, JAKK on 10-23). Neither was a stop sale into a falling price; SNX's
  price had risen.
- **Fix:** exempt protective sells or make them retryable. Opt-in per desk.

**d. A network call happens in the middle of writing the books.** *Confirmed.*
- **What happens:** for a new buy with no known sector, Yahoo is asked for
  company info with no timeout. That call runs while the desk is locked, after
  the trade is written to the ledger and before positions are saved
  (`unified_analysis.py:2744`).
- **Why it matters:** if it hangs and the process is killed, the ledger and
  positions disagree. The lookup's failure message hasn't appeared in the
  server logs since 2026-10-01.
- **Fix:** look the sector up before the write starts. This is
  behaviour-neutral.

**e. The sale share-cap is applied after the ledger row is written.**
*Confirmed in code; latent.*
- **What happens:** the constraint engine already caps sale shares to the
  holding, so this backstop is reached only if something upstream breaks. If
  it ever triggers, the ledger records more shares sold than the position
  loses (`unified_analysis.py:2767`).
- **Fix:** cap before writing. Behaviour-neutral.

**f. The position-count check miscounts.** *Confirmed; live on the 6 desks with
a hard `max_positions`.*
- **What happens:** the PM-output check counts adding to a holding as using a
  new slot, and counts a partial trim as freeing one (`ai_allocator.py:2392`).
- **Why it matters:** this can drop a genuinely new name that would have fit.
  The later constraint engine counts correctly, but it cannot bring back a buy
  this check already dropped.
- **Fix:** count only new tickers. This changes which buys survive, so it is
  opt-in per desk.
- **Correction (phase 6, 2026-11-03):** not live after all. The analyze path
  has passed this check `max_positions=None` since 2026-07-29 (`e04de2f59`), so
  only the constraint engine counts, and it already counts only new tickers.
  The dead check was removed; no switch was needed.

**g. Holidays write the wrong "today" change.** *Confirmed in code; latent.*
- **What happens:** any weekday after 9:30 is treated as a trading day, and a
  fallback path skips the check altogether (`portfolio_state.py:625`, `:667`).
- **Why it matters:** on a market holiday, or a weekend fallback, the previous
  session's move is shown as today's. This affects display only.

**h. A blank stop is treated as "ok".** *Confirmed in code; low impact.*
- **What happens:** the stop check reads a blank (NaN) stop as "ok" rather than
  "no stop" (`risk_layer.py:41`).
- **Why it matters:** the outcome is the same, but any count of unprotected
  positions would be wrong. This is the same NaN trap as the benchmark
  incident.

**i. A setting of zero turns into the default.** *Latent; no live desk uses
zero.*
- **What happens:** a capital-preservation size multiplier of 0 means full
  size, and a drift tolerance of 0 means 2% (`ai_allocator.py:2277`,
  `unified_analysis.py:2272`). All 7 live desks use 0.5 and the default.

**Not a bug.** One candidate was rejected on checking: a "phantom sale"
ordering issue. The constraint engine already rejects sales of unheld names
before cash is counted (`portfolio_constraints.py:394`).

**Recommendation.**
- **Change now** (phase 3, behaviour-neutral fixes): d, e, h. (b was closed as
  intended behaviour on 2026-11-03.)
- **Change later, opt-in per desk:** a, c, f.
- **Change later, display only:** g.
- **Keep, with a note in code:** i.

**Greg's call:** Accepted the recommendation (2026-11-02).

## 8. One way to fetch prices

**Today.**
- Prices come from five sources: Yahoo daily bars, Yahoo one-minute bars,
  Public.com, the local bar store (scans only), and direct Yahoo calls in 12
  files.
- There are four different "this price looks wrong" rules: 0.5–2×, 0.7–1.3×,
  0.85–1.15× and 0.98–1.02×.
- Company info is fetched directly from Yahoo in about 7 places, outside the
  shared cache.

**What has gone wrong.** This is the system's most frequent source of
incidents:
- **2026-07-05:** stale Public.com quotes corrupted 27 positions.
- **Benchmark column:** a raw Yahoo download bypassed a guard, and 21–50% of
  rows on every desk held the wrong instrument's prices.
- **Throttling:** a throttle-amplifying refetch made scans worse.
- **Bad fills:** CBZ filled at the prior close, and JAKK was dropped by a
  price mismatch.
- **News:** since about 2026-10-01, the news fetch has returned nothing and no
  PM has seen headlines.

Each fix landed in one path, not the others.

**Cost and risk.** Medium to high. Prices feed stops and fills, so the change
has to be gradual: one shared fetch layer, with callers moved over one at a
time, each with tests.

**Recommendation: Change later.** First do the small, behaviour-neutral step
of moving the in-execution sector lookup (§7d). Then gather the sanity rules
into one place. The full consolidation comes after CI and the
`execute_approved_actions` split.

**Greg's call:** Accepted the recommendation (2026-11-02).

**Done (review phase 9, pull request, not merged):** `price_layer.py` and
`price_sanity.py`; every caller moved except those listed below. Found while
moving callers, none changed:
- **Scan quotes skip the closed-market guard.** `stock_discovery` asks
  Public.com with no session check and no Yahoo cross-check, the 2026-07-05
  stale-quote class. On score-all desks the quote only sets the watchlist entry's
  price. On a scan-led desk (MAX2) it also feeds `_analyze_stock`, the
  relative-volume scan and the two-day ranker, so off-session it can change which
  names surface. It cannot reach a fill: decision prices are refreshed separately
  and execute re-prices. Guarding it changes MAX2's off-session scan, so it is
  Greg's call.
- **Company info still bypasses the shared cache** in the API routes, the BUY
  row facts, watchlist, sector mapper, backfills and ETF filter. They now share
  one call, but reading the shared cache would change how fresh their answers
  are.
- **Some `.info` calls have no deadline:** `sector_mapper.get_sector`, the ETF
  filter and sector breakdown, and both backfills. In `prewarm_info_for_tickers`
  the per-future timeout comes after `as_completed`, so it never fires.
- **News** has returned nothing since about 2026-10-01; Analyze still asks. Not
  touched.

## 9. Ledger column drift

**Today.** On the server, `agenteconomy`'s ledger lacks two columns, and four
ledgers have their columns in a different order. The two missing columns
(`heat_at_entry`, `market_cap_at_entry_m`) are never filled by trade execution
anyway; only a one-off backfill script fills them. The loader copes, but it
prints a drift warning on every load.

**What has gone wrong.** No money was lost. The same class of problem (code
assuming columns that weren't there) caused the 2026-04 "$0 day change" bug.

**Cost and risk.** Low, but it touches live books.

**Recommendation: Change later.** Decide whether those two columns should be
filled at execution or dropped. Filling them records more data and doesn't
change trading. After that, a one-time header normalisation on the server would
be done under the desk lock, after a backup, and with Greg's approval.
Column order doesn't need fixing, because everything reads columns by name.

**Greg's call:** Accepted the recommendation (2026-11-02). Fill the two columns at execution, which records more data
and doesn't change trading.

**Done (phase 7, on main, for v38).** New BUY rows record both columns, fetched before the desk lock with a
deadline; unknown is blank; sells get neither. `mcr ledger normalize` repairs a ledger's header (dry run by
default; backup, lock, atomic write, verify on `--apply`). Past rows are not backfilled: that would be
look-ahead without point-in-time data.

## 10. Book writes without a lock

**Today.** Two maintenance scripts rewrite ledger files without taking the
desk lock:
- `backfill_dna_signals.py` rewrites `transactions.csv`.
- `repair_benchmark_history.py` rewrites `daily_snapshots.csv`.

They aren't scheduled; they run only by hand. Two other direct writers,
`mcr correct` and the recapitalize deposit, do take the lock.

**What has gone wrong.** Not with these scripts. But the 2026-07-05
lost-update bug, where two writers erased each other's rows, is exactly what an
unlocked rewrite risks if someone runs it while an update is running.

**Cost and risk.** Very low: a few lines to take the lock, and no effect on
trading.

**Recommendation: Change now** (phase 3). It is cheap insurance. Alternatively,
archive the backfill script if it won't be run again.

**Greg's call:** Accepted the recommendation (2026-11-02).

## 11. Python linting and swallowed errors

**Today.** Python has no linter or type checker, while the dashboard is fully
clean. Production Python has:
- 123 unused imports;
- 478 handlers that catch every error;
- 62 that swallow errors silently (`pass` or `continue`), 6 of them in
  money-path files.

**What has gone wrong.** Silent failures are a recurring theme:
- **News:** the fetch has returned nothing for a month with no error raised.
- **A test stub:** one quietly pointed at a function that no longer existed,
  hidden by an `except AttributeError`.
- **Scan health:** it reported success on what was really a partial failure.

**Cost and risk.** Low if new code is checked and old code isn't rewritten all
at once. Add a `ruff` check to CI that blocks only new problems. Then review
the 6 silent catches in the money paths one by one.

**Recommendation: Change now** for the CI check on new code. **Change later**
for cleaning up the old backlog.

**Greg's call:** Accepted the recommendation (2026-11-02).

**Done (phase 8, on main, for v39).** 177 catches in the money paths reviewed: 74 protected a side path and
now log a warning with the desk and ticker; 13 could leave books, a proposal or a stop wrong and now log an
error, three of them also raising a desk alert (ledger check that could not run, rollback that could not
restore a book, unreadable alert file); 90 were already correct. No trading outcome changed. The ruff
`F`/`E9` backlog (231 findings) is clear and CI lints the whole repository.

**Greg's call on the two fail-open cases (2026-11-03):** "agree with your picks". A lost decision record
(the duplicate-fill guard) now fails safe: execute refuses, writes nothing, and Trade Review says why.
An unreadable capital-preservation status stays fail-open but shows as a desk alert until a clean read.

## 12. Library upgrades

**Today.** The libraries most important to MCR are behind:
- `anthropic` 0.78 → 2.4
- `openai` 1.99 → 3.42
- `yfinance` 0.2.65 → 1.7
- `pandas` 2.3 → 3.1

pandas already warns about future behaviour in 5 places, 3 of which write the
books. The Mac's installed packages also differ from `requirements.txt`, which
is what the server installs.

**What has gone wrong.** The news fetch has been empty since about 2026-10-01.
A newer `yfinance` is one possible fix, which hasn't been tested. No incident
has come from the AI SDKs.

**Cost and risk.** Medium for each library. The PM call and pricing depend on
them, and major versions change behaviour.

**Recommendation: Change later.** Upgrade one library at a time, each as its
own change with CI:
1. pandas first, because its warnings sit in book-writing code.
2. Then yfinance, to test whether it fixes news.
3. Then the AI SDKs, only if a feature needs them.

Separately, and **now**: rebuild the Mac's environment from
`requirements.txt`. This affects the local machine only.

**Greg's call:** Accepted the recommendation (2026-11-02).

### The pandas upgrade: what it needs from a deploy (phase 11, 2026-11-04)

pandas moves from 2.3.1 to 3.1.1. That is the only line changed in
`requirements.txt`. Greg's gate: it does not merge or deploy until a 17:00 ET
ingest has run cleanly on the v40 price layer, so a failure there can't be
confused with this change.

Every release today shares one installed venv, and `deploy-vNN.py` asserts that
`requirements.txt` is byte-identical to the previous release. This release can't
use that path. The release scripts live outside this repo. This is what should
change, for whoever writes them:

1. **Build a new venv beside the shared one.** Never upgrade the shared one in
   place: v41 and any rollback run from it. Install with Python 3.12.3 from this
   release's `requirements.txt`. Then `pip check` must be clean and `pip freeze`
   must equal `requirements.txt`. It takes about 475 MB.
2. **Check it before the switch, with the services still on the old venv:**
   - Run the release harness with the new venv's Python.
   - Copy each desk's `positions.csv`, `transactions.csv` and
     `daily_snapshots.csv` aside, read and rewrite the copies with pandas 3, and
     `cmp` them. Any file MCR wrote must come back identical. A difference means
     a hand edit (`12.50` becomes `12.5`, on either version) or something new to
     diagnose. Stop and look.
   - Read the real bar store with both venvs, read-only, and compare row counts
     and a checksum of `close`.
3. **Point only the new release at the new venv.** Its `.venv` points at the new
   venv, and v41's stays as it is. Replace the byte-identical assertion with a
   check that the venv a release points at was built from that release's
   `requirements.txt`. Runtime provenance has to record the venv. Changing only
   the `current` symlink already fails the provenance checks (`DEVELOPMENT.md`).
4. **Restart everything that runs Python.** systemd units start
   `/opt/mcr/current/.venv/bin/python`, so the API and the timers pick up the
   new venv at their next start. The usual rules still apply: start right after
   a quarter-hour tick, and check backup headroom.
5. **Rollback points back at v41 and the old venv.** Keep the old venv until the
   new release has been through a full cycle: ingest, scan, analyze, execute.
   Data written by pandas 3 stays readable on 2.3.1, checked in both directions:
   - Books are plain CSV.
   - Bar store files keep their column types (`string`, `timestamp[ns]`), because
     `market_store` pins them.
   - The one exception is the short-lived bars cache: a frame pickled by pandas 3
     does not load on pandas 2. `yf_session` already treats that as a corrupt
     entry, evicts it and refetches, so a rollback costs some refetching. Clearing
     `yf_cache` during a rollback avoids the burst.
6. **Watch after go-live:** the first ingest and scan, `TypeError` in the logs,
   evictions marked "corrupt", and `mcr verify` on every desk after the first
   trade.

**One thing changes in the books, on purpose.** pandas 3 reads every CSV number
exactly. pandas 2 could nudge the last digits of a long decimal each time a file
was rewritten (`11235.300000000001` became `11235.3`). With 3.1.1 those digits
stay put, and the old behaviour can no longer be selected (`float_precision` has
no effect). The largest difference measured was $0.00000000001. Rewriting a file
pandas 2 wrote changes nothing. Running 3,000 random desks through execute with
pandas 2 patched to read numbers exactly gave identical bytes in all 3,000, so
this is the only difference found there.

**Greg's call:** Accepted the long-decimal change (2026-11-04). Merged as PR 15 and
deployed as v42 the same evening, following the steps above with one addition: the
deploy process runs from the old venv's real path, because the release swap repoints
`/opt/mcr/current/.venv` and later imports would otherwise mix the two pandas versions.

### The yfinance upgrade: what it needs from a deploy (phase 11, 2026-11-09)

yfinance moves from 0.2.65 to 1.8.0. Four lines change in `requirements.txt`,
because yfinance 1.8.0 needs `curl_cffi` 0.17 or newer, and that needs newer
`cffi` and `certifi`:

| Library | From | To | Released |
|---|---|---|---|
| `yfinance` | 0.2.65 | 1.8.0 | 2026-11-03 |
| `curl_cffi` | 0.13.0 | 0.17.0 | 2026-10-26 |
| `cffi` | 1.17.1 | 2.1.1 | 2026-08-03 |
| `certifi` | 2025.8.3 | 2026.10.23 | |

**Why 1.8.0 and not 1.7.0.** 1.7.0 (2026-08-26) is older and better worn in, but
it does not fix headlines and still fills the logs with pandas warnings. 1.8.0
does both. It is six days old on the day of this change; that is the trade.

**What was checked, 2026-11-09, on clean Python 3.12 environments built from
`requirements.txt` (old), and the same with the four lines changed (new):**

- **Prices are identical.** Daily bars for single names, several names and an
  index; bars with dividends and splits; 5-minute and 1-minute bars; `.info`
  (same keys, same values); `Ticker.history`; ETF top holdings.
- **MCR's own functions return the same numbers**, run live after the close
  with every write sent to a temp folder: `fetch_prices_batch`,
  `fetch_extended_hours_prices`, `fetch_last_observed_prices`, `daily_bars`
  (fresh and from the disk cache), `interval_bars`, `index_history`,
  `company_info`, `fetch_benchmark_value`.
- **The full offline suite passes on the new environment:** 3,277 passed, 9
  skipped. None of the skips is about Yahoo: they need a running API, Linux
  root, or the production `.info` cache.
- **Yahoo gets the same number of requests in normal use** (21 for a 20-name
  download, 11 for three `.info` lookups, on both).
- **The offline guards still hold.** `hosted_startup.py` and
  `offline_pytest.py` block `curl_cffi.requests.Session.request`; on the new
  versions that still stops every download, `.info` and `.news` call.
- **yfinance's own cookie cache** (`py-yfinance/*.db`) has the same layout, so
  the files on the server carry over.

**What is different, on purpose or not:**

1. **Headlines work again.** `Ticker.news` reads Yahoo's current feed. On
   0.2.65 it fails for every ticker. The headline switch
   (`MCR_NEWS_HEADLINES`) stays off in this change. Turning it on is a separate
   call for Greg, because it changes what the PM reads and adds a Yahoo request
   per held name to each Analyze.
2. **Intraday bars come back in New York time, not UTC.** Daily bars are
   unchanged. Every reader of intraday bars converts the time zone or uses the
   absolute timestamp (`fetch_extended_hours_prices`,
   `fetch_last_observed_prices`, the chart endpoint, `equity-intraday`), and the
   live results above match to the second.
3. **No more pandas warnings from yfinance.** They were about 11 MB a day in the
   ingest log on v42.
4. **Log wording for a missing symbol changed.** `yf_throttle` still sorts it
   into `missing`, and a rate limit still lands in `throttle`, which is the only
   counter the scan and the ingest read. `test_yf_throttle.py` pins the new
   wording.
5. **When Yahoo is rate-limiting, yfinance now sends about 1.5 times as many
   requests** (56 against 38 for a 20-name download answered entirely with 429,
   simulated offline). It retries each name with its other cookie method. MCR's
   breaker still stops after three throttled chunks, so the extra is bounded,
   but a throttled scan leans on Yahoo a little harder than before.
6. **yfinance no longer keeps download results in a module global**
   (`shared._DFS`). MCR's download lock stays as it is.

**Deploy.** The same shape as the pandas release above: build a new venv beside
the current one from this release's `requirements.txt`, check `pip check` and
that `pip freeze` equals `requirements.txt`, run the release harness with the
new venv, point only the new release at it, and keep the old venv for rollback.
The disk cache needs no clearing in either direction: bars are plain pandas
frames, and a cached intraday frame in the other time zone is read correctly.

**Watch after go-live:** the first update, scan and 17:00 ET ingest; the
`throttle` count in scan health; the ingest log size; and, in the first
off-session Analyze, that the after-hours price path still returns prices.

**Greg's call:** Approved (2026-11-09): "Yes, v52 tonight". Merged as PR 17 and
live in v52 since 17:37 ET that day, deployed after the 17:00 ET ingest. The
server harness passed 867 tests, a server-side comparison of old and new against
Yahoo matched, and after the switch the books reconcile on all six desks.
Headlines stay off; turning them on is a separate decision.

## 13. CSV files vs a database

**Today.** Each desk's books are three CSV files, written:
- under a desk lock;
- with atomic file replacement;
- with backups on the server;
- next to a hash-chained evaluation ledger.

The biggest ledger (`max`) has 705 rows.

**What has gone wrong.** Every past books incident was a logic error, not a
CSV limit, and a database would have stored the same wrong values:
- the write-on-GET that corrupted 27 positions;
- the unstable sort behind MAX's $16.8K drift;
- the benchmark column holding the wrong prices;
- the lost update.

The lost update was fixed with the lock. The one thing a database such as
SQLite would add is true all-or-nothing writes across positions, transactions
and snapshots. The current rollback doesn't survive the process being killed
mid-write (see §7d).

**Cost and risk.** Very high. About 29 files read CSVs directly. Backup,
restore, verify, deploy and the hosted startup checks all assume CSV. A
migration would touch every money path at once.

**Recommendation: Keep CSV.** The useful step toward any future database is
routing every read and write through `portfolio_state.py`, which is worth doing
anyway. Revisit only if MCR outgrows one server or needs concurrent writers.

**Greg's call:** Accepted the recommendation (2026-11-02).

## 14. Committing straight to main

**Today.** Work goes straight to `main`: 121 commits since 2026-10-01. There
are 14 local branches not merged into main, and 12 worktrees. A push does not
deploy anything; deploys are separate, gated by the server's release harness,
and manual.

**What has gone wrong.** Nothing broke the server because of main-only
commits. The failed v29 deploy was caused by a desk with no ledger, not by the
commit flow. The cost shows up elsewhere: fixes sitting on side branches, and
several agents (Claude and Codex) committing to one branch with nothing
automatic checking them.

**Cost and risk.** Pull requests add a step to every change. For a solo,
agent-driven project, that is mostly overhead, unless CI checks each pull
request.

**Recommendation: Keep main-only for ordinary changes**, once CI runs on every
push (§1). **Change** to a branch plus pull request only for the large, risky
pieces: the `execute_approved_actions` split, the price-fetch consolidation and
any storage work. For those, CI results should be visible before they land.

**Greg's call:** Accepted the recommendation (2026-11-02).

---

## Proposed Stage 4 order (safest first)

Each phase is its own small set of commits, verified by CI, and deployed only
when Greg says so. Phases 1–4 change no trading behaviour. Anything later that
changes behaviour is opt-in per desk and off by default. Since 2026-11-03 MAX is
handled like any other desk.

1. **CI.** Add automatic backend tests, dashboard lint, typecheck and tests,
   and a `ruff` check on new code. In the same phase, fix the 13 failing tests,
   so CI starts green. Rebuild the Mac environment from `requirements.txt`.
2. **Tests only.** Add tests for the stop-loss step, ledger verification and
   backups.
3. **Behaviour-neutral fixes.** These are §7d (move the sector lookup out of
   the write), §7e (cap before writing), §7h (NaN stop), and locks on the two
   maintenance scripts (§10). §7b was closed as intended behaviour (Greg,
   2026-11-03).
4. **Dead code.** Remove the unused modules, `engine.ts` and Telegram (bot and
   notifier, after re-homing any Telegram-only alerts in the dashboard). Remove the old
   rule layers (Greg confirmed there will be no non-AI desks).
5. **Settings that do nothing.** Clean the template first. Then make the
   loader report ignored keys. Then prune the desk files; Greg pre-approved all 7,
   MAX included.
6. **Opt-in trading fixes.** These are the Settings switches for sector and
   top-3 limits (§4), crash-day protective sells (§7a),
   retryable protective sells under the drift guard (§7c), and the slot count
   (§7f). Each sits behind a per-desk setting that is off by default.
   *Done on main 2026-11-03, for v37; every switch is off on every desk.* §7c
   chose "exempt" over "retryable": a stop sale still at or below its stop
   fills at the new price. §7f needed no switch: since 2026-07-29 the
   PM-output count cap had no live caller (the constraint engine, which
   counts correctly, owns the count), so the dead cap was removed instead.
7. **Ledger columns.** Fill or drop the two columns, then do the one-time
   locked, backed-up header normalisation on the server (§9).
8. **Old lint backlog and the money-path silent catches** (§11).
9. **One price-fetch layer**, moved over gradually (§8), on a branch with a
   pull request.
   *Open as a pull request 2026-11-03; every move is behaviour-neutral. The
   findings it raised are under §8.*
10. **Split `execute_approved_actions`** (§3), on a branch with a pull request,
    with byte-identical book checks.
11. **Library upgrades**, one at a time: pandas, then yfinance, then the AI
    SDKs only if needed (§12).

**Not planned:** moving the books to a database (§13).
