# Talk First Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Greg asked (2026-12-18) for this feature's design and build work to run on `claude-opus-5-5`, not Sonnet.

**Goal:** A "Talk first" side door on every desk: a read-only chat with the desk's PM that ends in a run plan Greg approves, which steers exactly one Analyze, is shown beside the proposals in Trade Review, and can also produce a separately approved, versioned DNA change.

**Architecture:** Five phases, each shippable alone. Phase 1 adds a DNA version history behind the existing validated config route. Phase 2 adds the plan store, the OPERATOR PLAN brief block, the PM's plan response (Claude schema path and OpenAI prompt path), one-shot consumption, steered-run recording and the Trade Review display, all testable with a plan written by hand through `mcr plan`. Phase 3 adds the chat backend: a frozen, read-only context built from the books, the mission view and the last Analyze's recorded sections, and a cached, streamed Opus 5.5 call with server-side fallbacks. Phase 4 adds the chat UI and plan card in both desktop views. Phase 5 lets the chat draft a DNA change that goes through the existing `POST /dna/proposal` and `PUT /config` flow.

**Tech Stack:** Python 3.12, FastAPI, `anthropic==0.78.0` (pinned, unchanged), `jsonschema`, pytest; React + TypeScript + TanStack Query + Vitest (dashboard).

**Spec:** `docs/superpowers/specs/2026-12-18-talk-first-desk-chat-design.md` (commit 2b2a36402). Its decisions are settled; this plan does not reopen them. Where the plan had to choose something the spec leaves open, the choice is marked **Builder's call** with a reason.

## Global Constraints

- Repo rules: read `AGENTS.md`, `dashboard/AGENTS.md`; before any test that touches data paths, load the `verifying-changes` skill. No test reads or writes real `data/`; the root `conftest.py` fails the run if one does. Fix leaks in fixtures, never weaken the guard.
- Modules that bind a data root at import are not covered by `MCR_DATA_DIR`: `portfolio_journal.DATA_DIR`, `api/routes/portfolios.DATA_DIR` (patch `routes._config_path` the way `tests/test_portfolio_config_api.py` does). New modules resolve `Path(os.environ.get("MCR_DATA_DIR") or <repo>/data) / "portfolios" / pid` per call, like `veto_feedback._data_dir()`.
- `portfolio_state.py` stays the only trading-data authority. The chat reads through `load_portfolio_state(fetch_prices=False, ...)` and never writes books, config, journal, mission ledger or ScoreStore. Never construct a `ScoreStore` from chat code (its constructor mkdirs).
- Opt-in by construction: no desk's Analyze changes unless Greg approves a plan for that desk; no DNA changes unless Greg applies one. The plain Analyze button is unchanged.
- No scan or pipeline-health text in any PM-facing text (the OPERATOR PLAN block, the chat system prompt). As-of times are labels on data, not health reports.
- Plans never override stops, sizing, the risk layer, validation, the constraint engine or approval.
- Chat model: `claude-opus-5-5`, `output_config.effort: "high"`, adaptive thinking with `display: "summarized"`, whatever the desk's PM model is. The run itself keeps the desk's own model.
- Server-side fallbacks: beta header `server-side-fallback-2026-07-01`, body field `fallbacks: "default"`, sent through `client.beta.messages.stream(..., betas=[...], extra_body={"fallbacks": "default"})` on the pinned SDK (verified in Task 3.1).
- Spend ceiling: `TALK_COST_CEILING_USD = 3.00` per chat, checked server-side before each model call. Cost of a call = uncached input x $4/M + cache writes x $5/M (1.25x) + cache reads x $0.20/M + output (thinking included) x $20/M, summed over every attempt in `usage.iterations`; prices live in one table keyed by the model that served the attempt, so a fallback is priced as its own model. (Replaces a 150K cumulative-input-token ceiling, which counted cache reads and stopped a chat after 3-5 messages.)
- Real model calls cost money. Unit tests mock the client (`httpx.MockTransport` or a fake client). Any step that calls a real model is marked **needs Greg's OK** and is not run without it.
- Every UI task covers Classic (`dashboard/src/control-room/...` outside `world/`) and Liquid Metal (`world/`). The phone must not break; it may show that a plan exists. No phone chat.
- Greg's design rules: no coloured accent edges on cards; no status dots beside names or status lines; no fat or split pills; no tracked ALL-CAPS tags. Follow each view's existing casing (Classic sentence case, Liquid Metal title case in headings and summaries). Read every displayed word in every state before calling a UI task done.
- Git: work on `main`, stage exact paths only, commit per task with a message ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, push. Never `git stash`, `reset --hard`, `clean`, checkout another ref, or force-push.
- Before and after any change to `scripts/unified_analysis.py`, run `.venv/bin/python -m pytest tests/integration/ -v` (AGENTS.md). Never run the full and integration suites at the same time.
- Server releases are done by Greg's main session. This plan stops at "ready for a release" at each boundary.

## Review Focus

1. **A plan is approved while an Analyze that read the old plan is still running.** Expected: the run retires only the plan it read (compare-and-swap on `plan_id`); the new plan stays active for the next run. Test: `test_retire_is_compare_and_swap` (Task 2.1) and `test_new_plan_approved_mid_run_survives` (Task 2.5).
2. **`talk/active_plan.json` is corrupt or unreadable.** Expected: the run proceeds unsteered, logs an error, and Trade Review says first that the plan could not be read; it never silently runs as if no plan existed. Test: `test_unreadable_plan_runs_unsteered_and_says_so` (Task 2.5).
3. **The plan names a ticker that was neither held nor on the last candidate board at chat time (or was sold since).** Expected: the baseline says so in words; the block still renders; nothing crashes. Test: `test_baseline_marks_unknown_ticker` (Task 2.1), `test_block_prints_baseline_for_days_old_plan` (Task 2.2).
4. **The chat reaches its spend ceiling just as Greg wants a plan.** Expected: ordinary turns stop early enough that "Make a plan" can still run once; the message says how much the chat has cost so far. Test: `test_turn_refused_when_plan_room_would_be_lost` (Task 3.3).
5. **A server-side fallback serves a turn (a `fallback` block, a different `model`), or the turn is refused.** Expected: the transcript shows which model answered or that the PM declined, and the next turn's history is echoed by the fallback rules so the API does not reject it. Test: `test_echo_drops_thinking_before_last_fallback`, `test_refusal_recorded_plainly` (Task 3.1, 3.3).

---

## File map

**Backend, new**
- `scripts/dna_history.py`: DNA version history (append, read, rollback payload).
- `scripts/talk_plan.py`: plan validation, baseline, store (active plan, history), OPERATOR PLAN block, plan-response parsing, Trade Review payload.
- `scripts/talk_transport.py`: request building, streamed call, token counting, fallback echo rules for the chat model.
- `scripts/talk_context.py`: the chat's frozen read-only desk context.
- `scripts/talk_chat.py`: chat store, ceiling, turns, plan draft, DNA draft.
- `api/routes/talk.py`: plan and chat endpoints.

**Backend, modified**
- `api/routes/portfolios.py`: `UpdateConfigRequest.source/chat_id`, history append, `GET /dna/history`.
- `scripts/portfolio_factory.py`: record birth and fork in DNA history.
- `scripts/decision_trace.py`: tolerant loading; `steered`, `operator_plan_id`; prompt-step `section_spans`, `presented_prices`; `recent_calls`, `last_prompt_sections`.
- `scripts/pm_contract.py`: `PLAN_RESPONSE`, `schema_for`, plan-aware `parse_plan` / `call_plan`, `operator_plan` admission limit.
- `scripts/ai_allocator.py`: `render_positions_block` / `render_sector_block` extraction, OPERATOR PLAN block, plan response on both providers, `AllocationResult` plan fields, spans.
- `scripts/unified_analysis.py`: read, pass, retire, record.
- `scripts/analysis_service.py`: 60-second cache skip.
- `scripts/mcr.py`: `mcr plan`.
- `api/main.py`: include the talk router.
- `PROJECT_STATE.md`: one entry per phase.

**Dashboard, new**
- `src/control-room/settings/dnaHistory.ts`, `settings/DnaHistory.tsx`, `world/windows/DnaHistoryPane.tsx`
- `src/control-room/review/planReview.ts`, `review/PlanResponse.tsx`, `world/PlanResponseWorld.tsx`
- `src/control-room/talk/planStatus.ts`, `desk/PlanStrip.tsx`
- `src/control-room/talk/talkModel.ts`, `talk/TalkPanel.tsx`, `talk/PlanCard.tsx`, `world/windows/TalkWindow.tsx`
- `src/control-room/talk/dnaDraft.ts`, `talk/DnaDraftCard.tsx` (Classic), Liquid Metal equivalent inside `TalkWindow.tsx`

**Dashboard, modified**
- `src/lib/api.ts`, `src/control-room/lib/api.ts`, `lib/types.ts`, `lib/hooks.ts`, `router.ts`
- `settings/PortfolioSettings.tsx`, `world/windows/SettingsPane.tsx`
- `review/ReviewView.tsx`, `world/ReviewWorld.tsx`
- `desk/DeskActions.tsx`, `desk/FocusTile.tsx`, `world/WorldApp.tsx`, `portfolio/PortfolioWorkspace.tsx`, `phone/PhoneDesk.tsx`
- `dashboard/test-harness/home-preview.tsx` (canned plan and chat answers for browser checks; no model calls)

---

# Phase 1: DNA history and rollback

Useful alone: every DNA change from Settings is versioned and any version can be restored with its settings. **Release boundary A after Task 1.4.**

