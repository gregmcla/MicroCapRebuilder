---
name: mcr-release
description: Use when staging, launching, checking or rolling back a MicroCapRebuilder server release (vNN), when asked to deploy, ship or release code to the server, or when a deploy, waiter, preflight, Linux harness or rollback fails or refuses.
---

# MCR server releases

**`git push` is not a deploy.** The server (OVH VPS, Tailscale-only, host alias
`mcrvps`) runs an immutable numbered release under `/opt/mcr/releases/vNN-<sha12>`.
A release is built from an exact `main` commit, tested on the server in a sealed
Linux harness, and switched in by a deploy script that a waiter launches in a quiet
window. Greg's explicit OK is required before every launch; approval to stage is
not approval to deploy.

**Roles.** A release session stages (generator, build, upload, harness, preflight)
and reports back. The main session reviews that report and launches the waiter.

## Where things live

| What | Where |
|---|---|
| Release materials, one folder per release | `~/.codex/worktrees/mcr-hosting-git-baseline/qa/release-vNN-YYYYMMDD/` |
| Template for the next release | the previous folder's `vNN-gen.py` (it rolls every script forward) |
| Generated scripts | `deploy-vNN.py`, `read-only-preflight-vNN.py`, `linux-harness-vNN.py`, `linux-setup-vNN.sh`, `api-snap-vNN.py`, `vNN-upload.sh`, `vNN-deploy.sh` (the waiter), `vNN-live.sh` (post-deploy checks) |
| Clean build checkout | a detached worktree at the approved commit in the release session's scratchpad (`mcr-vNN-build`) |
| Package builder | `deploy/private-hosted/build_package.py` (procedure: `deploy/private-hosted/DEVELOPMENT.md`) |
| Server inputs | `/var/tmp/mcr-vNN-input/` (deploy), `/var/lib/mcr-vNN-linux/` (harness) |
| Shared venv | `/opt/mcr/venvs/v52-yfinance-1.8.0` |
| Release history, last release, next number | `~/.claude/projects/-Users-gregmclaughlin-MicroCapRebuilder/memory/project_ovh_server_migration_2026_10.md` (newest entries near the bottom of the file); the release session's `vNN-release-staged.md` notes |

## Server access

The SSH config lives only in a scratchpad, and scratchpads are wiped nightly.
The generated `.sh` scripts embed its path:
`/private/tmp/claude-501/-Users-gregmclaughlin-MicroCapRebuilder/da5817b7-246e-4625-b026-fd2a64a99dd5/scratchpad/mcr.ssh_config`.
Every session uses that same path; leave the generator's `SSH` constant as it is.
Recreate the file at that exact path before running any of the scripts:

```sh
cat > <that path> <<'EOF'
Host mcrvps
  HostName 100.87.71.65
  User ubuntu
  IdentityFile ~/.ssh/mcr_ovh_pilot_ed25519
  IdentitiesOnly yes
  UserKnownHostsFile ~/.ssh/mcr_ovh_pilot_known_hosts
  HostKeyAlias vps-643fd173.vps.ovh.us
  StrictHostKeyChecking yes
  BatchMode yes
  ConnectTimeout 15
EOF
ssh-add -l >/dev/null 2>&1 || ssh-add --apple-load-keychain
```

`Permission denied (publickey)` right after `Server accepts key` means the
passphrase-protected key is not in the agent. Run the `ssh-add` line; never edit the server.

## Staging (release session)

1. Confirm the commit is on `origin/main` and note the full SHA, plus what changed
   since the live release's base commit.
2. Copy the previous `vNN-gen.py` into a new `release-vNN-<today>/` folder. Set:
   - the new and old tags;
   - the expected CHANGED, ADDED and REMOVED file sets;
   - the new tests to add to the harness;
   - a deploy grep marker that is **unique to the new bundle**.
3. Make a clean detached worktree at the SHA. If anything under `dashboard/`
   changed, run `npm ci` and then `npm run build` there first: a fresh worktree
   has no `node_modules`. If the dashboard did not change, extract the previous
   release's build with `tar -xzf <previous>.tar.gz dashboard/dist`, because
   `dashboard/dist` is gitignored and a fresh worktree has none. The generator
   asserts it equals the previous bytes.
