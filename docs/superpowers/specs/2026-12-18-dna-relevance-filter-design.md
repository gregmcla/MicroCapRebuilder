# Mandate gate: only names that fit a desk's DNA reach its watchlist

Status: design draft, 2026-12-18. AI Frontier's interim fix (ETF source off, 15 names pinned, PM tail on) is live; the birth ETF fix is on main (612bd3a2b). Not approved, not built. No code, config or data changed while writing it, and no paid calls were made. Greg's answers to the questions at the end come before an implementation plan.

## Why

AI Frontier (`aifrontier`) was born today with this DNA: invest only in companies with meaningful economic exposure to the growth of AI (semiconductors, compute, networking, data centers, power and cooling, AI tools, model providers, AI-native software), and exclude companies that merely use AI.

Its first scan built a 138-name watchlist, and only 53 of those names are AI companies. Altria, P&G, Domino's, HCA and Biogen are on it. Anthropic (ANT), NVDA, MSFT, TSM and AMD are not.

Four things combined to cause this (all checked on the server today):

1. **The universe was padded.** The desk's screener correctly returned 557 names, ANT and NVDA among them. But the ETF source was switched on with an empty list, and `etf_holdings_provider.py` reads an empty list as "use every default ETF", which added 414 broad-market names. That is being fixed separately.
2. **The ranking can't see the DNA.** The board is the top N by the generic composite score (momentum, quality, earnings, volume, volatility, value timing) from `ScoreStore`. Even among the 516 scored screener names, ANT ranks 419th, NVDA 279th and MSFT 254th, against a board cutoff of 59.2. ANT gets a neutral 50 on quality and earnings because a one-month-old listing has no reported fundamentals. Altria scores 68.9.
3. **Industry lists are coarse.** "Software - Application" and "Industrials" hold plenty of companies that have nothing to do with AI. The DNA only shapes the creation interview and the PM prompt. Nothing between them reads it.
4. **The PM sees only the top 50** scored names in detail (`ai_allocator.DETAILED_CANDIDATES`), unless the desk turns on the compact tail or the full watchlist.

Fixing the ETF bug alone still leaves AI Frontier's board ranked by a score that prefers Altria to Anthropic. The desk needs a step that reads the DNA.

This is the "fit check" from the 2026-11-07 redesign proposal (`docs/review/2026-11-07-redesign-proposal.md`, section B), narrowed to one job. Its read-only test (`docs/review/fit-check-test/`) found that two models agreed on 81% of 362 companies once the rubric judged only fit with the DNA, not whether a company would profit.

## What it does, in one paragraph

Each desk that opts in gets a **mandate gate**. Every company in the desk's scored pool is judged once against the desk's DNA: **in**, **out** or **borderline**, with a one-line reason. Verdicts are saved per desk, keyed by the DNA's hash and the ticker, so a scan only pays for new names, and a DNA edit starts a fresh set. The board is then the top names by the existing score, chosen **only from names that are in or borderline**, plus Greg's pins. If too many names lack a verdict (the model is down, or a pass is half done), the scan keeps the previous board and says so in scan health. It never writes a thin or half-judged board that looks fresh.

## Goals

- Off-mandate names (Altria, P&G) can't reach a gated desk's watchlist, so they never reach its PM.
- In-mandate names compete only with each other. ANT competes with NVDA, not with Domino's.
- Greg sees what was excluded and why, sorted so the most tempting exclusions come first, and can overrule any verdict.
- Off by default. Existing desks run exactly as today until Greg turns it on for one.
- Cheap: about a dollar for a desk's first pass, a few cents a day after that.
- A failure never produces a fresh-looking wrong board.

## Non-goals

