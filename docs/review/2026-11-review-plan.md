# MCR whole-codebase review — plan (November 2026)

**Purpose.** Find out whether MCR's code is in good shape and whether some big
choices should change: having no automatic test runs (CI), keeping the books in
CSV files instead of a database, committing straight to `main`, and how the code
is organised. The review goes in four stages. Each stage ends with something
written down, and nothing in the system changes until Greg has decided.

## Stage 1 — Measure (this stage)

- **What happens:** read-only measurement. No code, data, server or settings
  change.
- **Produces:** [`2026-11-stage1-findings.md`](2026-11-stage1-findings.md):
  numbered facts with file paths, counts and a confidence level. Each finding
  says in one sentence why it might matter, plus a one-line possible direction.
  It also lists the money paths that deserve a focused bug hunt.
- **Greg decides:** nothing yet. Read it and flag anything that looks wrong or
  surprising.

## Stage 2 — Decide

- **What happens:** the findings become a decision document in plain language.
  Each item gets a short explanation, the cost of leaving it alone, the cost of
  changing it, and a recommendation. A focused `/code-review` bug hunt runs on
  the money paths (execution, ledger/books writes, pricing, the PM call), and
  its confirmed bugs join the list.
- **Produces:** `docs/review/2026-11-stage2-decisions.md`, a table of items, each
  marked **keep**, **change** or **later**.
- **Greg decides:** keep, change or later for every item. This is the main
  decision point. Nothing is "change" unless Greg marks it.

## Stage 3 — Second opinion

- **What happens:** someone who didn't write Stage 1 or 2 checks them. That is
  Codex, or a fresh Claude session given only the documents and the code.
  Optionally, a human senior engineer reviews the decision table for an hour or
  two.
- **Produces:** a short written response: what they agree with, disagree with,
  and think was missed.
- **Greg decides:** whether any disagreement changes a Stage 2 decision.

## Stage 4 — Fix, in small phases

- **What happens:** only the items marked "change", done in small phases. Each
  phase is meant to **change no behaviour**: the same inputs give the same
  trades, prices and books before and after. Each phase is its own commit (or
  short series), verified on its own, and deployed only when Greg says so.
- **Order:**
  1. **CI first.** Set up an automatic test run on every push, so every later
     phase is checked the same way.
  2. **Dead code.** Remove modules, functions and dashboard files that nothing
     uses.
  3. **Settings that do nothing.** Remove each one, or mark it clearly as
     unused, so the config only lists settings that have an effect.
  4. **Split large files.** Break up the biggest files and functions without
     changing what they do.
  5. **Storage, last and only if Stage 2 chose it.** Any move from CSV to a
     database comes after everything above is stable, and maybe never.
- **Produces:** one commit series per phase. Each has a short note saying what
  changed, which checks ran, and that the books and trades are unchanged.
- **Greg decides:** go-ahead for each phase, and each deploy to the server.

## Ground rules for every stage

- The server is the real system. The Mac copy's `data/` is old and is never used
  for anything that writes.
- Nobody touches Greg's own uncommitted files. Nobody runs `git stash`, `reset`,
  `clean` or checks out another branch in the main checkout.
- Trading rules, desk settings and learning are out of scope unless Greg puts
  them in scope by name.
