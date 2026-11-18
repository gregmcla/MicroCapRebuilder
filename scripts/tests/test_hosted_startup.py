"""Synthetic root-approval protocol; no services or provider calls are made."""
import json
import pytest
import hosted_startup as boot


@pytest.fixture
def canonical_empty_desk(tmp_path, monkeypatch):
    """Real state-loader fixture; directory autouse isolates cache/ScoreStore."""
    import socket
    import pandas as pd
    from schema import POSITION_COLUMNS, DAILY_SNAPSHOT_COLUMNS
    data = tmp_path / 'canonical-fixture'
    desk = data / 'portfolios' / 'empty-retired'
    desk.mkdir(parents=True)
    (data / 'portfolios.json').write_text(json.dumps({'default_portfolio': None,
        'portfolios': {'empty-retired': {'id': 'empty-retired', 'name': 'Fixture',
            'universe': 'microcap', 'starting_capital': 1000, 'status': 'retired'}}}))
    (desk / 'config.json').write_text(json.dumps({'starting_capital': 1000}))
    pd.DataFrame(columns=POSITION_COLUMNS).to_csv(desk / 'positions.csv', index=False)
    pd.DataFrame([{'date': '2026-10-01', 'cash': 1000, 'positions_value': 0,
        'total_equity': 1000, 'day_pnl': 0, 'day_pnl_pct': 0,
        'benchmark_value': 100}], columns=DAILY_SNAPSHOT_COLUMNS).to_csv(
            desk / 'daily_snapshots.csv', index=False)
    monkeypatch.setattr(socket.socket, 'connect', lambda *a, **k: pytest.fail('startup attempted network'))
    return data, desk


def test_empty_retired_desk_without_first_transaction_is_read_only(canonical_empty_desk):
    data, desk = canonical_empty_desk
    before = {p.relative_to(data): (p.read_bytes(), p.stat().st_mtime_ns)
              for p in data.rglob('*') if p.is_file()}
    assert boot.check_state(data, {}) == 1
    assert not (desk / 'transactions.csv').exists()
    assert before == {p.relative_to(data): (p.read_bytes(), p.stat().st_mtime_ns)
                      for p in data.rglob('*') if p.is_file()}


@pytest.mark.parametrize('status', ['active', 'incubating', 'paused'])
def test_nonretired_missing_transaction_ledger_refuses(canonical_empty_desk, status):
    data, _ = canonical_empty_desk
    registry = json.loads((data / 'portfolios.json').read_text())
    registry['portfolios']['empty-retired']['status'] = status
    (data / 'portfolios.json').write_text(json.dumps(registry))
    with pytest.raises(ValueError, match='transaction'):
        boot.check_state(data, {})


@pytest.mark.parametrize('field,value', [
    ('cash', 900), ('positions_value', 1), ('total_equity', 900),
    ('day_pnl', 1), ('day_pnl_pct', 1), ('cash', float('nan')),
])
def test_missing_transactions_with_historical_activity_refuses(canonical_empty_desk, field, value):
    import pandas as pd
    data, desk = canonical_empty_desk
    snapshots = pd.read_csv(desk / 'daily_snapshots.csv')
    snapshots.loc[0, field] = value
    snapshots.to_csv(desk / 'daily_snapshots.csv', index=False)
    with pytest.raises(ValueError, match='transaction'):
        boot.check_state(data, {})


@pytest.mark.parametrize('name', ['config.json', 'positions.csv', 'daily_snapshots.csv'])
def test_retired_exception_needs_remaining_canonical_files(canonical_empty_desk, name):
    data, desk = canonical_empty_desk
    (desk / name).unlink()  # synthetic fixture only
    with pytest.raises(ValueError):
        boot.check_state(data, {})


@pytest.mark.parametrize('kind', ['symlink', 'directory'])
def test_nonregular_transaction_path_is_not_legitimate_absence(canonical_empty_desk, kind):
    data, desk = canonical_empty_desk
    path = desk / 'transactions.csv'
    if kind == 'symlink':
        path.symlink_to(desk / 'missing-target')
    else:
        path.mkdir()
    with pytest.raises(ValueError):
        boot.check_state(data, {})


