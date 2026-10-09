# Development and releases after private hosting

As of 9 October2026 the private OVH VPS runs the approved v7 release. Mac writers
remain disarmed. The Git development baseline contains hosting support on top of
committed main53cea6821; it excludes the unfinished shadow scoring adapter and its
source/research overlays. This is a source-only integration, not a new VPS release.

## Day-to-day work

Use Codex or Claude on the normal repository/clean branch. Inspect Git status and
protect unrelated work. Test using the repository isolation skill and disposable
data. Commit/push only the reviewed code and tests. No GitHub push deploys the app.
Do not test against production data/credentials or restart the disarmed Mac writers.
Backend health inspection should use an isolated synthetic local runtime or the
existing fixture API tests. Keep the API bound to loopback.

Production books, registry, journals, pending/recovery records and learning evidence
live on the VPS. Copies tracked in Git or preserved on the Mac are not a source for
overwriting current server state. A code deployment must not synchronize data/,
bulk-copy .env, change scoring/trading/learning rules, clear claims, run analyze/
execute/retry, or enable Telegram/automatic jobs without that explicit scope.

## Release procedure — requires deployment approval

1. Identify the exact approved commit and any intentionally approved source overlays.
   Run affected backend/frontend gates, dependency checks and diff checks. Build
   the production frontend, then create a new source artifact outside the checkout:

   ```sh
   .venv/bin/python deploy/private-hosted/build_package.py \
     --expected-commit <approved-full-Git-SHA> --output <new-absolute-artifact-path>
   ```

   The builder obtains actual Git HEAD and compares packaged bytes to committed
   blobs. Dirty/new allowed source is recorded in source_overlays; review/refuse
   unintended overlays. Generated dashboard/dist files are hashed in manifest.files,
   not mistaken for committed source. Historical v7 snapshot labels are not reused.
2. Review the artifact/manifest, tests, configuration changes and rollback compatibility.
   Obtain explicit production deployment approval; commit/push alone is insufficient.
3. Through pinned private SSH, stage a new protected release. Take a verified current
   recovery capture after fencing/draining writers. Preserve the prior release,
   recovery artifact and installed settings. Refuse unknown workers/active recovery
   claims; never force-kill, clear claims or replay work automatically.
4. Rebind exact source/runtime/unit/observer/recovery provenance together. Preserve
   the designated host, approved service whitelist, persistent fences and disabled
   services. Changing only the current symlink fails the provenance checks.
5. Gracefully activate the approved release; check private access, actual effective
   services, health, backup/resource policy and the affected behavior. Avoid paid
   narrative/provider endpoints unless explicitly authorized. Check state parity
   where expected and retain the previous source. Report evidence and limits.

Do not run git pull or edit files inside /opt/mcr/releases. Do not copy the Mac's
old portfolio tree onto the server. Code rollback never means rolling portfolio
state back silently; verify schema/recovery compatibility with the newest state.
Restore/clone/migration require operator fencing, authority verification and manual
activation; local records cannot guarantee automatic detection of every copied image.

## Deployed v7 versus this clean Git baseline

Deployed v7 SHA256:
296ebd9584a48fa6fafbbb6b05789e4e54d33251ddcf9e8461dd7995c29aaef8.
Its manifest SHA256:
dec2b4c9edf9ac452d64e3d90170364d99c5d8b5b2f92ac2f3b00b6190cb735d.
Its exact artifact remains preserved with recovery evidence. No housekeeping
commit automatically replaces that release or changes server state.

The deployed package included six earlier local source/document overlays. The
unfinished adapter has no normal scan/allocation call site. The scorer change is
a baseline label/docstring; the security-type extension accepts an optional supplied
blocklist with the original default retained. This explains why removing the
unfinished work from Git development does not require rushing a production update;
it does not establish that every future use is safe or authorize shipping it.

The unfinished source is kept in a private external recovery folder and the old
migration worktree, outside this commit. No portfolio, registry, journal, config,
evaluation evidence or legacy backup is discarded by housekeeping.

Telegram and automatic scan/update/ingest/catch-up remain disabled on the VPS.
API, backup/health/email support and guarded ordinary-reboot startup are enabled.
Approved backup ceiling32GiB/freshness26hours; legacy archives protected. Existing
two desk-configuration pytest exceptions remain documented; don't weaken assertions
or change desk configs to obtain a green result.

## Dated verification

Clean-source full isolated gate:2351passed,2unchanged desk-configuration failures,
9conditional skips,6subtests. The initial full gate passed the four new provenance
tests; final focused builder/native gate26passed after missing-source and symlink
refusal repairs (seven provenance regressions total). Frontend operator-header
tests:2passed; lint/build passed, with
the existing large-chunk warning. See the local housekeeping report for final
counts and independent acceptance. Previous Linux v7 runtime evidence applies to
the deployed artifact, not a newly built clean-source package.
