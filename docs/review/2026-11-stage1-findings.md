# MCR review — Stage 1 findings (measured 2026-11-02)

Stage 1 of the [review plan](2026-11-review-plan.md). These are measurements,
not recommendations. Each finding has the numbers, where they came from, one
plain sentence on what it means, a confidence level, and at most a one-line
"possible direction" for Stage 2 to decide on.

**Confidence:** **High** means counted directly from the code or by running the
tool. **Medium** means the method can miss or over-count things (for example,
text search), so treat the number as approximate. Where something couldn't be
measured, it says so.

**What was measured:** the Mac checkout at commit `a3bd5a8c0` (`main`). The
Mac's `data/` folder is stale: its newest ledger write is 2026-10-07, and it
does not include server-only desks such as `agenteconomy`. Data findings
describe the Mac copy, not the server. Nothing was changed. The full backend
test suite ran once, read-only; the repository's own guard confirmed that
`data/` was unchanged afterwards. Tools used: `wc`, Python `ast`, `coverage`,
`ruff` and `vulture` (run through `uvx`, writing no cache in the repo), `eslint`,
`tsc` and `vitest`.

---

## Top 10 findings

1. **There is no automatic test run, and 13 backend tests already fail on the
   Mac.** Three are dated fixtures that have expired, two read the real desk
   files, and eight have a test-setup path problem. *(High; §8)*
2. **One function, `execute_approved_actions`, is 1,126 lines long and does all
   simulated trade execution.** That is the riskiest code in the system, all in
   one hard-to-review block. *(High; §1)*
3. **About 99 of the 314 settings in desk configs (32%) do nothing on the live
   desks.** 37 are never read anywhere, 11 are only written or validated, and
   51 are read only by old rule layers that AI desks skip. *(Medium; §3)*
4. **About 1,900 lines of old "mechanical" trading layers run for no desk**,
   because every tracked desk is AI-driven and returns early
   (`unified_analysis.py:1528`). That code is still kept and tested. A further
   20 modules and a 1,654-line dashboard file have no users. *(High for the
   layers, Medium for the rest; §2)*
5. **The stop-loss/trailing-stop step that runs on every desk is only 38%
   exercised by tests** (`risk_layer.py:418`). The Telegram bot, which can
   still trigger execution, is 25% exercised. *(High; §4)*
6. **There are several separate ways to fetch prices and company data.**
   Yahoo is called directly in 12 files, including once inside
   `execute_approved_actions`, alongside the shared fetch helpers. *(High for
   counts; §5)*
7. **The column layout of the trade ledgers has drifted.** 10 of 14
   `transactions.csv` files on the Mac lack columns the code expects, and the
   loader prints a warning on every load. *(High for the Mac copy; §6)*
8. **Four places write the books without going through the module that is
   supposed to own all book writes.** Two of them, both maintenance scripts,
   have no locking. *(Medium; §5)*
9. **The Python side has no linter or type checker.** It has 540 places that
   catch every error, or swallow errors silently, and 123 unused imports. The
   dashboard side is clean: 0 lint errors, 0 type errors, 240 tests passing.
   *(High; §7)*
10. **The AI and market-data libraries are each a major version behind**
    (`anthropic` 0.78 vs 2.4, `openai` 1.99 vs 3.42, `yfinance` 0.2.65 vs 1.7),
    pandas is already warning about behaviour that changes in pandas 3, and the
    Mac's installed packages don't match `requirements.txt`. *(High; §9)*

---

## 1. Largest files and functions

**Python, production code** (`scripts/` and `api/`, tests excluded): 162 files,
64,592 lines, including 9 files in `scripts/archive/`. Tests are a further 184
files and 44,406 lines. *(High)*

| Lines | File |
|---:|---|
| 3,145 | `scripts/unified_analysis.py` |
| 2,553 | `scripts/ai_allocator.py` |
| 2,317 | `scripts/watchlist_manager.py` |
| 2,232 | `scripts/stock_discovery.py` |
| 1,602 | `scripts/evaluation_ledger.py` |
| 1,571 | `scripts/portfolio_state.py` |
| 1,155 | `scripts/analysis_service.py` |
| 1,146 | `scripts/evaluation_runtime.py` |
| 1,071 | `scripts/ingest_daily.py` |
| 1,069 | `scripts/mcr.py` |
| 739 | `api/routes/portfolios.py` (largest API file) |