### Task 1.1: `dna_history` module

**Files:**
- Create: `scripts/dna_history.py`
- Test: `scripts/tests/test_dna_history.py`

**Interfaces:**
- Consumes: `dna_change._FIELDS`, `dna_change.dna_sha`.
- Produces:
  - `HISTORY_FILE = "dna_history.jsonl"`
  - `SOURCES = frozenset({"baseline", "settings", "chat", "rollback", "created", "forked"})`
  - `DNA_SETTING_PATHS: tuple[str, ...]` = the five `dna_change._FIELDS` paths + `"enforce_max_positions"` + `"constraint_enforcement.max_positions"`. **Builder's call:** the last two travel with `max_positions` because the config contract rejects a finite `max_positions` without them, so a rollback that restored the number alone would fail validation.
  - `history_path(config_path: Path) -> Path` = `config_path.parent / HISTORY_FILE` (so route tests that patch `_config_path` are isolated for free).
  - `snapshot(config: dict) -> dict` → `{"dna": str, "dna_sha256": str, "settings": {path: value-or-None}, "derivation": config.get("dna_derivation")}`.
  - `append_change(config_path: Path, before: dict, after: dict, *, source: str, chat_id: str | None = None, now: datetime | None = None) -> dict | None`: returns the appended entry, or `None` when `snapshot(before)` equals `snapshot(after)` minus `derivation`. When the file does not exist yet, first writes a `baseline` entry from `before` (`changed_at` = `before["strategy_dna_changed_at"]` or `before["created_at"]` or `None`).
  - `record_birth(config_path: Path, config: dict, *, source: str, parent_id: str | None = None, now: datetime | None = None) -> dict`
  - `read_history(config_path: Path) -> list[dict]`: oldest first; each entry gains `"version"` (1-based line number). A bad line is skipped with a logged warning, never raised.
  - `rollback_changes(entry: dict) -> dict`: nested `changes` for `PUT /config`: `strategy_dna`, every `DNA_SETTING_PATHS` value (including `None`), and `dna_derivation` when the entry has one.
- Entry line: `{"dna", "dna_sha256", "settings", "derivation", "changed_at", "source", "chat_id", "parent_id"}`. Appends hold an `fcntl.flock` on the file, like `decision_trace._append_index`.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_change_seeds_baseline_then_appends(tmp_path):
    cfg = tmp_path / "config.json"
    before = {"strategy_dna": "Old", "max_positions": 12, "strategy_dna_changed_at": "2026-11-01T09:00:00"}
    after = {**before, "strategy_dna": "New"}
    entry = dna_history.append_change(cfg, before, after, source="settings")
    rows = dna_history.read_history(cfg)
    assert [r["source"] for r in rows] == ["baseline", "settings"]
    assert rows[0]["dna"] == "Old" and rows[0]["changed_at"] == "2026-11-01T09:00:00"
    assert rows[1]["dna"] == "New" and rows[1]["version"] == 2 and entry["source"] == "settings"

def test_unrelated_setting_change_appends_nothing(tmp_path): ...
    # before/after differ only in "price_facts_prompt" -> returns None, file not created

def test_settings_only_change_is_a_version(tmp_path): ...
    # same DNA, max_positions 12 -> 10 -> a "settings" entry with settings["max_positions"] == 10

def test_rollback_changes_carry_text_and_settings():
    entry = {"dna": "Old", "settings": {"universe.filters.min_market_cap_m": 50.0,
             "universe.filters.max_market_cap_m": None, "max_positions": 12,
             "max_position_pct": 10.0, "default_stop_loss_pct": 8.0,
             "enforce_max_positions": True, "constraint_enforcement.max_positions": "hard"},
             "derivation": {"dna_sha256": "x", "values": {}}}
    ch = dna_history.rollback_changes(entry)
    assert ch["strategy_dna"] == "Old"
    assert ch["universe"]["filters"] == {"min_market_cap_m": 50.0, "max_market_cap_m": None}
    assert ch["constraint_enforcement"] == {"max_positions": "hard"}
    assert ch["dna_derivation"] == {"dna_sha256": "x", "values": {}}

def test_corrupt_line_is_skipped_not_raised(tmp_path): ...
def test_chat_source_records_chat_id(tmp_path): ...
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_dna_history.py -v` → `ModuleNotFoundError: dna_history`.
- [ ] **Step 3: Implement `scripts/dna_history.py`** with the interfaces above. Raise `ValueError` for a `source` outside `SOURCES`.
- [ ] **Step 4: Run, expect pass:** same command.
- [ ] **Step 5: Commit** `scripts/dna_history.py scripts/tests/test_dna_history.py`: "Add a DNA version history".

### Task 1.2: Record every DNA change through the config route, desk creation and forks

**Files:**
- Modify: `api/routes/portfolios.py` (`UpdateConfigRequest`, `update_portfolio_config`, new `GET /{portfolio_id}/dna/history`)
- Modify: `scripts/portfolio_factory.py` (`birth`, after `_save_config`)
- Test: `tests/test_dna_history_api.py`, `scripts/tests/test_portfolio_factory_dna_history.py`

**Interfaces:**
- Consumes: Task 1.1.
- Produces:
  - `UpdateConfigRequest`: `changes: dict`, `source: Literal["settings", "chat", "rollback"] = "settings"`, `chat_id: Optional[str] = None` (validator: `chat_id` only with `source == "chat"`, and must match `^[0-9a-f]{32}$`).
  - After `atomic_write_config` succeeds: `dna_history.append_change(path, current, updated, source=req.source, chat_id=req.chat_id)`. A failure there is logged at error level and returned as `"dna_history_error": str` in the response; the saved config stands.
  - `GET /api/portfolios/{pid}/dna/history` → `{"entries": [entry + {"rollback_changes": {...}}, ...]}` newest first; `{"entries": []}` when no file.
  - `birth(...)`: `dna_history.record_birth(_config_path(pid), config, source="forked" if fork_from else "created", parent_id=fork_from)` in a try that logs and continues (a history failure must not abort an atomic birth).

- [ ] **Step 1: Write the failing tests** (patch `routes._config_path` to a `tmp_path` config built with `migrate_config_document`, as `tests/test_portfolio_config_api.py` does):

```python
def test_settings_dna_edit_appends_baseline_and_version(tmp_path, monkeypatch): ...
    # PUT changes={"strategy_dna": "New"} -> history sources ["baseline", "settings"]

def test_rollback_restores_text_and_settings_through_config_route(tmp_path, monkeypatch):
    # v1: DNA "A", max_positions 12 (enforced hard); edit to DNA "B", max_positions null (unenforced)
    # GET history -> take entries[-1] (oldest) rollback_changes; PUT with source="rollback"
    saved = json.loads(path.read_text())
    assert saved["strategy_dna"] == "A" and saved["max_positions"] == 12
    assert saved["constraint_enforcement"]["max_positions"] == "hard"
    assert history[0]["source"] == "rollback"  # newest first

def test_chat_id_without_chat_source_is_rejected(): ...      # 422
def test_history_failure_does_not_undo_the_save(tmp_path, monkeypatch): ...
    # monkeypatch dna_history.append_change to raise -> 200, config saved, "dna_history_error" present
def test_birth_and_fork_record_history(tmp_path, monkeypatch): ...  # sources "created", then "forked" with parent_id
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest tests/test_dna_history_api.py scripts/tests/test_portfolio_factory_dna_history.py -v`.
- [ ] **Step 3: Implement** the route and factory changes above.
- [ ] **Step 4: Run, expect pass**, then `.venv/bin/python -m pytest tests/test_portfolio_config_api.py -v` (unchanged behaviour).
- [ ] **Step 5: Commit** the four files: "Version every DNA change and serve the history".

### Task 1.3: Forward-compatible trace loading (rollback safety for Phase 2)

Phase 2 adds fields to `DecisionTrace` and `AiAllocatorPromptStep`. Today `_trace_from_dict` and `_step_from_dict` pass every key to the dataclass, so a build rolled back from Phase 2 would fail to load any trace Phase 2 wrote. Shipping the tolerant reader one release early makes that rollback safe.

**Files:**
- Modify: `scripts/decision_trace.py` (`_trace_from_dict`, `_step_from_dict`)
- Test: `scripts/tests/test_decision_trace_forward_compat.py`

**Interfaces:** Produces `_known(cls, d: dict) -> dict` (keys that are dataclass fields of `cls`); both loaders use it. Unknown keys are dropped silently on read (they are still on disk).

- [ ] **Step 1: Failing tests:** `test_trace_with_unknown_top_level_key_loads` (`{"steered": True, ...}` loads, fields intact) and `test_step_with_unknown_field_loads` (an `ai_allocator_prompt` step with `section_spans` loads as `AiAllocatorPromptStep`).
- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_decision_trace_forward_compat.py -v` → `TypeError: unexpected keyword`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** it and `.venv/bin/python -m pytest scripts/tests/ -k decision_trace -v`.
- [ ] **Step 5: Commit**: "Load decision traces written by newer builds".

### Task 1.4: DNA history in Settings, both views

