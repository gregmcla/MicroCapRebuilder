"""Practical single-host boot gates. Restore/clone detection is an operator duty.

No external/simulated witness; no automatic analyze, execute, retry or recovery writes.
"""
import argparse
import fcntl
import hashlib
import json
import re
import stat
from datetime import datetime
import os
import socket
import subprocess
import sys
from pathlib import Path

ALLOWED_UNITS = {'mcr-api.service', 'mcr-bot.service', 'mcr-scan.timer', 'mcr-update.timer',
                 'mcr-ingest.timer', 'mcr-catchup.timer', 'mcr-backup.timer', 'mcr-health.timer',
                 'mcr-book-backup.socket'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_source(app_root, expected_manifest):
    manifest = Path(app_root) / 'BUILD-MANIFEST.json'
    if manifest.is_symlink() or sha(manifest) != expected_manifest:
        raise ValueError('source manifest differs from operator approval')
    doc = json.loads(manifest.read_text())
    for name, digest in doc['files'].items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('unsafe source manifest path')
        path = Path(app_root) / relative
        if any(p.is_symlink() for p in [path, *path.parents] if p != Path(app_root).parent):
            # /opt/mcr/current itself is an approved release symlink; resolve root first.
            raise ValueError('symlink inside source manifest')
        if sha(path) != digest:
            raise ValueError('packaged source changed')


def historical_analysis_path(relative):
    """Only the two existing full-analysis orphan timestamp formats are eligible."""
    if not isinstance(relative, str):
        raise ValueError('invalid historical analysis acknowledgement path')
    match = re.fullmatch(r'portfolios/[A-Za-z0-9_-]+/\.analyzing\.lock\.orphaned-(\d{8}[_-]\d{6})', relative)
    if not match:
        raise ValueError('invalid historical analysis acknowledgement path')
    stamp = match.group(1)
    try:
        datetime.strptime(stamp, '%Y%m%d_%H%M%S' if '_' in stamp else '%Y%m%d-%H%M%S')
    except ValueError as error:
        raise ValueError('invalid historical analysis timestamp') from error


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def historical_analysis_sha(data, relative):
    """Read stable regular evidence through no-follow directory/file descriptors."""
    historical_analysis_path(relative)
    descriptors = []
    chain = []
    try:
        parent = os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(parent)
        root_descriptor = parent
        root_identity = _identity(os.fstat(parent))
        for component in relative.split('/')[:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            descriptors.append(child)
            chain.append((parent, component, child, _identity(os.fstat(child))))
            parent = child
        name = relative.split('/')[-1]
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        descriptors.append(descriptor)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError('historical analysis evidence must be a regular file')
        digest = hashlib.sha256()
        while chunk := os.read(descriptor, 1024 * 1024):
            digest.update(chunk)
        if (_identity(before) != _identity(os.fstat(descriptor)) or
                _identity(before) != _identity(os.stat(name, dir_fd=parent, follow_symlinks=False))):
            raise ValueError('historical analysis evidence changed during verification')
        for ancestor, component, child, identity in chain:
            if (identity != _identity(os.fstat(child)) or
                    identity != _identity(os.stat(component, dir_fd=ancestor, follow_symlinks=False))):
                raise ValueError('historical analysis ancestry changed during verification')
        if (root_identity != _identity(os.fstat(root_descriptor)) or
                root_identity != _identity(os.stat(data, follow_symlinks=False))):
            raise ValueError('historical analysis data root changed during verification')
        return digest.hexdigest()
    except OSError as error:
        raise ValueError('historical analysis evidence missing, unsafe or unreadable') from error
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def check_claims(data_root, recovery_acknowledgements, historical_analysis_acknowledgements):
    data = Path(data_root).resolve(strict=True)
    if not isinstance(recovery_acknowledgements, dict) or not isinstance(historical_analysis_acknowledgements, dict):
        raise ValueError('startup acknowledgement fields must be objects')
    if any(p.is_symlink() for p in data.rglob('*')):
        raise ValueError('unclassified internal state symlink')
    # Validate every entry: stale/missing entries cannot silently survive approval.
    for relative, digest in historical_analysis_acknowledgements.items():
        historical_analysis_path(relative)
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid historical analysis SHA-256')
        if historical_analysis_sha(data, relative) != digest:
            raise ValueError('historical analysis evidence differs from operator acknowledgement')
    for path in (data / 'portfolios').rglob('*'):
        relative = path.relative_to(data).as_posix()
        if path.name.startswith(('.executing', '.analyzing')) or path.name.endswith('.retry.tmp'):
            if relative not in historical_analysis_acknowledgements:
                raise ValueError('unfinished execution/analysis claim; manual reconciliation required')
        if path.is_file() and path.parent.name == 'execution_recovery':
            if recovery_acknowledgements.get(relative) != sha(path):
                raise ValueError('unacknowledged execution recovery evidence')


def check_state(data_root, acknowledgements, historical_analysis_acknowledgements=None):
    data = Path(data_root).resolve(strict=True)
    check_claims(data, acknowledgements, {} if historical_analysis_acknowledgements is None else historical_analysis_acknowledgements)
    # Canonical read authority. Disable provider/regime probing before state reads.
    import data_files
    import portfolio_state
    import portfolio_registry
    import evaluation_ledger
    from verify_ledger import derive_holdings
    from types import SimpleNamespace
    old_paths = (data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE)
    old_env = os.environ.get('MCR_DATA_DIR')
    old_regime = portfolio_state._get_cached_regime_analysis
    os.environ['MCR_DATA_DIR'] = str(data)
    data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE = data, data/'portfolios', data/'config.json'
    portfolio_state._get_cached_regime_analysis = lambda config: SimpleNamespace(regime='UNKNOWN')
    try:
        portfolio_registry.load_registry(strict=True)
        desks = portfolio_registry.list_portfolios(active_only=False)
        if not desks:
            raise ValueError('startup registry has no desks')
        import math
        for desk in desks:
            base = data / 'portfolios' / desk.id
            for name in ('config.json', 'positions.csv'):
                if not (base / name).is_file():
                    raise ValueError('required canonical book/config missing')
            transaction_path = base / 'transactions.csv'
            missing_transactions = not transaction_path.exists()
            if transaction_path.is_symlink() or (not missing_transactions and not transaction_path.is_file()):
                raise ValueError('canonical transaction path is unsafe')
            state = portfolio_state.load_portfolio_state(fetch_prices=False, portfolio_id=desk.id)
            if missing_transactions:
                # The authority loader represents a never-created ledger as
                # empty. Admit only retired, demonstrably idle books; never
                # create a ledger or relax the checks on operational desks.
                idle = desk.status == 'retired' and state.positions.empty and state.transactions.empty
                snapshots_path = base / 'daily_snapshots.csv'
                idle = idle and not snapshots_path.is_symlink() and snapshots_path.is_file() and not state.snapshots.empty
                capital = float(state.config['starting_capital'])
                idle = idle and math.isfinite(capital) and capital >= 0 and state.cash == capital
                for field, wanted in (('cash', capital), ('positions_value', 0),
                                      ('total_equity', capital), ('day_pnl', 0), ('day_pnl_pct', 0)):
                    values = state.snapshots[field].astype(float)
                    idle = idle and all(math.isfinite(v) and v == wanted for v in values)
                if not idle:
                    raise ValueError('canonical transaction ledger missing without idle retired evidence')
            expected = derive_holdings(state.transactions)
            actual = dict(zip(state.positions['ticker'], state.positions['shares'].astype(int)))
            if actual != expected or any(v < 0 for v in expected.values()) or not math.isfinite(state.cash) or state.cash < -1e-8:
                raise ValueError('canonical ledger/state does not reconcile')
            if state.positions['ticker'].duplicated().any():
                raise ValueError('duplicate canonical position')
            evidence = evaluation_ledger.verify_ledger(base/'evaluation/ledger.jsonl')
            if not evidence.ok:
                raise ValueError('evaluation ledger does not verify')
            if missing_transactions and evidence.event_count:
                raise ValueError('canonical transaction ledger missing with evaluation history')
        return len(desks)
    finally:
        data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE = old_paths
        portfolio_state._get_cached_regime_analysis = old_regime
        if old_env is None:
            os.environ.pop('MCR_DATA_DIR', None)
        else:
            os.environ['MCR_DATA_DIR'] = old_env


def unmanaged_writers():
    import pwd
    uid = pwd.getpwnam('mcr').pw_uid
    unknown = []
    for path in Path('/proc').iterdir():
        if not path.name.isdigit(): continue
        try:
            row = next(line for line in (path/'status').read_text().splitlines() if line.startswith('Uid:'))
        except FileNotFoundError:
            continue
        if uid in {int(value) for value in row.split()[1:]}: unknown.append(int(path.name))
    return unknown


def startup(approval_file, app_root, data_root, runtime_file, instance_file, control_root, operator_fence, *, unit_state, start_unit, state_check=check_state, disk_free=None, process_check=unmanaged_writers):
    from managed_backups import safe_path, write_json
    controls = safe_path(control_root)
    (controls / 'armed').unlink(missing_ok=True)  # revoke new admission before any validation failure
    approval_file = safe_path(approval_file)
    if safe_path(operator_fence).exists():
        raise ValueError('persistent operator fence: no automatic activation')
    approval = json.loads(approval_file.read_text())
    if approval.get('version') != 1 or approval.get('profile') != 'canonical' or not approval.get('authorized'):
        raise ValueError('canonical operator activation record required')
    if approval['instance_id'] != Path(instance_file).read_text().strip():
        raise ValueError('designated host identity mismatch')
    recovery_acks = approval.get('recovery_acknowledgements', {})
    historical_acks = approval.get('historical_analysis_acknowledgements', {})
    if not isinstance(recovery_acks, dict) or not isinstance(historical_acks, dict):
        raise ValueError('startup acknowledgement fields must be objects')
    services = approval['services']
    if not isinstance(services, list) or len(set(services)) != len(services) or set(services) - ALLOWED_UNITS:
        raise ValueError('activation record includes unapproved/automatic-action service')
    if sha(runtime_file) != approval['runtime_sha256']:
        raise ValueError('runtime configuration differs from approval')
    app_root = Path(app_root).resolve(strict=True)
    check_source(app_root, approval['manifest_sha256'])
    import shutil
    free = shutil.disk_usage(data_root).free if disk_free is None else disk_free
    if free < 10*1024**3:
        raise ValueError('insufficient startup disk headroom')
    controls = safe_path(control_root)
    if (controls / 'fenced').exists():
        raise ValueError('active local admission fence')
    # Reboot has no running admitted writers. Also enforce this if manually invoked.
    with (controls / 'writers.lock').open('a') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if process_check():
            raise ValueError('unmanaged dedicated-account process before startup checks')
        count = state_check(data_root, recovery_acks, historical_acks)
        if Path(operator_fence).exists() or (controls / 'fenced').exists():
            raise ValueError('operator fence changed during startup')
        if process_check():
            raise ValueError('unmanaged dedicated-account process before arming')
        selected = [unit for unit in services if unit_state(unit) == 'enabled']
        write_json(controls / 'armed', {'instance': approval['instance_id'], 'source': approval['manifest_sha256'],
                                      'desks_checked': count, 'services': selected,
                                      'historical_analysis_acknowledgements': historical_acks}, 0o640)
        try:
            for unit in selected:
                start_unit(unit)  # callback uses systemctl --no-block: no dependency deadlock.
        except Exception:
            (controls / 'armed').unlink(missing_ok=True)
            raise
    return {'armed': True, 'desks_checked': count, 'services': selected,
            'limitation': 'Restore/clone detection requires the operator procedure; no independent continuity proof.'}


def main():
    if os.geteuid() != 0:
        raise PermissionError('root startup authority required')
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('approval-file', 'app-root', 'data-root', 'runtime-file', 'instance-file', 'control-root', 'operator-fence'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    if os.getenv('MCR_PRIVATE_HOSTED') != '1' or os.getenv('TZ') != 'America/New_York':
        raise ValueError('explicit hosted Eastern runtime required')
    if os.getenv('MCR_HOSTED_PROFILE') == 'synthetic':
        print('Synthetic health-only pilot; no canonical startup authority created')
        return
    if os.getenv('MCR_HOSTED_PROFILE') != 'canonical':
        raise ValueError('automatic startup is canonical-only; rehearsal remains manual')
    # Startup is offline: no provider credentials or network path, including curl.
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if any(word in key for word in ('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            os.environ[key] = ''
    socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError('startup checks are offline'))
    import curl_cffi.requests
    curl_cffi.requests.Session.request = socket.socket.connect
    from managed_backups import safe_path
    for file in (args.approval_file, args.runtime_file, args.instance_file):
        safe_path(file)
        if file.stat().st_uid != 0 or file.stat().st_mode & 0o022:
            raise PermissionError('activation authority/config must be root-owned and protected')
    def state(unit):
        result = subprocess.run(['systemctl', 'is-enabled', unit], text=True, capture_output=True)
        return result.stdout.strip() if result.returncode == 0 else 'disabled'
    result = startup(**vars(args), unit_state=state,
                     start_unit=lambda unit: subprocess.run(['systemctl', 'start', '--no-block', unit], check=True))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
