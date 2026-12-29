import fcntl
import os
import sys
import urllib.error

import pytest

from sitrep import collector, layers
from test_regions import sample_region
from tools import collect_regions as job


@pytest.fixture
def schedule(tmp_path, monkeypatch):
    clock = [1800000000]
    calls = []
    limits = {}

    def wait(seconds):
        clock[0] += seconds

    def profile(name):
        return dict(sample_region(), id=name, layers=['aviation'], compare_aircraft=True, rotate_comparisons=True)

    def worker(source, region, fetch, now):
        key = source['id']
        calls.append((key, region['id'], clock[0]))
        if key == 'adsblol':
            assert len(source['_circles']) == 1
            source['_on_response'](200, limits)
        if key in limits:
            raise urllib.error.HTTPError(source['url'], 429, 'Busy', {'Retry-After': str(limits[key])}, None)
        return []

    monkeypatch.setattr(job, 'STATE', str(tmp_path))
    monkeypatch.setattr(job.time, 'time', lambda: clock[0])
    monkeypatch.setattr(job.time, 'sleep', wait)
    monkeypatch.setattr(job, 'load_region', profile)
    monkeypatch.setattr(job, 'adapters', lambda region: [(s, worker) for s in layers.sources(region)])
    monkeypatch.setattr(collector, 'downloader', lambda *args: None)
    return clock, calls, limits


def test_activity_and_lock(tmp_path, schedule, monkeypatch):
    clock, calls, _ = schedule
    stamp = tmp_path / 'active'
    monkeypatch.setattr(sys, 'argv', ['collect_regions.py', '--activity', str(stamp), 'first'])
    job.main()
    stamp.touch()
    link = tmp_path / 'link'
    link.symlink_to(stamp)
    for offset in (-120, 1, -119):
        os.utime(stamp, (clock[0] + offset,) * 2)
        assert not job.active(link)
        assert job.active(stamp) == (offset == -119)
    assert not calls
    folder = tmp_path / 'data/sitrep'
    folder.mkdir(parents=True)
    with (folder / 'schedule.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        job.main()
        assert not calls
    job.main()
    assert {key for key, _, _ in calls} == {'adsbfi', 'adsblol'}
    with pytest.raises(ValueError, match='once'):
        job.run(['first', 'first'])


def test_rotate_and_pace(schedule):
    clock, calls, _ = schedule
    start = clock[0]
    profiles = ['first', 'second']
    job.run(profiles)
    primary = [stamp for key, _, stamp in calls if key == 'adsbfi']
    assert len(primary) == 2 and primary[1] - primary[0] >= job.REQ_GAP
    job.run(profiles)
    assert len(calls) == 3
    clock[0] = start + job.DAY // job.BUDGET
    job.run(profiles)
    assert [name for key, name, _ in calls if key == 'adsblol'] == profiles


def test_shared_backoff(schedule):
    clock, calls, limits = schedule
    start = clock[0]
    limits.update(adsbfi=720, remaining=[0], reset=[900])
    job.run(['first', 'second'])
    assert {name for _, name, _ in calls} == {'first'}
    limits.clear()
    clock[0] = start + 720
    job.run(['second'])
    assert [key for key, name, _ in calls if name == 'second'] == ['adsbfi']
    clock[0] = start + 900
    job.run(['second'])
    assert {key for key, name, _ in calls if name == 'second'} == {'adsbfi', 'adsblol'}


def test_charge_each_request():
    state = {'after': {}, 'requests': [1] * (job.BUDGET - 1)}
    source = {'_circles': [1, 2], 'id': 'adsblol'}
    region = {'id': 'first'}
    assert not job.reserve(state, source, region, job.DAY)
    assert job.reserve(state, source, region, job.DAY + 1)
    assert state['requests'] == [job.DAY + 1] * 2


@pytest.mark.parametrize('reset,delay', [(1800001200, 1200), (9999999999999, job.DAY)])
def test_reset_window(schedule, reset, delay):
    clock, calls, limits = schedule
    start = clock[0]
    limits.update(remaining=[0], reset=[reset])
    job.run(['first'])
    limits.clear()
    clock[0] = start + delay
    job.run(['second'])
    assert [name for key, name, _ in calls if key == 'adsblol'] == ['first', 'second']
