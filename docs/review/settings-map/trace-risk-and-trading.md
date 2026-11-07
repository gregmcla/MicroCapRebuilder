# Group C: what each setting does (main at 1472cad5a, read-only trace)

Scope: enhanced_trading layer1/layer3/reentry_guard, risk_management.capital_preservation, constraint_enforcement, execution.allow_closed_market, and the top-level sizing/risk keys. 47 settings.

## How the AI path uses these settings (verified)

- The 2026-07-22 audit's "ai_driven early return" no longer applies. `run_unified_analysis` refuses any desk that is not AI-driven (scripts/unified_analysis.py:1088), and the mechanical layers 2-4 are gone. Everything in this group is reached on the AI path or not at all.
- Analyze order: `RiskLayer.process` (scripts/unified_analysis.py:969) produces stop/deterioration FLAGS plus operative stops. Then the PM prompt is built (scripts/ai_allocator.py:1076+). Then `_validate_allocation` runs (ai_allocator.py:2155), followed by the canonical engine `apply_constraints(constraint_policy_from_config(...))` (ai_allocator.py:629-637). The same engine runs again in Trade Review preview (analysis_service.py:1100) and under the execute lock (unified_analysis.py:2157-2167).
- Stops are never sold automatically. RiskLayer breaches become PM flags ("THIS LIST IS THE ONLY AUTHORITY ON STOP BREACHES", ai_allocator.py:1272-1290). The update job only writes `effective_stop` for display (update_positions.py:24-51, 106). Layer-1 sells are auto-approved only on mechanical fallback, when the AI client or the prompt fails (ai_allocator.py:180-215, 275-320). The operator still executes them.
- Operative stop = max(fixed, trailing, volatility, regime) (risk_layer.py:168). Here "fixed" is the PM's per-trade stop from positions.csv; a hardcoded entry×0.92 is used when that is missing (risk_layer.py:135). It is not `default_stop_loss_pct`.
- Regime is on for every desk except max2 (`regime.enabled: false`). The check is market_regime.py:213-220.

## Main table

Status key:
- LIVE: changes trading behaviour today. A "switch" is LIVE because flipping it changes behaviour.
- DORMANT: read, but has no effect because its parent switch is off on every desk.
- DEAD: has no effect even if changed.
- DISPLAY: shown, or used only by manual tools or advisory views.
- BOOKKEEPING: a label the validator checks, or an input to another value.

Editable means editable in the dashboard Settings.