def test_retired_missing_transaction_with_holdings_refuses(canonical_empty_desk):
    import pandas as pd
    from schema import POSITION_COLUMNS
    data, desk = canonical_empty_desk
    row = {col: 0 for col in POSITION_COLUMNS}
    row.update(ticker='FIXTURE', shares=1, market_value=10)
    pd.DataFrame([row], columns=POSITION_COLUMNS).to_csv(desk / 'positions.csv', index=False)
    with pytest.raises(ValueError):
        boot.check_state(data, {})


def test_missing_transactions_with_evaluation_history_refuses(canonical_empty_desk):
    import evaluation_ledger as ledger
    data, desk = canonical_empty_desk
    path = desk / 'evaluation' / 'ledger.jsonl'
    ledger.append_event(ledger.EventDraft(portfolio_id='empty-retired', trace_id='fixture',
        event_type=ledger.EventType.CYCLE_OPENED, source='test',
        payload={'decision_session_date': '2026-10-01', 'analyze_mode': 'test'}), path=path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match='evaluation history'):
        boot.check_state(data, {})
    assert path.read_bytes() == before


def test_present_empty_ledger_keeps_normal_active_desk_behavior(canonical_empty_desk):
    import pandas as pd
    from schema import TRANSACTION_COLUMNS
    data, desk = canonical_empty_desk
    registry = json.loads((data / 'portfolios.json').read_text())
    registry['portfolios']['empty-retired']['status'] = 'active'
    (data / 'portfolios.json').write_text(json.dumps(registry))
    pd.DataFrame(columns=TRANSACTION_COLUMNS).to_csv(desk / 'transactions.csv', index=False)
    assert boot.check_state(data, {}) == 1


def test_missing_transaction_snapshot_symlink_refuses(canonical_empty_desk):
    data, desk = canonical_empty_desk
    path = desk / 'daily_snapshots.csv'
    target = desk / 'synthetic-snapshot-target'
    path.rename(target)
    path.symlink_to(target)
    with pytest.raises(ValueError):
        boot.check_state(data, {})


@pytest.mark.parametrize('kind', ['empty', 'later-activity', 'infinite', 'malformed'])
def test_retired_exception_requires_all_snapshot_rows_to_be_idle(canonical_empty_desk, kind):
    import pandas as pd
    data, desk = canonical_empty_desk
    path = desk / 'daily_snapshots.csv'
    snapshots = pd.read_csv(path)
    if kind == 'empty':
        snapshots = snapshots.iloc[:0]
    elif kind == 'later-activity':
        later = snapshots.iloc[0].copy()
        later['date'] = '2026-10-02'
        later['positions_value'] = 10
        snapshots = pd.concat([snapshots, pd.DataFrame([later])], ignore_index=True)
    elif kind == 'infinite':
        snapshots['cash'] = snapshots['cash'].astype(float)
        snapshots.loc[0, 'cash'] = float('inf')
    else:
        snapshots['cash'] = ['invalid-fixture-cash']
    snapshots.to_csv(path, index=False)
    with pytest.raises(ValueError):
        boot.check_state(data, {})


@pytest.fixture
def setup(tmp_path):
    app=tmp_path/'release'; app.mkdir()
    (app/'code.py').write_text('synthetic')
    (app/'BUILD-MANIFEST.json').write_text(json.dumps({'files': {'code.py':boot.sha(app/'code.py')}}))
    runtime=tmp_path/'runtime.env'; runtime.write_text('MCR_PRIVATE_HOSTED=1')
    instance=tmp_path/'instance-id'; instance.write_text('single-authoritative-host')
    controls=tmp_path/'controls'; controls.mkdir()
    data=tmp_path/'data'; data.mkdir()
    approval=tmp_path/'activation.json'; approval.write_text(json.dumps({'version':1,'authorized':True,'profile':'canonical',
        'instance_id':instance.read_text(),'manifest_sha256':boot.sha(app/'BUILD-MANIFEST.json'),'runtime_sha256':boot.sha(runtime),
        'services':['mcr-api.service','mcr-scan.timer','mcr-backup.timer'],'recovery_acknowledgements':{}}))
    calls=[]
    args=dict(approval_file=approval,app_root=app,data_root=data,runtime_file=runtime,instance_file=instance,
              control_root=controls,operator_fence=tmp_path/'operator-fenced',unit_state=lambda unit:'enabled',
              start_unit=calls.append,process_check=lambda:[],state_check=lambda data,acks,history:3,disk_free=30*1024**3)
    return args,calls


