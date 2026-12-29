from datetime import datetime, timezone
from http.client import IncompleteRead
import json
from unittest.mock import MagicMock

import pytest

from sitrep import airspace as air
from sitrep.aircraft import classify
from sitrep.layers import position_quality


NOW = int(datetime(2024, 1, 2, 1, tzinfo=timezone.utc).timestamp())
REGION = dict(id='sample', country='US', airspace=dict(states=['XX'], centers=['ZZZ']))


def feeds():
    polygon = [[[0, 0], [1000, 0], [0, 1000], [0, 0]]]
    shape = dict(properties={'NOTAM_KEY': '1/0001-1-FDC-F'}, geometry=dict(type='Polygon', coordinates=polygon))
    item = dict(notam_id='1/0001', description='Sample field', type='SECURITY', state='XX')
    notice = ('FDC 1/0001 Issue Date : January 01, 2024 at 0210 UTC '
              'Beginning Date and Time : Effective Immediately Ending Date and Time : Permanent '
              'Altitude: From the surface to 1000 feet MSL ENDSECTION1')
    routes = ('Current Reroutes ATCSCC ADVZY 011 DCC 01/01/2024 FCA RQD NAME: FCA002:TEST '
              'CONSTRAINED AREA: ZZZ/XXX VALID: FCA ENTRY TIME FROM 012000 TO 020200')
    return {air.LIST: json.dumps([item, item]).encode(),
            air.SHAPES: json.dumps(dict(type='FeatureCollection', features=[shape, shape])).encode(),
            air.DETAIL + '1/0001': json.dumps([dict(notam_id='1/0001', text=notice)]).encode(),
            air.ROUTES: routes.encode()}


def test_airspace_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(air.common, 'CACHE', tmp_path)
    sample = feeds()
    calls = []

    def get(url):
        calls.append(url)
        return sample[url]

    air.refresh_airspace(REGION, NOW, get)
    air.refresh_airspace(REGION, NOW + 1, get)
    assert len(calls) == 4
    saved = air.read_airspace(REGION, NOW)
    assert saved['complete']
    notice, route = saved['notices']
    assert notice['status'] == route['status'] == 'active'
    assert notice['number'] == 'FDC 1/0001' and notice['permanent']
    assert notice['altitude'].endswith('feet MSL')
    assert len(notice['geometry']['coordinates']) == 2
    assert notice['geometry']['coordinates'][0][0][1] == [0.008983, 0.0]
    assert route['ends'] == NOW + 3600
    assert 'advn=11' in route['url']
    assert not air.read_airspace(REGION, NOW + 2000)['complete']
    assert all(not f.stat().st_mode & 0o077 for f in tmp_path.rglob('*') if f.is_file())
    changed = dict(REGION, airspace=dict(states=['ZZ']))
    assert not air.read_airspace(changed, NOW)['notices']
    sample[air.LIST] = b'Bad response'
    air.refresh_airspace(REGION, NOW + 950, get)
    failed = air.read_airspace(REGION, NOW + 950)
    assert not failed['complete'] and failed['notices'][0]['status'] == 'unknown'
    assert failed['sources'][0]['success'] == NOW


def test_repeated_windows():
    row = air.schedule('Beginning Date and Time : January 01, 2024 UTC Ending Date and Time : January 03, 2024 UTC '
                       'Effective Date(s): In UTC: 2100 to 0200 UTC Daily starting January 1 and ending January 3. In Local')
    assert len(row['windows']) == 2
    assert air.status(row, NOW) == 'active'
    assert air.status(row, NOW + 3600) == 'scheduled'
    assert air.status(row, NOW + 90000) == 'expired'
    assert air.status(dict(row, status='cancelled'), NOW) == 'cancelled'
    assert air.status(dict(starts=NOW), NOW) == 'unknown'
    assert not air.schedule('Beginning Date and Time : January 01, 2024 UTC Ending Date and Time : Permanent')


def test_missing_detail(monkeypatch, tmp_path):
    monkeypatch.setattr(air.common, 'CACHE', tmp_path)
    sample = feeds()
    del sample[air.DETAIL + '1/0001']
    air.refresh_airspace(REGION, NOW, sample.__getitem__)
    saved = air.read_airspace(REGION, NOW)
    assert not saved['complete']
    assert saved['notices'][0]['status'] == 'unknown'
    assert saved['notices'][1]['status'] == 'active'


def test_country_notice(monkeypatch, tmp_path):
    monkeypatch.setattr(air.common, 'CACHE', tmp_path)
    region = dict(id='example', country='EX', airspace=dict(sections=['XX']))
    pdf = air.FAA + '/notice.pdf'
    document = (f'<h2 id="restrictXX">Example</h2><a href="{pdf}">KICZ NOTAM A0001/24 - Limits</a>'
                '<a href="https://www.faa.gov/info">Other official information</a>'
                'Last updated: Monday, January 1, 2024')
    monkeypatch.setattr(air, 'pdf_text', lambda data: 'KICZ A0001/24 SFC - UNL: 01 JAN 0100 UTC 2024 UNTIL 02 JAN 0200 UTC 2024')
    air.refresh_airspace(region, NOW, {air.FAA: document.encode(), pdf: b'notice'}.__getitem__)
    report = air.read_airspace(region, NOW)
    assert report['complete']
    first, second = report['notices']
    assert first['status'] == 'active' and first['altitude'] == 'SFC - UNL'
    assert second['status'] == 'unknown' and second['kind'] == 'index'
    assert air.read_airspace(region, NOW+3600)['notices'][0]['status'] == 'expired'


