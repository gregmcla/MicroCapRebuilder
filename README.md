# MicroCapRebuilder (MCR)

MCR is a simulated multi-portfolio stock-trading system. Each portfolio, called a **desk**,
has its own written strategy (its **DNA**) and its own AI **portfolio manager (PM)**. The PM
proposes trades, deterministic checks validate them, and nothing executes until the operator
approves it. Every desk keeps one canonical ledger.

> **Simulation only.** MCR has no broker connection and places no real orders. Fills are
> recorded into each desk's ledger at observed market prices.

## How a trading decision is made

```
scan ──► score ──► PM proposes ──► validate ──► Trade Review ──► execute ──► ledger
 universe   factors    (Claude or     risk, stops,   operator        locked,       one per desk,
 & watchlist           OpenAI model)  constraints    approves        price-checked  reconciled
```

1. **Scan.** Build each desk's watchlist from the market universe.
2. **Score.** Rank the candidates on measured factors.
3. **PM proposes.** The desk's chosen model (set per desk in Settings) reads the book, the
   candidates and its DNA, then writes a thesis and a plan of buys and sells.
4. **Validate.** The risk layer (stops, preservation) and the constraint engine (position
   limits, cash, loss-at-stop) check every proposal. Anything that fails is dropped with a
   reason.
5. **Trade Review.** The operator approves, rejects or passes on each trade in the dashboard,
   or discards the whole run. A rejection is fed back to the PM next time; a pass is not.
   A discarded run executes nothing and is archived, not deleted.
6. **Execute.** Approved trades are re-priced and re-checked under the desk's lock, then
   written to the ledger. Off-session fills use a timestamped, observed market price, never
   a guess.

## Books and prices

- The transaction ledger is the record. Net P&L replays it in file order
  (`scripts/ledger_pnl.py`).
- Market data from Yahoo goes through one shared price layer (`scripts/price_layer.py`).
- Each trading day gets one saved row per desk. After the 17:00 ingest, recent rows are
  restated at the official closes: the book as it stood at the close, every holding at
  that day's stored close (`scripts/session_rows.py`). `scripts/restate_snapshots.py`
  does the same for older history; it is a dry run unless given `--apply`.

## The live system

A private server is **authoritative**. It holds the real books and runs the schedule
(US Eastern time):

| Job | When | What it does |
|---|---|---|
| Scan | Weekdays 6:30 and 9:35 | Refresh watchlists |
| Update | Weekdays 9:32, 12:00 and 16:15 | Refresh prices and daily snapshots |
| Ingest | Weekdays 17:00 | End-of-day data, then restate recent daily rows at the official close |
| Catch-up and health | Every 15 minutes | Re-run missed jobs; check backups, resources and state |
| Backup | Daily 3:00 | Full backup of the books |

Analyze and execute are never scheduled. They run only when the operator starts them.

This checkout is for development:

- `data/` here is a **stale copy**. Never run anything that changes state against it.
- **`git push` doesn't deploy.** A release is a packaged, fingerprinted build. It runs on
  the server only after a test harness and a preflight pass, with the operator's approval,
  and when at least 8 clear minutes remain before the next quarter-hour tick. Every
  deploy takes a backup first, and earlier releases stay on the server for rollback. The
  current release and its record are in `PROJECT_STATE.md`; see also
  `deploy/private-hosted/RUNBOOK.md`.

## Repository map

| Path | What's there |
|---|---|
| `scripts/` | The engine: scanning, scoring, the PM call, risk and stops, validation, execution, ledgers, learning. Its CLI is `scripts/mcr.py`. |
| `api/` | FastAPI backend for the dashboard: desk state, analyze, execute and the settings routes |
| `dashboard/` | The Control Room (React + Vite): Home, desk pages, Trade Review, Settings and the phone layout. Two views with the same actions: Classic (the default) and the Liquid Metal view (the New View button; desktop widths only). |
| `deploy/private-hosted/` | Server packaging, startup checks, backups, health and the runbook |
| `cron/` | `scan.sh`, `update.sh` and `ingest.sh`, which the server's timers run through `hostctl.py`. Catch-up is `scripts/maintenance_catchup.py`. |
| `tests/`, `scripts/tests/` | Integration and unit tests |
| `docs/` | Development notes, the 2026-11 review and plans |
| `data/` | Desk books and caches. On this machine it's a stale development copy. |

## Common commands

Run them with `.venv/bin/python scripts/mcr.py <command>`. On the server they run as the
service user through `deploy/private-hosted/hostctl.py run cli`.

| Command | What it does |
|---|---|
| `status` | Books, data freshness, pending proposals and backup age |
| `verify` | Reconcile every desk's ledger against its positions |
| `analyze` / `approve` | Run the PM, then review and execute its proposals (the human gate) |
| `doctor` | Fleet scan health. Exits non-zero if any desk is degraded or stalled. |
| `create` / `fork` | Hire a new desk from a mandate, or fork one from a parent desk. When a desk is created, its screener's sector and industry names are matched to Yahoo's own (`scripts/yahoo_taxonomy.py`). |
| `config ignored` / `config prune` | List or remove settings that nothing reads (dry run unless `--apply`) |
| `ledger normalize` | Add a ledger's missing columns (dry run unless `--apply`) |
| `correct` | Book an approved sale that never executed, or move a booked sale, at its real time and price |

## Running the dashboard locally

```bash
./run_dashboard.sh
```

The API runs at `http://localhost:8001` and the dashboard at `http://localhost:5173`.
Both bind to `127.0.0.1` only, because the API has no authentication. You need Python 3.12
and Node 22.12 or later. Python dependencies are pinned in `requirements.txt`.

## Tests and CI

GitHub Actions runs on every push to `main` and on every pull request:

- **Backend:** the full pytest suite, offline, with no network and no API keys, plus a
  whole-repo `ruff` check for undefined names, unused imports and syntax errors.
- **Dashboard:** lint, typecheck, tests and the production build.

Run the backend tests locally the way CI does, with network access blocked:

```bash
.venv/bin/python deploy/private-hosted/verify.py tests/ scripts/tests/ -q
```

Tests must never touch the real `data/` tree. A root `conftest.py` guard fails the run if
anything under `data/` changed.

## Where to read next

| Document | For |
|---|---|
| `PROJECT_STATE.md` | The current live release, recent changes and open work |
| `AGENTS.md` | Repository rules and the safety policy, for people and AI agents |
| `CLAUDE.md` | The Claude entry point; it defers to `AGENTS.md` |
| `docs/development-notes.md` | Subsystem details: architecture, data model, execution, caching, scans |
| `docs/review/` | The 2026-11 codebase review: findings, decisions, the market-regime proposal and the redesign proposal |
| `deploy/private-hosted/RUNBOOK.md` | How the server is deployed, backed up, checked and recovered |

The dated audit and plan documents in the repository root (`*_2026_07_22.md`) are
historical records, not current guidance.
