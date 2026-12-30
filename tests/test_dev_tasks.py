import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
MAKE = shutil.which('make')
pytestmark = pytest.mark.skipif(os.name != 'posix' or not MAKE, reason='requires POSIX and make')


def make_dev(tmp_path, available=('podman', 'uv'), backend=None, run_status=0, task="dev", **extra):
    (tmp_path / 'tools').mkdir()
    for name in ('Makefile', 'tools/dev.sh'):
        shutil.copyfile(ROOT / name, tmp_path / name)
    path = tmp_path / 'bin'
    path.mkdir()
    for name in ('sh', 'mkdir'):
        (path / name).symlink_to(shutil.which(name))
    log = tmp_path / 'calls'
    log.touch()
    for name in available:
        stub = path / name
        stub.write_text("""#!/bin/sh
printf '%s %s\\n' "${0##*/}" "$*" >> "$LOG"
case " $* " in
    *" info "*) echo true ;;
    *" build "*) echo image-id ;;
    *" run "*) exit "$RUN_STATUS" ;;
esac
""")
        stub.chmod(0o755)
    args = [MAKE, task]
    if backend:
        args.append('BACKEND=' + backend)
    env = dict(PATH=str(path), HOME=str(tmp_path), LOG=str(log), RUN_STATUS=str(run_status), **extra)
    result = subprocess.run(args, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=10)
    return result, [line.split() for line in log.read_text().splitlines()]


@pytest.mark.parametrize('backend, status', [(None, 0), ('podman', 0), (None, 42)])
def test_podman_dev_never_falls_back_to_uv(tmp_path, backend, status):
    result, calls = make_dev(tmp_path, backend=backend, run_status=status)
    assert (result.returncode == 0) == (status == 0), result.stderr
    run = next(call for call in calls if 'run' in call)
    assert run[-2:] == ['image-id', 'dev']
    assert '127.0.0.1:8642:8642' in run
    assert {'--read-only', '--cap-drop=ALL', '--userns=keep-id'} <= set(run)
    assert all(call[0] == 'podman' for call in calls)


@pytest.mark.parametrize('available, backend', [(('uv',), None), (('podman', 'uv'), 'uv')])
def test_uv_dev(tmp_path, available, backend):
    result, calls = make_dev(tmp_path, available, backend)
    assert result.returncode == 0, result.stderr
    assert any(call[:2] == ['uv', 'run'] and call[-2:] == ['poe', 'dev'] for call in calls)
    assert all(call[0] == 'uv' for call in calls)


@pytest.mark.parametrize('available, backend', [(('uv',), 'podman'), (('podman',), 'uv')])
def test_missing_override_does_not_switch_backends(tmp_path, available, backend):
    result, calls = make_dev(tmp_path, available, backend)
    assert result.returncode != 0
    assert not calls


def test_missing_backends(tmp_path):
    result, calls = make_dev(tmp_path, available=())
    assert result.returncode != 0
    assert not calls
    assert 'podman' in result.stderr.lower() and 'uv' in result.stderr.lower()


@pytest.mark.parametrize('task', ['prepare-map', 'regional', 'static', 'collect'])
def test_region_mounts(tmp_path, task):
    result, calls = make_dev(tmp_path, task=task, REGION='jamaica')
    assert result.returncode == 0, result.stderr
    run = calls[-1]
    assert ('--network=none' in run) == (task != 'collect')
    assert ('SOURCE_DATE_EPOCH' in run) == (task in ('regional', 'static'))
    assert any('/work/dist/world:' in arg for arg in run) == (task in ('regional', 'static'))
    assert any('/work/data/sitrep:' in arg for arg in run) == (task != 'prepare-map')
    assert 'REGION' in run and 'private' not in ' '.join(run)


def test_preview_is_read_only(tmp_path):
    result, calls = make_dev(tmp_path, task='serve')
    assert result.returncode == 0, result.stderr
    run = calls[-1]
    assert '127.0.0.1:8443:8443' in run
    mounts = [run[i + 1] for i, arg in enumerate(run) if arg == '--volume']
    assert len(mounts) == 2 and all(arg.endswith(':ro,Z') for arg in mounts)


