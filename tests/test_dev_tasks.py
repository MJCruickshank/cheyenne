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
