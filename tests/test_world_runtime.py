import hashlib
from http.client import IncompleteRead
import io
import json
import os
from types import SimpleNamespace
import urllib.request
from unittest.mock import Mock

import pytest

from tools import collect_regions, run_world


def test_world_profiles(tmp_path):
    regions = dict(run_world.profiles(tmp_path))
    slugs = 'cu cw caribbean erbil tw baltics sd area51 il gulf caracas ua redsea greatlakes myanmar sahel'
    assert set(regions) == {tmp_path / (name + '.json') for name in slugs.split()}
    for path, region in regions.items():
        assert path.stem == region['id']
        assert region['compare_aircraft'] and region['rotate_comparisons']
        assert region['publish_tracks'] and region['show_saved_traffic']
        assert not region['feeds']


def test_keep_local_profile_and_check_id(tmp_path):
    path = next(p for p, r in run_world.profiles(tmp_path) if r['id'] == 'cu')
    profile = json.loads(path.read_bytes())
    profile['name'] = 'Local map'
    path.write_text(json.dumps(profile))
    assert dict(run_world.profiles(tmp_path))[path]['name'] == 'Local map'
    profile['id'] = 'other'
    path.write_text(json.dumps(profile))
    with pytest.raises(ValueError):
        list(run_world.profiles(tmp_path))


def test_world_map_cache(tmp_path, monkeypatch):
    path = tmp_path / 'ne_10m_land.zip'
    data = b'land'
    monkeypatch.setattr(run_world, 'GEOGRAPHY', {path.name: hashlib.sha256(data).hexdigest()})
    fetch = Mock(side_effect=[io.BytesIO(b'incomplete'), io.BytesIO(data)])
    monkeypatch.setattr(urllib.request, 'urlopen', fetch)
    with pytest.raises(ValueError):
        run_world.prepare_files(tmp_path, offline=True)
    fetch.assert_not_called()
    with pytest.raises(ValueError):
        run_world.prepare_files(tmp_path, offline=False)
    assert not path.exists()
    run_world.prepare_files(tmp_path, offline=False)
    assert path.read_bytes() == data
    run_world.prepare_files(tmp_path, offline=False)
    run_world.prepare_files(tmp_path, offline=True)
    path.write_bytes(b'changed')
    with pytest.raises(ValueError):
        run_world.prepare_files(tmp_path, offline=True)
    assert fetch.call_count == 2


def test_globe_uses_outlines_after_incomplete_image(tmp_path, monkeypatch):
    from tools import prepare_world
    build = Mock(side_effect=[IncompleteRead(b''), None])
    monkeypatch.setattr(prepare_world, 'build', build)
    run_world.globe(tmp_path, tmp_path, offline=False)
    assert build.call_args_list[0].kwargs['satellite']
    assert build.call_args_list[1].kwargs == {'borders': True}


def test_pause_and_resume_world_updates(tmp_path, monkeypatch):
    stamp = tmp_path / 'activity'
    regions = [(tmp_path / name, {}) for name in ('first', 'second')]
    steps = iter([(None, 0), (119, 0), (120, 2), (0, 2)])
    calls = []

    def wait(seconds):
        age, expected = next(steps)
        assert len(calls) == expected
        if age is not None:
            stamp.touch()
            os.utime(stamp, (1200 - age,) * 2)

    def record(function, *args):
        if function is collect_regions.run:
            calls.extend(path.name for path in args[0])

    monkeypatch.setattr(collect_regions, 'time', SimpleNamespace(time=lambda: 1200))
    monkeypatch.setattr(run_world, 'time', SimpleNamespace(sleep=wait, monotonic=lambda: 1200))
    monkeypatch.setattr(run_world, 'attempt', record)
    with pytest.raises(StopIteration):
        run_world.updates(regions, tmp_path, tmp_path, stamp)
    assert calls == ['first', 'second', 'second', 'first']
