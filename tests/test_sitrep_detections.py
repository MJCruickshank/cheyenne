from datetime import datetime, timezone
import json
import sys

import pytest

from sitrep import detections


BOUNDS = [-78, 17, -76, 19]
META = dict(scene='S1A_IW_GRDH_TEST', time='2025-03-01T11:00:00.234Z', sensitivity='normal',
            aisCompared=True, aisCredits=['Open Waters AIS (https://openwaters.io/ais/)', 'Test provider'],
            earlierPasses=['2025-02-20'])


def point(label='AIS MATCH', x=-77, y=18, **props):
    values = {'class': label, 'ais_name': 'Private name', 'ais_mmsi': '123456789', 'private': 'Private field'}
    if label != 'AIS, NO RADAR RETURN':
        values.update(id=87, length_m=90, width_m=30, pixels=27, db_above_sea=14.1,
                      ais_distance_m=123 if label == 'AIS MATCH' else None, also_seen_on=[])
    values.update(props)
    return dict(type='Feature', geometry=dict(type='Point', coordinates=[x, y], private='Private position'),
                properties=values)


def save(tmp_path, *features, **meta):
    path = tmp_path / 'ships.geojson'
    doc = dict(type='FeatureCollection', properties=dict(META, **meta), features=features)
    path.write_text(json.dumps(doc))
    return path


def test_ship_export(tmp_path, monkeypatch):
    import publish
    path = save(tmp_path, point(), point(), point('DARK CANDIDATE', x=-77.1),
                point('AIS, NO RADAR RETURN', x=-76.9, sog=3.0),
                point('PERSISTENT', y=18.1, also_seen_on=['2025-02-20']),
                point('NEAR SHORE', y=17.9), point(x=0))
    output = tmp_path / 'site'
    monkeypatch.setattr(publish, 'STATE', str(tmp_path))
    monkeypatch.setattr('common.CACHE', str(tmp_path / 'cache'))
    monkeypatch.setattr(sys, 'argv', ['publish.py', '--region', 'jamaica', '--output', str(output),
                                      '--offline', '--detections', str(path)])
    publish.main()
    index = json.loads((output / 'data/latest.json').read_bytes())
    rows = json.loads((output / index['snapshot']).read_bytes())['detections']
    assert len(rows) == 5
    assert {row['title'] for row in rows} == {'AIS match', 'No AIS match', 'AIS only',
                                              'Repeated radar return', 'Near shore'}
    assert len({row['id'] for row in rows}) == 5
    assert all(row['metric'] == 'location' and row['category'] == 'detections' for row in rows)
    first = rows[0]
    assert first['time'] == int(datetime(2025, 3, 1, 11, tzinfo=timezone.utc).timestamp())
    assert first['geometry'] == dict(type='Point', coordinates=[-77, 18])
    assert '14.1 dB' in first['info'] and '123 m' in first['info']
    assert all(text in first['source'] for text in ['Sentinel-1', META['scene'], *META['aisCredits']])
    for private in ('Private', '123456789', 'ais_name', 'ais_mmsi'):
        assert private not in json.dumps(rows)
    assert not list(output.rglob('ships.geojson'))


def test_no_comparison(tmp_path):
    path = save(tmp_path, point('NOT COMPARED', x=-78, y=19), point('NEAR SHORE', x=-74),
                aisCompared=False, aisCredits=[])
    rows = detections.load_detections(path, BOUNDS, tmp_path / 'site')
    assert len(rows) == 1
    assert 'No AIS comparison' in rows[0]['info']


@pytest.mark.parametrize('bad', [
    dict(aisCredits=[]), dict(aisCredits=[' ']), dict(aisCredits=['<a>']), dict(aisCredits=['a\nb']),
    dict(aisCredits='provider'), dict(aisCredits=[None]), dict(aisCompared=False), dict(aisCompared=1),
    dict(scene='../private'), dict(time='2025-01-01'), dict(time='9999-12-31T00:00:00Z'),
    dict(sensitivity='impossible'), dict(earlierPasses=['2025-02-31'])])
def test_bad_scene(tmp_path, bad):
    with pytest.raises(ValueError):
        detections.load_detections(save(tmp_path, point(), **bad), BOUNDS, tmp_path / 'site')


@pytest.mark.parametrize('bad', [
    point('UNKNOWN'), point('NOT COMPARED'), point(x=181), point(y=True), point(x=float('inf')),
    point(width_m=200), point(length_m=0), point(db_above_sea=float('nan')), point(pixels=8001),
    point(ais_distance_m=-1), point(ais_distance_m=None), point('AIS, NO RADAR RETURN', sog=-2),
    point('NEAR SHORE', ais_distance_m=500), point(also_seen_on=['2025-02-23']),
    dict(point(), geometry={'type': 'LineString', 'coordinates': []}), None])
def test_invalid_point(tmp_path, bad):
    with pytest.raises(ValueError):
        detections.load_detections(save(tmp_path, bad), BOUNDS, tmp_path / 'site')


def test_file_limits(tmp_path, monkeypatch):
    site = tmp_path / 'site'
    path = save(tmp_path, *([point()] * 5001))
    with pytest.raises(ValueError, match='5000'):
        detections.load_detections(path, BOUNDS, site)
    path = save(tmp_path, point())
    with pytest.raises(ValueError, match='outside'):
        detections.load_detections(path, BOUNDS, tmp_path)
    link = tmp_path / 'link'
    link.symlink_to(path)
    with pytest.raises(ValueError, match='regular'):
        detections.load_detections(link, BOUNDS, site)
    monkeypatch.setattr(detections, 'LIMIT', 20)
    with pytest.raises(ValueError, match='4 MiB'):
        detections.load_detections(path, BOUNDS, site)
