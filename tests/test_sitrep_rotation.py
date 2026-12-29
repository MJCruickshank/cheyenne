import json
import urllib.error

import pytest

from sitrep import layers
from sitrep.collector import collect
from sitrep.regions import load_region
from test_regions import sample_region
from sitrep.rotation import INTERVAL, covers, searches
from sitrep.store import check, connect, snapshot


NOW = 1777000000
REGION = dict(sample_region(), compare_aircraft=True, rotate_comparisons=True, wide_traffic=True,
              publish_last_seen=True, include_ground=True, aviation_bbox=[-113, 16.5, -72.5, 33.55],
              view_bbox=[-92.5, 16.5, -72.5, 33.55])


def plane(key, lat=25, lon=-81, **extra):
    return dict(hex=key, lat=lat, lon=lon, seen_pos=1, **extra)


@pytest.fixture
def rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(layers.time, 'sleep', lambda delay: None)
    db = connect(tmp_path / 'map.db')
    region = dict(REGION)
    calls = {feed: [] for feed in layers.AIR_FEEDS}
    offsets = {feed: 0 for feed in calls}
    data = dict(adsbfi=[plane('aaaa01'), plane('aaaa02'), plane('aaaa04', lon=-105)],
                adsblol=[plane('aaaa01'), plane('aaaa03')])

    def worker(source, zone, fetch, now):
        key = source['id']
        first = len(calls[key])

        def get(url):
            calls[key].append(url)
            if data[key] is None:
                raise urllib.error.HTTPError(url, 429, 'Busy', {'Retry-After': '750'}, None)
            rows = data[key]
            if callable(rows):
                rows = rows(len(calls[key]) - first)
            return json.dumps(dict(now=(now + offsets[key]) * 1000, ac=rows))

        return layers.collect(source, zone, get, now)

    def run(elapsed, update=True):
        sources = [s for s in layers.sources(region) if s['category'] == 'aviation']
        if update:
            collect(db, region, [(s, worker) for s in sources], NOW + elapsed)
        return snapshot(db, region, sources, NOW + elapsed)

    yield run, db, region, calls, offsets, data
    db.close()


def differences(report):
    return {r['identity']: r['missing_feed'] for r in report['events'] if 'missing_feed' in r}


def test_one_request_for_each_comparison(rotation):
    run, db, region, calls, _, data = rotation
    report = run(0)
    area = report['air_check']
    assert len(calls['adsbfi']) == 21 and len(calls['adsblol']) == 1
    assert area['index'] == 1 and area['total'] == 21
    assert area['shared'] == area['only_fi'] == area['only_lol'] == 1
    assert area['compared'] == report['compared_at'] == NOW
    assert area['next'] == NOW + INTERVAL and 86400 / INTERVAL <= 388
    assert len(report['events']) == 4
    assert differences(report) == {'ICAO AAAA02': 'adsblol', 'ICAO AAAA03': 'adsbfi'}
    data['adsbfi'].append(plane('aaaa05'))
    report = run(60)
    assert 'ICAO AAAA05' not in differences(report)
    assert report['air_check'] == area
    assert len(calls['adsblol']) == 1 and len(calls['adsbfi']) == 42
    data['adsbfi'][1]['lon'] = -105
    report = run(150)
    assert not differences(report)
    assert report['air_check']['compared'] == NOW
    assert len(report['events']) == 4
    run(INTERVAL - 1)
    run(INTERVAL)
    assert len(calls['adsblol']) == 1
    assert check(db, 'adsblol')['checked'] == NOW
    assert run(INTERVAL + 30)['air_check']['index'] == 2


