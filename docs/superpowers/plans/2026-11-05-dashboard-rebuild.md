# Dashboard Rebuild Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the approved preview into the real dashboard in three separate releases: honest Today numbers and a sortable ledger with a fixed phone app, then The Lens for Analyze, then a structure with no drawers or menus on desktop.

**Architecture:** Each release ships and proves itself before the next starts. Display logic goes into small pure models with tests, and the React and canvas layers only draw what those models return. Backend changes only add fields, so older clients keep working and no trading path changes.

**Tech Stack:** React 19, TypeScript, Vite, vitest, canvas 2D in the dashboard. FastAPI, pandas and pytest in the backend.

**Spec:** the approved preview, https://claude.ai/artifact/4NbeDiBanZnei4jacFsarh. Its source and design notes are outside the repo, in the side-session notes folder `redesign-2026-11-04/`: `template.html` (working prototype code) and `HANDOVER.md` (every design decision and why). Port drawing code from `template.html`; the functions are named in each task. `build.py` beside it shows how real run data was shaped.

## Plain-English summary

| Release | What you get | Risk | Rough size |
|---|---|---|---|
| **1. Numbers and phone** | Today split from after hours everywhere, sortable ledger with dollars, new phone Home and desk, home-screen blur fix | Low, display only plus one added API field | 2 to 3 sessions |
| **2. The Lens** | The new Analyze view, live, following the PM's real thinking | Medium, adds data to the live feed and replaces a loved screen | 3 to 4 sessions |
| **3. Structure** | Row of desks, one header, tabs and a side column, no drawers | Highest, touches every desktop screen | 3 to 5 sessions |

Nothing here changes what the PM sees, what it decides, or how trades execute.

## Global Constraints

- Greg, 2026-11-05: build all three releases now, on branch `worktree-dashboard-rebuild`. Do not deploy any release until Greg says so; the recommendation is to wait for v42's first full cycle (through the 5 PM ingest on 2026-11-05), so a failure can be told apart from a design change. `git push` does not deploy. Deploys run from the main session using its release scripts.
- One release on the server at a time. The planned yfinance review phase is also waiting on the v42 cycle. Greg chose on 2026-11-05: Release 1 goes first, and yfinance follows after Release 1 has run clean for a full day. They do not ship together.
- Mac data is stale: run nothing state-changing on it, never run `execute.sh`, no paid model calls locally. Use `dashboard/test-harness/home-preview.html` with its gitignored snapshot, and vendored static fixtures for tests.
- No change to prompts, candidate selection, validators, execution or trading rules. Progress-feed additions must be exception-proof, as `analysis_progress.py` already is: "progress must never break the pipeline".
- Dirty files that belong to other work must not be touched or committed: `data/portfolios.json`, `data/portfolios/asymmetric-catalyst-hunters/journal.md`, `.claude/launch.json`, `README.md`, `data/portfolios/ai-picks-and-shovels/`, `docs/session_notes/2026-10-21-handoff.md`. Stage exact paths only. No `git stash`, ever.
- Design rules: no coloured accent edges on cards; no status dots beside names or status lines, but keep the logo dot and Home's blinking alert-pill dot; no fat or split pills; no tracked-out capital tags; nothing tiny; one colour family on the Analyze board.
- Keep existing numbers visible unless Greg asked to move them. Net P&L stays Home's headline. The desk header keeps All-time and Open P&L beside Today.
- Keep `CrErrorBoundary`. Identify positions by `ticker:portfolioId`, never ticker alone. Keep Vite bound to `127.0.0.1`. TypeScript only.
- Every release ends with: relevant tests, `npm run lint`, `npm run build` from `dashboard/`, a click-through in a browser with the console checked, at 1040px, 1440px and the 375px mobile preset. Backend tasks that touch `unified_analysis.py` also run `.venv/bin/python -m pytest tests/integration/ -v` before and after.
- Update `PROJECT_STATE.md` after each release.
- Text: labels, headings, buttons, tabs and table columns in Title Case (Portfolio Manager, After Hours, Year to Date, Closest to Stop). Full sentences and status messages in sentence case. A unit after a number stays lowercase (3,000 stocks, 97% invested). No all caps. Say what is happening, never what the log did: no "No report for 241 seconds". Rank is "Rank 47", not "#47, 70.5". Dates read "Oct 24, 2026", never ISO. VIX carries no dollar sign. A missing figure is a dash, never "none" or "No print". Numbers agree with their noun (1 position, Both trades). Raw names are cleaned for display (`Software - Application` reads Application Software; `SCORE_ALL` reads Score All; `gpt-5.6-sol` reads GPT-5.6 Sol).
- Motion: every reason finishes typing by half its beat, then holds so it can be read; at least 4.5 seconds per pick, 6 for the thesis, 3.5 per note. Lens, caption, pupil and panel change together. A name in flight fades near the PM so it never doubles the pupil. The lens stops short of the PM. Money and share counts never scramble. No caption states a result before it has shown. Ledger rows glide when re-sorted (240 ms); the tab underline slides (220 ms); the chart line draws on a range change (420 ms); the side panel settles upward (160 ms), never sideways, which would widen the page; all off under reduced motion. Watch every animated change live in Chrome before calling it done: stills hide these problems.

