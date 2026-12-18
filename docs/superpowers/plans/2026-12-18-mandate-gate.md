# Mandate Gate Implementation Plan

> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A per-desk mandate gate: every company in a desk's scored pool is judged once against the desk's DNA (in, out or borderline, with a one-line reason), and the watchlist is built only from names that are in or borderline, plus Greg's pins. The scan keeps the previous board whenever too few names have a verdict.

**Architecture:** The gate is a third write gate in `watchlist_manager._run_update_cycle`. It sits after the fossil guard and the live-discovery merge, and before Step 5. Verdicts are stored per desk in append-only JSONL, keyed by the DNA hash and the ticker. Each scan judges a few new names with Sonnet 5.5, inside small caps. Full passes run as their own job, started from the CLI, the dashboard or birth. Coverage rules either let the board be built from eligible names, found through a filter-before-cut `ScoreStore` read, or preserve the board through the existing `_finish_preserved_run` path. Thin FastAPI routes sit over `scripts/mandate_gate.py`. Both dashboard views get a Mandate section on the Watchlist, and the Settings switch they share.

**Tech Stack:** Python 3.12, FastAPI, `anthropic==0.78.0` (pinned, unchanged), pytest with `httpx.MockTransport`; React + TypeScript + TanStack Query + Vitest.

**Spec:** `docs/superpowers/specs/2026-12-18-dna-relevance-filter-design.md` (as of `afefa9fe1`), including "Greg's decisions". Scope is Release A plus the config for rollout step 2. The birth ETF fix is already on main (`612bd3a2b`) and is not repeated here. Where the spec leaves a choice open, the plan marks it **Builder's call** and gives the reason.

## Global Constraints

- Read `AGENTS.md` and `dashboard/AGENTS.md`. Load the `verifying-changes` skill before writing or running any test that touches `.info`, `sector_mapping.json`, `ScoreStore` or `data/`.
  - `MCR_DATA_DIR` handles the `.info` cache and the per-call modules.
  - Patch `score_store.DEFAULT_DATA_DIR` at module scope before any `ScoreStore` exists.
  - Reset all four `StockDiscovery` cache attributes.
  - Nothing may be written under `data/`, and no test may reach Yahoo. The root `conftest.py` enforces both; never weaken it.
- Modules that bind a data root at import are not covered by `MCR_DATA_DIR`:
  - `data_files.PORTFOLIOS_DIR`: patch it the way `scripts/tests/test_write_barrier_ordering.py::isolated` does.
  - `api/routes/portfolios.DATA_DIR`: patch `routes._config_path` the way `tests/test_portfolio_config_api.py` does.
  - New mandate files resolve `Path(os.environ.get("MCR_DATA_DIR") or <repo>/data) / "portfolios" / pid` per call, like `scan_health._data_dir()`.
- **No real model calls in any task.**
  - Every test injects a client built on `httpx.MockTransport`, or passes `client=None`.
  - A paid pass needs Greg's separate yes, and no task asks for one.
- Model settings:
  - Model: `claude-sonnet-5-5`, in a local `MANDATE_MODEL` constant.
  - `output_config: {"effort": "medium", "format": {"type": "json_schema", "schema": ...}}`, with adaptive thinking.
  - Server-side fallbacks: `betas=[talk_transport.FALLBACK_BETA]` and `extra_body={"fallbacks": "default"}`.
  - Calls go through `client.beta.messages.stream(...)` with `get_final_message()`, the SDK path that `talk_transport.py` verified on 0.78.0, with `client.with_options(max_retries=0)`.
- Prices are USD per million tokens, as (input, 5-minute cache write, cache read, output):
  - `claude-sonnet-5-5` = `(2.00, 2.50, 0.10, 10.00)`.
  - `claude-sonnet-5` = `(2.00, 2.50, 0.20, 10.00)`. It is the default fallback model.
  - Any unknown model = `(5.00, 6.25, 0.50, 25.00)`.
  - Cost is summed per attempt over `usage.iterations` with `talk_transport.attempts`, as `talk_chat.call_cost_usd` does.
- **Flag-off path byte-identical.** With `mandate_gate` absent or `mode: "off"`:
  - the scan makes the same `get_top_by_blended(n=..., delta_weight=0.3)` call as today, with no new keyword;
  - it writes the same board, constructs no model client, and adds no `mandate` key to the health record or history.
  - Task 9 pins this with a test written and passing *before* any wiring.
- **Never cache a failure.** A verdict line is written only for a ticker that was sent, in a response that passed the schema and the echo check. Everything else stays unjudged and is retried.
- No `stdout=DEVNULL` workers. Judging threads come from a `ThreadPoolExecutor(thread_name_prefix="mandate-judge")`, shut down with `wait=True` before the function returns, so they always end before `scan_health.finish`.
- No PM prompt change: the PM is never told about gate health (spec failure mode 9). No scoring or factor changes. Do not edit `stock_scorer.py`, `stock_discovery.py`, factor weights or gates. Read the **Sequencing** note before starting.
- Design rules for the UI:
  - A plain list and plain words.
  - No coloured accent edges, no status dots, no fat or split pills, no tracked ALL-CAPS tags.
  - Classic uses sentence case; Liquid Metal uses title case in headings.
  - Every UI change goes into both views. The phone (Classic at 760px or narrower) must not break.
  - Read every displayed word in every state before calling a UI task done.
- Git:
  - Work on `main` and stage exact paths only.
  - Commit after each task with a message ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, then push.
  - Never `git stash`, `reset --hard`, `clean`, check out another ref, or force-push.
- Backend test command: `.venv/bin/python -m pytest <paths> -v`. Dashboard commands, from `dashboard/`: `npm test -- <path>`, `npm run lint`, `npm run build`. Never run the full suite and the integration suite at the same time in this worktree.

## Sequencing (read first)

The fix for fresh fundamentals not reaching the scorer (the neutral 50 for quality and earnings) landed while this plan was being written:

- `829f0b24b` touched `scripts/stock_discovery.py`, `scripts/tests/test_legacy_prewarm_cap.py` and `scripts/tests/test_metadata_hydration_stage1.py`.
- `06f7a836a` touched `scripts/stock_scorer.py`, `scripts/ai_allocator.py`, `scripts/unified_analysis.py` and `scripts/tests/test_no_fundamentals_mark.py`.

None of those files is in this plan. The nearest neighbours are:

- `scripts/metadata_cache.py` (Task 2, additive only);
- `scripts/watchlist_manager.py` (Tasks 9–10; the new step sits between the Step 4 merge and Step 5, next to `_resolve_scan_metadata`);
- `scripts/score_store.py` (Task 1).

Before Task 1, run `git status --short` and `git log -5`. If any of those three files, or `stock_discovery.py`, has uncommitted edits from another session, do Tasks 3–8 first; they touch only new files, `scan_health.py` and `portfolio_config.py`. Never stage another session's files.

## File Structure

| File | Responsibility |
|---|---|
| `scripts/score_store.py` (modify) | `get_top_by_blended(..., allowed=)` filters before the sort and cut; `n=None` returns every row |
| `scripts/metadata_cache.py` (modify) | `company_facts(tickers, cache=None)`: descriptive fields from any record, ignoring the TTL |
| `scripts/mandate_store.py` (create) | Per-desk files: verdicts, overrides, spend ledger, pass status, shadow doc; the file lock; hashes; corrupt-file handling; compaction |
| `scripts/mandate_model.py` (create) | Prompt, schema, request, one batch call, response validation, cost and estimates |
| `scripts/mandate_gate.py` (create) | Config block and validator; `judge()`; `decide()`; `scan_step()`; full pass and estimate; panel summary |
| `scripts/scan_health.py` (modify) | `mandate` block in the health record and history (only when present); `mandate_history()`; `mandate-` threads excluded from G6 |
| `scripts/portfolio_config.py` (modify) | Calls `mandate_gate.validate_mandate_block` |
| `scripts/watchlist_manager.py` (modify) | Step 4.5 mandate gate; `mandate_judge` kwarg; mandate in `_gated`, `_force_rebuild` and both `finish` calls |
| `scripts/portfolio_factory.py` (modify) | Birth writes `mandate_gate.mode: "enforce"`; `day_zero` scans, runs the pass, then rebuilds |
| `scripts/mcr.py` (modify) | `mcr mandate judge <desk> [--yes]`, `mcr mandate status <desk>` |
| `api/routes/mandate.py` (create), `api/main.py` (modify) | Mandate summary, pass start and status, overrides, judge-one, core pins |
| `api/routes/portfolios.py` (modify) | After a config save: start a pass when the gate turns on or the DNA changes on a gated desk; refuse shadow→enforce without a full pass |
| `scripts/tests/mandate_fakes.py` (create) | MockTransport Claude client that echoes verdicts; shared by every mandate test |
| `dashboard/src/lib/api.ts` (modify) | Export `put` and `del` as `apiPut` and `apiDel` |
| `dashboard/src/control-room/lib/{api,hooks,types}.ts` (modify) | Mandate types, `crApi` calls, `useMandate`, `useMandatePass`, mutations |
| `dashboard/src/control-room/portfolio/watchlist/mandateModel.ts` (create) | Pure: summary line, list sorting, search answer, state copy (shared by both views) |
| `dashboard/src/control-room/portfolio/watchlist/MandatePanel.tsx` (create) | Classic panel, mounted in `WatchlistView` |
| `dashboard/src/control-room/world/sections/MandateSection.tsx` (create) | Liquid Metal section, mounted in `WatchlistTab` |
| `dashboard/src/control-room/settings/settingsGroups.ts` (modify) | One switch in the "mandate" group, used by both settings editors |

