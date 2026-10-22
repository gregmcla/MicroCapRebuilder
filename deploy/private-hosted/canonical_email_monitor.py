"""Canonical read-only status observer. Never activates, retries or changes MCR state."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal as deadline_signal
import stat
import subprocess
import time
import urllib.request

CONFIG = Path('/etc/mcr-pilot-email/checks.json')
STATE = Path('/var/lib/mcr-email')
EXPECTED = Path('/etc/mcr-email/expected.json')
ACTIVATION = Path('/etc/mcr/activation.json')
INSTANCE = Path('/etc/mcr/instance-id')
APP_LINK = Path('/opt/mcr/current')
RECOVERY = Path('/var/lib/mcr/recovery/source-package-v7.tar.gz')
OPERATOR_FENCE = Path('/etc/mcr/operator-fenced')
CONTROL = Path('/run/mcr')
UNIT_ROOT = Path('/etc/systemd/system')
HEALTH_RECEIPT = Path('/var/lib/mcr-health/status.json')
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
RUNTIME = Path('/etc/mcr/runtime.env')



class AssessmentDeadline(BaseException):
    """Never swallowed by ordinary health/transport exception handlers."""


def private_file(path, uid=0):
    """Check every ancestor and read an owned, non-symlink regular file."""
    path = Path(path)
    for parent in reversed(path.parents):
        s = parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != uid or s.st_mode & 0o022:
            raise ValueError('unprotected ancestor')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid != uid or s.st_mode & 0o077:
            raise ValueError('unprotected credential/state file')
        with os.fdopen(fd, 'r', closefd=False) as handle:
            return handle.read()
    finally:
        os.close(fd)


def endpoint(value):
    if not isinstance(value, str) or not re.fullmatch(
        r'https://hc-ping\.com/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value
    ):
        raise ValueError('invalid scoped status endpoint')
    return value


def configuration():
    obj = json.loads(private_file(CONFIG))
    if set(obj) != {'heartbeat', 'failure'}:
        raise ValueError('unexpected configuration')
    result = {k: endpoint(v) for k, v in obj.items()}
    if result['heartbeat'] == result['failure']:
        raise ValueError('checks must have independent endpoints')
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('status redirect refused')


def signal(url, failed):
    """Only empty HTTPS requests to the approved status host; never send logs."""
    target = endpoint(url) + ('/fail' if failed else '')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(target, method='GET')
    with opener.open(req, timeout=10) as response:
        if response.status != 200 or response.read(256).strip() != b'OK':
            raise ValueError('status endpoint did not acknowledge')


# The protected core: the observer exists to watch these, so every approved
# generation must keep all four running.
BASELINE_SERVICES = ('mcr-api.service', 'mcr-book-backup.socket', 'mcr-backup.timer', 'mcr-health.timer')
# Units an approved generation MAY add. Each timer brings its oneshot service,
# which has no [Install] section and therefore reads "static" once unmasked.
# Together with the baseline this equals hosted_startup.ALLOWED_UNITS.
JOB_TIMERS = {'mcr-scan.timer': 'mcr-scan.service', 'mcr-update.timer': 'mcr-update.service',
              'mcr-ingest.timer': 'mcr-ingest.service', 'mcr-catchup.timer': 'mcr-catchup.service'}
STANDALONE_JOBS = ('mcr-bot.service',)
OPTIONAL_UNITS = (*JOB_TIMERS, *JOB_TIMERS.values(), *STANDALONE_JOBS)
UNIT_NAMES = ['mcr-startup.service', 'mcr-api.service', 'mcr-book-backup.service',
    'mcr-book-backup.socket', 'mcr-backup.service', 'mcr-backup.timer',
    'mcr-health.service', 'mcr-health.timer', 'mcr-alert.service',
    'mcr-email.service', 'mcr-email.timer']
UNIT_RELATIVE_FILES = UNIT_NAMES + ['mcr-alert.service.d/canonical.conf',
    'mcr-backup.service.d/canonical-source.conf']
# A scheduled job service may be idle or mid-run; a failed run is left to the
# failed-unit check so it is reported, not silently accepted.
JOB_SERVICE_STATES = [{'ActiveState': s, 'UnitFileState': 'static'}
                      for s in ('inactive', 'activating', 'active', 'deactivating')]


def approved_job_units(services):
    """Unit files an approved service list adds beyond the baseline bindings."""
    units = []
    for name in services:
        if name in JOB_TIMERS:
            units += [name, JOB_TIMERS[name]]
        elif name in STANDALONE_JOBS:
            units.append(name)
    return units


def check_services(services):
    if (not isinstance(services, list) or not all(isinstance(s, str) for s in services)
            or len(set(services)) != len(services)
            or not set(BASELINE_SERVICES) <= set(services)
            or not set(services) <= {*BASELINE_SERVICES, *JOB_TIMERS, *STANDALONE_JOBS}):
        raise ValueError('unexpected service whitelist')
    return services


def protected_text(path, private=False):
    """Read only root-controlled regular files; group/other writes always refused."""
    path = Path(path)
    for p in reversed(path.parents):
        st = p.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise ValueError('unprotected path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & (0o077 if private else 0o022):
            raise ValueError('unprotected file')
        with os.fdopen(fd, 'r', closefd=False) as f:
            return f.read()
    finally:
        os.close(fd)


def digest(path):
    # Archive is root-only. Validate path/file protections before reading bytes.
    path = Path(path)
    for p in [path, *path.parents]:
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise ValueError('unprotected digest path')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('nonregular digest input')
        h = hashlib.sha256()
        with os.fdopen(fd, 'rb', closefd=False) as f:
            for block in iter(lambda: f.read(1024**2), b''):
                h.update(block)
        return h.hexdigest()
    finally:
        os.close(fd)


def expectations():
    doc = json.loads(protected_text(EXPECTED, private=True))
    fields = {'version', 'instance_id', 'manifest_sha256', 'runtime_sha256',
              'source_archive_sha256', 'services', 'budget_bytes', 'min_free_bytes',
              'backup_max_age_hours', 'unit_hashes'}
    if set(doc) != fields or type(doc['version']) is not int or doc['version'] != 1:
        raise ValueError('unexpected observer expectations')
    if not isinstance(doc['instance_id'], str) or not doc['instance_id']:
        raise ValueError('missing designated instance')
    check_services(doc['services'])
    for name in ['manifest_sha256', 'runtime_sha256', 'source_archive_sha256']:
        if not isinstance(doc[name], str) or not re.fullmatch('[a-f0-9]{64}', doc[name]):
            raise ValueError('invalid expected hash')
    if type(doc['budget_bytes']) is not int or doc['budget_bytes'] <= 0:
        raise ValueError('invalid budget')
    if type(doc['min_free_bytes']) is not int or doc['min_free_bytes'] < 10*1024**3:
        raise ValueError('invalid free-space reserve')
    if type(doc['backup_max_age_hours']) not in [int, float] or not 1 <= doc['backup_max_age_hours'] <= 48:
        raise ValueError('invalid backup freshness')
    units = doc['unit_hashes']
    bound = UNIT_RELATIVE_FILES + approved_job_units(doc['services'])
    if not isinstance(units, dict) or set(units) != {str(UNIT_ROOT/n) for n in bound}:
        raise ValueError('missing approved unit definitions')
    for name, value in units.items():
        if not isinstance(name, str) or not Path(name).is_absolute() or not Path(name).is_relative_to(UNIT_ROOT) or '..' in Path(name).parts or not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value):
            raise ValueError('invalid unit definition binding')
    return doc


def backup_in_progress():
    raw = subprocess.check_output(['systemctl', 'show', 'mcr-backup.service',
        '-p', 'ActiveState', '-p', 'MainPID', '-p', 'Result',
        '-p', 'ExecMainStartTimestampMonotonic', '-p', 'SubState', '-p', 'ControlPID'], text=True, timeout=5)
    rows = raw.splitlines()
    if len(rows) != 6:
        raise ValueError('invalid backup service status')
    props = dict(row.split('=', 1) for row in rows)
    if props['ActiveState'] not in ['active', 'activating']:
        if props['ActiveState'] == 'failed':
            raise ValueError('backup service failed')
        return False
    if props['SubState'] == 'start-post' and int(props['ControlPID']) > 0 and props['Result'] == 'success':
        return False  # fixed, hash-bound post-capture health refresh; API/fence checks remain ordinary
    started = int(props['ExecMainStartTimestampMonotonic']) / 1000000
    age = time.monotonic() - started
    if props['Result'] != 'success' or int(props['MainPID']) <= 0 or started <= 0 or not 0 <= age <= 2700:
        raise ValueError('backup unavailable or exceeds bounded drain grace')
    return True


def unit_state(unit):
    raw = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState',
                                   '-p', 'UnitFileState'], text=True, timeout=5)
    rows = raw.splitlines()
    if len(rows) != 2:
        raise ValueError('invalid service status')
    return dict(row.split('=', 1) for row in rows)


def contained():
    expected = expectations()
    runtime_text = protected_text(RUNTIME)
    if hashlib.sha256(runtime_text.encode()).hexdigest() != expected['runtime_sha256']:
        raise ValueError('runtime differs from approved generation')
    values = {}
    for line in runtime_text.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        if key in values:
            raise ValueError('duplicate runtime setting')
        values[key] = value
    required = {'MCR_PRIVATE_HOSTED': '1', 'MCR_HOSTED_PROFILE': 'canonical',
                'MCR_ROTATION_ENABLED': '1', 'MCR_DATA_DIR': '/var/lib/mcr/data',
                'TZ': 'America/New_York'}
    if any(values.get(k) != v for k, v in required.items()):
        raise ValueError('canonical runtime differs')
    if any(any(word in k for word in ('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD')) for k in values):
        raise ValueError('credentials must not be in nonsecret runtime')
    if int(values['MCR_BACKUP_BUDGET_BYTES']) != expected['budget_bytes'] or float(values['MCR_BACKUP_MAX_AGE_HOURS']) != expected['backup_max_age_hours']:
        raise ValueError('resource policy differs')
    app = APP_LINK.resolve(strict=True)
    if digest(app/'BUILD-MANIFEST.json') != expected['manifest_sha256'] or digest(RECOVERY) != expected['source_archive_sha256']:
        raise ValueError('source generation differs')
    payload = json.loads(protected_text(app/'BUILD-MANIFEST.json')).get('files')
    essential = {'scripts/hosted_startup.py', 'scripts/hosted_runtime.py',
                 'deploy/private-hosted/hostctl.py', 'deploy/private-hosted/canonical_email_monitor.py',
                 'deploy/private-hosted/health_receipt.py'}
    if not isinstance(payload, dict) or not essential <= set(payload):
        raise ValueError('source manifest incomplete')
    for name, value in payload.items():
        if not isinstance(name, str) or Path(name).is_absolute() or '..' in Path(name).parts or not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value) or digest(app/name) != value:
            raise ValueError('source payload differs')
    approval = json.loads(protected_text(ACTIVATION))
    if type(approval.get('version')) is not int or approval.get('version') != 1 or approval.get('authorized') is not True or approval.get('profile') != 'canonical':
        raise ValueError('canonical activation absent')
    if any(approval.get(k) != expected[k] for k in ['instance_id', 'manifest_sha256', 'runtime_sha256', 'services']):
        raise ValueError('activation differs from approved generation')
    if protected_text(INSTANCE).strip() != expected['instance_id']:
        raise ValueError('designated host differs')
    for name, value in expected['unit_hashes'].items():
        if digest(name) != value:
            raise ValueError('approved unit definition differs')
    services = expected['services']
    effective_units(services)
    maintenance = backup_in_progress()
    if os.path.lexists(OPERATOR_FENCE) or (os.path.lexists(CONTROL/'fenced') and not maintenance):
        raise ValueError('operator/local fence is present')
    arm = json.loads(protected_text(CONTROL/'armed'))
    if type(arm.get('desks_checked')) is not int or arm['desks_checked'] <= 0 or arm.get('historical_analysis_acknowledgements') != approval.get('historical_analysis_acknowledgements'):
        raise ValueError('startup state receipt differs')
    # hosted_startup arms the approved units that are enabled, in approval
    # order; every approved unit must be enabled, so the lists are equal.
    if arm.get('instance') != expected['instance_id'] or arm.get('source') != expected['manifest_sha256'] or arm.get('services') != services:
        raise ValueError('startup admission differs')
    for u in services:
        state = unit_state(u)
        if state == {'ActiveState': 'active', 'UnitFileState': 'enabled'}:
            continue
        if u == 'mcr-api.service' and maintenance and state in [
            {'ActiveState': 'inactive', 'UnitFileState': 'enabled'},
            {'ActiveState': 'deactivating', 'UnitFileState': 'enabled'}]:
            continue
        raise ValueError('approved service unavailable')
    for timer, job in JOB_TIMERS.items():
        if timer in services and unit_state(job) not in JOB_SERVICE_STATES:
            raise ValueError('approved job service unavailable')
    approved = set(approved_job_units(services))
    for u in OPTIONAL_UNITS:
        if u not in approved and unit_state(u) != {'ActiveState': 'inactive', 'UnitFileState': 'masked'}:
            raise ValueError('unapproved service present')
    return expected, values, app, maintenance


def effective_units(services=()):
    # Bind exhaustive loaded fragments/drop-ins, not merely files on disk.
    # Approved job units must load from the reviewed root with no drop-ins.
    for unit in UNIT_NAMES + approved_job_units(services):
        raw = subprocess.check_output(['systemctl', 'show', unit, '-p', 'FragmentPath',
                                      '-p', 'DropInPaths', '-p', 'NeedDaemonReload'], text=True, timeout=5)
        rows = raw.splitlines()
        if len(rows) != 3:
            raise ValueError('invalid effective unit metadata')
        props = dict(row.split('=', 1) for row in rows)
        allowed = {'mcr-alert.service': ['mcr-alert.service.d/canonical.conf'],
                   'mcr-backup.service': ['mcr-backup.service.d/canonical-source.conf']}.get(unit, [])
        if props['FragmentPath'] != str(UNIT_ROOT/unit) or props['DropInPaths'].split() != [str(UNIT_ROOT/n) for n in allowed] or props['NeedDaemonReload'] != 'no':
            raise ValueError('effective unit definition differs')


def read_status(values, app):
    env = dict(os.environ)
    for key in list(env):
        if any(w in key for w in ('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            env.pop(key, None)
    env.update(values, PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run([str(app/'.venv/bin/python'), '-B',
        str(app/'deploy/private-hosted/hostctl.py'), 'status', '--backup-root', '/var/lib/mcr/backups'],
        env=env, text=True, timeout=120, capture_output=True)
    if result.returncode != 0:
        raise ValueError('backup/resource diagnostic failed')
    return json.loads(result.stdout)


def validate_status(report, expected):
    if any(report.get(k) is not False for k in ['backup_overdue', 'budget_warning', 'disk_warning', 'count_cap_reached']):
        raise ValueError('backup/resource health unavailable')
    if report.get('invalid_snapshots') != [] or report.get('armed') is not True or report.get('fenced') is not False:
        raise ValueError('backup/admission status unsafe')
    if report.get('budget_enforced_bytes') != expected['budget_bytes'] or report.get('budget_warning_threshold_bytes') != expected['budget_bytes'] or report.get('backup_max_age_hours') != expected['backup_max_age_hours']:
        raise ValueError('status policy differs')


def recent_status(expected):
    doc = json.loads(protected_text(HEALTH_RECEIPT, private=True))
    if type(doc.get('version')) is not int or doc.get('version') != 1 or doc.get('boot_id') != protected_text(BOOT_ID).strip() or doc.get('manifest_sha256') != expected['manifest_sha256'] or doc.get('runtime_sha256') != expected['runtime_sha256']:
        raise ValueError('health receipt generation differs')
    observed = doc.get('monotonic')
    if type(observed) not in [int, float] or not 0 <= time.monotonic() - observed <= 1200:
        raise ValueError('health receipt stale or future')
    if doc.get('healthy') is not True or doc.get('maintenance') is not False:
        raise ValueError('ordinary health receipt unavailable')
    validate_status(doc.get('report', {}), expected)


def healthy(*, allow_maintenance=True, fresh_status=False):
    expected, values, app, maintenance = contained()
    info = os.statvfs('/')
    if info.f_bavail * info.f_frsize < expected['min_free_bytes']:
        raise ValueError('disk reserve insufficient')
    raw = subprocess.check_output(['systemctl', '--failed', '--no-legend', '--plain'], text=True, timeout=5)
    if any('mcr-' in row for row in raw.splitlines()):
        raise ValueError('unresolved failed MCR unit')
    if maintenance:
        if not allow_maintenance:
            raise ValueError('backup maintenance cannot acknowledge an unresolved failure')
        return
    if fresh_status:
        validate_status(read_status(values, app), expected)
    else:
        recent_status(expected)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open('http://127.0.0.1:8001/api/health', timeout=5) as response:
        if response.status != 200 or json.loads(response.read(1024)).get('status') != 'ok':
            raise ValueError('API health unavailable')


def latch():
    p = STATE / 'failure.json'
    return json.loads(private_file(p)) if os.path.lexists(p) else None


def write_latch(value):
    # StateDirectory is root-only; retained event history is append-only.
    s = STATE.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o077:
        raise ValueError('unprotected alert state')
    record = json.dumps(value, sort_keys=True) + '\n'
    history = os.open(STATE / 'events.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.write(history, record.encode()); os.fsync(history)
    finally:
        os.close(history)
    tmp = STATE / ('event-' + str(time.time_ns()) + '.json')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, record.encode()); os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, STATE / 'failure.json')
    fd = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def heartbeat(config):
    failed = False
    try: healthy()
    except Exception: failed = True
    current = latch()
    errors = 0
    # Attempt both independently; a broken heartbeat endpoint must not suppress
    # delivery of a latched failure through the other check.
    for key, down in [('heartbeat', failed),
                      ('failure', failed or bool(current and current['active']))]:
        try: signal(config[key], down)
        except Exception: errors += 1
    if errors:
        raise ValueError('one or more status signals unacknowledged')
    return {'mode': 'heartbeat', 'healthy': not failed, 'failure_latched': bool(current and current['active'])}


def event(config):
    # An OnFailure event must be durable before any diagnostic/network wait.
    # Full containment checks belong to heartbeat/ACK, not this generic receipt.
    value = {'id': str(time.time_ns()), 'active': True, 'source': 'mcr-alert.service',
             'scope': 'canonical-private-host', 'containment_ok': None, 'containment_checked': False}
    write_latch(value)
    signal(config['failure'], True)
    return {'mode': 'event', 'id': value['id'], 'failure_latched': True}


def acknowledge(config, event_id):
    healthy(allow_maintenance=False, fresh_status=True)
    raw = subprocess.check_output(['systemctl', '--failed', '--no-legend', '--plain'], text=True, timeout=5)
    if any('mcr-' in row for row in raw.splitlines()):
        raise ValueError('unresolved failed MCR unit')
    value = latch()
    if not value or not value['active'] or value['id'] != event_id:
        raise ValueError('event identity changed')
    write_latch({**value, 'active': False, 'acknowledged_at': time.time_ns()})
    signal(config['failure'], False)
    return {'mode': 'acknowledge', 'id': event_id, 'failure_latched': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['heartbeat', 'event', 'acknowledge'])
    parser.add_argument('--event-id')
    args = parser.parse_args()
    try:
        if os.geteuid() != 0: raise ValueError('root required')
        config = configuration()
        # Serialize event publication and periodic success so a racing heartbeat
        # cannot clear an alert that was just emitted by OnFailure.
        s = STATE.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o077:
            raise ValueError('unprotected alert state')
        fd = os.open(STATE / 'observer.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            # Bound every holder, including a manually invoked fresh ACK.
            # Event waits at most this bound, then persists before diagnostics.
            old_handler = deadline_signal.getsignal(deadline_signal.SIGALRM)
            def expired(*unused):
                raise AssessmentDeadline('observer assessment deadline')
            deadline_signal.signal(deadline_signal.SIGALRM, expired)
            old_timer = deadline_signal.setitimer(deadline_signal.ITIMER_REAL, 180)
            try:
                result = {'heartbeat': lambda: heartbeat(config), 'event': lambda: event(config),
                          'acknowledge': lambda: acknowledge(config, args.event_id)}[args.mode]()
            finally:
                deadline_signal.setitimer(deadline_signal.ITIMER_REAL, *old_timer)
                deadline_signal.signal(deadline_signal.SIGALRM, old_handler)
        finally:
            os.close(fd)
        print(json.dumps(result))
        return 0
    except (Exception, AssessmentDeadline):
        # Never log exceptions or endpoint URLs: scoped URLs are credentials.
        print(json.dumps({'mode': args.mode, 'ok': False, 'error': 'canonical email check failed; inspect nonsecret state/units'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