## Review Focus

1. A position sold today disappears from the position sum, so Today omits its move for the rest of the day. Reasonable expectation: the number is labelled accurately or includes it. This is today's behaviour on the desk page. Task 1 pins it with a test, and Greg gets the question in the Release 1 notes.
2. Pre-market: what `regular_session_change` means before the open has never been pinned. If it holds yesterday's move, "Wed +x%, Pre-market +y%" is right. If today's bar exists, the label lies. Task 1 pins `session_change` for this case, and Task 7 checks a real pre-market morning read-only.
3. A live Analyze run that fails, is orphaned, or loses its connection mid-run must say so plainly, and must never leave the eye spinning as if work continues. Task 12 tests all three.
4. A run with no trades, or with rejected or modified trades. None of the five recorded runs has these, so the preview never drew them. Task 9 builds them from synthetic fixtures.
5. Refreshing the page or returning to the tab mid-run must rebuild the exact state from the progress document, with no replayed animation pretending to be live. Task 9 tests the rebuild, Task 12 the visibility return.

---

# Release 1: Numbers and phone

## Task 1: One honest source for the session figures

**Files:**
- Create: `scripts/session_figures.py`
- Test: `scripts/tests/test_session_figures.py`

**Interfaces:**
- Produces: `session_figures(positions: pd.DataFrame, total_equity: float, *, session_status: str, last_session_date: str | None, today: date) -> dict` with keys `session_date`, `is_today`, `regular_pnl`, `regular_pct`, `extended_pnl`, `extended_pct`, `extended_kind` (`"after_hours"`, `"pre_market"` or `None`).
- Produces: `combine_session_figures(rows: list[tuple[dict, float]]) -> dict`, fleet totals from `(figures, equity)` pairs with percents recomputed on summed bases.

- [ ] **Step 1: Write the failing tests** in `scripts/tests/test_session_figures.py`:

```python
def test_splits_regular_from_extended():
    f = session_figures(frame(reg=[60, 40], ext=[30, 20]), 10150.0, session_status="after_hours",
                        last_session_date="2026-11-04", today=date(2026, 11, 4))
    assert f["regular_pnl"] == 100.0 and f["extended_pnl"] == 50.0
    assert f["regular_pct"] == pytest.approx(1.0)      # 100 / (10150 - 100 - 50)
    assert f["extended_pct"] == pytest.approx(0.495, abs=.001)  # 50 / (10150 - 50)
    assert f["extended_kind"] == "after_hours" and f["is_today"] is True

def test_regular_hours_has_no_extended_line():      # kind None even if a stale ext value is on disk
def test_pre_market_kind_and_last_session_label():  # status pre_market, today 11-05, session 11-04: is_today False, kind pre_market
def test_overnight_keeps_after_hours_figure():      # status closed, ext on disk: extended_pnl kept, kind after_hours
def test_weekend_is_not_today():                    # today Saturday, session Friday: is_today False
def test_missing_columns_return_zeroes():           # no session columns: zeroes, no exception
def test_position_sold_today_is_not_counted():      # pins Review Focus 1: only rows present are summed
def test_combine_recomputes_percent_on_summed_base():
```

