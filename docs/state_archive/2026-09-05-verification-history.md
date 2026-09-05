# Historical verification records

Moved from PROJECT_STATE.md on 2026-09-05. These are historical results,
not checks rerun during the instruction cleanup.

Final remediation gate on 2026-07-29: **1,859 backend tests passed**; dashboard
lint/build/dependency-tree checks passed; `verify_system.py` reported all 32 desk
checks green; all 8 configs validated; and the production-data fingerprint was
byte-identical before and after the full suite (6,931 non-backup files).

Direction B Phase 3 worktree gate on 2026-07-30: **1,891 backend tests passed,
5 skipped**; 39 Control Room frontend tests passed; dashboard lint, TypeScript,
and production build passed. The isolated worktree copy intentionally omitted
fresh backup material, so its verifier reported backup-freshness only; the
untouched main data tree passed all 32 operational checks.

Control Room final local-cutover gate on 2026-07-31: **1,891 backend tests
passed, 5 skipped**; **81 Control Room frontend tests passed**; dashboard lint,
TypeScript, production build, dependency-tree, and `git diff --check` passed.
The canonical main data tree passed all 32 operational checks and its portfolio
tree was byte-for-byte unchanged by the full gate.

Telemetry-durability gate on 2026-08-26: **2,013 backend tests passed** (202
integration). Three defects fixed after `quiet-strength` went blank in the
dashboard: (1) its `stale_prices.json` carried a stray trailing `}` from two
unlocked concurrent writers, and `_load_stale_tracker`'s bare `json.load` — read
at the top of `load_portfolio_state` — turned that into a hard 500 on every route
for the desk; loading is now fail-soft with top-level dict validation, saving is
atomic, and the portfolio lock spans the full read-modify-write (the unlocked
cycle had also been losing resets, giving the desk phantom stale counters that its
own journal flagged for four cycles while steering allocation). (2) `/performance`
had 500'd on **every** desk since 2026-03-25 — attribution parsed transaction
dates with no format against books holding both bare dates and ISO timestamps —
and loaded state portfolio-blind, so it served the default desk's numbers under
every desk's URL; both fixed, `portfolio_id` threaded through all call sites.
(3) `refresh_prices` unpacked 3 of a 4-tuple (latent; no live callers).
30 isolated regressions, verified failing against the pre-fix code.

After-hours retry lifecycle gate on 2026-08-04: **1,942 backend tests passed**;
**194 integration tests passed** when run first; **92 dashboard tests passed**;
dashboard lint, TypeScript/production build, dependency-tree, and `git diff --check`
passed. The exact Consensus Lag missing-sells/dependent-BKNG sequence, bounded
observed-price provenance, zero-fill decision retention, terminal retry, and partial
fill idempotency have isolated regressions.

Tests must leave production `data/` unchanged. Use `MCR_DATA_DIR` isolation and the
existing production-cache guards. Do not run the full and integration suites in
parallel from the same working tree; the full command already includes integration.
