# Future authorized Linux operation

Current status (2026-10-09): v7 migration completed; the VPS is authoritative and
Mac writers remain disarmed. The historical phase approvals below are retained
for recovery context. For current code work and release updates, read DEVELOPMENT.md;
source integration or a Git push does not authorize production deployment.

Every command below is a future server operation requiring the appropriate explicit approval. None was performed during local preparation. The original Mac remains the sole authority until cutover.

## C — owner price/order decision

Refresh OVH checkout terms and included-backup availability/restore mechanics in the selected region. Confirm Ubuntu 24.04, 4 vCPU/8 GB/75 GB sizing and measured headroom, commitment/renewal/tax, Tailscale identity/plan, provider egress restrictions and acceptance of server-only recovery risk. Owner buys; agent does not purchase/provision. No paid backup upgrades. Decide alert recipient and delivery mechanism without adding a paid backup service.

## D — synthetic Linux pilot

1. Verify source-package.tar.gz SHA-256 against its sidecar; extract to a new root-owned /opt/mcr/releases/<artifact-id>. Verify every BUILD-MANIFEST file hash. Point /opt/mcr/current at the approved release only after validation. No production state or secrets.
2. Create dedicated nologin `mcr` user/group. Create /etc/mcr, /var/lib/mcr and /var/lib/mcr/backups with root-owned protected ancestry; data/logs and pre-enrollment books have separately scoped mcr-owned children. Recovery remains root-only. Apply reviewed tmpfiles configuration, including the mcr-owned 0600 /run/mcr/writers.lock before any API or root backup job runs. Verify its owner/mode after every reboot; a root-created lease file can otherwise deny mcr admission. Source/release files remain root-owned and unwritable by mcr. Symlink release data to /var/lib/mcr/data and cron/logs to /var/log/mcr only after confirming no existing content would be overwritten. Keep recovery source package root-owned 0600. Create /var/lib/mcr/recovery/config (root-owned 0700) containing reviewed installed nginx/unit/timer/tmpfiles/logrotate settings and the owner-only tailnet policy receipt. This required nonsecret bundle must exclude credentials, keys, tokens and authentication state. Review its contents before any capture; missing or unclassified settings block recovery acceptance.
3. Install Python 3.12 venv from pinned requirements, pip check; use Node 22.12+ only if rebuilding the frontend, npm ci/build. Pin/record nginx, Tailscale and systemd/OS versions from the actual server. Run systemd-analyze verify and shell syntax checks. Verify `stat` portability, ET time and the actual timers across both DST changes.
4. Install reviewed nginx loopback:8080 config and systemd units. Copy runtime.env.example to /etc/mcr/runtime.env, replace host/origin, retain synthetic profile; no credentials.env. Ensure no inherited .env, provider credentials, production bot, jobs or book state. API stays 127.0.0.1:8001 with one worker, no trusted proxy identity.
5. With owner authorization, configure Tailscale Serve to loopback nginx:8080 with HTTPS; do not use Funnel. Apply/review owner-only ACL including removal of broad additive grants. Keep public firewall ports closed except separately approved SSH policy. Verify listener inventory for IPv4/IPv6; unauthorized tailnet identity, non-tailnet access, forwarded-header spoof and cross-origin browser requests must be denied. Exercise only synthetic health and harmless fixture requests; narrative GET, analyze/execute and bot must remain refused.
6. Validate Nginx long-request timeouts, one worker, daemon/task accounting, systemd shutdown/cgroup behavior, cancellation, drain timeout and abort/restart. Prove unknown producers block a snapshot. Simulate incomplete capture, disk pressure, count-cap exhaustion and corrupted restore without deleting evidence. Test ordinary canonical reboot with synthetic state: only approved enabled services resume after offline checks. Failed provenance/state/disk/process checks and persistent fences must prevent admission. Test disabled services, executing/recovery claims, and finalizers/catch-up. Separately rehearse fenced image restore/clone/migration with manual activation; do not claim universal automatic image detection.
7. Inspect synthetic dashboard in a browser and check console, static routes and API headers. Test cron market-data access with synthetic/nonpaid diagnostics only. A server geolocation/provider rejection blocks migration; never weaken price verification to get through it.
8. Test native capture → verify → fresh-target restore → semantic verifier on synthetic state. Test actual alert delivery and no-missed-backup alarm. Prove OVH included-backup receipt and safe recovery workflow. Record restore duration, raw/compressed size, churn and free-space reserves. No pilot timer should invoke production calls.