def test_cycle_and_primary_order(rotation):
    run, _, region, calls, _, data = rotation
    circles = searches(region)
    for i, circle in enumerate(circles + circles[:1]):
        lat, lon, radius = circle
        data['adsblol'] = data['adsbfi'] = [plane('aaaa01', lat, lon)]
        report = run(i * INTERVAL)
        area = report['air_check']
        assert area['index'] == i % len(circles) + 1 and area['shared'] == 1
        assert calls['adsblol'][-1].endswith('/v2/point/%.4f/%.4f/%d' % circle)
        assert calls['adsbfi'][-len(circles)].endswith('/v3/lat/%.4f/lon/%.4f/dist/%d' % circle)
        assert len(set(calls['adsbfi'][-len(circles):])) == len(circles)
        assert not differences(report)
    assert len(calls['adsblol']) == 22 and len(set(calls['adsblol'])) == 21


def test_ignore_outside_overlap_and_exclusions(rotation):
    run, _, _, _, _, data = rotation
    first = [plane('aaaa01'), plane('aaaa02'), plane('aaaa03'), plane('aaaa04', lon=-106),
             plane('aaaa05', alt_baro='ground')]
    data['adsbfi'] = lambda number: first if number == 1 else [plane('aaaa06')]
    data['adsblol'] = [plane('aaaa01'), plane('aaaa02', dbFlags=8), dict(plane('aaaa03'), seen_pos=180)]
    result = run(0)
    assert {r['identity'] for r in result['events']} == {'ICAO AAAA01', 'ICAO AAAA03', 'ICAO AAAA04', 'ICAO AAAA06'}
    assert not differences(result)
    assert result['air_check']['only_fi'] == 0
    assert result['air_check']['shared'] == 1
    assert len(result['ground']) == 1


@pytest.mark.parametrize('bad', ['empty', 'clock', 'failed'])
def test_bad_pair_does_not_create_absence(rotation, bad):
    run, _, _, calls, offsets, data = rotation
    if bad == 'clock':
        offsets['adsblol'] = -31
    else:
        data['adsblol'] = None if bad == 'failed' else []
    report = run(0)
    assert not differences(report) and not report['last_seen']
    assert 'compared_at' not in report and 'shared' not in report['air_check']
    assert any(r['source'] == 'adsbfi' for r in report['events'])
    if bad == 'failed':
        assert report['air_check']['error'] == 'HTTP 429'
        assert report['air_check']['next'] == NOW + 750
        assert run(500)['air_check']['index'] == 1
        assert len(calls['adsblol']) == 1
        data['adsblol'] = [plane('aaaa01')]
        result = run(751)
        assert result['air_check']['shared'] == 1
        assert calls['adsblol'][0] == calls['adsblol'][1]


def test_last_seen_requires_coverage(rotation):
    run, _, region, _, _, data = rotation
    lat, lon, _ = searches(region)[1]
    data['adsbfi'] += [plane('aaaa09', lat, lon)]
    run(0)
    data['adsbfi'] = data['adsblol'] = [plane('aaaa10', lat, lon)]
    report = run(INTERVAL)
    assert [row['identity'] for row in report['last_seen']] == ['ICAO AAAA09']
    assert covers(report['air_check'], report['last_seen'][0])


def test_mode_switch_and_expiry(rotation):
    run, _, region, _, _, _ = rotation
    assert differences(run(0))
    assert 'compared_at' not in run(INTERVAL + 61, update=False)
    region['rotate_comparisons'] = False
    report = run(10, update=False)
    assert 'air_check' not in report and 'compared_at' not in report and not differences(report)
    assert all(r['feeds'] == ['adsbfi'] for r in report['events'])


def test_require_two_sources(tmp_path):
    profile = tmp_path / 'region.json'
    profile.write_text(json.dumps(dict(REGION, compare_aircraft=False)))
    with pytest.raises(ValueError, match='Enable aircraft comparison'):
        load_region(profile)


def test_keep_exclusions_until_the_same_area_is_checked(rotation):
    run, _, region, _, _, data = rotation
    data['adsblol'].append(plane('aaaa02', dbFlags=8))
    assert 'ICAO AAAA02' not in str(run(0))
    data['adsblol'].pop()
    for i in range(1, len(searches(region))):
        assert 'ICAO AAAA02' not in str(run(i * INTERVAL))
    assert 'ICAO AAAA02' in differences(run(len(searches(region)) * INTERVAL))
