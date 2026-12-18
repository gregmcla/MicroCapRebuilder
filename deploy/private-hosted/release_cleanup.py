"""Remove what one successful release leaves behind on the server.

Each deploy restores its fresh backup into /var/lib/mcr-deploy-vNN-rM/restore to
prove the backup works, and nothing reads that copy again (rollback doesn't).
Its test harness leaves a RAM-backed work folder mounted. Kept, they cost about
900 MB of disk and up to 256 MB of memory per release.

Run as root, after a deploy succeeds: release_cleanup.py v72 --apply
Without --apply it only reports. It touches the named release and nothing else,
and never a backup, a report, desk data or a release folder.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

STATE_ROOT = Path('/var/lib')
CURRENT = Path('/opt/mcr/current')
VERSION = re.compile(r'^v[0-9]+$')


def mount_points():
    out = subprocess.run(['findmnt', '-rn', '-o', 'TARGET'], check=True, text=True, capture_output=True).stdout
    return set(out.split('\n')) - {''}


def deploy_running():
    out = subprocess.run(['systemctl', 'list-units', 'mcr-deploy-*', 'mcr-rollback-*', '--no-legend', '--plain',
                          '--state=active,activating,deactivating'], check=True, text=True, capture_output=True).stdout
    return bool(out.strip())


def succeeded(folder):
    try:
        return json.loads((folder / 'live.json').read_text()).get('ok') is True
    except (OSError, ValueError):
        return False


def plan(version, state_root=STATE_ROOT, current=CURRENT, mounts=None):
    """The (restore copies, mounted work folders) this release may drop. Raises if it isn't safe."""
    if not VERSION.match(version):
        raise ValueError(f'not a release version: {version!r}')
    if not Path(os.path.realpath(current)).name.startswith(version + '-'):
        raise ValueError(f'{version} is not the live release')
    mounts = mount_points() if mounts is None else mounts
    runs = [p for p in sorted(Path(state_root).glob(f'mcr-deploy-{version}-r*')) if p.is_dir() and not p.is_symlink()]
    if not any(succeeded(p) for p in runs):
        raise ValueError(f'{version} has no successful deploy record')
    restores = [p / 'restore' for p in runs
                if succeeded(p) and (p / 'restore').is_dir() and not (p / 'restore').is_symlink()]
    for path in restores:
        if any(m == str(path) or m.startswith(f'{path}/') for m in mounts):
            raise ValueError(f'something is mounted under {path}')
    work = Path(state_root) / f'mcr-{version}-linux' / 'work'
    return restores, [work] if str(work) in mounts else []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('version')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    try:
        if deploy_running():
            raise ValueError('a deploy or rollback is running')
        restores, works = plan(args.version)
        before = shutil.disk_usage(STATE_ROOT).free
        for path in restores:
            print(('deleting ' if args.apply else 'would delete ') + str(path))
            if args.apply:
                shutil.rmtree(path)
        for path in works:
            print(('unmounting ' if args.apply else 'would unmount ') + str(path))
            if args.apply:
                subprocess.run(['umount', str(path)], check=True)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'cleanup stopped: {exc}', file=sys.stderr)
        return 1
    free = shutil.disk_usage(STATE_ROOT).free
    print(f'disk free {before / 1024**3:.1f} -> {free / 1024**3:.1f} GiB')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
