# Group D: learning, birth, dna_derivation, strategy, model/provider, journal/memory, benchmark, identity

Code read: `main` at 1472cad5a. Live values come from `group_D.txt` and the server config copies in `configs/`.
Desks: max, max2, asymmetric-catalyst-hunters (ACH), agenteconomy, paperworkarbitrage, durablevalue, unloved-microcap-cash-cows (paused).

Status labels:
- LIVE: changes what the PM sees, what it is allowed to do, or the books.
- DISPLAY-ONLY: read only by the dashboard, reports or the API.
- DEAD: nothing reads it, or every read has no effect on today's desks.
- BOOKKEEPING: a record or contract marker. The validator may check it, but no behaviour depends on its value.
- SHADOW: read only by the shadow learning pipeline, which never touches config. It has no trading effect.

Two facts about the code change many of the rows below:
1. **The Memory switch gates learning.** With `memory_enabled=false` the post-execute shadow learner never runs (`unified_analysis.py:2576-2580`), and reflection never runs (`:2589`). Today max, max2 and ACH have memory off. On those three desks every `learning.*` value, `strategy_dna_changed_at` and `journal_ai_*` does nothing.
2. **Saving fills in defaults.** `portfolio_config._normalized_in_original_order` (`portfolio_config.py:323-343`) does `ordered.update(model_dump)`. Any validated save therefore writes every declared field with its default, including `memory_enabled`, `journal_enabled` and the `learning.*` block. That is why the newer desks show `memory_enabled: true` and `journal_enabled: true`. unloved (paused) has not been saved since those fields were added, so it lacks them.

Dashboard-editable keys in this group:
- `strategy_dna` (`settingsGroups.ts:19`).
- The Model dropdown, which writes `ai_model` and `ai_provider` together (`PortfolioSettings.tsx:57-72`, `SettingsPane.tsx:40-51`).
- The Memory switch, which writes `memory_enabled` and `journal_enabled` together to the same value (`settingsGroups.ts:136-137`).
- `starting_capital` is shown read-only and disabled (`PortfolioSettings.tsx:339`).

Nothing else in this group is editable.

---

## Part 1: every setting

### Model and provider

| Setting | Readers | Status today | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `ai_driven` (all true) | `unified_analysis.py:1088` (Analyze raises ValueError if false); `learning_state.py:117` (DNA fingerprint fallback, only when DNA is empty); `portfolio_config.py:405` (migration 999→null); `api/routes/state.py:413` (display) | LIVE as a gate, but always true | A desk without it cannot Analyze. The rule-based path is gone. Stage: Analyze entry. | no | **Fixed rule.** It can never be false on a working desk. Make it implicit and drop the key later. |
| `ai_model` (max gpt-6.1-sol; max2 and durablevalue gpt-6.1-terra; ACH claude-opus-4-6; unloved claude-opus-5; agenteconomy and paperwork missing) | `ai_allocator.py:356` (PM model); `journal_finalizer.py:512-521` (journal model fallback); `api/routes/state.py:165` `_pm_model` (display, FocusTile, PmTab); `portfolio_config.py:184,204` (validator); `evaluation_ledger.py:345-346`, `evaluation_runtime.py:495` (records the model as proposal origin) | LIVE | Picks the PM model for every Analyze. If the key is missing, the desk runs `schema.CLAUDE_MODEL` = `claude-opus-4-8` (`schema.py:120`). So agenteconomy and paperwork silently follow that constant. Stage: PM call. | yes (Model) | **Keep as an operator choice.** It is neither DNA nor a fixed rule. Consider writing it explicitly on the two desks that lack it, so a constant bump does not change their PM. |
| `ai_provider` (openai on max, max2, durablevalue; missing elsewhere, which means anthropic) | `ai_allocator.py:129` (client routing); `journal_finalizer.py:508` (fallback); `portfolio_config.py:173-205` (validator: openai requires `ai_model`); `llm_provider.py:75` | LIVE | Routes the PM call to Anthropic or OpenAI. Stage: PM call. | yes, indirectly (written with the model) | **Fixed rule (derived).** `pm_models.model_config` already maps model to provider. The key is redundant with `ai_model`. |
| `journal_ai_model` (max, max2: gpt-5.6-terra) | `journal_finalizer.py:512-521` | DEAD today. Its only reader returns early when `journal_enabled` is false (`journal_finalizer.py:505`), and max and max2 have the journal off. | Would pick the model that finalizes the journal after execution. | no | **Delete** from max and max2. The code already falls back to `ai_model`. Note: gpt-5.6-terra is not in `pm_models.PM_MODELS`. |
| `journal_ai_provider` (max, max2: openai) | `journal_finalizer.py:508`; `portfolio_config.py:173,206-217` (validator) | DEAD today, for the same reason | Provider for the journal finalizer. | no | **Delete** (follow `ai_provider`). |

