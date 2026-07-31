# Control Room (Direction B) — Phase 3 Production Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the approved Direction B Control Room (Phase 2 spec + `direction-b-control-room/` prototype, including the refined Observatory) as a production experience inside the MCR dashboard, behind an explicit UI flag, with real data contracts, without touching live MCR state and without replacing the current dashboard.

**Architecture:** A parallel React app area (`dashboard/src/control-room/`) mounted from `App.tsx` when the `control` UI flag is set; a hash-router provides the six views. Missing Phase 2 data contracts are added as thin FastAPI routes over new/existing `scripts/` logic (fleet status, system events, execute preview via the existing constraint engine, decision persistence sidecar, rejected-with-reason execute extension). The Observatory is a TypeScript port of the prototype engine bound to the real `analyze/progress` doc (live) and real decision-trace/journal data (recorded replay).

**Tech Stack:** React 19 + Vite 7 + TanStack Query 5 + zustand 5 (existing), plain scoped CSS ported from the prototype (`style.css`), IBM Plex fonts, canvas 2D (Observatory), FastAPI + pydantic v2 (backend), pytest (backend tests), vitest + @testing-library/react (new frontend tests).

## Global Constraints

- **Design is frozen.** `PHASE2_SPEC.md` and `direction-b-control-room/` (fleet.html, portfolio.html, approve.html, analyze.html, observatory.js, b-common.js, style.css) are the authoritative product/visual contract. Port, don't redesign. Copy exact copy text, tokens, spacing, semantics — **except user-facing terminology, which follows the Terminology Contract below (operator correction 2026-07-30; supersedes exact-wording porting for terminology only).**

## Terminology Contract (operator correction, 2026-07-30)

Governing principle: evocative names for places and experiences; familiar, precise MCR language for entities, states, and actions. Visuals, layout, workflows, and safety semantics unchanged.

- **Portfolio** is the canonical entity noun. "Desk" only as secondary atmospheric descriptor/code (D-01…), never the primary noun in navigation, actions, settings, or explanations. Aria labels say "portfolio".
- **Fleet** stays as the branded aggregate-view title, paired with "All Portfolios" where it clarifies.
- **Analyze** stays the action/nav label; **Observatory** names the cinematic Analyze experience only.
- Actionable proposals: **Proposed Trades / Trade Review / Review Queue / Pending Reviews**. Never "open decisions".
- Operator tri-state labels: **Approve / Undecided / Reject** (never "Accept"). Internal/API field values (`decision: "accept"`) are NOT renamed.
- Primary screen/nav label: **Trade Review** (or "Review Trades"), not "Authorize"; authorization language may appear in supporting copy. Route `#/review/:pid`.
- **Execute** remains canonical; two-step is labeled **Arm Execution** → **Commit Execution** (mechanism unchanged).
- **Decision Dock** keeps its name; its contents use precise terms (Proposed Trades, Pending Reviews, Analysis Running).
- Preserve established vocabulary: Positions, Watchlist, Candidates, Journal, Activity, Logs, Risk, Performance, Update, Scan, Hiring Desk. "Book" only as secondary shorthand.
- No backend identifier/API/enum renames for UI copy reasons.
- **Prototype source is the content authority for the UI port.** Where this plan says "port X", the prototype file named is the complete spec for markup, classes, copy, and behavior; deviations only where production data replaces the demo cast.
- Never invoke live Analyze/execute/lifecycle/config mutations during dev. Never modify real portfolio data, journals, caches, or services. Dev preview runs entirely inside the worktree's own isolated `data/` copy; state-changing tests use tmp dirs.
- The current dashboard stays the default and fully working. New UI mounts only with flag `localStorage["gscott-ui"]==="control"` or `?ui=control` (param also persists the flag; `?ui=classic` clears it).
- API stays a thin REST layer; business logic in `scripts/`. New scoped routes follow `api/routes/` patterns (`validate_portfolio_id`, `serialize`, pydantic `extra="forbid"`); `/api/fleet` + `/api/system` routers included before portfolio-scoped routers in `api/main.py`.
- Do not weaken execution locks, slot claim/rename semantics, idempotency, 409 conflict handling, phantom-sell/price-validation guards, or journal truth. The `rejected[]` extension keeps `dropped_at="user_unchecked"` sentinel (veto_feedback depends on it) and only adds fields.
- Bind everything to 127.0.0.1. Backend tests hermetic (tmp `data` dirs; never open real caches; `PYTEST_CURRENT_TEST` guard already enforces metadata cache). Full suite `.venv/bin/python -m pytest tests/ scripts/tests/` must stay green (baseline 1854 passed / 5 skipped).
- `python3`; `pathlib.Path`; `except Exception as e:`; TypeScript for all dashboard code; import column names from `schema.py`.
- **No commit/push/deploy** — operator reviews the finished build first (explicit instruction; overrides the global auto-commit default).
- Verify visually at 1087×733, 1280×733, 1400×733, 1440×900 against the prototype renders and live prototype pages; zero console errors/warnings; reduced-motion honored.