| setting | readers (file:line) | status on AI desks | stage | what it does | editable | recommend | why |
|---|---|---|---|---|---|---|---|
| constraint_enforcement.evidence_mode | portfolio_config.py:61 (Literal "observe"); policy hardcodes OBSERVE at portfolio_config.py:481 | BOOKKEEPING | none | A validated label that can only be "observe". The engine uses OBSERVE whatever it says. OBSERVE means an unknown sector neither blocks a buy nor counts toward a sector. | no | delete | The only allowed value, and the code ignores it anyway. |
| constraint_enforcement.max_invested_pct | portfolio_config.py:280-291 (must be "hard"); gates the prompt line at ai_allocator.py:1492 | BOOKKEEPING | prompt-line gate (always on) | Must be "hard" or the config is rejected, so the prompt line always shows. | no | delete (one fixed rule) | It cannot take any other value. |
| constraint_enforcement.max_loss_at_stop_pct | portfolio_config.py:280-291; ai_allocator.py:1486 | BOOKKEEPING | prompt-line gate (always on) | Same as above. | no | delete | It cannot take any other value. |
| constraint_enforcement.max_position_pct | portfolio_config.py:249-259 (must be "hard" when the value is finite, "disabled" when null); projection at :490; prompt at ai_allocator.py:1466,1474 | BOOKKEEPING (fully determined by max_position_pct) | gate | Mirrors whether `max_position_pct` is null. | no | delete (derive from value) | Redundant with the value. |
| constraint_enforcement.max_positions | portfolio_config.py:261-279; projection at :482-486; prompt at ai_allocator.py:1480 | BOOKKEEPING (fully determined by max_positions) | gate | "hard" exactly when max_positions is finite; the validator rejects any other combination. | indirectly (written by the Max positions field, settingsGroups.ts:66-69) | delete (derive) | Third copy of one fact. |
| constraint_enforcement.min_cash_pct | portfolio_config.py:280-291 | BOOKKEEPING | none | Must be "hard". unloved lacks the key and gets "hard" by pydantic default. | no | delete | It cannot take any other value. |
| constraint_enforcement.sector_limit_pct | portfolio_config.py:295-305, 497-501; ai_allocator.py:1501 | LIVE switch (all "disabled") | validator + prompt | "hard" makes the engine cut back or refuse a buy that would put more than the layer3 % into one sector, and adds a PM prompt line. "disabled" means no sector rule. | yes (riskControls.ts:7-14) | follow DNA (or merge with the value: null = off) | A real per-desk choice; two keys for one control. |
| constraint_enforcement.top3_limit_pct | portfolio_config.py:295-305, 502-506; ai_allocator.py:1507 | LIVE switch (all "disabled") | validator + prompt | Same as the sector switch, for the three largest names combined. | yes (riskControls.ts:26-33) | follow DNA (or merge with the value) | Same as the sector switch. |
| default_stop_loss_pct | api/routes/controls.py:248, 285 (manual Quote/Buy); mcr.py:298 (CLI buy); api/routes/intelligence.py:208 (advisory brief context); dna_genome.py:106, 216, 229 (DNA view); dna_change.py:34 (DNA alignment); api/routes/portfolios.py:466-476 and portfolio_config.py:310-318 (input to the derived loss rail) | DISPLAY. On asymmetric and unloved it is also BOOKKEEPING, because editing it recomputes `max_loss_at_stop_pct`. | manual buy / display | Default stop for manual buys only. The PM is never told it (no read in ai_allocator). A PM buy with no stop is dropped (ai_allocator.py:2333), not defaulted. RiskLayer's fallback is a hardcoded 8% (risk_layer.py:135). | yes | follow DNA, but make it real (tell the PM and use it as the RiskLayer fallback), or delete | The Settings label says "Manual Buy and PM allocation use this". The PM part is false (settingsGroups.ts:91). |
| default_take_profit_pct | controls.py:249, 286; mcr.py:299; intelligence.py:209; dna_genome.py:107 | DISPLAY | manual buy / display | Default target for manual buys. PM buys carry their own target. A target never triggers anything: "No hard take profit ceiling" (risk_layer.py:518-520). It is only shown in the prompt as "target $X, +y% away". | yes | delete | Nothing acts on targets; the PM sets its own. |
| enforce_max_positions | portfolio_config.py:151, 263-273 (consistency check); fleet_status.py:206-207 (over-cap alert) | BOOKKEEPING plus display alert | validator label | Must be true exactly when max_positions is finite. The engine reads the constraint_enforcement copy instead. | indirectly (settingsGroups.ts:66-69) | delete | Redundant. |
| enhanced_trading.layer1.enable_reeval | risk_layer.py:75, 446-451 | LIVE (all true) | exits/stops (flags) | If false, RiskLayer returns no flags and no operative stops. The PM would then be told "ZERO stop breaches" (ai_allocator.py:1283-1288), a false statement. `persist_operative_stops` bypasses this switch (update_positions.py:37). | no | one fixed rule (always on), delete key | Turning it off silently lies to the PM. |
| enhanced_trading.layer1.enable_trailing_stops | risk_layer.py:138 | LIVE (all true) | exits/stops | Adds the trailing-stop candidate to the operative stop. | no | one fixed rule (on); DNA sets the numbers | It is the numbers that matter. |
| enhanced_trading.layer1.enable_volatility_stops | risk_layer.py:155 | LIVE (all true) | exits/stops | Adds the ATR-banded stop, anchored at entry. Because the operative stop is the max, this caps every position's stop at ≤10% below entry. | no | follow DNA (or redesign) | It overrides every DNA stop wider than 10% (see disagreements). |
| enhanced_trading.layer1.min_score_drop_for_alert | risk_layer.py:76, 545-547 | LIVE, but not what its name says | flags to PM | The three thresholds (alert, sell, hidden partial=15) are sorted by size (risk_layer.py:545). On the 6 desks with alert=20 and sell=30, "alert"=20 becomes the 50%-trim flag and the hidden 15 becomes the alert. On max2 (10/20) the names line up. The alert band only prints to the console; the PM never sees it. | no | one fixed rule or delete | The name is misleading, and it is only a flag. |
| enhanced_trading.layer1.min_score_drop_for_sell | risk_layer.py:77, 545-570 | LIVE | flags to PM | A composite-score drop of at least this much since entry flags "QUALITY DEGRADATION (full exit)" to the PM. | no | one fixed rule | The PM decides anyway; per-desk tuning adds nothing. |
| enhanced_trading.layer1.regime_stops.BEAR | risk_layer.py:255-262 (gated by regime_enabled at :160-163) | LIVE on the 5 active regime-on desks; DEAD on max2 (regime off) | exits/stops | Stop at entry×(1−X%) when the regime is BEAR. | no | follow DNA, or delete with regime | Entry-anchored; overrides wide DNA stops. |
| enhanced_trading.layer1.regime_stops.BULL | same | same | exits/stops | BULL: 8% (max2's 5 is dead). It ties with the hardcoded 8% normal-ATR volatility stop, so in BULL it binds only for high-ATR names. | no | follow DNA / delete | Same. |
| enhanced_trading.layer1.regime_stops.SIDEWAYS | same | same | exits/stops | SIDEWAYS: 7%, tighter than the normal-ATR 8%, so it governs most names when the regime is SIDEWAYS. | no | follow DNA / delete | Same. |
| enhanced_trading.layer1.trailing_stop_distance_pct | risk_layer.py:214, 226-230 | LIVE | exits/stops | Trail distance below the high since entry. A hardcoded floor of entry×1.05 (risk_layer.py:228) overrides it until the high reaches about entry×1.117 (6%) or about ×1.094 (max2's 4%). Right after the trigger, the max2 stop sits about 1% under the high. | no | follow DNA | Real strategy shape, but the hardcoded floor needs fixing first. |
| enhanced_trading.layer1.trailing_stop_trigger_pct | risk_layer.py:213, 224-230 | LIVE | exits/stops | Gain from entry to the high that switches the trailing stop on. | no | follow DNA | Strategy shape. |
| enhanced_trading.layer1.volatility_stop_atr_threshold_high | risk_layer.py:238 | LIVE | exits/stops | Above this ATR% the stop is the high-ATR %. | no | one fixed rule (identical on all desks) or delete | No desk differs. |
| enhanced_trading.layer1.volatility_stop_atr_threshold_low | risk_layer.py:239 | LIVE | exits/stops | Below this ATR% the stop is the low-ATR %. | no | one fixed rule / delete | No desk differs. |
| enhanced_trading.layer1.volatility_stop_high_atr | risk_layer.py:240 | LIVE | exits/stops | Stop % for high-ATR names (10%). This is the widest stop any position can run. | no | one fixed rule / delete | No desk differs. |
| enhanced_trading.layer1.volatility_stop_low_atr | risk_layer.py:241 | LIVE | exits/stops | Stop % for low-ATR names (6%). The middle band is a hardcoded 8% (risk_layer.py:251). | no | one fixed rule / delete | No desk differs. |
| enhanced_trading.layer3.sector_limit_pct | portfolio_config.py:497-501; ai_allocator.py:1499 | DORMANT (switch off on all desks) | validator + prompt when on | Sector cap value, used only while the switch is "hard". max and max2 have 100; the rest have 40. | yes (riskControls.ts:17) | follow DNA | Value for a DNA-level choice. |
| enhanced_trading.layer3.top3_limit_pct | portfolio_config.py:502-506; ai_allocator.py:1506; dna_genome.py:137 (DNA view) | DORMANT for trading; DISPLAY in the DNA genome | validator + prompt when on | Cap on the three largest names combined. | yes (riskControls.ts:36) | follow DNA | Same. |
| enhanced_trading.reentry_guard.enabled | unified_analysis.py:442-443, 566-576 | LIVE, prompt only | PM prompt | Attaches "sold N days ago" context to candidates and builds a RECENTLY SOLD block (ai_allocator.py:1410-1427). No mechanical block exists, although the comment at ai_allocator.py:1110 says "the mechanical guard still applies". The 4 desks without the block default to on. The Memory switch (memory_enabled=false) also hides it. | no | one fixed rule (on), delete key | Prompt context only. |
| enhanced_trading.reentry_guard.lookback_days | unified_analysis.py:444; reentry_guard.py:34 | LIVE, prompt only | PM prompt | How far back a sale counts. max/max2 use 7, asymmetric 14. The 4 desks without it use the default 30, a longer window than the desks that set it. | no | one fixed rule | It is only a prompt hint. |
| enhanced_trading.reentry_guard.meaningful_change_threshold_pts | unified_analysis.py:445; reentry_guard.py:81-83 | LIVE, prompt only | PM prompt | Factor move that turns the "Reentry Warning" into "Significant shifts". The default is 10. Display flags and the footer text are hardcoded at 10 (reentry_guard.py:109). | no | one fixed rule | Prompt hint; the display ignores it. |
| execution.allow_closed_market | unified_analysis.py:1566-1581 | effectively DEAD | execution gate | Lets off-session fills through. Both dashboards already send allow_closed=true: the legacy UI always (dashboard/src/lib/api.ts:195), Trade Review whenever the session is not regular hours (control-room/review/useTradeReview.ts:201, 240). So only a CLI `mcr execute` without `--allow-closed` ever reads it. | no | delete | The operator's click already decides. |
| max_invested_pct | portfolio_config.py:496 → portfolio_constraints.py:662-665; prompt at ai_allocator.py:1490 | LIVE | validator + PM prompt | Hard ceiling on invested % after a buy. Never forces sales. | yes | follow DNA | Real per-desk choice. |
| max_loss_at_stop_pct | portfolio_config.py:495 → portfolio_constraints.py:503, 655-660; prompt at ai_allocator.py:1484-1488 | LIVE | validator + PM prompt | Caps shares × (price − stop) / equity per name. For a new buy the engine uses the PM's entry stop; for an add it uses max(PM stop, existing operative stop) (portfolio_constraints.py:496-501). | yes (settingsGroups.ts:72-79; also writes source=explicit) | follow DNA | The real per-desk risk budget. |
| max_loss_at_stop_source | portfolio_config.py:141-144, 310-318; api/routes/portfolios.py:466-476 | BOOKKEEPING | validator | "derived_legacy_allocation_x_stop" forces max_loss = risk_per_trade × default_stop (asymmetric 20×7=1.4, unloved 20×12=2.4), and re-derives it when either input is edited. | indirectly | delete (make every desk explicit) | A hidden coupling between a display key and a hard rail. |
| max_position_pct | ai_allocator.py:613 → 2199-2203, 2382-2400 (validator caps the resulting position); portfolio_config.py:490 → portfolio_constraints.py:648-653; prompt at ai_allocator.py:1462-1477 (two places); intelligence.py:212; dna_genome.py:123 | LIVE | validator ×2 + PM prompt | Caps the resulting position at X% of equity, enforced twice. | yes | follow DNA | Core concentration rail. |
| max_positions | portfolio_config.py:482-486 → portfolio_constraints.py:643-646; prompt at ai_allocator.py:1460, 1479-1481; scan_health.py:76-78 (min healthy board = clamp(2×N, 10, 30)); fleet_status.py:206 (over-cap alert); intelligence.py:211; dna_genome.py:134 | LIVE (max = null, so no cap there) | validator + PM prompt + scan health | Caps the number of names; only new names count. It also sets how big a scan board counts as healthy. | yes | follow DNA | Core rail. |
| min_cash_pct | ai_allocator.py:614 → 2227-2228 (buy budget reserve); portfolio_config.py:507 → portfolio_constraints.py:667-670 | LIVE (non-zero only on max2 = 2%) | validator | Keeps X% cash after buys. The PM is not told (no prompt line; the prompt says "You may hold any amount of cash"). | no | delete (max_invested_pct already expresses it) or tell the PM | A duplicate rail that the PM is not shown. |
| require_count_reduction_for_new_names_when_over_max_positions | portfolio_config.py:487-489 → portfolio_constraints.py:451-458 | LIVE on max2 only | validator | When the book is already over max_positions, a new-name buy is refused unless the batch lowers the count (a one-for-one swap is refused). The PM is not told. | no | one fixed rule or delete | An undisclosed refusal that only applies when over cap. |
| risk_management.capital_preservation.actions.halt_new_buys | capital_preservation.py:163-167; ai_allocator.py:247, 2235-2238, 1139-1147 | DORMANT (enabled=false everywhere) | validator + prompt when active | When preservation is active, drops all buys and tells the PM. | no | delete the block, or one fixed rule | Off on every desk. |
| risk_management.capital_preservation.actions.reduce_position_size_multiplier | capital_preservation.py:178-183; ai_allocator.py:248, 2321-2325 | DORMANT | validator | Multiplies PM share counts while active. | no | delete | Off on every desk. |
| risk_management.capital_preservation.actions.tighten_stops_pct | capital_preservation.py:170-176, 221-244 | DEAD (even if enabled) | none | Read into `stop_loss_tightening_pct`, which is used only by `get_adjusted_stop_loss`, and nothing calls that. RiskLayer instead hardcodes trigger×0.8 and distance×0.7 when preservation is active (risk_layer.py:220-222). | no | delete | Never acts. |
| risk_management.capital_preservation.enabled | capital_preservation.py:120 | LIVE switch (all false) | gate | Master switch. If the whole block is missing, DEFAULT_CONFIG has enabled=True (capital_preservation.py:87-99, 116). | no | delete with the block, or one fixed rule | The default-on fallback is a trap. |
| risk_management.capital_preservation.triggers.drawdown_threshold_pct | capital_preservation.py:130-138; dna_genome.py:232-234 (DNA view) | DORMANT; DISPLAY in the DNA genome | trigger | Drawdown % that would activate preservation. | no | delete | Off everywhere. |
| risk_management.capital_preservation.triggers.risk_score_threshold | capital_preservation.py:141-148 | DORMANT | trigger | Risk-scoreboard score that would activate preservation. | no | delete | Off everywhere. |
| risk_per_trade_basis | portfolio_config.py:137 (Literal) | BOOKKEEPING | none | Label: "target_allocation_pct" is the only allowed value. | no | delete | Only one value is possible. |
| risk_per_trade_pct | controls.py:247, 254 (manual-buy suggested shares = cash×X%/price); intelligence.py:210; dna_genome.py:122; portfolios.py:466-476 + portfolio_config.py:310-318 (derived loss-rail input on asymmetric/unloved) | DISPLAY; BOOKKEEPING on 2 desks | manual buy / display | "Target allocation per trade". The PM is never told it and no validator reads it. On asymmetric and unloved, editing it silently changes the hard max_loss_at_stop_pct. | yes | delete (or tell the PM as a DNA sizing target) | Editable, looks like a sizing control, and does nothing to PM sizing. |
| volatility_lookback_days | none (appears only as a literal in a fallback dict, stock_scorer.py:90; StockScorer uses its constructor default of 20) | DEAD | none | Nothing reads it. It is also missing from config_keys.IGNORED_KEYS, so `mcr config prune` will not remove it. | no | delete (add to IGNORED_KEYS) | Never read. |

**Counts (47):**

| status | count | settings |
|---|---|---|
| LIVE | 26 | 2 enforcement switches (sector, top-3); layer1: 3 enables, 2 score thresholds, 3 regime stops (dead on max2), 2 trailing, 4 volatility; reentry ×3; max_invested_pct, max_loss_at_stop_pct, max_position_pct, max_positions, min_cash_pct; require_count_reduction; capital_preservation.enabled |
| DORMANT | 6 | layer3 ×2; capital_preservation halt / multiplier / drawdown / risk_score |
| DEAD | 3 | tighten_stops_pct, volatility_lookback_days, allow_closed_market (effectively) |
| DISPLAY | 3 | default_stop_loss_pct, default_take_profit_pct, risk_per_trade_pct |
| BOOKKEEPING | 9 | 6 constraint_enforcement labels, enforce_max_positions, max_loss_at_stop_source, risk_per_trade_basis |

**Editable in Settings today (11 of the 47):**
- risk_per_trade_pct
- max_position_pct
- max_invested_pct
- max_positions (also writes enforce_max_positions and constraint_enforcement.max_positions)
- max_loss_at_stop_pct (also writes max_loss_at_stop_source)
- default_stop_loss_pct
- default_take_profit_pct
- both sector switches/values
- both top-3 switches/values

min_cash_pct is not editable.

## Hidden settings (read with a default, absent from every config)

| key | default | reader | effect |
|---|---|---|---|
| enhanced_trading.layer1.min_score_drop_for_partial | 15 | risk_layer.py:78 | Joins the sorted thresholds. On 6 desks it becomes the alert band, and the "alert" key becomes the 50%-trim flag. |
| enhanced_trading.layer1.enable_stagnation_exit | true | risk_layer.py:615 | Flags held >N days with flat P&L. |
| enhanced_trading.layer1.stagnation_days | 45 | risk_layer.py:285 | Days held before the stagnation flag. |
| enhanced_trading.layer1.stagnation_pnl_window_pct | 5.0 | risk_layer.py:286 | ±% P&L band that counts as "flat". |
| enhanced_trading.layer1.enable_liquidity_exit | true | risk_layer.py:622 | Flags a volume collapse. |
| enhanced_trading.layer1.liquidity_drop_threshold | 0.30 | risk_layer.py:336 | 5-day / 3-month volume ratio below which a position is flagged. |
| enhanced_trading.layer1.enable_momentum_fade_exit | true | risk_layer.py:634 | Flags 3 closes below the 5-day SMA. |
| enhanced_trading.min_stop_loss_pct | None | risk_layer.py:178-184 | Optional floor on how tight the operative stop may get. |
| enhanced_trading.reentry_guard.{enabled, lookback_days, meaningful_change_threshold_pts} | true / 30 / 10 | unified_analysis.py:443-445 | Used by agenteconomy, paperworkarbitrage, durablevalue and unloved, which have no block. |
| enhanced_trading.layer1.regime_stops (whole dict / missing regime) | {BULL 8, SIDEWAYS 7, BEAR 6} / 8.0 | risk_layer.py:255-261 | Fallbacks. |
| risk_management.capital_preservation (whole block) | enabled TRUE, 10% drawdown, score 40, halt, 5%, 0.5 | capital_preservation.py:87-99, 116 | A desk missing the block would have preservation on. Today new desks clone data/config.json, which has enabled=false. |
| execution.allow_closed_market | false | unified_analysis.py:1568 | CLI only, in practice. |
| execution.decision_drift_pct | 0.02 | unified_analysis.py:1808 | Execute-time price-drift guard. |
| execution.guard_decision_drift | true | unified_analysis.py:1815 | Turns the drift guard on. |
| execution.slippage_bps | 0 | unified_analysis.py:1822 | Fill slippage. |
| execution.open_gap_guard.window_minutes / gap_pct | 15 / 3.0 | unified_analysis.py:1333-1334, 1876 | Opening-gap guard. |
| execution.protective_sells_on_crash_days / protective_sells_skip_drift_guard | false | portfolio_state.py:538-540; unified_analysis.py:1267-1269 | Editable in Risk controls. |

**Hardcoded constants that act like settings:**
- Fixed-stop fallback entry×0.92 (risk_layer.py:135).
- Normal-ATR volatility stop 8% (risk_layer.py:251).
- Trailing floor entry×1.05 (risk_layer.py:228).
- Preservation trailing tighten ×0.8 / ×0.7 (risk_layer.py:221-222).
- Reentry display threshold 10 (reentry_guard.py:109).

## Where the prompt and the mechanics disagree

1. **DNA stop width vs the operative stop.** The PM is told its stop is "a STARTING point… the system will not run it looser than you asked" (ai_allocator.py:1957), and is never told any number. Because the volatility stop always exists and is anchored at entry, every operative stop is at most 10% below entry. With regime on, it is at most 8% (BULL), 7% or 6%. The 25% stops on agenteconomy and paperworkarbitrage, max2's 18%, durablevalue's 15% and unloved's 12% can never be the stop that fires: the risk layer flags a "STOP LOSS (volatility/regime)" breach long before.
2. **"currently the regime stop governs every position"** (ai_allocator.py:1452) is a fixed string printed whenever regime is on. It is false for max, whose 5% PM stop is tighter than the 8% regime stop, and wherever a trailing or volatility stop wins. On ties the label even reads [volatility] (risk_layer.py:268-272).
3. **max_loss_at_stop_pct.** The prompt says "loss at the operative stop". For a new buy the engine measures loss at the PM's entry stop, which on wide-stop desks is far wider than the ≤10% operative stop that will apply from the next cycle. That shrinks those desks' positions below what the rail intends. Example: agenteconomy at a 25% stop with a 3% rail gives a 12% maximum position, against a 20% cap. Unsure whether that is intended.
4. **min_cash_pct** (max2 = 2%) is enforced twice: validator reserve and engine. The PM is never told; the prompt says it "may hold any amount of cash".
5. **require_count_reduction_…** (max2) is enforced by the engine and never told to the PM.
6. **default_stop_loss_pct.** The Settings text says "Manual Buy and PM allocation use this" (settingsGroups.ts:91). PM allocation does not: the PM sets its own stop, a missing stop drops the buy, and the RiskLayer fallback is a hardcoded 8%.
7. **risk_per_trade_pct** is labelled "Target allocation per trade". The PM is not given it and nothing enforces it. On two desks, editing it silently moves the hard loss rail.
8. **min_score_drop_for_alert.** The key name says "alert", but on 6 desks it is the threshold for a 50%-trim flag, because thresholds are sorted by magnitude with a hidden partial=15.
9. **Reentry guard.** A code comment says a mechanical guard still applies when Memory hides the block (ai_allocator.py:1110); no mechanical reentry check exists.
10. **Trailing distance.** The configured distance (6%, or 4% on max2) does not hold near the trigger: the hardcoded entry+5% floor sets the stop within about 1-4.5% of the high.
11. **enable_reeval=false** would make the prompt claim "ZERO stop breaches" while no stops were evaluated. It is on everywhere today, so this is latent.

Unsure:
- Which regime is current, so which regime_stops value is binding right now.
- How often PM entry stops are wider than 10% in practice. That needs a positions.csv read on the server.