### Memory and journal switches

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `memory_enabled` (false on max, max2, ACH; true on agenteconomy, paperwork, durablevalue; missing on unloved, which means true) | `ai_allocator.py:1101` and the gates at 1105, 1112, 1411, 1538, 1591, 1613, 1643, 1657-1745, 1776, 1801, 1816, 1877, 1892, 1923; `unified_analysis.py:599` (factor efficacy given to candidate gates), `:2576` (shadow weight learning), `:2589` (reflection); `lesson_decisions.py:77` (display) | LIVE | Off removes from the PM prompt: performance, learned-weights block, factor efficacy, vetoes, lessons and observations, re-entry context, journal, unreconciled cycles, and the strategy-change note. It also turns off post-trade reflection and shadow learning, and leaves candidate gates armed without efficacy. Stage: prompt build and post-execute. | yes | **Keep as an operator switch.** |
| `journal_enabled` (false on max, max2, ACH; true on the other three; missing on unloved) | `ai_allocator.py:528,534,563,575` (journal draft), `:1102,1801,1816,1877,1892` (prompt blocks); `unified_analysis.py:865,2792` (pending slot, finalization); `journal_finalizer.py:505,846`; `portfolio_factory.py:99-105` (lifecycle and capital journal lines) | LIVE | Off means no journal draft, no finalizer, no journal in the prompt, and no lifecycle journal lines. Stage: prompt, post-execute and lifecycle. | yes, but only together with memory (one switch writes both) | **Keep, merged with Memory.** The UI already ties them, and no desk has them set differently. A single key would remove a state that cannot be reached. |

### Strategy DNA

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `strategy_dna` | `unified_analysis.py:440` → `ai_allocator.py:1937` (the "YOUR MANDATE — STRATEGY DNA" block); `learning_state.py:112` `dna_fingerprint` (binds lessons and weight candidates to the DNA, so editing the DNA lapses approved lessons via `lesson_decisions.py:47`); `dna_change.py:122` (alignment); `api/routes/intelligence.py:143` (audit context); `portfolio_factory.py:250,477` (fork) | LIVE (the core input) | The text the PM reads before every decision. If it is empty, a generic fallback mandate is used (`ai_allocator.py:1937`). | yes | **It is the DNA.** |
| `strategy_dna_changed_at` (max, max2, ACH) | Written by `api/routes/portfolios.py:437` when a DNA edit is saved. Read by `dna_change.py:164` through `ai_allocator.py:1801`, but only when memory **and** journal are on. | DEAD today. The three desks that have it all have memory and journal off. | Adds a facts-only "STRATEGY CHANGED" note until the PM writes its first journal entry after the change. | no (auto-written) | **Keep as a record.** It becomes live if memory is turned on. |
| `dna_derivation.dna_sha256`, `.values.*`, `.derived_at` (max2 only) | Written only by the dashboard (`PortfolioSettings.tsx:115`, `SettingsPane.tsx:81`) when a DNA edit is saved after a proposal was fetched. Read only by `dna_change.alignment` (`dna_change.py:116-142`) through `GET /dna/alignment` (`api/routes/portfolios.py:513-530`), shown in Settings and PmTab. | DISPLAY-ONLY | Records which DNA hash the settings were derived from, and the values the interview proposed. Note: `values` holds **all** proposed values, including ones the owner skipped. Alignment warns when the DNA hash changed since derivation, or when watchlist names fall outside the derived cap range. `derived_at` has no reader. | no | **Keep as a record.** Birth does not write it, so factory desks never get the alignment check (see Part 2). |