Add to `scripts/tests/test_price_layer_pins.py`: `test_session_change_before_the_open`, pinning `session_change(current=11, prev_close=9, today_close=10, shares=1)` as regular `+1`, extended `+1`, to document Review Focus 2.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest scripts/tests/test_session_figures.py -v`
Expected: FAIL, module not found.

- [ ] **Step 3: Implement both functions.** Sum `regular_session_change` and `extended_hours_change` with `fillna(0)`. Bases: regular over `equity - regular - extended`, extended over `equity - extended`, returning 0.0 when a base is not positive.

- [ ] **Step 4: Run tests.** Expected: PASS.

- [ ] **Step 5: Commit** `scripts/session_figures.py` and both test files: `Add one source for regular and after-hours figures`.

## Task 2: Serve the figures

**Files:**
- Modify: `api/routes/portfolios.py:555-725` (each desk summary and the overview total), `api/routes/state.py:195-250`
- Modify: `dashboard/src/lib/types.ts`
- Test: extend the overview and state route tests, or add `scripts/tests/test_session_figures_routes.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `session` (the Task 1 dict) on each `PortfolioSummary`, on `PortfolioState`, and on `OverviewData`. All existing fields stay byte-identical. `last_session_date` is the newest weekday date in the desk's snapshots.

- [ ] **Step 1: Write failing tests:** `test_overview_adds_session_and_keeps_day_pnl`, `test_overnight_overview_keeps_after_hours` (with `needs_live_prices` false the on-disk column is still used, where `extended_hours_pnl` reports 0), `test_excluded_desk_not_in_fleet_session`.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Add the field in both routes** and the TypeScript type `SessionFigures`. Fleet totals use only desks that already count toward aggregates (the `contributes` flag).
- [ ] **Step 4: Run** `.venv/bin/python -m pytest scripts/tests/test_session_figures_routes.py -v`, expected PASS.
- [ ] **Step 5: Commit:** `Serve session figures on overview and state`.

## Task 3: Today on desktop

**Files:**
- Create: `dashboard/src/control-room/lib/sessionFigures.ts`, `dashboard/src/control-room/chrome/TodayFigure.tsx`
- Modify: `fleet/HomeLanes.tsx:120,218-245,290-300`, `fleet/useFleetHeadline.ts`, `desk/FocusTile.tsx:145-210`, `portfolio/position-inspector/PositionInspector.tsx:210-220`
- Test: `dashboard/src/control-room/lib/__tests__/sessionFigures.test.ts`

**Interfaces:**
- Produces: `sessionLabel(f: SessionFigures): string` returns `"Today"` or the weekday (`"Wed"`), never the word "session". `extendedLabel(f): "After hours" | "Pre-market" | null`. `<TodayFigure figures={f} size="hero" | "desk" | "row" />` renders percent then dollars, with the extended line quieter.

- [ ] **Step 1: Write failing tests:** label is `Today` when `is_today`; `Wed` for `session_date` 2026-11-04 when not; extended label `null` when kind is `null`; a value that rounds to `+0.00%` is neutral, never red.
- [ ] **Step 2: Run** `npm test -- src/control-room/lib/__tests__/sessionFigures.test.ts`, expected FAIL.
- [ ] **Step 3: Implement and wire.** Home hero: keep Net P&L as the headline, Today and After hours under it, then Year to date, Book, Cash, as in the preview's `homePage`. Desk cards: keep the All-time figure and the overall-return tiles. The tiles' small number becomes `regular_session_change_pct`. One note above the cards explains the tile numbers. Desk header: All-time, Open P&L, Today, After hours at one size, as in the preview's `deskHeader`. Remove the `lastSession` branch from `useFleetHeadline`, keeping `ytd`.
- [ ] **Step 4: Run tests, lint and build.** Expected: PASS. Open the harness at `#/` and a desk page, then check the labels against the preview.
- [ ] **Step 5: Commit:** `Split Today from after hours on desktop`.