- **The gate doesn't judge attractiveness.** Valuation, momentum and timing stay the score's and the PM's job. The gate answers one question: is this company inside the universe the DNA describes?
- No scoring or factor changes. The composite, its weights and its gates stay as they are (changing them needs the factor-efficacy check, and Greg's OK).
- No forced sells. A holding that a DNA edit turns "out" is flagged, not sold.
- No cross-desk coupling. Verdicts belong to one desk's DNA. The company facts they read (the shared `.info` cache) are shared, as they are today.
- No change to how the universe is built. The ETF fix is separate (see "Creation interview" for what birth should do).

## Where it sits in the scan

The scan path is `watchlist_manager.update_watchlist(run_discovery=True)`:

1. Discovery (`stock_discovery.discover_stocks`, score-all mode) scores the whole universe and writes `ScoreStore`.
2. Step 4 reads `ScoreStore.get_top_by_blended(n=max_tickers*2)`, then the fossil guard drops names this scan didn't see.
3. Steps 5.5 and 5.6 are the existing write gates (metadata coverage, deterministic resolution). While either is armed, `_writes_frozen` holds every destructive step, `remove_poor_performers` included, until all gates pass.
4. Step 6 rebuilds the board: core names first, then top-N candidates. Step 8 balances sectors.

**My call: score everything, gate at the ranking step, not at the universe.** Scoring is local and cheap (warm scan about 12 s). Gating after scoring means:

- the universe, bar-coverage, scored-ratio and fossil-guard numbers in scan health keep meaning what they mean today, so a gate failure can't masquerade as a data failure or the other way round;
- Greg can see each excluded name's score, which shows what the gate is costing ("ORCL would have ranked 12th, judged out because…").

The gate goes in as a third write gate beside the two existing ones:

1. **After the fossil guard**, take the pool: every ticker with a fresh `ScoreStore` row (inside `STALE_SCORE_DAYS`), plus core names and pins.
2. **Judge the pool.** Look up cached verdicts. Send names with no verdict to the model, inside a small per-scan budget (below).
3. **Rule on coverage** while writes are still frozen. Pass, or preserve the board through the existing `_finish_preserved_run` path.
4. **Rank only eligible names.** This needs a small `ScoreStore` change: `get_top_by_blended` takes an allowed set and filters *before* it sorts and cuts. Filtering the top-2N list afterwards would be a bug: on AI Frontier the in-mandate names sit far down the list (ANT at 419), so the 2N cut would drop them before the gate saw them.
5. The rebuild continues as today: core first, top N eligible, sector balancing, social enrichment.

The `_gated` flag that defers `remove_poor_performers` becomes the union of all three gates, so a mandate block preserves a board that nothing in this run has touched.

**Order of precedence on the board:** Greg's exclude beats everything. Then core and pinned names, always on the board. Then eligible names by blended score. Held positions are unaffected; the gate only decides what may be added.

## What the board is ranked by afterwards

Within eligible names, ranking stays the existing blended composite (composite + 0.3 × day-over-day delta). Two reasons:

- the gate fixes the main problem by removing about 400 off-mandate competitors, and the score still does useful work ordering liquid, trending names inside the theme;
- changing the score for one desk is a factor decision with its own evidence rules.

**New listings and the neutral 50.** ANT's 50s on quality and earnings mean "unknown", not "mediocre", but the board cutoff (59.2) makes unknown cost about as much as mediocre. My call for the first version: leave the scorer alone. Once the off-mandate names are gone, the eligible pool may be no bigger than the board (we'll know after the shadow pass), and then every eligible name is on the board and the score only orders it. If ANT still misses, a pin fixes it in one click. If it keeps happening, the principled fix is to average over the factors a name actually has rather than impute 50. That's a scoring change, and it's question 6.

**Sector cap, checked on the server 2026-12-18:** AI Frontier's config has `discovery.watchlist.max_sector_pct: 25`, but after today's rescan Technology holds 48 of 77 board names, so the cap is not trimming in-mandate tech names in practice. No change proposed; recheck it in the shadow pass.

## The judgement

### Input

For each company: ticker, long name, sector, industry, market cap, and Yahoo's business summary (capped at about 1,500 characters, which holds the business description). All of it is read through `metadata_cache`, never by opening `stock_info_cache.pkl`.

The gate needs one small read-only helper there, `metadata_cache.company_facts(tickers)`, that returns these descriptive fields from any record, **ignoring the 30-day fundamentals TTL**. A company's description doesn't go stale the way its margins do, and `info_view()` deliberately hides everything but sector on a stale record. A ticker with no record at all is **waiting**, not judged. The nightly ingest's fundamentals slice fills missing records as it does today.