Any failed gate stops before real data or credential transfer. No systemctl enable --now shortcut may cross phase boundaries. Keep synthetic services/timers separated from canonical state.

## E — separately approved production-state rehearsal

Only after explicit authorization: inventory exact canonical roots, every hidden/pending/recovery file and all known/unknown writers using STATE-MANIFEST.md. Inventory registered and unregistered desk history without rewriting it. Preserve existing backups byte-for-byte in a protected legacy archive, verify source/destination hashes, and include their size in capacity accounting. Transfer real state/credentials only through an approved private channel; never via chat or the source artifact. Mac remains authoritative; the server's rehearsal copy must not admit production jobs/bot or decisions. Do not perform paid analysis, execution or learning promotion without separate authorization.

Use a detached restore target and rehearsal configuration. Read-only semantic verification must pass, and source snapshot / final artifact provenance must match. Run actual system operational verification only after auditing scripts/verify_system.py for actions/network and receiving required authority. Existing API health on the Mac is not Linux proof. Measure the provisional 20 GiB target, native/book count ceilings and protected floors before enabling the approved NEW-managed rotation policy; no existing history expiration is authorized. Verify capacity for protected legacy, fresh native staging and a disposable restore. If adequate retention/headroom does not fit the selected plan, stop and present measured choices.

## F — separately approved one-writer cutover

1. Tell the operator exactly which Mac services, bot, cron/catch-up, CLI processes, API requests, detached workers/finalizers and approval slots will be fenced/drained. Preserve pending approvals and historical recovery evidence. No active executing/analyzing claim is auto-cleared or replayed.
2. Fence all Mac producers, allow active work to finish, inspect pending/retry/journal state and running processes. Do not force kill an operation or overwrite final state. Stop only the explicitly approved Mac writers. Take a final complete manifest and verified snapshot after quiescence.
3. Transfer only the approved final state, verify byte parity and restore/semantic checks on the server. The original source overlays and canonical registry/trading books remain intact. Keep the Mac disarmed while testing the hosted canonical instance.
4. Owner approves canonical runtime profile, credentials and restricted Telegram chat. Inventory the dedicated UID and all root/operator processes; any unknown data writer blocks activation. Create a root-owned instance-id and authorized activation.json binding the final BUILD-MANIFEST hash, nonsecret runtime.env hash and exact service whitelist. Recovery acknowledgements must bind individually reconciled evidence hashes; never clear/retry claims automatically. Enable only approved units and startup checks, never analyze/execute. Test startup then ordinary reboot against the approved whitelist. Validate actual endpoint, denied identities and alarm receipts before declaring host authoritative.
5. Validate long synchronous workflows, concurrency/slot generation, rejected callbacks, retries, benchmark/cross-source price checks and journal finalizer behavior with isolated fixtures first. Any real MCR action remains explicit human approval.
6. Keep the Mac copy read-only through an agreed hosted verification period. No local deletion is included. Record the authority handoff time, final manifest, installed configuration, source artifact and restoration receipt.

## Backup operation after server approval

The backup unit calls hostctl capture. It creates an exclusive admission fence; new API/bot/CLI/maintenance work is rejected. It waits for counted requests/background threads, maintenance units and cgroup children to drain, then stops previously running API/bot. A kernel exclusive writer lease refuses any admitted CLI/finalizer still running. Native capture checks an unchanged whole-state inventory and free space, verifies before completing, and preserves failed staging. Only previously active services are restarted, and only with per-boot arm still present and fencing released. A timeout aborts without force-killing work; inspect the failure and preserve evidence.

