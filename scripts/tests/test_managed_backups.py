"""New synthetic enrollment only. Never touches or adopts existing backups."""
import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import managed_backups as managed
from book_backup_broker import create_book


@pytest.fixture
def store(tmp_path):
    (tmp_path / '.synthetic-mcr').touch()
    managed.enroll(tmp_path / 'new-managed', tmp_path / 'authority/policy.json', 'synthetic-instance', synthetic=True)
    return managed.Store(tmp_path / 'authority/policy.json')


@pytest.fixture
def roomy_disk(monkeypatch):
    # The broker refuses a capture with under 10 GiB free. Sandboxed tmp
    # filesystems (the Linux release harness) have less, so tests that are
    # not about disk pressure must not depend on the host's free space.
    import shutil
    from types import SimpleNamespace
    monkeypatch.setattr(shutil, 'disk_usage', lambda _: SimpleNamespace(free=64 * 1024**3))


def produce(store, kind='books', desks=('desk',), created=None, capture=None):
    stage = store.root / kind / ('.new-' + uuid.uuid4().hex)
    stage.mkdir()
    (stage / 'durable.json').write_text('{"synthetic":true}')
    path = store.complete(stage, kind, desks, capture_id=capture)
    if created:
        row = store.receipt(path)
        row['created_at'] = created.isoformat()
        row['day_et'] = created.astimezone(managed.ET).date().isoformat()
        managed.write_json(path / 'receipt.json', managed.sealed(row, store.key), 0o640)
    return path


def fresh(store):
    return produce(store, 'native', capture='capture-now')


def test_enrollment_refuses_existing_namespace_and_keeps_legacy(tmp_path):
    old = tmp_path / 'existing'
    old.mkdir()
    (old / 'unique').write_text('never expire')
    (tmp_path / '.synthetic-mcr').touch()
    with pytest.raises(ValueError, match='NEW'):
        managed.enroll(old, tmp_path / 'authority/policy.json', 'synthetic', synthetic=True)
    assert (old / 'unique').read_text() == 'never expire'


def test_no_witness_dependency_and_only_new_managed_candidates_rotate(store):
    legacy = store.root.parent / 'legacy-archive'
    legacy.mkdir()
    (legacy / 'only-old-copy').write_text('preserve')
    old_books = store.root.parent / 'books'
    old_books.mkdir()
    (old_books / 'history').write_text('preserve')
    now = datetime.now(timezone.utc)
    books = [produce(store, created=now - timedelta(minutes=40-i)) for i in range(15)]
    guard = fresh(store)
    with store.lock():
        result = store.rotate(guard, 'capture-now', fenced=True)
    assert result['expired'] == 5
    assert sum(p.exists() for p in books) == 10
    assert guard.exists()
    assert (legacy / 'only-old-copy').read_text() == 'preserve'
    assert (old_books / 'history').read_text() == 'preserve'


def test_book_floor_is_union_including_retired_unregistered_history(store):
    now = datetime.now(timezone.utc)
    books = [produce(store, desks=(f'desk-{i}',), created=now-timedelta(minutes=30-i)) for i in range(15)]
    guard = fresh(store)
    with store.lock():
        result = store.rotate(guard, 'capture-now', fenced=True)
    assert result['expired'] == 0 and all(p.exists() for p in books)


def test_native_floor_uses_eastern_day_and_preserves_fresh_guard(store):
    # UTC midnight can still belong to previous ET date.
    now = datetime.now(timezone.utc)
    old = [produce(store, 'native', created=now-timedelta(days=12-i), capture='older') for i in range(12)]
    guard = fresh(store)
    with store.lock():
        result = store.rotate(guard, 'capture-now', fenced=True)
    assert result['expired'] == 6
    assert sum(p.exists() for p in old) == 6 and guard.exists()
    january = datetime(2026, 1, 2, 2, tzinfo=timezone.utc)
    record = produce(store, 'books', created=january)
    assert store.receipt(record)['day_et'] == '2026-01-01'


