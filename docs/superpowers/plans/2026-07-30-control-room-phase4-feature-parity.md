# Control Room — Phase 4 Capability Parity and Information Architecture

**Status:** Implemented; operator-approved local cutover completed
**Date:** 2026-07-30
**Depends on:** Phase 3 Control Room implementation and its production API contracts
**Primary objective:** Make Direction B the complete MCR operator experience without bringing back the classic dashboard's visual clutter.

## 1. Operator Decisions

These decisions are authoritative for Phase 4.

1. Keep the Direction B visual system and its four-place primary navigation:
   **Fleet → Portfolio → Analyze → Trade Review**.
2. Preserve the existing MCR capabilities listed in this document, but reorganize them around operator jobs rather than reproducing the classic tab bar.
3. Remove **Ask GScott / GScott Audit Chat** from the new Control Room.
   - Do not render, route to, link to, or recreate `AuditChat` in Control Room.
   - Do not call `/intelligence-chat` or `/intelligence-brief/audit` from Control Room.
   - Do not delete the classic component or backend endpoints during Phase 4. Their eventual deletion is a separate cleanup decision after cutover.
4. Remove the classic **Actions** tab as a separate destination. **Trade Review** is the only operator-decision surface.
5. Combine full transaction activity, system activity, health, and logs into one **Operations Ledger**.
6. Preserve manual intervention, portfolio configuration, lifecycle management, and emergency controls, but keep them contextual and visually subordinate to the normal PM workflow.
7. Keep the classic dashboard available behind `?ui=classic` until capability parity, visual QA, and live-data safety checks all pass.
8. Preserve the classic Daily Digest's cross-portfolio analytics and bulk operations in a contextual **Fleet Briefing**. Fleet tiles and the Decision Dock do not, by themselves, replace those capabilities.

## 2. Product Goal

Direction B must become the primary shell for every normal MCR operator job:

1. See the state of every portfolio.
2. Inspect one portfolio and every current position.
3. Understand risk, performance, learning, and decision history.
4. Watch a real Analyze run and the PM's deliberation.
5. Review, approve, reject, and execute proposed trades safely.
6. Inspect the watchlist and historical record.
7. Perform deliberate manual intervention when required.
8. Refresh prices, run scans, inspect operational health, and diagnose failures.
9. Create, incubate, promote, pause, resume, recapitalize, rename, fork, retire, or otherwise manage portfolios.

The interface should feel like one supervisory console, not a collection of unrelated dashboards and modals.

## 3. Non-Goals

Phase 4 does not:

- Redesign the Phase 3 Fleet, Observatory, or Trade Review visual concepts.
- Change proposal generation, validation, execution sequencing, portfolio constraints, or trading algorithms.
- Rename backend identifiers, API enums, sidecar formats, or persisted portfolio fields for presentation reasons.
- Delete the classic app before cutover.
- Reintroduce Ask GScott under a different name.
- Add a theme switcher. The Control Room visual system is the product theme.
- Invoke Analyze, execute, manual trading, lifecycle, config, or other live-state mutations during development or visual QA.
- Commit, merge, push, deploy, or change live MCR data without a separate operator instruction.

## 4. Information Architecture

### 4.1 Primary navigation

The persistent bottom navigation remains:

- **Fleet**
- **Portfolio** — shown as `FOCUS: {portfolio name}` when a portfolio is active
- **Analyze**
- **Trade Review**
- **Classic** — temporary fallback through parity QA

No legacy feature adds another permanent primary-nav item.

Fleet provides two contextual tools without adding permanent navigation:

- **Briefing** — aggregate performance, portfolio comparison, movers, recap, exposure, DNA, and model comparison
- **Portfolio Management** — bulk operations and portfolio lifecycle

### 4.2 Portfolio workspace

The Portfolio screen becomes the hub for portfolio-specific capabilities.

It contains a compact workspace switcher:

- **Positions**
- **Watchlist**
- **History**

It also exposes three contextual tools:

- **Journal**
- **Intelligence**
- **Portfolio menu**

The switcher is not a recreation of the seven-tab classic strip. It changes the center workspace while keeping the portfolio identity, top-level readouts, integrity state, and global Control Room chrome stable.

### 4.3 Deep-link routes

Extend the existing hash router with honest, reload-safe routes:

```text
#/fleet
#/fleet/briefing
#/fleet/briefing/performance
#/fleet/briefing/exposure
#/fleet/briefing/learning
#/fleet/manage
#/portfolio/:id
#/portfolio/:id/watchlist
#/portfolio/:id/history
#/portfolio/:id/journal
#/portfolio/:id/intelligence/snapshot
#/portfolio/:id/intelligence/learning
#/portfolio/:id/intelligence/record
#/observatory/:id
#/review/:id
#/operations
#/operations/:id
```

Rules:

- `#/portfolio/:id` is the Positions workspace.
- Journal, Intelligence, Operations, and Position Inspector may render as drawers at desktop sizes, but the URL must still identify the open surface.
- Browser back/forward must close and reopen contextual surfaces correctly.
- No Control Room route exists for Ask GScott.
- Existing `#/desk/:id` and `#/authorize/:id` aliases remain readable for backward compatibility but are never generated by new links.

## 5. Capability Disposition

| Classic capability | Phase 4 decision | Control Room destination |
|---|---|---|
| Daily Digest / total-book summary | Keep and adapt | Fleet → Briefing |
| Aggregate fleet performance ranges | Keep | Fleet → Briefing → Performance |
| Portfolio comparison and sorting | Keep | Fleet → Briefing |
| Attention and top/bottom movers | Keep and consolidate | Fleet + Briefing |
| Cross-portfolio performance chart | Keep | Fleet → Briefing → Performance |
| Cross-portfolio exposure/constellation map | Keep | Fleet → Briefing → Exposure |
| Cross-portfolio DNA cluster | Keep | Fleet → Briefing → Learning |
| Model comparison | Keep | Fleet → Briefing → Learning |
| Since-yesterday recap | Keep | Fleet → Briefing |
| Update All / Scan All / Analyze All | Keep | Fleet → Portfolio Management |
| Portfolio matrix / holdings | Keep and adapt | Portfolio → Positions |
| Position detail panel | Keep and expand | Position Inspector |
| Company information modal | Merge | Position Inspector → Company |
| Actions tab | Remove as a duplicate | Trade Review |
| Watchlist | Keep | Portfolio → Watchlist |
| Activity tab | Keep and combine | Operations Ledger |
| Activity slide-over | Remove as a duplicate | Operations Ledger |
| Journal tab | Keep | Journal reading drawer/route |
| Logs tab / Logs page | Keep and combine | Operations Ledger |
| History tab | Keep and expand | Portfolio → History |
| Manual Buy modal | Keep and adapt | Manual Trade flow |
| Manual Sell modal | Keep and adapt | Position Inspector |
| Portfolio Settings / Strategy DNA editor | Keep | Portfolio menu → Settings |
| Intelligence Brief: Performance | Keep | Intelligence → Snapshot |
| Intelligence Brief: Risk | Keep | Intelligence → Snapshot |
| Intelligence Brief: Factors | Keep | Intelligence → Learning |
| Intelligence Brief: DNA | Keep | Intelligence → Learning |
| Intelligence Brief: Lineage | Keep | Intelligence → Learning |
| Intelligence Brief: Trades | Keep | Intelligence → Record |
| Intelligence Brief: Decisions | Keep | Intelligence → Record |
| Intelligence Brief: GScott / Audit Chat | Remove from Control Room | None |
| Update Prices | Keep | Portfolio menu / Operations |
| Scan | Keep | Portfolio menu / Operations |
| Analyze Full | Keep | Analyze primary action |
| Analyze Buys Only | Keep as advanced mode | Analyze mode selector |
| Analyze Sells Only | Keep as advanced mode | Analyze mode selector |
| Emergency Close | Keep with stronger isolation | Emergency Actions |
| Theme toggle | Do not migrate | None |
| Hiring Desk / portfolio lifecycle | Keep | Fleet → Portfolio Management |

## 6. Detailed Surface Contracts

### 6.0 Fleet and Fleet Briefing

The Phase 3 Fleet remains the default aggregate surface:

- fixed portfolio instruments;
- current fleet totals;
- portfolio lifecycle/status;
- integrity and exception signals;
- Decision Dock obligations;
- live Analyze state;
- direct navigation into Portfolio, Observatory, and Trade Review.

It gains two restrained contextual entry points: **Briefing** and **Portfolio Management**. Neither should compete visually with the Decision Dock.

#### Fleet Briefing

Fleet Briefing preserves the analytical capabilities of the classic Daily Digest and Overview without recreating the old home screen.

Its landing view contains:

- total equity, starting capital, all-time P&L, return, return on invested capital, deployed capital, cash, positions, and active portfolio count;
- selected honest range (`1M`, `3M`, `6M`, `1Y`, or the exact ranges supported by the digest contract);
- portfolio health/attention count;
- sorted portfolio comparison;
- since-yesterday recap;
- top and bottom movers;
- links back to the relevant Fleet instrument or Portfolio Focus.

Local sections:

1. **Performance**
   - cross-portfolio performance chart;
   - selected time range;
   - benchmark/relative fields only where present in the real digest data;
   - no zero-filling missing histories.
2. **Exposure**
   - cross-portfolio position/exposure constellation or equivalent Direction B visualization;
   - portfolio, ticker, sector, and concentration inspection;
   - honest empty and partial-coverage states.
3. **Learning**
   - cross-portfolio DNA cluster;
   - buy/sell model comparison;
   - active model and sample-size context;
   - explicit low-sample warnings.

The Phase 3 Fleet already covers attention and review obligations. Fleet Briefing must not create a second actionable review queue; its attention/mover rows link to Fleet, Portfolio, Observatory, or Trade Review.

API reuse:

- `GET /api/digest`
- `GET /api/portfolios/overview`
- `GET /api/dna/cluster`
- `GET /api/system/model-comparison`
- existing market-index and fleet status contracts

#### Portfolio Management and bulk operations

Fleet-level commands preserve:

- **Update All**
- **Scan All**
- **Analyze All**
- **New Portfolio**

Rules:

- Bulk jobs expose current portfolio, completed count, failures, and a final per-portfolio result.
- Bulk operations follow registry order unless the existing orchestration contract specifies otherwise.
- One portfolio failure does not mislabel the whole job as successful or erase successful results.
- Analyze All produces individual server-truth progress/slot state per portfolio.
- Completed proposal batches appear in the existing Decision Dock and Trade Review. Do not create a separate bulk review/execute surface.
- Analyze All never automatically executes.
- Starting a bulk mutation from Fleet routes to a persistent progress surface or keeps one visible; navigation must not silently cancel or hide the job.

### 6.1 Portfolio → Positions

The existing Phase 3 Focus view remains the visual foundation. It gains interaction without becoming denser by default.

Required behavior:

- Every visible position row is focusable and clickable.
- Selecting a position opens Position Inspector without replacing the portfolio workspace.
- The full position list remains accessible when more than fourteen positions exist; do not hide the remainder behind a non-interactive count.
- Preserve:
  - equity, cash, day P&L, open P&L, all-time return;
  - status and integrity exceptions;
  - operative stop distance;
  - held duration;
  - equity versus benchmark;
  - closest-to-stop list;
  - standing rule;
  - measured factor verdicts;
  - last-cycle summary.
- Row selection and inspector state must be deep-linkable and survive refresh where practical, using a ticker query parameter such as `?position=ABCD`.
- Missing quotes, stale prices, and unavailable rationale must be labeled explicitly. Never substitute zero.

### 6.2 Position Inspector

Position Inspector replaces the classic bottom detail panel and standalone company-info modal.

Desktop:

- Right-side drawer, approximately 440–520 px.
- Portfolio workspace remains visible and does not lose its scroll/focus state.

Compact/iPad:

- Full-height overlay or full-screen nested route.
- Close/back returns to the exact previous portfolio workspace.

Sections:

1. **Position**
   - ticker, company name, current price, shares, average cost, market value;
   - day and unrealized P&L;
   - allocation and concentration context.
2. **Chart**
   - existing chart ranges and honest timestamp/freshness.
3. **Thesis**
   - position rationale, entry context, latest sell reasoning when present.
4. **Risk**
   - operative stop, stop type, distance, target, warnings, stale-quote state.
5. **Company**
   - sector, industry, market cap, float and other fields already available from position info.
6. **Record**
   - relevant buys, sells, decision-trace links, and lineage link.
7. **Actions**
   - manual Sell for held positions;
   - manual Buy/Add only through the protected Manual Trade flow.

API reuse:

- `GET /api/{pid}/position/{ticker}/info`
- `GET /api/{pid}/position/{ticker}/rationale`
- `GET /api/market/chart/{ticker}`
- portfolio state transactions and rationale already loaded by `GET /api/{pid}/state`
- decision and lineage endpoints already used by the classic Intelligence Brief

### 6.3 Portfolio → Watchlist