---

## Stage 1 — Backend data contracts (spec §8)

### Task 1.1: `scripts/fleet_status.py` — obligations + status vector

**Files:** Create `scripts/fleet_status.py`; Test `tests/integration/test_fleet_status.py`.

**Produces (consumed by api/routes/fleet.py and the frontend):**
- `fleet_status_vector() -> dict`: `{generated_at, desks: [DeskStatus]}` where `DeskStatus = {portfolio_id, name, status(lifecycle), led: "ok"|"warn"|"fault"|"info"|"off", pending: int, pending_age_s: float|None, analyzing: bool, exceptions: [{code, text, info: bool}], pulse: bool}`. Exactly one desk fleet-wide gets `pulse=True` (the oldest pending batch). Exception codes (text follows prototype copy exactly): `SCAN_DEGRADED` ("⚠ SCAN DEGRADED · {board}/{universe}"), `OVER_CAP` ("⚠ OVER CAP {n}>{cap} · REDUCE-ONLY"), `FROZEN_QUOTES` ("{k} QUOTES FROZEN {sessions} SESSIONS"), `INCUBATING` (info, "INCUBATING — CANNOT EXECUTE"), `FALLBACK` ("⚠ AI BYPASSED — MECHANICAL FALLBACK" when latest trace shows fallback).
- `fleet_obligations() -> dict`: `{generated_at, items: [Obligation]}` sorted oldest-pending-first; `Obligation = {kind: "pending_batch"|"analysis_running"|"degraded_scan"|"frozen_quotes"|"over_cap", portfolio_id, name, age_s, headline, detail, batch?: {counts by action, validator_rejected, mode, trace_id, sells_fund_buys: {sells: n, buys: n}}}`.

**Sources (read-only):** registry via `portfolio_registry` (rotation members); slot files `.last_analysis*.json` (age from `timestamp`); `.analyze_progress*.json` (`status=="running"`); `.scan_health.json` (`degraded`, `board_after`, `universe`); `stale_prices.json` (count ≥2 failures → sessions = counter value); positions count vs config `max_positions` (only when finite and `enforce_max_positions`).

**Steps:**
- [x] Write failing tests: build two tmp desks (one with a pending slot file + stale_prices, one degraded scan), assert vector LEDs/exception codes/pulse uniqueness and obligations ordering.
- [x] Implement; run; green.

### Task 1.2: `api/routes/fleet.py`

**Files:** Create `api/routes/fleet.py`; Modify `api/main.py` (import + `include_router` before scoped routers); Test in `tests/integration/test_fleet_status.py` via `TestClient`.

- `GET /api/fleet/status-vector` → `fleet_status_vector()`; `GET /api/fleet/obligations` → `fleet_obligations()`.
- [x] Failing TestClient tests → implement → green.

### Task 1.3: `scripts/system_events.py` + `GET /api/system/events`

**Files:** Create `scripts/system_events.py`; Modify `api/routes/system.py`; Test `tests/integration/test_system_events.py`.

