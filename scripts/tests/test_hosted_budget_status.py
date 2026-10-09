"""Read-only health thresholds on fresh synthetic archives; no state mutation."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / 'deploy/private-hosted'


@pytest.fixture
def status(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('budget_hostctl', DEPLOY/'hostctl.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    root = tmp_path/'backups'; folder = root/'native-synthetic'; folder.mkdir(parents=True)
    (folder/'state.tar.gz').write_bytes(b'synthetic')
    (folder/'snapshot.json').write_text(json.dumps({'version':1,'complete':True,
        'created_at':'2026-10-08T00:00:00+00:00'}))
    import managed_backups
    monkeypatch.setattr(managed_backups, 'configured_store', lambda:None)
    monkeypatch.setattr(m.shutil, 'disk_usage', lambda _:SimpleNamespace(free=64*1024**3))
    monkeypatch.setattr(m, 'usage_bytes', lambda _:25*1024**3)
    monkeypatch.setattr(m.time, 'time', lambda:1791507600)  # 2026-10-09T01:00Z
    monkeypatch.setenv('MCR_BACKUP_BUDGET_BYTES','0')
    monkeypatch.setenv('MCR_BACKUP_MAX_AGE_HOURS','24')
    return m,root


@pytest.mark.parametrize('budget,warning', [('0',True),(str(20*1024**3),True),
    (str(32*1024**3),False),(str(24*1024**3),True)])
def test_budget_warning_honors_explicit_ceiling(status,monkeypatch,budget,warning):
    m,root=status;monkeypatch.setenv('MCR_BACKUP_BUDGET_BYTES',budget)
    report=m.status(root)
    assert report['storage_bytes']==25*1024**3
    assert report['budget_warning'] is warning
    assert report['budget_warning_threshold_bytes']==(int(budget) or 20*1024**3)


def test_26_hour_grace_avoids_daily_capture_boundary_alert(status,monkeypatch):
    m,root=status
    assert m.status(root)['backup_age_hours']==25
    assert m.status(root)['backup_overdue'] is True
    monkeypatch.setenv('MCR_BACKUP_MAX_AGE_HOURS','26')
    assert m.status(root)['backup_overdue'] is False
    monkeypatch.setattr(m.time,'time',lambda:1791514801)
    assert m.status(root)['backup_overdue'] is True


@pytest.mark.parametrize('value',['-1','invalid'])
def test_invalid_budget_refuses_diagnostic(status,monkeypatch,value):
    m,root=status;monkeypatch.setenv('MCR_BACKUP_BUDGET_BYTES',value)
    with pytest.raises(ValueError):m.status(root)


@pytest.mark.parametrize('value',['0','49','nan','inf','invalid'])
def test_freshness_is_bounded_and_fail_closed(status,monkeypatch,value):
    m,root=status;monkeypatch.setenv('MCR_BACKUP_MAX_AGE_HOURS',value)
    with pytest.raises(ValueError):m.status(root)


def test_resource_or_invalid_archive_failure_is_not_cleared_by_larger_budget(status,monkeypatch):
    m,root=status;monkeypatch.setenv('MCR_BACKUP_BUDGET_BYTES',str(32*1024**3))
    (root/'.incomplete-synthetic').mkdir()
    monkeypatch.setattr(m.shutil,'disk_usage',lambda _:SimpleNamespace(free=5*1024**3))
    report=m.status(root)
    assert report['invalid_snapshots']==['.incomplete-synthetic']
    assert report['disk_warning'] is True
    assert report['budget_warning'] is False