### Strategy block

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `strategy.name` (max and max2 "Default"; ACH and unloved "Custom"; the factory desks have their display name) | `unified_analysis.py:1104` (trace `portfolio_name`); `api/routes/dna.py:31` (DNA profile title); `learning_state.py:114` (fingerprint fallback, only when DNA is empty) | DISPLAY-ONLY | A label. It is stale on the four older desks. The real display name lives in the registry (`portfolios.json` `name`, edited by rename). | no | **Delete.** Use the registry name. |
| `strategy.sectors` (all `[]`) | none (written at `portfolio_registry.py:801`) | DEAD | Wizard-era record. The factory never passes sectors. | no | **Delete.** |
| `strategy.trading_style` (all null) | `digest_service.py:318` (a digest "strategy" column, always empty) | DEAD in effect | Wizard-era record. | no | **Delete.** |
| `strategy.created_via` (all "ai_driven") | none | BOOKKEEPING | How the desk was made. | no | **Delete** (constant), or keep as a record. |
| `strategy.ai_prompt` (all null) | `api/routes/intelligence.py:143` (fallback only when `strategy_dna` is empty) | DEAD | Old suggest-config prompt record. | no | **Delete.** |
| `strategy.ai_rationale` (all null) | none | DEAD | Old suggest-config record. | no | **Delete.** |

### Benchmark and capital

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `benchmark_symbol` (ACH and unloved ^RUT; the rest ^GSPC) | `portfolio_state.py:220` → `market_regime.get_regime_analysis` (regime for the prompt's MARKET REGIME block, `ai_allocator.py:1439`, and regime-dependent behaviour unless `regime.enabled=false`, as on max2); `stock_scorer.py:235,527,589` (relative strength is 40% of the price_momentum factor score); `analytics.py:258` (alpha, fed to the prompt's performance block when memory is on, and to the dashboard); `evaluation_runtime.py:225` (benchmark in the evaluation ledger); `price_layer.py:512` (snapshot benchmark level); `desk_efficacy.py:111`; `digest_service.py:170`; `early_warning.py:109`; `api/routes/state.py:107`; `unified_analysis.py:1122` (trace) | LIVE | Sets the yardstick for regime, relative strength scoring and alpha. Set by the **universe preset** at birth, never by the interview. Stage: scoring, prompt and reporting. | no | **Follow the DNA via its universe.** The interview's universe already picks it. Keep it read-only, and change it only with Greg's OK, because it re-bases alpha history. |
| `fallback_benchmark` (IWM or SPY, paired with the above) | `portfolio_state.py:221`, `market_regime.py:192`, `stock_scorer.py:235`, `analytics.py:259`, `early_warning.py:110`, `api/routes/state.py:108` | LIVE, but only when the primary fetch fails | Proxy if the index fetch fails. | no | **Fixed rule.** Derive it from `benchmark_symbol` with a small map (^RUT→IWM, ^GSPC→SPY, ^MID→MDY). |
| `starting_capital` | `portfolio_state.py:309,848` (cash = starting_capital + ledger flows, which sets buying power); `analytics.py:444`; `desk_efficacy.py:108`; `digest_service.py:308`; `api/routes/state.py:257`, `system.py:480`; `generate_report.py:54` | LIVE (books) | The cash basis of the ledger. Capital moves happen through `recapitalize` DEPOSIT/WITHDRAW rows, not by editing this. The registry stores a second copy. | read-only display | **Keep as a record.** Fixed at birth. The duplicate registry copy is a drift risk. |