## Task 4: The sortable ledger

**Files:**
- Create: `dashboard/src/control-room/desk/ledgerModel.ts`, `dashboard/src/control-room/desk/Ledger.tsx`
- Modify: `desk/FocusTile.tsx` (replace the table, the `HoldingCard` view and the `ViewSwitcher` use), `control-room.css`
- Test: `desk/__tests__/ledgerModel.test.ts`

**Interfaces:**
- Produces: `type LedgerKey = "pos"|"val"|"reg"|"ah"|"open"|"stop"|"held"`, `nextSort(cur: LedgerSort, key: LedgerKey): LedgerSort`, `sortRows(rows: Position[], s: LedgerSort): Position[]`, `loadSort(): LedgerSort`, `saveSort(s): void` under localStorage key `mcr-ledger-sort`, with `try/catch` and a default of value high to low.

- [ ] **Step 1: Write failing tests:** first click uses the natural direction (figures high first, `pos` A to Z, `stop` nearest first, `held` longest first); second click reverses; there is no unsorted state; percent columns sort by percent; failed or missing quotes sort last in both directions; storage that throws falls back to the default.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement.** Columns: Position, Value, Today (% and $), After hours or Pre-market (% and $, only when kind is set), Open P&L (% and $), To stop (with the stop-to-target bar from `StopRange`), Held. Pinned, unsorted Total row. Active heading shows ▼ or ▲ and sets `aria-sort`. Failed, stale and missing quote labels keep today's wording. `FocusTile` is `ViewSwitcher`'s only user, so delete it. Row click keeps today's position route until Release 3.
- [ ] **Step 4: Run tests, lint and build,** then click every heading in the harness at 1040px and confirm no column is clipped.
- [ ] **Step 5: Commit:** `Make the ledger sortable with dollars beside percents`.

## Task 5: Phone Home and desk

**Files:**
- Modify: `phone/PhoneHome.tsx`, `phone/PhoneDesk.tsx`, `phone.css`
- Reuse: `desk/ledgerModel.ts`, `chrome/TodayFigure.tsx`
- Test: `phone/__tests__/PhoneHome.test.tsx`, plus a new `phone/__tests__/PhoneDesk.test.tsx`

- [ ] **Step 1: Write failing tests:** Home shows `Net P&L, all time`, then the Today label with percent and dollars; does not render `vs S&P`; a desk row shows Today and a labelled `All-time`; a full desk name is not truncated. Desk: tapping a heading sorts; the after-hours line appears only with an extended kind.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement** the preview's `phoneHome` and `phoneDesk`. Move the book-versus-S&P chart behind a Performance row that opens a sheet, so nothing is lost. Move the sparkline and nearest stop to the desk page. Scope the brighter palette to the phone stylesheet: bg `#17162A`, card `#232138`, line `#3A3755`, text `#FFFFFF`, `#D9DCEA`, labels `#AEB2C8`, violet `#B9ABFF`, green `#6EE3AC`, red `#FF8F80`.
- [ ] **Step 4: Run tests, lint and build,** then check at the mobile preset. Greg judges the brightness on his phone.
- [ ] **Step 5: Commit:** `Rebuild phone Home and desk around Today`.

## Task 6: Home-screen app

**Files:**
- Modify: `dashboard/index.html`, `dashboard/src/index.css`, `phone.css`, possibly `deploy/private-hosted/nginx.conf`
- Create: `dashboard/public/manifest.json`, `dashboard/public/icons/` (180, 192, 512 PNGs from `McrMark`)