@pytest.mark.parametrize('fault', ['missing', 'tamper', 'extra', 'symlink', 'hardlink'])
def test_unknown_or_changed_record_aborts_all_expiration(store, fault):
    books = [produce(store) for _ in range(11)]
    changed = books[0]
    if fault == 'missing':
        (changed / 'receipt.json').rename(changed / 'unclassified.json')
    elif fault == 'tamper':
        (changed / 'durable.json').write_text('changed')
    elif fault == 'extra':
        (changed / 'unknown').write_text('sole history')
    elif fault == 'symlink':
        (changed / 'escape').symlink_to(store.root.parent)
    else:
        os.link(changed / 'durable.json', changed / 'hardlink')
    guard = fresh(store)
    with store.lock(), pytest.raises(ValueError):
        store.rotate(guard, 'capture-now', fenced=True)
    assert all(p.exists() for p in books)


def test_wrong_transaction_fence_or_old_guard_cannot_rotate(store):
    book = produce(store)
    guard = fresh(store)
    with store.lock():
        with pytest.raises(ValueError, match='fence'):
            store.rotate(guard, 'capture-now', fenced=False)
        with pytest.raises(ValueError, match='capture transaction'):
            store.rotate(guard, 'wrong', fenced=True)
    assert book.exists()


@pytest.mark.parametrize('boundary', ['journaled', 'quarantined', 'removed'])
def test_crash_recovery_uses_exact_journal_identity(store, monkeypatch, boundary):
    now = datetime.now(timezone.utc)
    books = [produce(store, created=now-timedelta(minutes=40-i)) for i in range(11)]
    guard = fresh(store)
    hit = []
    def crash(where):
        if where == boundary and not hit:
            hit.append(1)
            raise RuntimeError('synthetic crash')
    monkeypatch.setattr(managed, 'step', crash)
    with store.lock(), pytest.raises(RuntimeError, match='crash'):
        store.rotate(guard, 'capture-now', fenced=True)
    monkeypatch.setattr(managed, 'step', lambda name: None)
    newer = fresh(store)
    with store.lock():
        store.rotate(newer, 'capture-now', fenced=True)
    assert sum(p.exists() for p in books) == 10
    assert guard.exists() and newer.exists()
    assert not (store.root / 'journals/pending.json').exists()


def test_added_quarantine_content_after_crash_is_protected(store, monkeypatch):
    for _ in range(11): produce(store)
    guard = fresh(store)
    monkeypatch.setattr(managed, 'step', lambda name: (_ for _ in ()).throw(RuntimeError('crash')) if name == 'quarantined' else None)
    with store.lock(), pytest.raises(RuntimeError):store.rotate(guard, 'capture-now', fenced=True)
    quarantine = next((store.root / 'quarantine').iterdir())
    (quarantine / 'unique-later-history').write_text('preserve')
    monkeypatch.setattr(managed, 'step', lambda name: None)
    with store.lock(), pytest.raises(ValueError, match='unexpected'):
        store.rotate(fresh(store), 'capture-now', fenced=True)
    assert (quarantine / 'unique-later-history').exists()


def test_retention_lock_serializes_producers(store):
    entered, release, second = threading.Event(), threading.Event(), threading.Event()
    def one():
        with store.lock():
            entered.set(); release.wait(5)
    def two():
        with store.lock():second.set()
    first=threading.Thread(target=one); first.start(); assert entered.wait(5)
    follower=threading.Thread(target=two); follower.start()
    try:assert not second.wait(.05)
    finally:release.set(); first.join(5); follower.join(5)
    assert second.is_set()


