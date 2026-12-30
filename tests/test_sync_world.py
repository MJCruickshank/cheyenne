from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import common
from sitrep import publish
from sitrep.store import connect, digest, encode
from test_regions import sample_region
from tools import prepare_world, sync_world


@pytest.fixture
def transfer(monkeypatch):
    run = Mock()
    monkeypatch.setattr(subprocess, 'run', run)
    return run


@pytest.fixture
def world(tmp_path, monkeypatch):
    source = tmp_path / 'world'
    with closing(connect(tmp_path / 'reports.db')) as db:
        publish.export(db, sample_region(), [], source / 'xx', world=True)
    monkeypatch.setattr(prepare_world, 'coastline', lambda path: dict(type='MultiPolygon', coordinates=[]))
    prepare_world.build(source, None)
    return source


def assert_refused(world, transfer):
    with pytest.raises(ValueError):
        sync_world.sync(world, 'target', 'site')
    transfer.assert_not_called()


def test_send_current_export(world, transfer, monkeypatch):
    old = world / 'xx/data/snapshots/0000000000000000.json'
    old.write_bytes(b'{}')
    staged = []

    def inspect(args, *, check):
        assert check and args[0] == 'rsync' and args[-3] == '--'
        assert args[-1] == 'operator@target:/srv/site/world/'
        assert '--delete' not in args and '--no-links' in args
        ssh = args[args.index('--rsh') + 1]
        assert ssh.startswith('ssh ') and 'StrictHostKeyChecking=yes' in ssh and 'BatchMode=yes' in ssh
        site = Path(args[-2])
        staged.append(site)
        assert site != world
        assert prepare_world.reports(site) == prepare_world.reports(world)
        expected = {p.relative_to(world) for p in world.rglob('*') if p.is_file() and p != old}
        assert {p.relative_to(site) for p in site.rglob('*') if p.is_file()} == expected

    transfer.side_effect = inspect
    monkeypatch.setattr(sys, 'argv', ['sync_world.py', '--source', str(world), '--host', 'operator@target',
                                     '--path', '/srv/site/world/'])
    sync_world.main()
    transfer.assert_called_once()
    assert not staged[0].exists() and old.exists()


@pytest.mark.parametrize('host,path', [
    ('-oProxyCommand=run', 'site'), ('user:pass@target', 'site'), ('a@b@c', 'site'),
    ('host:dir', 'site'), ('target\n', 'site'), ('', 'site'), ('name;cmd', 'site'),
    ('target', ''), ('target', '/'), ('target', '-e'), ('target', '../site'), ('target', '/srv/../site'),
    ('target', 'site/.hidden'), ('target', 'site//dir'), ('target', 'dir;cmd'), ('target', 'dir $(cmd)'),
    ('target', 'dir:other'), ('target', 'dir\nname'), ('target', '/srv/*'),
])
def test_invalid_destination(tmp_path, transfer, host, path):
    with pytest.raises(ValueError):
        sync_world.sync(tmp_path, host, path)
    transfer.assert_not_called()


@pytest.mark.parametrize('extra', [
    '.htpasswd', 'login.txt', 'private/key.pem', 'world-assets/.env', 'world-assets/app.js',
    'xx/passwords', 'xx/data/secret.db', 'xx/data/snapshots/private.json', 'xx/assets/login.txt',
])
def test_unexpected_files(world, transfer, extra):
    path = world / extra
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'private')
    with pytest.raises((ValueError, OSError)):
        sync_world.sync(world, 'target', 'site')
    transfer.assert_not_called()


@pytest.mark.parametrize('name', ['index.html', 'world-assets/world.js', 'xx/sw.js', 'xx/index.html'])
def test_modified_page(world, transfer, name):
    (world / name).write_bytes(b'<html>Other site</html>')
    assert_refused(world, transfer)


@pytest.mark.parametrize('name', ['', 'world-assets', 'xx/data', 'xx/index.html'])
def test_refuse_links(world, transfer, name):
    path = world / name
    other = world.parent / 'other'
    path.rename(other)
    path.symlink_to(other, target_is_directory=other.is_dir())
    assert_refused(world, transfer)


def test_refuse_hard_link(world, transfer):
    os.link(world / 'index.html', world.parent / 'second')
    assert_refused(world, transfer)