### Identity and bookkeeping

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `schema_version` (all 5) | `portfolio_config.py:124,392-397` (validator `Literal[5]`, migration); written by `portfolio_registry.py:835`, `portfolio_factory.py:293` | BOOKKEEPING (contract marker) | Config contract version. | no | **Keep as a record.** |
| `created_at` (only the 3 factory desks) | none read the config key. Records with their own `created_at` (journal pending, learning candidates) are different fields. | BOOKKEEPING | Birth time. Duplicates the registry's `created`. | no | **Keep as a record** (or drop in favour of the registry's `created`). |
| `birth.mandate_original`, `birth.reasoning.*` (7 keys), `birth.lineage`, `birth.interview_model` (only the 3 factory desks) | none. Written only at `portfolio_factory.py:324-329`. No API or dashboard reader found. | BOOKKEEPING | The birth certificate: the owner's raw mandate, the interview's one-line why for each parameter, the fork parent (null for non-forks), and the interview model constant (`_INTERVIEW_MODEL` = claude-opus-4-8). | no | **Keep as a record.** It could be shown in Settings beside each derived value. |

### Learning (all shadow; never mutates config)

| Setting | Readers | Status | What it does / stage | Edit | Recommendation |
|---|---|---|---|---|---|
| `learning.enabled` (all true) | `unified_analysis.py:2577` (together with memory, gates the post-execute shadow candidate); `bayesian_weights.py:202`; `strategy_health.py:381` (+10 to a displayed health score) | SHADOW on the 3 memory-on desks; DEAD on max, max2, ACH | Turns on computing a shadow factor-weight candidate after sells. | no | **Fixed rule** (on whenever memory is on). Delete the key. |
| `learning.mode` ("shadow") | `portfolio_config.py:114` (validator `Literal["shadow"]`); `bayesian_weights.py:204` (fails closed if not shadow) | BOOKKEEPING (locked) | Only one legal value exists. | no | **Fixed rule.** Delete the key. |
| `learning.cross_dna_transfer` (false) | `portfolio_config.py:115` (`Literal[False]`). Callers hard-code `allow_cross_dna=False` (`ai_allocator.py:1706`, `reflection.py:161`, `lesson_decisions.py:47`), and `learning_state.py:560` refuses it even if passed. | DEAD (locked) | Nothing reads the value. | no | **Fixed rule.** Delete the key. |
| `learning.weight_cap` (max and max2 0.55; others 0.40) | `bayesian_weights.py:116,217` | SHADOW (memory-on desks); DEAD on max and max2, whose distinct 0.55 never applies | Per-factor ceiling in the Bayesian shadow candidate. | no | **Fixed rule.** |
| `learning.weight_floor` (0.05) | `bayesian_weights.py:117,218` | SHADOW, or DEAD on memory-off desks | Per-factor floor in the shadow candidate. | no | **Fixed rule.** |
| `learning.max_weight_change_pct` (5.0) | `bayesian_weights.py:232` (clamps the shadow candidate); `factor_learning.py:290` (display suggestions via `api/routes/performance.py:45`, `intelligence.py:315`) | SHADOW plus DISPLAY-ONLY | Per-cycle move limit for a candidate. The code comment says "default None = unlimited", but every desk carries 5.0, so the clamp is on. | no | **Fixed rule.** |
| `learning.min_trades_for_adjustment` (10) | `bayesian_weights.py:216`; `factor_learning.py:289` (display) | SHADOW plus DISPLAY-ONLY | Closed-trade minimum before a candidate is made. | no | **Fixed rule.** |
| `learning.promotion.min_independent_trades` (30), `.min_validation_cycles` (3), `.min_ledger_coverage_pct` (95) | `learning_state.py:288-321` (`promotion_requirements`, `_promotion_threshold_failures`), used in `validate_promotion_evidence` (:423) and `observation_is_live` (:613) | DEAD in practice | Thresholds a ledger-bound PROMOTED observation must meet. `transition_observation` has no production caller (tests only), and no observation has ever been PROMOTED. Operator lesson approval goes through `operator_approval_is_valid`, which does not use these thresholds. | no | **Fixed rule.** Keep them as code constants and delete them from the configs. The validator floors (`ge=10`, `ge=90`) already pin them. |
| `learning.promotion.require_same_dna`, `.require_operator_approval` (true) | Read into a dict at `learning_state.py:295-296`, then **never consulted**. Same-DNA is always checked (`learning_state.py:428-430`), and the validator locks both to `Literal[True]`. | DEAD | Neither value changes anything. | no | **Delete** (they are fixed rules already enforced in code). |

