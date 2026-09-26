# Observatory layout and dashboard contracts — 2026-09-26

## 8. Dashboard and services

- API: `127.0.0.1:8001`.
- Vite dashboard: `127.0.0.1:5173`, proxying `/api` to the API.
- Dashboard counts/status must come from backend facts; fake loading or fallback
  states are prohibited.
- The Direction B Control Room is the default operator surface. `?ui=control`
  selects it explicitly; `?ui=classic` opens and persists the preserved classic
  fallback through `localStorage["gscott-ui"]`.
  Its primary paths are Fleet, Portfolio Focus/Journal, Trade Review, and the
  Observatory Analyze experience. Observatory replays the real decision trace and
  PM transcript when stored; legacy traces are labeled when no transcript exists.
- As of 2026-09-07, Observatory and Trade Review expose the recorded PM fallback
  reason even for zero-proposal packets; these are not presented as successful
  PM hold decisions.
- Analyze's Decision Field (2026-09-06) uses the Control Room's graphite/violet
  tokens and Geist/Monaspace typography, with existing blue accents for market
  connections, violet for PM/holdings focus, and green/coral for validator outcomes.
  Its expanded spatial view renders a
  layered market cloud, a phase-morphing orbital core, validation routes, and
  holdings. The actual current watchlist is loaded independently of run candidates
  and remains searchable; missing run-universe counts use explicitly dated latest
  scan context. Anonymous universe points depict scale rather than named securities.
  Decorative spatial motion can be paused and respects reduced motion; evidence
  receipts drive finite light sweeps. Selecting a security opens the evidence panel.
  PM text receipts now drive curved light ribbons to both watchlist and held
  representations, local core deformation, comparison links, and fading previous
  connections. The active sentence highlights the exact symbols discussed. Up to
  160 mention receipts are retained per desk/mode/run in optional tab-local storage;
  captured playback uses observed receipt intervals. Without those receipts, the
  explicit Play PM narrative control animates real recorded sentences at a labeled
  paced cadence. Neither mode claims access to hidden reasoning. Parsed BUY/SELL
  names appear as awaiting validation before validator results arrive.
  The responsive Observatory layout (2026-09-26) gives the animation a complete,
  height-aware stage, with shared canvas/SVG/label coordinates and fewer foreground
  names on short or narrow screens. The securities browser and event log expand on
  demand; Focus view uses the full window, and Escape closes evidence or exits focus.
  Orbital wakes provide spatial motion; finite evidence streams follow real receipts.
  Pause and reduced-motion settings stop decorative animation. Small-screen shell controls
  wrap without clipping. Completion remains visible until the operator opens the
  mode-matched Trade Review. The header, footer and Decision Dock preserve buys-only
  or sells-only mode when opening that packet.
  Backend events drive cohort contraction,
  candidate focus, PM text mentions, validation paths, and a persistent decision
  view. Securities can be pinned for exact output excerpts and proposal-ID-linked
  validator reasons; the event rail supports explicit paced replay and returning
  to the latest event. Completion stays on screen until the operator opens Trade
  Review; there is no automatic redirect or approval.
- Current pending packets have an indicative current/proposed allocation scrubber
  using current holding marks and proposal prices for new names. Rejections and
  proposals absent from the current packet are excluded. Old traces show today's
  book as a labeled reference, never a fabricated historical allocation. Retained
  provider summaries are labeled as bounded windows; final recorded output is
  not presented as a token-timed replay. A development-only fixture harness at
  `dashboard/test-harness/decision-field.html` exercises the presentation without
  connecting to the API or starting an analysis.
- Fleet performance is a capital-flow-neutral BOOK index overlaid with aligned SPY
  history. The Control Room renders the verified alpha gap and current endpoint;
  its SVG trace animation uses a normalized path length so wide viewports cannot
  turn the line into a partial dash or imply that history ends early.
- Control Room supervision contracts are thin, read-mostly routes:
  `/api/fleet/status-vector`, `/api/fleet/obligations`, and `/api/system/events`.
  Trade Review persists tri-state decisions beside the current slot, previews the
  approved subset through the existing constraint engine, and retains the existing
  Arm → Commit execution lock and slot-claim semantics.
- Trade Review labels temporary zero-fill attempts RETRYABLE rather than successful,
  lists proposal-level reasons, surfaces quote provenance on fills, and offers an
  explicit retry of the retained decisions. Completed partial fills are shown as
  durable and non-replayable.
- The unused Overview/Daily Digest “GScott’s Read” narrative is removed.
- Portfolio journals, decision traces, Intelligence Brief, Logs, and execution
  records remain.

After backend changes, restart the API automatically. Validate API health,
dashboard health/proxy, and the Telegram bot process. Do not infer health from a
stale PID or an old log line.

The final visual treatment uses an eclipse rim, orbital graduations, and distinct
smoothly interpolated silhouettes for book, discovery, PM, validation and review.
The phase rail follows narrative playback while preserving the original event log.
Paused spatial motion renders newly received evidence in a legible static state.

## Layout verification

- 45 Observatory and fallback presentation tests passed; dashboard lint and build passed.
- Browser checks covered the recorded MAX run and isolated fixture scenarios: streaming
  mentions, quiet PM, hold, failure, packet delay, replay, evidence, and security search.
- Inspected 1440×900, 1366×768, 1280×800, and 390×844 viewports.
- The existing production bundle size warning remains. No new analysis was launched
  and no approval, execution, or portfolio mutation was performed.