**Functions.** 1,770 Python functions in production code, `deploy/` and the
archive. 75 are at least 100 lines, 21 at least 200, 7 at least 300 and 5 at
least 500. *(High)*

| Lines | Function | Where |
|---:|---|---|
| 1,126 | `execute_approved_actions` | `scripts/unified_analysis.py:1994` |
| 933 | `_build_allocation_prompt` | `scripts/ai_allocator.py:1073` |
| 681 | `run_ai_allocation` | `scripts/ai_allocator.py:99` |
| 517 | `_run_update_cycle` | `scripts/watchlist_manager.py:1231` |
| 505 | `_run_ai_driven_analysis` | `scripts/unified_analysis.py:408` |
| 429 | `verify_trace_semantics` | `scripts/evaluation_ledger.py:606` |
| 312 | `_validate_allocation` | `scripts/ai_allocator.py:2095` |
| 291 | `create_portfolio` | `scripts/portfolio_registry.py:591` |
| 287 | `_score_all_universe` | `scripts/stock_discovery.py:1527` |
| 276 | `run_unified_analysis` | `scripts/unified_analysis.py:1423` |

*Meaning:* the code that executes trades, builds the PM prompt and checks the
PM's answer sits in a few very long functions. A reviewer or AI agent has to
hold hundreds of lines in mind at once to change one detail safely.
*Possible direction:* split the largest functions into named steps without
changing behaviour (Stage 4, phase 4).

**Dashboard** (`dashboard/src`): 158 TypeScript files; 34,358 lines including
CSS. The largest are `control-room/control-room.css` (4,843 lines),
`observatory/engine.ts` (1,654, unused, see §2), `observatory/decision-field.css`
(1,654), `lib/types.ts` (1,053), `review/ReviewView.tsx` (1,035) and
`observatory/PmColumn.tsx` (962). *(High)*
*Meaning:* the dashboard is large but has no single giant function like the
backend's.

## 2. Code nothing uses

**The old mechanical trading layers.** `run_unified_analysis` hands every
AI-driven desk to `_run_ai_driven_analysis` and returns at
`scripts/unified_analysis.py:1528`. All 14 tracked desk configs set
`ai_driven: true`. So the following runs for no tracked desk:
`opportunity_layer.py` (797 lines), `composition_layer.py` (391),
`execution_sequencer.py` (277), and in `unified_analysis.py` the helpers
`_run_enhanced_layers_step2` and `_run_fallback_scoring_step2` (lines 917–1185)
plus the rest of `run_unified_analysis` after line 1536. That is roughly 1,900
lines, plus the `review_proposed_actions` part of `ai_review.py`; the rest of
`ai_review.py` is still used. The tests still exercise this code:
`composition_layer.py` is 94.7% covered. *(High; the line moved from :1065,
which the 2026-07-22 audit cited.)*
*Meaning:* this code and its tests have to be kept working even though no desk
uses them, and the config settings it reads look as if they matter (see §3).
*Possible direction:* decide whether a non-AI desk will ever exist; if not, retire the layers.

**Modules no other production file mentions:** 20. 15 of them can be run by
hand (`__main__`), so they are one-off tools rather than dead code: the
`migrate_*` (4), `backfill_*` (3), `repair_benchmark_history`, `verify_system`,
`evaluation_check`, `desk_efficacy` and `migrate_learning_state` scripts. The
clearer leftovers are `webapp_helpers.py` (473 lines, old "GScott's voice"
dashboard helpers, last changed 2026-03-01), `strategy_pivot.py` (525, for an
old "PIVOT button"), `avatar_states.py` (203), `avatar_svg.py` (205),
`generate_graph.py` (55), `overlay_stats.py` (33), `build_watchlist.py` (16, last
changed 2025-08-07), and `scripts/test_integration.py` (265, a script named
like a test). *(Medium: text search on module names.)*
*Meaning:* about 1,800 lines that readers and agents may mistake for live
code. *Possible direction:* move the leftovers to `scripts/archive/` or delete them.

**Unused functions and classes** (`vulture`, API routes excluded because
decorators confuse it): 73 candidates. 15 are used only by tests; 58 are named
nowhere else. Some are false positives, such as Pydantic validators and pytest
hooks. Examples: `portfolio_state.save_transaction` (`:1166`),
`portfolio_registry.archive_portfolio` (`:894`),
`market_regime.should_buy_new_positions` (`:232`), and four functions in
`universe_provider.py`. *(Medium)*

