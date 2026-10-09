# Proposed canonical operation

This package is preparation. The Mac remains authoritative; no credential transfer,
canonical activation, cutover or existing-backup deletion is implied by its creation.

Initial writer/startup whitelist: mcr-api.service, mcr-book-backup.socket,
mcr-backup.timer and mcr-health.timer. Root startup, alert and email observer support
are separately installed/enabled as approved support. Keep bot, scan, update,
ingest and catch-up services/timers masked. Keep public ports closed, owner-only
Tailscale HTTPS and existing hostname; do not enable Funnel.

Proposed aggregate backup ceiling32GiB includes protected imported legacy and all
managed/staged space; this is not an extra-storage purchase. Fresh enrollment only
at /var/lib/mcr/backups/managed/canonical-20261008 with a new root-held seal policy.
Preserve retention floors (seven distinct Eastern days and ten newest book copies,
plus unique desk history), count caps and max(10GiB,3xfull-state-input) capture reserve.
Budget refusal never authorizes legacy pruning. Actual future growth remains unknown.
Health uses the configured ceiling; zero retains the provisional20GiB diagnostic.
Canonical freshness is26hours, leaving bounded daily-capture completion margin.
Legacy24hour default remains; the configurable threshold is bounded1..48hours.

## Private alerts

canonical_email_monitor.py uses only the existing two Healthchecks scoped URLs in
/etc/mcr-pilot-email/checks.json. No URL, log, portfolio data or provider credential
is sent in a message body. Signals are empty HTTPS GETs to fixed hc-ping.com only,
no proxy/redirect. The owner already authorized these status endpoints; do not print,
export or replace their secrets. The proposed expectation file is root-only and
nonsecret. Observer state is separate /var/lib/mcr-email (root0700).

Every minute, verify root-controlled expected runtime, source manifest/full payload,
recovery artifact, designated-host label, activation/admission, enabled exact services,
masked prohibited services, and exhaustive loaded fragments/drop-ins/reload state.
Require current-boot, exact-generation root-owned health receipt no older than20min,
and fixed local API health. The diagnostic job runs every15min and30s after boot;
successful capture refreshes it immediately. This is periodic failure detection,
not continuous backup integrity proof or independent restore/clone continuity evidence.

A real success-status backup process within45min can temporarily fence/drain the API;
email heartbeat skips the contended retention lock and intentionally stopped API.
Disk/binding/forbidden-unit/failed-unit and persistent operator-fence checks remain.
Failure events persist a generic latch before diagnosis/network. No recovery signal
clears that latch automatically. Exact-event acknowledgement refuses maintenance
and requires a fresh full backup status/API check. Every observer critical section
has a180s overall deadline that escapes ordinary failure handlers. The event unit
allows6min to wait behind a bounded holder and persist first; all scripts emit only
generic errors. A damaged/full filesystem can still prevent a durable receipt.
The observer never starts/restarts/repairs MCR services or replays any state.

## Installation gates before activation

1. Independently accept final source/config/test hashes and preserve old releases,
   recovery artifacts, unit files and pilot observer state. Stage a new release,
   do not overwrite /opt/mcr/releases/v4 or the old v3 recovery artifact.
2. Pair the new recovery source at /var/lib/mcr/recovery/source-package-v7.tar.gz
   with the exact final artifact hash. Apply only reviewed final units/drop-ins.
   Preserve and disable old pilot drop-ins without deletion. Refuse any extra
   effective drop-in/fragment or pending daemon reload. UnitFileState and loaded
   definitions must both match the reviewed plan after daemon-reload.
3. After approved new enrollment, create retention.lock through Store.lock and
   verify root ownership/no symlink/mode0600 before starting sandboxed health
   (its ReadWritePaths binds that existing file). Never adopt a legacy directory.
   Prepare /var/lib/mcr-health root:mcr0700 and /var/lib/mcr-email root:root0700
   via the reviewed StateDirectory directives.
4. Inspect the old synthetic observer's latch; resolve any active synthetic event
   with its exact ID while synthetic checks still hold, with owner approval.
   Preserve its entire state and configuration; do not reset or discard it.
   Stop/disable its timer only during approved canonical observer handoff.
5. Credentials require explicit owner authorization/private entry. Only necessary
   provider key names belong in /etc/mcr/credentials.env root:mcr0640, never chat,
   .env bulk copying or runtime overrides (MCR_*,PATH,PYTHON*,TZ,etc.). No paid MCR
   calls, analysis, execution, retry or pending-journal finalization are setup tests.
6. Fresh complete Mac writer inventory/drain/snapshot/delta, authoritative-state
   reconciliation and exact historical hash acknowledgements precede handoff.
   Proposal activation remains authorized:false with empty acknowledgements.
   Never admit the aging rehearsal copy or automatically clear recovery claims.
7. Explicitly approve one writer and disarm the Mac before VPS activation. Verify
   canonical private UI/health, actual startup/reboot, graceful backups/rotation,
   actual failure/recovery email, permissions and rollback on the canonical state.
   Keep Mac source/books/archives preserved; no cleanup/deletion included.

Ordinary approved-host reboot resumes only approved enabled services after offline
startup gates. Restore/clone/migration require operator fencing, authoritative-state
verification and manual activation. No automatic analyse/execute/trade retry; no
external or simulated witness. Identical copied images cannot all be detected
without independent continuity evidence; the diagnostic boot ID is only receipt
freshness, never activation authority or proof of host continuity.
