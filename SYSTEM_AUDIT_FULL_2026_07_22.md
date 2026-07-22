# Full system audit — MicroCapRebuilder — 2026-07-22

Sixteen parallel read-only audits. First wave (6) walked the decision chain seam by seam for one defect class. Second wave (8) plus two owner-run passes covered every other dimension: security, concurrency, error-handling, financial-math correctness, test quality, frontend, ops/observability, code-health/doc-accuracy, and strategy efficacy.

`[V]` = verified personally. `[A]` = agent-reported with command+output evidence.

Nothing was fixed. No code changed. No git state or `data/portfolios/**` touched by any agent.

---

## The one-paragraph truth

The books are **arithmetically sound** — cash reconciles to the penny on all 8 desks, cost basis is a correct weighted average, `verify_ledger` passes, positions are pure derived state of the ledger. Everything *above* the ledger is where it breaks. Three findings are live-money and fire **on their own schedule**; most of the rest fire only on **manual** analyze/execute runs (since 07-09 there is no automated trading path — analyze is manual + Telegram-approve). And the strategy that all of this serves **beats its benchmark on only 2 of 8 desks.**

---

## Corrections to things I told you earlier in this session

1. **The APPF sale was NOT "+$69K ahead."** That figure rested on a **$175.00 fill that never traded** — pre-market, zero volume, against a $167.85 session high. The books overstate that one exit by ~$35.6K.
2. **The pricing bug does not inflate aggregate P&L.** [V] I split all realized P&L by whether the exit was priced in-session: off-session exits show 43.3% win / $1,935 avg vs 43.7% / $1,899 in-session. It injects per-trade error, not directional bias. Wrong, but not the systematic inflation I implied.
3. **"The model overrode three of its own rules" was wrong.** Observations are regime-gated (`reflection.py:97`) and every observation on every desk is tagged BULL; since the tape turned SIDEWAYS on 07-20 the model **could not see** the rules it was described as overriding.
4. **MAX runs ~1.27x market, not the "~2x" in memory.** +14.3% vs SPY +11.3% over its lifetime. Still the best desk, still real alpha, but the protected-winner belief is stale.

---

## TIER 0 — live money, fires on its own schedule

| # | Finding | Fires | Ev |
|---|---|---|---|
| 0.1 | **No market-status gate on the execute write path.** $16.0M / 108 txns booked when no US session ran; APPF exit filled at a $175.00 zero-volume pre-market quote vs $167.85 session high (~$35.6K overstated on that one). `CROSS_SOURCE_TOLERANCE=0.05` is wider than the 1–5% errors that occur, so it *prefers* the bad Public.com quote. `unified_analysis.py:1446` — the gate exists at `portfolio_state.py:117` but only on the display path. | manual execute | [V] |
| 0.2 | **`fetch_prices_batch` returns empty `failures` on total failure** → cascades: (a) the stale-price tracker is **cleared to zero on the cycle data goes dark** — the alarm reset by the outage it detects; (b) the Layer-1 stop check falls back to stale CSV price and can **suppress a real breach**. One fix (populate `failures` with every unpriced ticker) closes all three. `portfolio_state.py:485,272`; `risk_layer.py:446`. | every throttled fetch | [V] |
| 0.3 | **Cache-deletion death spiral.** `yf_session.py:144` catches `OSError(Errno 24: too many open files)` as "corrupt cache file, removing" and deletes valid bars. Cron fd limit is **256** (vs 1048576 interactive), so a 3000-ticker scan trips it → deletes good cache → more re-downloads → more fds. This is the delivery mechanism for 0.4. | daily, under cron | [V] |
| 0.4 | **Fossil guard wipes live boards on silent-degraded scans.** max2 went **500 → 5** today. The "keep old board on degraded scan" contract is implemented only for the *exception* path; a scan that returns near-nothing without raising rebuilds destructively, and the degraded verdict is computed 70 lines later. `watchlist_manager.py:554`. | daily, under cron | [A] |
| 0.5 | **Screener pagination breaks on the post-filter count.** One fund on a full page ends the screen (regression from 07-10 commit `464369f6`). ACH's universe is **473 of ~2900** (96% loss); max/max2 ~73% loss. `screener_provider.py:222`. | daily, under cron | [A] |
| 0.6 | **Backup starvation.** `ensure_daily_backup` measures freshness across *all* desks, so one desk executing resets the clock and skips the all-desk backup. **max2 & quiet-strength (active) have no backup since 07-20** — on books with zero git history. `backup_books.py:87`. | daily | [V] |
| 0.7 | **22 positions are through their operative stop right now** while the UI shows up to +48% cushion (AAT: line at $16.50, real stop $24.45, price $24.42). Active desks: max2 (OPLN,RSI,KYIV,HAYW), unloved (AAT,MBWM,HRMY,RIGL,ABUS), quiet-strength (WK). `recommended_stop` reaches **zero** API fields. | now | [V] |