**Dashboard files nothing imports:** `control-room/observatory/engine.ts` (1,654
lines), `control-room/fleet/MiniTile.tsx` (61), and `control-room/flag.ts` (12,
imported only by a test). *(High for engine.ts and MiniTile; searched every
import in `src/`.)*

**Unused imports and variables** (ruff, production Python): 123 unused imports,
18 unused variables. *(High)*

## 3. Config keys: written vs. actually used

**Where configs come from.** New desks copy the git-tracked `data/config.json`
(`scripts/portfolio_registry.py:629`). If that file is missing, they start from
an empty `{}` with no error. The factory then adds `birth.*` keys
(`portfolio_factory.py`), and `portfolio_config.py` validates a typed core
(schema version 5) while keeping every unknown key. So every desk inherits
every legacy key in the template. *(High)*

**Method.** Every key path in the 14 tracked desk configs (314 paths, counting
groups and leaves) was searched for as a quoted name in production Python. Keys
read in some indirect way would be missed, so the counts are approximate.
*(Medium)* The PM does not see the raw config; `ai_allocator.py:426` only takes
a hash of it.

| Group | Count | Examples |
|---|---:|---|
| Never named by any production code | 37 | all of `data_provider.*` (its module is archived); `learning.auto_tuning.*`, `learning.conviction_calibration.*`, `learning.fast_pattern_learning.*`, `learning.stop_optimization.*`, `learning.review_period_trades`; `scoring.rsi.thresholds.*`; `scoring.momentum.acceleration_bonus`; `discovery.watchlist.remove_poor_performers` and 3 siblings; `discovery.run_frequency`; `universe.refresh_frequency_days`; `chart_days`; `enhanced_trading.layer1.aggressiveness`; `enhanced_trading.layer2.enable_conviction`; `enhanced_trading.layer3.correlation_lookback_days` |
| Only written or validated, never acted on | 11 | `birth.*` (record-keeping, fine); `risk_per_trade_basis`, `max_loss_at_stop_source`, `learning.cross_dna_transfer`, `constraint_enforcement.evidence_mode` (labels the validator checks); `require_count_reduction_for_new_names_when_over_max_positions`; `strategy.ai_rationale`; `strategy.created_via` |
| Read only by the old mechanical layers that AI desks skip | 51 | all of `enhanced_trading.layer2.*` (conviction thresholds, multipliers, position sizing), most of `layer3.*` (sector limit, correlation, rebalancing), all of `layer4.*` (sequencing priorities), `enhanced_trading.rotation.*`, `initial_deployment_target_pct`, `learning.confidence_min/max/multiplier_enabled` |

Some of this is already flagged. The V5 schema marks `sector_limit_pct`,
`top3_limit_pct` and `max_correlated_positions` as `"disabled"` in
`constraint_enforcement` and documents that the AI path doesn't use Layer 3
(`portfolio_config.py:43-77`). *(High)*

*Meaning:* about a third of what a desk's config file lists has no effect on
how that desk trades. Someone editing one of those settings (in the file or
through a future screen) would see nothing happen. *Possible direction:* remove
or clearly mark each unused key, starting with the template `data/config.json`.

## 4. Test coverage by area

**Backend suite:** `tests/` and `scripts/tests/`, run once on the Mac: **2,578
passed, 13 failed, 4 skipped, in 97 seconds.** The failures are the same 13
listed in `PROJECT_STATE.md`. Coverage of production code: `scripts/` **68.2%**
of 27,889 statements; `api/` **38.6%** of 2,434. *(High)*
**Dashboard:** 39 test files, **240 tests, all passing**, in 2 seconds. *(High)*

Coverage counts which lines ran during tests, not whether the tests check the
right thing. Treat it as a map of what is untested, not proof that tested code
is correct.

