"""Whole-state restore exercises canonical readers and ledger semantics offline."""
import importlib.util
import json
import os
from pathlib import Path


def load(name):
    path = Path(__file__).resolve().parents[2] / "deploy/private-hosted" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_snapshot_restores_registry_books_pending_and_histories(seed_portfolio, monkeypatch, tmp_path):
    data = tmp_path / "app/data"
    data.mkdir(parents=True)
    (data.parent / ".synthetic-mcr").touch()
    monkeypatch.setenv("MCR_DATA_DIR", str(data))
    sp = seed_portfolio(starting_capital=50_000, positions=[], transactions=[], watchlist=[])
    (sp.portfolio_dir / "journal.md").write_text("unique synthetic history")
    (sp.portfolio_dir / ".last_analysis.json").write_text('{"trace_id":"pending","approved":[]}')
    (sp.portfolio_dir / "journal_pending").mkdir()
    (sp.portfolio_dir / "journal_pending/pending.json").write_text('{"trace_id":"pending"}')
    (data / "portfolios/unregistered-history").mkdir()
    (data / "portfolios/unregistered-history/history.md").write_text("preserve")
    native = load("native_backup")
    snapshot = native.create({"data": data}, tmp_path / "backups", tmp_path / "controls",
                             synthetic=True, free_bytes=30*1024**3)
    restored = tmp_path / "restored"
    native.restore(snapshot, restored)
    result = load("verify_restore").verify(restored)
    assert result["ok"], result
    assert result["desks"][0]["holdings_reconcile"]
    assert result["desks"][0]["durable_pending"] == 2
    assert result["preserved_unregistered"] == ["unregistered-history"]
    assert (restored / "data/portfolios" / sp.portfolio_id / "journal.md").read_text() == "unique synthetic history"


def test_operational_verifier_on_disposable_restored_state(seed_portfolio, monkeypatch, tmp_path, capsys):
    import sys
    import verify_system
    import verify_ledger
    import backup_books
    data = tmp_path / 'operational/data'
    data.mkdir(parents=True)
    monkeypatch.setenv('MCR_DATA_DIR', str(data))
    sp = seed_portfolio(positions=[], transactions=[], watchlist=[])
    monkeypatch.setattr(verify_system, 'DATA_DIR', data)
    monkeypatch.setattr(verify_ledger, 'DATA_DIR', data)
    monkeypatch.setattr(backup_books, 'DATA_DIR', data)
    # Actual fixture-only book snapshot; no network or production data.
    backup_books.backup_books(sp.portfolio_id)
    monkeypatch.setattr(sys, 'argv', ['verify_system.py', '--portfolio', sp.portfolio_id])
    assert verify_system.main() == 0
    assert 'ALL GREEN' in capsys.readouterr().out


def test_ordinary_startup_reads_real_synthetic_canonical_state_without_replay(seed_portfolio, monkeypatch, tmp_path):
    from hosted_startup import check_state
    data=tmp_path/'startup-data'; data.mkdir()
    monkeypatch.setenv('MCR_DATA_DIR',str(data))
    sp=seed_portfolio(positions=[],transactions=[],watchlist=[])
    pending=sp.portfolio_dir/'.last_analysis.json'
    pending.write_text('{"trace_id":"human-review","approved":[]}')
    before=pending.read_bytes()
    assert check_state(data,{})==1
    assert pending.read_bytes()==before
    claim=sp.portfolio_dir/'.executing.json'; claim.write_text('{"trace_id":"interrupted"}')
    import pytest
    with pytest.raises(ValueError,match='unfinished'):check_state(data,{})
    assert claim.exists() and claim.read_text()=='{"trace_id":"interrupted"}'