@pytest.mark.parametrize('task', ['world', 'world-offline', 'world-reset'])
def test_world_runtime(tmp_path, task):
    command = 'world-live' if task == 'world' else task
    result, calls = make_dev(tmp_path, task=task, BOARD_BIND='example.test')
    assert result.returncode == 0, result.stderr
    assert 'PROFILE=maps' in calls[-2]
    run = calls[-1]
    assert run[-2:] == ['image-id', command]
    assert {'--read-only', '--userns=keep-id', '--cap-drop=ALL', '--log-driver=none',
            '127.0.0.1:9443:9443', 'BOARD_BIND=0.0.0.0', 'XDG_STATE_HOME=/state',
            'XDG_CACHE_HOME=/cache'} <= set(run)
    assert '--tty' not in run
    mounts = [run[i + 1] for i, arg in enumerate(run) if arg == '--volume']
    assert mounts == ['cheyenne-world-state:/state:U', 'cheyenne-world-cache:/cache:U']


def test_world_uv_uses_map_dependencies(tmp_path):
    result, calls = make_dev(tmp_path, ('uv',), task='world')
    assert result.returncode == 0, result.stderr
    assert calls[-1][-4:] == ['--group', 'maps', 'poe', 'world-live']


def test_transfer_requires_destination(tmp_path):
    result, calls = make_dev(tmp_path, task='deploy')
    assert result.returncode != 0 and not calls


def test_transfer_uses_only_the_export_and_ssh_files(tmp_path):
    folder = tmp_path / 'private' / 'transfer'
    folder.mkdir(parents=True)
    for name in ('known_hosts', 'id_ed25519'):
        (folder / name).touch()
    result, calls = make_dev(tmp_path, task='deploy', HOST='example.test', DEST='site')
    assert result.returncode == 0, result.stderr
    run = calls[-1]
    assert 'HOST' in run and 'DEST' in run
    mounts = [run[i + 1] for i, arg in enumerate(run) if arg == '--volume']
    assert len(mounts) == 3 and all(arg.endswith(':ro,Z') for arg in mounts)
    assert 'reader' not in ' '.join(run)


def test_region_must_be_an_id(tmp_path):
    result, calls = make_dev(tmp_path, task='static', REGION='../outside')
    assert result.returncode != 0 and not calls


def test_do_not_mount_a_link(tmp_path):
    (tmp_path / 'dist').symlink_to(tmp_path, target_is_directory=True)
    result, calls = make_dev(tmp_path, task='static')
    assert result.returncode != 0 and not calls


def test_flit_artifacts(tmp_path, monkeypatch):
    from tarfile import open as open_tar
    from zipfile import ZipFile
    pytest.importorskip('flit_core')
    from tools.flit_build import build_sdist, build_wheel
    files = ['LICENSE', 'pyproject.toml', 'tools/flit_build.py', 'tools/cheyenne_cli.py',
             'tools/prepare_imagery.py', 'web/index.html', 'server.py', 'publish.py', 'regions/jamaica.json']
    for name in files:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    for name in ('web/private.txt', 'web/.env', 'web/example.key', 'web/cert.pem'):
        (tmp_path / name).touch()
        files.append(name)
    (tmp_path / 'web/untracked.js').touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('CHEYENNE_PACKAGE_FILES', '\n'.join(files))
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    first = tmp_path / 'first'
    second = tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    for build in (build_sdist, build_wheel):
        a = first / build(str(first))
        b = second / build(str(second))
        assert a.read_bytes() == b.read_bytes()
    with ZipFile(a) as wheel, open_tar(next(first.glob('*.tar.gz'))) as source:
        for names in (wheel.namelist(), source.getnames()):
            assert [Path(n).name for n in names if '/web/' in n] == ['index.html']
