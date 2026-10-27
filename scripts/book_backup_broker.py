"""Root-owned local Unix broker for newly enrolled book backup creation.

No network listener, arbitrary paths, legacy import, analysis or execution command.
"""
import argparse
import json
import os
import socket
import struct
import sys
import uuid
import shutil
import re
import stat
import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from managed_backups import Store, usage, safe_path, sync_dir, write_json, sealed, inventory
from hosted_runtime import writer_lease

# Each preserved failure can be a full-fleet copy (381 MB on 2026-10-25).
FAILED_CAPTURE_CAP = 3


@contextmanager
def open_at(root_fd, relative, *, directory=False):
    parts = Path(relative).parts
    if not parts or any(part in {"..", "/"} for part in parts):
        raise ValueError('unsafe relative book path')
    parent = os.dup(root_fd)
    file = None
    try:
        for name in parts[:-1]:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent); parent = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if directory: flags |= os.O_DIRECTORY
        file = os.open(parts[-1], flags, dir_fd=parent)
        yield file
    finally:
        if file is not None: os.close(file)
        os.close(parent)


def file_row(fd):
    metadata = os.fstat(fd)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError('only regular non-hardlinked canonical sources allowed')
    result = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    for block in iter(lambda: os.read(fd, 1024**2), b''): result.update(block)
    os.lseek(fd, 0, os.SEEK_SET)
    return {'dev': metadata.st_dev, 'ino': metadata.st_ino, 'size': metadata.st_size,
            'mode': stat.S_IMODE(metadata.st_mode), 'mtime_ns': metadata.st_mtime_ns, 'sha256': result.hexdigest()}


def source_manifest(root_fd, selections):
    files, dirs = {}, {}
    def walk(fd, name):
        metadata = os.fstat(fd)
        if stat.S_ISDIR(metadata.st_mode):
            dirs[name] = {'dev': metadata.st_dev, 'ino': metadata.st_ino}
            for child in sorted(os.listdir(fd)):
                with open_at(fd, child) as opened: walk(opened, name + '/' + child)
        else:
            files[name] = file_row(fd)
    for source, output in selections:
        try:
            with open_at(root_fd, source) as fd: walk(fd, output)
        except FileNotFoundError:
            continue  # optional BOOK_FILES may not exist; required books checked separately
    return {'files': files, 'dirs': dirs}


def copy_file(root_fd, source, target, expected):
    with open_at(root_fd, source) as source_fd:
        if file_row(source_fd) != expected:
            raise ValueError('book source changed before copy')
        # No source mode inheritance. Private output exists before the first byte.
        dest_fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(dest_fd, 0o600)
            for block in iter(lambda: os.read(source_fd, 1024**2), b''):
                view = memoryview(block)
                while view: view = view[os.write(dest_fd, view):]
            os.fsync(dest_fd)
        finally:
            os.close(dest_fd)
    from managed_backups import digest
    if digest(target) != expected['sha256']:
        raise ValueError('book copy hash mismatch')


def idle_retired_without_ledger(snapshot, pid, registry, manifest):
    """Validate the protected copy via the state authority, never mutable source paths."""
    files = manifest['files']
    if registry[pid].get('status') != 'retired': return False
    if any(f'{pid}/{name}' not in files for name in ('positions.csv', 'config.json', 'daily_snapshots.csv')):
        return False
    ledger = files.get(f'{pid}/evaluation/ledger.jsonl')
    if ledger and ledger['size']: return False  # preserve evidence; refuse any history
    import math
    import data_files
    import portfolio_state
    from types import SimpleNamespace
    old_paths = (data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE)
    old_env = os.environ.get('MCR_DATA_DIR')
    old_regime = portfolio_state._get_cached_regime_analysis
    try:
        os.environ['MCR_DATA_DIR'] = str(snapshot)
        data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE = snapshot, snapshot, snapshot/'config.json'
        portfolio_state._get_cached_regime_analysis = lambda config: SimpleNamespace(regime='UNKNOWN')
        state = portfolio_state.load_portfolio_state(fetch_prices=False, portfolio_id=pid)
        capital = float(state.config['starting_capital'])
        if not (state.positions.empty and state.transactions.empty and not state.snapshots.empty
                and math.isfinite(capital) and capital >= 0 and state.cash == capital): return False
        for field, wanted in (('cash', capital), ('positions_value', 0), ('total_equity', capital), ('day_pnl', 0), ('day_pnl_pct', 0)):
            if not all(math.isfinite(v) and v == wanted for v in state.snapshots[field].astype(float)): return False
        return True
    finally:
        data_files.DATA_DIR, data_files.PORTFOLIOS_DIR, data_files.CONFIG_FILE = old_paths
        portfolio_state._get_cached_regime_analysis = old_regime
        if old_env is None: os.environ.pop('MCR_DATA_DIR', None)
        else: os.environ['MCR_DATA_DIR'] = old_env