@pytest.mark.usefixtures('roomy_disk')
def test_book_producer_only_copies_current_fixed_books_and_seals(store, tmp_path):
    data=tmp_path/'runtime'; desk=data/'portfolios/desk'; desk.mkdir(parents=True)
    (data/'portfolios.json').write_text('{"portfolios":{"desk":{}}}')
    (desk/'positions.csv').write_text('ticker,shares\n')
    (desk/'transactions.csv').write_text('date,ticker,action\n')
    with store.lock():
        result=create_book(store,data,('positions.csv','transactions.csv'),('portfolios.json',),'desk')
    assert store.receipt(result)['desks']==['desk']
    assert (result/'desk/positions.csv').read_text()=='ticker,shares\n'
    with store.lock(), pytest.raises(ValueError,match='registered'):
        create_book(store,data,('positions.csv',),(), '../legacy')


def test_book_cap_and_pressure_preserve_completed_copies(store,tmp_path,monkeypatch):
    data=tmp_path/'runtime'; desk=data/'portfolios/desk'; desk.mkdir(parents=True)
    (data/'portfolios.json').write_text('{"portfolios":{"desk":{}}}')
    for name in ('positions.csv','transactions.csv'):(desk/name).write_text('synthetic')
    record=produce(store)
    monkeypatch.setattr(shutil:=__import__('shutil'),'disk_usage',lambda path:type('Disk',(),{'free':0})())
    with store.lock(),pytest.raises(ValueError,match='headroom'):
        create_book(store,data,('positions.csv','transactions.csv'),(), 'desk')
    assert record.exists()



def test_crash_resume_refuses_a_lost_or_corrupt_protected_desk_floor(store, monkeypatch):
    now=datetime.now(timezone.utc)
    old=produce(store,desks=('retired-desk',),created=now-timedelta(minutes=90))
    newer=produce(store,desks=('retired-desk',),created=now-timedelta(minutes=80))
    for i in range(10):produce(store,desks=('ordinary',),created=now-timedelta(minutes=20-i))
    guard=fresh(store)
    monkeypatch.setattr(managed,'step',lambda where: (_ for _ in ()).throw(RuntimeError('crash')) if where=='journaled' else None)
    with store.lock(),pytest.raises(RuntimeError):store.rotate(guard,'capture-now',fenced=True)
    (newer/'durable.json').write_text('corrupted protected newer floor')
    monkeypatch.setattr(managed,'step',lambda where:None)
    with store.lock(),pytest.raises(ValueError):store.rotate(fresh(store),'capture-now',fenced=True)
    assert old.exists() and (old/'durable.json').read_text()=='{"synthetic":true}'


@pytest.mark.parametrize('fault', ['source-symlink', 'ancestor-symlink', 'earlier-source-update'])
def test_privileged_copy_refuses_interleaved_changes_without_reading_link_targets(store, tmp_path, monkeypatch, fault):
    import book_backup_broker as broker
    data=tmp_path/'runtime'; desk=data/'portfolios/desk'; desk.mkdir(parents=True)
    (data/'portfolios.json').write_text('{"portfolios":{"desk":{}}}')
    (desk/'positions.csv').write_text('initial positions')
    (desk/'transactions.csv').write_text('initial transactions')
    secret=tmp_path/'privileged-secret'; secret.write_text('MUST NEVER COPY SECRET')
    original=broker.copy_file
    calls=[]
    def interleave(root_fd, source, target, expected):
        calls.append(source)
        if len(calls)==2:
            if fault=='source-symlink':
                (desk/'transactions.csv').rename(desk/'transactions-original.csv')
                (desk/'transactions.csv').symlink_to(secret)
            elif fault=='ancestor-symlink':
                desk.rename(data/'portfolios/original-desk')
                desk.symlink_to(tmp_path, target_is_directory=True)
            else:
                (desk/'positions.csv').write_text('changed after its copy')
        original(root_fd, source, target, expected)
    monkeypatch.setattr(broker,'copy_file',interleave)
    with store.lock(),pytest.raises((OSError,ValueError)):
        broker.create_book(store,data,('positions.csv','transactions.csv'),(), 'desk')
    assert not list((store.root/'books').glob('*/receipt.json'))
    assert not list((store.root/'books').glob('.incomplete-*'))
    for copied in store.root.rglob('*'):  # books/ and the preserved failed stage
        if copied.is_file():
            assert 'MUST NEVER COPY SECRET' not in copied.read_text()
            assert copied.stat().st_mode & 0o777 == 0o600



