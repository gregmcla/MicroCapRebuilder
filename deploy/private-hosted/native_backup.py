#!/usr/bin/env python3
"""Native server-only snapshots; enrolled NEW copies may rotate under policy2.

Requires exclusive writer admission after verified quiescence; synthetic tests
use an explicitly marked synthetic tree. Failed captures remain incomplete.
"""
import argparse
import fcntl
import hashlib
import io
import json
import os
import shutil
import stat
import tarfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

VERSION = 1
PROVISIONAL_BUDGET = 20 * 1024**3
EPHEMERAL = {'.write.lock', '.worker.lock'}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024**2), b''):
            digest.update(block)
    return digest.hexdigest()


def inventory(roots):
    """Byte inventory including hidden/unregistered state; no CSV parsing."""
    files, directories = {}, []
    for label, source in roots.items():
        source = Path(source).resolve(strict=True)
        entries = [source] if source.is_file() else sorted(source.rglob('*'))
        if source.is_dir():
            directories.append(label)
        for entry in entries:
            rel = entry.relative_to(source).as_posix() if entry != source else ''
            name = label + ('/' + rel if rel else '')
            if name == 'data/backups' or name.startswith('data/backups/'):
                continue  # Routine snapshots never recursively snapshot backups.
            if entry.is_symlink():
                raise ValueError(f'symlink inside state must be classified: {name}')
            metadata = entry.stat()
            if entry.is_dir():
                directories.append(name)
                continue
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError(f'non-regular state entry: {name}')
            if metadata.st_size == 0 and (entry.name in EPHEMERAL or entry.name.endswith(('.slot.lock', '.pending.lock'))):
                continue
            files[name] = {'size': metadata.st_size, 'sha256': sha256(entry),
                           'mode': stat.S_IMODE(metadata.st_mode),
                           'mtime_ns': metadata.st_mtime_ns, 'source': str(entry)}
    return {'files': files, 'directories': sorted(set(directories))}


def public_manifest(manifest):
    return {'files': {name: {k: v for k, v in row.items() if k != 'source'}
                      for name, row in manifest['files'].items()},
            'directories': manifest['directories']}


def usage_bytes(root):
    root = Path(root)
    if root.is_symlink():
        raise ValueError('backup root cannot be a symlink')
    total = 0
    if root.exists():
        for path in root.rglob('*'):
            if path.is_symlink():
                raise ValueError('symlink found in backup storage')
            if path.is_file():
                total += path.stat().st_size
    return total


def verified_snapshot(folder):
    folder = Path(folder)
    if folder.is_symlink() or (folder / 'snapshot.json').is_symlink():
        raise ValueError('snapshot metadata cannot be a symlink')
    document = json.loads((folder / 'snapshot.json').read_text())
    if document.get('version') != VERSION or not document.get('complete'):
        raise ValueError('incomplete/unsupported snapshot')
    archive = folder / 'state.tar.gz'
    if archive.is_symlink() or sha256(archive) != document['archive_sha256']:
        raise ValueError('archive checksum mismatch')
    expected = document['manifest']['files']
    seen = set()
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            name = member.name
            pure = PurePosixPath(name)
            if pure.is_absolute() or '..' in pure.parts or str(pure) != name or '\\' in name or name in seen:
                raise ValueError('unsafe/duplicate archive path')
            seen.add(name)
            if member.isdir():
                if name not in document['manifest']['directories']:
                    raise ValueError('unlisted archive directory')
                continue
            if not member.isfile() or name not in expected:
                raise ValueError('unlisted or non-regular archive entry')
            handle = tar.extractfile(member)
            digest = hashlib.sha256()
            size = 0
            for block in iter(lambda: handle.read(1024**2), b''):
                digest.update(block)
                size += len(block)
            if size != expected[name]['size'] or digest.hexdigest() != expected[name]['sha256']:
                raise ValueError(f'content mismatch: {name}')
    if {n for n in seen if n in expected} != set(expected):
        raise ValueError('missing manifest files')
    return document


@contextmanager
def capture_lease(controls, held=None):
    if held is not None:
        metadata = os.fstat(held.fileno())
        expected = (controls / 'writers.lock').stat()
        if (metadata.st_dev, metadata.st_ino) != (expected.st_dev, expected.st_ino):
            raise ValueError('held writer lease belongs to another file')
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    else:
        with (controls / 'writers.lock').open('a') as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield


def create(roots, backup_root, control_root, *, synthetic=False, budget_bytes=0, free_bytes=None, lease_held=None):
    root, controls = Path(backup_root), Path(control_root)
    if not roots or 'data' not in roots:
        raise ValueError('complete data root required')
    if synthetic:
        if not (Path(roots['data']).parent / '.synthetic-mcr').is_file():
            raise ValueError('synthetic tree marker required')
    elif not (controls / 'fenced').is_file():
        raise ValueError('snapshot requires fenced/quiesced writers')
    if root.is_symlink() or controls.is_symlink():
        raise ValueError('backup/control root cannot be a symlink')
    # The controls folder and snapshot output may never be in the capture set.
    for source in roots.values():
        src = Path(source).resolve()
        if root.resolve().is_relative_to(src) or controls.resolve().is_relative_to(src):
            raise ValueError('backup/control directory overlaps source roots')
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o750 if os.getenv('MCR_ROTATION_ENABLED') == '1' else 0o700)
    controls.mkdir(parents=True, exist_ok=True)
    from managed_backups import configured_store
    store = configured_store()
    limit = store.policy['native_cap'] if store else int(os.getenv('MCR_NATIVE_BACKUP_MAX_SNAPSHOTS', '14'))
    count = len(list(root.iterdir())) if store else len(list(root.glob('native-*')))
    if count >= limit:
        raise ValueError('native snapshot count limit reached; no history pruned')
    with capture_lease(controls, lease_held):
        if not synthetic and not (controls / 'fenced').is_file():
            raise ValueError('admission fence changed')
        manifest = inventory(roots)
        input_bytes = sum(row['size'] for row in manifest['files'].values())
        available = shutil.disk_usage(root).free if free_bytes is None else free_bytes
        # Compression staging, new archive and disposable restore need headroom.
        if available < max(10 * 1024**3, input_bytes * 3):
            raise ValueError('insufficient capture/restore headroom; completed backups preserved')
        from managed_backups import configured_store
        store = configured_store()
        if store and root != store.root / 'native':
            raise ValueError('native capture must use the enrolled producer namespace')
        current_bytes = usage_bytes(store.policy['aggregate_root'] if store else root)
        if budget_bytes and current_bytes + input_bytes > budget_bytes:
            raise ValueError('measured backup budget would be exceeded; nothing pruned')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        stage = root / ('.incomplete-' + uuid.uuid4().hex)
        stage.mkdir(mode=0o700)
        archive = stage / 'state.tar.gz'
        with tarfile.open(archive, 'w:gz') as tar:
            for directory in manifest['directories']:
                item = tarfile.TarInfo(directory)
                item.type, item.mode = tarfile.DIRTYPE, 0o700
                tar.addfile(item)
            for name, row in sorted(manifest['files'].items()):
                tar.add(row['source'], arcname=name, recursive=False)
        os.chmod(archive, 0o600)
        if public_manifest(inventory(roots)) != public_manifest(manifest):
            raise ValueError('state changed during snapshot; incomplete capture retained')
        document = {'version': VERSION, 'complete': True, 'created_at': datetime.now(timezone.utc).isoformat(),
                    'retention_managed': False, 'manifest': public_manifest(manifest),
                    'archive_sha256': sha256(archive), 'input_bytes': input_bytes,
                    'compressed_bytes': archive.stat().st_size, 'storage_bytes_before': current_bytes,
                    'budget_bytes': budget_bytes, 'provisional_budget_bytes': PROVISIONAL_BUDGET}
        (stage / 'snapshot.json').write_text(json.dumps(document, indent=2) + '\n')
        os.chmod(stage / 'snapshot.json', 0o600)
        verified_snapshot(stage)
        if budget_bytes and usage_bytes(store.policy['aggregate_root'] if store else root) > budget_bytes:
            raise ValueError('actual compressed snapshot exceeds measured budget; incomplete capture retained')
        # Durable completion marker and directory promotion on the same disk.
        for file in (archive, stage / 'snapshot.json'):
            with file.open('rb') as handle:
                os.fsync(handle.fileno())
        final = root / ('native-' + stamp + '-' + uuid.uuid4().hex[:8])
        stage.rename(final)
        directory_fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return final


