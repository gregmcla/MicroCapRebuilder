# Private MCR hosting

Current status (2026-10-09): the approved v7 package is authoritative on the private
VPS; Mac writers are disarmed. This repository now integrates hosting support into
a clean development baseline. Read [DEVELOPMENT.md](DEVELOPMENT.md) before changing,
packaging or deploying code. No Git push automatically deploys. The preparation
sections below are historical; they do not reverse the completed authority handoff.

Prepared 2026-10-06 in an isolated managed worktree. This is a reviewable deployment package, not an installed or deployed service. The original Mac remains authoritative. No portfolio copy, credentials, server purchase, upload, service restart, MCR action, or cutover is included in this phase.

## Approved architecture and authority

One personal file-based instance, Ubuntu 24.04 / Python 3.12, one API worker on 127.0.0.1:8001, a built static dashboard behind loopback nginx:8080, and Tailscale Serve HTTPS restricted to the owner's identity. No public listeners, public DNS, Funnel, broker integration, database migration, scoring changes, learning promotion, or automatic analyze/execute. The existing analyze → human approval → execute simulation workflow remains authoritative.

Tailscale ACL grants are additive: remove any broad existing grant that would also reach this host. The example policy is a template for review, not a complete replacement policy. Test an authorized device, a denied identity/device, and a device outside the tailnet before allowing any real state. nginx strips forwarded identity headers; the application never trusts them. The operator-request header prevents browser CSRF, including the paid narrative GET; it is not authentication. localhost processes and the dedicated server administrator remain trusted.

The runtime defaults to `synthetic`: only health and protected quiescence are accessible. `rehearsal` permits explicitly approved API/CLI fixture operations but prohibits scheduled maintenance. `canonical` additionally permits approved maintenance. Both writer profiles require ephemeral `/run/mcr/armed` admission. On the one approved canonical host, root startup checks recreate admission after a healthy ordinary reboot and resume only previously approved, still-enabled services. Persistent fences, disabled units and unresolved execution/recovery state remain blocked. Rehearsal activation stays manual. Restore, clone and migration require operator fencing, verification and manual activation; local records cannot guarantee detection of every restored/cloned image. No continuity witness is built. Read availability while unarmed is limited to health/quiescence. See [OPERATIONAL-POLICIES.md](OPERATIONAL-POLICIES.md).

## Files and local verification

- `runtime.env.example`, `credentials.env.example`: separate nonsecret and secret systemd files; no secret values supplied. Do not put credentials in runtime.env.
- `systemd/`, `tmpfiles.conf`, `nginx.conf`, `logrotate.conf`: native configuration sources. The server keeps its own installed copies; a deploy does not install them.
- `schedule.json`: the timer schedule the server runs (scan, update, ingest, catch-up, health, backup). Descriptive only; no code reads it. Analyze and execute are never scheduled.
- `hostctl.py` / `scripts/hosted_startup.py`: writer leases, approved boot checks, graceful drain and fenced capture. Activation template defaults to unauthorized.
- `native_backup.py`: whole-state snapshot, integrity verification and fresh-target restore.
- `scripts/managed_backups.py` / `scripts/book_backup_broker.py`: root-only enrollment, sealed NEW backup production, read-only preview, and bounded exact-candidate rotation after a fresh native capture; rotation defaults OFF.
- `build_package.py`: deterministic allowlisted source + production frontend artifact; data, credentials, dependencies, tests and logs excluded.
- `verify.py` / `offline_pytest.py`: isolated tests with collection-time disposable data, ScoreStore redirection, shared-cache reset, secrets disabled and outbound denial.
- `verify_restore.py`: read-only isolated semantic checks using portfolio_state and evaluation ledger verification.
- [STATE-MANIFEST.md](STATE-MANIFEST.md), [RUNBOOK.md](RUNBOOK.md), [VERIFICATION.md](VERIFICATION.md): coverage, future authorized operation and actual evidence.

