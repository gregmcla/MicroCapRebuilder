"""Root-managed, explicitly enrolled backup retention; no legacy adoption.

No external witness. Enabled only by a future installed policy and environment.
Tests use a marked synthetic tree and an isolated policy/key directory.
"""
import fcntl
import hashlib
import hmac
import json
import os
import shutil
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024**2), b''):
            result.update(block)
    return result.hexdigest()


def safe_path(path):
    path = Path(path).absolute()
    for part in [path, *path.parents]:
        if part.is_symlink():
            raise ValueError('symlink in managed path')
    return path


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path, document, mode=0o600):
    path = safe_path(path)
    temp = path.with_name('.tmp-' + uuid.uuid4().hex)
    with temp.open('x') as file:
        os.chmod(temp, mode)
        json.dump(document, file, sort_keys=True)
        file.flush()
        os.fsync(file.fileno())
    temp.replace(path)
    sync_dir(path.parent)


def inventory(folder):
    folder = safe_path(folder)
    files, dirs = {}, {}
    for path in [folder, *sorted(folder.rglob('*'))]:
        safe_path(path)
        name = path.relative_to(folder).as_posix()
        if name == 'receipt.json':
            continue
        metadata = path.stat()
        row = {'dev': metadata.st_dev, 'ino': metadata.st_ino, 'mode': stat.S_IMODE(metadata.st_mode)}
        if path.is_dir():
            dirs[name] = row
        elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
            files[name] = {**row, 'size': metadata.st_size, 'mtime_ns': metadata.st_mtime_ns, 'sha256': digest(path)}
        else:
            raise ValueError('nonregular or hardlinked backup content')
    return {'files': files, 'dirs': dirs}


def usage(root):
    root = safe_path(root)
    total = 0
    for path in root.rglob('*'):
        safe_path(path)
        if path.is_file():
            total += path.stat().st_size
    return total


def enabled():
    return os.getenv('MCR_PRIVATE_HOSTED') == '1' and os.getenv('MCR_ROTATION_ENABLED') == '1'


def public_policy():
    path = safe_path(os.environ['MCR_ROTATION_POLICY_FILE'])
    return json.loads(path.read_text())['payload']


def enroll(root, policy_file, instance_id, *, synthetic=False):
    root, policy_file = safe_path(root), safe_path(policy_file)
    if root.exists() or policy_file.exists():
        raise ValueError('enrollment requires a NEW empty namespace and policy; never adopt existing backups')
    if not instance_id or '/' in instance_id:
        raise ValueError('explicit instance identity required')
    if synthetic:
        if not (root.parent / '.synthetic-mcr').is_file():
            raise ValueError('synthetic enrollment marker required')
    elif os.geteuid() != 0:
        raise PermissionError('root enrollment required')
    if policy_file.parent.is_relative_to(root) or root.is_relative_to(policy_file.parent):
        raise ValueError('seal policy/key must be outside backup storage')
    root.mkdir(parents=True, mode=0o750)
    for name in ('native', 'books', 'quarantine', 'journals'):
        (root / name).mkdir(mode=0o750)
    policy_file.parent.mkdir(parents=True, mode=0o750)
    key_path = policy_file.parent / 'seal.key'
    if key_path.exists():
        raise ValueError('new enrollment requires a new key directory')
    key = os.urandom(32)
    with key_path.open('xb') as file:
        os.chmod(key_path, 0o600)
        file.write(key)
        file.flush()
        os.fsync(file.fileno())
    payload = {'root_dev': root.stat().st_dev, 'root_ino': root.stat().st_ino, 'version': 1, 'root': str(root), 'aggregate_root': str(root.parent.parent),
               'enrollment': uuid.uuid4().hex, 'instance': instance_id,
               'created_at': datetime.now(timezone.utc).isoformat(), 'synthetic': synthetic,
               'owner_uid': os.geteuid(), 'key': str(key_path), 'keep_daily': 7, 'keep_books': 10,
               'native_cap': 14, 'book_cap': 100, 'budget_bytes': 0}
    if not synthetic:
        import grp
        gid = grp.getgrnam('mcr').gr_gid
        for path in [root, *root.iterdir(), policy_file.parent, key_path]:
            os.chown(path, 0, gid)
    payload['aggregate_root'] = str(root.parent) if synthetic else str(root.parent.parent)
    write_json(policy_file, sealed(payload, key), 0o640)
    if not synthetic:
        os.chown(policy_file, 0, gid)
    return payload


