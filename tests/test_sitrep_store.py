import math
import sqlite3
import urllib.error

import pytest

from sitrep.collector import collect, retry_after
from test_regions import sample_region
from sitrep.store import WEEK, check, connect, current_reports, failure, ingest, review, snapshot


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


@pytest.mark.parametrize('setting', ['show_saved_traffic', 'compact_controls'])
def test_map_setting(database, setting):
    assert setting not in snapshot(database, REGION, [], NOW)['region']
    for value in (True, False):
        area = dict(REGION, **{setting: value})
        report = snapshot(database, area, [], NOW)
        assert report['region'].get(setting, False) is value
        assert (setting in report['region']) is value
        assert not report['events']


@pytest.mark.parametrize('category', ['aviation', 'maritime'])
def test_saved_traffic_export(database, category):
    source = dict(SOURCE, category=category, max_age=120)
    item = dict(ITEM, metric='transport', precision='point', status='measured', identity='Sample 1',
                geometry=dict(type='Point', coordinates=[-80, 26]))
    area = dict(REGION, show_saved_traffic=True)
    ingest(database, source, area, [item], NOW)
    live = snapshot(database, area, [source], NOW)['events'][0]
    assert 'stale' not in live
    for offset in (91, 900, WEEK * 2):
        assert not current_reports(database, area, [source], NOW + offset)['events']
        saved = snapshot(database, area, [source], NOW + offset)
        assert saved['events'] == [dict(live, stale=True)]
        assert 'private' not in str(saved)
        assert saved['sources'][0]['success'] == NOW
    smaller = dict(area, **{category + '_bbox': REGION['bbox']})
    assert not snapshot(database, smaller, [source], NOW + 900)['events']
    assert not snapshot(database, area, [], NOW + 900)['events']
    assert not snapshot(database, dict(area, layers=['news']), [source], NOW + 900)['events']
    review(database, live['id'], 'hidden', now=NOW + 901)
    assert not snapshot(database, area, [source], NOW + 902)['events']


def test_saved_traffic_retains_only_the_last_sample(database):
    area = dict(REGION, show_saved_traffic=True)
    source = dict(SOURCE, id='traffic', category='aviation', max_age=120)
    item = dict(ITEM, metric='transport', precision='point', identity='Sample 1',
                geometry=dict(type='Point', coordinates=[-80, 22]))
    ingest(database, SOURCE, area, [ITEM], NOW)
    ingest(database, source, area, [item, dict(item, id='other', identity='Sample 2')], NOW)
    ingest(database, source, area, [dict(item, time=NOW + 20)], NOW + 20)
    failure(database, source, NOW + 320, 'HTTP 429')
    saved = snapshot(database, area, [source, SOURCE], NOW + WEEK * 2)
    assert len(saved['events']) == 1
    assert saved['events'][0]['time'] == NOW + 20
    assert saved['events'][0]['stale']
    assert not snapshot(database, REGION, [source, SOURCE], NOW + WEEK * 2)['events']


@pytest.mark.parametrize('category', ['aviation', 'maritime'])
def test_saved_traffic_failure(database, category):
    source = dict(SOURCE, category=category, max_age=120)
    item = dict(ITEM, metric='transport', precision='point', identity='Sample 1',
                geometry=dict(type='Point', coordinates=[-80, 22]))
    area = dict(REGION, show_saved_traffic=True)
    ingest(database, source, area, [item], NOW)
    failure(database, source, NOW + 10, 'HTTP 429', retry=500)
    report = snapshot(database, area, [source], NOW + 10)
    assert report['events'][0]['stale']
    assert report['events'][0]['time'] == item['time']
    assert report['sources'][0]['error'] == 'HTTP 429'
    assert report['sources'][0]['checked'] == NOW + 10
    assert report['sources'][0]['success'] == NOW
    assert check(database, source['id'])['due'] == NOW + 510
    assert not current_reports(database, area, [source], NOW + 10)['events']
    assert not snapshot(database, REGION, [source], NOW + 10)['events']
    ingest(database, source, area, [dict(item, time=NOW + 510)], NOW + 510)
    assert 'stale' not in snapshot(database, area, [source], NOW + 510)['events'][0]
    ingest(database, source, area, [], NOW + 810)
    failure(database, source, NOW + 1110, 'Connection failed')
    assert not snapshot(database, area, [source], NOW + 1110)['events']