**Files:**
- Create: `dashboard/src/control-room/settings/dnaHistory.ts`, `settings/DnaHistory.tsx` (Classic), `world/windows/DnaHistoryPane.tsx` (Liquid Metal)
- Modify: `src/lib/api.ts` (`updatePortfolioConfig(pid, changes, meta?: {source?: "settings" | "chat" | "rollback"; chat_id?: string})`), `control-room/lib/api.ts` (`dnaHistory(pid)`, `updateConfig` passes `meta`), `lib/types.ts` (`DnaHistoryEntry`), `lib/hooks.ts` (`useDnaHistory(pid)`), `settings/PortfolioSettings.tsx` and `world/windows/SettingsPane.tsx` (render the history inside the `mandate` group, under the DNA field)
- Test: `settings/__tests__/dnaHistory.test.ts`, `settings/__tests__/DnaHistory.test.tsx`

**Interfaces:**
- `DnaHistoryEntry = {version: number; dna: string; dna_sha256: string; settings: Record<string, unknown>; derivation: unknown; changed_at: string | null; source: "baseline" | "settings" | "chat" | "rollback" | "created" | "forked"; chat_id: string | null; parent_id: string | null; rollback_changes: Record<string, unknown>}`
- `dnaHistory.ts`: `sourceLabel(e): string` ("Saved in Settings", "From a Talk First chat", "Restored", "Desk created", "Forked from {parent}", "Before history began"); `isCurrent(e, config): boolean` (sha and every setting match); `restoreDiff(e, config): {label: string; now: string; restored: string}[]` using the labels in `settingsGroups.ts`.
- UI: a "DNA history" list (date, source, first line of the text); the current version is marked "Current" in plain text; each other version has "Restore this version", which opens an inline confirm showing the full text and `restoreDiff`, says "This also starts a rescan", and on confirm calls `updateConfig(pid, e.rollback_changes, {source: "rollback"})`, then invalidates config, history and DNA alignment queries. Show `dna_history_error` from the response as a warning if present.

- [ ] **Step 1: Failing tests:** `restoreDiff` lists only changed settings with the Settings labels; `sourceLabel` covers all six sources; the Classic component renders "Current" on the matching version and no restore button on it; the restore confirm text contains "rescan".
- [ ] **Step 2: Run:** `cd dashboard && npm test -- src/control-room/settings/__tests__/dnaHistory.test.ts src/control-room/settings/__tests__/DnaHistory.test.tsx` → fail.
- [ ] **Step 3: Implement** both components on the shared `dnaHistory.ts`. Liquid Metal uses `lm-sub`, `lm-lead`, `lm-btn` like `ClearMemoryPane.tsx`.
- [ ] **Step 4: Run** the tests, then `npm run lint` and `npm run build` (expect 0 errors, 0 warnings, matching the clean baseline).
- [ ] **Step 5: Browser check, both views:** start `dashboard-harness` from `.claude/launch.json`, add `__dna_history_<pid>` canned GET data to the snapshot locally (do not commit the snapshot), open Settings in Classic and Liquid Metal at ~1050px and at the 375px preset; read every word; check the console. Restore is a POST and is refused by the harness, which is expected.
- [ ] **Step 6: Commit** the dashboard files: "Show DNA history and restore a version, in both views".
- [ ] **Step 7: Update `PROJECT_STATE.md`** (Phase 1 shipped on main, not released) and commit. **Ready for a release (boundary A).**

---

# Phase 2: The plan, the brief block, the plan response and Trade Review

Useful alone: Greg can write a plan with `mcr plan set` and the next Analyze is steered, recorded and reviewed. **Release boundary B after Task 2.8.**

### Task 2.1: Plan store and baseline

**Files:**
- Create: `scripts/talk_plan.py` (store half)
- Test: `scripts/tests/test_talk_plan_store.py`