Historical v7 input metadata is preserved in source-snapshot.v7-migration.json.
Its six original overlays are not part of the clean development baseline. Future
builds obtain HEAD and actual packaged source overlays directly from Git; use
--expected-commit to refuse branch drift. BUILD-MANIFEST.json hashes every packaged
file, including generated frontend files. Preserve each deployed artifact with its
native snapshots. The clean baseline is not byte-identical to deployed v7 and must
not replace it automatically.

Local commands, from this worktree (never use the original books):

```sh
.venv/bin/python deploy/private-hosted/verify.py tests/ scripts/tests/ -q
cd dashboard
npm test -- src/lib/api.hosted.test.ts
npm run lint
npm run build
```

## Backup decision and capacity

Use OVH's included backup and bounded MCR backups on the same server. No Restic, B2, separate storage or paid backup upgrade. An independent off-server copy is optional and is not a migration/cleanup requirement. A same-host restore proves recovery mechanics, not survival of host/disk loss. If OVH recovery and the server copies are unavailable, fail closed; a stale Mac copy cannot become authoritative automatically.

The 20 GiB aggregate backup budget is provisional and includes native snapshots, book snapshots, incomplete captures and imported legacy archives under /var/lib/mcr/backups. MCR_BACKUP_BUDGET_BYTES remains 0 until real compression, churn, retained floors, recovery space and free disk are measured. Native captures reserve at least max(10 GiB, three times input) free before staging. Disk warnings begin below 10 GiB. The proposed 75 GB VPS can still be unsuitable if measured headroom fails.

All existing archives remain protected. At a separately approved server activation, enroll a NEW namespace with root-owned ancestry and a sealing key outside the mcr account's write authority. Only newly created sealed producer snapshots qualify for automatic rotation; no legacy adoption. A fresh verified native capture precedes expiration under exclusive writer admission and a retention lock. Keep seven distinct Eastern daily native points and the union of ten recent book points plus the newest containing each desk, including unregistered history. Floors outrank caps. The provisional ceilings are 14 native and 100 book entries; unknown/corrupt/incomplete records and capacity pressure stop capture/rotation and alert. Recognized exact crash journals can resume after a fresh verified capture; inconsistent recovery evidence stops and alerts. Exact signed crash journals and quarantine prevent broad deletion. No witness dependency. Enrollment, measured limits and real alerts remain server gates; nothing is enabled locally.

The health timer reports age, incomplete/invalid records, disk and budget warnings to local journald. A backup failure also invokes mcr-alert. This is a local receipt only: independent notification delivery, recipient and a tested missed-backup alarm remain a server gate. RPO ≤24 hours and RTO ≤24 hours are targets, not measured guarantees. Measure actual restore timing and provider recovery before cutover.

## Remaining approvals and costs

Local artifact preparation incurred no server/storage purchases and no paid MCR/data-provider calls. Codex work consumed the user's account credits; exact cost is not exposed by the agent tools. Requested helpers: GPT-6 Luna / Medium read-only inventory, independent GPT-6.1 Sol / High review. Overrides were accepted, but resolved model/effort is not exposed by the tools, so routing is not independently confirmed. One lead made all implementation edits; no global settings changed.

Refreshed 2026-10-06: [OVH VPS-2](https://us.ovhcloud.com/vps/) advertises 4 vCPU, 8 GB RAM, 75 GB NVMe, starting at $8.50/month, with included daily backup of the previous 24 hours. This public page does not establish month-to-month/commitment checkout terms; the proposed $10 monthly quote remains unconfirmed. Region stock, tax, renewal and provider recovery must be checked before the owner purchases. [Tailscale Personal](https://tailscale.com/pricing) is $0 for eligible noncommercial personal use; verify the actual tailnet/plan before activation. Existing MCR provider charges remain separate; this package promises no reduction. No paid backup addition is proposed.