### Hidden settings in this area (read with a default, absent from every desk config)

| Hidden key / branch | Where | Default | Note |
|---|---|---|---|
| `ai_effort` | `ai_allocator.py:366` | `DEFAULT_AI_EFFORT` = "high" (`schema.py:130`) | PM reasoning effort. Live on every desk. A desk can opt out with `""`. |
| `journal_ai_effort` | `journal_finalizer.py:517` | `FINALIZER_EFFORT` = "medium" (`journal_finalizer.py:57`) | Finalizer reasoning effort (live on journal-on desks). |
| `strategy.strategy_dna` | `unified_analysis.py:440` | fallback when the top-level `strategy_dna` is empty | Legacy location. Unused today. Delete the fallback. |
| PM model when `ai_model` is absent | `ai_allocator.py:356`, `api/routes/state.py:165` | `schema.CLAUDE_MODEL` = claude-opus-4-8 | agenteconomy and paperworkarbitrage run on this today. |
| Interview model | `portfolio_factory.py:61` `_INTERVIEW_MODEL` | claude-opus-4-8 | Also used by the DNA-change proposal (`api/routes/portfolios.py:506`). Not configurable. |
| **Per-desk prompt branches keyed by portfolio id** | `ai_allocator.py:1926-1932` (ACH: "must not have an empty portfolio; maintain at least one holding"); `ai_allocator.py:1616` (different weight-block wording for ACH); `ai_allocator.py:1643-1644` (factor-efficacy block omitted for `max` only) | code | These are desk settings living in code. **Recommendation:** move the ACH directive into ACH's DNA text, and turn the MAX efficacy omission into a named config switch, or drop it. |
| `full_watchlist_prompt` | `ai_allocator.py:253` | false | Adjacent (prompt sizing, top 50). Probably another group's. Listed for completeness. |

### Findings worth raising (not changed)

1. **The prompt claims learning that does not happen.** On memory-on desks other than ACH with ≥10 completed trades, the prompt prints "LEARNED FACTOR WEIGHTS … The Bayesian learner raises the weight of factors that preceded YOUR wins … these weights already drive the composite scores" (`ai_allocator.py:1624-1629`). Under shadow-only learning, `scoring.default_weights` are the birth preset weights (identical on every desk) and are never updated. ACH alone got corrected wording. This will affect agenteconomy, paperwork and durablevalue once they reach 10 closed trades.
2. **On max and max2, `weight_cap` 0.55, `journal_ai_*` and `strategy_dna_changed_at` are all dead,** because memory and journal are off. These look like deliberate per-desk tuning but do nothing.
3. **`require_same_dna` and `require_operator_approval` look configurable but are not.** The promotion thresholds guard a code path with no production caller.
4. **`strategy.name` is stale** ("Default" or "Custom") on 4 of 7 desks and still feeds the trace and DNA-profile titles.

---

## Part 2: how desk creation works today

Entry points:
- Dashboard Hire screen: `POST /api/portfolios/interview`, then `POST /api/portfolios/birth` (`api/routes/portfolios.py:105-156`). Birth runs with `run_day_zero=False`, then queues `day_zero` as a background task.
- CLI: `mcr create` (`mcr.py:800-833`). It runs day-zero inline unless `--no-day-zero`.
- Fork: `factory.fork`, which reuses the parent's values instead of interviewing.
- Legacy path: `POST /api/portfolios` → `create_portfolio(...)` directly (`api/routes/portfolios.py:78-93`). It accepts `trading_style`, `sectors`, `ai_driven` (default False). No dashboard code calls `createPortfolio` (only defined in `lib/api.ts:129`). It looks orphaned but is still reachable.