When the summary is missing (common for a one-month-old listing), the model judges from the name and industry and may use what it knows about the company. That verdict is marked `basis: name_only` and shown as such. When the description later arrives, the facts hash changes and the name is judged again automatically.

Checked on the server 2026-12-18: ANT's record is complete — "Anthropic, PBC", Technology / Software - Application, market cap about $1.73T, a 1,438-character business summary, margins present (no earnings growth yet). So it would be judged from its description, not name-only.

### The question asked

The prompt is the same for every desk; only the DNA changes:

- "Here is a desk's mandate. Judge whether each company's business falls inside the universe this mandate describes. Judge the business, not the stock: ignore valuation, price moves, timing and quality, which are judged later. Use the scope parts of the mandate (what kinds of companies), not its style parts (horizon, sizing, risk)."
- **in**: core business clearly inside the mandate's scope;
- **out**: clearly outside, or (for a DNA like AI Frontier's) an AI user rather than an AI business;
- **borderline**: a material but non-core part of the business is inside, or the description isn't enough to tell.
- Per company it returns: verdict, reason (one sentence, at most 25 words), basis (description or name only).

It's a direct three-way verdict, not the five-facet rubric the November test used. That rubric was written for one DNA and derived the verdict by code. A gate that serves any desk can't hard-code facets. The cost is less auditability per question; the one-line reason and Greg's review make up for it.

**Borderline is eligible by default** (my call, question 1). A borderline name is by construction near the theme: a utility with data-center power contracts, an industrial selling cooling systems. The DNA names power and cooling explicitly, so excluding borderline names would cut exactly the edge of the theme the PM should get to weigh. The PM sees the DNA and decides. A desk can set `borderline: exclude` instead.

### The call

- **Model: Claude Sonnet 5.5** (`claude-sonnet-5-5`), held in a local `_MANDATE_MODEL` constant, the way `screener_provider.py` holds its own model. This follows the stakes tiers: the gate shapes the PM's menu but makes no trade, so it is mid tier. It does not use the desk's PM model: the PM model may be OpenAI (MAX) or change with a desk setting, and verdicts should stay comparable across a desk's DNA versions. Haiku 5.5 would cost about 5 cents a pass but agreed with Sonnet only 73% on the earlier test before the rubric fix. Question 2.
- **Structured output** (`output_config.format` with a JSON schema whose verdict is an enum). The response must answer every ticker sent, exactly once. Anything else counts as a failed batch.
- **Batches of 40 companies** per request, effort `medium`, up to 4 requests at once for a full pass. Each request runs on the scan's bounded pool, which shuts down before scan health is written, so the thread-leak gate (G6) isn't tripped.
- **Synchronous, not the Batch API.** The Batch API halves a cost that is already about a dollar, but returns at an unpredictable time, and a new desk's first board waits for it.

### Cost (Anthropic list prices: Sonnet 5.5 $2 in / $10 out per million tokens)

Per company, about 350 input tokens (header plus summary) and about 100 output tokens including thinking. Per batch of 40: about 15K in, 4–5K out.

| Pass | Names | Requests | Sonnet 5.5 | Haiku 5.5, for comparison |
|---|---|---|---|---|
| AI Frontier first pass, after the ETF fix | ~560 | 14 | about $1.10 | about 5 cents |
| Same, with the 414 ETF names still in | ~970 | 25 | about $1.90 | about 9 cents |
| A daily scan, new names only | 0–20 | 0–1 | 0–5 cents | under 1 cent |
| A DNA edit (full re-pass) | ~560 | 14 | about $1.10 | about 5 cents |

At about 2–3 minutes with 4 requests running at once, a full pass is too long for a scan's 240 s budget alongside everything else, so full passes run as their own job (next section). Expected monthly cost per gated desk: about $1–2, plus about $1 per DNA edit. These are estimates; the shadow pass measures the real numbers.

Two hard caps per desk, in config: names per pass (default 3,000) and dollars per day (default $5). Hitting either leaves the remaining names waiting and says so in scan health. Spend is computed from each response's token usage and a local price table, as `talk_chat.py` does.

## When judging happens

- **Full pass, as its own background job** (`mcr mandate judge <desk>`, and a dashboard button). Runs when the gate is first turned on, at birth, and immediately after a DNA edit is saved. It shows its estimated cost before it starts. Judging only needs company facts, not bars, so it runs over the desk's universe plus its scored pool.
- **Incremental, inside each scan:** names in the pool with no verdict for the current DNA hash, at most 80 names (2 requests) and 45 seconds. Whatever doesn't fit waits for the next scan or job.
- **Re-judging:** a verdict is reused while the DNA hash, the company's facts hash (name, industry, summary) and the prompt version all match. A verdict older than 180 days is re-judged in the background. A changed facts hash (a pivot, a new listing's first description) re-judges at the next scan.

