#!/usr/bin/env python3
"""Native service entrypoint and fenced snapshot orchestration.

No install/provision command. Canonical writers need explicit per-boot arming.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
import shutil
import pwd
from datetime import datetime
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from hosted_runtime import control_dir, writer_lease, enabled, profile, admission_ready, service_authorized
from native_backup import create, retention_preview, usage_bytes

UNITS = ('mcr-api.service', 'mcr-bot.service', 'mcr-scan.service', 'mcr-update.service',
         'mcr-ingest.service', 'mcr-catchup.service')


def run_command(job, arguments):
    commands = {
        'api': [sys.executable, '-m', 'uvicorn', 'api.main:app', '--host', '127.0.0.1',
                '--port', '8001', '--workers', '1', '--timeout-graceful-shutdown', '2700',
                '--no-proxy-headers'],
        'bot': [sys.executable, 'scripts/telegram_bot.py'],
        'scan': ['bash', 'cron/scan.sh'], 'update': ['bash', 'cron/update.sh'],
        'ingest': ['bash', 'cron/ingest.sh'],
        'catchup': [sys.executable, 'scripts/maintenance_catchup.py'],
        'cli': [sys.executable, 'scripts/mcr.py'],
    }
    if job not in commands:
        raise ValueError('unknown service job')
    if not enabled() or os.getenv('TZ') != 'America/New_York':
        raise ValueError('explicit hosted mode and Eastern timezone required')
    if profile() == 'rehearsal' and job not in {'api', 'cli'}:
        raise ValueError('rehearsal forbids production bot and scheduled maintenance')
    if profile() == 'canonical':
        unit = {'api': 'mcr-api.service', 'bot': 'mcr-bot.service', 'scan': 'mcr-scan.timer',
                'update': 'mcr-update.timer', 'ingest': 'mcr-ingest.timer', 'catchup': 'mcr-catchup.timer'}.get(job)
        if unit and not service_authorized(unit):
            raise RuntimeError('service not included in operator startup approval')
    if job == 'bot' and (not os.getenv('TELEGRAM_CHAT_ID') or not os.getenv('TELEGRAM_BOT_TOKEN')):
        raise ValueError('canonical bot requires the restricted chat and credentials')
    if profile() == 'synthetic':
        if job != 'api':
            raise ValueError('synthetic pilot permits API health only; all writers/bot disabled')
        # No action route can pass HostedRequestGuard in this profile.
        return _exit_code(subprocess.run(commands[job], cwd=ROOT).returncode)
    # Hold across descendants. Detached finalizers obtain an additional lease.
    with writer_lease():
        return _exit_code(subprocess.run(commands[job] + arguments, cwd=ROOT).returncode)


def _exit_code(returncode):
    """Hand the job's own exit code to the caller unchanged. check=True used to
    flatten every non-zero code into a traceback and exit 1, so a lock
    deferral (75) defeated the units' SuccessExitStatus=75 and a completed
    but degraded scan (`mcr fetch` exit 3) read as a hard failure (2026-10-22).
    A child killed by a signal maps to the shell's 128 + signal convention."""
    return 128 - returncode if returncode < 0 else returncode


def systemd_properties(unit):
    text = subprocess.check_output(['systemctl', 'show', unit, '--property=ActiveState,MainPID,ControlGroup'], text=True)
    return dict(line.split('=', 1) for line in text.splitlines() if '=' in line)


def unit_children(properties):
    group = properties.get('ControlGroup', '')
    if not group:
        return []
    source = Path('/sys/fs/cgroup') / group.lstrip('/')
    main = int(properties.get('MainPID') or 0)
    pids = set()
    for path in source.rglob('cgroup.procs'):
        pids.update(int(line) for line in path.read_text().split())
    own = source / 'cgroup.procs'
    if own.exists():
        pids.update(int(line) for line in own.read_text().split())
    # The wrapper and Python child normally coexist: the wrapper is MainPID.
    # Only the two documented API/bot executables are acceptable idle children.
    busy = []
    for pid in pids - {main}:
        try:
            command = (Path('/proc') / str(pid) / 'cmdline').read_bytes().replace(b'\x00', b' ')
        except FileNotFoundError:
            continue
        if b'uvicorn api.main:app' not in command and b'scripts/telegram_bot.py' not in command:
            busy.append(pid)
    return busy