def test_saved_ground_traffic(database):
    area = dict(REGION, show_saved_traffic=True, include_ground=True)
    source = dict(SOURCE, category='aviation', max_age=120)
    item = dict(ITEM, metric='transport', precision='point', identity='Sample 1', ground=True,
                geometry=dict(type='Point', coordinates=[-80, 22]))
    ingest(database, source, area, [item], NOW)
    report = snapshot(database, area, [source], NOW + 900)
    assert not report['events'] and report['ground'][0]['stale']
    assert report['ground'][0]['category'] == 'ground'
    report = snapshot(database, dict(area, include_ground=False), [source], NOW + 900)
    assert not report['events'] and 'ground' not in report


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


def test_saved_aircraft_comparison(database, air_checks):
    feeds, run = air_checks
    area = dict(REGION, compare_aircraft=True, show_saved_traffic=True)
    _, live = run(0, area)
    report, rows = run(150, area, False)
    assert len(report['events']) == len(rows) == len(live)
    assert all(row['stale'] and row['time'] == NOW - 1 for row in rows.values())
    assert not any('missing_feed' in row for row in rows.values())
    report, rows = run(150, area)
    assert len(report['events']) == len(rows) == len(live)
    assert {key for key, row in rows.items() if row.get('stale')} == {'ICAO AAAA03'}
    review(database, live['ICAO AAAA01']['id'], 'hidden', now=NOW + 151)
    feeds['adsbfi'].append(dict(feeds['adsbfi'][0], hex='aaaa03', dbFlags=8))
    run(200, area)
    report, rows = run(400, area, False)
    assert list(rows) == ['ICAO AAAA02'] and rows['ICAO AAAA02']['stale']
    changed = dict(area, aviation_bbox=REGION['bbox'])
    assert not run(400, changed, False)[0]['events']


def test_saved_aircraft_feed_failure(air_checks):
    feeds, run = air_checks
    area = dict(REGION, compare_aircraft=True, show_saved_traffic=True)
    run(0, area)
    feeds['adsblol'] = None
    report, rows = run(1440, area)
    assert report['sources'][1]['error'] == 'Connection failed'
    assert 'compared_at' not in report and len(report['events']) == 3
    assert not any('missing_feed' in row for row in rows.values())
    assert rows['ICAO AAAA01']['feeds'] == ['adsbfi']
    assert {key for key, row in rows.items() if row.get('stale')} == {'ICAO AAAA03'}
    feeds['adsblol'] = []
    report, rows = run(2880, area)
    assert report['sources'][1]['count'] == 0
    assert set(rows) == {'ICAO AAAA01', 'ICAO AAAA02'}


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


def test_track_after_aircraft_comparison(database, air_checks):
    feeds, run = air_checks
    area = dict(REGION, publish_tracks=True, compare_aircraft=True)
    feeds['adsbfi'][0].update(alt_baro=12000, alt_geom=11900)
    _, rows = run(0, area)
    assert all('track' not in row for row in rows.values())
    feeds['adsbfi'][0].update(lon=-79.01, alt_baro=None, alt_geom=12500)
    feeds['adsbfi'][1].update(lon=-79.03, dbFlags=8)
    _, rows = run(40, area)
    shared = rows['ICAO AAAA01']
    assert shared['track'] == [[NOW - 1, -79, 22], [NOW + 39, -79.01, 22]]
    assert shared['track_altitudes_ft'] == [12000, 12500]
    assert 'ICAO AAAA02' not in rows and 'track' not in rows['ICAO AAAA03']
    review(database, shared['id'], 'hidden', now=NOW + 41)
    assert database.execute('SELECT count(*) FROM aircraft_altitudes').fetchone()[0] == 0
    _, rows = run(80, area)
    assert 'ICAO AAAA01' not in rows
    review(database, shared['id'], 'reported', now=NOW + 81)
    _, rows = run(120, area)
    assert 'track' not in rows['ICAO AAAA01']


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