- [ ] **Step 1: Check** that nginx serves `manifest.json` as JSON. Using `.json` avoids depending on a `.webmanifest` type.
- [ ] **Step 2: Implement.** Viewport `width=device-width, initial-scale=1, viewport-fit=cover`; `theme-color` equal to the phone background; `apple-mobile-web-app-capable` yes; `apple-mobile-web-app-status-bar-style` default; `apple-touch-icon`; manifest with `display: standalone`, `scope: /`, `start_url: /`, background and theme colours; title `MCR`. Make `html, body` the same flat colour as the phone page background, replacing the `--void` mismatch.
- [ ] **Step 3: Run lint and build,** and confirm the desktop page is visually unchanged.
- [ ] **Step 4: Commit:** `Make MCR a proper home-screen app`.

The fix is only proven on Greg's phone: delete the icon, add it again, compare the top and bottom edges. Confidence is medium for the top and low for the bottom, so a second round may be needed. Say so in the release notes.

## Task 7: Release 1 check

- [ ] **Step 1: Run** `npm test`, `npm run lint`, `npm run build`, and `.venv/bin/python -m pytest tests/ scripts/tests/`.
- [ ] **Step 2: Click through** Home, every desk, ledger sort, inspector, Trade Review at 1040, 1440 and 375, watching the console.
- [ ] **Step 3: Update `PROJECT_STATE.md`.** Hand the release to the main session for deploy, with Greg's OK.
- [ ] **Step 4: After deploy,** compare one desk's Today to its `positions.csv` during after hours and again on a pre-market morning, read-only (Review Focus 2). Ask Greg about Review Focus 1.

---

# Release 2: The Lens

Prototype: `drawBoard`, `bLayout`, `bPanel`, `bPipe`, `bState`, `bCaption`, `bTitle`, `bThoughts`, `bOdo`, `lEngine` in `template.html`.

## Task 8: Send the Lens what it needs

**Files:**
- Modify: `scripts/analysis_progress.py`, `scripts/pm_contract.py:205-216`, `scripts/llm_provider.py:197,296`, `scripts/ai_allocator.py:375-385,397,452`, `scripts/unified_analysis.py:691-706`
- Test: `tests/integration/test_analysis_progress.py`, `scripts/tests/test_pm_contract.py`

**Interfaces:**
- Produces, in the progress document:
  - `plan_text: str`, the reply as written, tail kept to `MAX_PLAN_CHARS = 20000`, flushed on the existing 0.4s throttle.
  - Stage `brief_ready` with `presented` (the count actually sent to the PM), `regime`, `macro` (`[[name, value]]`), and `facts`: `{ticker: {ind, pm, eg, q, vt, vol, calm}}` for presented names, read from the same values the prompt prints.
  - Counter `scoring` `{current, total}` during analyze-time scoring.
- `pm_reading.candidates` stays as is for compatibility. Correct the comment at `unified_analysis.py:691`, which wrongly says the cast is every candidate the PM will see.

- [ ] **Step 1: Run** `.venv/bin/python -m pytest tests/integration/ -v` and record the baseline.
- [ ] **Step 2: Write failing tests:** `test_plan_text_tail_is_bounded`; `test_brief_ready_reports_presented_not_scored` (497 scored, 50 presented, `full_watchlist_prompt` on reports all); `test_emitter_failure_never_breaks_the_call` (an emitter that raises must not change the returned plan); `test_on_text_receives_deltas` for `call_plan`; the same for the OpenAI path in `llm_provider`; `test_prompt_unchanged` (identical prompt text before and after this change, from a fixed fixture).
- [ ] **Step 3: Run:** expected FAIL.
- [ ] **Step 4: Implement.** Add an optional `on_text` beside `on_output` on both model paths, defaulting to a no-op. Wrap every emit like the existing ones.
- [ ] **Step 5: Run** the new tests and `tests/integration/ -v`. Expected: PASS, same baseline.
- [ ] **Step 6: Commit** exact paths: `Report the brief, plan text and scoring progress to the live feed`.

## Task 9: The run model

**Files:**
- Create: `dashboard/src/control-room/observatory/lens/lensModel.ts`, `observatory/lens/__fixtures__/*.json`
- Test: `observatory/lens/__tests__/lensModel.test.ts`

Fixtures: static copies of the five recorded progress documents and MAX's trace, trimmed. Never read them from `data/` or the gitignored snapshot at test time.