def test_ordinary_reboots_resume_only_approved_enabled_services(setup):
    args,calls=setup
    args['unit_state']=lambda unit:'disabled' if unit=='mcr-scan.timer' else 'enabled'
    first=boot.startup(**args)
    assert first['services']==['mcr-api.service','mcr-backup.timer'] and calls==first['services']
    # An ordinary reboot removes /run authority; startup checks recreate it.
    (args['control_root']/'armed').unlink()
    calls.clear()
    second=boot.startup(**args)
    assert second['services']==first['services']
    assert not any('analyze' in call or 'execute' in call or 'retry' in call for call in calls)


@pytest.mark.parametrize('reason',['fence','identity','runtime','source','disk','state','service','retired_bot','unauthorized'])
def test_startup_failure_leaves_all_writers_blocked(setup,reason):
    args,calls=setup
    (args['control_root']/'armed').touch()
    if reason=='fence':args['operator_fence'].touch()
    elif reason=='identity':args['instance_file'].write_text('another-host')
    elif reason=='runtime':args['runtime_file'].write_text('changed')
    elif reason=='source':(args['app_root']/'code.py').write_text('changed')
    elif reason=='disk':args['disk_free']=0
    elif reason=='state':args['state_check']=lambda *a:(_ for _ in ()).throw(ValueError('unreconciled ledger'))
    else:
        doc=json.loads(args['approval_file'].read_text())
        if reason=='service':doc['services'].append('mcr-execute.service')
        elif reason=='retired_bot':doc['services'].append('mcr-bot.service')
        else:doc['authorized']=False
        args['approval_file'].write_text(json.dumps(doc))
    with pytest.raises(ValueError):boot.startup(**args)
    assert not calls and not (args['control_root']/'armed').exists()


def test_source_or_operator_fence_cannot_be_symlinked(setup,tmp_path):
    args,calls=setup
    target=tmp_path/'fence-real'; target.touch()
    args['operator_fence'].symlink_to(target)
    with pytest.raises(ValueError,match='symlink'):boot.startup(**args)
    assert not calls


def test_failed_unit_start_revokes_admission(setup):
    args,_=setup
    args['start_unit']=lambda unit:(_ for _ in ()).throw(RuntimeError('start failed'))
    with pytest.raises(RuntimeError):boot.startup(**args)
    assert not (args['control_root']/'armed').exists()


def test_persistent_fence_applies_to_runtime_admission(tmp_path,monkeypatch):
    import hosted_runtime as runtime
    controls=tmp_path/'controls'; controls.mkdir(); (controls/'armed').touch()
    monkeypatch.setenv('MCR_CONTROL_DIR',str(controls)); monkeypatch.setenv('MCR_PRIVATE_HOSTED','1')
    monkeypatch.setenv('MCR_HOSTED_PROFILE','canonical'); monkeypatch.setenv('MCR_OPERATOR_FENCE',str(tmp_path/'operator-fenced'))
    assert runtime.admission_ready()
    (tmp_path/'operator-fenced').touch()
    assert not runtime.admission_ready()
    with pytest.raises(RuntimeError):
        with runtime.writer_lease():pytest.fail('fenced writer admitted')


@pytest.mark.parametrize('stage', ['before-checks','before-arm'])
def test_unmanaged_writer_blocks_startup_even_without_a_cooperative_lease(setup,stage):
    args,calls=setup
    checks=[]
    def processes():
        checks.append(1)
        return [321] if len(checks)==(1 if stage=='before-checks' else 2) else []
    args['process_check']=processes
    with pytest.raises(ValueError,match='unmanaged'):boot.startup(**args)
    assert not calls and not (args['control_root']/'armed').exists()


@pytest.fixture
def historical(tmp_path):
    data = tmp_path/'data'
    path = data/'portfolios/synthetic-desk/.analyzing.lock.orphaned-20260814_183316'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'synthetic historical analysis evidence\n')
    return data, path, path.relative_to(data).as_posix()


@pytest.mark.parametrize('stamp', ['20260814_183316', '20260803-122019'])
def test_exact_historical_path_and_hash_preserve_evidence(historical, stamp):
    data, path, _ = historical
    other = path.with_name('.analyzing.lock.orphaned-'+stamp)
    if other != path:
        path.rename(other)
    relative = other.relative_to(data).as_posix()
    before = other.read_bytes()
    with pytest.raises(ValueError, match='unfinished'):
        boot.check_claims(data, {}, {})
    with pytest.raises(ValueError, match='differs'):
        boot.check_claims(data, {}, {relative: '0'*64})
    boot.check_claims(data, {}, {relative: boot.sha(other)})
    assert other.read_bytes() == before
    assert sorted(p.name for p in other.parent.iterdir()) == [other.name]