4. Move `api/.DS_Store` and `scripts/.DS_Store` aside, or they become source
   overlays. Then run `build_package.py --expected-commit <sha> --output
   <folder>/mcr-private-hosted-source-vNN.tar.gz`. The manifest must show no
   overlays.
5. Run `vNN-gen.py`. Its asserts are the review: they check the file sets, an
   unchanged `requirements.txt`, the venv and no stale version strings.
   - **A changed `requirements.txt` is not a roll-forward.** It needs a release
     with its own venv; use the v52 materials as the pattern.
   - Leave two kinds of test out of the synthetic bundle:
     - tests that read live `data/` files, such as `test_fundamentals_debt.py`;
     - tests that find the repo by parent paths. In the harness the code sits in
       `release/scripts`, so these fail on layout alone. Examples:
       `test_execute_characterization.py` (152 failures on v62's first attempt),
       `test_benchmark_value`'s price_layer read, and the `hosted_startup` drift
       check.

     Run any you leave out locally at the release SHA and report that they pass.
6. Run `vNN-upload.sh`. It checks hashes, installs the inputs, runs the Linux
   harness, then runs the read-only preflight. It needs: harness passes, `ok:
   True`, preflight `ready: True`.
   - At upload time, `quiescent_no_unknown_writers` fails while anyone has the
     dashboard open. The waiter re-runs the preflight, so this alone is not a
     blocker.
7. Report back:
   - tag and SHA, materials path;
   - harness counts and preflight result;
   - the waiter launch command and the rollback command.

## Launching (main session, only after Greg's OK)

Run `bash vNN-deploy.sh > vNN-deploy.out 2>&1` in the background from the materials
folder. The waiter polls every 30 s and starts the deploy only when **all** hold:

- no mcr scan, update, ingest, catchup, backup or health unit is running;
- the latest 17:00 ET ingest finished successfully (before 17:00, yesterday's
  counts). The weekday ingest runs until about 18:45, so avoid 17:00–19:00;
- no dashboard requests in the last 30 s (ask Greg to close dashboard tabs);
- **8+ clear minutes before the next quarter-hour tick**. The deploy unit takes
  about 7 min (about 7.7 from decision to end), and a timer firing inside it
  fails the state-parity check.

**The waiter only knows quarter-hour ticks.** On weekdays the update runs at 09:32
and the scan at 09:35, off the quarter. A window opening at 09:30 passes the waiter
but runs across both. Launch so the deploy ends before 09:30 (a window by about
09:22), or after 09:37. If a waiter launched before the open hasn't started by
about 09:23, cancel it (below) and relaunch after 09:37.

**Weekends and holidays:** since v74 the waiter's ingest check uses the most
recent Mon–Fri 17:00 ET that has already passed, so a launch on Saturday, Sunday,
or Monday before that day's ingest accepts Friday's ingest and deploys normally
(v74 went out on a Sunday evening). Keep that check when rolling the generator
forward. On a market holiday no ingest runs, so the waiter waits for one that never
comes and gives up after 3 hours with "no clear window", having started nothing;
a waiter that gave up changed nothing; relaunch it in the next valid window.

Once a window opens, it runs the preflight, snapshots API state, deploys
under `systemd-run --unit=mcr-deploy-vNN-r1`, compares API state before and after,
and runs health.

**Success means every one of these:**
- `Finished with result: success`;
- `current ->` the new release;
- the marker found;
- `API state identical ... True`;
- health `success` / `healthy: True`;
- no failed units;
- the email latch not active;
- `armed=yes operator_fence=none`.

Then run the behaviour checks on the server: `ssh -F <config> mcrvps 'sudo -n bash -s' < vNN-live.sh`.

**Cancelling a waiter:** stopping the local ssh does not stop the remote
`sudo bash -s` loop. Kill it on the server, and only while it is still waiting.
Never stop a deploy unit that is already running:

```sh
ssh -F <config> mcrvps 'sudo pgrep -af "bash -s"; systemctl is-active mcr-deploy-vNN-r1'
ssh -F <config> mcrvps 'sudo pkill -f "^bash -s$"; sleep 2; pgrep -af "bash -s" || echo "waiter gone"; systemctl is-active mcr-deploy-vNN-r1'
```

The second command must show the waiter gone and the deploy unit `inactive`.

## After a deploy

- Run the cleanup for the release that just went live, once every success check and
  `vNN-live.sh` pass. It deletes that deploy's `restore/` copy (about 900 MB; it only
  proves the backup restores, and rollback never reads it) and unmounts its harness
  workspace, which holds RAM. Greg approved this as a standing step on 2026-12-18.
  It refuses any version but the live, successful one. From v72 on:
  `ssh -F <config> mcrvps 'sudo /opt/mcr/current/.venv/bin/python -B /opt/mcr/current/deploy/private-hosted/release_cleanup.py vNN --apply'`
  Report the free space it prints. The deploy needs more than 15 GiB free to start.
