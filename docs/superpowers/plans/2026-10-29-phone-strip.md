# Phone layout ("The Strip") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Control Room's phone experience (≤760px) with The Strip: one bottom bar, a sideways strip of Fleet plus desks, and bottom sheets for tasks. Desktop stays pixel-identical.

**Architecture:** A `useIsPhone()` media hook picks a phone shell in `index.tsx`. On a phone the shell renders `PhoneBar`, the sheet layer and swipe handling around the existing route views. Home and the desk positions page get phone components. Every other screen reuses its existing component, with phone-only CSS in `phone.css` and small, prop-gated markup changes. Data comes from the existing `lib/hooks.ts` queries, and actions call the same `crApi` mutations the desktop calls. There is no new backend.

**Tech Stack:** React 19, TypeScript, TanStack Query 5, Vite, Vitest, plain CSS (`phone.css`).

**Spec:** the approved mockup, version 6: https://claude.ai/artifact/FQDrKX7DrhUeUZMXAvFAnt. Its source is `mcr-phone.template.html` and its decisions are in `CONCEPT-HANDOVER.md`, both in the session notes folder `side-session-notes/local_cdc2b951-…/mobile-audit-2026-10-29/`. The audit of the current phone UI (`AUDIT.md`, 21 screenshots) is in the same folder.

## Global Constraints

- **Phone only.** Every visual change sits under `@media (max-width: 760px)` or behind `useIsPhone()`. At ≥761px the DOM and CSS must be unchanged.
- **Colours: the desktop scheme exactly.** Use the existing `control-room.css` tokens (`--ink`, `--ink-2`, `--ink-3`, `--green`, `--red`, `--signal`). Words and headings use `var(--sans)` (Geist). Tickers and figures use `var(--mono)` (Monaspace Neon). Tickers are white. Violet (`--signal`) appears only on near-stop items and on PM-prose tickers (the existing `.pm-ticker`). Desk hues (`DESK_HUES`) appear only on Home sparklines.
- **No status dots.** The dot in the MCR mark stays. No coloured edges or left borders, no fat or split pills, no letter-spaced or all-caps labels, and no text below 13px. Alerts are quieter than the figures above them.
- **Labels match desktop word for word:** Fleet, Positions, Watchlist, History, Journal, Intelligence, Operations, Settings, Trade Review, Status, Update all, Analyze.
- **Analyze is untouched.** The observatory (`.cr-obs`, `observatory/*`) is not changed. The phone shell hides `PhoneBar` on `view: "observatory"`.
- **Every action stays reachable.** The inventory is in `AUDIT.md` under "Actions that MUST stay reachable".
- **Trade Review keeps its real rules:** every line decided, a Reject needs a reason, and Execute arms only when every line is decided and the accepted set is feasible (`review/state.ts`). The mockup's simplified flow is not the spec for this.
- **The roster is derived, never hard-coded.** The strip order is the order `usePortfolios()` returns.
- **No `0.0%` on a closed market.** On a phone, hide day-move figures when `session_status` is not `regular`.
- **Git:** commit straight to main, staging exact paths only. Never stash, reset, clean or switch branches. Leave `data/` alone. Pushing is not deploying: a release is a separate step Greg approves.

## Review Focus

1. **A desk with zero positions,** such as a fresh hire or Stranger after exits. Home's row and the desk page must show "No holdings" and not crash on a nearest-stop of `null`. Add the test in Task 5.
2. **A change of roster while a page is open:** a desk paused, retired or added. Swiping must use the live roster, and a route to a desk that is gone falls back to Fleet. Add the test in Task 2.
3. **Horizontal gestures inside content:** the chart scrub, a sheet drag, a text selection, or the wide ledger table in `Table` mode. None of these may trigger a desk swipe. Add the test in Task 3.
4. **The phone width crossing 760px while the app is open,** for example rotating to landscape. The shell must switch cleanly without losing route state. Add the test in Task 1.
5. **A Trade Review with sells and buys, or a failed feasibility check.** The existing lock and fund-cut states must still show, in the footer. Add the test in Task 7.

---

## File Structure

New folder `src/control-room/phone/`, one responsibility per file:

| File | Responsibility |
|---|---|
| `phone/useIsPhone.ts` | `useIsPhone(): boolean` from `matchMedia("(max-width: 760px)")`, live on change |
| `phone/places.ts` | Pure: the strip roster and its neighbours, keeping the section (`placesOf`, `neighbourPath`) |
| `phone/swipe.ts` | Pure: `swipeDecision`; plus `useStripSwipe(ref, onCommit)` |
| `phone/PhoneShell.tsx` | Wraps the route view: content host, `PhoneBar`, sheet layer and swipe |
| `phone/PhoneBar.tsx` | Place label (opens the Navigator), `Trade Review N` when pending, ⋯ |
| `phone/Sheet.tsx` | Bottom sheet primitive: scrim, grabber, drag-down dismiss, back closes |
| `phone/sheets/NavigatorSheet.tsx` | Fleet, desks (value and return), then the current desk's sections |
| `phone/sheets/DeskActionsSheet.tsx` | Analyze (mode list), Update prices, Scan, Manual buy, Manual sell, Settings, Emergency actions |
| `phone/sheets/FleetActionsSheet.tsx` | Update all, Scan all, Analyze all, New portfolio, Registry, Fleet operations, Status, Sound |
| `phone/sheets/StatusSheet.tsx` | The same data as `StatusButton`'s panel (`useIntegrity()`), as rows |
| `phone/PhoneTop.tsx` | Top row: `McrMark` (link to Fleet) and the market and status line (opens Status) |
| `phone/PhoneHome.tsx` | Phone Home: headline, stats, needs lines, desk table, then the chart |
| `phone/PhoneDesk.tsx` | Phone desk positions page: header, needs line, holdings, latest PM lines, links |
| `phone/RangeBar.tsx` | Shared-scale stop-to-target bar (−15% to +30%), plus pure `rangeGeometry` |
| `phone/__tests__/*.test.ts(x)` | Tests for each of the above |
| `commands/usePortfolioCommandActions.ts` | The update, scan and analyze handlers lifted out of `PortfolioCommands`, so desktop and phone share them |

Modify: `index.tsx`, `phone.css`, `commands/PortfolioCommands.tsx`, `chrome/StatusButton.tsx` (lift its panel body), `review/ReviewView.tsx` and `review/ProposalRow.tsx` (prop-gated phone markup), `desk/JournalPane.tsx`, and `intelligence/IntelligenceShell.tsx` (one stacked page on a phone).

---

### Task 1: Phone detection and shell mount

**Files:**
- Create: `phone/useIsPhone.ts`, `phone/PhoneShell.tsx` (renders `children` plus an empty bar slot for now), `phone/__tests__/useIsPhone.test.tsx`
- Modify: `index.tsx`. When `useIsPhone()` is true and `route.view !== "observatory"`, render `<PhoneShell route={route}>{routeView}</PhoneShell>` in place of `Topbar` plus `BottomStrip`. Keep `CrErrorBoundary` and `BulkOperationsProvider` around both branches.

**Interfaces:**
- Produces: `useIsPhone(): boolean` and `PhoneShell({ route, children }: { route: CrRoute; children: ReactNode })`

- [ ] **Step 1:** Write the test `useIsPhone follows matchMedia changes`. Mock `matchMedia` returning `matches:false`; render the hook and expect `false`. Fire a `change` with `matches:true` and expect `true`. Unmount and expect the listener removed.
- [ ] **Step 2:** Run `npm test -- src/control-room/phone/__tests__/useIsPhone.test.tsx`. Expect FAIL (module missing).
- [ ] **Step 3:** Implement with `useSyncExternalStore` over `matchMedia("(max-width: 760px)")`.
- [ ] **Step 4:** Run the test again. Expect PASS.
- [ ] **Step 5:** Desktop guard. Before the change, with `dashboard-harness` at 1280×900, save `document.querySelector('.cr-root').outerHTML.length` and a screenshot for `#/`, `#/portfolio/max` and `?review=1#/review/max`. After the change, the length is identical and the screenshots match.
- [ ] **Step 6:** Run `npm run lint && npm run build`. Then commit `phone/useIsPhone.ts`, `phone/PhoneShell.tsx`, the test and `index.tsx` with the message "Mount a phone shell below 760px".

### Task 2: Strip roster and neighbours

**Files:** Create `phone/places.ts` and `phone/__tests__/places.test.ts`.

**Interfaces:**
- Produces:
  - `type Place = { id: "fleet" } | { id: string; name: string }`
  - `placesOf(portfolios: { id: string; name: string }[]): Place[]`, with Fleet first
  - `neighbourPath(route: CrRoute, dir: -1 | 1, places: Place[]): string | null`. It keeps `workspace` (positions, watchlist or history) and the `journal` and `intelligence` panels. Other panels drop to positions. Fleet to desk lands on positions. It returns `null` at either end.

