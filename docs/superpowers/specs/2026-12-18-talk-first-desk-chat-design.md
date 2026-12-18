# Talk First: a conversation with a desk's PM that ends in a run plan

Status: design agreed with Greg on 2026-12-18, his three open questions answered. Not built; next step is an implementation plan.

## Why

Sometimes Greg has something on his mind before an Analyze:
- a view on the market ("be aggressive buying today, the whole market is down");
- a worry about a holding;
- a direction he wants to push the desk.

Today the only way to say any of this is to edit the DNA, which is permanent and blunt, or to veto proposals after the fact.

Talk First gives him a conversation with that desk's PM before the run. The PM checks his premise against the desk's real data, pushes back where it disagrees, and turns the conversation into a concrete plan for the next run.

## Goals

- **A "Talk first" action beside Analyze on every desk,** in both desktop views (Classic and Liquid Metal). It's a side door: the plain Analyze button stays exactly as it is.
- **A multi-turn chat with that desk's PM.** It sees what an Analyze brief sees, at minimum:
  - the DNA;
  - current holdings with prices, stops and P&L;
  - the watchlist and top candidates;
  - recent trades;
  - operator vetoes;
  - recent decisions and journal entries;
  - the market context the desk's PM gets.

  It changes nothing.
- **The chat ends in a run plan Greg approves** or edits before it is used.
- **The plan goes into the next Analyze's PM brief** for that desk.
- **Trade Review shows the plan next to the proposals,** with any departure from it listed first.
- **The PM can propose a DNA change.** It's shown before and after with its evidence, approved separately from the plan, and saved as a dated version that can be rolled back.

## Non-goals

- No trading, config writes or Analyze launches from inside the chat. The chat only reads.
- No change to approval: every trade still goes through Trade Review.
- No change to stop, sizing, risk-layer or guard rules. A plan never overrides them.
- No phone chat in the first version. The phone must not break, and it may show that a plan exists.
- No cross-desk conversation. One chat is about one desk (desks are separate entities).
- No telegram entry point in the first version.

## Anti-goals: it fails even if it works when…

- **The PM obeys a plan blindly** after the world moved between the chat and the run.
- **The PM quietly ignores the plan,** which makes the chat pointless.
- **Approving a plan silently edits the DNA.**
- **Steered runs become indistinguishable from unsteered ones** in the record. Desk performance must stay attributable.
- **The chat cites numbers the books don't support.** The ledger is the authority, not the journal.

## Decided by Greg