Do not run direct scripts bypassing hostctl in canonical mode. This wrapper contract and dedicated account are mandatory; unmanaged writers must be detected/removed from admission before activation. Kernel leases cannot fence arbitrary programs that ignore them. Root remains a trusted administrator, not an isolation boundary.

After approved capture, use (on the server):

```sh
/opt/mcr/current/.venv/bin/python /opt/mcr/current/deploy/private-hosted/native_backup.py verify /var/lib/mcr/backups/managed/<enrollment>/native/<uuid>
/opt/mcr/current/.venv/bin/python /opt/mcr/current/deploy/private-hosted/native_backup.py restore /var/lib/mcr/backups/managed/<enrollment>/native/<uuid> /var/lib/mcr/restore-<fresh-id>
/opt/mcr/current/.venv/bin/python /opt/mcr/current/deploy/private-hosted/verify_restore.py /var/lib/mcr/restore-<fresh-id>
/opt/mcr/current/.venv/bin/python /opt/mcr/current/scripts/managed_backups.py preview --policy /etc/mcr/retention/policy.json
```

Restore targets must not exist. Never restore directly over canonical books. A preview performs no deletion. Inspect legacy and invalid/incomplete copies separately; preserve them. Alert on age >24 hours, any capture/verification failure, count-cap stop, disk headroom or measured-budget breach. Confirm an external notification actually arrives; journald alone is insufficient for unattended recovery confidence.

## Initial NEW enrollment and routine operation

Only during the approved server phase, with writers fenced and all legacy/imported files inventoried separately, create a NEW namespace. Pre-create protected root-owned ancestors; do not change archive bytes or retrospectively seal old copies. Future operator command (not run locally):

```sh
/opt/mcr/current/.venv/bin/python /opt/mcr/current/scripts/managed_backups.py enroll --root /var/lib/mcr/backups/managed/<new-enrollment> --policy /etc/mcr/retention/policy.json --instance-id <approved-host-id>
```

Keep seal.key root-only 0600 and the policy/namespace root:mcr without group/world write. Verify mcr can traverse/read public policy and receipts but cannot replace namespace ancestors, modify receipts, or read the key. The book broker needs Linux SO_PEERCRED and systemd socket activation; test authorized/rejected peers and path injection. Change MCR_ROTATION_ENABLED to 1 only after synthetic capture/rotation/crash checks, measured capacity and alert delivery; update the authorized runtime hash. The byte budget remains 0 until measured. Keep activation, retention authority and credentials out of recovery/config. Provider images may include them; review them explicitly on recovery. Journals/partial/quarantine space counts toward the aggregate budget; do not silently discard it. Status currently verifies all managed payload hashes; measure duration/I/O on Linux before choosing health frequency.

The daily root native job automatically rotates eligible NEW native/book candidates only after a fresh verified capture. Per-execution book backup creation never expires archives. No ordinary operator pruning step is required. Unknown evidence, lost floors, busy broker lease, count/budget pressure or interrupted purge produce a failure/alert and preserve protected state. A book capture that fails after staging moves its own stage to root-only `<store>/failed/` with a sealed failure record; status reports it as `failed_book_captures` without gating health, and after three such failures the broker stops book capture until an operator reviews them. Unknown entries in native/ or books/ still fail closed. At a hard cap, operators reconcile incomplete evidence and measure space before permitting another capture; do not delete legacy to make room. Changes to the measured policy require root resealing and review rather than editing unsigned JSON.

## Ordinary reboot and explicit provider recovery

A healthy ordinary reboot uses mcr-startup.service to verify approved source/runtime hashes, registry/canonical ledgers/evaluation, disk and dedicated-account processes offline. It recreates ephemeral admission and resumes the approved enabled services. Persistent operator-fenced, disabled units and unresolved claims remain blocked. No analysis, execution, retry, claim cleanup or learning promotion is automatic. Credentials are not re-entered for ordinary reboot.

