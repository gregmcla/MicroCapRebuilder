# Dashboard inventory: report

**The file was not written.** This session runs in read-only mode, which forbids creating any file, so nothing exists at `/Users/gregmclaughlin/Library/Application Support/Claude/side-session-notes/local_cdc2b951-18f0-43db-99e6-85117356f0ba/dashboard-inventory-2026-11-06.md`. The full inventory is below, written so you can save it to that path unchanged. Nothing in the repo was changed, and no secrets or env values are included.

**How far this was checked:**
- Everything comes from reading code. Nothing was run in a browser, and the API on :8001 wasn't reachable, so findings 1 and 2 below are not confirmed live.
- I read every TSX screen and its helpers.
- I read `fieldModel.ts` and `MarketDepth.tsx` only in part.
- I did not read `cast.ts`; I found no non-test importer of it.
- I did not read the CSS in full, only the phone hide rules and some breakpoints.

## The 15 things most likely to be overlooked from screenshots

1. **Toasts never render.** `toast.*` pushes to a store, but no `<Toaster>` is mounted anywhere (`lib/toastStore.ts:2` still says "mounted once in App", and App is deleted). So "Prices updated", "Scan started", "Couldn't load data" and "Action failed" are all invisible. A failed desk Update or a failed Analyze launch shows the user nothing. The new design should decide whether to restore this.
2. **Pending-trade counts look broken.** The backend's `batch` has `counts` and `sells_fund_buys` (`scripts/fleet_status.py:429-435`). The frontend reads `batch.total`, `buys` and `sells` (`lib/types.ts:37-44`), and only the test fixtures have that shape. Expected results: "has new trades waiting", "Review  trades" with a blank count, and "Trade Review NaN" in the phone bar.
3. **Chrome shows only two market states.** "Market open" or "Market closed" (`chrome/MarketState.tsx:18`), so pre-market and after-hours read as closed. Trade Review alone distinguishes them, and execution is allowed at every hour unless the overview call fails.
4. **Trade Review is a protocol.** Every line starts undecided. A reject without a reason chip doesn't count as decided. Any decision change disarms. Arm needs a fresh engine preview. Infeasible batches replace the Arm row with fix buttons.
5. **Decisions autosave to the server** (600ms debounce, flushed on unmount, keyed to `trace_id`). A failed save only logs to the console.
6. **Trade Review has eight result outcomes:** FILLED, PARTIALLY_FILLED, EXECUTION_DROPPED, RETRYABLE, FAILED, blocked, 409 conflict, and fallback batch. Each has its own wording and next links.
7. **A desk can hold one batch per mode** (full, buys_only, sells_only), and `?mode=` selects the slot. Home and phone review links drop the mode, so a buys-only batch opened from there appears to land on "NO PENDING TRADES" (`HomeLanes.tsx:42,350`, `PhoneHome.tsx:118`, `PhoneDesk.tsx:119`, `PhoneBar.tsx:29`).
8. **Paused and retired desks disappear** from Home, the Fleet menu, the phone strip, bulk runs and overview. They exist only in Manage's Registry, and its "Open Portfolio →" reaches "UNKNOWN PORTFOLIO — {id}".
9. **Three typed confirmations differ.** Emergency Close is 2 steps, name plus checkbox. Delete Portfolio is exact match with no trim. Clear Memory is 3 steps. Meanwhile top-bar Update all, desk Scan, Analyze and Update, and Generate briefing fire with no confirmation, and the same bulk Update on phone or via Manage's Prepare does confirm.
10. **The Analyze screen has its own controls:** a stage timeline you can click, event stepping, Replay, thinking playback, a Current-to-Proposed scrubber, a Securities browser, ticker cards, Focus view, a motion pause and follow-output scrolling.
11. **Polling is deliberate:** 500ms for live progress, 750ms across the completion boundary, 5s, 10s, 15s, 30s, 60s and 5min elsewhere. A standalone Scan or Update has no percent progress; only the bulk count and the Analyze scoring bar do.
12. **Single-key shortcuts exist on desk routes:** J, I, O, /, and Esc. They have no modifier check, so Cmd+J, Cmd+I and Cmd+O are captured too. Esc walks back through drawers in a set order.
13. **The phone is a separate app below 760px:** bottom place bar, Go to, ⋯ action sheets, Status sheet, swipe between desks that keeps your section, and Back closing sheets. The Analyze route alone keeps desktop chrome.
14. **Sound has four modes**, stored in localStorage with default FULL. Sounds are synthesized, unlock only on a user gesture, and include per-stage Analyze cues. The Commands drawer plays Update and Scan cues; the same desk-page buttons do not.
15. **Dev-only surfaces can be mistaken for product:** the Trade Review state gallery (`?state=`), the "DEV PREVIEW" banner, `#/__parity` and the DEV SANDBOX badge. Unused-looking pieces are also easy to misread: `DeskTile` is dead except `Statusline`, and the parity ledger still lists a "Fleet → Briefing" that no longer exists.

---

# Dashboard inventory, 2026-11-06

Repo at `1d33beec2`, with an uncommitted working tree. File references are relative to `/Users/gregmclaughlin/MicroCapRebuilder/dashboard/src/control-room/` unless a path says otherwise. API paths include `/api`.

## 0. Global behaviour

**Routes** (`router.ts:105-194`, hash-based, reload-safe):
- `#/fleet`, `#/fleet/manage`. Old `#/fleet/briefing/...` links land on Home (`:118`).
- `#/portfolio/{id}`, with `/watchlist`, `/history`, `?position=TICKER`
- `/journal?version=`
- `/intelligence/{snapshot|learning|record}?ticker=&trace=`
- `/commands`, `/manual?side=&ticker=`, `/settings`, `/emergency`
- `#/operations[/{id}]`
- `#/observatory/{id}?phase=&mode=&launch=`
- `#/review/{id}?state=&mode=`
- `#/__parity`
- Legacy aliases `#/desk/...` and `#/authorize/...` still parse. Unknown routes go to Fleet.

**Shell:**
- `index.tsx:147-157`: phone (at or below 760px) and not Analyze gets `PhoneShell`; otherwise Topbar + page + BottomStrip.
- Manage and Operations render as drawers over Fleet Home (`index.tsx:80-96`).
- Render crash boundary shows "Render error", the message, and "Try again" (`index.tsx:57-71`). `dashboard/CLAUDE.md` requires keeping it.

**Request defaults** (`dashboard/src/main.tsx:26-52`):
- `retry: 1`, `staleTime: 10s`, no refetch on window focus.
- Non-silent query failures go to toast "Couldn't load data"; mutation failures go to toast "Action failed". The toasts never render (see item 1 above).
- All requests send header `X-MCR-Operator-Request: 1` (`dashboard/src/lib/api.ts:96-120`).

**Polling** (`lib/hooks.ts` unless noted):

| Interval | What |
|---|---|
| 500ms while live and running or awaiting launch, else 5s | `analyze/progress` (`:351-365`) |
| 750ms | `analyze/pending`, across the completion boundary (`observatory/ObservatoryView.tsx:82-87`) |
| 1s | run clock (`DecisionField.tsx:81`); top-bar clock, off under reduced motion (`Topbar.tsx:38-44`) |
| 3s, 9-minute limit | bulk Scan status per desk (`BulkOperationsContext.tsx:86-94`) |
| 5s | `fleet/status-vector`, `fleet/obligations`, `scan/status` |
| 10s | `analyze/pending` |
| 15s | `system/events` |
| 30s | `portfolios/overview`, `state` |
| 60s | `market/indices`, `system/operator-health`, `system/fleet-health` |
| 5min | `equity-curve`; `equity-intraday` only on 1D (`DeskChart.tsx:15-27`) |

Stale-time only, no polling:
- 5s: operator decisions.
- 30s: all portfolios.
- 45s: digest.
- 60s: journal, decisions/recent, latest-call, risk, warnings, performance, lineage, chart, quote, system logs.
- 5min: factor-efficacy, watchlist, trace, ticker info, rationale, DNA, trade-reviews.
- Infinite: pm-models.
- 0: config.

`usePortfolioCommandActions` runs on every desktop desk page, so each one polls progress (full mode only) and scan status.

**Formatting:** minus sign is U+2212; compact `$1.00M`, `$12.3K`; `age()` gives `m:ss` or `3h 12m` (`lib/format.ts`). A position is "hot" when under 3% from its stop AND losing (`lib/derive.ts:18-22`).

