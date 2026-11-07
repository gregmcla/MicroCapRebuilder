# Liquid Metal: building the approved design into the real dashboard

Approved by Greg on 2026-11-06 after iterating on the prototype ("it all looks great... ready to actually build it").

Design reference: `docs/design/liquid-metal/prototype/` (source of the prototype; its data file holds real books and isn't committed).
Coverage reference: `docs/design/liquid-metal/dashboard-inventory.md` (every action, source and state in today's dashboard).

## What it is

The PM is a liquid mirror at the center of everything, and what it works with surrounds it. Three levels, same idea at each: a world on top, details below or in a window.

- **Home:** the PM and desk orbs fill the screen. Small Net P&L and Today in the bottom left, growing on hover to add Year To Date and Update All, Scan All, Analyze All, New Desk. Next Move as a small note in the bottom right. Scrolling reaches only Fleet (totals, every desk, lifecycle). No text on desk hover; the PM just reaches.
- **Operations window** (top bar, alerts button): System, Record, Desk Performance, Latest PM Calls.
- **Desk:** position orbs around the PM, left panel with equity, Today, chart, lenses (Size, Sector, Gain Or Loss, Stop), Analyze, Mode, Scan, Update; hover the number for the rest. Below, one sticky strip with one tab at a time: Book or Watchlist, Record, Health, The PM, Journal. Top bar: Book, Watchlist, Controls, Operations.
- **Controls and Settings window**; Manual Trade, Close Every Position, New Desk and bulk runs also open as windows. Settings groups collapse.
- **Position:** hero orb left; numbers, chart with ranges and crosshair, then scroll: Risk, PM Decision, Mandate Fit, Company, Decision Traces, Lineage, Transactions.
- **Analyze:** the PM reads the market, flags holdings, scores, reads, picks sells then buys, validator, plan ready. Clickable stages, Back, Pause, Skip, Securities.
- **Trade Review:** picks as orbs; hover an orb to Approve, Reject (with reason) or see Details; side panel for detail; validator-rejected trades as dim orbs.
- Clicking empty space goes back one level. Esc works everywhere. Sound has four modes, off by default.

## Rules for this build

1. **No behavior change to trading.** Same API calls, same confirmations, same protocol. The world is a new way to see and reach them. No trading-rule, ledger or learning changes.
2. **Classic stays until Greg retires it.** The new shell is opt-in behind a switch at each release until he chooses to flip the default. Classic stays one release after that. (v43 was rolled back within about 75 minutes because it replaced the desk page outright.)
3. **Every action gets a home before anything is removed.** The inventory is the checklist.
4. **Nothing deploys without Greg's go, one release at a time,** saying first what will look different. `git push` is not deploy. Deploy recipe and timing rules: `deploy/private-hosted/DEVELOPMENT.md`, the OVH memory note.
5. **Work happens on branch `liquid-metal-build`.** Preview on the Mac uses the read-only snapshot harness (`dashboard/test-harness/home-preview`), whose fetch shim refuses every non-GET. Never run state-changing paths locally.
6. **Honest states.** Real wording from the inventory for loading, empty, stale and failed. Never invent PM words. A failed source says so.
7. **Design rules:** no coloured accent edges, no status dots beside names (keep the logo dot and alert-pill dot), no tracked capitals or tiny text, Title Case labels, plain language, no ambient sound. Watch motion live in Chrome before calling it done.

## Architecture

- New folder `dashboard/src/control-room/world/`, mounted by `index.tsx` when the world switch is on. The existing hash routes stay, so links and deep links keep working, and the phone keeps `PhoneShell` until its own stage.
- `world/engine/`: imperative TypeScript, no React. WebGL2 shaders (PM mirror, arms, beads, glass), camera, director, overlay labels, hit targets. A plain `WorldScene` object with methods such as `setFleet`, `setDesk`, `enterDesk`, `exitDesk`, `openPosition`, `setLens`, `setScroll`, `playRun`, and callbacks for clicks and hovers. No API access.
- `world/model.ts`: pure adapters from API types to scene models, unit tested. Desk identity colors, sector colors, Next Move, signals, stop distances.
- `world/WorldApp.tsx` and `world/sections/*`, `world/windows/*`: React chrome that reads the existing hooks in `lib/hooks.ts` and calls the existing `crApi` mutations.
- **Reuse, don't rewrite, the logic:** `review/state.ts` and feasibility, `settings/settingsDraft.ts`, `riskControls.ts`, `dnaProposal.ts`, `clearMemoryPlan.ts`, `chrome/updateAll.ts`, `BulkOperationsContext`, `observatory/runState.ts`, `progressStage.ts`, `operations/derive.ts`, `intelligence/lessons.ts`, `portfolio/derive`. Only presentation is new.
- Market dots in Analyze: stand by real moves. The scored stage already has each candidate's move over five daily closes from scoring, so it sends them in the cast (`m5`). No new endpoint and no extra fetch. Runs recorded before this have no moves and keep score order.
- Sound: reuse `lib/sounds.ts` and its modes.
- Performance budget: 60 fps at 1440x900 on the Mac; the frame loop stops when the tab is hidden; polling intervals stay as they are.

## Stages

Each ends with tests, lint, build, a live Chrome check against the harness, and a commit. Each deploys only on Greg's go.

1. **Foundation and Home.** Engine ported with types, switch, Home world from real `overview`, numbers corner, Next Move, signals, Fleet with lifecycle actions, Operations window. Fixes while here: failed actions must be visible (toasts never render today), market state distinguishes after hours.
2. **Desk.** Position orbs, lenses, chart, strip tabs (Book, Watchlist list, Record, Health, The PM with Lessons, Journal), Controls and Settings window, Scan and Update progress with results.
3. **Position and candidate views.** Chart from `market/chart`, crosshair, all sections, deep links with `?position=`.
4. **Windows.** Manual Trade, Emergency Close, New Desk interview and birth, fork, bulk runs with beacon, Clear Memory, DNA proposals, each using the real calls and confirmations.
5. **Trade Review.** Real batches, autosaved decisions, feasibility preview, arm then commit, all eight outcomes, mode slots. Highest stakes, so it runs against `?review=1` and tests of the existing state machine first; the first real commit is Greg's.
6. **Analyze.** Live progress at the existing poll rates, real stage events and counts, thinking text where stored, recorded runs replay, failure and fallback states, Securities, ticker cards.
7. **Phone.** Decide with Greg: keep today's phone app or adapt it. Current lean: keep it, restyle later.
8. **Flip and retire.** Default on at Greg's call, Classic reachable for one release, then remove dead code.

## Status, 2026-11-06 evening

Stages 1 to 6 are built and merged to main, and went live behind the switch in v48 (2026-11-06 20:53 ET). Real Analyze moves, Classic toasts and the top orb fix went live in v51. Classic stays the default. Every route except the developer parity page opens in the world when the switch is on.

Shared logic moved, not copied: `review/useTradeReview.ts`, `observatory/useAnalyzeRun.ts`, `settings/settingsGroups.ts`. Classic and the world use the same code; Classic's tests pass unchanged.

On the live server only looking has been checked (Home, a desk, Operations, the way back). Everything else was checked against the read-only snapshot harness, which answers review calls itself (`?review=1&outcome=filled|partial|dropped|retry|blocked|conflict|failed`) and fakes a live run (`?live=1`). Not yet exercised against the real server: autosave, feasibility preview, commit, Analyze launch, Manual Trade, New Desk, Clear Memory.

Screen sizes: the world opens at 1000px wide and up (`WORLD_MIN_WIDTH`). Below that, a portrait tablet gets Classic and a phone gets today's phone app, whatever the switch says. Stage 7 stays undecided.

Left to do: Greg's reaction on real data, fixes, the first real commit is his, then Stage 8 (default on, at his call) and Stage 7 (the phone version gets its own design round after that).

## Known bugs from the audit to fix or confirm along the way

- Toasts never render, so failed actions are silent.
- Pending-trade counts read `batch.total/buys/sells`, but the backend sends `counts`. Check live; may show blanks or NaN.
- Home and phone review links drop `?mode=`, so a buys-only batch can read as nothing pending.
- Pipeline Status reads Failed or Missing every day (separate task).
- Paused desks can't be opened from Registry ("UNKNOWN PORTFOLIO").

## Not decided yet

- What hovering a desk should show, if anything.
- Whether Desk's left panel gets Home's small-corner treatment.
- Whether the desk Record tab stays or moves entirely to Operations.
