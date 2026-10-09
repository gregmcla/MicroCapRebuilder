# Scan/output path repair — prepared locally, not deployed

## Confirmed incident

Read-only inspection on 9 October 2026 resolved /opt/mcr/current to
/opt/mcr/releases/v7-296ebd9584a4. Its BUILD-MANIFEST hash matches the preserved
approved v7 manifest dec2b4c9edf9ac452d64e3d90170364d99c5d8b5b2f92ac2f3b00b6190cb735d.
The installed watchlist_manager.py and generate_report.py also match v7 bytes.
The API journal records MAX2 Scan failures at 15:30:18 and 15:45:02 UTC:
Errno 30, Read-only file system, release-root /backup. The error handler retained
a warning message, not a full stack trace. Installed source and isolated old-v7
regressions identify the failure: _save_watchlist mkdirs the unmapped backup root
under portfolio_lock before copying or atomically replacing the watchlist.
This does not prove that earlier stages of the failed scans changed no caches.

Actual data/ resolves to /var/lib/mcr/data; cron/logs resolves to /var/log/mcr.
The effective API unit is User=mcr, Group=mcr, ProtectSystem=strict,
ReadWritePaths=/var/lib/mcr /var/log/mcr /run/mcr. The mcr account can write the
data/log parents. data/backups and data/reports do not yet exist; neither was
created by this inspection. Read-only access did not invoke Scan/Analyze/Execute.

## Runtime changes

- watchlist_manager.BACKUP_DIR: data/backups/watchlist, with one first-pre-save
  snapshot per day and desk. The legacy no-desk caller uses _global instead of
  joining a Path with None. The lock, write barrier, copy-before-write ordering,
  same-day preservation, atomic replacement and backup-failure refusal remain.
- generate_report.REPORTS_DIR: data/reports, with parent creation. Only the CLI
  saver writes daily_report.txt; the API /report endpoint remains return-only.

No writable source directory, new symlink, ReadWritePaths expansion, new service,
scoring/gate/formula change, config edit, automatic action or claim clearing.
The roots match data_files' existing data-root contract: in production the approved
root data/ symlink supplies the writable state location. These import-time output
constants are not a new per-call MCR_DATA_DIR contract; tests must still redirect
legacy constants or use the synthetic release/data layout.

## Recovery and retention

data/backups/watchlist is excluded from routine native captures with all
data/backups, preventing recursive backup capture. This is acceptable because
the current watchlist itself remains required state and is included in native
capture/restore. The daily first-pre-save copies are supplementary local safety
copies, not the whole-state disaster-recovery source. data/reports is included
with the whole data tree. Synthetic native capture/restore checks both facts.

No existing archive is moved, replaced or pruned. This fix preserves the existing
once/day policy; it does not enroll these daily copies in root-managed rotation.
They must not be claimed to have bounded retention or coverage by the managed
32 GiB aggregate solely because they are called backups. The disk-free reserve
alert still applies. A separate reviewed retention/accounting decision would be
needed to put these supplementary copies under a managed ceiling.

## Write-path sweep

Read-only source inspection covered API Scan -> update_watchlist, Analyze ->
analysis_service/unified_analysis and Execute -> execute_approved_actions, plus
their state/lock/trace/progress/journal/evaluation/cache/book-backup collaborators.
Those durable writes are under mapped data/, /run/mcr controls, or the existing
root book-backup broker. Canonical execute ordering/price checks were not changed.
API logging uses stderr/the journal. System endpoints read mapped cron/logs.

No additional release-root output writer was found in these action chains.
The CLI report saver is the second repaired sink. Dormant standalone
generate_graph.py writes charts/ and overlay_stats.py uses a caller-supplied
image path; neither has a Scan/Analyze/Execute caller and they are not changed.
Admin migration/repair scripts and arbitrary user-selected output paths are not
promised to run under API service containment. No paid providers or real action
flows were exercised; source coverage is not an end-to-end production claim.

## Test contract and evidence

New tests load the actual modules from a synthetic immutable release, preserving
the data/ -> writable state symlink. No BACKUP_DIR override hides the default.
Mode-restricted code plus an explicit EROFS mkdir guard models Linux containment,
including when tests run as root; this is not an actual systemd mount test.
Unchanged v7 reproduced seven failures/one pass with the final regression set.
Tests cover
successful existing-watchlist saves, first-daily-copy preservation, separate desks,
the no-desk path, frozen-window refusal, copy failure before atomic replacement,
CLI reports and native current-watchlist/report restore without backup recursion.

OS sandboxing denies writes to original/migration/development checkout data roots
and remote network connections. The offline verification plugin disables provider
credentials/dispatch and uses disposable state, patched ScoreStore and reset
discovery caches. Four older test files now isolate positive-control probes,
risk-log roots and mutation-test backup output; all existing behavior assertions
remain. Live-tree sweeps were replaced with preservation assertions, rather than
deleting pre-existing test-looking directories. Their sandbox failures were
reproduced against unchanged main; a mutation-test backup fixture newly affected
by the safer output path was also fixed. No desk settings were changed.

Final isolated gate: 2,362 passed, the same two accepted desk-configuration failures,
9 conditional skips and 6 subtests passed. Both configuration failures were
reproduced on unchanged main; no desk settings or assertions were weakened.
Focused output/native/fixture checks: 77 passed. Dependency and diff checks passed.
Protected data inventories were unchanged in all three checkouts. Independent
safety review found no blocking defect. Requested helper routing was GPT-6 Luna /
Medium for the read-only sweep and GPT-6.1 Sol / High for review; tools did not
expose resolved model routing. No global settings were changed.