def test_historical_analysis_requires_exact_operator_hash_with_canonical_checks(seed_portfolio, monkeypatch, tmp_path):
    import pytest
    from hosted_startup import check_state, sha
    data = tmp_path/'historical-startup-data'; data.mkdir()
    monkeypatch.setenv('MCR_DATA_DIR', str(data))
    sp = seed_portfolio(positions=[], transactions=[], watchlist=[])
    pending = sp.portfolio_dir/'.last_analysis.json'
    pending.write_text('{"trace_id":"manual-only","approved":[]}')
    historical = sp.portfolio_dir/'.analyzing.lock.orphaned-20260814_183316'
    historical.write_bytes(b'synthetic old interrupted analysis; preserve for operator review')
    # Unregistered desk evidence must be accounted for too.
    other = data/'portfolios/unregistered-history/.analyzing.lock.orphaned-20260803-122019'
    other.parent.mkdir(); other.write_bytes(b'synthetic unregistered historical evidence')
    history = {p.relative_to(data).as_posix(): sha(p) for p in [historical, other]}
    before = {p.relative_to(data).as_posix(): p.read_bytes() for p in data.rglob('*') if p.is_file()}
    with pytest.raises(ValueError, match='unfinished'):
        check_state(data, {})
    assert check_state(data, {}, history) == 1
    assert check_state(data, {}, history) == 1  # ordinary recheck never replays decisions
    assert {p.relative_to(data).as_posix(): p.read_bytes() for p in data.rglob('*') if p.is_file()} == before
    claim = sp.portfolio_dir/'.executing.buys.json'; claim.write_text('{"synthetic":"active"}')
    with pytest.raises(ValueError, match='unfinished'):
        check_state(data, {}, history)
    assert claim.read_text() == '{"synthetic":"active"}'
    assert pending.read_bytes() == before[pending.relative_to(data).as_posix()]
    assert historical.read_bytes() == before[historical.relative_to(data).as_posix()]
    assert other.read_bytes() == before[other.relative_to(data).as_posix()]


def test_ordinary_startup_with_historical_authority_preserves_books_and_fences(seed_portfolio, monkeypatch, tmp_path):
    import pytest
    import hosted_startup as boot
    data = tmp_path/'approved-startup-data'; data.mkdir()
    monkeypatch.setenv('MCR_DATA_DIR', str(data))
    sp = seed_portfolio(positions=[], transactions=[], watchlist=[])
    historical = sp.portfolio_dir/'.analyzing.lock.orphaned-20260803-122019'
    historical.write_bytes(b'fixture history retained')
    history = {historical.relative_to(data).as_posix(): boot.sha(historical)}
    before = {p.relative_to(data).as_posix(): p.read_bytes() for p in data.rglob('*') if p.is_file()}
    app = tmp_path/'release'; app.mkdir()
    (app/'synthetic.py').write_text('# no executable actions')
    manifest = app/'BUILD-MANIFEST.json'
    manifest.write_text(json.dumps({'files': {'synthetic.py': boot.sha(app/'synthetic.py')}}))
    runtime = tmp_path/'runtime.env'; runtime.write_text('synthetic test only')
    instance = tmp_path/'instance'; instance.write_text('synthetic-authoritative-host')
    controls = tmp_path/'controls'; controls.mkdir()
    approval = tmp_path/'approval.json'
    approval.write_text(json.dumps({'version': 1, 'authorized': True, 'profile': 'canonical',
        'instance_id': instance.read_text(), 'manifest_sha256': boot.sha(manifest),
        'runtime_sha256': boot.sha(runtime), 'services': ['mcr-api.service', 'mcr-bot.service'],
        'historical_analysis_acknowledgements': history, 'recovery_acknowledgements': {}}))
    calls = []
    args = dict(approval_file=approval, app_root=app, data_root=data, runtime_file=runtime,
                instance_file=instance, control_root=controls, operator_fence=tmp_path/'operator-fenced',
                unit_state=lambda unit: 'enabled' if unit == 'mcr-api.service' else 'disabled',
                start_unit=calls.append, process_check=lambda: [], disk_free=30*1024**3)
    for _ in range(2):
        result = boot.startup(**args)
        assert result['desks_checked'] == 1 and result['services'] == ['mcr-api.service']
        assert calls == ['mcr-api.service']  # callback only, no actual service starts
        calls.clear()
        (controls/'armed').unlink()  # simulate ephemeral reboot state, fixture only
    assert {p.relative_to(data).as_posix(): p.read_bytes() for p in data.rglob('*') if p.is_file()} == before
    args['operator_fence'].touch()
    with pytest.raises(ValueError, match='persistent operator fence'):
        boot.startup(**args)
    assert not calls and not (controls/'armed').exists()
    args['operator_fence'].unlink()  # operator-controlled fixture only
    historical.write_bytes(b'unapproved fixture evidence change')
    with pytest.raises(ValueError, match='differs'):
        boot.startup(**args)
    assert not calls and not (controls/'armed').exists()
    assert historical.read_bytes() == b'unapproved fixture evidence change'
