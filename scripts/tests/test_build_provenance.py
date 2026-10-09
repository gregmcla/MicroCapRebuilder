"""Release provenance must describe packaged bytes, not migration-time labels."""
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def builder():
    path = Path(__file__).resolve().parents[2] / 'deploy/private-hosted/build_package.py'
    spec = importlib.util.spec_from_file_location('git_provenance_builder', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def source(tmp_path):
    root = tmp_path / 'app'
    (root / 'api').mkdir(parents=True)
    (root / 'dashboard/dist').mkdir(parents=True)
    (root / 'deploy/private-hosted').mkdir(parents=True)
    (root / 'api/main.py').write_text('version = 1\n')
    (root / 'dashboard/dist/index.html').write_text('<html>fixture</html>')
    # This deliberately stale label must not become current provenance.
    (root / 'deploy/private-hosted/source-snapshot.json').write_text(json.dumps({
        'base_commit': 'old-migration', 'source_overlays': {'excluded-research.py': 'old'}}))
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    subprocess.run(['git', 'add', '--', 'api/main.py', 'deploy/private-hosted/source-snapshot.json'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                    '-c', 'user.name=Synthetic Test', '-c', 'user.email=synthetic@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=root, check=True)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    return root, head


def test_clean_build_uses_actual_commit_and_ignores_stale_labels(builder, source, tmp_path):
    root, head = source
    out = tmp_path / 'clean.tar.gz'
    builder.build(root, out, expected_commit=head)
    manifest = json.loads(out.with_suffix('.gz.manifest.json').read_text())
    assert manifest['base_commit'] == head
    assert manifest['source_overlays'] == {}
    assert 'dashboard/dist/index.html' in manifest['files']


def test_dirty_and_untracked_allowed_source_are_recorded_but_state_is_excluded(builder, source, tmp_path):
    root, head = source
    changed = root / 'api/main.py'; changed.write_text('version = 2\n')
    added = root / 'api/new.py'; added.write_text('new = True\n')
    (root / 'data').mkdir(); (root / 'data/portfolios.json').write_text('synthetic private state')
    out = tmp_path / 'dirty.tar.gz'
    builder.build(root, out, expected_commit=head)
    manifest = json.loads(out.with_suffix('.gz.manifest.json').read_text())
    assert manifest['source_overlays'] == {
        'api/main.py': hashlib.sha256(changed.read_bytes()).hexdigest(),
        'api/new.py': hashlib.sha256(added.read_bytes()).hexdigest(),
    }
    assert not any(name.startswith('data/') for name in manifest['files'])


def test_branch_drift_refuses_before_creating_artifact(builder, source, tmp_path):
    root, _head = source
    out = tmp_path / 'refused.tar.gz'
    with pytest.raises(ValueError, match='approved commit'):
        builder.build(root, out, expected_commit='0' * 40)
    assert not out.exists()


def test_no_git_commit_refuses_historical_snapshot_fallback(builder, tmp_path):
    root = tmp_path / 'not-git'
    (root / 'dashboard/dist').mkdir(parents=True)
    (root / 'dashboard/dist/index.html').write_text('fixture')
    out = tmp_path / 'no-git.tar.gz'
    with pytest.raises(ValueError, match='Git checkout'):
        builder.build(root, out)
    assert not out.exists()


def test_deleted_committed_runtime_source_refused(builder, source, tmp_path):
    root, head = source
    (root / 'api/main.py').unlink()  # Disposable fixture only.
    out = tmp_path / 'missing-source.tar.gz'
    with pytest.raises(ValueError, match='missing committed packaged source: api/main.py'):
        builder.build(root, out, expected_commit=head)
    assert not out.exists()


def test_deleted_excluded_state_or_tests_do_not_contaminate_source_provenance(builder, source, tmp_path):
    root, _head = source
    for name in ('data/fixture.json', 'scripts/tests/test_fixture.py'):
        p = root / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text('fixture')
    subprocess.run(['git', 'add', '--', 'data/fixture.json', 'scripts/tests/test_fixture.py'], cwd=root, check=True)
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                    '-c', 'user.name=Synthetic Test', '-c', 'user.email=synthetic@example.invalid',
                    'commit', '-qm', 'excluded fixture'], cwd=root, check=True)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    for name in ('data/fixture.json', 'scripts/tests/test_fixture.py'):
        (root / name).unlink()  # Disposable fixtures only.
    out = tmp_path / 'excluded-deletion.tar.gz'
    builder.build(root, out, expected_commit=head)
    manifest = json.loads(out.with_suffix('.gz.manifest.json').read_text())
    assert manifest['base_commit'] == head and manifest['source_overlays'] == {}


def test_fixed_source_symlink_cannot_import_outside_content(builder, source, tmp_path):
    root, head = source
    outside = tmp_path / 'outside.txt'; outside.write_text('synthetic out-of-scope content')
    (root / 'requirements.txt').symlink_to(outside)
    out = tmp_path / 'symlink.tar.gz'
    with pytest.raises(ValueError, match='symlink in source artifact: requirements.txt'):
        builder.build(root, out, expected_commit=head)
    assert not out.exists()