- [ ] **Step 1:** Write the tests.
  - `neighbourPath(journal route for max, 1, places)` equals `to.journal("asymmetric-catalyst-hunters")`.
  - From Fleet with dir `-1`, expect `null`.
  - From the last desk with dir `1`, expect `null`.
  - From `settings`, expect `to.desk(next)`.
  - **Review Focus 2:** when the route's desk is not in `places`, expect `to.fleet`.
- [ ] **Step 2:** Run them. Expect FAIL.
- [ ] **Step 3:** Implement, using `to.*` from `router.ts` for every path.
- [ ] **Step 4:** Run them. Expect PASS. Commit with "Derive the phone strip from the roster".

### Task 3: Swipe between places

**Files:** Create `phone/swipe.ts` and `phone/__tests__/swipe.test.ts`. Modify `phone/PhoneShell.tsx` to attach `useStripSwipe` to the content host.

**Interfaces:**
- Produces:
  - `swipeDecision(s: { dx: number; dy: number; width: number; vx: number; startedInNoSwipe: boolean }): -1 | 0 | 1`. It commits when the gesture is horizontally locked (|dx| > 1.2|dy| after 10px) and either |dx| > 25% of width or |vx| > 0.5 px/ms.
  - `useStripSwipe(ref: RefObject<HTMLElement>, onCommit: (dir: -1 | 1) => void): void`. The page follows the finger with a rubber band at the ends.

- [ ] **Step 1:** Write the tests:
  - 120px of 390 commits.
  - A 40px slow move does not commit.
  - A vertical-dominant move does not commit.
  - **Review Focus 3:** `startedInNoSwipe: true` never commits.
- [ ] **Step 2:** Run them and expect FAIL. Implement. Run them again and expect PASS.
- [ ] **Step 3:** In `useStripSwipe`, set `startedInNoSwipe` when the pointerdown target is inside any of: `[data-no-swipe]`, `.sheet`, `input`, `textarea`, `select`, or an element whose `scrollWidth > clientWidth`.
- [ ] **Step 4:** In `PhoneShell`, call `go(neighbourPath(route, dir, placesOf(portfolios)))` on commit. Check in the browser at 390×844 that MAX's journal swipes to Asymmetric Catalyst's journal and that a vertical scroll never swipes.
- [ ] **Step 5:** Commit with "Swipe between Fleet and desks on a phone".

### Task 4: Bottom bar, sheets and the MCR top row

**Files:** Create `phone/PhoneBar.tsx`, `phone/Sheet.tsx`, `phone/PhoneTop.tsx`, `phone/sheets/*.tsx` and `commands/usePortfolioCommandActions.ts`. Modify `commands/PortfolioCommands.tsx` to use that hook (desktop behaviour unchanged), `chrome/StatusButton.tsx` (export `StatusRows` from its panel body), and `phone.css`.

**Interfaces:**
- Produces:
  - `usePortfolioCommandActions(pid: string, portfolioName: string): { updatePrices(): void; scan(): void; launchAnalysis(mode: AnalysisMode): void; analyzing: boolean; scanning: boolean; updating: boolean }`, moved verbatim from `PortfolioCommands`
  - `Sheet({ open, onClose, tall, children }: { open: boolean; onClose(): void; tall?: boolean; children: ReactNode })`
  - `PhoneBar({ route, onOpen }: { route: CrRoute; onOpen(sheet: "nav" | "actions"): void })`
  - `StatusRows(): JSX.Element`

- [ ] **Step 1: The bar** is 56px plus the bottom safe area, with a hairline on top and the page background.
  - **Left:** a label button with the place name in `--ink` 600 17px, the section in `--ink-3`, and a chevron. It opens the Navigator.
  - **Right:** `Trade Review N` only when `useObligations()` has a `pending_batch`. N is the total across the fleet, and tapping it goes to `to.review(pid)` for the first pending desk. Then a 44px ⋯ button that opens the Actions sheet for Fleet or the desk.
  - Hide the bar on `observatory`, on `settings`, and on `manual`. Those two screens keep their own sticky review bars as the only bar.
- [ ] **Step 2: Sheets.**
  - The scrim closes them, and dragging the grabber 90px down closes them.
  - Opening one pushes `history.pushState({sheet})`, and `popstate` closes it.
  - Focus moves into the sheet and returns to the opener on close.