## 1. Chrome

### Topbar (`chrome/Topbar.tsx`), desktop and the Analyze route
- **Actions:**
  - MCR mark links to Fleet (`:85`).
  - Crumb with the focused desk's name links to the desk (`:89`).
  - MainNav.
  - Update all.
  - Sound button (`:60-72`) cycles OFF → CONTROLS → ANALYZE → FULL.
- **Data:** desk name from `GET /api/portfolios/overview`; ET clock `HH:MM:SS` from local time.
- **Sound tooltips** (`dashboard/src/lib/sounds.ts:74-79`):
  - "All interface sound is muted."
  - "Consequential controls only; Analyze remains silent."
  - "Observatory and analysis stages only; controls remain silent."
  - "Consequential controls and the full Analyze soundscape."

### MainNav (`chrome/MainNav.tsx`), one component for top bar and bottom strip
- **Fleet** menu (`FleetMenu.tsx`): "All portfolios" plus each in-rotation desk with name, compact equity and today's %. Closes on Esc or an outside click.
- **Manage** follows context:
  - In a desk it opens that desk's Commands, or returns to the desk (`:46-52`).
  - Otherwise it toggles fleet Manage (`:54-60`).
  - Tooltips: `{desk}: analyze, scan, update prices, manual trades, settings, emergency actions`; "Portfolio Management: hire, fork, pause and run desks in bulk".
- **Operations** toggles (`:62-68`). Tooltip: "Operations: jobs, runs and the ledger of what the system did".
- **Trade Review** (`:69-76`):
  - Target is the focused desk, else the first pending desk, else the first active desk, else Fleet.
  - Carries the mode from the route or the batch.
  - Count badge shows the number of pending batches. aria-label: "{n} pending".
- **Bulk beacon** (`:77-85`): `{Update All|Scan All|Analyze All} · done/total · n failed`. Links to Manage and stays until dismissed there.

### Update all (`chrome/UpdateAllButton.tsx`, `chrome/updateAll.ts`)
- One click, no confirmation. Calls `POST /api/{pid}/state/fetch` per in-rotation desk, in order.
- Labels: "Update all"; while running "Updating" + `n/m`.
- Disabled while any bulk job runs or there are no desks.
- Tooltips:
  - "Updating every desk: n/m"
  - "Wait for {job} to finish"
  - "No desks in rotation"
  - "Refresh prices and book snapshots for all N desks"

### BottomStrip (`chrome/BottomStrip.tsx`)
- Market state; S&P and RUT with % change; VIX from `GET /api/market/indices`; Regime from the first overview desk that has one, uppercased.
- Benchmarks are hidden until loaded.
- Also holds the Status button and a second MainNav, which is the tab bar in the Analyze route's phone layout.

### MarketState (`chrome/MarketState.tsx:14-18`)
"Market open" only for `session_status === regular_hours`; every other state says "Market closed". Tooltip adds ET time.

### Status button and panel (`chrome/StatusButton.tsx`, `chrome/useIntegrity.ts`)
- Closed: worst LED plus the labels of non-ok lights, or "Status ✓". Tooltip: "Quotes, scan, portfolios and ledgers".
- Open: a dialog of all four lights. Closes on Esc, outside click, or window resize.
- Sources: `GET /api/fleet/status-vector`, `GET /api/fleet/obligations`.

| Light | OK wording | Problem label | Problem detail |
|---|---|---|---|
| Quotes | "QUOTES ✓" / "Every desk is pricing live." | "QUOTES ⚠" | `{desk}: {headline}` |
| Scan | "SCAN ✓" / "All N active desks scanned clean." | "SCAN n✓ m⚠" | `{desk}: {text}` |
| Portfolios | "PORTFOLIOS ✓" / "No desk reports a fault." | "PORTFOLIOS ⚠" (fault LED) | `{desk}: {texts}` |
| Ledgers | "LEDGERS ✓" / "No divergence found after the last fill; mcr verify reconciles the books on demand." | "LEDGERS ⚠" (fault LED) | `{desk}: {headline} — {detail}` |

### Backend wording these surfaces show (`scripts/fleet_status.py`)

**Desk exceptions (`:289-350`):**
- "⚠ AI BYPASSED — MECHANICAL FALLBACK"
- "⚠ LEDGER DIVERGENCE — RECONCILE THE BOOKS"
- "⚠ {n} SELL BLOCKED ON PRICE CHECK"
- "⚠ CAPITAL PRESERVATION UNREADABLE — RULES SKIPPED"
- "⚠ SCAN DEGRADED · board/universe"
- "⚠ OVER CAP n>cap · REDUCE-ONLY"
- "{n} POSITION(S) USING STALE PRICES"
- "INCUBATING — CANNOT EXECUTE" (info level)

**Desk LED (`:363-372`):**
- Off when out of rotation.
- Fault on fallback or ledger divergence.
- Warn on any non-info exception.
- Info when incubating.
- Otherwise ok.
- Only the oldest pending desk in the fleet gets `pulse` (`:382-389`).

**Obligation headline / detail (`:416-531`):**

| Kind | Headline | Detail |
|---|---|---|
| Pending batch | "{NAME} · n proposed trades — undecided" | "s sells fund b buys · v validator-rejected" |
| Running | "ANALYSIS RUNNING" | "mode m · stage s" |
| AI bypassed | "AI BYPASSED — MECHANICAL FALLBACK" | "Buys were dropped; only stop-loss sells ran. Fix the AI path." |
| Ledger | "LEDGER DIVERGENCE AFTER A FILL" | "Books need manual reconciliation: …" |
| Blocked sell | "n SELL BLOCKED ON PRICE CHECK" | "Handle manually if protective: …" |
| Preservation | "CAPITAL PRESERVATION STATUS UNREADABLE" | "No buy halt, size cut or stop tightening applied: …" |
| Degraded scan | "SCAN DEGRADED · b/u" | reasons, or "scan degraded" |
| Frozen quotes | "n POSITION(S) USING STALE PRICES" | "tickers · longest failed refresh streak: n" |
| Over cap | "OVER CAP n>cap" | "REDUCE-ONLY until the book is back under its cap" |

Pending batches are excluded for desks that can't execute, so incubating batches never appear here (`:410`).

### ContextDrawer (`shell/ContextDrawer.tsx`), used by all drawers
- Eyebrow, title, meta, "Close ×".
- Focus moves to Close on open and returns on close.
- Esc goes to `backHref`.
- Plays `drawerOpen` and `drawerClose`.
- `aria-modal="false"`.

## 2. Fleet Home, desktop (`fleet/FleetView.tsx`, `FleetHomeSummary.tsx`, `HomeLanes.tsx`, `homeModel.ts`, `useFleetHeadline.ts`)

**Desk set:** overview minus retired and paused, in registry order. Each desk keeps an identity hue by slot, shared with its desk page (`homeModel.ts:144`).

**Data:**
- Net P&L all time (`overview.total_all_time_pnl`) (`HomeLanes.tsx:130`).
- YTD %, computed client-side from every desk's `GET /api/{pid}/equity-curve`; hidden until all load (`homeModel.ts:59-79`). Tooltip: "Since Jan 1, or since MCR began in its first year".
- Session P&L and %: Today while open, else the last weekday session from snapshots (`useFleetHeadline.ts:32-40`).
- Cash and "% of book". Desktop Home shows no total-equity figure; phone does.
- Fleet chart from `GET /api/digest?range=`: Book and S&P lines, a 100 baseline, a close marker, and a note "since {date}, deposits excluded". Holidays aren't modeled, so dates can drift a day (`homeModel.ts:146`).

**Next move, in priority order (`:38-85`):**
1. "{desk} has N trades waiting for you" / "Review and commit" → review
2. "{desk} is analyzing now" / "Watch" → Analyze
3. "{ticker} in {desk} is x% above|below its stop, ±$" / "Open desk" → desk
4. "Nothing needs you"