**Produces:** `recent_events(since_iso=None, limit=60) -> list[Event]`, newest first. `Event = {ts, kind: "ANALYZE"|"EXECUTE"|"SCAN"|"BOOKS"|"MAINT", level: "ok"|"warn"|"fault", portfolio_id, text, meta}`. Sources (read-only): per-desk `decisions/.index.jsonl` (ANALYZE proposals/validated; EXECUTE with disposition), `.scan_health_history.jsonl` (SCAN healthy/degraded), `data/pipeline_status/*.json` (BOOKS/pipeline + anomalies→warn). Route: `GET /api/system/events?since=&limit=`.
- [x] Failing tests with fixture jsonl/dirs → implement → green.

### Task 1.4: Execute preview — `POST /api/{pid}/execute/preview`

**Files:** Modify `scripts/analysis_service.py` (add `preview_slot`), `api/routes/analysis.py` (route + `PreviewRequest`); Test `tests/integration/test_execute_preview.py`.

**Contract (the load-bearing one):**
```python
# analysis_service.py
def preview_slot(portfolio_id: str, accepted_proposal_ids: list[str], mode: str = "full") -> dict:
    """Engine-truth feasibility for an operator-selected subset. Read-only:
    loads the pending slot WITHOUT claiming it, loads state without live prices,
    runs portfolio_constraint_bridge.apply_constraints on the accepted subset."""
```
Returns:
```json
{ "feasible": bool, "cash_now": float, "proceeds": float, "cost": float,
  "cash_after": float, "shortfall": float,        // max(0, -cash_after_pre_cap)
  "decisions": [{"proposal_id","ticker","action_type","requested_shares",
                  "authorized_shares","outcome":"ACCEPT|RESIZE|REJECT","reason_codes":[...] }],
  "dependent_buys": ["OGN","LEGH"],               // buys RESIZEd/REJECTed for cash reasons
  "constraint_source": "portfolio_constraints.evaluate", "trace_id": ..., "mode": ... }
```
Semantics: sells sequenced first (engine order); `dependent_buys` = accepted buys whose outcome ≠ ACCEPT with a cash/budget reason code; `feasible` = every accepted buy fully ACCEPTed at requested shares (the console never sends a batch the engine would shrink — spec §3). Unknown proposal_id → 400. No slot → 404-style `{pending:false}`? No: HTTP 409 `NoAnalysisToExecute`→400 consistent with execute. Never claims/renames the slot; never fetches prices (uses proposal prices — provisional until execute revalidates, stated in payload as `"prices":"decision_time"`).
- [x] Failing tests: CORT-style case (reject one funding sell → dependent buys named, infeasible; re-accept → feasible), sells-only subset, empty subset, unknown id, slot untouched on disk after call.
- [x] Implement → green.

### Task 1.5: Decision persistence — `POST/GET /api/{pid}/analyze/decisions`

**Files:** Modify `scripts/analysis_service.py` (`record_decisions`, `read_decisions`, `clear_decisions` wired into slot consume/supersede), `api/routes/analysis.py`; Test `tests/integration/test_analyze_decisions.py`.

Sidecar `.decisions{suffix}.json` next to the slot: `{trace_id, updated_at, decisions: {proposal_id: {decision: "accept"|"reject", reason_code?, note?}}}` (absent key = undecided). Validation: ids must exist in pending slot (else 400); `reject` requires `reason_code ∈ {THESIS_WEAK,SIZE,DATA_DOUBT,TIMING,OTHER}`; `decision:null` deletes the key. Written atomically (tmp+replace). Cleared when the slot is consumed or superseded (hook the same places the slot lifecycle already handles); GET returns `{trace_id, decisions}` or empty. Survives restarts → market-closed decisions persist until commit (spec §3).
- [x] Failing tests: record/read/round-trip, reject-without-reason 400, unknown id 400, stale trace_id replaced on new slot, cleared on execute-consume.
- [x] Implement → green.

### Task 1.6: Execute body `rejected[]` → enriched operator vetoes