Watchlist remains a first-class portfolio workspace because it represents the PM's opportunity set, not operational logging.

Required behavior:

- Show every current candidate with ticker, score/rank, price, relevant factor/rationale fields, discovery source, and freshness available in the current contract.
- Selecting a held ticker opens Position Inspector.
- Selecting an unheld candidate opens a Candidate Inspector using the same drawer shell.
- Candidate Inspector may initiate Manual Buy, but it must not imply that the PM recommended the trade unless a real proposal exists.
- Scan status, degraded-state warnings, board/universe counts, and last-completed time remain visible.
- Empty states distinguish:
  - no scan has run;
  - scan is running;
  - scan completed with no candidates;
  - scan failed/degraded;
  - data is stale.

API reuse:

- `GET /api/{pid}/watchlist`
- `GET /api/{pid}/scan/status`
- ticker info, quote, and chart endpoints

### 6.4 Portfolio → History

History combines performance, snapshots, completed trades, and the operator-readable portfolio record.

The default view answers:

- How has the portfolio performed?
- What caused changes?
- What trades completed?
- What did the system decide at those moments?

Sections:

1. **Performance**
   - equity curve;
   - return, benchmark comparison, drawdown, Sharpe/available metrics;
   - selectable honest time windows supported by real data.
2. **Trade Timeline**
   - closed and open transaction history;
   - realized result and holding period;
   - links into the related trade review or decision trace when identifiers exist.
3. **Snapshots**
   - historical position/cash/equity summaries without fabricated interpolation.

This surface absorbs the classic History tab and the Intelligence Brief's detailed performance entry point. Snapshot-level Risk remains in Intelligence because it is a current assessment, not merely historical data.

API reuse:

- `GET /api/{pid}/performance`
- `GET /api/{pid}/trade-reviews`
- `GET /api/{pid}/state`
- existing decision-trace resolution endpoints

### 6.5 Journal

The Phase 3 Journal reading pane remains.

Additions:

- full version/session navigation;
- stable deep link to a specific version where the source provides an identifier;
- links from an execution record to its decision trace;
- explicit distinction among PM-authored prose, machine stamps, and execution records;
- a full-height compact mode for iPad/smaller displays.

Journal remains read-only unless a future product decision explicitly adds operator editing. Phase 4 does not add a manual journal editor.

### 6.6 Portfolio Intelligence

The classic eight-tab Intelligence Brief becomes three comprehensible sections.

#### Snapshot

Combines Performance summary and Risk:

- portfolio health and current risk assessment;
- drawdown, return, risk score, warnings, concentration, liquidity, stop coverage;
- recommendations already produced by the existing intelligence contract;
- concise performance context linking to the full History workspace.

#### Learning

Combines Factors, Strategy DNA, and Lineage:

- measured factor efficacy and confidence;
- factor verdicts including `INVERTED`, `NEUTRAL`, and insufficient-data states;
- stated DNA versus observed behavior;
- strategy/portfolio lineage and ticker lineage;
- cluster or comparative views only where backed by real data;
- links to editable Strategy Settings, with edits kept outside the read-only intelligence view.

#### Record

Combines Trades and Decisions:

- completed-trade reviews and post-mortems;
- decision traces and proposal-level outcomes;
- filters by ticker, date, action, outcome, and trace;
- trace comparison where the existing API supports it;
- links into History, Position Inspector, and Trade Review as appropriate.

#### Explicit exclusion

Control Room must not include:

- a GScott tab;
- an Ask GScott button;
- an audit-chat composer;
- suggested chat prompts;
- calls to `getAuditBrief` or `postIntelligenceChat`;
- an empty placeholder implying chat will return later.

API reuse:

- `GET /api/{pid}/intelligence-brief`
- `GET /api/{pid}/risk`
- `GET /api/{pid}/warnings`
- `GET /api/{pid}/performance`
- `GET /api/{pid}/learning`
- `GET /api/{pid}/factor-efficacy`
- `GET /api/{pid}/dna`
- lineage, trade-review, and decision endpoints

### 6.7 Operations Ledger

Operations Ledger replaces the classic Activity tab, ActivityFeed slide-over, per-portfolio Logs tab, and global Logs page.

It is one surface with two filters:

- **Scope:** All Portfolios or one portfolio
- **Stream:** All, Trades, Analyze, Execute, Scan, Books, Maintenance, Warnings

The ledger combines:

- real system events from `/api/system/events`;
- portfolio transactions from state;
- pipeline/operator health;
- system logs and the generated daily operational briefing;
- links to decision traces, positions, portfolios, and Trade Review.

Model comparison is not placed in Operations merely because its endpoint is under `/system`; it is a learning/attribution capability and belongs in Fleet Briefing → Learning.

Rules:

- Preserve exact timestamps and source identifiers.
- Do not merge two different events into one synthetic event unless the UI labels it as a grouped presentation.
- Default to concise rows; expand for raw details.
- Errors and warnings remain filterable and visually distinct.
- If one upstream source fails, render the other sources and show a source-specific failure state.
- Preserve Generate/Regenerate for the daily operational briefing, label it as machine-generated, and keep briefing failure distinct from ledger-data failure.

API reuse:

- `GET /api/system/events`
- `GET /api/system/logs`
- `GET /api/system/operator-health`
- `GET /api/system/pipeline-health`
- `GET /api/system/fleet-health`
- portfolio state transactions

### 6.8 Portfolio Commands

Normal portfolio commands live in a compact Portfolio menu or command surface:

- Update Prices
- Scan
- Analyze
- Manual Trade
- Settings
- Portfolio Lifecycle

#### Analyze

Use one Analyze entry point:

- Primary click: **Full Analyze**
- Secondary selector:
  - Full
  - Buys Only
  - Sells Only

Starting any mode routes immediately to that portfolio's Observatory and binds the Observatory to the selected real progress slot. Mode must remain visible throughout the run and in Trade Review.

No direct Execute command lives in this menu. Execute remains inside Trade Review after operator decisions and feasibility checks.

#### Update Prices and Scan

- Show current freshness before action.
- Show running state and progress where available.
- On completion, refresh dependent portfolio/watchlist/status queries.
- Surface partial failures honestly.
- Fleet-level Update All and Scan All live in Portfolio Management/Operations, not in every portfolio header.

### 6.9 Manual Trade

Manual Buy and Sell remain because operator override is a required capability, but they must never be confused with PM proposals.

Required language:

- **Manual Buy**
- **Manual Sell**
- “Operator-initiated; not generated by the current PM proposal batch.”

Flow:

1. Input/select ticker and quantity.
2. Fetch and display the current quote with timestamp/freshness.
3. Show cash, estimated notional, resulting cash, and resulting position size where available.
4. Validate inputs using the existing endpoint contract.
5. Review.
6. Confirm.
7. Show transaction/result identifier and refresh state.

Manual Sell:

- defaults to the selected position;
- supports partial or full quantity exactly as the existing control contract does;
- clearly identifies shares and estimated notional;
- never silently rounds a full exit into a partial exit.

Manual Buy:

- may begin from an unheld Watchlist candidate or the portfolio command menu;
- preserves editable stop/target behavior only where the existing API persists those fields;
- quote failure blocks confirmation.

API reuse:

- `GET /api/{pid}/quote/{ticker}`
- `POST /api/{pid}/buy`
- `POST /api/{pid}/sell/{ticker}`

### 6.10 Portfolio Settings and Strategy DNA

Settings remain editable, but they are distinct from read-only Intelligence → Learning.

Required behavior:

- Load the current config.
- Group fields by mandate, portfolio construction, risk, model, discovery, and lifecycle where possible.
- Show an explicit before/after diff for changed fields before save.
- Preserve server validation errors verbatim enough to be actionable.
- Refresh Portfolio Focus, Intelligence, and Fleet after save.
- Do not rename config keys or coerce unsupported values in the client.

API reuse:

- `GET /api/portfolios/{pid}/config`
- `PUT /api/portfolios/{pid}/config`
- existing config suggestion/random-DNA endpoints only where the current Settings flow already uses them

### 6.11 Emergency Actions

Emergency Close remains available but is visually isolated from normal commands.

Rules:

- No keyboard shortcut.
- Never appear beside routine Update/Scan actions.
- First step explains scope and portfolio.
- Second step requires an explicit confirmation.
- Show whether the environment is paper/simulated or live using actual system state.
- Display the positions and share counts that will be submitted.
- On completion, show every successful and failed result; never collapse partial failure into success.
- Refresh state, Fleet, Operations, and any open inspector.

API reuse:

- `POST /api/{pid}/close-all`

### 6.12 Portfolio Management / Hiring Desk

Portfolio lifecycle belongs at Fleet level.