## Review Focus

1. **API restart or a crash during a full pass.** `mandate_pass.json` would say `running` forever. Expected: status reads `running` only while the pass lock is held; otherwise `interrupted`, with a retry offered. Test: `test_stale_running_status_reads_interrupted` (Task 11).
2. **The model echoes a ticker in a different case or with stray spaces** (`brk.b` for `BRK.B`). Expected: tickers are matched after `strip().upper()`. Any other mismatch fails the whole batch and counts the names as failed, so a fussy echo can't block the board forever. Test: `test_echo_matches_case_insensitively` (Task 5).
3. **A held position whose company is judged out.** Expected: it leaves the candidate board but is not sold, and the panel flags it as "held, judged out". Test: `test_summary_flags_held_names_judged_out` (Task 12).
4. **A DNA edit that only changes whitespace or line breaks.** Expected: the hash is the same, nothing is re-judged and the board is not preserved. Test: `test_dna_hash_ignores_whitespace` (Task 3).
5. **Removing a pin from a name that is also a `source: "CORE"` watchlist entry.** That entry keeps it core (`_load_core_watchlist`). Expected: the route removes the pin line and says the name is still core through the watchlist, rather than reporting success while the name stays. Test: `test_unpin_reports_core_kept_by_watchlist_entry` (Task 13).

---

### Task 1: `ScoreStore` filters before it cuts

**Files:**
- Modify: `scripts/score_store.py` (`get_top_by_blended`)
- Test: `scripts/tests/test_score_store.py`

**Interfaces:**
- Produces: `ScoreStore.get_top_by_blended(n: Optional[int], delta_weight: float = 0.3, max_age_days: int = STALE_SCORE_DAYS, allowed: Optional[AbstractSet[str]] = None) -> List[Tuple[str, float, float]]`.
  - `allowed=None` keeps today's behaviour.
  - `n=None` returns every ranked row.
  - The allowed filter runs before the sort and the `[:n]` cut.

- [ ] **Step 1: Write the failing tests.** Keep this file's existing `DEFAULT_DATA_DIR` patch; if it has none, add one at module scope.

```python
def _seed_ai_frontier_shape(store):
    # 516 fresh rows; ANT ranks 419th by blended score, as on the server 2026-12-18.
    rows = [{"ticker": f"T{i:03d}", "composite": 90 - i * 0.1} for i in range(516)]
    rows[418]["ticker"] = "ANT"
    store.save_scores(rows)

def test_allowed_filters_before_the_cut(tmp_path):
    store = ScoreStore("aifrontier", data_dir=tmp_path); _seed_ai_frontier_shape(store)
    allowed = {"ANT"} | {f"T{i:03d}" for i in range(400, 460)}
    top = store.get_top_by_blended(n=118, allowed=allowed)  # 2 x max_tickers(59)
    assert "ANT" in [t for t, _, _ in top]
    assert all(t in allowed for t, _, _ in top)

def test_filter_after_cut_would_have_lost_ant(tmp_path):
    store = ScoreStore("aifrontier", data_dir=tmp_path); _seed_ai_frontier_shape(store)
    assert "ANT" not in [t for t, _, _ in store.get_top_by_blended(n=118)]

def test_n_none_returns_every_fresh_row_in_rank_order(tmp_path):
    store = ScoreStore("aifrontier", data_dir=tmp_path); _seed_ai_frontier_shape(store)
    rows = store.get_top_by_blended(n=None)
    assert len(rows) == 516 and rows[418][0] == "ANT"

def test_default_call_is_unchanged(tmp_path):
    store = ScoreStore("aifrontier", data_dir=tmp_path); _seed_ai_frontier_shape(store)
    assert store.get_top_by_blended(n=5) == store.get_top_by_blended(n=5, allowed=None)
```

- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_score_store.py -v`. Expected: the new tests FAIL (unexpected keyword `allowed`; `n=None` slicing).
- [ ] **Step 3:** Implement. Skip a ticker not in `allowed` while building `blended`. Use `blended if n is None else blended[:n]`.
- [ ] **Step 4:** Run the same command. Expected: all PASS.
- [ ] **Step 5:** Commit `scripts/score_store.py scripts/tests/test_score_store.py`, with the message "ScoreStore: rank only allowed names before cutting the top N".

### Task 2: `metadata_cache.company_facts`

**Files:**
- Modify: `scripts/metadata_cache.py`. Add one function after `info_view`.
- Test: `scripts/tests/test_metadata_company_facts.py`

**Interfaces:**
- Produces: `company_facts(tickers: Iterable[str], cache: Optional[dict] = None, sector_map: Optional[Dict[str, str]] = None) -> Dict[str, dict]`.
  - Each entry has: `name` (from `longName`, then `shortName`, then `""`), `sector` (from the record, else the sector map, else `""`), `industry`, `market_cap` (float or None) and `summary` (`longBusinessSummary[:1500]`, or `""`).
  - The TTL is ignored.
  - A ticker with no record at all is absent from the result (that ticker is *waiting*).
  - Never writes, never fetches.
- Constant: `COMPANY_SUMMARY_CHARS = 1500`.

- [ ] **Step 1: Write the failing tests.** Use `MCR_DATA_DIR=tmp_path` and seed through `save_info_cache`, never pickle.
  - `test_stale_record_keeps_its_description`: a record timestamped 90 days ago returns its name, industry and summary.
  - `test_missing_record_is_absent`: the result has no key for an unseeded ticker.
  - `test_summary_capped_at_1500`.
  - `test_sector_falls_back_to_sector_map`.
  - `test_reads_only`: the info cache file's mtime is unchanged afterwards.
  - `test_uses_supplied_cache_without_loading`: pass `cache={...}` and patch `load_info_cache` to raise.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_metadata_company_facts.py -v`. Expected: FAIL (no attribute `company_facts`).
- [ ] **Step 3:** Implement with `record_info()`. Normalize keys with `str(t).strip().upper()`. Never call `is_fresh`.
- [ ] **Step 4:** Run it again, plus `scripts/tests/test_metadata_hydration_stage2.py scripts/tests/test_metadata_hydration_stage3.py`. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "metadata_cache: company facts for the mandate gate, independent of the fundamentals TTL".

### Task 3: `mandate_store`: files, lock, hashes

**Files:**
- Create: `scripts/mandate_store.py`
- Test: `scripts/tests/test_mandate_store.py`

**Interfaces:**
- Produces:
  - `desk_dir(pid) -> Path`, resolved per call from `MCR_DATA_DIR`.
  - `@contextmanager store_lock(pid)`: `fcntl.flock` on `<desk>/.mandate.lock`.
  - `dna_hash(dna: str) -> str` = `cache_layer.cache_key(" ".join(dna.split()))`.
  - `facts_hash(facts: dict) -> str` = `cache_key({"name": ..., "industry": ..., "summary": ...})`.
  - `VERDICTS = ("in", "out", "borderline")`; `BASES = ("description", "name_only")`.
  - `VERDICT_KEYS = ("dna_hash", "ticker", "verdict", "reason", "basis", "facts_hash", "prompt_version", "model", "judged_at")`.
  - `append_verdicts(pid, rows: list[dict]) -> int` validates every row (keys, enums, upper-case ticker) and raises `ValueError` before writing anything. It appends under the lock in one `write` and calls `compact(pid)` when the file has more than 2,000 lines and more than 4 × the live (hash, ticker) count.
  - `@dataclass Loaded(by_ticker: dict[str, dict], error: Optional[str])`.
  - `load_verdicts(pid, dna_hash) -> Loaded`: the latest line per ticker for that hash. It never raises. If the file is unreadable or any line is not a JSON object: log at error, move the file to `mandate_verdicts.corrupt-<YYYYmmddTHHMMSS>.jsonl` under the lock, and return `Loaded({}, "verdict file unreadable (moved aside)")`. Log through `CacheLogger("mandate_verdicts")`: `hit` with the age, `miss` with the reason.
  - `compact(pid, keep_hashes: int = 5) -> int`: keeps the latest line per (hash, ticker) for the 5 most recently judged hashes, with an atomic replace under the lock.
  - `append_override(pid, ticker, action: Literal["in", "out", "clear"], note: str = "") -> dict` and `load_overrides(pid) -> dict[str, dict]`. Only the latest event per ticker counts, and `clear` drops the ticker.
  - `record_spend(pid, *, kind: Literal["scan", "pass", "one"], requests, input_tokens, output_tokens, cost_usd) -> None` and `spent_today_usd(pid, today: Optional[date] = None) -> float`.
  - `read_json(path) -> Optional[dict]` (never raises) and `write_json_atomic(path, doc) -> None`.
  - Paths: `verdicts_path`, `overrides_path`, `spend_path` (`mandate_spend.jsonl`), `pass_status_path` (`mandate_pass.json`), `shadow_path` (`mandate_shadow.json`). All are covered by the existing `data/portfolios/*/*.jsonl` and `*.json` ignore rules.
  - `pass_lock_path(pid)` = `<desk>/.mandate-pass.lock`. It is separate from `.mandate.lock`, so a pass never holds the append lock between batches.
  - `pass_running(pid) -> bool`: a non-blocking flock probe, True while another holder has the pass lock.