**Files:** Modify `api/routes/analysis.py` (`ExecuteRequest` + passthrough), `scripts/analysis_service.py` (`execute_slot(..., rejected=...)`), `scripts/unified_analysis.py` (drop records gain `reason_code`/`note`), `scripts/veto_feedback.py` (surface reason in block when present); Test `tests/integration/test_execute_rejected_reasons.py`.

`ExecuteRequest.rejected: Optional[list[{proposal_id: str, reason_code: str, note: Optional[str]}]]`. Drop record keeps `dropped_at="user_unchecked"` and adds the two fields. Consistency: `rejected` ids must be disjoint from `selected_proposal_ids` (400 otherwise). Existing no-body behavior unchanged.
- [x] Failing tests: reasons land in trace drops; veto block includes reason; disjointness validation; legacy body still works. Run the full integration suite (write-path touched).
- [x] Implement → green.

---

## Stage 2 — Control Room frontend foundation

### Task 2.1: Flag + mount + shell

**Files:** Modify `dashboard/src/App.tsx` (flag branch inside ErrorBoundary), Create `dashboard/src/control-room/{index.tsx,router.ts,control-room.css,fonts.css}`.

- Flag util `isControlRoom()`: `?ui=control|classic` (persists to `localStorage["gscott-ui"]`) else localStorage. When on, App renders `<ControlRoomApp/>` inside the existing ErrorBoundary + QueryClientProvider; nothing else of the old body mounts. Classic default untouched.
- Hash router: `#/fleet` (default), `#/desk/:id`, `#/desk/:id/journal`, `#/observatory/:pid`, `#/authorize/:pid`; `?state=` passthrough for authorization result states. Keyboard: `J` (journal from desk), `Esc` (back), `S` (skip, Observatory).
- `control-room.css` = full port of prototype `style.css` scoped under `.cr-root` (prefix selectors; body-level rules become `.cr-root` rules; `.cr-root` fills viewport, `overflow:hidden`, own background). IBM Plex via Google Fonts import.

### Task 2.2: Types + API client + hooks

**Files:** Create `dashboard/src/control-room/lib/{types.ts,api.ts,hooks.ts,format.ts,spark.tsx,derive.ts}`; Test `dashboard/src/control-room/lib/__tests__/{format.test.ts,derive.test.ts}` (vitest).

- `types.ts`: typed contracts for status-vector, obligations, events, preview, decisions, progress doc (port `AnalyzeProgressDoc`), pending slot, state, journal, factor-efficacy, overview.
- `api.ts`: thin fetchers over the existing `lib/api.ts` `get/post` helpers (reuse; do not fork error handling).
- `hooks.ts`: `useStatusVector` (5s), `useObligations` (5s), `useSystemEvents` (15s), `useDeskState(id)` (30s), `useOverview` (30s), `useJournal(id)`, `useFactorEfficacy(id)`, `usePending(pid)`, `useDecisions(pid)`, `usePreview(pid, acceptedIds)` (mutation-style on change), `useAnalyzeProgress(pid)` (500ms while running).
- `format.ts`: exact ports of `PROTO.usd/pct/num/sgn` (minus-sign U+2212 etc.). `spark.tsx`: `Spark`, `DualLine` (exact path math port). `derive.ts`: `deskCalc`, `posLabel`, stop-distance, day% — ports of `b-common.js:32-56`.
- Vitest setup: add `vitest`, `@testing-library/react`, `jsdom` devDeps + `"test": "vitest run"` script. Unit tests for format/derive parity (golden values from prototype data).

### Task 2.3: Chrome

**Files:** Create `dashboard/src/control-room/chrome/{Topbar.tsx,BottomStrip.tsx,Ribbon.tsx}`.

Port `b-common.js` `topbar/bottomstrip/ribbon` + `enliven` semantics: market state chip (from state `session_status`/market clock), index readouts (`/api/market/indices`), regime, integrity lights (quotes/scan/ingest/ledgers from status-vector + fleet-health), ticking clock (reduced-motion: static), fleet aggregates (active desks only — derive via registry), open-decisions / frozen-quotes counts from obligations, view nav. Ribbon consumes `useSystemEvents` with the prototype's grid/shedding rules.