It preserves:

- create/hire and mandate interview;
- birth/incubation;
- fork;
- promote;
- pause/resume;
- recapitalize;
- rename;
- retire/delete where currently supported.

This surface also owns Fleet bulk Update All, Scan All, and Analyze All as specified in §6.0.

The existing atmospheric “Hiring Desk” concept may remain as the visual identity of the workflow, but user-facing entity language stays **Portfolio**.

Safety:

- Destructive lifecycle actions require explicit confirmation.
- Delete/retire must explain recoverability and persisted-data consequences.
- Incubating portfolios remain visibly unable to execute.
- Lifecycle completion refreshes registry, Fleet, obligations, and affected routes.

## 7. Global Interaction Rules

### 7.1 Progressive disclosure

- Primary screens show current state and the next operator obligation.
- Detail drawers show evidence and context.
- Mutating controls are one level deeper than read-only inspection.
- Emergency controls are two deliberate steps away from normal navigation.

### 7.2 Drawer behavior

- Only one major contextual drawer is open at a time.
- Opening Position Inspector from Intelligence or History replaces the drawer while preserving a back target.
- `Esc` closes the top contextual layer.
- Focus returns to the element that opened the drawer.
- Drawer URLs must remain shareable within the local app.

### 7.3 Keyboard map

Preserve:

- `J` — Journal from Portfolio
- `Esc` — close/back
- Observatory's existing playback/scrub controls

Add only non-destructive shortcuts:

- `/` — open command/search surface
- `I` — Intelligence from Portfolio
- `O` — Operations Ledger

Do not add keyboard shortcuts for Execute, Buy, Sell, Close All, lifecycle mutation, or settings save.

### 7.4 Data honesty

- Never present demo data in an ordinary production route.
- URL QA states remain explicitly marked and limited to development.
- Display source time/freshness when it affects interpretation.
- Distinguish unavailable, loading, empty, stale, and zero.
- Never infer a PM recommendation from a watchlist candidate.
- Never label reconstructed replay state as current state.
- Never hide partial API failure behind an empty surface.

## 8. Responsive Contract

Required visual QA sizes:

- 1087 × 733
- 1280 × 733
- 1400 × 733
- 1440 × 900
- one iPad extended-display viewport observed from the actual browser environment

Rules:

- No page-level horizontal scroll at supported sizes.
- Portfolio workspace switcher remains reachable at all sizes.
- Position Inspector:
  - drawer at wide sizes;
  - full-height overlay at compact sizes.
- Intelligence and Operations use internal scrolling with sticky local navigation.
- Tables scroll internally and retain headers; columns may shed only according to a documented priority order.
- Destructive confirmation controls never move offscreen.
- Reduced-motion preserves all information and replaces cinematic transitions with stateful steps.

## 9. Technical Architecture

### 9.1 Extend, do not fork, the Control Room

New code remains under:

```text
dashboard/src/control-room/
```

Suggested structure:

```text
control-room/
  fleet-briefing/
    FleetBriefing.tsx
    FleetPerformance.tsx
    FleetExposure.tsx
    FleetLearning.tsx
    BulkOperations.tsx
  portfolio/
    PortfolioWorkspace.tsx
    WorkspaceNav.tsx
    PositionsView.tsx
    WatchlistView.tsx
    HistoryView.tsx
  inspector/
    InspectorShell.tsx
    PositionInspector.tsx
    CandidateInspector.tsx
    ManualTradeFlow.tsx
  intelligence/
    IntelligenceShell.tsx
    SnapshotView.tsx
    LearningView.tsx
    RecordView.tsx
  operations/
    OperationsLedger.tsx
    EventRow.tsx
    HealthPanel.tsx
  commands/
    PortfolioMenu.tsx
    AnalyzeModeMenu.tsx
    EmergencyActions.tsx
  settings/
    PortfolioSettings.tsx
    ConfigDiff.tsx
  lifecycle/
    PortfolioManagement.tsx
```

Existing Phase 3 `desk/FocusTile.tsx` may be decomposed into the new portfolio structure, but its approved visible state and copy must not regress.

### 9.2 Shared data client

- Add required typed functions to `control-room/lib/api.ts` by delegating to the existing `dashboard/src/lib/api.ts`.
- Do not duplicate fetch/error handling.
- Add Control Room hooks with stable query keys under the `["cr", ...]` namespace.
- Mutations invalidate the minimum complete set of dependent queries.
- Prefer existing backend routes. A new backend route requires a documented contract gap and tests.