| Money path | What | Lines run by tests |
|---|---|---:|
| Execution | `execute_approved_actions` (`unified_analysis.py:1994`) | 86% (401/464) |
| | `_atomic_state_writes` (`:1743`) | 86% |
| | `analysis_service.execute_slot` (`:502`) | 86% |
| | `telegram_bot.py` (can still post an execute) | **25%** |
| Books / ledger | `portfolio_state.py` overall | 79% |
| | `save_positions` (`:1393`) | 69% |
| | `portfolio_lock.py` | 100% |
| | `verify_ledger.py` | 61% |
| | `backup_books.py` | 62% |
| | `mcr.py` (includes `mcr correct`) | 62% |
| Pricing | `fetch_prices_batch` (`portfolio_state.py:541`) | 68% (54/80) |
| | `fetch_extended_hours_prices` (`:687`) | 79% |
| | `fetch_last_observed_prices` (`:773`) | 82% |
| | `public_quotes.fetch_live_quotes` (`:89`) | 68% |
| | `yf_session.py` | 77% |
| Stops (runs on every desk) | `risk_layer.process` (`risk_layer.py:418`) | **38%** (30/79) |
| PM call | `run_ai_allocation` (`ai_allocator.py:99`) | 86% |
| | `_validate_allocation` (`:2095`) | 90% |
| | `pm_contract.py` / `llm_provider.py` | 96% / 83% |
| | `portfolio_constraints.py` | 97% |
| Evaluation ledger | `evaluation_ledger.py` / `evaluation_runtime.py` | 86% / 91% |
| | `journal_finalizer.py` | 85% |
| Discovery inputs | `exchange_universe_provider.py`, `etf_holdings_provider.py` | **0%** |
| Dashboard API | `api/routes/intelligence.py` | 14% |

*Meaning:* the core execution, constraint, PM-validation and evaluation code is
well exercised. The weak spots are the stop logic every desk depends on, the
Telegram approval path, ledger verification and backups, and the API layer.
*Possible direction:* add tests for those areas first, before any refactoring touches them.

## 5. Duplicated logic

**Price and market-data fetching.** *(High for counts.)*
- The shared Yahoo download helper `yf_session.cached_download` is called from
  32 places in 16 files.
- `portfolio_state.py` has three separate price functions:
  `fetch_prices_batch`, `fetch_extended_hours_prices` and
  `fetch_last_observed_prices`. A fourth source is Public.com
  (`public_quotes.fetch_live_quotes`), and a fifth is the local Parquet bar store
  (`market_store.py`, for scans only).
- Yahoo is called directly, bypassing the shared helpers, in 12 files via
  `yf.Ticker(...)`. These include three API routes (`controls.py:226`,
  `market.py:15`, `state.py:465`) and `unified_analysis.py:2744`, which is inside
  `execute_approved_actions` (a sector lookup). `yf.download` is called directly
  in `generate_graph.py` and `ingest_daily.py`.

*Meaning:* past incidents (rate-limit spirals, stale quotes, corrupt benchmark
values) came from fetch paths that behaved differently. Every extra path is
another place where a fix may not apply. *Possible direction:* route everything through one fetch layer.

**Book reads and writes outside `portfolio_state.py`.** `AGENTS.md` says
`portfolio_state.py` is the only authority for trading data. 29 production files
read CSVs directly, though not all of them are the trading books, and 9 write
CSVs. Four write the books themselves: *(Medium)*
- `mcr.py:418` (`mcr correct`) — holds the desk lock.
- `portfolio_factory.py:676` (recapitalize deposit) — holds the lock.
- `backfill_dna_signals.py:143` (rewrites `transactions.csv`) — no lock found.
- `repair_benchmark_history.py:159` (rewrites `daily_snapshots.csv`) — no lock
  found.

In addition, `post_mortem.py:25` and `pattern_detector.py:26` still point at a
root-level `data/transactions.csv` from the single-portfolio era.

*Meaning:* a maintenance script run while the system is writing the same desk
could overwrite a fresh trade. *Possible direction:* make those scripts take the desk lock.

**Schema defined in more than one place.** *(High)*
- The CSV columns are in `scripts/schema.py`.
- The Layer 3 defaults appear both in `portfolio_config.py` and in
  `data/config.json`.
- `dashboard/src/lib/types.ts` (1,053 lines) is a hand-kept copy of the API's
  data shapes.
- The test config `tests/integration/fixtures/baseline_config.json` is a frozen
  copy of the template.

*Meaning:* when one copy changes and the others don't, things break quietly.
The 2026-04 day-change bug was this kind of break.

## 6. CSV schema drift

The column lists in `scripts/schema.py` were compared with the header row of
every CSV on the Mac, reading headers only. *(High for the Mac copy. The server
was not checked, and `agenteconomy` is not on the Mac, so the known
`agenteconomy` case could not be confirmed here.)*