**Desk cards (`:253-364`):**
- The whole card opens the desk, except when clicking inner links or after selecting text.
- Glass tilt on mouse only (`lib/glassPointer.ts`).
- Shows: name, all-time pill (tooltip "All-time return"), equity, day or last session P&L and %, all-time curve (needs 3 or more sessions, else "Since {date}").
- Then either "Review N trades" or a signal line (`deskSignal`, `homeModel.ts:95-121`): "Analyzing now", the problem headline, or "{t} x% from stop" / "{t} x% below stop". The "{n|Trades} to review" signal exists but the card replaces it with the Review link.
- Book grid, largest first, at most 6 tiles, with the last showing "+N more". Each tile has ticker, today, overall %, a tint by overall return, and a hot edge. Tooltip holds value, share of desk, overall, today and stop distance. Empty: "No positions".
- Footer: "N position(s) · x% invested".

**Actions:**
- Range 3M, YTD or All (default All; `:185-189`).
- Rail "Earlier desks" and "More desks" (`:394-403`), shown only when scrollable; shift-wheel and trackpad also work.

**States:**
- "Loading the fleet curve…"
- "The fleet curve is unavailable." (`:194`)
- The chart needs more than 2 points.

## 3. Desk page (`portfolio/PortfolioWorkspace.tsx`, `WorkspaceNav.tsx`, `desk/*`)

### WorkspaceNav
- "Portfolio workspace" label. Links: Positions, Watchlist, History, Commands, Settings, Journal, Intelligence, Operations (`WorkspaceNav.tsx:12-63`).
- Commands tooltip: "Analyze, scan, update prices, manual trades, emergency actions".

### Keyboard (`PortfolioWorkspace.tsx:34-70`)
- J, I, O and / open Journal, Intelligence, Operations and Commands.
- Esc from Journal goes to the desk.
- Esc with no panel or inspector: Positions goes to Fleet, Watchlist or History goes to Positions.
- Ignored while focus is in an input, textarea, select or contentEditable.
- No modifier check.
- Active behind open drawers.
- `DeskFocusView`'s own key map is switched off (`keyboardNavigation={false}`).

### Focus view (`desk/DeskFocusView.tsx`, `FocusTile.tsx`)
- **Loading and unknown:** "LOADING THE BOOK…", "UNKNOWN PORTFOLIO — {id}" (`DeskFocusView.tsx:83`).
- **Header data:**
  - Desk code `D-01`, name.
  - PM model and "N trades" (count of `state.transactions`).
  - Equity, All-time, Open P&L, Today ($ · %).
- **DNA block** (`DnaBlock.tsx`): "Portfolio DNA", fold with "Show all" / "Show less" only when clipped; "No DNA recorded for this desk."
- **Desk chart** (`DeskChart.tsx`):
  - Ranges 1D, 1W, 1M (default), 3M, YTD, All.
  - Sources: `GET /api/{pid}/equity-curve`; `GET /api/{pid}/equity-intraday` on 1D.
  - Daily P&L is chained so deposits aren't return (`deskChartModel.ts`).
  - States: "Loading…"; "No intraday prices for the latest session yet."; "Not enough history for this range yet."; note "Current holdings priced through the session."
- **Statusline:** backend exception text, or "All nominal ✓" (`fleet/DeskTile.tsx:31-36`).
- **Holdings header:** count, Cash $ and %, Scan / Analyze / Update, and a Ledger/Cards switcher (default Cards, not persisted).
- **Actions (`desk/DeskActions.tsx`):**
  - Scan: `POST /api/{pid}/scan`. Shows "Scanning…". Disabled while running.
  - Analyze: `POST /api/{pid}/analyze?force=true`, then goes straight to Analyze. Shows "Analyzing…". Disabled while running.
  - Update: `POST /api/{pid}/state/fetch`. Shows "Updating…".
  - No confirmation and no inline error. Results go to the unrendered toasts.
- **Holding card (`FocusTile.tsx:49-113`):**
  - Ticker, return %, value, open $, today.
  - Today cell falls back to FAILED, NO QUOTE, STALE or UNAVAILABLE.
  - Range bar with stop, entry, target and now. Tooltip has all prices.
  - Foot: "x% to stop", "x% below stop" or "No stop"; "Nd".
- **Ledger rows (`:252-298`):**
  - Whole row is a link; Enter or Space opens.
  - Columns: Pos, Value, Day / quote, P&L%, Stop, Held. Marks: ⚠ hot, ⧗ stale.
- **Empty book:** "No positions — incubating; the PM researches but cannot execute". This wording shows for any desk with an empty book, including active ones (`:304`, `:322`).
- **Side panel:**
  - "Closest to stop · ⚠ loser", top 5. Danger here uses 6.5%, unlike the 3% hot rule (`:333`). Empty: "no stops armed".
  - Fold "Factor verdicts — Nd": non-neutral top 3 with IC, plus "n others · NEUTRAL", from `GET /api/{pid}/factor-efficacy`. Hidden when none.
  - Fold "Last cycle · HH:MM": proposed → approved, Vetoed by you, Trace, from `GET /api/{pid}/decisions/recent`.
  - "Open journal — Reading view (J)".
- **Sources:** `GET /api/{pid}/state`, overview, status-vector.

### Decision Dock (`dock/DockQueue.tsx`)
- Shown on desk, watchlist and history, collapsed by default; a 44px rail with a count. Hidden on phone (`phone.css:485`).
- Not on Home. On the desk page it's replaced by the Journal when that's open.
- Actions: open, "Collapse", item links, "OPEN THE ANALYZE SCREEN →", "OPEN TRADE REVIEW — DECIDE EACH →".
- Data: first 4 obligations; the batch from `GET /api/{pid}/analyze/pending`; live stages from `analyze/progress`.
- Wording:
  - "N OPEN · ANALYSIS RUNNING"
  - "Nothing awaits you" / "no pending batches, no degraded scans, no frozen quotes"
  - "{name} — live cycle", "BACKEND EVENTS"
  - "Waiting for the backend's first progress event."
  - "When validation completes, {name}'s proposed trades land here as an undecided batch…"
  - "{name} asks: {thesis or 's sells fund b buys.'} Every proposed trade starts undecided."
  - "Sells — executed first"; "Buys — funded by the sells"
  - "Full reasoning, validator record and feasibility math live in Trade Review. Only your commit executes."
  - "Proposed trades land here when an analysis completes. Nothing is awaiting review right now — the fleet is nominal or its exceptions are listed above."

### Journal (`desk/JournalPane.tsx`), source `GET /api/portfolios/{pid}/journal`
- **Actions:**
  - "Decision trace · {id}"
  - "Back to dock (Esc)"
  - "Version deep link" / "Latest deep link"
  - "← Older", "Newer →", "Latest"
  - Session scrubber over the last 60 versions (each a link)
  - Retry
- **Display:**
  - "{desk} — Journal, session N"
  - "Claims verified against the ledger ✓"
  - Source, time, outcome
  - Legend: PM-authored prose, Machine stamp, Execution record
  - Stamps and execution records render as labeled bands (`lib/journalHtml.ts`).
- **Reading mode:** dims the page via a body class (`DeskFocusView.tsx:69-75`).
- **States:**
  - "Loading the journal…"
  - "Journal unavailable" + Retry
  - "Journal version not found" / "The requested version identifier is not in the current append-only history." / "Open latest"
  - "No journal yet — the PM writes entry #1 at its first cycle."
- **Phone variant (`:78-138`):** prose first, fold "Ledger record and trace", "Link to this session", pager "‹ Session n", "n of N", "Session n ›", "Latest ›", "checked against the ledger", "No journal yet. The PM writes the first entry at its first cycle."

## 4. Position Inspector (`portfolio/position-inspector/PositionInspector.tsx`), route `?position=`

Mast: company name ("Reading company record…" / "Company name unavailable"), price or "QUOTE —", P&L or "NOT HELD". Tabs are position, chart, thesis, risk, company, record, actions, with Arrow, Home and End keys and roving tabindex (`:666-684`).

- **position** (`GET /api/{pid}/state`):
  - Quote strip: "Quote current at book timestamp", "Stale quote · n failed refresh(es)", "Quote refresh failed", "Current quote unavailable" (`derive.ts:67-86`). Plus "Book read {date}".
  - Price, Shares, Average cost, Market value, Unrealized P&L, Day move, Total-equity allocation, Invested-book concentration, Held, Entered.
- **chart** (`GET /api/market/chart/{ticker}?range=`):
  - Ranges 1D, 5D, 1M (default), 3M, YTD, ALL.
  - Candles up to 140 points, always a close line, SMA 20 and 50, ENTRY / TARGET / STOP lines (`PositionPriceChart.tsx`).
  - "Through {time}", "N priced intervals".
  - Empty: "No priced intervals were returned for this ticker and range. The chart is intentionally blank."