### 9.3 State

Use route state for:

- active primary view;
- portfolio workspace;
- intelligence section;
- operations scope;
- selected ticker when deep-linked.

Use local component/store state for:

- unsaved form input;
- expanded ledger rows;
- pending confirmation steps;
- ephemeral hover and focus state.

Do not create a second global portfolio-analysis store inside Control Room. Continue to bind analysis status to server progress/slot truth.

## 10. Implementation Stages

### Stage 4.1 — Router, shells, and parity harness

- Extend `control-room/router.ts` and its tests.
- Add workspace and drawer shells.
- Add a development-only parity checklist page or test fixture, not a production nav item.
- Record every classic capability and its Control Room reachability in an automated/static manifest.

Exit criteria:

- All new routes parse, navigate, refresh, and back/forward correctly.
- No new mutation is wired.

### Stage 4.2 — Fleet Briefing and bulk operations

- Build Fleet Briefing landing, Performance, Exposure, and Learning sections.
- Bind aggregate/digest, DNA cluster, and model-comparison data.
- Add Update All, Scan All, and Analyze All progress/result handling under Portfolio Management.
- Ensure proposal batches flow only to the existing Decision Dock and Trade Review.

Exit criteria:

- The classic Daily Digest, cross-portfolio analytics, model comparison, and bulk-operation capabilities are reachable without adding primary navigation.

### Stage 4.3 — Positions and Inspector

- Make Focus position rows interactive.
- Add full-list handling.
- Build Position/Candidate Inspector.
- Integrate company info, chart, rationale, risk, and record.
- Add responsive drawer behavior and keyboard/focus tests.

Exit criteria:

- Every held position can be inspected without leaving Control Room.
- No classic component needs to mount.

### Stage 4.4 — Watchlist, History, and Journal completion

- Build Watchlist workspace and Candidate Inspector.
- Build History performance/trade timeline.
- Add journal deep links and decision links.

Exit criteria:

- Classic Portfolio, Watchlist, History, and Journal capabilities are reachable.

### Stage 4.5 — Portfolio Intelligence

- Build Snapshot, Learning, and Record sections.
- Reuse existing typed contracts and extract presentation logic where appropriate.
- Add explicit tests proving Control Room has no Ask GScott route, label, component import, or chat API call.

Exit criteria:

- Performance, Risk, Factors, DNA, Lineage, Trades, and Decisions are reachable.
- Ask GScott is absent.

### Stage 4.6 — Operations Ledger

- Merge system events, transactions, logs, and health.
- Add scope/stream filters, row expansion, source-specific failure states, and deep links.
- Replace any Phase 3 ribbon link that should open fuller operational context.

Exit criteria:

- Classic Activity and Logs capabilities are reachable in one honest surface.

### Stage 4.7 — Commands, Manual Trade, Settings, and Emergency

- Add portfolio command surface.
- Add Analyze mode selector and route-to-Observatory behavior.
- Add Update/Scan progress and invalidation.
- Add Manual Buy/Sell review-confirm flows.
- Add Settings with diff-before-save.
- Add isolated Emergency Close.

Exit criteria:

- Every classic operator mutation is available with equal or stronger safety.

### Stage 4.8 — Portfolio Management

- Adapt Hiring Desk and lifecycle tools to the Fleet-level Control Room surface.
- Preserve incubation and execution-lock semantics.
- Add destructive-action confirmations and refresh behavior.

Exit criteria:

- Every supported lifecycle action is reachable and honestly represented.

### Stage 4.9 — Cutover audit

- Run the capability manifest against the classic and Control Room surfaces.
- Full backend, frontend unit/component, lint, typecheck, and build verification.
- Visual QA at every required viewport, including the user's active iPad extended-display setup.
- Verify classic still works.
- Verify main/live data was not mutated.
- Produce a cutover report with remaining gaps and screenshots.
- Stop before commit/merge/cutover for operator review.

## 11. Testing Contract

### Unit

- Route parsing/generation and backward-compatible aliases.
- Fleet aggregate/range mapping and bulk-operation result accounting.
- Intelligence section mapping.
- Operations event normalization and sorting.
- Performance calculations including zero-baseline cases.
- Manual-trade estimate and validation helpers.
- Config diff generation.
- Capability manifest contains every approved item and excludes Ask GScott.

