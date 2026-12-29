import urllib.error

import pytest

from sitrep.collector import collect, retry_after
from test_regions import sample_region
from sitrep.store import WEEK, check, connect, ingest, review, snapshot


@pytest.fixture
def database(tmp_path):
    with connect(tmp_path / 'archive.db') as db:
        yield db
    db.close()


NOW = 1777000000
REGION = sample_region()
SOURCE = dict(id='sample', name='Test', url='https://example.org/', license='Test', interval=300,
              category='news', token='private')
ITEM = dict(id='abc', title='One report', time=NOW - 30, url='https://example.org/a', contact='private')


def test_export_filter(database):
    outside = dict(ITEM, id='out', precision='point', geometry=dict(type='Point', coordinates=[1, 2]))
    older = dict(ITEM, id='old', time=NOW - WEEK - 1, title='Old', url='https://example.org/b')
    copy = dict(ITEM, id='copy', title='New title', url=ITEM['url'] + '?utm_source=test')
    ingest(database, SOURCE, REGION, [outside, ITEM, older, copy], NOW)
    result = snapshot(database, REGION, [SOURCE], NOW)
    assert len(result['events']) == 1
    assert 'private' not in str(result)
    assert not snapshot(database, REGION, [], NOW)['events']
    assert database.execute('SELECT count(*) FROM events').fetchone()[0] == 3
    with pytest.raises(ValueError):
        ingest(database, SOURCE, REGION, [dict(ITEM, url='https://example.org/?token=test')], NOW)


def test_changes(database):
    def row():
        return snapshot(database, REGION, [SOURCE], NOW + 100)['events'][0]
    ingest(database, SOURCE, REGION, [ITEM], NOW)
    event = row()
    review(database, event['id'], 'verified', now=NOW + 10)
    ingest(database, SOURCE, REGION, [ITEM], NOW + 20)
    assert row()['status'] == 'verified' and row()['changed'] == NOW + 10
    ingest(database, SOURCE, REGION, [dict(ITEM, title='Two reports')], NOW + 30)
    assert row()['revision'] == 2 and row()['status'] == 'reported'
    assert row()['acquired'] == NOW and row()['changed'] == NOW + 30
    review(database, event['id'], 'corrected', 'Correction', NOW + 40)
    assert row()['title'] == 'Correction'
    review(database, event['id'], 'hidden', now=NOW + 50)
    assert not snapshot(database, REGION, [SOURCE], NOW + 60)['events']
    ingest(database, SOURCE, REGION, [dict(ITEM, title='Third report')], NOW + 70)
    assert not snapshot(database, REGION, [SOURCE], NOW + 80)['events']


def test_collection_and_backoff(database):
    def stop(*args):
        raise urllib.error.HTTPError('https://example.org', 429, 'Error', {'Retry-After': '500'}, None)
    collect(database, REGION, [(SOURCE, lambda *args: [ITEM])], NOW)
    collect(database, REGION, [(SOURCE, stop)], NOW + 1)
    assert check(database, 'sample')['checked'] == NOW
    collect(database, REGION, [(SOURCE, stop)], NOW + 300)
    result = snapshot(database, REGION, [SOURCE], NOW + 300)
    assert result['sources'][0]['error'] == 'HTTP 429'
    assert result['sources'][0]['success'] == NOW
    assert len(result['events']) == 1
    assert check(database, 'sample')['due'] == NOW + 800
    assert retry_after('Fri, 24 Apr 2026 03:06:40 GMT', NOW) >= 0
    collect(database, REGION, [(SOURCE, lambda *args: [])], NOW + 801)
    assert check(database, 'sample')['count'] == 0
    assert check(database, 'sample')['error'] is None


@pytest.mark.parametrize('category', ['aviation', 'maritime'])
def test_transport_sample(database, category):
    source = dict(SOURCE, category=category)
    item = dict(ITEM, metric='transport', precision='point', status='measured', classification='unknown',
                identity='Sample', basis='No classification.', geometry=dict(type='Point', coordinates=[-80, 22]))

    def rows(now):
        return snapshot(database, REGION, [source], now)['events']

    ingest(database, source, REGION, [item, dict(item, id='other')], NOW)
    assert len(rows(NOW)) == 2
    assert rows(NOW)[0]['basis'] == 'No classification.'
    assert 'contact' not in rows(NOW)[0]
    assert not rows(NOW + 900)
    moved = dict(item, geometry=dict(type='Point', coordinates=[-81, 22]), time=NOW + 20)
    ingest(database, source, REGION, [moved], NOW + 21)
    assert len(rows(NOW + 21)) == 1
    assert rows(NOW + 21)[0]['geometry'] == moved['geometry']
    assert database.execute('SELECT count(*) FROM history').fetchone()[0] == 0
    ingest(database, source, REGION, [item, dict(item, id='future', time=NOW + 23)], NOW + 22)
    assert rows(NOW + 22)[0]['geometry'] == moved['geometry']
    assert snapshot(database, REGION, [source], NOW + 22)['sources'][0]['count'] == 1
    ingest(database, source, REGION, [], NOW + 24)
    assert not rows(NOW + 24)
    assert snapshot(database, REGION, [source], NOW + 24)['sources'][0]['count'] == 0