Sequence in `portfolio_factory.birth` (`portfolio_factory.py:209-391`):
1. Validate id and capital. If the operator picked a PM model, `pm_models.model_config(id)` → `{ai_model, ai_provider}`.
2. If no interview was passed, call `interview_mandate` (one Opus call, `_INTERVIEW_MODEL`). In the Hire screen, the operator can edit refined_dna, name, universe and every param before birth (`FleetWindow.tsx:203-234`, `HirePortfolio.tsx:115-125`).
3. `create_portfolio(... universe, ai_config={strategy_name, curated_tickers[, screener]}, ai_driven=True, strategy_dna=refined_dna)`:
   - Clone the template `data/config.json`, read from `Path(__file__).parent.parent/"data"/"config.json"` (`portfolio_registry.py:631`). This is the **code directory's** data folder, not `MCR_DATA_DIR`. Unsure whether the server's copy matches the repo copy. The code comment at :643-645 says the server template is a separate file.
   - Drop `fundamentals_catchup` and everything in `config_keys.IGNORED_KEYS`.
   - Layer 1: universe preset. Layer 2 (trading style) and Layer 3 (sectors) are skipped, because the factory passes neither. Layer 4: `ai_config` (strategy_name, curated_tickers, screener only). Then the ai_driven hardening and the V5 risk contract. Validate, write, write `curated_universe.json`, register.
4. `_write_empty_books` (header-only positions.csv and transactions.csv).
5. Overlay the birth certificate and interview params, then save (validated).
6. Journal entry #1 "MANDATE RECEIVED". Forks also get the parent's journal tail.
7. Day zero.

Any failure in steps 3-6 removes the directory and the registry entry.

### The interview prompt: what it asks the model to decide (verbatim from `portfolio_factory.py:110-145`)

> 1. Restate the mandate crisply as refined_dna … 2. Derive the operating parameters a real desk would set for this mandate, each WITH a one-sentence reason grounded in the mandate's own words.

Fields it returns:
```
"refined_dna", "name" (2-4 words), "id_suggestion",
"universe": "microcap|smallcap|midcap|largecap|allcap", "universe_why",
"params": { "stop_loss_pct", "risk_per_trade_pct" ("target allocation percentage; not loss-at-stop"),
            "max_loss_at_stop_pct" ("maximum portfolio loss if the stop fills"),
            "max_position_pct", "max_positions" }   — each {value, why}
"screener": { "sectors", "industries", "market_cap_min", "market_cap_max", "why" },
"curated_tickers": [ {ticker, sector, rationale} ]  (5-15 creation seeds),
"watchlist_note": "one sentence on what the discovery scan should favor"
```
It does **not** ask about: take-profit, scoring weights, scan types, watchlist size, trailing or volatility stops, benchmark, model, memory or journal, or regime.