def failed_area(store):
    """Root-only area beside books/ for this broker's own failed stages.

    records() classifies native/ and books/ and fails closed on anything it
    cannot seal-verify. A stage this broker created and then abandoned is not
    unknown: moving it here keeps that evidence without stopping retention.
    """
    area = safe_path(store.root / 'failed')
    if not area.exists():
        area.mkdir(mode=0o700)
    metadata = area.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != store.policy['owner_uid']
            or stat.S_IMODE(metadata.st_mode) & 0o077):
        raise PermissionError('failed-capture area not root-only')
    return area


def failed_captures(store):
    area = store.root / 'failed'
    return sorted(p.name for p in area.iterdir() if p.is_dir()) if area.is_dir() else []


def preserve_failed_stage(store, stage, desks, error):
    """Move exactly the stage this capture created; never delete or adopt."""
    if stage.parent != store.root / 'books' or not stage.name.startswith('.incomplete-'):
        raise ValueError('not a broker stage')
    area = failed_area(store)
    target = area / ('book-' + stage.name.removeprefix('.incomplete-'))
    if target.exists() or (area / (target.name + '.json')).exists():
        raise ValueError('ambiguous failed-capture identity')
    stage.rename(target)
    sync_dir(stage.parent)
    sync_dir(area)
    now = datetime.now(timezone.utc)
    try:
        contents = inventory(target)
    except (OSError, ValueError) as inventory_error:
        contents = {'error': str(inventory_error)}
    record = {'version': 1, 'kind': 'books', 'uuid': target.name, 'enrollment': store.policy['enrollment'],
              'instance': store.policy['instance'], 'created_at': now.isoformat(),
              'desks': sorted(set(desks)), 'error': str(error), 'inventory': contents}
    write_json(area / (target.name + '.json'), sealed(record, store.key))
    print(json.dumps({'event': 'book_capture_failed', 'preserved': str(target),
                      'desks': len(record['desks']), 'error': str(error)}), file=sys.stderr, flush=True)
    return target