- [ ] **Step 3: Action rows** use `usePortfolioCommandActions`.
  - Analyze opens a second list (Full, Buys only, Sells only) that calls `launchAnalysis(mode)`. That is the same path into the Observatory as desktop.
  - Manual buy and Manual sell go to `to.manualTrade`, Settings to `to.settings`, and Emergency actions to `to.emergency`, which stays last with a 22px gap and `--red` text.
  - The Fleet sheet calls `requestUpdateAll` and the `BulkOperations` requests for scan and analyze, which open their existing Prepare confirms. It routes to `to.fleetManage` for New portfolio and Registry, and includes `SoundControl` as a row.
- [ ] **Step 4: Top row.** `McrMark` links to Fleet. On the right, "Market closed · 4 of 5 scans healthy ›" comes from `MarketState` and `useIntegrity()` and opens Status. It scrolls with the page.
- [ ] **Step 5: Hide the old chrome.** In `phone.css`, hide `.workspace-nav`, `.bottomstrip`, `.topbar` and the floating `.dock` on a phone.
- [ ] **Step 6: Reachability check.** At 390×844 in the harness, walk the full inventory in `AUDIT.md`. Every action must be reachable in 3 taps or fewer from any desk page. Record the path for each in the commit body.
- [ ] **Step 7:** Run `npm test`, `npm run lint`, `npm run build`, and the desktop guard from Task 1 Step 5. Commit with "Phone bar, Navigator, actions and Status sheets".

### Task 5: Phone Home

**Files:** Create `phone/PhoneHome.tsx` and `phone/__tests__/PhoneHome.test.tsx`. Modify `index.tsx` so the Fleet route renders `PhoneHome` on a phone, and `phone.css`.

**Interfaces:**
- Consumes: `useOverview`, `useDigest`, `useObligations`, `useStatusVector`, `deskSignal`, `DESK_HUES`, and `Spark`/`DualLine` (from `lib/spark.tsx`)

- [ ] **Step 1:** Write the tests, rendering with mocked hooks from the snapshot shapes:
  - Five desk rows appear in roster order, each with name, `$5.69M`, `+13.8%`, and the vs-S&P figure.
  - "Trade Review" text appears when a `pending_batch` exists.
  - When `session_status !== "regular"`, no `0.0%` text appears.
  - **Review Focus 1:** a desk with `positions: []` renders "No holdings" with no nearest-stop phrase.
- [ ] **Step 2:** Run the tests and expect FAIL. Build the page in the mockup's order: `PhoneTop`, the label and 36px mono headline, three stats, needs lines (quiet 15px, below the figures), the desk table (4 columns; line 2 is a 64×18 sparkline in `DESK_HUES` plus "N held · nearest stop TICKER x%"), then the chart with 3M, YTD and All as text toggles, then a Fleet operations link. Run again and expect PASS.
- [ ] **Step 3:** At 390×844, check that all five desk rows end above the bar (bottom ≤ 787px), nothing overflows, and the console is clean. Run the desktop guard. Commit with "Phone Home: one-screen fleet table".

### Task 6: Phone desk page

**Files:** Create `phone/PhoneDesk.tsx`, `phone/RangeBar.tsx` and `phone/__tests__/RangeBar.test.ts`. Modify `portfolio/PortfolioWorkspace.tsx` so the positions workspace with no panel renders `PhoneDesk` on a phone, and `phone.css`.

**Interfaces:**
- Produces: `rangeGeometry(stopPct: number, targetPct: number, entryPct: number | null): { stopX: number; nowX: number; targetX: number; entryX: number | null }` on a 0–1 scale over a domain of −15% to +30%, clamped.

- [ ] **Step 1:** Write the tests:
  - `rangeGeometry(-15, 30, null)` gives stopX 0, targetX 1 and nowX 1/3.
  - Values beyond the domain clamp.
  - A stop under 3% flags near (`isNear(-2.9) === true`).
- [ ] **Step 2:** Run and expect FAIL. Implement. Run again and expect PASS.
- [ ] **Step 3:** Build the page.
  - **Header:** desk name in 22px white, value in 29px mono, then one line with last session, since start, S&P and cash.
  - **Needs line:** "N proposed buys are waiting for your review", shown when pending.
  - **Holdings:** sorted by `stop_distance_pct` ascending. Line 1 is the ticker (mono 600, white, or `--signal` when near), value and return. Line 2 is the `RangeBar` with the stop distance, target distance and days held.
  - **Table toggle:** switches to the existing ledger table, marked `data-no-swipe`.
  - **Latest from the PM:** the first sentence of `useJournal` content, then "Read the journal".
  - **Equity vs S&P chart.**
  - **More in DESK:** link rows to Journal, Watchlist, History, Intelligence, Operations and Settings.
