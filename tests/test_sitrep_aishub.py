import json
from contextlib import closing

import pytest

from sitrep import layers
from sitrep.collector import collect
from sitrep.publish import export
from sitrep.regions import load_region
from test_regions import sample_region
from sitrep.store import connect, failure, ingest, snapshot
from test_sitrep_layers import NOW, _feature, _geo, _run, _source


CREDIT = 'Open Waters AIS (https://openwaters.io/ais/). AISHub (https://www.aishub.net)'
REGION = dict(sample_region(), aishub_counts=True, maritime_bbox=[-81, 20, -77, 24],
              aviation_bbox=[-85, 19, -74, 27])


def ship(key, code=35, lon=-79.223344, **fields):
    data = dict(kind='vessel', source='aishub', name='Private vessel', mmsi=key,
                type=code, position_at='2026-01-03T11:59:00Z')
    data.update(fields)
    return _feature(key, lon, 21.334455, **data)


def response(*rows):
    return dict(_geo(*rows), attribution=dict(aishub=CREDIT))


def test_aggregate_only(tmp_path):
    data = response(
        ship(123456780), ship(123456780, 55, position_at='2026-01-03T11:58:00Z'),
        ship(123456781, 55), ship(123456782, 30), ship(123456783, None),
        ship(123456784), ship(123456784, 37, source='udp:sample', license='CC0-1.0',
                              name='Volunteer record', lon=-79.5),
        ship(123456785, lon=-83), ship(123456786, nav_status=14), ship(123456786),
        ship(123456787, type=161), ship(123456788, source='aisstream'),
        ship(123456789, kind='sar'), ship(123456790, mmsi='999999999'), ship('bad'),
        ship(123456791, position_at='2026-01-03T11:29:00Z'),
        ship(123456792, position_at='2026-01-03T12:00:02Z'),
        ship(123456793, license='unknown'), ship(123456794, code=True))
    calls = []

    def worker(source, region, fetch, now):
        def read(url, headers):
            calls.append(url)
            return json.dumps(data).encode()
        return layers.collect(source, region, read, now)

    source = _source('openwaters', REGION)
    with closing(connect(tmp_path / 'archive.db')) as db:
        collect(db, REGION, [(source, worker)], NOW)
        assert len(calls) == 1
        output = tmp_path / 'public'
        assert export(db, REGION, [source], output, NOW + 40) == 1
        latest = json.loads((output / 'data/latest.json').read_bytes())
        public = (output / latest['snapshot']).read_text()
        report = json.loads(public)
        assert report['aishub'] == dict(time=NOW, expires=NOW + 240, total=4,
                                       government=2, military=1, law_enforcement=1)
        assert report['sources'][0]['count'] == 1
        assert report['events'][0]['vessel_name'] == 'Volunteer record'
        assert db.execute('SELECT count(*) FROM positions').fetchone()[0] == 1
        stored = ''.join(db.iterdump())
        for field in ('123456780', '123456781', 'Private vessel', '-79.223344'):
            assert field not in stored and field not in public
        assert 'aishub' not in snapshot(db, REGION, [], NOW + 50)
        disabled = dict(REGION, aishub_counts=False)
        assert 'aishub' not in snapshot(db, disabled, [source], NOW + 50)
        other = dict(REGION, maritime_bbox=[-80, 20, -77, 23])
        assert 'aishub' not in snapshot(db, other, [source], NOW + 50)
        assert 'aishub' not in snapshot(db, REGION, [source], NOW + 240)
        failure(db, source, NOW + 60, 'Connection failed')
        assert 'aishub' not in snapshot(db, REGION, [source], NOW + 60)


@pytest.mark.parametrize('data', [
    _geo(ship(123456780)),
    dict(response(ship(123456780)), attribution={'aishub': 'Other provider'}),
    response(),
    response(ship(123456780, position_at='2026-01-03T10:00:00Z')),
    response(ship(123456780, lon=-82)),
])
def test_unavailable_sample(data):
    items, _ = _run('openwaters', data, REGION)
    assert not items and not getattr(items, 'aishub', None)


def test_complete_sample_only():
    data = response(ship(123456780, 70))
    for region in [sample_region(), dict(REGION, maritime_bbox=[-86, 17, -73, 27])]:
        items, _ = _run('openwaters', data, region)
        assert not items and not getattr(items, 'aishub', None)
    items, _ = _run('openwaters', data, REGION)
    assert not items and items.aishub == (NOW, 1, 0, 0)


def test_missing_sample_clears_previous_count(tmp_path):
    source = _source('openwaters', REGION)
    with closing(connect(tmp_path / 'archive.db')) as db:
        rows, _ = _run('openwaters', response(ship(123456780, 70)), REGION)
        assert ingest(db, source, REGION, rows, NOW + 2) == 0
        counts = snapshot(db, REGION, [source], NOW + 5)['aishub']
        assert counts['time'] == NOW and counts['total'] == 1 and counts['government'] == 0
        ingest(db, source, REGION, [], NOW + 60)
        assert 'aishub' not in snapshot(db, REGION, [source], NOW + 60)


def test_boolean_option(tmp_path):
    profile = tmp_path / 'region.json'
    profile.write_text(json.dumps(dict(REGION, aishub_counts='true')))
    with pytest.raises(ValueError, match='aishub_counts'):
        load_region(str(profile))
