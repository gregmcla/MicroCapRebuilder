# Local verification record — 2026-10-06

This records local macOS preparation, not server acceptance. All application tests ran in the managed worktree with disposable state and outbound denial. Production API/bot/cron were not restarted. No paid MCR/provider calls, real-book fixture copies, credential transfers, purchases, uploads, cutover or real/existing-backup pruning were performed.

## Checks actually performed

| Gate | Result |
|---|---|
| Before execution-path changes: integration suite | 211 passed, 1 failed, 405 warnings. Existing round-trip fixture lacked bars/info mocks; outbound denial prevented scoring. Corrected fixture provider stubs; application scorer unchanged. |
| Latest full backend: tests/ scripts/tests/ | 2,184 passed, 2 failed, 5 skipped, 575 warnings, 47.98 seconds after approved startup/rotation implementation and fixture repairs. Only the two owner-accepted unchanged-baseline exceptions remain; full suite is not wholly green. |
| Focused hosting / execution / Telegram / backup suite | 79 passed, 42 warnings, 3.81 seconds after final repairs. Includes the additional operational verifier on a disposable synthetic desk (four checks green); the whole-state semantic restore is separate. |
| Approved operational-policy regression gate | 59 passed, 1.88 seconds: ordinary approved reboot/disabled units/fences, unknown writers before checks/arming, fd copier source/ancestor races, whole-copy consistency, authenticated broker refusal, UUID cap, protected crash floors, full fenced capture→verify→seal→rotate→fresh-target restore. |
| Native snapshot mechanics and semantic restore | Included in full/focused suites: byte hashes, hidden/pending/unregistered history, no recursive backups, no existing-target overwrite, corruption/symlink rejection, count/budget/headroom, state-change detection, lease contention, drain timeout, unknown writer refusal and original-service restart on capture failure. |
| Frontend operator-header tests | 2 passed; mock-only ordinary reads/writes, paid-GET guard marker and Control Room execute conflict shape. |
| Frontend lint | Passed. |
| Frontend production build | Passed on local Node 26.10.0. Vite warns about a >500 kB JS chunk. Linux Node 22.12+ not exercised. Initial test tuple typing failure corrected before passing build. |
| Dependencies | Fresh Python 3.12 venv/pinned install including python-telegram-bot 22.7; pip check passed. Fresh npm ci succeeded. No dependency install in original checkout. |
| Syntax and diff | Deployment Python AST parse, bash -n for four cron wrappers and mcr, git diff --check passed. Native systemd/nginx parsing is a Linux gate. |
| Disposable actual API process | 127.0.0.1:8003 only, synthetic profile, no credentials/outbound; health 200, missing marker 403, marked data request 503, bad Origin 403, quiescence 200 with zero activity. Existing 8001/5173 untouched. |
| Built frontend browser | Served separately on 127.0.0.1:8002 against synthetic API. Fleet shell rendered, data unavailable as expected under synthetic admission, console warn/error list empty. Canonical desk actions remain untested in browser. |
| Source artifact | Final approved-policy artifact v3 uses deterministic allowlisted source + built frontend, BUILD-MANIFEST and SHA-256 sidecars. Build/repeat/hash/exclusion evidence is recorded outside the package in ../qa/artifact-verification-v3.json. Old v1/v2 artifacts are retained. |
| Source protection | Original git status matches preflight; all six supplied source/doc hashes still match, and five scoring/research overlays in the worktree are byte-identical to supplied source. No original runtime writes issued. Ignored books were not copied/hash-scanned; Git cannot prove their byte identity. |

QA logs are outside the package at ../qa relative to the worktree repository: full-backend-approved-policies.log, operational-policies-regressions2.log, fixture-repair-final.log, baseline-unrelated.log, final-hosting-passed.log, operational-restore.log, frontend-tests.log, frontend-lint.log, frontend-build.log, synthetic-runtime.json and protection-receipt-final.json. Earlier harness/fixture failures are retained rather than removed. The initial full run's 27 failures included recursive multiprocessing pytest bootstrap and misaligned legacy test roots; those harness defects were corrected. No failing assertion was weakened to achieve a pass.