def _runtime_desk(tmp_path):
    data=tmp_path/'runtime'; desk=data/'portfolios/desk'; desk.mkdir(parents=True)
    (data/'portfolios.json').write_text('{"portfolios":{"desk":{}}}')
    (desk/'positions.csv').write_text('initial positions')
    (desk/'transactions.csv').write_text('initial transactions')
    return data, desk


def _commit_races_copy(monkeypatch, desk):
    """The 2026-10-25 shape: a book write lands between manifest and copy."""
    import book_backup_broker as broker
    original=broker.copy_file
    calls=[]
    def racing(root_fd, source, target, expected):
        calls.append(source)
        if len(calls)==2:
            (desk/'transactions.csv').write_text('commit write raced the copy')
        original(root_fd, source, target, expected)
    monkeypatch.setattr(broker,'copy_file',racing)
    return original


def _hostctl(monkeypatch):
    import importlib.util
    deploy=Path(__file__).resolve().parents[2]/'deploy/private-hosted'
    monkeypatch.syspath_prepend(str(deploy))
    path=deploy/'hostctl.py'
    spec=importlib.util.spec_from_file_location('failed_capture_hostctl', path)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


@pytest.mark.usefixtures('roomy_disk')
def test_failed_capture_leaves_no_stage_and_records_and_health_stay_green(store, tmp_path, monkeypatch):
    import stat
    from types import SimpleNamespace
    import book_backup_broker as broker
    data, desk = _runtime_desk(tmp_path)
    native = fresh(store)
    original = _commit_races_copy(monkeypatch, desk)
    with store.lock(), pytest.raises(ValueError, match='changed before copy'):
        broker.create_book(store, data, ('positions.csv','transactions.csv'), (), 'desk')

    assert not list((store.root/'books').glob('.incomplete-*'))
    with store.lock():
        assert [row['path'] for row in store.records()] == [str(native)]
        store.preflight()

    # The broker's OWN stage is preserved, never deleted, in a root-only area
    # outside the classified books/ namespace, with a sealed failure record.
    failed = store.root/'failed'
    assert stat.S_IMODE(failed.stat().st_mode) == 0o700
    [preserved] = [p for p in failed.iterdir() if p.is_dir()]
    assert (preserved/'desk/positions.csv').read_text() == 'initial positions'
    record = managed.unseal(json.loads((failed/(preserved.name + '.json')).read_text()), store.key)
    assert record['error'] == 'book source changed before copy'
    assert record['desks'] == ['desk'] and record['kind'] == 'books'
    assert (record['enrollment'], record['instance']) == (store.policy['enrollment'], store.policy['instance'])
    assert set(record['inventory']['files']) == {'desk/positions.csv'}

    m = _hostctl(monkeypatch)
    # status() reports the host's arm/fence state from /run/mcr; keep the
    # test off the real control dir (the release harness denies it).
    monkeypatch.setattr(m, 'control_dir', lambda: tmp_path/'run')
    monkeypatch.setattr(managed, 'configured_store', lambda: store)
    monkeypatch.setattr(m.shutil, 'disk_usage', lambda _: SimpleNamespace(free=64*1024**3))
    monkeypatch.setattr(m, 'usage_bytes', lambda _: 1024**2)
    monkeypatch.setenv('MCR_BACKUP_BUDGET_BYTES', '0')
    monkeypatch.setenv('MCR_BACKUP_MAX_AGE_HOURS', '24')
    report = m.status(tmp_path/'backups')
    assert report['invalid_snapshots'] == []
    assert not (report['backup_overdue'] or report['disk_warning'] or report['budget_warning'] or report['count_cap_reached'])
    assert report['failed_book_captures'] == [preserved.name]

    # Once the writes settle, the next capture seals normally.
    monkeypatch.setattr(broker, 'copy_file', original)
    with store.lock():
        sealed = broker.create_book(store, data, ('positions.csv','transactions.csv'), (), 'desk')
        assert {row['path'] for row in store.records()} == {str(native), str(sealed)}