**Interfaces:**
- Produces: `buildRun(doc: AnalyzeProgressDoc, trace?: DecisionTraceDoc, packet?: PendingSlot): LensRun`, and `frameAt(run: LensRun, t: number): LensFrame`.
- `LensRun`: `universe, candidates, depth, cast, held, flagged, cash0, equity, trades: LensTrade[], thoughts, thesis, notes, facts, events, status`.
- `LensTrade`: `ticker, side, shares, price, stop, target, sector, rank, score, reason, state: "proposed"|"checking"|"passed"|"modified"|"rejected"`.
- `LensFrame`: `stage, title, caption, litCount, namedCount, focusName, pipeline, cash, invested`.

- [ ] **Step 1: Write failing tests** with the real fixtures: MAX gives depth 50 and picks ranks 6 to 47. MAX2 gives two sells and flagged `BRZE`. Catalyst reports `Scanning the market` before `scan_scored`. Stranger has no held names.
- [ ] **Step 2: Add synthetic-case tests:** zero trades title `No trades this run`; a rejected trade stays `rejected` and adds nothing to cash or invested; a modified trade uses its modified shares; `status: failed` and `orphaned` give a stopped title; a named ticker off the board has no cell and no exception; a document opened mid-run yields the same frame as one built by polling (Review Focus 5).
- [ ] **Step 3: Add name-matching tests:** `AI`, `ROE`, `VIX` are never named; `RS` counts only if it is in the brief or a trade.
- [ ] **Step 4: Run:** expected FAIL.
- [ ] **Step 5: Implement.** In live mode `t` is `elapsed_ms` and words arrive as they arrive. Lens beats (`bThoughts`) still queue so each name gets a readable moment, without moving any reported event. Replay pacing lives in a separate `replayClock`, used only when a run is finished. Do not port the preview's estimated word timing into live mode.
- [ ] **Step 6: Run tests.** Expected: PASS.
- [ ] **Step 7: Commit:** `Add the Lens run model`.

## Task 10: The board and the lens

**Files:**
- Create: `observatory/lens/lensLayout.ts`, `observatory/lens/drawBoard.ts`
- Test: `observatory/lens/__tests__/lensLayout.test.ts`

**Interfaces:**
- Produces: `layout(run, width, height): LensLayout` (sector columns, largest first, `cellOf(ticker)`), `drawBoard(ctx, frame, layout, dt): void`.

- [ ] **Step 1: Write failing tests:** every brief name has a cell at 1040, 1280 and 1440 wide; headings never overlap; a 10-name board fills its space; no-sector names are skipped without an exception; the layout is stable across frames.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement** from the prototype: LED matrix, single sweep, name image cache, underline, outline and chip marks with the key below the board, real-glass loupe with its line to the eye, elbow group lines, and the "Top score, not picked" note. Names stay upright outside the lens. Pause drawing when the tab is hidden.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Commit:** `Draw the Lens board`.

## Task 11: The PM, panel and book

**Files:**
- Create: `observatory/lens/drawPm.ts`, `observatory/lens/drawBook.ts`
- Test: `observatory/lens/__tests__/lensBook.test.ts`

- [ ] **Step 1: Write failing tests** on pure helpers: `planRisk(trades)` for MAX's seven buys gives `-582680` and `+1320820`; sells do not count; rejected trades do not count; `cashAfter` adds sells and subtracts buys.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement** from `lEngine`, `bPanel`, `bOdo`: engine fixed in its bay, elapsed-clock rim with a notch per reported event, why panel, plan totals, brief panel, holdings, flags, odometer cash, limits line. Add a rejected row: the trade stops at the limits line and says why, using the validator's real reason.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Commit:** `Draw the Lens PM bay and book`.

## Task 12: Put it on the Analyze route

**Files:**
- Create: `observatory/lens/LensView.tsx`, `observatory/lens/lens.css`
- Modify: `observatory/ObservatoryView.tsx`
- Test: `observatory/lens/__tests__/LensView.test.tsx`

