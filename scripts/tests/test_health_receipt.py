"""Receipt producer writes only new observer state, never MCR books or providers."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

DEPLOY=Path(__file__).resolve().parents[2]/'deploy/private-hosted'


@pytest.fixture
def receipt(tmp_path,monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(DEPLOY))
    spec=importlib.util.spec_from_file_location('health_fixture',DEPLOY/'health_receipt.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    state=tmp_path/'health';state.mkdir(mode=0o700)
    monkeypatch.setattr(m,'STATE',state);monkeypatch.setattr(m.os,'geteuid',lambda:0)
    if __import__('os').getuid()!=0:
        orig=Path.lstat
        monkeypatch.setattr(Path,'lstat',lambda p:SimpleNamespace(st_uid=0,st_mode=orig(p).st_mode))
    expected={'manifest_sha256':'1'*64,'runtime_sha256':'2'*64,'min_free_bytes':10*1024**3}
    monkeypatch.setattr(m.monitor,'expectations',lambda:expected)
    monkeypatch.setattr(m.monitor,'contained',lambda:(expected,{},tmp_path/'app',False))
    monkeypatch.setattr(m.monitor,'protected_text',lambda _: 'synthetic-boot')
    monkeypatch.setattr(m.monitor,'read_status',lambda *a:{'synthetic':'status'})
    monkeypatch.setattr(m.monitor,'validate_status',lambda *a:None)
    monkeypatch.setattr(m.os,'statvfs',lambda _:SimpleNamespace(f_bavail=64,f_frsize=1024**3))
    return m,state,expected


def test_success_writes_private_complete_receipt(receipt):
    m,state,e=receipt;assert m.main()==0
    p=state/'status.json';doc=json.loads(p.read_text())
    assert p.stat().st_mode & 0o077==0
    assert doc['healthy'] is True and doc['maintenance'] is False
    assert doc['report']=={'synthetic':'status'} and doc['manifest_sha256']==e['manifest_sha256']


def test_failure_is_recorded_without_exception_or_secret_text(receipt,monkeypatch,capsys):
    m,state,_=receipt
    def fail(*a):raise ValueError('private credential would be here')
    monkeypatch.setattr(m.monitor,'read_status',fail)
    assert m.main()==1
    doc=json.loads((state/'status.json').read_text())
    assert doc['healthy'] is False
    assert 'private credential' not in (state/'status.json').read_text()+capsys.readouterr().out


def test_known_maintenance_does_not_invoke_status_under_held_lock(receipt,monkeypatch):
    m,state,e=receipt
    monkeypatch.setattr(m.monitor,'contained',lambda:(e,{},state,True))
    monkeypatch.setattr(m.monitor,'read_status',lambda *a:pytest.fail('capture lock must not be queried'))
    assert m.main()==0
    assert json.loads((state/'status.json').read_text())['maintenance'] is True


def test_unknown_state_or_low_disk_never_yields_good_receipt(receipt,monkeypatch):
    m,state,_=receipt;monkeypatch.setattr(m.os,'statvfs',lambda _:SimpleNamespace(f_bavail=1,f_frsize=1024**3))
    assert m.main()==1
    assert json.loads((state/'status.json').read_text())['healthy'] is False


def test_unprotected_receipt_directory_is_refused(receipt):
    m,state,_=receipt;state.chmod(0o777)
    with pytest.raises(ValueError):m.write_receipt({'healthy':True})