@pytest.mark.parametrize('relative', [
    '.analyzing.lock.orphaned-20260814_183316',
    '/portfolios/synthetic-desk/.analyzing.lock.orphaned-20260814_183316',
    'portfolios/../.analyzing.lock.orphaned-20260814_183316',
    'portfolios/synthetic-desk/nested/.analyzing.lock.orphaned-20260814_183316',
    'portfolios//synthetic-desk/.analyzing.lock.orphaned-20260814_183316',
    'portfolios/synthetic-desk/.analyzing.lock.orphaned-20261314_183316',
    'portfolios/synthetic-desk/.analyzing.lock.orphaned-20260814_253316',
    'portfolios/synthetic-desk/.analyzing.lock.orphaned-20260814_183316.extra',
    'portfolios/synthetic-desk/.analyzing.lock.orphaned-old',
    'portfolios/synthetic-desk/.analyzing.buys.lock.orphaned-20260814_183316',
    'portfolios/synthetic-desk/.executing.json.orphaned-20260814_183316',
    'portfolios\\synthetic-desk\\.analyzing.lock.orphaned-20260814_183316',
    123,
])
def test_history_authorization_rejects_noncanonical_or_unrecognized_paths(historical, relative):
    data, path, _ = historical
    before = path.read_bytes()
    with pytest.raises(ValueError, match='invalid historical'):
        boot.check_claims(data, {}, {relative: boot.sha(path)})
    assert path.read_bytes() == before


@pytest.mark.parametrize('digest', [None, 123, 'x'*64, 'A'*64, 'a'*63, 'a'*65, 'a'*64+'\n'])
def test_history_authorization_rejects_malformed_hash(historical, digest):
    data, path, relative = historical
    with pytest.raises(ValueError, match='SHA-256'):
        boot.check_claims(data, {}, {relative: digest})
    assert path.exists()


def test_missing_wrong_desk_and_stale_history_entries_refuse(historical):
    data, path, relative = historical
    digest = boot.sha(path)
    for missing in [relative.replace('synthetic-desk', 'other-desk'),
                    relative.replace('183316', '183317')]:
        with pytest.raises(ValueError, match='missing'):
            boot.check_claims(data, {}, {relative: digest, missing: digest})
    path.write_bytes(b'changed synthetic history')
    with pytest.raises(ValueError, match='differs'):
        boot.check_claims(data, {}, {relative: digest})
    assert path.read_bytes() == b'changed synthetic history'


@pytest.mark.parametrize('name', [
    '.analyzing.lock', '.analyzing.buys.lock', '.analyzing.sells.lock',
    '.executing.json', '.executing.buys.json', '.executing.sells.json',
    '.executing.json.orphaned-20260814_183316', '.analyzing.lock.unknown',
    '.analyzing.buys.lock.orphaned-20260814_183316', 'decision.retry.tmp',
])
def test_active_execution_retry_and_unknown_claims_always_refuse(historical, name):
    data, path, relative = historical
    claim = path.with_name(name)
    claim.write_bytes(b'protected unfinished synthetic evidence')
    history = {relative: boot.sha(path)}
    recovery = {claim.relative_to(data).as_posix(): boot.sha(claim)}
    with pytest.raises(ValueError, match='unfinished'):
        boot.check_claims(data, recovery, history)
    with pytest.raises(ValueError, match='invalid historical'):
        boot.check_claims(data, {}, {**history, **recovery})
    assert claim.read_bytes() == b'protected unfinished synthetic evidence'


def test_recovery_and_history_authority_are_separate(historical):
    data, path, relative = historical
    with pytest.raises(ValueError, match='unfinished'):
        boot.check_claims(data, {relative: boot.sha(path)}, {})
    recovery = path.parent/'execution_recovery/receipt.json'
    recovery.parent.mkdir()
    recovery.write_bytes(b'{"synthetic":"manual reconciliation evidence"}')
    history = {relative: boot.sha(path)}
    with pytest.raises(ValueError, match='unacknowledged execution recovery'):
        boot.check_claims(data, {}, history)
    recovery_key = recovery.relative_to(data).as_posix()
    with pytest.raises(ValueError, match='invalid historical'):
        boot.check_claims(data, {}, {**history, recovery_key: boot.sha(recovery)})
    boot.check_claims(data, {recovery_key: boot.sha(recovery)}, history)
    assert recovery.read_bytes() == b'{"synthetic":"manual reconciliation evidence"}'