Keep every existing capability. Before removing anything, list and re-home what `DecisionField.tsx` and `PmColumn.tsx` offer today: step controls, replay, return to commands, focus view, motion pause, thesis and decision notes, proposal rows, candidate browse and search, company card, website link, book projection, trace link, the fallback notice, the open-review action.

- [ ] **Step 1: Write failing tests:** failed run shows the stopped title and the retained-evidence link; lost connection shows a plain message and the eye stops; returning from a hidden tab jumps to the true state with no replay (Review Focus 3 and 5); `AnalysisFallbackNotice` still renders on fallback; the review button uses the existing `pendingPacketMatches` logic; `prefers-reduced-motion` shows the current state without animation.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement.** `ObservatoryRun` keeps its data and freshness logic and renders `LensView`. Stage height fits the window (`bFit`). The header is `bPipe`, with click-to-jump only on finished runs. Live play has no scrubber. Keep `DecisionField` reachable with `?view=field` for one release, then delete it in a follow-up.
- [ ] **Step 4: Run** `npm test -- src/control-room/observatory`, lint and build. Expected: PASS.
- [ ] **Step 5: Commit:** `Make The Lens the Analyze view`.

## Task 13: Phone and sound

**Files:**
- Create: `observatory/lens/LensPhone.tsx`
- Modify: `dashboard/src/lib/sounds.ts`
- Test: `observatory/lens/__tests__/LensPhone.test.tsx`

- [ ] **Step 1: Write failing tests:** phone shows the title, funnel, thinking caption and trades as a list; there is no canvas at 375px; sound stays off until the existing sound control is on.
- [ ] **Step 2: Run:** expected FAIL.
- [ ] **Step 3: Implement** a reading view on the phone, using `frameAt` so it shares the same truth. Port `lensCues` and `lensNote` from the prototype behind the existing Sound control: no hum or background of any kind, silence between events, each sound tied to one visible event (board ready, PM starts, stock named, trade lands in the book with the pitch climbing as it fills, trade passes, all done). Greg rejected the earlier drone on 2026-11-05 and judges these by ear before they ship; if he still dislikes them, ship without sound.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Commit:** `Add the Lens phone view and sound cues`.

## Task 14: Release 2 check

- [ ] **Step 1: Run** the full dashboard checks and `.venv/bin/python -m pytest tests/ scripts/tests/`.
- [ ] **Step 2: Watch every fixture play in a browser that is on screen,** in real time, not by stepping frames. Measure the frame rate at 1440px.
- [ ] **Step 3: Hand to the main session for deploy,** with Greg's OK. The first real test is Greg pressing Analyze on one desk: no local paid runs. Watch for a stall, an overlong caption, a real rejection. Then fix before calling it done.
- [ ] **Step 4: Measure** the real feed cost: progress-file size, poll response time, and whether the run's own duration changed.

---

# Release 3: Structure

Prototype: `topRow`, `deskHeader`, `holdings`, `side`, `settings`, and the "Where every button went" table (`MOVES`) in `template.html`. That table is the acceptance list.

## Task 15: Parity list first

**Files:** Modify `parity/capabilities.ts`, `parity/__tests__/capabilities.test.ts`.

- [ ] **Step 1: Write failing tests** so every capability id in `APPROVED_CAPABILITY_IDS` declares its new home (`row`, `header`, `tab`, `side`, `page`, `strip`), and none is lost.
- [ ] **Step 2: Implement** the data, then run `npm test -- src/control-room/parity`. Expected: PASS.
- [ ] **Step 3: Commit:** `Declare where every capability lands`.

## Task 16: Row of desks

**Files:** Create `chrome/DeskRow.tsx`. Modify `chrome/Topbar.tsx`, `chrome/MainNav.tsx`, `chrome/FleetMenu.tsx` (delete). Test `chrome/__tests__/DeskRow.test.tsx`.

**Interfaces:** `<DeskRow />` lists Home and every desk in rotation with Today %, using `stripDesks` so roster logic stays shared with the phone.