- Add an entry to the migration memory: time, tag, main SHA, what changed, harness
  count, health, materials path, which `vNN-gen.py` is the next template, the next
  release number, and the rollback command. Update MEMORY.md's "on vNN, next vNN+1".
- Tell Greg what now looks or behaves differently, and what was not checked live.

## Rollback

```sh
systemd-run --unit=mcr-rollback-vNN -p RuntimeMaxSec=15min --wait --collect \
  /opt/mcr/venvs/v52-yfinance-1.8.0/bin/python -B /var/tmp/mcr-vNN-input/deploy-vNN.py rollback
```

Run it as root on the server, and only with Greg's OK. A code rollback never rolls
portfolio state back.

## Known failures

| Symptom | Cause | Fix |
|---|---|---|
| Deploy fails at the final state-parity check | a timer tick, or an open dashboard tab rewriting `stale_prices.json`, during the deploy | rename for a retry (below); relaunch in a clean window with tabs closed |
| Snapshot step refuses, or health shows `report: null` | native snapshot cap (14) reached; only the 03:00 backup rotates | preflight `backup_count_headroom` catches it. Wait for 03:00, or prune through the store's journaled rotate with Greg's OK (`project_deploy_backup_count_cap` memory) |
| After a failed deploy: server fenced, disarmed, health failing | the rollback's health start also failed | stop all mcr timers, `mcr-api` and `mcr-book-backup.socket`; `reset-failed`; move `/etc/mcr/operator-fenced` into the deploy dir; `systemctl restart mcr-startup`; then `mcr-health`; `systemctl start mcr-email.timer`. Needs Greg's OK |
| Email alert still latched after recovery | the latch id changes with every alert | read `/var/lib/mcr-email/failure.json`, then run `deploy/private-hosted/canonical_email_monitor.py acknowledge --event-id <id>`, only once health is green. It pings hc-ping.com, so it needs Greg's OK; give it `ReadWritePaths` for `/etc/mcr/retention/retention.lock`, as `mcr-health` has |
| `startup refuses` / deploy fails on a desk | an active desk without `transactions.csv` | create its header-only books (birth now does this) |
| Preflight fails `disk_free_gib` | leftover `restore/` copies in `/var/lib/mcr-deploy-v*` from releases that skipped the cleanup | list them with sizes and ask Greg before deleting; never prune backups to make room |
| Harness retry: cannot remove `/var/lib/mcr-vNN-linux` | its work tmpfs is still mounted | `umount /var/lib/mcr-vNN-linux/work` first |
| Retrying any failed deploy | leftover `/opt/mcr/releases/vNN-<sha>` and the `-r1` names | rename the folder to `-unused-rN`; switch `rN` in `deploy-vNN.py`, the preflight and `vNN-deploy.sh` |
| A superseded build (rebuilt before launch) | old server inputs exist; upload refuses with `EXISTS` | rename the old server folders with `.superseded-<sha12>`; never delete them |

## Never

- Launch without Greg's explicit OK for that release, even if staging was approved.
- Launch mid-tick or "just this once" without the waiter.
- `git pull` or edit inside `/opt/mcr/releases`, copy Mac `data/` to the server, or
  change desk configs as part of a code release.
- Delete backups, release folders or failed artifacts. Move them aside instead. The one
  exception is what `release_cleanup.py` removes (above).