Turning the gate on authorizes these automatic daily calls up to the caps. That should be said plainly in the settings line that turns it on.

## Storage

All runtime files are per desk, under the existing gitignore rule for `data/portfolios/*/*.jsonl`.

- **`mandate_verdicts.jsonl`**, append-only, one verdict per line: `dna_hash, ticker, verdict, reason, basis, facts_hash, prompt_version, model, judged_at`. The latest line wins for each (dna_hash, ticker). Appends happen under a file lock, with an occasional rewrite that drops superseded lines and DNA hashes more than five versions old. Keeping old hashes means a DNA rollback (Talk First keeps dated DNA versions) gets its old verdicts back for free.
- **`mandate_overrides.jsonl`**, append-only event log: `ticker, action (in | out | clear), note, at`. Overrides are Greg's word, so they survive DNA edits; after an edit, the panel lists them for review.
- **Core pins** stay in the existing `core_watchlist.jsonl`.
- The DNA hash is SHA-256 of the whitespace-normalized DNA text. Paths are resolved per call from `MCR_DATA_DIR`, not a module constant (the ScoreStore isolation lesson). Lookups go through `cache_layer.cache_key()` and a `CacheLogger("mandate_verdicts")`, per the caching rule in `docs/development-notes.md`.

Forks don't copy the parent's verdicts. Desks stay separate, and a fresh pass costs about a dollar.

## Failure modes

This is the part that matters most in this codebase. The rules:

1. **Only a valid answer is saved.** A verdict is written only for a ticker that was sent, in a response that passed the schema. Timeouts, refusals, rate limits, malformed JSON, a missing ticker in a batch: those names stay unjudged, are retried next time, and are counted in scan health. An empty or failed result is never cached (the screener empty-cache lesson).
2. **Coverage rules the board, not the clock.** After judging, the gate counts the pool: judged, waiting, failed. It passes only if:
   - at least 95% of the pool has a verdict for the current DNA hash;
   - at least 20 names are eligible (or the desk's minimum healthy board, if lower);
   - the eligible count hasn't collapsed below half of this desk's median over its last five healthy gated scans (catches a prompt or model fault that suddenly says "out" to everything). Only scans under the same DNA and the same borderline setting count: a blocked scan never joins the history, so comparing across an edit that legitimately halves the count would keep the old board forever (AI Frontier, 2026-12-18).
   - clear fits take board slots first and borderline names fill what's left; the sector cap drops borderline names first too (Greg, 2026-12-18).

   A failure on any of these preserves the previous board exactly as the existing gates do: no board rewrite, no removal events, no backup minted. Scan health records the run as degraded, with a plain reason such as "mandate gate: 212 of 557 names have no verdict (model unavailable); board kept".
3. **Under 5% waiting, the board is built** from judged names, and the waiting few are simply not eligible yet. A brand-new listing waits a day at most. This is the one place a partly judged run writes a board, and the health record says how many names were waiting.
4. **Model unavailable at scan time:** nothing new gets judged, cached verdicts still work, and rule 2 or 3 decides. Most days that means a normal board with a handful of new names waiting.
5. **DNA edited:** the new hash has no verdicts, so the next scan keeps the old board (health: "board built under the previous DNA; re-judging") while the full-pass job, started when the edit was saved, runs. When it finishes, the next scan rebuilds.
6. **First gated scan of an existing desk:** the board's make-up changes a lot by design, so that one rebuild is marked `force_rebuild` and the board-swing gate (G3) doesn't flag it. Switching a desk from shadow to enforce is refused until a full pass exists for its current DNA.
7. **New desk with no board yet:** if the first pass fails, the desk is still born (birth is never undone by a scan failure, as today), its board is empty, scan health says why, and the dashboard offers a retry. An empty board is honest; a board of unjudged names isn't.
8. **Corrupt or unreadable verdict file:** treated as no verdicts, which makes rule 2 preserve the board. It is logged as an error and the file is moved aside. It never raises inside the scan or the desk's API routes (the telemetry-can-500 lesson).
9. **The PM is not told about gate health.** Scan health is operator telemetry; the PM picks from what it is given.

Scan health gains a `mandate` block: mode, DNA hash, pool, in, out, borderline, waiting, failed, overrides applied, requests, tokens, cost, model, coverage, status. It is appended to history, so the collapse check has its medians and Greg can see cost over time.

## Turning it on

Config, validated by `portfolio_config` and read in one place:

```jsonc
"mandate_gate": {
  "mode": "off",              // "off" | "shadow" | "enforce"
  "borderline": "include",    // or "exclude"
  "max_names_per_pass": 3000,
  "max_usd_per_day": 5.0
}
```

- **off** (the default for every existing desk, and the absent-key behaviour): the scan runs byte for byte as today. A regression test pins this.
- **shadow:** judges and records what the board *would* be (`mandate_shadow.json` and the health block) but builds the board as today. This is how a desk is checked before anything changes.
- **enforce:** the gate decides eligibility as described.

The validator refuses `shadow` or `enforce` on a desk with an empty DNA.

## Greg's view and controls

Both views (Classic and Liquid Metal) get the same Mandate section on the desk's Watchlist:

- **One summary line:** "Judged against this desk's DNA (saved Dec 18): 212 in, 27 borderline, 318 out, 0 waiting." Plus the last pass's cost.
- **Excluded list:** the "out" names, sorted by score, so the first rows are the most tempting exclusions. Each row shows ticker, name, score, rank it would have had, and the reason. Borderline names get their own list.
- **Search** across every judged name, for "why isn't ANT here?". The answer is one of: judged out (reason), waiting, eligible but below the cutoff (rank shown), or not in the universe at all. That last case is the one the gate can't fix, and saying so plainly matters.
- **Per-name actions:** *Count as in*, *Count as out*, *Clear my override*, *Always on board* (a core pin), *Remove pin*, *Judge again*.
- **Run a full pass** button, showing its estimated cost first.

New API, thin routes over a new `scripts/mandate_gate.py` that holds the logic:

- `GET /portfolios/{id}/mandate`: the summary plus the judged list, joined with current scores and board status at read time (no new fields in `watchlist.jsonl`, so no schema drift).
- `POST /portfolios/{id}/mandate/pass` and a status route: start and follow a full pass.
- `PUT /portfolios/{id}/mandate/overrides/{ticker}`: in, out or clear, with an optional note.
- `PUT` and `DELETE /portfolios/{id}/core/{ticker}`: the **first API for core pins**. Today `core_watchlist.jsonl` (`data_files.get_core_watchlist_file`) can only be edited by hand. Writes take the desk lock and replace the file atomically. A pin and an "out" override on the same name are refused as contradictory.

Design rules apply: a plain list and plain words, no coloured edges or status dots.

## The PM's top 50

With the gate on, every name on the board is in or borderline, so the PM's top 50 are all on-theme. That alone fixes most of what Greg saw.

But if the eligible pool is larger than 50, ANT could be eligible, on the board, and still outside the PM's detailed 50 because of its neutral scores. A core pin puts a name on the board, but it doesn't buy it a place in the PM's 50 (the menu is sorted by score at Analyze). Two options, both existing switches or small additions, both Greg's call (question 4):

- turn on `candidate_tail_prompt` for AI Frontier, so names 51–200 reach the PM as compact lines (an existing, tested switch);
- give pinned names a guaranteed detailed card (a small prompt-menu change, behind the gate's flag).

Done on AI Frontier 2026-12-18 (Greg's OK): `candidate_tail_prompt: true`, so every board name reaches the PM. The guaranteed card can wait until pins are in use elsewhere.

A borderline name could carry its one-line reason into the PM's card so the PM knows it's a judgement call. That's a prompt change and is left for later.

## Creation interview and birth

- **Stop writing an enabled ETF source with an empty list.** Birth should write `etf_holdings.enabled: false` when the interview produced a screener and named no ETFs. (The provider's "empty means all" is being fixed separately; this makes birth correct on its own.)
- **With the gate, recall matters more than precision upstream.** The gate supplies precision, so the interview can screen at sector level instead of guessing narrow industries, and may name thematic ETFs (SMH-style), chosen only from a vetted list whose holdings the provider can actually fetch. That avoids a repeat of invented screener names. This is a change to the interview prompt and should follow the gate, not come with it. Universe size drives cost (about $2 per 1,000 names judged), so a 2,000-name ceiling stays.
- **Companies the interview names** (`curated_tickers`) are judged like everything else. Any judged out are shown first in the panel ("named at creation, judged out"). That disagreement is a useful check on both the interview and the gate.
- **Birth order for a gated desk:** `day_zero` scans in shadow mode (scores, fills missing facts), runs the full pass, then rebuilds the board in enforce mode without re-scanning. If the pass fails, the desk is born with an empty board and a retry, as in failure mode 7.
- **New desks by default:** per the house rule, new behavior is opt-in at creation. Greg decided (2026-12-18): the gate is on, enforcing, for every new desk from birth.

## Rejected alternatives

- **Finer industry lists.** No industry list can say "exclude companies that merely use AI".
- **An "AI exposure" factor in the composite score.** It blends the theme into a score, so a high-scoring Altria could still rank. It's also a factor change, which needs efficacy evidence it can't have yet.
- **Showing the PM the whole watchlist.** That doesn't change what's on the board, makes the PM's prompt bigger, and leaves the PM anchored on a ranking that doesn't know the theme.
- **Gating the universe before scoring.** It hides what was excluded, and lets a gate failure shrink the universe, which then trips the coverage and scored-ratio gates for the wrong reason.
- **Embedding similarity against the DNA.** Cheaper, but gives no readable reasons and needs a threshold tuned per DNA.
- **One shared verdict cache across desks.** Desks with the same DNA could share, but per-desk files keep desks separate for about a dollar each.

## Tests

The rules in `.claude/skills/verifying-changes` apply: `MCR_DATA_DIR` for the `.info` cache, `score_store.DEFAULT_DATA_DIR` patched at module scope before any `ScoreStore` exists, all four `StockDiscovery` cache attributes reset, no Yahoo, nothing written under `data/` (the root `conftest.py` enforces the last two). The model client is injected and stubbed in every test; no test makes a real call.

- **Flag off:** a desk without `mandate_gate` builds a byte-identical board and makes no model call.
- **Shadow:** the board is unchanged, and the shadow file and health block are written.
- **Enforce:** off-mandate names can't rank. An in-mandate name ranked below the old top-2N cut still makes the board (the `get_top_by_blended` filter-before-cut test, built from AI Frontier's shape: ANT at 419 of 516).
- **Precedence:** exclude beats pin, pin beats score; held positions untouched; pin plus "out" refused.
- **Never cache a failure:** timeout, refusal, malformed JSON, a batch missing one ticker, an extra unknown ticker. Assert nothing is written for the failed names and they're retried next run.
- **Coverage gate:** 94% judged preserves the board, with no rewrite, no removal event and no backup (reuse the Stage 3 frozen-write assertions); 96% builds it; a collapse to under half the median preserves it; zero eligible preserves it.
- **DNA edit:** new hash, board preserved, health reason set; rollback reuses the old hash's verdicts without a call.
- **Facts change:** a new description re-judges; a name-only verdict upgrades when the summary appears.
- **First enforce run:** `force_rebuild` is set and G3 doesn't fire; enforce is refused without a full pass.
- **Corrupt verdict file:** no raise, board preserved, file moved aside, desk API routes still answer.
- **Caps:** the per-day dollar cap and names-per-pass cap stop judging and leave names waiting.
- **Concurrency:** a full-pass job and a scan appending at the same time lose no lines (a real parallel test, not a happy-path call).
- **Threads:** the judging pool is shut down before `scan_health.finish`, so G6 stays quiet.
- **API:** override and core-pin routes, lock and atomic write, the contradictory-pin refusal.
- **Birth:** with the interview's screener and no ETFs, birth writes `etf_holdings.enabled: false`; `day_zero` runs shadow scan, pass, then enforce rebuild.
- **Dashboard:** the panel in both views, verified in the browser, every displayed word read in each state (waiting, failed, empty, preserved).

`scripts/watchlist_manager.py` doesn't trigger the integration-suite rule, but `stock_discovery.py` does if it is touched. The plan should avoid touching it. If it can't, the integration suite runs before and after.

## Rollout

Each step needs Greg's go; releases go out through `mcr-release`, and a git push is not a deploy.

1. **Release A (the next vNN after the ETF fix):** `mandate_gate.py`, `metadata_cache.company_facts`, the `ScoreStore` filter, the scan wiring (off, shadow and enforce), API routes, the core-pin API, the panel and the on/off setting in both views, the birth ETF fix, and the gate on by default for new desks.
2. **First passes on the three narrow-theme desks, paid (about $3.20 together), separately approved,** then enforce on `aifrontier`, `agenteconomy` and `paperworkarbitrage` (config changes Greg approved 2026-12-18). The coverage rules keep each desk's current board until its pass is complete. Greg reads each desk's excluded list after the first gated scan and overrides what's wrong; if more than about one in ten verdicts among the top 100 names by score is wrong, fix the prompt.
3. **Watch a week:** cost, waiting counts, board swings, and whether ANT, NVDA, MSFT, TSM and AMD are on AI Frontier's board and reaching the PM.
4. **Later, each separately:** the interview's wider screens and thematic ETFs; other desks turn the gate on from Settings when Greg chooses.

The server's job runner and its email observer may need to know about the new full-pass job; check `deploy/private-hosted/DEVELOPMENT.md` and the timer notes before the release.

## Greg's decisions (2026-12-18)

1. **Borderline names:** eligible, and marked as borderline.
2. **Model:** Sonnet 5.5. A Claude call is fine on desks whose PM runs on OpenAI.
3. **New desks:** the gate is on for every new desk from birth (not after a two-week trial).

4. **Existing desks:** no shadow period. The gate is **enforced** from the release on the three narrow-theme desks — `aifrontier`, `agenteconomy`, `paperworkarbitrage` (about 1,600 names, a first pass of about $3.20). Every other desk gets it as an option in Settings (both views), off until Greg turns it on. Shadow mode stays in the code as an operator tool but is not part of the rollout.
5. **New listings / missing data:** wait. About 222 of AI Frontier's 930 scored names (189 of Durable Value's 537) got a flat 50 on quality and earnings although their cached Yahoo data is complete and fresh (TSM, AMD, LMT, PNC) — a plumbing bug, fixed separately. After that fix, count the names that genuinely lack data and decide then whether to score them on the factors they have.

## Still open

- The first passes are paid calls; each needs its own yes when Release A is live.

Settled 2026-12-18: the PM tail is on for AI Frontier; the sector cap isn't trimming its tech names, so it stays.

## Amendment, 2026-12-18: the PM sees the ruling

On an enforcing desk every candidate in the PM brief (detailed rows and the compact tail) carries `mandate_verdict` and `mandate_reason` as citable typed facts, with one `MANDATE KEY` line (`ai_allocator._apply_mandate_facts`, fed by `mandate_gate.pm_verdicts`). Before this the PM saw only a 140-character Yahoo description, and Fable 5.2 skipped GOOGL, MSFT, AMZN and META on AI Frontier for lack of evidence the gate already had. Pins and "in" overrides read as in. Holdings are never shown a verdict, because the gate never sells. Off or shadow desks get a byte-identical brief.