**Interfaces:**
- Produces:
  - Constants: `TALK_DIR = "talk"`, `ACTIVE_FILE = "active_plan.json"`, `HISTORY_FILE = "plan_history.jsonl"`, `MAX_ITEMS = 12`, `MAX_ITEM_CHARS = 400`, `MAX_NOTES_CHARS = 2000`, `MAX_TICKERS_PER_ITEM = 10`.
  - Exceptions: `PlanInvalid(ValueError)`, `PlanUnreadable(RuntimeError)`, `PlanConflict(RuntimeError)`.
  - `talk_dir(pid: str) -> Path` (per-call `MCR_DATA_DIR`).
  - `validate_items(items: dict) -> dict` → `{"limits": [{"text", "tickers"}], "goals": [...], "notes": str}`; strips text, upper-cases and de-duplicates tickers (`^[A-Z][A-Z0-9.\-]{0,9}$`), enforces the maxima, requires at least one limit, goal or non-empty notes.
  - `baseline_for(tickers: set[str], state, *, chat_facts: dict | None = None) -> dict` → per ticker `{"held_shares": int, "price": float | None, "stop": float | None, "source": "books" | "chat" | "unknown"}`. `chat_facts` wins (it is the chat's as-of data); otherwise held positions from `state`; otherwise `source: "unknown"`.
  - `approve(pid, items: dict, *, chat_id=None, model=None, as_of=None, chat_facts=None, edited_from_draft=False, now=None, load_state=None) -> dict`: validates; refuses a desk that is not in rotation (`PlanConflict`, same rule as `analysis_service.analyze`); builds `{"plan_id": uuid4 hex, "desk", "chat_id", "model" (or "operator" when written by hand), "created_at", "approved_at", "as_of" (defaults to now), "limits", "goals", "notes", "baseline", "edited_from_draft", "reactivated_from": None}`; writes `active_plan.json` atomically (tmp + `os.replace`) under an `fcntl` lock on `talk/.plan.lock`; appends `{"event": "approved", "plan": ...}` and, if one was active, `{"event": "replaced", "plan_id": old}` to `plan_history.jsonl`. Never touches `config.json`.
  - `read_active(pid) -> dict | None`; raises `PlanUnreadable` on bad JSON or missing keys.
  - `active_approved_at(pid) -> float | None` (epoch of `approved_at`; `None` when no plan or unreadable).
  - `retire(pid, plan_id, *, trace_id, now=None) -> bool`: compare-and-swap; only when the active plan's `plan_id` matches; appends `{"event": "consumed", "plan_id", "trace_id", "at"}` and removes the active file. Returns `False` and changes nothing on mismatch.
  - `withdraw(pid, plan_id, *, now=None) -> bool`: same CAS, event `"withdrawn"`. **Builder's call:** the spec has no way to drop an approved plan except approving another; Withdraw is the one-click undo. Flagged to Greg.
  - `reusable(pid) -> dict | None`: the most recent consumed or withdrawn plan, when no plan is active and it has not been reactivated since.
  - `reactivate(pid, plan_id, *, now=None) -> dict`: only the plan `reusable` returns (else `PlanConflict`); new `plan_id`, new `approved_at`, same items, `as_of` and `baseline`, `reactivated_from` = old id.
  - `plan_tickers(plan) -> set[str]`.

- [ ] **Step 1: Failing tests**

```python
def test_approve_writes_active_plan_and_history(): ...
def test_new_approval_replaces_active(): ...
def test_retire_is_compare_and_swap():
    a = talk_plan.approve("desk", {"limits": [{"text": "Leave IBEX alone", "tickers": ["IBEX"]}], "goals": [], "notes": ""}, load_state=fake)
    b = talk_plan.approve("desk", {"limits": [], "goals": [{"text": "Find an energy name", "tickers": []}], "notes": ""}, load_state=fake)
    assert talk_plan.retire("desk", a["plan_id"], trace_id="t1") is False
    assert talk_plan.read_active("desk")["plan_id"] == b["plan_id"]
def test_baseline_marks_unknown_ticker():
    plan = talk_plan.approve("desk", {"limits": [{"text": "No ZZZZ", "tickers": ["zzzz"]}], "goals": [], "notes": ""}, load_state=fake_without_zzzz)
    assert plan["baseline"]["ZZZZ"] == {"held_shares": 0, "price": None, "stop": None, "source": "unknown"}
def test_unreadable_active_plan_raises(): ...
def test_reusable_and_reactivate_after_consume(): ...    # reactivated plan has new id, same items, reactivated_from set
def test_only_most_recent_retired_plan_can_be_reactivated(): ...
def test_validate_rejects_empty_and_oversized_plans(): ...
def test_approve_refuses_paused_desk(): ...
def test_approve_never_touches_config(tmp_path): ...     # config.json bytes identical before/after
```

  `fake` is a `load_state` returning a minimal object with `positions` (DataFrame: ticker, shares, current_price, stop_loss) and `config`; patch `portfolio_registry.get_portfolio_meta` for the rotation check.
- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_plan_store.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit**: "Add the desk plan store".

### Task 2.2: OPERATOR PLAN block and plan-response contract

**Files:**
- Modify: `scripts/talk_plan.py` (block, parsing, review payload), `scripts/pm_contract.py`
- Test: `scripts/tests/test_talk_plan_block.py`, `scripts/tests/test_pm_contract_plan.py`

**Interfaces:**
- `pm_contract`:
  - `PLAN_RESPONSE = obj({"limits": {"type": "array", "items": obj({"item": {"type": "integer", "minimum": 1}, "status": {"enum": ["followed", "not_followed"]}, "why": string(600)})}, "goals": {"type": "array", "items": obj({"item": {"type": "integer", "minimum": 1}, "status": {"enum": ["done", "partly_done", "not_done", "not_done_mode"]}, "why": string(600)})}, "departures": {"type": "array", "items": obj({"plan_said": string(400), "proposed": string(400), "because": string(600)})}})`
  - `PLAN_SCHEMA_VERSION = "pm-plan-v1+operator-plan-v1"`; `SCHEMA_VERSION` unchanged.
  - `schema_for(plan_given: bool) -> dict`: `LOCAL_SCHEMA`, or `obj({**LOCAL_SCHEMA["properties"], "plan_response": PLAN_RESPONSE})`.
  - `parse_plan(text, cleanup_applied=None, plan_given=False)`: when `plan_given`, pop `plan_response` before the core validation, validate it alone against `PLAN_RESPONSE`; on failure or absence set `data["plan_response"] = None` and record `dropped_plan_response: <reason>` (same pattern as `portfolio_thesis`). When not `plan_given`, behaviour is byte-for-byte today's.
  - `call_plan(..., plan_given=False)`: `fmt` uses `provider_schema(schema_for(plan_given))`; attempt metadata records `PLAN_SCHEMA_VERSION` when `plan_given`; section limits gain `"operator_plan": (1000, 8000)`; the final check calls `parse_plan(text, plan_given=plan_given)`.
- `talk_plan`:
  - `operator_plan_block(plan: dict, *, mode: str) -> str`: exact wording below. Facts and the rules of use only, like the veto block.
  - `PLAN_RESPONSE_EXAMPLE: str`: the JSON lines added to the output format when a plan was given (below).
  - `parse_plan_response(raw, plan) -> tuple[dict | None, str | None]`: `(response, None)` when `raw` validates against `pm_contract.PLAN_RESPONSE` and every `item` is within the plan's limit/goal counts; else `(None, reason)`. Missing items are not an error; the review marks them "no answer".
  - `system_departures(plan, rejected: list[dict]) -> list[dict]`: for each rejected proposal (shape of `ai_allocator._rejected_proposals`) whose ticker is in `plan_tickers(plan)`: `{"ticker", "action_type", "because": validation_status, "source": "system"}`.
  - `plan_review(plan, *, response, problem, system_deps, actions: list[dict]) -> dict` → `{"plan", "response", "response_missing": bool, "problem", "departures": [PM departures with "source": "pm"] + system_deps, "limit_flags": [...], "unanswered": {"limits": [int], "goals": [int]}}`. `limit_flags`: one per (proposal, limit) where the proposal's ticker is in the limit's tickers (`"kind": "names_limited_ticker"`), plus one per limit the PM reported `not_followed` (`"kind": "pm_reported_not_followed"`). `actions` are serialized `ReviewedAction` dicts (`original.proposal_id`, `original.ticker`, `original.action_type`).
  - `not_used_review(plan, reason: str) -> dict` and `unreadable_review(error: str) -> dict` for the two non-steered cases.

**Exact block wording** (Builder's call within the spec's rules; `{...}` are values, dates as `%Y-%m-%d %H:%M`):

```
OPERATOR PLAN (written by the operator, Greg, in a conversation with you before this run. Approved {approved_at}. The data in that conversation was as of {as_of}.)
Limits, to follow strictly:
  L1. "{text}"
Goals, to attempt:
  G1. "{text}"
Notes: "{notes}"
At the time of the conversation:
  {T}: held {n} sh, price ${p}, stop ${s}
  {T}: not held, price ${p}
  {T}: not in the books or the candidates then
Rules of use:
- Follow every limit. If one cannot be followed, for example a breached stop on a name a limit says to leave alone, say so in plan_response.
- Attempt every goal. Coming back with nothing and saying why is acceptable; forcing a trade to satisfy a goal is not.
- Depart from the plan only when something changed since the conversation: a price gap, a stop trigger, news, or a safety check. Compare the prices above with CURRENT POSITIONS and the candidates. Report each departure in plan_response.departures.
- The plan does not change stops, sizing, validation or approval.
```

  Omit an empty section (no limits, no goals, no notes, no tickers). For `mode != "full"` add: `- This run is {buys-only|sells-only}. Report a goal this mode cannot reach as not_done_mode.`

**`PLAN_RESPONSE_EXAMPLE`** (inserted into the JSON format after `"decision_notes": []` only when a plan was given, with the trailing sentence after the format block):

```
  "plan_response": {
    "limits": [{"item": 1, "status": "followed", "why": "..."}],
    "goals": [{"item": 1, "status": "done", "why": "..."}],
    "departures": [{"plan_said": "...", "proposed": "...", "because": "..."}]
  }
...
plan_response is required this run: one entry for every limit (L1, L2...) and goal (G1, G2...) in the OPERATOR PLAN, by number, and one entry for each departure.
```

- [ ] **Step 1: Failing tests**

```python
def test_block_quotes_items_verbatim_and_states_rules(): ...
def test_block_prints_baseline_for_days_old_plan():
    plan = {..., "approved_at": "2026-12-11T16:05:00", "as_of": "2026-12-11T16:01:00",
            "baseline": {"SPCX": {"held_shares": 300, "price": 12.5, "stop": 11.0, "source": "books"},
                         "XYZ": {"held_shares": 0, "price": None, "stop": None, "source": "unknown"}}}
    block = talk_plan.operator_plan_block(plan, mode="full")
    assert "as of 2026-12-11 16:01" in block
    assert "SPCX: held 300 sh, price $12.50, stop $11.00" in block
    assert "XYZ: not in the books or the candidates then" in block
def test_block_has_no_scan_or_health_words():
    assert not re.search(r"scan|pipeline|health|degraded|stale", block, re.I)
def test_sells_only_block_names_not_done_mode(): ...
def test_schema_requires_plan_response_only_when_plan_given():
    assert "plan_response" not in pm_contract.schema_for(False)["properties"]
    assert "plan_response" in pm_contract.schema_for(True)["required"]
def test_parse_plan_keeps_trades_when_plan_response_invalid():
    cleanup = []
    data = pm_contract.parse_plan(json.dumps({**valid_core, "plan_response": {"limits": "nope"}}), cleanup, plan_given=True)
    assert data["plan_response"] is None and data["allocation_plan"] == valid_core["allocation_plan"]
    assert any(c.startswith("dropped_plan_response") for c in cleanup)
def test_parse_plan_unchanged_without_plan(): ...   # plan_response present + plan_given=False -> ValidationError, as today
def test_parse_plan_response_rejects_out_of_range_item(): ...
def test_system_departures_only_for_plan_tickers(): ...
def test_limit_flag_for_proposal_on_limited_ticker(): ...
def test_review_lists_missing_response(): ...  # response None -> response_missing True
def test_call_plan_admits_operator_plan_section(): ...  # fake client; sections={"operator_plan": block} doesn't KeyError
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_plan_block.py scripts/tests/test_pm_contract_plan.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass**, then the existing contract tests: `.venv/bin/python -m pytest scripts/tests/ -k "pm_contract or parse_plan" -v`.
- [ ] **Step 5: Commit**: "Add the OPERATOR PLAN block and the plan-response contract".

### Task 2.3: Extract positions rendering; record prompt sections and prices

The chat must word the books the way the brief does, without running the pipeline.

**Files:**
- Modify: `scripts/ai_allocator.py`, `scripts/decision_trace.py` (`AiAllocatorPromptStep`)
- Test: `scripts/tests/test_prompt_render_extraction.py`

**Interfaces:**
- `render_positions_block(state, *, sector_map: dict, effective_stop_map: dict | None = None, effective_stop_types: dict | None = None, held_evidence_map: dict | None = None, portfolio_id: str | None = None) -> str`: the current "Current positions block" code moved out unchanged.
- `render_sector_block(state, sector_map: dict) -> tuple[str, dict]`: `(sector_block, sector_weight_map)`, moved out unchanged.
- `_build_allocation_prompt` calls both; its output is byte-identical.
- `AiAllocatorPromptStep` gains `section_spans: Optional[dict] = None` (`{"regime": [start, end], "macro": [...], "candidates": [...]}`, character offsets into `prompt_text`, only for non-empty blocks) and `presented_prices: Optional[dict] = None` (`{ticker: decision_price}` for `_presented`). `run_ai_allocation` fills both when it adds the step; `_build_allocation_prompt` exposes the three block texts through `section_sink` keys `"_regime"`, `"_macro"`, `"_candidates_text"` (underscore keys are skipped by `call_plan`'s admission loop, which must ignore keys starting with `_`).
- **Builder's call:** the candidates block is not re-rendered for the chat. The chat quotes the last Analyze's own candidates block by its recorded span, which is the same renderer's output and the only source with the evidence facts. The spec's goal ("so the wording matches") is met exactly; flagged to Greg.

- [ ] **Step 1: Failing tests:** `test_prompt_byte_identical_after_extraction` (build the prompt from a fixed fake state and candidate list before the change, store it as `scripts/tests/fixtures/prompt_render_golden.txt`, assert equality after); `test_render_positions_block_with_stored_stops_only` (no effective stops → `[fixed]` stops, BREACHED / NOT BREACHED computed); `test_section_spans_slice_the_prompt` (`prompt_text[s:e] == candidates block`); `test_call_plan_ignores_underscore_sections`.
- [ ] **Step 2: Generate the golden on the unchanged code, then run** `.venv/bin/python -m pytest scripts/tests/test_prompt_render_extraction.py -v` → the extraction tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** it, then `.venv/bin/python -m pytest scripts/tests/test_ai_allocator.py scripts/tests/test_phantom_stop_breach.py scripts/tests/test_price_facts_and_tail_prompt.py tests/test_prompt_context_enrichment.py -v`.
- [ ] **Step 5: Commit**: "Move positions rendering out of the brief builder and record its sections".

### Task 2.4: Plan in the allocator, on both providers

**Files:**
- Modify: `scripts/ai_allocator.py` (`AllocationResult`, `run_ai_allocation`, `_build_allocation_prompt`)
- Test: `scripts/tests/test_allocator_operator_plan.py`

**Interfaces:**
- `run_ai_allocation(..., operator_plan: Optional[dict] = None)`; `_build_allocation_prompt(..., operator_plan_block: Optional[str] = None)`.
- The block sits after `{mission_block}` and before `{_strategy_change_block}`; manifest entry `("operator_plan", operator_plan_block)`; `section_sink["operator_plan"] = block` when given; `PLAN_RESPONSE_EXAMPLE` appended to the format only when given.
- Anthropic: `call_plan(..., plan_given=bool(operator_plan))`, `parse_plan(..., plan_given=bool(operator_plan))`, then `talk_plan.parse_plan_response(allocation_data.get("plan_response"), operator_plan)` for the item-range check.
- OpenAI: after `_parse_json`, `talk_plan.parse_plan_response(allocation_data.pop("plan_response", None), operator_plan)`.
- `AllocationResult` gains `operator_plan_id: Optional[str] = None`, `plan_consumed: bool = False`, `plan_response: Optional[dict] = None`, `plan_response_problem: Optional[str] = None`, `plan_system_departures: list = field(default_factory=list)`.
- `plan_consumed` is `True` only when the PM output parsed and the run did not end in mechanical fallback (spec section 2: a fallback leaves the plan active). `plan_system_departures` come from `_rejected_proposals(allocation_data, ai_actions)` after the constraint engine.

- [ ] **Step 1: Failing tests** (fake Anthropic client returning a canned final message; fake OpenAI via `call_openai_response` monkeypatched):

```python
def test_block_present_only_with_active_plan(): ...         # blocks_included has "operator_plan" iff plan given
def test_claude_path_returns_plan_response_and_consumes(): ...
def test_openai_path_prompts_and_checks_plan_response(): ...  # prompt contains "plan_response is required"; invalid -> problem set, trades kept
def test_missing_plan_response_keeps_trades(): ...
def test_mechanical_fallback_does_not_consume(): ...          # client None, and PM exception
def test_guard_drop_on_plan_ticker_is_system_departure(): ...
def test_no_plan_no_change(): ...                             # prompt identical to golden when operator_plan=None
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_allocator_operator_plan.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass**, plus the Task 2.3 suite.
- [ ] **Step 5: Commit**: "Give the PM the operator plan and take its plan response on both providers".

### Task 2.5: Read, retire and record in the analysis path

**Files:**
- Modify: `scripts/unified_analysis.py` (`run_unified_analysis`, `_run_ai_driven_analysis`), `scripts/decision_trace.py` (`DecisionTrace.steered`, `operator_plan_id`, `to_dict`, `_index_line`), `scripts/analysis_service.py` (`analyze` cache check)
- Test: `tests/integration/test_steered_analyze.py`, `scripts/tests/test_analyze_cache_plan.py`

**Interfaces:**
- `run_unified_analysis` reads `talk_plan.read_active(pid)`; on `PlanUnreadable` logs an error and passes `operator_plan=None, operator_plan_error=str(e)`.
- `_run_ai_driven_analysis(..., operator_plan: dict | None = None, operator_plan_error: str | None = None)` passes the plan to `run_ai_allocation`, then:
  - consumed: `talk_plan.retire(pid, plan_id, trace_id=trace.trace_id)` (a `False` return is logged at warning: a newer plan was approved mid-run and stays active); `result["operator_plan"] = plan_review(...)`; `result["steered"] = True`; `pending_journal` (when written) gains `"steered": True, "operator_plan_id"`; `trace.steered = True`, `trace.operator_plan_id = plan_id` before `save_trace`.
  - plan given, not consumed: `result["operator_plan"] = not_used_review(plan, "The PM call did not complete, so the plan was not used. It is still waiting for the next Analyze.")`, `result["steered"] = False`.
  - unreadable: `result["operator_plan"] = unreadable_review(error)`.
- `DecisionTrace`: `steered: bool = False`, `operator_plan_id: Optional[str] = None`; both in `to_dict` and in every index line.
- `analysis_service.analyze`: the cooldown cache is skipped when `talk_plan.active_approved_at(pid)` is later than the slot's mtime.

- [ ] **Step 1: Run the integration gate first:** `.venv/bin/python -m pytest tests/integration/ -v`; record the count.
- [ ] **Step 2: Failing tests** (integration fixtures seed a desk under `MCR_DATA_DIR`; stub the PM client):

```python
def test_plan_consumed_once_and_recorded(): ...
    # approve, analyze -> slot["steered"], slot["operator_plan"]["plan"]["plan_id"], trace.steered, index line steered
    # second analyze (force) -> no operator_plan, not steered
def test_plan_made_days_earlier_is_used_with_baseline(): ...  # approved_at 7 days back; prompt step text has the baseline line
def test_new_plan_approved_mid_run_survives(): ...            # approve B inside the stubbed PM call; after run, active == B
def test_lock_refusal_leaves_plan_active(): ...               # AnalyzeInProgress -> plan still active
def test_fallback_leaves_plan_active_and_says_so(): ...
def test_unreadable_plan_runs_unsteered_and_says_so(): ...
def test_discard_does_not_revive(): ...                       # discard_slot -> read_active is None, reusable returns the plan
def test_cache_skipped_when_plan_newer_than_slot(): ...       # scripts/tests/test_analyze_cache_plan.py
```

- [ ] **Step 3: Run, expect failure:** `.venv/bin/python -m pytest tests/integration/test_steered_analyze.py scripts/tests/test_analyze_cache_plan.py -v`.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run the new tests, then the integration gate again** (same count plus the new tests, all passing, `test_execute_characterization.py` unchanged).
- [ ] **Step 6: Commit**: "Steer the next Analyze with the active plan and record it".

### Task 2.6: Plan API and `mcr plan`

**Files:**
- Create: `api/routes/talk.py` (plan routes only in this phase)
- Modify: `api/main.py` (include `talk.router` beside `mission_routes.router`), `scripts/mcr.py`
- Test: `tests/test_talk_plan_api.py`, `scripts/tests/test_mcr_plan.py`

**Interfaces:**
- `router = APIRouter(prefix="/api/{portfolio_id}/talk", tags=["talk"])`; plan routes are declared before any `/{chat_id}` route.
  - `GET /plan` → `{"active": plan | None, "reusable": plan | None, "error": str | None}`.
  - `POST /plan/approve` body `{"plan": {"limits", "goals", "notes"}, "chat_id": str | None, "draft_id": str | None}` → the stored plan. `PlanInvalid` → 400, `PlanConflict` → 409. With a `chat_id` (Phase 3 onward) the route passes the chat's `as_of`, facts and draft model.
  - `POST /plan/withdraw` and `POST /plan/reactivate`, body `{"plan_id"}` → 200 / 409.
- `mcr plan show <pid>`, `mcr plan set <pid> --file plan.json`, `mcr plan withdraw <pid>`, `mcr plan reactivate <pid>`: thin wrappers on `talk_plan`, printing the plan and the OPERATOR PLAN block it will produce.

- [ ] **Step 1: Failing tests:** approve/read/withdraw/reactivate round trip through `TestClient`; 400 on an empty plan; 409 on reactivating a non-reusable plan; `mcr plan set` then `show` prints the block.
- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest tests/test_talk_plan_api.py scripts/tests/test_mcr_plan.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.** Restart a local uvicorn on `127.0.0.1:8001` against an isolated `MCR_DATA_DIR` copy of one fixture desk (never the Mac data) and `curl` `GET /api/<pid>/talk/plan`.
- [ ] **Step 5: Commit**: "Add the plan API and mcr plan".

### Task 2.7: Trade Review shows the plan and the response, both views

**Files:**
- Create: `review/planReview.ts`, `review/PlanResponse.tsx` (Classic), `world/PlanResponseWorld.tsx` (Liquid Metal)
- Modify: `lib/types.ts` (`PendingSlot.operator_plan?: OperatorPlanReview | null`, `PendingSlot.steered?: boolean`, `pending_journal.steered?`, `OperatorPlan`, `PlanItem`, `PlanResponse`, `OperatorPlanReview`), `review/ReviewView.tsx` (above the thesis), `world/ReviewWorld.tsx` (above `thesisText`), `dashboard/test-harness/home-preview.tsx` (`?plan=1` adds a canned `operator_plan` to the `?review=1` batch)
- Test: `review/__tests__/planReview.test.ts`, `review/__tests__/planResponse.test.tsx`

**Interfaces:**
- `planRows(review: OperatorPlanReview): PlanRow[]` in this order: unreadable or not-used notice; "The PM did not respond to the plan" when `response_missing`; departures ("The plan said X; I proposed Y because Z." for PM departures, "Your plan named {T}; a safety check removed the {action} because {reason}." for system ones); limit flags; then each limit and goal with its status and why ("No answer" for unanswered items); then the plan as written (limits, goals, notes quoted) with "Approved {date}, conversation as of {date}".
- `flagsByProposal(review): Map<proposal_id, string[]>` so both views mark a flagged proposal row with a plain-text line "Touches a name your plan limited: “{limit}”". No coloured edges, no dots.
- The plan travels in the slot, not `latestCall`, so both views read `slot.operator_plan`; the thesis wiring is unchanged.

- [ ] **Step 1: Failing tests:** ordering (missing response first, then departures); system-departure wording; flags map; Classic and Liquid Metal render nothing when `operator_plan` is absent and render the unreadable notice when present.
- [ ] **Step 2: Run:** `cd dashboard && npm test -- src/control-room/review/__tests__/planReview.test.ts src/control-room/review/__tests__/planResponse.test.tsx` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests, `review/__tests__/phone.test.tsx`, `npm run lint`, `npm run build`.
- [ ] **Step 5: Browser check, both views:** harness `?review=1&plan=1`, Trade Review in Classic and Liquid Metal at ~1050px and 375px; read every line in the steered, missing-response, not-used and unreadable states (switch the canned payload); console clean.
- [ ] **Step 6: Commit**: "Show the plan and the PM's response first in Trade Review, in both views".

### Task 2.8: A plan exists: desk indicator, Withdraw, Reactivate, phone line

**Files:**
- Create: `talk/planStatus.ts`, `desk/PlanStrip.tsx`
- Modify: `lib/api.ts` (`operatorPlan`, `approvePlan`, `withdrawPlan`, `reactivatePlan`), `lib/hooks.ts` (`useOperatorPlan(pid)`, polled with the desk state), `desk/FocusTile.tsx` (render `PlanStrip` under `DeskActions`), `world/WorldApp.tsx` (`DeskActionsRow` shows the same line in `lm-note` style), `phone/PhoneDesk.tsx` (one line in `phone-needs`: "A plan is waiting for the next Analyze."; no actions on phone)
- Test: `talk/__tests__/planStatus.test.ts`, `desk/__tests__/PlanStrip.test.tsx`, `phone/__tests__/PhoneDeskPlan.test.tsx`

**Interfaces:**
- `planLine(doc): {text: string; action: "withdraw" | "reuse" | null}`: active → "A plan is waiting for the next Analyze: {n} limits, {m} goals." with Withdraw (and a disclosure that quotes the plan); none active but reusable → "Your last plan was used by the {date} run." with "Use it again"; none → nothing rendered.
- Withdraw and Use it again call the API and invalidate `["cr", "operator-plan", pid]`.

- [ ] **Step 1: Failing tests** for the three states in both desk components and the phone line.
- [ ] **Step 2: Run:** `npm test -- src/control-room/talk src/control-room/desk/__tests__/PlanStrip.test.tsx src/control-room/phone/__tests__/PhoneDeskPlan.test.tsx` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests, `npm run lint`, `npm run build`.
- [ ] **Step 5: Browser check** in both views and at 375px (harness canned `GET /talk/plan`).
- [ ] **Step 6: Commit**, then update `PROJECT_STATE.md` (Phase 2 on main, how to write a plan with `mcr plan`) and commit. **Ready for a release (boundary B).**
- [ ] **Step 7 (needs Greg's OK, after the release, on the server):** one steered Analyze on a desk Greg picks, with a plan written through `mcr plan set`. Costs one Analyze.

---

# Phase 3: The chat backend

Not useful to Greg until Phase 4; it can ship with Phase 4 or before it. **Release boundary C after Task 4.4.**

### Task 3.1: Confirm the API shape on the pinned SDK; the transport

Done during planning on 2026-12-18 and to be re-run as tests: on `anthropic==0.78.0`, `client.beta.messages.stream(..., betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"}, thinking={"type": "adaptive", "display": "summarized"}, output_config={"effort": "high"}, system=[{..., "cache_control": {"type": "ephemeral"}}])` sends exactly those fields (the URL gets `?beta=true`, the header `anthropic-beta: server-side-fallback-2026-07-01`). The SDK has no `fallbacks`, `stop_details` or `fallback` block type, but it keeps them: an unknown block parses as a `TextBlock` whose `type` is `"fallback"` and `text` is `None`, and `message.to_dict()` returns the raw `from`/`to`/`trigger`, `stop_details` and `usage.iterations`. The stream accumulator handles a `fallback` block start. Therefore the transport works on `to_dict()` output only and never reads `.text` from a block without checking `type == "text"`. Top-level `cache_control` is not a parameter on this SDK; use block-level `cache_control`.

**Files:**
- Create: `scripts/talk_transport.py`
- Test: `scripts/tests/test_talk_transport.py`

**Interfaces:**
- `TALK_MODEL = "claude-opus-5-5"`, `TALK_EFFORT = "high"`, `TALK_MAX_TOKENS = 32_000`, `FALLBACK_BETA = "server-side-fallback-2026-07-01"`, `TURN_DEADLINE_S = 600`.
- `build_request(*, system_text: str, messages: list[dict], output_format: dict | None = None) -> dict`: kwargs for `client.beta.messages.stream`: `model`, `max_tokens`, `system=[{"type": "text", "text": ..., "cache_control": {"type": "ephemeral"}}]`, `messages`, `thinking`, `output_config` (`effort`, plus `format` when given), `betas`, `extra_body={"fallbacks": "default"}`.
- `stream_message(client, request: dict, *, on_thinking: Callable[[str], None] | None = None) -> dict`: runs the stream inside `pm_contract.bounded_call(..., TURN_DEADLINE_S)` on `client.with_options(max_retries=0)`, forwards `thinking_delta` text, returns `get_final_message().to_dict()` with pydantic serializer warnings suppressed locally.
- `count_input_tokens(client, request: dict) -> int`: `client.messages.count_tokens(model, system, messages, thinking, output_config)`; no betas, no `extra_body`.
- `echo_content(blocks: list[dict]) -> list[dict]`: the docs' continuation table: keep `fallback` in place, `text`, and everything after the last `fallback`; drop `thinking`, `redacted_thinking`, `connector_text` and client `tool_use` before the last `fallback`.
- `served_by(response: dict, requested: str) -> dict` → `{"model": response["model"], "fell_back": any iteration of type "fallback_message"}`.
- `input_tokens_billed(response: dict) -> int`: sum over `usage.iterations` (or top-level `usage` when absent) of `input_tokens + cache_creation_input_tokens + cache_read_input_tokens`.

- [ ] **Step 1: Failing tests** with `anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=0)`:

```python
def test_request_wire_shape():
    # captured body has thinking {"type": "adaptive", "display": "summarized"}, output_config {"effort": "high"},
    # fallbacks "default", system[0].cache_control, and header anthropic-beta == FALLBACK_BETA
def test_stream_with_fallback_block_roundtrips(): ...   # SSE fixture: fallback, thinking, text -> to_dict keeps all three
def test_refusal_keeps_stop_details(): ...
def test_echo_drops_thinking_before_last_fallback(): ...
def test_input_tokens_billed_sums_iterations(): ...
def test_count_tokens_sends_no_beta(): ...
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_transport.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5 (needs Greg's OK):** one real two-turn call on a throwaway prompt to confirm `cache_read_input_tokens > 0` on turn 2 and the `server-side-fallback` beta is accepted for this organization. About $0.05.
- [ ] **Step 6: Commit**: "Add the Talk First transport".

### Task 3.2: The chat context

**Files:**
- Create: `scripts/talk_context.py`
- Modify: `scripts/decision_trace.py` (`recent_calls`, `last_prompt_sections`)
- Test: `scripts/tests/test_talk_context.py`

**Interfaces:**
- `decision_trace.recent_calls(portfolio_id: str, limit: int = 3) -> list[dict]`: `latest_call` generalised (newest first, full-mode runs only, `{"trace_id", "timestamp", "thesis", "buys", "sells", "steered"}`); `latest_call` becomes `recent_calls(pid, 1)[0]` or the empty shape.
- `decision_trace.last_prompt_sections(portfolio_id: str) -> dict`: from the newest full-mode trace: `{"trace_id", "timestamp", "regime", "macro", "candidates", "presented_prices", "fallback_candidates"}`; block texts come from `section_spans`; for a trace without spans, `fallback_candidates` is the `WatchlistScoringStep` top 50 as `[{"ticker", "score"}]` and the texts are `None`.
- `@dataclass(frozen=True) class TalkContext: portfolio_id: str; as_of: str; system_text: str; facts: dict; sections: tuple[str, ...]`.
- `build_context(portfolio_id: str, *, now: datetime | None = None, load_state: Callable | None = None) -> TalkContext`. `system_text` = the chat instructions (below) + labelled sections, in this order, each only when it has content, each with its as-of:
  1. `STRATEGY DNA` + `dna_change.strategy_change_block`.
  2. `mission.prompt_block(mission.read_view(pid, load_state=...))`.
  3. `BOOKS AS SAVED (as of {last price update})`: equity, cash, count; `render_positions_block(state, sector_map=_build_sector_map(state))` (stored stops); `render_sector_block`.
  4. Memory-gated like the brief (`memory_enabled`): `format_trade_history_block(get_recent_trade_details(pid, 15))` (ledger), `veto_block_for`, `format_observations_block(...)`.
  5. `RECENT ANALYZE RUNS`: `recent_calls(pid, 3)`, each "{timestamp}: {buys} buys, {sells} sells passed validation; thesis: “...”" (plus "steered by a plan" when so).
  6. Journal-gated: `PM JOURNAL (the PM's own notes. They are not facts: where they disagree with the books above, the books are right.)` + `read_journal(pid)`.
  7. `MARKET, FROM THE LAST ANALYZE (as of {timestamp})`: recorded regime and macro text.
  8. `CANDIDATES THE PM WAS SHOWN AT THE LAST ANALYZE (as of {timestamp}; prices are from then)`: recorded candidates text, or the compact fallback list.
- `facts` = held positions `{T: {held_shares, price, stop, source: "books"}}` merged over `presented_prices` `{T: {held_shares: 0, price, stop: None, source: "chat"}}`; this is what `talk_plan.approve(chat_facts=...)` uses.

**Chat instructions** (Builder's call, exact copy):

```
You are the portfolio manager of the desk described below, talking with the operator, Greg, before the next Analyze. Nothing you say here trades or changes settings.
Check what Greg says against the desk's data below and say plainly where you disagree. Quote numbers only from the books and records below, and say how old they are. The journal is your own past notes, not a record.
When the conversation has settled what the next run should do, say so: Greg can press Make a plan. If you think the Strategy DNA itself should change, say so and why: Greg can ask you to draft the change, and it is approved separately.
```

- [ ] **Step 1: Failing tests** (seed a desk under `MCR_DATA_DIR` with positions, transactions, a journal and one saved trace with spans; monkeypatch `portfolio_journal.DATA_DIR`):

```python
def test_context_orders_and_labels_sections(): ...
def test_journal_labelled_as_notes_not_facts(): ...
def test_memory_off_hides_trades_vetoes_observations_and_journal(): ...
def test_candidates_quoted_from_last_run_span(): ...
def test_old_trace_without_spans_uses_compact_list(): ...
def test_no_scan_or_health_text(): ...                 # regex over system_text
def test_build_context_writes_nothing(tmp_path): ...    # every file under the desk dir: same bytes and mtimes
def test_facts_merge_books_over_candidates(): ...
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_context.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass,** plus `-k latest_call`.
- [ ] **Step 5: Commit**: "Build the Talk First context from the books and the last Analyze".

### Task 3.3: Chat store, ceiling, turns and the plan draft

**Files:**
- Create: `scripts/talk_chat.py`
- Test: `scripts/tests/test_talk_chat.py`

**Interfaces:**
- `TALK_COST_CEILING_USD = 3.00`. Exceptions: `ChatNotFound`, `TalkBusy`, `CeilingReached(spent_usd: float, ceiling_usd: float)`, `NoClient`, `PlanDraftInvalid`.
- Store: `chat_path(pid, chat_id) -> Path` (`talk/{chat_id}.jsonl`, append-only), `progress_path(pid, chat_id) -> Path` (`talk/{chat_id}.progress.json`, atomic writes, `{"status": "running" | "idle", "thinking": str, "started_at"}`), per-chat non-blocking `fcntl` lock `talk/{chat_id}.lock` (held → `TalkBusy`).
- Records: `{"type": "context", "as_of", "system_text", "facts", "model", "at"}` (first line; the context is frozen for the chat, which keeps the cache prefix stable and history append-only); `{"type": "user", "kind": "message" | "make_plan" | "draft_dna", "text", "at"}`; `{"type": "assistant", "content": [raw blocks], "text", "thinking_summary", "stop_reason", "stop_details", "model", "fell_back", "usage", "cost_usd", "at"}`; `{"type": "plan_draft", "draft_id", "draft", "model", "at"}`.
- `start_chat(pid, *, now=None, load_state=None) -> dict` → `{"chat_id", "as_of", "ceiling_usd", "spent_usd": 0.0}`; refuses a desk not in rotation.
- `read_chat(pid, chat_id) -> dict` → `{"chat_id", "as_of", "records": [...without system_text], "spent_usd", "ceiling_usd", "busy": bool}`.
- `build_messages(records: list[dict], next_user_text: str) -> list[dict]`: user records as text, assistant records as `talk_transport.echo_content(content)`, then the new user turn with `cache_control` on its last block. A refused assistant turn is echoed as its (possibly empty) content; a record with no content is skipped together with its user message so roles still alternate.
- (spend is `spent_usd(records)`, above.)
- `call_cost_usd(usage, model) -> float` and `spent_usd(records) -> float` (sum over assistant records, stored per record as `cost_usd`). `estimate_turn_usd(counted_input, cached_prefix)` = a conservative estimate of the next call: uncached input for the new tokens, cache read for the prefix, plus 8,000 output tokens. `admit(spent: float, estimate: float, *, kind: str) -> None`: for `kind == "make_plan"` require `spent + estimate <= TALK_COST_CEILING_USD`; for other turns require `spent + 2 * estimate <= TALK_COST_CEILING_USD` so one plan call always fits. **Builder's call** for Review Focus 4.
- `send_turn(pid, chat_id, text, *, client=None) -> dict`: lock; `count_input_tokens`; `admit`; append the user record; stream with `on_thinking` writing the progress file at most every 0.5 s; append the assistant record; return it. `stop_reason == "refusal"` is recorded, not raised; the record keeps `stop_details`.
- `draft_plan(pid, chat_id, *, client=None) -> dict`: the same, with user text "Make the plan for the next Analyze from this conversation. Limits are things the run must or must not do; goals are things to attempt. Name tickers where an item is about specific stocks." and `output_format = {"type": "json_schema", "schema": provider_schema(PLAN_DRAFT_SCHEMA)}`, where `PLAN_DRAFT_SCHEMA = obj({"limits": {"type": "array", "items": obj({"text": string(400), "tickers": {"type": "array", "items": string(10)}})}, "goals": <same>, "notes": string(2000)})`; parse the text block, `talk_plan.validate_items`, append a `plan_draft` record, return it. Invalid → `PlanDraftInvalid` with the reason.
- Client: `ai_review.get_ai_client()`; `None` → `NoClient`.

- [ ] **Step 1: Failing tests** (fake client object exposing `beta.messages.stream`, `messages.count_tokens`, `with_options`):

```python
def test_turn_appends_user_then_assistant(): ...
def test_history_is_echoed_append_only(): ...        # second request's messages[0..n] equal the first request's
def test_cache_breakpoints_on_system_and_last_user(): ...
def test_turn_refused_when_plan_room_would_be_lost():
    # used=100_000, counted=30_000 -> admit(..., kind="message") raises CeilingReached; kind="make_plan" passes
def test_refusal_recorded_plainly(): ...
def test_fallback_turn_records_serving_model(): ...
def test_concurrent_turn_is_busy(): ...
def test_plan_draft_validated_and_recorded(): ...
def test_chat_never_writes_config_or_books(tmp_path): ...  # only talk/ changes across start, turn and draft
def test_no_client_is_explicit(): ...
```

- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_chat.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit**: "Add Talk First chats with a spend ceiling and plan drafts".

### Task 3.4: Chat endpoints

**Files:**
- Modify: `api/routes/talk.py`, `scripts/talk_plan.py` (approve with `chat_id` and `draft_id` reads the chat's `as_of`, `facts` and the draft's model; `edited_from_draft` = items differ from the draft)
- Test: `tests/test_talk_chat_api.py`

**Interfaces** (after the plan routes):
- `POST ""` → `start_chat`; 409 if not in rotation.
- `GET "/{chat_id}"` → `read_chat`; `chat_id` pattern `^[0-9a-f]{32}$`.
- `GET "/{chat_id}/progress"` → the progress file or `{"status": "idle"}`.
- `POST "/{chat_id}/turn"` body `{"message": str}` (1–4000 chars) → the assistant record. Synchronous, like `POST /analyze`; the UI polls progress meanwhile. `TalkBusy` → 409, `CeilingReached` → 409 with `{"detail", "spent_usd", "ceiling_usd"}`, `NoClient` → 503 "No Anthropic key is set on this server.", `ChatNotFound` → 404.
- `POST "/{chat_id}/plan-draft"` → the `plan_draft` record; `PlanDraftInvalid` → 422 with the reason.

- [ ] **Step 1: Failing tests** with `TestClient` and a monkeypatched `talk_chat` client: status codes above; route order (`GET /plan` is not taken as a chat id); approving a draft carries the chat's baseline.
- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest tests/test_talk_chat_api.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass;** restart local uvicorn on `127.0.0.1:8001` with an isolated `MCR_DATA_DIR` and check `POST /api/<pid>/talk` returns a chat id (no model call).
- [ ] **Step 5: Commit**, and update `PROJECT_STATE.md` (Phase 3 on main).

---

# Phase 4: The chat UI, the plan card and "Approve and Analyze"

### Task 4.1: Route, client and shared model

**Files:**
- Modify: `router.ts` (`PortfolioPanel` gains `"talk"`; `#/portfolio/{id}/talk`; `to.talk(id)`), `lib/api.ts` (`startTalk`, `talk`, `talkProgress`, `talkTurn`, `talkPlanDraft`), `lib/types.ts` (`TalkRecord`, `TalkChat`, `PlanDraft`), `lib/hooks.ts` (`useTalkChat(pid, chatId)`, `useTalkProgress(pid, chatId, enabled)` polling every 1 s while a turn is running)
- Create: `talk/talkModel.ts`
- Test: `talk/__tests__/talkModel.test.ts`, `__tests__/router.talk.test.ts` (or the existing router test file)

**Interfaces:**
- `talkModel.ts`: `transcript(records): TranscriptItem[]` (user text; assistant text; "The PM declined to answer this. Reason given: {category or 'none'}." for refusals; "Answered by {model} after a fallback." when `fell_back`); `usageLine(used, ceiling): string` ("12,400 of 150,000 input tokens used"); `ceilingMessage(err)`; `editablePlan(draft)` / `planFromEditable(e)` (one item per line, tickers parsed from a trailing "[T1, T2]" or entered in a field, Builder's call: a tickers field per item); `planErrors(e): string[]` mirroring `talk_plan.validate_items`.
- The chat id lives in component state; the last open chat per desk is kept in `sessionStorage` so a reload reopens it.

- [ ] **Step 1: Failing tests** for the route parse/serialise and the model helpers.
- [ ] **Step 2: Run:** `npm test -- src/control-room/talk/__tests__/talkModel.test.ts` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, lint, build.
- [ ] **Step 5: Commit**: "Add the Talk First route and client".

### Task 4.2: Classic chat drawer and plan card

**Files:**
- Create: `talk/TalkPanel.tsx`, `talk/PlanCard.tsx`
- Modify: `desk/DeskActions.tsx` (a "Talk first" button after Analyze, a link to `to.talk(pid)`; hidden on phone via `useIsPhone`), `portfolio/PortfolioWorkspace.tsx` (render `TalkPanel` when `route.panel === "talk"` and not phone, the way `PortfolioCommands` is rendered; Escape closes it)
- Test: `talk/__tests__/TalkPanel.test.tsx`, `desk/__tests__/DeskActions.test.tsx` (extend)

**Behaviour:**
- Opening starts a chat (`startTalk`) unless one is open; header: "Talk first with {desk}'s PM", the as-of line ("Desk data as of {time}"), `usageLine`. One sentence under the header: "Nothing here trades or changes settings. A plan you approve steers the next Analyze only."
- Message box and Send; while a turn runs, the thinking summary from the progress file shows in muted text under "The PM is thinking"; Send is disabled.
- "Make a plan" button; the PM's draft opens `PlanCard`: editable limits, goals (each with text and tickers) and notes, `planErrors` inline, then "Approve" and "Approve and Analyze". "Approve and Analyze" calls `approvePlan`, then `launchAnalysis("full")` from `usePortfolioCommandActions`; when a run is already going it is disabled with "Analyze is running. Approve now and the plan waits for the next run."
- After approval the drawer shows "Plan approved. It will steer the next Analyze." and the `PlanStrip` from Task 2.8 takes over on the desk.
- Errors are shown in words (`ceilingMessage`, 503, 409 busy).

- [ ] **Step 1: Failing tests:** button present beside Analyze and absent on phone; transcript renders refusal and fallback lines; plan card validation blocks Approve; "Approve and Analyze" calls approve then launch in that order (mock both).
- [ ] **Step 2: Run:** `npm test -- src/control-room/talk/__tests__/TalkPanel.test.tsx src/control-room/desk/__tests__/DeskActions.test.tsx` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, lint, build.
- [ ] **Step 5: Commit**: "Add the Talk First drawer and plan card to Classic".

### Task 4.3: Liquid Metal chat window and plan card

**Files:**
- Create: `world/windows/TalkWindow.tsx`
- Modify: `world/WorldApp.tsx` (`routeWin` accepts `"talk"`; render `TalkWindow` with the scrim like `ControlsWindow`; `DeskActionsRow` gains a "Talk First" `lm-btn` after Analyze)
- Test: `world/__tests__/TalkWindow.test.tsx`

**Behaviour:** the same states, copy and calls as Task 4.2, from `talkModel.ts`, in the world style (`lm-sub`, `lm-lead`, `lm-quote` for PM text, `lm-btn`, `lm-dt` for the thinking summary), title case in headings and summaries.

- [ ] **Step 1–4:** as Task 4.2 with `npm test -- src/control-room/world/__tests__/TalkWindow.test.tsx`.
- [ ] **Step 5: Commit**: "Add the Talk First window to Liquid Metal".

### Task 4.4: Browser verification, both views; phone

**Files:**
- Modify: `dashboard/test-harness/home-preview.tsx` (`?talk=1`: canned `POST /talk` → chat id; `/turn` → a canned assistant record after 3 s with a progress file that fills with thinking text; `/plan-draft` → a canned draft; `/plan/approve` → the plan; a `?talk=refusal` and `?talk=fallback` variant; still no model calls)

- [ ] **Step 1:** Start `dashboard-harness`; in Classic and Liquid Metal at ~1050px: open Talk first, send, watch the thinking text arrive in real time, make a plan, edit an item, approve; "Approve and Analyze" navigates to the live Analyze view; then Trade Review with `?review=1&plan=1`. Read every word in every state (normal, refusal, fallback, ceiling, busy, no key). Console clean.
- [ ] **Step 2:** 375px preset: no Talk first button, the desk shows the plan line, `#/portfolio/{id}/talk` shows the desk without errors.
- [ ] **Step 3:** `npm test`, `npm run lint`, `npm run build`; backend `.venv/bin/python -m pytest scripts/tests/ -k "talk or dna_history or pm_contract" -v`.
- [ ] **Step 4: Commit** the harness change; update `PROJECT_STATE.md` (Phases 3–4 on main). **Ready for a release (boundary C).**
- [ ] **Step 5 (needs Greg's OK, after the release, on the server):** the spec's real-model test: one real chat ending in a plan and one steered Analyze, on a desk Greg picks. Estimated $0.50–1.50 for the chat plus one Analyze.

---

# Phase 5: A DNA change from the chat

**Release boundary D after Task 5.2.**

### Task 5.1: DNA draft endpoint with a ledger check

**Files:**
- Modify: `scripts/talk_chat.py` (`draft_dna`), `api/routes/talk.py` (`POST /{chat_id}/dna-draft`)
- Test: `scripts/tests/test_talk_dna_draft.py`, `tests/test_talk_chat_api.py` (extend)

**Interfaces:**
- `DNA_DRAFT_SCHEMA = obj({"new_dna": string(6000), "why": string(1500), "evidence": obj({"trades": {"type": "integer", "minimum": 0}, "from": string(10), "to": string(10)})})`.
- `draft_dna(pid, chat_id, *, client=None) -> dict`: a structured turn ("Draft the Strategy DNA change you proposed, as the full new DNA text. State how many trades and what dates it rests on.") admitted like a plan turn; returns and records `{"type": "dna_draft", "draft_id", "current_dna", "new_dna", "why", "evidence", "ledger_check": {"closed_trades": int, "from", "to"}, "model", "at"}`. `ledger_check` counts closed trades in `[from, to]` from the ledger in file order via `ledger_pnl` / `recent_trades` (no model), so the UI can show the PM's count next to the books' count.
- Nothing here writes config. Applying goes through the existing `POST /api/portfolios/{pid}/dna/proposal` (one more paid interview call) and `PUT /config` with `source: "chat"`, `chat_id`.

- [ ] **Step 1: Failing tests:** schema-valid draft recorded; `ledger_check` from a seeded ledger differs from a deliberately wrong PM count; invalid dates → 422; `config.json` unchanged.
- [ ] **Step 2: Run, expect failure:** `.venv/bin/python -m pytest scripts/tests/test_talk_dna_draft.py tests/test_talk_chat_api.py -v`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect pass.**
- [ ] **Step 5: Commit**: "Let the chat draft a DNA change, checked against the ledger".

### Task 5.2: DNA draft card in both views

**Files:**
- Create: `talk/dnaDraft.ts`, `talk/DnaDraftCard.tsx` (Classic)
- Modify: `talk/TalkPanel.tsx`, `world/windows/TalkWindow.tsx` (Liquid Metal card inline), `lib/api.ts` (`talkDnaDraft`)
- Test: `talk/__tests__/dnaDraft.test.ts`, `talk/__tests__/DnaDraftCard.test.tsx`

**Behaviour:**
- A "Draft a DNA change" action beside "Make a plan". The card shows the current and the new DNA (a plain before/after text diff), the why, and the evidence as "Rests on {n} trades, {from} to {to}. The books show {m} closed trades in that period." It is separate from the plan card and never part of plan approval.
- "Work out the settings" calls `proposeDnaSettings(pid, new_dna)`, labelled "This is one more paid AI call." Then the setting changes show as in Settings (reuse `dnaProposal.ts`: `proposalPlan`, `derivationToSave`), each acceptable or skippable.
- "Apply DNA change" calls `updateConfig(pid, {strategy_dna: new_dna, ...accepted changes nested, dna_derivation}, {source: "chat", chat_id})`, then invalidates config, DNA history and alignment queries and says "Saved as DNA version {n}. You can restore the previous version in Settings." A rescan starts, as with any Settings DNA edit.

- [ ] **Step 1: Failing tests:** evidence line wording with both counts; Apply sends `source: "chat"` and the chat id; the plan card's Approve never calls `updateConfig`.
- [ ] **Step 2: Run:** `npm test -- src/control-room/talk/__tests__/dnaDraft.test.ts src/control-room/talk/__tests__/DnaDraftCard.test.tsx` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests, lint, build; browser check both views through the harness (`?talk=1` gains a canned DNA draft and proposal); read every word.
- [ ] **Step 5: Commit**; update `PROJECT_STATE.md` (Phase 5 on main). **Ready for a release (boundary D).**
- [ ] **Step 6 (needs Greg's OK):** one real DNA draft and settings proposal on a desk Greg picks (a chat turn plus one interview call), applied only if he chooses.

---

## Paid steps, in one place

All need Greg's OK and none is needed for the unit or browser checks:
- Task 2.8 Step 7: one steered Analyze after release B.
- Task 3.1 Step 5: a two-turn transport smoke test (about $0.05).
- Task 4.4 Step 5: the spec's real chat plus one steered Analyze after release C.
- Task 5.2 Step 6: one DNA draft plus one interview call after release D.

## Release boundaries

- **A** after Task 1.4: DNA history, rollback, forward-compatible trace loading.
- **B** after Task 2.8: plans by `mcr plan`, steered runs, Trade Review display, desk plan line. A rollback from B to A is safe because of Task 1.3.
- **C** after Task 4.4: the chat and plan card in both views.
- **D** after Task 5.2: DNA changes from the chat.

Each boundary means: tests, lint and build pass on main, `PROJECT_STATE.md` says what changed, and Greg's main session takes it from there.