@pytest.mark.parametrize('category', ['aviation', 'maritime'])
def test_aircraft_fields(database, category):
    source = dict(SOURCE, category=category)
    item = dict(ITEM, metric='transport', precision='point', geometry=dict(type='Point', coordinates=[-80, 22]))
    fields = dict(model='T001', rotorcraft=True, heading=0, altitude_ft=0, speed_kt=0)
    rows = [dict(item, **fields),
            dict(item, id='bad', model='Long description', rotorcraft=1, heading=360, altitude_ft=-3000, speed_kt=-1),
            dict(item, id='wrong', model=123, rotorcraft='yes', heading=False, altitude_ft=True, speed_kt=float('nan')),
            dict(item, id='high', heading=-1, altitude_ft=100001, speed_kt=float('inf'))]
    ingest(database, source, REGION, rows, NOW)
    events = snapshot(database, REGION, [source], NOW)['events']
    labels = [{key: event[key] for key in fields if key in event} for event in events]
    assert len(labels) == len(rows)
    assert [label for label in labels if label] == ([fields] if category == 'aviation' else [dict(heading=0, speed_kt=0)])


def test_aircraft_range_and_age(database):
    source = dict(SOURCE, category='aviation', max_age=120)
    item = dict(ITEM, metric='transport', precision='point', status='measured', classification='unknown',
                geometry=dict(type='Point', coordinates=[-80, 26]))
    ingest(database, source, REGION, [item], NOW)
    result = snapshot(database, REGION, [source], NOW)
    assert result['region']['bbox'][3] == 27
    assert result['sources'][0]['max_age'] == 120
    assert len(result['events']) == 1
    assert not snapshot(database, REGION, [source], NOW + 91)['events']
    assert not snapshot(database, REGION, [dict(source, category='news', id='other')], NOW)['events']
    small = dict(REGION, aviation_bbox=REGION['bbox'])
    assert not snapshot(database, small, [source], NOW)['events']


@pytest.fixture
def air_checks(database, monkeypatch):
    import json
    from sitrep import layers

    monkeypatch.setattr(layers.time, 'sleep', lambda delay: None)
    region = dict(REGION, compare_aircraft=True)
    plane = dict(lat=22, lon=-79, seen_pos=1)
    feeds = dict(adsbfi=[dict(plane, hex='aaaa01'), dict(plane, hex='aaaa02')],
                 adsblol=[dict(plane, hex='aaaa01'), dict(plane, hex='aaaa03')])

    def worker(source, area, fetch, now):
        rows = feeds[source['id']]
        if rows is None:
            raise TimeoutError
        data = json.dumps(dict(now=now * 1000, ac=rows))
        return layers.collect(source, area, lambda url: data, now)

    def run(offset, area=region, update=True):
        sources = [s for s in layers.sources(area) if s['category'] == 'aviation']
        if update:
            collect(database, area, [(s, worker) for s in sources], NOW + offset)
        report = snapshot(database, area, sources, NOW + offset)
        return report, {row['identity']: row for row in report['events']}

    return feeds, run


def test_aircraft_comparison_lifetime(database, air_checks):
    feeds, run = air_checks
    report, rows = run(0)
    assert len(report['events']) == 3 and report['compared_at'] == NOW
    assert rows['ICAO AAAA01']['feeds'] == ['adsbfi', 'adsblol']
    assert rows['ICAO AAAA02']['missing_feed'] == 'adsblol'
    assert rows['ICAO AAAA03']['missing_feed'] == 'adsbfi'
    feeds['adsbfi'].append(dict(feeds['adsbfi'][0], hex='aaaa04'))
    report, rows = run(40)
    assert check(database, 'adsblol')['checked'] == NOW
    assert report['compared_at'] == NOW and len(rows) == 4
    assert 'missing_feed' not in rows['ICAO AAAA04']
    assert rows['ICAO AAAA02']['compared_at'] == NOW
    assert rows['ICAO AAAA02']['comparison_feed'] == 'adsbfi'
    report, rows = run(150)
    assert 'ICAO AAAA03' not in rows
    assert rows['ICAO AAAA02']['missing_feed'] == 'adsblol'
    assert 'missing_feed' not in rows['ICAO AAAA01']
    run(1430)
    run(1440)
    assert check(database, 'adsblol')['checked'] == NOW
    report, rows = run(1501, update=False)
    assert 'compared_at' not in report and len(rows) == 3
    assert all('missing_feed' not in row for row in rows.values())
    report, rows = run(1501)
    assert report['compared_at'] == NOW + 1501
    assert rows['ICAO AAAA04']['missing_feed'] == 'adsblol'