@pytest.mark.parametrize('category, interval, radius, expiry', [('aviation', 35, .02, 100), ('maritime', 75, .003, 360)])
def test_turn_history(database, category, interval, radius, expiry):
    source = dict(SOURCE, category=category, interval=interval, max_age=1800)
    item = dict(ITEM, metric='transport', precision='point', identity='One', classification='unknown', altitude_ft=0)

    def worker(source, region, fetch, now):
        angle = (now - NOW) * math.pi / (4 * interval)
        xy = [-80 + radius * math.cos(angle), 22 + radius * math.sin(angle)]
        return [dict(item, time=now, geometry=dict(type='Point', coordinates=xy))]

    for index in range(9):
        stamp = NOW + interval * index
        collect(database, REGION, [(source, worker)], stamp)
        event = snapshot(database, REGION, [source], stamp)['events'][0]
        if index < 6:
            assert 'circling' not in event
    assert event['circling']['direction'] == 'counterclockwise'
    assert event['circling']['samples'] >= 7 and event['circling']['end'] == stamp
    assert event['circling']['expires'] == stamp + expiry
    assert {'positions', 'track', 'track_altitudes_ft'}.isdisjoint(event)
    enabled = dict(REGION, publish_tracks=True)
    published = snapshot(database, enabled, [source], stamp)['events'][0]
    track = published['track']
    assert [point[0] for point in track] == [NOW + i * interval for i in range(9)]
    assert track[-1] == [stamp, *event['geometry']['coordinates']]
    if category == 'aviation':
        assert published['track_altitudes_ft'] == [0] * len(track)
    else:
        assert 'track_altitudes_ft' not in published
    turn = published['circling']
    assert turn == event['circling'] and track[-turn['samples']][0] == turn['start']
    changed = dict(enabled, **{category + '_bbox': [-81, 21, -79, 23]})
    assert {'circling', 'track'}.isdisjoint(snapshot(database, changed, [source], stamp)['events'][0])
    expired = snapshot(database, enabled, [source], stamp + expiry + 1)['events']
    assert all({'circling', 'track'}.isdisjoint(row) for row in expired)
    collect(database, REGION, [(source, worker)], stamp + 7300)
    assert database.execute('SELECT count(*) FROM positions').fetchone()[0] == 1
    assert database.execute('SELECT count(*) FROM aircraft_altitudes').fetchone()[0] == (category == 'aviation')
    assert 'circling' not in snapshot(database, REGION, [source], stamp + 7300)['events'][0]


def test_track_altitude_gaps(database):
    region = dict(REGION, publish_tracks=True, include_ground=True)
    source = dict(SOURCE, category='aviation', interval=30)
    item = dict(ITEM, metric='transport', precision='point', identity='One', track_altitudes_ft=[123])

    def update(offset, altitude, lon=-80):
        point = dict(type='Point', coordinates=[lon, 22])
        record = dict(item, geometry=point, time=NOW + offset, altitude_ft=altitude)
        ground = dict(record, id='other', identity='Two', ground=True)
        collect(database, region, [(source, lambda *args: [record, ground])], NOW + offset)
        report = snapshot(database, region, [source], NOW + offset)
        assert 'track_altitudes_ft' not in report['ground'][0]
        return report['events'][0]

    assert 'track_altitudes_ft' not in update(0, None)
    assert 'track_altitudes_ft' not in update(30, True)
    assert update(60, 300)['track_altitudes_ft'] == [None, None, 300]
    assert update(90, 100001)['track_altitudes_ft'] == [None, None, 300, None]
    assert 'track_altitudes_ft' not in update(240, -100)
    row = update(270, 0)
    assert row['track'] == [[NOW + 240, -80, 22], [NOW + 270, -80, 22]]
    assert row['track_altitudes_ft'] == [-100, 0]
    assert 'track_altitudes_ft' not in update(300, 900, -79)
    assert update(330, None, -79)['track_altitudes_ft'] == [900, None]
    assert database.execute('SELECT count(*) FROM aircraft_altitudes').fetchone()[0] == 4