- **thesis** (`state.position_rationales` or `GET /api/{pid}/position/{t}/rationale`):
  - Reasoning, PM decision, Confidence, Quant record, Regime, Mandate fit + DNA quote, top factors, latest entry and sell context.
  - Empty: "No structured position rationale is recorded for this holding. This is an unavailable source, not a neutral thesis."
- **risk** (`GET /api/{pid}/risk`, `GET /api/{pid}/warnings`):
  - Operative stop ("Not armed"), Stop type, Distance (red under 6.5%), Target ("Not set"), score, level, narrative.
  - Warnings are filtered by ticker text.
  - "Risk distances may not reflect a live quote."
  - "No ticker-specific warnings in the current warning contract."
- **company** (`GET /api/{pid}/position/{t}/info`):
  - Description, "Visit company website ↗", Sector, Industry, Market cap, Employees, Trailing and Forward P/E, 52-week high and low, Analyst target and rating, Beta.
  - Float always reads "Not provided by current contract" (`:495`).
- **record** (`state.transactions`, `GET /api/{pid}/decisions/by_ticker/{t}`, `GET /api/{pid}/lineage/{t}/summary`):
  - First 10 transactions, 8 traces (links open Record but don't pass the trace), First seen, First bought, Last traded, Closed trades, Realized P&L, Status, "Open full lineage →".
- **actions:** "Manual Sell" or a disabled "Position not held"; "Manual Buy / Add" or "Manual Buy". "No trade executes directly from this inspector."

**Source states:** "Reading {source}…" and "{source} unavailable" + Retry (`:89-119`). Stale copy: "Candidate-specific evidence arrives with the Watchlist workspace in Stage 4.4." (`:177-178`).

## 5. Watchlist (`portfolio/watchlist/WatchlistView.tsx`, `CandidateInspector.tsx`)

**Data:** `GET /api/{pid}/watchlist`, `GET /api/{pid}/scan/status`, `GET /api/{pid}/state`.

- **Status badge:** "Scan running", "Scan failed", "No scan recorded", "Watchlist stale" (over 24h, `derive.ts:18`), "Freshness unknown", "Watchlist current", with date and age, or "Last-completed time unavailable".
- **Facts:** Board, Held on board, Evaluated, Discovered, Active after scan ("Not in last status").
- **Sort:** rank, delta, ticker.
- **Table:** Rank, Ticker (+HELD), Score, Δ score, Sector, Discovery source, Added, Heat, Evidence ("Open to fetch quote + issuer evidence").
- **States:**
  - "Scan status unavailable" + Retry
  - "Last scan failed"
  - "Watchlist source unavailable" + "Retry watchlist"
  - "Reading scored candidates…"
  - "Scan is running; no current candidates are loaded."
  - "The completed scan returned no current candidates."
  - "No scan has populated this watchlist."
  - "This state is preserved as returned; no candidates are synthesized."

**Candidate Inspector:**
- Opens when the ticker isn't held; a held ticker from the watchlist opens the Position Inspector instead (`PortfolioWorkspace.tsx:140-157`).
- Meta reads "Stage 4.4 · not a PM proposal".
- Mast: "Reading candidate record…", "QUOTE —", "% VS PREV CLOSE", "MOVE UNAVAILABLE".
- Tabs: candidate, chart (5D to ALL), company, action. No arrow-key handling.
- Fetches `GET /api/{pid}/quote/{t}` only when opened.
- Shows #rank, blended and raw score, Score change, Sector, Added, Social heat and rank, notes, Price, Previous close, Available cash, Suggested shares.
- "Received {time}; the endpoint supplies no market timestamp."
- "{t} is not on the current board. It may have been removed since this deep link was created."
- Action: "Manual Buy".

## 6. History (`portfolio/history/HistoryView.tsx`)

**Data:** `GET /api/{pid}/state`, `GET /api/{pid}/performance`, `GET /api/{pid}/trade-reviews`.

**Actions:** ranges 1M, 3M (default), YTD, ALL (these filter the curve only); trade links to the inspector; fold "Decision context"; "Open decision record →"; Retry, "Retry analytics", "Retry trades".

**Display:**
- Starting capital, Current equity, Total return, Peak equity + date, Max drawdown, Sharpe, Benchmark return, Alpha; each can read "Unavailable".
- Curve: "Indexed to 100 · N recorded sessions · no interpolation"; "Benchmark history incomplete".
- Attribution narrative.
- Completed trades: ticker, exit date, days held, P&L, exit reason, Entry / Exit / Review text.
- Raw snapshots: Date, Equity, Cash, Positions, Day P&L, Day %. `/state` carries only the last 30 sessions (`lib/api.ts:32`).

**States:**
- "Portfolio state unavailable"
- "No multi-session history exists for {range}."
- "Analytics source unavailable; snapshot history remains live"
- "Reading performance analytics…"
- "No attribution narrative is available for this portfolio."
- "Completed-trade source unavailable"
- "Reading completed trades…"
- "No completed trades are recorded yet."
- "Reading book snapshots…"
- "No historical snapshots are recorded."

## 7. Commands (`commands/PortfolioCommands.tsx`, `usePortfolioCommandActions.ts`)

**Actions:**
- **"Full Analyze"** ("Analysis running…", disabled while running) and **"Mode ▾"** menu (`:77-114`):
  - Full: "Evaluate the held book and new opportunities."
  - Buys Only: "Propose buys with current cash; no sell decisions."
  - Sells Only: "Evaluate held positions; no new buys."
  - Calls `POST /api/{pid}/analyze[?mode=]&force=true`.
  - The hash changes to `#/observatory/{pid}?phase=launching&mode=&launch={ms}` before the response arrives (`:85-86`). On failure: `analyzeError` sound, the unrendered toast "{Mode} Analyze failed", back to Commands.
- **"Update Prices"** ("Updating…"): `POST /api/{pid}/state/fetch`. Plays `update`.
- **"Start Scan"** ("Scanning…"): `POST /api/{pid}/scan`. Plays `scan`.
- **Links:** Manual Trade, Settings, Portfolio Lifecycle (Fleet →), "Open Emergency Actions →".

**Data and wording:**
- Chips: READY / RUNNING; FETCHING / BOOK; RUNNING / ERROR / BOARD.
- "Selected slot", "Server status" (idle default).
- "Current freshness", "Quote exceptions" (count of `state.price_failures`).
- "Last completed" ("not recorded"), Status.
- "Updated with exceptions: {tickers}"; scan error text or "The scan did not complete."
- "Execute remains inside Trade Review, after proposal decisions and feasibility checks."
- A thrown Update error has no inline display here.

## 8. Manual Trade (`commands/ManualTradeFlow.tsx`)

Steps: 1 Input, 2 Review, 3 Receipt. Tabs: Manual Buy, Manual Sell; switching side resets the ticket (`:152-161`).

- **Ticker:** Buy has a text input (uppercased) with Enter or "Fetch quote". Sell has a dropdown "Select a held position" ("{t} · n shares").
- **Quote** (`GET /api/{pid}/quote/{t}`):
  - "Fetching current quote…"
  - "Quote unavailable — confirmation is blocked." + Retry
  - "A current quote is required before this ticket can advance."
  - Shows ticker, name, sector, price, "Ns old" / "Nm old" / "Freshness unavailable", time.
- **Fields:**
  - Shares, defaulting to the suggestion or held amount ("Risk-sized suggestion: n", "n held", "Ticker is not held").
  - Estimated notional.
  - Buy only: Stop loss % and Take profit % with "≈ $" or "Required".
- **Impact:** Cash now, Cost / Proceeds, Estimated cash after, Resulting position.
- **Validation:**
  - "Insufficient cash: this estimate exceeds available cash by $x."
  - "{t} is not held in this portfolio."
  - "Cannot sell n shares; only m are held."
  - "Enter a positive whole-share quantity and valid risk percentages."
- **Advance:** "Review is required before the ledger can change." "Review Manual Buy|Sell →".
- **Confirm:** "Back to ticket", "Confirm Manual Buy|Sell" ("Submitting…"). Calls `POST /api/{pid}/buy` or `POST /api/{pid}/sell/{t}` (body `{shares}` omitted when selling all, `:141`).
- **Receipt:** "Manual Buy complete" etc., Transaction ID, Filled, Notional, Fixed stop, Target, Cash after, or Shares remaining; "Inspect {t}", "Start another manual trade".

Origin notice: "Operator-initiated; not generated by the current PM proposal batch." No sounds in this flow.

## 9. Emergency Actions (`commands/EmergencyActions.tsx`)

- **Step 1 scope:** "{name} · N open position(s)", Environment (`Internal MCR portfolio ledger · {status} · execution enabled|locked`), Portfolio ID, Current equity, Positions value, position list.
  - "Loading the exact position scope…"
  - "No open positions are present. Emergency Close cannot be submitted."
  - "This action cannot be undone from this interface."
  - "Continue to explicit confirmation →"
- **Step 2:** "Type {name} exactly" (trimmed) AND the checkbox "I understand that every listed position will be removed…". "Back to scope"; "Close all N positions" ("Closing every position…"). Calls `POST /api/{pid}/close-all`.
- **Error:** "Emergency Close failed — no success is being inferred."
- **Result:** "N positions closed", Total proceeds, Recorded P&L, per-position receipts with transaction ID and RECORDED, "Open Operations Ledger →".
- **Sound:** `emergency` on both steps.

## 10. Settings (`settings/PortfolioSettings.tsx`, `settingsDraft.ts`, `riskControls.ts`)

**Sources:** `GET /api/portfolios/{pid}/config`, `GET /api/portfolios/pm-models`, `GET /api/portfolios/{pid}/dna/alignment`.

**Save:** `PUT /api/portfolios/{pid}/config`; a name change also calls `PUT /api/portfolios/{pid}/rename`.

**Fields:**
- **Desk:** Portfolio name (editable); Universe and Starting capital (read-only).
- **Mandate:** Strategy DNA.
- **Portfolio construction:**
  - Target allocation per trade (%)
  - Maximum position (%)
  - Maximum invested (%)
  - Maximum positions (blank = no limit; 999 reads as no limit; writes `enforce_max_positions` and `constraint_enforcement.max_positions`)
  - Maximum loss at stop (%) (also writes `max_loss_at_stop_source: explicit`)
- **Risk:** Default stop loss (%); Default take profit (%); Market Regime switch.
- **Risk controls (each off by default):** Sector limit switch + %; Top-3 limit switch + %; "Stop sales on crash days"; "Stop sales past the 2% price check".
- **Model:** PM model dropdown; writes `ai_model + ai_provider`; a desk's off-list model stays selectable.
- **Memory:** switch (`memory_enabled + journal_enabled`), plus Clear Memory.
- **Discovery:** Minimum and Maximum market cap ($M), Minimum average volume, Minimum and Maximum price.
- **Lifecycle:** link to Fleet management.

A field whose config value is missing or null doesn't render (`:614`).

**Flow:**
- "N unsaved change(s)" / "No unsaved changes" → "Review Changes →" → before/after diff with the exact config keys → "Back to settings" → "Confirm & Save Settings" ("Saving…", or "Confirm & Save (+n from DNA)").
- Saving "starts the existing background watchlist rescan".

**DNA proposal (`:402-459`):**
- Appears only when the DNA changed. "Propose Matching Settings" ("Reading the new DNA…") calls `POST /api/portfolios/{pid}/dna/proposal`.
- Per-change checkboxes. A manual edit wins: "You edited this field above; your value is kept."
- "The current settings already fit the new DNA."
- A later DNA edit invalidates the proposal.

**Other states:**
- "Loading current configuration…"
- "Configuration unavailable" + Retry
- "DNA and settings disagree" + warnings ("e.g. …")
- "Settings saved"
- "Server rejected this update"
- Validation:
  - "Enter a finite number."
  - "Minimum n."
  - "Maximum n."
  - "This value cannot be empty."
  - "Enter a whole number from 1 to 998, or leave blank for no limit."
  - "Choose a model from the list."
  - "The name cannot be empty."

No unsaved-changes guard: Esc discards the draft.

### Clear Memory (`settings/ClearMemory.tsx`, `clearMemoryPlan.ts`)
Sources: `GET /api/portfolios/{pid}/memory`, `POST /api/portfolios/{pid}/memory/clear`.

- **Closed:** "Clear Memory…", "Last cleared {date}.", "The PM doesn't see anything from before {date}."
- **Choose "What Should The PM Forget?":** checkboxes "The PM's Notes", "Lessons", "Older Trades, Rejections And Performance", with live counts. "Continue" needs at least one.
- **Confirm "Clear Memory On {name}?":** consequences, "Always kept: trades, positions, daily values, the evaluation record, Strategy DNA and settings.", "Nothing is deleted…", "Type {name} To Confirm". "Back"; "Clear Memory" ("Clearing…").
- **Done "Memory Cleared":** result lines, archive path, "Done".
- **Error:** "Memory Was Not Cleared".

## 11. Intelligence (`intelligence/*`), a drawer with tabs; on phone the three sections stack

**Snapshot** (`SnapshotView.tsx`, `GET /api/{pid}/intelligence-brief`):
- Strategy health score, grade, description; Risk control ("Higher score means stronger control"); Total return, days tracked, benchmark; Alpha, regime, Sharpe.
- Health assessment ("Pivot flagged" / "No pivot flag"), diagnosis, components, Working, Struggling.
- Current posture "LIVE AGGREGATE": Deployed, Cash, Top 3, Positions, Drawdown, Volatility.
- Positions near stop (links; "None identified by the current risk source"); "Open full performance history →".
- Risk components, Sector allocation, Warnings, Recommended actions "SOURCE-PRODUCED".
- States: "Reading the current performance and risk record…", "Portfolio intelligence unavailable" + "Retry source", "No active warnings were returned."

**Learning** (`LearningView.tsx`):
- Factor table: Factor, Verdict, IC mean, n, Win rate, P&L contribution, from `factor-efficacy` + brief. "Source pending", "Efficacy source unavailable · retry", "No efficacy timestamp supplied".
- DNA stated vs observed (`GET /api/{pid}/dna?window=all`): axis bars, drift (material at 25 or more), confidence, "Stated and observed behavior are closely aligned.", "DNA source unavailable · retry", "Reading DNA profile…".
- Lineage (`GET /api/{pid}/lineage/{t}?limit=200`, `/summary`): held-ticker nav, "{t} · CLOSED", events with trace links, "No position is available for lineage inspection.", "Reading {t} lineage…", "Lineage unavailable for {t} · retry".

**Lessons** (`LessonsPanel.tsx`, `lessons.ts`; `GET /api/portfolios/{pid}/lessons`, `POST .../lessons/{id}/decision`):
- "N Of M Reach The PM"; "Memory is off for this desk, so no lesson reaches the PM, approved or not."
- Status: Approved, Promoted, Approval Lapsed, Not Approved, Retired.
- Facts: "N Trades, x% Won", "Numbers Checked Against Trades" / "Numbers Not Checked", "Written Under An Earlier DNA", "The Model Suggests Retiring It", "From {date}".
- Buttons, no confirmation: Demote, Approve Again, Approve. Promoted and retired lessons have none.
- First 8, then "Show All N" / "Show Fewer".
- "Lessons could not be loaded."; "No lessons yet. The model writes them after trades on this desk."

**Record** (`RecordView.tsx`; `trade-reviews`, `decisions/recent`, `decisions/{trace}`):
- Filters: all / trades / decisions; Ticker; Date 30D, 90D (default), All; Outcome All, Gain, Loss, Approved, Modified, Vetoed.
- Date windows end at the latest record, not today: "Windows end at latest record · {date}".
- Gain and Loss hide all traces; Approved, Modified and Vetoed hide all trades (`derive.ts:123,153`).
- Trace detail: steps with durations and errors, final summary, execution rows with an ALL/BUY/SELL filter, "n proposal(s) dropped during execution validation.", "This analysis trace has no execution step attached.", "Close trace ×".
- Fold "Post-mortem": Worked, Failed, Recommendation.
- Counts: "n OF m".

Shell notes: "Claims remain separated by source; unavailable evidence stays unavailable.", "No generated advice or chat surface." Tab targets keep `ticker` and `trace`.

## 12. Operations (`operations/OperationsLedger.tsx`, `derive.ts`)

**Sources:** `GET /api/system/events?limit=60`, `GET /api/system/logs`, `GET /api/system/operator-health`, `GET /api/system/fleet-health`, `state` (desk scope).

**Actions:**
- Scope links Fleet / {pid}.
- Streams: ALL, TRADES, ANALYZE, EXECUTE, SCAN, BOOKS, MAINT, WARNINGS. WARNINGS means any non-ok row.
- Expanding rows: details, "Position · t", "Decision trace · id", raw meta JSON.
- "Generate briefing" ("Generating…"): `GET /api/system/narrative`. Paid-looking, on demand only, shown once per session cache: "Generation is never triggered by opening this read-only ledger."
- Retry per source.

**Health tiles:**
- Operator: ATTENTION / HEALTHY / UNAVAILABLE ("no maintenance completion supplied").
- Scan contract: "n/m HEALTHY" or the desk's status; "x% real-bar coverage" / "n degraded".
- Market data: status, reason, or "ingest health source missing".
- Working memory: "n PENDING", "n degraded finalizations", "journal health source missing".
- Visible rows.

**Ledger:** "NEWEST FIRST"; Time, Stream, Scope, Record, Source (event ledger, transaction ledger, pipeline log). "No records match this scope and stream."

**Side panel:**
- Fleet: Pipeline status "LAST 7 DAYS", job `ok/total`, "n restarts".
- Desk: Scan provenance, "n / m real bars", "n active candidates", reasons, warnings, "No scan-health record for this scope."
- Briefing: "{time} · cached|generated"; "Briefing unavailable. The underlying ledgers remain live."

Errors: "{Event ledger|Pipeline log|Operator health|Fleet scan health|Transaction ledger} unavailable".

## 13. Manage (`fleet/management/*`)

Local sections, not in the URL: Bulk Operations, New Portfolio, Registry & Lifecycle. Meta: "Live job · n/m", "Protected command surface", "Mandate → review → birth", "Full registry · protected mutations".

### Bulk (`PortfolioManagement.tsx`, `BulkOperationsContext.tsx`, `state.ts`)
- **Flow:** "Prepare" → inline confirm (with warning text) → "Cancel" / "Confirm {op}". Runs sequentially in registry order over in-rotation desks.
- **Ops:**
  - Update All: `POST state/fetch`, 30s client timeout, "Timed out waiting for the portfolio".
  - Scan All: `POST scan`, then status every 3s, 9-minute limit, "Scan did not reach a complete state".
  - Analyze All: `POST analyze?force=true`, no client timeout.
- **Progress:**
  - "Job in progress" / "Final result", n/m, current desk name, bar.
  - Rows: queued, running, succeeded, failed.
  - "Awaiting registry turn", "Server operation running".
  - "Prices and book snapshot updated", "n added · m active", "n proposed · review remains in Decision Dock".
  - Footer: n succeeded, n failed, x% complete. "Dismiss".
- **Idle:** "No bulk operation has been started in this Control Room session."
- **Scope:** the job lives in provider memory. It survives navigation, not reload.

### New Portfolio (`HirePortfolio.tsx`)
- **Fresh:** mandate → "Interview Mandate →" (`POST /api/portfolios/interview`) → review → "Confirm & Open Portfolio" (`POST /api/portfolios/birth`).
- **Fork:** "Review Fork →" → "Confirm & Fork Portfolio" (`POST /api/portfolios/{parent}/fork`). No PM model choice on fork.
- **Fields:**
  - Compose: mandate, parent, ID (auto-slugged), capital (default 50000), Incubate first (default on).
  - Review: Refined Strategy DNA, name, ID, Universe (microcap to allcap), capital, PM model, every interview parameter with its reasoning.
- **Working states:**
  - "Mandate interview in progress" / "The desk is reading the mandate"
  - "Atomic portfolio birth in progress" / "Opening the portfolio"
- **Errors:**
  - "Starting capital must be positive."
  - "Write the portfolio mandate before interview."
  - "Choose the parent portfolio."
  - "ID must be 1–64 characters using letters, numbers, dash, or underscore."
  - "That portfolio ID already exists."
  - "Choose a valid, unused portfolio ID before creation."
  - "Mandate interview failed"
  - "Portfolio creation failed — no success is being inferred."
- **Result:** "Portfolio opened", ID, Status, Universe, Lineage, Day zero, incubation sentence; "Open another portfolio", "Go to Portfolio →".

### Registry (`LifecycleRegistry.tsx`; `GET /api/portfolios?all=true`)
- **Status copy:**
  - active: "In rotation · execution eligible through Trade Review"
  - incubating: "In rotation · analyze and journal · execution locked"
  - paused: "Out of rotation · execution locked · resumable"
  - retired: "Persisted record · out of rotation · no supported restore"
- **Facts:** Starting capital, Current cash, Rotation, Execution, Aggregates, Created.
- **Buttons by status (`:246-274`):**
  - Promote (incubating), Pause (active), Resume (paused): `POST /api/portfolios/{id}/lifecycle`.
  - Fork, Rename (not retired): `PUT .../rename`.
  - Deposit, Withdraw (in rotation): `POST .../recapitalize`, signed amount, optional note.
  - "Delete…" (paused or retired only): `DELETE /api/portfolios/{id}`; "Type {name} exactly", exact match, "Delete permanently".
  - "Open Portfolio →".
- Each action has an inline before/after review and scrolls into view. Receipt with "Dismiss".
- **Errors:**
  - "Lifecycle action failed — no success is being inferred."
  - "Withdrawal exceeds available cash by $x."
  - "Enter a positive amount."
  - "Reading the full registry…"
  - "Registry unavailable" + Retry
  - "Select a portfolio from the registry."
- No Retire button, though the API supports it.

## 14. Analyze / Observatory (`observatory/*`), read-only: "never launches, approves, or executes"

**Sources:** `analyze/progress`, `analyze/pending`, `decisions/{trace}`, `decisions/recent`, `state`, `watchlist`, `system/fleet-health`, `position/{t}/info`, overview.

**Run identity (`ObservatoryView.tsx`, `runState.ts`):**
- Progress counts as this run only if `started_at` is at or after the click time.
- A pending packet counts only if its `trace_id` matches the completed run.
- With no launch param the route shows the latest recorded run.

**Header:**
- "← {name}", "{mode} Analyze".
- State chip: STOPPED, LIVE, STARTING, LOADING, RECORDED, FINALIZING, IDLE.
- "⤢ Focus view" / "↙ Exit focus" (hides chrome and makes it inert).
- Start time; "Elapsed" / "Duration" `m:ss`.

**Headline (`DecisionField.tsx:504-537`):** "Starting analysis", "Loading run evidence", "Analysis stopped", "Resolving the decision packet", "No recorded analysis", "PM analysis unavailable", "Hold decision recorded", "Decision ready for review", "Decision recorded", the event title, or "Following recorded PM output". Details include "Waiting for this run's first backend event." and "Start Analyze from portfolio commands to form a new decision."

**Stage events, title and detail (`progressStage.ts:35-163`), displayed in sentence case:**
- WATCHLIST READY ("… · x.xh old")
- DISCOVERY SCAN STARTED
- SCAN UNIVERSE ASSEMBLED
- PRICE HISTORY LOADED ("n / m tickers covered.")
- PRICE/VOLUME PREFILTER COMPLETE ("n → m survivors.")
- DISCOVERY SCORING COMPLETE
- DISCOVERY SCAN FAILED ("Analyze is continuing on the existing watchlist…")
- WATCHLIST REFRESHED
- BOOKS LOADED ("n positions · $x equity.")
- STOPS CHECKED ("n position(s) flagged.")
- PM CANDIDATE BOARD READY
- PM DELIBERATING
- PM RESPONSE RECEIVED ("Results remain hidden until completion.")
- ANALYSIS COMPLETE
- ANALYSIS FAILED
- Unknown events show their backend name.
- Recorded runs use trace labels instead (`fieldModel.ts`), such as "Market context loaded" and "Decision recorded".

**Live progress shown:**
- Universe (with "This run", "Latest scan" or "Awaiting scan"; "→ n prefiltered").
- Watchlist.
- Candidates, or "Scored n / m" with a real progress bar from `counters.scoring`.
- "Provider output: n chars", then "Validated / rejected".
- "Typical PM call m:ss–m:ss · n past calls · not an ETA".
- There is no percent or ETA for the run overall.
- `Data connection: {err}. Last received information remains visible.`

**Scene (`FieldScene.tsx`):**
- Clickable market names and holdings; "PM proposals · awaiting validation"; GATES line with × and ? marks; "PLAN" tag.
- Phase titles: "The starting point", "The field narrows", "Evidence in motion", "Conviction, tested", "The decision, in full"; "Analysis stopped"; "PM unavailable".
- "Ⅱ Pause / ▷ Resume spatial motion". Canvas respects reduced motion (`MarketDepth.tsx:80`).
- Empty: "Awaiting run", "No candidates reported", "No names reported".
- Layout shrinks under 700px wide (`fieldLayout.ts`).

**Below scene:**
- Current-to-Proposed range slider, with `projection.reason`.
- Otherwise: "Light paths follow names in provider output. Mentions do not imply proposals." etc.

**Timeline (`:100-187`):**
- Five stages (Book, Board, PM, Validate, Decision), clickable with times.
- ‹ ›, "n / N", "Replay events" / "Pause replay" (1.7s per event), "Return to live" / "Latest event".

**PM column (`PmColumn.tsx`):**
- **Titles:**
  - Starting, Finalizing, Loading
  - "What the PM will receive" / "What the PM received"
  - "The PM is thinking", "The PM's thinking", "Replaying the PM's thinking"
  - "Analysis stopped", "PM unavailable", "The PM held", "The PM's decision"
  - Security, Securities
- **Thinking:**
  - Tickers in prose are clickable.
  - Auto-follows new text unless you scroll up ("Follow output ↓").
  - "Provider summary of its reasoning · n characters received"
  - "Response characters are arriving; the provider has not sent summary text."
  - "Waiting for the provider's first output. Quiet stretches mean nothing new has arrived."
  - "No thinking text was stored for this run."
  - "Response received · validating n proposal(s)"
- **Decision:**
  - Thesis ("The PM's written thesis was not stored.").
  - "n trades proposed · m passed validation" with expandable rows, share of book, status (Validated, Modified, Rejected, Unverified), rationale, Validator, proposal ID, "Open {t}".
  - "No trades proposed. The book stays as it is."
  - Fold "What the PM is watching" (Watch, Wrong if).
  - Fold "Book after these trades" / "Current book".
  - Fold "How it got there" with "▷ Play the thinking through the field" and usage per attempt: tokens, cache, finish reason, model, duration, "Thinking-token split unavailable".
- **Ticker card:** held, run score, watchlist score, sector, company facts, website. "Company details are unavailable right now." + Retry.
- **Security browser:** Run candidates / Watchlist / Book, search "Find ticker or sector"; "No matching securities."
- **Foot:**
  - "Analysis in progress · no approval available"
  - "Waiting for a new run"
  - "Proposals only · nothing has traded in this analysis"
  - "Remaining packet · earlier fills may exist"
  - "Recorded analysis · execution details are in the trace"
  - "Recorded analysis · no execution is implied"
  - "Run stopped · the retained evidence stays here"
  - "Run data pending"
- **Links:** "Review and commit N trade(s)" / "Open Trade Review"; "Portfolio commands".

**Fallback** (`AnalysisFallbackNotice.tsx`): "PM analysis unavailable — fallback result", "The PM did not produce a valid plan.", "This is not a PM decision to hold."

**Esc order (`:241-246`):** card → browser → focus view.

## 15. Trade Review (`review/*`)

**Sources:** `analyze/pending?mode=`, `GET`/`POST analyze/decisions`, `POST execute/preview` (250ms debounce on approval changes), `POST execute`, `decisions/latest-call`, `decisions/{trace}` (fallback reason), state, overview, status-vector, obligations, factor-efficacy, decisions/recent.

**Layout:** desk tile on the left (desktop) plus a wide review panel. Phone shows the review only.

**Head:** "Trade Review — {name}", "n OF m DECIDED" / "NO PENDING TRADES", mode, "proposed HH:MM", "· pre-market | after hours | market closed", "· unavailable", or "· waiting m:ss".

**Rows (`ProposalRow.tsx`):**
- Desktop: ✓ Approve, — Undecided, ✕ Reject. Phone: Approve and Reject, and tapping the chosen one again clears it.
- Reject opens reason chips THESIS WEAK, SIZE, DATA DOUBT, TIMING, OTHER and an optional note. A reason is required.
- "why ▸" shows stop → target, proposal ID, reasoning ("No stored rationale for this line.").
- Tags "⚠ SIZE / CONSTRAINT LIMIT", "✕ FUNDING REMOVED". Phone also shows a range bar and risk ratio.

**Batch tools:**
- "Accept all N" / "All accepted ✓"; "expand all rationale" / "collapse all rationale".
- "Sells first — they fund the buys"; "Buys — funded by the sells you approve".
- "Validator-rejected, never reached you: … On record with stable IDs."
- PM's thesis block, shown only if `latest-call.trace_id` matches this batch.

**Footer:**
- "n/m decided", approval/reject bar, "n✓ m✕", "sells +$ · buys −$ · cash after $".
- Preview error: "Feasibility check unavailable — execution remains locked".
- Infeasible: "✕ Infeasible — execution cannot be armed", details (`FeasibilityDetails.tsx`: shortfall; "t: n shares requested; m permitted. Limit: …"), fixes "MARK {t} + {t} UNDECIDED" and "RE-APPROVE THE REJECTED SELL(S)", "This console never sends a batch the engine would have to shrink behind your back."
- Arm switch is disabled until all lines are decided, execution is open, the preview is fresh, and nothing is busy.
- Commit button wording:
  - "⏸ Execution unavailable"
  - "Decide all N to enable arming"
  - "Arm execution to enable commit"
  - "Commit execution — n · reject m"
  - "Committing…"
- Notes differ for open, off-session and unavailable.

**Market states (`:280-295`, `:457-478`):**
- Execution open and off-session: "Pre-market execution available", "After hours execution available" or "Market closed execution available", with fill-policy text. Sends `allow_closed: true`.
- `execution_window.allowed` false: "Execution unavailable — decide now, execute later". Today this happens only if the overview's window lookup throws ("Execution window is unavailable."; `api/routes/portfolios.py:582-588`).
- Backend message per session: `scripts/data_freshness.py:145-165`.

**Results:**
- `FAILED` "Execute failed — nothing was recorded"
- blocked "⏸ Execution blocked — {reason}"
- "Full — n of n executed"
- "Partial — n of m executed · k retained"
- "0 of m executed — every order reached a terminal drop"
- "0 of m executed — batch remains retryable"
- Fill line: `RECORDED · txn {id} · {quote source · session · age · time}`
- Drop line: "Retryable | Dropped · {where} — {reason}"
- "simulated fills … no brokerage order exists anywhere."
- "Slot: consumed · disposition X" / "Slot: retained · state RETRYABLE."
- Links: "VIEW THE UPDATED BOOK →", "NEW ANALYZE", "RETRY RETAINED PROPOSALS →" (reloads the page), "VIEW COMPLETED FILLS"
- 409: "SLOT CLAIMED ELSEWHERE", "409 — Execute conflict · nothing was double-executed", "The executed record is the portfolio's truth now"
- Retry banner: "Retryable execution batch · attempt n"
- Empty: "No proposed trades are pending for {name}. Run Analyze to produce a batch — proposals land here undecided, and nothing trades until you commit." Fallback variant: "No fallback trades are pending for {name}. Analyze must be started manually if you choose to retry the PM call."

**Dev only:** `?state=` chips LIVE, ALL DECIDED, INFEASIBLE, MARKET CLOSED, PARTIAL FILL, RETRYABLE ZERO-FILL, CONFLICT, FALLBACK (`:63-72`, `:378-390`), banner "DEV PREVIEW — simulated display state", and commit is a no-op (`:311`).

**Gaps worth checking:**
- The frontend never sends `expected_trace_id`, though `POST /execute` accepts it (`api/routes/analysis.py:249`).
- No incubating-specific state exists in this view. I did not check what the server returns if an incubating batch is committed.

## 16. Phone (`phone/*`), 760px and below; touch and pen only for swipe

- **PhoneBar:** place and section button opens "Go to"; "Trade Review {n}" when pending and not already there; ⋯. Hidden on Settings and Manual Trade (`barModel.ts:58`).
- **PhoneTop:** mark; "{Market open|closed} · All systems normal ›" or "{Quotes, Scan} need(s) a look ›", opens Status.
- **PhoneHome** (`PhoneHome.tsx`):
  - "Loading the fleet…"
  - Net P&L, all time
  - Year to date, Book, session
  - Needs list: running, batches, near-stop under 3%, problems
  - Desks table: Value, Return, vs S&P, 30-session spark, "n held" / "No holdings", "nearest stop {t} x%", "· n to review"
  - Book vs S&P with 3M, YTD, All
  - "Fleet operations"
- **PhoneDesk** (`PhoneDesk.tsx`):
  - Name, equity, summary line ("today" or "{Day} session", "since start", S&P, cash)
  - Needs: "Analyze is running", "n proposed trades are waiting for your review."
  - Holdings "Nearest stop first", Rows/Table toggle, shared −15% to +30% range bar (`rangeMath.ts`); "No holdings."
  - "Latest from the PM", "Read the journal"
  - Equity 30 sessions
  - "More in {name}": Journal, Watchlist, History, Intelligence, Operations, Settings
- **Sheets:** scrim tap, drag down over 90px, Esc, or phone Back close them (`Sheet.tsx`).
  - Go to: Fleet, desks with value and return, "In {desk}" sections.
  - Desk ⋯: Analyze… with three modes, Update prices, Scan, Manual buy, Manual sell, Settings, Emergency actions… (its text says "Halt the desk or close positions", but the screen only closes all).
  - Fleet ⋯: Update all, Scan all, Analyze all (all confirm first via Manage), New portfolio and Registry (both just open Manage on its Bulk section), Fleet operations, Status, Sound.
  - Status: Market line uses `execution_window.message`; plus the four lights.
- **Swipe** (`swipe.ts`, `places.ts`):
  - Moves along Fleet and desks, keeping journal, intelligence, operations, or workspace.
  - Task panels land on the next desk's positions.
  - Commits past 25% width or on a quick flick.
  - Blocked on charts, sheets, drawers, form fields, sideways-scrolling tables.
  - Review and Analyze aren't on the strip.
- **Phone hides:** dock, workspace nav, clock, watchlist facts, state chips, the blocker's explanation text (`phone.css:485`, `:658-661`, `:711`).

## 17. Cross-cutting summary

**Confirmations:**
- Typed: Emergency Close, Delete Portfolio, Clear Memory.
- Two-phase: Arm → Commit.
- Inline review: bulk Prepare, lifecycle, rename, capital, Settings, Manual Trade, New Portfolio.
- None: top-bar Update all, desk Scan, Analyze and Update (Analyze always `force=true`, skipping the 60s cache), Lesson decisions, Generate briefing, Propose Matching Settings.
- No `window.confirm`, `alert`, `prompt`, `beforeunload`, browser notifications or `document.title` changes anywhere.

**Alerts:** LEDs, one fleet-wide pulse flag, `role="alert"` banners and sounds. No push notifications or stop alarms. Toasts are unrendered.

**Persistence:**
- localStorage `gscott-sound-mode` (default full).
- sessionStorage `mcr-attention:{pid}:{mode}` (up to 160 captured mention beats, gives replay with observed timing; `useAttentionDirector.ts`).
- Server: operator decisions per `trace_id`; the pending slot survives reload.
- URL: position, ticker, trace, journal version, mode, launch, side.
- Lost on reload: armed state, execution result, bulk job, Manage section, chart ranges, holdings view, filters, sorts, dock state, form drafts.

**Sound cues in use:**
- Controls: modeChange, drawerOpen, drawerClose, controlClick, approve, reject, arm, disarm, commit, success, error, emergency, update, scan.
- Analyze: analyzeIgnition, book, market, pmBegin, pmBurst, decisionLock, analyzeComplete, analyzeError (stage cues only while live and at the latest event).
- Defined but not called from control-room: filters, factors, gravity, ticker, sellDecision, buyDecision, tick, geiger, flare, analyze, execute, scanComplete, milestone.
- Master gain 0.16, per-cue minimum gaps (`dashboard/src/lib/sounds.ts`).

**Reduced motion:** the Topbar clock stops, registry scrolling is instant, the canvas respects it (`MarketDepth.tsx:80`), plus CSS rules.

**Stale or dead code:**
- `DeskTile` default export (only `Statusline` is used), and with it compact exception text ("Stale prices · n", "Over cap · n/m"), "AWAITING FIRST SESSION", "ANALYZING — PM DELIBERATING".
- `lib/spark`.
- `useDnaCluster`, `useModelComparison`.
- `parity/capabilities.ts` still lists Briefing destinations.
- `to.parity` has no caller; `#/__parity` is reached by typing the URL, and outside dev it shows Fleet.

**Dev flags:** `VITE_MCR_SANDBOX=1` shows the "DEV SANDBOX" badge (`index.tsx:28`, `:141`), tooltip "Local sandbox: copied data, paid AI off unless enabled". `import.meta.env.DEV` enables review states and the parity page.

## 18. API routes the dashboard does not currently call

Line numbers are in `/Users/gregmclaughlin/MicroCapRebuilder/api/routes/` unless noted.

| Route | File:line | Note |
|---|---|---|
| `POST /api/portfolios` | portfolios.py:79 | Client method exists; create uses interview and birth |
| `POST /api/portfolios/random-dna` | portfolios.py:230 | Client method exists, unused |
| `POST /api/portfolios/suggest-config` | portfolios.py:272 | Client method exists, unused |
| `GET /api/portfolios/universes` | portfolios.py:569 | Universe list is hardcoded in `HirePortfolio.tsx:338` |
| `GET /api/system/pipeline-health` | system.py:51 | No client method |
| `GET /api/system/model-comparison` | system.py:447 | Hook exists, never used |
| `GET /api/dna/cluster` | dna.py:44 | Hook exists, never used |
| `GET /api/{pid}/dna/stated` | dna.py:36 | No client method |
| `GET /api/{pid}/state/refresh` | state.py:636 | Display-only, deliberately not the Update writer |
| `GET /api/{pid}/report` | performance.py:29 | Client method exists, unused |
| `GET /api/{pid}/learning` | performance.py:36 | Client method exists, unused |
| `GET /api/{pid}/intelligence-brief/audit` | intelligence.py:389 | Client method exists, unused |
| `POST /api/{pid}/intelligence-chat` | intelligence.py:445 | Deliberately excluded (`parity/capabilities.ts:103`) |
| `POST /api/{pid}/trade-reviews/{trade_id}/analyze` | trade_reviews.py:210 | Client method exists, unused |
| `GET /api/{pid}/decisions/by_proposal/{proposal_id}` | decisions.py:51 | Client method exists, unused |
| `GET /api/{pid}/decisions/diff` | decisions.py:63 | Client method exists, unused |
| `POST /api/{pid}/cache/invalidate` | cache.py:36 | No client method |
| `GET /api/{pid}/shadow-bench` | bench.py:14 | No client method |
| `GET /api/health` | api/main.py:76 | Outside `routes/` |
| `GET /api/hosted/quiescence` | api/main.py:81 | Outside `routes/` |

`discovery.global_router` is registered but has no routes.

**Called, but only partly used:**
- `POST /api/portfolios/{id}/lifecycle` action `retire`: no UI.
- `POST /api/{pid}/execute` field `expected_trace_id`: never sent.
- `GET /api/digest`:
  - Ranges 1W and 1M are never requested.
  - Only `book.curve` is read.
  - `book` totals, `portfolios`, `recap` and `vs_spy_*` are unused.
- `GET /api/portfolios/overview`, fields not read by any control-room file:
  - `top_movers`, `bottom_movers`, `all_positions`
  - `total_roic_pct`, `total_positions`, `total_unrealized_pnl`, `total_starting_capital`
  - `total_regular_session_pnl`, `total_extended_hours_pnl`
  - per-desk `regular_session_pnl`, `extended_hours_pnl`, `net_deposits`
- `POST /api/{pid}/execute/preview` fields `dependent_buys`, `constraint_source`, `cash_after`: typed but not read.
- `GET /api/{pid}/analyze/progress` field `orphaned`: not read.
- `GET /api/system/narrative` params `date`, `regenerate`: not sent.
- `GET /api/system/events` param `since`: not sent.