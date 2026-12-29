import json

import pytest

from sitrep import layers
from sitrep.collector import collect
from test_regions import sample_region
from sitrep.store import connect, review, snapshot


NOW = 1777000000
PLANE = dict(hex='abcd12', flight='TEST', lat=22, lon=-79, seen_pos=1, alt_baro=12000)


@pytest.fixture
def scans(tmp_path, monkeypatch):
    monkeypatch.setattr(layers.time, 'sleep', lambda delay: None)
    region = dict(sample_region(), compare_aircraft=True, publish_tracks=True, publish_last_seen=True)
    records = {key: [dict(PLANE), dict(PLANE, hex='abcd34', lat=23)] for key in layers.AIR_FEEDS}
    offsets = {key: 0 for key in layers.AIR_FEEDS}
    db = connect(tmp_path / 'air.db')

    def worker(source, area, fetch, now):
        key = source['id']
        if records[key] is None:
            raise TimeoutError
        data = json.dumps(dict(now=(now + offsets[key]) * 1000, ac=records[key]))
        return layers.collect(source, area, lambda url: data, now)

    def run(offset, update=True, area=region):
        sources = [s for s in layers.sources(area) if s['category'] == 'aviation']
        for source in sources:
            if source['id'] == 'adsblol':
                source['interval'] = 180
        if update:
            collect(db, area, [(s, worker) for s in sources], NOW + offset)
        return snapshot(db, area, sources, NOW + offset)

    yield run, region, records, offsets, db
    db.close()


def missing(scans):
    run, _, records, _, _ = scans
    run(0)
    records['adsbfi'][0]['lon'] = -79.02
    run(40)
    for feed in records.values():
        feed.pop(0)
    assert not run(170)['last_seen']
    return run(210)


def test_confirmed_absence(scans):
    run, region, records, _, _ = scans
    report = missing(scans)
    assert len(report['events']) == 1
    pin, = report['last_seen']
    assert pin['identity'] == 'ICAO ABCD12'
    assert pin['id'].startswith('last-adsbfi-')
    assert pin['time'] == pin['last_seen'] == NOW + 39
    assert pin['absent_at'] == NOW + 210
    assert pin['checked_feeds'] == ['adsbfi', 'adsblol']
    assert pin['geometry']['coordinates'] == [-79.02, 22]
    assert pin['track'] == [[NOW - 1, -79, 22], [NOW + 39, -79.02, 22]]
    assert pin['track_altitudes_ft'] == [12000, 12000]
    assert 'missing_feed' not in pin and 'circling' not in pin
    assert run(250)['last_seen'][0]['absent_at'] == pin['absent_at']
    hidden = run(250, False, dict(region, publish_tracks=False))['last_seen'][0]
    assert {'track', 'track_altitudes_ft'}.isdisjoint(hidden)
    assert not run(250, False, dict(region, aviation_bbox=region['bbox']))['last_seen']
    assert 'last_seen' not in run(250, False, dict(region, publish_last_seen=False))
    records['adsbfi'].append(PLANE)
    report = run(290)
    assert not report['last_seen']
    assert any(r['identity'] == pin['identity'] for r in report['events'])


def test_missing_from_one_feed(scans):
    run, _, records, _, _ = scans
    run(0)
    records['adsbfi'].pop(0)
    report = run(180)
    assert any(r.get('missing_feed') == 'adsbfi' for r in report['events'])
    assert not report['last_seen']
    assert not run(325)['last_seen']


@pytest.mark.parametrize('bad', [{'alt_baro': 'ground'}, {'lon': -50}, {'seen_pos': 300}, {'dbFlags': 8}])
def test_seen_without_an_airborne_position(scans, bad):
    run, _, records, _, _ = scans
    missing(scans)
    records['adsbfi'].append(dict(PLANE, **bad))
    assert not run(250)['last_seen']
    records['adsbfi'].pop()
    assert not run(400)['last_seen']


@pytest.mark.parametrize('unavailable', ['error', 'empty', 'skew'])
def test_suppress_failed_or_incomplete_feed(scans, unavailable):
    run, _, records, offsets, _ = scans
    missing(scans)
    if unavailable == 'skew':
        offsets['adsblol'] = -40
    else:
        records['adsblol'] = None if unavailable == 'error' else []
    assert not run(400)['last_seen']
    assert not run(440)['last_seen']


def test_hide_last_position(scans):
    run, _, _, _, db = scans
    pin, = missing(scans)['last_seen']
    review(db, pin['id'], 'hidden', now=NOW + 211)
    assert not run(212, False)['last_seen']
    assert not run(400)['last_seen']


def test_expire_last_position(scans):
    run, _, _, _, _ = scans
    pin, = missing(scans)['last_seen']
    assert not run(pin['expires'] - NOW, False)['last_seen']
    for stamp in range(250, 930, 40):
        assert run(stamp)['last_seen']
    assert not run(939, False)['last_seen']
    assert not run(950)['last_seen']


def test_single_source(scans):
    run, region, records, _, _ = scans
    region.update(compare_aircraft=False, aircraft_source='adsbfi')
    run(0)
    records['adsbfi'].pop(0)
    assert not run(30)['last_seen']
    assert not run(120 - 1)['last_seen']
    pin, = run(150)['last_seen']
    assert pin['absent_at'] == NOW + 30
    assert pin['checked_feeds'] == ['adsbfi']