- [ ] **Step 1: Write the failing tests.**
  - `test_dna_hash_ignores_whitespace`: `dna_hash("a  b\n c") == dna_hash("a b c") != dna_hash("a b d")`.
  - `test_latest_line_wins_per_hash_and_ticker`.
  - `test_old_hash_survives_for_rollback`: verdicts under hash A, then B; `load_verdicts(pid, A)` still returns A's rows.
  - `test_invalid_row_writes_nothing`: one bad enum in a batch of 3 → `ValueError`, file absent.
  - `test_corrupt_file_moved_aside_and_reads_empty`: write `"{not json\n"`; `load_verdicts` returns `error` set and `{}`; the original path is gone and one `mandate_verdicts.corrupt-*.jsonl` exists; no exception.
  - `test_compaction_keeps_five_hashes`: 7 hashes; after `compact`, only the 5 newest remain and each (hash, ticker) has one line.
  - `test_override_clear_removes`.
  - `test_spend_sums_today_only`: rows dated yesterday are excluded.
  - `test_parallel_appends_lose_no_lines`: two `multiprocessing` processes, `spawn` context, `MCR_DATA_DIR` passed in, each appending 200 rows in 20 calls. The file then has exactly 400 valid lines. This is a real parallel test, per the feedback memory.
  - `test_paths_follow_mcr_data_dir_per_call`: change `MCR_DATA_DIR` between two calls; the paths differ.
  - `test_pass_running_true_only_while_lock_held`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_store.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement. Follow `talk_chat._chat_lock` for the flock, and `scan_health._data_dir` for the per-call path.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "mandate_store: per-desk verdicts, overrides and spend, append-only under a file lock".

### Task 4: Config block and validator

**Files:**
- Create: `scripts/mandate_gate.py` (config section only)
- Modify: `scripts/portfolio_config.py`. Next to the `mission` hook in `PortfolioConfigV5`'s before-validator, add `from mandate_gate import validate_mandate_block; validate_mandate_block(value.get("mandate_gate"), value.get("strategy_dna"))` when the key is present.
- Test: `scripts/tests/test_mandate_config.py`, plus one case in `scripts/tests/test_portfolio_config.py`

**Interfaces:**
- Produces:
  - `MODES = ("off", "shadow", "enforce")`, `BORDERLINE = ("include", "exclude")`.
  - `DEFAULTS = {"mode": "off", "borderline": "include", "max_names_per_pass": 3000, "max_usd_per_day": 5.0}`.
  - `gate_config(config: Optional[dict]) -> dict`: defaults merged with the block. Never raises; a non-dict block reads as defaults.
  - `validate_mandate_block(block, strategy_dna) -> None`: raises `ValueError` with a field-named message for any of:
    - the block is not an object;
    - an unknown key;
    - `mode` or `borderline` not in its list;
    - `max_names_per_pass` not an int from 1 to 20000;
    - `max_usd_per_day` not a finite number in (0, 100];
    - `mode` is shadow or enforce while `strategy_dna` is empty or whitespace. Message: `mandate_gate.mode needs a non-empty strategy_dna`.

- [ ] **Step 1: Write the failing tests.**
  - `test_absent_block_reads_off`.
  - `test_enforce_refused_with_empty_dna`.
  - `test_rejects_unknown_mode`, `test_rejects_bool_as_int`, `test_rejects_unknown_key`.
  - `test_full_valid_block_roundtrips_through_validate_config_document` (in `test_portfolio_config.py`): the saved config keeps the block unchanged.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_config.py scripts/tests/test_portfolio_config.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "Mandate gate config block: off by default, validated with the desk config".

### Task 5: `mandate_model`: one batch call, validated

**Files:**
- Create: `scripts/mandate_model.py`, `scripts/tests/mandate_fakes.py`
- Test: `scripts/tests/test_mandate_model.py`

**Interfaces:**
- Produces in `mandate_model`:
  - Constants: `MANDATE_MODEL = "claude-sonnet-5-5"`, `EFFORT = "medium"`, `MAX_TOKENS = 16000`, `BATCH_SIZE = 40`, `PROMPT_VERSION = 1`, `PRICES`, `UNKNOWN_PRICE`.
  - `system_text(dna: str) -> str`, using the exact copy below.
  - `response_schema() -> dict`, built with `pm_contract.obj`/`string`: `{"verdicts": [{"ticker": string(16), "verdict": {"enum": ["in", "out", "borderline"]}, "reason": string(240)}]}`.
  - `build_request(dna: str, companies: list[dict]) -> dict`: the stream kwargs.
    - Model, max tokens and `thinking={"type": "adaptive"}`.
    - `output_config={"effort": "medium", "format": {"type": "json_schema", "schema": response_schema()}}`.
    - `system=[{"type": "text", "text": system_text(dna), "cache_control": {"type": "ephemeral"}}]`.
    - One user message whose content is `json.dumps({"companies": [...]})`. Each company has `ticker, name, sector, industry, market_cap_usd, summary`.
    - `betas=[FALLBACK_BETA]` and `extra_body={"fallbacks": "default"}`.
  - `@dataclass BatchResult(ok: bool, verdicts: dict[str, dict], error: Optional[str], model: str, fell_back: bool, input_tokens: int, output_tokens: int, cost_usd: float)`.
  - `call_batch(client, dna: str, companies: list[dict], *, timeout_s: float) -> BatchResult`. It never raises. Every exception becomes `ok=False` with the error text, and usage is recorded when a response arrived.
  - `cost_usd(response: dict) -> float`.
  - `estimate_request_usd(n_companies: int) -> float`: input `600 + 350·n` tokens and output `150·n` tokens, at Sonnet 5.5 prices.
  - `get_client()`: `ai_review.get_ai_client()`, or None.
- Basis is computed in code, not by the model: `"name_only"` when the summary is empty, else `"description"`.
- Produces in `mandate_fakes`:
  - `fake_client(verdict_for: Callable[[str], str] | None = None, *, mutate=None, status=200, stop_reason="end_turn", iterations=None) -> (anthropic.Anthropic, Capture)`.
  - It is a real SDK client on `httpx.MockTransport`. It parses each request's user JSON and streams back one text block: `{"verdicts": [...]}` for every ticker sent, with `verdict_for(ticker)` (default `"in"`) and a fixed reason.
  - `mutate(list) -> list` lets a test drop, duplicate or add rows. `status=500` or a raised `httpx.ReadTimeout` simulates a failure.
  - Copy the SSE helpers from `test_talk_transport.py`.

Exact system text (`PROMPT_VERSION = 1`). This is fixed copy from the spec:

```
Here is a desk's mandate. Judge whether each company's business falls inside the universe this mandate describes. Judge the business, not the stock: ignore valuation, price moves, timing and quality, which are judged later. Use the scope parts of the mandate (what kinds of companies), not its style parts (horizon, sizing, risk).

Verdicts:
- in: the company's core business is clearly inside the mandate's scope.
- out: clearly outside the scope, or a company that merely uses what the mandate is about rather than being in that business.
- borderline: a material but non-core part of the business is inside the scope, or the information given is not enough to tell.

When a company has no description, judge from its name and industry and what you know about it. Return exactly one verdict for every ticker you are given, and no others. Give each a reason of one sentence, at most 25 words.

MANDATE:
{dna}
```

Validation in `call_batch`:
- `stop_reason` must be `end_turn`. Anything else (`refusal`, `max_tokens`) is a failure.
- The text must parse as JSON.
- The `verdicts` list must hold exactly the sent tickers, each once, compared after `strip().upper()`.
- Every verdict must be in the enum, and the reason must be a non-empty string.
- Any violation fails the whole batch, and `verdicts` is then `{}`.

