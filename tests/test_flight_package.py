from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from sitrep.flight_analysis import package, package_context, verify_package
from sitrep.flight_watch import WatchStore, append
from sitrep.store import digest, encode


def sample_case(*rows):
    point = dict(source='adsbfi', identity='ICAO 12345A', registration='C-ABCD', flight='ABC123',
                 time=90, lon=1, lat=2, altitude_ft=0, regions=['aa'], anomalies=['Flag'],
                 flight_links=[dict(status='unverified', label='PRIVATE')], url='PRIVATE', notes='PRIVATE')
    evidence = dict(identity=point['identity'], registration=point['registration'], start=60, end=2000,
                    region='', exported_at=2010, records=list(rows) or [point, dict(point, time=100)])
    return dict(evidence=evidence, notes='PRIVATE')


def test_export_scopes_revisions_and_track(tmp_path):
    case = sample_case()
    first = case['evidence']['records'][0]
    first['source_reports'] = [dict(first, time=59), dict(first, source='adsblol', time=80),
                               dict(first, identity='ICAO 12345B'), dict(first)]
    case['evidence']['records'].append(dict(first, source_reports=[], time=800))
    watch = WatchStore.for_archive(tmp_path / 'archive')
    with watch.connect(write=True) as db:
        db.execute("INSERT INTO watches VALUES(1,'hex','12345A',1,0,0)")
        db.execute("INSERT INTO watches VALUES(2,'hex','12345B',1,0,0)")
        db.executemany('INSERT INTO evidence(watch,item,observed,captured,digest,body,flagged) '
                       "VALUES(2,?,90,150,'unrelated',X'00',0)", [(i,) for i in range(1, 2003)])
        revision = dict(first, source_reports=[])
        conflict = dict(first, source_reports=[dict(revision, registration='C-ABCE')])
        legacy = dict(revision, anomalies=['Feeds disagree on registration'])
        for i, row in enumerate((revision, dict(revision, altitude_ft=25), dict(revision, identity='ICAO 12345B'),
                                 dict(revision, registration='C-ABCE'), conflict, legacy), 1):
            append(db, 1, i, 90, 150, row, True)
    data = package(case, archive=tmp_path / 'archive')
    assert 'track.geojson' in verify_package(data)
    with ZipFile(BytesIO(data)) as z:
        manifest = json.loads(z.read('manifest.json'))
        for name, checksum in manifest['sha256'].items():
            raw = z.read(name)
            assert sha256(raw).hexdigest() == checksum
            assert b'PRIVATE' not in raw and b'12345B' not in raw
        revisions = json.loads(z.read('revisions.json'))
        assert len(revisions) == 2
        assert {r['report']['altitude_ft'] for r in revisions} == {0, 25}
        track = json.loads(z.read('track.geojson'))
        assert [f['properties']['times'] for f in track['features']] == [[90, 100], [800], [80]]
        assert track['features'][1]['geometry']['type'] == 'Point'


def test_reject_changed_files_and_members():
    original = package(sample_case())
    for name in ('reports.json', '../outside'):
        altered = BytesIO()
        with ZipFile(BytesIO(original)) as z, ZipFile(altered, 'w') as new:
            for file in z.namelist():
                new.writestr(file, z.read(file) if file != name else b'{}')
            if name not in z.namelist():
                new.writestr(name, b'test')
        with pytest.raises(ValueError, match='reports.json|files'):
            verify_package(altered.getvalue())
    with pytest.raises(ValueError):
        verify_package(b'other')


def test_context_uses_verified_regional_samples_and_times(tmp_path):
    data = tmp_path / 'aa' / 'data'
    (data / 'snapshots').mkdir(parents=True)

    def save(report):
        raw = encode(dict(region=dict(id='aa'), **report)).encode()
        key = 'data/snapshots/' + digest(raw) + '.json'
        (data.parent / key).write_bytes(raw)
        return key

    notice = dict(number='TEST', starts=50, ends=250, url='PRIVATE')
    sample = dict(source='adsbfi', status='failed', time=90, count=None, circles=[[1, 2, 3]])
    earlier = save(dict(received=110, airspace=dict(notices=[notice, dict(notice, starts=3000)])))
    path = save(dict(history=[dict(snapshot=earlier, time=110)], coverage=[sample, dict(sample, time=None)]))
    latest = data / 'latest.json'
    latest.write_text(encode(dict(snapshot=path, generated=2001)))
    ctx = package_context(tmp_path, sample_case())
    assert len(ctx['coverage']) == len(ctx['notices']) == len(ctx['gaps']) == 1
    assert ctx['coverage'][0]['circles'] == [[1, 2, 3]]
    assert 'PRIVATE' not in encode(ctx)
    assert ctx['skipped'] == 0
    other = save(dict(history=[dict(snapshot=earlier, time=111)]))
    latest.write_text(encode(dict(snapshot=other, generated=2001)))
    assert not package_context(tmp_path, sample_case())['notices']
    latest.write_text(encode(dict(snapshot=path, generated=2001)))
    (data.parent / earlier).write_text('{}')
    assert package_context(tmp_path, sample_case())['skipped'] == 1
    latest.write_text(encode(dict(snapshot='../private', generated=100)))
    assert not package_context(tmp_path, sample_case())['coverage']


def test_disputed_position_breaks_track():
    first = sample_case()['evidence']['records'][0]
    rows = [first, dict(first, time=100), dict(first, time=100, lon=3), dict(first, time=110)]
    with ZipFile(BytesIO(package(sample_case(*rows)))) as z:
        features = json.loads(z.read('track.geojson'))['features']
    assert [f['properties']['times'] for f in features] == [[90], [110]]


def test_flags_require_matching_region_and_times():
    case = sample_case()
    case['evidence']['region'] = 'aa'
    first = case['evidence']['records'][0]
    active = dict(region='aa', reason='Included', flagged_at=95)
    first.update(anomalies=['Legacy', 'Outside'], flag_events=[
        active, dict(active, reason='Outside', region='bb'), dict(active, reason='Earlier', compared_at=59),
        dict(active, reason='Later', absent_at=2001), dict(active, reason='Late flag', flagged_at=2001),
        dict(reason='No region', flagged_at=95), dict(reason='Unknown time', region='aa')])
    with ZipFile(BytesIO(package(case))) as z:
        first, second = json.loads(z.read('reports.json'))['records']
    assert first['flag_events'] == [active] and first['anomalies'] == ['Included']
    assert not second['anomalies'] and not second['flag_events']