@pytest.mark.usefixtures('roomy_disk')
def test_failed_capture_area_cap_stops_before_staging(store, tmp_path, monkeypatch):
    import book_backup_broker as broker
    data, desk = _runtime_desk(tmp_path)
    for _ in range(broker.FAILED_CAPTURE_CAP):
        (desk/'transactions.csv').write_text('initial transactions')
        _commit_races_copy(monkeypatch, desk)
        with store.lock(), pytest.raises(ValueError, match='changed before copy'):
            broker.create_book(store, data, ('positions.csv','transactions.csv'), (), 'desk')
    preserved = sorted((store.root/'failed').iterdir())
    with store.lock(), pytest.raises(ValueError, match='operator review'):
        broker.create_book(store, data, ('positions.csv','transactions.csv'), (), 'desk')
    assert sorted((store.root/'failed').iterdir()) == preserved
    assert not list((store.root/'books').iterdir())
    with store.lock():
        assert store.records() == []


@pytest.mark.usefixtures('roomy_disk')
def test_unpreservable_failed_stage_stays_in_store_and_fails_closed(store, tmp_path, monkeypatch):
    import book_backup_broker as broker
    data, desk = _runtime_desk(tmp_path)
    _commit_races_copy(monkeypatch, desk)
    def refuse(store):
        raise PermissionError('failed-capture area not root-only')
    monkeypatch.setattr(broker, 'failed_area', refuse)
    with store.lock(), pytest.raises(ValueError, match='changed before copy.*left in store'):
        broker.create_book(store, data, ('positions.csv','transactions.csv'), (), 'desk')
    [stage] = (store.root/'books').glob('.incomplete-*')
    assert (stage/'desk/positions.csv').read_text() == 'initial positions'
    with store.lock(), pytest.raises(ValueError, match='unclassified/incomplete'):
        store.records()


def test_unknown_books_entry_still_fails_records_closed(store):
    unknown = store.root/'books'/'.incomplete-not-ours'
    unknown.mkdir(); (unknown/'evidence').write_text('preserve')
    with store.lock(), pytest.raises(ValueError, match='unclassified/incomplete'):
        store.records()
    assert (unknown/'evidence').read_text() == 'preserve'

def test_preflight_preserves_unknown_managed_and_quarantine_content(store):
    unknown=store.root/'quarantine/unclassified'; unknown.mkdir(); (unknown/'unique').write_text('preserve')
    with store.lock(),pytest.raises(ValueError):store.preflight()
    assert (unknown/'unique').read_text()=='preserve'


def test_broker_rejects_unapproved_peer_and_caller_paths_before_production(store, tmp_path, monkeypatch):
    import book_backup_broker as broker
    import hosted_runtime
    import struct
    monkeypatch.setattr(broker.socket,'SO_PEERCRED',17,raising=False)
    monkeypatch.setattr(hosted_runtime,'service_authorized',lambda unit:True)
    class Connection:
        def getsockopt(self,*args):return struct.pack('3i',1,999,999)
        def recv(self,*args):pytest.fail('unauthorized peer must not be read')
    with pytest.raises(PermissionError,match='peer'):broker.serve_connection(Connection(),store,tmp_path,123)
    class BadRequest(Connection):
        def getsockopt(self,*args):return struct.pack('3i',1,123,123)
        def settimeout(self,*args):pass
        def recv(self,*args):return b'{"portfolio_id":"desk","path":"/secret"}\n'
    with pytest.raises(ValueError,match='caller paths'):broker.serve_connection(BadRequest(),store,tmp_path,123)
    monkeypatch.setattr(hosted_runtime,'service_authorized',lambda unit:False)
    with pytest.raises(PermissionError,match='approval'):broker.serve_connection(Connection(),store,tmp_path,123)