- [ ] **Step 1: Write the failing tests.**
  - `test_request_wire_shape`: model `claude-sonnet-5-5`; `output_config.effort == "medium"`; the format type is `json_schema`; the beta header contains `server-side-fallback-2026-07-01`; the body has `"fallbacks": "default"`.
  - `test_valid_batch_returns_every_ticker`.
  - `test_echo_matches_case_insensitively` (Review Focus 2).
  - `test_missing_ticker_fails_whole_batch`, `test_extra_ticker_fails_whole_batch`, `test_duplicate_ticker_fails_whole_batch`.
  - `test_malformed_json_fails`, `test_refusal_fails`, `test_max_tokens_fails`.
  - `test_http_500_and_timeout_fail_without_raising`.
  - `test_cost_prices_fallback_attempt_as_its_own_model`: `iterations` holds one `claude-sonnet-5-5` attempt and one `fallback_message` attempt with `model: "claude-sonnet-5"`; the cost equals the sum at each model's prices.
  - `test_no_retries`: on a 500, the transport saw exactly 1 request.
  - `test_estimate_40_names`: `estimate_request_usd(40)` ≈ `(14600*2 + 6000*10)/1e6`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_model.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement. Stream with `client.with_options(max_retries=0).beta.messages.stream(**request, timeout=timeout_s)`, then `.get_final_message().to_dict()`. Use `talk_transport.text_of`, `served_by` and `attempts`.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "mandate_model: Sonnet 5.5 batch verdicts with structured output, fallbacks and strict echo check".

### Task 6: `mandate_gate.judge`: what to send, caps, never cache a failure

**Files:**
- Modify: `scripts/mandate_gate.py`
- Test: `scripts/tests/test_mandate_judge.py`

**Interfaces:**
- Consumes: Tasks 2, 3 and 5.
- Produces:
  - Constants: `SCAN_MAX_NAMES = 80`, `SCAN_DEADLINE_S = 45`, `SCAN_CONCURRENCY = 2`, `PASS_CONCURRENCY = 4`, `PASS_REQUEST_TIMEOUT_S = 180`, `REJUDGE_AFTER_DAYS = 180`.
  - `verdict_status(row: Optional[dict], facts_hash_now: str, now: datetime) -> str`, one of:
    - `"current"`;
    - `"absent"`;
    - `"facts_changed"`, which also covers a `name_only` verdict whose summary has since appeared, because the facts hash changes;
    - `"prompt_changed"`;
    - `"aged"`: older than 180 days, still counts as judged, and is queued last.
  - `@dataclass JudgeRun(sent: int, judged: int, failed: set[str], waiting: set[str], skipped: set[str], requests: int, input_tokens: int, output_tokens: int, cost_usd: float, model: Optional[str], errors: list[str], stop_reason: Optional[str])`.
    - `waiting`: names with no facts record.
    - `skipped`: names left for later by a cap or the deadline.
    - `stop_reason`: None, `"names_cap"`, `"usd_cap"`, `"deadline"` or `"no_client"`.
  - `judge(pid: str, dna: str, tickers: list[str], *, client, kind: Literal["scan", "pass", "one"], max_names: int, max_usd_per_day: float, deadline_s: float, concurrency: int, force: bool = False, facts: Optional[dict] = None, on_progress: Optional[Callable[[int, int], None]] = None) -> JudgeRun`.

Algorithm (the parts the signature leaves open):
1. Facts come from `company_facts(tickers)` unless passed in. Names with no facts go to `waiting`.
2. Pick the names to send, in the order given (callers pass names best rank first): first `absent`, `facts_changed` and `prompt_changed` (all of them with `force=True`), then `aged`. Cut at `max_names`.
3. Make batches of `BATCH_SIZE`.
4. Before submitting each batch, admit it: `spent_today_usd(pid) + estimate_request_usd(len(batch))` must not exceed `max_usd_per_day`. Otherwise stop with `usd_cap`.
5. Submit on `ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="mandate-judge")`, used as a `with` block so it shuts down with `wait=True`.
6. The per-request timeout is `min(PASS_REQUEST_TIMEOUT_S, remaining deadline)`. No new batch is submitted after the deadline.
7. For each result: `record_spend` always, when a response arrived. `append_verdicts` only on `ok`, with `basis` computed from the facts, the current `facts_hash`, `prompt_version` and the served `model`. On a failure, add the batch to `failed` and its error to `errors`.

**Builder's call:** concurrent scan and pass admissions are check-then-call, so the daily cap can be overshot by at most the in-flight requests, about 4 × $0.09. This is documented in the docstring and not locked, because a reservation scheme isn't worth it for a $5 cap.

- [ ] **Step 1: Write the failing tests.** Use `mandate_fakes` and seed facts with `save_info_cache` under `MCR_DATA_DIR`.
  - `test_failed_batch_writes_nothing_and_is_retried`: the first client returns 500; there are no verdict lines; a second run with a good client judges them.
  - `test_valid_batch_writes_verdicts_with_hashes`.
  - `test_current_verdicts_are_not_resent`: second run `sent == 0`, and the transport saw 0 requests.
  - `test_facts_change_rejudges`, `test_name_only_upgrades_when_summary_appears`.
  - `test_rollback_reuses_old_hash_without_a_call`.
  - `test_names_cap_leaves_rest_skipped`: 100 names, `max_names=80` → 2 requests, 20 skipped, `stop_reason == "names_cap"`.
  - `test_usd_cap_stops_before_the_call`: pre-record $4.99 spend; nothing is sent; `stop_reason == "usd_cap"`.
  - `test_daily_cap_counts_spend_from_both_kinds`: pass spend plus scan spend are summed.
  - `test_deadline_stops_new_batches`: monkeypatch `time.monotonic`.
  - `test_no_judging_threads_survive`: after `judge` returns, no thread name starts with `mandate-judge`.
  - `test_waiting_names_without_facts_are_not_sent`.
  - `test_no_client_judges_nothing`: `client=None` → `stop_reason == "no_client"`, nothing written.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_judge.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "mandate_gate.judge: send only unjudged names, within caps; never save a failed batch".

### Task 7: `mandate_gate.decide`: eligibility, precedence, coverage

**Files:**
- Modify: `scripts/mandate_gate.py`
- Test: `scripts/tests/test_mandate_decide.py`

**Interfaces:**
- Consumes: Task 3 (`load_verdicts`, `load_overrides`, `pass_running`). `scan_health.mandate_history` arrives in Task 8; until then, tests pass `history=` explicitly.
- Produces:
  - Constants: `COVERAGE_MIN = 0.95`, `MIN_ELIGIBLE = 20`, `COLLAPSE_FACTOR = 0.5`.
  - `@dataclass GateDecision(mode: str, passed: bool, reason: Optional[str], eligible: set[str], core: set[str], excluded: set[str], first_enforced: bool, block: dict)`.
  - `decide(pid: str, config: dict, *, pool: list[str], core: set[str], board_before: Optional[int], history: Optional[list[dict]] = None, run: Optional[JudgeRun] = None, context: Literal["scan", "rebuild"] = "scan") -> GateDecision`.

Rules:
1. **Verdicts and overrides.** Verdicts come from `load_verdicts(pid, dna_hash(config["strategy_dna"]))`; a `current` or `aged` row counts. Overrides come from `load_overrides(pid)`.
2. **Judged.** A pool name counts as judged when it has a counting verdict or an override.
3. **Eligible.** A name is eligible when its override is `in`, or when it has no override and its verdict is `in`, or `borderline` with `borderline: include`.
4. **Excluded.** Names with an `out` override, and names whose verdict is not eligible.
5. **Core.** Core is `core − {names with an out override}`; Greg's exclude beats a pin. A pin beats any model verdict. Core names are added to `eligible`.
6. **Coverage pass.** The gate passes only when all of these hold:
   - judged/pool ≥ 0.95, with `pool` de-duplicated and non-empty;
   - the non-core eligible count ≥ `min(MIN_ELIGIBLE, scan_health.minimum_healthy_board(config))`;
   - the collapse check holds: with ≥ 1 prior history row where mode is enforce and status is pass, non-core eligible ≥ 0.5 × the median of `eligible` over the last 5 such rows;
   - `load_verdicts().error` is None.