## Fixture repairs and baseline-proven residuals

On continued local preparation, four fixture failures were repaired without changing application rules or any assertion:

- early_warning_benchmark: inject a synthetic state/config at the state-reader boundary; exercise the real benchmark propagation logic with ^GSPC.
- factor_efficacy configured horizons: create a valid disposable desk config (starting capital and horizons [1,2]), patch its path and call the real config loader; retain exact (1,2) assertion.
- position_lineage two score-history tests: freeze only ScoreStore's clock to May 6 matching existing fixed-date fixtures; retain the actual 120-day filter, event deduplication and factor assertions.

Affected files: 41 tests passed, 1.22 seconds. The fixture-repair full run was **2,144 passed, 2 failed, 5 skipped**; the final approved-policy run is **2,184 passed, 2 failed, 5 skipped**. No tests newly skipped and no assertions or historical stage whitelists changed. The prior full result was 2,139 passed/6 failed/5 skipped; that run preceded the extra passing synthetic operational-verifier test and these repairs.

The two residual failures are:

1. scripts/tests/test_flag_off_equivalence.py::test_unactivated_stage_flags_are_off_and_stage2_is_global_only
2. scripts/tests/test_resolution_audit.py::test_word_boundary_flag_is_on_only_where_intended

Both assert that tracked reality-override has stage 1 off because the unchanged pinned approval whitelist excludes it; the unchanged tracked config has it on. This unrelated policy/config mismatch is not changed by hosting work.

Proof: materialized git archive of **c43a6bc2c60442da0a72a6ab8a56d793658a3857** outside the worktree; ran the same two unchanged test files with the same offline harness, interpreter/date/environment against baseline source and baseline tracked configs. **Both fail with the same reality-override assertion.** All **723** archived file hashes matched before/after, with cache provider and bytecode writes disabled. Relevant current test files, name_screen source, global registry/config and reality-override config also match baseline. No real books/config overlays were copied. See ../qa/baseline-proof.json, baseline-unrelated.log and full-backend-fixtures-repaired.log.

Five existing skips remain as before; reasons are in the raw log. Neither a synthetic replacement of the production-policy audit nor whitelist edits were used to conceal the residuals. The owner accepted these demonstrated baseline failures as documented exceptions. The local hosting package does not change the historical configuration/approval rules.

## Approved operational policies and local scope

[OPERATIONAL-POLICIES.md](OPERATIONAL-POLICIES.md) records both approvals. Ordinary reboot on the one approved canonical host recreates admission only after offline source/runtime/state/disk/process checks, honoring persistent fences and disabled services. Restore/clone/migration require the operator procedure and manual activation; no universal image detection is claimed and no external/simulated witness exists. No automatic analyze, execute, retry, execution-claim/recovery cleanup or learning promotion was added.

Rotation defaults OFF until future approved root enrollment into a NEW namespace with measured capacity and alerts. Root-sealed new producer records alone qualify; legacy/incomplete/unclassified archives stay protected. The 20 GiB budget remains provisional. Privileged book copying uses no-follow descriptors, private outputs and whole-copy revalidation. Fresh native verification, per-desk/daily floors, exact signed plans, quarantine and crash intent control expiration. Tests expire only NEW synthetic fixture candidates. No existing/real backup was deleted, enrolled or changed; no actual services/configuration were installed or activated.

Original PROJECT_STATE.md was already 23,071 bytes, over its 20 KB guidance. The worktree preserves that user-owned content with a brief hosting pointer (approximately 23.5 KB); unrelated state-document restructuring was not performed.

## Independent review and routing

Read-only independent review requested GPT-6.1 Sol / High; the override was accepted, but resolved model/effort is not exposed. Source review found and lead repaired artifact omissions, claim-cleanup/post-rename hazards, missing installed-config capture, stale crash floors, a privileged copier path race, whole-book coherence, UUID cap accounting and missing unmanaged startup checks. The reviewer confirmed no remaining concrete P1/P2 in the repaired source. Added regressions pass; final documentation/evidence review is recorded in ../qa/independent-policy-review-final.md. Review is independent source/document inspection, not Linux runtime proof.