def sealed(payload, key):
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
    return {'payload': payload, 'seal': hmac.new(key, raw, hashlib.sha256).hexdigest()}


def unseal(document, key):
    if set(document) != {'payload', 'seal'} or not hmac.compare_digest(document['seal'], sealed(document['payload'], key)['seal']):
        raise ValueError('invalid managed seal')
    return document['payload']


class Store:
    def __init__(self, policy_file):
        self.policy_file = safe_path(policy_file)
        public = json.loads(self.policy_file.read_text())['payload']
        self.key_path = safe_path(public['key'])
        metadata = self.key_path.stat()
        if metadata.st_uid != public['owner_uid'] or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise PermissionError('seal key ownership/mode changed')
        if not public['synthetic'] and os.geteuid() != 0:
            raise PermissionError('root retention authority required')
        self.key = self.key_path.read_bytes()
        self.policy = unseal(json.loads(self.policy_file.read_text()), self.key)
        self.root = safe_path(self.policy['root'])
        if (self.root.stat().st_dev, self.root.stat().st_ino) != (self.policy['root_dev'], self.policy['root_ino']):
            raise ValueError('enrolled namespace inode changed')
        if self.policy_file.is_relative_to(self.root) or self.key_path.is_relative_to(self.root):
            raise ValueError('seal authority inside backup storage')
        for path in [self.root, self.policy_file, self.key_path, *[self.root / n for n in ('native', 'books', 'quarantine', 'journals')]]:
            if path.stat().st_uid != self.policy['owner_uid'] or path.stat().st_mode & 0o022:
                raise PermissionError('managed authority writable by another account')

    def validate_authority(self):
        safe_path(self.root)
        if (self.root.stat().st_dev, self.root.stat().st_ino) != (self.policy['root_dev'], self.policy['root_ino']):
            raise ValueError('enrolled namespace inode changed')
        if not self.policy['synthetic']:
            for origin in (self.root, self.policy_file.parent):
                for path in (origin, *origin.parents):
                    metadata = path.stat()
                    if metadata.st_uid != 0 or metadata.st_mode & 0o022:
                        raise PermissionError('managed authority ancestor writable by another account')

    @contextmanager
    def lock(self):
        # Mutable callers acquire writer admission BEFORE this lock.
        # Read-only preview/status use only this lock; never acquire a writer lease afterward.
        lock = self.policy_file.parent / 'retention.lock'
        safe_path(lock)
        with lock.open('a') as file:
            os.chmod(lock, 0o600)
            fcntl.flock(file, fcntl.LOCK_EX)
            self.validate_authority()
            yield

    def receipt(self, folder):
        folder = safe_path(folder)
        if folder.parent not in {self.root / 'native', self.root / 'books'}:
            raise ValueError('receipt outside enrolled namespace')
        doc = unseal(json.loads((folder / 'receipt.json').read_text()), self.key)
        if doc['enrollment'] != self.policy['enrollment'] or doc['instance'] != self.policy['instance']:
            raise ValueError('backup belongs to a different enrollment/instance')
        if folder.name != doc['uuid']:
            raise ValueError('backup name/receipt mismatch')
        if inventory(folder) != doc['inventory']:
            raise ValueError('managed backup changed or has unlisted content')
        return doc

    def complete(self, folder, kind, desks, *, capture_id=None):
        folder = safe_path(folder)
        if kind not in {'native', 'books'} or folder.parent != self.root / kind or (folder / 'receipt.json').exists():
            raise ValueError('only a NEW producer backup can be sealed')
        identity = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        payload = {'version': 1, 'uuid': identity, 'kind': kind, 'enrollment': self.policy['enrollment'],
                   'instance': self.policy['instance'], 'created_at': now.isoformat(),
                   'day_et': now.astimezone(ET).date().isoformat(), 'desks': sorted(set(desks)),
                   'capture_id': capture_id}
        for path in [folder, *folder.rglob('*')]:
            os.chmod(path, 0o750 if path.is_dir() else 0o600)
        target = folder.parent / identity
        folder.rename(target)
        sync_dir(folder.parent)
        for path in target.rglob('*'):
            if path.is_file():
                with path.open('rb') as file:
                    os.fsync(file.fileno())
        for path in sorted([target, *[p for p in target.rglob('*') if p.is_dir()]], key=lambda p: len(p.parts), reverse=True):
            sync_dir(path)
        payload['inventory'] = inventory(target)
        write_json(target / 'receipt.json', sealed(payload, self.key), 0o640)
        self.receipt(target)
        return target

    def records(self):
        rows = []
        for kind in ('native', 'books'):
            for folder in (self.root / kind).iterdir():
                # Any unknown/corrupt entry aborts retention. Its desk floor is unknown.
                if not folder.is_dir() or not (folder / 'receipt.json').is_file():
                    raise ValueError('unclassified/incomplete managed backup; protected, rotation stopped')
                row = self.receipt(folder)
                if row['kind'] != kind:
                    raise ValueError('managed kind mismatch')
                rows.append({**row, 'path': str(folder)})
        return sorted(rows, key=lambda row: row['created_at'], reverse=True)

    def preview(self, guard):
        rows = self.records()
        keep, dates, desks = {guard}, set(), set()
        book_count = 0
        for row in rows:
            if row['kind'] == 'native':
                if row['day_et'] not in dates and len(dates) < self.policy['keep_daily']:
                    keep.add(row['uuid'])
                    dates.add(row['day_et'])
            else:
                if book_count < self.policy['keep_books'] or set(row['desks']) - desks:
                    keep.add(row['uuid'])
                desks.update(row['desks'])
                book_count += 1
        caps = {kind: sum(row['kind'] == kind and row['uuid'] in keep for row in rows) for kind in ('native', 'books')}
        if caps['native'] > self.policy['native_cap'] or caps['books'] > self.policy['book_cap']:
            raise ValueError('protected retention floors exceed count caps')
        return {'protected': [row for row in rows if row['uuid'] in keep], 'keep': sorted(keep), 'candidates': [row for row in rows if row['uuid'] not in keep], 'counts': caps}

    def preflight(self):
        rows = self.records()
        journal = self.root / 'journals/pending.json'
        if journal.exists():
            transaction = unseal(json.loads(journal.read_text()), self.key)
            self.receipt(self.root / 'native' / transaction['guard'])
            for protected in transaction['protected']:
                if self.receipt(self.root / protected['kind'] / protected['uuid'])['inventory'] != protected['inventory']:
                    raise ValueError('protected floor changed; new capture/rotation stopped')
            allowed = {row['uuid'] for row in transaction['candidates'] if row['uuid'] not in transaction['done']}
            if any(p.name not in allowed for p in (self.root / 'quarantine').iterdir()):
                raise ValueError('unclassified quarantine protected')
        elif any((self.root / 'quarantine').iterdir()):
            raise ValueError('quarantine without journal protected')
        return rows

    def guard(self, path, capture_id):
        row = self.receipt(path)
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(row['created_at'])).total_seconds()
        if row['kind'] != 'native' or row['capture_id'] != capture_id or not 0 <= age <= 300:
            raise ValueError('rotation requires this capture transaction\'s freshly verified native snapshot')
        return row

    def rotate(self, fresh, capture_id, *, fenced):
        if not fenced:
            raise ValueError('rotation requires the local writer fence')
        guard = self.guard(fresh, capture_id)
        # No witness check: local operator/enrollment authority and writer fence govern.
        journal_path = self.root / 'journals' / 'pending.json'
        if journal_path.exists():
            transaction = unseal(json.loads(journal_path.read_text()), self.key)
            if transaction['enrollment'] != self.policy['enrollment']:
                raise ValueError('deletion journal enrollment changed')
            self.receipt(self.root / 'native' / transaction['guard'])
            self.records()  # new unknown/corrupt entries cannot disappear from floor accounting
            for protected in transaction['protected']:
                current = self.receipt(self.root / protected['kind'] / protected['uuid'])
                if current['inventory'] != protected['inventory']:
                    raise ValueError('protected recovery floor changed after crash')
            if guard['uuid'] in {row['uuid'] for row in transaction['candidates']}:
                raise ValueError('fresh guard included in old deletion plan')
        else:
            plan = self.preview(guard['uuid'])
            transaction = {'id': uuid.uuid4().hex, 'enrollment': self.policy['enrollment'], 'guard': guard['uuid'],
                           'protected': plan['protected'], 'candidates': plan['candidates'], 'done': [], 'state': {}}
            write_json(journal_path, sealed(transaction, self.key))
        step('journaled')
        for candidate in transaction['candidates']:
            identity = candidate['uuid']
            if identity in transaction['done']:
                continue
            source = self.root / candidate['kind'] / identity
            target = self.root / 'quarantine' / identity
            state = transaction['state'].setdefault(identity, {'files': [], 'dirs': [], 'inflight': None})
            if source.exists():
                if target.exists():
                    raise ValueError('ambiguous quarantine identity')
                self.receipt(source)
                if self.receipt(source)['inventory'] != candidate['inventory']:
                    raise ValueError('candidate changed after selection')
                source.rename(target)
                sync_dir(source.parent)
                sync_dir(target.parent)
            elif not target.exists():
                # Only a journaled final directory-removal intent permits absence.
                if state['inflight'] != ['dir', '.']:
                    raise ValueError('candidate disappeared without recorded intent')
                transaction['done'].append(identity)
                write_json(journal_path, sealed(transaction, self.key))
                continue
            step('quarantined')
            self._purge(target, candidate, state, transaction, journal_path)
            transaction['done'].append(identity)
            write_json(journal_path, sealed(transaction, self.key))
        complete = self.root / 'journals' / (transaction['id'] + '.complete.json')
        journal_path.rename(complete)
        sync_dir(complete.parent)
        return {'expired': len(transaction['done']), 'guard': guard['uuid']}

    def _purge(self, target, candidate, state, transaction, journal_path):
        # receipt.json is part of the exact removal set and must stay until contents are gone.
        expected = candidate['inventory']
        allowed = set(expected['files']) | set(expected['dirs']) | {'receipt.json'}
        for path in [target, *target.rglob('*')]:
            if path.relative_to(target).as_posix() not in allowed:
                raise ValueError('unexpected quarantine entry; protected')
            safe_path(path)
        files = list(expected['files']) + ['receipt.json']
        dirs = sorted(expected['dirs'], key=lambda name: name.count('/'), reverse=True)
        if '.' in dirs:
            dirs.remove('.')
        dirs.append('.')
        for kind, names, completed in [('file', files, state['files']), ('dir', dirs, state['dirs'])]:
            for name in names:
                if name in completed:
                    if (target / name).exists():
                        raise ValueError('removed entry reappeared; protected')
                    continue
                path = safe_path(target / name)
                intent = [kind, name]
                if not path.exists():
                    if state['inflight'] != intent:
                        raise ValueError('unrecorded content loss; protected')
                else:
                    metadata = path.stat()
                    expected_row = expected['files' if kind == 'file' else 'dirs'].get(name)
                    if expected_row and (metadata.st_dev != expected_row['dev'] or metadata.st_ino != expected_row['ino']):
                        raise ValueError('quarantine inode changed; protected')
                    if kind == 'file':
                        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                            raise ValueError('unsafe file for expiration')
                        if name == 'receipt.json':
                            payload = unseal(json.loads(path.read_text()), self.key)
                            if payload['uuid'] != candidate['uuid'] or payload['inventory'] != expected:
                                raise ValueError('quarantine receipt changed')
                        elif digest(path) != expected_row['sha256']:
                            raise ValueError('quarantine file changed')
                    elif not path.is_dir():
                        raise ValueError('unsafe directory for expiration')
                    state['inflight'] = intent
                    write_json(journal_path, sealed(transaction, self.key))
                    if kind == 'file':
                        path.unlink()
                    else:
                        path.rmdir()  # refuses unknown contents; never rmtree/wildcards
                    sync_dir(path.parent)
                    step('removed')
                completed.append(name)
                state['inflight'] = None
                write_json(journal_path, sealed(transaction, self.key))


def step(name):
    """Narrow crash-injection seam for isolated tests."""


def configured_store():
    if not enabled():
        return None
    return Store(os.environ['MCR_ROTATION_POLICY_FILE'])


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('enroll', help='Future operator-only NEW namespace enrollment; never import old backups')
    create.add_argument('--root', type=Path, required=True)
    create.add_argument('--policy', type=Path, required=True)
    create.add_argument('--instance-id', required=True)
    inspect = sub.add_parser('preview', help='Read-only floor/candidate verification')
    inspect.add_argument('--policy', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'enroll':
        if os.geteuid() != 0: raise PermissionError('root enrollment required')
        # Ancestors must already be protected, except NEW directories beneath them.
        for target in (args.root, args.policy.parent):
            for path in Path(target).absolute().parents:
                if path.exists() and (path.stat().st_uid != 0 or path.stat().st_mode & 0o022):
                    raise PermissionError('enrollment ancestor writable by another account')
        result = enroll(args.root, args.policy, args.instance_id)
        Store(args.policy).validate_authority()
    else:
        store = Store(args.policy)
        with store.lock():
            rows = store.preflight()
            native = next((row for row in rows if row['kind'] == 'native'), None)
            result = store.preview(native['uuid'] if native else '')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