- [ ] **Step 4:** Tapping a holding opens the existing `PositionInspector` inside a tall `Sheet`, and its tabs become one scroll on a phone (`phone.css`). Check at 390×844 that the first holding's top is at 400px or less, and run the desktop guard. Commit with "Phone desk page with shared-scale holdings".

### Task 7: Trade Review on a phone

**Files:** Modify `review/ReviewView.tsx`, `review/ProposalRow.tsx` and `phone.css`. Test: `review/__tests__/phone.test.tsx`.

**Interfaces:**
- Consumes: `reviewReducer`, `ReviewDerived` and `FeasibilityDetails`, all unchanged

- [ ] **Step 1:** Write the tests, rendering `ReviewView` with the phone flag:
  - The desk hero is absent.
  - The state chips are replaced by one `select` labelled "Showing".
  - Each row shows "Approve" and "Reject" as labelled buttons, plus a state line reading "Undecided".
  - Rejecting still shows the reason chips.
  - **Review Focus 5:** a slot with a sell and a failed preview shows "Execution locked" in the footer.
- [ ] **Step 2:** Run and expect FAIL.
- [ ] **Step 3: Phone row layout.** Pass `phone` from `useIsPhone()` into `ProposalRow`.
  - **Line 1:** verb and ticker on the left, dollar amount on the right.
  - **Line 2:** shares at price, and percent of desk.
  - **Line 3:** a `RangeBar` from the proposal's stop and target, with the ratio.
  - **"Why ›":** expands the rationale.
  - **Controls:** a state word, then Approve and Reject as 44px text buttons 12px apart. Tapping the selected one clears it.
- [ ] **Step 4: Footer.** The sticky footer is one 64px line: decided count and cash after on the left, and the existing Arm and Execute control on the right. The feasibility detail expands upward.
- [ ] **Step 5:** Run and expect PASS. Run the existing `review/__tests__` unchanged; they must pass. Check `?review=1#/review/max` at 390×844: six or more rows are visible with the footer. Commit with "Trade Review rows and footer on a phone".

### Task 8: Journal and the remaining screens

**Files:** Modify `desk/JournalPane.tsx`, `intelligence/IntelligenceShell.tsx` and `phone.css`. Test: `phone/__tests__/remaining.test.tsx`.

- [ ] **Step 1:** Write the tests:
  - **Journal on a phone:** the PM prose node comes before the ledger stamp in DOM order, the stamp and execution record sit inside one `details` labelled "Ledger record and trace", and the pager reads "Session 46 · 47 of 47".
  - **Intelligence on a phone:** Snapshot, Learning and Record headings all render on one page.
- [ ] **Step 2:** Run and expect FAIL. Implement the phone branches. Run again and expect PASS.
- [ ] **Step 3: CSS only, inside the phone media query.**
  - **Watchlist, History and Operations:** hide the eyebrow, title and explanatory paragraph, and the stat-box grids. Show the existing one-line summary in their place; where none exists, add one `<p className="phone-summary">`.
  - **Chips:** convert scope and filter chips into one `select` "Showing".
  - **Learning:** the factor table reflows to stacked rows so nothing clips.
  - **Record:** the nested scroll box becomes page scroll.
- [ ] **Step 4:** At 390×844, check every screen in the mockup index: no horizontal overflow, no text under 13px, a clean console. Run the desktop guard. Commit with "Phone journal, intelligence and list screens".

### Task 9: Release readiness

- [ ] **Step 1:** Run the full dashboard checks: `npm test`, `npm run lint` (no new problems beyond the known React-Compiler backlog) and `npm run build`.
- [ ] **Step 2:** Run the desktop guard on every route listed in Task 1 Step 5, plus `#/operations`, `#/fleet/manage` and `#/portfolio/max/journal`.
- [ ] **Step 3:** Update `PROJECT_STATE.md` with a dated line noting that the phone layout was replaced by The Strip, not yet deployed.
- [ ] **Step 4:** Commit and push main. Ask Greg whether to release; deploying is his call.

---

## Decisions for Greg before Task 1

1. **The `Trade Review N` button in the bar:** fleet total, which goes to the first desk with proposals (planned), or only the desk you're on?
2. **Execute rules:** the real flow stays (every line decided, a Reject needs a reason, then Arm and Execute). The mockup showed a simpler flow. Is keeping the real flow right?
3. **Settings and Manual trade:** their own sticky review bar replaces the bottom bar while you're on them (planned), instead of the bar changing into that review bar.