---

## Stage 3 — Fleet view + Decision Dock

**Files:** Create `dashboard/src/control-room/fleet/{FleetView.tsx,DeskTile.tsx,MiniTile.tsx}`, `dock/{Dock.tsx,DockQueue.tsx,LiveCycle.tsx}`.

- Port `tile()` (non-focus branch), `miniTile()`, `dockQueue()` exactly (classes, copy, AWAIT-YOU badge, one-pulse rule from `pulse` flag, ANALYZING line with elapsed vs typical band from progress doc, incubating opacity, AWAITING FIRST SESSION empty state).
- Desk order fixed from registry order; codes `D-01…` by that order; mandate hints: `config.display_hint` if present else first clause of dna (≤40 chars, italic).
- Dock queue: obligations feed; selected item highlight; analyzing mode swaps in LiveCycle panel (real pipeline stages from progress doc stages); footer CTA to authorization. Clicking analyzing desk/item routes to Observatory; pending routes to Authorize; degraded scan routes to desk focus.

---

## Stage 4 — Desk focus + journal reading pane

**Files:** Create `desk/{DeskFocusView.tsx,FocusTile.tsx,JournalPane.tsx}`.

- Port focus branch of `tile()`: readouts, statusline, microtable (14 rows + more-row + incubating empty copy), equity-vs-benchmark `DualLine` (bench from snapshots `benchmark_value`), closest-to-stop rows, PM standing rule (curated map for the four desks in `b-common.js:14-19` is part of the approved design; all others use the dna-excerpt fallback branch), factor verdict lamps (from `/factor-efficacy`; INVERTED first), last-cycle details block (from `/decisions/recent`), journal button.
- JournalPane: takes the dock slot (`.dock.reading`, `body.reading-mode` → `.cr-root.reading-mode`), markdown renderer port (machine-stamp band, execution-record band styling with system-generated labels), session tick navigation from journal `versions[]` (older/latest actually navigate history), Esc/J keys, dimmed console behind.

---

## Stage 5 — Authorization protocol + results

**Files:** Create `authorize/{AuthorizeView.tsx,ContextPanel.tsx,ProposalRow.tsx,ReasonRow.tsx,DecideFooter.tsx,Blocker.tsx,ResultPanel.tsx,ConflictPanel.tsx}` + `authorize/state.ts` (reducer) + tests `authorize/__tests__/state.test.ts`.

- Data: pending slot (`/analyze/pending`) → rows from `approved+modified` (validator-accepted); quarantined line from `vetoed` (validator rejects w/ ids); thesis from `pending_journal.draft`/`portfolio_thesis`; context panel from state + spark.
- Tri-state reducer: undecided default; reject requires reason before counting decided; decisions persist via `POST /analyze/decisions` (debounced) and rehydrate from GET (market-closed persistence). Expand-why rows (rationale = `ai_reasoning`), expand-all.
- Feasibility: on every decision change call `POST /execute/preview` with accepted ids → meters (sells raise / buys cost / cash after) and `feasible`; infeasible replaces ARM/COMMIT with the Blocker naming shortfall + `dependent_buys` + cut sells; rows tagged (`dep-buy`, `fund-cut`, DEPENDS ON REJECTED FUNDING / FUNDING REMOVED); one-tap resolutions (mark dependents undecided / re-accept sells). ARM disabled until all decided AND feasible AND market open; COMMIT after ARM. Market closed (state/session or preview): banner copy, controls live, ARM/COMMIT locked.
- Commit: `POST /execute` `{selected_proposal_ids, rejected:[…]}` → result rendering by `execution_summary` + transactions: PARTIAL/FULL fills paint sequentially with real txn ids, drops with `dropped_at` reason copy; EXECUTION_DROPPED (all-dropped) state; 409 → ConflictPanel (superseded decisions, what-won record from latest trace `execute_step`); fallback batch banner when slot's `ai_mode` shows fallback/no thesis. Every result: simulated-ledger sentence, slot disposition, retryability, next actions. `?state=` URL overrides remain for the eight demo states (dev/QA gallery) but live flow is data-driven.