Before restoring/cloning/migrating or booting a recovered image, stop/fence every writer, disable startup activation and block canonical network access. Set the persistent operator fence before first recovered boot through the provider's offline/rescue mechanism; do not rely only on /run being empty because approved startup recreates it. Disable rotation until recovery authority and enrollment/key/inode continuity are reconciled. Inspect latest completed native receipt and any newer executing/retry/journal evidence. Restore to a new target, verify hashes and semantic state, reconcile unfinished claims without clearing/replaying them, and identify one authoritative state/host. Recover exact source and approved installed nonsecret settings. Owner reviews/re-enters or rotates credentials as appropriate; manually authorizes the verified instance/config/services only after the other host is disarmed, restricted access and alerts pass. Remove the persistent fence only at that authorization.

Without independent continuity evidence, copied identifiers, activation records and fences cannot guarantee automatic detection of every restored/cloned image. This accepted design relies on the operator procedure; it adds no external or simulated witness. Prove the procedure on OVH; advertised included backups do not establish verified recovery.

## Rollback and cleanup

Before server writes, abandon the rehearsal and keep the Mac authority unchanged. After hosted writes, fence/drain the server and recover its latest authoritative state before considering a Mac restart. A stale pre-cutover Mac copy is never an automatic rollback. If latest state is unavailable or cannot be verified, fail closed and ask the operator to resolve it. Hosted restore verification and an agreed observation period precede a separate exact local-cleanup proposal. Off-server backup is optional; existing local/legacy history still cannot be deleted without explicit target-specific approval.

## Updates

For future code updates, capture a recovery snapshot and preserve its artifact; build a new allowlisted release from approved source overlays, verify dependencies/tests, use the same fence/drain gates and validate rollback compatibility. Do not overwrite the current release or state in place. Backend runtime inspection/restarts belong to the later approved server phase, not this local package request.

Use build_package.py --expected-commit <approved-full-SHA> --output <new-path-outside-source>.
The builder derives actual commit/packaged overlays rather than reusing historical
source-snapshot labels. Any reported source_overlays need explicit review; a clean
Git release must contain no uncommitted packaged source. Generated frontend bytes
are separately covered by manifest.files. Update activation, observer, recovery
artifact and effective unit hashes together at an approved deployment; never run
git pull inside the installed release or blindly repoint /opt/mcr/current.


## Historical analysis evidence at startup (local v4 compatibility fix)

Keep historical analysis evidence byte-for-byte. A recognized filename alone does
not authorize admission. After reviewing evidence offline while all writers are
fenced, the operator may put an exact data-relative POSIX path and its lowercase
SHA-256 in the root-owned activation record's
`historical_analysis_acknowledgements` object. Eligible files are regular files
exactly at `portfolios/<desk>/.analyzing.lock.orphaned-YYYYMMDD_HHMMSS` or
`portfolios/<desk>/.analyzing.lock.orphaned-YYYYMMDD-HHMMSS`, with a valid timestamp.
Use an exact desk identifier (letters, digits, underscore or hyphen); no basename,
glob, age, nesting or suffix inference. The example field remains empty.

Startup checks every entry, including unregistered desk evidence, through stable
no-follow directory/file descriptors. Missing, changed, malformed, symlinked or
nonregular evidence refuses admission. Extra stale entries also refuse admission.
The ephemeral admission receipt records the checked path/hash pairs. The record
must still bind the approved host, final source manifest, runtime and services;
this acknowledgement grants no independent startup or execution authority.

All active analysis claims, every execution claim (including historical-looking
names), retry files and unknown analysis names remain blockers. Never clear,
rename, delete, replay or retry them automatically. Execution-recovery evidence
still requires its separate `recovery_acknowledgements` field; these two fields
cannot substitute for each other. After any evidence change, keep writers fenced
and repeat operator review; do not automatically update approved hashes.

This local fix does not authorize deployment, real-state transfer or activation.
The VPS remains v3 until a separately approved v4 Linux rehearsal validates actual
permissions, offline canonical checks, ordinary reboot, persistent fences and
service selection with synthetic state. OVH backup/recovery acceptance and the
one-writer operator cutover remain gates. The Mac remains authoritative.