- **When it's used:** only when he has something on his mind or wants to push the desk somewhere. It's a side door, not the normal flow.
- **Plan force:** follow it closely, with a narrow, visible exception.
  - **Limits** (don't touch X, keep N% cash, no new names) are followed strictly. If one can't be followed, for example a breached stop on a name the plan said to leave alone, the PM says so.
  - **Goals** (find an energy name, trim SPCX) are attempted. Coming back with nothing, and saying why, is acceptable; forcing a bad trade to satisfy a goal is not.
  - **Departures** are allowed only when something changed between the chat and the run: a price gap, a stop trigger, news, or a safety check blocking a trade. They are shown first in Trade Review as "The plan said X; I proposed Y because Z."
- **Timing:** a plan applies to the next Analyze of that desk, whenever it runs: after hours, over a weekend or days later. It does not expire. Greg will usually run Analyze seconds after approving the plan. If time has passed, the chat-time baseline (section 2) lets the PM see what moved, and the departure rule covers it.
- **DNA:** a conversation may change the DNA, but only as its own explicit proposal and approval. A dated version history is kept, with rollback. A rollback restores both the DNA text and the settings that came with that version (market cap range, number of positions, stop % and the rest).
- **Limit enforcement (first version):** the PM follows limits, and Trade Review flags any proposal that breaks one. MCR does not automatically remove such trades yet.
- **Model:** `claude-opus-5-5` at effort `high` for the chat, whatever model the desk's PM runs on. The run itself uses the desk's own model, as today.

## How it works

### 1. The chat
- **Opening it:** "Talk first" opens a chat panel on the desk.
  - **Classic:** a panel or drawer on the desk page.
  - **Liquid Metal:** a window in the world style.
- **Context:** the first message carries the desk context. Most of the Analyze brief is built inline in `_build_allocation_prompt` (`ai_allocator.py`), from a live pipeline that fetches prices, scores the watchlist and writes mission state. The chat must not run that pipeline.
  - **Read-only sources:** build the chat context from the books (ledger first), the read-only `mission.read_view`, and the last Analyze's presented candidates, labelled with their as-of time.
  - **Reuse:** reuse the standalone builders: `veto_block_for`, trade history, observations, `format_pm_block`, `strategy_change_block`.
  - **Refactor:** move the positions and candidates rendering out of `_build_allocation_prompt` into functions both paths call, so the wording matches.
  - **Labelling:** label journal text as the PM's own notes, not facts.
  - **Caching:** put the context in the system prompt with prompt caching, so later turns re-read it cheaply. Caching is new to this codebase.
- **The call:** Messages API, adaptive thinking, `output_config.effort: "high"`. The API has no streaming endpoint today: the live Analyze view polls a progress file. The first version may poll the same way, showing the thinking summary as it arrives. Server-sent streaming is optional new infrastructure.
- **Refusals:** check `stop_reason` for `refusal` and show it plainly. Server-side fallbacks (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`) are wanted. The repo pins `anthropic==0.78.0`, so the builder must confirm the pinned SDK can send them, through `betas` and extra body fields, before relying on it.
- **Spend ceiling:** $3.00 per chat, worked out from each response's `usage` at Opus 5.5 prices and enforced server-side before each turn. (Changed 2026-12-18 from a 150K-input-token ceiling: counting cache reads, that stopped a chat after 3-5 messages, well short of the 6-10 the cost estimate assumes.)
- **Storage:** chats are saved per desk, for example `data/portfolios/{id}/talk/{chat_id}.jsonl`, append-only.
- **Ending the chat:** a "Make a plan" button, or the PM offering one, produces the plan card.

### 2. The plan
- **Structured output** with:
  - `limits`: a list of strict constraints;
  - `goals`: a list of attempted intents;
  - `notes`: free text;
  - `created_at`, `chat_id`, `desk`, and the model that wrote it.
- **Approval:** Greg can edit the card's text before approving. Only an approved plan is stored, as the desk's single active plan, for example `data/portfolios/{id}/talk/active_plan.json`. A new approval replaces it.
- **Item shape:** each limit and goal is `{text, tickers?: [...]}`. The text is quoted verbatim; the tickers let Trade Review link the item to proposals.
- **Baseline:** the plan stores the chat's as-of time, plus the price, stop and held shares for every ticker it names. The run's PM can then tell what changed since the chat.
- **Retiring:** a plan is consumed by exactly one Analyze run, which records the plan id in its decision trace. It is consumed only when a PM call finishes and its output parses. A mechanical fallback, or a run refused by the lock, leaves the plan active.
  - Any mode consumes it. Goals the mode can't reach are reported as "not done: mode".
  - Discarding the run does not revive the plan.
  - After that it is retired: kept in history, no longer active.
- **After approval:** the plan card offers "Approve and Analyze", which starts the run straight away, next to a plain "Approve" that leaves the plan waiting for the next Analyze. My call.
- **Reuse:** one click on the desk reactivates the most recently retired plan, for example after a discarded run.

### 3. The run
- **Brief block:** when an Analyze starts and the desk has an active plan, the brief gets an OPERATOR PLAN block. It quotes the plan verbatim as Greg's, and states the limits/goals/departure rule above as the rules of use.
  - Keep it factual, like the operator-veto block, which states facts and stops. It must not editorialise beyond those rules.
- **The 60-second cache:** `analysis_service.analyze` returns a cached run younger than 60 seconds. It must skip the cache when the active plan is newer than the cached slot.
- **Block admission:** the OPERATOR PLAN block sits outside the four admitted sections in `call_plan`, or gets its own admission limit.
- **PM output:** the PM's output gains a plan response. On Claude desks it goes in the `pm_contract` schema: `obj()` makes every property required, so pass a second schema when a plan was given and record a new `SCHEMA_VERSION` for those runs. OpenAI desks (`call_openai_response` and `_parse_json`) have no schema, so they are prompted for it and checked after parsing. Both paths are needed.
  - **If the response is missing or invalid,** the run does not fail; failure would mean sells only. Keep the trades and mark the response missing, the way `portfolio_thesis` and `decision_notes` are handled in `parse_plan`. Trade Review then shows "The PM did not respond to the plan" first.
  - **What the response contains:
  - for each limit: followed, or not followed and why;
  - for each goal: done, partly done or not done, and why;
  - any departures.

  Required when a plan was given; absent otherwise.
- **Unchanged:** guards, stops, sizing and execution don't change.
- **Guard drops:** the guards run after the PM answers, so the PM can't report a trade a safety check removed. The system adds those departures itself: a validation drop that touches a ticker the plan names is listed as a departure, with the guard's reason.
- **Recording:** `steered: true` and the plan id go in the slot's `pending_journal` and in new `DecisionTrace` fields and its index line, so later scorecards can split steered and unsteered runs. The journal is written only on execute or commit, which is why both places are needed.

### 4. Trade Review
- When the batch came from a steered run, show the plan and the PM's plan response above the proposals, with departures first. This goes in both desktop views.
- The plan and the response travel in the serialized slot, not `latestCall`. Liquid Metal reads the thesis from `latestCall` today, so its Trade Review needs the new field wired in.

### 5. DNA proposals
- **Proposing:** the PM may propose a DNA edit during the chat. Its output is `{new_dna, why, evidence: {trades, from, to}}`, which states how many trades and what period the change rests on.
- **Turning it into settings:** applying it goes through the existing `POST /dna/proposal` flow, which runs `interview_mandate` and `dna_change.build_proposal` to work out the setting changes (before / after / why), then the Settings apply path. That is a second paid AI call, and the UI says so.
- **Versions:** add a DNA version history. Every DNA change, from Settings or from a chat, appends `{dna, changed_at, source, chat_id?}` to `data/portfolios/{id}/dna_history.jsonl`.
  - Hook the append into `update_portfolio_config`, which covers both Settings views. `UpdateConfigRequest` gains an optional `source` and `chat_id`.
  - Record desk creation and forks too, and seed a `baseline` entry on the first write so existing desks can roll back.
  - A rollback in Settings applies an earlier version through the same validated config route; it triggers a rescan, which is fine.
  - Each history entry therefore stores the DNA-derived settings alongside the text (the fields `dna_change` maps), and a rollback restores both.
  - Today only `strategy_dna_changed_at` is kept, so history is new work.

## Cost

These are my estimates, not measured. A 6–10 message chat costs about $0.50–$1.50, and a long one $2–3. Opus 5.5 costs $4 per million tokens in and $20 out, and cache reads $0.20. The run costs what an Analyze costs today. A $3.00 per-chat spend ceiling, shown in the UI, stops a runaway chat with a clear message.

## Left to the builder

- **Chat UI layout** in each view, within the design rules:
  - no coloured accent edges on cards;
  - no status dots beside names;
  - no fat or split pills;
  - no tracked ALL-CAPS tags.
- **Exact prompt wording** for the chat system prompt and the OPERATOR PLAN block, within the rules above.
- **Whether the chat uses read-only tools** to fetch deeper history on demand, or only the preassembled context. Start with preassembled context; add tools only if conversations clearly need them.
- **Tuning the spend ceiling** after real chats, starting at $3.00.

## Builder's calls (settled by me, 2026-12-18; Greg can overrule)

- When a plan counts as consumed, what Discard and reuse do, and the "Approve and Analyze" button, and how Analyze modes use it (section 2).
- The chat-time baseline stored with the plan, and the item shape `{text, tickers?}` (section 2).
- A missing or invalid plan response keeps the trades and is flagged, rather than failing the run (section 3).
- A scheduled Analyze, if it is ever turned on, counts as "the next Analyze". It is off today (`auto_analyze: false`).
- The chat is fed from the books, the read-only mission view and the last Analyze's candidates, not from a fresh scan (section 1).

## Answered by Greg (2026-12-18)

1. Plans apply to the next Analyze whenever it runs, after hours and weekends included; no expiry.
2. Limits: the PM follows them and Trade Review flags breaks. No automatic removal in the first version.
3. A DNA rollback restores the text and the settings derived from it.

## Verification

- **Tests:**
  - the plan block appears only when the desk has an active plan;
  - a plan made days earlier is still used, with its baseline printed;
  - a plan is consumed once;
  - the schema requires a plan response only when a plan was given;
  - DNA history appends on every change, and rollback applies through the config route;
  - the chat endpoint never writes config or books.
- **In the browser,** in both desktop views:
  - chat, make a plan, approve it, run Analyze;
  - Trade Review shows the plan and the response;
  - the phone doesn't break.
- **Real-model test:** one real chat and one steered Analyze on a desk Greg picks. These cost money, so ask him first.