7. **First enforced.** `first_enforced` is True when no history row has `mode == "enforce" and status == "pass" and dna_hash == current`.
8. **Reasons** (exact copy, first failing rule wins). `{kept}` is `board kept`, or `no board built yet` when `board_before` is 0 or None.
   - Corrupt file: `mandate gate: verdict file unreadable (moved aside); {kept}`.
   - Old hash only (verdicts exist under another hash but none under this one): `mandate gate: board built under the previous DNA; re-judging ({judged} of {pool} judged); {kept}`.
   - Coverage: `mandate gate: {pool-judged} of {pool} names have no verdict ({cause}); {kept}`. The cause is `model unavailable` when `run.stop_reason == "no_client"`, `a full pass is running` when a pass is running, `daily budget reached` for `usd_cap`, `{n} failed` when `run.failed`, and `waiting for the next pass` otherwise.
   - Too few: `mandate gate: only {e} names eligible (need {min}); {kept}`.
   - Collapse: `mandate gate: only {e} names eligible, under half this desk's usual {median}; {kept}`.
9. **Block.** `block = {mode, dna_hash, pool, in, out, borderline, waiting, failed, overrides_applied, eligible, coverage (rounded 4), requests, input_tokens, output_tokens, cost_usd, model, status ("pass" | "blocked" | "shadow"), reason, first_enforced}`. In shadow mode `passed` is always True and the status is `"shadow"`.

- [ ] **Step 1: Write the failing tests.**
  - `test_94pct_blocks_96pct_passes`.
  - `test_zero_eligible_blocks`.
  - `test_collapse_under_half_median_blocks`.
  - `test_borderline_include_and_exclude`.
  - `test_out_override_beats_pin`.
  - `test_pin_beats_out_verdict`.
  - `test_in_override_beats_out_verdict`.
  - `test_overrides_survive_dna_change`.
  - `test_dna_edit_reason_names_previous_dna`.
  - `test_corrupt_file_blocks_with_reason`.
  - `test_new_desk_reason_says_no_board_yet`.
  - `test_first_enforced_true_until_a_pass_row_for_this_hash`.
  - `test_shadow_never_blocks`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_decide.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "mandate_gate.decide: eligibility, precedence and coverage rules".

### Task 8: Scan health carries the mandate block

**Files:**
- Modify: `scripts/scan_health.py`: `_append_history`, `_scan_thread_count`, and a new reader.
- Test: `scripts/tests/test_scan_health.py`

**Interfaces:**
- Produces:
  - `finish(..., mandate=dict)`: no change is needed, because `final_fields` already stores non-None values.
  - `_append_history` adds `"mandate": health["mandate"]` **only when the health record has a non-None `mandate`**, so the history rows of a desk with the gate off are byte-identical.
  - `mandate_history(portfolio_id, n: Optional[int] = 5) -> list[dict]`: the `mandate` blocks of the last n rows that are not degraded and have one, oldest first. Never raises.
  - `_scan_thread_count` also leaves out threads whose name starts with `"mandate-"`. That covers the API's pass thread and its `mandate-judge` workers, which can overlap an in-API scan.

- [ ] **Step 1: Write the failing tests.**
  - `test_history_row_has_no_mandate_key_when_absent`: with `finish` called without `mandate`, the JSON keys equal today's set.
  - `test_history_row_keeps_mandate_block`.
  - `test_mandate_history_skips_degraded_and_missing`.
  - `test_mandate_threads_not_counted_as_leak`: start an `Event`-blocked thread named `mandate-pass-x` between `begin` and `finish`; `thread_delta == 0`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_scan_health.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. Then replace `decide`'s `history` parameter default with a call to `scan_health.mandate_history(pid)` when it is None, and keep the parameter for tests.
- [ ] **Step 4:** Run `scripts/tests/test_scan_health.py scripts/tests/test_mandate_decide.py`. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "scan_health: record the mandate block; mandate threads are not a leak".

### Task 9: Scan wiring I: flag-off pin, then enforce ranks only eligible names

**Files:**
- Modify: `scripts/watchlist_manager.py` (`_run_update_cycle`, `update_watchlist` method and module function, `_finish_preserved_run`)
- Modify: `scripts/mandate_gate.py` (add `scan_step`)
- Test: `scripts/tests/test_mandate_scan_wiring.py`. Copy the `isolated` fixture and the `_mgr`/`_seed`/`_run` helpers pattern from `test_write_barrier_ordering.py`; also patch `score_store.DEFAULT_DATA_DIR` at module scope.

**Interfaces:**
- Consumes: Tasks 1, 6, 7 and 8.
- Produces:
  - `mandate_gate.scan_step(pid, config, *, ranked: list[tuple[str, float, float]], scanned: Optional[set[str]], extra: list[str], core: set[str], board_before: Optional[int], judge_now: bool, client=None) -> Optional[GateDecision]`. It returns None when the mode is off.
    - `pool` = ranked tickers (dropping any not in `scanned` when `scanned` is not None) + `extra` + `core`, in order, de-duplicated.
    - It judges the pool in rank order with the scan caps (`SCAN_MAX_NAMES`, `SCAN_DEADLINE_S`, `SCAN_CONCURRENCY`), but only when `judge_now` is set and no pass is running. The client comes from `mandate_model.get_client()` when none is given.
    - It then calls `decide`.
  - `WatchlistManager.update_watchlist(self, run_discovery=True, full_universe=False, mandate_judge: bool = True)`, and the module-level `update_watchlist(run_discovery=True, portfolio_id=None, full_universe=False, mandate_judge: bool = True)`.

Wiring (the order matters; everything else in the cycle is unchanged):
1. At the top of the cycle, read `_mandate_mode = mandate_gate.gate_config(self.config)["mode"]`. Change `_gated = stage3 or _determ` to `_gated = stage3 or _determ or _mandate_mode == "enforce"`.
2. In Step 4, inside the existing `try`, **only when `_mandate_mode != "off"`**:
   - `_mandate_ranked = store.get_top_by_blended(n=None, delta_weight=0.3)`;
   - `_mandate_scanned = scanned` when the fossil guard ran, else None.
   - The existing 2N call is left exactly as it is.
3. **Step 4.5**, after the live-discovery merge and before `stats["evaluated"]`, only when the mode is not off:
   - Call `scan_step` with `extra` = the merged candidate keys that are not in `_mandate_ranked`, and `judge_now=mandate_judge`. Set `stats["mandate"] = decision.block`.
   - In **enforce**, if `not decision.passed`: set `stats["degraded_mandate"] = True`, call `self._finish_preserved_run(stats, {"reasons": [decision.reason]}, run_discovery, full_universe)`, and `return stats`.
   - In **enforce**, if passed:
     - Set `core_tickers = decision.core`.
     - Rebuild `candidate_tickers_with_meta` from `ScoreStore(pid).get_top_by_blended(n=self.max_tickers * 2, delta_weight=0.3, allowed=decision.eligible - fossils)`. `fossils` is the pool names outside `scanned`.
     - Then re-append any eligible merged live candidates that are still missing, keeping their meta.
     - Set `stats["mandate_force_rebuild"] = decision.first_enforced`.
   - In **shadow**, see Task 10.
4. Add `or bool(stats.get("mandate_force_rebuild"))` to the `_force_rebuild` expression.
5. Pass `mandate=stats.get("mandate")` to both `scan_health.finish` calls: the one in `_finish_preserved_run`, and the Step 9 one.

- [ ] **Step 1: Write the flag-off regression test and run it on the unchanged code.**
  - `test_flag_off_board_and_calls_are_unchanged`. Seed 3 board names and a `_Store` stub that records every `get_top_by_blended` call. Run with no `mandate_gate` key, then on a fresh desk with `{"mode": "off"}`. Patch `mandate_model.get_client` to raise, and patch `mandate_gate.scan_step` with `patch.object(..., side_effect=AssertionError, create=True)`, because it doesn't exist yet. Assert:
    - the watchlist bytes are equal between the two runs (normalize nothing; both run the same day);
    - the recorded calls are exactly `[{"n": 100, "delta_weight": 0.3}]` each time;
    - no history row has a `"mandate"` key;
    - `stats` has no `mandate` key.
  - Run `.venv/bin/python -m pytest scripts/tests/test_mandate_scan_wiring.py::test_flag_off_board_and_calls_are_unchanged -v`. Expected: PASS before any wiring. This pins today's behaviour. (`mandate_gate`/`mandate_model` exist from Tasks 4–5, so the patches resolve.)
- [ ] **Step 2: Write the failing enforce tests.** Use a real `ScoreStore` under the patched `DEFAULT_DATA_DIR`, seeded with the AI Frontier shape from Task 1, plus verdicts written through `mandate_store`.
  - `test_enforce_off_mandate_names_cannot_rank`: names with an `out` verdict are absent from the board.
  - `test_enforce_in_mandate_name_below_old_cut_makes_board`: ANT at 419 of 516 is on the board.
  - `test_enforce_exclude_override_removes_core_name`.
  - `test_enforce_held_positions_untouched`: the positions CSV bytes are unchanged.
  - `test_enforce_first_run_sets_force_rebuild_and_g3_quiet`: the health record's reasons have no "board swung".
  - `test_mandate_judge_false_sends_nothing`.