@pytest.mark.parametrize('kind', ['symlink', 'directory', 'fifo'])
def test_historical_evidence_must_be_regular_and_never_follow_links(historical, kind):
    import os
    data, path, relative = historical
    digest = boot.sha(path)
    path.unlink()  # disposable fixture only
    if kind == 'symlink':
        target = path.parent/'fixture-target'; target.write_text('fixture')
        path.symlink_to(target)
    elif kind == 'directory':
        path.mkdir()
    else:
        os.mkfifo(path)
    with pytest.raises(ValueError):
        boot.check_claims(data, {}, {relative: digest})
    assert path.is_symlink() if kind == 'symlink' else path.exists()


@pytest.mark.parametrize('kind', ['content', 'replacement', 'ancestor', 'root'])
def test_history_change_during_hash_refuses_without_cleanup(historical, monkeypatch, kind):
    data, path, relative = historical
    digest = boot.sha(path)
    real_read = boot.os.read
    changed = []
    def racing_read(descriptor, size):
        chunk = real_read(descriptor, size)
        if chunk and not changed:
            changed.append(True)
            if kind == 'content':
                path.write_bytes(b'changed during read')
            elif kind == 'replacement':
                replacement = path.with_name('replacement')
                replacement.write_bytes(path.read_bytes())
                replacement.replace(path)
            elif kind == 'root':
                moved = data.with_name('moved-root')
                data.rename(moved)
                path.parent.mkdir(parents=True)
                path.write_bytes((moved/relative).read_bytes())
            else:
                old = path.parent.with_name('moved-evidence')
                path.parent.rename(old)
                path.parent.mkdir()
                path.write_bytes((old/path.name).read_bytes())
        return chunk
    monkeypatch.setattr(boot.os, 'read', racing_read)
    with pytest.raises(ValueError, match='changed'):
        boot.check_claims(data, {}, {relative: digest})
    assert changed and path.exists()


@pytest.mark.parametrize('field', ['recovery_acknowledgements', 'historical_analysis_acknowledgements'])
@pytest.mark.parametrize('value', [None, [], 'hash'])
def test_startup_rejects_nonobject_authority_fields(setup, field, value):
    args, calls = setup
    doc = json.loads(args['approval_file'].read_text())
    doc[field] = value
    args['approval_file'].write_text(json.dumps(doc))
    (args['control_root']/'armed').touch()
    with pytest.raises(ValueError, match='must be objects'):
        boot.startup(**args)
    assert not calls and not (args['control_root']/'armed').exists()


def test_startup_plumbs_history_authority_and_logs_checked_hashes(setup):
    args, calls = setup
    path = args['data_root']/'portfolios/synthetic-desk/.analyzing.lock.orphaned-20260814_183316'
    path.parent.mkdir(parents=True); path.write_bytes(b'fixture history')
    relative = path.relative_to(args['data_root']).as_posix()
    history = {relative: boot.sha(path)}
    doc = json.loads(args['approval_file'].read_text())
    doc['historical_analysis_acknowledgements'] = history
    args['approval_file'].write_text(json.dumps(doc))
    def validate(data, recovery, historical):
        assert historical == history
        boot.check_claims(data, recovery, historical)
        return 3
    args['state_check'] = validate
    assert boot.startup(**args)['armed']
    assert json.loads((args['control_root']/'armed').read_text())['historical_analysis_acknowledgements'] == history
    calls.clear(); path.write_bytes(b'new unapproved evidence')
    with pytest.raises(ValueError, match='differs'):
        boot.startup(**args)
    assert not calls and not (args['control_root']/'armed').exists()
    assert path.read_bytes() == b'new unapproved evidence'


def test_zero_byte_history_is_preserved_with_exact_hash(historical):
    data, path, relative = historical
    path.write_bytes(b'')
    boot.check_claims(data, {}, {relative: boot.sha(path)})
    assert path.is_file() and path.read_bytes() == b''