@pytest.mark.parametrize('field,value', [('assets', '../private/'), ('snapshot', '../private.json')])
def test_refuse_invalid_pointer(world, transfer, field, value):
    pointer = world / 'xx/data/latest.json'
    index = json.loads(pointer.read_bytes())
    index[field] = value
    pointer.write_text(encode(index))
    assert_refused(world, transfer)


def test_snapshot_credentials(world, transfer):
    region = world / 'xx'
    pointer = region / 'data/latest.json'
    index = json.loads(pointer.read_bytes())
    report = json.loads((region / index['snapshot']).read_bytes())
    report['sources'].append(dict(token='private'))
    body = encode(report).encode()
    index['snapshot'] = 'data/snapshots/' + digest(body) + '.json'
    (region / index['snapshot']).write_bytes(body)
    pointer.write_text(encode(index))
    assert_refused(world, transfer)


def test_transfer_failure(world, transfer):
    transfer.side_effect = subprocess.CalledProcessError(1, ['rsync'])
    with pytest.raises(subprocess.CalledProcessError):
        sync_world.sync(world, 'target', 'site')
    assert not Path(transfer.call_args.args[0][-2]).exists()


@pytest.mark.parametrize('flags', [('borders',), ('satellite',), ('infrared', 'borders')])
def test_optional_layers(world, transfer, flags, monkeypatch):
    monkeypatch.setattr(common, 'CACHE', world.parent / 'cache')
    images = {'earth.jpg'} | {f'earth-1-{x}-{y}.jpg' for x in (0, 1) for y in (0, 1)}
    frames = ('clouds-flat.png', 'clouds.png', 'clouds.txt')

    def refresh(folder, now):
        folder.mkdir(parents=True)
        for name in frames[:2]:
            (folder / name).write_bytes(publish.icon(4))
        (folder / 'clouds.txt').write_text(str(int(now)))

    def blue_marble(folder):
        for name in images:
            yield name, b'\xff\xd8image\xff\xd9'

    borders = dict(type='FeatureCollection', features=[], labels=[])
    clouds = SimpleNamespace(FRAMES=frames, refresh=refresh, current=lambda folder, now: True)
    monkeypatch.setitem(sys.modules, 'tools.world_clouds', clouds)
    monkeypatch.setitem(sys.modules, 'tools.world_imagery', SimpleNamespace(blue_marble=blue_marble))
    monkeypatch.setitem(sys.modules, 'tools.world_borders', SimpleNamespace(political_map=lambda folder: borders))
    prepare_world.build(world, world.parent / 'land.zip', **dict.fromkeys(flags, True))

    def inspect(args, *, check):
        site = Path(args[-2])
        assert check and (site / 'index.html').read_bytes() == (world / 'index.html').read_bytes()
        names = {path.name for path in (site / 'world-assets').iterdir()}
        assert ('borders.geojson' in names) == ('borders' in flags)
        assert images.issubset(names) == bool({'satellite', 'infrared'}.intersection(flags))
        assert set(frames).issubset(names) == ('infrared' in flags)

    transfer.side_effect = inspect
    sync_world.sync(world, 'target', 'site')
    name = {'borders': 'borders.geojson', 'satellite': 'earth.jpg', 'infrared': 'clouds.txt'}[flags[0]]
    (world / 'world-assets' / name).write_bytes(b'private')
    with pytest.raises(ValueError):
        sync_world.sync(world, 'target', 'site')
    transfer.assert_called_once()


def test_send_only_listed_replay_frames(world, tmp_path):
    region = world / 'xx'
    with closing(connect(tmp_path / 'history.db')) as db:
        publish.export(db, sample_region(), [], region, history=True, world=True)
    latest = json.loads((region / 'data/latest.json').read_bytes())
    report = json.loads((region / latest['snapshot']).read_bytes())
    path = report['history'][0]['snapshot']
    sync_world.stage(world, tmp_path / 'clean')
    frame = region / path
    assert (tmp_path / 'clean/xx' / path).read_bytes() == frame.read_bytes()
    frame.write_bytes(b'{}')
    with pytest.raises(ValueError):
        sync_world.stage(world, tmp_path / 'changed')