- [ ] **Step 3:** Run the file. Expected: the enforce tests FAIL; the flag-off test still PASSES.
- [ ] **Step 4:** Implement the wiring above and `scan_step`.
- [ ] **Step 5:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_scan_wiring.py scripts/tests/test_write_barrier_ordering.py scripts/tests/test_score_first_watchlist.py scripts/tests/test_metadata_hydration_stage3.py scripts/tests/test_scan_resolution.py scripts/tests/test_coverage_capture.py -v`. Expected: all PASS.
- [ ] **Step 6:** Commit, with the message "Scan: mandate gate ranks only eligible names (enforce); flag-off path pinned unchanged".

### Task 10: Scan wiring II: preserve, shadow, DNA edit, corrupt file

**Files:**
- Modify: `scripts/watchlist_manager.py` (Step 4.5 shadow branch), `scripts/mandate_gate.py` (`write_shadow`)
- Test: `scripts/tests/test_mandate_scan_wiring.py`

**Interfaces:**
- Produces: `mandate_gate.write_shadow(pid, decision: GateDecision, would_be: list[str], board_now: list[str]) -> None`. It writes `mandate_shadow.json` = `{at, dna_hash, would_be_board, would_drop, would_add, block}`. `would_be` is `core` plus the first `max_tickers` names of `get_top_by_blended(..., allowed=eligible − fossils)`.

- [ ] **Step 1: Write the failing tests.** Reuse the frozen-write assertions from `test_write_barrier_ordering.py`.
  - `test_94pct_preserves_board_byte_identical_no_backup_no_event`: with a removable poor performer queued, it is not removed.
  - `test_96pct_builds_board_with_waiting_count_in_health`.
  - `test_collapse_preserves_board`.
  - `test_zero_eligible_preserves_board`.
  - `test_dna_edit_preserves_with_previous_dna_reason`: verdicts under the old hash only.
  - `test_rollback_rebuilds_from_old_verdicts_without_a_call`.
  - `test_corrupt_verdict_file_preserves_and_moves_aside_no_raise`.
  - `test_model_unavailable_uses_cached_verdicts`: with `get_client() → None`, 97% cached → built.
  - `test_shadow_board_unchanged_and_shadow_file_written`: the board equals the flag-off board; `mandate_shadow.json` and the health `mandate` block (`status == "shadow"`) are written.
  - `test_judging_pool_shut_before_finish`: wrap `scan_health.finish` to assert that no `mandate-judge` threads are alive when it is entered.
- [ ] **Step 2:** Run the file. Expected: the new tests FAIL (mostly shadow and `write_shadow`; some preserve cases may already pass from Task 9 — keep them as pins).
- [ ] **Step 3:** Implement the shadow branch: `write_shadow`, with candidates and core left untouched.
- [ ] **Step 4:** Run the Task 9 Step 5 command. Expected: all PASS.
- [ ] **Step 5:** Commit, with the message "Scan: mandate gate preserves the board on low coverage; shadow mode records the would-be board".

### Task 11: Full pass, estimate, pass status, `mcr mandate`

**Files:**
- Modify: `scripts/mandate_gate.py`, `scripts/mcr.py`
- Test: `scripts/tests/test_mandate_pass.py`

**Interfaces:**
- Produces:
  - `pass_pool(pid, config) -> list[str]`: `ScoreStore(pid).get_top_by_blended(n=None)` tickers in rank order, then core (`data_files.get_core_watchlist_file`), then creation seeds read from `curated_universe.json` the way `portfolio_factory.day_zero` reads them.
    - **Builder's call:** universe names that never scored are not judged. They cannot rank, so judging them would cost money with no effect on the board.
  - `estimate_pass(pid, config) -> dict` = `{"names", "waiting_for_facts", "requests", "est_usd", "max_names", "usd_left_today"}`.
  - `class PassRunning(RuntimeError)`.
  - It uses `mandate_store.pass_running` and `pass_lock_path` from Task 3.
  - `run_full_pass(pid, *, client=None, on_progress=None) -> dict`:
    - Holds the pass lock for the whole run and raises `PassRunning` if it is held.
    - Writes `mandate_pass.json` with `{"status": "running", "started_at", "done", "total", "dna_hash"}`, updates `done` on progress, and finishes with `complete` or `error` plus `finished_at`, `cost_usd`, `judged`, `failed`, `skipped` and `stop_reason`.
    - Uses `judge(kind="pass", max_names=cfg["max_names_per_pass"], max_usd_per_day=cfg["max_usd_per_day"], deadline_s=1800, concurrency=PASS_CONCURRENCY)`.
    - `client=None` → `mandate_model.get_client()`. If that is None, the status is `error` with `No Anthropic key is set on this server.`
  - `pass_status(pid) -> dict`: the file contents, with `status` rewritten to `"interrupted"` when the file says `running` but `pass_running(pid)` is False (Review Focus 1). `{"status": "none"}` when there is no file.
  - `full_pass_exists(pid, dna_hash) -> bool`: coverage of `pass_pool` under that hash is ≥ 0.95.
  - CLI subcommands, using `cmd_mandate(args) -> int`:
    - `mcr mandate judge <desk> [--yes]` prints the estimate (names, requests, `$x.xx`). Without `--yes` it prints `Add --yes to start (paid).`, returns 0 and makes no call. With `--yes` it runs the pass, prints the result line, and then prints `Next scan rebuilds the board; or run: mcr fetch <desk>`.
    - `mcr mandate status <desk>` prints the summary counts and the pass status.

- [ ] **Step 1: Write the failing tests.**
  - `test_pass_judges_whole_pool_in_batches_of_40`.
  - `test_second_pass_refused_while_running`: hold the lock in another thread → `PassRunning`.
  - `test_stale_running_status_reads_interrupted`.
  - `test_pass_and_scan_append_concurrently_lose_no_lines`: a real thread running `run_full_pass` and another running `scan_step(judge_now=True)` on disjoint names, both with fake clients. Afterwards every name has exactly one verdict, and the line count equals the names judged.
  - `test_estimate_counts_only_unjudged_with_facts`.
  - `test_cli_without_yes_makes_no_call`: the transport saw 0 requests.
  - `test_cli_with_yes_runs_pass`.
  - `test_no_client_status_error_message`.
  - `test_scan_skips_incremental_while_pass_runs`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_mandate_pass.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "Mandate full pass job with honest status, and mcr mandate judge/status".

### Task 12: API: mandate summary, pass, overrides, judge-one

**Files:**
- Create: `api/routes/mandate.py`
- Modify: `api/main.py` (`app.include_router(mandate_routes.router)`, next to `dna_routes`), `scripts/mandate_gate.py` (`summary`)
- Test: `tests/test_mandate_api.py`. Call the route functions directly, as `tests/test_portfolio_config_api.py` does. Insert `scripts/tests` on `sys.path` for `mandate_fakes`.

**Interfaces:**
- `router = APIRouter(prefix="/api/portfolios", tags=["mandate"])`. Every route uses `Depends(validate_portfolio_id)`. Ticker path params must match `^[A-Z0-9][A-Z0-9.\-]{0,11}$` after `.upper()`, else 400.
- `mandate_gate.summary(pid, config) -> dict`. It never raises; if a section fails, it is replaced by an `error` string. The fields:
  - `mode`, `dna_hash`, `dna_saved_at` (`strategy_dna_changed_at`, else `created_at`), and `counts` = `{in, borderline, out, waiting}` over `pass_pool`.
  - `last_scan`: the `mandate` block from `scan_health.read(pid)`, or None.
  - `pass`: `pass_status(pid)`.
  - `estimate`: `estimate_pass(...)`.
  - `rows`: one per pool name: `{ticker, name, verdict | null, reason, basis, judged_at, score, rank, on_board, pinned, held, override: {action, note, at} | null, override_predates_dna: bool, named_at_creation: bool, status}`.
    - `rank` is the 1-based position among all fresh rows by blended score.
    - `held` comes from `positions.csv`, read through `portfolio_state.load_portfolio_state(fetch_prices=False, portfolio_id=pid)`.
    - `status` is one of `on_board | eligible_below_cutoff | out | waiting`.
- Routes:
  - `GET /{pid}/mandate` → `summary`.
  - `POST /{pid}/mandate/pass` → 400 `Turn the mandate gate on first.` when the mode is off; 409 when a pass is running; otherwise it starts `run_full_pass` on `tracked_thread(name=f"mandate-pass-{pid}", daemon=True)` and returns `{"status": "running"}`. On a `complete` result whose coverage is now ≥ 0.95, the thread calls `api.routes.discovery.start_scan(pid)`, so the board rebuilds and the scan status shows it.
    - **Builder's call:** the spec says "the next scan rebuilds". Starting it right away is the same rebuild without a day's wait, and it goes through the existing scan job and its semaphore.
  - `GET /{pid}/mandate/pass` → `pass_status`.
  - `PUT /{pid}/mandate/overrides/{ticker}` with body `{action: "in" | "out" | "clear", note?: str ≤ 200}`. `out` on a pinned ticker → 409 `Remove the pin first: a pin and an out override contradict each other.` Returns the new override map entry.
  - `POST /{pid}/mandate/judge/{ticker}` → `judge(..., kind="one", force=True, max_names=1, deadline_s=60, concurrency=1)`. 400 if the gate is off; 409 if the name has no facts (`waiting`). Returns the new row.

- [ ] **Step 1: Write the failing tests.**
  - `test_summary_joins_scores_and_board`.
  - `test_summary_flags_held_names_judged_out` (Review Focus 3).
  - `test_summary_survives_corrupt_verdict_file`: 200, with an `error` or empty counts, and no exception.
  - `test_summary_marks_creation_names_judged_out`.
  - `test_pass_refused_when_gate_off`, `test_pass_409_when_running`.
  - `test_override_out_refused_on_pinned`.
  - `test_override_roundtrip`.
  - `test_judge_one_forces_rejudge` (fake client).
  - `test_bad_ticker_400`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_mandate_api.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "API: mandate summary, full pass, overrides and judge-one routes".

### Task 13: API: core pins, and the config-save hook

**Files:**
- Modify: `api/routes/mandate.py` (core routes), `api/routes/portfolios.py` (`update_portfolio_config`)
- Test: `tests/test_core_pin_api.py`, `tests/test_portfolio_config_api.py`

**Interfaces:**
- `PUT /api/portfolios/{pid}/core/{ticker}` and `DELETE` on the same path. These are the first API for core pins.
  - They write `data_files.get_core_watchlist_file(pid)` under `portfolio_lock(pid)`, with an atomic temp file and replace.
  - Existing lines are kept, whatever their form (`{"ticker": ...}` dicts or bare strings).
  - `PUT` appends `{"ticker": T, "added": <date>, "source": "dashboard"}`, unless the name is already pinned (idempotent). It returns 409 when the ticker has an `out` override.
  - `DELETE` drops every line for T. It returns `{"pinned": false, "still_core_via_watchlist": bool}`; the flag is true when an ACTIVE watchlist entry has `source == "CORE"` (Review Focus 5).
- In `update_portfolio_config`, after a successful save:
  - Let `before`/`after` be `gate_config(current)["mode"]` and `gate_config(saved)["mode"]`.
  - If `before == "shadow"` and `after == "enforce"` and `not full_pass_exists(pid, dna_hash(saved dna))`, refuse **before saving** with 400 `Run a full pass before switching from shadow to enforce.`
    - **Builder's call:** the spec's failure mode 6 refusal applies only to shadow→enforce. Greg's decision 4 turns the three desks from off straight to enforce with no shadow, and there the coverage rule keeps their boards until the pass finishes.
  - Start a pass (the Task 12 starter; skipped silently if one is running) when the gate goes from `off` to on, or when the DNA hash changed while the gate is on.
  - Add `"mandate_pass": "started" | "running" | None` to the response.

- [ ] **Step 1: Write the failing tests.**
  - `test_pin_writes_atomically_and_keeps_other_lines`: string and dict lines both survive.
  - `test_pin_refused_with_out_override`.
  - `test_unpin_reports_core_kept_by_watchlist_entry`.
  - `test_pin_takes_desk_lock`: patch `portfolio_lock` with a recorder.
  - `test_parallel_pins_lose_none`: 2 threads × 20 tickers → 40 lines.
  - In `test_portfolio_config_api.py`:
    - `test_turning_gate_on_starts_pass` (pass starter stubbed).
    - `test_dna_edit_on_gated_desk_starts_pass`.
    - `test_shadow_to_enforce_refused_without_pass`: the config file is unchanged.
    - `test_gate_off_save_starts_no_pass`.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest tests/test_core_pin_api.py tests/test_portfolio_config_api.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it, plus `tests/test_dna_history_api.py`. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "API: core pins with lock and atomic write; config save starts a mandate pass".

### Task 14: Birth enforces by default; `day_zero` order

**Files:**
- Modify: `scripts/portfolio_factory.py` (`birth` step 2, `day_zero`)
- Test: `scripts/tests/test_birth_mandate_gate.py`. Follow `scripts/tests/test_birth_etf_holdings.py` for the birth fixtures and interview stub.

**Interfaces:**
- `birth` writes `config["mandate_gate"] = dict(mandate_gate.DEFAULTS, mode="enforce")` for every new desk, forks included, beside the other birth rails. The validator in Task 4 already requires the DNA, which birth always has.
- `day_zero(pid)`, when the saved mode is enforce:
  1. `update_watchlist(run_discovery=True, portfolio_id=pid, full_universe=True, mandate_judge=False)`. This scores and writes the ScoreStore. With no verdicts the gate preserves the empty board, and health reads `... ; no board built yet`.
  2. `mandate_gate.run_full_pass(pid)`.
  3. If the pass finished `complete`: `update_watchlist(run_discovery=False, portfolio_id=pid, mandate_judge=False)`, which rebuilds in enforce without re-scanning. Then `scan_health.finish(pid, config=cfg, board_after=stats["total_active"], force_rebuild=True, mandate=stats.get("mandate"))`, so health describes the built board.
  4. `out["mandate"] = {"pass": <status dict>, "board": stats.get("total_active")}`. A pass error leaves the board empty. That is failure mode 7: the desk stays born, and the panel's Run a full pass button is the retry.
  - With the mode not enforce, `day_zero` is unchanged.
  - **Builder's call:** step 1 runs in enforce, not shadow. Shadow writes the ungated board, which would leave a board of unjudged names if the pass then failed, and the spec's failure mode 7 says that board must stay empty.

- [ ] **Step 1: Write the failing tests.**
  - `test_birth_writes_enforce_block`.
  - `test_fork_writes_enforce_block_and_copies_no_verdicts`.
  - `test_day_zero_scan_then_pass_then_rebuild` (record the call order: `update_watchlist(run_discovery=True, ...)`, `run_full_pass`, `update_watchlist(run_discovery=False, ...)`).
  - `test_day_zero_pass_failure_leaves_empty_board_and_born_desk`.
  - `test_day_zero_unchanged_when_gate_off`.
  - `test_birth_still_writes_etf_disabled_without_etfs`, a guard on the `612bd3a2b` behaviour.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest scripts/tests/test_birth_mandate_gate.py scripts/tests/test_birth_etf_holdings.py scripts/tests/test_portfolio_factory_dna_history.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "Birth: new desks enforce the mandate gate; day zero scans, judges, then builds".

### Task 15: Dashboard data layer and the shared pure model

**Files:**
- Modify: `dashboard/src/lib/api.ts` (export `put as apiPut, del as apiDel`), `dashboard/src/control-room/lib/types.ts`, `dashboard/src/control-room/lib/api.ts`, `dashboard/src/control-room/lib/hooks.ts`
- Create: `dashboard/src/control-room/portfolio/watchlist/mandateModel.ts`
- Test: `dashboard/src/control-room/portfolio/watchlist/__tests__/mandateModel.test.ts`

**Interfaces:**
- Types: `MandateDoc`, `MandateRow`, `MandatePassStatus`, `MandateBlock`. Their fields mirror Task 12 exactly.
- `crApi.mandate(pid)`, `crApi.startMandatePass(pid)`, `crApi.mandatePass(pid)`, `crApi.setMandateOverride(pid, ticker, action, note?)`, `crApi.judgeMandateName(pid, ticker)`, `crApi.pinCore(pid, ticker)`, `crApi.unpinCore(pid, ticker)`.
- Hooks:
  - `useMandate(pid)`: key `["cr", "mandate", pid]`, `meta.silentError`.
  - `useMandatePass(pid)`: polls every 2 s while running, every 30 s otherwise.
  - `useMandateActions(pid)`: mutations that invalidate `mandate`, `watchlist` and `scan-status`.
- `mandateModel.ts` (pure):
  - `summaryLine(doc): string`.
  - `stateLines(doc): string[]`.
  - `excludedRows(doc): MandateRow[]`: out rows; `named_at_creation` first, then by score descending.
  - `borderlineRows(doc)`.
  - `overrideRows(doc)`: rows with an override, those with `override_predates_dna` first.
  - `searchAnswer(doc, query): string`.
  - `passConfirmText(estimate): string`.

Exact copy (Classic sentence case; the Liquid Metal section uses the same strings):
- Summary: `Judged against this desk's DNA (saved {Mon D}): {in} in, {borderline} borderline, {out} out, {waiting} waiting.` When a pass has completed, add ` Last full pass {Mon D}, ${cost}.`
- Gate off: `The mandate gate is off for this desk. Turn it on in Settings to keep companies outside the DNA off this watchlist.`
- Pass running: `Judging {done} of {total} companies against the DNA…`
- Pass interrupted: `The last full pass stopped before it finished. Run it again to judge the rest.`
- Pass error: `The last full pass failed: {error}`
- Preserved (last scan block status `blocked`): `Board kept at the last scan: {reason without the "mandate gate: " prefix}.`
- Failed names (block `failed > 0`): `{n} couldn't be judged at the last scan and will be tried again.`
- Search:
  - out: `{T} was judged out: {reason}`
  - on board: `{T} is on the watchlist ({verdict}).`
  - below cutoff: `{T} fits the DNA ({verdict}) but ranks {rank}, below the watchlist's cutoff.`
  - waiting: `{T} is waiting to be judged.`
  - unknown: `{T} isn't among this desk's scored companies, so the gate can't help. The universe settings decide that.`
  - An override appends ` Your override counts it as {in|out}.`