def unknown_mcr_processes(properties, proc_root=Path('/proc')):
    """Fail closed on dedicated-account producers outside reviewed unit cgroups.

    Zombies are skipped: an exited child awaiting waitpid() stays in /proc but
    leaves its unit's cgroup.procs, and it cannot run, write or hold a lease.
    2026-10-23: an unreaped API child (state Z) made the 03:00 capture abort."""
    uid = pwd.getpwnam('mcr').pw_uid
    allowed = set()
    for row in properties.values():
        group = row.get('ControlGroup', '')
        if not group:
            if row.get('ActiveState') in {'active', 'activating', 'deactivating'}:
                raise RuntimeError('active unit has no inspectable cgroup')
            continue
        source = Path('/sys/fs/cgroup') / group.lstrip('/')
        for file in [source / 'cgroup.procs', *source.rglob('cgroup.procs')]:
            if file.exists():
                allowed.update(int(value) for value in file.read_text().split())
    unknown = []
    for process in Path(proc_root).iterdir():
        if not process.name.isdigit():
            continue
        try:
            lines = (process / 'status').read_text().splitlines()
            owner = next(line for line in lines if line.startswith('Uid:'))
        except (FileNotFoundError, StopIteration):
            continue
        state = next((line.split()[1] for line in lines if line.startswith('State:')), '')
        if state == 'Z':
            continue
        if uid in {int(value) for value in owner.split()[1:]} and int(process.name) not in allowed:
            unknown.append(int(process.name))
    return sorted(unknown)


# Seams for the capture drain loop (tests substitute a fake clock).
_clock = time.monotonic
_sleep = time.sleep

# A job unit and its first process start in the same instant. Until systemd
# reports the new unit's cgroup, that process reads as unmanaged. 2026-10-23
# 03:00 ET: the nightly backup and a catch-up tick started 3 ms apart and the
# backup aborted on its first look. Re-check for a bounded settle window before
# calling a process unmanaged; anything still outside every reviewed unit
# after it aborts the capture exactly as before.
UNMANAGED_GRACE_SECONDS = 15


def settled_unknown(grace=UNMANAGED_GRACE_SECONDS):
    """(unit properties, unmanaged pids): [] once every mcr process sits in a
    reviewed unit's cgroup, else the pids still outside one after `grace`."""
    deadline = _clock() + grace
    while True:
        properties = {unit: systemd_properties(unit) for unit in UNITS}
        try:
            unknown = unknown_mcr_processes(properties)
        except RuntimeError:
            # An active unit whose cgroup is not reported yet: the same race.
            if _clock() >= deadline:
                raise
            unknown = None
        if unknown == []:
            return properties, []
        if unknown is not None and _clock() >= deadline:
            return properties, unknown
        _sleep(1)


def quiescence():
    request = urllib.request.Request('http://127.0.0.1:8001/api/hosted/quiescence',
                                     headers={'X-MCR-Operator-Request': '1'})
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.load(response)
    if set(result) != {'requests', 'background_workers'} or any(not isinstance(v, int) or v < 0 for v in result.values()):
        raise ValueError('unrecognized quiescence receipt')
    return not any(result.values())


