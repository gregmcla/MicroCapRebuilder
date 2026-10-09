"""Root-only read-only health assessment; writes only its own diagnostic receipt."""
import json
import os
from pathlib import Path
import stat
import time
import uuid

import canonical_email_monitor as monitor

STATE = Path('/var/lib/mcr-health')


def write_receipt(doc):
    for p in [STATE,*STATE.parents]:
        st=p.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise ValueError('unprotected health receipt directory')
    if STATE.stat().st_mode & 0o077:
        raise ValueError('health state must be root-only')
    path=STATE/('status-'+uuid.uuid4().hex+'.json')
    blob=(json.dumps(doc,sort_keys=True)+'\n').encode()
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        while blob:
            n=os.write(fd,blob)
            if n <= 0:raise OSError('incomplete health receipt')
            blob=blob[n:]
        os.fsync(fd)
    finally:os.close(fd)
    os.replace(path,STATE/'status.json')
    fd=os.open(STATE,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def main():
    if os.geteuid()!=0:
        print('{"ok":false,"error":"root required"}');return 1
    expected={};report=None;maintenance=False;healthy=False
    try:
        expected=monitor.expectations()
        expected,values,app,maintenance=monitor.contained()
        info=os.statvfs('/')
        if info.f_bavail*info.f_frsize<expected['min_free_bytes']:
            raise ValueError('disk reserve insufficient')
        if not maintenance:
            report=monitor.read_status(values,app)
            monitor.validate_status(report,expected)
        healthy=True
    except Exception:
        healthy=False  # No exception text/credential/path content emitted.
    try:
        doc={'version':1,'boot_id':monitor.protected_text(monitor.BOOT_ID).strip(),
             'manifest_sha256':expected.get('manifest_sha256'),
             'runtime_sha256':expected.get('runtime_sha256'),
             'monotonic':time.monotonic(),'healthy':healthy,'maintenance':maintenance,'report':report}
        write_receipt(doc)
    except Exception:
        print('{"ok":false,"error":"health receipt unavailable"}');return 1
    print(json.dumps({'ok':healthy,'maintenance':maintenance}))
    return 0 if healthy else 1


if __name__=='__main__':raise SystemExit(main())