### (a) From the AI interview of the DNA
| Interview field | Becomes |
|---|---|
| `refined_dna` | `strategy_dna` (`portfolio_registry.py:812`) |
| `name` (or the operator's name) | registry `name` and `strategy.name` |
| `universe` (invalid → "allcap") | which **universe preset** is applied, and registry `universe` |
| `params.stop_loss_pct` | `default_stop_loss_pct` (`portfolio_factory.py:297`) |
| `params.risk_per_trade_pct` | `risk_per_trade_pct` (:299) |
| `params.max_loss_at_stop_pct` | `max_loss_at_stop_pct`, source "explicit". If missing, the value is risk × stop / 100 with source "derived_legacy_allocation_x_stop" (:302-310). The validator caps it at 5, so a larger value fails the birth. |
| `params.max_position_pct` | `max_position_pct` (:311) |
| `params.max_positions` | `max_positions` (:313) |
| `screener.*` | `universe.sources.screener` (`enabled: true`, `region: "us"`; caps default to 50M and 20B if missing). **Only if sectors or industries are non-empty** (`portfolio_factory.py:269`). It does **not** touch `universe.filters` or `discovery.filters`, which stay at the preset's cap bounds. Example: agenteconomy's screener min is $300M, but its filters say $50M. |
| `curated_tickers` | `curated_universe.json`, tier_1_core grouped by sector (`portfolio_registry.py:567-589`). These are seeds only. |
| each `why`, `universe_why`, `screener.why` | `birth.reasoning.*` |
| raw mandate | `birth.mandate_original` |
| `id_suggestion` | the UI's default desk id only |
| `watchlist_note` | **nothing** (requested and discarded; DEAD) |

### (b) From the chosen universe preset (`UNIVERSE_PRESETS`, `portfolio_registry.py:57-214`)
- `benchmark_symbol`, `fallback_benchmark`.
- `scoring.default_weights`. **The six presets all carry identical weights** (momentum .25, earnings .15, quality .15, volume .10, volatility .15, value_timing .20), which also match the template. Every new desk starts with the same weights. A fork instead copies the parent's `scoring.default_weights` (`portfolio_factory.py:333-336`).
- `discovery.filters` and `universe.filters` (min/max market cap, min avg volume, min/max price).
- `universe.sources.etf_holdings.etfs`.
- `universe.sources.exchange_listings.enabled` (overridden to false by the ai_driven block).
- `universe.tiers.extended.max_tickers` (overridden to 3000).
- `discovery.watchlist.total_watchlist_slots` (300; overridden to 500).
- `default_stop_loss_pct`, `risk_per_trade_pct`, `max_position_pct`, used only as **fallbacks** when the interview omits a value.

### (c) Hard-coded in `create_portfolio`, the factory and the schema
- `create_portfolio` ai_driven block (`portfolio_registry.py:809-830`): `ai_driven: true`; `universe.tiers.extended.max_tickers = 3000`; `scan_frequency = "rotating_3day"` (the factory then sets "daily", `portfolio_factory.py:322`); `exchange_listings.enabled = false`; `discovery.watchlist.total_watchlist_slots = 500`; `enforce_max_positions = true`; `max_positions = 12` if None or 999.
- V5 contract (`portfolio_registry.py:832-865`): `schema_version 5`, `risk_per_trade_basis`, derived `max_loss_at_stop_pct`, `max_invested_pct 100`, `min_cash_pct 0`, `constraint_enforcement.*` (position, count, loss, invested and cash hard; sector and top3 setdefault "disabled"; `evidence_mode "observe"`), `execution.protective_sells_on_crash_days` and `protective_sells_skip_drift_guard` false.
- `strategy` block (`portfolio_registry.py:797-806`): name, `sectors []`, `trading_style null`, `created_via "ai_driven"`, `ai_prompt null`, `ai_rationale null`.
- Factory (`portfolio_factory.py:293-329`): `schema_version`, `created_at`, model keys (if chosen), `risk_per_trade_basis`, `enforce_max_positions true`, `constraint_enforcement.max_positions "hard"`, `scan_frequency "daily"`, `birth.{mandate_original, reasoning, lineage, interview_model}`.
- Schema defaults filled in on save (`portfolio_config.py` Pydantic fields): `memory_enabled true`, `journal_enabled true`, `learning.{enabled, max_weight_change_pct 5, min_trades_for_adjustment 10, weight_cap 0.40, weight_floor 0.05, mode "shadow", cross_dna_transfer false, promotion{30, 3, 95, true, true}}`, `enhanced_trading.layer3.{sector_limit_pct 40, top3_limit_pct 45}`.

### (d) Everything else
- **Template `data/config.json` (cloned, minus ignored keys)** supplies:
  - `default_take_profit_pct` 20.0. Neither the interview nor the presets set it. durablevalue's 35 was edited later.
  - `discovery.scan_types` {momentum_breakouts T, oversold_bounces T, sector_leaders T, volume_anomalies F}. No preset sets scan types; only `TRADING_STYLES` would, and the factory never passes a style.
  - `discovery.watchlist.{max_tickers 150, stale_days_threshold 30, max_sector_pct 25}`.
  - `scoring.{regime_weights, min_score_threshold, momentum.*, rsi.period, rsi.hard_filter_above}`.
  - `enhanced_trading.layer1`: trailing stops trigger 10, distance 6; volatility stops; `regime_stops` BULL 8 / SIDEWAYS 7 / BEAR 6; re-eval score drops 20 and 30. Also `layer3` limits.
  - `risk_management.capital_preservation` (disabled).
  - `volatility_lookback_days` 20.
  - `universe.tiers.core` and `universe.sources.curated`.
  - The template's own learning sub-blocks are stripped as ignored.
- **Operator input at hire time:** starting capital, desk id, PM model (`ai_model` + `ai_provider` via `pm_models`; if none is chosen, the key is absent and the desk runs `CLAUDE_MODEL`), incubate flag, and edits to the interview fields.
- **Fork:** no interview. Params come verbatim from the parent's config, along with the parent's `scoring.default_weights` and journal tail. The mandate is the parent's DNA plus an "AMENDMENT" line.

### Direct answers
- **Scoring weights:** the universe preset (`portfolio_registry.py:659`). All presets are identical, so effectively a fixed default. Forks inherit the parent's.
- **Discovery scan types:** the template `data/config.json` (`discovery.scan_types`).
- **Watchlist size:** hard-coded `total_watchlist_slots = 500` in the ai_driven block (`portfolio_registry.py:819`). It overrides the preset's 300 and the template's `max_tickers` 150. The extended scan tier is a hard-coded 3000 tickers, scanned daily.
- **enhanced_trading layers:** the template (layer1 stops and re-eval; layer3 limits). The presets never touch them.
- **Stop-loss:** the interview `stop_loss_pct`, with the universe preset as fallback. **Take-profit:** the template's 20.0 (never derived). **Trailing and volatility stops:** the template's layer1.

### `dna_derivation`
- It records the hash of the DNA the settings were derived from, plus the interview-proposed values for 5 paths: `universe.filters.min_market_cap_m` / `max_market_cap_m`, `max_positions`, `max_position_pct`, `default_stop_loss_pct`. It also holds `derived_at`.
- **Who writes it:** only the dashboard Settings save (`PortfolioSettings.tsx:115`, `SettingsPane.tsx:81`), and only when the owner edits the DNA and the saved DNA matches the one a `POST /dna/proposal` was fetched for. The proposal (`dna_change.build_proposal`) reruns `interview_mandate`. Note: the proposal maps the interview's screener caps onto `universe.filters`, but birth puts them only into the screener. These are two different mappings of the same interview field.
- **Who reads it:** only `dna_change.alignment` (`GET /dna/alignment`), shown as warnings in Settings and PmTab. No trading code reads it, and `derived_at` has no reader.
- **Birth does not write it.** None of the three factory-born desks has one, so their alignment check reports `derived: false`. Only max2 has one, written 2026-11-05 20:19 UTC (= 15:19 ET, matching its `strategy_dna_changed_at`). Its hash matches the current DNA.

### Day zero (`portfolio_factory.py:414-462`)
1. `watchlist_manager.update_watchlist(run_discovery=True, portfolio_id, full_universe=True)` runs a full-universe discovery scan, never a rotation slice. It then counts how many curated seed tickers survived onto the ACTIVE watchlist (`creation_seeds`, `creation_seeds_survived`, `surviving_seed_tickers`).
2. `analysis_service.analyze(portfolio_id, refresh_watchlist=False)` is a normal full Analyze through the guarded path: a real PM model call, a decision trace and a pending proposal slot. Nothing executes, because execution still needs approval. Incubating desks cannot execute at all.

Failures in either step are reported in the result and never undo the birth. Through the API, day zero runs as a background task after the response.