@contextmanager
def admission_fence(controls):
    controls = Path(controls)
    controls.mkdir(parents=True, exist_ok=True)
    fence = controls / 'fenced'
    fd = os.open(fence, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    token = str(os.getpid())
    with os.fdopen(fd, 'w') as handle:
        handle.write(token)
    try:
        yield
    finally:
        if fence.exists() and fence.read_text() == token:
            fence.unlink()


def capture(source_package, backup_root, budget_bytes=0, timeout=2700):
    if not enabled() or profile() not in {'canonical', 'rehearsal'} or not admission_ready():
        raise ValueError('canonical snapshot requires approved per-boot activation')
    if profile() == 'canonical' and not service_authorized('mcr-backup.timer'):
        raise ValueError('backup schedule not authorized')
    started_units = {unit for unit in UNITS if systemd_properties(unit).get('ActiveState') == 'active'}
    with admission_fence(control_dir()):
        deadline = _clock() + timeout
        while True:
            properties, unknown = settled_unknown()
            if unknown:
                raise RuntimeError('unmanaged mcr-account process; snapshot aborted')
            busy_jobs = any(properties[unit].get('ActiveState') in {'active', 'activating', 'deactivating'} for unit in UNITS[2:])
            api_idle = 'mcr-api.service' not in started_units or quiescence()
            children = any(unit_children(properties[unit]) for unit in UNITS[:2])
            if not busy_jobs and api_idle and not children:
                break
            if _clock() >= deadline:
                raise RuntimeError('drain timed out; snapshot aborted without force-killing work')
            _sleep(2)
        for unit in sorted(started_units & set(UNITS[:2])):
            subprocess.run(['systemctl', 'stop', unit], check=True, timeout=max(1, deadline-_clock()))
        if any(systemd_properties(unit).get('ActiveState') in {'active', 'activating', 'deactivating'} for unit in UNITS):
            raise RuntimeError('writer service did not stop')
        if settled_unknown()[1]:
            raise RuntimeError('unmanaged mcr-account process after drain')
        # Root capture owns exclusive writer admission before retention locking.
        roots = {'data': ROOT / 'data', 'cron/logs': ROOT / 'cron/logs',
                 'recovery/BUILD-MANIFEST.json': ROOT / 'BUILD-MANIFEST.json',
                 'recovery/source-package.tar.gz': Path(source_package),
                 'recovery/runtime.env': Path('/etc/mcr/runtime.env'),
                 'recovery/config': Path('/var/lib/mcr/recovery/config')}
        from managed_backups import configured_store
        store = configured_store()
        if not store:
            return create(roots, backup_root, control_dir(), budget_bytes=budget_bytes)
        return managed_capture(roots, store, control_dir(), budget_bytes)


def managed_capture(roots, store, controls, budget_bytes=0, *, synthetic=False, free_bytes=None):
    """Fresh verified native guard and expiration share one fenced capture transaction."""
    import fcntl
    import uuid
    controls = Path(controls)
    with (controls / 'writers.lock').open('a') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with store.lock():
            store.preflight()
            final = create(roots, store.root / 'native', controls, budget_bytes=budget_bytes,
                           lease_held=lease, synthetic=synthetic, free_bytes=free_bytes)
            capture_id = uuid.uuid4().hex
            doc = __import__('native_backup').verified_snapshot(final)
            desks = {name.split('/')[2] for name in doc['manifest']['files']
                     if name.startswith('data/portfolios/') and len(name.split('/')) > 3}
            sealed = store.complete(final, 'native', desks, capture_id=capture_id)
            store.rotate(sealed, capture_id, fenced=(controls / 'fenced').is_file())
            return sealed


def capture_main(args):
    active = {unit for unit in UNITS[:2] if systemd_properties(unit).get('ActiveState') == 'active'}
    try:
        result = capture(args.source_package, args.backup_root, args.budget_bytes, args.timeout)
        print(result)
    finally:
        # Never reactivate an instance if fencing failed or its operator revoked
        # per-boot authority. Recovering a failed stop needs manual attention.
        if admission_ready():
            for unit in sorted(active):
                subprocess.run(['systemctl', 'start', unit], check=True)


def status(backup_root):
    root = Path(backup_root)
    records, invalid = [], []
    for folder in root.glob('native-*'):
        try:
            doc = json.loads((folder / 'snapshot.json').read_text())
            if doc.get('version') != 1 or not doc.get('complete') or not (folder / 'state.tar.gz').is_file():
                raise ValueError('incomplete metadata')
            records.append(datetime.fromisoformat(doc['created_at']).timestamp())
        except (OSError, ValueError, KeyError):
            invalid.append(folder.name)
    invalid.extend(folder.name for folder in root.glob('.incomplete-*'))
    from managed_backups import configured_store
    store = configured_store()
    failed_captures = []
    if store:
        # Status verifies creator receipts/content; unknown/corrupt managed entries alert.
        try:
            with store.lock():
                rows = store.records()
            records.extend(datetime.fromisoformat(row['created_at']).timestamp() for row in rows if row['kind'] == 'native')
        except (OSError, ValueError, KeyError) as error:
            invalid.append('managed: ' + str(error))
        if (store.root / 'journals/pending.json').exists() or any((store.root / 'quarantine').iterdir()):
            invalid.append('managed rotation requires recovery')
        native_count = len(list((store.root / 'native').iterdir()))
        book_count = len(list((store.root / 'books').iterdir()))
        # The broker's own failed stages, preserved outside books/. Reported for
        # operator review, not health-gating: gating them recreates the outage.
        from book_backup_broker import failed_captures as broker_failed_captures
        failed_captures = broker_failed_captures(store)
    else:
        native_count = len(list(root.glob('native-*')))
        book_count = len(list((root / 'books').glob('*')))
    newest = max(records, default=0)
    native_cap = native_count >= int(os.getenv('MCR_NATIVE_BACKUP_MAX_SNAPSHOTS', '14'))
    book_cap = book_count >= int(os.getenv('MCR_BOOK_BACKUP_MAX_SNAPSHOTS', '100'))
    storage_bytes = usage_bytes(root)
    budget = int(os.getenv('MCR_BACKUP_BUDGET_BYTES', '0'))
    if budget < 0:
        raise ValueError('backup budget must be nonnegative')
    warning_budget = budget or 20*1024**3
    max_age_hours = float(os.getenv('MCR_BACKUP_MAX_AGE_HOURS', '24'))
    if not math.isfinite(max_age_hours) or not 1 <= max_age_hours <= 48:
        raise ValueError('backup freshness threshold must be between 1 and 48 hours')
    disk = shutil.disk_usage(root if root.exists() else root.parent)
    return {'armed': (control_dir() / 'armed').is_file(), 'fenced': (control_dir() / 'fenced').exists(),
            'backup_age_hours': (time.time() - newest)/3600 if newest else None,
            'backup_overdue': not newest or time.time()-newest > max_age_hours*3600,
            'backup_max_age_hours': max_age_hours,
            'invalid_snapshots': invalid, 'failed_book_captures': failed_captures, 'count_cap_reached': native_cap or book_cap, 'storage_bytes': storage_bytes,
            'provisional_budget_bytes': 20*1024**3, 'budget_warning': storage_bytes > warning_budget,
            'budget_warning_threshold_bytes': warning_budget, 'budget_enforced_bytes': budget,
            'free_bytes': disk.free, 'disk_warning': disk.free < 10*1024**3,
            'integrity_verified': False, 'note': 'Full checksum/semantic restore is a separate gate.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    run = sub.add_parser('run')
    run.add_argument('job', choices=['api','bot','scan','update','ingest','catchup','cli'])
    run.add_argument('arguments', nargs=argparse.REMAINDER)
    snap = sub.add_parser('capture')
    snap.add_argument('--source-package', type=Path, required=True)
    snap.add_argument('--backup-root', type=Path, required=True)
    snap.add_argument('--budget-bytes', type=int, default=int(os.getenv('MCR_BACKUP_BUDGET_BYTES', '0')))
    snap.add_argument('--timeout', type=int, default=2700)
    show = sub.add_parser('status')
    show.add_argument('--backup-root', type=Path, required=True)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.command == 'run':
        try:
            return run_command(args.job, args.arguments)
        except (BlockingIOError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr)
            return 75
    elif args.command == 'capture':
        capture_main(args)
    else:
        report = status(args.backup_root)
        print(json.dumps(report, indent=2))
        return 1 if report['backup_overdue'] or report['invalid_snapshots'] or report['disk_warning'] or report['budget_warning'] or report['count_cap_reached'] else 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
