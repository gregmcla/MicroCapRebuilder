"""Canonical observer fixtures: metadata/status only; no service/provider actions."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

DEPLOY=Path(__file__).resolve().parents[2]/'deploy/private-hosted'


def test_packaged_backup_and_observer_reference_same_recovery_artifact():
    import shlex
    spec = importlib.util.spec_from_file_location('recovery_binding_monitor', DEPLOY/'canonical_email_monitor.py')
    monitor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(monitor)
    command = next(line.removeprefix('ExecStart=') for line in
        (DEPLOY/'canonical-source.conf').read_text().splitlines()
        if line.startswith('ExecStart=') and '--source-package' in line)
    arguments = shlex.split(command)
    backup_archive = Path(arguments[arguments.index('--source-package') + 1])
    assert backup_archive == monitor.RECOVERY
    assert backup_archive.parent == Path('/var/lib/mcr/recovery')


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value) if not isinstance(value,str) else value)
    p.chmod(0o600)


@pytest.fixture
def canonical(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location('canonical_monitor',DEPLOY/'canonical_email_monitor.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    for name,rel in [('EXPECTED','etc/email/expected.json'),('RUNTIME','etc/runtime.env'),
        ('ACTIVATION','etc/activation.json'),('INSTANCE','etc/instance-id'),
        ('APP_LINK','current'),('RECOVERY','recovery/source.tar.gz'),
        ('OPERATOR_FENCE','etc/operator-fenced'),('CONTROL','run/mcr'),
        ('UNIT_ROOT','etc/systemd/system'),('HEALTH_RECEIPT','health/status.json'),('BOOT_ID','boot-id')]:monkeypatch.setattr(m,name,tmp_path/rel)
    m.CONTROL.mkdir(parents=True);app=tmp_path/'app';app.mkdir();m.APP_LINK.symlink_to(app)
    payload={}
    for n in ['scripts/hosted_startup.py','scripts/hosted_runtime.py',
              'deploy/private-hosted/hostctl.py','deploy/private-hosted/canonical_email_monitor.py','deploy/private-hosted/health_receipt.py']:
        p=app/n;write(p,'synthetic inert source\n');payload[n]=sha(p)
    write(app/'BUILD-MANIFEST.json',{'files':payload})
    write(m.RECOVERY,'synthetic inert recovery archive\n')
    values={'MCR_PRIVATE_HOSTED':'1','MCR_HOSTED_PROFILE':'canonical',
        'MCR_ROTATION_ENABLED':'1','MCR_DATA_DIR':'/var/lib/mcr/data','TZ':'America/New_York',
        'MCR_BACKUP_BUDGET_BYTES':str(32*1024**3),'MCR_BACKUP_MAX_AGE_HOURS':'26'}
    write(m.RUNTIME,'\n'.join(k+'='+v for k,v in values.items())+'\n')
    units={}
    for n in m.UNIT_RELATIVE_FILES:
        p=m.UNIT_ROOT/n;write(p,'synthetic inert unit\n');units[str(p)]=sha(p)
    expected={'version':1,'instance_id':'synthetic-authoritative-host',
        'manifest_sha256':sha(app/'BUILD-MANIFEST.json'),'runtime_sha256':sha(m.RUNTIME),
        'source_archive_sha256':sha(m.RECOVERY),'services':list(m.BASELINE_SERVICES),
        'budget_bytes':32*1024**3,'min_free_bytes':10*1024**3,
        'backup_max_age_hours':26,'unit_hashes':units}
    write(m.EXPECTED,expected);write(m.INSTANCE,expected['instance_id']+'\n')
    activation={'version':1,'authorized':True,'profile':'canonical',
        **{k:expected[k] for k in ['instance_id','manifest_sha256','runtime_sha256','services']},
        'historical_analysis_acknowledgements':{},'recovery_acknowledgements':{}}
    write(m.ACTIVATION,activation)
    write(m.CONTROL/'armed',{'instance':expected['instance_id'],'source':expected['manifest_sha256'],
        'services':list(m.BASELINE_SERVICES),'desks_checked':1,'historical_analysis_acknowledgements':{}})
    states={u:{'ActiveState':'active','UnitFileState':'enabled'} for u in m.BASELINE_SERVICES}
    states.update({u:{'ActiveState':'inactive','UnitFileState':'masked'} for u in m.OPTIONAL_UNITS})
    monkeypatch.setattr(m,'unit_state',lambda u:states[u]);monkeypatch.setattr(m,'backup_in_progress',lambda:False)
    # Linux permission facts are tested separately; portable fixtures model the intended root ownership.
    if __import__('os').geteuid()!=0:
        original=Path.lstat
        def lstat(p,*a,**kw):
            st=original(p,*a,**kw)
            return SimpleNamespace(st_mode=st.st_mode,st_uid=0)
        monkeypatch.setattr(Path,'lstat',lstat)
        original_fstat=m.os.fstat
        monkeypatch.setattr(m.os,'fstat',lambda fd:SimpleNamespace(st_mode=original_fstat(fd).st_mode,st_uid=0))
    write(m.BOOT_ID,'synthetic-boot\n')
    monkeypatch.setattr(m,'effective_units',lambda *a:None)
    return m,expected,activation,values,states,app


def approve(m,e,a,states,timers,*,arm=True):
    """Approve job timers the way a reviewed release window would: bind each
    timer and its oneshot service unit file, list the timer in expected,
    activation and the startup admission record, and model systemd states."""
    services=list(m.BASELINE_SERVICES)+list(timers)
    for timer in timers:
        for unit in (timer,m.JOB_TIMERS[timer]):
            p=m.UNIT_ROOT/unit;write(p,'synthetic inert job unit\n');e['unit_hashes'][str(p)]=sha(p)
        states[timer]={'ActiveState':'active','UnitFileState':'enabled'}
        states[m.JOB_TIMERS[timer]]={'ActiveState':'inactive','UnitFileState':'static'}
    e['services']=services;a['services']=services
    write(m.EXPECTED,e);write(m.ACTIVATION,a)
    if arm:
        p=m.CONTROL/'armed';write(p,{**json.loads(p.read_text()),'services':services})
    return services


def test_approved_generation_and_services_accept(canonical):
    m,*_=canonical
    assert m.contained()[0]['services']==list(m.BASELINE_SERVICES)


def test_permitted_units_match_startup_allowlist():
    spec=importlib.util.spec_from_file_location('allowlist_monitor',DEPLOY/'canonical_email_monitor.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    startup=(Path(__file__).resolve().parents[1]/'hosted_startup.py').read_text()
    import ast
    tree=ast.parse(startup)
    allowed=next(ast.literal_eval(node.value) for node in tree.body
                 if isinstance(node,ast.Assign) and any(getattr(t,'id',None)=='ALLOWED_UNITS' for t in node.targets))
    assert set(g.BASELINE_SERVICES)|set(g.JOB_TIMERS)==allowed
    assert set(g.OPTIONAL_UNITS)=={*g.JOB_TIMERS,*g.JOB_TIMERS.values()}


def test_approved_job_timers_accept_and_others_stay_forbidden(canonical):
    m,e,a,v,states,_=canonical
    services=approve(m,e,a,states,['mcr-scan.timer','mcr-update.timer'])
    assert m.contained()[0]['services']==services
    states['mcr-scan.service']['ActiveState']='activating'  # a scheduled scan mid-run
    m.contained()
    for unit in ['mcr-ingest.timer','mcr-catchup.service']:
        saved=states[unit];states[unit]={'ActiveState':'active','UnitFileState':'enabled'}
        with pytest.raises(ValueError,match='unapproved service'):m.contained()
        states[unit]=saved


@pytest.mark.parametrize('unit,state',[
    ('mcr-scan.timer',{'ActiveState':'inactive','UnitFileState':'enabled'}),
    ('mcr-scan.timer',{'ActiveState':'active','UnitFileState':'disabled'}),
    ('mcr-scan.service',{'ActiveState':'inactive','UnitFileState':'masked'}),
    ('mcr-scan.service',{'ActiveState':'failed','UnitFileState':'static'}),
    ('mcr-scan.service',{'ActiveState':'active','UnitFileState':'enabled'})])
def test_approved_job_in_wrong_state_refuses(canonical,unit,state):
    m,e,a,v,states,_=canonical
    approve(m,e,a,states,['mcr-scan.timer']);states[unit]=state
    with pytest.raises(ValueError):m.contained()


@pytest.mark.parametrize('missing',['mcr-scan.timer','mcr-scan.service'])
def test_approved_job_requires_bound_unit_definitions(canonical,missing):
    m,e,a,v,states,_=canonical
    approve(m,e,a,states,['mcr-scan.timer'])
    del e['unit_hashes'][str(m.UNIT_ROOT/missing)];write(m.EXPECTED,e)
    with pytest.raises(ValueError,match='unit definitions'):m.contained()


def test_unapproved_job_unit_hash_is_not_accepted(canonical):
    m,e,*_=canonical
    p=m.UNIT_ROOT/'mcr-ingest.timer';write(p,'synthetic inert job unit\n')
    e['unit_hashes'][str(p)]=sha(p);write(m.EXPECTED,e)
    with pytest.raises(ValueError,match='unit definitions'):m.contained()


def test_approved_job_unit_tampering_refuses(canonical):
    m,e,a,v,states,_=canonical
    approve(m,e,a,states,['mcr-update.timer'])
    p=m.UNIT_ROOT/'mcr-update.service';p.write_text(p.read_text()+'tampered')
    with pytest.raises(ValueError,match='unit definition differs'):m.contained()


@pytest.mark.parametrize('services',[
    'drop_baseline','unknown_unit','duplicate','service_without_timer','not_a_list'])
def test_service_whitelist_shape_fails_closed(canonical,services):
    m,e,*_=canonical
    base=list(m.BASELINE_SERVICES)
    e['services']={'drop_baseline':base[1:]+['mcr-scan.timer'],
                   'unknown_unit':base+['mcr-pilot-broker.service'],
                   'duplicate':base+['mcr-scan.timer','mcr-scan.timer'],
                   'service_without_timer':base+['mcr-scan.service'],
                   'not_a_list':'mcr-api.service'}[services]
    write(m.EXPECTED,e)
    with pytest.raises(ValueError,match='service whitelist'):m.contained()


def test_activation_must_approve_the_same_jobs_as_observer(canonical):
    m,e,a,v,states,_=canonical
    approve(m,e,a,states,['mcr-scan.timer'])
    write(m.ACTIVATION,{**a,'services':list(m.BASELINE_SERVICES)})
    with pytest.raises(ValueError,match='activation differs'):m.contained()


def test_admission_must_include_every_approved_job(canonical):
    m,e,a,v,states,_=canonical
    approve(m,e,a,states,['mcr-scan.timer','mcr-update.timer'],arm=False)
    with pytest.raises(ValueError,match='startup admission'):m.contained()


def test_effective_units_cover_approved_job_units(canonical,monkeypatch):
    m,*_=canonical
    spec=importlib.util.spec_from_file_location('effective_jobs_monitor',DEPLOY/'canonical_email_monitor.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    monkeypatch.setattr(g,'UNIT_ROOT',m.UNIT_ROOT)
    seen=[]
    def output(cmd,**kw):
        unit=cmd[2];seen.append(unit)
        extras={'mcr-alert.service':['mcr-alert.service.d/canonical.conf'],
                'mcr-backup.service':['mcr-backup.service.d/canonical-source.conf']}.get(unit,[])
        fragment=('/usr/local/lib/systemd/system/'+unit if unit=='mcr-scan.service' else str(g.UNIT_ROOT/unit))
        dropins=' '.join(str(g.UNIT_ROOT/n) for n in extras)
        return f'FragmentPath={fragment}\nDropInPaths={dropins}\nNeedDaemonReload=no\n'
    monkeypatch.setattr(g.subprocess,'check_output',output)
    g.effective_units()  # baseline only: the unreviewed scan fragment is never consulted
    assert 'mcr-scan.service' not in seen
    with pytest.raises(ValueError,match='effective unit'):g.effective_units(['mcr-scan.timer'])


@pytest.mark.parametrize('target',['OPERATOR_FENCE','local'])
def test_any_unexpected_fence_refuses(canonical,target):
    m,*_=canonical;write(m.OPERATOR_FENCE if target=='OPERATOR_FENCE' else m.CONTROL/'fenced','')
    with pytest.raises(ValueError,match='fence'):m.contained()


def test_persistent_fence_still_refuses_during_real_backup(canonical,monkeypatch):
    m,*_=canonical;monkeypatch.setattr(m,'backup_in_progress',lambda:True);write(m.OPERATOR_FENCE,'')
    with pytest.raises(ValueError,match='fence'):m.contained()


def test_known_bounded_backup_allows_temporary_fence_and_api_drain(canonical,monkeypatch):
    m,e,a,v,states,_=canonical;monkeypatch.setattr(m,'backup_in_progress',lambda:True)
    write(m.CONTROL/'fenced','');states['mcr-api.service']['ActiveState']='deactivating'
    assert m.contained()[3] is True
    states['mcr-scan.timer']={'ActiveState':'active','UnitFileState':'enabled'}
    with pytest.raises(ValueError,match='unapproved service'):m.contained()


@pytest.mark.parametrize('field,value',[('authorized',False),('profile','synthetic'),
    ('instance_id','cloned-wrong-host'),('services',['mcr-api.service']),('manifest_sha256','0'*64),('runtime_sha256','0'*64)])
def test_activation_mismatch_refuses(canonical,field,value):
    m,e,a,*_=canonical;write(m.ACTIVATION,{**a,field:value})
    with pytest.raises(ValueError):m.contained()


@pytest.mark.parametrize('field,value',[('instance','wrong'),('source','0'*64),('services',[]),
    ('desks_checked',0),('historical_analysis_acknowledgements',{'unknown':'0'*64})])
def test_admission_mismatch_refuses(canonical,field,value):
    m,*_=canonical;p=m.CONTROL/'armed';write(p,{**json.loads(p.read_text()),field:value})
    with pytest.raises(ValueError):m.contained()


@pytest.mark.parametrize('target',['runtime','source','archive','unit','instance'])
def test_tampering_refuses(canonical,target):
    m,e,a,v,states,app=canonical
    p={'runtime':m.RUNTIME,'source':app/'scripts/hosted_runtime.py','archive':m.RECOVERY,
       'unit':m.UNIT_ROOT/'mcr-api.service','instance':m.INSTANCE}[target]
    p.write_text(p.read_text()+'tampered')
    with pytest.raises(ValueError):m.contained()


@pytest.mark.parametrize('unit',['mcr-api.service','mcr-book-backup.socket','mcr-backup.timer','mcr-health.timer'])
def test_disabled_or_failed_approved_service_refuses(canonical,unit):
    m,e,a,v,states,_=canonical;states[unit]['UnitFileState']='disabled'
    with pytest.raises(ValueError):m.contained()


@pytest.mark.parametrize('unit',['mcr-scan.timer','mcr-update.service','mcr-ingest.timer','mcr-catchup.timer'])
def test_unapproved_services_refuse(canonical,unit):
    m,e,a,v,states,_=canonical;states[unit]={'ActiveState':'active','UnitFileState':'enabled'}
    with pytest.raises(ValueError):m.contained()


def test_nonsecret_runtime_rejects_credentials_even_if_hash_bound(canonical):
    m,e,a,v,*_=canonical
    write(m.RUNTIME,m.RUNTIME.read_text()+'DUMMY_API_KEY=synthetic-placeholder\n')
    e['runtime_sha256']=sha(m.RUNTIME);a['runtime_sha256']=e['runtime_sha256']
    write(m.EXPECTED,e);write(m.ACTIVATION,a)
    with pytest.raises(ValueError,match='credentials'):m.contained()


@pytest.mark.parametrize('field,value',[('budget_bytes',0),('min_free_bytes',1),('backup_max_age_hours',100),
    ('unit_hashes',{}),('services',['mcr-bot.service']),('services',['mcr-api.service','mcr-book-backup.socket','mcr-backup.timer','mcr-health.timer','mcr-bot.service']),('manifest_sha256','bad')])
def test_invalid_expectations_fail_closed(canonical,field,value):
    m,e,*_=canonical;write(m.EXPECTED,{**e,field:value})
    with pytest.raises(ValueError):m.contained()


def health_setup(m,e,monkeypatch,report=None):
    good={'backup_overdue':False,'budget_warning':False,'disk_warning':False,'count_cap_reached':False,
          'invalid_snapshots':[],'armed':True,'fenced':False,'budget_enforced_bytes':e['budget_bytes'],
          'budget_warning_threshold_bytes':e['budget_bytes'],'backup_max_age_hours':26}
    if report:good.update(report)
    calls=[]
    def output(cmd,**kw):
        calls.append((cmd,kw))
        if cmd[:2]==['systemctl','--failed']:return ''
        raise AssertionError('only failed-unit query uses check_output')
    def run(cmd,**kw):
        calls.append((cmd,kw))
        assert cmd[-3:]==['status','--backup-root','/var/lib/mcr/backups']
        assert kw['env']['PYTHON_DOTENV_DISABLED']=='1'
        assert 'DUMMY_API_KEY' not in kw['env']
        return SimpleNamespace(returncode=0,stdout=json.dumps(good),stderr='')
    monkeypatch.setenv('DUMMY_API_KEY','synthetic-placeholder')
    monkeypatch.setattr(m.subprocess,'check_output',output)
    monkeypatch.setattr(m.subprocess,'run',run)
    monkeypatch.setattr(m.os,'statvfs',lambda _:SimpleNamespace(f_bavail=64,f_frsize=1024**3))
    class Response:
        status=200
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self,n):return b'{"status":"ok"}'
    class Opener:
        def open(self,url,timeout):
            assert url=='http://127.0.0.1:8001/api/health';return Response()
    monkeypatch.setattr(m.urllib.request,'build_opener',lambda *a:Opener())
    return calls


def test_healthy_only_uses_read_only_status_and_health(canonical,monkeypatch):
    m,e,*_=canonical;calls=health_setup(m,e,monkeypatch);m.healthy(fresh_status=True)
    assert len(calls)==2


@pytest.mark.parametrize('report',[{'backup_overdue':True},{'budget_warning':True},{'disk_warning':True},
    {'count_cap_reached':True},{'invalid_snapshots':['synthetic bad']},{'armed':False},{'fenced':True},
    {'budget_warning_threshold_bytes':20*1024**3},{'backup_max_age_hours':24}])
def test_bad_or_stale_status_is_not_reported_healthy(canonical,monkeypatch,report):
    m,e,*_=canonical;health_setup(m,e,monkeypatch,report)
    with pytest.raises(ValueError):m.healthy(fresh_status=True)


def test_backup_grace_does_not_wait_on_retention_lock_or_stopped_api(canonical,monkeypatch):
    m,e,*_=canonical;health_setup(m,e,monkeypatch)
    original=m.contained
    monkeypatch.setattr(m,'contained',lambda:(*original()[:3],True))
    def no_io(cmd,**kw):
        assert cmd[:2]==['systemctl','--failed'];return ''
    monkeypatch.setattr(m.subprocess,'check_output',no_io)
    monkeypatch.setattr(m.urllib.request,'build_opener',lambda *a:pytest.fail('must not probe drained API'))
    m.healthy()


def test_low_disk_always_refuses_during_backup_grace(canonical,monkeypatch):
    m,e,*_=canonical;health_setup(m,e,monkeypatch);original=m.contained
    monkeypatch.setattr(m,'contained',lambda:(*original()[:3],True))
    monkeypatch.setattr(m.os,'statvfs',lambda _:SimpleNamespace(f_bavail=5,f_frsize=1024**3))
    with pytest.raises(ValueError,match='disk'):m.healthy()


@pytest.mark.parametrize('age,pid,result,ok',[(1,123,'success',True),(2700,123,'success',True),
    (2701,123,'success',False),(-1,123,'success',False),(1,0,'success',False),(1,123,'exit-code',False)])
def test_real_backup_grace_is_bounded_and_requires_running_successful_unit(canonical,monkeypatch,age,pid,result,ok):
    m,*_=canonical
    spec=importlib.util.spec_from_file_location('independent_grace',DEPLOY/'canonical_email_monitor.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    monkeypatch.setattr(g.time,'monotonic',lambda:10000)
    raw=f'ActiveState=activating\nMainPID={pid}\nResult={result}\nExecMainStartTimestampMonotonic={int((10000-age)*1000000)}\nSubState=start\nControlPID=0\n'
    monkeypatch.setattr(g.subprocess,'check_output',lambda *a,**k:raw)
    if ok:assert g.backup_in_progress() is True
    else:
        with pytest.raises(ValueError):g.backup_in_progress()


def test_acknowledgement_refuses_maintenance_before_clearing_latch(canonical,monkeypatch):
    m,e,*_=canonical;health_setup(m,e,monkeypatch);original=m.contained
    monkeypatch.setattr(m,'contained',lambda:(*original()[:3],True))
    monkeypatch.setattr(m,'write_latch',lambda _:pytest.fail('must retain failure'))
    monkeypatch.setattr(m,'signal',lambda *a:pytest.fail('must not signal recovery'))
    with pytest.raises(ValueError,match='cannot acknowledge'):m.acknowledge({},'synthetic-event')


def test_acknowledgement_always_requests_fresh_full_status(canonical,monkeypatch):
    m,*_=canonical;seen=[]
    monkeypatch.setattr(m,'healthy',lambda **kw:seen.append(kw))
    monkeypatch.setattr(m.subprocess,'check_output',lambda *a,**k:'')
    monkeypatch.setattr(m,'latch',lambda:{'active':True,'id':'synthetic-event'})
    monkeypatch.setattr(m,'write_latch',lambda _:None);monkeypatch.setattr(m,'signal',lambda *a:None)
    m.acknowledge({'failure':'synthetic-endpoint'},'synthetic-event')
    assert seen==[{'allow_maintenance':False,'fresh_status':True}]


def cached(m,e,monkeypatch,**updates):
    monkeypatch.setattr(m.time,'monotonic',lambda:10000)
    report={'backup_overdue':False,'budget_warning':False,'disk_warning':False,'count_cap_reached':False,
            'invalid_snapshots':[],'armed':True,'fenced':False,'budget_enforced_bytes':e['budget_bytes'],
            'budget_warning_threshold_bytes':e['budget_bytes'],'backup_max_age_hours':26}
    doc={'version':1,'boot_id':'synthetic-boot','manifest_sha256':e['manifest_sha256'],
         'runtime_sha256':e['runtime_sha256'],'monotonic':10000,'healthy':True,'maintenance':False,'report':report}
    write(m.HEALTH_RECEIPT,{**doc,**updates})


def test_recent_root_owned_health_receipt_accepts_without_rehashing_backups(canonical,monkeypatch):
    m,e,*_=canonical;cached(m,e,monkeypatch)
    m.recent_status(e)


@pytest.mark.parametrize('updates',[{'boot_id':'previous-boot'},{'monotonic':8799},{'monotonic':10001},
    {'healthy':False},{'maintenance':True},{'manifest_sha256':'0'*64},{'runtime_sha256':'0'*64},{'version':True}])
def test_stale_or_foreign_or_failed_health_receipt_refuses(canonical,monkeypatch,updates):
    m,e,*_=canonical;cached(m,e,monkeypatch,**updates)
    with pytest.raises(ValueError):m.recent_status(e)


@pytest.mark.parametrize('fault',['extra_dropin','different_fragment','needs_reload'])
def test_loaded_unit_bindings_refuse_unreviewed_effective_configuration(canonical,monkeypatch,fault):
    m,*_=canonical
    spec=importlib.util.spec_from_file_location('effective_monitor',DEPLOY/'canonical_email_monitor.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    monkeypatch.setattr(g,'UNIT_ROOT',m.UNIT_ROOT)
    def output(cmd,**kw):
        unit=cmd[2]
        extras={'mcr-alert.service':['mcr-alert.service.d/canonical.conf'],
                'mcr-backup.service':['mcr-backup.service.d/canonical-source.conf']}.get(unit,[])
        fragment=str(g.UNIT_ROOT/unit);dropins=' '.join(str(g.UNIT_ROOT/n) for n in extras);reload='no'
        if unit=='mcr-api.service':
            if fault=='extra_dropin':dropins=str(g.UNIT_ROOT/'mcr-api.service.d/old-pilot.conf')
            elif fault=='different_fragment':fragment='/unreviewed/'+unit
            else:reload='yes'
        return f'FragmentPath={fragment}\nDropInPaths={dropins}\nNeedDaemonReload={reload}\n'
    monkeypatch.setattr(g.subprocess,'check_output',output)
    with pytest.raises(ValueError,match='effective unit'):g.effective_units()


def test_alert_timeout_covers_heartbeat_lock_hold_plus_event_checks():
    heartbeat=(DEPLOY/'systemd/mcr-email.service').read_text()
    event=(DEPLOY/'canonical-alert.conf').read_text()
    assert 'TimeoutStartSec=3min' in heartbeat and 'TimeoutStopSec=10s' in heartbeat
    assert 'TimeoutStartSec=6min' in event
    # Fixed worst command waits: heartbeat180+stop10; event25*5+delivery10.
    assert 360 > 180+10+25*5+10
    timer=(DEPLOY/'systemd/mcr-email.timer').read_text()
    assert 'OnCalendar=*-*-* *:*:00 America/New_York' in timer and 'OnBootSec=1min' in timer


def test_post_capture_refresh_is_not_treated_as_api_drain(monkeypatch):
    spec=importlib.util.spec_from_file_location('post_monitor',DEPLOY/'canonical_email_monitor.py')
    g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g)
    raw='ActiveState=activating\nMainPID=0\nResult=success\nExecMainStartTimestampMonotonic=1\nSubState=start-post\nControlPID=456\n'
    monkeypatch.setattr(g.subprocess,'check_output',lambda *a,**k:raw)
    assert g.backup_in_progress() is False


def test_real_process_event_wait_preserves_latch_behind_heartbeat(tmp_path,monkeypatch):
    import multiprocessing
    import os
    if os.geteuid()!=0:
        pytest.skip('actual Linux root-owned observer process gate')
    spec=importlib.util.spec_from_file_location('locking_monitor',DEPLOY/'canonical_email_monitor.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    state=tmp_path/'observer';state.mkdir(mode=0o700);monkeypatch.setattr(m,'STATE',state)
    config={'heartbeat':'synthetic-heartbeat','failure':'synthetic-failure'}
    monkeypatch.setattr(m,'configuration',lambda:config);monkeypatch.setattr(m,'contained',lambda:None)
    ctx=multiprocessing.get_context('fork');queue=ctx.Queue();release=ctx.Event()
    def healthy(**kw):
        queue.put('heartbeat-holds-lock')
        assert release.wait(10),'test heartbeat was not released'
    monkeypatch.setattr(m,'healthy',healthy)
    monkeypatch.setattr(m,'signal',lambda url,failed:queue.put((url,failed)))
    def worker(mode):
        if mode=='event':queue.put('event-started')
        import sys
        sys.argv=['observer',mode]
        raise SystemExit(m.main())
    heartbeat=ctx.Process(target=worker,args=('heartbeat',));heartbeat.start()
    assert queue.get(timeout=10)=='heartbeat-holds-lock'
    event=ctx.Process(target=worker,args=('event',));event.start()
    assert queue.get(timeout=10)=='event-started'
    assert event.is_alive() and not (state/'failure.json').exists()
    release.set();heartbeat.join(10);event.join(10)
    assert heartbeat.exitcode==0 and event.exitcode==0
    assert json.loads((state/'failure.json').read_text())['active'] is True
    sends=[queue.get(timeout=10) for _ in range(3)]
    assert sends==[('synthetic-heartbeat',False),('synthetic-failure',False),('synthetic-failure',True)]


def test_failure_event_is_durable_without_waiting_for_containment(canonical,monkeypatch):
    m,*_=canonical;order=[]
    monkeypatch.setattr(m,'contained',lambda:pytest.fail('event must not wait on diagnosis'))
    monkeypatch.setattr(m,'write_latch',lambda value:order.append(('durable',value['active'])))
    monkeypatch.setattr(m,'signal',lambda *a:order.append(('send',True)))
    m.event({'failure':'synthetic'})
    assert order==[('durable',True),('send',True)]


@pytest.mark.parametrize('mode',['heartbeat','acknowledge','event'])
def test_every_lock_holder_gets_overall_deadline(tmp_path,monkeypatch,mode):
    import sys
    spec=importlib.util.spec_from_file_location('deadline_monitor',DEPLOY/'canonical_email_monitor.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    state=tmp_path/'deadlines';state.mkdir(mode=0o700);monkeypatch.setattr(m,'STATE',state)
    monkeypatch.setattr(m.os,'geteuid',lambda:0)
    # This timer unit test already simulates root euid. Simulate ownership of
    # only its disposable directory too; a normal Mac user cannot chown it.
    # Keep the actual mode and the production ownership guard unchanged.
    real_lstat = Path.lstat
    def fixture_lstat(path, *args, **kwargs):
        result = real_lstat(path, *args, **kwargs)
        if path == state:
            return SimpleNamespace(st_mode=result.st_mode, st_uid=0)
        return result
    monkeypatch.setattr(Path, 'lstat', fixture_lstat)
    monkeypatch.setattr(m,'configuration',lambda:{})
    calls=[]
    monkeypatch.setattr(m.deadline_signal,'getsignal',lambda _: 'old-handler')
    monkeypatch.setattr(m.deadline_signal,'signal',lambda *a:None)
    monkeypatch.setattr(m.deadline_signal,'setitimer',lambda *a:(calls.append(a) or (0,0)))
    for name in ['heartbeat','event','acknowledge']:monkeypatch.setattr(m,name,lambda *a:{'ok':True})
    monkeypatch.setattr(sys,'argv',['observer',mode])
    assert m.main()==0
    assert calls[0][1]==180 and calls[-1][1:]==(0,0)


def test_actual_alarm_handler_escapes_health_catch_and_releases_lock(tmp_path,monkeypatch):
    import os,sys,time
    if os.geteuid()!=0:pytest.skip('actual Linux root-owned deadline gate')
    spec=importlib.util.spec_from_file_location('actual_deadline_monitor',DEPLOY/'canonical_email_monitor.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    state=tmp_path/'deadline-real';state.mkdir(mode=0o700);monkeypatch.setattr(m,'STATE',state)
    monkeypatch.setattr(m,'configuration',lambda:{'heartbeat':'synthetic','failure':'synthetic-failure'})
    monkeypatch.setattr(m,'healthy',lambda:time.sleep(.2))
    monkeypatch.setattr(m,'signal',lambda *a:pytest.fail('deadline must not continue to send'))
    original=m.deadline_signal.setitimer
    monkeypatch.setattr(m.deadline_signal,'setitimer',lambda clock,seconds,*a:original(clock,.03 if seconds==180 else seconds,*a))
    monkeypatch.setattr(sys,'argv',['observer','heartbeat'])
    assert m.main()==1
    import fcntl
    with (state/'observer.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)  # deadline exits released the real lock