def create_book(store, data_root, book_files, shared_files, portfolio_id=None):
    data = safe_path(data_root)
    if store.root.is_relative_to(data) or data.is_relative_to(store.root):
        raise ValueError('book source overlaps managed output')
    # Pin every ancestor via openat/O_NOFOLLOW, even if the mcr account renames a directory.
    anchor = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        with open_at(anchor, str(data).lstrip('/'), directory=True) as root_fd:
            with open_at(root_fd, 'portfolios.json') as registry_fd:
                registry_fingerprint = file_row(registry_fd)
                registry = json.loads(b''.join(iter(lambda: os.read(registry_fd, 1024**2), b'')))['portfolios']
            ids = [portfolio_id] if portfolio_id is not None else list(registry)
            if any(not isinstance(pid, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', pid) or pid not in registry for pid in ids):
                raise ValueError('book request must name a registered desk')
            selections = [(f'portfolios/{pid}/{name}', f'{pid}/{name}') for pid in ids for name in book_files]
            selections += [(name, '_shared/' + name) for name in shared_files]
            before = source_manifest(root_fd, selections)
            if not before['files']: return None
            missing_ledgers = []
            if 'positions.csv' in book_files:
                for pid in ids:
                    if f'{pid}/positions.csv' not in before['files']:
                        raise ValueError('canonical book missing')
                    if f'{pid}/transactions.csv' not in before['files']:
                        if registry[pid].get('status') != 'retired':
                            raise ValueError('canonical book missing')
                        missing_ledgers.append(pid)
            if len(list((store.root / 'books').iterdir())) >= store.policy['book_cap']:
                raise ValueError('book count ceiling; fresh native capture needed')
            estimate = sum(row['size'] for row in before['files'].values())
            if len(failed_captures(store)) >= FAILED_CAPTURE_CAP:
                raise ValueError('failed book captures await operator review; capture stopped')
            if shutil.disk_usage(store.root).free < max(10 * 1024**3, estimate * 3):
                raise ValueError('insufficient book/capture headroom')
            budget = int(os.getenv('MCR_BACKUP_BUDGET_BYTES', str(store.policy['budget_bytes'])))
            if budget and usage(store.policy['aggregate_root']) + estimate * 2 + 1024**2 > budget:
                raise ValueError('measured aggregate backup budget exceeded')
            stage = store.root / 'books' / ('.incomplete-' + uuid.uuid4().hex)
            stage.mkdir(mode=0o750)
            try:
                # Resolve each output back to its fixed selection; no caller supplies paths.
                for output, row in before['files'].items():
                    for prefix, destination in selections:
                        if output == destination or output.startswith(destination + '/'):
                            source = prefix + output[len(destination):]
                            break
                    target = stage / output
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
                    copy_file(root_fd, source, target, row)
                # The exception is decided on root-private, fingerprinted copies.
                # Reading mutable absolute source paths could validate a substituted
                # empty book while sealing different pinned source bytes.
                for pid in missing_ledgers:
                    if not idle_retired_without_ledger(stage, pid, registry, before):
                        raise ValueError('canonical book missing')
                # All sources must match the original common copy interval before sealing.
                if source_manifest(root_fd, selections) != before:
                    raise ValueError('book source set changed; incomplete copy protected')
                with open_at(root_fd, 'portfolios.json') as registry_fd:
                    if file_row(registry_fd) != registry_fingerprint:
                        raise ValueError('registry changed during book copy')
            except Exception as error:
                # A capture racing the books it copies (2026-10-25) must not
                # strand its stage where records() fails closed for everyone.
                try:
                    preserve_failed_stage(store, stage, ids, error)
                except Exception as preserve_error:
                    raise ValueError(f'{error}; failed stage left in store: {preserve_error}') from error
                raise
            return store.complete(stage, 'books', ids)
    finally:
        os.close(anchor)


def serve_connection(connection, store, data_root, allowed_uid):
    from hosted_runtime import service_authorized
    if not service_authorized('mcr-book-backup.socket'):
        raise PermissionError('book broker not included in operator approval')
    # Linux SO_PEERCRED verifies the actual local caller; no client identity headers.
    _pid, uid, _gid = struct.unpack('3i', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid not in {0, allowed_uid}:
        raise PermissionError('book broker peer rejected')
    connection.settimeout(30)
    blob = bytearray()
    while not blob.endswith(b'\n'):
        part = connection.recv(1024)
        if not part or len(blob) + len(part) > 4096:
            raise ValueError('invalid/oversized book request')
        blob.extend(part)
    request = json.loads(blob)
    if set(request) != {'portfolio_id'}:
        raise ValueError('book broker accepts no caller paths or commands')
    from backup_books import BOOK_FILES, SHARED_BOOK_FILES
    with writer_lease():
        with store.lock():
            path = create_book(store, data_root, BOOK_FILES, SHARED_BOOK_FILES, request['portfolio_id'])
    connection.sendall((json.dumps({'path': str(path) if path else None}) + '\n').encode())


def main():
    import pwd
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policy', type=Path, required=True)
    parser.add_argument('--data-root', type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() != 0 or int(os.getenv('LISTEN_FDS', '0')) != 1 or int(os.getenv('LISTEN_PID', '0')) != os.getpid():
        raise PermissionError('root systemd socket activation required')
    listener = socket.fromfd(3, socket.AF_UNIX, socket.SOCK_STREAM)
    store = Store(args.policy)
    while True:
        connection, _ = listener.accept()
        with connection:
            try:
                serve_connection(connection, store, args.data_root, pwd.getpwnam('mcr').pw_uid)
            except Exception as error:
                connection.sendall((json.dumps({'error': str(error)}) + '\n').encode())


if __name__ == '__main__':
    main()