def test_airspace_limits():
    for value in (dict(states=['../XX']), dict(centers=['bad code']), dict(host='other'), 5):
        with pytest.raises(ValueError):
            air.settings(dict(REGION, airspace=value))
    with pytest.raises(ValueError):
        air.decode_shapes(b'{"type":"FeatureCollection","features":[]}')
    assert air.route_time(datetime(2024, 12, 31, tzinfo=timezone.utc), '010100').year == 2025


def test_missing_country_links(monkeypatch, tmp_path):
    monkeypatch.setattr(air.common, 'CACHE', tmp_path)
    region = dict(id='example', country='EX', airspace=dict(sections=['XX', 'YY']))
    body = (b'<h2 id="restrictXX">Example</h2><a href="/info">Official information</a>'
            b'<h2 id="restrictYY">Other section</h2>Last updated: Monday, January 1, 2024')
    air.refresh_airspace(region, NOW, {air.FAA: body}.__getitem__)
    report = air.read_airspace(region, NOW)
    assert not report['complete'] and report['sources'][0]['error']
    assert report['sources'][0]['success'] is None


def test_interrupted_airspace_check(monkeypatch, tmp_path):
    monkeypatch.setattr(air.common, 'CACHE', tmp_path)
    sample = feeds()
    air.refresh_airspace(REGION, NOW, sample.__getitem__)

    def interrupted(url):
        if url == air.SHAPES:
            raise IncompleteRead(b'{')
        return sample[url]

    air.refresh_airspace(REGION, NOW + 950, interrupted)
    saved = air.read_airspace(REGION, NOW + 950)
    assert not saved['complete']
    assert saved['sources'][0]['success'] == NOW
    assert saved['notices'][0]['status'] == 'unknown'
    assert saved['notices'][1]['status'] == 'active'


def test_short_response(monkeypatch):
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.read.return_value = b'[]'
    response.headers = {'Content-Length': '12'}
    monkeypatch.setattr(air, 'build_opener', lambda *args: opener)
    with pytest.raises(ValueError):
        air.download(air.LIST)


def test_map_metadata():
    data = json.loads(feeds()[air.SHAPES])
    data.update(totalFeatures=2, numberMatched=2, numberReturned=2,
                crs=dict(type='name', properties=dict(name='urn:ogc:def:crs:EPSG::3857')))
    assert air.decode_shapes(json.dumps(data))
    for field in ('totalFeatures', 'numberMatched', 'numberReturned'):
        with pytest.raises(ValueError):
            air.decode_shapes(json.dumps({**data, field: 3}))
    data['crs']['properties']['name'] = 'EPSG:4326'
    with pytest.raises(ValueError):
        air.decode_shapes(json.dumps(data))


def test_position_quality():
    region = dict(bbox=[-2, -2, 2, 2])
    sample = dict(lon=0, lat=0, ground=False, nacp=10, nic=8)
    rows = dict(good=sample, poor=dict(sample, nic=3), missing=dict(sample, nacp=None),
                ground=dict(sample, ground=True), other=dict(sample, lon=3), blocked=sample)
    assert position_quality(rows, {'blocked'}, region, NOW) == dict(time=NOW, low=1, assessed=2)
    row = dict(operator='Example State Police')
    classify(row)
    assert row['government'] and row['classification'] == 'unknown'
    row = dict(flight='POLICE1')
    classify(row)
    assert 'government' not in row


def test_quality_history(tmp_path):
    from contextlib import closing
    from sitrep.layers import collect, sources
    from sitrep.store import connect, ingest, snapshot
    from test_regions import sample_region
    region = dict(sample_region(), airspace=True, aircraft_source='adsbfi')
    source = next(s for s in sources(region) if s['id'] == 'adsbfi')
    source['_circles'] = source['_circles'][:1]
    with closing(connect(tmp_path / 'reports.db')) as db:
        for stamp, nic in [(NOW, 9), (NOW+60, 3)]:
            row = dict(hex='aaaa01', lat=22, lon=-79, seen_pos=2, ownOp="Example Sheriff's Office",
                       nic=nic, nac_p=9)
            body = json.dumps(dict(now=stamp*1000, ac=[row])).encode()
            items = collect(source, region, lambda url: body, stamp)
            ingest(db, source, region, items, stamp)
        report = snapshot(db, region, [source], NOW+60)
        assert report['events'][0]['government']
        assert report['position_quality'] == dict(time=NOW+60, low=1, assessed=1,
                                                  previous_time=NOW, previous_low=0, previous_assessed=1)
        assert 'position_quality' not in snapshot(db, region, [source], NOW+3660)


def test_permanent_and_timed_security_notices():
    permanent = air.security_period('KICZ A0001/24 SFC \u2013 UNL; 1 JAN 19:25 2024 UNTIL PERM.', 'A0001/24')
    assert air.status(permanent, NOW) == 'active'
    assert air.status(permanent, NOW-86400) == 'scheduled'
    finite = air.security_period('KICZ A0002/24 SFC - FL120, 1 JAN 12:00 2024 UNTIL 2 JAN 01:00 2024.', 'A0002/24')
    assert finite['altitude'] == 'SFC - FL120'
    assert air.status(finite, NOW) == 'expired'
    assert not air.security_period('KICZ A0002/24 SFC - UNL, 1 JAN 12:00 2024 UNTIL PERM.', 'A0001/24')
    assert not air.PDF.fullmatch('https://www.faa.gov/air_traffic/publications/media/../file.pdf')