---

## TIER 0.5 — security (LAN-context; personal Mac, no internet exposure observed)

| # | Finding | Ev |
|---|---|---|
| S.1 | **Zero authentication on the entire API**, bound to `0.0.0.0:8001` right now (contradicts committed `restart.sh` which binds 127.0.0.1 — the running process, incl. my own earlier restart + CLAUDE.md's documented command, uses 0.0.0.0). Every money route (`/buy`, `/sell`, `/close-all`, `/execute`, `PUT /config`, `DELETE`) reachable from the LAN; `/docs` + `/openapi.json` serve the full map; Vite proxies `/api` so 5173 is also a money port. | [V] |
| S.2 | **Telegram bot has no sender check** — any user who finds it gets `/status` (full book) and can burn unbounded Opus spend. Execution is saved only by the APPROVE buttons posting to the owner's fixed chat_id. `telegram_bot.py:477`. | [V] |
| S.3 | Dependency CVEs incl. **starlette 0.50.0 host-header path-poisoning** (and this app's only authz is path-based), urllib3/curl_cffi/lxml HIGH advisories. `python-telegram-bot` (the approval path) is **missing from requirements.txt** — a clean rebuild can't approve trades. | [A] |
| S.4 | Live-looking `OPENAI_API_KEY` in `.env` that **no code references** — revoke it. Secrets otherwise clean: never committed, never logged, never in traces/responses. | [A] |

---

## TIER 1 — high (mostly fires on manual analyze/execute)

**Announced-then-ignored (the audit-trail-defeating variant):**
- 1.1 [V] **Capital preservation is ACTIVE now** (`halt_new_buys=True`, size×0.5) and unreachable on all 8 ai_driven desks (consumed at `:538/:624`, reached after the `:1065` return). The 09:11 run printed "No new buys" and bought $690K of QLYS.
- 1.2 [A] **Early-warning severity** prints "position sizing reduced 50%"; the code that reduces it is past the same return. Two desks non-NORMAL today.
- 1.3 [V] **`min_score_threshold` recorded as applied, applied to nothing** — resolved only inside `if trace is not None:` to stamp the trace. `top_n_selected==total_scored` in every trace ever written.

**Wrong stop / wrong risk shown to model and human:**
- 1.4 [V] The PM's stop is mandatory, validated, stored — and **overridden on 100% of the book** (PM designs −10%, regime stop fires −7%).
- 1.5 [A] **89% of live positions can never fire a quality-deterioration exit** (`entry_score<=0` legacy zeros; two active desks 0% covered).
- 1.6 [V] **Deterioration alert tier is dead on all 8 desks** — `partial=15` shadows `alert=20` in the elif chain.

**Learning fed the model garbage:**
- 1.7 [V] **FACTOR INTELLIGENCE is vacuous** — all six factors show identical win rate, ranked by a formula anti-correlated (−0.71) with the real learner. Told a momentum desk momentum is its weakest factor, in 59 of 72 prompts.
- 1.8 [V] **Learned observations invisible since 07-20** (regime-gated to BULL). The rule the APPF trade broke was filtered out of the APPF prompt.
- 1.9 [V] **±5%/cycle weight cap enforced nowhere** — read only by a dead path; live writer (aliased `_apply_weight_adjustments` = `bayesian_weights`) has no cap. Observed 9.83pp single-cycle moves.

**Money math (derived layer — books are fine):**
- 1.10 [V] **$16.8K MAX drift = non-stable quicksort** on date-only timestamps; 6 same-day sells skipped. Correct all-time P&L is **$716,180.93, not $732,984.54**. `kind="stable"` fixes it at 3 sites. *Corrects PROJECT_STATE's recorded diagnosis.*
- 1.11 [A] **Zero slippage modeled on ~$202M gross traded** — at 10 bps/side ≈ **$202K, ~19% of stated gains**. Commissions correctly $0.

**Stale-price signal dead in 3 independent layers** (11 stale positions on max, all dropped):
- 1.12 [V] AI prompt hardcodes `stale_positions_note=""`; API `_positions_near_stop` reads the wrong stop → `[]`; dashboard types `stale_alerts` as `string[]` but API returns a dict → `.length` undefined → badges never render.

**Other high:**
- 1.13 [A] **Sector cap enforced nowhere** — `max_sector_pct:25` read by nothing; the only enforcement uses a different key (`sector_limit_pct`, default 40) in unreachable code.
- 1.14 [A] Telegram **"Cash after:" is cash before the trades** (off 97% on max2's real proposals); no stop shown on BUY lines. The approval surface.
- 1.15 [A] **Sticky fund blocklist lost 15 of 17 seeded verdicts** (shared `.tmp`, per-process cache, no lock, under 8 threads).
- 1.16 [A] **API manual buy/sell/close-all do the full RMW without the lock** — lost-update race; CLI path is safe, only API exposed.
- 1.17 [A] **RSI sign-inverted** for any series with no down day → flat/halted microcap scores as maximally oversold (a buy).
- 1.18 [A] **0 of 5 Tier-0 findings would be caught by the 563 tests.** Coverage is 74–86% on the write seam, 14–51% on the decide seam. 4 of 5 live in modules with no test file. Fixtures use 14-col `POSITION_COLUMNS`; real books have 18.

---

## TIER 2 — medium (≈40 items; representative, full detail in agent transcripts)

Sizing caps decorative (`max_position_pct:12` never enforced, real ceiling hardcoded 25%; cap applied to incremental buy not resulting position → can reach 45%; manualbuy told "standard" size 40% above its "ceiling") · MACRO INDICATORS stamped "fetched now" are the prior daily close · two "% of portfolio" denominators in one prompt (ETSY shown 16.5% and 21.5%) · `OVERLAP: none (new sector)` asserted on unknown-sector candidates (QLYS, bought for $690K, tagged new sector in a 22.6%-tech book) · validation drops invisible in the trace (`accepted:True` hardcoded) · post-mortem P&L uses last buy not avg cost ($197K mis-attribution) · `signal_rank` blank on 657/657 buys → 2 post-mortem branches dead · `heat/mcap_at_entry` backfilled with *today's* values · strategy_health grades on a deleted key (penalizes desks that learned today) · dashboard FACTORS tab tells calibrated desks calibration is PENDING · `get_factor_summary` dict treated as dataclass → "No factor data yet" forever · CAGR annualizes off row-count not elapsed time (~6.6pp overstated) · `benchmark_value` column corrupt on ~35% of days (dead column, blast radius 0) · Jensen's alpha mixes annual rf with cumulative returns; index dividend-adjusted, portfolio not · add-on buys record `composite_score=0` (re-creates the 07-10 bug) · regime thresholds collapse to `min()` · held_score_map computed every cycle and dropped · freshness indicator is a browser clock · dashboard polls stale CSV every 30s while chart fetches live candles · MAX_UNIVERSE cap after alphabetical sort → W–Z blind spot · ErrorBoundary excludes TopBar → a crash there blanks the app · light-theme green/red fail WCAG AA · fund allowlist honored at 1 of 3 chokepoints · `python-telegram-bot` unpinned · cross-process scan race · `benchmark_value` clobber · ~13 more dead scoring keys.

---

## TIER 3 — code health, ops, hygiene

- **CLAUDE.md has 9 false/stale load-bearing claims** (the doc every future session trusts). Most dangerous: **`fetch_prices_batch` documented as a 3-tuple; it's a 4-tuple** — code written against the doc crashes on unpack. Others: ±5%/cycle, "fast learning at 5" (no such code), "no factor above 40%" (max/max2 = 55%), "5 scan types all on" (dead after an early return), live-pipeline naming (`pick_from_watchlist`/`execute_sells` are retired), yf.download rule violated in ≥5 places, 242+/17 test counts (now 563/97), threshold enforcement.
- **`dashboard/node_modules` is git-tracked** — 6,662 files, 287 dirty right now (this is the truncated git-status from session start). `git rm -r --cached dashboard/node_modules`.
- **~6,400 LOC dead/dormant (~17%)**: ~2,800 truly orphaned + ~3,555 reachable only via the mechanical path the `ai_driven` early-return kills. *That early return is the structural reason ~50 config keys are "declared but unenforced."*
- **No deadman switch** — missed cron jobs are silent (`MAILTO=""`); 06:30 scan missed on 3 of 6 recent days. The thrice-daily Telegram heartbeat sends **blank** (`$PORTFOLIOS` unbound in `update.sh`).
- `load_config()` defined 14× with two incompatible semantics (global vs per-portfolio); AI-JSON cleaning duplicated 4–5×.
- 8 GB machine, ~1.3 GB swap free, only a restart-only watchdog.

---

## Strategy efficacy — the dimension no agent was asked for [V]

Realized expectancy is positive on 5 of 8 desks. But against each desk's **own-lifetime benchmark**, only **2 of 8 beat it**:

| Desk | Return | SPY | Alpha |
|---|---|---|---|
| **max** | +14.3% | +11.3% | **+3.0** |
| **max2** | +7.4% | +6.1% | **+1.3** |
| ACH | +13.7% | +14.7% | −1.0 |
| manualbuy | −0.8% | +0.9% | −1.8 |
| max-b | −2.4% | −0.2% | −2.1 |
| unloved | +6.0% | +14.1% | **−8.0** |
| gov-infra | −5.7% | +13.4% | **−19.1** |

`unloved` has positive realized P&L and −8.0 alpha — booking gains while badly trailing a rising market. **max's edge is payoff ratio, not accuracy** (42.3% win, 2.1:1 win/loss size) — a trend-following signature, which means *cut-losers-fast / let-winners-run* is literally its alpha. That makes the stop findings (0.7, 1.4) load-bearing: the mechanism generating max's entire edge runs on numbers nobody could see, and the APPF phantom cut a 2-day-old position on a desk whose edge is long holds.

---

## What is genuinely clean (stated honestly)

Cash reconciles to the penny (all 8) · cost basis is a correct weighted average · `verify_ledger` passes (positions rebuild from the ledger with 0 mismatches) · atomicity inside `execute_approved_actions` is complete · stop/target rescale anchors to the executed price correctly · `day_change` is position-dollars everywhere (no per-share misread) · `save_snapshot` is idempotent · `default_weights` genuinely drive the composite (1,482 live rows, max dev 0.507) · the weight loop is closed · the phantom-stop guard and execute-path regression tests are strong · `GET /state/refresh` is read-only · zero bare `except:` · zero `.js` in the dashboard · zero `any` types · tsc clean · `.env` never committed · no `eval`/`exec` in the request path · `sweep_stale_cache` bounds the bar cache · no unbounded retry loops · the execute path is fail-closed on price failure.

---

## Recommended fix order (by "silent × live-money," not by tier)

1. **0.2 `fetch_prices_batch` failures list** — one change, closes a 3-way cascade incl. a suppressed-stop-breach path. Fires on every throttle.
2. **0.3 cache-deletion spiral** — raise cron fd limit + stop treating `OSError` as corruption. Deleting good data daily.
3. **0.1 market-status gate on execute** — the only finding where the *books* are wrong.
4. **0.6 backup starvation** — active desks are 2 days unprotected on ungit-tracked books.
5. **0.4 / 0.5 the two discovery regressions** — both broke *today*, both have a culprit commit.
6. **S.1 / S.2 bind to localhost + Telegram chat_id check** — closes the unauthenticated money surface.
7. **0.7 → expose `recommended_stop`** to API + 6 UI sites (plumbing only; model side already done).
8. **Cheap truth-fixes:** CLAUDE.md's 9 false claims, `git rm --cached node_modules`, `kind="stable"` at 3 sites, PROJECT_STATE's mis-diagnosis.

Every claim here is reproducible; agent transcripts hold the exact commands.