GPT-6 Luna / Medium read-only inventory/research helpers were requested; no more than two helpers ran concurrently, all read-only. One accountable lead made all edits and ran checks. No global model/agent settings changed. Exact Codex credit usage/cost and actual resolved routing are unavailable to tools. Server/storage spend $0; paid MCR calls 0.

## Linux/server gates still open

Ubuntu dependency/runtime and actual market-data egress; systemd/cgroup/unknown-process inspection, graceful drain and failure recovery; nginx/Tailscale HTTPS/ACL denied identities, IPv4/IPv6 listeners and no Funnel; ET/DST/missed-maintenance behavior; ordinary approved reboot, persistent disarm, explicit operator-fenced image/clone/migration recovery and credential review; actual alert delivery and freshness monitoring; measured real-state compression/churn/retention/headroom and provisional 20 GiB decision; OVH included-backup capture/recovery; fresh-target whole-state restore and semantic reconciliation with measured RPO/RTO; final source/config manifests; single-writer migration, approval-state reconciliation and observation period. Every data/credential transfer, production action and cutover requires the later specific approval.


## Local v4 historical-analysis compatibility fix — 2026-10-07

The owner authorized local implementation, tests, independent review and a new
package while the VPS remains v3 and the original Mac stays authoritative. This
fix adds separate exact-path/SHA-256 historical analysis acknowledgements, stable
no-follow evidence hashing and an admission audit receipt. No evidence is cleared,
renamed or replayed. Active analysis, all execution claims, retry files, unknown
names, stale hashes, symlinks, nonregular files and invalid authority still refuse
startup. The activation example remains unauthorized with empty acknowledgements.
See RUNBOOK.md for the narrow accepted timestamp formats and operator procedure.
Read-only independent safety review found no concrete P1/P2 issue. One P3 wording
issue was corrected to distinguish symlinks from ordinary regular files. The
existing helper/reviewer routes requested Luna / Medium and GPT-6.1 Sol / High;
accepted overrides do not expose the actual resolved model/effort.

Unchanged pre-fix startup/restore gate: **17 passed**. Final affected gate:
**70 passed, no failures or skips, 1.12 seconds**. It exercises path/hash and
file/ancestor/root races, authority separation, ordinary startup with the real
canonical reader, disabled services/fences, unchanged synthetic books, whole-state
restore and the actual operational verifier on disposable state. Network and
original-data access/writes were denied by the OS sandbox, with ScoreStore and
metadata cache isolation provided by the existing offline fixtures. No assertions
were weakened; no existing tests were skipped. Python AST and activation JSON
validation passed; git diff --check passed. The prior full-suite counts and two
accepted baseline exceptions above remain historical; no full suite or original
runtime restart was performed for this narrow startup change.

Evidence is outside the package at
../qa/startup-fix-2026-10-07: baseline-tests.log, acceptance-tests.log,
implementation.diff, protection-check.json, independent-review.md and
artifact-verification-v4.json. Review/build receipts are maintained outside the package; they do not establish
Linux acceptance. A separately approved synthetic Linux deployment/rehearsal must
accept v4 before canonical activation. OVH recovery acceptance, final manifest/runtime approval, real-state
and credential transfer authorization, and one-writer operator cutover remain
gates. No VPS changes, production transfers or Mac cleanup occurred in this fix.

## V5 source refresh — 2026-10-08

V5 includes the exact current-Mac optional session-column changes in
portfolio_state.py, schema.py and fleet_status.py, plus the four unchanged new
schema regression tests in the separate QA bundle. Base provenance is now
53cea68218eb4e5bb997fc9abdad3db492c3c3f9; all six supplied source-overlay
fingerprints remain intact. Payload hashes, not a clean Git commit, establish the
hosted package identity. No scoring, trading, learning, execution or Telegram
behavior changed in this refresh. The original Mac remains authoritative.