- [ ] **Step 1: Write failing tests:** every in-rotation desk appears; a desk is never counted from memory; the active desk is marked; the row scrolls at narrow widths; the Trade Review count and the bulk-job beacon remain.
- [ ] **Step 2: Implement, run tests, lint, build.** Check at the real fleet size.
- [ ] **Step 3: Commit:** `Replace the Fleet menu with a row of desks`.

## Task 17: Panels become pages

**Files:** Modify `shell/ContextDrawer.tsx`, `router.ts`, `portfolio/PortfolioWorkspace.tsx`, `portfolio/WorkspaceNav.tsx`, `control-room.css`, `surfaces.css`. Test `__tests__/router` cases.

**Interfaces:** `ContextDrawer` keeps its props and contract. On desktop it renders inline as page content, with no overlay, and on the phone it behaves as today, because `phone.css` already restyles it. This re-homes all eleven users at once, without rewriting each one. Canonical routes become tabs. Old URLs (`/commands`, `/settings`, `/journal`, `/intelligence`) keep working.

- [ ] **Step 1: Write failing tests:** every old hash still resolves; Escape behaves sensibly with no overlay; `J`, `I`, `O` and `/` still work; each panel route renders with no backdrop.
- [ ] **Step 2: Implement, run tests, lint, build.** Click every tab, and check that long pages scroll.
- [ ] **Step 3: Commit:** `Turn drawers into pages`.

## Task 18: One header, one side column

**Files:** Create `desk/DeskHeader.tsx`, `desk/SideColumn.tsx`. Modify `desk/FocusTile.tsx`, `desk/DeskFocusView.tsx`, `desk/DeskActions.tsx`, `portfolio/position-inspector/PositionInspector.tsx`, `portfolio/watchlist/CandidateInspector.tsx`, `commands/ManualTradeFlow.tsx`, `commands/PortfolioCommands.tsx`, `commands/EmergencyActions.tsx`, `settings/PortfolioSettings.tsx`. Test `desk/__tests__/DeskHeader.test.tsx`.

- [ ] **Step 1: Write failing tests:** the header shows All-time, Open P&L, Today and After hours; Analyze, Buys only, Sells only, Update and Scan work with their busy states; selecting a holding fills the side column with no reflow of the table; Close and Escape return to Closest to stop; the trade ticket opens in the side column; Emergency close keeps its two-step confirm and sits last in Settings.
- [ ] **Step 2: Implement, run tests, lint, build.** Every action in the "Where every button went" table is clicked once in the harness, and the blocked POST is seen.
- [ ] **Step 3: Commit:** `Give the desk one header and a side column`.

## Task 19: Manage, Operations and the Dock

**Files:** Modify `fleet/management/PortfolioManagement.tsx`, `operations/OperationsLedger.tsx`, `dock/DockQueue.tsx`, `chrome/BottomStrip.tsx`, `chrome/StatusButton.tsx`, `index.tsx`. Test the affected components.

- [ ] **Step 1: Write failing tests:** Manage and Operations render as pages, not over `FleetView`; Operations opens filtered to the desk you came from; every Dock obligation kind, including `blocked_sell` and `ledger_divergence`, still shows somewhere; the status button links to Operations.
- [ ] **Step 2: Implement, run tests, lint, build.**
- [ ] **Step 3: Commit:** `Move Manage, Operations and the Dock onto pages`.

## Task 20: Release 3 check

- [ ] **Step 1: Run** the full checks. Click through the entire "Where every button went" list at 1040 and 1440, then confirm the phone is unchanged at 375.
- [ ] **Step 2: Hand to the main session for deploy,** with Greg's OK. Greg uses it for a day before `DecisionField` and any dead CSS are deleted in a final subtraction commit.

---

# Decisions for Greg

Neither blocks the plan, and neither is in it. They came out of the animation work.

1. **The PM only reads the top 50 scored names** unless a desk has `full_watchlist_prompt` on.
2. **MAX's thesis said about 5% at risk while its stops summed to 10.4%.** One run, not checked for a pattern. A precomputed total in the prompt is one possible fix, but it would change what the PM sees, so it needs its own decision and an opt-in flag.