---

## Stage 6 — Observatory

**Files:** Create `observatory/{ObservatoryView.tsx,engine.ts,cast.ts,stream.ts,chapters.ts,draw.ts,types.ts}`; test `observatory/__tests__/{cast.test.ts,stream.test.ts}`.

- Port `observatory.js` to TS modules (engine = stars/camera/chapters/physics; draw = canvas painters; stream = cue engine; cast = data assembly). Preserve: 8 chapters, filter waves, six lenses (ICs from real factor-efficacy; momentum stood down only when measured INVERTED), gravity/crowded sectors from real book weights, PM-writing pane w/ auto-follow + RETURN TO LIVE, mention flares/light-paths/compare links, risk/memory cues, decision event w/ funding beads, silent beat, freeze + CURRENT⇄PROPOSED scrub (pointer capture + keys), Decision Ledger debrief w/ validator boundary, SKIP everywhere, reduced-motion chapter stepper, occlusion watchdog, `?phase=` stills.
- **Cast assembly from production data** (`cast.ts`): live mode = progress doc (universe/filter/score counters from stages; thinking stream drives the writing chapter; menu from scored candidates); replay mode = latest decision trace (steps → counts/candidates/validations), state positions reconstructed pre-decision (buys removed, trims restored ×2, full sells restored from trace), watchlist from `/watchlist`, journal prose (machine blocks stripped) as the recorded stream, ghosts from progress `previous.candidates` when present (absent → chapter copy states no prior cast; labels never lie).
- **Funding beads:** production has no structured per-buy funding edges (engine truth). Beads follow the engine's cash sequencing (sells release notional into the pool; buys draw from it in proposal order); when the PM prose names a pairing, the cue engine draws the stated path. Documented as adaptation in the gaps report.
- Live binding: while `status=="running"`, chapters pace off stage timestamps; writing chapter streams `thinking`; `pm_decided/done` fires the decision event; resolve lands on the same pending batch the dock shows.

---

## Stage 7 — States, keyboard, responsive, visual verification

- Dev preview: seed the worktree's own `data/` (absent — gitignored) by copying the real books/config/journals/traces read-only (`cp -R`, excluding heavyweight caches); run worktree uvicorn on **8002** (127.0.0.1) and worktree Vite on **5174** with env-driven proxy target (`VITE_API_TARGET`, default unchanged 8001). Kill both when done (worktree-uvicorn footgun note).
- Walk every view/state in Chrome at 1087×733, 1280×733, 1400×733, 1440×900; compare side-by-side against prototype pages/renders; fix visible differences; verify keyboard, reduced motion (emulate), empty/loading/failure states, zero console errors/warnings.

## Stage 8 — Final verification + handoff

- Full backend suite + integration suite green; vitest green; `tsc -b`, eslint, `vite build` green; confirm real `data/` (main tree) untouched (`git -C main status` + mtime spot-check); write the implementation summary, test results, contract gaps, cutover blockers. **Stop before commit.**

## Self-review notes

- Spec coverage checked against PHASE2_SPEC §1–§8: six views (Stage 2–6), Analyze arc (6), authorization protocol incl. subset gate + closed market (5, backend 1.4/1.5/1.6), result semantics incl. conflict/fallback (5), attention/animation charter + one-pulse (3, tokens in 2), legibility + long names (2/4), responsive contract (2/7), data contracts 1–6 (Stage 1 tasks 1.1–1.6 — §8.6 ribbon = 1.3; §8.2 vector = 1.1/1.2).
- Open items §9 resolved as: pacing off real progress timestamps (§9.1 → Stage 6 live binding); five reject chips kept (§9.2); journal replaces dock (§9.3, as prototyped); ribbon keeps two columns ≥1280 (§9.4).
- Type consistency: preview `dependent_buys`/`decisions[].outcome` names used identically in Stage 5; decisions sidecar schema shared by 1.5 and Stage 5 reducer; progress-doc field names match `analysis_progress.py`.