@pytest.mark.parametrize('stage', ['file', 'ancestor'])
def test_link_introduced_after_inventory_is_not_followed(historical, monkeypatch, stage):
    data, path, relative = historical
    digest = boot.sha(path)
    real_open = boot.os.open
    raced = []
    def racing_open(name, flags, *args, **kwargs):
        if not raced and str(name) == (path.name if stage == 'file' else 'synthetic-desk'):
            raced.append(True)
            if stage == 'file':
                target = path.with_name('protected-fixture-target')
                path.rename(target); path.symlink_to(target)
            else:
                target = path.parent.with_name('protected-fixture-directory')
                path.parent.rename(target); path.parent.symlink_to(target, target_is_directory=True)
        return real_open(name, flags, *args, **kwargs)
    monkeypatch.setattr(boot.os, 'open', racing_open)
    with pytest.raises(ValueError, match='unsafe'):
        boot.check_claims(data, {}, {relative: digest})
    assert raced and path.read_bytes() == b'synthetic historical analysis evidence\n'


def test_book_backup_preserves_idle_retired_desk_without_inventing_ledger(canonical_empty_desk):
    import managed_backups as managed
    import book_backup_broker as broker
    from backup_books import BOOK_FILES, SHARED_BOOK_FILES
    data,desk=canonical_empty_desk
    (data.parent/'.synthetic-mcr').touch()
    policy=data.parent/'authority/policy.json'
    managed.enroll(data.parent/'new-managed',policy,'synthetic-book',synthetic=True)
    store=managed.Store(policy)
    before={p.relative_to(data):(p.read_bytes(),p.stat().st_mtime_ns) for p in data.rglob('*') if p.is_file()}
    with store.lock():result=broker.create_book(store,data,BOOK_FILES,SHARED_BOOK_FILES)
    assert store.receipt(result)['desks']==['empty-retired']
    assert (result/'empty-retired/positions.csv').read_bytes()==(desk/'positions.csv').read_bytes()
    assert not (desk/'transactions.csv').exists() and not (result/'empty-retired/transactions.csv').exists()
    assert before=={p.relative_to(data):(p.read_bytes(),p.stat().st_mtime_ns) for p in data.rglob('*') if p.is_file()}


@pytest.mark.parametrize('kind',['active','incubating','paused','holdings','activity','missing-snapshot','evidence'])
def test_book_missing_ledger_exception_is_narrow(canonical_empty_desk,kind):
    import managed_backups as managed
    import book_backup_broker as broker
    from backup_books import BOOK_FILES, SHARED_BOOK_FILES
    import pandas as pd
    from schema import POSITION_COLUMNS
    data,desk=canonical_empty_desk
    if kind in {'active','incubating','paused'}:
        r=json.loads((data/'portfolios.json').read_text());r['portfolios']['empty-retired']['status']=kind
        (data/'portfolios.json').write_text(json.dumps(r))
    elif kind=='holdings':
        row={col:0 for col in POSITION_COLUMNS};row.update(ticker='FIXTURE',shares=1,market_value=10)
        pd.DataFrame([row],columns=POSITION_COLUMNS).to_csv(desk/'positions.csv',index=False)
    elif kind=='activity':
        p=desk/'daily_snapshots.csv';f=pd.read_csv(p);f.loc[0,'positions_value']=10;f.to_csv(p,index=False)
    elif kind=='missing-snapshot':(desk/'daily_snapshots.csv').unlink()
    else:
        (desk/'evaluation').mkdir();(desk/'evaluation/ledger.jsonl').write_text('synthetic unknown evidence; must refuse')
    (data.parent/'.synthetic-mcr').touch();policy=data.parent/'authority/policy.json'
    managed.enroll(data.parent/'new-managed',policy,'synthetic-book',synthetic=True);store=managed.Store(policy)
    before={p.relative_to(data):(p.read_bytes(),p.stat().st_mtime_ns) for p in data.rglob('*') if p.is_file()}
    with store.lock(),pytest.raises(ValueError,match='canonical book missing'):
        broker.create_book(store,data,BOOK_FILES,SHARED_BOOK_FILES)
    assert before=={p.relative_to(data):(p.read_bytes(),p.stat().st_mtime_ns) for p in data.rglob('*') if p.is_file()}
    assert not (desk/'transactions.csv').exists()
