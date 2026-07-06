# True-North Roadmap — 2026-07-05

Product of the full-codebase audit + first-principles rebuild session. The thesis
(validated empirically by the 2026-06-29 double-execute incident, found via ledger
replay and repaired same-day): **MCR is an event-sourced, memory-driven LLM fund
desk wearing the costume of a cron-driven quant pipeline — most of its complexity
is the costume.**

## Design constraints (from Greg, 2026-07-05)
- **Manual-first**: laptop is not always on. Every operation must be an on-demand,
  idempotent, freshness-aware command. Cron is a convenience caller of the same
  commands, never load-bearing. (Confirmed by drill: the "resident daemon" idea
  collapses on intermittent hardware; the catch-up semantics MCR already grew —
  analyze.sh watchlist self-heal — are the right instinct, generalized.)
- Incremental only. MCR is live; no big-bang rewrite. Each phase leaves the system
  strictly better and shippable.

## Bedrock (what everything steers toward)
1. Irreducible state = append-only fill ledger + starting capital + DNA + journal.
   Everything else is a derivable view. (verify_ledger.py now enforces this.)
2. Exactly one writer per portfolio (portfolio_lock across full RMW — done 2026-07-05).
3. The LLM is the decider; upstream = retrieval for its context, downstream =
   validation of its output.
4. Market data local + frozen-for-the-day at decision time; network only at ingest
   and fill.
5. Judgment compounds only with persistent memory.
6. Compute is intermittent: idempotent, freshness-stamped, on-demand everything.

---

## P0 — Safety on the live book (days) — ✅ DONE 2026-07-05 (commit d3a31d92)

- [x] **Book backups.** The ledgers have NO git history (`data/portfolios/*/*.csv`
      gitignored — discovered 2026-07-05, CLAUDE.md corrected). Nightly + pre-execute
      snapshot of {transactions, positions, daily_snapshots}.csv per portfolio into
      `data/backups/{date}/` with retention, and run on every `mcr` invocation if
      last backup >24h (manual-first: no scheduler dependency).
- [x] **verify_ledger in the loop.** Run post-execute inside the pipeline + on API
      health path; divergence → Telegram alert immediately (the 06-29 incident sat
      invisible for 6 days).
- [x] **C1: bind API to 127.0.0.1** in restart.sh (dashboard unaffected; zero-auth
      trade/config endpoints currently open to the LAN).
- [x] **H2: alert on AI-bypass.** Allocator fallback (API error/timeout/parse fail)
      → Telegram alert + decision-trace step. Silent sells-only degradation is a
      directional behavior change nobody sees.
- [x] **H6: check stop_reason.** Allocator + ai_review must treat `max_tokens`
      truncation as failure (currently a truncated review AUTO-APPROVES missing
      tickers). ai_review fails closed, not open.
- [x] **H4: SELL-side price guard.** Sells currently execute at stale analyze-time
      prices when live fetch fails; 30% sanity band is BUY-only. Extend both to
      sells; no live price → block + alert (never fill on stale data).

## P1 — Manual-first command surface — ✅ DONE 2026-07-05

- [x] **`mcr` CLI — one entrypoint for everything.**
      `mcr fetch` (ingest/refresh data, stamp age) · `mcr analyze [pid|--all]` ·
      `mcr trade buy/sell TICKER --dollars/--shares [pid]` (first-class manual
      trading through the SAME validation + lock + ledger path as the AI — no more
      manualbuy workarounds) · `mcr status` · `mcr verify` · `mcr backup`.
      All idempotent, all lock-holding, all freshness-aware. Cron scripts shrink to
      one-line `mcr …` calls. Telegram/dashboard call the same functions.
- [x] **Explicit data age.** Every analyze stamps bar/quote freshness into the
      prompt and the trace; warn or refuse when stale beyond threshold. Makes
      "run whenever the lid opens" safe by construction.
- [x] **Cooldown → real lock** on /analyze (M2: current mtime check is TOCTOU;
      burst clicks still double-bill Opus).

## P2 — Structural payoff (weeks, opportunistic)

- [ ] **Event-source the ledger.** positions.csv becomes a derived cache: loader
      rebuilds holdings by replay (verify_ledger logic), file kept as a read cache
      for dashboard. Then `_atomic_state_writes` and the sync-bug class get deleted,
      not maintained.
- [x] **Journal per portfolio.** ✅ DONE 2026-07-05 — `portfolio_journal.py`;
      PORTFOLIO JOURNAL block after DNA in every allocator prompt; Claude
      rewrites via `journal_update` (full replacement, ≤8K chars, empty=no-op
      never erase, failure path never touches it); `journal_history.jsonl`
      audit trail. Round-trip pinned end-to-end in tests.
- [ ] **Market-data store.** One `mcr fetch` ingest → SQLite/parquet snapshot,
      validated once (splits/staleness/sanity at the single choke point). Downstream
      reads the store, never the network. Then delete the cache empire piecewise
      (market.py routes first — they're uncached direct yf calls in the request path).
- [ ] **Delete the dead quant fund manager.** Mechanical Layers 2-4, regime-weight
      scoring, factor-weight learning (±5% homeopathy on a dead decision path),
      composition/capital_preservation where unused in ai_driven flow. Scoring is
      honestly reframed as retrieval: optimize candidate recall + info density per
      token. Deletion also resolves most of H10's untested-module list.
- [ ] **Threadpool relief (H5).** The four 60–90s sync anthropic calls in routes →
      background tasks; cache /overview; bound its yfinance fan-out.
- [ ] **Dashboard trust fixes (H9/M12).** Error/loading states on money panels
      (no more fabricated $0), AbortController/ignore-flags on detail fetches,
      type the API boundary, NaN-safe formatters.

## P3 — Ambition (when it earns its keep)

- [ ] **The Tournament.** Formalize what max/max2/max-b already are: an experiment
      matrix over DNAs. Spawn/retire arms by rule, promote winners to capital;
      dna_genome.py finally gets a job. The product becomes "a DNA that survived
      selection," not "7 books."
- [ ] **Always-on box — only if it hurts.** With manual-first design, missed
      schedules degrade gracefully (next `mcr` invocation catches up). If missed
      market-opens start costing real money, a $5 VPS or Mac mini runs the same
      `mcr` commands on cron. Optional accelerant, not architecture.

## Explicitly keep (MCR gets these right)
Decision traces · post-mortems · cross-source price check · DNA-as-prose ·
the Telegram approval gate (stays the ONLY execution authorization) ·
per-portfolio config-driven strategy params.

## Audit backlog cross-reference
Remaining items from the 2026-07-05 audit not explicitly above (M-tier: trace_id
path traversal, PUT /config validation, except-pass fake values, str(e) leakage,
single-ticker cache validation gap, sweep-vs-TTL-override, prewarmed bars on
watchlist scoring, tests writing real data/, SONNET_MODEL dedupe, dead components)
ride along inside whichever phase touches their file. Full list in PROJECT_STATE.md
2026-07-05 section.