Detailed logs/checks live outside the source checkout at
`/Users/gregmclaughlin/.codex/worktrees/mcr-hosting-git-baseline/qa/scan-path-repair-20261009`.
No Linux containment or production action was run for this repair.

## Proposed release and separate approval gates

Recommend v7's running runtime plus these two path fixes for the incident release,
preserving its three archived scoring runtime files byte for byte. Their removal
can be a separately reviewed main-alignment change; calling the adapter observe-only
does not justify bundling its removal into this incident fix without approval.
The maintenance patch is prepared atop main; both affected files were byte-identical
on main and v7 before the fix. The same two-file patch therefore applies to v7.
Use main's corrected builder/provenance rules for the new release, retaining the
three runtime overlays explicitly and reviewing packaging/docs-only differences.
Never build directly from the dirty migration worktree or import its old data.

The following is the proposed sequence under DEVELOPMENT.md; none of the server
steps is authorized or executed here. The exact new source commit, artifact hash
and generation bindings must be reviewed before any upload or activation. There
is no single existing deploy command; do not invent one or rerun the old migration
installer, which copied state during cutover.

1. In an isolated release checkout, establish the approved source commit with
   the two fixes and explicit retained scoring files from codex/shadow-scoring-v7
   commit 10e5c0bf73c3f625269a53d20227cb0486d96e5a. Verify their hashes against v7.
   No restore/ref switch is performed in the protected original checkout. Run
   affected tests/dependency and diff checks. Build the frontend and artifact:

   ```sh
   .venv/bin/python deploy/private-hosted/verify.py scripts/tests/test_hosted_output_paths.py scripts/tests/test_native_hosting.py -q
   .venv/bin/python -m pip check
   git diff --check
   npm --prefix dashboard run build
   .venv/bin/python deploy/private-hosted/build_package.py --expected-commit <approved-full-SHA> --output <new-absolute-artifact-path>
   ```

   Inspect BUILD-MANIFEST: actual source provenance, exact allowed overlays,
   generated frontend hashes and exclusions. Compare every payload byte to v7;
   runtime changes must be confined to watchlist_manager.py/generate_report.py.
   Corrected builder, documentation, verifier whitespace and metadata differences
   are reviewed explicitly. Do not silently reuse v7's base/provenance labels.
2. Obtain separate approval for that source selection, exact artifact, bounded
   service interruption and generation-binding updates. A new isolated Linux
   test under actual read-only source/mapped data is a required pre-activation
   gate; use only synthetic state and denied providers, never production jobs.
   No Linux test files were uploaded in this task.
3. Refresh pinned SSH host identity, installed generation, effective units/masks,
   state/recovery claims, free space and writer inventory. Stage only the reviewed
   source artifact/dependencies into a new root-protected immutable release.
   Do not transfer data/ or credentials, install new paid services, or modify the
   existing release. Preserve its source and recovery/configuration bindings.
4. Pause producer timers for the reviewed maintenance window, preserving their
   previous enabled state. Fence admission, wait for tracked jobs/finalizers and
   all writers to quiesce, then stop the API gracefully and hold exclusive writer
   admission. Refuse unknown workers, active recovery claims, timeout or drift;
   do not force-kill work or clear/replay claims. Save the exact nonsecret installed
   generation records and state hash inventory for rollback/parity.
5. Produce a fresh verified native capture including current whole state, exact
   old source, runtime and recovery/config. Use the reviewed no-rotation capture
   path so this deploy does not expire any existing archives. Verify hashes and
   detached restore/semantics; stop if headroom/budget/restore fails. A routine
   hostctl capture that automatically rotates is not a substitute for this gate.
6. While fenced, bind new immutable source/current target, preserved nonsecret
   runtime, /etc/mcr/activation.json manifest/runtime bindings, the versioned
   recovery source artifact and config bundle, /etc/mcr-email/expected.json
   manifest/archive/runtime/unit expectations, and the backup service's source
   artifact reference together. Preserve current instance ID, service whitelist,
   acknowledgements/claims, credentials, state, policies, masks and permissions.
   If the runtime and unit bytes are unchanged, their hashes remain unchanged;
   update only bindings actually changed and verify every effective unit hash.
7. Perform the offline startup/state checks under the new generation and manually
   authorize only the previously approved API/backup/health/book-socket services.
   Clear only the deployment's temporary admission fence after this approval;
   never clear an unrelated persistent operator fence or recovery claim. Resume
   previously enabled support timers. Keep Telegram and automatic jobs masked.
8. Verify actual private health/access, effective containment/permissions, observer
   and backup freshness, generation coherence and state parity. Verify these sinks
   on isolated synthetic Linux state under the same read-only layout; do not
   write test backups/reports into a real desk. A real manual Scan may be separately
   owner-started after deployment; Analyze/Execute/provider calls require their
   own scope. API restart is not proof of a successful real Scan.
9. On failure, stay fenced and stop writers; preserve evidence. Restore the prior
   source/generation bindings only after current-state compatibility checks and
   human approval. Do not automatically restore old portfolio state or restart
   Mac writers. Report performed checks, limits and any remaining gates.