def test_legacy_positions(tmp_path):
    from sitrep.store import scope
    from sitrep.tracks import _craft, mark_turns, save_positions

    path = tmp_path / 'old.db'
    region = dict(REGION, publish_tracks=True)
    row = dict(category='aviation', metric='transport', identity='One', time=NOW, altitude_ft=800,
               geometry=dict(type='Point', coordinates=[-80, 22]))
    key = ('aviation', scope(region), _craft(row))
    legacy = sqlite3.connect(path)
    with legacy:
        legacy.execute('CREATE TABLE positions (category TEXT, area TEXT, craft TEXT, observed INTEGER, '
                       'lon REAL, lat REAL, PRIMARY KEY(category, area, craft, observed)) WITHOUT ROWID')
        legacy.execute('INSERT INTO positions VALUES(?,?,?,?,?,?)', (*key, NOW - 30, -80.01, 22))
    legacy.close()
    db = connect(path)
    try:
        save_positions(db, region, [row], NOW)
        mark_turns(db, region, [row], NOW)
        assert row['track'] == [[NOW - 30, -80.01, 22], [NOW, -80, 22]]
        assert row['track_altitudes_ft'] == [None, 800]
        with db:
            db.execute('INSERT OR REPLACE INTO positions VALUES(?,?,?,?,?,?)', (*key, NOW, -80.02, 22))
        assert db.execute('SELECT count(*) FROM positions').fetchone()[0] == 2
        assert db.execute('SELECT count(*) FROM aircraft_altitudes').fetchone()[0] == 0
    finally:
        db.close()


@pytest.mark.parametrize('category, gap', [('aviation', 100), ('maritime', 360)])
def test_track_breaks(database, category, gap):
    region = dict(REGION, publish_tracks=True)
    source = dict(SOURCE, category=category, interval=30)
    item = dict(ITEM, metric='transport', precision='point', identity='One', track=[[NOW, 0, 0]])

    def update(offset, longitude):
        point = dict(type='Point', coordinates=[longitude, 22])
        record = dict(item, geometry=point, time=NOW + offset)
        collect(database, region, [(source, lambda *args: [record])], NOW + offset)
        return snapshot(database, region, [source], NOW + offset)['events'][0].get('track')

    assert update(0, -80) is None
    assert len(update(30, -80.001)) == 2
    assert update(60, -79) is None
    assert update(90, -79.001) == [[NOW + 60, -79, 22], [NOW + 90, -79.001, 22]]
    assert update(91 + gap, -79.002) is None
    assert len(update(121 + gap, -79.003)) == 2


def test_ambiguous_tracks(database):
    region = dict(REGION, publish_tracks=True)
    source = dict(SOURCE, category='maritime', interval=60)

    def worker(source, region, fetch, now):
        labels = ['One', ' ONE ', 'unknown', 'Two']
        return [dict(ITEM, id=index, metric='transport', precision='point', identity=label, time=now,
                     geometry=dict(type='Point', coordinates=[-80 + index / 10, 22 + (now-NOW) / 60000]))
                for index, label in enumerate(labels)]

    for stamp in (NOW, NOW + 60):
        collect(database, region, [(source, worker)], stamp)
    rows = snapshot(database, region, [source], stamp)['events']
    assert len(rows) == 4 and [row['identity'] for row in rows if 'track' in row] == ['Two']