- Pass confirm: `Judge {names} companies in {requests} requests, about ${est}. Start?`
- Held flag: `held, judged out`.

- [ ] **Step 1: Write the failing tests.** Cover one assertion per copy line above, the sort orders, and the case-insensitive search.
- [ ] **Step 2:** From `dashboard/`, run `npm test -- src/control-room/portfolio/watchlist/__tests__/mandateModel.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it, then `npm run lint` and `npm run build`. Expected: PASS, with 0 lint errors.
- [ ] **Step 5:** Commit, with the message "Dashboard: mandate data layer and shared copy".

### Task 16: Classic Mandate panel and the Settings switch

**Files:**
- Create: `dashboard/src/control-room/portfolio/watchlist/MandatePanel.tsx`
- Modify: `dashboard/src/control-room/portfolio/watchlist/WatchlistView.tsx` (mount between `.watchlist-facts` and the table), `dashboard/src/control-room/settings/settingsGroups.ts`, the Classic stylesheet next to the existing `.watchlist-*` rules, `dashboard/src/control-room/phone.css` (near lines 177–181)
- Test: `dashboard/src/control-room/portfolio/watchlist/__tests__/MandatePanel.test.tsx`, `dashboard/src/control-room/settings/__tests__/settingsDraft.test.ts`

**Interfaces:**
- `MandatePanel({ pid }: { pid: string })`. It contains, in order:
  1. The summary and state lines.
  2. The search box and its answer.
  3. A "Run a full pass" button. Clicking it shows `passConfirmText` with Start and Cancel; it is disabled while a pass runs.
  4. The "Excluded" table: ticker, name, score, rank, reason, and actions *Count as in*, *Always on board*, *Judge again*.
  5. The "Borderline" table: actions *Count as out*, *Always on board*.
  6. The "Your overrides" list: *Clear my override*, *Remove pin*. A row whose override predates the DNA notes `set under an earlier DNA`.
  - With the mode off and no rows, it shows only the gate-off line.
  - An action's API error is shown inline in words, never as a silent failure.
- The Settings field, in the `"mandate"` group after `strategy_dna`:

```ts
{
  path: "mandate_gate.mode",
  label: "Mandate gate",
  detail:
    "On: only companies judged inside this desk's DNA (in or borderline) can join the watchlist; your pins and overrides still apply. " +
    "Turning it on judges every scored company once (about $2 per 1,000) and lets each scan judge new names automatically, up to $5 a day. " +
    "Off: the watchlist is built by score alone.",
  kind: "switch",
  onValue: "enforce",
  writes: (after) => ({ "mandate_gate.mode": after ? "enforce" : "off" }),
}
```

- [ ] **Step 1: Write the failing tests.**
  - `renderToStaticMarkup` for each state (off, running, interrupted, preserved, failed names, empty lists, full lists): assert the exact copy is present and that no element carries a status-dot or accent-edge class.
  - Settings: `switchValue` reads `"shadow"` as off; `changesToSave` writes `{"mandate_gate.mode": "enforce"}`.
- [ ] **Step 2:** Run `npm test -- src/control-room/portfolio/watchlist/__tests__/MandatePanel.test.tsx src/control-room/settings/__tests__/settingsDraft.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement. The tables get `overflow-x: auto` at ≤ 760px in `phone.css`; the action buttons wrap.
- [ ] **Step 4:** Run the tests, `npm run lint` and `npm run build`. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "Classic: Mandate panel on the Watchlist; Mandate gate switch in Settings".