def restore(snapshot, destination):
    document = verified_snapshot(snapshot)
    target = Path(destination)
    if target.exists() or target.is_symlink():
        raise ValueError('restore target must not exist; never overwrite an existing book')
    if shutil.disk_usage(target.parent).free < sum(r['size'] for r in document['manifest']['files'].values()) * 2:
        raise ValueError('insufficient restore space')
    target.mkdir(mode=0o700)
    with tarfile.open(Path(snapshot) / 'state.tar.gz', 'r:gz') as tar:
        tar.extractall(target, filter='data')
    actual = inventory({'restored': target})
    expected = document['manifest']['files']
    actual_files = {k.removeprefix('restored/'): v for k, v in actual['files'].items()}
    if set(actual_files) != set(expected) or any(actual_files[n]['sha256'] != r['sha256'] for n, r in expected.items()):
        raise ValueError('restored content mismatch; target retained for investigation')
    return document


def retention_preview(root, book_root=None, keep_daily=7):
    """Describe future candidates only. No unlink/rmtree/expiration operation."""
    snapshots = []
    for folder in sorted(Path(root).glob('native-*'), reverse=True):
        try:
            doc = verified_snapshot(folder)
            snapshots.append({'path': str(folder), 'date': doc['created_at'][:10], 'bytes': usage_bytes(folder)})
        except (ValueError, OSError, KeyError, json.JSONDecodeError):
            continue
    keep, candidates, dates = [], [], set()
    for row in snapshots:
        if row['date'] not in dates and len(dates) < keep_daily:
            keep.append(row['path'])
            dates.add(row['date'])
        else:
            candidates.append(row['path'])
    books, newest = [], {}
    if book_root and Path(book_root).is_dir():
        books = sorted((p for p in Path(book_root).iterdir() if p.is_dir() and not p.is_symlink()),
                       key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for folder in books:
            for desk in folder.iterdir():
                if desk.is_dir() and not desk.is_symlink() and desk.name != '_shared':
                    newest.setdefault(desk.name, str(folder))
    book_keep = set(str(p) for p in books[:10]) | set(newest.values())
    return {'preview_only': True, 'daily_keep': keep, 'daily_candidates': candidates,
            'book_keep': sorted(book_keep), 'book_effective_count': len(book_keep),
            'book_candidates': [str(p) for p in books if str(p) not in book_keep],
            'total_storage_bytes': usage_bytes(root), 'provisional_budget_bytes': PROVISIONAL_BUDGET,
            'note': 'Legacy archives are preserved. No expiration is authorized or performed.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    make = sub.add_parser('create')
    make.add_argument('--app-root', type=Path, required=True)
    make.add_argument('--backup-root', type=Path, required=True)
    make.add_argument('--control-root', type=Path, required=True)
    make.add_argument('--source-package', type=Path, required=True)
    make.add_argument('--config-bundle', type=Path, required=True)
    make.add_argument('--runtime-config', type=Path, required=True)
    make.add_argument('--synthetic', action='store_true')
    make.add_argument('--budget-bytes', type=int, default=0)
    check = sub.add_parser('verify')
    check.add_argument('snapshot', type=Path)
    unpack = sub.add_parser('restore')
    unpack.add_argument('snapshot', type=Path)
    unpack.add_argument('destination', type=Path)
    preview = sub.add_parser('retention-preview')
    preview.add_argument('backup_root', type=Path)
    preview.add_argument('--book-root', type=Path)
    args = parser.parse_args()
    if args.command == 'create':
        roots = {'data': args.app_root / 'data', 'cron/logs': args.app_root / 'cron/logs',
                 'recovery/BUILD-MANIFEST.json': args.app_root / 'BUILD-MANIFEST.json',
                 'recovery/source-package.tar.gz': args.source_package,
                 'recovery/runtime.env': args.runtime_config, 'recovery/config': args.config_bundle}
        print(create(roots, args.backup_root, args.control_root, synthetic=args.synthetic, budget_bytes=args.budget_bytes))
    elif args.command == 'verify':
        doc = verified_snapshot(args.snapshot)
        print(json.dumps({'verified': True, 'files': len(doc['manifest']['files']), 'input_bytes': doc['input_bytes']}))
    elif args.command == 'restore':
        doc = restore(args.snapshot, args.destination)
        print(json.dumps({'restored': True, 'files': len(doc['manifest']['files'])}))
    else:
        print(json.dumps(retention_preview(args.backup_root, args.book_root), indent=2))


if __name__ == '__main__':
    main()