- **`transactions.csv`.** The schema expects 20 columns. 4 of 14 files match
  (`asymmetric-catalyst-hunters`, `max`, `max2`,
  `unloved-microcap-cash-cows`). 9 have 18 columns, lacking `heat_at_entry` and
  `market_cap_at_entry_m`. `gregmac` has 12 and lacks 8, including
  `decision_price`, `source_proposal_id` and `source_trace_id`. Three files
  (`consensus-lag`, `gregmac`, `quiet-strength`) also have columns in a
  different order.
- **`positions.csv`.** All 15 files match: 16 required columns plus the 4
  optional session-split columns. The 2026-04 lag in `POSITION_COLUMNS` has
  been fixed.
- **`daily_snapshots.csv`.** All 15 match the 7 expected columns.

The loader (`portfolio_state.py:350-380`) adds missing columns as blanks, keeps
extra columns, and prints a `[WARN] CSV schema drift` line each time.

*Meaning:* nothing crashes. But older desks carry blank audit fields (which
proposal and trace a trade came from), and the warning repeats so often it is
easy to ignore. *Possible direction:* a one-time, locked, backed-up header migration on the server.

## 7. Lint and type backlog

**Dashboard: clean.** `eslint`: 0 errors, 0 warnings. `tsc -b`: 0 errors,
`strict` on. There are 3 `eslint-disable` comments. The memory note saying
"~31 eslint problems" is out of date. *(High)*

**Python: no linter or type checker is set up**, and none is installed in
`.venv`. Running `ruff` with default rules on production code finds 164 issues:
123 unused imports, 22 f-strings with no placeholders, 18 unused variables and
1 shadowed import. A broader style set finds 3,646, mostly long lines (2,912)
and several statements per line (325). None of the flagged items checked was a
clear real bug. For example, the self-comparison in `corporate_actions.py:69`
is a deliberate NaN check, and the loop-variable closure in
`pm_contract.py:205` is used straight away. *(High)*

**Error swallowing** (production Python): 478 `except Exception` handlers that
catch everything, 40 `except …: pass` and 22 `except …: continue`. In the
money-path files the silent ones are: `unified_analysis.py` 3,
`portfolio_state.py` 1, `ai_allocator.py` 1, `analysis_service.py` 1, and 0 in
`evaluation_ledger.py`, `public_quotes.py`, `yf_session.py` and `risk_layer.py`.
*(High for counts; whether each one is safe was not judged.)*

*Meaning:* a CI check has nothing to enforce on the Python side yet. Broad
error catching is how several past "it said OK but wasn't" incidents stayed
hidden. *Possible direction:* start a Python lint baseline in CI that only blocks *new* problems.

## 8. What stops the tests from running in CI

- **There is no CI.** There is no `.github/` folder, and the repository Stop
  hook is empty (`.claude/settings.json`). The closest thing is the server's
  release harness (`deploy/private-hosted/verify.py`, `offline_pytest.py`).
  *(High)*
- **13 tests fail on the Mac today:** *(High)*
  - 3 in `scripts/tests/test_dna_genome.py` use fixtures dated 2026-05-01 that
    have aged out of a rolling window. They will fail everywhere, and similar
    dated fixtures will keep expiring.
  - 8 in `scripts/tests/test_position_lineage.py` fail because one data path is
    not redirected in the test setup. A sibling note records that they pass on
    the server's runner.
  - 2 (`test_flag_off_equivalence.py:76`, `test_resolution_audit.py:209`) read
    the real `data/portfolios.json` and desk configs and assert per-desk flags,
    so they fail whenever the roster or a desk setting changes.
- **Tests that read git-tracked runtime files:**
  `test_constraint_policy_adapter.py:56,160` and
  `tests/integration/test_portfolio_factory.py:388` read the real
  `data/config.json` or desk configs. In CI they would read the git copy, which
  is not the server's. *(High)*
- **Tests that quietly skip without Mac-only state:**
  `test_flag_off_equivalence.py:58` skips if the real info cache is absent, and
  `tests/test_cron_scripts.py:72` skips unless the API is running on port 8001.
  *(High)*