### Task 17: Liquid Metal Mandate section

**Files:**
- Create: `dashboard/src/control-room/world/sections/MandateSection.tsx`
- Modify: `dashboard/src/control-room/world/sections/WatchlistTab.tsx` (mount below the board), `dashboard/src/control-room/world/world.css` (scoped `.lm`)
- Test: `dashboard/src/control-room/world/__tests__/MandateSection.test.tsx`

**Interfaces:**
- `MandateSection({ pid }: { pid: string })`: the same content, order, actions and copy as Task 16, from `mandateModel.ts` and the same hooks.
  - It is a `<section className="lm-sec">`, using `SortHead` and `SourceError` from `world/sections/common.tsx`.
  - The heading is `Mandate`, with title-case sub-heads `Excluded`, `Borderline`, `Your Overrides`.
  - The Settings switch needs no change here: `SettingsPane` renders `GROUPS`.

- [ ] **Step 1: Write the failing tests.** Same state matrix as Task 16, using `renderToStaticMarkup`.
- [ ] **Step 2:** Run `npm test -- src/control-room/world/__tests__/MandateSection.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests, `npm run lint` and `npm run build`. Expected: PASS.
- [ ] **Step 5:** Commit, with the message "Liquid Metal: Mandate section on the Watchlist tab".

### Task 18: Verify in the browser, full suite, project state

**Files:**
- Modify: `PROJECT_STATE.md` (new section: mandate gate built, off by default for existing desks and enforced for new ones; the post-release steps below)

- [ ] **Step 1: Prepare the preview harness.** Use the gitignored preview harness from memory (`reference_dashboard_preview_harness.md`) with a seeded local fixture desk: a DNA, ~60 scored names, verdicts in all three classes, one override, one pin, one held name judged out, and a scan-health `mandate` block. Never use the real `data/`.
- [ ] **Step 2: Check both views in the browser.** Open Classic at desktop width and at 375px, and Liquid Metal at desktop width (`?world=1`). For each state, read every displayed word and check the console: off, running, interrupted, preserved, failed names, empty, full. Run the local API with no `ANTHROPIC_API_KEY` and exercise every action against it. Judge-one and Run a full pass then show the no-key error in words and nothing is billed; the unit tests cover their success paths. Overrides and pins work fully without a key. Toggle the Settings switch in both views and confirm the saved config and the rescan message.
- [ ] **Step 3: Run the full gate.** Run `.venv/bin/python -m pytest tests/ scripts/tests/` (cross-cutting change, which also satisfies the integration gate). Expected: all pass. Report the counts, and any failures that already existed before this work.
- [ ] **Step 4: Run the hygiene checks.** `git diff --check`; and, from `dashboard/`, `npm run lint`, `npm run build` and `npm test`.
- [ ] **Step 5:** Commit `PROJECT_STATE.md`, with the message "Project state: mandate gate ready for release".

## After the release (operator steps, not code tasks)

Each step needs Greg's go. Releases go out through `mcr-release`; a git push is not a deploy.

1. **Before staging the release,** check `deploy/private-hosted/DEVELOPMENT.md` and the timer notes. The full pass runs inside the API process (a `mandate-pass-*` thread) or from `mcr mandate judge`, so no new systemd unit is expected; confirm that the email observer and job runner need no change.
2. **Enable the gate on the three narrow-theme desks** (`aifrontier`, `agenteconomy`, `paperworkarbitrage`): set `mandate_gate.mode` to `"enforce"`. These config changes were approved 2026-12-18. **The first passes are paid, about $3.20 together, and need Greg's separate yes.** Saving the switch in Settings starts the pass at once. To flip the config and judge as separate steps, edit the server config, then run `mcr mandate judge <desk>` (estimate) and `mcr mandate judge <desk> --yes`. Until each pass completes, the coverage rule keeps that desk's current board.
3. **After the first gated scan on each desk,** Greg reads the Excluded list and overrides what's wrong. If more than about 1 in 10 verdicts among the top 100 names by score is wrong, fix the prompt and bump `PROMPT_VERSION`.
4. **Watch for a week:** cost (`mandate_spend.jsonl`, the scan-health `mandate` block), waiting counts, board swings, and whether ANT, NVDA, MSFT, TSM and AMD are on AI Frontier's board and reach the PM.