def test_aircraft_comparison_failure(air_checks):
    feeds, run = air_checks
    run(0)
    feeds['adsblol'] = None
    report, rows = run(1440)
    assert report['sources'][1]['error'] == 'Connection failed'
    assert len(rows) == 2 and 'compared_at' not in report
    assert all('missing_feed' not in row for row in rows.values())
    report, rows = run(1480)
    assert 'compared_at' not in report and len(rows) == 2
    feeds['adsblol'] = feeds['adsbfi']
    report, rows = run(2880)
    assert report['compared_at'] == NOW + 2880
    assert all('missing_feed' not in row for row in rows.values())


def test_aircraft_comparison_area(air_checks):
    _, run = air_checks
    run(0)
    area = dict(REGION, compare_aircraft=True, aviation_bbox=REGION['bbox'])
    report, rows = run(40, area)
    assert 'compared_at' not in report and len(rows) == 2
    assert all(row['feeds'] == ['adsbfi'] and 'missing_feed' not in row for row in rows.values())


def test_unpaired_aircraft_update(air_checks):
    feeds, run = air_checks
    run(0)
    feeds['adsbfi'].append(dict(feeds['adsbfi'][0], hex='aaaa04'))
    report, rows = run(30)
    assert report['compared_at'] == NOW
    assert 'missing_feed' not in rows['ICAO AAAA04']
    current = feeds['adsbfi']
    feeds['adsbfi'] = None
    run(60)
    feeds['adsbfi'] = current
    report, rows = run(185)
    assert 'compared_at' not in report and rows
    assert all('missing_feed' not in row for row in rows.values())


def test_aircraft_comparison_hidden(database, air_checks):
    feeds, run = air_checks
    feeds['adsblol'].append(dict(feeds['adsbfi'][1], dbFlags=8))
    report, rows = run(0)
    assert 'aaaa02' not in str(report).lower()
    review(database, rows['ICAO AAAA01']['id'], 'hidden', now=NOW + 1)
    report, rows = run(40)
    assert set(rows) == {'ICAO AAAA03'}
    assert 'aaaa01' not in str(report).lower() and 'aaaa02' not in str(report).lower()


def test_vessel_details_and_coverage(database):
    import json
    from sitrep.layers import collect as sample, sources

    source = next(s for s in sources(REGION) if s['category'] == 'maritime')
    props = dict(kind='vessel', type=37, name='Leisure boat', source='udp:private',
                 operator='Example', flag='bs', heading=511, cog=124.7, sog=3.1)
    from datetime import datetime, timezone
    props['position_at'] = datetime.fromtimestamp(NOW-20, timezone.utc).isoformat()
    def read(**changes):
        ship = dict(type='Feature', id=311123456, properties=dict(props, **changes),
                    geometry=dict(type='Point', coordinates=[-80, 26.1]))
        data = dict(type='FeatureCollection', features=[ship],
                    attribution={'udp': 'Open Waters AIS (https://openwaters.io/ais/)'})
        return sample(source, REGION, lambda *args, **kwargs: json.dumps(data), NOW)

    assert not read(license='unknown')
    assert not read(mmsi=311123457)
    assert not read(source='aishub')
    assert read(type=35)[0]['classification'] == 'military'
    assert read(type=55)[0]['classification'] == 'unknown'
    assert 'flag' not in read(flag='bad')[0]
    assert 'speed_kt' not in read(sog=102.3)[0]
    assert 'heading' not in read(cog=360)[0]
    ingest(database, source, REGION, read(), NOW)
    ship, = snapshot(database, REGION, [source], NOW)['events']
    assert ship['role'] == 'Pleasure craft' and ship['classification'] == 'civilian'
    assert ship['operator'] == 'Example' and ship['flag'] == 'BS'
    assert ship['heading'] == 125 and ship['speed_kt'] == 3.1
    assert ship['receiver'] == 'udp' and ship['vessel_name'] == 'Leisure boat'
    assert not snapshot(database, REGION, [source], NOW+1801)['events']