- **In CI's favour:** the root `conftest.py` already fails any run that changes
  `data/` or reaches Yahoo, the whole suite takes about 97 seconds, and no test
  uses a `/Users/...` path. *(High)* The tests that touch API keys set fake
  values themselves. However, a local `.env` exists, and whether any test
  quietly relies on it was not checked. *(Medium)*

*Meaning:* CI could start almost immediately, but it would be red from day
one unless those 13 tests are fixed or set aside first. *Possible direction:*
fix or quarantine the 13, then add CI.

## 9. Dependencies

- **`requirements.txt`** pins 93 packages exactly. It mixes direct and indirect
  dependencies in one flat list; it was last changed 2026-10-09. The server
  installs from it (`deploy/private-hosted/RUNBOOK.md:18`). *(High)*
- **The Mac's `.venv` doesn't match it:** `cffi` is 2.0.0 (pinned 1.17.1),
  `typing-extensions` is 4.15.0 (pinned 4.14.1), and 47 installed packages are
  not listed at all (for example `fastmcp`, `mcp`, `APScheduler`). So local
  tests run on a slightly different set of packages than the server. *(High)*
- **A major version or more behind:** `anthropic` 0.78.0 → 2.4.0, `openai`
  1.99.1 → 3.42.1, `yfinance` 0.2.65 → 1.7.0, `pandas` 2.3.1 → 3.1.0,
  `starlette` 0.50 → 1.10, `pillow` 11.3 → 13.0. `fastapi` is 0.128 → 0.162.
  *(High)*
- **pandas 3 warnings** come from 5 places that combine tables:
  `portfolio_state.py:1222`, `:1319`, `:1477`, `portfolio_factory.py:672` and
  `post_mortem.py:305`. Three of these write the books. *(High)*
- **Listed but never imported by MCR's code:** `altair`, `pydeck`, `tornado`,
  `finviz`, `sec-edgar-downloader`, `GitPython`, `toml`, `beautifulsoup4`,
  `lxml`. Some may be needed by other libraries. *(Medium)*
- **Dashboard:** version ranges in `package.json`, but `package-lock.json` is
  committed, so installs are reproducible. *(High)*

*Meaning:* staying behind is safe today. But the jumps grow over time, and the
AI SDKs are the libraries most likely to drop features MCR uses. *Possible
direction:* a separate, tested upgrade pass per library, starting with pandas.

## 10. Documentation drift (noticed while measuring)

- `PROJECT_STATE.md` says "Last verified: 2026-09-25" and lists 4 active and
  8 paused desks. The memory notes say the fleet has had 6 desks since
  2026-10-31.
- The memory notes cite `unified_analysis.py:1065`; that early return is now
  at `:1528`.
- The memory note on the dashboard lint backlog is out of date (see §7).

*(High)* *Meaning:* agents that start from these notes begin from wrong facts.

---

## Money paths for a focused `/code-review` bug hunt in Stage 2

| # | Area | Start here |
|---|---|---|
| 1 | **Execution** | `execute_approved_actions` (`unified_analysis.py:1994`–`3119`), `_atomic_state_writes` (`:1743`), `analysis_service.execute_slot` (`:502`), the Telegram APPROVE path in `telegram_bot.py` |
| 2 | **Books / ledger writes** | `portfolio_state.save_transactions_batch` (`:1182`), `save_positions` (`:1393`), `save_snapshot` (`:1424`), `_load_csv` (`:350`); `mcr.cmd_correct` (`mcr.py:428`); `portfolio_factory.recapitalize` (`:626`); `backfill_dna_signals.py`, `repair_benchmark_history.py`; `verify_ledger.py` |
| 3 | **Pricing and stops** | `fetch_prices_batch` (`portfolio_state.py:541`), `fetch_extended_hours_prices` (`:687`), `fetch_last_observed_prices` (`:773`), `public_quotes.fetch_live_quotes` (`:89`), `yf_session.py`, the cross-source price check inside execution, `risk_layer.process` (`:418`) |
| 4 | **PM call** | `ai_allocator.run_ai_allocation` (`:99`), `_build_allocation_prompt` (`:1073`), `_validate_allocation` (`:2095`), `pm_contract.py`, `llm_provider.py`, `portfolio_constraints.py` and `portfolio_constraint_bridge.py` |
| 5 | **Evaluation ledger** | `evaluation_ledger.py` (hash chain, `verify_trace_semantics` `:606`), `evaluation_runtime.py`, `journal_finalizer.py` |