Isolated Linux full backend: **2,240 passed, 2 failed, 6 conditionally skipped**,
109.96 seconds. Both failures are the owner-accepted, unchanged-baseline
reality-override flag expectations. Five skips require the production cache;
one requires a live API on port8001, intentionally absent inside PrivateNetwork.
No assertion or skip rule was changed. Configuration-policy fixtures came from
the explicit tracked JSON allowlist at c43a6bc2c60442da0a72a6ab8a56d793658a3857;
no live books, journals, caches or production credentials were test fixtures.

The first full run retained14 failures/7 skips: omitted test-only shell files,
a subprocess bootstrap overriding the requested disposable path, and the two
known baseline failures. The corrected bundle/bootstrap yields only the two
accepted failures. Independent review identified that startup-hook assertions
can be logged without stopping Python: the final external bootstrap uses a fatal
exit78 for inherited paths outside QA. Six actual Linux subprocess probes verify
allowed-path continuation and forbidden-path exit before the program body.
The corrected-bootstrap affected gate passed **75 tests**, zero failures/skips,
4.90 seconds (schema, startup, restore and real multi-process coverage append).

PrivateNetwork, strict filesystem restrictions, hidden canonical/legacy/rehearsal
state, old QA, controls, credentials and systemd/DBus sockets remain enforced.
Precollection ScoreStore/cache roots are isolated and dotenv/network clients
blocked. Installed v4 and production settings were not switched. Evidence and
review are outside the package in ../qa/source-refresh-20261008/. Production
configuration/alert adaptation, credentials, fresh final-state transfer and
explicit one-writer cutover remain separate gates. Backup32GiB is a recommendation,
not an applied setting; no legacy backup is enrolled or pruned.

## V6 canonical configuration/alerts preparation — 2026-10-08

V6 adds configured backup-budget/freshness diagnostics and standalone root-owned
canonical email monitoring, with a periodic current-boot/generation health receipt.
Proposed canonical budget32GiB and freshness26h remain unapplied; original settings
and installed synthetic v4 unchanged. See CANONICAL-PREPARATION.md for exact gates.

Linux full backend:2348passed,2acceptedbaselinefailures,6conditionalskips,
120.23s,2fork deprecation warnings and6passing unittest subtests. Earlier focused
candidate:103passed,zero failures/skips,3.60s plus6passing subtests. The full final
candidate includes the real Linux SIGALRM deadline escape/released-lock proof,
real-process heartbeat/event contention, fresh-ACK maintenance refusal, source/
activation/admission/unit tampering negatives, cache boot/generation/freshness,
configured budget26h completion margin and actual root-owned permissions.
Five skips require production cache; one requires live8001 in the isolated network.
No production cache or services were used to force those conditional tests to run.
No assertion or skip policy weakened. An intermediate full run had2346passes/
3failures:the same baseline2plus a new timer lacking Eastern calendar declaration;
actual minute OnCalendar was corrected and the unchanged timer assertion passed.

Independent review required fresh full ACK health (no capture grace), durable
failure-event publication before diagnosis/network, adequate event timeout behind
all bounded lock holders, real deadline propagation (dedicated BaseException) and
exhaustive loaded unit/drop-in/reload checks. Health status runs every15min and
30s after boot; successful capture refreshes it. Minute email uses the protected
receipt with20min maximum age, not repeated large-backup hashes. Bounded real
capture grace is45min; persistent operator fences/unapproved service units still refuse.
No service repair, trade retry, state replay or approval-claim cleanup added.

All tests execute in new Linux QA under OS network/filesystem isolation with
precollection ScoreStore/four discovery-cache redirection, dotenv/client denial,
canonical/legacy/rehearsal/oldQA/control/credential/systemd-socket invisibility.
Test policy configs remain explicit unchangedc43baseline JSON fixtures; no real
books or production credentials are test inputs. Reversible support-unit files
and expected config are prepared, not installed/enabled. Evidence/review is in
../qa/canonical-prep-20261008/. Source/configuration approval, owner-only private
credential entry, exact historical acknowledgements, a fresh final drain and
explicit one-writer activation remain separate gates. No new purchase or paid
MCR call; no old archive/release/configuration deleted or overwritten.