### Component

- Position selection → Inspector → close/back focus restoration.
- Watchlist candidate versus held-position behavior.
- History loading/empty/error/partial-data states.
- Intelligence Snapshot/Learning/Record navigation.
- No GScott label or chat composer in Control Room.
- Operations source-specific errors do not blank successful sources.
- Mutation confirmation steps and disabled states.
- Compact/iPad inspector and table behavior.

### Backend/integration

- Reuse existing route tests wherever contracts are unchanged.
- Add tests only for genuine new routes or contract extensions.
- Manual trading, close-all, config, lifecycle, and analysis tests must use temporary data directories.
- No test may call real market mutation paths or alter the main `data/`.

### End-to-end

For each active portfolio:

1. Fleet → Briefing → Performance, Exposure, Learning.
2. Fleet → Portfolio Management; exercise bulk operations against isolated fixtures only.
3. Fleet → Portfolio.
4. Positions → Position Inspector.
5. Watchlist → Candidate Inspector.
6. History → trade → decision trace.
7. Journal → version navigation.
8. Intelligence → Snapshot, Learning, Record.
9. Operations filtered to portfolio.
10. Analyze mode selection → Observatory, using non-mutating fixtures only.
11. Pending fixture → Trade Review.
12. All mutation flows visually exercised only against isolated worktree fixtures.

## 12. Capability-Parity Acceptance Checklist

Phase 4 is not complete until all statements are true:

- [ ] Fleet remains visually and functionally intact.
- [ ] Daily Digest totals, range performance, portfolio comparison, movers, and since-yesterday recap are reachable through Fleet Briefing.
- [ ] Cross-portfolio performance, exposure, DNA, and model-comparison views are reachable.
- [ ] Update All, Scan All, Analyze All, and New Portfolio are reachable from Portfolio Management.
- [ ] Every portfolio and every held position can be inspected.
- [ ] Watchlist candidates are fully inspectable.
- [ ] Performance and historical trades are reachable.
- [ ] Journal history is reachable.
- [ ] Current risk and performance summary are reachable.
- [ ] Factors, DNA, and Lineage are reachable.
- [ ] Trades and Decisions are reachable.
- [ ] Ask GScott is absent from Control Room.
- [ ] Activity, logs, events, and health are reachable through Operations Ledger.
- [ ] Update Prices and Scan are reachable.
- [ ] Full, Buys Only, and Sells Only Analyze modes are reachable.
- [ ] Manual Buy and Manual Sell are reachable and clearly operator-initiated.
- [ ] Portfolio Settings are reachable with diff-before-save.
- [ ] Emergency Close is reachable but isolated and confirmed.
- [ ] Portfolio create/incubate/fork/lifecycle/recapitalize/rename/retire capabilities are reachable.
- [ ] Trade Review remains the only proposal-decision and Execute surface.
- [ ] No demo or fabricated data appears on normal routes.
- [ ] Classic remains available and unchanged during QA.
- [ ] Supported viewports have no page-level clipping or unreachable controls.
- [ ] Reduced-motion and keyboard/focus behavior pass.
- [ ] Full verification is green.
- [ ] Main/live portfolio data is untouched.

## 13. Cutover and Deletion Policy

Phase 4 implementation does not delete classic code.

After parity is approved:

1. Switch the default UI from classic to Control Room in a separate, reviewable change.
2. Keep `?ui=classic` for a defined burn-in period.
3. Observe real operator use and repair gaps.
4. Only then propose deletion of obsolete classic presentation components.

Likely later deletions, subject to separate approval:

- classic Actions presentation;
- classic Activity slide-over;
- standalone CompanyInfoModal;
- duplicate classic tab plumbing;
- AuditChat and chat-only API endpoints, if no non-Control-Room consumer remains;
- theme-toggle UI.

Trading, journal, decision, lineage, performance, risk, learning, lifecycle, and operational data contracts are not deleted merely because their classic presentation is retired.

## 14. Honest Bottom Line

Phase 3 successfully established the Control Room's identity and its most important supervisory workflow, but it is not a complete replacement for MCR. Phase 4 should preserve almost all existing capability while radically reducing the number of competing surfaces. The correct move is consolidation, not feature cutting: one Portfolio workspace, one Intelligence workspace, one Operations Ledger, one Trade Review, contextual inspection, and deliberately isolated mutations. Ask GScott is the sole approved functional omission from the new interface.
