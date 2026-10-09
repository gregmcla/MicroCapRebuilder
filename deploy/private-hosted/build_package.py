#!/usr/bin/env python3
"""Build a deterministic allowlisted code/frontend artifact; never include data."""
import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_PREFIXES = ['api', 'scripts', 'dashboard/src', 'dashboard/public', 'dashboard/dist', 'deploy/private-hosted']
FIXED_PATHS = ['cron/scan.sh', 'cron/update.sh', 'cron/ingest.sh', 'cron/lockdir.sh', 'mcr', 'requirements.txt', 'dashboard/package.json', 'dashboard/package-lock.json',
               'dashboard/index.html', 'dashboard/vite.config.ts', 'dashboard/tsconfig.json',
               'dashboard/tsconfig.app.json', 'dashboard/tsconfig.node.json']


def packaged_path(name):
    rel = Path(name)
    if name in FIXED_PATHS:
        return True
    if not any(name.startswith(prefix + '/') for prefix in SOURCE_PREFIXES):
        return False
    if any(part in {'__pycache__', 'tests', 'archive', 'node_modules', '.pytest_cache'} for part in rel.parts):
        return False
    if rel.name.startswith('.env') or rel.name.endswith('.env') or rel.suffix in {'.pyc', '.pkl', '.sqlite', '.csv', '.jsonl', '.log'}:
        return False
    return ('.test.' not in rel.name and '.spec.' not in rel.name
            and rel.name not in {'BUILD-MANIFEST.json', 'source-package.tar.gz'})


def source_paths(root):
    files = []
    for prefix in SOURCE_PREFIXES:
        folder = root / prefix
        if folder.is_symlink():
            raise ValueError(f'symlink in source artifact: {prefix}')
        if not folder.is_dir():
            continue
        for file in folder.rglob('*'):
            rel = file.relative_to(root)
            if file.is_symlink():
                raise ValueError(f'symlink in source artifact: {rel}')
            if not file.is_file():
                continue
            if not packaged_path(rel.as_posix()):
                continue
            files.append(file)
    for rel in FIXED_PATHS:
        if (root / rel).is_symlink():
            raise ValueError(f'symlink in source artifact: {rel}')
        if (root / rel).is_file():
            files.append(root / rel)
    return sorted(set(files))


def source_provenance(root, contents, expected_commit=None):
    """Bind the actual Git commit and packaged source bytes, never old labels."""
    try:
        git_root = subprocess.check_output(
            ['git', 'rev-parse', '--show-toplevel'], cwd=root, text=True,
            stderr=subprocess.PIPE, timeout=10).strip()
        if Path(git_root).resolve() != root:
            raise ValueError('build root must be the Git checkout root')
        commit = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=root, text=True,
            stderr=subprocess.PIPE, timeout=10).strip()
        tree = subprocess.check_output(
            ['git', 'ls-tree', '-r', '-z', '--full-tree', commit],
            cwd=root, stderr=subprocess.PIPE, timeout=10)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError('build requires a Git checkout with a commit') from exc
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
        raise ValueError('invalid source commit')
    if expected_commit is not None and commit != expected_commit:
        raise ValueError('source commit differs from approved commit')
    committed = {}
    for entry in tree.split(b'\0'):
        if not entry:
            continue
        metadata, name = entry.split(b'\t', 1)
        mode, kind, object_id = metadata.split()
        if kind == b'blob':
            committed[name.decode()] = (mode, object_id.decode())
    missing = sorted(name for name in committed if packaged_path(name)
                     and not name.startswith('dashboard/dist/') and name not in contents)
    if missing:
        raise ValueError('missing committed packaged source: ' + ', '.join(missing))
    overlays = {}
    for name, blob in contents.items():
        if name.startswith('dashboard/dist/'):
            continue  # Generated frontend bytes remain hashed in manifest.files.
        prior = committed.get(name)
        if prior is None:
            overlays[name] = hashlib.sha256(blob).hexdigest()
            continue
        old_blob = subprocess.check_output(
            ['git', 'cat-file', 'blob', prior[1]], cwd=root, timeout=10)
        if blob != old_blob:
            overlays[name] = hashlib.sha256(blob).hexdigest()
    return commit, overlays


def build(root, output, expected_commit=None):
    root, output = Path(root).resolve(), Path(output).absolute()
    if output.exists():
        raise ValueError('artifact destination already exists; preserve it')
    if output.is_relative_to(root):
        raise ValueError('artifact output must be outside source tree')
    if not (root / 'dashboard/dist/index.html').is_file():
        raise ValueError('production frontend must be built first')
    files = source_paths(root)
    contents = {file.relative_to(root).as_posix(): file.read_bytes() for file in files}
    for name, blob in contents.items():
        if re.search(rb'-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/=]{32,}\r?\n', blob):
            raise ValueError('private key detected in artifact input')
    commit, overlays = source_provenance(root, contents, expected_commit)
    manifest = {'format': 1, 'base_commit': commit, 'source_overlays': overlays,
                'files': {name: hashlib.sha256(blob).hexdigest() for name, blob in contents.items()},
                'runtime': {'os': 'Ubuntu 24.04', 'python': '3.12', 'node_build': '22.12+', 'api_workers': 1},
                'exclusions': ['data', 'secrets', '.git', '.venv', 'tests', 'node_modules', 'logs', 'archives']}
    contents['BUILD-MANIFEST.json'] = (json.dumps(manifest, indent=2, sort_keys=True)+'\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as target:
        with gzip.GzipFile(fileobj=target, mode='wb', filename='', mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w') as tar:
                for name, blob in sorted(contents.items()):
                    header = tarfile.TarInfo(name)
                    header.size = len(blob)
                    header.mode = 0o755 if name == 'mcr' or name.endswith('.sh') else 0o644
                    header.mtime = 0
                    tar.addfile(header, io.BytesIO(blob))
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix + '.sha256').write_text(f'{digest}  {output.name}\n')
    output.with_suffix(output.suffix + '.manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n')
    return {'artifact': str(output), 'sha256': digest, 'files': len(contents), 'bytes': output.stat().st_size}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expected-commit', help='Exact approved Git commit; refuse branch drift')
    args = parser.parse_args()
    print(json.dumps(build(ROOT, args.output, args.expected_commit), indent=2))
